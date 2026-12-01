from __future__ import annotations

from dataclasses import dataclass, field

from src.database.db import DatabaseManager
from src.models.domain import Hero, PlayerHeroStat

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
    "POSITION_1": "Керри (Pos 1)",
    "POSITION_2": "Мид (Pos 2)",
    "POSITION_3": "Оффлейн (Pos 3)",
    "POSITION_4": "Саппорт (Pos 4)",
    "POSITION_5": "Хард-саппорт (Pos 5)",
}

POS_SHORT_RU: dict[str, str] = {
    "POSITION_1": "Керри",
    "POSITION_2": "Мид",
    "POSITION_3": "Оффлейн",
    "POSITION_4": "Pos 4",
    "POSITION_5": "Pos 5",
}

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
    personal_tier: str = "bad"        # good (150+) | normal (50..150) | bad (<50)
    role_fit_status: str = "good"     # good (>=10%) | terrible (<10%) | unknown
    role_share_pct: float | None = None
    main_role_name: str = ""
    meta_wr: float | None = None
    meta_tier: str = ""
    meta_rating: int | None = None
    good_against: list[DraftCounterTarget] = field(default_factory=list)
    has_matchup_data: bool = False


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
    cons: list[str] = field(default_factory=list)
    meta_notes: list[str] = field(default_factory=list)
    pick_reports: list[DraftPickReport] = field(default_factory=list)
    missing_matchup_heroes: list[int] = field(default_factory=list)


