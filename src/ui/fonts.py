from __future__ import annotations

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from src.config import FONTS_DIR

UI_FONT_FAMILY = "Onest"
DISPLAY_FONT_FAMILY = "Onest"
DEFAULT_FONT_PRESET = "onest"

# Кураторский набор шрифтов с отличной кириллицей (все встроены в assets/fonts/)
FONT_PRESETS: tuple[tuple[str, str, str, str], ...] = (
    ("onest", "Onest (мягкая кириллица · по умолч.)", "Onest", "Onest"),
    ("inter", "Inter (эталон дашбордов)", "Inter", "Inter"),
    ("golos", "Golos Text (чёткий русский)", "Golos Text", "Golos Text"),
    ("ibm_plex", "IBM Plex Sans (строгий / аналитический)", "IBM Plex Sans", "IBM Plex Sans"),
    ("rubik", "Rubik (игровой UI)", "Rubik", "Rubik"),
    ("manrope_exo", "Manrope + Exo 2 (киберспорт)", "Manrope", "Exo 2"),
)
FONT_PRESETS_BY_KEY: dict[str, tuple[str, str, str, str]] = {p[0]: p for p in FONT_PRESETS}

_LOADED = False


def resolve_font_preset(preset_key: str = DEFAULT_FONT_PRESET) -> tuple[str, str]:
    """Возвращает пару (ui_family, display_family) для выбранного пресета шрифта."""
    entry = FONT_PRESETS_BY_KEY.get(preset_key) or FONT_PRESETS_BY_KEY[DEFAULT_FONT_PRESET]
    return entry[2], entry[3]


def load_app_fonts(
    app: QApplication | None = None,
    preset_key: str = DEFAULT_FONT_PRESET,
) -> tuple[str, str]:
    """
    Регистрирует все встроенные TTF-шрифты из assets/fonts/ в Qt QFontDatabase
    и применяет выбранный базовый шрифт к QApplication.
    """
    global _LOADED
    loaded_families: set[str] = set()

    if not _LOADED and FONTS_DIR.exists():
        for font_path in sorted(FONTS_DIR.glob("*.ttf")):
            fid = QFontDatabase.addApplicationFont(str(font_path))
            if fid >= 0:
                loaded_families.update(QFontDatabase.applicationFontFamilies(fid))
        _LOADED = True

    want_ui, want_disp = resolve_font_preset(preset_key)
    all_families = set(QFontDatabase.families()) | loaded_families
    ui_family = want_ui if want_ui in all_families else (UI_FONT_FAMILY if UI_FONT_FAMILY in all_families else "Segoe UI")
    display_family = want_disp if want_disp in all_families else ui_family

    target_app = app or QApplication.instance()
    if isinstance(target_app, QApplication):
        base_font = QFont(ui_family, 10)
        base_font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        base_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        target_app.setFont(base_font)

    return ui_family, display_family
