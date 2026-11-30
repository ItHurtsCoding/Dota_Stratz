from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.config import BRACKET_OPTIONS, GAME_MODES_BY_CODE, POSITION_OPTIONS
from src.database.db import DatabaseManager
from src.ui.icon_cache import HERO_ICON_SIZE, ITEM_ICON_SIZE, IconCache


class NumericTableItem(QTableWidgetItem):
    """Ячейка таблицы с корректной сортировкой по числовому значению."""

    def __init__(self, text: str, sort_value: float) -> None:
        super().__init__(text)
        self._sort_value = float(sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, NumericTableItem):
            return self._sort_value < other._sort_value
        return super().__lt__(other)


class MetaPage(QWidget):
    """Вкладка 2: Метовые герои (с иконками героев) + боковая панель сборки предметов (с иконками предметов)."""

    request_sync_meta = Signal(str, str)  # bracket_id, position_id
    request_sync_hero_items = Signal(int, str, str)  # hero_id, bracket_id, position_id

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._current_game_mode = "ALL_PICK_RANKED"
        self._selected_hero_id: int | None = None
        self._selected_hero_name: str = ""
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Заголовок и метаинформация
        top_row = QHBoxLayout()
        self.title_lbl = QLabel("Метовые герои")
        self.title_lbl.setObjectName("SectionTitle")
        self.meta_info_lbl = QLabel("")
        self.meta_info_lbl.setObjectName("MutedLabel")
        top_row.addWidget(self.title_lbl)
        top_row.addStretch(1)
        top_row.addWidget(self.meta_info_lbl)
        root.addLayout(top_row)

        # Панель фильтров
        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Поиск героя...")
        self.search_input.textChanged.connect(self._reload_table_only)

        self.bracket_combo = QComboBox()
        for code, label in BRACKET_OPTIONS:
            self.bracket_combo.addItem(label, code)
        self.bracket_combo.currentIndexChanged.connect(self._reload_table_only)

        self.position_combo = QComboBox()
        for code, label in POSITION_OPTIONS:
            self.position_combo.addItem(label, code)
        self.position_combo.currentIndexChanged.connect(self._reload_table_only)

        self.sync_slice_btn = QPushButton("Загрузить срез (1 запрос)")
        self.sync_slice_btn.clicked.connect(self._emit_sync_slice)

        filter_row.addWidget(self.search_input, 2)
        filter_row.addWidget(QLabel("Ранг:"))
        filter_row.addWidget(self.bracket_combo, 1)
        filter_row.addWidget(QLabel("Позиция:"))
        filter_row.addWidget(self.position_combo, 1)
        filter_row.addWidget(self.sync_slice_btn)
        root.addLayout(filter_row)

        # Горизонтальный сплиттер: слева таблица меты, справа панель сборки предметов выбранного героя
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- Таблица меты ---
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                "Герой",
                "Атрибут",
                "Матчи (7д)",
                "Победы",
                "Винрейт %",
                "Пикрейт %",
                "Тренд 3д",
                "Статус",
            ]
        )
        self.table.setIconSize(HERO_ICON_SIZE)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 8):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        self.table.itemSelectionChanged.connect(self._on_hero_selected)
        self.table.cellDoubleClicked.connect(self._on_hero_double_clicked)

        # --- Правая панель: сборка предметов героя ---
        items_panel = QFrame()
        items_panel.setObjectName("Card")
        items_panel.setMinimumWidth(330)
        items_layout = QVBoxLayout(items_panel)
        items_layout.setContentsMargins(12, 12, 12, 12)
        items_layout.setSpacing(8)

        self.items_title_lbl = QLabel("Популярные предметы")
        self.items_title_lbl.setObjectName("SectionTitle")
        items_layout.addWidget(self.items_title_lbl)

        self.items_hint_lbl = QLabel("Кликните по герою слева (двойной клик — загрузить билд из STRATZ)")
        self.items_hint_lbl.setObjectName("MutedLabel")
        self.items_hint_lbl.setWordWrap(True)
        items_layout.addWidget(self.items_hint_lbl)

        self.sync_items_btn = QPushButton("Загрузить билд героя (1 запрос)")
        self.sync_items_btn.setEnabled(False)
        self.sync_items_btn.clicked.connect(self._emit_sync_hero_items)
        items_layout.addWidget(self.sync_items_btn)

        self.items_table = QTableWidget(0, 4)
        self.items_table.setHorizontalHeaderLabels(["Предмет", "Мин.", "Покупки", "WR %"])
        self.items_table.setIconSize(ITEM_ICON_SIZE)
        self.items_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.items_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.items_table.setAlternatingRowColors(True)
        self.items_table.setWordWrap(False)
        self.items_table.verticalHeader().setVisible(False)
        self.items_table.verticalHeader().setDefaultSectionSize(34)

        ihdr = self.items_table.horizontalHeader()
        ihdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ihdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        ihdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        ihdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        items_layout.addWidget(self.items_table, 1)

        splitter.addWidget(self.table)
        splitter.addWidget(items_panel)
        splitter.setSizes([720, 360])

        root.addWidget(splitter, 1)

    def current_bracket(self) -> str:
        return str(self.bracket_combo.currentData() or "ALL")

    def current_position(self) -> str:
        return str(self.position_combo.currentData() or "ALL")

    def _emit_sync_slice(self) -> None:
        self.request_sync_meta.emit(self.current_bracket(), self.current_position())

    def _emit_sync_hero_items(self) -> None:
        if self._selected_hero_id:
            self.request_sync_hero_items.emit(
                self._selected_hero_id, self.current_bracket(), self.current_position()
            )

    def _reload_table_only(self) -> None:
        self.refresh_from_db(self._current_game_mode)

    def _on_hero_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        name_item = self.table.item(row, 0)
        if not name_item:
            return
        hid = name_item.data(Qt.ItemDataRole.UserRole)
        if hid is None:
            return
        self._selected_hero_id = int(hid)
        self._selected_hero_name = name_item.text()
        self.sync_items_btn.setEnabled(True)
        self._refresh_items_panel()

    def _on_hero_double_clicked(self, _row: int, _col: int) -> None:
        self._on_hero_selected()
        if self._selected_hero_id:
            self._emit_sync_hero_items()

    def _refresh_items_panel(self) -> None:
        if not self._selected_hero_id:
            self.items_table.setRowCount(0)
            return

        bracket = self.current_bracket()
        position = self.current_position()
        self.items_title_lbl.setText(f"Предметы: {self._selected_hero_name}")
        builds = self.db.get_hero_item_builds(
            hero_id=self._selected_hero_id,
            bracket_id=bracket,
            position_id=position,
            limit=20,
        )
        # Если для конкретного фильтра еще не загружено — пробуем показать кэш ALL/ALL
        if not builds and (bracket != "ALL" or position != "ALL"):
            builds = self.db.get_hero_item_builds(
                hero_id=self._selected_hero_id,
                bracket_id="ALL",
                position_id="ALL",
                limit=20,
            )

        if builds:
            self.items_hint_lbl.setText(
                f"Топ-{len(builds)} предметов из локальной БД ({builds[0].bracket_id}/{builds[0].position_id})"
            )
        else:
            self.items_hint_lbl.setText(
                "Сборка еще не загружена в БД. Нажмите кнопку ниже или дважды кликните по герою."
            )

        self.items_table.setRowCount(len(builds))
        for idx, b in enumerate(builds):
            it_item = QTableWidgetItem(self.icons.item_icon(b.item_internal_name), b.item_name)
            min_item = QTableWidgetItem(f"{b.avg_minute:.0f}м")
            min_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            cnt_item = QTableWidgetItem(f"{b.match_count:,}".replace(",", " "))
            cnt_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wr_item = QTableWidgetItem(f"{b.win_rate:.1f}%")
            wr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if b.win_rate >= 54.0:
                wr_item.setForeground(QColor("#4cd964"))
            elif b.win_rate <= 46.0:
                wr_item.setForeground(QColor("#ff6b6b"))

            self.items_table.setItem(idx, 0, it_item)
            self.items_table.setItem(idx, 1, min_item)
            self.items_table.setItem(idx, 2, cnt_item)
            self.items_table.setItem(idx, 3, wr_item)

    def refresh_from_db(self, game_mode: str) -> None:
        self._current_game_mode = game_mode
        bracket = self.current_bracket()
        position = self.current_position()
        search = self.search_input.text()

        mode_label = GAME_MODES_BY_CODE[game_mode].label if game_mode in GAME_MODES_BY_CODE else game_mode
        self.title_lbl.setText(f"Метовые герои — {mode_label}")

        rows = self.db.get_meta_stats(
            game_mode=game_mode,
            bracket_id=bracket,
            position_id=position,
            search_text=search,
        )
        last_ts = self.db.get_meta_last_updated(game_mode, bracket, position)

        if rows:
            self.meta_info_lbl.setText(f"Героев: {len(rows)} | Обновлено (UTC): {last_ts or '—'}")
        else:
            self.meta_info_lbl.setText(
                "Нет данных для этого фильтра в БД — нажмите «Обновить» или «Загрузить срез»."
            )

        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))

        for idx, r in enumerate(rows):
            name_item = QTableWidgetItem(self.icons.hero_icon(r.hero_internal_name), r.hero_name)
            name_item.setData(Qt.ItemDataRole.UserRole, r.hero_id)
            attr_item = QTableWidgetItem(r.primary_attr or "—")

            matches_item = NumericTableItem(f"{r.match_count:,}".replace(",", " "), r.match_count)
            matches_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wins_item = NumericTableItem(f"{r.win_count:,}".replace(",", " "), r.win_count)
            wins_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wr_item = NumericTableItem(f"{r.win_rate:.2f}%", r.win_rate)
            wr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if r.win_rate >= 52.0:
                wr_item.setForeground(QColor("#4cd964"))
            elif r.win_rate <= 47.0:
                wr_item.setForeground(QColor("#ff6b6b"))

            pr_item = NumericTableItem(f"{r.pick_rate:.2f}%", r.pick_rate)
            pr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            sign = "+" if r.win_rate_delta > 0 else ""
            delta_item = NumericTableItem(f"{sign}{r.win_rate_delta:.2f}%", r.win_rate_delta)
            delta_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if r.win_rate_delta >= 0.5:
                delta_item.setForeground(QColor("#4cd964"))
            elif r.win_rate_delta <= -0.5:
                delta_item.setForeground(QColor("#ff6b6b"))

            status_text = "NEW" if r.is_new else ("META ↑" if r.win_rate >= 52.5 and r.win_rate_delta > 0 else "—")
            status_item = QTableWidgetItem(status_text)
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if r.is_new:
                status_item.setForeground(QColor("#f0b429"))
            elif status_text == "META ↑":
                status_item.setForeground(QColor("#4cd964"))

            self.table.setItem(idx, 0, name_item)
            self.table.setItem(idx, 1, attr_item)
            self.table.setItem(idx, 2, matches_item)
            self.table.setItem(idx, 3, wins_item)
            self.table.setItem(idx, 4, wr_item)
            self.table.setItem(idx, 5, pr_item)
            self.table.setItem(idx, 6, delta_item)
            self.table.setItem(idx, 7, status_item)

        self.table.setSortingEnabled(True)
        # Сортировка по умолчанию: Винрейт % по убыванию
        self.table.sortItems(4, Qt.SortOrder.DescendingOrder)

        # Если герой еще не выбран, автоматически выбираем первого из топа
        if self._selected_hero_id is None and rows:
            first_item = self.table.item(0, 0)
            if first_item:
                self._selected_hero_id = int(first_item.data(Qt.ItemDataRole.UserRole))
                self._selected_hero_name = first_item.text()
                self.sync_items_btn.setEnabled(True)

        self._refresh_items_panel()
