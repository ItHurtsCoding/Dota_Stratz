from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.config import GAME_MODES, GAME_MODES_BY_CODE, format_relative_time, format_season_rank
from src.database.db import DatabaseManager
from src.models.domain import TeamMatch, TeamMatchPlayer
from src.ui.icon_cache import IconCache
from src.ui.match_widgets import (
    LANE_BADGE_SPEC,
    LeadGraphWidget,
    LanesOutcomeDelegate,
    MatchPlayerColumnCard,
    draw_award_badge_pixmap,
)
from src.ui.pages.team_page import TeamRosterDialog

VERDICT_COLORS: dict[str, str] = {
    "Проиграли из-за пика": "#d299ff",
    "Проиграли пик + линии": "#ff5e5e",
    "Проиграли линии": "#ff7b7b",
    "Низкий импакт": "#ff9e64",
    "Слили мидгейм / лейт": "#f0b429",
    "Камбэк": "#f0b429",
    "Стомп линий": "#56e37a",
    "Перепикали": "#58c4dc",
    "Уверенная победа": "#56e37a",
}

LANE_OUTCOME_PHRASES: dict[str, tuple[str, str]] = {
    "STOMP": ("Разгром от нашей команды", "#56e37a"),
    "WIN": ("Победа на линии", "#56e37a"),
    "TIE": ("Ничья на линии", "#9fb1c7"),
    "LOSS": ("Поражение на линии", "#ff7b7b"),
    "STOMPED": ("Разгром от оппонентов", "#ff5e5e"),
    "UNKNOWN": ("Нет данных", "#6e7f96"),
}


def _fmt_duration(seconds: int) -> str:
    if seconds <= 0:
        return "0:00"
    m, s = divmod(seconds, 60)
    return f"{m}:{s:02d}"


def _fmt_k(val: int) -> str:
    if abs(val) >= 1000:
        return f"{val / 1000.0:.1f}k"
    return str(val)


def _fmt_signed_k(val: int | None) -> str:
    if val is None:
        return "—"
    if abs(val) >= 1000:
        return f"{val / 1000.0:+.1f} тыс."
    return f"{val:+d}"


def _player_map_lane(p: TeamMatchPlayer) -> str:
    """Переводит STRATZ lane (SAFE_LANE / MID_LANE / OFF_LANE) в географическую линию карты (TOP / MID / BOT)."""
    lane = (p.lane or "").upper()
    if lane == "MID_LANE":
        return "MID"
    if lane == "SAFE_LANE":
        return "BOT" if p.is_radiant else "TOP"
    if lane == "OFF_LANE":
        return "TOP" if p.is_radiant else "BOT"
    # Фоллбэк по позиции, если lane пустой
    if p.position == "POSITION_2":
        return "MID"
    if p.position in ("POSITION_1", "POSITION_5"):
        return "BOT" if p.is_radiant else "TOP"
    if p.position in ("POSITION_3", "POSITION_4"):
        return "TOP" if p.is_radiant else "BOT"
    return ""


