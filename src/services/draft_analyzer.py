from __future__ import annotations

import random
from dataclasses import dataclass, field

from src.database.db import DatabaseManager
from src.models.domain import Hero, PlayerHeroStat
from src.services.hero_profiles import (
    MINUS_ARMOR_ROSHAN_IDS,
    STAGE_SLOT_WEIGHTS,
    STAGE_SPECS,
    get_hero_push_tier,
    get_hero_roshan_tier,
    get_hero_stage_curve,
)

# Компактные кураторские наборы тегов Dota 2 для оценки баланса драфта (0 затрат API)
FRONTLINE_HERO_IDS: set[int] = {
    2, 7, 14, 16, 18, 19, 28, 29, 38, 42, 49, 51, 54, 55, 57, 59, 60, 69, 71, 73,
    77, 78, 81, 83, 85, 96, 97, 98, 99, 100, 102, 103, 104, 107, 108, 120, 129, 135, 136, 137,
}
CONTROL_HERO_IDS: set[int] = {
    2, 3, 5, 7, 13, 14, 16, 18, 19, 20, 23, 25, 26, 27, 28, 29, 31, 33, 37,
    38, 41, 42, 49, 50, 51, 52, 55, 57, 60, 64, 68, 69, 71, 74, 75, 78, 79, 81,
    83, 84, 86, 87, 88, 90, 96, 97, 100, 101, 103, 104, 105, 107, 108, 110,
    112, 114, 119, 120, 121, 126, 128, 129, 131, 135, 136, 137, 138, 145,
}
PUSH_HERO_IDS: set[int] = {
    6, 8, 10, 11, 12, 15, 18, 19, 25, 27, 33, 38, 42, 43, 45, 46, 48, 49,
    52, 53, 54, 56, 61, 63, 64, 66, 70, 72, 76, 77, 80, 81, 82, 89, 92, 95,
    109, 114, 138,
}
SAVE_TEAMFIGHT_HERO_IDS: set[int] = {
    3, 5, 7, 16, 20, 29, 30, 31, 33, 37, 50, 55, 57, 66, 68, 79, 83, 84,
    85, 86, 87, 90, 91, 97, 102, 110, 111, 112, 119, 121, 128, 129, 131, 135,
}

POS_RU_LABEL: dict[str, str] = {
    "POSITION_1": "Carry (Pos 1)",
    "POSITION_2": "Mid (Pos 2)",
    "POSITION_3": "Offlane (Pos 3)",
    "POSITION_4": "Soft Support (Pos 4)",
    "POSITION_5": "Hard Support (Pos 5)",
}

POS_SHORT_RU: dict[str, str] = {
    "POSITION_1": "Carry",
    "POSITION_2": "Mid",
    "POSITION_3": "Offlane",
    "POSITION_4": "Soft Support",
    "POSITION_5": "Hard Support",
}

RANDOM_DRAFT_MODES: tuple[tuple[str, str], ...] = (
    ("best_mixed", "Наши лучшие + Мета"),
    ("our_best", "Наши лучшие герои"),
    ("meta", "Мета 7k+"),
)

# Резервные основные роли (если БД еще не содержит все 127 героев в overview_role_meta)
FALLBACK_MAIN_POS: dict[int, set[str]] = {
    1: {"POSITION_1"},              # Anti-Mage
    2: {"POSITION_3"},              # Axe
    5: {"POSITION_5", "POSITION_4"},  # Crystal Maiden
    6: {"POSITION_1"},              # Drow Ranger
    8: {"POSITION_1"},              # Juggernaut
    12: {"POSITION_1"},             # Phantom Lancer
    41: {"POSITION_1"},             # Faceless Void
    44: {"POSITION_1"},             # Phantom Assassin
    50: {"POSITION_5", "POSITION_4"},  # Dazzle
    55: {"POSITION_3"},             # Dark Seer
    70: {"POSITION_1"},             # Ursa
    93: {"POSITION_1"},             # Slark
    94: {"POSITION_1"},             # Medusa
    109: {"POSITION_1"},            # Terrorblade
    129: {"POSITION_3"},            # Mars
}


@dataclass
class DraftSlotInput:
    slot: int               # 1..5
    role_name: str          # Керри / Мидер / Оффлейн / Саппорт
    steam_account_id: int
    player_name: str
    hero: Hero


@dataclass
class DraftCounterTarget:
    hero_id: int
    hero_name: str
    hero_internal_name: str
    synergy: float          # Положительный перевес нашего героя против этого врага


@dataclass
class DraftPickReport:
    slot: int
    role_name: str
    player_name: str
    hero_id: int
    hero_name: str
    hero_internal_name: str
    personal_matches: int
    personal_wr: float | None
    personal_imp: float | None
    personal_tier: str = "bad"        # good (100+) | okay (75..99) | normal (35..74) | bad (<35)
    role_fit_status: str = "good"     # good (>=10%) | terrible (<10%) | unknown
    role_share_pct: float | None = None
    main_role_name: str = ""
    meta_wr: float | None = None
    meta_tier: str = ""
    meta_rating: int | None = None
    good_against: list[DraftCounterTarget] = field(default_factory=list)
    has_matchup_data: bool = False


@dataclass
class DraftStageStat:
    code: str            # "laning" | "early" | "mid" | "late" | "end"
    label: str           # "Laning" | "Early game" | "Mid game" | "Late game" | "End game"
    time_range: str      # "0–10м" | "10–20м" | "20–35м" | "35–50м" | "50м+"
    score: int           # 0..100
    status: str          # "strong" (>=74) | "ok" (62..73) | "caution" (относительная просадка) | "weak" (<62)
    is_dip: bool = False
    is_peak: bool = False
    weak_heroes: list[str] = field(default_factory=list)


@dataclass
class EnemyDraftComparison:
    enemy_names: list[str]
    verdict_label: str              # Перевес в матчапе / Ровный матчап / Тяжёлый матчап
    verdict_level: str              # good | normal | bad
    matchup_score: int              # 0..100
    avg_vs_pct: float | None        # Средний перевес наших героев против врагов (%)
    covered_pairs: int
    total_pairs: int
    best_matchups: list[str] = field(default_factory=list)   # Напр. "Ursa > Axe (+2.9%)"
    worst_matchups: list[str] = field(default_factory=list)  # Напр. "Puck < Silencer (-3.2%)"
    stage_deltas: list[tuple[str, int, int, int]] = field(default_factory=list)  # (label, our, enemy, delta)
    tactical_summary: str = ""


