"""QSS stylesheet for Dota 2 Meta & Team Tracker (Variant A — STRATZ / D2PT style)."""

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0f141b;
    color: #e6edf3;
    font-family: "Manrope", "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QWidget {
    background-color: #0f141b;
    color: #e6edf3;
    font-family: "Manrope", "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QLabel {
    background-color: transparent;
}

#Sidebar {
    background-color: #0b0f15;
    border-right: 1px solid #1f2a38;
}

#TopBar {
    background-color: #131a24;
    border-bottom: 1px solid #1f2a38;
}

#AppTitle {
    font-family: "Exo 2", "Manrope", "Segoe UI", sans-serif;
    font-size: 17px;
    font-weight: 700;
    color: #f0b429;
    letter-spacing: 0.9px;
}

#SectionTitle {
    font-family: "Exo 2", "Manrope", "Segoe UI", sans-serif;
    font-size: 15px;
    font-weight: 700;
    color: #f0f4f8;
    letter-spacing: 0.2px;
}

#StageTitle {
    font-family: "Exo 2", "Manrope", "Segoe UI", sans-serif;
    font-size: 12px;
    font-weight: 700;
    color: #f0b429;
    padding: 4px 2px 2px 2px;
    letter-spacing: 0.5px;
    text-transform: uppercase;
}

#MutedLabel {
    color: #8798b0;
    font-size: 12px;
}

QFrame#Card {
    background-color: #161e29;
    border: 1px solid #243040;
    border-radius: 10px;
}

QFrame#PlayerCard {
    background-color: #161e29;
    border: 1px solid #253345;
    border-radius: 10px;
}

QFrame#PlayerCard:hover {
    background-color: #1b2533;
    border-color: #3c526e;
}

QFrame#PlayerCard[selected="true"] {
    background-color: #1c2736;
    border: 2px solid #f0b429;
}

QFrame#PlayerCard[empty="true"] {
    background-color: #121821;
    border: 1px dashed #2d3c50;
}

QFrame#PlayerCard[empty="true"]:hover {
    border-color: #f0b429;
    background-color: #161f2b;
}

QFrame#ItemChip {
    background-color: #121923;
    border: 1px solid #222e3e;
    border-radius: 6px;
}

QLabel#CardTitle {
    color: #8798b0;
    font-size: 12px;
    font-weight: 600;
}

QLabel#CardValue {
    font-family: "Exo 2", "Manrope", "Segoe UI", sans-serif;
    color: #ffffff;
    font-size: 20px;
    font-weight: 700;
}

QLabel#PosBadge {
    font-family: "Exo 2", "Manrope", "Segoe UI", sans-serif;
    background-color: #233042;
    color: #f0b429;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.3px;
}

QLabel#RankBadge {
    background-color: #1d2735;
    color: #a9bad0;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton {
    background-color: #1d2836;
    color: #e6edf3;
    border: 1px solid #2e3e52;
    border-radius: 6px;
    padding: 6px 13px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #263547;
    border-color: #46607d;
}

QPushButton:disabled {
    background-color: #161d26;
    color: #56667a;
    border-color: #212c39;
}

QPushButton#PrimaryButton {
    background-color: #c94a38;
    border: 1px solid #df5e4b;
    color: #ffffff;
}

QPushButton#PrimaryButton:hover {
    background-color: #dc5845;
}

QPushButton#GhostButton {
    background-color: transparent;
    border: 1px solid #2a394c;
    color: #a8b9cf;
    padding: 5px 10px;
}

QPushButton#GhostButton:hover {
    background-color: #1b2533;
    color: #ffffff;
}

QPushButton#NavButton {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    text-align: left;
    padding: 10px 12px;
    font-size: 13px;
    color: #97a8bf;
}

QPushButton#NavButton:hover {
    background-color: #161f2b;
    color: #ffffff;
}

QPushButton#NavButton[active="true"] {
    background-color: #1c2736;
    color: #f0b429;
    border-left: 3px solid #f0b429;
}

QPushButton#RolePill {
    background-color: #161e29;
    color: #9fb0c7;
    border: 1px solid #263345;
    border-radius: 15px;
    padding: 5px 13px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#RolePill:hover {
    background-color: #1e2a3a;
    color: #ffffff;
    border-color: #3d526e;
}

QPushButton#RolePill[active="true"] {
    background-color: #f0b429;
    color: #0d1218;
    border-color: #f0b429;
    font-weight: 700;
}

QLineEdit, QComboBox {
    background-color: #0d1219;
    color: #e6edf3;
    border: 1px solid #29374a;
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 20px;
}

QLineEdit:focus, QComboBox:focus {
    border-color: #f0b429;
}

QComboBox QAbstractItemView {
    background-color: #151d28;
    color: #e6edf3;
    selection-background-color: #21344a;
    selection-color: #ffffff;
    border: 1px solid #2d3b4e;
    outline: none;
}

QComboBox QAbstractItemView::item {
    padding: 5px 8px;
    background-color: transparent;
    color: #e6edf3;
}

