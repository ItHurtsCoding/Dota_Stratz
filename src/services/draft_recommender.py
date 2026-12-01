from __future__ import annotations

"""
Data Science RecSys-модуль рекомендации пика в свободный/выбранный слот Draft Simulator 9000:
  - Empirical Bayes (Beta-Binomial shrinkage) для личного скилла игрока на герое
  - Гибридная матричная факторизация (Truncated SVD через numpy.linalg.svd) по матрице
    синергий/контрпиков STRATZ (with/vs) + 10-мерному контентному профилю всех 127 героев
  - Косинусное сходство в латентном SVD-пространстве + прямые MatchUp-сигналы (with/vs)
  - Многокритериальное ранжирование с автозакрытием проседающей стадии игры, контроля,
    фронтлайна, Tower Damage и потенциала Рошана (строго по позициям >=10% role share).
"""

import math
from dataclasses import dataclass, field

import numpy as np

from src.database.db import DatabaseManager
from src.models.domain import Hero, PlayerHeroStat
from src.services.draft_analyzer import (
    CONTROL_HERO_IDS,
    FALLBACK_MAIN_POS,
    FRONTLINE_HERO_IDS,
    POS_SHORT_RU,
    SAVE_TEAMFIGHT_HERO_IDS,
)
from src.services.hero_profiles import (
    MINUS_ARMOR_ROSHAN_IDS,
    STAGE_SLOT_WEIGHTS,
    STAGE_SPECS,
    get_hero_push_tier,
    get_hero_roshan_tier,
    get_hero_stage_curve,
)


@dataclass
class PickRecommendation:
    hero_id: int
    hero_name: str
    hero_internal_name: str
    total_score: int               # 0..100 (итоговый RecSys балл)
    personal_score: int            # 0..100 (Байесовский личный скилл)
    matchup_score: int             # 0..100 (Синергия + Контрпик + SVD Cosine)
    gap_fill_score: int            # 0..100 (Закрытие дыр: стадии, контроль, пуш, Рошан)
    meta_score: int                # 0..100 (Immortal мета позиции)
    personal_matches: int
    raw_personal_wr: float | None
    bayesian_wr: float | None      # Сглаженный WR (Empirical Bayes)
    ally_synergy_avg: float | None # Средняя прямая синергия с союзниками (%)
    enemy_counter_avg: float | None # Средний прямой перевес против врагов (%)
    svd_affinity: float            # Косинусное сходство в SVD-пространстве (-1..1)
    meta_tier: str
    meta_wr: float | None
    reasons: list[str] = field(default_factory=list)


@dataclass
class DraftRecommendationReport:
    target_slot: int
    target_role_name: str
    player_name: str
    has_personal_pool: bool
    svd_rank: int
    matchup_coverage: int          # Сколько героев из БД участвовали в SVD-матрице взаимодействий
    weakest_stage_label: str       # Какую стадию текущего драфта пытаемся закрыть
    recommendations: list[PickRecommendation] = field(default_factory=list)


def bayesian_personal_wr(wins: int, matches: int, prior_m: float = 15.0, prior_wr: float = 0.50) -> float:
    """Empirical Bayes (Beta-Binomial) сглаживание личного WR: стягивает малые выборки к 50%."""
    if matches <= 0:
        return prior_wr * 100.0
    return ((wins + prior_m * prior_wr) / (matches + prior_m)) * 100.0


