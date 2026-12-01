from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from src.config import format_season_rank
from src.models.domain import TeamMatchPlayer
from src.ui.icon_cache import IconCache

# Цветовая схема линий: код -> (короткая буква, полное описание, фон пилюли, цвет текста)
LANE_BADGE_SPEC: dict[str, tuple[str, str, str, str]] = {
    "STOMP": ("В+", "Разгром (наш)", "#1b5e35", "#72f596"),
    "WIN": ("В", "Победа", "#163b28", "#56e37a"),
    "TIE": ("Н", "Ничья", "#222e3d", "#9fb1c7"),
    "LOSS": ("П", "Поражение", "#451c22", "#ff7b7b"),
    "STOMPED": ("П-", "Разгром (врага)", "#6e1c24", "#ff9d9d"),
    "UNKNOWN": ("—", "Нет данных", "#1c2430", "#64748b"),
}

ROLE_COLORS: dict[str, tuple[str, str]] = {
    "POSITION_1": ("Pos 1 · Carry", "#4da6ff"),
    "POSITION_2": ("Pos 2 · Mid", "#4cd9b0"),
    "POSITION_3": ("Pos 3 · Offlane", "#f09a36"),
    "POSITION_4": ("Pos 4 · Soft Support", "#e05858"),
    "POSITION_5": ("Pos 5 · Hard Support", "#56d97a"),
}


