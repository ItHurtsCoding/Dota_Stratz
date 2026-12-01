from __future__ import annotations

import json

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QCloseEvent, QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from src.config import (
    APP_ICON_ICO,
    APP_ICON_PNG,
    APP_VERSION,
    DEFAULT_TEAM_ROSTER_PATH,
    GAME_MODES,
    STRATZ_API_PORTAL_URL,
    format_relative_time,
    get_auto_sync_on_startup,
    get_stratz_token,
    save_stratz_token,
)
from src.database.db import DatabaseManager
from src.models.domain import SyncReport
from src.services.asset_manager import AssetManager
from src.services.sync_service import SyncService
from src.ui.fonts import DEFAULT_FONT_PRESET, load_app_fonts
from src.ui.icon_cache import IconCache
from src.ui.pages.builds_page import BuildsPage
from src.ui.pages.draft_simulator_page import DraftSimulatorPage
from src.ui.pages.matches_page import MatchesPage
from src.ui.pages.meta_page import MetaPage
from src.ui.pages.overview_page import OverviewPage
from src.ui.pages.settings_page import SettingsPage
from src.ui.pages.team_page import TeamPage
from src.ui.styles import DARK_STYLESHEET, build_stylesheet
from src.ui.workers import SyncWorker


class StratzTokenSetupDialog(QDialog):
    """Окно первичной настройки бесплатного STRATZ API ключа со ссылкой на stratz.com/api."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Требуется STRATZ API ключ")
        self.setMinimumWidth(520)
        self._saved_ok = False
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        title = QLabel("Не указан STRATZ API ключ")
        title.setStyleSheet(
            "font-family: 'Exo 2', 'Manrope', sans-serif; font-size: 17px; font-weight: 800; color: #f0b429;"
        )
        root.addWidget(title)

        desc = QLabel(
            "Для загрузки меты, билдов, статистики команды и разбора матчей нужен бесплатный "
            "<b>STRATZ API Token</b> (Default Token даёт 15 000 запросов в день).<br><br>"
            "<b>Как получить за 30 секунд:</b><br>"
            f"1. Перейдите на <a href='{STRATZ_API_PORTAL_URL}' style='color:#7dd3fc; font-weight:700;'>"
            f"{STRATZ_API_PORTAL_URL}</a> и войдите через Steam.<br>"
            "2. Нажмите <b>Create Token / Copy Token</b>.<br>"
            "3. Вставьте ключ в поле ниже — он сохранится только локально в ваш файл <code>.env</code>."
        )
        desc.setTextFormat(Qt.TextFormat.RichText)
        desc.setOpenExternalLinks(True)
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #dbe4f0; font-size: 12.5px; line-height: 1.45;")
        root.addWidget(desc)

        self.token_input = QLineEdit()
        self.token_input.setPlaceholderText("Вставьте ваш STRATZ API ключ (JWT-токен)...")
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.returnPressed.connect(self._on_save)
        root.addWidget(self.token_input)

        show_cb = QCheckBox("Показать ключ")
        show_cb.toggled.connect(
            lambda checked: self.token_input.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        root.addWidget(show_cb)

        btns = QHBoxLayout()
        btns.setSpacing(8)

        open_site_btn = QPushButton("Открыть stratz.com/api")
        open_site_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_site_btn.setStyleSheet(
            "QPushButton { background-color: #163247; color: #7dd3fc; border: 1px solid #38bdf8; "
            "border-radius: 6px; padding: 6px 12px; font-weight: 700; }"
            "QPushButton:hover { background-color: #1e4461; }"
        )
        open_site_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(STRATZ_API_PORTAL_URL)))

        later_btn = QPushButton("Позже")
        later_btn.setObjectName("GhostButton")
        later_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        later_btn.clicked.connect(self.reject)

        save_btn = QPushButton("Сохранить и обновить")
        save_btn.setObjectName("PrimaryButton")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._on_save)

        btns.addWidget(open_site_btn)
        btns.addStretch(1)
        btns.addWidget(later_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _on_save(self) -> None:
        raw = self.token_input.text().strip()
        if len(raw) < 20:
            QMessageBox.warning(
                self,
                "Некорректный ключ",
                f"Похоже, ключ слишком короткий или пустой.\n"
                f"Скопируйте полный JWT-токен на сайте {STRATZ_API_PORTAL_URL}",
            )
            return
        save_stratz_token(raw)
        self._saved_ok = True
        self.accept()


class MainWindow(QMainWindow):
    """Главное окно десктоп-приложения (Вариант A: Обзор / Мета / Команда / Настройки)."""

    def __init__(
        self,
        db: DatabaseManager,
        sync_service: SyncService,
        asset_manager: AssetManager | None = None,
    ) -> None:
        super().__init__()
        self.db = db
        self.sync_service = sync_service
        self.assets = asset_manager or AssetManager()
        self.icons = IconCache(self.assets)
        self._worker: SyncWorker | None = None
        self._pending_full_sync = False

        self.setWindowTitle(f"Dota 2 Meta & Team Tracker v{APP_VERSION}")
        self.resize(1420, 860)
        saved_theme = self.db.get_meta("ui_theme", "dark")
        saved_font = self.db.get_meta("ui_font_preset", DEFAULT_FONT_PRESET)
        load_app_fonts(preset_key=saved_font)
        try:
            saved_scale = float(self.db.get_meta("ui_font_scale", "1.0"))
        except ValueError:
            saved_scale = 1.0
        self.setStyleSheet(build_stylesheet(saved_theme, saved_scale, saved_font))
        for icon_path in (APP_ICON_ICO, APP_ICON_PNG):
            if icon_path.exists():
                self.setWindowIcon(QIcon(str(icon_path)))
                break

        self._build_ui()
        self._bootstrap_default_team_roster()
        self._restore_saved_mode()
        self._refresh_all_views()

        shortcut = QShortcut(QKeySequence("F5"), self)
        shortcut.activated.connect(self.trigger_full_sync)

        QTimer.singleShot(350, self._on_startup_sequence)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---------------- Верхняя панель ----------------
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(16, 10, 16, 10)
        top_layout.setSpacing(10)

        if APP_ICON_PNG.exists():
            logo_lbl = QLabel()
            logo_lbl.setFixedSize(28, 28)
            pix = QPixmap(str(APP_ICON_PNG)).scaled(
                28,
                28,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            logo_lbl.setPixmap(pix)
            top_layout.addWidget(logo_lbl)

        app_title = QLabel("DOTA 2 META TRACKER")
        app_title.setObjectName("AppTitle")
        top_layout.addWidget(app_title)

        self.sync_time_lbl = QLabel("")
        self.sync_time_lbl.setObjectName("MutedLabel")
        top_layout.addWidget(self.sync_time_lbl)
        top_layout.addStretch(1)

        top_layout.addWidget(QLabel("Режим:"))
        self.mode_combo = QComboBox()
        for gm in GAME_MODES:
            self.mode_combo.addItem(gm.label, gm.code)
        self.mode_combo.currentIndexChanged.connect(self._on_game_mode_changed)
        top_layout.addWidget(self.mode_combo)

        self.refresh_btn = QPushButton("Обновить (F5)")
        self.refresh_btn.setObjectName("PrimaryButton")
        self.refresh_btn.clicked.connect(self.trigger_full_sync)
        top_layout.addWidget(self.refresh_btn)

        outer.addWidget(top_bar)

        # ---------------- Предупреждение при отсутствии STRATZ API ключа ----------------
        self.token_banner = QFrame()
        self.token_banner.setStyleSheet(
            "QFrame { background-color: #2b1d10; border-bottom: 1px solid #8a561e; }"
        )
        tb_lay = QHBoxLayout(self.token_banner)
        tb_lay.setContentsMargins(16, 7, 16, 7)
        tb_lay.setSpacing(10)

        tb_text = QLabel(
            "<b>Внимание:</b> не указан STRATZ API ключ — данные меты, команды и матчей не загрузятся. "
            f"Получите бесплатный ключ на <a href='{STRATZ_API_PORTAL_URL}' "
            f"style='color:#7dd3fc; font-weight:700;'>{STRATZ_API_PORTAL_URL}</a> (вход через Steam)."
        )
        tb_text.setTextFormat(Qt.TextFormat.RichText)
        tb_text.setOpenExternalLinks(True)
        tb_text.setWordWrap(True)
        tb_text.setStyleSheet("border: none; color: #fde68a; font-size: 12px;")

        tb_open_btn = QPushButton("Получить ключ")
        tb_open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tb_open_btn.setStyleSheet(
            "QPushButton { background-color: #163247; color: #7dd3fc; border: 1px solid #38bdf8; "
            "border-radius: 5px; padding: 4px 10px; font-size: 11.5px; font-weight: 700; }"
            "QPushButton:hover { background-color: #1e4461; }"
        )
        tb_open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(STRATZ_API_PORTAL_URL)))

        tb_enter_btn = QPushButton("Ввести ключ")
        tb_enter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tb_enter_btn.setStyleSheet(
            "QPushButton { background-color: #d97706; color: #0f141b; border: none; "
            "border-radius: 5px; padding: 4px 11px; font-size: 11.5px; font-weight: 800; }"
            "QPushButton:hover { background-color: #f59e0b; }"
        )
        tb_enter_btn.clicked.connect(self.open_token_setup_dialog)

        tb_lay.addWidget(tb_text, 1)
        tb_lay.addWidget(tb_open_btn)
        tb_lay.addWidget(tb_enter_btn)
        self.token_banner.setVisible(not bool(get_stratz_token()))
        outer.addWidget(self.token_banner)

        # ---------------- Тело (Sidebar + Pages) ----------------
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(206)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(10, 14, 10, 12)
        side_layout.setSpacing(6)

        def _make_nav_button(label: str, page_idx: int, text_color: str) -> QPushButton:
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            # Цвет задается только тексту вкладки (и тонкой левой риске активной вкладки), фон остаётся тёмным
            btn.setStyleSheet(
                f"""
                QPushButton#NavButton {{
                    background-color: transparent;
                    border: none;
                    border-radius: 7px;
                    text-align: left;
                    padding: 10px 12px;
                    font-size: 13px;
                    font-weight: 600;
                    color: {text_color};
                }}
                QPushButton#NavButton:hover {{
                    background-color: #161f2b;
                    color: {text_color};
                }}
                QPushButton#NavButton[active="true"] {{
                    background-color: #1a2433;
                    color: {text_color};
                    font-weight: 700;
                    border-left: 3px solid {text_color};
                }}
                """
            )
            btn.clicked.connect(lambda _checked=False, idx=page_idx: self._switch_page(idx))
            return btn

        self.nav_buttons: list[QPushButton] = []
        main_nav = [
            ("Обзор", 0, "#f0b429"),
            ("Мета и билды", 1, "#58c4dc"),
            ("Команда", 2, "#56e37a"),
            ("Матчи", 3, "#ff8b5c"),
            ("Билды 7k+", 4, "#c084fc"),
            ("Draft Simulator 9000", 5, "#fb7185"),
        ]
        for text, page_idx, accent_hex in main_nav:
            btn = _make_nav_button(text, page_idx, accent_hex)
            side_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        side_layout.addStretch(1)

        settings_btn = _make_nav_button("Настройки", 6, "#94a3b8")
        side_layout.addWidget(settings_btn)
        self.nav_buttons.append(settings_btn)

        attr_lbl = QLabel(f"v{APP_VERSION} · STRATZ & Valve")
        attr_lbl.setObjectName("MutedLabel")
        attr_lbl.setContentsMargins(10, 6, 4, 0)
        side_layout.addWidget(attr_lbl)

        body.addWidget(sidebar)

        # Страницы
        self.stack = QStackedWidget()
        self.overview_page = OverviewPage(self.db, self.icons)
        self.meta_page = MetaPage(self.db, self.icons)
        self.team_page = TeamPage(self.db, self.icons)
        self.matches_page = MatchesPage(self.db, self.icons)
        self.builds_page = BuildsPage(self.db, self.icons)
        self.draft_page = DraftSimulatorPage(self.db, self.icons)
        self.settings_page = SettingsPage(self.db, self.icons)

        self.overview_page.open_meta_requested.connect(self._open_meta_with_position)
        self.overview_page.open_team_requested.connect(lambda: self._switch_page(2))
        self.overview_page.open_match_requested.connect(self._open_match_details)
        self.overview_page.open_pro_build_requested.connect(self._open_pro_build)
        self.overview_page.request_sync_overview_meta.connect(self.trigger_overview_meta_sync)
        self.meta_page.request_sync_meta.connect(self.trigger_meta_sync)
        self.meta_page.request_sync_hero_items.connect(self.trigger_hero_items_sync)
        self.team_page.request_sync_team.connect(self.trigger_team_sync)
        self.team_page.team_changed.connect(self._refresh_all_views)
        self.matches_page.request_sync_matches.connect(self.trigger_team_matches_sync)
        self.matches_page.request_sync_match_deep.connect(self.trigger_match_deep_sync)
        self.matches_page.team_changed.connect(self._refresh_all_views)
        self.builds_page.request_sync_pro_build.connect(self.trigger_pro_build_sync)
        self.draft_page.request_sync_draft_matchups.connect(self.trigger_draft_matchups_sync)
        self.draft_page.team_changed.connect(self._refresh_all_views)
        self.settings_page.token_saved.connect(self._refresh_all_views)
        self.settings_page.appearance_changed.connect(self._apply_appearance)
        self.settings_page.data_changed.connect(self._refresh_all_views)
        self.settings_page.request_download_assets.connect(self.trigger_assets_download)

        self.stack.addWidget(self.overview_page)
        self.stack.addWidget(self.meta_page)
        self.stack.addWidget(self.team_page)
        self.stack.addWidget(self.matches_page)
        self.stack.addWidget(self.builds_page)
        self.stack.addWidget(self.draft_page)
        self.stack.addWidget(self.settings_page)

        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Готово. Данные загружены из локальной БД.")

        try:
            start_tab = int(self.db.get_meta("startup_tab_index", "0"))
        except ValueError:
            start_tab = 0
        if not (0 <= start_tab < self.stack.count()):
            start_tab = 0
        self._switch_page(start_tab)
        central.setFocus()

    def _apply_appearance(self, theme: str, font_scale: float, font_preset: str = DEFAULT_FONT_PRESET) -> None:
        ui_fam, _disp = load_app_fonts(preset_key=font_preset)
        self.setStyleSheet(build_stylesheet(theme, font_scale, font_preset))
        self.status_bar.showMessage(
            f"Оформление обновлено (тема: {theme}, шрифт: {ui_fam}, масштаб: {int(font_scale * 100)}%)."
        )

    def _restore_saved_mode(self) -> None:
        saved = self.db.get_meta("selected_game_mode", "ALL_PICK_RANKED")
        idx = self.mode_combo.findData(saved)
        if idx >= 0:
            self.mode_combo.blockSignals(True)
            self.mode_combo.setCurrentIndex(idx)
            self.mode_combo.blockSignals(False)

    def current_game_mode(self) -> str:
        return str(self.mode_combo.currentData() or "ALL_PICK_RANKED")

    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _on_game_mode_changed(self) -> None:
        mode = self.current_game_mode()
        self.db.set_meta("selected_game_mode", mode)
        self._refresh_all_views()
        self.status_bar.showMessage(f"Режим: {self.mode_combo.currentText()}")

    def _refresh_all_views(self) -> None:
        mode = self.current_game_mode()
        self.overview_page.refresh_from_db(mode)
        self.meta_page.refresh_from_db(mode, auto_fetch=False)
        self.team_page.refresh_from_db(mode)
        self.matches_page.refresh_from_db(mode)
        self.builds_page.refresh_from_db(mode)
        self.draft_page.refresh_from_db(mode)
        self.settings_page.refresh_from_db(mode)

        last_meta = self.db.get_meta("last_sync_meta", "")
        self.sync_time_lbl.setText(f"· Обновлено {format_relative_time(last_meta)}" if last_meta else "")
        self._update_token_banner()

    def _update_token_banner(self) -> None:
        has_token = bool(get_stratz_token())
        self.token_banner.setVisible(not has_token)

    def _is_headless(self) -> bool:
        app = QApplication.instance()
        return app is not None and app.platformName().lower() == "offscreen"

    def open_token_setup_dialog(self, auto_sync_after: bool = True) -> bool:
        if self._is_headless():
            self.status_bar.showMessage(
                f"Требуется STRATZ API ключ: получите бесплатно на {STRATZ_API_PORTAL_URL}"
            )
            return False
        dlg = StratzTokenSetupDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg._saved_ok:
            self._refresh_all_views()
            if auto_sync_after:
                self.trigger_full_sync()
            return True
        return False

    def _ensure_token_or_prompt(self) -> bool:
        if get_stratz_token():
            return True
        self._update_token_banner()
        return self.open_token_setup_dialog(auto_sync_after=False)

    def _bootstrap_default_team_roster(self) -> int:
        """
        При первом запуске (если таблица team_members пуста) автоматически импортирует
        состав команды из data/team_roster.json, чтобы друзьям не пришлось вбивать 5 SteamID вручную.
        """
        if self.db.get_team_members():
            return 0
        if self.db.get_meta("default_roster_imported", "") == "1":
            return 0
        if not DEFAULT_TEAM_ROSTER_PATH.exists():
            return 0
        try:
            raw = json.loads(DEFAULT_TEAM_ROSTER_PATH.read_text(encoding="utf-8"))
        except Exception:
            return 0
        if not isinstance(raw, list):
            return 0
        imported = 0
        for row in raw:
            if not isinstance(row, dict):
                continue
            sid = int(row.get("steam_account_id") or 0)
            if sid <= 0:
                continue
            slot_val = int(row.get("slot") or 0)
            self.db.add_or_update_team_member(
                steam_account_id=sid,
                custom_name=str(row.get("custom_name") or "").strip(),
                role_note=str(row.get("role_note") or "").strip(),
                slot=slot_val if 1 <= slot_val <= 5 else None,
            )
            imported += 1
        if imported > 0:
            self.db.set_meta("default_roster_imported", "1")
        return imported

    def _on_startup_sequence(self) -> None:
        self._update_token_banner()
        if self._is_headless():
            return

        need_icons = self.assets.needs_initial_download()
        has_token = bool(get_stratz_token())

        if need_icons:
            # Сразу скачиваем базу героев/предметов Valve + все иконки в фоне (0 квот STRATZ)
            self.trigger_assets_download()
            if not has_token:
                # Пока иконки качаются в фоне, сразу просим ввести бесплатный STRATZ API ключ
                self.open_token_setup_dialog(auto_sync_after=True)
            elif get_auto_sync_on_startup():
                self._pending_full_sync = True
            return

        if not has_token:
            self.open_token_setup_dialog(auto_sync_after=True)
            return

        if get_auto_sync_on_startup():
            self._startup_auto_sync()

    def _startup_auto_sync(self) -> None:
        self._update_token_banner()
        if not get_stratz_token():
            self.open_token_setup_dialog(auto_sync_after=True)
            return
        mode = self.current_game_mode()
        bracket = self.meta_page.current_bracket()
        position = self.meta_page.current_position()
        if not self.db.get_heroes() or self.sync_service.is_cache_stale(mode, bracket, position):
            self.trigger_full_sync()

    def _set_sync_busy(self, busy: bool) -> None:
        self.refresh_btn.setEnabled(not busy)
        self.overview_page.set_busy(busy)
        self.settings_page.download_icons_btn.setEnabled(not busy)
        self.meta_page.sync_slice_btn.setEnabled(not busy)
        self.meta_page.sync_items_btn.setEnabled(not busy and self.meta_page.has_selected_hero())
        self.team_page.sync_team_btn.setEnabled(not busy)
        self.matches_page.set_busy(busy)
        self.builds_page.set_busy(busy)
        self.draft_page.set_busy(busy)

    def _open_meta_with_position(self, position_id: str) -> None:
        self._switch_page(1)
        if position_id:
            self.meta_page.select_position(position_id)

    def _open_match_details(self, match_id: int) -> None:
        self._switch_page(3)
        if match_id > 0:
            self.matches_page.select_match(match_id)

    def _open_pro_build(self, hero_id: int, position_id: str) -> None:
        self._switch_page(4)
        if hero_id > 0:
            self.builds_page.select_hero_and_position(hero_id, position_id)

    def _start_worker(self, worker: SyncWorker, start_msg: str) -> None:
        if worker.mode != "assets" and not self._ensure_token_or_prompt():
            self.status_bar.showMessage(
                f"Укажите STRATZ API ключ ({STRATZ_API_PORTAL_URL}), чтобы обновить данные."
            )
            return
        if self._worker is not None and self._worker.isRunning():
            self.status_bar.showMessage("Синхронизация уже выполняется, подождите...")
            return
        self._worker = worker
        self._set_sync_busy(True)
        self.status_bar.showMessage(start_msg)
        self._worker.progress_message.connect(self.status_bar.showMessage)
        self._worker.finished_report.connect(self._on_sync_finished)
        self._worker.start()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.wait(2500)
        super().closeEvent(event)

    def trigger_full_sync(self) -> None:
        if self._worker is not None and self._worker.isRunning() and self._worker.mode == "assets":
            if get_stratz_token():
                self._pending_full_sync = True
                self.status_bar.showMessage("Иконки докачиваются, затем автоматически обновим данные STRATZ...")
            return
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="all",
            game_mode=self.current_game_mode(),
            bracket_id=self.meta_page.current_bracket(),
            position_id=self.meta_page.current_position(),
            include_constants=True,
        )
        self._start_worker(worker, "Обновление данных с Valve Datafeed и STRATZ...")

    def trigger_meta_sync(self, bracket_id: str, position_id: str) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="meta",
            game_mode=self.current_game_mode(),
            bracket_id=bracket_id,
            position_id=position_id,
            include_constants=False,
        )
        self._start_worker(worker, f"Загрузка меты ({self.current_game_mode()} / {bracket_id} / {position_id})...")

    def trigger_hero_items_sync(self, hero_id: int, bracket_id: str, position_id: str) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="hero_items",
            game_mode=self.current_game_mode(),
            bracket_id=bracket_id,
            position_id=position_id,
            hero_id=hero_id,
        )
        self._start_worker(worker, "Загрузка сборки предметов...")

    def trigger_team_sync(self) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="team",
            game_mode=self.current_game_mode(),
            include_constants=False,
        )
        self._start_worker(worker, f"Обновление статистики команды ({self.current_game_mode()})...")

    def trigger_team_matches_sync(
        self,
        target_matches: int = 500,
        team_only: bool = True,
        min_team_players: int = 2,
    ) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="team_matches",
            include_constants=False,
            target_matches=target_matches,
            team_only=team_only,
            min_team_players=min_team_players,
        )
        scope_txt = (
            "строго 5-стак" if (team_only and min_team_players >= 5)
            else ("только команда 2+" if team_only else "все игры игроков")
        )
        self._start_worker(
            worker,
            f"Импорт до {target_matches} последних матчей ({scope_txt}) из STRATZ...",
        )

    def trigger_pro_build_sync(self, hero_id: int, bracket_basic: str, position_id: str) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="pro_build",
            bracket_id=bracket_basic,
            position_id=position_id,
            hero_id=hero_id,
            include_constants=False,
        )
        self._start_worker(worker, f"Загрузка 7k+ билда (раскачка, предметы, таланты) — 1 запрос STRATZ...")

    def trigger_overview_meta_sync(self) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="overview_meta",
            game_mode=self.current_game_mode(),
            include_constants=False,
        )
        self._start_worker(worker, "Загрузка 7k+ меты по 5 ролям и компактных билдов (2 запроса STRATZ)...")

    def trigger_draft_matchups_sync(self, hero_ids: list[int]) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="draft_matchups",
            bracket_id="DIVINE_IMMORTAL",
            hero_ids=hero_ids,
            include_constants=False,
        )
        self._start_worker(worker, "Загрузка синергий и контрпиков для Draft Simulator 9000 (до 1 запроса STRATZ)...")

    def trigger_match_deep_sync(self, match_id: int) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="match_deep",
            match_id=match_id,
            include_constants=False,
        )
        self._start_worker(worker, f"Глубокий разбор матча #{match_id} (CS@10м, тайминги, варды, стаки — 1 запрос)...")

    def trigger_assets_download(self) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="assets",
            asset_manager=self.assets,
        )
        self._start_worker(worker, "Скачивание недостающих иконок в images/...")

    def _on_sync_finished(self, report: SyncReport) -> None:
        if self._worker and self._worker.mode in ("assets", "team", "all"):
            self.icons.clear()
        self._refresh_all_views()
        self._set_sync_busy(False)
        prefix = "Готово: " if report.ok else "Внимание: "
        self.status_bar.showMessage(f"{prefix}{report.message}")
        if self._pending_full_sync:
            self._pending_full_sync = False
            if get_stratz_token():
                QTimer.singleShot(150, self.trigger_full_sync)
