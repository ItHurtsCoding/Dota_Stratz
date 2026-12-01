from __future__ import annotations

import json
import os
import time
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.api.stratz_client import StratzClient
from src.api.valve_client import ValveDatafeedClient
from src.config import (
    APP_VERSION,
    DATA_DIR,
    DB_PATH,
    IMAGES_DIR,
    STRATZ_LIMIT_PER_DAY,
    STRATZ_LIMIT_PER_HOUR,
    format_relative_time,
    get_auto_sync_on_startup,
    get_cache_ttl_minutes,
    get_stratz_token,
    save_env_setting,
    save_stratz_token,
)
from src.database.db import DatabaseManager
from src.ui.fonts import DEFAULT_FONT_PRESET, FONT_PRESETS
from src.ui.icon_cache import IconCache

THEME_OPTIONS: tuple[tuple[str, str], ...] = (
    ("dark", "Тёмная (STRATZ Dark)"),
    ("oled", "Глубокая чёрная (OLED)"),
    ("light", "Светлая (Daylight)"),
)

FONT_SCALE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("0.9", "Компактный (90%)"),
    ("1.0", "Стандартный (100%)"),
    ("1.15", "Крупный (115%)"),
)

STARTUP_TAB_OPTIONS: tuple[tuple[str, str], ...] = (
    ("0", "Обзор"),
    ("1", "Мета и билды"),
    ("2", "Команда"),
    ("3", "Матчи"),
    ("4", "Билды 7k+"),
    ("5", "Draft Simulator 9000"),
)

TTL_OPTIONS: tuple[tuple[int, str], ...] = (
    (15, "15 минут"),
    (30, "30 минут"),
    (60, "60 минут (рекомендуется)"),
    (180, "3 часа (макс. экономия)"),
)