@dataclass
class DraftEvaluation:
    score: int              # 0..100
    verdict_label: str      # ХОРОШИЙ ДРАФТ / НОРМАЛЬНЫЙ ДРАФТ / ПЛОХОЙ ДРАФТ
    verdict_level: str      # good | normal | bad
    summary: str            # Краткое 1–2 предложения объяснения
    players_score: int      # 0..100 (личные пулы команды — жестко: <50 плохо, 50-150 норм, 150+ хорошо)
    role_fit_score: int     # 0..100 (соответствие героев выбранным позициям 1–5)
    synergy_score: int      # 0..100 (синергия 5 героев + баланс композиции)
    meta_score: int         # 0..100 (текущая мета патча — меньший вес)
    pros: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cons: list[str] = field(default_factory=list)
    meta_notes: list[str] = field(default_factory=list)
    stage_stats: list[DraftStageStat] = field(default_factory=list)
    stage_summary: str = ""
    roshan_score: int = 0              # 0..100 — потенциал убийства Рошана
    roshan_label: str = ""             # Очень быстрый / Хороший / Средний / Слабый
    roshan_level: str = "medium"       # strong | good | medium | weak
    roshan_heroes: list[str] = field(default_factory=list)
    pure_draft_score: int = 0          # 0..100 — оценка чистого драфта БЕЗ учёта личного опыта игроков
    pure_draft_label: str = ""         # Хороший / Нормальный / Плохой
    pure_draft_level: str = "normal"   # good | normal | bad
    pure_draft_summary: str = ""       # Краткая выжимка для ненавязчивого уголка
    enemy_comparison: EnemyDraftComparison | None = None
    pick_reports: list[DraftPickReport] = field(default_factory=list)
    missing_matchup_heroes: list[int] = field(default_factory=list)


