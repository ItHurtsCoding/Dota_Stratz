from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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

from src.config import GAME_MODES_BY_CODE, format_season_rank, normalize_steam_id32, steam_id32_to_64
from src.database.db import DatabaseManager
from src.models.domain import PlayerModeSummary
from src.services.team_hero_ds import TeamHeroFitInsight, evaluate_player_pool_for_team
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
    double_clicked = Signal(int, int)  # slot (1..5), steam_account_id (0 if empty)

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
            self.stats_lbl.setText(f"Винрейт {summary.win_rate:.1f}%")
            self.stats_lbl.setToolTip(f"Всего в режиме: {summary.match_count:,} игр".replace(",", " "))
        else:
            self.stats_lbl.setStyleSheet("color: #8798b0; font-size: 12px;")
            self.stats_lbl.setText("Нет игр в режиме")

        if summary.selected_hero_id > 0 and summary.selected_hero_name:
            path = self.icons.assets.get_hero_icon_path(summary.selected_hero_internal_name)
            if path:
                self.hero_img.setPixmap(QPixmap(str(path)))
            else:
                self.hero_img.clear()
            self.hero_name_lbl.setText(summary.selected_hero_name)
            if summary.selected_hero_wr is not None and summary.selected_hero_matches > 0:
                exp_tag = "Мейн" if summary.selected_hero_matches >= 80 else ("Уверенно" if summary.selected_hero_matches >= 30 else "Освоен")
                self.hero_sub_lbl.setText(f"{exp_tag} · {summary.selected_hero_wr:.0f}% WR")
            else:
                self.hero_sub_lbl.setText("Новый герой в пуле")
        else:
            path = self.icons.assets.get_hero_icon_path(summary.top_hero_internal_name)
            if path:
                self.hero_img.setPixmap(QPixmap(str(path)))
            else:
                self.hero_img.clear()
            self.hero_name_lbl.setText("Пик не выбран")
            self.hero_sub_lbl.setText(f"Мейн: {summary.top_hero_name}")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.clicked.emit(self.slot, self.steam_account_id)
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.double_clicked.emit(self.slot, self.steam_account_id)
            return
        super().mouseDoubleClickEvent(event)


