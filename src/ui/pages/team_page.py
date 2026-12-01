from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.config import GAME_MODES_BY_CODE, format_season_rank, normalize_steam_id32
from src.database.db import DatabaseManager
from src.models.domain import PlayerModeSummary
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache
from src.ui.widgets import NumericTableItem, TopStartComboBox, WinRateBarDelegate

SLOT_TITLES: dict[int, str] = {
    1: "POS 1 · Carry",
    2: "POS 2 · Mid",
    3: "POS 3 · Offlane",
    4: "POS 4 · Soft Support",
    5: "POS 5 · Hard Support",
}

SLOT_SHORT_ROLES: dict[int, str] = {
    1: "Carry",
    2: "Mid",
    3: "Offlane",
    4: "Soft Support",
    5: "Hard Support",
}


class PlayerProfileCard(QFrame):
    """Интерактивная карточка одного из 5 слотов команды (Pos 1–5) с аватаркой, Алиасом и Ником."""

    clicked = Signal(int, int)  # slot (1..5), steam_account_id (0 if empty)

    def __init__(self, slot: int, icons: IconCache) -> None:
        super().__init__()
        self.slot = slot
        self.icons = icons
        self.steam_account_id = 0
        self.setObjectName("PlayerCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(168)
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)

        # Верхняя строка: бейдж позиции + ранг
        top = QHBoxLayout()
        top.setSpacing(6)
        self.pos_badge = QLabel(f"POS {self.slot} · {SLOT_SHORT_ROLES.get(self.slot, '')}")
        self.pos_badge.setObjectName("PosBadge")
        self.rank_badge = QLabel("Свободно")
        self.rank_badge.setObjectName("RankBadge")
        top.addWidget(self.pos_badge)
        top.addStretch(1)
        top.addWidget(self.rank_badge)
        lay.addLayout(top)

        # Блок профиля: Аватарка слева, Алиас (крупно) сверху, Ник (мельче и полупрозрачнее) снизу
        identity_row = QHBoxLayout()
        identity_row.setSpacing(10)

        self.avatar_lbl = QLabel()
        self.avatar_lbl.setFixedSize(42, 42)

        names_col = QVBoxLayout()
        names_col.setSpacing(1)
        self.alias_lbl = QLabel("Свободный слот")
        self.alias_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #f0f4f8;")
        self.nick_lbl = QLabel("Нажмите, чтобы добавить")
        self.nick_lbl.setStyleSheet("font-size: 11px; font-weight: 500; color: rgba(230, 237, 243, 0.52);")
        names_col.addWidget(self.alias_lbl)
        names_col.addWidget(self.nick_lbl)

        identity_row.addWidget(self.avatar_lbl)
        identity_row.addLayout(names_col, 1)
        lay.addLayout(identity_row)

        # Строка винрейта в режиме
        self.stats_lbl = QLabel("+ Добавить SteamID")
        self.stats_lbl.setObjectName("MutedLabel")
        lay.addWidget(self.stats_lbl)

        # Блок выбранного героя
        hero_box = QFrame()
        hero_box.setObjectName("ItemChip")
        h_lay = QHBoxLayout(hero_box)
        h_lay.setContentsMargins(8, 6, 8, 6)
        h_lay.setSpacing(8)

        self.hero_img = QLabel()
        self.hero_img.setFixedSize(50, 29)
        self.hero_img.setScaledContents(True)

        htxt = QVBoxLayout()
        htxt.setSpacing(1)
        self.hero_name_lbl = QLabel("Герой не выбран")
        self.hero_name_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #f0b429;")
        self.hero_sub_lbl = QLabel("Выберите героя ниже")
        self.hero_sub_lbl.setObjectName("MutedLabel")
        htxt.addWidget(self.hero_name_lbl)
        htxt.addWidget(self.hero_sub_lbl)

        h_lay.addWidget(self.hero_img)
        h_lay.addLayout(htxt, 1)
        lay.addWidget(hero_box)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_player(self, summary: PlayerModeSummary | None, selected: bool = False) -> None:
        if summary is None:
            self.steam_account_id = 0
            self.setProperty("empty", True)
            self.set_selected(False)
            self.rank_badge.setText("Пусто")
            self.avatar_lbl.setPixmap(self.icons.avatar_pixmap(0, 42))
            self.alias_lbl.setText("Свободный слот")
            self.nick_lbl.setText(SLOT_TITLES.get(self.slot, f"Слот {self.slot}"))
            self.stats_lbl.setStyleSheet("color: #8798b0; font-size: 12px;")
            self.stats_lbl.setText("+ Нажмите, чтобы добавить SteamID")
            self.hero_img.clear()
            self.hero_name_lbl.setText("Нет игрока")
            self.hero_sub_lbl.setText("Добавьте тиммейта")
            return

        self.steam_account_id = summary.steam_account_id
        self.setProperty("empty", False)
        self.set_selected(selected)

        self.rank_badge.setText(format_season_rank(summary.season_rank))
        self.avatar_lbl.setPixmap(self.icons.avatar_pixmap(summary.steam_account_id, 42))

        # Алиас (псевдоним) сверху крупно, Steam-ник ниже мельче и с пониженной альфой
        alias_text = summary.custom_name or summary.persona_name or str(summary.steam_account_id)
        nick_text = summary.persona_name or f"ID {summary.steam_account_id}"
        if len(nick_text) > 22:
            nick_text = nick_text[:21] + "…"
        self.alias_lbl.setText(alias_text)
        self.nick_lbl.setText(nick_text)

        if summary.match_count > 0:
            wr_col = "#56e37a" if summary.win_rate >= 52.0 else ("#ff7b7b" if summary.win_rate <= 47.0 else "#9fb0c7")
            self.stats_lbl.setStyleSheet(f"color: {wr_col}; font-size: 12px; font-weight: 600;")
            self.stats_lbl.setText(f"WR {summary.win_rate:.1f}%  ·  {summary.match_count:,} игр".replace(",", " "))
        else:
            self.stats_lbl.setStyleSheet("color: #8798b0; font-size: 12px;")
            self.stats_lbl.setText("Нет игр в этом режиме")

        if summary.selected_hero_id > 0 and summary.selected_hero_name:
            path = self.icons.assets.get_hero_icon_path(summary.selected_hero_internal_name)
            if path:
                self.hero_img.setPixmap(QPixmap(str(path)))
            else:
                self.hero_img.clear()
            self.hero_name_lbl.setText(summary.selected_hero_name)
            parts: list[str] = []
            if summary.selected_hero_wr is not None and summary.selected_hero_matches > 0:
                parts.append(f"Личн: {summary.selected_hero_wr:.0f}% ({summary.selected_hero_matches})")
            else:
                parts.append("Личн: 0 игр")
            if summary.selected_hero_meta_wr is not None:
                parts.append(f"Мета: {summary.selected_hero_meta_wr:.1f}%")
            self.hero_sub_lbl.setText(" · ".join(parts))
        else:
            path = self.icons.assets.get_hero_icon_path(summary.top_hero_internal_name)
            if path:
                self.hero_img.setPixmap(QPixmap(str(path)))
            else:
                self.hero_img.clear()
            self.hero_name_lbl.setText("Пик не выбран")
            self.hero_sub_lbl.setText(f"Топ: {summary.top_hero_name}")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.clicked.emit(self.slot, self.steam_account_id)
            return
        super().mousePressEvent(event)


