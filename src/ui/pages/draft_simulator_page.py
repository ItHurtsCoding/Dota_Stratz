from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.database.db import DatabaseManager
from src.models.domain import Hero, PlayerModeSummary
from src.services.draft_analyzer import (
    RANDOM_DRAFT_MODES,
    DraftEvaluation,
    DraftSlotInput,
    evaluate_team_draft,
    generate_random_draft,
)
from src.services.draft_ml_model import DraftMLPrediction, predict_draft_win_probability
from src.services.draft_recommender import DraftRecommendationReport, recommend_picks_for_slot
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache
from src.ui.pages.team_page import TeamRosterDialog
from src.ui.widgets import TopStartComboBox

DRAFT_ROLE_NAMES: dict[int, tuple[str, str]] = {
    1: ("Carry", "#60a5fa"),
    2: ("Mid", "#38bdf8"),
    3: ("Offlane", "#f59e0b"),
    4: ("Soft Support", "#f472b6"),
    5: ("Hard Support", "#34d399"),
}


def _rounded_pixmap(src: QPixmap, w: int, h: int, radius: int = 6) -> QPixmap:
    if src.isNull():
        out = QPixmap(w, h)
        out.fill(QColor("#141c27"))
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


class ShapDivergingBar(QWidget):
    """Горизонтальная расходящаяся от нуля полоска SHAP-вклада (+зелёный вправо, −красный влево)."""

    def __init__(self, shap_pct: float, max_abs: float = 14.0) -> None:
        super().__init__()
        self._val = float(shap_pct)
        self._max_abs = max(4.0, float(max_abs))
        self.setFixedHeight(14)
        self.setMinimumWidth(140)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        mid = w / 2.0

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#10161f"))
        p.drawRoundedRect(QRectF(0, 2, w, h - 4), 3.0, 3.0)

        ratio = min(1.0, abs(self._val) / self._max_abs)
        bar_w = ratio * (w / 2.0 - 2.0)
        if self._val > 0.05:
            p.setBrush(QColor("#2ea043"))
            p.drawRoundedRect(QRectF(mid, 2, max(3.0, bar_w), h - 4), 2.5, 2.5)
        elif self._val < -0.05:
            p.setBrush(QColor("#dc3545"))
            p.drawRoundedRect(QRectF(mid - max(3.0, bar_w), 2, max(3.0, bar_w), h - 4), 2.5, 2.5)

        p.setBrush(QColor("#64748b"))
        p.drawRect(QRectF(mid - 0.6, 0, 1.2, h))
        p.end()


class DraftSlotCard(QFrame):
    """Карточка выбора героя для одного из 5 игроков команды в Draft Simulator 9000."""

    hero_changed = Signal()
    recommend_requested = Signal(int)  # slot (1..5)
    player_assigned = Signal(int, int)  # slot (1..5), steam_account_id (0=clear, -1=open roster)
    manage_roster_requested = Signal(int, int)  # slot (1..5), current_steam_id

    def __init__(self, slot: int, icons: IconCache) -> None:
        super().__init__()
        self.slot = slot
        self.icons = icons
        self.steam_account_id = 0
        self.player_name = f"Игрок {slot}"
        self.role_name, self.accent = DRAFT_ROLE_NAMES.get(slot, (f"Pos {slot}", "#94a3b8"))
        self._all_heroes: list[Hero] = []
        self._selected_hero_id = 0
        self.setObjectName("Card")
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(7)

        # Шапка: аватар + роль + переключатель игрока на позиции
        top = QHBoxLayout()
        top.setSpacing(7)

        self.avatar_lbl = QLabel()
        self.avatar_lbl.setFixedSize(30, 30)
        top.addWidget(self.avatar_lbl)

        nm_col = QVBoxLayout()
        nm_col.setSpacing(1)
        self.role_lbl = QLabel(self.role_name)
        self.role_lbl.setStyleSheet(
            f"color: {self.accent}; font-size: 11px; font-weight: 800; letter-spacing: 0.4px;"
        )
        self.player_combo = QComboBox()
        self.player_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.player_combo.setToolTip(
            "Нажмите, чтобы переназначить игрока на эту позицию (с авто-обменом слотов) или изменить состав по SteamID64"
        )
        self.player_combo.setStyleSheet(
            "QComboBox { background-color: transparent; color: #f0f4f8; font-size: 12.5px; font-weight: 700; "
            "border: 1px solid transparent; border-radius: 4px; padding: 1px 4px 1px 2px; min-height: 20px; }"
            "QComboBox:hover { background-color: #162131; border: 1px solid #2b3b50; }"
            "QComboBox::drop-down { width: 14px; border: none; }"
            "QComboBox QAbstractItemView { background-color: #131c27; color: #e6edf3; "
            "border: 1px solid #2b3b50; selection-background-color: #243447; font-size: 12px; }"
        )
        self.player_combo.activated.connect(self._on_player_combo_activated)
        nm_col.addWidget(self.role_lbl)
        nm_col.addWidget(self.player_combo)
        top.addLayout(nm_col, 1)

        self.rec_slot_btn = QPushButton("Топ-5")
        self.rec_slot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rec_slot_btn.setToolTip(
            f"Подобрать Топ-5 лучших героев на {self.role_name} (RecSys: Bayes + SVD + MatchUp)"
        )
        self.rec_slot_btn.setStyleSheet(
            "QPushButton { background-color: #1f1736; color: #c4b5fd; border: 1px solid #6d28d9; "
            "border-radius: 5px; padding: 3px 7px; font-size: 10px; font-weight: 700; }"
            "QPushButton:hover { background-color: #2d2052; color: #ede9fe; }"
        )
        self.rec_slot_btn.clicked.connect(lambda: self.recommend_requested.emit(self.slot))
        top.addWidget(self.rec_slot_btn)
        lay.addLayout(top)

        # Портрет выбранного героя
        self.portrait_lbl = QLabel("Выберите героя")
        self.portrait_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.portrait_lbl.setFixedHeight(64)
        self.portrait_lbl.setStyleSheet(
            "background-color: #10161f; border: 1px dashed #2a394c; border-radius: 6px; "
            "color: #64748b; font-size: 11px;"
        )
        lay.addWidget(self.portrait_lbl)

        # Быстрый поиск героя для этого слота (Enter — выбрать первый найденный)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Поиск героя...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_search_changed)
        self.search_input.returnPressed.connect(self._on_search_enter)
        lay.addWidget(self.search_input)

        # Выпадающий список героев (всегда открывается с самого верха!)
        self.hero_combo = TopStartComboBox()
        self.hero_combo.setIconSize(HERO_ICON_SIZE)
        self.hero_combo.activated.connect(self._on_combo_activated)
        lay.addWidget(self.hero_combo)

        # Мини-строка статистики (личный пул + роль + мета)
        self.stats_lbl = QLabel("—")
        self.stats_lbl.setWordWrap(True)
        self.stats_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.stats_lbl.setStyleSheet("color: #8798b0; font-size: 11px;")
        lay.addWidget(self.stats_lbl)

        self.role_warn_lbl = QLabel("")
        self.role_warn_lbl.setWordWrap(True)
        self.role_warn_lbl.setVisible(False)
        lay.addWidget(self.role_warn_lbl)

    def populate_heroes(self, heroes: list[Hero]) -> None:
        self._all_heroes = sorted(heroes, key=lambda x: x.label.lower())
        self._rebuild_combo(self.search_input.text())

    def _rebuild_combo(self, filter_text: str = "") -> None:
        q = filter_text.strip().lower()
        filtered = [
            h
            for h in self._all_heroes
            if not q or q in h.label.lower() or q in h.name.lower() or q in (h.ru_name or "").lower()
        ]
        self.hero_combo.blockSignals(True)
        self.hero_combo.clear()
        if not q:
            self.hero_combo.addItem("— Выберите героя —", 0)
        for h in filtered:
            self.hero_combo.addItem(self.icons.hero_icon(h.name), h.label, h.hero_id)
        if not q:
            idx = self.hero_combo.findData(self._selected_hero_id) if self._selected_hero_id > 0 else 0
            self.hero_combo.setCurrentIndex(idx if idx >= 0 else 0)
        elif self.hero_combo.count() > 0:
            self.hero_combo.setCurrentIndex(0)
        self.hero_combo.blockSignals(False)

    def _on_search_changed(self, text: str) -> None:
        self._rebuild_combo(text)

    def _on_search_enter(self) -> None:
        if self.hero_combo.count() == 0:
            return
        hid = int(self.hero_combo.currentData() or 0)
        if hid > 0:
            self._commit_hero_selection(hid)

    def _on_combo_activated(self, _index: int) -> None:
        hid = int(self.hero_combo.currentData() or 0)
        self._commit_hero_selection(hid)

    def _commit_hero_selection(self, hero_id: int) -> None:
        self._selected_hero_id = int(hero_id)
        if self.search_input.text():
            self.search_input.blockSignals(True)
            self.search_input.clear()
            self.search_input.blockSignals(False)
            self._rebuild_combo("")
        else:
            idx = self.hero_combo.findData(self._selected_hero_id)
            self.hero_combo.blockSignals(True)
            self.hero_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.hero_combo.blockSignals(False)
        self._update_portrait_only()
        self.hero_changed.emit()

    def _on_player_combo_activated(self, _index: int) -> None:
        val = int(self.player_combo.currentData() or 0)
        if val == -1:
            # Возвращаем визуально текущего игрока и открываем окно состава
            cur_idx = self.player_combo.findData(self.steam_account_id)
            if cur_idx >= 0:
                self.player_combo.blockSignals(True)
                self.player_combo.setCurrentIndex(cur_idx)
                self.player_combo.blockSignals(False)
            self.manage_roster_requested.emit(self.slot, self.steam_account_id)
            return
        if val != self.steam_account_id:
            self.player_assigned.emit(self.slot, val)

    def set_player_info(
        self,
        summary: PlayerModeSummary | None,
        all_members: list[PlayerModeSummary] | None = None,
    ) -> None:
        if summary is None:
            self.steam_account_id = 0
            self.player_name = f"Игрок {self.slot}"
            self.avatar_lbl.setPixmap(self.icons.avatar_pixmap(0, 30, radius=6))
        else:
            self.steam_account_id = summary.steam_account_id
            self.player_name = summary.custom_name or summary.persona_name or f"Игрок {self.slot}"
            self.avatar_lbl.setPixmap(self.icons.avatar_pixmap(summary.steam_account_id, 30, radius=6))

        self.player_combo.blockSignals(True)
        self.player_combo.clear()
        roster = all_members or ([summary] if summary is not None else [])
        for m in roster:
            nm = m.custom_name or m.persona_name or str(m.steam_account_id)
            if m.slot == self.slot:
                label = nm
            elif 1 <= m.slot <= 5:
                role_s = DRAFT_ROLE_NAMES.get(m.slot, (f"Pos {m.slot}", ""))[0]
                label = f"{nm} ({role_s})"
            else:
                label = f"{nm} (Запас)"
            self.player_combo.addItem(label, m.steam_account_id)
        self.player_combo.addItem("— Свободный слот —", 0)
        self.player_combo.addItem("+ Состав / SteamID64...", -1)
        idx = self.player_combo.findData(self.steam_account_id)
        if idx >= 0:
            self.player_combo.setCurrentIndex(idx)
        self.player_combo.blockSignals(False)

    def current_hero_id(self) -> int:
        return self._selected_hero_id

    def set_hero_id(self, hero_id: int) -> None:
        self._selected_hero_id = int(hero_id)
        if self.search_input.text():
            self.search_input.blockSignals(True)
            self.search_input.clear()
            self.search_input.blockSignals(False)
            self._rebuild_combo("")
        else:
            idx = self.hero_combo.findData(self._selected_hero_id)
            self.hero_combo.blockSignals(True)
            self.hero_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.hero_combo.blockSignals(False)
        self._update_portrait_only()

    def _update_portrait_only(self) -> None:
        hid = self.current_hero_id()
        if hid <= 0:
            self.portrait_lbl.clear()
            self.portrait_lbl.setText("Выберите героя")
            self.portrait_lbl.setStyleSheet(
                "background-color: #10161f; border: 1px dashed #2a394c; border-radius: 6px; "
                "color: #64748b; font-size: 11px;"
            )
            self.stats_lbl.setText("—")
            self.role_warn_lbl.setVisible(False)

    def update_hero_visuals(
        self,
        hero: Hero | None,
        personal_html: str = "",
        meta_html: str = "",
        role_fit_status: str = "good",
        main_role_name: str = "",
        role_share_pct: float | None = None,
    ) -> None:
        if hero is None:
            self._update_portrait_only()
            return
        hpath = self.icons.assets.get_hero_icon_path(hero.name)
        pm = QPixmap(str(hpath)) if hpath else QPixmap()
        self.portrait_lbl.setText("")
        border_col = "#ff5252" if role_fit_status == "terrible" else "#2b3b50"
        self.portrait_lbl.setStyleSheet(f"border: 1.5px solid {border_col}; border-radius: 6px; background: #10161f;")
        self.portrait_lbl.setPixmap(_rounded_pixmap(pm, 150, 62, radius=5))
        lines = [x for x in (personal_html, meta_html) if x]
        self.stats_lbl.setText("<br>".join(lines) if lines else "—")

        if role_fit_status == "terrible":
            sh_txt = f" ({role_share_pct:.1f}%)" if role_share_pct is not None else ""
            hint = f" → {main_role_name}" if main_role_name else ""
            prefix = "Ужасно" if (role_share_pct is None or role_share_pct < 3.0) else "Плохо"
            self.role_warn_lbl.setText(f"{prefix} на поз.{self.slot}{sh_txt}{hint}")
            self.role_warn_lbl.setStyleSheet(
                "background-color: #3b1419; color: #ff6b6b; border: 1px solid #8a2c37; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10.5px; font-weight: 700;"
            )
            self.role_warn_lbl.setVisible(True)
        else:
            self.role_warn_lbl.setVisible(False)


