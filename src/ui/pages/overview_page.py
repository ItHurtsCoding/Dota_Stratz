from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.config import (
    GAME_MODES_BY_CODE,
    compute_average_team_rank,
    format_relative_time,
    format_season_rank,
)
from src.database.db import DatabaseManager
from src.models.domain import RoleMetaEntry, TeamMatch
from src.services.match_analyzer import compute_team_error_analytics
from src.ui.icon_cache import IconCache
from src.ui.match_widgets import LANE_BADGE_SPEC, draw_award_badge_pixmap
from src.ui.widgets import StatCard

# Названия позиций для витрины 7k+ меты и нижней панели команды
OVERVIEW_ROLES: tuple[tuple[str, str, str], ...] = (
    ("POSITION_1", "Carry", "#60a5fa"),
    ("POSITION_2", "Mid", "#38bdf8"),
    ("POSITION_3", "Offlane", "#f59e0b"),
    ("POSITION_4", "Soft Support", "#f472b6"),
    ("POSITION_5", "Hard Support", "#34d399"),
)

SLOT_ROLE_NAMES: dict[int, str] = {
    1: "Carry",
    2: "Mid",
    3: "Offlane",
    4: "Soft Support",
    5: "Hard Support",
}

TIER_STYLES: dict[str, tuple[str, str]] = {
    "S": ("#f43f5e", "#ffffff"),
    "A": ("#f59e0b", "#14181f"),
    "B": ("#eab308", "#14181f"),
    "C": ("#64748b", "#ffffff"),
    "D": ("#475569", "#cbd5e1"),
}

VERDICT_PILL_COLORS: dict[str, str] = {
    "Слили преимущество (Throw)": "#ff5252",
    "Не дожали / провал на HG": "#ff6b6b",
    "Рассыпались в мидгейме": "#ff8b5c",
    "Провал кора / фид": "#ff7b7b",
    "Проиграли из-за пика": "#d299ff",
    "Проиграли пик + линии": "#ff5e5e",
    "Проиграли линии": "#ff7b7b",
    "Низкий импакт": "#ff9e64",
    "Слили мидгейм / лейт": "#f0b429",
    "Мидгейм-камбэк": "#58c4dc",
    "Камбэк": "#f0b429",
    "Стомп линий": "#56e37a",
    "Перепикали": "#58c4dc",
    "Уверенная победа": "#56e37a",
}


def _rounded_pixmap(src: QPixmap, w: int, h: int, radius: int = 4) -> QPixmap:
    if src.isNull():
        out = QPixmap(w, h)
        out.fill(QColor("#1e293b"))
        return out
    scaled = src.scaled(
        w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
    )
    out = QPixmap(w, h)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.setClipPath(path)
    dx = (w - scaled.width()) // 2
    dy = (h - scaled.height()) // 2
    p.drawPixmap(dx, dy, scaled)
    p.end()
    return out


def _hero_pixmap_with_rank(src: QPixmap, rank: int, w: int = 44, h: int = 25) -> QPixmap:
    """Портрет героя со скруглёнными краями и мини-бейджем ранга (#1..#10) в левом верхнем углу."""
    base = _rounded_pixmap(src, w, h, radius=4)
    p = QPainter(base)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    badge_w = 14 if rank < 10 else 18
    badge_rect = QRectF(0, 0, badge_w, 13)
    p.setBrush(QColor(11, 15, 21, 215))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(badge_rect, 3, 3)
    f = QFont("Manrope", 8)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#f0b429" if rank == 1 else "#e2e8f0"))
    p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, str(rank))
    p.end()
    return base