def evaluate_team_draft(
    db: DatabaseManager,
    slots: list[DraftSlotInput],
    game_mode: str = "ALL_PICK_RANKED",
    bracket_basic: str = "DIVINE_IMMORTAL",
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

    # 1. Подгружаем кэшированные синергии/контрпики (with/vs)
    matchups = db.get_hero_matchups(picked_ids, bracket_basic=bracket_basic)
    missing_mu = [hid for hid in picked_ids if hid not in matchups]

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

        # --- A. Личная статистика игрока (ЖЁСТКАЯ ШКАЛА: <50 плохо / 50–150 норм / 150+ хорошо) ---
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

        if p_matches >= 150 and p_wr is not None:
            p_tier = "good"
            # 150+ игр = ХОРОШО (база 84, корректируется винрейтом и IMP)
            pts = 84.0 + (p_wr - 50.0) * 1.4 + max(-6.0, min(8.0, (p_imp or 0.0) * 0.45))
            pts = max(64.0, min(100.0, pts))
            if p_wr >= 49.0:
                signature_hits.append(f"{s.player_name} на {s.hero.label} ({p_matches} игр, WR {p_wr:.0f}%)")
            else:
                low_wr_risks.append(f"{s.player_name} на {s.hero.label} ({p_matches} игр, но низкий WR {p_wr:.0f}%)")
        elif p_matches >= 50 and p_wr is not None:
            p_tier = "normal"
            # 50–150 игр = НОРМАЛЬНО (база 62, корректируется винрейтом и IMP)
            pts = 62.0 + (p_wr - 50.0) * 1.3 + max(-6.0, min(7.0, (p_imp or 0.0) * 0.35))
            pts = max(46.0, min(76.0, pts))
            if p_wr < 45.0:
                low_wr_risks.append(f"{s.player_name} на {s.hero.label} (WR {p_wr:.0f}% за {p_matches} игр)")
        else:
            p_tier = "bad"
            # <50 игр = ПЛОХО! Чем меньше игр, тем жестче штраф
            if p_matches == 0:
                pts = 10.0
                weak_pool_risks.append(f"{s.player_name} на {s.hero.label} (0 игр — нет опыта)")
            else:
                wr_adj = ((p_wr or 50.0) - 50.0) * 0.35
                pts = 16.0 + (p_matches / 50.0) * 24.0 + wr_adj
                pts = max(12.0, min(44.0, pts))
                weak_pool_risks.append(f"{s.player_name} на {s.hero.label} (мало опыта: {p_matches} игр из 50+)")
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
                if rec and int(rec.get("match_count") or 0) >= 30:
                    syn_vals.append(float(rec.get("synergy") or 0.0))
            mu2 = matchups.get(h2.hero_id)
            if mu2:
                rec = next((x for x in mu2.get("with") or [] if x.get("hero_id") == h1.hero_id), None)
                if rec and int(rec.get("match_count") or 0) >= 30:
                    syn_vals.append(float(rec.get("synergy") or 0.0))
            if syn_vals:
                avg_s = round(sum(syn_vals) / len(syn_vals), 2)
                pair_synergies.append((h1.label, h2.label, avg_s))

    if pair_synergies:
        avg_pair_syn = sum(x[2] for x in pair_synergies) / len(pair_synergies)
        pair_score = max(15.0, min(100.0, 56.0 + avg_pair_syn * 12.0))
    else:
        pair_score = 54.0

    # 5. Баланс композиции (фронлайн, контроль, пуш, тимфайт, атрибуты, дубликаты)
    comp_score = 55.0
    if len(picked_set) < len(picked_ids):
        comp_score -= 35.0
        cons.append("В драфте выбраны одинаковые герои — проверьте 5 слотов.")

    n_front = sum(1 for h in picked_ids if h in FRONTLINE_HERO_IDS)
    n_ctrl = sum(1 for h in picked_ids if h in CONTROL_HERO_IDS)
    n_push = sum(1 for h in picked_ids if h in PUSH_HERO_IDS)
    n_save = sum(1 for h in picked_ids if h in SAVE_TEAMFIGHT_HERO_IDS)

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

    if n_push >= 2:
        comp_score += 11.0
        pros.append(f"Хороший потенциал давления на вышки и объекты ({n_push} пуш-героя) — проще закрывать игру.")
    elif n_push == 1:
        comp_score += 4.0
    else:
        comp_score -= 11.0
        cons.append("Слабый урон по вышкам — даже выиграв драки, будет сложно заходить на хайграунд.")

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

    # 6. Формируем человекочитаемые плюсы/минусы (приоритет: Позиции -> Личный пул -> Синергия -> Мета)
    if signature_hits:
        pros.insert(0, "Высокий опыт на героях: " + "; ".join(signature_hits[:3]) + ".")
    if role_fit_score >= 82 and terrible_role_count == 0:
        pros.append("Все 5 героев стоят на своих профильных позициях — нет просадок по ролям.")

    if pair_synergies:
        best_pairs = sorted([x for x in pair_synergies if x[2] >= 0.8], key=lambda x: x[2], reverse=True)[:2]
        worst_pairs = sorted([x for x in pair_synergies if x[2] <= -1.0], key=lambda x: x[2])[:2]
        if best_pairs:
            p_txt = ", ".join(f"{a} + {b} ({val:+.1f}%)" for a, b, val in best_pairs)
            pros.append(f"Хорошая синергия связок: {p_txt}.")
        if worst_pairs:
            w_txt = ", ".join(f"{a} + {b} ({val:+.1f}%)" for a, b, val in worst_pairs)
            cons.append(f"Антисинергия внутри пика: {w_txt}.")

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

    # 7. Итоговый взвешенный балл:
    # 35% личный опыт + 25% соответствие позициям + 25% синергия/баланс (= 85% наши герои!) + 15% мета
    # Если ХОТЯ БЫ ОДИН герой не на своей позиции (<10% игр на роли), накладывается сильный прямой штраф!
    if terrible_role_count >= 1:
        role_fit_score = max(10, role_fit_score - (14 * terrible_role_count + 6 * extreme_offrole_count))

    base_score = players_score * 0.35 + role_fit_score * 0.25 + synergy_score * 0.25 + meta_score * 0.15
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
                f"(личный пул {players_score}/100 при пороге 50+ / 150+ игр) или сломан баланс ({synergy_score}/100)."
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
        cons=cons,
        meta_notes=meta_notes,
        pick_reports=pick_reports,
        missing_matchup_heroes=missing_mu,
    )
