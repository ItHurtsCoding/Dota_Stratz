from __future__ import annotations

from PySide6.QtCore import QRect, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QLabel,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidgetItem,
    QVBoxLayout,
)


class TopStartComboBox(QComboBox):
    """QComboBox, который при каждом открытии списка всегда прокручивается к самому началу (A -> Z)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setView(QListView(self))
        self.setMaxVisibleItems(16)

    def _scroll_popup_to_top(self) -> None:
        view = self.view()
        if view is None:
            return
        if self.count() > 0:
            first_idx = self.model().index(0, 0)
            view.scrollTo(first_idx, view.ScrollHint.PositionAtTop)
        view.scrollToTop()
        sb = view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.minimum())

    def showPopup(self) -> None:
        super().showPopup()
        self._scroll_popup_to_top()
        QTimer.singleShot(0, self._scroll_popup_to_top)


class NumericTableItem(QTableWidgetItem):
    """Ячейка таблицы с корректной сортировкой по числовому значению."""

    def __init__(self, text: str, sort_value: float) -> None:
        super().__init__(text)
        self._sort_value = float(sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, NumericTableItem):
            return self._sort_value < other._sort_value
        return super().__lt__(other)


class StatCard(QFrame):
    """Универсальная KPI-карточка для дашборда."""

    def __init__(self, title: str, value: str = "—", subtitle: str = "") -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("CardTitle")
        self.value_lbl = QLabel(value)
        self.value_lbl.setObjectName("CardValue")
        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setObjectName("MutedLabel")

        layout.addWidget(self.title_lbl)
        layout.addWidget(self.value_lbl)
        layout.addWidget(self.sub_lbl)

    def set_data(self, value: str, subtitle: str = "", value_color: str = "#ffffff") -> None:
        self.value_lbl.setText(value)
        self.value_lbl.setStyleSheet(
            f'font-family: "Onest", "Inter", "Segoe UI", sans-serif; '
            f"color: {value_color}; font-size: 20px; font-weight: 700;"
        )
        self.sub_lbl.setText(subtitle)


TIER_COLORS: dict[str, tuple[str, str]] = {
    "S": ("#f0b429", "#0f141b"),  # Gold bg, dark text
    "A": ("#2ea043", "#ffffff"),  # Emerald
    "B": ("#388bfd", "#ffffff"),  # Blue
    "C": ("#4b5b70", "#e6edf3"),  # Muted slate
    "D": ("#c94a38", "#ffffff"),  # Red
}


class TierBadgeDelegate(QStyledItemDelegate):
    """Рисует аккуратный скругленный бейдж тира (S / A / B / C / D) по центру ячейки."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#21344a"))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor("#1a2636"))

        tier = str(index.data() or "").strip()
        if tier in TIER_COLORS:
            bg_hex, fg_hex = TIER_COLORS[tier]
            badge_w, badge_h = 26, 22
            x = option.rect.x() + (option.rect.width() - badge_w) // 2
            y = option.rect.y() + (option.rect.height() - badge_h) // 2
            rect = QRect(x, y, badge_w, badge_h)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg_hex))
            painter.drawRoundedRect(rect, 5, 5)

            font = QFont(option.font.family() or "Onest", 9)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(fg_hex))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, tier)

        painter.restore()


class WinRateBarDelegate(QStyledItemDelegate):
    """Рисует тонкую полоску прогресса винрейта + четкое значение %."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#21344a"))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor("#1a2636"))

        text = str(index.data() or "")
        wr_val = index.data(Qt.ItemDataRole.UserRole)

        if wr_val is not None:
            wr = float(wr_val)
            # Шкала прогресса: 35%..65% -> 0..100% ширины (наглядно показывает разницу в Dota 2!)
            ratio = max(0.06, min(1.0, (wr - 35.0) / 30.0))

            if wr >= 52.0:
                bar_color = QColor("#2ea043")
                txt_color = QColor("#56e37a")
            elif wr <= 47.5:
                bar_color = QColor("#d9534f")
                txt_color = QColor("#ff7b7b")
            else:
                bar_color = QColor("#4d79a8")
                txt_color = QColor("#e6edf3")

            r = option.rect.adjusted(8, 5, -8, -5)
            text_rect = QRect(r.x(), r.y(), r.width(), r.height() - 6)
            bar_bg = QRect(r.x(), r.bottom() - 4, r.width(), 4)
            bar_fg = QRect(r.x(), r.bottom() - 4, max(4, int(r.width() * ratio)), 4)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#1e2a38"))
            painter.drawRoundedRect(bar_bg, 2, 2)
            painter.setBrush(bar_color)
            painter.drawRoundedRect(bar_fg, 2, 2)

            font = QFont(option.font)
            font.setBold(wr >= 52.0)
            painter.setFont(font)
            painter.setPen(txt_color)
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
        else:
            painter.setPen(QColor("#8798b0"))
            painter.drawText(
                option.rect.adjusted(6, 0, -6, 0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                text,
            )

        painter.restore()
