from __future__ import annotations

from dataclasses import dataclass, field

from src.database.db import DatabaseManager
from src.models.domain import Hero, PlayerHeroStat

# Компактные кураторские наборы тегов Dota 2 для оценки баланса драфта (0 затрат API)
# Фронтлайн / инициация
FRONTLINE_HERO_IDS: set[int] = {
    2, 7, 14, 16, 18, 19, 28, 29, 38, 42, 49, 51, 54, 57, 59, 60, 69, 71, 73,
    77, 78, 81, 83, 85, 96, 97, 98, 99, 100, 102, 103, 104, 107, 108, 120, 129, 135, 136, 137,
}
# Надёжный контроль / станы / хекс / сайленс
CONTROL_HERO_IDS: set[int] = {
    2, 3, 5, 7, 13, 14, 16, 18, 19, 20, 23, 25, 26, 27, 28, 29, 31, 33, 37,
    38, 41, 42, 49, 50, 51, 52, 57, 60, 64, 68, 69, 71, 74, 75, 78, 79, 81,
    83, 84, 86, 87, 88, 90, 96, 97, 100, 101, 103, 104, 105, 107, 108, 110,
    112, 114, 119, 120, 121, 126, 128, 129, 131, 135, 136, 137, 138, 145,
}
# Давление на вышки / пуш / снос объектов
PUSH_HERO_IDS: set[int] = {
    6, 8, 10, 11, 12, 15, 18, 19, 25, 27, 33, 38, 42, 43, 45, 46, 48, 49,
    52, 53, 54, 56, 61, 63, 64, 66, 70, 72, 76, 77, 80, 81, 82, 89, 92, 95,
    109, 114, 138,
}
# Сейв / хил / сильный тимфайт
SAVE_TEAMFIGHT_HERO_IDS: set[int] = {
    3, 5, 7, 16, 20, 29, 30, 31, 33, 37, 50, 55, 57, 66, 68, 79, 83, 84,
    85, 86, 87, 90, 91, 97, 102, 110, 111, 112, 119, 121, 128, 129, 131, 135,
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
    meta_wr: float | None
    meta_tier: str
    meta_rating: int | None
    good_against: list[DraftCounterTarget] = field(default_factory=list)
    has_matchup_data: bool = False


@dataclass
class DraftEvaluation:
    score: int              # 0..100
    verdict_label: str      # ХОРОШИЙ ДРАФТ / НОРМАЛЬНЫЙ ДРАФТ / ПЛОХОЙ ДРАФТ
    verdict_level: str      # good | normal | bad
    summary: str            # Краткое 1–2 предложения объяснения
    players_score: int      # 0..100 (личные пулы команды — главный вес)
    synergy_score: int      # 0..100 (синергия 5 героев + баланс композиции — главный вес)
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
    - В БОЛЬШЕЙ мере (~75%): личная статистика игроков на этих героях (35%) +
      внутренняя синергия 5 героев по STRATZ with (25%) + баланс композиции (15%).
    - В МЕНЬШЕЙ мере (~25%): сила героев в текущей мете (7k+ role meta / general meta WR).
    Также подбирает 3–5 вражеских героев, против которых хорош каждый из наших героев (без объяснений).
    """
    heroes_by_id = {h.hero_id: h for h in db.get_heroes()}
    picked_ids = [s.hero.hero_id for s in slots]
    picked_set = set(picked_ids)

    # 1. Подгружаем кэшированные синергии/контрпики (with/vs)
    matchups = db.get_hero_matchups(picked_ids, bracket_basic=bracket_basic)
    missing_mu = [hid for hid in picked_ids if hid not in matchups]

    # 2. Подгружаем мету (приоритет: 7k+ по ролям -> фоллбэк: общая мета)
    role_meta = db.get_overview_role_meta(game_mode=game_mode, limit_per_role=120)
    if not any(role_meta.values()) and game_mode != "ALL_PICK_RANKED":
        role_meta = db.get_overview_role_meta(game_mode="ALL_PICK_RANKED", limit_per_role=120)

    role_meta_lookup: dict[tuple[int, str], object] = {}
    for pos_id, entries in role_meta.items():
        for e in entries:
            role_meta_lookup[(e.hero_id, pos_id)] = e

    gen_meta = {m.hero_id: m for m in db.get_meta_stats(game_mode=game_mode, bracket_id="ALL", position_id="ALL")}
    if not gen_meta and game_mode != "ALL_PICK_RANKED":
        gen_meta = {m.hero_id: m for m in db.get_meta_stats(game_mode="ALL_PICK_RANKED", bracket_id="ALL", position_id="ALL")}

    # 3. Личная статистика игроков + отчёты по каждому слоту + 5 контрпиков (good_against)
    pros: list[str] = []
    cons: list[str] = []
    meta_notes: list[str] = []
    pick_reports: list[DraftPickReport] = []

    personal_points: list[float] = []
    meta_points: list[float] = []
    comfort_hits: list[str] = []
    comfort_risks: list[str] = []
    strong_meta_heroes: list[str] = []
    weak_meta_heroes: list[str] = []

    for s in slots:
        hid = s.hero.hero_id
        pos_id = f"POSITION_{s.slot}"

        # Личная статистика игрока на герое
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

        # Оценка комфорта слота (0..100)
        if p_matches >= 15 and p_wr is not None:
            pts = 58.0 + (p_wr - 50.0) * 2.2 + min(12.0, (p_matches - 10) * 0.25) + max(-8.0, min(10.0, (p_imp or 0.0) * 0.6))
            if p_wr >= 53.0:
                comfort_hits.append(f"{s.player_name} на {s.hero.label} ({p_wr:.0f}% WR за {p_matches} игр)")
            elif p_wr < 45.0:
                comfort_risks.append(f"{s.player_name} на {s.hero.label} (низкий личный WR {p_wr:.0f}% за {p_matches} игр)")
        elif p_matches >= 5 and p_wr is not None:
            pts = 52.0 + (p_wr - 50.0) * 1.6 + max(-6.0, min(8.0, (p_imp or 0.0) * 0.4))
            if p_wr >= 58.0:
                comfort_hits.append(f"{s.player_name} уверенно играет на {s.hero.label} ({p_wr:.0f}% за {p_matches} игр)")
            elif p_wr < 42.0:
                comfort_risks.append(f"{s.player_name} на {s.hero.label} ({p_wr:.0f}% WR за {p_matches} игр)")
        elif p_matches >= 1 and p_wr is not None:
            pts = 44.0 + (p_wr - 50.0) * 0.4
            comfort_risks.append(f"{s.player_name} мало наиграл на {s.hero.label} (всего {p_matches} игр)")
        else:
            pts = 34.0
            comfort_risks.append(f"{s.player_name} не имеет опыта на {s.hero.label} в базе (0 игр)")
        personal_points.append(max(10.0, min(100.0, pts)))

        # Оценка силы героя в текущей мете (второстепенный вес!)
        rm = role_meta_lookup.get((hid, pos_id))
        gm = gen_meta.get(hid)
        m_wr: float | None = None
        m_tier = ""
        m_rating: int | None = None
        if rm is not None:
            m_wr = float(getattr(rm, "win_rate", 50.0))
            m_tier = str(getattr(rm, "tier", ""))
            m_rating = int(getattr(rm, "rating", 50))
            m_pts = float(m_rating)
            if m_tier in ("S", "A") or m_wr >= 52.5:
                strong_meta_heroes.append(f"{s.hero.label} ({m_tier or 'топ'}, {m_wr:.1f}%)")
            elif m_wr < 47.5:
                weak_meta_heroes.append(f"{s.hero.label} ({m_wr:.1f}%)")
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

        # Против каких 3–5 вражеских героев хорош данный герой (из STRATZ vs)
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
                meta_wr=m_wr,
                meta_tier=m_tier,
                meta_rating=m_rating,
                good_against=good_vs,
                has_matchup_data=bool(mu),
            )
        )

    players_score = int(round(sum(personal_points) / max(1, len(personal_points))))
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
        avg_pair_syn = 0.0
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

    # Разнообразие основных атрибутов
    attrs = [s.hero.primary_attr for s in slots if s.hero.primary_attr]
    if attrs:
        max_attr_cnt = max(attrs.count(a) for a in set(attrs))
        if max_attr_cnt >= 4:
            comp_score -= 8.0
            cons.append("Перекос по основному атрибуту (4+ героя одного типа) — сопернику проще собраться в контр-артефакты.")

    comp_score = max(10.0, min(100.0, comp_score))
    synergy_score = int(round(pair_score * 0.62 + comp_score * 0.38))

    # 6. Формируем человекочитаемые плюсы/минусы (сначала НАШИ герои/игроки, потом МЕТА)
    if comfort_hits:
        pros.insert(0, "Сигнатурные/комфортные герои команды: " + "; ".join(comfort_hits[:3]) + ".")
    if pair_synergies:
        best_pairs = sorted([x for x in pair_synergies if x[2] >= 0.8], key=lambda x: x[2], reverse=True)[:2]
        worst_pairs = sorted([x for x in pair_synergies if x[2] <= -1.0], key=lambda x: x[2])[:2]
        if best_pairs:
            p_txt = ", ".join(f"{a} + {b} ({val:+.1f}%)" for a, b, val in best_pairs)
            pros.append(f"Хорошая синергия связок по данным 7k+: {p_txt}.")
        if worst_pairs:
            w_txt = ", ".join(f"{a} + {b} ({val:+.1f}%)" for a, b, val in worst_pairs)
            cons.append(f"Антисинергия внутри пика: {w_txt}.")
    if comfort_risks:
        cons.insert(0, "Риск по личному пулу: " + "; ".join(comfort_risks[:2]) + ".")

    if strong_meta_heroes:
        meta_notes.append("В текущей мете сильны: " + ", ".join(strong_meta_heroes[:4]) + ".")
    if weak_meta_heroes:
        meta_notes.append("Проседают в текущей мете: " + ", ".join(weak_meta_heroes[:3]) + ".")
    if not meta_notes:
        meta_notes.append("По текущей мете пик сбалансированный (без явных перекосов).")

    # 7. Итоговый взвешенный балл:
    # 35% личный пул игроков + 40% синергия/композиция НАШИХ героев (= 75% наши герои!) + 25% мета патча
    total_score = int(round(players_score * 0.35 + synergy_score * 0.40 + meta_score * 0.25))
    if len(picked_set) < len(picked_ids):
        total_score = min(total_score, 35)
    total_score = max(5, min(100, total_score))

    if total_score >= 68:
        verdict_label = "ХОРОШИЙ ДРАФТ"
        verdict_level = "good"
        summary = (
            f"Сильный командный пик ({total_score}/100): главная опора — комфортные герои игроков и "
            f"удачное сочетание ролей (баланс/синергия {synergy_score}/100). "
            f"Фактор меты ({meta_score}/100) дополнительно поддерживает темп."
        )
    elif total_score >= 50:
        verdict_label = "НОРМАЛЬНЫЙ ДРАФТ"
        verdict_level = "normal"
        summary = (
            f"Рабочий, играбельный драфт ({total_score}/100): пик держится за счёт базового баланса "
            f"(синергия {synergy_score}/100, личный пул {players_score}/100), но есть уязвимые места — "
            f"обратите внимание на риски ниже."
        )
    else:
        verdict_label = "ПЛОХОЙ ДРАФТ"
        verdict_level = "bad"
        summary = (
            f"Рискованный пик ({total_score}/100): проседают ключевые командные факторы "
            f"(личный пул {players_score}/100, синергия и баланс {synergy_score}/100). "
            f"Лучше заменить 1–2 слабых слота на более комфортных героев с контролем/пушем."
        )

    return DraftEvaluation(
        score=total_score,
        verdict_label=verdict_label,
        verdict_level=verdict_level,
        summary=summary,
        players_score=players_score,
        synergy_score=synergy_score,
        meta_score=meta_score,
        pros=pros,
        cons=cons,
        meta_notes=meta_notes,
        pick_reports=pick_reports,
        missing_matchup_heroes=missing_mu,
    )
