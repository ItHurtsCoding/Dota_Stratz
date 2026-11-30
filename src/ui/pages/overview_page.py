from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.config import GAME_MODES_BY_CODE, compute_meta_tier, format_season_rank
from src.database.db import DatabaseManager
from src.ui.icon_cache import HERO_ICON_SIZE, IconCache
from src.ui.widgets import StatCard, TierBadgeDelegate, WinRateBarDelegate


class OverviewPage(QWidget):
    """Вкладка 1 (Вариант A): Чистый дашборд — Патч, Главные имбы дня, Новые герои и Форма команды."""

    open_meta_requested = Signal()
    open_team_requested = Signal()

    def __init__(self, db: DatabaseManager, icons: IconCache) -> None:
        super().__init__()
        self.db = db
        self.icons = icons
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(14)

        # KPI карточки
        cards_row = QGridLayout()
        cards_row.setSpacing(12)

        self.patch_card = StatCard("Актуальный патч")
        self.leader_card = StatCard("Лидер меты (#1 WR)")
        self.mover_card = StatCard("Быстрее всех растет (3д)")
        self.team_card = StatCard("Форма команды")

        cards_row.addWidget(self.patch_card, 0, 0)
        cards_row.addWidget(self.leader_card, 0, 1)
        cards_row.addWidget(self.mover_card, 0, 2)
        cards_row.addWidget(self.team_card, 0, 3)
        root.addLayout(cards_row)

        # Средний ряд: Имбы дня (+WR%) и Новые герои патча
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        # Левый блок — Главные имбы дня (рост за 3 дня)
        movers_box = QFrame()
        movers_box.setObjectName("Card")
        movers_layout = QVBoxLayout(movers_box)
        movers_layout.setContentsMargins(14, 12, 14, 12)
        movers_layout.setSpacing(8)

        m_hdr = QHBoxLayout()
        self.movers_title = QLabel("Главные имбы дня (рост WR за 3д)")
        self.movers_title.setObjectName("SectionTitle")
        to_meta_btn = QPushButton("Вся мета →")
        to_meta_btn.setObjectName("GhostButton")
        to_meta_btn.clicked.connect(self.open_meta_requested.emit)
        m_hdr.addWidget(self.movers_title)
        m_hdr.addStretch(1)
        m_hdr.addWidget(to_meta_btn)
        movers_layout.addLayout(m_hdr)

        self.movers_table = QTableWidget(0, 5)
        self.movers_table.setHorizontalHeaderLabels(["Тир", "Герой", "Матчи", "WR %", "Рост 3д"])
        self.movers_table.setIconSize(HERO_ICON_SIZE)
        self.movers_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.movers_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.movers_table.setAlternatingRowColors(True)
        self.movers_table.setWordWrap(False)
        self.movers_table.verticalHeader().setVisible(False)
        self.movers_table.verticalHeader().setDefaultSectionSize(40)
        self.movers_table.setItemDelegateForColumn(0, TierBadgeDelegate(self.movers_table))
        self.movers_table.setItemDelegateForColumn(3, WinRateBarDelegate(self.movers_table))

        mh = self.movers_table.horizontalHeader()
        mh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.movers_table.setColumnWidth(0, 46)
        mh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        mh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        mh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.movers_table.setColumnWidth(3, 96)
        mh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        movers_layout.addWidget(self.movers_table)

        # Правый блок — Новые герои патча с их актуальным WR%
        new_box = QFrame()
        new_box.setObjectName("Card")
        new_layout = QVBoxLayout(new_box)
        new_layout.setContentsMargins(14, 12, 14, 12)
        new_layout.setSpacing(8)

        new_title = QLabel("Новые герои патча и их статистика")
        new_title.setObjectName("SectionTitle")
        new_layout.addWidget(new_title)

        self.new_heroes_table = QTableWidget(0, 4)
        self.new_heroes_table.setHorizontalHeaderLabels(["Герой", "Атрибут", "Матчи", "Мета WR %"])
        self.new_heroes_table.setIconSize(HERO_ICON_SIZE)
        self.new_heroes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.new_heroes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.new_heroes_table.setAlternatingRowColors(True)
        self.new_heroes_table.setWordWrap(False)
        self.new_heroes_table.verticalHeader().setVisible(False)
        self.new_heroes_table.verticalHeader().setDefaultSectionSize(40)
        self.new_heroes_table.setItemDelegateForColumn(3, WinRateBarDelegate(self.new_heroes_table))

        nh = self.new_heroes_table.horizontalHeader()
        nh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        nh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        nh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        nh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.new_heroes_table.setColumnWidth(3, 100)
        new_layout.addWidget(self.new_heroes_table)

        mid_row.addWidget(movers_box, 12)
        mid_row.addWidget(new_box, 10)
        root.addLayout(mid_row, 1)

        # Нижний блок — Краткая сводка команды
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
        to_team_btn.clicked.connect(self.open_team_requested.emit)
        t_hdr.addWidget(self.team_box_title)
        t_hdr.addStretch(1)
        t_hdr.addWidget(to_team_btn)
        team_layout.addLayout(t_hdr)

        self.team_strip_layout = QHBoxLayout()
        self.team_strip_layout.setSpacing(10)
        team_layout.addLayout(self.team_strip_layout)

        root.addWidget(team_box)

    def _clear_team_strip(self) -> None:
        while self.team_strip_layout.count():
            item = self.team_strip_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def refresh_from_db(self, game_mode: str) -> None:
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

        # 2. Лидер меты (#1 WR) и Растущие герои (movers)
        all_meta = self.db.get_meta_stats(game_mode=game_mode, bracket_id="ALL", position_id="ALL")
        meta_by_id = {m.hero_id: m for m in all_meta}
        if not meta_by_id and game_mode != "ALL_PICK_RANKED":
            # Фоллбэк для отображения меты новых героев в редких режимах
            fallback_meta = self.db.get_meta_stats("ALL_PICK_RANKED", "ALL", "ALL")
            meta_by_id = {m.hero_id: m for m in fallback_meta}

        if all_meta:
            top1 = all_meta[0]
            self.leader_card.set_data(
                top1.hero_name,
                f"WR {top1.win_rate:.2f}% · {top1.match_count:,} игр ({mode_label})".replace(",", " "),
                value_color="#56e37a",
            )
        else:
            self.leader_card.set_data("Нет данных", f"Срез для {mode_label} пуст")

        movers = self.db.get_meta_movers(game_mode=game_mode, limit=6)
        if movers:
            best_m = movers[0]
            sign = "+" if best_m.win_rate_delta > 0 else ""
            self.mover_card.set_data(
                best_m.hero_name,
                f"{sign}{best_m.win_rate_delta:.2f}% WR за 3д (сейчас {best_m.win_rate:.2f}%)",
                value_color="#f0b429",
            )
        else:
            self.mover_card.set_data("—", "Нет данных по тренду")

        # 3. Команда
        summaries = self.db.get_team_summaries(game_mode=game_mode)
        total_m = sum(s.match_count for s in summaries)
        total_w = sum(s.win_count for s in summaries)
        avg_wr = (total_w / total_m * 100.0) if total_m > 0 else 0.0
        self.team_card.set_data(
            f"{len(summaries)} / 5 игр.",
            f"Средний WR: {avg_wr:.1f}% ({total_m:,} матчей)".replace(",", " ") if total_m else "Добавьте SteamID друзей",
            value_color="#56e37a" if avg_wr >= 51.0 else "#ffffff",
        )

        # 4. Таблица «Главные имбы дня»
        self.movers_title.setText(f"Главные имбы дня — {mode_label}")
        self.movers_table.setRowCount(len(movers))
        for idx, row in enumerate(movers):
            tier = compute_meta_tier(row.win_rate, row.pick_rate, row.win_rate_delta)
            t_item = QTableWidgetItem(tier)
            hero_item = QTableWidgetItem(self.icons.hero_icon(row.hero_internal_name), row.hero_name)

            m_item = QTableWidgetItem(f"{row.match_count:,}".replace(",", " "))
            m_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            wr_item = QTableWidgetItem(f"{row.win_rate:.2f}%")
            wr_item.setData(Qt.ItemDataRole.UserRole, row.win_rate)

            sign = "+" if row.win_rate_delta > 0 else ""
            d_item = QTableWidgetItem(f"{sign}{row.win_rate_delta:.2f}%")
            d_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            d_item.setForeground(QColor("#56e37a" if row.win_rate_delta > 0 else "#ff7b7b"))

            self.movers_table.setItem(idx, 0, t_item)
            self.movers_table.setItem(idx, 1, hero_item)
            self.movers_table.setItem(idx, 2, m_item)
            self.movers_table.setItem(idx, 3, wr_item)
            self.movers_table.setItem(idx, 4, d_item)

        # 5. Таблица «Новые герои патча» + их текущий WR в мете
        new_heroes = self.db.get_new_heroes(limit=6)
        self.new_heroes_table.setRowCount(len(new_heroes))
        for idx, h in enumerate(new_heroes):
            label = f"{h.label}  [NEW]" if h.is_new else h.label
            h_item = QTableWidgetItem(self.icons.hero_icon(h.name), label)
            if h.is_new:
                h_item.setForeground(QColor("#f0b429"))

            attr_item = QTableWidgetItem(h.primary_attr or "—")
            meta_row = meta_by_id.get(h.hero_id)
            if meta_row:
                mc_item = QTableWidgetItem(f"{meta_row.match_count:,}".replace(",", " "))
                mc_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                wr_item = QTableWidgetItem(f"{meta_row.win_rate:.2f}%")
                wr_item.setData(Qt.ItemDataRole.UserRole, meta_row.win_rate)
            else:
                mc_item = QTableWidgetItem("—")
                mc_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                wr_item = QTableWidgetItem("—")

            self.new_heroes_table.setItem(idx, 0, h_item)
            self.new_heroes_table.setItem(idx, 1, attr_item)
            self.new_heroes_table.setItem(idx, 2, mc_item)
            self.new_heroes_table.setItem(idx, 3, wr_item)

        # 6. Нижняя полоса команды (до 5 мини-карточек)
        self.team_box_title.setText(f"Ваша команда — {mode_label}")
        self._clear_team_strip()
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
                slot_tag = f"POS {s.slot}" if 1 <= s.slot <= 5 else "Игрок"
                alias_line = QLabel(f"{slot_tag} · {s.custom_name or s.persona_name}")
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