class SettingsPage(QWidget):
    """Вкладка Настройки: тема, масштаб шрифта, автоматизация, API-ключ, квоты, бэкапы и журнал API."""

    token_saved = Signal()
    request_download_assets = Signal()
    appearance_changed = Signal(str, float, str)  # theme, font_scale, font_preset
    data_changed = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(20, 16, 20, 20)
        root.setSpacing(14)
        scroll.setWidget(content)

        title = QLabel(f"Настройки и диагностика · v{APP_VERSION}")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        # ------------------------------------------------------------------
        # 1. Оформление и поведение приложения
        # ------------------------------------------------------------------
        ui_card = QFrame()
        ui_card.setObjectName("Card")
        u_lay = QVBoxLayout(ui_card)
        u_lay.setContentsMargins(16, 14, 16, 14)
        u_lay.setSpacing(10)

        u_hdr = QLabel("Оформление и запуск")
        u_hdr.setObjectName("SectionTitle")
        u_lay.addWidget(u_hdr)

        row_ui = QHBoxLayout()
        row_ui.setSpacing(12)

        self.theme_combo = QComboBox()
        for code, lbl in THEME_OPTIONS:
            self.theme_combo.addItem(lbl, code)
        self.theme_combo.currentIndexChanged.connect(self._on_appearance_changed)

        self.scale_combo = QComboBox()
        for code, lbl in FONT_SCALE_OPTIONS:
            self.scale_combo.addItem(lbl, code)
        self.scale_combo.currentIndexChanged.connect(self._on_appearance_changed)

        self.font_preset_combo = QComboBox()
        for code, lbl, _ui, _disp in FONT_PRESETS:
            self.font_preset_combo.addItem(lbl, code)
        self.font_preset_combo.currentIndexChanged.connect(self._on_appearance_changed)

        self.startup_tab_combo = QComboBox()
        for code, lbl in STARTUP_TAB_OPTIONS:
            self.startup_tab_combo.addItem(lbl, code)
        self.startup_tab_combo.currentIndexChanged.connect(self._on_startup_tab_changed)

        row_ui.addWidget(QLabel("Тема:"))
        row_ui.addWidget(self.theme_combo, 1)
        row_ui.addWidget(QLabel("Шрифт:"))
        row_ui.addWidget(self.font_preset_combo, 2)
        row_ui.addWidget(QLabel("Размер:"))
        row_ui.addWidget(self.scale_combo, 1)
        row_ui.addWidget(QLabel("Старт:"))
        row_ui.addWidget(self.startup_tab_combo, 1)
        u_lay.addLayout(row_ui)

        # Автообновление и TTL кэша
        row_auto = QHBoxLayout()
        row_auto.setSpacing(14)
        self.auto_sync_chk = QCheckBox("Автообновление данных при запуске приложения")
        self.auto_sync_chk.toggled.connect(self._on_auto_sync_toggled)

        self.ttl_combo = QComboBox()
        for mins, lbl in TTL_OPTIONS:
            self.ttl_combo.addItem(lbl, mins)
        self.ttl_combo.currentIndexChanged.connect(self._on_ttl_changed)

        row_auto.addWidget(self.auto_sync_chk)
        row_auto.addStretch(1)
        row_auto.addWidget(QLabel("Срок жизни кэша (TTL):"))
        row_auto.addWidget(self.ttl_combo)
        u_lay.addLayout(row_auto)
        root.addWidget(ui_card)

        # ------------------------------------------------------------------
        # 2. STRATZ API ключ + проверка соединения
        # ------------------------------------------------------------------
        token_card = QFrame()
        token_card.setObjectName("Card")
        t_lay = QVBoxLayout(token_card)
        t_lay.setContentsMargins(16, 14, 16, 14)
        t_lay.setSpacing(8)

        t_hdr = QLabel("STRATZ GraphQL API токен")
        t_hdr.setObjectName("SectionTitle")
        t_sub = QLabel(
            "Бесплатный токен можно получить на "
            "<a href='https://stratz.com/api' style='color:#7dd3fc; font-weight:700;'>https://stratz.com/api</a> "
            "(вход через Steam). Сохраняется только локально в <code>.env</code>."
        )
        t_sub.setTextFormat(Qt.TextFormat.RichText)
        t_sub.setOpenExternalLinks(True)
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

        self.ping_btn = QPushButton("Проверить связь")
        self.ping_btn.clicked.connect(self._check_connection)

        row.addWidget(self.token_input, 1)
        row.addWidget(self.toggle_btn)
        row.addWidget(self.save_btn)
        row.addWidget(self.ping_btn)

        self.token_status_lbl = QLabel("")
        self.token_status_lbl.setObjectName("MutedLabel")

        t_lay.addWidget(t_hdr)
        t_lay.addWidget(t_sub)
        t_lay.addLayout(row)
        t_lay.addWidget(self.token_status_lbl)
        root.addWidget(token_card)

        # ------------------------------------------------------------------
        # 3. Монитор квот STRATZ API + Журнал последних запросов
        # ------------------------------------------------------------------
        quota_card = QFrame()
        quota_card.setObjectName("Card")
        q_lay = QVBoxLayout(quota_card)
        q_lay.setContentsMargins(16, 14, 16, 14)
        q_lay.setSpacing(8)

        q_hdr = QLabel("Монитор лимитов и журнал запросов STRATZ API")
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

        self.api_log_table = QTableWidget(0, 5)
        self.api_log_table.setHorizontalHeaderLabels(["Время (UTC)", "Провайдер", "Операция", "Статус", "мс"])
        self.api_log_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.api_log_table.setAlternatingRowColors(True)
        self.api_log_table.verticalHeader().setVisible(False)
        self.api_log_table.verticalHeader().setDefaultSectionSize(26)
        self.api_log_table.setMaximumHeight(175)
        lh = self.api_log_table.horizontalHeader()
        lh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        lh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        lh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        lh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        q_lay.addWidget(self.hour_lbl)
        q_lay.addWidget(self.hour_bar)
        q_lay.addWidget(self.day_lbl)
        q_lay.addWidget(self.day_bar)
        q_lay.addWidget(self.usage_details_lbl)
        q_lay.addWidget(self.api_log_table)
        root.addWidget(quota_card)

        # ------------------------------------------------------------------
        # 4. Управление данными, бэкап состава и очистка кэша
        # ------------------------------------------------------------------
        storage_card = QFrame()
        storage_card.setObjectName("Card")
        s_lay = QVBoxLayout(storage_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_lay.setSpacing(10)

        s_hdr = QLabel("Локальные файлы, экспорт команды и очистка кэша")
        s_hdr.setObjectName("SectionTitle")
        s_lay.addWidget(s_hdr)

        s_row = QHBoxLayout()
        self.icons_info_lbl = QLabel("")
        self.icons_info_lbl.setObjectName("MutedLabel")
        self.download_icons_btn = QPushButton("Докачать недостающие иконки")
        self.download_icons_btn.clicked.connect(self.request_download_assets.emit)
        self.open_folder_btn = QPushButton("Открыть папку БД")
        self.open_folder_btn.clicked.connect(self._open_data_folder)
        s_row.addWidget(self.icons_info_lbl, 1)
        s_row.addWidget(self.open_folder_btn)
        s_row.addWidget(self.download_icons_btn)

        # Экспорт / импорт команды + выборочная очистка кэша
        tools_row = QHBoxLayout()
        tools_row.setSpacing(8)
        self.export_team_btn = QPushButton("Экспорт команды (JSON)")
        self.export_team_btn.clicked.connect(self._export_team_json)
        self.import_team_btn = QPushButton("Импорт команды (JSON)")
        self.import_team_btn.clicked.connect(self._import_team_json)

        clr_builds_btn = QPushButton("Очистить кэш билдов")
        clr_builds_btn.setObjectName("GhostButton")
        clr_builds_btn.clicked.connect(lambda: self._clear_cache("builds", "билдов"))

        clr_mu_btn = QPushButton("Очистить синергии")
        clr_mu_btn.setObjectName("GhostButton")
        clr_mu_btn.clicked.connect(lambda: self._clear_cache("matchups", "синергий Draft Simulator"))

        clr_meta_btn = QPushButton("Очистить кэш меты")
        clr_meta_btn.setObjectName("GhostButton")
        clr_meta_btn.clicked.connect(lambda: self._clear_cache("meta", "срезов меты"))

        tools_row.addWidget(self.export_team_btn)
        tools_row.addWidget(self.import_team_btn)
        tools_row.addStretch(1)
        tools_row.addWidget(clr_builds_btn)
        tools_row.addWidget(clr_mu_btn)
        tools_row.addWidget(clr_meta_btn)

        self.db_info_lbl = QLabel("")
        self.db_info_lbl.setObjectName("MutedLabel")
        self.db_info_lbl.setWordWrap(True)

        s_lay.addLayout(s_row)
        s_lay.addLayout(tools_row)
        s_lay.addWidget(self.db_info_lbl)
        root.addWidget(storage_card)
        root.addStretch(1)

    def _on_appearance_changed(self) -> None:
        theme = str(self.theme_combo.currentData() or "dark")
        scale = float(self.scale_combo.currentData() or "1.0")
        font_preset = str(self.font_preset_combo.currentData() or DEFAULT_FONT_PRESET)
        self.db.set_meta("ui_theme", theme)
        self.db.set_meta("ui_font_scale", str(scale))
        self.db.set_meta("ui_font_preset", font_preset)
        self.appearance_changed.emit(theme, scale, font_preset)

    def _on_startup_tab_changed(self) -> None:
        val = str(self.startup_tab_combo.currentData() or "0")
        self.db.set_meta("startup_tab_index", val)

    def _on_auto_sync_toggled(self, checked: bool) -> None:
        save_env_setting("AUTO_SYNC_ON_STARTUP", "true" if checked else "false")

    def _on_ttl_changed(self) -> None:
        mins = int(self.ttl_combo.currentData() or 60)
        save_env_setting("CACHE_TTL_MINUTES", str(mins))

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

    def _check_connection(self) -> None:
        parts: list[str] = []
        # 1. Valve Datafeed (0 квот STRATZ)
        try:
            t0 = time.perf_counter()
            _, st, ms = ValveDatafeedClient(timeout=8.0).fetch_patches("english")
            parts.append(f"Valve Datafeed: OK (HTTP {st}, {ms or int((time.perf_counter()-t0)*1000)} мс)")
        except Exception as exc:
            parts.append(f"Valve Datafeed: Ошибка ({exc})")

        # 2. STRATZ (легчайший запрос __typename — 1 запрос)
        token = get_stratz_token()
        if not token:
            parts.append("STRATZ API: токен не задан")
        else:
            try:
                res = StratzClient(token=token, timeout=10.0).execute_query("{ __typename }")
                parts.append(f"STRATZ GraphQL: OK (HTTP {res.status_code}, {res.duration_ms} мс)")
            except Exception as exc:
                parts.append(f"STRATZ GraphQL: Ошибка ({exc})")

        self.token_status_lbl.setText("  |  ".join(parts))

    def _open_data_folder(self) -> None:
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(DATA_DIR))
        except Exception as exc:
            QMessageBox.warning(self, "Папка данных", f"Не удалось открыть папку: {exc}")

    def _export_team_json(self) -> None:
        members = self.db.get_team_members()
        if not members:
            QMessageBox.information(self, "Экспорт", "Состав команды пуст.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт состава команды", str(DATA_DIR / "team_roster.json"), "JSON (*.json)"
        )
        if not path:
            return
        payload = [
            {
                "slot": m.slot,
                "steam_account_id": m.steam_account_id,
                "custom_name": m.custom_name,
                "role_note": m.role_note,
            }
            for m in members
        ]
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(self, "Экспорт выполнен", f"Сохранено игроков: {len(payload)} в {path}")

    def _import_team_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Импорт состава команды", str(DATA_DIR), "JSON (*.json)"
        )
        if not path:
            return
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("Ожидался JSON-список игроков")
            imported = 0
            for item in raw:
                sid = int(item.get("steam_account_id") or 0)
                if sid <= 0:
                    continue
                self.db.add_or_update_team_member(
                    steam_account_id=sid,
                    custom_name=str(item.get("custom_name") or f"Игрок {sid}"),
                    role_note=str(item.get("role_note") or ""),
                    slot=int(item.get("slot") or 0),
                )
                imported += 1
            QMessageBox.information(self, "Импорт выполнен", f"Загружено игроков: {imported}.")
            self.data_changed.emit()
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка импорта", str(exc))

    def _clear_cache(self, category: str, ru_name: str) -> None:
        removed = self.db.clear_cache_category(category)
        QMessageBox.information(
            self,
            "Кэш очищен",
            f"Очищен кэш {ru_name} (удалено записей: {removed}). Состав команды и матчи не затронуты.",
        )
        self.data_changed.emit()

    def refresh_from_db(self, _game_mode: str = "") -> None:
        # Восстанавливаем UI-контролы оформления и автоматизации без рекурсивных сигналов
        saved_theme = self.db.get_meta("ui_theme", "dark")
        saved_scale = self.db.get_meta("ui_font_scale", "1.0")
        saved_font = self.db.get_meta("ui_font_preset", DEFAULT_FONT_PRESET)
        saved_tab = self.db.get_meta("startup_tab_index", "0")

        for combo, target in (
            (self.theme_combo, saved_theme),
            (self.scale_combo, saved_scale),
            (self.font_preset_combo, saved_font),
            (self.startup_tab_combo, saved_tab),
        ):
            combo.blockSignals(True)
            idx = combo.findData(target)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)

        self.auto_sync_chk.blockSignals(True)
        self.auto_sync_chk.setChecked(get_auto_sync_on_startup())
        self.auto_sync_chk.blockSignals(False)

        self.ttl_combo.blockSignals(True)
        ttl_idx = self.ttl_combo.findData(get_cache_ttl_minutes())
        if ttl_idx >= 0:
            self.ttl_combo.setCurrentIndex(ttl_idx)
        self.ttl_combo.blockSignals(False)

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

        # Журнал последних 8 API-запросов
        logs = self.db.get_recent_api_logs(limit=8)
        self.api_log_table.setRowCount(len(logs))
        for i, lg in enumerate(logs):
            self.api_log_table.setItem(i, 0, QTableWidgetItem(str(lg.get("created_at") or "")))
            self.api_log_table.setItem(i, 1, QTableWidgetItem(str(lg.get("provider") or "")))
            self.api_log_table.setItem(i, 2, QTableWidgetItem(str(lg.get("operation") or "")))
            st_code = int(lg.get("status_code") or 0)
            st_item = QTableWidgetItem(str(st_code) if st_code else "ERR")
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.api_log_table.setItem(i, 3, st_item)
            ms_item = QTableWidgetItem(f"{int(lg.get('duration_ms') or 0)}")
            ms_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.api_log_table.setItem(i, 4, ms_item)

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