def evaluate_team_draft(
    db: DatabaseManager,
    slots: list[DraftSlotInput],
    game_mode: str = "ALL_PICK_RANKED",
    bracket_basic: str = "DIVINE_IMMORTAL",
    enemy_hero_ids: list[int] | None = None,
) -> DraftEvaluation:
    """
    Оценивает выбранный драфт из 5 героев команды:
    - В БОЛЬШЕЙ мере (85%):
      1) Жёсткая проверка личного пула игроков (35%): <50 игр — плохо, 50–150 — нормально, 150+ — хорошо;
      2) Соответствие героев выбранным позициям 1–5 (25%): сразу выявляет плохие пики не на роль (например Dark Seer Pos 5);
      3) Внутренняя синергия 5 героев (STRATZ with) + баланс композиции (25%).
    - В МЕНЬШЕЙ мере (15%): сила героев в текущей Immortal мете.
    Также подбирает 3–5 вражеских героев, против которых хорош каждый из наших героев (без объяснений).
    """
    heroes_by_id = {h.hero_id: h for h in db.get_heroes()}
    picked_ids = [s.hero.hero_id for s in slots]
    picked_set = set(picked_ids)
    clean_enemies = [int(h) for h in (enemy_hero_ids or []) if int(h) > 0 and int(h) in heroes_by_id]
    clean_enemies = list(dict.fromkeys(clean_enemies))

    # 1. Подгружаем кэшированные синергии/контрпики (with/vs) для наших и вражеских героев
    all_mu_ids = list(dict.fromkeys(picked_ids + clean_enemies))
    matchups = db.get_hero_matchups(all_mu_ids, bracket_basic=bracket_basic)
    missing_mu = [hid for hid in all_mu_ids if hid not in matchups]

    # 2. Подгружаем полную Immortal-мету по ролям (все 127 героев × 5 позиций -> точное распределение ролей!)
    role_meta = db.get_overview_role_meta(game_mode=game_mode, limit_per_role=140)
    if not any(role_meta.values()) and game_mode != "ALL_PICK_RANKED":
        role_meta = db.get_overview_role_meta(game_mode="ALL_PICK_RANKED", limit_per_role=140)

    role_meta_lookup: dict[tuple[int, str], object] = {}
    hero_pos_counts: dict[int, dict[str, int]] = {}
    for pos_id, entries in role_meta.items():
        for e in entries:
            role_meta_lookup[(e.hero_id, pos_id)] = e
            hero_pos_counts.setdefault(e.hero_id, {})[pos_id] = int(e.match_count)

    gen_meta = {m.hero_id: m for m in db.get_meta_stats(game_mode=game_mode, bracket_id="ALL", position_id="ALL")}
    if not gen_meta and game_mode != "ALL_PICK_RANKED":
        gen_meta = {m.hero_id: m for m in db.get_meta_stats(game_mode="ALL_PICK_RANKED", bracket_id="ALL", position_id="ALL")}

    # 3. Оценка каждого слота: личный пул (жёсткий) + соответствие позиции + мета + контрпики
    pros: list[str] = []
    warnings: list[str] = []
    cons: list[str] = []
    meta_notes: list[str] = []
    pick_reports: list[DraftPickReport] = []

    personal_points: list[float] = []
    role_fit_points: list[float] = []
    meta_points: list[float] = []

    signature_hits: list[str] = []   # 150+ игр
    weak_pool_risks: list[str] = []  # <50 игр
    low_wr_risks: list[str] = []     # 50+ игр, но низкий WR
    terrible_role_msgs: list[str] = []
    strong_meta_heroes: list[str] = []
    weak_meta_heroes: list[str] = []
    terrible_role_count = 0
    extreme_offrole_count = 0        # <3% (например Dark Seer Pos 5)

    for s in slots:
        hid = s.hero.hero_id
        pos_id = f"POSITION_{s.slot}"
        pos_ru = POS_RU_LABEL.get(pos_id, s.role_name)

        # --- A. Личная статистика игрока (смягчённая шкала: <35 плохо / 35–75 норм / 75–100 окей / 100+ хорошо) ---
        p_stat: PlayerHeroStat | None = None
        if s.steam_account_id > 0:
            p_pool = db.get_player_hero_stats(s.steam_account_id, game_mode=game_mode, limit=200)
            p_stat = next((x for x in p_pool if x.hero_id == hid), None)
            if p_stat is None and game_mode != "ALL_PICK_RANKED":
                p_pool_fb = db.get_player_hero_stats(s.steam_account_id, game_mode="ALL_PICK_RANKED", limit=200)
                p_stat = next((x for x in p_pool_fb if x.hero_id == hid), None)

        p_matches = p_stat.match_count if p_stat else 0
        p_wr = p_stat.win_rate if (p_stat and p_stat.match_count > 0) else None
        p_imp = p_stat.imp if (p_stat and p_stat.match_count > 0) else None

        if p_matches >= 100 and p_wr is not None:
            p_tier = "good"
            # 100+ игр = ХОРОШО (зелёный)
            pts = 86.0 + (p_wr - 50.0) * 1.4 + max(-6.0, min(8.0, (p_imp or 0.0) * 0.45))
            pts = max(68.0, min(100.0, pts))
            if p_wr >= 49.0:
                signature_hits.append(f"{s.player_name} на {s.hero.label} ({p_matches} игр, WR {p_wr:.0f}%)")
            else:
                low_wr_risks.append(f"{s.player_name} на {s.hero.label} ({p_matches} игр, но низкий WR {p_wr:.0f}%)")
        elif p_matches >= 75 and p_wr is not None:
            p_tier = "okay"
            # 75–100 игр = ОКЕЙ (оранжевый)
            pts = 74.0 + (p_wr - 50.0) * 1.3 + max(-6.0, min(7.0, (p_imp or 0.0) * 0.40))
            pts = max(60.0, min(88.0, pts))
            if p_wr < 45.0:
                low_wr_risks.append(f"{s.player_name} на {s.hero.label} (WR {p_wr:.0f}% за {p_matches} игр)")
        elif p_matches >= 35 and p_wr is not None:
            p_tier = "normal"
            # 35–75 игр = НОРМ (жёлтый)
            pts = 62.0 + (p_wr - 50.0) * 1.2 + max(-6.0, min(7.0, (p_imp or 0.0) * 0.35))
            pts = max(48.0, min(76.0, pts))
            if p_wr < 44.0:
                low_wr_risks.append(f"{s.player_name} на {s.hero.label} (WR {p_wr:.0f}% за {p_matches} игр)")
        else:
            p_tier = "bad"
            # <35 игр = ПЛОХО (красный)
            if p_matches == 0:
                pts = 14.0
                weak_pool_risks.append(f"{s.player_name} на {s.hero.label} (0 игр — нет опыта)")
            else:
                wr_adj = ((p_wr or 50.0) - 50.0) * 0.35
                pts = 22.0 + (p_matches / 35.0) * 28.0 + wr_adj
                pts = max(16.0, min(52.0, pts))
                weak_pool_risks.append(f"{s.player_name} на {s.hero.label} (мало опыта: {p_matches} игр из 35+)")
        personal_points.append(pts)

        # --- B. Жёсткая проверка соответствия героя выбранной позиции (без «флекса»: <10% = не на своей роли!) ---
        pos_dist = hero_pos_counts.get(hid) or {}
        tot_hero_games = sum(pos_dist.values())
        role_fit_status = "unknown"
        role_share_pct: float | None = None
        main_role_short = ""

        if tot_hero_games >= 100:
            slot_games = pos_dist.get(pos_id, 0)
            role_share_pct = round((slot_games / tot_hero_games) * 100.0, 1)
            best_pos_id, best_pos_games = max(pos_dist.items(), key=lambda kv: kv[1])
            best_pos_pct = round((best_pos_games / tot_hero_games) * 100.0, 0)
            main_role_short = POS_SHORT_RU.get(best_pos_id, best_pos_id)
            main_role_full = POS_RU_LABEL.get(best_pos_id, best_pos_id)

            if role_share_pct < 10.0:
                role_fit_status = "terrible"
                terrible_role_count += 1
                if role_share_pct < 3.0:
                    extreme_offrole_count += 1
                    role_fit_points.append(4.0)
                    severity_word = "Ужасный выбор на позицию"
                else:
                    role_fit_points.append(12.0)
                    severity_word = "Плохой выбор на позицию"
                terrible_role_msgs.append(
                    f"{severity_word}: {s.hero.label} на {pos_ru} — всего {role_share_pct:.1f}% игр "
                    f"на этой роли (основная роль героя: {main_role_full}, {best_pos_pct:.0f}% игр)."
                )
            else:
                role_fit_status = "good"
                rm_entry = role_meta_lookup.get((hid, pos_id))
                r_wr = float(getattr(rm_entry, "win_rate", 50.0)) if rm_entry else 50.0
                role_fit_points.append(max(72.0, min(100.0, 86.0 + (r_wr - 50.0) * 1.8)))
        elif hid in FALLBACK_MAIN_POS:
            allowed = FALLBACK_MAIN_POS[hid]
            first_pos = sorted(allowed)[0]
            main_role_short = POS_SHORT_RU.get(first_pos, first_pos)
            if pos_id not in allowed:
                role_fit_status = "terrible"
                terrible_role_count += 1
                extreme_offrole_count += 1
                role_fit_points.append(6.0)
                terrible_role_msgs.append(
                    f"Ужасный выбор на позицию: {s.hero.label} не подходит на {pos_ru} "
                    f"(основная роль героя: {POS_RU_LABEL.get(first_pos, main_role_short)})."
                )
            else:
                role_fit_status = "good"
                role_fit_points.append(88.0)
        else:
            role_fit_points.append(70.0)

        # --- C. Сила героя в текущей мете (второстепенный вес!) ---
        rm = role_meta_lookup.get((hid, pos_id))
        gm = gen_meta.get(hid)
        m_wr: float | None = None
        m_tier = ""
        m_rating: int | None = None
        if rm is not None and role_fit_status != "terrible":
            m_wr = float(getattr(rm, "win_rate", 50.0))
            m_tier = str(getattr(rm, "tier", ""))
            m_rating = int(getattr(rm, "rating", 50))
            m_pts = float(m_rating)
            if m_tier in ("S", "A") or m_wr >= 52.5:
                strong_meta_heroes.append(f"{s.hero.label} ({m_tier or 'топ'}, {m_wr:.1f}%)")
            elif m_wr < 47.5:
                weak_meta_heroes.append(f"{s.hero.label} ({m_wr:.1f}%)")
        elif role_fit_status == "terrible":
            m_wr = float(getattr(rm, "win_rate", 45.0)) if rm is not None else None
            m_pts = 15.0
        elif gm is not None:
            m_wr = float(gm.win_rate)
            m_pts = max(15.0, min(95.0, 52.0 + (m_wr - 50.0) * 6.5))
            if m_wr >= 52.5:
                strong_meta_heroes.append(f"{s.hero.label} ({m_wr:.1f}%)")
            elif m_wr < 47.5:
                weak_meta_heroes.append(f"{s.hero.label} ({m_wr:.1f}%)")
        else:
            m_pts = 50.0
        meta_points.append(m_pts)

        # --- D. Против каких 3–5 вражеских героев хорош данный герой (STRATZ vs) ---
        mu = matchups.get(hid)
        good_vs: list[DraftCounterTarget] = []
        if mu and mu.get("vs"):
            raw_vs = [x for x in mu["vs"] if x.get("hero_id") not in picked_set]
            filtered = [x for x in raw_vs if int(x.get("match_count") or 0) >= 150]
            if len(filtered) < 5:
                filtered = [x for x in raw_vs if int(x.get("match_count") or 0) >= 40] or raw_vs
            filtered.sort(key=lambda x: float(x.get("synergy") or 0.0), reverse=True)
            for item in filtered[:5]:
                ehid = int(item["hero_id"])
                eh = heroes_by_id.get(ehid)
                good_vs.append(
                    DraftCounterTarget(
                        hero_id=ehid,
                        hero_name=eh.label if eh else f"Hero #{ehid}",
                        hero_internal_name=eh.name if eh else "",
                        synergy=float(item.get("synergy") or 0.0),
                    )
                )

        pick_reports.append(
            DraftPickReport(
                slot=s.slot,
                role_name=s.role_name,
                player_name=s.player_name,
                hero_id=hid,
                hero_name=s.hero.label,
                hero_internal_name=s.hero.name,
                personal_matches=p_matches,
                personal_wr=p_wr,
                personal_imp=p_imp,
                personal_tier=p_tier,
                role_fit_status=role_fit_status,
                role_share_pct=role_share_pct,
                main_role_name=main_role_short,
                meta_wr=m_wr,
                meta_tier=m_tier,
                meta_rating=m_rating,
                good_against=good_vs,
                has_matchup_data=bool(mu),
            )
        )

    players_score = int(round(sum(personal_points) / max(1, len(personal_points))))
    role_fit_score = int(round(sum(role_fit_points) / max(1, len(role_fit_points))))
    meta_score = int(round(sum(meta_points) / max(1, len(meta_points))))

    # 4. Внутренняя синергия 5 героев (STRATZ with)
    pair_synergies: list[tuple[str, str, float]] = []
    for i in range(len(slots)):
        for j in range(i + 1, len(slots)):
            h1 = slots[i].hero
            h2 = slots[j].hero
            syn_vals: list[float] = []
            mu1 = matchups.get(h1.hero_id)
            if mu1:
                rec = next((x for x in mu1.get("with") or [] if x.get("hero_id") == h2.hero_id), None)
                if rec and int(rec.get("match_count") or 0) >= 50:
                    syn_vals.append(float(rec.get("synergy") or 0.0))
            mu2 = matchups.get(h2.hero_id)
            if mu2:
                rec = next((x for x in mu2.get("with") or [] if x.get("hero_id") == h1.hero_id), None)
                if rec and int(rec.get("match_count") or 0) >= 50:
                    syn_vals.append(float(rec.get("synergy") or 0.0))
            if syn_vals:
                avg_s = round(sum(syn_vals) / len(syn_vals), 2)
                pair_synergies.append((h1.label, h2.label, avg_s))

    if pair_synergies:
        avg_pair_syn = sum(x[2] for x in pair_synergies) / len(pair_synergies)
        # Более мягкий наклон для отрицательных синергий (*7.5 вместо *12), чтобы мелкие минусы не ломали оценку
        syn_mult = 12.0 if avg_pair_syn >= 0 else 7.5
        pair_score = max(20.0, min(100.0, 56.0 + avg_pair_syn * syn_mult))
    else:
        pair_score = 54.0

    # 5. Баланс композиции (фронлайн, контроль, пуш, тимфайт, атрибуты, дубликаты)
    comp_score = 55.0
    if len(picked_set) < len(picked_ids):
        comp_score -= 35.0
        cons.append("В драфте выбраны одинаковые герои — проверьте 5 слотов.")

    n_front = sum(1 for h in picked_ids if h in FRONTLINE_HERO_IDS)
    n_ctrl = sum(1 for h in picked_ids if h in CONTROL_HERO_IDS)
    n_save = sum(1 for h in picked_ids if h in SAVE_TEAMFIGHT_HERO_IDS)

    elite_push_names = [s.hero.label for s in slots if get_hero_push_tier(s.hero.hero_id) == 2]
    decent_push_names = [s.hero.label for s in slots if get_hero_push_tier(s.hero.hero_id) == 1]
    total_push_power = len(elite_push_names) * 2 + len(decent_push_names)

    if n_ctrl >= 3:
        comp_score += 14.0
        pros.append(f"Отличный контроль в драфте ({n_ctrl} героев со станами/дизейблами) — легко ловить и фокусить цели.")
    elif n_ctrl == 2:
        comp_score += 6.0
    else:
        comp_score -= 16.0
        cons.append(f"Критически мало контроля ({n_ctrl} из 5 героев) — мобильные коры врага смогут безнаказанно кайтить.")

    if n_front >= 1:
        comp_score += 10.0
    else:
        comp_score -= 14.0
        cons.append("Нет выраженного фронтлайна/инициатора — команде будет тяжело начинать драки и принимать урон.")

    # 3-уровневый расчёт Tower Damage: зелёный (сильный), жёлтый (хороший, но не идеальный — напр. PA), красный (0 пуша)
    if total_push_power >= 3:
        comp_score += 11.0
        p_names = ", ".join((elite_push_names + decent_push_names)[:3])
        pros.append(f"Хороший потенциал давления на вышки и объекты ({p_names}) — проще заходить на хайграунд.")
    elif total_push_power in (1, 2):
        comp_score += 5.0 if total_push_power == 2 else 2.0
        if elite_push_names:
            warnings.append(
                f"Средний Tower Damage ({', '.join(elite_push_names)}): пуш хороший, но завязан на одного героя — "
                "при заходе на хайграунд важно его защищать."
            )
        else:
            warnings.append(
                f"Средний Tower Damage ({', '.join(decent_push_names)}): урон по вышкам хороший, но не идеальный — "
                "для уверенного захода на хайграунд пригодится Аегис или перевес."
            )
    else:
        comp_score -= 11.0
        cons.append("Слабый урон по вышкам — в драфте нет героев для давления на строения, тяжело заходить на хайграунд.")

    if n_save >= 2:
        comp_score += 8.0
        pros.append(f"Сильный тимфайт и сейв-потенциал ({n_save} героя поддержки/аое).")

    attrs = [s.hero.primary_attr for s in slots if s.hero.primary_attr]
    if attrs:
        max_attr_cnt = max(attrs.count(a) for a in set(attrs))
        if max_attr_cnt >= 4:
            comp_score -= 8.0
            cons.append("Перекос по основному атрибуту (4+ героя одного типа) — сопернику проще собраться в контр-артефакты.")

    comp_score = max(10.0, min(100.0, comp_score))
    synergy_score = int(round(pair_score * 0.62 + comp_score * 0.38))

    # 5.2. Потенциал убийства Рошана (Roshan Potential: элитные сольники, физ DPS, минус-броня)
    roshan_tiers = [(get_hero_roshan_tier(s.hero.hero_id), s.hero.label, s.hero.hero_id) for s in slots]
    roshan_pts = sum(t for t, _nm, _hid in roshan_tiers)
    has_elite_rosh = any(t == 3 for t, _nm, _hid in roshan_tiers)
    has_minus_armor = any(hid in MINUS_ARMOR_ROSHAN_IDS for _t, _nm, hid in roshan_tiers)
    has_phys_rosh = any(t >= 2 for t, _nm, _hid in roshan_tiers)
    roshan_raw = 20 + 11 * roshan_pts + (8 if has_elite_rosh else 0) + (6 if (has_minus_armor and has_phys_rosh) else 0)
    roshan_score = max(15, min(98, int(round(roshan_raw))))
    roshan_heroes = [nm for t, nm, _hid in sorted(roshan_tiers, key=lambda x: x[0], reverse=True) if t >= 2][:3]
    if not roshan_heroes:
        roshan_heroes = [nm for t, nm, _hid in roshan_tiers if t == 1][:2]

    if roshan_score >= 78:
        roshan_label = "Очень быстрый"
        roshan_level = "strong"
        pros.append(
            f"Очень быстрый Рошан ({roshan_score}/100"
            + (f": {', '.join(roshan_heroes)}" if roshan_heroes else "")
            + ") — можно забирать раннего Аегиса."
        )
    elif roshan_score >= 65:
        roshan_label = "Хороший"
        roshan_level = "good"
    elif roshan_score >= 48:
        roshan_label = "Средний"
        roshan_level = "medium"
    else:
        roshan_label = "Слабый"
        roshan_level = "weak"
        warnings.append(
            f"Медленный Рошан ({roshan_score}/100) — мало физ. урона и минус-брони, забирать Аегиса будет долго."
        )

    # 5.5. Кривая силы драфта по 5 стадиям игры (Laning, Early game, Mid game, Late game, End game)
    rep_by_slot_map = {r.slot: r for r in pick_reports}
    stage_stats: list[DraftStageStat] = []
    raw_stage_scores: list[int] = []
    for idx, (st_code, st_label, st_time) in enumerate(STAGE_SPECS):
        slot_w_map = STAGE_SLOT_WEIGHTS[idx]
        weighted_sum = 0.0
        weight_total = 0.0
        weak_list: list[tuple[int, str]] = []
        for s in slots:
            curve = get_hero_stage_curve(s.hero.hero_id)
            val = float(curve[idx])
            rep_s = rep_by_slot_map.get(s.slot)
            # Пик не на свою позицию особенно сильно бьёт по линиям и ранней/средней игре
            if rep_s is not None and rep_s.role_fit_status == "terrible":
                offrole_drop = (14.0, 12.0, 8.0, 6.0, 4.0)[idx]
                val = max(20.0, val - offrole_drop)
            w = slot_w_map.get(s.slot, 0.20)
            weighted_sum += val * w
            weight_total += w
            if val <= 58.0:
                weak_list.append((int(round(val)), s.hero.label))
        st_score = int(round(weighted_sum / max(0.01, weight_total)))
        st_score = max(15, min(98, st_score))
        raw_stage_scores.append(st_score)
        weak_list.sort(key=lambda x: x[0])
        stage_stats.append(
            DraftStageStat(
                code=st_code,
                label=st_label,
                time_range=st_time,
                score=st_score,
                status="strong" if st_score >= 74 else ("ok" if st_score >= 62 else "weak"),
                is_dip=st_score < 62,
                weak_heroes=[name for _v, name in weak_list[:3]],
            )
        )

    if stage_stats:
        max_st = max(st.score for st in stage_stats)
        min_st = min(st.score for st in stage_stats)
        for st in stage_stats:
            if st.score == max_st and st.score >= 70:
                st.is_peak = True
        # Если явных провалов <62 нет, но самая слабая стадия заметно ниже пика (>=12 пунктов) — помечаем жёлтым
        if not any(st.is_dip for st in stage_stats) and (max_st - min_st) >= 12:
            for st in stage_stats:
                if st.score == min_st:
                    st.status = "caution"

        dips = [st for st in stage_stats if st.is_dip]
        cautions = [st for st in stage_stats if st.status == "caution"]
        peaks = [st for st in stage_stats if st.is_peak]

        peak_txt = " · ".join(f"{st.label} ({st.score})" for st in peaks[:2])
        if dips:
            dip_txt = ", ".join(f"{st.label} ({st.score})" for st in dips)
            stage_summary = (
                (f"Пик силы: {peak_txt}  |  " if peak_txt else "")
                + f"Проседает: {dip_txt}."
            )
            for st in dips:
                wh = f" ({', '.join(st.weak_heroes)})" if st.weak_heroes else ""
                if st.score < 58:
                    cons.append(f"Драфт проседает в {st.label} ({st.score}/100){wh}.")
                else:
                    warnings.append(f"Небольшая просадка в {st.label} ({st.score}/100){wh}.")
        elif cautions:
            c_txt = ", ".join(f"{st.label} ({st.score})" for st in cautions)
            stage_summary = (
                (f"Пик силы: {peak_txt}  |  " if peak_txt else "")
                + f"Слабее остальных: {c_txt}."
            )
            for st in cautions:
                wh = f" ({', '.join(st.weak_heroes)})" if st.weak_heroes else ""
                warnings.append(f"Самая уязвимая стадия — {st.label} ({st.score}/100){wh}.")
        else:
            stage_summary = (
                (f"Пик силы: {peak_txt}  |  " if peak_txt else "")
                + "Ровный темп по всем 5 стадиям — без критических просадок."
            )
    else:
        stage_summary = ""

    # 6. Формируем человекочитаемые плюсы/минусы (приоритет: Позиции -> Личный пул -> Синергия -> Мета)
    if signature_hits:
        pros.insert(0, "Высокий опыт на героях: " + "; ".join(signature_hits[:3]) + ".")
    if role_fit_score >= 82 and terrible_role_count == 0:
        pros.append("Все 5 героев стоят на своих профильных позициях — нет просадок по ролям.")

    if pair_synergies:
        best_pairs = sorted([x for x in pair_synergies if x[2] >= 0.8], key=lambda x: x[2], reverse=True)[:2]
        severe_anti = sorted([x for x in pair_synergies if x[2] <= -3.0], key=lambda x: x[2])[:2]
        moderate_anti = sorted([x for x in pair_synergies if -3.0 < x[2] <= -2.2], key=lambda x: x[2])[:2]
        if best_pairs:
            p_txt = ", ".join(f"{a} + {b} ({val:+.1f}%)" for a, b, val in best_pairs)
            pros.append(f"Хорошая синергия связок: {p_txt}.")
        if severe_anti:
            w_txt = ", ".join(f"{a} + {b} ({val:+.1f}%)" for a, b, val in severe_anti)
            cons.append(f"Сильная антисинергия внутри пика: {w_txt}.")
        if moderate_anti:
            m_txt = ", ".join(f"{a} + {b} ({val:+.1f}%)" for a, b, val in moderate_anti)
            warnings.append(f"Умеренная антисинергия связок: {m_txt}.")

    # Самые жёсткие проблемы поднимаем в самый верх списка рисков
    top_risks: list[str] = []
    top_risks.extend(terrible_role_msgs)
    if weak_pool_risks:
        top_risks.append("Недостаточно опыта на героях: " + "; ".join(weak_pool_risks[:3]) + ".")
    if low_wr_risks:
        top_risks.append("Низкий личный WR на опытном герое: " + "; ".join(low_wr_risks[:2]) + ".")
    cons = top_risks + cons

    if strong_meta_heroes:
        meta_notes.append("В текущей Immortal мете сильны: " + ", ".join(strong_meta_heroes[:4]) + ".")
    if weak_meta_heroes:
        meta_notes.append("Проседают в текущей мете: " + ", ".join(weak_meta_heroes[:3]) + ".")
    if not meta_notes:
        meta_notes.append("По текущей мете пик нейтральный.")

    # 6.5. Прямое противостояние «Наш драфт vs Пик врага» (если выбраны герои противника)
    enemy_comparison: EnemyDraftComparison | None = None
    enemy_score_adj = 0.0
    if clean_enemies:
        enemy_names = [heroes_by_id[eid].label for eid in clean_enemies]
        vs_pairs: list[tuple[str, str, float]] = []
        total_pairs = len(slots) * len(clean_enemies)
        for s in slots:
            h_ally = s.hero
            mu_a = matchups.get(h_ally.hero_id)
            for eid in clean_enemies:
                h_en = heroes_by_id[eid]
                vals: list[float] = []
                if mu_a:
                    rec1 = next((x for x in mu_a.get("vs") or [] if x.get("hero_id") == eid), None)
                    if rec1 and int(rec1.get("match_count") or 0) >= 40:
                        vals.append(float(rec1.get("synergy") or 0.0))
                mu_e = matchups.get(eid)
                if mu_e:
                    rec2 = next((x for x in mu_e.get("vs") or [] if x.get("hero_id") == h_ally.hero_id), None)
                    if rec2 and int(rec2.get("match_count") or 0) >= 40:
                        vals.append(-float(rec2.get("synergy") or 0.0))
                if vals:
                    vs_pairs.append((h_ally.label, h_en.label, round(sum(vals) / len(vals), 2)))

        avg_vs = (sum(x[2] for x in vs_pairs) / len(vs_pairs)) if vs_pairs else None
        best_mu = [
            f"{a} > {e} ({v:+.1f}%)"
            for a, e, v in sorted([x for x in vs_pairs if x[2] >= 1.2], key=lambda x: x[2], reverse=True)[:3]
        ]
        worst_mu = [
            f"{a} < {e} ({v:+.1f}%)"
            for a, e, v in sorted([x for x in vs_pairs if x[2] <= -1.6], key=lambda x: x[2])[:3]
        ]

        # Сравнение 5 стадий игры: Наша команда vs Враги (по слотам 1..len)
        stage_deltas: list[tuple[str, int, int, int]] = []
        if stage_stats:
            for idx, st in enumerate(stage_stats):
                sw = STAGE_SLOT_WEIGHTS[idx]
                ew_sum = 0.0
                ew_tot = 0.0
                for e_idx, eid in enumerate(clean_enemies, start=1):
                    w = sw.get(e_idx, 0.20)
                    ew_sum += get_hero_stage_curve(eid)[idx] * w
                    ew_tot += w
                en_st = max(15, min(98, int(round(ew_sum / max(0.01, ew_tot)))))
                stage_deltas.append((st.label, st.score, en_st, st.score - en_st))

        stronger_st = [f"{lbl} ({d:+d})" for lbl, _o, _e, d in stage_deltas if d >= 5]
        weaker_st = [f"{lbl} ({d:+d})" for lbl, _o, _e, d in stage_deltas if d <= -5]
        avg_stage_delta = (sum(d for _, _, _, d in stage_deltas) / len(stage_deltas)) if stage_deltas else 0.0

        # Итоговый балл матчапа (учитывает и прямые STRATZ vs, и сравнение стадий)
        if avg_vs is not None:
            mu_sc = max(15, min(95, int(round(56.0 + avg_vs * 13.0 + avg_stage_delta * 0.45))))
            enemy_score_adj = max(-6.0, min(6.0, avg_vs * 3.0))
        else:
            mu_sc = max(20, min(90, int(round(55.0 + avg_stage_delta * 1.1))))

        if mu_sc >= 64:
            e_verdict, e_level = "Перевес против врагов", "good"
        elif mu_sc >= 48:
            e_verdict, e_level = "Ровный матчап", "normal"
        else:
            e_verdict, e_level = "Тяжёлый матчап", "bad"

        tac_parts: list[str] = []
        if avg_vs is not None:
            tac_parts.append(f"Перевес по STRATZ vs: {avg_vs:+.2f}% ({len(vs_pairs)}/{total_pairs} пар)")
        else:
            tac_parts.append("Нажмите «Загрузить синергии» для точных % контрпиков STRATZ")
        if stronger_st:
            tac_parts.append("Мы сильнее: " + ", ".join(stronger_st[:2]))
        if weaker_st:
            tac_parts.append("Враги сильнее: " + ", ".join(weaker_st[:2]))
        tactical_summary = " · ".join(tac_parts) + "."

        enemy_comparison = EnemyDraftComparison(
            enemy_names=enemy_names,
            verdict_label=e_verdict,
            verdict_level=e_level,
            matchup_score=mu_sc,
            avg_vs_pct=round(avg_vs, 2) if avg_vs is not None else None,
            covered_pairs=len(vs_pairs),
            total_pairs=total_pairs,
            best_matchups=best_mu,
            worst_matchups=worst_mu,
            stage_deltas=stage_deltas,
            tactical_summary=tactical_summary,
        )

    # 7. Итоговый взвешенный балл:
    # 35% личный опыт + 25% соответствие позициям + 25% синергия/баланс (= 85% наши герои!) + 15% мета
    # Если ХОТЯ БЫ ОДИН герой не на своей позиции (<10% игр на роли), накладывается сильный прямой штраф!
    if terrible_role_count >= 1:
        role_fit_score = max(10, role_fit_score - (14 * terrible_role_count + 6 * extreme_offrole_count))

    base_score = players_score * 0.35 + role_fit_score * 0.25 + synergy_score * 0.25 + meta_score * 0.15 + enemy_score_adj
    offrole_penalty = terrible_role_count * 10.0 + extreme_offrole_count * 5.0
    total_score = int(round(base_score - offrole_penalty))

    # Жёсткие потолки за пик не на свою позицию или дубликаты
    if terrible_role_count >= 2:
        total_score = min(total_score, 36)
    elif terrible_role_count == 1:
        # Даже при отличных 4 слотах один герой не на своей роли тянет драфт вниз (до ~55 максимум, а при <3% ещё ниже)
        cap = 50 if extreme_offrole_count >= 1 else 57
        total_score = min(total_score, cap)
    if len(picked_set) < len(picked_ids):
        total_score = min(total_score, 32)
    total_score = max(5, min(100, total_score))

    # 7.5. Оценка «чистого» драфта БЕЗ учёта личного опыта игроков (перенормированные веса: 38.5% роли + 38.5% синергия + 23% мета)
    pure_base = (role_fit_score * 0.25 + synergy_score * 0.25 + meta_score * 0.15) / 0.65 + enemy_score_adj
    pure_score = int(round(pure_base - offrole_penalty))
    if terrible_role_count >= 2:
        pure_score = min(pure_score, 36)
    elif terrible_role_count == 1:
        pure_cap = 50 if extreme_offrole_count >= 1 else 57
        pure_score = min(pure_score, pure_cap)
    if len(picked_set) < len(picked_ids):
        pure_score = min(pure_score, 32)
    pure_score = max(5, min(100, pure_score))

    if pure_score >= 68 and terrible_role_count == 0:
        pure_label = "Хороший"
        pure_level = "good"
    elif pure_score >= 50:
        pure_label = "Нормальный"
        pure_level = "normal"
    else:
        pure_label = "Плохой"
        pure_level = "bad"
    pure_summary = (
        f"Чистый драфт (без пула): {pure_score}/100 · {pure_label} "
        f"(роли {role_fit_score} · синергия {synergy_score} · мета {meta_score})"
    )

    if total_score >= 68 and terrible_role_count == 0:
        verdict_label = "ХОРОШИЙ ДРАФТ"
        verdict_level = "good"
        summary = (
            f"Сильный командный пик ({total_score}/100): герои стоят на своих ролях ({role_fit_score}/100), "
            f"у игроков наигранный пул ({players_score}/100) и рабочая синергия ({synergy_score}/100)."
        )
    elif total_score >= 50:
        verdict_label = "НОРМАЛЬНЫЙ ДРАФТ"
        verdict_level = "normal"
        extra = " Есть пик не на свою позицию — лучше заменить его." if terrible_role_count else ""
        summary = (
            f"Рабочий, но не идеальный драфт ({total_score}/100): личный пул {players_score}/100, "
            f"роли {role_fit_score}/100, синергия {synergy_score}/100.{extra}"
        )
    else:
        verdict_label = "ПЛОХОЙ ДРАФТ"
        verdict_level = "bad"
        if terrible_role_count:
            summary = (
                f"Слабый драфт ({total_score}/100): выбран герой, категорически не подходящий под свою позицию "
                f"(роли {role_fit_score}/100), плюс риски по личному пулу ({players_score}/100). Обязательно замените проблемные слоты."
            )
        else:
            summary = (
                f"Рискованный пик ({total_score}/100): критически не хватает наигранности на героях "
                f"(личный опыт {players_score}/100 при пороге 35+ / 100+ игр) или сломан баланс ({synergy_score}/100)."
            )

    return DraftEvaluation(
        score=total_score,
        verdict_label=verdict_label,
        verdict_level=verdict_level,
        summary=summary,
        players_score=players_score,
        role_fit_score=role_fit_score,
        synergy_score=synergy_score,
        meta_score=meta_score,
        pros=pros,
        warnings=warnings,
        cons=cons,
        meta_notes=meta_notes,
        stage_stats=stage_stats,
        stage_summary=stage_summary,
        roshan_score=roshan_score,
        roshan_label=roshan_label,
        roshan_level=roshan_level,
        roshan_heroes=roshan_heroes,
        pure_draft_score=pure_score,
        pure_draft_label=pure_label,
        pure_draft_level=pure_level,
        pure_draft_summary=pure_summary,
        enemy_comparison=enemy_comparison,
        pick_reports=pick_reports,
        missing_matchup_heroes=missing_mu,
    )