class TeamRosterDialog(QDialog):
    """Модальное окно управления составом команды (5 слотов Pos 1–5)."""

    def __init__(self, db: DatabaseManager, prefill_slot: int = 1, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Управление составом команды (5 слотов)")
        self.resize(680, 420)
        self._build_ui(prefill_slot)
        self._reload_table()

    def _build_ui(self, prefill_slot: int) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        hint = QLabel(
            "Вставьте Friend ID (32-bit), SteamID64 или ссылку на профиль STRATZ / Dotabuff "
            "и назначьте позицию (Pos 1–5)."
        )
        hint.setObjectName("MutedLabel")
        hint.setWordWrap(True)
        root.addWidget(hint)

        form = QHBoxLayout()
        form.setSpacing(8)
        self.slot_combo = QComboBox()
        for s in range(1, 6):
            self.slot_combo.addItem(SLOT_TITLES[s], s)
        idx = self.slot_combo.findData(prefill_slot)
        if idx >= 0:
            self.slot_combo.setCurrentIndex(idx)

        self.steam_input = QLineEdit()
        self.steam_input.setPlaceholderText("SteamID или ссылка STRATZ/Dotabuff...")

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Имя / Ник...")

        self.add_btn = QPushButton("Сохранить")
        self.add_btn.setObjectName("PrimaryButton")
        self.add_btn.clicked.connect(self._save_member)

        form.addWidget(self.slot_combo)
        form.addWidget(self.steam_input, 2)
        form.addWidget(self.name_input, 1)
        form.addWidget(self.add_btn)
        root.addLayout(form)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Слот", "Имя", "Steam ID", "Заметка"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.remove_btn = QPushButton("Удалить выбранного")
        self.remove_btn.clicked.connect(self._remove_selected)
        close_btn = QPushButton("Готово")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(self.remove_btn)
        footer.addStretch(1)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _reload_table(self) -> None:
        members = self.db.get_team_members()
        self.table.setRowCount(len(members))
        for i, m in enumerate(members):
            slot_txt = f"POS {m.slot}" if 1 <= m.slot <= 5 else "Запас"
            self.table.setItem(i, 0, QTableWidgetItem(slot_txt))
            self.table.setItem(i, 1, QTableWidgetItem(m.custom_name))
            self.table.setItem(i, 2, QTableWidgetItem(str(m.steam_account_id)))
            self.table.setItem(i, 3, QTableWidgetItem(m.role_note or "—"))

    def _save_member(self) -> None:
        raw = self.steam_input.text().strip()
        if not raw:
            QMessageBox.warning(self, "Проверка", "Введите SteamID или ссылку на профиль.")
            return
        try:
            sid32 = normalize_steam_id32(raw)
        except ValueError as exc:
            QMessageBox.warning(self, "Неверный SteamID", str(exc))
            return

        slot = int(self.slot_combo.currentData() or 1)
        name = self.name_input.text().strip() or f"Игрок {sid32}"
        role_note = SLOT_TITLES.get(slot, "")
        self.db.add_or_update_team_member(sid32, name, role_note, slot=slot)
        self.steam_input.clear()
        self.name_input.clear()
        self._reload_table()

    def _remove_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        sid_item = self.table.item(row, 2)
        if not sid_item:
            return
        self.db.remove_team_member(int(sid_item.text()))
        self._reload_table()


class TeamPage(QWidget):
    """Вкладка 3 (Вариант A): 5 карточек профилей команды (Pos 1–5), смена героев и пул с метой."""

    request_sync_team = Signal()
    team_changed = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._current_game_mode = "ALL_PICK_RANKED"
        self._selected_steam_id: int | None = None
        self._cards: dict[int, PlayerProfileCard] = {}
        self._heroes_loaded_in_combo = False
        self._all_heroes_cache = []
        self._current_selected_hero_id = 0
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # Заголовок + сводка драфта + кнопки управления составом
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.title_lbl = QLabel("Моя команда")
        self.title_lbl.setObjectName("SectionTitle")
        self.draft_summary_lbl = QLabel("")
        self.draft_summary_lbl.setObjectName("MutedLabel")
        title_col.addWidget(self.title_lbl)
        title_col.addWidget(self.draft_summary_lbl)

        self.manage_btn = QPushButton("Состав команды")
        self.manage_btn.clicked.connect(lambda: self._open_roster_dialog(1))

        self.sync_team_btn = QPushButton("Обновить команду")
        self.sync_team_btn.setObjectName("PrimaryButton")
        self.sync_team_btn.clicked.connect(self.request_sync_team.emit)

        top_row.addLayout(title_col, 1)
        top_row.addWidget(self.manage_btn)
        top_row.addWidget(self.sync_team_btn)
        root.addLayout(top_row)

        # 5 карточек профилей (Pos 1 — Pos 5)
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        for slot in range(1, 6):
            card = PlayerProfileCard(slot, self.icons)
            card.clicked.connect(self._on_card_clicked)
            self._cards[slot] = card
            cards_row.addWidget(card, 1)
        root.addLayout(cards_row)

        # Панель смены героя для выбранного игрока
        picker_card = QFrame()
        picker_card.setObjectName("Card")
        p_lay = QHBoxLayout(picker_card)
        p_lay.setContentsMargins(14, 10, 14, 10)
        p_lay.setSpacing(10)

        self.picker_lbl = QLabel("Выберите игрока выше")
        self.picker_lbl.setObjectName("SectionTitle")

        self.hero_search_input = QLineEdit()
        self.hero_search_input.setPlaceholderText("Поиск героя...")
        self.hero_search_input.setClearButtonEnabled(True)
        self.hero_search_input.setFixedWidth(185)
        self.hero_search_input.textChanged.connect(self._on_hero_search_changed)
        self.hero_search_input.returnPressed.connect(self._on_hero_search_enter)

        self.hero_combo = TopStartComboBox()
        self.hero_combo.setMinimumWidth(220)
        self.hero_combo.setIconSize(HERO_ICON_SIZE)
        self.hero_combo.activated.connect(self._on_combo_hero_changed)

        self.clear_pick_btn = QPushButton("Сбросить пик")
        self.clear_pick_btn.setObjectName("GhostButton")
        self.clear_pick_btn.clicked.connect(self._clear_selected_hero)

        hint_lbl = QLabel("Enter — выбрать · или 2× клик в пуле ниже")
        hint_lbl.setObjectName("MutedLabel")

        p_lay.addWidget(self.picker_lbl)
        p_lay.addWidget(self.hero_search_input)
        p_lay.addWidget(self.hero_combo)
        p_lay.addWidget(self.clear_pick_btn)
        p_lay.addStretch(1)
        p_lay.addWidget(hint_lbl)
        root.addWidget(picker_card)

        # Таблица пула героев выбранного игрока (сравнение Личный WR % vs Мета WR %)
        self.heroes_table = QTableWidget(0, 6)
        self.heroes_table.setHorizontalHeaderLabels(
            ["Герой", "Матчи", "Победы", "Личный WR %", "IMP", "Мета WR %"]
        )
        self.heroes_table.setIconSize(HERO_ICON_SIZE)
        self.heroes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.heroes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.heroes_table.setAlternatingRowColors(True)
        self.heroes_table.setWordWrap(False)
        self.heroes_table.setSortingEnabled(True)
        self.heroes_table.verticalHeader().setVisible(False)
        self.heroes_table.verticalHeader().setDefaultSectionSize(38)

        self.heroes_table.setItemDelegateForColumn(3, WinRateBarDelegate(self.heroes_table))
        self.heroes_table.setItemDelegateForColumn(5, WinRateBarDelegate(self.heroes_table))

        hh = self.heroes_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.heroes_table.setColumnWidth(3, 120)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.heroes_table.setColumnWidth(5, 120)

        self.heroes_table.cellDoubleClicked.connect(self._on_pool_hero_double_clicked)
        root.addWidget(self.heroes_table, 1)

    def _populate_hero_combo(self, filter_text: str = "") -> None:
        if not self._all_heroes_cache:
            self._all_heroes_cache = sorted(self.db.get_heroes(), key=lambda x: x.label.lower())
        if not self._all_heroes_cache:
            return
        q = filter_text.strip().lower()
        filtered = [
            h
            for h in self._all_heroes_cache
            if not q or q in h.label.lower() or q in h.name.lower() or q in (h.ru_name or "").lower()
        ]
        self.hero_combo.blockSignals(True)
        self.hero_combo.clear()
        if not q:
            self.hero_combo.addItem("— Не выбран —", 0)
        for h in filtered:
            self.hero_combo.addItem(self.icons.hero_icon(h.name), h.label, h.hero_id)
        if not q:
            idx = self.hero_combo.findData(self._current_selected_hero_id)
            self.hero_combo.setCurrentIndex(idx if idx >= 0 else 0)
        elif self.hero_combo.count() > 0:
            self.hero_combo.setCurrentIndex(0)
        self.hero_combo.blockSignals(False)
        self._heroes_loaded_in_combo = True

    def _apply_pool_table_filter(self, filter_text: str) -> None:
        q = filter_text.strip().lower()
        for r in range(self.heroes_table.rowCount()):
            item = self.heroes_table.item(r, 0)
            visible = (not q) or (item is not None and q in item.text().lower())
            self.heroes_table.setRowHidden(r, not visible)

    def _on_hero_search_changed(self, text: str) -> None:
        self._populate_hero_combo(text)
        self._apply_pool_table_filter(text)

    def _on_hero_search_enter(self) -> None:
        if not self._selected_steam_id or self.hero_combo.count() == 0:
            return
        hid = int(self.hero_combo.currentData() or 0)
        if hid > 0:
            self.db.set_team_member_hero(self._selected_steam_id, hid)
            self.hero_search_input.blockSignals(True)
            self.hero_search_input.clear()
            self.hero_search_input.blockSignals(False)
            self._populate_hero_combo("")
            self.refresh_from_db(self._current_game_mode)
            self.team_changed.emit()

    def _open_roster_dialog(self, slot: int = 1) -> None:
        dlg = TeamRosterDialog(self.db, prefill_slot=slot, parent=self)
        dlg.exec()
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _on_card_clicked(self, slot: int, steam_account_id: int) -> None:
        if steam_account_id <= 0:
            self._open_roster_dialog(slot)
            return
        self._selected_steam_id = steam_account_id
        self.refresh_from_db(self._current_game_mode)

    def _on_combo_hero_changed(self) -> None:
        if not self._selected_steam_id:
            return
        hero_id = int(self.hero_combo.currentData() or 0)
        self.db.set_team_member_hero(self._selected_steam_id, hero_id)
        if self.hero_search_input.text():
            self.hero_search_input.blockSignals(True)
            self.hero_search_input.clear()
            self.hero_search_input.blockSignals(False)
            self._populate_hero_combo("")
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _clear_selected_hero(self) -> None:
        if not self._selected_steam_id:
            return
        self.db.set_team_member_hero(self._selected_steam_id, 0)
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _on_pool_hero_double_clicked(self, row: int, _col: int) -> None:
        if not self._selected_steam_id:
            return
        hero_item = self.heroes_table.item(row, 0)
        if not hero_item:
            return
        hero_id = hero_item.data(Qt.ItemDataRole.UserRole)
        if hero_id:
            self.db.set_team_member_hero(self._selected_steam_id, int(hero_id))
            self.refresh_from_db(self._current_game_mode)
            self.team_changed.emit()

    def _load_player_heroes(self, summary: PlayerModeSummary) -> None:
        self._current_selected_hero_id = summary.selected_hero_id
        self.picker_lbl.setText(f"Герой для {summary.custom_name or summary.persona_name}:")
        self.hero_search_input.setEnabled(True)
        self.hero_combo.setEnabled(True)
        self.clear_pick_btn.setEnabled(summary.selected_hero_id > 0)

        # Синхронизируем комбобокс с выбранным героем игрока (если строка поиска пуста)
        if not self.hero_search_input.text().strip():
            self.hero_combo.blockSignals(True)
            idx = self.hero_combo.findData(summary.selected_hero_id)
            self.hero_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.hero_combo.blockSignals(False)

        stats = self.db.get_player_hero_stats(summary.steam_account_id, self._current_game_mode, limit=120)
        self.heroes_table.setSortingEnabled(False)
        self.heroes_table.setRowCount(len(stats))

        for i, hs in enumerate(stats):
            hero_item = QTableWidgetItem(self.icons.hero_icon(hs.hero_internal_name), hs.hero_name)
            hero_item.setData(Qt.ItemDataRole.UserRole, hs.hero_id)
            if hs.hero_id == summary.selected_hero_id:
                hero_item.setForeground(QColor("#f0b429"))

            mc_item = NumericTableItem(str(hs.match_count), hs.match_count)
            mc_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wc_item = NumericTableItem(str(hs.win_count), hs.win_count)
            wc_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wr_item = NumericTableItem(f"{hs.win_rate:.1f}%", hs.win_rate)
            wr_item.setData(Qt.ItemDataRole.UserRole, hs.win_rate)

            imp_item = NumericTableItem(f"{hs.imp:+.1f}", hs.imp)
            imp_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if hs.imp > 0:
                imp_item.setForeground(QColor("#56e37a"))
            elif hs.imp < 0:
                imp_item.setForeground(QColor("#ff7b7b"))

            if hs.meta_win_rate is not None:
                meta_item = NumericTableItem(f"{hs.meta_win_rate:.1f}%", hs.meta_win_rate)
                meta_item.setData(Qt.ItemDataRole.UserRole, hs.meta_win_rate)
            else:
                meta_item = NumericTableItem("—", -1.0)

            self.heroes_table.setItem(i, 0, hero_item)
            self.heroes_table.setItem(i, 1, mc_item)
            self.heroes_table.setItem(i, 2, wc_item)
            self.heroes_table.setItem(i, 3, wr_item)
            self.heroes_table.setItem(i, 4, imp_item)
            self.heroes_table.setItem(i, 5, meta_item)

        self.heroes_table.setSortingEnabled(True)
        self.heroes_table.sortItems(1, Qt.SortOrder.DescendingOrder)
        self._apply_pool_table_filter(self.hero_search_input.text())

    def refresh_from_db(self, game_mode: str) -> None:
        self._current_game_mode = game_mode
        if not self._heroes_loaded_in_combo:
            self._populate_hero_combo()

        mode_label = GAME_MODES_BY_CODE[game_mode].label if game_mode in GAME_MODES_BY_CODE else game_mode
        self.title_lbl.setText(f"Команда и драфт — {mode_label}")

        summaries = self.db.get_team_summaries(game_mode=game_mode)

        # Раскладываем игроков по слотам 1..5 (если у старого игрока slot=0, назначаем первый свободный)
        slot_map: dict[int, PlayerModeSummary] = {}
        overflow: list[PlayerModeSummary] = []
        for s in summaries:
            if 1 <= s.slot <= 5 and s.slot not in slot_map:
                slot_map[s.slot] = s
            else:
                overflow.append(s)
        for s in overflow:
            free = next((sl for sl in range(1, 6) if sl not in slot_map), None)
            if free is not None:
                slot_map[free] = s
                self.db.set_team_member_slot(s.steam_account_id, free)

        # Проверяем выбранного игрока
        valid_ids = {s.steam_account_id for s in slot_map.values()}
        if self._selected_steam_id not in valid_ids:
            self._selected_steam_id = next(iter(slot_map.values())).steam_account_id if slot_map else None

        # Обновляем 5 карточек
        selected_summary: PlayerModeSummary | None = None
        for slot in range(1, 6):
            player = slot_map.get(slot)
            is_sel = player is not None and player.steam_account_id == self._selected_steam_id
            self._cards[slot].set_player(player, selected=is_sel)
            if is_sel:
                selected_summary = player

        # Сводка драфта по выбранным героям команды
        picks = [p for p in slot_map.values() if p.selected_hero_id > 0]
        personal_wrs = [p.selected_hero_wr for p in picks if p.selected_hero_wr is not None and p.selected_hero_matches > 0]
        meta_wrs = [p.selected_hero_meta_wr for p in picks if p.selected_hero_meta_wr is not None]

        parts = [f"Игроков: {len(slot_map)}/5", f"Выбрано героев: {len(picks)}/5"]
        if personal_wrs:
            parts.append(f"Средний личный WR пика: {sum(personal_wrs) / len(personal_wrs):.1f}%")
        if meta_wrs:
            parts.append(f"Средний мета WR пика: {sum(meta_wrs) / len(meta_wrs):.1f}%")
        self.draft_summary_lbl.setText("  ·  ".join(parts))

        if selected_summary is not None:
            self._load_player_heroes(selected_summary)
        else:
            self.picker_lbl.setText("Добавьте игроков в состав")
            self.hero_search_input.setEnabled(False)
            self.hero_combo.setEnabled(False)
            self.clear_pick_btn.setEnabled(False)
            self.heroes_table.setRowCount(0)
