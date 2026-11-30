"""QSS stylesheet for Dota 2 Meta & Team Tracker."""

DARK_STYLESHEET = """
QMainWindow {
    background-color: #11161d;
    color: #e6edf3;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QWidget {
    background-color: #11161d;
    color: #e6edf3;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QLabel {
    background-color: transparent;
}

#Sidebar {
    background-color: #0c1016;
    border-right: 1px solid #242f3d;
}

#TopBar {
    background-color: #151c26;
    border-bottom: 1px solid #242f3d;
}

#AppTitle {
    font-size: 17px;
    font-weight: 700;
    color: #f0b429;
    letter-spacing: 0.5px;
}

#SectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #e6edf3;
    margin-bottom: 2px;
}

#MutedLabel {
    color: #8b9bb4;
    font-size: 12px;
}

QFrame#Card {
    background-color: #171f2a;
    border: 1px solid #263242;
    border-radius: 8px;
}

QLabel#CardTitle {
    color: #8b9bb4;
    font-size: 12px;
    font-weight: 600;
}

QLabel#CardValue {
    color: #ffffff;
    font-size: 19px;
    font-weight: 700;
}

QPushButton {
    background-color: #1f2a38;
    color: #e6edf3;
    border: 1px solid #304054;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #29384b;
    border-color: #46607d;
}

QPushButton:disabled {
    background-color: #18202a;
    color: #5d6e82;
    border-color: #232e3c;
}

QPushButton#PrimaryButton {
    background-color: #c94a38;
    border: 1px solid #df5e4b;
    color: #ffffff;
}

QPushButton#PrimaryButton:hover {
    background-color: #dc5845;
}

QPushButton#NavButton {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    text-align: left;
    padding: 10px 12px;
    font-size: 13px;
    color: #9fb0c7;
}

QPushButton#NavButton:hover {
    background-color: #17202c;
    color: #ffffff;
}

QPushButton#NavButton[active="true"] {
    background-color: #1e2a3a;
    color: #f0b429;
    border-left: 3px solid #f0b429;
}

QLineEdit, QComboBox {
    background-color: #0e131a;
    color: #e6edf3;
    border: 1px solid #2d3b4e;
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 20px;
}

QLineEdit:focus, QComboBox:focus {
    border-color: #f0b429;
}

QComboBox QAbstractItemView {
    background-color: #151c26;
    color: #e6edf3;
    selection-background-color: #28374a;
    border: 1px solid #2d3b4e;
}

QTableWidget {
    background-color: #141b24;
    alternate-background-color: #18212d;
    gridline-color: #222d3b;
    border: 1px solid #263242;
    border-radius: 6px;
    selection-background-color: #273c56;
    selection-color: #ffffff;
}

QTableWidget::item {
    padding: 3px 6px;
}

QTableWidget::item:hover {
    background-color: #1f2d3f;
}

QHeaderView::section {
    background-color: #1b2430;
    color: #a8b8cc;
    padding: 7px 8px;
    border: none;
    border-right: 1px solid #263242;
    border-bottom: 1px solid #263242;
    font-weight: 600;
}

QSplitter::handle {
    background-color: #242f3d;
}

QScrollBar:vertical {
    background: #11161d;
    width: 10px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #2b384a;
    min-height: 24px;
    border-radius: 5px;
}

QScrollBar::handle:vertical:hover {
    background: #3d5069;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QStatusBar {
    background-color: #0c1016;
    color: #8b9bb4;
    border-top: 1px solid #242f3d;
}
"""