class TeamRosterDialog(QDialog):
    """Модальное окно управления составом команды: добавление по SteamID64, смена позиций (swap), переименование и Запас."""

    def __init__(
        self,
        db: DatabaseManager,
        prefill_slot: int = 1,
        prefill_steam_id: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self._loading_table = False
        self._editing_sid32: int | None = None
        self.setWindowTitle("Управление составом команды (SteamID64 / Позиции / Имена)")
        self.resize(880, 520)
        self._build_ui(prefill_slot)
        self._reload_table()
        if prefill_steam_id > 0:
            self._load_member_into_form(prefill_steam_id)

    def _build_ui(self, prefill_slot: int) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hint = QLabel(
            "Добавляйте игроков по SteamID64 (7656119...), Friend ID (32-bit) или ссылке STRATZ/Dotabuff. "
            "Меняйте позиции прямо в таблице (занятые слоты автоматически меняются местами), "
            "а имя или заметку — двойным кликом по ячейке или через форму сверху."
        )
        hint.setObjectName("MutedLabel")
        hint.setWordWrap(True)
        root.addWidget(hint)

        # Карточка формы добавления / редактирования
        form_card = QFrame()
        form_card.setObjectName("Card")
        fc_lay = QVBoxLayout(form_card)
        fc_lay.setContentsMargins(12, 10, 12, 10)
        fc_lay.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.slot_combo = QComboBox()
        self.slot_combo.setMinimumWidth(205)
        for s in range(1, 6):
            self.slot_combo.addItem(SLOT_TITLES[s], s)
        self.slot_combo.addItem("Запас (без слота)", 0)
        idx = self.slot_combo.findData(prefill_slot)
        if idx >= 0:
            self.slot_combo.setCurrentIndex(idx)

        self.steam_input = QLineEdit()
        self.steam_input.setPlaceholderText("SteamID64 (7656119...), Friend ID или ссылка STRATZ / Dotabuff...")
        self.steam_input.textChanged.connect(self._update_steam_preview)
        self.steam_input.returnPressed.connect(self._save_member)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Имя / псевдоним (напр. Богдан)...")
        self.name_input.returnPressed.connect(self._save_member)

        row1.addWidget(self.slot_combo)
        row1.addWidget(self.steam_input, 2)
        row1.addWidget(self.name_input, 1)
        fc_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.note_input = QLineEdit()
        self.note_input.setPlaceholderText("Заметка (необязательно, напр. Капитан / Стэндин)...")
        self.note_input.returnPressed.connect(self._save_member)

        self.steam_preview_lbl = QLabel("")
        self.steam_preview_lbl.setObjectName("MutedLabel")

        self.reset_form_btn = QPushButton("Сброс")
        self.reset_form_btn.setObjectName("GhostButton")
        self.reset_form_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_form_btn.setToolTip("Очистить форму для добавления нового игрока")
        self.reset_form_btn.clicked.connect(self._reset_form)

        self.add_btn = QPushButton("Добавить / Сохранить")
        self.add_btn.setObjectName("PrimaryButton")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self._save_member)

        row2.addWidget(self.note_input, 2)
        row2.addWidget(self.steam_preview_lbl, 2)
        row2.addWidget(self.reset_form_btn)
        row2.addWidget(self.add_btn)
        fc_lay.addLayout(row2)
        root.addWidget(form_card)

        # Интерактивная таблица ростера
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Позиция (смена / swap)", "Имя игрока (2× клик)", "SteamID64", "Friend ID", "Заметка (2× клик)"]
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 212)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._on_table_item_changed)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.copy_sid_btn = QPushButton("Копировать SteamID64")
        self.copy_sid_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_sid_btn.clicked.connect(self._copy_selected_steam64)

        self.remove_btn = QPushButton("Удалить выбранного")
        self.remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_btn.clicked.connect(self._remove_selected)

        close_btn = QPushButton("Готово")
        close_btn.setObjectName("PrimaryButton")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.accept)

        footer.addWidget(self.remove_btn)
        footer.addWidget(self.copy_sid_btn)
        footer.addStretch(1)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _update_steam_preview(self, text: str) -> None:
        raw = text.strip()
        if not raw:
            self.steam_preview_lbl.setText("")
            return
        try:
            sid32 = normalize_steam_id32(raw)
            sid64 = steam_id32_to_64(sid32)
            self.steam_preview_lbl.setStyleSheet("color: #56e37a; font-size: 11px; font-weight: 600;")
            self.steam_preview_lbl.setText(f"OK · ID32: {sid32} · ID64: {sid64}")
        except ValueError:
            self.steam_preview_lbl.setStyleSheet("color: #ff7b7b; font-size: 11px;")
            self.steam_preview_lbl.setText("Ожидается SteamID64, Friend ID или ссылка")

    def _reset_form(self) -> None:
        self._editing_sid32 = None
        self.steam_input.clear()
        self.name_input.clear()
        self.note_input.clear()
        self.steam_preview_lbl.setText("")
        self.add_btn.setText("Добавить / Сохранить")
        self.table.clearSelection()

    def _load_member_into_form(self, sid32: int) -> None:
        members = self.db.get_team_members()
        target = next((m for m in members if m.steam_account_id == sid32), None)
        if not target:
            return
        self._editing_sid32 = target.steam_account_id
        idx = self.slot_combo.findData(target.slot if 1 <= target.slot <= 5 else 0)
        if idx >= 0:
            self.slot_combo.setCurrentIndex(idx)
        self.steam_input.setText(str(steam_id32_to_64(target.steam_account_id)))
        self.name_input.setText(target.custom_name)
        self.note_input.setText(target.role_note or "")
        self.add_btn.setText("Обновить игрока")

    def _on_row_selected(self) -> None:
        if self._loading_table:
            return
        row = self.table.currentRow()
        if row < 0:
            return
        sid_item = self.table.item(row, 3)
        if sid_item is None:
            return
        try:
            self._load_member_into_form(int(sid_item.text()))
        except ValueError:
            pass

    def _reload_table(self) -> None:
        self._loading_table = True
        self.table.blockSignals(True)
        try:
            members = self.db.get_team_members()
            self.table.setRowCount(len(members))
            for i, m in enumerate(members):
                # Колонка 0: Инлайн-выбор позиции (Pos 1–5 или Запас) с авто-swap
                pos_cb = QComboBox()
                for s in range(1, 6):
                    pos_cb.addItem(SLOT_TITLES[s], s)
                pos_cb.addItem("Запас", 0)
                cur_slot = m.slot if 1 <= m.slot <= 5 else 0
                cidx = pos_cb.findData(cur_slot)
                if cidx >= 0:
                    pos_cb.setCurrentIndex(cidx)
                pos_cb.currentIndexChanged.connect(
                    lambda _idx, sid=m.steam_account_id, combo=pos_cb: self._on_inline_slot_changed(sid, combo)
                )
                self.table.setCellWidget(i, 0, pos_cb)

                # Колонка 1: Имя (редактируемое двойным кликом)
                name_it = QTableWidgetItem(m.custom_name)
                name_it.setData(Qt.ItemDataRole.UserRole, m.steam_account_id)
                self.table.setItem(i, 1, name_it)

                # Колонка 2: SteamID64 (read-only)
                s64_it = QTableWidgetItem(str(steam_id32_to_64(m.steam_account_id)))
                s64_it.setFlags(s64_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                s64_it.setForeground(QColor("#9fb0c7"))
                self.table.setItem(i, 2, s64_it)

                # Колонка 3: Friend ID 32-bit (read-only)
                s32_it = QTableWidgetItem(str(m.steam_account_id))
                s32_it.setFlags(s32_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                s32_it.setForeground(QColor("#7d8ea6"))
                self.table.setItem(i, 3, s32_it)

                # Колонка 4: Заметка (редактируемая двойным кликом)
                note_it = QTableWidgetItem(m.role_note or "")
                note_it.setData(Qt.ItemDataRole.UserRole, m.steam_account_id)
                self.table.setItem(i, 4, note_it)
        finally:
            self.table.blockSignals(False)
            self._loading_table = False

    def _on_inline_slot_changed(self, sid32: int, combo: QComboBox) -> None:
        if self._loading_table:
            return
        new_slot = int(combo.currentData() or 0)
        self.db.set_team_member_slot(sid32, new_slot, swap=True)
        self._reload_table()
        if self._editing_sid32 == sid32:
            self._load_member_into_form(sid32)

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._loading_table or item is None:
            return
        col = item.column()
        if col not in (1, 4):
            return
        sid = item.data(Qt.ItemDataRole.UserRole)
        if not sid:
            return
        sid32 = int(sid)
        row = item.row()
        name_it = self.table.item(row, 1)
        note_it = self.table.item(row, 4)
        new_name = (name_it.text() if name_it else "").strip()
        new_note = (note_it.text() if note_it else "").strip()
        if not new_name:
            self._reload_table()
            return
        self.db.rename_team_member(sid32, new_name, new_note)
        if self._editing_sid32 == sid32:
            self.name_input.setText(new_name)
            self.note_input.setText(new_note)

    def _save_member(self) -> None:
        raw = self.steam_input.text().strip()
        if not raw:
            QMessageBox.warning(self, "Проверка", "Введите SteamID64, Friend ID или ссылку на профиль.")
            return
        try:
            sid32 = normalize_steam_id32(raw)
        except ValueError as exc:
            QMessageBox.warning(self, "Неверный SteamID", str(exc))
            return

        slot = int(self.slot_combo.currentData() or 0)
        name = self.name_input.text().strip() or f"Игрок {sid32}"
        role_note = self.note_input.text().strip() or SLOT_TITLES.get(slot, "Запас")
        self.db.add_or_update_team_member(
            sid32,
            name,
            role_note,
            slot=slot,
            allow_reserve=(slot == 0),
            swap_if_occupied=True,
        )
        self._reset_form()
        self._reload_table()

    def _copy_selected_steam64(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        s64_it = self.table.item(row, 2)
        if s64_it and QApplication.clipboard():
            QApplication.clipboard().setText(s64_it.text())

    def _remove_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        sid_item = self.table.item(row, 3)
        name_item = self.table.item(row, 1)
        if not sid_item:
            return
        player_name = name_item.text() if name_item else sid_item.text()
        ans = QMessageBox.question(
            self,
            "Удалить игрока",
            f"Удалить игрока «{player_name}» из состава команды?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.db.remove_team_member(int(sid_item.text()))
        self._reset_form()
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
        self._preview_hero_id = 0
        self._ds_insights: dict[int, TeamHeroFitInsight] = {}
        self._slot_map_cache: dict[int, PlayerModeSummary] = {}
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
            card.double_clicked.connect(self._open_roster_dialog)
            card.setToolTip("Клик — выбрать игрока · Двойной клик — изменить имя, позицию или SteamID64")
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

        hint_lbl = QLabel("Клик по строке — DS-анализ связок · 2× клик — выбрать в пик")
        hint_lbl.setObjectName("MutedLabel")

        p_lay.addWidget(self.picker_lbl)
        p_lay.addWidget(self.hero_search_input)
        p_lay.addWidget(self.hero_combo)
        p_lay.addWidget(self.clear_pick_btn)
        p_lay.addStretch(1)
        p_lay.addWidget(hint_lbl)
        root.addWidget(picker_card)

        # Компактная Data Science карточка: «Насколько этот герой подходит команде?»
        self.ds_hero_card = QFrame()
        self.ds_hero_card.setObjectName("Card")
        ds_lay = QHBoxLayout(self.ds_hero_card)
        ds_lay.setContentsMargins(14, 10, 14, 10)
        ds_lay.setSpacing(14)

        self.ds_hero_icon = QLabel()
        self.ds_hero_icon.setFixedSize(58, 33)
        self.ds_hero_icon.setScaledContents(True)

        ds_left = QVBoxLayout()
        ds_left.setSpacing(4)
        ds_top_row = QHBoxLayout()
        ds_top_row.setSpacing(8)
        self.ds_hero_title = QLabel("Анализ героя для команды")
        self.ds_hero_title.setStyleSheet("color: #f0f4f8; font-size: 14px; font-weight: 700;")
        self.ds_verdict_pill = QLabel("—")
        self.ds_verdict_pill.setStyleSheet(
            "background-color: #1c2736; color: #94a3b8; border: 1px solid #2b3b50; "
            "border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
        )
        ds_top_row.addWidget(self.ds_hero_title)
        ds_top_row.addWidget(self.ds_verdict_pill)
        ds_top_row.addStretch(1)

        self.ds_score_sub = QLabel("Выберите героя в таблице ниже, чтобы оценить связки с командой.")
        self.ds_score_sub.setObjectName("MutedLabel")
        ds_left.addLayout(ds_top_row)
        ds_left.addWidget(self.ds_score_sub)

        self.ds_insights_lbl = QLabel("")
        self.ds_insights_lbl.setWordWrap(True)
        self.ds_insights_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; line-height: 1.38;")

        self.ds_pick_btn = QPushButton("Выбрать в пик")
        self.ds_pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ds_pick_btn.setVisible(False)
        self.ds_pick_btn.clicked.connect(self._pick_preview_hero)

        ds_lay.addWidget(self.ds_hero_icon)
        ds_lay.addLayout(ds_left, 2)
        ds_lay.addWidget(self.ds_insights_lbl, 4)
        ds_lay.addWidget(self.ds_pick_btn)
        root.addWidget(self.ds_hero_card)

        # User-Friendly таблица пула героев (5 понятных колонок без перегруза цифрами)
        self.heroes_table = QTableWidget(0, 5)
        self.heroes_table.setHorizontalHeaderLabels(
            ["Герой", "Опыт", "Личный WR", "Связка с командой (DS)", "Вердикт"]
        )
        self.heroes_table.setIconSize(HERO_ICON_SIZE)
        self.heroes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.heroes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.heroes_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.heroes_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.heroes_table.setMouseTracking(True)
        self.heroes_table.setAlternatingRowColors(True)
        self.heroes_table.setWordWrap(False)
        self.heroes_table.setSortingEnabled(True)
        self.heroes_table.verticalHeader().setVisible(False)
        self.heroes_table.verticalHeader().setDefaultSectionSize(40)

        self.heroes_table.setItemDelegateForColumn(2, WinRateBarDelegate(self.heroes_table))

        hh = self.heroes_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.heroes_table.setColumnWidth(2, 132)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.heroes_table.setColumnWidth(4, 168)

        self.heroes_table.cellClicked.connect(self._on_pool_hero_clicked)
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

    def _open_roster_dialog(self, slot: int = 1, steam_id: int = 0) -> None:
        dlg = TeamRosterDialog(self.db, prefill_slot=slot, prefill_steam_id=steam_id, parent=self)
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

    def _on_pool_hero_clicked(self, row: int, _col: int) -> None:
        hero_item = self.heroes_table.item(row, 0)
        if not hero_item:
            return
        hero_id = int(hero_item.data(Qt.ItemDataRole.UserRole) or 0)
        if hero_id > 0:
            self._preview_hero_id = hero_id
            self._render_ds_hero_card(hero_id)

    def _pick_preview_hero(self) -> None:
        if not self._selected_steam_id or self._preview_hero_id <= 0:
            return
        self.db.set_team_member_hero(self._selected_steam_id, self._preview_hero_id)
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _render_ds_hero_card(self, hero_id: int) -> None:
        ins = self._ds_insights.get(hero_id)
        if ins is None:
            self.ds_hero_icon.clear()
            self.ds_hero_title.setText("Анализ героя для команды")
            self.ds_verdict_pill.setText("Нет данных")
            self.ds_verdict_pill.setStyleSheet(
                "background-color: #1c2736; color: #94a3b8; border: 1px solid #2b3b50; "
                "border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
            )
            self.ds_score_sub.setText("Выберите героя из пула ниже или обновите статистику команды.")
            self.ds_insights_lbl.setText("")
            self.ds_pick_btn.setVisible(False)
            return

        hpath = self.icons.assets.get_hero_icon_path(ins.hero_internal_name)
        if hpath:
            self.ds_hero_icon.setPixmap(QPixmap(str(hpath)))
        else:
            self.ds_hero_icon.clear()

        self.ds_hero_title.setText(ins.hero_name)
        col = ins.verdict_color
        self.ds_verdict_pill.setText(f"{ins.verdict_label} · {ins.ds_score}/100")
        self.ds_verdict_pill.setStyleSheet(
            f"background-color: #141e2b; color: {col}; border: 1px solid {col}; "
            "border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 700;"
        )
        self.ds_score_sub.setText(f"{ins.experience_label} · {ins.meta_label}")
        self.ds_insights_lbl.setText("\n".join(f"• {line}" for line in ins.highlights))

        is_already_picked = (hero_id == self._current_selected_hero_id)
        self.ds_pick_btn.setVisible(True)
        self.ds_pick_btn.setEnabled(not is_already_picked)
        self.ds_pick_btn.setText("Выбран в пик" if is_already_picked else "Выбрать в пик")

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

        # Считаем DS-оценку каждого героя с учётом текущих пиков тиммейтов и истории 500+ матчей
        teammate_picks: list[tuple[str, int, str]] = [
            (
                m.custom_name or m.persona_name or str(m.steam_account_id),
                m.selected_hero_id,
                m.selected_hero_name,
            )
            for m in self._slot_map_cache.values()
            if m.steam_account_id != summary.steam_account_id and m.selected_hero_id > 0
        ]
        self._ds_insights = evaluate_player_pool_for_team(
            db=self.db,
            player=summary,
            pool=stats,
            teammate_picks=teammate_picks,
            game_mode=self._current_game_mode,
        )

        self.heroes_table.setSortingEnabled(False)
        self.heroes_table.setRowCount(len(stats))

        for i, hs in enumerate(stats):
            ins = self._ds_insights.get(hs.hero_id)
            tip = "\n".join(ins.highlights) if ins else ""

            hero_item = QTableWidgetItem(self.icons.hero_icon(hs.hero_internal_name), hs.hero_name)
            hero_item.setData(Qt.ItemDataRole.UserRole, hs.hero_id)
            hero_item.setToolTip(tip)
            if hs.hero_id == summary.selected_hero_id:
                hero_item.setForeground(QColor("#f0b429"))

            exp_txt = f"{hs.match_count} игр · {ins.experience_label}" if ins else f"{hs.match_count} игр"
            exp_item = NumericTableItem(exp_txt, hs.match_count)
            exp_item.setForeground(QColor("#cbd5e1" if hs.match_count >= 30 else "#8798b0"))
            exp_item.setToolTip(tip)

            wr_item = NumericTableItem(f"{hs.win_rate:.0f}%", hs.win_rate)
            wr_item.setData(Qt.ItemDataRole.UserRole, hs.win_rate)
            wr_item.setToolTip(
                f"Личный WR: {hs.win_rate:.1f}% ({hs.win_count}В–{hs.match_count - hs.win_count}П) · "
                f"Надёжный Bayes WR: {ins.bayes_wr:.1f}%" if ins else ""
            )

            syn_txt = ins.synergy_short if ins else "—"
            syn_item = NumericTableItem(syn_txt, ins.synergy_score if ins else 0.0)
            syn_item.setToolTip(tip)
            if syn_txt.startswith(("Топ связка", "В стаке тяжело")):
                syn_item.setForeground(QColor("#ff7b7b" if syn_txt.startswith("В стаке тяжело") else "#56e37a"))
            elif syn_txt.startswith(("Сыгран с", "С ", "Любит ", "Сильно с")):
                syn_item.setForeground(QColor("#56e37a" if (ins and ins.synergy_score >= 3.0) else "#7dd3fc"))
            elif ins and ins.synergy_score >= 3.0:
                syn_item.setForeground(QColor("#56e37a"))
            elif ins and ins.synergy_score <= -3.0:
                syn_item.setForeground(QColor("#ff7b7b"))
            else:
                syn_item.setForeground(QColor("#94a3b8"))

            verdict_txt = ins.verdict_label if ins else "—"
            verdict_item = NumericTableItem(verdict_txt, ins.ds_score if ins else 0.0)
            verdict_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            verdict_item.setToolTip(tip)
            if ins:
                verdict_item.setForeground(QColor(ins.verdict_color))

            self.heroes_table.setItem(i, 0, hero_item)
            self.heroes_table.setItem(i, 1, exp_item)
            self.heroes_table.setItem(i, 2, wr_item)
            self.heroes_table.setItem(i, 3, syn_item)
            self.heroes_table.setItem(i, 4, verdict_item)

        self.heroes_table.setSortingEnabled(True)
        self.heroes_table.sortItems(1, Qt.SortOrder.DescendingOrder)
        self._apply_pool_table_filter(self.hero_search_input.text())

        # Обновляем верхнюю DS-карточку: приоритетно выбранный пик, иначе лучший в пуле
        if summary.selected_hero_id in self._ds_insights:
            self._preview_hero_id = summary.selected_hero_id
        elif self._preview_hero_id not in self._ds_insights:
            self._preview_hero_id = stats[0].hero_id if stats else 0
        self._render_ds_hero_card(self._preview_hero_id)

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
        self._slot_map_cache = slot_map
        selected_summary: PlayerModeSummary | None = None
        for slot in range(1, 6):
            player = slot_map.get(slot)
            is_sel = player is not None and player.steam_account_id == self._selected_steam_id
            self._cards[slot].set_player(player, selected=is_sel)
            if is_sel:
                selected_summary = player

        # Чистая сводка без перегруза цифрами
        picks = [p for p in slot_map.values() if p.selected_hero_id > 0]
        parts = [f"Состав: {len(slot_map)}/5", f"Выбрано пиков: {len(picks)}/5"]
        if picks:
            parts.append("Связки и DS-вердикт учитывают выбранных героев команды и историю ваших матчей")
        else:
            parts.append("Выберите героев тиммейтам — DS сразу оценит командные связки")
        self.draft_summary_lbl.setText("  ·  ".join(parts))

        if selected_summary is not None:
            self._load_player_heroes(selected_summary)
        else:
            self.picker_lbl.setText("Добавьте игроков в состав")
            self.hero_search_input.setEnabled(False)
            self.hero_combo.setEnabled(False)
            self.clear_pick_btn.setEnabled(False)
            self.heroes_table.setRowCount(0)
