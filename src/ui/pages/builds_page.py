from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.config import format_relative_time
from src.database.db import DatabaseManager
from src.models.domain import HeroProBuild
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache

BUILD_ROLES: tuple[tuple[str, str], ...] = (
    ("POSITION_1", "Pos 1 · Carry"),
    ("POSITION_2", "Pos 2 · Mid"),
    ("POSITION_3", "Pos 3 · Offlane"),
    ("POSITION_4", "Pos 4 · Soft Support"),
    ("POSITION_5", "Pos 5 · Hard Support"),
)

BUILD_BRACKETS: tuple[tuple[str, str], ...] = (
    ("DIVINE_IMMORTAL", "7k+ / Divine–Immortal"),
    ("LEGEND_ANCIENT", "Legend–Ancient"),
    ("CRUSADER_ARCHON", "Crusader–Archon"),
    ("ALL", "Все ранги"),
)


def _rounded_pixmap(src: QPixmap, w: int, h: int, radius: int = 6) -> QPixmap:
    if src.isNull():
        return QPixmap()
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


def _make_divider() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet("background-color: #212c3b; border: none;")
    return line


class BuildsPage(QWidget):
    """Вкладка 5: Билды 7k+ / Pro — стартовые предметы, раскачка 1–10, тайминги предметов и таланты."""

    request_sync_pro_build = Signal(int, str, str)  # hero_id, bracket_basic, position_id

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._current_position = "POSITION_2"
        self._all_heroes_cache = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)

        # Заголовок + выбор героя + брекет + кнопка загрузки
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        self.search_hero_input = QLineEdit()
        self.search_hero_input.setPlaceholderText("Быстрый поиск героя...")
        self.search_hero_input.setFixedWidth(190)
        self.search_hero_input.textChanged.connect(self._filter_hero_combo)

        self.hero_combo = QComboBox()
        self.hero_combo.setMinimumWidth(230)
        self.hero_combo.setIconSize(HERO_ICON_SIZE)
        self.hero_combo.currentIndexChanged.connect(self._on_selection_changed)

        self.bracket_combo = QComboBox()
        for code, label in BUILD_BRACKETS:
            self.bracket_combo.addItem(label, code)
        self.bracket_combo.currentIndexChanged.connect(self._on_selection_changed)

        self.load_btn = QPushButton("Загрузить билд (1 запрос)")
        self.load_btn.setObjectName("PrimaryButton")
        self.load_btn.clicked.connect(self._emit_sync)

        top_row.addWidget(QLabel("Герой:"))
        top_row.addWidget(self.search_hero_input)
        top_row.addWidget(self.hero_combo)
        top_row.addWidget(QLabel("Уровень:"))
        top_row.addWidget(self.bracket_combo)
        top_row.addStretch(1)
        top_row.addWidget(self.load_btn)
        root.addLayout(top_row)

        # Пилюли ролей (Pos 1 — Pos 5)
        pills_row = QHBoxLayout()
        pills_row.setSpacing(6)
        self.role_buttons: dict[str, QPushButton] = {}
        for pos_code, pos_label in BUILD_ROLES:
            btn = QPushButton(pos_label)
            btn.setObjectName("RolePill")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _chk=False, code=pos_code: self._select_position(code))
            pills_row.addWidget(btn)
            self.role_buttons[pos_code] = btn
        pills_row.addStretch(1)

        self.cache_status_lbl = QLabel("")
        self.cache_status_lbl.setObjectName("MutedLabel")
        pills_row.addWidget(self.cache_status_lbl)
        root.addLayout(pills_row)
        self._update_role_pills_style()

        # Основной скролл-контейнер карточки билда (референс STRATZ)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)

    def current_hero_id(self) -> int:
        return int(self.hero_combo.currentData() or 0)

    def current_bracket_basic(self) -> str:
        return str(self.bracket_combo.currentData() or "DIVINE_IMMORTAL")

    def current_position(self) -> str:
        return self._current_position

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
        self._render_from_db()

    def _emit_sync(self) -> None:
        hid = self.current_hero_id()
        if hid > 0:
            self.request_sync_pro_build.emit(hid, self.current_bracket_basic(), self._current_position)

    def _on_selection_changed(self) -> None:
        self._render_from_db()

    def _populate_hero_combo(self, filter_text: str = "") -> None:
        if not self._all_heroes_cache:
            self._all_heroes_cache = sorted(self.db.get_heroes(), key=lambda h: h.label.lower())

        prev_id = self.current_hero_id()
        q = filter_text.strip().lower()
        filtered = [h for h in self._all_heroes_cache if not q or q in h.label.lower() or q in h.name.lower()]

        self.hero_combo.blockSignals(True)
        self.hero_combo.clear()
        for h in filtered:
            self.hero_combo.addItem(self.icons.hero_icon(h.name), h.label, h.hero_id)

        # Выбираем предыдущего героя, либо Earthshaker (7) по умолчанию, либо первого
        target_id = prev_id if prev_id > 0 else 7
        idx = self.hero_combo.findData(target_id)
        if idx >= 0:
            self.hero_combo.setCurrentIndex(idx)
        elif self.hero_combo.count() > 0:
            self.hero_combo.setCurrentIndex(0)
        self.hero_combo.blockSignals(False)

    def _filter_hero_combo(self, text: str) -> None:
        self._populate_hero_combo(text)
        self._render_from_db()

    def set_busy(self, busy: bool) -> None:
        self.load_btn.setEnabled(not busy and self.current_hero_id() > 0)

    def select_hero_and_position(self, hero_id: int, position_id: str) -> None:
        if self.search_hero_input.text():
            self.search_hero_input.blockSignals(True)
            self.search_hero_input.clear()
            self.search_hero_input.blockSignals(False)
            self._populate_hero_combo("")
        elif self.hero_combo.count() == 0:
            self._populate_hero_combo("")

        if position_id in self.role_buttons:
            self._current_position = position_id
            self._update_role_pills_style()

        idx = self.hero_combo.findData(hero_id)
        if idx >= 0:
            self.hero_combo.blockSignals(True)
            self.hero_combo.setCurrentIndex(idx)
            self.hero_combo.blockSignals(False)
        self._render_from_db()

    def refresh_from_db(self, _game_mode: str = "") -> None:
        if self.hero_combo.count() == 0:
            self._all_heroes_cache = []
            self._populate_hero_combo(self.search_hero_input.text())
        self._render_from_db()

    def _render_from_db(self) -> None:
        hid = self.current_hero_id()
        bracket = self.current_bracket_basic()
        pos = self._current_position
        build = self.db.get_hero_pro_build(hid, bracket, pos) if hid > 0 else None
        self._render_build_view(build)

    def _render_build_view(self, build: HeroProBuild | None) -> None:
        wrapper = QWidget()
        wrapper.setStyleSheet("background-color: transparent;")
        w_lay = QVBoxLayout(wrapper)
        w_lay.setContentsMargins(0, 0, 4, 0)
        w_lay.setSpacing(12)

        if build is None:
            self.cache_status_lbl.setText("Билд еще не загружен в БД")
            empty_card = QFrame()
            empty_card.setObjectName("Card")
            e_lay = QVBoxLayout(empty_card)
            e_lay.setContentsMargins(24, 36, 24, 36)
            e_lay.setSpacing(10)

            h_name = self.hero_combo.currentText() or "выбранного героя"
            role_txt = dict(BUILD_ROLES).get(self._current_position, self._current_position)
            br_txt = dict(BUILD_BRACKETS).get(self.current_bracket_basic(), self.current_bracket_basic())

            t_lbl = QLabel(f"Билд для {h_name} ({role_txt} · {br_txt}) еще не кэширован")
            t_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t_lbl.setObjectName("SectionTitle")

            s_lbl = QLabel(
                "Нажмите «Загрузить билд (1 запрос)» сверху — приложение за 1 запрос STRATZ "
                "загрузит стартовые предметы, порядок способностей (1–10), тайминги предметов и дерево талантов, "
                "и сохранит их локально в SQLite."
            )
            s_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            s_lbl.setObjectName("MutedLabel")
            s_lbl.setWordWrap(True)

            e_lay.addWidget(t_lbl)
            e_lay.addWidget(s_lbl)
            w_lay.addWidget(empty_card)
            w_lay.addStretch(1)
            self.scroll.setWidget(wrapper)
            return

        self.cache_status_lbl.setText(f"Кэш БД · обновлено {format_relative_time(build.updated_at)}")
        role_txt = dict(BUILD_ROLES).get(build.position_id, build.position_id)
        br_txt = dict(BUILD_BRACKETS).get(build.bracket_basic, build.bracket_basic)

        # =====================================================================
        # КАРТОЧКА 1: «Самый популярный билд» (в точности по референсу STRATZ)
        # =====================================================================
        main_card = QFrame()
        main_card.setObjectName("Card")
        m_lay = QVBoxLayout(main_card)
        m_lay.setContentsMargins(20, 16, 20, 18)
        m_lay.setSpacing(14)

        # 1. Заголовок карточки
        hdr = QHBoxLayout()
        hdr.setSpacing(12)

        hero_pic = QLabel()
        hero_pic.setFixedSize(68, 38)
        hp = self.icons.assets.get_hero_icon_path(build.hero_internal_name)
        if hp:
            hero_pic.setPixmap(_rounded_pixmap(QPixmap(str(hp)), 68, 38, radius=6))
        hdr.addWidget(hero_pic)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        t_main = QLabel(f"Самый популярный билд  ·  {build.hero_name}")
        t_main.setStyleSheet('font-family: "Exo 2", "Manrope", sans-serif; font-size: 17px; font-weight: 700; color: #f4f7fb;')
        t_sub = QLabel(f"Самый распространённый билд для роли «{role_txt}» ({br_txt}).")
        t_sub.setObjectName("MutedLabel")
        title_col.addWidget(t_main)
        title_col.addWidget(t_sub)
        hdr.addLayout(title_col, 1)

        tier_pill = QLabel(br_txt)
        tier_pill.setStyleSheet(
            "background-color: #1c2836; color: #58c4dc; border: 1px solid #2e4359; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 700;"
        )
        hdr.addWidget(tier_pill)
        m_lay.addLayout(hdr)
        m_lay.addWidget(_make_divider())

        # 2. Строка винрейта и матчей («52.9% ВИНРЕЙТ  Этот билд использовался в 9 846 матчах...»)
        wr_row = QHBoxLayout()
        wr_row.setSpacing(10)
        wr_col = "#56e37a" if build.win_rate >= 51.0 else ("#ff7b7b" if build.win_rate < 48.0 else "#f0b429")
        wr_val = QLabel(f"{build.win_rate:.1f}%")
        wr_val.setStyleSheet(f'font-family: "Exo 2", "Manrope", sans-serif; font-size: 24px; font-weight: 700; color: {wr_col};')
        wr_lbl = QLabel("ВИНРЕЙТ")
        wr_lbl.setStyleSheet("color: #7d8ea6; font-size: 11px; font-weight: 700; letter-spacing: 0.6px; padding-top: 6px;")
        mc_str = f"{build.match_count:,}".replace(",", " ")
        wr_desc = QLabel(f"Этот билд анализировался на основе {mc_str} матчей текущего патча.")
        wr_desc.setStyleSheet("color: #c5d2e2; font-size: 13px; padding-top: 4px;")
        wr_row.addWidget(wr_val)
        wr_row.addWidget(wr_lbl)
        wr_row.addSpacing(8)
        wr_row.addWidget(wr_desc, 1)
        m_lay.addLayout(wr_row)
        m_lay.addWidget(_make_divider())

        # 3. СТАРТОВЫЕ ПРЕДМЕТЫ
        st_title = QLabel("СТАРТОВЫЕ ПРЕДМЕТЫ")
        st_title.setStyleSheet("color: #8798b0; font-size: 11px; font-weight: 700; letter-spacing: 0.7px;")
        m_lay.addWidget(st_title)

        st_row = QHBoxLayout()
        st_row.setSpacing(8)
        if build.starting_items:
            for it in build.starting_items:
                lbl = QLabel()
                lbl.setFixedSize(48, 35)
                lbl.setStyleSheet("background-color: #10161f; border: 1px solid #263345; border-radius: 6px;")
                ip = self.icons.assets.get_item_icon_path(it.item_internal_name)
                if ip:
                    lbl.setPixmap(_rounded_pixmap(QPixmap(str(ip)), 46, 33, radius=5))
                lbl.setToolTip(f"{it.item_name}\nПокупок: {it.match_count:,} · WR: {it.win_rate:.1f}%".replace(",", " "))
                st_row.addWidget(lbl)
        else:
            st_row.addWidget(QLabel("Нет данных о стартовом закупе"))
        st_row.addStretch(1)
        m_lay.addLayout(st_row)
        m_lay.addWidget(_make_divider())

        # 4. ПОРЯДОК СПОСОБНОСТЕЙ (уровни 1 — 10)
        sk_title = QLabel("ПОРЯДОК СПОСОБНОСТЕЙ")
        sk_title.setStyleSheet("color: #8798b0; font-size: 11px; font-weight: 700; letter-spacing: 0.7px;")
        m_lay.addWidget(sk_title)

        sk_row = QHBoxLayout()
        sk_row.setSpacing(8)
        if build.skill_order:
            for step in build.skill_order:
                col = QVBoxLayout()
                col.setSpacing(4)
                col.setAlignment(Qt.AlignmentFlag.AlignCenter)

                ab_lbl = QLabel()
                ab_lbl.setFixedSize(46, 46)
                ab_lbl.setStyleSheet("background-color: #10161f; border: 1px solid #2b3a4f; border-radius: 7px;")
                ap = self.icons.assets.get_ability_icon_path(step.ability_slug)
                if ap:
                    ab_lbl.setPixmap(_rounded_pixmap(QPixmap(str(ap)), 44, 44, radius=6))
                else:
                    ab_lbl.setText(step.ability_name[:2].upper())
                    ab_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                ab_lbl.setToolTip(f"Уровень {step.level}: {step.ability_name}")

                lvl_lbl = QLabel(str(step.level))
                lvl_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lvl_lbl.setStyleSheet(
                    "color: #f0b429; font-size: 12px; font-weight: 700;"
                    if step.level == 6
                    else "color: #9fb0c7; font-size: 12px; font-weight: 600;"
                )

                col.addWidget(ab_lbl)
                col.addWidget(lvl_lbl)
                sk_row.addLayout(col)
        else:
            sk_row.addWidget(QLabel("Нет данных о прокачке способностей"))
        sk_row.addStretch(1)
        m_lay.addLayout(sk_row)
        m_lay.addWidget(_make_divider())

        # 5. БИЛД ПРЕДМЕТОВ (с минутами под каждой иконкой: 2m 6m 8m 10m 11m 20m 24m)
        it_title = QLabel("БИЛД ПРЕДМЕТОВ")
        it_title.setStyleSheet("color: #8798b0; font-size: 11px; font-weight: 700; letter-spacing: 0.7px;")
        m_lay.addWidget(it_title)

        it_row = QHBoxLayout()
        it_row.setSpacing(10)
        if build.core_items:
            for item in build.core_items:
                col = QVBoxLayout()
                col.setSpacing(4)
                col.setAlignment(Qt.AlignmentFlag.AlignCenter)

                pic_lbl = QLabel()
                pic_lbl.setFixedSize(50, 36)
                pic_lbl.setStyleSheet("background-color: #10161f; border: 1px solid #2b3a4f; border-radius: 6px;")
                ip = self.icons.assets.get_item_icon_path(item.item_internal_name)
                if ip:
                    pic_lbl.setPixmap(_rounded_pixmap(QPixmap(str(ip)), 48, 34, radius=5))
                pic_lbl.setToolTip(
                    f"{item.item_name}\nСредняя минута: {item.avg_minute}m\n"
                    f"Покупок: {item.match_count:,} · WR: {item.win_rate:.1f}%".replace(",", " ")
                )

                min_lbl = QLabel(f"{item.avg_minute}m")
                min_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                min_lbl.setStyleSheet("color: #b7c6d8; font-size: 12px; font-weight: 600;")

                col.addWidget(pic_lbl)
                col.addWidget(min_lbl)
                it_row.addLayout(col)
        else:
            it_row.addWidget(QLabel("Нет данных по предметам"))
        it_row.addStretch(1)
        m_lay.addLayout(it_row)

        w_lay.addWidget(main_card)

        # =====================================================================
        # НИЖНИЙ РЯД: Дерево талантов (10 / 15 / 20 / 25) + Ситуативные предметы
        # =====================================================================
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)

        # Левая карточка: Дерево талантов
        tal_card = QFrame()
        tal_card.setObjectName("Card")
        t_lay = QVBoxLayout(tal_card)
        t_lay.setContentsMargins(16, 14, 16, 14)
        t_lay.setSpacing(8)

        t_hdr = QLabel("ТАЛАНТЫ (ВЫБОР 7K+ ИГРОКОВ)")
        t_hdr.setStyleSheet("color: #8798b0; font-size: 11px; font-weight: 700; letter-spacing: 0.7px;")
        t_lay.addWidget(t_hdr)

        if build.talents:
            # Отображаем сверху вниз 25 -> 20 -> 15 -> 10 (как в Dota 2!)
            for tier in sorted(build.talents, key=lambda x: x.level, reverse=True):
                row = QHBoxLayout()
                row.setSpacing(8)

                for side_idx, choice in enumerate((tier.left, tier.right)):
                    box = QFrame()
                    if choice.is_recommended:
                        box.setStyleSheet(
                            "QFrame { background-color: #1c2836; border: 1px solid #f0b429; border-radius: 6px; }"
                        )
                        txt_col = "#f4f7fb"
                        stat_col = "#56e37a" if choice.win_rate >= 52.0 else "#f0b429"
                    else:
                        box.setStyleSheet(
                            "QFrame { background-color: #121821; border: 1px solid #222e3d; border-radius: 6px; }"
                        )
                        txt_col = "#7e90a8"
                        stat_col = "#6d7e94"

                    bl = QVBoxLayout(box)
                    bl.setContentsMargins(10, 6, 10, 6)
                    bl.setSpacing(2)

                    align = Qt.AlignmentFlag.AlignRight if side_idx == 0 else Qt.AlignmentFlag.AlignLeft
                    lbl_t = QLabel(choice.label)
                    lbl_t.setAlignment(align)
                    lbl_t.setWordWrap(True)
                    lbl_t.setStyleSheet(f"border: none; color: {txt_col}; font-size: 12px; font-weight: {'700' if choice.is_recommended else '500'};")

                    lbl_s = QLabel(f"Пик {choice.pick_pct:.0f}% · WR {choice.win_rate:.1f}%")
                    lbl_s.setAlignment(align)
                    lbl_s.setStyleSheet(f"border: none; color: {stat_col}; font-size: 11px; font-weight: 600;")

                    bl.addWidget(lbl_t)
                    bl.addWidget(lbl_s)
                    row.addWidget(box, 1)

                    if side_idx == 0:
                        lvl_badge = QLabel(str(tier.level))
                        lvl_badge.setFixedSize(30, 30)
                        lvl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        lvl_badge.setStyleSheet(
                            'font-family: "Exo 2", sans-serif; background-color: #1e2938; color: #f0b429; '
                            "border: 1px solid #3c4f69; border-radius: 15px; font-size: 12px; font-weight: 700;"
                        )
                        row.addWidget(lvl_badge)

                t_lay.addLayout(row)
        else:
            no_t = QLabel("Нет данных по талантам для этой роли.")
            no_t.setObjectName("MutedLabel")
            t_lay.addWidget(no_t)
        t_lay.addStretch(1)

        # Правая карточка: Ситуативные и поздние предметы
        sit_card = QFrame()
        sit_card.setObjectName("Card")
        s_lay = QVBoxLayout(sit_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_lay.setSpacing(8)

        s_hdr = QLabel("СИТУАТИВНЫЕ И ЛЕЙТ-ПРЕДМЕТЫ")
        s_hdr.setStyleSheet("color: #8798b0; font-size: 11px; font-weight: 700; letter-spacing: 0.7px;")
        s_lay.addWidget(s_hdr)

        if build.situational_items:
            for item in build.situational_items[:6]:
                chip = QFrame()
                chip.setObjectName("ItemChip")
                chip.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                cl = QHBoxLayout(chip)
                cl.setContentsMargins(8, 5, 10, 5)
                cl.setSpacing(8)

                ipic = QLabel()
                ipic.setFixedSize(36, 26)
                ip = self.icons.assets.get_item_icon_path(item.item_internal_name)
                if ip:
                    ipic.setPixmap(_rounded_pixmap(QPixmap(str(ip)), 36, 26, radius=4))
                cl.addWidget(ipic)

                nm = QLabel(item.item_name)
                nm.setStyleSheet("font-weight: 600; font-size: 12px; color: #e6edf3;")
                cl.addWidget(nm, 1)

                tm = QLabel(f"{item.avg_minute}m")
                tm.setStyleSheet("color: #8798b0; font-size: 11px;")
                cl.addWidget(tm)

                wrc = "#56e37a" if item.win_rate >= 54.0 else ("#ff7b7b" if item.win_rate < 47.0 else "#e6edf3")
                wrl = QLabel(f"{item.win_rate:.1f}%")
                wrl.setStyleSheet(f"color: {wrc}; font-weight: 700; font-size: 12px;")
                wrl.setFixedWidth(44)
                wrl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                cl.addWidget(wrl)

                s_lay.addWidget(chip)
        else:
            s_lay.addWidget(QLabel("Нет дополнительных предметов"))
        s_lay.addStretch(1)

        bottom_row.addWidget(tal_card, 13)
        bottom_row.addWidget(sit_card, 9)
        w_lay.addLayout(bottom_row)
        w_lay.addStretch(1)

        self.scroll.setWidget(wrapper)
