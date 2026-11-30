from __future__ import annotations

import ctypes
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from src.config import APP_ICON_ICO, APP_ICON_PNG
from src.database.db import DatabaseManager
from src.services.sync_service import SyncService
from src.ui.fonts import load_app_fonts
from src.ui.main_window import MainWindow


def _set_windows_app_id() -> None:
    """Устанавливает AppUserModelID, чтобы панель задач Windows показывала нашу иконку вместо иконки Python."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Dota2MetaTracker.App.1")
        except Exception:
            pass


def _load_app_icon() -> QIcon:
    for path in (APP_ICON_ICO, APP_ICON_PNG):
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


def main() -> int:
    _set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Dota2MetaTracker")
    load_app_fonts(app)

    app_icon = _load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    db = DatabaseManager()
    sync_service = SyncService(db=db)

    window = MainWindow(db=db, sync_service=sync_service)
    if not app_icon.isNull():
        window.setWindowIcon(app_icon)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