def _draw_role_icon(position_id: str, accent: str, size: int = 18) -> QPixmap:
    """Компактная векторная иконка роли (Керри / Мидер / Оффлейн / Саппорт / Саппорт)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(accent)
    p.setBrush(QColor(col.red(), col.green(), col.blue(), 36))
    p.setPen(QPen(col, 1.3))
    p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), 4, 4)

    p.setPen(QPen(col, 1.6))
    if position_id == "POSITION_1":
        # Меч (диагональный клинок + гарда)
        p.drawLine(5, size - 5, size - 5, 5)
        p.drawLine(5, size - 8, 8, size - 5)
    elif position_id == "POSITION_2":
        # Мид-линия (диагональ + ромб)
        p.drawLine(4, size - 4, size - 4, 4)
        p.setBrush(col)
        p.drawEllipse(QRectF(size / 2 - 2.3, size / 2 - 2.3, 4.6, 4.6))
    elif position_id == "POSITION_3":
        # Щит
        path = QPainterPath()
        path.moveTo(size / 2, 4)
        path.lineTo(size - 4, 6)
        path.lineTo(size - 5, size - 6)
        path.lineTo(size / 2, size - 3.5)
        path.lineTo(5, size - 6)
        path.lineTo(4, 6)
        path.closeSubpath()
        p.setBrush(QColor(col.red(), col.green(), col.blue(), 70))
        p.drawPath(path)
    elif position_id == "POSITION_4":
        # Роум-саппорт (искра/кристалл)
        p.setBrush(col)
        p.drawEllipse(QRectF(size / 2 - 3, size / 2 - 3, 6, 6))
        p.drawLine(size // 2, 3, size // 2, 5)
        p.drawLine(size // 2, size - 5, size // 2, size - 3)
    else:
        # Фулл-саппорт (плюс/звезда поддержки)
        c = size // 2
        p.drawLine(c, 4, c, size - 4)
        p.drawLine(4, c, size - 4, c)
    p.end()
    return pm


def _fmt_matches_short(mc: int) -> str:
    if mc >= 1000:
        return f"{mc / 1000.0:.1f}K"
    return str(mc)


def _fmt_duration(seconds: int) -> str:
    if seconds <= 0:
        return "0:00"
    m, s = divmod(seconds, 60)
    return f"{m}:{s:02d}"


def _fmt_signed_k(val: int | None) -> str:
    if val is None:
        return "—"
    if abs(val) >= 1000:
        return f"{val / 1000.0:+.1f}k"
    return f"{val:+d}"


def _fmt_unix_ago(ts: int) -> str:
    if ts <= 0:
        return ""
    iso = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return format_relative_time(iso)


class RoleMetaHeroCard(QFrame):
    """Интерактивная строка героя в 5-колоночной витрине 7000+ MMR Meta (как на D2PT)."""

    hero_clicked = Signal(int, str)  # hero_id, position_id

    def __init__(
        self,
        rank: int,
        entry: RoleMetaEntry,
        icons: IconCache,
        show_builds: bool = True,
    ) -> None:
        super().__init__()
        self.hero_id = entry.hero_id
        self.position_id = entry.position_id
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            """
            RoleMetaHeroCard {
                background-color: #131a24;
                border: 1px solid #1f2b3a;
                border-radius: 7px;
            }
            RoleMetaHeroCard:hover {
                background-color: #1a2433;
                border-color: #364b66;
            }
            """
        )
        self.setToolTip(
            f"{entry.hero_name} — {entry.match_count:,} матчей, WR {entry.win_rate:.1f}%, "
            f"Рейтинг {entry.rating}/100 ({entry.tier}). Кликните, чтобы открыть подробный 7k+ билд."
            .replace(",", " ")
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 5)
        lay.setSpacing(4)

        # Верхняя строка: портрет + имя/матчи/WR + тир + рейтинг /100
        top = QHBoxLayout()
        top.setSpacing(5)

        hero_path = icons.assets.get_hero_icon_path(entry.hero_internal_name)
        src_pm = QPixmap(str(hero_path)) if hero_path else QPixmap()
        img_lbl = QLabel()
        img_lbl.setFixedSize(40, 23)
        img_lbl.setPixmap(_hero_pixmap_with_rank(src_pm, rank, 40, 23))
        top.addWidget(img_lbl)

        info_col = QVBoxLayout()
        info_col.setSpacing(0)
        name_txt = entry.hero_name
        if len(name_txt) > 12:
            name_txt = name_txt[:11] + "…"
        name_lbl = QLabel(name_txt)
        name_lbl.setStyleSheet("font-size: 11.5px; font-weight: 700; color: #f0f4f8;")
        wr_col = "#56e37a" if entry.win_rate >= 52.5 else ("#f0b429" if entry.win_rate >= 50.0 else "#ff7b7b")
        sub_lbl = QLabel(
            f"<span style='color:#94a3b8;'>{_fmt_matches_short(entry.match_count)}</span>"
            f" <span style='color:#475569;'>·</span> "
            f"<span style='color:{wr_col}; font-weight:600;'>{entry.win_rate:.1f}%</span>"
        )
        sub_lbl.setTextFormat(Qt.TextFormat.RichText)
        sub_lbl.setStyleSheet("font-size: 10px;")
        info_col.addWidget(name_lbl)
        info_col.addWidget(sub_lbl)
        top.addLayout(info_col, 1)

        # Бейдж тира (S / A / B / C)
        t_bg, t_fg = TIER_STYLES.get(entry.tier, ("#64748b", "#ffffff"))
        tier_lbl = QLabel(entry.tier)
        tier_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tier_lbl.setFixedSize(19, 20)
        tier_lbl.setStyleSheet(
            f"background-color: {t_bg}; color: {t_fg}; border-radius: 4px; "
            f"font-size: 10.5px; font-weight: 800;"
        )
        top.addWidget(tier_lbl)

        # Бейдж рейтинга (XX/100)
        rat_lbl = QLabel(
            f"<span style='color:#e2e8f0; font-weight:800; font-size:10.5px;'>{entry.rating}</span>"
            f"<span style='color:#818cf8; font-size:8.5px;'>/100</span>"
        )
        rat_lbl.setTextFormat(Qt.TextFormat.RichText)
        rat_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rat_lbl.setFixedSize(48, 20)
        rat_lbl.setStyleSheet(
            "background-color: #191a33; border: 1px solid #4338ca; border-radius: 4px;"
        )
        top.addWidget(rat_lbl)
        lay.addLayout(top)

        # Нижняя строка: компактная полоска предметов билда + WR% (скрывается переключателем)
        if show_builds and entry.build_items:
            build_row = QHBoxLayout()
            build_row.setSpacing(2)
            for it in entry.build_items[:6]:
                slug = str(it.get("item_internal_name") or "")
                iname = str(it.get("item_name") or "")
                imin = int(it.get("avg_minute") or 0)
                ipath = icons.assets.get_item_icon_path(slug)
                ipm = QPixmap(str(ipath)) if ipath else QPixmap()
                ilbl = QLabel()
                ilbl.setFixedSize(22, 16)
                ilbl.setPixmap(_rounded_pixmap(ipm, 22, 16, radius=3))
                ilbl.setToolTip(f"{iname} (~{imin}м)" if imin > 0 else iname)
                build_row.addWidget(ilbl)
            build_row.addStretch(1)
            if entry.build_win_rate is not None:
                bwr_col = "#56e37a" if entry.build_win_rate >= 52.0 else "#9fb1c7"
                bwr_lbl = QLabel(f"{entry.build_win_rate:.0f}%")
                bwr_lbl.setStyleSheet(f"color: {bwr_col}; font-size: 10px; font-weight: 700;")
                build_row.addWidget(bwr_lbl)
            lay.addLayout(build_row)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.hero_clicked.emit(self.hero_id, self.position_id)
            return
        super().mousePressEvent(event)


class OverviewPage(QWidget):
    """
    Вкладка 1 (Обзор):
    - Верхние KPI-карточки (Патч, Лидер 7k+, Последний матч, Форма команды)
    - 5-колоночная витрина 7000+ MMR Meta по ролям (в стиле Dota2ProTracker) с билдами и рейтингами /100
    - Блок последнего матча команды + когорта последних игр (вместо «Главных имб дня»)
    - Нижняя панель состава команды с ролями Керри / Мидер / Оффлейн / Саппорт / Саппорт
    """

    open_meta_requested = Signal(str)           # position_id ("ALL" or "POSITION_1".."POSITION_5")
    open_team_requested = Signal()
    open_match_requested = Signal(int)          # match_id (0 = just open Matches tab)
    open_pro_build_requested = Signal(int, str) # hero_id, position_id
    request_sync_overview_meta = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._current_game_mode = "ALL_PICK_RANKED"
        self._show_builds = True
        self._expanded_top10 = False
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        outer.addWidget(self.scroll)

        self._content = QWidget()
        root = QVBoxLayout(self._content)
        root.setContentsMargins(18, 14, 18, 18)
        root.setSpacing(14)
        self.scroll.setWidget(self._content)

        # ------------------------------------------------------------------
        # 1. Верхние KPI карточки
        # ------------------------------------------------------------------
        cards_row = QGridLayout()
        cards_row.setSpacing(12)

        self.patch_card = StatCard("Актуальный патч")
        self.mvp_card = StatCard("MVP последних игр")
        self.last_match_kpi_card = StatCard("Последний матч (5 игр.)")
        self.avg_rank_card = StatCard("Средний рейтинг команды")
        self.team_card = StatCard("Форма команды")

        cards_row.addWidget(self.patch_card, 0, 0)
        cards_row.addWidget(self.mvp_card, 0, 1)
        cards_row.addWidget(self.last_match_kpi_card, 0, 2)
        cards_row.addWidget(self.avg_rank_card, 0, 3)
        cards_row.addWidget(self.team_card, 0, 4)
        root.addLayout(cards_row)

        # ------------------------------------------------------------------
        # 2. 7000+ MMR META — 5 колонок по ролям (как на Dota2ProTracker)
        # ------------------------------------------------------------------
        self.meta_box = QFrame()
        self.meta_box.setObjectName("Card")
        meta_lay = QVBoxLayout(self.meta_box)
        meta_lay.setContentsMargins(14, 12, 14, 12)
        meta_lay.setSpacing(10)

        m_top = QHBoxLayout()
        m_top.setSpacing(10)

        m_titles = QVBoxLayout()
        m_titles.setSpacing(1)
        eyebrow = QLabel("IMMORTAL META · STRATZ (БЛИЖЕ К 7K+)")
        eyebrow.setStyleSheet(
            "color: #58c4dc; font-size: 10px; font-weight: 800; letter-spacing: 1.1px;"
        )
        self.role_meta_title = QLabel("Dota 2 Мета по ролям")
        self.role_meta_title.setStyleSheet(
            "font-family: 'Exo 2', 'Manrope', sans-serif; font-size: 17px; font-weight: 700; color: #f8fafc;"
        )
        self.role_meta_sub = QLabel(
            "Сильнейшие герои на каждую позицию прямо сейчас. Кликните по герою, чтобы открыть полный 7k+ билд."
        )
        self.role_meta_sub.setObjectName("MutedLabel")
        m_titles.addWidget(eyebrow)
        m_titles.addWidget(self.role_meta_title)
        m_titles.addWidget(self.role_meta_sub)
        m_top.addLayout(m_titles, 1)

        self.sync_role_meta_btn = QPushButton("Обновить 7k+ (2 запроса)")
        self.sync_role_meta_btn.setObjectName("PrimaryButton")
        self.sync_role_meta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_role_meta_btn.clicked.connect(self.request_sync_overview_meta.emit)

        self.toggle_builds_btn = QPushButton("Билды: ВКЛ")
        self.toggle_builds_btn.setCheckable(True)
        self.toggle_builds_btn.setChecked(True)
        self.toggle_builds_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_builds_btn.clicked.connect(self._on_toggle_builds)
        self._style_toggle_builds_btn()

        self.full_meta_btn = QPushButton("Вся мета →")
        self.full_meta_btn.setObjectName("GhostButton")
        self.full_meta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.full_meta_btn.clicked.connect(lambda: self.open_meta_requested.emit("ALL"))

        m_top.addWidget(self.sync_role_meta_btn)
        m_top.addWidget(self.toggle_builds_btn)
        m_top.addWidget(self.full_meta_btn)
        meta_lay.addLayout(m_top)

        # Контейнер 5 колонок
        self.columns_host = QWidget()
        self.columns_host.setStyleSheet("background: transparent;")
        self.columns_layout = QHBoxLayout(self.columns_host)
        self.columns_layout.setContentsMargins(0, 0, 0, 0)
        self.columns_layout.setSpacing(6)
        meta_lay.addWidget(self.columns_host)

        # Кнопка «Показать ещё» / «Свернуть»
        self.show_more_btn = QPushButton("Показать ещё (Топ-10 на роль)")
        self.show_more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_more_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #121923;
                color: #cbd5e1;
                border: 1px solid #243040;
                border-radius: 6px;
                padding: 7px 14px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #192433;
                border-color: #3a4f69;
                color: #ffffff;
            }
            """
        )
        self.show_more_btn.clicked.connect(self._on_toggle_show_more)
        meta_lay.addWidget(self.show_more_btn)

        root.addWidget(self.meta_box)

        # ------------------------------------------------------------------
        # 3. Последний матч команды + Когорта последних игр (вместо «Имб дня»)
        # ------------------------------------------------------------------
        match_cohort_row = QHBoxLayout()
        match_cohort_row.setSpacing(12)

        # Левая карточка: Последний матч команды
        self.latest_match_box = QFrame()
        self.latest_match_box.setObjectName("Card")
        self.latest_match_layout = QVBoxLayout(self.latest_match_box)
        self.latest_match_layout.setContentsMargins(14, 12, 14, 12)
        self.latest_match_layout.setSpacing(10)

        # Правая карточка: Когорта последних матчей
        self.cohort_box = QFrame()
        self.cohort_box.setObjectName("Card")
        self.cohort_layout = QVBoxLayout(self.cohort_box)
        self.cohort_layout.setContentsMargins(14, 12, 14, 12)
        self.cohort_layout.setSpacing(10)

        match_cohort_row.addWidget(self.latest_match_box, 14)
        match_cohort_row.addWidget(self.cohort_box, 9)
        root.addLayout(match_cohort_row)

        # ------------------------------------------------------------------
        # 4. Нижний блок — Состав вашей команды (Керри / Мидер / Оффлейн / Саппорт / Саппорт)
        # ------------------------------------------------------------------
        team_box = QFrame()
        team_box.setObjectName("Card")
        team_layout = QVBoxLayout(team_box)
        team_layout.setContentsMargins(14, 12, 14, 12)
        team_layout.setSpacing(8)

        t_hdr = QHBoxLayout()
        self.team_box_title = QLabel("Состав вашей команды")
        self.team_box_title.setObjectName("SectionTitle")
        to_team_btn = QPushButton("Открыть профили и драфт →")
        to_team_btn.setObjectName("GhostButton")
        to_team_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        to_team_btn.clicked.connect(self.open_team_requested.emit)
        t_hdr.addWidget(self.team_box_title)
        t_hdr.addStretch(1)
        t_hdr.addWidget(to_team_btn)
        team_layout.addLayout(t_hdr)

        self.team_strip_layout = QHBoxLayout()
        self.team_strip_layout.setSpacing(10)
        team_layout.addLayout(self.team_strip_layout)

        root.addWidget(team_box)

    def set_busy(self, busy: bool) -> None:
        self.sync_role_meta_btn.setEnabled(not busy)

    def _style_toggle_builds_btn(self) -> None:
        if self._show_builds:
            self.toggle_builds_btn.setText("Билды: ВКЛ")
            self.toggle_builds_btn.setStyleSheet(
                "QPushButton { background-color: #18323e; color: #58c4dc; "
                "border: 1px solid #2c6678; border-radius: 6px; padding: 6px 12px; font-weight: 700; }"
                "QPushButton:hover { background-color: #1f4150; }"
            )
        else:
            self.toggle_builds_btn.setText("Билды: ВЫКЛ")
            self.toggle_builds_btn.setStyleSheet(
                "QPushButton { background-color: #161e29; color: #8798b0; "
                "border: 1px solid #2b394d; border-radius: 6px; padding: 6px 12px; font-weight: 600; }"
                "QPushButton:hover { color: #e6edf3; border-color: #3f526b; }"
            )

    def _on_toggle_builds(self) -> None:
        self._show_builds = self.toggle_builds_btn.isChecked()
        self._style_toggle_builds_btn()
        self._render_role_meta_grid()

    def _on_toggle_show_more(self) -> None:
        self._expanded_top10 = not self._expanded_top10
        self.show_more_btn.setText(
            "Свернуть (Топ-5 на роль)" if self._expanded_top10 else "Показать ещё (Топ-10 на роль)"
        )
        self._render_role_meta_grid()

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                OverviewPage._clear_layout(item.layout())

    def _render_role_meta_grid(self) -> None:
        self._clear_layout(self.columns_layout)
        limit = 10 if self._expanded_top10 else 5

        by_pos = self.db.get_overview_role_meta(game_mode=self._current_game_mode, limit_per_role=10)
        # Если в текущем нестандартном режиме (например Turbo) 7k+ срез пуст — фоллбэк на Ranked All Pick
        used_fallback = False
        if not any(by_pos.values()) and self._current_game_mode != "ALL_PICK_RANKED":
            by_pos = self.db.get_overview_role_meta(game_mode="ALL_PICK_RANKED", limit_per_role=10)
            used_fallback = any(by_pos.values())

        has_any = any(by_pos.values())
        if not has_any:
            empty = QFrame()
            empty.setStyleSheet(
                "background-color: #111720; border: 1px dashed #2a394c; border-radius: 8px;"
            )
            el = QVBoxLayout(empty)
            el.setContentsMargins(20, 26, 20, 26)
            el.setSpacing(6)
            t1 = QLabel("Витрина 7000+ MMR меты по 5 ролям ещё не загружена")
            t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t1.setStyleSheet("font-size: 14px; font-weight: 700; color: #e2e8f0;")
            t2 = QLabel(
                "Нажмите «Обновить 7k+ (2 запроса)» выше — мы загрузим Топ-10 героев на каждую роль "
                "(Carry, Mid, Offlane, Soft Support, Hard Support) и их популярные сборки всего за 2 запроса STRATZ."
            )
            t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t2.setObjectName("MutedLabel")
            t2.setWordWrap(True)
            el.addWidget(t1)
            el.addWidget(t2)
            self.columns_layout.addWidget(empty)
            self.show_more_btn.setVisible(False)
            return

        self.show_more_btn.setVisible(True)
        patch = self.db.get_latest_patch()
        patch_ver = patch.version if patch else ""
        mode_note = " (Ranked All Pick)" if used_fallback else ""
        last_ts = self.db.get_meta(
            f"last_sync_overview_meta_{'ALL_PICK_RANKED' if used_fallback else self._current_game_mode}",
            "",
        )
        upd_note = f" · обновлено {format_relative_time(last_ts)}" if last_ts else ""
        self.role_meta_title.setText(f"Dota 2 Мета {patch_ver}".strip() if patch_ver else "Dota 2 Мета по ролям")
        self.role_meta_sub.setText(
            f"Сильнейшие популярные герои на каждую позицию (Immortal · STRATZ{mode_note}){upd_note}. "
            "Клик по герою открывает подробный 7k+ билд."
        )

        for pos_id, role_title, accent in OVERVIEW_ROLES:
            col_frame = QFrame()
            col_frame.setStyleSheet(
                "QFrame { background-color: #10161f; border: 1px solid #1d2837; border-radius: 8px; }"
            )
            col_lay = QVBoxLayout(col_frame)
            col_lay.setContentsMargins(6, 7, 6, 7)
            col_lay.setSpacing(5)

            # Шапка колонки: иконка роли + название + кнопка «Все →»
            c_hdr = QHBoxLayout()
            c_hdr.setSpacing(6)
            ico_lbl = QLabel()
            ico_lbl.setFixedSize(18, 18)
            ico_lbl.setPixmap(_draw_role_icon(pos_id, accent, 18))
            ico_lbl.setStyleSheet("border: none; background: transparent;")

            r_lbl = QLabel(role_title)
            r_lbl.setStyleSheet("border: none; font-size: 13px; font-weight: 700; color: #f1f5f9;")

            full_btn = QPushButton("Все →")
            full_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            full_btn.setStyleSheet(
                """
                QPushButton {
                    background-color: #161f2c;
                    color: #94a3b8;
                    border: 1px solid #263549;
                    border-radius: 10px;
                    padding: 2px 8px;
                    font-size: 10.5px;
                    font-weight: 600;
                }
                QPushButton:hover {
                    color: #f0b429;
                    border-color: #f0b429;
                }
                """
            )
            full_btn.clicked.connect(lambda _chk=False, pid=pos_id: self.open_meta_requested.emit(pid))

            c_hdr.addWidget(ico_lbl)
            c_hdr.addWidget(r_lbl)
            c_hdr.addStretch(1)
            c_hdr.addWidget(full_btn)
            col_lay.addLayout(c_hdr)

            cap = QLabel("Матчи · WR · Тир · Рейтинг")
            cap.setStyleSheet("border: none; color: #64748b; font-size: 10px;")
            col_lay.addWidget(cap)

            entries = by_pos.get(pos_id) or []
            for rank_idx, entry in enumerate(entries[:limit], start=1):
                card = RoleMetaHeroCard(
                    rank=rank_idx,
                    entry=entry,
                    icons=self.icons,
                    show_builds=self._show_builds,
                )
                card.hero_clicked.connect(self.open_pro_build_requested.emit)
                col_lay.addWidget(card)

            col_lay.addStretch(1)
            self.columns_layout.addWidget(col_frame, 1)

    def _render_latest_match_and_cohort(
        self,
        five_stack_matches: list[TeamMatch],
        recent_matches: list[TeamMatch],
    ) -> None:
        self._clear_layout(self.latest_match_layout)
        self._clear_layout(self.cohort_layout)

        # ---- Заголовок левого блока (ТОЛЬКО матчи в полном составе 5 игроков) ----
        l_hdr = QHBoxLayout()
        l_title = QLabel("Последний матч команды (5 игроков)")
        l_title.setObjectName("SectionTitle")
        l_hdr.addWidget(l_title)
        l_hdr.addStretch(1)

        if five_stack_matches:
            latest = five_stack_matches[0]
            open_btn = QPushButton("Открыть разбор →")
            open_btn.setObjectName("GhostButton")
            open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            open_btn.clicked.connect(lambda _chk=False, mid=latest.match_id: self.open_match_requested.emit(mid))
            l_hdr.addWidget(open_btn)
        else:
            open_btn = QPushButton("Открыть матчи →")
            open_btn.setObjectName("GhostButton")
            open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            open_btn.clicked.connect(lambda: self.open_match_requested.emit(0))
            l_hdr.addWidget(open_btn)
        self.latest_match_layout.addLayout(l_hdr)

        # ---- Заголовок правого блока: «Последние игры» ----
        r_hdr = QHBoxLayout()
        r_title = QLabel("Последние игры")
        r_title.setObjectName("SectionTitle")
        r_hdr.addWidget(r_title)
        r_hdr.addStretch(1)
        self.cohort_layout.addLayout(r_hdr)

        if not five_stack_matches:
            empty_l = QLabel(
                "Полных матчей команды (5 из 5 игроков) в БД пока нет. "
                "Матчи на 1–4 игроков сюда не попадают — обновите вкладку «Матчи» после совместной игры впятером."
            )
            empty_l.setObjectName("MutedLabel")
            empty_l.setWordWrap(True)
            self.latest_match_layout.addWidget(empty_l)
            self.latest_match_layout.addStretch(1)
        else:
            # ==================================================================
            # ЛЕВАЯ ЧАСТЬ: Детальная сводка последнего матча 5-стака
            # ==================================================================
            m = five_stack_matches[0]
            meta_row = QHBoxLayout()
            meta_row.setSpacing(8)

            res_badge = QLabel("ПОБЕДА" if m.is_victory else "ПОРАЖЕНИЕ")
            res_bg = "#133624" if m.is_victory else "#3b171b"
            res_fg = "#56e37a" if m.is_victory else "#ff7b7b"
            res_bd = "#256d46" if m.is_victory else "#7d2c35"
            res_badge.setStyleSheet(
                f"background-color: {res_bg}; color: {res_fg}; border: 1px solid {res_bd}; "
                f"border-radius: 5px; padding: 3px 9px; font-size: 11.5px; font-weight: 800;"
            )
            meta_row.addWidget(res_badge)

            side_txt = "Силы Света" if m.team_is_radiant else "Силы Тьмы"
            info_txt = f"#{m.match_id} · {_fmt_duration(m.duration_seconds)} · {side_txt}"
            ago = _fmt_unix_ago(m.start_timestamp)
            if ago:
                info_txt += f" · {ago}"
            meta_lbl = QLabel(info_txt)
            meta_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; font-weight: 600;")
            meta_row.addWidget(meta_lbl)
            meta_row.addStretch(1)

            if m.verdict_tag:
                v_col = VERDICT_PILL_COLORS.get(m.verdict_tag, "#94a3b8")
                v_lbl = QLabel(m.verdict_tag)
                v_lbl.setStyleSheet(
                    f"background-color: #121a25; color: {v_col}; border: 1px solid {v_col}; "
                    f"border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
                )
                meta_row.addWidget(v_lbl)
            self.latest_match_layout.addLayout(meta_row)

            # Полоса ключевых метрик матча: Драфт · Линии (Топ/Мид/Бот) · NW 10м · Итог NW · IMP
            stats_bar = QFrame()
            stats_bar.setStyleSheet(
                "background-color: #111822; border: 1px solid #202c3d; border-radius: 7px;"
            )
            sb_lay = QHBoxLayout(stats_bar)
            sb_lay.setContentsMargins(10, 7, 10, 7)
            sb_lay.setSpacing(8)

            if m.draft_wr_pct is not None:
                d_col = "#56e37a" if m.draft_wr_pct >= 52.0 else ("#ff7b7b" if m.draft_wr_pct <= 47.0 else "#cbd5e1")
                d_tag = "Сильный" if m.draft_wr_pct >= 52.0 else ("Слабый" if m.draft_wr_pct <= 47.0 else "Ровный")
                draft_lbl = QLabel(
                    f"<span style='color:#8798b0;'>Драфт:</span> "
                    f"<span style='color:{d_col}; font-weight:700;'>{m.draft_wr_pct:.0f}% ({d_tag})</span>"
                )
                draft_lbl.setTextFormat(Qt.TextFormat.RichText)
                draft_lbl.setStyleSheet("border: none; font-size: 11.5px;")
                sb_lay.addWidget(draft_lbl)

            for lane_name, outcome in (("Топ", m.top_lane), ("Мид", m.mid_lane), ("Бот", m.bot_lane)):
                short, full_ru, bg, fg = LANE_BADGE_SPEC.get(outcome, ("?", "Нет данных", "#1c2430", "#7c8ea6"))
                lb = QLabel(f"{lane_name} · {short}")
                lb.setToolTip(f"{lane_name} — {full_ru}")
                lb.setStyleSheet(
                    f"background-color: {bg}; color: {fg}; border: none; "
                    f"border-radius: 4px; padding: 2px 6px; font-size: 10.5px; font-weight: 700;"
                )
                sb_lay.addWidget(lb)

            sb_lay.addStretch(1)

            nw10_col = "#56e37a" if (m.nw_lead_10m or 0) >= 0 else "#ff7b7b"
            nwend_col = "#56e37a" if (m.nw_lead_end or 0) >= 0 else "#ff7b7b"
            imp_col = "#56e37a" if m.avg_imp >= 0 else "#ff7b7b"
            econ_lbl = QLabel(
                f"<span style='color:#8798b0;'>10м:</span> <span style='color:{nw10_col}; font-weight:700;'>{_fmt_signed_k(m.nw_lead_10m)}</span>"
                f" · "
                f"<span style='color:#8798b0;'>Итог:</span> <span style='color:{nwend_col}; font-weight:700;'>{_fmt_signed_k(m.nw_lead_end)}</span>"
                f" · "
                f"<span style='color:#8798b0;'>IMP:</span> <span style='color:{imp_col}; font-weight:700;'>{m.avg_imp:+.1f}</span>"
            )
            econ_lbl.setTextFormat(Qt.TextFormat.RichText)
            econ_lbl.setStyleSheet("border: none; font-size: 11.5px;")
            sb_lay.addWidget(econ_lbl)
            self.latest_match_layout.addWidget(stats_bar)

            # Карточки всех 5 наших игроков в этом матче
            our_players = m.players[:5]
            if our_players:
                p_row = QHBoxLayout()
                p_row.setSpacing(6)
                for p in our_players:
                    pc = QFrame()
                    pc.setObjectName("ItemChip")
                    pl = QVBoxLayout(pc)
                    pl.setContentsMargins(7, 5, 7, 5)
                    pl.setSpacing(3)

                    top_p = QHBoxLayout()
                    top_p.setSpacing(5)
                    hpath = self.icons.assets.get_hero_icon_path(p.hero_internal_name)
                    hpm = QPixmap(str(hpath)) if hpath else QPixmap()
                    himg = QLabel()
                    himg.setFixedSize(36, 21)
                    himg.setPixmap(_rounded_pixmap(hpm, 36, 21, radius=4))
                    top_p.addWidget(himg)

                    pname = p.alias_name or p.persona_name or str(p.steam_account_id)
                    if len(pname) > 10:
                        pname = pname[:9] + "…"
                    nl = QLabel(pname)
                    nl.setStyleSheet("font-size: 11.5px; font-weight: 700; color: #f0f4f8;")
                    top_p.addWidget(nl, 1)

                    if p.award:
                        aw_pm = draw_award_badge_pixmap(p.award, size=16)
                        if not aw_pm.isNull():
                            aw_lbl = QLabel()
                            aw_lbl.setFixedSize(16, 16)
                            aw_lbl.setPixmap(aw_pm)
                            aw_lbl.setToolTip(p.award)
                            top_p.addWidget(aw_lbl)
                    pl.addLayout(top_p)

                    kda_row = QHBoxLayout()
                    kda_row.setSpacing(4)
                    kda_lbl = QLabel(f"{p.kills}/{p.deaths}/{p.assists}")
                    kda_lbl.setStyleSheet("color: #e2e8f0; font-size: 11px; font-weight: 600;")
                    p_imp_col = "#56e37a" if p.imp > 0 else ("#ff7b7b" if p.imp < 0 else "#94a3b8")
                    imp_pill = QLabel(f"{p.imp:+d}")
                    imp_pill.setStyleSheet(f"color: {p_imp_col}; font-size: 10.5px; font-weight: 700;")
                    kda_row.addWidget(kda_lbl)
                    kda_row.addStretch(1)
                    kda_row.addWidget(imp_pill)
                    pl.addLayout(kda_row)

                    nw_k = f"{p.networth / 1000.0:.1f}k" if p.networth >= 1000 else str(p.networth)
                    sub_p = QLabel(f"{p.hero_name} · {nw_k}")
                    sub_p.setStyleSheet("color: #8798b0; font-size: 10px;")
                    pl.addWidget(sub_p)

                    p_row.addWidget(pc, 1)
                self.latest_match_layout.addLayout(p_row)
            self.latest_match_layout.addStretch(1)

        # ==================================================================
        # ПРАВАЯ ЧАСТЬ: «Последние игры» (серия до 10 игр)
        # ==================================================================
        cohort = (five_stack_matches or recent_matches)[:10]
        if not cohort:
            empty_r = QLabel("После загрузки матчей здесь появится серия формы (В/П), средний импакт, линии и главные причины поражений.")
            empty_r.setObjectName("MutedLabel")
            empty_r.setWordWrap(True)
            self.cohort_layout.addWidget(empty_r)
            self.cohort_layout.addStretch(1)
            return
        n = len(cohort)
        wins = sum(1 for x in cohort if x.is_victory)
        losses = n - wins
        c_wr = (wins / n * 100.0) if n else 0.0
        avg_imp = sum(x.avg_imp for x in cohort) / n if n else 0.0

        lane_won = 0
        lane_total = 0
        loss_verdicts: Counter[str] = Counter()
        win_verdicts: Counter[str] = Counter()
        for x in cohort:
            for ln in (x.top_lane, x.mid_lane, x.bot_lane):
                if ln != "UNKNOWN":
                    lane_total += 1
                    if ln in ("WIN", "STOMP"):
                        lane_won += 1
            if x.verdict_tag:
                if x.is_victory:
                    win_verdicts[x.verdict_tag] += 1
                else:
                    loss_verdicts[x.verdict_tag] += 1

        # Полоса формы (кликабельные пилюли В / П последних 10 игр)
        form_row = QHBoxLayout()
        form_row.setSpacing(5)
        f_lbl = QLabel("Форма:")
        f_lbl.setStyleSheet("color: #8798b0; font-size: 11.5px; font-weight: 600;")
        form_row.addWidget(f_lbl)
        for x in cohort:
            b = QPushButton("В" if x.is_victory else "П")
            b.setFixedSize(24, 24)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if x.is_victory:
                b.setStyleSheet(
                    "QPushButton { background-color: #133624; color: #56e37a; border: 1px solid #256d46; "
                    "border-radius: 5px; font-size: 11px; font-weight: 800; padding: 0; }"
                    "QPushButton:hover { border-color: #56e37a; }"
                )
            else:
                b.setStyleSheet(
                    "QPushButton { background-color: #3b171b; color: #ff7b7b; border: 1px solid #7d2c35; "
                    "border-radius: 5px; font-size: 11px; font-weight: 800; padding: 0; }"
                    "QPushButton:hover { border-color: #ff7b7b; }"
                )
            b.setToolTip(
                f"#{x.match_id} · {'Победа' if x.is_victory else 'Поражение'} · "
                f"{x.verdict_tag or 'Без вердикта'} · IMP {x.avg_imp:+.1f}"
            )
            b.clicked.connect(lambda _chk=False, mid=x.match_id: self.open_match_requested.emit(mid))
            form_row.addWidget(b)
        form_row.addStretch(1)
        self.cohort_layout.addLayout(form_row)

        # 3 мини-метрики когорты
        m_grid = QHBoxLayout()
        m_grid.setSpacing(8)
        wr_col = "#56e37a" if c_wr >= 52.0 else ("#ff7b7b" if c_wr <= 45.0 else "#f0b429")
        imp_col = "#56e37a" if avg_imp >= 0 else "#ff7b7b"
        lane_pct = (lane_won / lane_total * 100.0) if lane_total else 0.0
        lane_col = "#56e37a" if lane_pct >= 52.0 else ("#ff7b7b" if lane_pct <= 44.0 else "#cbd5e1")

        for k_title, k_val, k_sub, k_col in (
            ("WR серии", f"{c_wr:.0f}%", f"{wins}В – {losses}П", wr_col),
            ("Средний IMP", f"{avg_imp:+.1f}", f"за {n} игр", imp_col),
            ("Линии", f"{lane_pct:.0f}%", f"{lane_won}/{lane_total} выигр.", lane_col),
        ):
            box = QFrame()
            box.setObjectName("ItemChip")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(8, 6, 8, 6)
            bl.setSpacing(1)
            tl = QLabel(k_title)
            tl.setStyleSheet("color: #8798b0; font-size: 10.5px; font-weight: 600;")
            vl = QLabel(k_val)
            vl.setStyleSheet(f"color: {k_col}; font-size: 16px; font-weight: 800;")
            sl = QLabel(k_sub)
            sl.setStyleSheet("color: #64748b; font-size: 10.5px;")
            bl.addWidget(tl)
            bl.addWidget(vl)
            bl.addWidget(sl)
            m_grid.addWidget(box, 1)
        self.cohort_layout.addLayout(m_grid)

        # Инсайты когорты (главная причина поражений и ключ побед)
        insights: list[str] = []
        if loss_verdicts:
            top_loss, cnt = loss_verdicts.most_common(1)[0]
            insights.append(
                f"<span style='color:#ff7b7b; font-weight:700;'>Частый сценарий поражений:</span> "
                f"<span style='color:#e2e8f0;'>{top_loss} ({cnt} из {losses})</span>"
            )
        if win_verdicts:
            top_win, cnt = win_verdicts.most_common(1)[0]
            insights.append(
                f"<span style='color:#56e37a; font-weight:700;'>Главный ключ побед:</span> "
                f"<span style='color:#e2e8f0;'>{top_win} ({cnt} из {wins})</span>"
            )
        if insights:
            ins_lbl = QLabel("<br>".join(insights))
            ins_lbl.setTextFormat(Qt.TextFormat.RichText)
            ins_lbl.setWordWrap(True)
            ins_lbl.setStyleSheet("font-size: 11.5px; line-height: 1.4;")
            self.cohort_layout.addWidget(ins_lbl)
        self.cohort_layout.addStretch(1)

    def refresh_from_db(self, game_mode: str) -> None:
        self._current_game_mode = game_mode
        mode_label = GAME_MODES_BY_CODE[game_mode].label if game_mode in GAME_MODES_BY_CODE else game_mode

        # 1. Патч
        patch = self.db.get_latest_patch()
        if patch:
            dt_str = (
                datetime.fromtimestamp(patch.release_timestamp, tz=timezone.utc).strftime("%d.%m.%Y")
                if patch.release_timestamp
                else "дата неизвестна"
            )
            self.patch_card.set_data(patch.version, f"Выход: {dt_str} · героев: {len(self.db.get_heroes())}")
        else:
            self.patch_card.set_data("Нет данных", "Нажмите «Обновить»")

        # 2 & 3. Матчи команды: KPI «MVP последних игр» + строгий 5-стак для «Последнего матча»
        all_matches = self.db.get_team_matches(limit=500)
        five_stack_matches = [m for m in all_matches if len(m.players) >= 5]

        mvp_sample = (five_stack_matches[:10] if len(five_stack_matches) >= 3 else all_matches[:10])
        mvp_profiles = compute_team_error_analytics(mvp_sample).player_profiles if mvp_sample else []
        if mvp_profiles:
            best_p = max(mvp_profiles, key=lambda p: (p.avg_imp, p.win_rate, p.avg_kp_pct))
            sample_tag = "5-стак" if len(five_stack_matches) >= 3 else "последних игр"
            self.mvp_card.set_data(
                f"{best_p.player_name} · {best_p.avg_imp:+.1f} IMP",
                f"WR {best_p.win_rate:.0f}% · KP {best_p.avg_kp_pct:.0f}% · {best_p.matches} игр ({sample_tag})",
                value_color="#f0b429" if best_p.avg_imp >= 0 else "#cbd5e1",
            )
        else:
            self.mvp_card.set_data("Нет данных", "Обновите вкладку «Матчи»")

        if five_stack_matches:
            lm = five_stack_matches[0]
            res_word = "Победа" if lm.is_victory else "Поражение"
            self.last_match_kpi_card.set_data(
                f"{res_word} · {_fmt_duration(lm.duration_seconds)}",
                f"{lm.verdict_tag or 'Матч'} · IMP {lm.avg_imp:+.1f} · {_fmt_unix_ago(lm.start_timestamp)}",
                value_color="#56e37a" if lm.is_victory else "#ff7b7b",
            )
        else:
            self.last_match_kpi_card.set_data("Нет 5-стака", "Показываются только игры впятером")

        # 4. Средний рейтинг команды + Форма команды KPI
        summaries = self.db.get_team_summaries(game_mode=game_mode)
        avg_medal, avg_mmr, spread = compute_average_team_rank([s.season_rank for s in summaries])
        if avg_mmr > 0:
            mmr_txt = f"~{avg_mmr:,} MMR".replace(",", " ")
            self.avg_rank_card.set_data(
                avg_medal,
                f"{mmr_txt} · {spread}" if spread else mmr_txt,
                value_color="#58c4dc",
            )
        else:
            self.avg_rank_card.set_data("Без ранга", "Обновите профили команды")

        total_m = sum(s.match_count for s in summaries)
        total_w = sum(s.win_count for s in summaries)
        avg_wr = (total_w / total_m * 100.0) if total_m > 0 else 0.0
        self.team_card.set_data(
            f"{len(summaries)} / 5 игр.",
            f"Средний WR: {avg_wr:.1f}% ({total_m:,} матчей)".replace(",", " ") if total_m else "Добавьте SteamID друзей",
            value_color="#56e37a" if avg_wr >= 51.0 else "#ffffff",
        )

        # 5. Рендер 5-колоночной витрины 7k+ меты
        self._render_role_meta_grid()

        # 6. Рендер последнего матча 5-стака и «Последних игр»
        self._render_latest_match_and_cohort(five_stack_matches, all_matches)

        # 7. Нижняя полоса команды (Керри, Мидер, Оффлейн, Саппорт, Саппорт)
        self.team_box_title.setText(f"Ваша команда — {mode_label}")
        self._clear_layout(self.team_strip_layout)
        if not summaries:
            empty_lbl = QLabel("Команда пока не настроена — перейдите на вкладку «Команда», чтобы добавить 5 игроков.")
            empty_lbl.setObjectName("MutedLabel")
            self.team_strip_layout.addWidget(empty_lbl)
        else:
            for s in summaries[:5]:
                mini = QFrame()
                mini.setObjectName("ItemChip")
                ml = QVBoxLayout(mini)
                ml.setContentsMargins(10, 8, 10, 8)
                ml.setSpacing(4)

                id_row = QHBoxLayout()
                id_row.setSpacing(8)
                av = QLabel()
                av.setFixedSize(34, 34)
                av.setPixmap(self.icons.avatar_pixmap(s.steam_account_id, 34, radius=6))

                nm_col = QVBoxLayout()
                nm_col.setSpacing(0)
                role_tag = SLOT_ROLE_NAMES.get(s.slot, "Игрок")
                alias_line = QLabel(f"{role_tag} · {s.custom_name or s.persona_name}")
                alias_line.setStyleSheet("font-weight: 700; font-size: 13px; color: #f0f4f8;")
                nick_raw = s.persona_name or str(s.steam_account_id)
                if len(nick_raw) > 19:
                    nick_raw = nick_raw[:18] + "…"
                nick_line = QLabel(nick_raw)
                nick_line.setStyleSheet("font-size: 11px; color: rgba(230, 237, 243, 0.52);")
                nm_col.addWidget(alias_line)
                nm_col.addWidget(nick_line)

                id_row.addWidget(av)
                id_row.addLayout(nm_col, 1)
                ml.addLayout(id_row)

                rank_line = QLabel(
                    f"{format_season_rank(s.season_rank)} · WR {s.win_rate:.1f}% ({s.match_count} игр)"
                    if s.match_count
                    else f"{format_season_rank(s.season_rank)} · нет матчей"
                )
                rank_line.setObjectName("MutedLabel")

                pick_text = f"Пик: {s.selected_hero_name}" if s.selected_hero_name else f"Топ: {s.top_hero_name}"
                pick_line = QLabel(pick_text)
                pick_line.setStyleSheet("color: #f0b429; font-size: 12px; font-weight: 600;")

                ml.addWidget(rank_line)
                ml.addWidget(pick_line)
                self.team_strip_layout.addWidget(mini, 1)