def _build_hybrid_svd_embeddings(
    hero_ids: list[int],
    all_matchups: dict[int, dict],
    n_components: int = 12,
) -> tuple[dict[int, np.ndarray], int, int]:
    """
    Строит гибридную матрицу (127 x F):
      - Контентные признаки героя (10 столбцов: 5 стадий игры + Push + Roshan + Control + Frontline + Save)
      - Коллаборативные признаки из кэша STRATZ matchUp (with/vs профили синергий и контрпиков)
    Применяет Truncated SVD (numpy.linalg.svd) и L2-нормировку для косинусного сходства.
    """
    n = len(hero_ids)
    if n == 0:
        return {}, 0, 0
    idx_of = {hid: i for i, hid in enumerate(hero_ids)}

    # 1. Контентная часть (всегда доступна для всех 127 героев)
    content = np.zeros((n, 10), dtype=np.float64)
    for i, hid in enumerate(hero_ids):
        curve = get_hero_stage_curve(hid)
        content[i, 0:5] = [(c - 65.0) / 20.0 for c in curve]
        content[i, 5] = get_hero_push_tier(hid) / 2.0
        content[i, 6] = get_hero_roshan_tier(hid) / 3.0
        content[i, 7] = 1.0 if hid in CONTROL_HERO_IDS else 0.0
        content[i, 8] = 1.0 if hid in FRONTLINE_HERO_IDS else 0.0
        content[i, 9] = 1.0 if hid in SAVE_TEAMFIGHT_HERO_IDS else 0.0

    # 2. Коллаборативная матрица взаимодействий (with + vs из STRATZ)
    collab_with = np.zeros((n, n), dtype=np.float64)
    collab_vs = np.zeros((n, n), dtype=np.float64)
    covered = 0
    for hid, mu in all_matchups.items():
        r = idx_of.get(hid)
        if r is None or not mu:
            continue
        has_any = False
        for rec in mu.get("with") or []:
            c = idx_of.get(int(rec.get("hero_id") or 0))
            if c is not None and int(rec.get("match_count") or 0) >= 25:
                val = max(-5.0, min(5.0, float(rec.get("synergy") or 0.0))) / 3.0
                collab_with[r, c] = val
                collab_with[c, r] = val if collab_with[c, r] == 0 else (collab_with[c, r] + val) * 0.5
                has_any = True
        for rec in mu.get("vs") or []:
            c = idx_of.get(int(rec.get("hero_id") or 0))
            if c is not None and int(rec.get("match_count") or 0) >= 25:
                val = max(-6.0, min(6.0, float(rec.get("synergy") or 0.0))) / 3.5
                collab_vs[r, c] = val
                collab_vs[c, r] = -val if collab_vs[c, r] == 0 else (collab_vs[c, r] - val) * 0.5
                has_any = True
        if has_any:
            covered += 1

    # Объединяем контентную и коллаборативную матрицы (взвешиваем, чтобы контент не терялся)
    if covered >= 3:
        X = np.hstack([content * 1.15, collab_with, collab_vs])
    else:
        X = content

    # Центрирование по столбцам и Truncated SVD: X ≈ U_k * Sigma_k * V_k^T
    X_centered = X - X.mean(axis=0, keepdims=True)
    U, S, _Vt = np.linalg.svd(X_centered, full_matrices=False)
    k = max(2, min(n_components, len(S), n - 1))
    emb = U[:, :k] * S[:k]

    # L2-нормировка для быстрого косинусного сходства через dot product
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    norms = np.where(norms < 1e-9, 1.0, norms)
    emb_norm = emb / norms

    return {hid: emb_norm[i] for i, hid in enumerate(hero_ids)}, k, covered