class DraftSimulatorPage(QWidget):
    """
    Вкладка «Draft Simulator 9000»:
    1) Выбор 5 героев для каждого игрока нашей команды
    2) Подробная оценка и объяснение драфта (главный вес — наши игроки и синергия 5 героев; меньший — мета)
    3) 3–5 вражеских героев, против которых хорош каждый из наших героев (без лишних объяснений)
    """

    request_sync_draft_matchups = Signal(list)  # list[int] hero_ids
    team_changed = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._current_game_mode = "ALL_PICK_RANKED"
        self._heroes_by_id: dict[int, Hero] = {}
        self._heroes_loaded = False
        self._cards: dict[int, DraftSlotCard] = {}
        self._enemy_combos: list[TopStartComboBox] = []
        self._active_rec_slot: int = 0
        self._last_evaluation: DraftEvaluation | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(18, 14, 18, 18)
        root.setSpacing(14)
        self.scroll.setWidget(content)

        # ------------------------------------------------------------------
        # Шапка + кнопки управления
        # ------------------------------------------------------------------
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Draft Simulator 9000")
        title_lbl.setStyleSheet(
            "font-family: 'Exo 2', 'Manrope', sans-serif; font-size: 19px; font-weight: 800; color: #fb7185;"
        )
        sub_lbl = QLabel(
            "Выберите 5 героев вашей команды: алгоритм оценит драфт по личному пулу игроков и синергии 5 героев "
            "(главный фактор) + мете патча (второстепенно), а также покажет лучшие цели для каждого пика."
        )
        sub_lbl.setObjectName("MutedLabel")
        sub_lbl.setWordWrap(True)
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        top_row.addLayout(title_col, 1)

        self.sync_matchups_btn = QPushButton("Загрузить синергии (1 запрос)")
        self.sync_matchups_btn.setObjectName("PrimaryButton")
        self.sync_matchups_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_matchups_btn.clicked.connect(self._emit_sync_matchups)

        top_row.addWidget(self.sync_matchups_btn)
        root.addLayout(top_row)

        # Компактная панель инструментов: Рандом драфта по критерию + быстрые действия
        toolbar_row = QHBoxLayout()
        toolbar_row.setSpacing(8)

        crit_lbl = QLabel("Критерий рандома:")
        crit_lbl.setObjectName("MutedLabel")

        self.random_mode_combo = QComboBox()
        self.random_mode_combo.setMinimumWidth(190)
        for code, label in RANDOM_DRAFT_MODES:
            self.random_mode_combo.addItem(label, code)
        self.random_mode_combo.setToolTip(
            "Выберите, откуда подбирать героев строго по позициям (Carry / Mid / Offlane / Soft Support / Hard Support)"
        )

        self.random_btn = QPushButton("Рандом драфт")
        self.random_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.random_btn.setToolTip(
            "Подобрать 5 случайных уникальных героев строго на свои позиции по выбранному критерию"
        )
        self.random_btn.setStyleSheet(
            "QPushButton { background-color: #163247; color: #7dd3fc; border: 1px solid #38bdf8; "
            "border-radius: 6px; padding: 6px 14px; font-weight: 700; }"
            "QPushButton:hover { background-color: #1e4461; color: #bae6fd; }"
            "QPushButton:pressed { background-color: #112636; }"
        )
        self.random_btn.clicked.connect(self._randomize_draft)

        self.recommend_btn = QPushButton("Подобрать пик (RecSys)")
        self.recommend_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recommend_btn.setToolTip(
            "Подобрать Топ-5 героев в пустой слот (Bayes + SVD + синергии + контрпики врагам)"
        )
        self.recommend_btn.setStyleSheet(
            "QPushButton { background-color: #24183d; color: #d8b4fe; border: 1px solid #8b5cf6; "
            "border-radius: 6px; padding: 6px 13px; font-weight: 700; }"
            "QPushButton:hover { background-color: #322157; color: #f3e8ff; }"
        )
        self.recommend_btn.clicked.connect(self._recommend_auto_slot)

        self.manage_roster_btn = QPushButton("Состав команды")
        self.manage_roster_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.manage_roster_btn.setToolTip(
            "Добавить игрока по SteamID64, переименовать или переназначить позиции (Pos 1–5 / Запас)"
        )
        self.manage_roster_btn.clicked.connect(lambda: self._open_roster_dialog(1, 0))

        self.import_team_btn = QPushButton("Взять из «Команды»")
        self.import_team_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_team_btn.clicked.connect(self._import_from_team_picks)

        self.clear_btn = QPushButton("Очистить")
        self.clear_btn.setObjectName("GhostButton")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear_draft)

        toolbar_row.addWidget(crit_lbl)
        toolbar_row.addWidget(self.random_mode_combo)
        toolbar_row.addWidget(self.random_btn)
        toolbar_row.addWidget(self.recommend_btn)
        toolbar_row.addStretch(1)
        toolbar_row.addWidget(self.manage_roster_btn)
        toolbar_row.addWidget(self.import_team_btn)
        toolbar_row.addWidget(self.clear_btn)
        root.addLayout(toolbar_row)

        # ------------------------------------------------------------------
        # 1. Пять карточек выбора героев для каждого игрока команды
        # ------------------------------------------------------------------
        slots_row = QHBoxLayout()
        slots_row.setSpacing(10)
        for slot in range(1, 6):
            card = DraftSlotCard(slot, self.icons)
            card.hero_changed.connect(self._recompute_draft)
            card.recommend_requested.connect(self._show_recommendations_for_slot)
            card.player_assigned.connect(self._on_slot_player_assigned)
            card.manage_roster_requested.connect(self._open_roster_dialog)
            self._cards[slot] = card
            slots_row.addWidget(card, 1)
        root.addLayout(slots_row)

        # ------------------------------------------------------------------
        # 1.2. Компактная полоса вражеского пика (для контрпиков в RecSys)
        # ------------------------------------------------------------------
        enemy_card = QFrame()
        enemy_card.setObjectName("ItemChip")
        ec_lay = QHBoxLayout(enemy_card)
        ec_lay.setContentsMargins(12, 7, 12, 7)
        ec_lay.setSpacing(8)

        en_lbl = QLabel("Пик врага:")
        en_lbl.setStyleSheet("color: #ff8b8b; font-size: 11.5px; font-weight: 700;")
        ec_lay.addWidget(en_lbl)

        for idx in range(5):
            cb = TopStartComboBox()
            cb.setIconSize(HERO_ICON_SIZE)
            cb.setMinimumWidth(140)
            cb.activated.connect(self._on_enemy_changed)
            self._enemy_combos.append(cb)
            ec_lay.addWidget(cb, 1)

        self.random_enemies_btn = QPushButton("Рандом врагов")
        self.random_enemies_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.random_enemies_btn.setToolTip(
            "Подобрать 5 около-метовых героев врага строго по позициям (Carry / Mid / Offlane / Soft / Hard) "
            "без пересечений с вашей командой"
        )
        self.random_enemies_btn.setStyleSheet(
            "QPushButton { background-color: #33161d; color: #fda4af; border: 1px solid #be123c; "
            "border-radius: 5px; padding: 5px 11px; font-size: 11.5px; font-weight: 700; }"
            "QPushButton:hover { background-color: #4c1d29; color: #fecdd3; }"
        )
        self.random_enemies_btn.clicked.connect(self._randomize_enemies)

        clear_en_btn = QPushButton("Сброс врагов")
        clear_en_btn.setObjectName("GhostButton")
        clear_en_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_en_btn.clicked.connect(self._clear_enemies)

        ec_lay.addWidget(self.random_enemies_btn)
        ec_lay.addWidget(clear_en_btn)
        root.addWidget(enemy_card)

        # ------------------------------------------------------------------
        # 1.5. Панель RecSys-рекомендаций (появляется при нажатии «Топ-5» / «Подобрать пик»)
        # ------------------------------------------------------------------
        self.rec_host = QFrame()
        self.rec_host.setObjectName("Card")
        self.rec_host.setVisible(False)
        self.rec_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.rec_layout = QVBoxLayout(self.rec_host)
        self.rec_layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        self.rec_layout.setContentsMargins(16, 12, 16, 14)
        self.rec_layout.setSpacing(8)
        root.addWidget(self.rec_host)

        # ------------------------------------------------------------------
        # 2. Блок результата: Оценка драфта + Объяснение + Против кого хорош каждый герой
        # ------------------------------------------------------------------
        self.result_host = QWidget()
        self.result_host.setStyleSheet("background: transparent;")
        self.result_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.result_layout = QVBoxLayout(self.result_host)
        self.result_layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        self.result_layout.setContentsMargins(0, 0, 0, 0)
        self.result_layout.setSpacing(12)
        root.addWidget(self.result_host)
        root.addStretch(1)

    def set_busy(self, busy: bool) -> None:
        self.sync_matchups_btn.setEnabled(not busy and len(self.selected_hero_ids()) > 0)

    def selected_hero_ids(self) -> list[int]:
        allies = [c.current_hero_id() for c in self._cards.values() if c.current_hero_id() > 0]
        enemies = self.enemy_hero_ids()
        return list(dict.fromkeys(allies + enemies))

    def enemy_hero_ids(self) -> list[int]:
        out: list[int] = []
        for cb in self._enemy_combos:
            hid = int(cb.currentData() or 0)
            if hid > 0 and hid not in out:
                out.append(hid)
        return out

    def _ensure_enemy_combos_populated(self) -> None:
        if any(cb.count() > 1 for cb in self._enemy_combos):
            return
        heroes = list(self._heroes_by_id.values()) or self.db.get_heroes()
        if not heroes:
            return
        self._heroes_by_id = {h.hero_id: h for h in heroes}
        sorted_heroes = sorted(heroes, key=lambda x: x.label.lower())
        enemy_role_hints = ("Carry", "Mid", "Offlane", "Soft Sup", "Hard Sup")
        for idx, cb in enumerate(self._enemy_combos, start=1):
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(f"— {enemy_role_hints[idx - 1]} —", 0)
            for h in sorted_heroes:
                cb.addItem(self.icons.hero_icon(h.name), h.label, h.hero_id)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)

    def _clear_enemies(self) -> None:
        for cb in self._enemy_combos:
            cb.blockSignals(True)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)
        self._on_enemy_changed()

    def _randomize_enemies(self) -> None:
        self._ensure_enemy_combos_populated()
        ally_ids = {c.current_hero_id() for c in self._cards.values() if c.current_hero_id() > 0}
        prev_enemies = {
            slot: int(cb.currentData() or 0)
            for slot, cb in enumerate(self._enemy_combos, start=1)
        }
        picked = generate_random_draft(
            db=self.db,
            slot_account_ids={},
            mode="meta_near",
            game_mode=self._current_game_mode,
            previous_hero_ids=prev_enemies,
            exclude_hero_ids=ally_ids,
        )
        if not picked:
            return
        for slot, cb in enumerate(self._enemy_combos, start=1):
            hid = picked.get(slot, 0)
            idx = cb.findData(hid) if hid > 0 else 0
            cb.blockSignals(True)
            cb.setCurrentIndex(idx if idx >= 0 else 0)
            cb.blockSignals(False)
        self._on_enemy_changed()

    def _on_enemy_changed(self) -> None:
        self._recompute_draft()

    def _recommend_auto_slot(self) -> None:
        # Берём первый пустой слот (если все заняты — слот 1 Carry); внутри панели можно переключить любую роль!
        target = next((s for s in range(1, 6) if self._cards[s].current_hero_id() <= 0), 1)
        self._show_recommendations_for_slot(target)

    def _hide_recommendations(self) -> None:
        self._active_rec_slot = 0
        self.rec_host.setVisible(False)
        self._clear_layout(self.rec_layout)

    def _apply_recommendation(self, slot: int, hero_id: int) -> None:
        if slot in self._cards:
            self._cards[slot].set_hero_id(hero_id)
        # Если остались другие пустые слоты — автоматически переходим к следующему пустому слоту!
        next_empty = next((s for s in range(1, 6) if self._cards[s].current_hero_id() <= 0), 0)
        if next_empty > 0:
            self._active_rec_slot = next_empty
        else:
            self._hide_recommendations()
        self._recompute_draft()

    def _show_recommendations_for_slot(self, slot: int) -> None:
        if slot not in self._cards:
            return
        self._active_rec_slot = slot
        card = self._cards[slot]
        ally_slots = {sl: c.current_hero_id() for sl, c in self._cards.items() if c.current_hero_id() > 0}
        enemies = self.enemy_hero_ids()

        rep: DraftRecommendationReport = recommend_picks_for_slot(
            db=self.db,
            target_slot=slot,
            target_account_id=card.steam_account_id,
            target_player_name=card.player_name,
            ally_slots=ally_slots,
            enemy_hero_ids=enemies,
            game_mode=self._current_game_mode,
            bracket_basic="DIVINE_IMMORTAL",
            top_k=5,
        )

        self._clear_layout(self.rec_layout)
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        t_lbl = QLabel(f"RecSys Подборщик пиков — {rep.target_role_name} ({rep.player_name})")
        t_lbl.setStyleSheet("color: #d8b4fe; font-size: 13.5px; font-weight: 800;")
        meta_lbl = QLabel(
            f"Empirical Bayes + SVD (rank {rep.svd_rank}, matchUp: {rep.matchup_coverage} гер.)"
            + (f" · Закрываем: {rep.weakest_stage_label}" if rep.weakest_stage_label else "")
            + (f" · Против {len(enemies)} враг." if enemies else "")
        )
        meta_lbl.setObjectName("MutedLabel")
        close_btn = QPushButton("Закрыть")
        close_btn.setObjectName("GhostButton")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self._hide_recommendations)

        hdr.addWidget(t_lbl)
        hdr.addWidget(meta_lbl, 1)
        hdr.addWidget(close_btn)
        self.rec_layout.addLayout(hdr)

        # Переключатель всех 5 позиций прямо внутри панели RecSys (можно выбрать ЛЮБУЮ роль в 1 клик!)
        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(6)
        tab_hint = QLabel("Для кого подобрать:")
        tab_hint.setObjectName("MutedLabel")
        tabs_row.addWidget(tab_hint)
        for sl in range(1, 6):
            c = self._cards[sl]
            is_empty = c.current_hero_id() <= 0
            is_cur = sl == slot
            short_lbl = f"{c.role_name} · {c.player_name}" + (" (пусто)" if is_empty else "")
            tb = QPushButton(short_lbl)
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            if is_cur:
                tb.setStyleSheet(
                    "QPushButton { background-color: #3b1d6e; color: #f5f3ff; border: 1px solid #a78bfa; "
                    "border-radius: 5px; padding: 4px 10px; font-size: 11px; font-weight: 800; }"
                )
            elif is_empty:
                tb.setStyleSheet(
                    "QPushButton { background-color: #162133; color: #cbd5e1; border: 1px dashed #475569; "
                    "border-radius: 5px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background-color: #223047; color: #f8fafc; }"
                )
            else:
                tb.setStyleSheet(
                    "QPushButton { background-color: #111824; color: #7c8da5; border: 1px solid #1e293b; "
                    "border-radius: 5px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { background-color: #1b2638; color: #e2e8f0; }"
                )
            tb.clicked.connect(lambda _=False, target_sl=sl: self._show_recommendations_for_slot(target_sl))
            tabs_row.addWidget(tb)
        tabs_row.addStretch(1)
        self.rec_layout.addLayout(tabs_row)

        if not rep.recommendations:
            empty = QLabel("Нет доступных профильных героев для этой позиции (проверьте загрузку базы героев).")
            empty.setObjectName("MutedLabel")
            self.rec_layout.addWidget(empty)
            self.rec_host.setVisible(True)
            return

        cards_row = QHBoxLayout()
        cards_row.setSpacing(8)
        for rank_idx, rec in enumerate(rep.recommendations, start=1):
            rc = QFrame()
            rc.setObjectName("ItemChip")
            rc.setStyleSheet(
                "QFrame#ItemChip { background-color: #131b27; border: 1px solid #2b3852; border-radius: 8px; }"
            )
            rl = QVBoxLayout(rc)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(5)

            top_r = QHBoxLayout()
            top_r.setSpacing(6)
            ic = QLabel()
            ic.setFixedSize(44, 25)
            hpath = self.icons.assets.get_hero_icon_path(rec.hero_internal_name)
            if hpath:
                ic.setPixmap(_rounded_pixmap(QPixmap(str(hpath)), 44, 25, radius=4))
            nm = QLabel(f"#{rank_idx} {rec.hero_name}")
            nm.setStyleSheet("color: #f8fafc; font-size: 12px; font-weight: 700; border: none;")
            sc_col = "#56e37a" if rec.total_score >= 72 else ("#f0b429" if rec.total_score >= 58 else "#94a3b8")
            sc = QLabel(f"{rec.total_score}")
            sc.setStyleSheet(
                f"font-family: 'Exo 2', sans-serif; color: {sc_col}; font-size: 15px; font-weight: 800; border: none;"
            )
            top_r.addWidget(ic)
            top_r.addWidget(nm, 1)
            top_r.addWidget(sc)
            rl.addLayout(top_r)

            # Мини-разбивка RecSys факторов
            parts: list[str] = []
            if rep.has_personal_pool and rec.bayesian_wr is not None:
                parts.append(f"Bayes {rec.bayesian_wr:.0f}% ({rec.personal_matches})")
            parts.append(f"SVD/MU {rec.matchup_score}")
            parts.append(f"Дыры {rec.gap_fill_score}")
            if rec.meta_tier:
                parts.append(f"Тир {rec.meta_tier}")
            sub = QLabel(" · ".join(parts))
            sub.setStyleSheet("color: #94a3b8; font-size: 10px; border: none;")
            sub.setWordWrap(True)
            rl.addWidget(sub)

            if rec.reasons:
                rs = QLabel(" · ".join(rec.reasons[:3]))
                rs.setStyleSheet("color: #c4b5fd; font-size: 10.5px; font-weight: 600; border: none;")
                rs.setWordWrap(True)
                rl.addWidget(rs)

            rl.addStretch(1)
            pick_btn = QPushButton(f"Выбрать на {rep.target_role_name}")
            pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pick_btn.setStyleSheet(
                "QPushButton { background-color: #1f1736; color: #e9d5ff; border: 1px solid #7c3aed; "
                "border-radius: 5px; padding: 4px 8px; font-size: 10.5px; font-weight: 700; }"
                "QPushButton:hover { background-color: #322157; }"
            )
            pick_btn.clicked.connect(lambda _=False, sl=slot, hid=rec.hero_id: self._apply_recommendation(sl, hid))
            rl.addWidget(pick_btn)

            cards_row.addWidget(rc, 1)

        self.rec_layout.addLayout(cards_row)
        self.rec_host.setVisible(True)

    def _open_roster_dialog(self, slot: int = 1, steam_id: int = 0) -> None:
        dlg = TeamRosterDialog(self.db, prefill_slot=slot, prefill_steam_id=steam_id, parent=self)
        dlg.exec()
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _on_slot_player_assigned(self, slot: int, steam_account_id: int) -> None:
        if steam_account_id > 0:
            self.db.set_team_member_slot(steam_account_id, slot, swap=True)
        else:
            # Снимаем текущего игрока с этого слота в «Запас»
            cur_sid = self._cards[slot].steam_account_id if slot in self._cards else 0
            if cur_sid > 0:
                self.db.set_team_member_slot(cur_sid, 0, swap=False)
        self.refresh_from_db(self._current_game_mode)
        self.team_changed.emit()

    def _clear_draft(self) -> None:
        for card in self._cards.values():
            card.set_hero_id(0)
        self._hide_recommendations()
        self._recompute_draft()

    def _randomize_draft(self) -> None:
        mode = str(self.random_mode_combo.currentData() or "best_mixed")
        slot_accounts = {slot: card.steam_account_id for slot, card in self._cards.items()}
        prev_heroes = {slot: card.current_hero_id() for slot, card in self._cards.items()}
        picked = generate_random_draft(
            db=self.db,
            slot_account_ids=slot_accounts,
            mode=mode,
            game_mode=self._current_game_mode,
            previous_hero_ids=prev_heroes,
            exclude_hero_ids=set(self.enemy_hero_ids()),
        )
        if not picked:
            return
        for slot, hid in picked.items():
            if slot in self._cards:
                self._cards[slot].set_hero_id(hid)
        self._recompute_draft()

    def _import_from_team_picks(self) -> None:
        summaries = self.db.get_team_summaries(game_mode=self._current_game_mode)
        by_slot = {s.slot: s for s in summaries if 1 <= s.slot <= 5}
        for slot in range(1, 6):
            s = by_slot.get(slot)
            if not s:
                continue
            target_hid = s.selected_hero_id
            if target_hid <= 0:
                pool = self.db.get_player_hero_stats(s.steam_account_id, self._current_game_mode, limit=1)
                if pool:
                    target_hid = pool[0].hero_id
            if target_hid > 0:
                self._cards[slot].set_hero_id(target_hid)
        self._recompute_draft()

    def _emit_sync_matchups(self) -> None:
        ids = self.selected_hero_ids()
        if ids:
            self.request_sync_draft_matchups.emit(ids)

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
                DraftSimulatorPage._clear_layout(item.layout())

    def refresh_from_db(self, game_mode: str = "ALL_PICK_RANKED") -> None:
        self._current_game_mode = game_mode
        heroes = self.db.get_heroes()
        self._heroes_by_id = {h.hero_id: h for h in heroes}
        if heroes and not self._heroes_loaded:
            for card in self._cards.values():
                card.populate_heroes(heroes)
            sorted_heroes = sorted(heroes, key=lambda x: x.label.lower())
            enemy_role_hints = ("Carry", "Mid", "Offlane", "Soft Sup", "Hard Sup")
            for idx, cb in enumerate(self._enemy_combos, start=1):
                cb.blockSignals(True)
                cb.clear()
                cb.addItem(f"— {enemy_role_hints[idx - 1]} —", 0)
                for h in sorted_heroes:
                    cb.addItem(self.icons.hero_icon(h.name), h.label, h.hero_id)
                cb.setCurrentIndex(0)
                cb.blockSignals(False)
            self._heroes_loaded = True
            # При первом открытии аккуратно подтягиваем уже выбранные пики из «Команды» (если есть)
            summaries = self.db.get_team_summaries(game_mode=game_mode)
            by_slot = {s.slot: s for s in summaries if 1 <= s.slot <= 5}
            for slot in range(1, 6):
                s = by_slot.get(slot)
                if s and s.selected_hero_id > 0:
                    self._cards[slot].set_hero_id(s.selected_hero_id)

        # Обновляем имена, переключатели позиций и аватарки 5 игроков команды
        summaries = self.db.get_team_summaries(game_mode=game_mode)
        by_slot = {s.slot: s for s in summaries if 1 <= s.slot <= 5}
        for slot in range(1, 6):
            self._cards[slot].set_player_info(by_slot.get(slot), all_members=summaries)

        self._recompute_draft()

    def _recompute_draft(self) -> None:
        self._clear_layout(self.result_layout)
        slot_inputs: list[DraftSlotInput] = []

        # Обновляем мини-статы на каждой карточке слота
        for slot in range(1, 6):
            card = self._cards[slot]
            hid = card.current_hero_id()
            hero = self._heroes_by_id.get(hid) if hid > 0 else None
            if hero is None:
                card.update_hero_visuals(None)
                continue
            slot_inputs.append(
                DraftSlotInput(
                    slot=slot,
                    role_name=card.role_name,
                    steam_account_id=card.steam_account_id,
                    player_name=card.player_name,
                    hero=hero,
                )
            )

        self.sync_matchups_btn.setEnabled(len(self.selected_hero_ids()) > 0)
        if self._active_rec_slot > 0 and self.rec_host.isVisible():
            self._show_recommendations_for_slot(self._active_rec_slot)

        # Запускаем оценку (даже если выбрано <5, чтобы показать личные статы на карточках)
        ev: DraftEvaluation | None = None
        if slot_inputs:
            ev = evaluate_team_draft(
                db=self.db,
                slots=slot_inputs,
                game_mode=self._current_game_mode,
                bracket_basic="DIVINE_IMMORTAL",
                enemy_hero_ids=self.enemy_hero_ids(),
            )
            rep_by_slot = {r.slot: r for r in ev.pick_reports}
            for s in slot_inputs:
                r = rep_by_slot.get(s.slot)
                if r and r.personal_wr is not None and r.personal_matches > 0:
                    if r.personal_tier == "good":
                        p_col = "#56e37a"    # 100+ игр (хорошо — зелёный)
                    elif r.personal_tier == "okay":
                        p_col = "#fb923c"    # 75–100 игр (окей — оранжевый)
                    elif r.personal_tier == "normal":
                        p_col = "#facc15"    # 35–75 игр (норм — жёлтый)
                    else:
                        p_col = "#ff7b7b"    # <35 игр (плохо — красный)
                    p_html = (
                        f"<span style='color:{p_col}; font-weight:700;'>"
                        f"{r.personal_wr:.0f}% · {r.personal_matches} игр</span>"
                    )
                else:
                    p_html = "<span style='color:#ff6b6b; font-weight:700;'>0 игр</span>"
                m_html = (
                    f"<span style='color:#8798b0;'>Мета: {r.meta_wr:.1f}%"
                    + (f" · Тир {r.meta_tier}" if r.meta_tier else "")
                    + "</span>"
                    if (r and r.meta_wr is not None)
                    else ""
                )
                self._cards[s.slot].update_hero_visuals(
                    s.hero,
                    personal_html=p_html,
                    meta_html=m_html,
                    role_fit_status=r.role_fit_status if r else "good",
                    main_role_name=r.main_role_name if r else "",
                    role_share_pct=r.role_share_pct if r else None,
                )

        if len(slot_inputs) < 5 or ev is None:
            self._last_evaluation = None
            all_sel = self.selected_hero_ids()
            if all_sel:
                cached = self.db.get_hero_matchups(all_sel, bracket_basic="DIVINE_IMMORTAL")
                miss_cnt = sum(1 for h in all_sel if h not in cached)
                self.sync_matchups_btn.setText(
                    f"Загрузить синергии ({miss_cnt} гер. · 1 запрос)" if miss_cnt else "Синергии в кэше (OK)"
                )
            placeholder = QFrame()
            placeholder.setObjectName("Card")
            pl = QVBoxLayout(placeholder)
            pl.setContentsMargins(20, 26, 20, 26)
            pl.setSpacing(6)
            en_cnt = len(self.enemy_hero_ids())
            t1 = QLabel(
                f"Выбрано героев: {len(slot_inputs)} из 5"
                + (f"  ·  Врагов: {en_cnt}" if en_cnt else "")
            )
            t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t1.setObjectName("SectionTitle")
            t2 = QLabel(
                "Нажмите «Подобрать пик (RecSys)» выше, чтобы добрать лучшие контрпики и синергии "
                "на любую свободную позицию, или выберите всех 5 героев для полного разбора драфта."
            )
            t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t2.setObjectName("MutedLabel")
            t2.setWordWrap(True)
            pl.addWidget(t1)
            pl.addWidget(t2)
            self.result_layout.addWidget(placeholder)
            return

        self._last_evaluation = ev
        if ev.missing_matchup_heroes:
            self.sync_matchups_btn.setText(f"Загрузить синергии ({len(ev.missing_matchup_heroes)} гер. · 1 запрос)")
        else:
            self.sync_matchups_btn.setText("Синергии в кэше (OK)")

        # ==================================================================
        # Карточка 1: Вердикт + Шкалы весов + Подробное объяснение
        # ==================================================================
        verdict_card = QFrame()
        verdict_card.setObjectName("Card")
        verdict_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        v_row = QHBoxLayout(verdict_card)
        v_row.setSizeConstraint(QHBoxLayout.SizeConstraint.SetMinimumSize)
        v_row.setContentsMargins(16, 14, 16, 14)
        v_row.setSpacing(18)

        # Левая часть: Балл, вердикт, резюме, 4 шкалы, 5 стадий и Рошан
        left_col = QVBoxLayout()
        left_col.setSpacing(7)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(10)
        if ev.verdict_level == "good":
            v_fg, v_bg, v_bd = "#56e37a", "#133624", "#256d46"
        elif ev.verdict_level == "normal":
            v_fg, v_bg, v_bd = "#f0b429", "#332810", "#7c5e17"
        else:
            v_fg, v_bg, v_bd = "#ff6b6b", "#3b171b", "#7d2c35"

        score_lbl = QLabel(f"{ev.score}/100")
        score_lbl.setStyleSheet(
            f"font-family: 'Exo 2', sans-serif; font-size: 26px; font-weight: 800; color: {v_fg};"
        )
        verdict_pill = QLabel(ev.verdict_label)
        verdict_pill.setStyleSheet(
            f"background-color: {v_bg}; color: {v_fg}; border: 1px solid {v_bd}; "
            f"border-radius: 6px; padding: 5px 12px; font-size: 13px; font-weight: 800;"
        )
        badge_row.addWidget(score_lbl)
        badge_row.addWidget(verdict_pill)
        badge_row.addStretch(1)
        left_col.addLayout(badge_row)

        sum_lbl = QLabel(ev.summary)
        sum_lbl.setWordWrap(True)
        sum_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        sum_lbl.setMinimumHeight(38)
        sum_lbl.setStyleSheet("color: #dbe4f0; font-size: 12px;")
        left_col.addWidget(sum_lbl)

        # 4 шкалы факторов (личный опыт + соответствие позициям + синергия + мета)
        for bar_title, bar_val, bar_col in (
            ("Личный опыт игроков (вес 35%)", ev.players_score, "#56e37a"),
            ("Соответствие позициям 1–5 (вес 25%)", ev.role_fit_score, "#fb7185"),
            ("Синергия и баланс 5 героев (вес 25%)", ev.synergy_score, "#58c4dc"),
            ("Сила в текущей мете (второстеп. · вес 15%)", ev.meta_score, "#c084fc"),
        ):
            b_hdr = QHBoxLayout()
            tl = QLabel(bar_title)
            tl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
            vl = QLabel(f"{bar_val}/100")
            vl.setStyleSheet(f"color: {bar_col}; font-size: 11px; font-weight: 700;")
            b_hdr.addWidget(tl)
            b_hdr.addStretch(1)
            b_hdr.addWidget(vl)
            left_col.addLayout(b_hdr)

            pb = QProgressBar()
            pb.setRange(0, 100)
            pb.setValue(bar_val)
            pb.setTextVisible(False)
            pb.setFixedHeight(7)
            pb.setStyleSheet(
                f"QProgressBar {{ background-color: #10161f; border: 1px solid #202c3d; border-radius: 3px; }}"
                f"QProgressBar::chunk {{ background-color: {bar_col}; border-radius: 3px; }}"
            )
            left_col.addWidget(pb)

        # Компактный блок 5 стадий игры (Laning -> End game) прямо в левой колонке — виден без прокрутки!
        if ev.stage_stats:
            sep = QFrame()
            sep.setFixedHeight(1)
            sep.setStyleSheet("background-color: #202c3d; border: none; margin-top: 6px; margin-bottom: 4px;")
            left_col.addWidget(sep)

            st_hdr = QHBoxLayout()
            st_hdr.setSpacing(6)
            st_title = QLabel("Стадии игры")
            st_title.setStyleSheet("color: #e6edf3; font-size: 12px; font-weight: 700;")
            has_dip = any(s.is_dip for s in ev.stage_stats)
            has_caut = any(s.status == "caution" for s in ev.stage_stats)
            sum_col = "#ff7b7b" if has_dip else ("#f0b429" if has_caut else "#56e37a")
            st_sum = QLabel(ev.stage_summary)
            st_sum.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            st_sum.setStyleSheet(f"color: {sum_col}; font-size: 10.5px; font-weight: 600;")
            st_hdr.addWidget(st_title)
            st_hdr.addWidget(st_sum, 1)
            left_col.addLayout(st_hdr)

            for st in ev.stage_stats:
                if st.status == "weak":
                    fg, bg, bdr, badge_txt = "#ff6b6b", "#33161c", "#7d2833", "Проседает"
                elif st.status == "caution":
                    fg, bg, bdr, badge_txt = "#f0b429", "#2a2110", "#6b501d", "Слабее"
                elif st.status == "strong":
                    fg, bg, bdr, badge_txt = "#56e37a", "#12291c", "#24663c", ("Пик силы" if st.is_peak else "Сильно")
                else:
                    fg, bg, bdr, badge_txt = "#93c5fd", "#152030", "#293a52", "Норм"

                s_row = QHBoxLayout()
                s_row.setSpacing(6)
                s_row.setContentsMargins(0, 1, 0, 1)

                nm = QLabel(st.label)
                nm.setFixedWidth(74)
                nm.setStyleSheet("color: #e2e8f0; font-size: 11px; font-weight: 700;")

                tm = QLabel(st.time_range)
                tm.setFixedWidth(44)
                tm.setStyleSheet("color: #64748b; font-size: 10px; font-weight: 600;")

                spb = QProgressBar()
                spb.setRange(0, 100)
                spb.setValue(st.score)
                spb.setTextVisible(False)
                spb.setFixedHeight(7)
                spb.setStyleSheet(
                    "QProgressBar { background-color: #10161f; border: 1px solid #202c3d; border-radius: 3px; }"
                    f"QProgressBar::chunk {{ background-color: {fg}; border-radius: 3px; }}"
                )
                if st.weak_heroes:
                    tip = f"{st.label} ({st.time_range}): {st.score}/100 · слабее на стадии: {', '.join(st.weak_heroes)}"
                    nm.setToolTip(tip)
                    spb.setToolTip(tip)

                sc = QLabel(f"{st.score}")
                sc.setFixedWidth(24)
                sc.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                sc.setStyleSheet(
                    f"font-family: 'Exo 2', 'Manrope', sans-serif; color: {fg}; font-size: 11.5px; font-weight: 800;"
                )

                badge = QLabel(badge_txt)
                badge.setFixedWidth(74)
                badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                badge.setStyleSheet(
                    f"background-color: {bg}; color: {fg}; border: 1px solid {bdr}; "
                    "border-radius: 4px; padding: 1px 4px; font-size: 9.5px; font-weight: 700;"
                )

                s_row.addWidget(nm)
                s_row.addWidget(tm)
                s_row.addWidget(spb, 1)
                s_row.addWidget(sc)
                s_row.addWidget(badge)
                left_col.addLayout(s_row)

        # Компактный стат «Потенциал Рошана» (Roshan Potential)
        sep_r = QFrame()
        sep_r.setFixedHeight(1)
        sep_r.setStyleSheet("background-color: #202c3d; border: none; margin-top: 4px; margin-bottom: 2px;")
        left_col.addWidget(sep_r)

        if ev.roshan_level in ("strong", "good"):
            r_fg, r_bg, r_bdr = "#56e37a", "#12291c", "#24663c"
        elif ev.roshan_level == "medium":
            r_fg, r_bg, r_bdr = "#f0b429", "#2a2110", "#6b501d"
        else:
            r_fg, r_bg, r_bdr = "#ff6b6b", "#33161c", "#7d2833"

        r_row = QHBoxLayout()
        r_row.setSpacing(6)
        r_row.setContentsMargins(0, 1, 0, 1)

        r_title = QLabel("Рошан")
        r_title.setFixedWidth(74)
        r_title.setStyleSheet("color: #e6edf3; font-size: 11.5px; font-weight: 700;")

        r_sub_txt = ", ".join(ev.roshan_heroes[:2]) if ev.roshan_heroes else "мало DPS"
        if len(r_sub_txt) > 16:
            r_sub_txt = r_sub_txt[:15] + "…"
        r_sub = QLabel(r_sub_txt)
        r_sub.setFixedWidth(104)
        r_sub.setStyleSheet("color: #8798b0; font-size: 10px; font-weight: 600;")

        r_pb = QProgressBar()
        r_pb.setRange(0, 100)
        r_pb.setValue(ev.roshan_score)
        r_pb.setTextVisible(False)
        r_pb.setFixedHeight(7)
        r_pb.setStyleSheet(
            "QProgressBar { background-color: #10161f; border: 1px solid #202c3d; border-radius: 3px; }"
            f"QProgressBar::chunk {{ background-color: {r_fg}; border-radius: 3px; }}"
        )
        r_tip = (
            f"Потенциал убийства Рошана: {ev.roshan_score}/100 ({ev.roshan_label})"
            + (f"\nГлавные герои по Рошану: {', '.join(ev.roshan_heroes)}" if ev.roshan_heroes else "\nВ драфте мало физ. урона и минус-брони по Рошану.")
        )
        r_title.setToolTip(r_tip)
        r_sub.setToolTip(r_tip)
        r_pb.setToolTip(r_tip)

        r_sc = QLabel(f"{ev.roshan_score}")
        r_sc.setFixedWidth(24)
        r_sc.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        r_sc.setStyleSheet(
            f"font-family: 'Exo 2', 'Manrope', sans-serif; color: {r_fg}; font-size: 11.5px; font-weight: 800;"
        )

        r_badge = QLabel(ev.roshan_label)
        r_badge.setFixedWidth(92)
        r_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        r_badge.setStyleSheet(
            f"background-color: {r_bg}; color: {r_fg}; border: 1px solid {r_bdr}; "
            "border-radius: 4px; padding: 1px 4px; font-size: 9.5px; font-weight: 700;"
        )

        r_row.addWidget(r_title)
        r_row.addWidget(r_sub)
        r_row.addWidget(r_pb, 1)
        r_row.addWidget(r_sc)
        r_row.addWidget(r_badge)
        left_col.addLayout(r_row)

        left_col.addStretch(1)

        # Правая часть: Объяснение (Плюсы / Риски / Мета) + ненавязчивый уголок «Без учёта пула»
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        exp_hdr_row = QHBoxLayout()
        exp_hdr_row.setSpacing(8)
        exp_title = QLabel("Почему драфт оценён именно так")
        exp_title.setObjectName("SectionTitle")

        pure_col = (
            "#56e37a" if ev.pure_draft_level == "good"
            else ("#f0b429" if ev.pure_draft_level == "normal" else "#ff7b7b")
        )
        pure_lbl = QLabel(
            f"<span style='color:#6e7e94;'>Без учёта пула:</span> "
            f"<span style='color:{pure_col}; font-weight:700;'>{ev.pure_draft_score}/100 · {ev.pure_draft_label}</span>"
        )
        pure_lbl.setTextFormat(Qt.TextFormat.RichText)
        pure_lbl.setStyleSheet(
            "background-color: rgba(16, 22, 31, 0.72); border: 1px solid #1f2b3a; "
            "border-radius: 5px; padding: 3px 9px; font-size: 10.5px;"
        )
        pure_lbl.setToolTip(
            f"{ev.pure_draft_summary}\n"
            "Оценивает драфт «по бумаге» без личного опыта игроков: роли 38.5% + синергия/баланс 38.5% + мета 23%."
        )
        exp_hdr_row.addWidget(exp_title)
        exp_hdr_row.addStretch(1)
        exp_hdr_row.addWidget(pure_lbl)
        right_col.addLayout(exp_hdr_row)

        if ev.pros:
            p_hdr = QLabel("Сильные стороны (наши герои и игроки)")
            p_hdr.setStyleSheet("color: #56e37a; font-size: 11.5px; font-weight: 700;")
            right_col.addWidget(p_hdr)
            for item in ev.pros:
                lbl = QLabel(f"+  {item}")
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #e2e8f0; font-size: 12px;")
                right_col.addWidget(lbl)

        if ev.warnings:
            w_hdr = QLabel("Не идеально / Обратить внимание")
            w_hdr.setStyleSheet("color: #f0b429; font-size: 11.5px; font-weight: 700; margin-top: 4px;")
            right_col.addWidget(w_hdr)
            for item in ev.warnings:
                lbl = QLabel(f"!  {item}")
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #fde68a; font-size: 12px;")
                right_col.addWidget(lbl)

        if ev.cons:
            c_hdr = QLabel("Риски и слабые места")
            c_hdr.setStyleSheet("color: #ff7b7b; font-size: 11.5px; font-weight: 700; margin-top: 4px;")
            right_col.addWidget(c_hdr)
            for item in ev.cons:
                lbl = QLabel(f"−  {item}")
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #f1d4d7; font-size: 12px;")
                right_col.addWidget(lbl)

        if ev.meta_notes:
            m_hdr = QLabel("Мета патча (второстепенный фактор)")
            m_hdr.setStyleSheet("color: #c084fc; font-size: 11.5px; font-weight: 700; margin-top: 4px;")
            right_col.addWidget(m_hdr)
            for item in ev.meta_notes:
                lbl = QLabel(f"•  {item}")
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #a8b7cc; font-size: 11.5px;")
                right_col.addWidget(lbl)

        if ev.missing_matchup_heroes:
            hint = QLabel(
                f"Для {len(ev.missing_matchup_heroes)} выбранных героев ещё не загружены данные синергий и контрпиков STRATZ. "
                "Нажмите «Загрузить синергии» вверху (1 запрос) — появятся точные связки и противостояние против врагов."
            )
            hint.setWordWrap(True)
            hint.setStyleSheet(
                "background-color: #1f1b10; color: #f0b429; border: 1px solid #59471a; "
                "border-radius: 6px; padding: 6px 9px; font-size: 11.5px;"
            )
            right_col.addWidget(hint)

        right_col.addStretch(1)

        v_row.addLayout(left_col, 10)
        v_row.addLayout(right_col, 13)

        # ==================================================================
        # Карточка 0.5: Прямое противостояние «Наш драфт vs Пик врага» (сразу под полосой врагов!)
        # ==================================================================
        if ev.enemy_comparison is not None:
            ec = ev.enemy_comparison
            vs_card = QFrame()
            vs_card.setObjectName("Card")
            vs_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            vl = QVBoxLayout(vs_card)
            vl.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
            vl.setContentsMargins(16, 10, 16, 12)
            vl.setSpacing(7)

            if ec.verdict_level == "good":
                efg, ebg, ebd = "#56e37a", "#133624", "#256d46"
            elif ec.verdict_level == "normal":
                efg, ebg, ebd = "#f0b429", "#332810", "#7c5e17"
            else:
                efg, ebg, ebd = "#ff6b6b", "#3b171b", "#7d2c35"

            vh = QHBoxLayout()
            vh.setSpacing(10)
            vt = QLabel("Противостояние драфтов (Мы vs Враги)")
            vt.setObjectName("SectionTitle")
            v_pill = QLabel(f"{ec.matchup_score}/100 · {ec.verdict_label}")
            v_pill.setStyleSheet(
                f"background-color: {ebg}; color: {efg}; border: 1px solid {ebd}; "
                "border-radius: 5px; padding: 3px 10px; font-size: 11.5px; font-weight: 800;"
            )
            vh.addWidget(vt)
            vh.addWidget(v_pill)
            vh.addStretch(1)
            vl.addLayout(vh)

            vtac = QLabel(ec.tactical_summary)
            vtac.setWordWrap(True)
            vtac.setStyleSheet("color: #dbe4f0; font-size: 12px; font-weight: 600;")
            vl.addWidget(vtac)

            if ec.stage_deltas:
                sd_row = QHBoxLayout()
                sd_row.setSpacing(8)
                for lbl, our_s, en_s, delta in ec.stage_deltas:
                    d_col = "#56e37a" if delta >= 4 else ("#ff6b6b" if delta <= -4 else "#94a3b8")
                    d_box = QFrame()
                    d_box.setObjectName("ItemChip")
                    dl = QVBoxLayout(d_box)
                    dl.setContentsMargins(8, 5, 8, 5)
                    dl.setSpacing(1)
                    l1 = QLabel(lbl)
                    l1.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 700; border: none;")
                    l2 = QLabel(f"{our_s} vs {en_s}  ({delta:+d})")
                    l2.setStyleSheet(f"color: {d_col}; font-size: 11.5px; font-weight: 800; border: none;")
                    dl.addWidget(l1)
                    dl.addWidget(l2)
                    sd_row.addWidget(d_box, 1)
                vl.addLayout(sd_row)

            if ec.best_matchups or ec.worst_matchups:
                mu_row = QHBoxLayout()
                mu_row.setSpacing(14)
                if ec.best_matchups:
                    bm = QLabel("Наши лучшие контрпики: " + " · ".join(ec.best_matchups))
                    bm.setWordWrap(True)
                    bm.setStyleSheet("color: #56e37a; font-size: 11.5px; font-weight: 600;")
                    mu_row.addWidget(bm, 1)
                if ec.worst_matchups:
                    wm = QLabel("Опасные враги против нас: " + " · ".join(ec.worst_matchups))
                    wm.setWordWrap(True)
                    wm.setStyleSheet("color: #ff7b7b; font-size: 11.5px; font-weight: 600;")
                    mu_row.addWidget(wm, 1)
                vl.addLayout(mu_row)

            self.result_layout.addWidget(vs_card)

        self.result_layout.addWidget(verdict_card)

        # ==================================================================
        # Карточка 1.8: ML Прогноз вероятности победы P(Win) + SHAP Waterfall
        # ==================================================================
        ml_pred: DraftMLPrediction | None = None
        try:
            ml_pred = predict_draft_win_probability(
                db=self.db,
                slots=slot_inputs,
                evaluation=ev,
                enemy_hero_ids=self.enemy_hero_ids(),
                game_mode=self._current_game_mode,
            )
        except Exception:
            ml_pred = None

        if ml_pred is not None:
            ml_card = QFrame()
            ml_card.setObjectName("Card")
            ml_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            m_lay = QVBoxLayout(ml_card)
            m_lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
            m_lay.setContentsMargins(16, 12, 16, 14)
            m_lay.setSpacing(8)

            if ml_pred.verdict_level == "good":
                mfg, mbg, mbd = "#56e37a", "#133624", "#256d46"
            elif ml_pred.verdict_level == "normal":
                mfg, mbg, mbd = "#f0b429", "#332810", "#7c5e17"
            else:
                mfg, mbg, mbd = "#ff6b6b", "#3b171b", "#7d2c35"

            mh = QHBoxLayout()
            mh.setSpacing(10)
            mt = QLabel("ML Прогноз победы P(Win) + SHAP-объяснение")
            mt.setObjectName("SectionTitle")

            prob_pill = QLabel(f"P(Win): {ml_pred.win_prob_pct:.1f}%  ·  {ml_pred.verdict_label}")
            prob_pill.setStyleSheet(
                f"background-color: {mbg}; color: {mfg}; border: 1px solid {mbd}; "
                "border-radius: 6px; padding: 3px 10px; font-family: 'Exo 2', sans-serif; "
                "font-size: 12.5px; font-weight: 800;"
            )
            m_meta = QLabel(
                f"LogisticRegression (5-fold CV) · ROC-AUC {ml_pred.cv_roc_auc:.2f} · "
                f"Brier {ml_pred.cv_brier:.2f} · {ml_pred.real_matches_used} матчей команды + "
                f"{ml_pred.total_train_rows - ml_pred.real_matches_used} Immortal"
            )
            m_meta.setObjectName("MutedLabel")
            mh.addWidget(mt)
            mh.addWidget(prob_pill)
            mh.addStretch(1)
            mh.addWidget(m_meta)
            m_lay.addLayout(mh)

            top_contribs = ml_pred.contributions[:7]
            max_abs = max((abs(c.shap_pct) for c in top_contribs), default=8.0)
            max_abs = max(6.0, max_abs * 1.15)

            for c in top_contribs:
                crow = QHBoxLayout()
                crow.setSpacing(8)
                crow.setContentsMargins(0, 1, 0, 1)

                lbl_f = QLabel(c.feature_label)
                lbl_f.setFixedWidth(168)
                lbl_f.setStyleSheet("color: #e2e8f0; font-size: 11.5px; font-weight: 600;")

                lbl_v = QLabel(c.raw_value_str)
                lbl_v.setFixedWidth(84)
                lbl_v.setStyleSheet("color: #7c8da5; font-size: 10.5px; font-weight: 600;")

                bar = ShapDivergingBar(c.shap_pct, max_abs=max_abs)
                bar.setToolTip(
                    f"{c.feature_label} ({c.raw_value_str})\n"
                    f"Вклад в вероятность победы: {c.shap_pct:+.1f}% (log-odds SHAP: {c.shap_logit:+.3f})"
                )

                val_col = "#56e37a" if c.shap_pct > 0.05 else ("#ff6b6b" if c.shap_pct < -0.05 else "#94a3b8")
                lbl_s = QLabel(f"{c.shap_pct:+.1f}%")
                lbl_s.setFixedWidth(56)
                lbl_s.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                lbl_s.setStyleSheet(
                    f"font-family: 'Exo 2', sans-serif; color: {val_col}; font-size: 11.5px; font-weight: 800;"
                )

                crow.addWidget(lbl_f)
                crow.addWidget(lbl_v)
                crow.addWidget(bar, 1)
                crow.addWidget(lbl_s)
                m_lay.addLayout(crow)

            shap_sum = ml_pred.win_prob_pct - ml_pred.base_prob_pct
            eq_lbl = QLabel(
                f"База модели {ml_pred.base_prob_pct:.1f}%  +  Σ SHAP ({shap_sum:+.1f}%)  =  "
                f"Итог P(Win) {ml_pred.win_prob_pct:.1f}%"
            )
            eq_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
            eq_lbl.setStyleSheet("color: #8798b0; font-size: 10.5px; font-weight: 600; margin-top: 2px;")
            m_lay.addWidget(eq_lbl)

            self.result_layout.addWidget(ml_card)

        # ==================================================================
        # Карточка 2: Против каких 3–5 героев хорош КАЖДЫЙ наш герой (без объяснений)
        # ==================================================================
        counters_card = QFrame()
        counters_card.setObjectName("Card")
        counters_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        c_lay = QVBoxLayout(counters_card)
        c_lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        c_lay.setContentsMargins(16, 12, 16, 14)
        c_lay.setSpacing(8)

        c_hdr_row = QHBoxLayout()
        c_title = QLabel("Против кого хорош каждый наш герой (Топ-5)")
        c_title.setObjectName("SectionTitle")
        c_sub = QLabel("Данные STRATZ 7k+ / Divine–Immortal")
        c_sub.setObjectName("MutedLabel")
        c_hdr_row.addWidget(c_title)
        c_hdr_row.addStretch(1)
        c_hdr_row.addWidget(c_sub)
        c_lay.addLayout(c_hdr_row)

        for rep in ev.pick_reports:
            row_box = QFrame()
            row_box.setObjectName("ItemChip")
            row_box.setMinimumHeight(44)
            rl = QHBoxLayout(row_box)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(10)

            # Слева — наш игрок и его герой
            hpath = self.icons.assets.get_hero_icon_path(rep.hero_internal_name)
            hpm = QPixmap(str(hpath)) if hpath else QPixmap()
            our_img = QLabel()
            our_img.setFixedSize(46, 26)
            our_img.setPixmap(_rounded_pixmap(hpm, 46, 26, radius=4))
            rl.addWidget(our_img)

            our_col = QVBoxLayout()
            our_col.setSpacing(0)
            our_hero_lbl = QLabel(rep.hero_name)
            our_hero_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #f0f4f8;")
            our_pl_lbl = QLabel(f"{rep.role_name} · {rep.player_name}")
            our_pl_lbl.setStyleSheet("font-size: 10.5px; color: #8798b0;")
            our_col.addWidget(our_hero_lbl)
            our_col.addWidget(our_pl_lbl)
            our_wrap = QWidget()
            our_wrap.setStyleSheet("background: transparent;")
            our_wrap.setFixedWidth(155)
            our_wrap.setLayout(our_col)
            rl.addWidget(our_wrap)

            arrow = QLabel("хорош против →")
            arrow.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 600;")
            arrow.setFixedWidth(96)
            rl.addWidget(arrow)

            # Справа — 5 чипов вражеских героев (только иконка + имя + +%)
            if rep.good_against:
                for target in rep.good_against[:5]:
                    chip = QFrame()
                    chip.setStyleSheet(
                        "background-color: #161f2c; border: 1px solid #263549; border-radius: 6px;"
                    )
                    cl = QHBoxLayout(chip)
                    cl.setContentsMargins(6, 4, 7, 4)
                    cl.setSpacing(6)

                    epath = self.icons.assets.get_hero_icon_path(target.hero_internal_name)
                    epm = QPixmap(str(epath)) if epath else QPixmap()
                    eimg = QLabel()
                    eimg.setFixedSize(36, 21)
                    eimg.setPixmap(_rounded_pixmap(epm, 36, 21, radius=3))
                    eimg.setStyleSheet("border: none;")
                    cl.addWidget(eimg)

                    ename = target.hero_name if len(target.hero_name) <= 14 else target.hero_name[:13] + "…"
                    elbl = QLabel(ename)
                    elbl.setStyleSheet("border: none; color: #e2e8f0; font-size: 11.5px; font-weight: 600;")
                    elbl.setToolTip(f"{target.hero_name} (перевес {target.synergy:+.1f}%)")
                    cl.addWidget(elbl, 1)

                    syn_lbl = QLabel(f"{target.synergy:+.1f}%")
                    syn_lbl.setStyleSheet("border: none; color: #56e37a; font-size: 10.5px; font-weight: 700;")
                    cl.addWidget(syn_lbl)
                    rl.addWidget(chip, 1)
            else:
                no_lbl = QLabel("Нажмите «Загрузить синергии (1 запрос)», чтобы получить список из 5 героев")
                no_lbl.setObjectName("MutedLabel")
                rl.addWidget(no_lbl, 1)

            c_lay.addWidget(row_box)

        self.result_layout.addWidget(counters_card)
        self.result_host.adjustSize()
        if self.scroll.widget() is not None:
            self.scroll.widget().adjustSize()
