from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.config import GAME_MODES_BY_CODE, format_season_rank, normalize_steam_id32
from src.database.db import DatabaseManager
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache
from src.ui.pages.meta_page import NumericTableItem


class TeamPage(QWidget):
    """Вкладка 3: Команда (список друзей по Steam ID, винрейты и пул героев с иконками)."""

    request_sync_team = Signal()
    team_changed = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._current_game_mode = "ALL_PICK_RANKED"
        self._selected_steam_id: int | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        top_row = QHBoxLayout()
        self.title_lbl = QLabel("Моя команда")
        self.title_lbl.setObjectName("SectionTitle")
        self.team_summary_lbl = QLabel("")
        self.team_summary_lbl.setObjectName("MutedLabel")
        top_row.addWidget(self.title_lbl)
        top_row.addStretch(1)
        top_row.addWidget(self.team_summary_lbl)
        root.addLayout(top_row)

        # Форма добавления участника команды
        add_card = QFrame()
        add_card.setObjectName("Card")
        add_layout = QHBoxLayout(add_card)
        add_layout.setContentsMargins(12, 10, 12, 10)
        add_layout.setSpacing(8)

        self.steam_id_input = QLineEdit()
        self.steam_id_input.setPlaceholderText("Steam ID (Friend ID или SteamID64)...")

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Имя / Ник в команде...")

        self.role_input = QLineEdit()
        self.role_input.setPlaceholderText("Роль (например: Pos 1 / Mid)...")

        self.add_btn = QPushButton("Добавить")
        self.add_btn.setObjectName("PrimaryButton")
        self.add_btn.clicked.connect(self._add_member)

        self.remove_btn = QPushButton("Удалить")
        self.remove_btn.clicked.connect(self._remove_selected_member)

        self.sync_team_btn = QPushButton("Обновить команду (1 запрос)")
        self.sync_team_btn.clicked.connect(self.request_sync_team.emit)

        add_layout.addWidget(self.steam_id_input, 2)
        add_layout.addWidget(self.name_input, 2)
        add_layout.addWidget(self.role_input, 1)
        add_layout.addWidget(self.add_btn)
        add_layout.addWidget(self.remove_btn)
        add_layout.addWidget(self.sync_team_btn)
        root.addWidget(add_card)

        # Сплиттер: сверху таблица игроков, снизу герои выбранного игрока
        splitter = QSplitter(Qt.Orientation.Vertical)

        # Таблица игроков команды
        self.team_table = QTableWidget(0, 8)
        self.team_table.setHorizontalHeaderLabels(
            [
                "Игрок",
                "Steam ID",
                "Роль",
                "Ранг",
                "Матчи",
                "Победы",
                "Винрейт %",
                "Сигнатурный герой",
            ]
        )
        self.team_table.setIconSize(HERO_ICON_SIZE)
        self.team_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.team_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.team_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.team_table.setAlternatingRowColors(True)
        self.team_table.setWordWrap(False)
        self.team_table.setSortingEnabled(True)
        self.team_table.verticalHeader().setVisible(False)
        self.team_table.verticalHeader().setDefaultSectionSize(36)

        thdr = self.team_table.horizontalHeader()
        thdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        thdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4, 5, 6):
            thdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        self.team_table.itemSelectionChanged.connect(self._on_player_selected)

        # Нижний контейнер: герои игрока
        heroes_container = QWidget()
        heroes_layout = QVBoxLayout(heroes_container)
        heroes_layout.setContentsMargins(0, 8, 0, 0)
        heroes_layout.setSpacing(6)

        self.player_heroes_lbl = QLabel("Выберите игрока выше, чтобы посмотреть его героев")
        self.player_heroes_lbl.setObjectName("SectionTitle")
        heroes_layout.addWidget(self.player_heroes_lbl)

        self.heroes_table = QTableWidget(0, 5)
        self.heroes_table.setHorizontalHeaderLabels(["Герой", "Матчи", "Победы", "Винрейт %", "Средний IMP"])
        self.heroes_table.setIconSize(HERO_ICON_SIZE)
        self.heroes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.heroes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.heroes_table.setAlternatingRowColors(True)
        self.heroes_table.setWordWrap(False)
        self.heroes_table.setSortingEnabled(True)
        self.heroes_table.verticalHeader().setVisible(False)
        self.heroes_table.verticalHeader().setDefaultSectionSize(36)

        hhdr = self.heroes_table.horizontalHeader()
        hhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 5):
            hhdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        heroes_layout.addWidget(self.heroes_table)

        splitter.addWidget(self.team_table)
        splitter.addWidget(heroes_container)
        splitter.setSizes([240, 320])

        root.addWidget(splitter, 1)

    def _add_member(self) -> None:
        raw_id = self.steam_id_input.text().strip()
        custom_name = self.name_input.text().strip()
        role_note = self.role_input.text().strip()

        if not raw_id:
            QMessageBox.warning(self, "Проверка", "Введите Steam Account ID игрока.")
            return
        try:
            sid32 = normalize_steam_id32(raw_id)
        except ValueError as exc:
            QMessageBox.warning(self, "Неверный Steam ID", str(exc))
            return

        if not custom_name:
            custom_name = f"Player {sid32}"

        self.db.add_or_update_team_member(sid32, custom_name, role_note)
        self.steam_id_input.clear()
        self.name_input.clear()
        self.role_input.clear()
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _remove_selected_member(self) -> None:
        row = self.team_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Удаление", "Сначала выберите игрока в таблице.")
            return
        sid_item = self.team_table.item(row, 1)
        if not sid_item:
            return
        sid = int(sid_item.text())
        self.db.remove_team_member(sid)
        if self._selected_steam_id == sid:
            self._selected_steam_id = None
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _on_player_selected(self) -> None:
        row = self.team_table.currentRow()
        if row < 0:
            return
        sid_item = self.team_table.item(row, 1)
        name_item = self.team_table.item(row, 0)
        if not sid_item:
            return
        self._selected_steam_id = int(sid_item.text())
        player_label = name_item.text() if name_item else str(self._selected_steam_id)
        self._load_player_heroes(self._selected_steam_id, player_label)

    def _load_player_heroes(self, steam_account_id: int, player_label: str) -> None:
        mode_label = (
            GAME_MODES_BY_CODE[self._current_game_mode].label
            if self._current_game_mode in GAME_MODES_BY_CODE
            else self._current_game_mode
        )
        stats = self.db.get_player_hero_stats(steam_account_id, self._current_game_mode, limit=120)
        self.player_heroes_lbl.setText(
            f"Пул героев: {player_label} — {mode_label} (героев: {len(stats)})"
        )

        self.heroes_table.setSortingEnabled(False)
        self.heroes_table.setRowCount(len(stats))
        for idx, hs in enumerate(stats):
            hero_item = QTableWidgetItem(self.icons.hero_icon(hs.hero_internal_name), hs.hero_name)
            self.heroes_table.setItem(idx, 0, hero_item)

            mc_item = NumericTableItem(str(hs.match_count), hs.match_count)
            mc_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wc_item = NumericTableItem(str(hs.win_count), hs.win_count)
            wc_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wr_item = NumericTableItem(f"{hs.win_rate:.2f}%", hs.win_rate)
            wr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if hs.win_rate >= 55.0:
                wr_item.setForeground(QColor("#4cd964"))
            elif hs.win_rate <= 45.0:
                wr_item.setForeground(QColor("#ff6b6b"))

            imp_item = NumericTableItem(f"{hs.imp:+.1f}", hs.imp)
            imp_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if hs.imp > 0:
                imp_item.setForeground(QColor("#4cd964"))
            elif hs.imp < 0:
                imp_item.setForeground(QColor("#ff6b6b"))

            self.heroes_table.setItem(idx, 1, mc_item)
            self.heroes_table.setItem(idx, 2, wc_item)
            self.heroes_table.setItem(idx, 3, wr_item)
            self.heroes_table.setItem(idx, 4, imp_item)

        self.heroes_table.setSortingEnabled(True)
        # Сортировка по умолчанию: Матчи по убыванию
        self.heroes_table.sortItems(1, Qt.SortOrder.DescendingOrder)

    def refresh_from_db(self, game_mode: str) -> None:
        self._current_game_mode = game_mode
        mode_label = GAME_MODES_BY_CODE[game_mode].label if game_mode in GAME_MODES_BY_CODE else game_mode
        self.title_lbl.setText(f"Моя команда — {mode_label}")

        summaries = self.db.get_team_summaries(game_mode=game_mode)
        total_m = sum(s.match_count for s in summaries)
        total_w = sum(s.win_count for s in summaries)
        avg_wr = (total_w / total_m * 100.0) if total_m > 0 else 0.0
        self.team_summary_lbl.setText(
            f"Игроков: {len(summaries)} | Суммарно матчей: {total_m} | Средний WR: {avg_wr:.1f}%"
        )

        self.team_table.setSortingEnabled(False)
        self.team_table.setRowCount(len(summaries))
        selected_label = ""

        for idx, s in enumerate(summaries):
            self.team_table.setItem(idx, 0, QTableWidgetItem(s.display_name))

            sid_item = NumericTableItem(str(s.steam_account_id), s.steam_account_id)
            sid_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.team_table.setItem(idx, 1, sid_item)

            self.team_table.setItem(idx, 2, QTableWidgetItem(s.role_note or "—"))
            self.team_table.setItem(idx, 3, QTableWidgetItem(format_season_rank(s.season_rank)))

            m_item = NumericTableItem(str(s.match_count), s.match_count)
            m_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.team_table.setItem(idx, 4, m_item)

            w_item = NumericTableItem(str(s.win_count), s.win_count)
            w_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.team_table.setItem(idx, 5, w_item)

            wr_item = NumericTableItem(f"{s.win_rate:.2f}%", s.win_rate)
            wr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if s.match_count > 0:
                if s.win_rate >= 52.0:
                    wr_item.setForeground(QColor("#4cd964"))
                elif s.win_rate <= 47.0:
                    wr_item.setForeground(QColor("#ff6b6b"))
            self.team_table.setItem(idx, 6, wr_item)

            sig_icon = self.icons.hero_icon(s.top_hero_internal_name)
            self.team_table.setItem(idx, 7, QTableWidgetItem(sig_icon, s.top_hero_name))

            if self._selected_steam_id == s.steam_account_id:
                selected_label = s.display_name

        self.team_table.setSortingEnabled(True)
        self.team_table.sortItems(6, Qt.SortOrder.DescendingOrder)

        if self._selected_steam_id is not None and selected_label:
            self._load_player_heroes(self._selected_steam_id, selected_label)
        elif summaries:
            self._selected_steam_id = summaries[0].steam_account_id
            self._load_player_heroes(summaries[0].steam_account_id, summaries[0].display_name)
        else:
            self.heroes_table.setRowCount(0)
            self.player_heroes_lbl.setText("Добавьте игроков команды (Steam ID), чтобы увидеть их статистику")
