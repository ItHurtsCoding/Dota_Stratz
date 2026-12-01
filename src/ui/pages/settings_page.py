from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.config import (
    APP_VERSION,
    DB_PATH,
    IMAGES_DIR,
    STRATZ_LIMIT_PER_DAY,
    STRATZ_LIMIT_PER_HOUR,
    format_relative_time,
    get_stratz_token,
    save_stratz_token,
)
from src.database.db import DatabaseManager
from src.ui.icon_cache import IconCache


class SettingsPage(QWidget):
    """Вкладка 4: Настройки API-ключа, квот STRATZ, локальных иконок и БД."""

    token_saved = Signal()
    request_download_assets = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        title = QLabel(f"Настройки и диагностика · v{APP_VERSION}")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        # 1. STRATZ API ключ
        token_card = QFrame()
        token_card.setObjectName("Card")
        t_lay = QVBoxLayout(token_card)
        t_lay.setContentsMargins(16, 14, 16, 14)
        t_lay.setSpacing(8)

        t_hdr = QLabel("STRATZ GraphQL API токен")
        t_hdr.setObjectName("SectionTitle")
        t_sub = QLabel("Бесплатный токен можно получить на stratz.com/api (вход через Steam). Сохраняется локально в .env.")
        t_sub.setObjectName("MutedLabel")
        t_sub.setWordWrap(True)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("Вставьте JWT-токен STRATZ...")
        self.token_input.setText(get_stratz_token())

        self.toggle_btn = QPushButton("Показать")
        self.toggle_btn.clicked.connect(self._toggle_visibility)

        self.save_btn = QPushButton("Сохранить ключ")
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.clicked.connect(self._save_token)

        row.addWidget(self.token_input, 1)
        row.addWidget(self.toggle_btn)
        row.addWidget(self.save_btn)

        self.token_status_lbl = QLabel("")
        self.token_status_lbl.setObjectName("MutedLabel")

        t_lay.addWidget(t_hdr)
        t_lay.addWidget(t_sub)
        t_lay.addLayout(row)
        t_lay.addWidget(self.token_status_lbl)
        root.addWidget(token_card)

        # 2. Монитор квот STRATZ API
        quota_card = QFrame()
        quota_card.setObjectName("Card")
        q_lay = QVBoxLayout(quota_card)
        q_lay.setContentsMargins(16, 14, 16, 14)
        q_lay.setSpacing(8)

        q_hdr = QLabel("Монитор лимитов STRATZ API")
        q_hdr.setObjectName("SectionTitle")
        q_lay.addWidget(q_hdr)

        self.hour_lbl = QLabel("Часовой лимит:")
        self.hour_lbl.setObjectName("MutedLabel")
        self.hour_bar = QProgressBar()
        self.hour_bar.setRange(0, STRATZ_LIMIT_PER_HOUR)

        self.day_lbl = QLabel("Суточный лимит:")
        self.day_lbl.setObjectName("MutedLabel")
        self.day_bar = QProgressBar()
        self.day_bar.setRange(0, STRATZ_LIMIT_PER_DAY)

        self.usage_details_lbl = QLabel("")
        self.usage_details_lbl.setObjectName("MutedLabel")
        self.usage_details_lbl.setWordWrap(True)

        q_lay.addWidget(self.hour_lbl)
        q_lay.addWidget(self.hour_bar)
        q_lay.addWidget(self.day_lbl)
        q_lay.addWidget(self.day_bar)
        q_lay.addWidget(self.usage_details_lbl)
        root.addWidget(quota_card)

        # 3. Локальные иконки и база данных
        storage_card = QFrame()
        storage_card.setObjectName("Card")
        s_lay = QVBoxLayout(storage_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_lay.setSpacing(10)

        s_hdr = QLabel("Локальные файлы: иконки и SQLite БД")
        s_hdr.setObjectName("SectionTitle")
        s_lay.addWidget(s_hdr)

        s_row = QHBoxLayout()
        self.icons_info_lbl = QLabel("")
        self.icons_info_lbl.setObjectName("MutedLabel")
        self.download_icons_btn = QPushButton("Докачать недостающие иконки")
        self.download_icons_btn.clicked.connect(self.request_download_assets.emit)
        s_row.addWidget(self.icons_info_lbl, 1)
        s_row.addWidget(self.download_icons_btn)

        self.db_info_lbl = QLabel("")
        self.db_info_lbl.setObjectName("MutedLabel")
        self.db_info_lbl.setWordWrap(True)

        s_lay.addLayout(s_row)
        s_lay.addWidget(self.db_info_lbl)
        root.addWidget(storage_card)

        root.addStretch(1)

    def _toggle_visibility(self) -> None:
        if self.token_input.echoMode() == QLineEdit.EchoMode.Password:
            self.token_input.setEchoMode(QLineEdit.EchoMode.Normal)
            self.toggle_btn.setText("Скрыть")
        else:
            self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.toggle_btn.setText("Показать")

    def _save_token(self) -> None:
        token = self.token_input.text().strip()
        save_stratz_token(token)
        if not token:
            QMessageBox.warning(
                self,
                "Ключ очищен",
                "STRATZ_API_TOKEN очищен. Приложение будет использовать только Valve Datafeed до ввода ключа.",
            )
        else:
            QMessageBox.information(
                self,
                "Ключ сохранен",
                "STRATZ_API_TOKEN сохранен в .env. Нажмите «Обновить» в верхней панели.",
            )
        self.token_saved.emit()

    def refresh_from_db(self, _game_mode: str = "") -> None:
        has_token = bool(get_stratz_token())
        self.token_status_lbl.setText(
            "Статус токена: активен" if has_token else "Статус токена: не задан"
        )

        usage = self.db.get_api_usage_summary()
        lim_h = int(self.db.get_meta("stratz_x-ratelimit-limit-hour") or STRATZ_LIMIT_PER_HOUR)
        rem_h = int(self.db.get_meta("stratz_x-ratelimit-remaining-hour") or max(0, lim_h - usage.stratz_last_hour))
        lim_d = int(self.db.get_meta("stratz_x-ratelimit-limit-day") or STRATZ_LIMIT_PER_DAY)
        rem_d = int(self.db.get_meta("stratz_x-ratelimit-remaining-day") or max(0, lim_d - usage.stratz_today))

        self.hour_bar.setRange(0, max(1, lim_h))
        self.hour_bar.setValue(min(lim_h, max(0, rem_h)))
        self.hour_bar.setFormat(f"Осталось {rem_h} из {lim_h}")
        self.hour_lbl.setText(f"Часовой лимит STRATZ (потрачено нами за час: {usage.stratz_last_hour})")

        self.day_bar.setRange(0, max(1, lim_d))
        self.day_bar.setValue(min(lim_d, max(0, rem_d)))
        self.day_bar.setFormat(f"Осталось {rem_d} из {lim_d}")
        self.day_lbl.setText(f"Суточный лимит STRATZ (потрачено нами сегодня: {usage.stratz_today})")

        err_text = f"\nПоследняя ошибка API: {usage.last_error}" if usage.last_error else ""
        self.usage_details_lbl.setText(
            f"Всего запросов за всё время — STRATZ: {usage.stratz_total} | Valve Datafeed сегодня: {usage.valve_today}{err_text}"
        )

        h_cnt, i_cnt = self.icons.assets.count_cached_icons()
        self.icons_info_lbl.setText(
            f"Папка иконок: {IMAGES_DIR}  (героев: {h_cnt}, предметов: {i_cnt} · 0 квот STRATZ)"
        )

        self.db_info_lbl.setText(
            f"Файл БД: {DB_PATH} (срезов меты: {self.db.count_meta_rows()})\n"
            f"Последнее обновление — Константы: {format_relative_time(usage.last_sync_constants)} | "
            f"Мета: {format_relative_time(usage.last_sync_meta)} | "
            f"Команда: {format_relative_time(usage.last_sync_team)}"
        )