class MatchesPage(QWidget):
    """Вкладка 4: Матчи команды — «Кто играл?», цветные линии, 5v5 Противостояние, график NW/XP и разбор линий."""

    request_sync_matches = Signal()
    team_changed = Signal()

    COOLDOWN_SECONDS = 15

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._matches_by_id: dict[int, TeamMatch] = {}
        self._selected_match_id: int | None = None
        self._selected_player_sid: int | None = None
        self._cooldown_left = 0
        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setInterval(1000)
        self._cooldown_timer.timeout.connect(self._tick_cooldown)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # Верхняя строка: заголовок + кнопки
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.title_lbl = QLabel("Матчи и разбор игр команды")
        self.title_lbl.setObjectName("SectionTitle")
        self.summary_lbl = QLabel("")
        self.summary_lbl.setObjectName("MutedLabel")
        title_col.addWidget(self.title_lbl)
        title_col.addWidget(self.summary_lbl)

        self.add_player_btn = QPushButton("+ Игрок по SteamID64")
        self.add_player_btn.clicked.connect(self._open_add_player_dialog)

        self.sync_matches_btn = QPushButton("Загрузить матчи (1 запрос)")
        self.sync_matches_btn.setObjectName("PrimaryButton")
        self.sync_matches_btn.clicked.connect(self._on_sync_clicked)

        hdr.addLayout(title_col, 1)
        hdr.addWidget(self.add_player_btn)
        hdr.addWidget(self.sync_matches_btn)
        root.addLayout(hdr)

        # Панель фильтров (0 квот — локальная БД)
        flt = QHBoxLayout()
        flt.setSpacing(10)

        self.player_filter = QComboBox()
        self.player_filter.setMinimumWidth(195)
        self.player_filter.currentIndexChanged.connect(self._reload_list_only)

        self.mode_filter = QComboBox()
        self.mode_filter.addItem("Все режимы", "ALL")
        for gm in GAME_MODES:
            self.mode_filter.addItem(gm.label, gm.code)
        self.mode_filter.currentIndexChanged.connect(self._reload_list_only)

        legend_lbl = QLabel("Линии (Т/М/Б): В+ стомп · В победа · Н ничья · П пораж. · П- разгром")
        legend_lbl.setObjectName("MutedLabel")

        flt.addWidget(QLabel("Игрок:"))
        flt.addWidget(self.player_filter)
        flt.addWidget(QLabel("Режим:"))
        flt.addWidget(self.mode_filter)
        flt.addStretch(1)
        flt.addWidget(legend_lbl)
        root.addLayout(flt)

        # Основной сплиттер: слева список матчей, справа полноценный разбор (Противостояние 5v5 + График + Линии)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- Левая таблица матчей ---
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Итог", "Кто играл?", "Вердикт", "Линии", "Длит."])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setItemDelegateForColumn(3, LanesOutcomeDelegate(self.table))

        th = self.table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 54)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(3, 94)
        th.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(4, 54)
        self.table.itemSelectionChanged.connect(self._on_match_selected)

        # --- Правая панель: скролл-область разбора выбранного матча ---
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.detail_scroll.setMinimumWidth(700)

        splitter.addWidget(self.table)
        splitter.addWidget(self.detail_scroll)
        splitter.setSizes([475, 735])
        root.addWidget(splitter, 1)

    def _open_add_player_dialog(self) -> None:
        dlg = TeamRosterDialog(self.db, prefill_slot=1, parent=self)
        dlg.exec()
        self.refresh_from_db()
        self.team_changed.emit()

    def _on_sync_clicked(self) -> None:
        if self._cooldown_left > 0:
            return
        self._cooldown_left = self.COOLDOWN_SECONDS
        self._update_sync_button_text()
        self._cooldown_timer.start()
        self.request_sync_matches.emit()

    def _tick_cooldown(self) -> None:
        self._cooldown_left = max(0, self._cooldown_left - 1)
        if self._cooldown_left <= 0:
            self._cooldown_timer.stop()
        self._update_sync_button_text()

    def _update_sync_button_text(self) -> None:
        if self._cooldown_left > 0:
            self.sync_matches_btn.setText(f"Пауза ({self._cooldown_left}с)")
            self.sync_matches_btn.setEnabled(False)
        else:
            self.sync_matches_btn.setText("Загрузить матчи (1 запрос)")
            self.sync_matches_btn.setEnabled(True)

    def set_busy(self, busy: bool) -> None:
        if busy:
            self.sync_matches_btn.setEnabled(False)
        else:
            self._update_sync_button_text()

    def select_match(self, match_id: int) -> None:
        if match_id <= 0:
            return
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and int(item.data(Qt.ItemDataRole.UserRole) or 0) == match_id:
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                return

    def _refresh_player_filter_items(self) -> None:
        current_data = self.player_filter.currentData()
        members = self.db.get_team_members()

        self.player_filter.blockSignals(True)
        self.player_filter.clear()
        self.player_filter.addItem("Вся команда", ("ALL", 0))
        self.player_filter.addItem("Только пати (2+ своих)", ("PARTY", 0))
        for m in members:
            slot_p = f"POS {m.slot} · " if 1 <= m.slot <= 5 else ""
            self.player_filter.addItem(f"{slot_p}{m.custom_name}", ("PLAYER", m.steam_account_id))

        if current_data is not None:
            idx = self.player_filter.findData(current_data)
            if idx >= 0:
                self.player_filter.setCurrentIndex(idx)
        self.player_filter.blockSignals(False)

    def _reload_list_only(self) -> None:
        self.refresh_from_db(rebuild_players=False)

    def _on_match_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 0)
        if not item:
            return
        mid = item.data(Qt.ItemDataRole.UserRole)
        if mid is not None:
            self._selected_match_id = int(mid)
            self._selected_player_sid = None
            self._render_match_detail(self._matches_by_id.get(self._selected_match_id))

    def _on_player_card_clicked(self, player: TeamMatchPlayer) -> None:
        self._selected_player_sid = player.steam_account_id
        self._render_match_detail(self._matches_by_id.get(self._selected_match_id))

    def _make_lane_matchup_card(
        self,
        lane_title: str,
        outcome_code: str,
        our_laners: list[TeamMatchPlayer],
        enemy_laners: list[TeamMatchPlayer],
    ) -> QFrame:
        card = QFrame()
        card.setObjectName("ItemChip")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(5)

        # Строка 1: иконки героев наших против вражеских
        heroes_row = QHBoxLayout()
        heroes_row.setSpacing(4)
        heroes_row.addStretch(1)
        for p in our_laners[:3]:
            lbl = QLabel()
            lbl.setFixedSize(34, 20)
            lbl.setScaledContents(True)
            hp = self.icons.assets.get_hero_icon_path(p.hero_internal_name)
            if hp:
                lbl.setPixmap(QPixmap(str(hp)))
            lbl.setToolTip(f"{p.alias_name} ({p.hero_name})")
            heroes_row.addWidget(lbl)

        vs_lbl = QLabel("против")
        vs_lbl.setStyleSheet("color: #7d8ea6; font-size: 11px; padding: 0px 4px;")
        heroes_row.addWidget(vs_lbl)

        for p in enemy_laners[:3]:
            lbl = QLabel()
            lbl.setFixedSize(34, 20)
            lbl.setScaledContents(True)
            hp = self.icons.assets.get_hero_icon_path(p.hero_internal_name)
            if hp:
                lbl.setPixmap(QPixmap(str(hp)))
            lbl.setToolTip(f"{p.persona_name or p.alias_name} ({p.hero_name})")
            heroes_row.addWidget(lbl)
        heroes_row.addStretch(1)
        lay.addLayout(heroes_row)

        # Строка 2: исход линии + название линии
        phrase, col_hex = LANE_OUTCOME_PHRASES.get(outcome_code, LANE_OUTCOME_PHRASES["UNKNOWN"])
        res_lbl = QLabel(f"{phrase}  ·  {lane_title}")
        res_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        res_lbl.setStyleSheet(f"color: {col_hex}; font-size: 11px; font-weight: 700;")
        lay.addWidget(res_lbl)

        return card

    def _make_selected_player_bar(self, p: TeamMatchPlayer) -> QFrame:
        bar = QFrame()
        bar.setObjectName("ItemChip")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(10)

        h_img = QLabel()
        h_img.setFixedSize(44, 26)
        h_img.setScaledContents(True)
        hp = self.icons.assets.get_hero_icon_path(p.hero_internal_name)
        if hp:
            h_img.setPixmap(QPixmap(str(hp)))
        lay.addWidget(h_img)

        who = p.alias_name if p.is_our_stack else (p.persona_name or p.alias_name)
        tag = "Наш игрок" if p.is_our_stack else ("Союзник" if p.is_radiant == self._matches_by_id[p.match_id].team_is_radiant else "Оппонент")
        info_col = QVBoxLayout()
        info_col.setSpacing(1)
        top_txt = QLabel(f"{who} · {p.hero_name} ({tag})")
        top_txt.setStyleSheet("font-size: 12px; font-weight: 700; color: #f0f4f8;")
        sub_txt = QLabel(
            f"K/D/A: {p.kills}/{p.deaths}/{p.assists} · GPM/XPM: {p.gpm}/{p.xpm} · "
            f"Крипы: {p.last_hits}/{p.denies} · Урон: {_fmt_k(p.hero_damage)} (Вышки: {_fmt_k(p.tower_damage)})"
        )
        sub_txt.setStyleSheet("font-size: 11px; color: #9fb0c7;")
        info_col.addWidget(top_txt)
        info_col.addWidget(sub_txt)
        lay.addLayout(info_col, 1)

        if p.award in ("MVP", "TOP_CORE", "TOP_SUPPORT"):
            aw = QLabel()
            aw.setFixedSize(20, 20)
            aw.setPixmap(draw_award_badge_pixmap(p.award, 20))
            lay.addWidget(aw)

        # Предметы игрока (6 слотов)
        for iname in p.item_internal_names[:6]:
            ilbl = QLabel()
            ilbl.setFixedSize(32, 23)
            ilbl.setScaledContents(True)
            ip = self.icons.assets.get_item_icon_path(iname)
            if ip:
                ilbl.setPixmap(QPixmap(str(ip)))
                lay.addWidget(ilbl)

        return bar

    def _render_match_detail(self, match: TeamMatch | None) -> None:
        container = QFrame()
        container.setObjectName("Card")
        lay = QVBoxLayout(container)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        if match is None:
            empty = QLabel("Выберите матч слева или нажмите «Загрузить матчи (1 запрос)».")
            empty.setObjectName("MutedLabel")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addStretch(1)
            lay.addWidget(empty)
            lay.addStretch(1)
            self.detail_scroll.setWidget(container)
            return

        # -------- 1. Шапка матча: Вердикт + Драфт (Сильный/Слабый пик) --------
        head_row = QHBoxLayout()
        head_row.setSpacing(10)

        left_head = QVBoxLayout()
        left_head.setSpacing(2)

        res_word = "ПОБЕДА" if match.is_victory else "ПОРАЖЕНИЕ"
        v_col = VERDICT_COLORS.get(match.verdict_tag, "#56e37a" if match.is_victory else "#ff7b7b")
        v_lbl = QLabel(f"{res_word}  ·  {match.verdict_tag}")
        v_lbl.setStyleSheet(
            f'font-family: "Exo 2", "Manrope", sans-serif; font-size: 17px; font-weight: 700; color: {v_col};'
        )

        mode_lbl = (
            GAME_MODES_BY_CODE[match.game_mode].label
            if match.game_mode in GAME_MODES_BY_CODE
            else match.game_mode
        )
        side_lbl = "Свет (Radiant)" if match.team_is_radiant else "Тьма (Dire)"
        dt_lbl = (
            datetime.fromtimestamp(match.start_timestamp, tz=timezone.utc).astimezone().strftime("%d.%m в %H:%M")
            if match.start_timestamp
            else ""
        )
        rank_lbl = format_season_rank(match.actual_rank)
        meta_lbl = QLabel(
            f"Матч #{match.match_id} · {mode_lbl} · {side_lbl} · {_fmt_duration(match.duration_seconds)} · {rank_lbl} · {dt_lbl}"
        )
        meta_lbl.setObjectName("MutedLabel")

        summary_line = QLabel(f"Разбор: {match.verdict_reason}" if match.verdict_reason else "")
        summary_line.setStyleSheet("color: #c5d2e2; font-size: 12px; font-weight: 600;")

        left_head.addWidget(v_lbl)
        left_head.addWidget(meta_lbl)
        if match.verdict_reason:
            left_head.addWidget(summary_line)
        head_row.addLayout(left_head, 1)

        # Компактная плашка «Драфт (Пик)» справа в шапке
        draft_box = QFrame()
        draft_box.setObjectName("ItemChip")
        d_lay = QVBoxLayout(draft_box)
        d_lay.setContentsMargins(12, 6, 12, 6)
        d_lay.setSpacing(1)
        d_t = QLabel("Драфт (Пик)")
        d_t.setObjectName("MutedLabel")
        d_t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if match.draft_wr_pct is not None:
            dc = "#56e37a" if match.draft_wr_pct >= 53.0 else ("#ff7b7b" if match.draft_wr_pct < 46.0 else "#f0b429")
            d_note = "Сильный пик" if match.draft_wr_pct >= 53.0 else ("Слабый пик" if match.draft_wr_pct < 46.0 else "Ровный пик")
            d_v = QLabel(f"{match.draft_wr_pct:.0f}% · {d_note}")
            d_v.setStyleSheet(f'font-family: "Exo 2", "Manrope", sans-serif; font-size: 13px; font-weight: 700; color: {dc};')
        else:
            d_v = QLabel("Не оценен")
            d_v.setObjectName("MutedLabel")
        d_v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d_lay.addWidget(d_t)
        d_lay.addWidget(d_v)
        head_row.addWidget(draft_box)
        lay.addLayout(head_row)

        # -------- 2. «Противостояние»: 5 союзников (включая наш стак) против 5 оппонентов --------
        all_p = match.all_players if match.all_players else match.players
        allies = [p for p in all_p if p.is_radiant == match.team_is_radiant]
        enemies = [p for p in all_p if p.is_radiant != match.team_is_radiant]

        # Выбираем игрока для нижней строки подробностей (по умолчанию первый наш игрок)
        selected_player: TeamMatchPlayer | None = None
        if self._selected_player_sid is not None:
            selected_player = next((p for p in all_p if p.steam_account_id == self._selected_player_sid), None)
        if selected_player is None:
            selected_player = next((p for p in allies if p.is_our_stack), allies[0] if allies else None)
            if selected_player:
                self._selected_player_sid = selected_player.steam_account_id

        vs_hdr = QHBoxLayout()
        t_left = QLabel("Противостояние (5 vs 5)")
        t_left.setObjectName("StageTitle")
        t_hint = QLabel("Золотая рамка = наш стак · клик по карточке = предметы и урон")
        t_hint.setObjectName("MutedLabel")
        vs_hdr.addWidget(t_left)
        vs_hdr.addStretch(1)
        vs_hdr.addWidget(t_hint)
        lay.addLayout(vs_hdr)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(3)

        for p in allies[:5]:
            card = MatchPlayerColumnCard(p, self.icons, is_ally_side=True, selected=(p == selected_player))
            card.clicked.connect(self._on_player_card_clicked)
            cards_row.addWidget(card, 1)

        if enemies:
            vs_mid = QLabel("vs")
            vs_mid.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vs_mid.setFixedWidth(18)
            vs_mid.setStyleSheet('font-family: "Exo 2", sans-serif; color: #7e90a8; font-size: 11px; font-weight: 700;')
            cards_row.addWidget(vs_mid)

            for p in enemies[:5]:
                card = MatchPlayerColumnCard(p, self.icons, is_ally_side=False, selected=(p == selected_player))
                card.clicked.connect(self._on_player_card_clicked)
                cards_row.addWidget(card, 1)
        else:
            no_en = QLabel("Нажмите «Загрузить матчи»,\nчтобы подтянуть всех 10 игроков")
            no_en.setObjectName("MutedLabel")
            no_en.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cards_row.addWidget(no_en, 2)

        lay.addLayout(cards_row)

        # Полоса деталей выбранного игрока (предметы + GPM/крипы/урон)
        if selected_player is not None:
            lay.addWidget(self._make_selected_player_bar(selected_player))

        # -------- 3. Нижний блок (как на STRATZ): График NW/XP слева + 3 карточки линий справа --------
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(10)

        # Левая часть: График Общей ценности и Опыта
        graph_card = QFrame()
        graph_card.setObjectName("ItemChip")
        g_lay = QVBoxLayout(graph_card)
        g_lay.setContentsMargins(10, 8, 10, 8)
        g_lay.setSpacing(6)

        g_top = QHBoxLayout()
        our_side_lbl = QLabel("Наша команда")
        our_side_lbl.setStyleSheet("color: #56e37a; font-weight: 700; font-size: 12px;")
        nw_pill = QLabel(f"NW: {_fmt_signed_k(match.nw_lead_end)}")
        nw_pill.setStyleSheet(
            "background-color: #242112; color: #f0b429; border: 1px solid #635320; "
            "border-radius: 4px; padding: 1px 7px; font-size: 11px; font-weight: 700;"
        )
        xp_pill = QLabel(f"XP: {_fmt_signed_k(match.xp_lead_end)}")
        xp_pill.setStyleSheet(
            "background-color: #1b2430; color: #dce6f2; border: 1px solid #37495f; "
            "border-radius: 4px; padding: 1px 7px; font-size: 11px; font-weight: 700;"
        )
        en_side_lbl = QLabel("Оппоненты")
        en_side_lbl.setStyleSheet("color: #ff7b7b; font-weight: 700; font-size: 12px;")

        g_top.addWidget(our_side_lbl)
        g_top.addWidget(nw_pill)
        g_top.addWidget(xp_pill)
        g_top.addStretch(1)
        g_top.addWidget(en_side_lbl)
        g_lay.addLayout(g_top)

        self._active_graph = LeadGraphWidget(
            match.nw_leads,
            match.xp_leads,
            win_rates=match.win_rates,
            our_kills_by_min=match.our_kills_by_min,
            enemy_kills_by_min=match.enemy_kills_by_min,
            events=match.events,
        )
        g_lay.addWidget(self._active_graph, 1)

        g_leg = QLabel("Область — NW · Линия — XP · Ромбы — Башни/Казармы · Круги — Драки")
        g_leg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        g_leg.setWordWrap(True)
        g_leg.setStyleSheet("color: #7d8ea6; font-size: 10px;")
        g_lay.addWidget(g_leg)

        # Правая часть: 3 карточки линий (Верхняя / Центральная / Нижняя) с иконками героев
        lanes_col = QVBoxLayout()
        lanes_col.setSpacing(6)
        lane_defs = [
            ("TOP", "Верхняя линия", match.top_lane),
            ("MID", "Центральная линия", match.mid_lane),
            ("BOT", "Нижняя линия", match.bot_lane),
        ]
        for l_key, l_title, outcome in lane_defs:
            our_l = [p for p in allies if _player_map_lane(p) == l_key]
            en_l = [p for p in enemies if _player_map_lane(p) == l_key]
            lanes_col.addWidget(self._make_lane_matchup_card(l_title, outcome, our_l, en_l))

        bottom_row.addWidget(graph_card, 13)
        bottom_row.addLayout(lanes_col, 9)
        lay.addLayout(bottom_row, 1)

        # Интерактивная лента ключевых событий на всю ширину панели разбора (не раздувает график!)
        key_ev_pills = self._select_highlight_events(self._active_graph.events, limit=5)
        if key_ev_pills:
            ev_bar = QFrame()
            ev_bar.setObjectName("ItemChip")
            ev_outer = QVBoxLayout(ev_bar)
            ev_outer.setContentsMargins(10, 7, 10, 7)
            ev_outer.setSpacing(5)

            ev_hdr = QLabel("Ключевые события матча (клик закрепляет курсор на графике)")
            ev_hdr.setStyleSheet("color: #8798b0; font-size: 11px; font-weight: 600;")
            ev_outer.addWidget(ev_hdr)

            ev_row = QHBoxLayout()
            ev_row.setSpacing(6)
            for ev in key_ev_pills:
                ev_min = int(ev.get("minute") or 0)
                kind = str(ev.get("kind") or "")
                is_ours = ev.get("is_ours")
                detail = str(ev.get("detail") or f"{ev_min:02d}:00")
                label = str(ev.get("label") or "")
                # Для компактной кнопки убираем скобки с деталями (полный текст есть в тултипе)
                base_lbl = label.split(" (")[0].strip()
                short_lbl = base_lbl if len(base_lbl) <= 15 else base_lbl[:14] + "…"
                btn = QPushButton(f"{detail} {short_lbl}")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                if kind == "FIRST_BLOOD":
                    fg, bd, bg = "#fbbf24", "#785a19", "#241e0e"
                elif kind == "BARRACKS":
                    fg, bd, bg = ("#f0b429", "#7c5e17", "#261f0d") if is_ours else ("#ff6b78", "#7d2932", "#2b1418")
                elif is_ours:
                    fg, bd, bg = "#56e37a", "#255e3b", "#12261b"
                else:
                    fg, bd, bg = "#ff7b7b", "#6e2930", "#291418"
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                    f"border-radius: 5px; padding: 4px 6px; font-size: 10.5px; font-weight: 600; }}"
                    f"QPushButton:hover {{ border-color: {fg}; }}"
                )
                btn.setToolTip(f"{detail} — {label}. Нажмите, чтобы закрепить курсор графика на этой минуте.")
                btn.clicked.connect(
                    lambda _chk=False, m_idx=ev_min, g=self._active_graph: g.set_pinned_minute(
                        None if g._pinned_minute == m_idx else m_idx
                    )
                )
                ev_row.addWidget(btn, 1)
            ev_outer.addLayout(ev_row)
            lay.addWidget(ev_bar)

        self.detail_scroll.setWidget(container)

    @staticmethod
    def _select_highlight_events(events: list[dict], limit: int = 5) -> list[dict]:
        """Отбирает самые значимые события (First Blood, Казармы, ключевые драки/T3) для быстрых кнопок под графиком."""
        if not events:
            return []
        priority: list[dict] = []
        seen_mins: set[int] = set()

        def _add_if(ev: dict) -> None:
            m = int(ev.get("minute") or 0)
            if m in seen_mins and len(priority) >= 2:
                return
            seen_mins.add(m)
            priority.append(ev)

        # 1. Первая кровь
        for ev in events:
            if ev.get("kind") == "FIRST_BLOOD":
                _add_if(ev)
                break
        # 2. Первые казармы (наши и врага)
        for ev in events:
            if ev.get("kind") == "BARRACKS" and len(priority) < limit:
                _add_if(ev)
                if sum(1 for x in priority if x.get("kind") == "BARRACKS") >= 2:
                    break
        # 3. Главные драки / перевороты
        for ev in events:
            if ev.get("kind") == "TEAMFIGHT" and len(priority) < limit:
                _add_if(ev)
        # 4. Добираем первыми важными башнями (T2/T3/T1)
        for ev in events:
            if ev.get("kind") == "TOWER" and len(priority) < limit:
                _add_if(ev)

        priority.sort(key=lambda e: int(e.get("time") or 0))
        return priority[:limit]

    def refresh_from_db(self, _game_mode: str = "", rebuild_players: bool = True) -> None:
        if rebuild_players:
            self._refresh_player_filter_items()

        pf = self.player_filter.currentData() or ("ALL", 0)
        kind, sid = pf
        mode_code = str(self.mode_filter.currentData() or "ALL")

        matches = self.db.get_team_matches(
            steam_account_id=sid if kind == "PLAYER" else None,
            party_only=(kind == "PARTY"),
            game_mode=mode_code,
            limit=80,
        )
        self._matches_by_id = {m.match_id: m for m in matches}

        wins = sum(1 for m in matches if m.is_victory)
        wr = (wins / len(matches) * 100.0) if matches else 0.0
        party_cnt = sum(1 for m in matches if len(m.players) >= 2)
        last_ts = self.db.get_meta("last_sync_matches", "")
        self.summary_lbl.setText(
            f"Матчей в БД: {len(matches)} · Побед: {wins} ({wr:.1f}%) · Пати: {party_cnt} · "
            f"Обновлено: {format_relative_time(last_ts)}"
        )

        self.table.blockSignals(True)
        self.table.setRowCount(len(matches))
        for i, m in enumerate(matches):
            res_item = QTableWidgetItem("WIN" if m.is_victory else "LOSS")
            res_item.setData(Qt.ItemDataRole.UserRole, m.match_id)
            res_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            res_item.setForeground(QColor("#56e37a" if m.is_victory else "#ff7b7b"))

            # «Кто играл?» — без иконок героев, только состав
            names = ", ".join(p.alias_name for p in m.players)
            if len(m.players) >= 2:
                names = f"({len(m.players)}) {names}"
            pl_item = QTableWidgetItem(names)
            pl_item.setToolTip(names)

            v_item = QTableWidgetItem(m.verdict_tag)
            v_item.setForeground(QColor(VERDICT_COLORS.get(m.verdict_tag, "#e6edf3")))

            # Цветные пилюли линий (В+ / В / Н / П / П-)
            lanes_item = QTableWidgetItem("")
            lanes_item.setData(Qt.ItemDataRole.UserRole, (m.top_lane, m.mid_lane, m.bot_lane))
            t_ru = LANE_BADGE_SPEC.get(m.top_lane, LANE_BADGE_SPEC["UNKNOWN"])[1]
            m_ru = LANE_BADGE_SPEC.get(m.mid_lane, LANE_BADGE_SPEC["UNKNOWN"])[1]
            b_ru = LANE_BADGE_SPEC.get(m.bot_lane, LANE_BADGE_SPEC["UNKNOWN"])[1]
            lanes_item.setToolTip(f"Топ: {t_ru}  |  Мид: {m_ru}  |  Бот: {b_ru}")

            dur_item = QTableWidgetItem(_fmt_duration(m.duration_seconds))
            dur_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self.table.setItem(i, 0, res_item)
            self.table.setItem(i, 1, pl_item)
            self.table.setItem(i, 2, v_item)
            self.table.setItem(i, 3, lanes_item)
            self.table.setItem(i, 4, dur_item)
        self.table.blockSignals(False)

        if not matches:
            self._selected_match_id = None
            self._selected_player_sid = None
            self._render_match_detail(None)
            return

        if self._selected_match_id not in self._matches_by_id:
            self._selected_match_id = matches[0].match_id
            self._selected_player_sid = None
            self.table.blockSignals(True)
            self.table.selectRow(0)
            self.table.blockSignals(False)
        self._render_match_detail(self._matches_by_id.get(self._selected_match_id))