class LanesOutcomeDelegate(QStyledItemDelegate):
    """Рисует 3 цветные пилюли исходов линий (В+ / В / Н / П / П-) в таблице матчей."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#243952"))

        lanes = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(lanes, (list, tuple)) or len(lanes) != 3:
            painter.restore()
            return

        pill_w, pill_h, gap = 26, 20, 4
        total_w = pill_w * 3 + gap * 2
        start_x = option.rect.x() + (option.rect.width() - total_w) // 2
        y = option.rect.y() + (option.rect.height() - pill_h) // 2

        font = QFont("Exo 2", 8)
        font.setBold(True)
        painter.setFont(font)

        for idx, code in enumerate(lanes):
            short_txt, _ru, bg_hex, fg_hex = LANE_BADGE_SPEC.get(str(code), LANE_BADGE_SPEC["UNKNOWN"])
            rect = QRect(start_x + idx * (pill_w + gap), y, pill_w, pill_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg_hex))
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(QColor(fg_hex))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, short_txt)

        painter.restore()


def draw_award_badge_pixmap(award: str, size: int = 18) -> QPixmap:
    """Рисует векторный значок награды в стиле STRATZ: MVP (фиолетовый), TOP CORE (оранж), TOP SUP (бирюза)."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    if award not in ("MVP", "TOP_CORE", "TOP_SUPPORT"):
        return pix

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    cx, cy = size / 2.0, size / 2.0
    r = size / 2.0 - 1.2

    if award == "MVP":
        ring_col = QColor("#a855f7")
        fill_col = QColor("#2a1642")
        sym_col = QColor("#d8b4fe")
    elif award == "TOP_CORE":
        ring_col = QColor("#e85d35")
        fill_col = QColor("#3b1a12")
        sym_col = QColor("#ff8b5c")
    else:  # TOP_SUPPORT
        ring_col = QColor("#2ec8d9")
        fill_col = QColor("#113138")
        sym_col = QColor("#67ecfa")

    painter.setBrush(fill_col)
    painter.setPen(QPen(ring_col, 1.5))
    painter.drawEllipse(QPointF(cx, cy), r, r)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(sym_col)

    if award == "MVP":
        # 5-конечная звезда MVP
        pts: list[QPointF] = []
        outer_r, inner_r = r * 0.65, r * 0.28
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = outer_r if i % 2 == 0 else inner_r
            pts.append(QPointF(cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
        painter.drawPolygon(QPolygonF(pts))
    elif award == "TOP_CORE":
        # Острый атакующий ромб / клинок Top Core
        pts = [
            QPointF(cx, cy - r * 0.62),
            QPointF(cx + r * 0.48, cy),
            QPointF(cx, cy + r * 0.62),
            QPointF(cx - r * 0.48, cy),
        ]
        painter.drawPolygon(QPolygonF(pts))
    else:
        # Крест/щит поддержки Top Support
        bar = r * 0.24
        arm = r * 0.56
        painter.drawRoundedRect(QRectF(cx - bar, cy - arm, bar * 2, arm * 2), 1.0, 1.0)
        painter.drawRoundedRect(QRectF(cx - arm, cy - bar, arm * 2, bar * 2), 1.0, 1.0)

    painter.end()
    return pix


def draw_role_icon_pixmap(position: str, size: int = 16) -> QPixmap:
    """Рисует минималистичную цветную иконку роли (Pos 1–5) в стиле STRATZ."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    _lbl, color_hex = ROLE_COLORS.get(position, ("", "#6e7e94"))

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(color_hex)
    cx, cy = size / 2.0, size / 2.0

    if position == "POSITION_1":
        # Меч (Керри)
        painter.setPen(QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(cx - 4.2, cy + 4.2), QPointF(cx + 4.5, cy - 4.5))
        painter.drawLine(QPointF(cx - 4.5, cy + 1.0), QPointF(cx - 1.0, cy + 4.5))
    elif position == "POSITION_2":
        # Стрела/диагональ мида
        painter.setPen(QPen(col, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(cx - 4.2, cy + 4.2), QPointF(cx + 4.2, cy - 4.2))
        painter.drawLine(QPointF(cx + 0.5, cy - 4.2), QPointF(cx + 4.2, cy - 4.2))
        painter.drawLine(QPointF(cx + 4.2, cy - 4.2), QPointF(cx + 4.2, cy - 0.5))
    elif position == "POSITION_3":
        # Щит (Оффлейн)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        poly = QPolygonF(
            [
                QPointF(cx, cy - 5.2),
                QPointF(cx + 4.5, cy - 3.2),
                QPointF(cx + 3.8, cy + 1.8),
                QPointF(cx, cy + 5.4),
                QPointF(cx - 3.8, cy + 1.8),
                QPointF(cx - 4.5, cy - 3.2),
            ]
        )
        painter.drawPolygon(poly)
    elif position == "POSITION_4":
        # Роум-кристалл (Софт-саппорт)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        poly = QPolygonF(
            [
                QPointF(cx, cy - 5.0),
                QPointF(cx + 4.4, cy),
                QPointF(cx, cy + 5.0),
                QPointF(cx - 4.4, cy),
            ]
        )
        painter.drawPolygon(poly)
    else:
        # Поддержка / вард (Хард-саппорт)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        painter.drawRoundedRect(QRectF(cx - 1.6, cy - 4.8, 3.2, 9.6), 1.0, 1.0)
        painter.drawRoundedRect(QRectF(cx - 4.8, cy - 1.6, 9.6, 3.2), 1.0, 1.0)

    painter.end()
    return pix


class ImpBarWidget(QWidget):
    """Компактная полоска IMP в стиле STRATZ (фиолетовая вправо для +IMP, серо-красная влево для -IMP)."""

    def __init__(self, imp: int) -> None:
        super().__init__()
        self._imp = int(imp)
        self.setFixedHeight(8)
        self.setMinimumWidth(26)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        mid = w / 2.0

        # Фон шкалы
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#202a36"))
        p.drawRoundedRect(QRectF(0, 1, w, h - 2), 2.5, 2.5)

        # Заливка от центра
        clamped = max(-35, min(35, self._imp))
        bar_w = (abs(clamped) / 35.0) * (w / 2.0 - 1.0)
        if clamped > 0:
            p.setBrush(QColor("#a864fd"))
            p.drawRoundedRect(QRectF(mid, 1, max(2.0, bar_w), h - 2), 2.0, 2.0)
        elif clamped < 0:
            p.setBrush(QColor("#a84852"))
            p.drawRoundedRect(QRectF(mid - max(2.0, bar_w), 1, max(2.0, bar_w), h - 2), 2.0, 2.0)

        # Центральная риска нуля
        p.setBrush(QColor("#dce6f2"))
        p.drawRect(QRectF(mid - 0.6, 0, 1.2, h))
        p.end()


class MatchPlayerColumnCard(QFrame):
    """Вертикальная карточка игрока в блоке «Противостояние» (5 vs 5 как на STRATZ)."""

    clicked = Signal(object)  # TeamMatchPlayer

    def __init__(self, player: TeamMatchPlayer, icons: IconCache, is_ally_side: bool, selected: bool = False) -> None:
        super().__init__()
        self.player = player
        self.icons = icons
        self.is_ally_side = is_ally_side
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(58)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._apply_card_style(selected)
        self._build_ui()

    def _apply_card_style(self, selected: bool) -> None:
        if selected:
            border = "2px solid #f0b429"
            bg = "#1e2a39"
        elif self.player.is_our_stack:
            border = "1px solid #c9942a"
            bg = "#1a2330"
        else:
            border = "1px solid #232f3f"
            bg = "#141b25"
        self.setStyleSheet(f"QFrame {{ background-color: {bg}; border: {border}; border-radius: 7px; }}")

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 6)
        lay.setSpacing(3)

        # 1. Портрет героя (масштабируем заранее, чтобы QLabel не раздувал ширину до 256px!)
        hero_lbl = QLabel()
        hero_lbl.setFixedHeight(36)
        hero_lbl.setMinimumWidth(48)
        hero_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        hero_lbl.setScaledContents(True)
        hero_lbl.setStyleSheet("border: none; border-radius: 4px;")
        h_path = self.icons.assets.get_hero_icon_path(self.player.hero_internal_name)
        if h_path:
            pix = QPixmap(str(h_path)).scaled(
                72, 40, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
            )
            hero_lbl.setPixmap(pix)
        lay.addWidget(hero_lbl)

        # 2. IMP + полоска + иконка награды STRATZ (MVP / TOP CORE / TOP SUP)
        imp_row = QHBoxLayout()
        imp_row.setContentsMargins(0, 0, 0, 0)
        imp_row.setSpacing(2)

        imp_col = "#c792ff" if self.player.imp >= 5 else ("#ff7b7b" if self.player.imp <= -5 else "#9fb0c7")
        imp_txt = QLabel(f"{self.player.imp:+d}")
        imp_txt.setStyleSheet(
            f'border: none; font-family: "Exo 2", "Manrope", sans-serif; font-size: 10px; font-weight: 700; color: {imp_col};'
        )
        imp_row.addWidget(imp_txt)
        bar = ImpBarWidget(self.player.imp)
        bar.setMinimumWidth(14)
        imp_row.addWidget(bar, 1)

        if self.player.award in ("MVP", "TOP_CORE", "TOP_SUPPORT"):
            aw_lbl = QLabel()
            aw_lbl.setFixedSize(15, 15)
            aw_lbl.setStyleSheet("border: none;")
            aw_lbl.setPixmap(draw_award_badge_pixmap(self.player.award, 15))
            aw_tip = {"MVP": "MVP матча", "TOP_CORE": "Лучший кор (Top Core)", "TOP_SUPPORT": "Лучший саппорт (Top Support)"}
            aw_lbl.setToolTip(aw_tip.get(self.player.award, self.player.award))
            imp_row.addWidget(aw_lbl)
        lay.addLayout(imp_row)

        # 3. Иконка роли по центру
        role_lbl = QLabel()
        role_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        role_lbl.setFixedHeight(15)
        role_lbl.setStyleSheet("border: none;")
        role_lbl.setPixmap(draw_role_icon_pixmap(self.player.position, 14))
        role_lbl.setToolTip(ROLE_COLORS.get(self.player.position, ("", ""))[0] or "Роль")
        lay.addWidget(role_lbl)

        # 4. K / D / A
        kda_lbl = QLabel(f"{self.player.kills}/{self.player.deaths}/{self.player.assists}")
        kda_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kda_lbl.setStyleSheet("border: none; font-size: 10px; font-weight: 700; color: #e6edf3;")
        lay.addWidget(kda_lbl)

        # 5. Нетворс золотом
        nw_str = f"{self.player.networth:,}".replace(",", " ")
        nw_lbl = QLabel(nw_str)
        nw_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nw_lbl.setStyleSheet('border: none; font-family: "Exo 2", "Manrope", sans-serif; font-size: 10px; font-weight: 700; color: #f0b429;')
        lay.addWidget(nw_lbl)

        # 6. Имя игрока (Алиас золотом для нашего стака, обычный ник для остальных)
        raw_name = self.player.alias_name if self.player.is_our_stack else (self.player.persona_name or "Аноним")
        short_name = raw_name if len(raw_name) <= 9 else raw_name[:8] + "…"
        name_lbl = QLabel(short_name)
        name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name_lbl.setToolTip(f"{self.player.alias_name} ({self.player.persona_name}) — {self.player.hero_name}")
        if self.player.is_our_stack:
            name_lbl.setStyleSheet("border: none; font-size: 10px; font-weight: 700; color: #f0b429;")
        else:
            name_lbl.setStyleSheet("border: none; font-size: 10px; font-weight: 500; color: rgba(230, 237, 243, 0.72);")
        lay.addWidget(name_lbl)

        # 7. Ранг (компактно)
        rank_txt = format_season_rank(self.player.season_rank)
        if rank_txt == "Без ранга":
            rank_txt = "—"
        rk_lbl = QLabel(rank_txt)
        rk_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rk_lbl.setStyleSheet("border: none; font-size: 9px; color: #7e90a8;")
        lay.addWidget(rk_lbl)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.clicked.emit(self.player)
            return
        super().mousePressEvent(event)


class LeadGraphWidget(QWidget):
    """
    Интерактивный график преимущества по Общей ценности (зеленый/красный) и Опыту (серебристая линия)
    в стиле STRATZ с:
    - вертикальным курсором и всплывающей карточкой среза по минутам (NW, XP, шанс победы, счет убийств)
    - маркерами ключевых событий сверху (наши) и снизу (врага): Первая кровь, Башни, Казармы, Драки/Перевороты.
    """

    minute_hovered = Signal(int)  # -1 когда курсор ушел с графика

    def __init__(
        self,
        nw_leads: list[int],
        xp_leads: list[int],
        win_rates: list[float] | None = None,
        our_kills_by_min: list[int] | None = None,
        enemy_kills_by_min: list[int] | None = None,
        events: list[dict] | None = None,
    ) -> None:
        super().__init__()
        self.nw_leads = nw_leads or []
        self.xp_leads = xp_leads or []
        self.win_rates = win_rates or []
        self.our_kills_by_min = our_kills_by_min or []
        self.enemy_kills_by_min = enemy_kills_by_min or []
        self.events = list(events) if events else self._derive_fallback_swings()

        # Предподсчет накопительного счета убийств по минутам
        self._our_cum_kills: list[int] = []
        self._enemy_cum_kills: list[int] = []
        acc_o = 0
        for v in self.our_kills_by_min:
            acc_o += int(v)
            self._our_cum_kills.append(acc_o)
        acc_e = 0
        for v in self.enemy_kills_by_min:
            acc_e += int(v)
            self._enemy_cum_kills.append(acc_e)

        self._hover_minute: int | None = None
        self._pinned_minute: int | None = None
        self._left_pad = 46
        self._right_pad = 14
        self._top_pad = 22
        self._bot_pad = 36

        self.setMinimumHeight(188)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _derive_fallback_swings(self) -> list[dict]:
        """Для старых матчей из БД (до повторной синхронизации) выводим перевороты из nw_leads."""
        derived: list[dict] = []
        last_m = -10
        for m in range(8, len(self.nw_leads)):
            delta = self.nw_leads[m] - self.nw_leads[m - 1]
            if abs(delta) >= 3500 and (m - last_m) >= 2:
                is_ours = delta > 0
                derived.append(
                    {
                        "time": m * 60,
                        "minute": m,
                        "kind": "TEAMFIGHT",
                        "is_ours": is_ours,
                        "label": f"{'Рывок по золоту' if is_ours else 'Просадка по золоту'} ({delta / 1000.0:+.1f}k NW)",
                        "detail": f"{m:02d}:00",
                    }
                )
                last_m = m
        return derived

    def active_minute(self) -> int | None:
        return self._hover_minute if self._hover_minute is not None else self._pinned_minute

    def set_pinned_minute(self, minute: int | None) -> None:
        n_pts = max(len(self.nw_leads), len(self.xp_leads))
        if minute is not None and n_pts >= 2:
            self._pinned_minute = max(0, min(n_pts - 1, int(minute)))
        else:
            self._pinned_minute = None
        self.update()

    def _x_to_minute(self, x: float) -> int | None:
        n_pts = max(len(self.nw_leads), len(self.xp_leads))
        if n_pts < 2:
            return None
        plot_w = max(10, self.width() - self._left_pad - self._right_pad)
        if x < self._left_pad - 8 or x > self.width() - self._right_pad + 8:
            return None
        ratio = max(0.0, min(1.0, (x - self._left_pad) / plot_w))
        return int(round(ratio * (n_pts - 1)))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        minute = self._x_to_minute(event.position().x())
        if minute != self._hover_minute:
            self._hover_minute = minute
            self.minute_hovered.emit(minute if minute is not None else -1)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_minute is not None:
            self._hover_minute = None
            self.minute_hovered.emit(-1)
            self.update()
        super().leaveEvent(event)

    @staticmethod
    def _fmt_k(val: int) -> str:
        if abs(val) >= 1000:
            return f"{val / 1000.0:+.1f}k"
        return f"{val:+d}"

    def _events_near(self, minute: int, window: int = 1) -> list[dict]:
        matched = [
            e for e in self.events if abs(int(e.get("minute") or 0) - minute) <= window
        ]
        # Сначала точное совпадение минуты, потом ближайшие
        matched.sort(key=lambda e: (abs(int(e.get("minute") or 0) - minute), int(e.get("time") or 0)))
        return matched[:4]

    def _draw_event_marker(
        self,
        p: QPainter,
        x: float,
        y: float,
        kind: str,
        is_ours: bool | None,
        highlighted: bool,
    ) -> None:
        if kind == "FIRST_BLOOD":
            col = QColor("#f59e0b")
            r = 4.6 if highlighted else 3.8
            if highlighted:
                p.setPen(QPen(QColor(245, 158, 11, 140), 2.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), r + 3.0, r + 3.0)
            p.setPen(QPen(QColor("#fef3c7"), 1.0))
            p.setBrush(col)
            p.drawEllipse(QPointF(x, y), r, r)
            return

        if kind == "BARRACKS":
            col = QColor("#f0b429") if is_ours else QColor("#ff4757")
            r = 5.4 if highlighted else 4.5
            if highlighted:
                p.setPen(QPen(col, 1.8))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), r + 3.0, r + 3.0)
            poly = QPolygonF(
                [QPointF(x, y - r), QPointF(x + r, y), QPointF(x, y + r), QPointF(x - r, y)]
            )
            p.setPen(QPen(QColor("#ffffff"), 1.0))
            p.setBrush(col)
            p.drawPolygon(poly)
            return

        if kind == "TOWER":
            col = QColor("#4cd964") if is_ours else QColor("#e05a33")
            r = 4.5 if highlighted else 3.6
            if highlighted:
                p.setPen(QPen(col, 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), r + 2.8, r + 2.8)
            poly = QPolygonF(
                [QPointF(x, y - r), QPointF(x + r, y), QPointF(x, y + r), QPointF(x - r, y)]
            )
            p.setPen(QPen(QColor("#0f141b"), 0.8))
            p.setBrush(col)
            p.drawPolygon(poly)
            return

        # TEAMFIGHT / SWING
        col = QColor("#2ee6a6") if is_ours else QColor("#ff6b6b")
        r = 4.0 if highlighted else 3.2
        if highlighted:
            p.setPen(QPen(col, 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), r + 2.8, r + 2.8)
        p.setPen(QPen(QColor("#0f141b"), 0.8))
        p.setBrush(col)
        p.drawEllipse(QPointF(x, y), r, r)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        # Фон области графика
        p.fillRect(self.rect(), QColor("#111720"))

        left_pad = self._left_pad
        right_pad = self._right_pad
        top_pad = self._top_pad
        bot_pad = self._bot_pad
        plot_w = max(10, w - left_pad - right_pad)
        plot_h = max(10, h - top_pad - bot_pad)
        mid_y = top_pad + plot_h / 2.0

        # Базовая сетка и нулевая ось
        p.setPen(QPen(QColor("#1e2937"), 1, Qt.PenStyle.DashLine))
        p.drawLine(left_pad, int(top_pad + plot_h * 0.25), w - right_pad, int(top_pad + plot_h * 0.25))
        p.drawLine(left_pad, int(top_pad + plot_h * 0.75), w - right_pad, int(top_pad + plot_h * 0.75))

        p.setPen(QPen(QColor("#334459"), 1))
        p.drawLine(left_pad, int(mid_y), w - right_pad, int(mid_y))

        if len(self.nw_leads) < 2 and len(self.xp_leads) < 2:
            p.setPen(QColor("#6e7f96"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Нет поминутного графика для этого матча")
            p.end()
            return

        all_vals = self.nw_leads + self.xp_leads
        max_abs = max(4000, max((abs(v) for v in all_vals), default=4000))
        scale_max = math.ceil(max_abs / 2000.0) * 2000.0
        n_pts = max(len(self.nw_leads), len(self.xp_leads))

        def minute_to_x(minute_f: float) -> float:
            clamped = max(0.0, min(float(n_pts - 1), minute_f))
            return left_pad + (clamped / max(1, n_pts - 1)) * plot_w

        def to_xy(idx: int, val: int) -> QPointF:
            x = minute_to_x(float(idx))
            y = mid_y - (val / scale_max) * (plot_h / 2.0 - 4.0)
            return QPointF(x, max(top_pad, min(top_pad + plot_h, y)))

        # Рисуем заливку Networth (зеленая выше 0, красно-оранжевая ниже 0)
        if len(self.nw_leads) >= 2:
            pts = [to_xy(i, v) for i, v in enumerate(self.nw_leads)]
            area_path = QPainterPath()
            area_path.moveTo(pts[0].x(), mid_y)
            for pt in pts:
                area_path.lineTo(pt)
            area_path.lineTo(pts[-1].x(), mid_y)
            area_path.closeSubpath()

            line_path = QPainterPath()
            line_path.moveTo(pts[0])
            for pt in pts[1:]:
                line_path.lineTo(pt)

            # Верхняя (наша) половина — зеленая
            p.save()
            p.setClipRect(QRectF(left_pad, top_pad, plot_w, mid_y - top_pad))
            p.fillPath(area_path, QColor(46, 160, 67, 85))
            p.setPen(QPen(QColor("#4cd964"), 1.8))
            p.drawPath(line_path)
            p.restore()

            # Нижняя (вражеская) половина — оранжево-красная
            p.save()
            p.setClipRect(QRectF(left_pad, mid_y, plot_w, top_pad + plot_h - mid_y))
            p.fillPath(area_path, QColor(217, 75, 56, 85))
            p.setPen(QPen(QColor("#e05a33"), 1.8))
            p.drawPath(line_path)
            p.restore()

        # Рисуем линию Опыта (XP) тонкой светлой кривой
        if len(self.xp_leads) >= 2:
            xp_pts = [to_xy(i, v) for i, v in enumerate(self.xp_leads)]
            xp_path = QPainterPath()
            xp_path.moveTo(xp_pts[0])
            for pt in xp_pts[1:]:
                xp_path.lineTo(pt)
            p.setPen(QPen(QColor(210, 224, 240, 145), 1.3))
            p.drawPath(xp_path)

        # Маркеры ключевых событий вдоль верхней (наши) и нижней (врага) границ графика
        active_m = self.active_minute()
        top_ev_y = top_pad - 10.0
        bot_ev_y = top_pad + plot_h + 10.0

        for ev in self.events:
            ev_sec = float(ev.get("time") or 0)
            ev_min = int(ev.get("minute") or 0)
            kind = str(ev.get("kind") or "")
            is_ours = ev.get("is_ours")
            ex = minute_to_x(ev_sec / 60.0)
            highlighted = active_m is not None and abs(ev_min - active_m) <= 1

            if kind == "FIRST_BLOOD":
                ey = mid_y
            elif is_ours:
                ey = top_ev_y
            else:
                ey = bot_ev_y

            self._draw_event_marker(p, ex, ey, kind, is_ours, highlighted)

        # Подписи оси Y
        font = QFont("Manrope", 8)
        p.setFont(font)
        p.setPen(QColor("#7e90a8"))
        top_lbl = f"+{scale_max / 1000.0:.0f}k"
        bot_lbl = f"-{scale_max / 1000.0:.0f}k"
        p.drawText(QRectF(0, top_pad - 2, left_pad - 6, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, top_lbl)
        p.drawText(QRectF(0, mid_y - 7, left_pad - 6, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "0")
        p.drawText(QRectF(0, top_pad + plot_h - 12, left_pad - 6, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, bot_lbl)

        # Подписи оси X (минуты под нижней лентой событий)
        step_min = 10 if n_pts >= 25 else 5
        for minute in range(0, n_pts, step_min):
            x = minute_to_x(float(minute))
            p.drawText(
                QRectF(x - 18, top_pad + plot_h + 18, 36, 15),
                Qt.AlignmentFlag.AlignCenter,
                f"{minute:02d}:00",
            )

        # Интерактивный вертикальный курсор + точки + всплывающий тултип
        if active_m is not None and 0 <= active_m < n_pts:
            cx = minute_to_x(float(active_m))
            p.setPen(QPen(QColor(186, 204, 226, 155), 1.1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(cx, top_pad - 2), QPointF(cx, top_pad + plot_h + 2))

            # Точка на линии NW
            nw_val: int | None = None
            nw_delta: int | None = None
            if active_m < len(self.nw_leads):
                nw_val = self.nw_leads[active_m]
                if active_m > 0:
                    nw_delta = nw_val - self.nw_leads[active_m - 1]
                npt = to_xy(active_m, nw_val)
                dot_col = QColor("#4cd964") if nw_val >= 0 else QColor("#ff6b6b")
                p.setPen(QPen(QColor("#ffffff"), 1.6))
                p.setBrush(dot_col)
                p.drawEllipse(npt, 4.4, 4.4)

            # Точка на линии XP
            xp_val: int | None = None
            if active_m < len(self.xp_leads):
                xp_val = self.xp_leads[active_m]
                xpt = to_xy(active_m, xp_val)
                p.setPen(QPen(QColor("#0f141b"), 1.2))
                p.setBrush(QColor("#e2e8f0"))
                p.drawEllipse(xpt, 3.6, 3.6)

            self._draw_hover_tooltip(p, cx, active_m, nw_val, nw_delta, xp_val, w, h)

        p.end()

    def _draw_hover_tooltip(
        self,
        p: QPainter,
        cx: float,
        minute: int,
        nw_val: int | None,
        nw_delta: int | None,
        xp_val: int | None,
        w: int,
        h: int,
    ) -> None:
        near_events = self._events_near(minute, window=1)
        has_kills = minute < len(self._our_cum_kills) and minute < len(self._enemy_cum_kills)
        has_wr = minute < len(self.win_rates)

        # Рассчитываем компактный размер тултипа
        lines_h = 20  # Заголовок минуты + шанс победы
        lines_h += 17  # NW + XP
        if has_kills:
            lines_h += 16
        if near_events:
            lines_h += 6 + len(near_events) * 15
        tip_h = lines_h + 12
        tip_w = 218 if near_events else 188

        # Позиционируем справа от курсора, если влезает, иначе слева
        tx = cx + 12.0
        if tx + tip_w > w - 6:
            tx = cx - tip_w - 12.0
        tx = max(6.0, min(float(w - tip_w - 6), tx))
        ty = max(6.0, min(float(h - tip_h - 6), 14.0))

        rect = QRectF(tx, ty, tip_w, tip_h)
        p.setPen(QPen(QColor("#334863"), 1.1))
        p.setBrush(QColor(13, 20, 30, 238))
        p.drawRoundedRect(rect, 7, 7)

        cur_y = ty + 6.0
        # 1. Заголовок: Минута + Шанс победы
        hdr_font = QFont("Exo 2", 9)
        hdr_font.setBold(True)
        p.setFont(hdr_font)
        p.setPen(QColor("#f0b429"))
        p.drawText(QRectF(tx + 9, cur_y, 70, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{minute:02d}:00")

        if has_wr:
            wr = self.win_rates[minute]
            wr_col = QColor("#56e37a") if wr >= 52.0 else (QColor("#ff7b7b") if wr <= 48.0 else QColor("#cbd5e1"))
            p.setPen(wr_col)
            p.drawText(
                QRectF(tx + 72, cur_y, tip_w - 81, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"Шанс: {wr:.0f}%",
            )
        cur_y += 19.0

        # 2. NW & XP
        body_font = QFont("Manrope", 8)
        body_font.setBold(True)
        p.setFont(body_font)
        if nw_val is not None:
            nw_col = QColor("#56e37a") if nw_val >= 0 else QColor("#ff7b7b")
            p.setPen(nw_col)
            delta_s = f" ({self._fmt_k(nw_delta)})" if (nw_delta is not None and abs(nw_delta) >= 1200) else ""
            p.drawText(
                QRectF(tx + 9, cur_y, tip_w - 18, 15),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"NW {self._fmt_k(nw_val)}{delta_s}",
            )
        if xp_val is not None:
            p.setPen(QColor("#cbd5e1"))
            p.drawText(
                QRectF(tx + 9, cur_y, tip_w - 18, 15),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"XP {self._fmt_k(xp_val)}",
            )
        cur_y += 16.0

        # 3. Накопительный счет убийств к этой минуте
        if has_kills:
            ok_tot = self._our_cum_kills[minute]
            ek_tot = self._enemy_cum_kills[minute]
            ok_now = self.our_kills_by_min[minute] if minute < len(self.our_kills_by_min) else 0
            ek_now = self.enemy_kills_by_min[minute] if minute < len(self.enemy_kills_by_min) else 0
            now_txt = ""
            if ok_now or ek_now:
                now_txt = f"  (+{ok_now}/-{ek_now} за мин)"
            reg_font = QFont("Manrope", 8)
            p.setFont(reg_font)
            p.setPen(QColor("#94a3b8"))
            p.drawText(
                QRectF(tx + 9, cur_y, tip_w - 18, 14),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"Счёт: {ok_tot} : {ek_tot}{now_txt}",
            )
            cur_y += 16.0

        # 4. События в пределах ±1 минуты
        if near_events:
            p.setPen(QPen(QColor("#223042"), 1))
            p.drawLine(QPointF(tx + 9, cur_y + 1), QPointF(tx + tip_w - 9, cur_y + 1))
            cur_y += 5.0
            ev_font = QFont("Manrope", 8)
            p.setFont(ev_font)
            for ev in near_events:
                kind = str(ev.get("kind") or "")
                is_ours = ev.get("is_ours")
                detail = str(ev.get("detail") or "")
                label = str(ev.get("label") or "")
                if kind == "FIRST_BLOOD":
                    ec = QColor("#fbbf24")
                elif kind == "BARRACKS":
                    ec = QColor("#f0b429") if is_ours else QColor("#ff5e6c")
                elif kind == "TOWER":
                    ec = QColor("#56e37a") if is_ours else QColor("#ff7b7b")
                else:
                    ec = QColor("#2ee6a6") if is_ours else QColor("#ff7b7b")

                # Рисуем четкий векторный маркер слева от текста (без шрифтовых спецсимволов)
                my = cur_y + 7.0
                mx = tx + 13.0
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(ec)
                if kind in ("TOWER", "BARRACKS"):
                    r = 3.2 if kind == "BARRACKS" else 2.7
                    p.drawPolygon(
                        QPolygonF([QPointF(mx, my - r), QPointF(mx + r, my), QPointF(mx, my + r), QPointF(mx - r, my)])
                    )
                else:
                    p.drawEllipse(QPointF(mx, my), 2.7, 2.7)

                p.setPen(ec)
                txt = f"{detail} {label}".strip()
                if len(txt) > 29:
                    txt = txt[:28] + "…"
                p.drawText(
                    QRectF(tx + 21, cur_y, tip_w - 28, 14),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    txt,
                )
                cur_y += 15.0
