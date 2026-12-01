from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.config import (
    BRACKET_OPTIONS,
    GAME_MODES_BY_CODE,
    compute_position_meta_tier,
    format_relative_time,
    get_stratz_token,
)
from src.database.db import DatabaseManager
from src.models.domain import HeroItemBuildRow, MetaHeroRow
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache
from src.ui.widgets import NumericTableItem, TierBadgeDelegate, WinRateBarDelegate

ROLE_PILLS: tuple[tuple[str, str], ...] = (
    ("ALL", "Все роли"),
    ("POSITION_1", "Pos 1 · Керри"),
    ("POSITION_2", "Pos 2 · Мид"),
    ("POSITION_3", "Pos 3 · Оффлейн"),
    ("POSITION_4", "Pos 4 · Саппорт"),
    ("POSITION_5", "Pos 5 · Хард-сап"),
)

TIER_RANK: dict[str, int] = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1, "": 0}

POS_RU_SHORT: dict[str, str] = {
    "POSITION_1": "Керри (Pos 1)",
    "POSITION_2": "Мид (Pos 2)",
    "POSITION_3": "Оффлейн (Pos 3)",
    "POSITION_4": "Саппорт (Pos 4)",
    "POSITION_5": "Хард-сап (Pos 5)",
}


class MetaPage(QWidget):
    """Вкладка 2 (Вариант A): Роли-пилюли, тиры S/A/B/C, полоски WR% и билды Early/Core/Late."""

    request_sync_meta = Signal(str, str)  # bracket_id, position_id
    request_sync_hero_items = Signal(int, str, str)  # hero_id, bracket_id, position_id

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._current_game_mode = "ALL_PICK_RANKED"
        self._current_position = "ALL"
        self._selected_hero_id: int | None = None
        self._selected_hero_row: MetaHeroRow | None = None
        self._meta_rows_by_id: dict[int, MetaHeroRow] = {}
        self._tier_info_by_id: dict[int, tuple[str, bool, str]] = {}  # hero_id -> (tier, is_off_role, main_role)
        self._auto_requested_builds: set[tuple[int, str, str]] = set()
        self._auto_requested_slices: set[tuple[str, str, str]] = set()
        self.rendered_items_count = 0
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)

        # Верхний заголовок
        hdr_row = QHBoxLayout()
        self.title_lbl = QLabel("Мета и билды")
        self.title_lbl.setObjectName("SectionTitle")
        self.meta_info_lbl = QLabel("")
        self.meta_info_lbl.setObjectName("MutedLabel")
        hdr_row.addWidget(self.title_lbl)
        hdr_row.addStretch(1)
        hdr_row.addWidget(self.meta_info_lbl)
        root.addLayout(hdr_row)

        # Строка 1 фильтров: быстрые кнопки-пилюли позиций
        pills_row = QHBoxLayout()
        pills_row.setSpacing(6)
        self.role_buttons: dict[str, QPushButton] = {}
        for pos_code, pos_label in ROLE_PILLS:
            btn = QPushButton(pos_label)
            btn.setObjectName("RolePill")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _chk=False, code=pos_code: self._select_position(code))
            pills_row.addWidget(btn)
            self.role_buttons[pos_code] = btn
        pills_row.addStretch(1)
        root.addLayout(pills_row)
        self._update_role_pills_style()

        # Строка 2 фильтров: Поиск + Ранг + кнопка принудительного обновления среза
        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Поиск героя по имени...")
        self.search_input.textChanged.connect(self._on_search_changed)

        self.bracket_combo = QComboBox()
        for code, label in BRACKET_OPTIONS:
            self.bracket_combo.addItem(label, code)
        self.bracket_combo.currentIndexChanged.connect(self._on_filter_changed)

        self.sync_slice_btn = QPushButton("Обновить срез")
        self.sync_slice_btn.clicked.connect(self._emit_sync_slice)

        self.hide_offrole_chk = QCheckBox("Скрыть непрофильных")
        self.hide_offrole_chk.setToolTip("Скрывать героев без тира (непрофильных для выбранной позиции)")
        self.hide_offrole_chk.toggled.connect(lambda _c: self.refresh_from_db(self._current_game_mode, auto_fetch=False))

        filter_row.addWidget(self.search_input, 2)
        filter_row.addWidget(QLabel("Ранг:"))
        filter_row.addWidget(self.bracket_combo, 1)
        filter_row.addWidget(self.hide_offrole_chk)
        filter_row.addWidget(self.sync_slice_btn)
        root.addLayout(filter_row)

        # Сплиттер: слева таблица меты, справа сборка Early / Core / Late
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- Таблица меты (6 чистых колонок, без горизонтального скролла) ---
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Тир", "Герой", "Матчи", "WR %", "PR %", "Тренд 3д"])
        self.table.setIconSize(HERO_ICON_SIZE)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)

        self.table.setItemDelegateForColumn(0, TierBadgeDelegate(self.table))
        self.table.setItemDelegateForColumn(3, WinRateBarDelegate(self.table))

        th = self.table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 48)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(3, 108)
        th.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

        self.table.itemSelectionChanged.connect(self._on_hero_selected)

        # --- Правая панель: Карточка героя и сборка Early / Core / Late ---
        build_panel = QFrame()
        build_panel.setObjectName("Card")
        build_panel.setMinimumWidth(360)
        b_lay = QVBoxLayout(build_panel)
        b_lay.setContentsMargins(14, 12, 14, 12)
        b_lay.setSpacing(10)

        # Шапка выбранного героя
        hero_hdr = QHBoxLayout()
        hero_hdr.setSpacing(10)
        self.hero_portrait_lbl = QLabel()
        self.hero_portrait_lbl.setFixedSize(64, 36)
        self.hero_portrait_lbl.setScaledContents(True)

        hero_txt = QVBoxLayout()
        hero_txt.setSpacing(2)
        self.hero_title_lbl = QLabel("Выберите героя")
        self.hero_title_lbl.setObjectName("SectionTitle")
        self.hero_sub_lbl = QLabel("Кликните по строке слева для просмотра сборки")
        self.hero_sub_lbl.setObjectName("MutedLabel")
        hero_txt.addWidget(self.hero_title_lbl)
        hero_txt.addWidget(self.hero_sub_lbl)

        self.sync_items_btn = QPushButton("Обновить")
        self.sync_items_btn.setObjectName("GhostButton")
        self.sync_items_btn.setEnabled(False)
        self.sync_items_btn.clicked.connect(self._emit_sync_hero_items)

        hero_hdr.addWidget(self.hero_portrait_lbl)
        hero_hdr.addLayout(hero_txt, 1)
        hero_hdr.addWidget(self.sync_items_btn)
        b_lay.addLayout(hero_hdr)

        # Скролл-контейнер для стадий Early / Core / Late
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.stages_container = QWidget()
        self.stages_container.setStyleSheet("background-color: transparent;")
        self.stages_layout = QVBoxLayout(self.stages_container)
        self.stages_layout.setContentsMargins(0, 0, 4, 0)
        self.stages_layout.setSpacing(6)
        scroll.setWidget(self.stages_container)
        b_lay.addWidget(scroll, 1)

        splitter.addWidget(self.table)
        splitter.addWidget(build_panel)
        splitter.setSizes([740, 390])
        root.addWidget(splitter, 1)

    def current_bracket(self) -> str:
        return str(self.bracket_combo.currentData() or "ALL")

    def current_position(self) -> str:
        return self._current_position

    def has_selected_hero(self) -> bool:
        return self._selected_hero_id is not None

    def _update_role_pills_style(self) -> None:
        for code, btn in self.role_buttons.items():
            btn.setProperty("active", code == self._current_position)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _select_position(self, pos_code: str) -> None:
        if pos_code == self._current_position:
            return
        self._current_position = pos_code
        self._update_role_pills_style()
        self._on_filter_changed()

    def _on_search_changed(self) -> None:
        self.refresh_from_db(self._current_game_mode, auto_fetch=False)

    def _on_filter_changed(self) -> None:
        self.refresh_from_db(self._current_game_mode, auto_fetch=True)

    def _emit_sync_slice(self) -> None:
        self.request_sync_meta.emit(self.current_bracket(), self.current_position())

    def _emit_sync_hero_items(self) -> None:
        if self._selected_hero_id:
            self.request_sync_hero_items.emit(
                self._selected_hero_id, self.current_bracket(), self.current_position()
            )

    def select_position(self, pos_code: str) -> None:
        if pos_code in self.role_buttons:
            self._select_position(pos_code)

    def _on_hero_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        name_item = self.table.item(row, 1)
        if not name_item:
            return
        hid = name_item.data(Qt.ItemDataRole.UserRole)
        if hid is None:
            return
        self._selected_hero_id = int(hid)
        self._selected_hero_row = self._meta_rows_by_id.get(self._selected_hero_id)
        self.sync_items_btn.setEnabled(True)
        self._refresh_items_panel(auto_fetch=True)

    def _clear_stages(self) -> None:
        while self.stages_layout.count():
            item = self.stages_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _add_item_chip(self, b: HeroItemBuildRow) -> None:
        chip = QFrame()
        chip.setObjectName("ItemChip")
        lay = QHBoxLayout(chip)
        lay.setContentsMargins(8, 5, 10, 5)
        lay.setSpacing(8)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(36, 26)
        icon_lbl.setScaledContents(True)
        path = self.icons.assets.get_item_icon_path(b.item_internal_name)
        if path:
            icon_lbl.setPixmap(QPixmap(str(path)))
        lay.addWidget(icon_lbl)

        name_lbl = QLabel(b.item_name)
        name_lbl.setStyleSheet("font-weight: 600; color: #e6edf3;")
        lay.addWidget(name_lbl, 1)

        min_lbl = QLabel(f"{b.avg_minute:.0f}м")
        min_lbl.setStyleSheet("color: #8798b0; font-size: 12px;")
        min_lbl.setFixedWidth(34)
        min_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(min_lbl)

        cnt_lbl = QLabel(f"{b.match_count:,}".replace(",", " "))
        cnt_lbl.setStyleSheet("color: #9fb0c7; font-size: 12px;")
        cnt_lbl.setFixedWidth(54)
        cnt_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(cnt_lbl)

        wr_color = "#56e37a" if b.win_rate >= 54.0 else ("#ff7b7b" if b.win_rate <= 46.0 else "#e6edf3")
        wr_lbl = QLabel(f"{b.win_rate:.1f}%")
        wr_lbl.setStyleSheet(f"color: {wr_color}; font-weight: 700; font-size: 12px;")
        wr_lbl.setFixedWidth(44)
        wr_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(wr_lbl)

        self.stages_layout.addWidget(chip)

    def _refresh_items_panel(self, auto_fetch: bool = False) -> None:
        self._clear_stages()
        self.rendered_items_count = 0

        if not self._selected_hero_id or not self._selected_hero_row:
            self.hero_portrait_lbl.clear()
            self.hero_title_lbl.setText("Выберите героя")
            self.hero_sub_lbl.setText("Нет данных для выбранного фильтра")
            self.stages_layout.addStretch(1)
            return

        hr = self._selected_hero_row
        p = self.icons.assets.get_hero_icon_path(hr.hero_internal_name)
        if p:
            self.hero_portrait_lbl.setPixmap(QPixmap(str(p)))
        else:
            self.hero_portrait_lbl.clear()

        tier, is_off_role, main_role = self._tier_info_by_id.get(hr.hero_id, ("", False, ""))
        self.hero_title_lbl.setText(hr.hero_name)
        if is_off_role:
            role_note = f"основная роль: {main_role}" if main_role else "вне профильной позиции"
            self.hero_sub_lbl.setText(f"Без тира ({role_note}) · WR {hr.win_rate:.1f}%")
        else:
            t_lbl = f"Тир {tier}" if tier else "Без тира"
            self.hero_sub_lbl.setText(
                f"{t_lbl} · {hr.primary_attr or '—'} · WR {hr.win_rate:.1f}%"
            )

        bracket = self.current_bracket()
        position = self.current_position()
        builds = self.db.get_hero_item_builds(hr.hero_id, bracket, position, limit=24)
        if not builds and (bracket != "ALL" or position != "ALL"):
            builds = self.db.get_hero_item_builds(hr.hero_id, "ALL", "ALL", limit=24)

        if not builds:
            key = (hr.hero_id, bracket, position)
            if auto_fetch and get_stratz_token() and key not in self._auto_requested_builds:
                self._auto_requested_builds.add(key)
                lbl = QLabel("Автоматическая загрузка популярной сборки из STRATZ...")
                lbl.setObjectName("MutedLabel")
                lbl.setWordWrap(True)
                self.stages_layout.addWidget(lbl)
                self.stages_layout.addStretch(1)
                self.request_sync_hero_items.emit(hr.hero_id, bracket, position)
                return

            lbl = QLabel("Сборка еще не загружена. Нажмите «Обновить» выше, чтобы загрузить предметы из STRATZ.")
            lbl.setObjectName("MutedLabel")
            lbl.setWordWrap(True)
            self.stages_layout.addWidget(lbl)
            self.stages_layout.addStretch(1)
            return

        # Разбиваем предметы на 3 понятные игровые стадии
        early = [b for b in builds if b.avg_minute < 15.0][:5]
        core = [b for b in builds if 15.0 <= b.avg_minute < 30.0][:6]
        late = [b for b in builds if b.avg_minute >= 30.0][:5]

        stages = [
            ("Ранняя игра  (< 15 мин)", early),
            ("Основные предметы  (15–30 мин)", core),
            ("Поздняя игра  (30+ мин)", late),
        ]
        for stage_title, items in stages:
            if not items:
                continue
            st_lbl = QLabel(stage_title)
            st_lbl.setObjectName("StageTitle")
            self.stages_layout.addWidget(st_lbl)
            for b in items:
                self._add_item_chip(b)
                self.rendered_items_count += 1

        self.stages_layout.addStretch(1)

    def refresh_from_db(self, game_mode: str, auto_fetch: bool = False) -> None:
        self._current_game_mode = game_mode
        bracket = self.current_bracket()
        position = self.current_position()
        search = self.search_input.text()

        mode_label = GAME_MODES_BY_CODE[game_mode].label if game_mode in GAME_MODES_BY_CODE else game_mode
        self.title_lbl.setText(f"Мета и билды — {mode_label}")

        rows = self.db.get_meta_stats(
            game_mode=game_mode,
            bracket_id=bracket,
            position_id=position,
            search_text=search,
        )
        self._meta_rows_by_id = {r.hero_id: r for r in rows}
        last_ts = self.db.get_meta_last_updated(game_mode, bracket, position)

        if rows:
            self.meta_info_lbl.setText(f"Героев: {len(rows)} · Обновлено {format_relative_time(last_ts)}")
        else:
            slice_key = (game_mode, bracket, position)
            if (
                auto_fetch
                and not search.strip()
                and get_stratz_token()
                and game_mode in ("ALL_PICK_RANKED", "ALL_PICK", "TURBO")
                and slice_key not in self._auto_requested_slices
            ):
                self._auto_requested_slices.add(slice_key)
                self.meta_info_lbl.setText("Загрузка среза из STRATZ...")
                self.request_sync_meta.emit(bracket, position)
            else:
                self.meta_info_lbl.setText("Нет данных для этого фильтра — нажмите «Обновить срез».")

        # Подгружаем распределение всех 127 героев по 5 позициям (из кэша overview_role_meta, 0 запросов API)
        role_meta = self.db.get_overview_role_meta(game_mode=game_mode, limit_per_role=140)
        if not any(role_meta.values()) and game_mode != "ALL_PICK_RANKED":
            role_meta = self.db.get_overview_role_meta(game_mode="ALL_PICK_RANKED", limit_per_role=140)
        hero_pos_counts: dict[int, dict[str, int]] = {}
        for pos_k, entries in role_meta.items():
            for e in entries:
                hero_pos_counts.setdefault(e.hero_id, {})[pos_k] = int(e.match_count)

        # Общее число пиков в срезе (считаем по полному срезу без текстового поиска, чтобы фильтр поиска не ломал тиры)
        full_slice_rows = (
            self.db.get_meta_stats(game_mode=game_mode, bracket_id=bracket, position_id=position, search_text="")
            if search.strip()
            else rows
        )
        total_slice_picks = sum(r.match_count for r in full_slice_rows)

        self._tier_info_by_id.clear()
        hide_offrole = self.hide_offrole_chk.isChecked() and position != "ALL"

        prepared: list[tuple[MetaHeroRow, str, float, bool, str, float | None]] = []
        for r in rows:
            pos_dist = hero_pos_counts.get(r.hero_id) or {}
            tot_h = sum(pos_dist.values())
            hero_role_share: float | None = None
            main_role = ""
            if tot_h >= 100 and position != "ALL":
                hero_role_share = round((pos_dist.get(position, 0) / tot_h) * 100.0, 1)
                best_pos = max(pos_dist.items(), key=lambda kv: kv[1])[0]
                main_role = POS_RU_SHORT.get(best_pos, best_pos)

            tier, sort_score, is_off_role = compute_position_meta_tier(
                win_rate=r.win_rate,
                match_count=r.match_count,
                total_slice_picks=total_slice_picks,
                win_rate_delta=r.win_rate_delta,
                position_id=position,
                hero_role_share_pct=hero_role_share,
            )
            self._tier_info_by_id[r.hero_id] = (tier, is_off_role, main_role)
            if hide_offrole and is_off_role:
                continue
            prepared.append((r, tier, sort_score, is_off_role, main_role, hero_role_share))

        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(prepared))

        for idx, (r, tier, sort_score, is_off_role, main_role, hero_role_share) in enumerate(prepared):
            # Пустой текст '' -> TierBadgeDelegate НЕ рисует иконку тира; отрицательный sort_score -> в самом низу списка
            tier_item = NumericTableItem(tier, sort_score)
            if is_off_role:
                tip_role = f"Основная роль: {main_role}" if main_role else "Мало матчей на этой роли"
                sh_s = f" ({hero_role_share:.1f}% игр героя)" if hero_role_share is not None else ""
                tier_item.setToolTip(f"Непрофильная позиция{sh_s}. {tip_role}.")

            display = f"{r.hero_name}  [NEW]" if r.is_new else r.hero_name
            name_item = QTableWidgetItem(self.icons.hero_icon(r.hero_internal_name), display)
            name_item.setData(Qt.ItemDataRole.UserRole, r.hero_id)
            if is_off_role:
                name_item.setForeground(QColor("#64748b"))
                if main_role:
                    name_item.setToolTip(f"{r.hero_name} — непрофильная роль (основная: {main_role})")
            elif r.is_new:
                name_item.setForeground(QColor("#f0b429"))

            matches_item = NumericTableItem(f"{r.match_count:,}".replace(",", " "), r.match_count)
            matches_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if is_off_role:
                matches_item.setForeground(QColor("#64748b"))

            wr_item = NumericTableItem(f"{r.win_rate:.2f}%", r.win_rate)
            wr_item.setData(Qt.ItemDataRole.UserRole, r.win_rate)

            pr_item = NumericTableItem(f"{r.pick_rate:.2f}%", r.pick_rate)
            pr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            sign = "+" if r.win_rate_delta > 0 else ""
            delta_item = NumericTableItem(f"{sign}{r.win_rate_delta:.2f}%", r.win_rate_delta)
            delta_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if r.win_rate_delta >= 0.4:
                delta_item.setForeground(QColor("#56e37a"))
            elif r.win_rate_delta <= -0.4:
                delta_item.setForeground(QColor("#ff7b7b"))

            self.table.setItem(idx, 0, tier_item)
            self.table.setItem(idx, 1, name_item)
            self.table.setItem(idx, 2, matches_item)
            self.table.setItem(idx, 3, wr_item)
            self.table.setItem(idx, 4, pr_item)
            self.table.setItem(idx, 5, delta_item)

        self.table.setSortingEnabled(True)
        # По умолчанию сортируем по умному Тиру + Рейтингу на позиции (S -> A -> B -> C -> D -> непрофильные без тира внизу)
        self.table.sortItems(0, Qt.SortOrder.DescendingOrder)

        if not rows:
            self._selected_hero_id = None
            self._selected_hero_row = None
            self.sync_items_btn.setEnabled(False)
            self._refresh_items_panel(auto_fetch=False)
            return

        if self._selected_hero_id not in self._meta_rows_by_id:
            first_item = self.table.item(0, 1)
            if first_item:
                self._selected_hero_id = int(first_item.data(Qt.ItemDataRole.UserRole))
                self._selected_hero_row = self._meta_rows_by_id.get(self._selected_hero_id)
                self.sync_items_btn.setEnabled(True)
        else:
            self._selected_hero_row = self._meta_rows_by_id.get(self._selected_hero_id)

        self._refresh_items_panel(auto_fetch=False)