QComboBox QAbstractItemView::item:hover,
QComboBox QAbstractItemView::item:selected,
QListView::item:hover,
QListView::item:selected {
    background-color: #1e2e42;
    color: #ffffff;
}

QTableWidget {
    background-color: #131a23;
    alternate-background-color: #17202c;
    gridline-color: #1f2a38;
    border: 1px solid #243040;
    border-radius: 8px;
    selection-background-color: #21344a;
    selection-color: #ffffff;
    outline: none;
}

QTableWidget::item {
    padding: 2px 6px;
    border: none;
}

QTableWidget::item:hover {
    background-color: #1a2636;
    color: #f8fafc;
}

QTableWidget::item:selected,
QTableWidget::item:selected:hover {
    background-color: #21344a;
    color: #ffffff;
}

QTableWidget::item:focus {
    outline: none;
}

QHeaderView::section {
    background-color: #1a2330;
    color: #9fb1c7;
    padding: 7px 8px;
    border: none;
    border-right: 1px solid #243040;
    border-bottom: 1px solid #243040;
    font-weight: 600;
    font-size: 12px;
}

QProgressBar {
    background-color: #0e141c;
    border: 1px solid #263345;
    border-radius: 5px;
    text-align: center;
    color: #e6edf3;
    font-size: 11px;
    height: 16px;
}

QProgressBar::chunk {
    background-color: #2ea043;
    border-radius: 4px;
}

QScrollArea {
    border: none;
    background-color: transparent;
}

QSplitter::handle {
    background-color: #1f2a38;
}

QScrollBar:vertical {
    background: #0f141b;
    width: 9px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #2b384a;
    min-height: 24px;
    border-radius: 4px;
}

QScrollBar::handle:vertical:hover {
    background: #3d5069;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QStatusBar {
    background-color: #0b0f15;
    color: #8798b0;
    border-top: 1px solid #1f2a38;
}
"""


def build_stylesheet(
    theme: str = "dark",
    font_scale: float = 1.0,
    font_preset: str = "manrope_exo",
) -> str:
    """Генерирует QSS для выбранной темы (dark / oled / light), масштаба и семейства шрифта."""
    from src.ui.fonts import resolve_font_preset

    scale = max(0.85, min(1.25, float(font_scale)))
    base_px = int(round(13 * scale))
    title_px = int(round(15 * scale))
    app_px = int(round(17 * scale))
    muted_px = int(round(12 * scale))

    qss = DARK_STYLESHEET
    ui_fam, disp_fam = resolve_font_preset(font_preset)
    if ui_fam != "Manrope":
        qss = qss.replace('"Manrope"', f'"{ui_fam}"')
    if disp_fam != "Exo 2":
        qss = qss.replace('"Exo 2"', f'"{disp_fam}"')
    if theme == "oled":
        replacements = {
            "#0f141b": "#05070a",
            "#0b0f15": "#020305",
            "#131a24": "#090c11",
            "#161e29": "#0c1017",
            "#121923": "#080b10",
            "#131a23": "#090d13",
            "#17202c": "#0e131b",
            "#1a2330": "#101620",
            "#243040": "#1c2635",
            "#1f2a38": "#17202c",
        }
        for old, new in replacements.items():
            qss = qss.replace(old, new)
    elif theme == "light":
        replacements = {
            "#0f141b": "#f1f5f9",
            "#0b0f15": "#e2e8f0",
            "#131a24": "#ffffff",
            "#161e29": "#ffffff",
            "#121923": "#f8fafc",
            "#131a23": "#ffffff",
            "#17202c": "#f8fafc",
            "#1a2330": "#e2e8f0",
            "#1d2836": "#e2e8f0",
            "#263547": "#cbd5e1",
            "#0d1219": "#ffffff",
            "#151d28": "#ffffff",
            "#0e141c": "#e2e8f0",
            "#243040": "#cbd5e1",
            "#1f2a38": "#cbd5e1",
            "#29374a": "#94a3b8",
            "#2e3e52": "#94a3b8",
            "#e6edf3": "#0f172a",
            "#f0f4f8": "#0f172a",
            "#ffffff": "#0f172a",
            "#8798b0": "#475569",
            "#9fb1c7": "#334155",
            "#a9bad0": "#334155",
            "#243952": "#dbeafe",
            "#273a52": "#dbeafe",
        }
        for old, new in replacements.items():
            qss = qss.replace(old, new)
        # Возвращаем белый текст на красной CTA-кнопке
        qss += "\nQPushButton#PrimaryButton { color: #ffffff; }\n"

    if abs(scale - 1.0) > 0.01:
        qss += (
            f"\nQMainWindow, QDialog, QWidget {{ font-size: {base_px}px; }}"
            f"\n#SectionTitle {{ font-size: {title_px}px; }}"
            f"\n#AppTitle {{ font-size: {app_px}px; }}"
            f"\n#MutedLabel {{ font-size: {muted_px}px; }}\n"
        )
    return qss

