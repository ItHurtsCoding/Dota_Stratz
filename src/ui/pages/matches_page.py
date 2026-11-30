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
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache
from src.ui.pages.team_page import TeamRosterDialog

LANE_LABELS: dict[str, tuple[str, str, str]] = {
    # code -> (short_table, full_ru, color_hex)
    "STOMP": ("++", "Стомп", "#2ea043"),
    "WIN": ("+", "Выигр.", "#56e37a"),
    "TIE": ("=", "Ничья", "#8fa4be"),
    "LOSS": ("-", "Проигр.", "#e06c60"),
    "STOMPED": ("--", "Стомп врага", "#d94136"),
    "UNKNOWN": ("?", "Нет данных", "#607085"),
}

POS_SHORT: dict[str, str] = {
    "POSITION_1": "Pos 1",
    "POSITION_2": "Pos 2",
    "POSITION_3": "Pos 3",
    "POSITION_4": "Pos 4",
    "POSITION_5": "Pos 5",
}

AWARD_LABELS: dict[str, str] = {
    "MVP": "MVP",
    "TOP_CORE": "TOP CORE",
    "TOP_SUPPORT": "TOP SUP",
}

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
        return f"{val / 1000.0:+.1f}k"
    return f"{val:+d}"


class MatchesPage(QWidget):
    """Вкладка 4: Проанализированные матчи STRATZ для нашей команды (пик vs линии vs импакт)."""

    request_sync_matches = Signal()
    team_changed = Signal()

    COOLDOWN_SECONDS = 15

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._matches_by_id: dict[int, TeamMatch] = {}
        self._selected_match_id: int | None = None
        self._cooldown_left = 0
        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setInterval(1000)
        self._cooldown_timer.timeout.connect(self._tick_cooldown)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)

        # Верхний заголовок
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

        # Панель фильтров (только локальная SQLite — 0 квот)
        flt = QHBoxLayout()
        flt.setSpacing(10)

        self.player_filter = QComboBox()
        self.player_filter.setMinimumWidth(210)
        self.player_filter.currentIndexChanged.connect(self._reload_list_only)

        self.mode_filter = QComboBox()
        self.mode_filter.addItem("Все режимы", "ALL")
        for gm in GAME_MODES:
            self.mode_filter.addItem(gm.label, gm.code)
        self.mode_filter.currentIndexChanged.connect(self._reload_list_only)

        self.sync_hint_lbl = QLabel("Обновляется только вручную по кнопке — квота STRATZ не тратится впустую")
        self.sync_hint_lbl.setObjectName("MutedLabel")

        flt.addWidget(QLabel("Фильтр:"))
        flt.addWidget(self.player_filter)
        flt.addWidget(QLabel("Режим:"))
        flt.addWidget(self.mode_filter)
        flt.addStretch(1)
        flt.addWidget(self.sync_hint_lbl)
        root.addLayout(flt)

        # Сплиттер: слева список матчей, справа глубокий разбор выбранного матча
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- Левая таблица матчей ---
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Итог", "Наши игроки", "Вердикт", "Линии (Т/М/Б)", "Длит."])
        self.table.setIconSize(HERO_ICON_SIZE)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)

        th = self.table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._on_match_selected)

        # --- Правая панель: разбор выбранного матча ---
        detail_panel = QFrame()
        detail_panel.setObjectName("Card")
        detail_panel.setMinimumWidth(520)
        d_lay = QVBoxLayout(detail_panel)
        d_lay.setContentsMargins(14, 12, 14, 12)
        d_lay.setSpacing(10)

        # Шапка вердикта
        self.verdict_title_lbl = QLabel("Выберите матч слева")
        self.verdict_title_lbl.setStyleSheet(
            'font-family: "Exo 2", "Manrope", sans-serif; font-size: 17px; font-weight: 700; color: #f0f4f8;'
        )
        self.match_meta_lbl = QLabel("Нажмите «Загрузить матчи», чтобы получить свежий разбор из STRATZ")
        self.match_meta_lbl.setObjectName("MutedLabel")
        self.verdict_reason_lbl = QLabel("")
        self.verdict_reason_lbl.setStyleSheet("color: #c5d2e2; font-size: 12px; font-weight: 600;")

        d_lay.addWidget(self.verdict_title_lbl)
        d_lay.addWidget(self.match_meta_lbl)
        d_lay.addWidget(self.verdict_reason_lbl)

        # 3 диагностические карточки: Пик (Драфт) | Линии (Т/М/Б) | Нетворс команды
        diag_row = QHBoxLayout()
        diag_row.setSpacing(8)

        self.draft_card = self._make_diag_card("Драфт (Пик STRATZ)")
        self.lanes_card = self._make_diag_card("Линии (Топ / Мид / Бот)")
        self.nw_card = self._make_diag_card("Нетворс команды")

        diag_row.addWidget(self.draft_card["frame"], 1)
        diag_row.addWidget(self.lanes_card["frame"], 2)
        diag_row.addWidget(self.nw_card["frame"], 1)
        d_lay.addLayout(diag_row)

        # Заголовок секции игроков команды
        players_hdr = QLabel("Показатели игроков нашей команды")
        players_hdr.setObjectName("StageTitle")
        d_lay.addWidget(players_hdr)

        # Скролл-список карточек игроков команды в этом матче
        self.players_scroll = QScrollArea()
        self.players_scroll.setWidgetResizable(True)
        d_lay.addWidget(self.players_scroll, 1)

        splitter.addWidget(self.table)
        splitter.addWidget(detail_panel)
        splitter.setSizes([540, 600])
        root.addWidget(splitter, 1)

    def _make_diag_card(self, title: str) -> dict[str, object]:
        frame = QFrame()
        frame.setObjectName("ItemChip")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(3)
        t = QLabel(title)
        t.setObjectName("MutedLabel")
        v = QLabel("—")
        v.setStyleSheet('font-family: "Exo 2", "Manrope", sans-serif; font-size: 15px; font-weight: 700; color: #ffffff;')
        s = QLabel("")
        s.setObjectName("MutedLabel")
        lay.addWidget(t)
        lay.addWidget(v)
        lay.addWidget(s)
        return {"frame": frame, "value": v, "sub": s}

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
            self._render_match_detail(self._matches_by_id.get(self._selected_match_id))

    def _make_player_card(self, p: TeamMatchPlayer) -> QFrame:
        card = QFrame()
        card.setObjectName("ItemChip")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        # Строка 1: Герой + Алиас + Позиция + Award + IMP
        top = QHBoxLayout()
        top.setSpacing(8)

        hero_img = QLabel()
        hero_img.setFixedSize(48, 28)
        hero_img.setScaledContents(True)
        h_path = self.icons.assets.get_hero_icon_path(p.hero_internal_name)
        if h_path:
            hero_img.setPixmap(QPixmap(str(h_path)))

        name_col = QVBoxLayout()
        name_col.setSpacing(1)
        pos_txt = POS_SHORT.get(p.position, "")
        alias_lbl = QLabel(f"{p.alias_name}  ·  {p.hero_name}")
        alias_lbl.setStyleSheet("font-weight: 700; font-size: 13px; color: #f0f4f8;")
        sub_parts = [x for x in (p.persona_name, pos_txt) if x]
        sub_lbl = QLabel(" · ".join(sub_parts))
        sub_lbl.setStyleSheet("font-size: 11px; color: rgba(230, 237, 243, 0.55);")
        name_col.addWidget(alias_lbl)
        name_col.addWidget(sub_lbl)

        top.addWidget(hero_img, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addLayout(name_col, 1)

        award_txt = AWARD_LABELS.get(p.award, "")
        if award_txt:
            aw_lbl = QLabel(award_txt)
            aw_lbl.setFixedHeight(24)
            aw_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            aw_lbl.setStyleSheet(
                "background-color: #2f2814; color: #f0b429; border: 1px solid #f0b429; "
                "border-radius: 4px; padding: 0px 7px; font-size: 11px; font-weight: 700;"
            )
            top.addWidget(aw_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        imp_bg = "#173323" if p.imp >= 5 else ("#351a1d" if p.imp <= -5 else "#1f2a38")
        imp_fg = "#56e37a" if p.imp >= 5 else ("#ff7b7b" if p.imp <= -5 else "#c5d2e2")
        imp_lbl = QLabel(f"IMP {p.imp:+d}")
        imp_lbl.setFixedHeight(24)
        imp_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        imp_lbl.setStyleSheet(
            f'font-family: "Exo 2", "Manrope", sans-serif; background-color: {imp_bg}; color: {imp_fg}; '
            f"border-radius: 5px; padding: 0px 8px; font-size: 12px; font-weight: 700;"
        )
        top.addWidget(imp_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(top)

        # Строка 2: Ключевые статы (KDA, Нетворс/GPM, Крипы, Урон по героям/вышкам)
        stats_lbl = QLabel(
            f"K/D/A: {p.kills}/{p.deaths}/{p.assists}   ·   "
            f"NW: {_fmt_k(p.networth)} ({p.gpm} GPM / {p.xpm} XPM)   ·   "
            f"Крипы: {p.last_hits}/{p.denies}   ·   "
            f"Урон: {_fmt_k(p.hero_damage)} (Вышки: {_fmt_k(p.tower_damage)})"
        )
        stats_lbl.setStyleSheet("color: #a9bad0; font-size: 12px;")
        stats_lbl.setWordWrap(True)
        lay.addWidget(stats_lbl)

        # Строка 3: Иконки предметов (6 слотов)
        if p.item_internal_names:
            items_row = QHBoxLayout()
            items_row.setSpacing(5)
            for iname in p.item_internal_names[:6]:
                ilbl = QLabel()
                ilbl.setFixedSize(34, 24)
                ilbl.setScaledContents(True)
                ipath = self.icons.assets.get_item_icon_path(iname)
                if ipath:
                    ilbl.setPixmap(QPixmap(str(ipath)))
                    items_row.addWidget(ilbl)
            items_row.addStretch(1)
            lay.addLayout(items_row)

        return card

    def _render_match_detail(self, match: TeamMatch | None) -> None:
        container = QWidget()
        container.setStyleSheet("background-color: transparent;")
        p_layout = QVBoxLayout(container)
        p_layout.setContentsMargins(0, 0, 4, 0)
        p_layout.setSpacing(8)

        if match is None:
            self.verdict_title_lbl.setText("Нет выбранного матча")
            self.match_meta_lbl.setText("Нажмите «Загрузить матчи (1 запрос)», чтобы загрузить последние игры команды.")
            self.verdict_reason_lbl.setText("")
            self.draft_card["value"].setText("—")
            self.draft_card["sub"].setText("")
            self.lanes_card["value"].setText("—")
            self.lanes_card["sub"].setText("")
            self.nw_card["value"].setText("—")
            self.nw_card["sub"].setText("")
            p_layout.addStretch(1)
            self.players_scroll.setWidget(container)
            return

        res_word = "ПОБЕДА" if match.is_victory else "ПОРАЖЕНИЕ"
        v_color = VERDICT_COLORS.get(match.verdict_tag, "#56e37a" if match.is_victory else "#ff7b7b")
        self.verdict_title_lbl.setText(f"{res_word}  ·  {match.verdict_tag}")
        self.verdict_title_lbl.setStyleSheet(
            f'font-family: "Exo 2", "Manrope", sans-serif; font-size: 17px; font-weight: 700; color: {v_color};'
        )

        mode_lbl = (
            GAME_MODES_BY_CODE[match.game_mode].label
            if match.game_mode in GAME_MODES_BY_CODE
            else match.game_mode
        )
        side_lbl = "Radiant" if match.team_is_radiant else "Dire"
        dt_lbl = (
            datetime.fromtimestamp(match.start_timestamp, tz=timezone.utc).astimezone().strftime("%d.%m в %H:%M")
            if match.start_timestamp
            else ""
        )
        rank_lbl = format_season_rank(match.actual_rank)
        self.match_meta_lbl.setText(
            f"Матч #{match.match_id} · {mode_lbl} · {side_lbl} · {_fmt_duration(match.duration_seconds)} · {rank_lbl} · {dt_lbl}"
        )
        self.verdict_reason_lbl.setText(f"Диагноз: {match.verdict_reason}" if match.verdict_reason else "")

        # Карточка 1: Драфт (Пик)
        if match.draft_wr_pct is not None:
            d_col = "#56e37a" if match.draft_wr_pct >= 52.0 else ("#ff7b7b" if match.draft_wr_pct < 46.0 else "#f0b429")
            d_note = "Сильный пик" if match.draft_wr_pct >= 53.0 else ("Слабый пик" if match.draft_wr_pct < 46.0 else "Ровный пик")
            self.draft_card["value"].setText(f"{match.draft_wr_pct:.0f}% WR")
            self.draft_card["value"].setStyleSheet(
                f'font-family: "Exo 2", "Manrope", sans-serif; font-size: 16px; font-weight: 700; color: {d_col};'
            )
            self.draft_card["sub"].setText(d_note)
        else:
            self.draft_card["value"].setText("—")
            self.draft_card["sub"].setText("Не оценен")

        # Карточка 2: Линии (Топ / Мид / Бот)
        t_s, t_ru, _ = LANE_LABELS.get(match.top_lane, LANE_LABELS["UNKNOWN"])
        m_s, m_ru, _ = LANE_LABELS.get(match.mid_lane, LANE_LABELS["UNKNOWN"])
        b_s, b_ru, _ = LANE_LABELS.get(match.bot_lane, LANE_LABELS["UNKNOWN"])
        self.lanes_card["value"].setText(f"Т: {t_ru}  ·  М: {m_ru}  ·  Б: {b_ru}")
        self.lanes_card["value"].setStyleSheet(
            'font-family: "Exo 2", "Manrope", sans-serif; font-size: 13px; font-weight: 700; color: #f0f4f8;'
        )
        self.lanes_card["sub"].setText(f"Схема: {t_s} / {m_s} / {b_s}")

        # Карточка 3: Нетворс
        nw10_txt = _fmt_signed_k(match.nw_lead_10m)
        nw_end_txt = _fmt_signed_k(match.nw_lead_end)
        nw_col = "#56e37a" if (match.nw_lead_10m or 0) >= 1000 else ("#ff7b7b" if (match.nw_lead_10m or 0) <= -1000 else "#e6edf3")
        self.nw_card["value"].setText(f"10м: {nw10_txt}")
        self.nw_card["value"].setStyleSheet(
            f'font-family: "Exo 2", "Manrope", sans-serif; font-size: 16px; font-weight: 700; color: {nw_col};'
        )
        self.nw_card["sub"].setText(f"Финал: {nw_end_txt}")

        # Карточки игроков команды (чистая пересборка контейнера без наложений!)
        for p in match.players:
            p_layout.addWidget(self._make_player_card(p))
        p_layout.addStretch(1)
        self.players_scroll.setWidget(container)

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

        self.table.setRowCount(len(matches))
        for i, m in enumerate(matches):
            res_item = QTableWidgetItem("WIN" if m.is_victory else "LOSS")
            res_item.setData(Qt.ItemDataRole.UserRole, m.match_id)
            res_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            res_item.setForeground(QColor("#56e37a" if m.is_victory else "#ff7b7b"))

            names = ", ".join(p.alias_name for p in m.players)
            if len(m.players) >= 2:
                names = f"({len(m.players)}) {names}"
            lead_icon = self.icons.hero_icon(m.players[0].hero_internal_name) if m.players else self.icons.hero_icon("")
            pl_item = QTableWidgetItem(lead_icon, names)

            v_item = QTableWidgetItem(m.verdict_tag)
            v_item.setForeground(QColor(VERDICT_COLORS.get(m.verdict_tag, "#e6edf3")))

            t_s = LANE_LABELS.get(m.top_lane, LANE_LABELS["UNKNOWN"])[0]
            m_s = LANE_LABELS.get(m.mid_lane, LANE_LABELS["UNKNOWN"])[0]
            b_s = LANE_LABELS.get(m.bot_lane, LANE_LABELS["UNKNOWN"])[0]
            lanes_item = QTableWidgetItem(f"{t_s} / {m_s} / {b_s}")
            lanes_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            dur_item = QTableWidgetItem(_fmt_duration(m.duration_seconds))
            dur_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self.table.setItem(i, 0, res_item)
            self.table.setItem(i, 1, pl_item)
            self.table.setItem(i, 2, v_item)
            self.table.setItem(i, 3, lanes_item)
            self.table.setItem(i, 4, dur_item)

        if not matches:
            self._selected_match_id = None
            self._render_match_detail(None)
            return

        if self._selected_match_id not in self._matches_by_id:
            self._selected_match_id = matches[0].match_id
            self.table.selectRow(0)
        self._render_match_detail(self._matches_by_id.get(self._selected_match_id))
