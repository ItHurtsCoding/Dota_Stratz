from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QCloseEvent, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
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
    GAME_MODES,
    format_relative_time,
    get_auto_sync_on_startup,
)
from src.database.db import DatabaseManager
from src.models.domain import SyncReport
from src.services.asset_manager import AssetManager
from src.services.sync_service import SyncService
from src.ui.fonts import load_app_fonts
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

        self.setWindowTitle(f"Dota 2 Meta & Team Tracker v{APP_VERSION}")
        self.resize(1420, 860)
        load_app_fonts()
        saved_theme = self.db.get_meta("ui_theme", "dark")
        try:
            saved_scale = float(self.db.get_meta("ui_font_scale", "1.0"))
        except ValueError:
            saved_scale = 1.0
        self.setStyleSheet(build_stylesheet(saved_theme, saved_scale))
        for icon_path in (APP_ICON_ICO, APP_ICON_PNG):
            if icon_path.exists():
                self.setWindowIcon(QIcon(str(icon_path)))
                break

        self._build_ui()
        self._restore_saved_mode()
        self._refresh_all_views()

        shortcut = QShortcut(QKeySequence("F5"), self)
        shortcut.activated.connect(self.trigger_full_sync)

        if get_auto_sync_on_startup():
            QTimer.singleShot(350, self._startup_auto_sync)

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

    def _apply_appearance(self, theme: str, font_scale: float) -> None:
        self.setStyleSheet(build_stylesheet(theme, font_scale))
        self.status_bar.showMessage(f"Оформление обновлено (тема: {theme}, масштаб: {int(font_scale * 100)}%).")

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

    def _startup_auto_sync(self) -> None:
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
        if self._worker is not None and self._worker.isRunning():
            self.status_bar.showMessage("Синхронизация уже выполняется, подождите...")
            return
        self._worker = worker
        self._set_sync_busy(True)
        self.status_bar.showMessage(start_msg)
        self._worker.finished_report.connect(self._on_sync_finished)
        self._worker.start()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.wait(2500)
        super().closeEvent(event)

    def trigger_full_sync(self) -> None:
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

    def trigger_team_matches_sync(self) -> None:
        worker = SyncWorker(
            sync_service=self.sync_service,
            mode="team_matches",
            include_constants=False,
        )
        self._start_worker(worker, "Загрузка проанализированных матчей команды из STRATZ (1 запрос)...")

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
