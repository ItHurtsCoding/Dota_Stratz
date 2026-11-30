from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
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

from src.config import (
    DB_PATH,
    GAME_MODES_BY_CODE,
    IMAGES_DIR,
    STRATZ_LIMIT_PER_DAY,
    STRATZ_LIMIT_PER_HOUR,
    get_stratz_token,
    save_stratz_token,
)
from src.database.db import DatabaseManager
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache


class StatCard(QFrame):
    def __init__(self, title: str, value: str = "—", subtitle: str = "") -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("CardTitle")
        self.value_lbl = QLabel(value)
        self.value_lbl.setObjectName("CardValue")
        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setObjectName("MutedLabel")

        layout.addWidget(self.title_lbl)
        layout.addWidget(self.value_lbl)
        layout.addWidget(self.sub_lbl)

    def set_data(self, value: str, subtitle: str = "") -> None:
        self.value_lbl.setText(value)
        self.sub_lbl.setText(subtitle)


class OverviewPage(QWidget):
    """Вкладка 1: Основная информация, новые герои, топ-5 меты, расход токенов, иконки и API ключ."""

    token_saved = Signal()
    request_download_assets = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(14)

        header = QLabel("Основная информация и состояние системы")
        header.setObjectName("SectionTitle")
        root.addWidget(header)

        # KPI карточки
        cards_row = QGridLayout()
        cards_row.setSpacing(12)

        self.patch_card = StatCard("Текущий патч Dota 2")
        self.heroes_card = StatCard("Герои и иконки")
        self.team_card = StatCard("Состав команды")
        self.quota_card = StatCard("Квота STRATZ API")

        cards_row.addWidget(self.patch_card, 0, 0)
        cards_row.addWidget(self.heroes_card, 0, 1)
        cards_row.addWidget(self.team_card, 0, 2)
        cards_row.addWidget(self.quota_card, 0, 3)
        root.addLayout(cards_row)

        # Средний ряд: Новые герои + Топ-5 меты
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        # Левый блок — Новые герои
        new_box = QFrame()
        new_box.setObjectName("Card")
        new_layout = QVBoxLayout(new_box)
        new_layout.setContentsMargins(14, 12, 14, 12)
        new_layout.setSpacing(8)
        new_title = QLabel("Последние добавленные герои (Valve Datafeed)")
        new_title.setObjectName("SectionTitle")
        new_layout.addWidget(new_title)

        self.new_heroes_table = QTableWidget(0, 3)
        self.new_heroes_table.setHorizontalHeaderLabels(["ID", "Герой", "Атрибут"])
        self.new_heroes_table.setIconSize(HERO_ICON_SIZE)
        self.new_heroes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.new_heroes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.new_heroes_table.setAlternatingRowColors(True)
        self.new_heroes_table.setWordWrap(False)
        self.new_heroes_table.verticalHeader().setVisible(False)
        self.new_heroes_table.verticalHeader().setDefaultSectionSize(38)
        nh_hdr = self.new_heroes_table.horizontalHeader()
        nh_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        nh_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        nh_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        new_layout.addWidget(self.new_heroes_table)

        # Правый блок — Топ-5 меты текущего режима
        top_box = QFrame()
        top_box.setObjectName("Card")
        top_layout = QVBoxLayout(top_box)
        top_layout.setContentsMargins(14, 12, 14, 12)
        top_layout.setSpacing(8)
        self.top_meta_title = QLabel("Топ-5 метовых героев")
        self.top_meta_title.setObjectName("SectionTitle")
        top_layout.addWidget(self.top_meta_title)

        self.top_meta_table = QTableWidget(0, 4)
        self.top_meta_table.setHorizontalHeaderLabels(["Герой", "Матчи (7д)", "Винрейт %", "Тренд 3д"])
        self.top_meta_table.setIconSize(HERO_ICON_SIZE)
        self.top_meta_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.top_meta_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.top_meta_table.setAlternatingRowColors(True)
        self.top_meta_table.setWordWrap(False)
        self.top_meta_table.verticalHeader().setVisible(False)
        self.top_meta_table.verticalHeader().setDefaultSectionSize(38)
        tm_hdr = self.top_meta_table.horizontalHeader()
        tm_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tm_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        tm_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        tm_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        top_layout.addWidget(self.top_meta_table)

        mid_row.addWidget(new_box, 10)
        mid_row.addWidget(top_box, 13)
        root.addLayout(mid_row, 1)

        # Нижний блок: Настройка STRATZ API ключа + Инфо о БД и иконках
        bottom_box = QFrame()
        bottom_box.setObjectName("Card")
        bottom_layout = QVBoxLayout(bottom_box)
        bottom_layout.setContentsMargins(14, 12, 14, 12)
        bottom_layout.setSpacing(8)

        token_title = QLabel("STRATZ API ключ, локальные иконки и состояние базы данных")
        token_title.setObjectName("SectionTitle")
        bottom_layout.addWidget(token_title)

        token_row = QHBoxLayout()
        token_row.setSpacing(8)
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("Вставьте STRATZ_API_TOKEN (JWT с https://stratz.com/api)...")
        self.token_input.setText(get_stratz_token())

        self.toggle_btn = QPushButton("Показать")
        self.toggle_btn.clicked.connect(self._toggle_token_visibility)

        self.save_token_btn = QPushButton("Сохранить ключ")
        self.save_token_btn.setObjectName("PrimaryButton")
        self.save_token_btn.clicked.connect(self._save_token)

        self.download_icons_btn = QPushButton("Докачать иконки (0 квот)")
        self.download_icons_btn.clicked.connect(self.request_download_assets.emit)

        token_row.addWidget(self.token_input, 1)
        token_row.addWidget(self.toggle_btn)
        token_row.addWidget(self.save_token_btn)
        token_row.addWidget(self.download_icons_btn)
        bottom_layout.addLayout(token_row)

        self.db_info_lbl = QLabel("")
        self.db_info_lbl.setObjectName("MutedLabel")
        self.db_info_lbl.setWordWrap(True)
        bottom_layout.addWidget(self.db_info_lbl)

        root.addWidget(bottom_box)

    def _toggle_token_visibility(self) -> None:
        if self.token_input.echoMode() == QLineEdit.EchoMode.Password:
            self.token_input.setEchoMode(QLineEdit.EchoMode.Normal)
            self.toggle_btn.setText("Скрыть")
        else:
            self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.toggle_btn.setText("Показать")

    def _save_token(self) -> None:
        token = self.token_input.text().strip()
        save_stratz_token(token)
        QMessageBox.information(
            self,
            "Ключ сохранен",
            "STRATZ_API_TOKEN сохранен в файл .env. Нажмите «Обновить данные», чтобы загрузить статистику.",
        )
        self.token_saved.emit()

    def refresh_from_db(self, game_mode: str) -> None:
        # 1. Патч
        patch = self.db.get_latest_patch()
        if patch:
            dt_str = (
                datetime.fromtimestamp(patch.release_timestamp, tz=timezone.utc).strftime("%Y-%m-%d")
                if patch.release_timestamp
                else "дата неизвестна"
            )
            self.patch_card.set_data(patch.version, f"Выход: {dt_str}")
        else:
            self.patch_card.set_data("Нет данных", "Нажмите «Обновить»")

        # 2. Герои и локальные иконки
        heroes = self.db.get_heroes()
        h_icons, i_icons = self.icons.assets.count_cached_icons()
        self.heroes_card.set_data(
            f"{len(heroes)} героев",
            f"Иконки D:\\images: {h_icons} гер. / {i_icons} предм.",
        )

        # 3. Команда
        members = self.db.get_team_members()
        self.team_card.set_data(f"{len(members)} игр.", "Управляйте на вкладке «Моя команда»")

        # 4. Расход токенов (реальные заголовки STRATZ + наш счетчик)
        usage = self.db.get_api_usage_summary()
        rem_h = self.db.get_meta("stratz_x-ratelimit-remaining-hour")
        lim_h = self.db.get_meta("stratz_x-ratelimit-limit-hour") or str(STRATZ_LIMIT_PER_HOUR)
        rem_d = self.db.get_meta("stratz_x-ratelimit-remaining-day")
        lim_d = self.db.get_meta("stratz_x-ratelimit-limit-day") or str(STRATZ_LIMIT_PER_DAY)
        if rem_h and rem_d:
            self.quota_card.set_data(
                f"Ост: {rem_h} / {lim_h} ч",
                f"Ост. день: {rem_d}/{lim_d} | Наших: {usage.stratz_today}",
            )
        else:
            self.quota_card.set_data(
                f"{usage.stratz_last_hour} / {STRATZ_LIMIT_PER_HOUR} ч",
                f"Сегодня: {usage.stratz_today}/{STRATZ_LIMIT_PER_DAY} | Valve: {usage.valve_today}",
            )

        # 5. Новые герои (с иконками)
        new_heroes = self.db.get_new_heroes(limit=5)
        self.new_heroes_table.setRowCount(len(new_heroes))
        for idx, h in enumerate(new_heroes):
            id_item = QTableWidgetItem(str(h.hero_id))
            id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            name_text = f"{h.label}  [NEW]" if h.is_new else h.label
            name_item = QTableWidgetItem(self.icons.hero_icon(h.name), name_text)
            if h.is_new:
                name_item.setForeground(QColor("#f0b429"))

            attr_item = QTableWidgetItem(h.primary_attr or "—")
            self.new_heroes_table.setItem(idx, 0, id_item)
            self.new_heroes_table.setItem(idx, 1, name_item)
            self.new_heroes_table.setItem(idx, 2, attr_item)

        # 6. Топ-5 меты в текущем режиме (с иконками)
        mode_label = GAME_MODES_BY_CODE[game_mode].label if game_mode in GAME_MODES_BY_CODE else game_mode
        self.top_meta_title.setText(f"Топ-5 метовых героев — {mode_label}")
        top_meta = self.db.get_meta_stats(game_mode=game_mode, bracket_id="ALL", position_id="ALL", limit=5)
        self.top_meta_table.setRowCount(len(top_meta))
        for idx, row in enumerate(top_meta):
            hero_item = QTableWidgetItem(self.icons.hero_icon(row.hero_internal_name), row.hero_name)
            m_item = QTableWidgetItem(f"{row.match_count:,}".replace(",", " "))
            m_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wr_item = QTableWidgetItem(f"{row.win_rate:.2f}%")
            wr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            wr_item.setForeground(QColor("#4cd964" if row.win_rate >= 51.0 else "#e6edf3"))

            delta_sign = "+" if row.win_rate_delta > 0 else ""
            d_item = QTableWidgetItem(f"{delta_sign}{row.win_rate_delta:.2f}%")
            d_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if row.win_rate_delta > 0:
                d_item.setForeground(QColor("#4cd964"))
            elif row.win_rate_delta < 0:
                d_item.setForeground(QColor("#ff6b6b"))

            self.top_meta_table.setItem(idx, 0, hero_item)
            self.top_meta_table.setItem(idx, 1, m_item)
            self.top_meta_table.setItem(idx, 2, wr_item)
            self.top_meta_table.setItem(idx, 3, d_item)

        # 7. Служебная инфа БД
        token_status = "Активен" if get_stratz_token() else "НЕ задан (работает только Valve Datafeed)"
        err_part = f" | Последняя ошибка: {usage.last_error}" if usage.last_error else ""
        self.db_info_lbl.setText(
            f"Токен STRATZ: {token_status} | БД: {DB_PATH} | Иконки: {IMAGES_DIR}\n"
            f"Синхронизация (UTC) — Константы: {usage.last_sync_constants} | "
            f"Мета: {usage.last_sync_meta} | Команда: {usage.last_sync_team}{err_part}"
        )