def generate_random_draft(
    db: DatabaseManager,
    slot_account_ids: dict[int, int],
    mode: str = "best_mixed",
    game_mode: str = "ALL_PICK_RANKED",
    previous_hero_ids: dict[int, int] | None = None,
    exclude_hero_ids: set[int] | None = None,
    rng: random.Random | None = None,
) -> dict[int, int]:
    """
    Генерирует случайный драфт из 5 уникальных героев строго по позициям (Pos 1–5):
      - mode="best_mixed": баланс наших лучших героев (35+/100+ игр и хороший WR) + сильной Immortal-меты
      - mode="our_best": приоритет личного пула игроков на своей роли (если у игрока нет стат — фоллбек на мету роли)
      - mode="meta": только сильные метовые герои Immortal (S/A/B) строго на своей позиции
      - mode="meta_near": около-метовые герои (S/A/B/C, топ-26 по роли) — реалистичный драфт врагов в пабе

    Гарантия: ни один герой с долей <10% на позиции (off-role) или из exclude_hero_ids не попадёт в пик.
    """
    rnd = rng or random.Random()
    all_heroes = db.get_heroes()
    if not all_heroes:
        return {}
    all_hero_ids = {h.hero_id for h in all_heroes}

    role_meta = db.get_overview_role_meta(game_mode=game_mode, limit_per_role=200)
    if not any(role_meta.values()) and game_mode != "ALL_PICK_RANKED":
        role_meta = db.get_overview_role_meta(game_mode="ALL_PICK_RANKED", limit_per_role=200)
    hero_pos_entry: dict[tuple[int, str], object] = {}
    hero_total_matches: dict[int, int] = {}
    for pos_id, entries in role_meta.items():
        for e in entries:
            if e.hero_id not in all_hero_ids:
                continue
            hero_pos_entry[(e.hero_id, pos_id)] = e
            hero_total_matches[e.hero_id] = hero_total_matches.get(e.hero_id, 0) + max(0, int(e.match_count or 0))

    has_role_meta = bool(hero_total_matches)

    def _valid_role_share(hid: int, pos_id: str) -> tuple[bool, float]:
        if has_role_meta:
            tot = hero_total_matches.get(hid, 0)
            entry = hero_pos_entry.get((hid, pos_id))
            mc = int(getattr(entry, "match_count", 0) or 0) if entry is not None else 0
            if tot <= 0 or mc <= 0:
                return False, 0.0
            share = (mc / tot) * 100.0
            min_matches = 20 if tot >= 200 else 1
            return (share >= 10.0 and mc >= min_matches), share
        fb = FALLBACK_MAIN_POS.get(hid)
        if fb:
            return (pos_id in fb), (100.0 if pos_id in fb else 0.0)
        return True, 20.0

    def _meta_weight(hid: int, pos_id: str, share: float) -> float:
        entry = hero_pos_entry.get((hid, pos_id))
        if entry is None:
            return 10.0
        tier = str(getattr(entry, "tier", "") or "")
        tier_bonus = {"S": 48.0, "A": 34.0, "B": 19.0, "C": 7.0, "D": 2.0}.get(tier, 4.0)
        rating = float(getattr(entry, "rating", 50) or 50)
        wr = float(getattr(entry, "win_rate", 50.0) or 50.0)
        score = max(1.0, rating * 0.65 + tier_bonus + max(0.0, wr - 47.0) * 3.0)
        if share >= 35.0:
            score *= 1.15
        return score

    def _personal_weight(st: PlayerHeroStat) -> float:
        g = int(st.match_count or 0)
        wr = float(st.win_rate or 0.0)
        if g >= 100:
            base = 96.0
        elif g >= 75:
            base = 78.0
        elif g >= 35:
            base = 58.0
        elif g >= 15:
            base = 24.0
        else:
            base = 8.0

        if wr >= 56.0:
            wr_mult = 1.45
        elif wr >= 52.0:
            wr_mult = 1.22
        elif wr >= 49.0:
            wr_mult = 1.00
        elif wr >= 46.0:
            wr_mult = 0.62
        else:
            wr_mult = 0.28
        return base * wr_mult

    # Предрасчёт кандидатов по слотам 1..5
    slot_candidates: dict[int, list[tuple[int, float]]] = {}
    for slot in range(1, 6):
        pos_id = f"POSITION_{slot}"
        acc_id = int(slot_account_ids.get(slot, 0) or 0)
        p_stats = (
            {st.hero_id: st for st in db.get_player_hero_stats(acc_id, game_mode, limit=250)}
            if acc_id > 0
            else {}
        )

        # 1. Все строго профильные герои для позиции
        valid_heroes: list[tuple[int, float]] = []
        for hid in all_hero_ids:
            ok, sh = _valid_role_share(hid, pos_id)
            if ok:
                valid_heroes.append((hid, sh))

        # 2. Пул меты роли (используется в режиме "meta" и как фоллбек, если у игрока нет игр)
        meta_pool: list[tuple[int, float]] = []
        for hid, sh in valid_heroes:
            entry = hero_pos_entry.get((hid, pos_id))
            tier = str(getattr(entry, "tier", "") or "") if entry is not None else ""
            if has_role_meta and sh < 14.0 and tier not in ("S", "A"):
                continue
            mw = _meta_weight(hid, pos_id, sh)
            meta_pool.append((hid, mw))
        if len(meta_pool) < 5:
            meta_pool = [(hid, _meta_weight(hid, pos_id, sh)) for hid, sh in valid_heroes]
        meta_pool.sort(key=lambda x: x[1], reverse=True)
        top_meta = [(hid, max(1.0, (w / 22.0) ** 2.1)) for hid, w in meta_pool[:18]]

        if mode == "meta":
            slot_candidates[slot] = top_meta
            continue

        if mode == "meta_near":
            # Около-метовые герои для вражеского драфта: широкий реалистичный пул S/A/B/C (топ-26 на позиции)
            near_pool = [(hid, max(1.0, (w / 22.0) ** 1.45)) for hid, w in meta_pool[:26]]
            slot_candidates[slot] = near_pool or top_meta
            continue

        # 3. Личный пул игрока строго на этой позиции
        personal_scored: list[tuple[int, float, int]] = []
        for hid, sh in valid_heroes:
            st = p_stats.get(hid)
            if st is None or st.match_count < 10:
                continue
            pw = _personal_weight(st)
            if mode == "best_mixed":
                mw = _meta_weight(hid, pos_id, sh)
                # Герои, которые одновременно и в личном пуле (50+), и в сильной мете — в приоритете
                entry = hero_pos_entry.get((hid, pos_id))
                tier = str(getattr(entry, "tier", "") or "") if entry is not None else ""
                synergy_bonus = 1.25 if (st.match_count >= 50 and tier in ("S", "A", "B")) else 1.0
                comb = (pw * 0.65 + mw * 0.45) * synergy_bonus
                personal_scored.append((hid, comb, st.match_count))
            else:
                personal_scored.append((hid, pw, st.match_count))

        # Если у игрока есть хотя бы 3 героя с >=20 игр на роли, не разбавляем мелочью
        strong_personal = [x for x in personal_scored if x[2] >= 20]
        if len(strong_personal) >= 3:
            personal_scored = strong_personal

        if mode == "our_best":
            if personal_scored:
                personal_scored.sort(key=lambda x: x[1], reverse=True)
                slot_candidates[slot] = [
                    (hid, max(1.0, (sc / 18.0) ** 1.85)) for hid, sc, _g in personal_scored[:14]
                ]
            else:
                # Фоллбек на мету, если у игрока 0 сохранённых игр на этой роли
                slot_candidates[slot] = top_meta
        else:
            # best_mixed: соединяем личный топ игрока + топ меты роли
            if personal_scored:
                combined_map: dict[int, float] = {}
                personal_scored.sort(key=lambda x: x[1], reverse=True)
                for hid, sc, _g in personal_scored[:12]:
                    combined_map[hid] = max(1.0, (sc / 18.0) ** 1.8)
                # Подмешиваем топ-6 S/A меты с умеренным весом, чтобы драфт оставался свежим и метовым
                for hid, mw_pow in top_meta[:6]:
                    combined_map[hid] = max(combined_map.get(hid, 0.0), mw_pow * 0.55)
                merged = sorted(combined_map.items(), key=lambda x: x[1], reverse=True)[:16]
                slot_candidates[slot] = merged
            else:
                slot_candidates[slot] = top_meta

    # Выбираем 5 уникальных героев, начиная со слотов с наименьшим числом кандидатов
    picked: dict[int, int] = {}
    used: set[int] = set(exclude_hero_ids or ())
    prev = previous_hero_ids or {}
    slot_order = sorted(range(1, 6), key=lambda s: len(slot_candidates.get(s, [])))

    for slot in slot_order:
        cands = [(hid, w) for hid, w in slot_candidates.get(slot, []) if hid not in used]
        if not cands:
            # Резерв: любой свободный строго профильный герой этой роли
            pos_id = f"POSITION_{slot}"
            cands = [
                (hid, 1.0)
                for hid in all_hero_ids
                if hid not in used and _valid_role_share(hid, pos_id)[0]
            ]
        if not cands:
            cands = [(hid, 1.0) for hid in all_hero_ids if hid not in used]
        if not cands:
            continue

        prev_hid = prev.get(slot, 0)
        adj_weights: list[float] = []
        hids: list[int] = []
        for hid, w in cands:
            hids.append(hid)
            if hid == prev_hid and len(cands) > 1:
                adj_weights.append(max(0.05, w * 0.12))
            else:
                adj_weights.append(max(0.1, w))

        chosen = rnd.choices(hids, weights=adj_weights, k=1)[0]
        picked[slot] = chosen
        used.add(chosen)

    return picked
