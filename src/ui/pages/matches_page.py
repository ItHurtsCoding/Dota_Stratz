from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.config import GAME_MODES, GAME_MODES_BY_CODE, format_relative_time, format_season_rank
from src.database.db import DatabaseManager
from src.models.domain import TeamMatch, TeamMatchPlayer
from src.services.match_analyzer import PlayerErrorProfile, analyze_match_detailed, compute_team_error_analytics
from src.services.stats_hypothesis import run_team_hypothesis_tests
from src.ui.icon_cache import IconCache
from src.ui.match_widgets import (
    LANE_BADGE_SPEC,
    LeadGraphWidget,
    LanesOutcomeDelegate,
    MatchPlayerColumnCard,
    draw_award_badge_pixmap,
)
from src.ui.pages.team_page import TeamRosterDialog
from src.ui.widgets import StatCard

VERDICT_COLORS: dict[str, str] = {
    "Слили преимущество (Throw)": "#ff5252",
    "Не дожали / провал на HG": "#ff6b6b",
    "Рассыпались в мидгейме": "#ff8b5c",
    "Провал кора / фид": "#ff7b7b",
    "Проиграли из-за пика": "#d299ff",
    "Проиграли пик + линии": "#ff5e5e",
    "Проиграли линии": "#ff7b7b",
    "Низкий импакт": "#ff9e64",
    "Слили мидгейм / лейт": "#f0b429",
    "Мидгейм-камбэк": "#58c4dc",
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

    request_sync_matches = Signal(int, bool, int)  # target_matches, team_only, min_team_players
    request_sync_match_deep = Signal(int)  # match_id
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

        self.mode_matches_btn = QPushButton("Разбор матчей")
        self.mode_matches_btn.setObjectName("RolePill")
        self.mode_matches_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_matches_btn.clicked.connect(lambda: self._switch_subview(0))

        self.mode_analytics_btn = QPushButton("Ошибки команды")
        self.mode_analytics_btn.setObjectName("RolePill")
        self.mode_analytics_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_analytics_btn.clicked.connect(lambda: self._switch_subview(1))

        self.add_player_btn = QPushButton("+ Игрок")
        self.add_player_btn.setToolTip("Добавить или редактировать игроков команды по SteamID64")
        self.add_player_btn.clicked.connect(self._open_add_player_dialog)

        self.import_preset_combo = QComboBox()
        self.import_preset_combo.setMinimumWidth(202)
        self.import_preset_combo.addItem("500 матчей · команда", (500, True, 2))
        self.import_preset_combo.addItem("100 матчей · команда", (100, True, 2))
        self.import_preset_combo.addItem("250 матчей · команда", (250, True, 2))
        self.import_preset_combo.addItem("1000 матчей · команда", (1000, True, 2))
        self.import_preset_combo.addItem("200 матчей · 5-стак", (200, True, 5))
        self.import_preset_combo.addItem("30 свежих · все игры", (30, False, 1))
        self.import_preset_combo.setToolTip(
            "Объём импорта из STRATZ.\n"
            "«команда» = только совместные игры (2+ игрока ростера, без соло-пабов).\n"
            "500 матчей команды обычно требуют всего 2–3 запроса STRATZ."
        )
        self.import_preset_combo.currentIndexChanged.connect(lambda _i: self._update_sync_button_text())

        self.sync_matches_btn = QPushButton("Загрузить 500 матчей")
        self.sync_matches_btn.setObjectName("PrimaryButton")
        self.sync_matches_btn.clicked.connect(self._on_sync_clicked)

        hdr.addLayout(title_col, 1)
        hdr.addWidget(self.mode_matches_btn)
        hdr.addWidget(self.mode_analytics_btn)
        hdr.addWidget(self.add_player_btn)
        hdr.addWidget(self.import_preset_combo)
        hdr.addWidget(self.sync_matches_btn)
        root.addLayout(hdr)
        self._update_sync_button_text()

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

        self.sample_filter = QComboBox()
        self.sample_filter.setMinimumWidth(138)
        for lbl, lim in (
            ("Все в БД", 2000),
            ("Последние 30", 30),
            ("Последние 50", 50),
            ("Последние 100", 100),
            ("Последние 200", 200),
            ("Последние 250", 250),
            ("Последние 500", 500),
            ("Последние 1000", 1000),
        ):
            self.sample_filter.addItem(lbl, lim)
        self.sample_filter.setToolTip(
            "Сколько последних матчей из локальной БД показывать в списке и в аналитике «Ошибки команды» (0 запросов STRATZ)"
        )
        self.sample_filter.currentIndexChanged.connect(self._reload_list_only)

        legend_lbl = QLabel("Линии (Топ/Мид/Бот): В+ стомп · В победа · Н ничья · П пораж. · П- разгром")
        legend_lbl.setObjectName("MutedLabel")

        flt.addWidget(QLabel("Игрок:"))
        flt.addWidget(self.player_filter)
        flt.addWidget(QLabel("Режим:"))
        flt.addWidget(self.mode_filter)
        flt.addWidget(QLabel("Выборка:"))
        flt.addWidget(self.sample_filter)
        flt.addStretch(1)
        flt.addWidget(legend_lbl)
        root.addLayout(flt)

        # Переключаемый стек: 0 = Разбор матчей (сплиттер), 1 = Аналитика ошибок команды
        self.mode_stack = QStackedWidget()

        # Основной сплиттер: слева список матчей, справа полноценный разбор (Противостояние 5v5 + График + Линии + Ошибки)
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
        self.mode_stack.addWidget(splitter)

        # --- Подвкладка 2: Аналитика ошибок команды и игроков ---
        self.analytics_scroll = QScrollArea()
        self.analytics_scroll.setWidgetResizable(True)
        self.analytics_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.analytics_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.mode_stack.addWidget(self.analytics_scroll)

        root.addWidget(self.mode_stack, 1)
        self._switch_subview(0)

    def _switch_subview(self, idx: int) -> None:
        self.mode_stack.setCurrentIndex(idx)
        for i, btn in enumerate((self.mode_matches_btn, self.mode_analytics_btn)):
            btn.setProperty("active", i == idx)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _open_add_player_dialog(self) -> None:
        dlg = TeamRosterDialog(self.db, prefill_slot=1, parent=self)
        dlg.exec()
        self.refresh_from_db()
        self.team_changed.emit()

    def _current_import_preset(self) -> tuple[int, bool, int]:
        data = self.import_preset_combo.currentData()
        if isinstance(data, (tuple, list)) and len(data) == 3:
            return int(data[0]), bool(data[1]), int(data[2])
        return 500, True, 2

    def _find_player_filter_idx(self, kind: str, sid: int = 0) -> int:
        for i in range(self.player_filter.count()):
            d = self.player_filter.itemData(i)
            if isinstance(d, (tuple, list)) and len(d) == 2 and d[0] == kind and int(d[1]) == int(sid):
                return i
        return -1

    def _on_sync_clicked(self) -> None:
        if self._cooldown_left > 0:
            return
        target_matches, team_only, min_players = self._current_import_preset()

        # Синхронизируем фильтр выборки с заказанным объёмом (например «30 матчей» сразу покажет последние 30,
        # при этом полная история в локальной БД не удаляется — её всегда можно вернуть через «Выборка: Все в БД»)
        self.sample_filter.blockSignals(True)
        s_idx = self.sample_filter.findData(target_matches)
        if s_idx >= 0:
            self.sample_filter.setCurrentIndex(s_idx)
        self.sample_filter.blockSignals(False)

        if team_only and min_players >= 5:
            p_idx = self._find_player_filter_idx("STACK5", 0)
            if p_idx >= 0:
                self.player_filter.blockSignals(True)
                self.player_filter.setCurrentIndex(p_idx)
                self.player_filter.blockSignals(False)
        elif not team_only:
            pf = self.player_filter.currentData() or ("ALL", 0)
            if pf[0] in ("PARTY", "STACK5"):
                p_idx = self._find_player_filter_idx("ALL", 0)
                if p_idx >= 0:
                    self.player_filter.blockSignals(True)
                    self.player_filter.setCurrentIndex(p_idx)
                    self.player_filter.blockSignals(False)

        self.refresh_from_db(rebuild_players=False)
        self._cooldown_left = self.COOLDOWN_SECONDS
        self._update_sync_button_text()
        self._cooldown_timer.start()
        self.request_sync_matches.emit(target_matches, team_only, min_players)

    def _tick_cooldown(self) -> None:
        self._cooldown_left = max(0, self._cooldown_left - 1)
        if self._cooldown_left <= 0:
            self._cooldown_timer.stop()
        self._update_sync_button_text()

    def _update_sync_button_text(self) -> None:
        target_matches, team_only, min_players = self._current_import_preset()
        if self._cooldown_left > 0:
            self.sync_matches_btn.setText(f"Пауза ({self._cooldown_left}с)")
            self.sync_matches_btn.setEnabled(False)
        else:
            self.sync_matches_btn.setText(f"Загрузить {target_matches} матчей")
            scope = "строго 5-стак" if (team_only and min_players >= 5) else ("только команда 2+" if team_only else "все игры игроков")
            est_calls = max(1, (target_matches + 199) // 200) if min_players < 5 else max(2, (target_matches + 69) // 70)
            self.sync_matches_btn.setToolTip(
                f"Импортировать до {target_matches} последних матчей ({scope}) — примерно ~{est_calls}–{est_calls + 2} запроса STRATZ."
            )
            self.sync_matches_btn.setEnabled(True)

    def set_busy(self, busy: bool) -> None:
        self.import_preset_combo.setEnabled(not busy)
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
        self.player_filter.addItem("Строго 5-стак (5 своих)", ("STACK5", 0))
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
        # Откладываем перерисовку на следующий тик цикла событий, чтобы не удалять C++ виджет внутри mousePressEvent
        QTimer.singleShot(0, self._rerender_current_match)

    def _rerender_current_match(self) -> None:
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

        # -------- 4. Блок «Разбор ошибок (Алгоритм v2) + Глубокий разбор (1 запрос)» --------
        lay.addWidget(self._make_mistakes_and_deep_card(match))

        self.detail_scroll.setWidget(container)

    def _make_mistakes_and_deep_card(self, match: TeamMatch) -> QFrame:
        deep_stats = self.db.get_match_deep_stats(match.match_id)
        report = analyze_match_detailed(match, deep_stats=deep_stats)

        card = QFrame()
        card.setObjectName("ItemChip")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        # Шапка блока + кнопка «Глубокий разбор (1 запрос)»
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        t_lbl = QLabel("Разбор ошибок матча (4 стадии)")
        t_lbl.setObjectName("StageTitle")
        hdr.addWidget(t_lbl)
        hdr.addStretch(1)

        if report.turning_point_min is not None:
            tp_btn = QPushButton(f"Перелом: {report.turning_point_label}")
            tp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tp_btn.setStyleSheet(
                "QPushButton { background-color: #29181b; color: #ff8b5c; border: 1px solid #6e3729; "
                "border-radius: 5px; padding: 3px 8px; font-size: 11px; font-weight: 700; }"
                "QPushButton:hover { border-color: #ff8b5c; }"
            )
            tp_btn.setToolTip("Нажмите, чтобы закрепить курсор графика на переломной минуте")
            tp_btn.clicked.connect(
                lambda _chk=False, m_idx=report.turning_point_min, g=self._active_graph: g.set_pinned_minute(m_idx)
            )
            hdr.addWidget(tp_btn)

        deep_btn = QPushButton("Глубокий разбор (в кэше)" if deep_stats else "Глубокий разбор (1 запрос)")
        deep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        deep_btn.setStyleSheet(
            "QPushButton { background-color: #162938; color: #58c4dc; border: 1px solid #2b5a73; "
            "border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background-color: #1d374b; }"
        )
        deep_btn.setToolTip("Загружает CS@10м, тайминги ключевых артефактов, варды и стаки за 1 запрос STRATZ")
        deep_btn.clicked.connect(lambda _chk=False, mid=match.match_id: self.request_sync_match_deep.emit(mid))
        hdr.addWidget(deep_btn)
        lay.addLayout(hdr)

        # Полоса 4 стадий: Драфт | Линии 0–10м | Мидгейм 10–25м | Лейт 25м+
        st_row = QHBoxLayout()
        st_row.setSpacing(6)
        status_palette = {
            "good": ("#133624", "#56e37a", "#256d46"),
            "neutral": ("#1a2433", "#cbd5e1", "#2c3d52"),
            "bad": ("#3b171b", "#ff7b7b", "#7d2c35"),
            "na": ("#141b24", "#64748b", "#222e3d"),
        }
        for st in report.stages:
            bg, fg, bd = status_palette.get(st.status, status_palette["na"])
            pill = QFrame()
            pill.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {bd}; border-radius: 6px;"
            )
            pl = QHBoxLayout(pill)
            pl.setContentsMargins(8, 4, 8, 4)
            pl.setSpacing(5)
            n_l = QLabel(st.name)
            n_l.setStyleSheet("border: none; color: #9fb1c7; font-size: 10.5px; font-weight: 600;")
            v_l = QLabel(st.summary)
            v_l.setStyleSheet(f"border: none; color: {fg}; font-size: 11px; font-weight: 800;")
            pl.addWidget(n_l)
            pl.addStretch(1)
            pl.addWidget(v_l)
            st_row.addWidget(pill, 1)
        lay.addLayout(st_row)

        # Список конкретных ошибок матча
        for mk in report.mistakes:
            m_row = QHBoxLayout()
            m_row.setSpacing(7)
            if mk.severity == "high":
                c_fg, c_bg = "#ff7b7b", "#38181d"
            elif mk.severity == "medium":
                c_fg, c_bg = "#f0b429", "#302510"
            else:
                c_fg, c_bg = "#56e37a", "#133022"
            cat_lbl = QLabel(mk.category)
            cat_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cat_lbl.setFixedWidth(72)
            cat_lbl.setStyleSheet(
                f"background-color: {c_bg}; color: {c_fg}; border-radius: 4px; "
                f"padding: 2px 5px; font-size: 10px; font-weight: 700;"
            )
            txt_lbl = QLabel(mk.text)
            txt_lbl.setWordWrap(True)
            txt_lbl.setStyleSheet("color: #dbe4f0; font-size: 11.5px;")
            m_row.addWidget(cat_lbl)
            m_row.addWidget(txt_lbl, 1)
            if mk.minute is not None:
                jump_btn = QPushButton(f"{mk.minute:02d}:00")
                jump_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                jump_btn.setFixedWidth(48)
                jump_btn.setStyleSheet(
                    "QPushButton { background-color: #16202c; color: #94a3b8; border: 1px solid #2b3c50; "
                    "border-radius: 4px; padding: 1px 4px; font-size: 10px; }"
                    "QPushButton:hover { color: #f0b429; border-color: #f0b429; }"
                )
                jump_btn.clicked.connect(
                    lambda _chk=False, m_idx=mk.minute, g=self._active_graph: g.set_pinned_minute(m_idx)
                )
                m_row.addWidget(jump_btn)
            lay.addLayout(m_row)

        # Если загружен Глубокий разбор — выводим таблицу CS@10м, таймингов, вардов и стаков наших игроков
        if deep_stats:
            sep = QFrame()
            sep.setFixedHeight(1)
            sep.setStyleSheet("background-color: #212e3f;")
            lay.addWidget(sep)

            d_hdr = QLabel("Глубокий срез наших игроков (CS@10м · Тайминги предметов · Обзор и стаки)")
            d_hdr.setStyleSheet("color: #58c4dc; font-size: 11px; font-weight: 700;")
            lay.addWidget(d_hdr)

            for p in match.players[:5]:
                ds = deep_stats.get(p.steam_account_id)
                if not ds:
                    continue
                t_parts = [f"{t['name']} {t['minute']}м" for t in (ds.get("timings") or [])[:4]]
                t_str = ", ".join(t_parts) if t_parts else "—"
                line_txt = (
                    f"<b style='color:#f0f4f8;'>{p.alias_name}</b> "
                    f"<span style='color:#8798b0;'>({p.hero_name})</span> · "
                    f"CS@10м: <b style='color:#f0b429;'>{ds.get('cs10', 0)}</b> · "
                    f"Стаки: <b>{ds.get('stacks', 0)}</b> · "
                    f"Obs/Sen/Дев: <b>{ds.get('obs_wards', 0)}/{ds.get('sen_wards', 0)}/{ds.get('dewards', 0)}</b> · "
                    f"Тайминги: <span style='color:#58c4dc;'>{t_str}</span>"
                )
                dl = QLabel(line_txt)
                dl.setTextFormat(Qt.TextFormat.RichText)
                dl.setWordWrap(True)
                dl.setStyleSheet("font-size: 11px; color: #cbd5e1;")
                lay.addWidget(dl)

        return card

    def _render_team_analytics(self, matches: list[TeamMatch]) -> None:
        wrapper = QWidget()
        w_lay = QVBoxLayout(wrapper)
        w_lay.setContentsMargins(2, 4, 4, 10)
        w_lay.setSpacing(12)

        if not matches:
            empty = QLabel("Нет матчей для аналитики. Загрузите матчи команды кнопкой сверху.")
            empty.setObjectName("MutedLabel")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w_lay.addWidget(empty)
            self.analytics_scroll.setWidget(wrapper)
            return

        an = compute_team_error_analytics(matches)

        # 1. Верхние KPI аналитики ошибок
        kpi = QGridLayout()
        kpi.setSpacing(10)
        c1 = StatCard("Винрейт выборки", f"{an.win_rate:.1f}%", f"{an.wins}В – {an.losses}П ({an.total_matches} игр)")
        c2 = StatCard(
            "Винрейт 5-стака",
            f"{an.five_stack_wr:.1f}%" if an.five_stack_matches else "—",
            f"5 игроков: {an.five_stack_matches} игр · Пати 2–4: {an.party_small_matches} ({an.party_small_wr:.0f}%)",
        )
        throw_pct = round(an.throw_count / max(1, an.losses) * 100.0) if an.losses else 0
        c3 = StatCard("Сливы перевеса (Throw)", f"{an.throw_count} ({throw_pct}%)", f"Камбэков команды: {an.comeback_count}")
        c4 = StatCard(
            "Урон по вышкам (Поб / Пор)",
            f"{an.avg_tower_dmg_wins // 1000}k vs {an.avg_tower_dmg_losses // 1000}k",
            f"Победы: {an.avg_tower_dmg_wins:,} · Поражения: {an.avg_tower_dmg_losses:,}".replace(",", " "),
        )
        c1.set_data(f"{an.win_rate:.1f}%", f"{an.wins}В – {an.losses}П ({an.total_matches} игр)", "#56e37a" if an.win_rate >= 50 else "#ff7b7b")
        c2.set_data(
            f"{an.five_stack_wr:.1f}%" if an.five_stack_matches else "—",
            f"5-стак: {an.five_stack_matches} игр · Пати 2–4: {an.party_small_matches} ({an.party_small_wr:.0f}%)",
            "#58c4dc",
        )
        c3.set_data(f"{an.throw_count} ({throw_pct}%)", f"Из {an.losses} поражений · Камбэков: {an.comeback_count}", "#ff6b6b" if an.throw_count else "#56e37a")
        c4.set_data(
            f"{an.avg_tower_dmg_wins / 1000.0:.1f}k vs {an.avg_tower_dmg_losses / 1000.0:.1f}k",
            "Средний урон команды по строениям",
            "#f0b429",
        )
        kpi.addWidget(c1, 0, 0)
        kpi.addWidget(c2, 0, 1)
        kpi.addWidget(c3, 0, 2)
        kpi.addWidget(c4, 0, 3)
        w_lay.addLayout(kpi)

        # 2. Средний ряд: Куда уходят поражения (слева) + Профиль ошибок 5 игроков (справа)
        mid = QHBoxLayout()
        mid.setSpacing(12)

        loss_card = QFrame()
        loss_card.setObjectName("Card")
        ll = QVBoxLayout(loss_card)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)
        lt = QLabel(f"Куда уходят поражения ({an.losses})")
        lt.setObjectName("SectionTitle")
        ll.addWidget(lt)

        if an.loss_reasons:
            for tag, cnt, pct in an.loss_reasons:
                col = VERDICT_COLORS.get(tag, "#ff7b7b")
                rh = QHBoxLayout()
                rl = QLabel(tag)
                rl.setStyleSheet(f"color: {col}; font-size: 12px; font-weight: 700;")
                rv = QLabel(f"{cnt} игр ({pct:.0f}%)")
                rv.setStyleSheet("color: #cbd5e1; font-size: 11.5px; font-weight: 600;")
                rh.addWidget(rl)
                rh.addStretch(1)
                rh.addWidget(rv)
                ll.addLayout(rh)

                pb = QProgressBar()
                pb.setRange(0, 100)
                pb.setValue(int(round(pct)))
                pb.setTextVisible(False)
                pb.setFixedHeight(7)
                pb.setStyleSheet(
                    f"QProgressBar {{ background-color: #10161f; border: 1px solid #202c3d; border-radius: 3px; }}"
                    f"QProgressBar::chunk {{ background-color: {col}; border-radius: 3px; }}"
                )
                ll.addWidget(pb)
        else:
            no_l = QLabel("Поражений в выборке нет!")
            no_l.setObjectName("MutedLabel")
            ll.addWidget(no_l)

        if an.duo_stats:
            sep = QFrame()
            sep.setFixedHeight(1)
            sep.setStyleSheet("background-color: #202c3d; margin-top: 6px;")
            ll.addWidget(sep)
            dt = QLabel("Связки игроков (Дуо WR)")
            dt.setStyleSheet("color: #58c4dc; font-size: 12px; font-weight: 700; margin-top: 4px;")
            ll.addWidget(dt)
            for pair_name, pmc, pwr in an.duo_stats:
                dr = QHBoxLayout()
                dl1 = QLabel(pair_name)
                dl1.setStyleSheet("color: #e2e8f0; font-size: 11.5px;")
                pcol = "#56e37a" if pwr >= 55.0 else ("#ff7b7b" if pwr < 45.0 else "#f0b429")
                dl2 = QLabel(f"{pwr:.0f}% ({pmc} игр)")
                dl2.setStyleSheet(f"color: {pcol}; font-size: 11.5px; font-weight: 700;")
                dr.addWidget(dl1)
                dr.addStretch(1)
                dr.addWidget(dl2)
                ll.addLayout(dr)
        ll.addStretch(1)

        # Таблица личных профилей ошибок игроков (с учётом позиций)
        prof_card = QFrame()
        prof_card.setObjectName("Card")
        pl = QVBoxLayout(prof_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)
        pt_row = QHBoxLayout()
        pt = QLabel("Точки роста каждого игрока команды")
        pt.setObjectName("SectionTitle")
        pt_hint = QLabel("Клик по игроку → тир-лист ошибок и ориентиры роли")
        pt_hint.setObjectName("MutedLabel")
        pt_row.addWidget(pt)
        pt_row.addStretch(1)
        pt_row.addWidget(pt_hint)
        pl.addLayout(pt_row)

        ptable = QTableWidget(len(an.player_profiles), 8)
        ptable.setHorizontalHeaderLabels(["Игрок", "Роль", "Игры", "WR %", "IMP", "Смерти", "KP %", "Главная точка роста"])
        ptable.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        ptable.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        ptable.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        ptable.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ptable.setAlternatingRowColors(True)
        ptable.verticalHeader().setVisible(False)
        ptable.verticalHeader().setDefaultSectionSize(34)
        ph = ptable.horizontalHeader()
        ph.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        ph.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        for col_i in range(2, 7):
            ph.setSectionResizeMode(col_i, QHeaderView.ResizeMode.ResizeToContents)
        ph.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)

        for r_i, prof in enumerate(an.player_profiles):
            nm_it = QTableWidgetItem(prof.player_name)
            nm_it.setData(Qt.ItemDataRole.UserRole, prof.steam_account_id)
            nm_it.setToolTip(prof.summary_reason)
            ptable.setItem(r_i, 0, nm_it)

            role_it = QTableWidgetItem(prof.main_role_label)
            role_it.setForeground(QColor("#7dd3fc"))
            role_it.setToolTip(prof.summary_reason)
            ptable.setItem(r_i, 1, role_it)

            ptable.setItem(r_i, 2, QTableWidgetItem(str(prof.matches)))
            wr_it = QTableWidgetItem(f"{prof.win_rate:.0f}%")
            wr_it.setForeground(QColor("#56e37a" if prof.win_rate >= 52 else ("#ff7b7b" if prof.win_rate < 46 else "#f0b429")))
            ptable.setItem(r_i, 3, wr_it)

            imp_it = QTableWidgetItem(f"{prof.avg_imp:+.1f}")
            imp_it.setForeground(QColor("#56e37a" if prof.avg_imp >= 0 else "#ff7b7b"))
            ptable.setItem(r_i, 4, imp_it)

            # Подсветка смертей зависит от позиции игрока (для саппортов порог выше!)
            is_sup = prof.main_position in ("POSITION_4", "POSITION_5")
            d_bad = 11.0 if is_sup else 7.5
            d_it = QTableWidgetItem(f"{prof.avg_deaths:.1f}")
            d_it.setForeground(QColor("#ff7b7b" if prof.avg_deaths >= d_bad else "#cbd5e1"))
            d_it.setToolTip(f"{prof.avg_deaths_per_min:.2f} см/мин (роль: {prof.main_role_label})")
            ptable.setItem(r_i, 5, d_it)

            kp_it = QTableWidgetItem(f"{prof.avg_kp_pct:.0f}%")
            ptable.setItem(r_i, 6, kp_it)

            mk_it = QTableWidgetItem(prof.top_mistake)
            mk_it.setToolTip(prof.summary_reason)
            if prof.top_mistake == "Стабильная игра":
                mk_it.setForeground(QColor("#56e37a"))
            elif prof.top_mistake.startswith("[S]"):
                mk_it.setForeground(QColor("#ff7b7b"))
            else:
                mk_it.setForeground(QColor("#f0b429"))
            ptable.setItem(r_i, 7, mk_it)

        ptable.setMinimumHeight(210)
        pl.addWidget(ptable, 1)

        mid.addWidget(loss_card, 10)
        mid.addWidget(prof_card, 15)
        w_lay.addLayout(mid)

        # 2.5. Интерактивная карточка: Подробный разбор выбранного игрока (ориентиры роли + тир-лист ошибок S/A/B/C)
        self._analytics_profiles_by_sid: dict[int, PlayerErrorProfile] = {
            p.steam_account_id: p for p in an.player_profiles
        }
        self._player_detail_card = QFrame()
        self._player_detail_card.setObjectName("Card")
        self._player_detail_layout = QVBoxLayout(self._player_detail_card)
        self._player_detail_layout.setContentsMargins(14, 12, 14, 14)
        self._player_detail_layout.setSpacing(10)

        def _on_analytics_player_clicked(row_idx: int, _col_idx: int) -> None:
            it0 = ptable.item(row_idx, 0)
            if it0 is not None:
                sid_val = int(it0.data(Qt.ItemDataRole.UserRole) or 0)
                if sid_val in self._analytics_profiles_by_sid:
                    self._render_player_growth_detail(self._analytics_profiles_by_sid[sid_val])

        ptable.cellClicked.connect(_on_analytics_player_clicked)
        if an.player_profiles:
            ptable.selectRow(0)
            self._render_player_growth_detail(an.player_profiles[0])
            w_lay.addWidget(self._player_detail_card)

        # 3. Блок: Линии (Easy / Mid / Hard с учётом Radiant/Dire) + Проверка факторов побед/поражений
        hyp = run_team_hypothesis_tests(matches)

        if hyp.lane_summary:
            lanes_card = QFrame()
            lanes_card.setObjectName("Card")
            lc_lay = QVBoxLayout(lanes_card)
            lc_lay.setContentsMargins(14, 12, 14, 12)
            lc_lay.setSpacing(8)

            lh = QHBoxLayout()
            lt_lbl = QLabel("Статистика линий команды (с учётом стороны Radiant / Dire)")
            lt_lbl.setObjectName("SectionTitle")
            ls_lbl = QLabel("Easy Lane = Pos 1 + 5 · Mid Lane = Pos 2 · Hard Lane = Pos 3 + 4")
            ls_lbl.setObjectName("MutedLabel")
            lh.addWidget(lt_lbl)
            lh.addStretch(1)
            lh.addWidget(ls_lbl)
            lc_lay.addLayout(lh)

            l_row = QHBoxLayout()
            l_row.setSpacing(10)
            for ls in hyp.lane_summary:
                box = QFrame()
                box.setObjectName("ItemChip")
                bl = QVBoxLayout(box)
                bl.setContentsMargins(12, 9, 12, 9)
                bl.setSpacing(4)

                top_l = QHBoxLayout()
                nm_l = QLabel(ls.lane_label)
                nm_l.setStyleSheet("color: #f0f4f8; font-size: 12px; font-weight: 700; border: none;")
                pct_col = "#56e37a" if ls.lane_win_pct >= 50 else ("#ff7b7b" if ls.lane_win_pct < 35 else "#f0b429")
                pct_l = QLabel(f"{ls.lane_win_pct:.0f}% побед линии")
                pct_l.setStyleSheet(f"color: {pct_col}; font-size: 11.5px; font-weight: 800; border: none;")
                top_l.addWidget(nm_l)
                top_l.addStretch(1)
                top_l.addWidget(pct_l)
                bl.addLayout(top_l)

                rec_l = QLabel(
                    f"Линия: {ls.lane_won}В – {ls.lane_tied}Н – {ls.lane_lost}П  (всего {ls.games} игр)"
                )
                rec_l.setStyleSheet("color: #94a3b8; font-size: 11px; border: none;")
                bl.addWidget(rec_l)

                wr_parts: list[str] = []
                if ls.match_wr_when_won is not None:
                    wr_parts.append(f"Выиграли линию → WR матча {ls.match_wr_when_won:.0f}%")
                if ls.match_wr_when_lost is not None:
                    wr_parts.append(f"Проиграли → {ls.match_wr_when_lost:.0f}%")
                if wr_parts:
                    imp_l = QLabel(" · ".join(wr_parts))
                    imp_l.setWordWrap(True)
                    imp_l.setStyleSheet("color: #dbe4f0; font-size: 11px; font-weight: 600; border: none;")
                    bl.addWidget(imp_l)

                l_row.addWidget(box, 1)
            lc_lay.addLayout(l_row)
            w_lay.addWidget(lanes_card)

        hyp_card = QFrame()
        hyp_card.setObjectName("Card")
        hl = QVBoxLayout(hyp_card)
        hl.setContentsMargins(14, 12, 14, 14)
        hl.setSpacing(10)

        h_hdr = QHBoxLayout()
        h_title = QLabel("Что реально влияет на победы и поражения")
        h_title.setObjectName("SectionTitle")
        h_meta = QLabel(f"Выборка: {hyp.sample_matches} игр ({hyp.wins}В – {hyp.losses}П)")
        h_meta.setObjectName("MutedLabel")
        h_hdr.addWidget(h_title)
        h_hdr.addStretch(1)
        h_hdr.addWidget(h_meta)
        hl.addLayout(h_hdr)

        head_col = "#56e37a" if hyp.significant_count > 0 else ("#f0b429" if hyp.nominal_count > 0 else "#94a3b8")
        h_summary = QLabel(hyp.headline)
        h_summary.setWordWrap(True)
        h_summary.setStyleSheet(f"color: {head_col}; font-size: 12.5px; font-weight: 700;")
        hl.addWidget(h_summary)

        # User-Friendly карточки главных выводов простым языком
        if hyp.takeaways:
            tk_row = QHBoxLayout()
            tk_row.setSpacing(10)
            for lvl, t_head, t_body in hyp.takeaways:
                if lvl == "danger":
                    bg, bdr, fg = "#2a1419", "#7d2833", "#ff7b7b"
                elif lvl == "good":
                    bg, bdr, fg = "#12291c", "#24663c", "#56e37a"
                elif lvl == "warn":
                    bg, bdr, fg = "#261f10", "#6b501d", "#f0b429"
                else:
                    bg, bdr, fg = "#131b26", "#263549", "#94a3b8"
                t_box = QFrame()
                t_box.setStyleSheet(
                    f"QFrame {{ background-color: {bg}; border: 1px solid {bdr}; border-radius: 8px; }}"
                )
                tl = QVBoxLayout(t_box)
                tl.setContentsMargins(12, 9, 12, 9)
                tl.setSpacing(4)
                th = QLabel(t_head)
                th.setWordWrap(True)
                th.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: 800; border: none;")
                tb = QLabel(t_body)
                tb.setWordWrap(True)
                tb.setStyleSheet("color: #dbe4f0; font-size: 11px; border: none;")
                tl.addWidget(th)
                tl.addWidget(tb)
                tl.addStretch(1)
                tk_row.addWidget(t_box, 1)
            hl.addLayout(tk_row)

        if hyp.rows:
            htable = QTableWidget(len(hyp.rows), 6)
            htable.setHorizontalHeaderLabels(
                ["Что проверяем", "Когда фактор есть / Поб.", "Без фактора / Пор.", "Влияние", "Уверенность (p / q)", "Вердикт"]
            )
            htable.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            htable.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            htable.setAlternatingRowColors(True)
            htable.verticalHeader().setVisible(False)
            htable.verticalHeader().setDefaultSectionSize(31)
            hh = htable.horizontalHeader()
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            for ci in range(1, 5):
                hh.setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

            for r_i, row in enumerate(hyp.rows):
                tip = (
                    f"{row.plain_explanation}\n"
                    f"Статистический тест: {row.test_type} · p-value = {row.p_value:.4f} · "
                    f"q-value (Benjamini–Hochberg FDR) = {row.q_value:.4f} · n = {row.sample_size}"
                )
                f_it = QTableWidgetItem(row.factor_name)
                f_it.setToolTip(tip)
                if row.status == "significant":
                    f_it.setForeground(QColor("#f8fafc"))
                elif row.status == "nominal":
                    f_it.setForeground(QColor("#fde68a"))
                else:
                    f_it.setForeground(QColor("#94a3b8"))
                htable.setItem(r_i, 0, f_it)

                ga = QTableWidgetItem(row.group_a_label)
                ga.setToolTip(tip)
                htable.setItem(r_i, 1, ga)

                gb = QTableWidgetItem(row.group_b_label)
                gb.setToolTip(tip)
                htable.setItem(r_i, 2, gb)

                ef_it = QTableWidgetItem(row.effect_label)
                ef_it.setToolTip(tip)
                if row.test_type == "Fisher Exact":
                    ef_col = "#ff6b6b" if row.effect_value <= -20 else ("#56e37a" if row.effect_value >= 20 else "#cbd5e1")
                else:
                    ef_col = "#56e37a" if row.effect_value >= 0.35 else ("#ff6b6b" if row.effect_value <= -0.35 else "#cbd5e1")
                ef_it.setForeground(QColor(ef_col))
                htable.setItem(r_i, 3, ef_it)

                conf_txt = f"{row.confidence_pct}%  (p={row.p_value:.3f}, q={row.q_value:.3f})"
                pq_it = QTableWidgetItem(conf_txt)
                pq_it.setToolTip(tip)
                pq_it.setForeground(
                    QColor("#56e37a" if row.status == "significant" else ("#f0b429" if row.status == "nominal" else "#64748b"))
                )
                htable.setItem(r_i, 4, pq_it)

                v_it = QTableWidgetItem(row.verdict_text)
                v_it.setToolTip(tip)
                v_it.setForeground(
                    QColor("#56e37a" if row.status == "significant" else ("#f0b429" if row.status == "nominal" else "#64748b"))
                )
                htable.setItem(r_i, 5, v_it)

            table_h = min(580, 38 + 31 * len(hyp.rows) + 8)
            htable.setMinimumHeight(table_h)
            htable.setMaximumHeight(table_h)
            hl.addWidget(htable)

        w_lay.addWidget(hyp_card)
        w_lay.addStretch(1)

        self.analytics_scroll.setWidget(wrapper)

    def _render_player_growth_detail(self, prof: PlayerErrorProfile) -> None:
        """Рендерит детальный разбор выбранного игрока: метрики vs норма позиции + персональный тир-лист ошибок (S/A/B/C)."""
        lay = self._player_detail_layout
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                sub = item.layout()
                while sub.count():
                    si = sub.takeAt(0)
                    sw = si.widget()
                    if sw is not None:
                        sw.hide()
                        sw.setParent(None)
                        sw.deleteLater()

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title = QLabel(f"Разбор игрока: {prof.player_name}  ·  {prof.main_role_label}")
        title.setObjectName("SectionTitle")
        sub = QLabel(
            f"{prof.matches} игр ({prof.wins}В – {prof.matches - prof.wins}П · WR {prof.win_rate:.1f}%) · "
            "Нормы и пороги учитывают реальную позицию игрока в каждом матче"
        )
        sub.setObjectName("MutedLabel")
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(sub)
        lay.addLayout(hdr)

        # Строка 1: Ролевые ориентиры (метрики игрока vs норма позиции и визави)
        if prof.metric_comparisons:
            mc_row = QHBoxLayout()
            mc_row.setSpacing(8)
            for mc in prof.metric_comparisons:
                chip = QFrame()
                chip.setObjectName("ItemChip")
                cl = QVBoxLayout(chip)
                cl.setContentsMargins(10, 7, 10, 7)
                cl.setSpacing(2)

                lb = QLabel(mc.label)
                lb.setStyleSheet("color: #8798b0; font-size: 11px; font-weight: 600; border: none;")
                val_col = "#56e37a" if mc.status == "good" else ("#ff7b7b" if mc.status == "bad" else "#f0f4f8")
                vl = QLabel(mc.player_value)
                vl.setStyleSheet(f"color: {val_col}; font-size: 15px; font-weight: 800; border: none;")
                bm = QLabel(mc.benchmark_text)
                bm.setStyleSheet("color: #94a3b8; font-size: 10.5px; border: none;")
                cl.addWidget(lb)
                cl.addWidget(vl)
                cl.addWidget(bm)
                mc_row.addWidget(chip, 1)
            lay.addLayout(mc_row)

        # Строка 2: Тир-лист самых частых ошибок игрока (S / A / B / C)
        tl_hdr = QLabel("Тир-лист самых частых ошибок и точек роста (от главных к второстепенным)")
        tl_hdr.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 700; margin-top: 2px;")
        lay.addWidget(tl_hdr)

        if not prof.error_tier_list:
            ok_lbl = QLabel(f"Системных провалов для роли {prof.main_role_label} не выявлено — ровная стабильная игра.")
            ok_lbl.setStyleSheet("color: #56e37a; font-size: 12px; font-weight: 600;")
            lay.addWidget(ok_lbl)
            return

        tier_palette = {
            "S": ("#dc3545", "#2d1216", "#ff8b8b"),
            "A": ("#f59e0b", "#2d210d", "#fbbf24"),
            "B": ("#38bdf8", "#0f2536", "#7dd3fc"),
            "C": ("#64748b", "#17202c", "#94a3b8"),
        }

        for ti in prof.error_tier_list:
            bdr_col, bg_col, txt_col = tier_palette.get(ti.tier, tier_palette["C"])
            row_box = QFrame()
            row_box.setStyleSheet(
                f"QFrame {{ background-color: #121923; border: 1px solid #222e3e; "
                f"border-left: 3px solid {bdr_col}; border-radius: 6px; }}"
            )
            rl = QHBoxLayout(row_box)
            rl.setContentsMargins(10, 7, 12, 7)
            rl.setSpacing(10)

            badge = QLabel(ti.tier)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(28, 28)
            badge.setStyleSheet(
                f"background-color: {bg_col}; color: {txt_col}; border: 1px solid {bdr_col}; "
                "border-radius: 6px; font-size: 13px; font-weight: 800;"
            )
            rl.addWidget(badge)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            top_line = QHBoxLayout()
            top_line.setSpacing(8)
            cat_lbl = QLabel(ti.category)
            cat_lbl.setStyleSheet("color: #f0f4f8; font-size: 12.5px; font-weight: 700; border: none;")
            freq_lbl = QLabel(f"{ti.rate_pct:.0f}% игр ({ti.count} из {ti.eligible_matches})")
            freq_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600; border: none;")
            top_line.addWidget(cat_lbl)
            top_line.addWidget(freq_lbl)

            if ti.delta_wr is not None and ti.wr_with_error is not None and ti.wr_without_error is not None:
                d_col = "#ff7b7b" if ti.delta_wr <= -15 else ("#f0b429" if ti.delta_wr <= -5 else "#94a3b8")
                wr_lbl = QLabel(
                    f"Винрейт: {ti.wr_without_error:.0f}% → {ti.wr_with_error:.0f}% ({ti.delta_wr:+.0f}%)"
                )
                wr_lbl.setStyleSheet(f"color: {d_col}; font-size: 11px; font-weight: 700; border: none;")
                top_line.addWidget(wr_lbl)
            top_line.addStretch(1)
            info_col.addLayout(top_line)

            ev_lbl = QLabel(ti.evidence_text)
            ev_lbl.setWordWrap(True)
            ev_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; border: none;")
            info_col.addWidget(ev_lbl)

            rl.addLayout(info_col, 1)
            lay.addWidget(row_box)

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
        sample_limit = int(self.sample_filter.currentData() or 2000)

        matches = self.db.get_team_matches(
            steam_account_id=sid if kind == "PLAYER" else None,
            party_only=(kind == "PARTY"),
            min_team_players=5 if kind == "STACK5" else (2 if kind == "PARTY" else 1),
            game_mode=mode_code,
            limit=sample_limit,
        )
        self._matches_by_id = {m.match_id: m for m in matches}

        total_in_db = self.db.count_team_matches()
        wins = sum(1 for m in matches if m.is_victory)
        wr = (wins / len(matches) * 100.0) if matches else 0.0
        party_cnt = sum(1 for m in matches if len(m.players) >= 2)
        last_ts = self.db.get_meta("last_sync_matches", "")
        shown_txt = (
            f"Показано: {len(matches)} (в БД: {total_in_db})"
            if len(matches) < total_in_db
            else f"Матчей в БД: {len(matches)}"
        )
        self.summary_lbl.setText(
            f"{shown_txt} · Побед: {wins} ({wr:.1f}%) · Пати: {party_cnt} · "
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
            self._render_team_analytics([])
            return

        self._render_team_analytics(matches)

        if self._selected_match_id not in self._matches_by_id:
            self._selected_match_id = matches[0].match_id
            self._selected_player_sid = None
            self.table.blockSignals(True)
            self.table.selectRow(0)
            self.table.blockSignals(False)
        self._render_match_detail(self._matches_by_id.get(self._selected_match_id))
