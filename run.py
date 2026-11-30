from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from src.database.db import DatabaseManager
from src.services.sync_service import SyncService
from src.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Dota2MetaTracker")

    db = DatabaseManager()
    sync_service = SyncService(db=db)

    window = MainWindow(db=db, sync_service=sync_service)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
