from __future__ import annotations

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from src.config import FONTS_DIR

UI_FONT_FAMILY = "Manrope"
DISPLAY_FONT_FAMILY = "Exo 2"

_LOADED = False


def load_app_fonts(app: QApplication | None = None) -> tuple[str, str]:
    """
    Регистрирует встроенные TTF-шрифты (Manrope + Exo 2) из assets/fonts/
    в Qt QFontDatabase и применяет базовый шрифт к QApplication.
    """
    global _LOADED
    loaded_families: set[str] = set()

    if not _LOADED and FONTS_DIR.exists():
        for font_path in sorted(FONTS_DIR.glob("*.ttf")):
            fid = QFontDatabase.addApplicationFont(str(font_path))
            if fid >= 0:
                loaded_families.update(QFontDatabase.applicationFontFamilies(fid))
        _LOADED = True

    all_families = set(QFontDatabase.families()) | loaded_families
    ui_family = UI_FONT_FAMILY if UI_FONT_FAMILY in all_families else "Segoe UI"
    display_family = DISPLAY_FONT_FAMILY if DISPLAY_FONT_FAMILY in all_families else ui_family

    target_app = app or QApplication.instance()
    if isinstance(target_app, QApplication):
        base_font = QFont(ui_family, 10)
        base_font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        base_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        target_app.setFont(base_font)

    return ui_family, display_family