def recommend_picks_for_slot(
    db: DatabaseManager,
    target_slot: int,
    target_account_id: int,
    target_player_name: str,
    ally_slots: dict[int, int],
    enemy_hero_ids: list[int],
    game_mode: str = "ALL_PICK_RANKED",
    bracket_basic: str = "DIVINE_IMMORTAL",
    top_k: int = 5,
) -> DraftRecommendationReport:
    """
    Рекомендует Топ-K героев на позицию target_slot (1..5), одновременно оптимизируя:
      1) Байесовский личный скилл игрока (Empirical Bayes WR + опыт)
      2) Синергию с союзниками и контрпик врагам (прямой STRATZ MatchUp + SVD Cosine Similarity)
      3) Закрытие слабых мест драфта (проседающая стадия игры, контроль, фронтлайн, пуш, Рошан)
      4) Силу в текущей Immortal-мете позиции (строго >= 10% role share)
    """
    pos_id = f"POSITION_{target_slot}"
    role_name = POS_SHORT_RU.get(pos_id, f"Pos {target_slot}")

    all_heroes = db.get_heroes()
    if not all_heroes:
        return DraftRecommendationReport(target_slot, role_name, target_player_name, False, 0, 0, "")

    heroes_by_id = {h.hero_id: h for h in all_heroes}
    hero_ids = sorted(heroes_by_id.keys())

    # Уже занятые герои (союзники из других слотов + враги)
    other_allies = {sl: hid for sl, hid in ally_slots.items() if sl != target_slot and hid > 0}
    ally_ids = list(other_allies.values())
    enemy_ids = [hid for hid in enemy_hero_ids if hid > 0]
    banned_ids = set(ally_ids) | set(enemy_ids)

    # 1. Данные Immortal-меты по позициям для строгого фильтра ролей (>=10%)
    role_meta = db.get_overview_role_meta(game_mode=game_mode, limit_per_role=200)
    if not role_meta and game_mode != "ALL_PICK_RANKED":
        role_meta = db.get_overview_role_meta(game_mode="ALL_PICK_RANKED", limit_per_role=200)

    hero_pos_entry: dict[tuple[int, str], object] = {}
    hero_tot_games: dict[int, int] = {}
    for p_id, entries in role_meta.items():
        for e in entries:
            hero_pos_entry[(e.hero_id, p_id)] = e
            hero_tot_games[e.hero_id] = hero_tot_games.get(e.hero_id, 0) + max(0, int(e.match_count or 0))
    has_role_meta = bool(hero_tot_games)

    # 2. Личная статистика целевого игрока
    p_stats: dict[int, PlayerHeroStat] = {}
    if target_account_id > 0:
        raw_p = db.get_player_hero_stats(target_account_id, game_mode=game_mode, limit=250)
        if not raw_p and game_mode != "ALL_PICK_RANKED":
            raw_p = db.get_player_hero_stats(target_account_id, game_mode="ALL_PICK_RANKED", limit=250)
        p_stats = {st.hero_id: st for st in raw_p}

    # 3. Загружаем ВСЕ кэшированные matchUp из БД для SVD-факторизации и прямых пар
    all_matchups = db.get_hero_matchups(hero_ids, bracket_basic=bracket_basic)
    embeddings, svd_rank, covered = _build_hybrid_svd_embeddings(hero_ids, all_matchups, n_components=12)

    # Строим целевые SVD-центроиды:
    # (а) центроид лучших синергистов для наших союзников; (б) центроид лучших контрпиков против врагов
    syn_targets: list[np.ndarray] = []
    for aid in ally_ids:
        mu = all_matchups.get(aid)
        if mu and mu.get("with"):
            top_w = sorted(
                [x for x in mu["with"] if int(x.get("match_count") or 0) >= 30 and float(x.get("synergy") or 0) > 0.5],
                key=lambda x: float(x.get("synergy") or 0.0),
                reverse=True,
            )[:8]
            for rec in top_w:
                v = embeddings.get(int(rec["hero_id"]))
                if v is not None:
                    syn_targets.append(v * max(0.5, float(rec.get("synergy") or 1.0)))

    ctr_targets: list[np.ndarray] = []
    for eid in enemy_ids:
        mu = all_matchups.get(eid)
        if mu and mu.get("vs"):
            # У врага отрицательный vs-synergy против героя X => герой X хорошо контрит врага!
            top_c = sorted(
                [x for x in mu["vs"] if int(x.get("match_count") or 0) >= 30 and float(x.get("synergy") or 0) < -0.5],
                key=lambda x: float(x.get("synergy") or 0.0),
            )[:8]
            for rec in top_c:
                v = embeddings.get(int(rec["hero_id"]))
                if v is not None:
                    ctr_targets.append(v * max(0.5, abs(float(rec.get("synergy") or 1.0))))

    def _centroid(vecs: list[np.ndarray]) -> np.ndarray | None:
        if not vecs:
            return None
        c = np.mean(np.stack(vecs, axis=0), axis=0)
        nm = float(np.linalg.norm(c))
        return (c / nm) if nm > 1e-9 else None

    syn_centroid = _centroid(syn_targets)
    ctr_centroid = _centroid(ctr_targets)

    # 4. Диагностика текущих дыр драфта союзников (до выбора target_slot)
    cur_ctrl = sum(1 for h in ally_ids if h in CONTROL_HERO_IDS)
    cur_front = sum(1 for h in ally_ids if h in FRONTLINE_HERO_IDS)
    cur_push = sum(get_hero_push_tier(h) for h in ally_ids)
    cur_rosh_pts = sum(get_hero_roshan_tier(h) for h in ally_ids)
    cur_has_minus_armor = any(h in MINUS_ARMOR_ROSHAN_IDS for h in ally_ids)

    # Определяем самую слабую стадию текущего драфта союзников
    weakest_stage_idx = 0
    weakest_stage_label = "Laning"
    if other_allies:
        stage_avgs: list[tuple[float, int, str]] = []
        for idx, (_sc, s_lbl, _tm) in enumerate(STAGE_SPECS):
            sw = STAGE_SLOT_WEIGHTS[idx]
            w_sum = 0.0
            w_tot = 0.0
            for sl, hid in other_allies.items():
                w = sw.get(sl, 0.2)
                w_sum += get_hero_stage_curve(hid)[idx] * w
                w_tot += w
            stage_avgs.append((w_sum / max(0.01, w_tot), idx, s_lbl))
        stage_avgs.sort(key=lambda x: x[0])
        weakest_stage_idx = stage_avgs[0][1]
        weakest_stage_label = stage_avgs[0][2]

    # Проверяем, есть ли у игрока вообще профильные герои на этой позиции
    valid_candidates: list[int] = []
    for hid in hero_ids:
        if hid in banned_ids:
            continue
        if has_role_meta:
            tot = hero_tot_games.get(hid, 0)
            entry = hero_pos_entry.get((hid, pos_id))
            mc = int(getattr(entry, "match_count", 0) or 0) if entry is not None else 0
            if tot <= 0 or mc <= 0:
                continue
            share = (mc / tot) * 100.0
            min_mc = 20 if tot >= 200 else 1
            if share < 10.0 or mc < min_mc:
                continue
        else:
            fb = FALLBACK_MAIN_POS.get(hid)
            if fb and pos_id not in fb:
                continue
        valid_candidates.append(hid)

    has_personal_on_role = any((p_stats.get(hid) is not None and p_stats[hid].match_count >= 10) for hid in valid_candidates)

    # Веса многокритериального ранжирования:
    # если у игрока есть история на роли: 32% Bayes-пул + 30% Синергия/Контрпик/SVD + 23% Закрытие дыр + 15% Мета
    # если 0 игр (как у нового/скрытого профиля): 44% Синергия/Контрпик/SVD + 34% Закрытие дыр + 22% Мета
    if has_personal_on_role:
        w_pers, w_mu, w_gap, w_meta = 0.32, 0.30, 0.23, 0.15
    else:
        w_pers, w_mu, w_gap, w_meta = 0.0, 0.38, 0.32, 0.30

    recs: list[PickRecommendation] = []
    for hid in valid_candidates:
        hero = heroes_by_id[hid]
        reasons: list[str] = []

        # --- A. Empirical Bayes личный скилл ---
        st = p_stats.get(hid)
        p_matches = int(st.match_count) if st else 0
        raw_wr = float(st.win_rate) if (st and p_matches > 0) else None
        bayes_wr = bayesian_personal_wr(st.win_count, p_matches) if (st and p_matches > 0) else None
        if st and p_matches > 0 and bayes_wr is not None:
            exp_bonus = min(32.0, math.log2(1.0 + p_matches) * 4.4)
            p_score = max(15.0, min(100.0, 38.0 + (bayes_wr - 50.0) * 4.2 + exp_bonus))
            if p_matches >= 75 and bayes_wr >= 51.0:
                reasons.append(f"Bayes WR {bayes_wr:.1f}% ({p_matches} игр)")
            elif p_matches >= 35 and bayes_wr >= 52.0:
                reasons.append(f"Надёжный пул: {bayes_wr:.1f}% ({p_matches} игр)")
        else:
            p_score = 22.0

        # --- B. Прямые MatchUp (with/vs) + SVD Cosine Similarity ---
        ally_syns: list[float] = []
        enemy_ctrs: list[float] = []
        mu_cand = all_matchups.get(hid)
        for aid in ally_ids:
            vals: list[float] = []
            if mu_cand:
                r1 = next((x for x in mu_cand.get("with") or [] if x.get("hero_id") == aid), None)
                if r1 and int(r1.get("match_count") or 0) >= 25:
                    vals.append(float(r1.get("synergy") or 0.0))
            mu_a = all_matchups.get(aid)
            if mu_a:
                r2 = next((x for x in mu_a.get("with") or [] if x.get("hero_id") == hid), None)
                if r2 and int(r2.get("match_count") or 0) >= 25:
                    vals.append(float(r2.get("synergy") or 0.0))
            if vals:
                ally_syns.append(sum(vals) / len(vals))

        for eid in enemy_ids:
            vals_vs: list[float] = []
            if mu_cand:
                r1 = next((x for x in mu_cand.get("vs") or [] if x.get("hero_id") == eid), None)
                if r1 and int(r1.get("match_count") or 0) >= 25:
                    vals_vs.append(float(r1.get("synergy") or 0.0))
            mu_e = all_matchups.get(eid)
            if mu_e:
                r2 = next((x for x in mu_e.get("vs") or [] if x.get("hero_id") == hid), None)
                if r2 and int(r2.get("match_count") or 0) >= 25:
                    vals_vs.append(-float(r2.get("synergy") or 0.0))
            if vals_vs:
                enemy_ctrs.append(sum(vals_vs) / len(vals_vs))

        ally_avg = (sum(ally_syns) / len(ally_syns)) if ally_syns else None
        enemy_avg = (sum(enemy_ctrs) / len(enemy_ctrs)) if enemy_ctrs else None

        # Косинусное сходство в SVD-пространстве
        svd_sims: list[float] = []
        e_vec = embeddings.get(hid)
        if e_vec is not None:
            if syn_centroid is not None:
                svd_sims.append(float(np.dot(e_vec, syn_centroid)))
            if ctr_centroid is not None:
                svd_sims.append(float(np.dot(e_vec, ctr_centroid)) * 1.15)
        svd_aff = (sum(svd_sims) / len(svd_sims)) if svd_sims else 0.0

        direct_parts: list[float] = []
        if ally_avg is not None:
            direct_parts.append(max(10.0, min(100.0, 56.0 + ally_avg * 13.0)))
            if ally_avg >= 1.0:
                reasons.append(f"Синергия +{ally_avg:.1f}%")
        if enemy_avg is not None:
            direct_parts.append(max(10.0, min(100.0, 56.0 + enemy_avg * 14.0)))
            if enemy_avg >= 1.0:
                reasons.append(f"Контрпик +{enemy_avg:.1f}%")

        svd_score = max(15.0, min(98.0, 56.0 + svd_aff * 42.0))
        if direct_parts:
            direct_score = sum(direct_parts) / len(direct_parts)
            mu_score = direct_score * 0.72 + svd_score * 0.28
        else:
            mu_score = svd_score
            if svd_aff >= 0.30:
                reasons.append(f"SVD-профиль ({svd_aff:+.2f})")

        # --- C. Закрытие дыр драфта (слабая стадия, контроль, фронтлайн, пуш, Рошан) ---
        gap = 50.0
        curve = get_hero_stage_curve(hid)
        weak_stage_val = curve[weakest_stage_idx]
        if other_allies:
            if weak_stage_val >= 76:
                gap += 18.0
                reasons.append(f"Закрывает {weakest_stage_label}")
            elif weak_stage_val >= 70:
                gap += 9.0
            elif weak_stage_val <= 52:
                gap -= 12.0

        if cur_ctrl < 3 and hid in CONTROL_HERO_IDS:
            gap += 14.0
            reasons.append("+Контроль")
        if cur_front == 0 and hid in FRONTLINE_HERO_IDS:
            gap += 15.0
            reasons.append("+Фронтлайн")
        pt = get_hero_push_tier(hid)
        if cur_push < 2 and pt >= 1:
            gap += 12.0 if pt == 2 else 7.0
            reasons.append("+Tower Dmg")
        rt = get_hero_roshan_tier(hid)
        if cur_rosh_pts < 4 and (rt >= 2 or (hid in MINUS_ARMOR_ROSHAN_IDS and not cur_has_minus_armor)):
            gap += 11.0 if rt == 3 else 7.0
            reasons.append("+Рошан")
        gap = max(15.0, min(100.0, gap))

        # --- D. Сила в текущей Immortal-мете роли ---
        entry = hero_pos_entry.get((hid, pos_id))
        m_tier = str(getattr(entry, "tier", "") or "") if entry is not None else ""
        m_wr = float(getattr(entry, "win_rate", 50.0)) if entry is not None else None
        m_score = float(getattr(entry, "rating", 55) or 55) if entry is not None else 55.0
        if m_tier in ("S", "A") and not any("Тир" in r for r in reasons):
            reasons.append(f"Мета: Тир {m_tier}")

        total = int(round(w_pers * p_score + w_mu * mu_score + w_gap * gap + w_meta * m_score))
        total = max(5, min(100, total))

        recs.append(
            PickRecommendation(
                hero_id=hid,
                hero_name=hero.label,
                hero_internal_name=hero.name,
                total_score=total,
                personal_score=int(round(p_score)),
                matchup_score=int(round(mu_score)),
                gap_fill_score=int(round(gap)),
                meta_score=int(round(m_score)),
                personal_matches=p_matches,
                raw_personal_wr=raw_wr,
                bayesian_wr=round(bayes_wr, 1) if bayes_wr is not None else None,
                ally_synergy_avg=round(ally_avg, 2) if ally_avg is not None else None,
                enemy_counter_avg=round(enemy_avg, 2) if enemy_avg is not None else None,
                svd_affinity=round(svd_aff, 3),
                meta_tier=m_tier,
                meta_wr=m_wr,
                reasons=reasons[:4],
            )
        )

    recs.sort(key=lambda r: (r.total_score, r.matchup_score, r.personal_score), reverse=True)
    return DraftRecommendationReport(
        target_slot=target_slot,
        target_role_name=role_name,
        player_name=target_player_name,
        has_personal_pool=has_personal_on_role,
        svd_rank=svd_rank,
        matchup_coverage=covered,
        weakest_stage_label=weakest_stage_label,
        recommendations=recs[:top_k],
    )
