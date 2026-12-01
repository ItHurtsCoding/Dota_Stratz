from __future__ import annotations

"""
Data Science модуль проверки статистических гипотез (A/B и причин поражений команды):
  - Точный тест Фишера (scipy.stats.fisher_exact) для бинарных факторов 2x2 + Effect Size (Delta WR%, Odds Ratio)
  - U-тест Манна-Уитни (scipy.stats.mannwhitneyu) для непрерывных метрик (Победы vs Поражения) + Rank-Biserial r
  - Поправка на множественные сравнения Бенджамини-Хохберга (Benjamini-Hochberg FDR -> q-value)

Позволяет отличить реальные системные ошибки 5-стака от статистического шума на малой выборке.
"""

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from scipy.stats import fisher_exact, mannwhitneyu

from src.models.domain import TeamMatch


@dataclass
class HypothesisTestRow:
    factor_name: str
    test_type: str               # "Fisher Exact" | "Mann–Whitney U"
    group_a_label: str           # Напр. "18% WR (11 игр)" или "мед. +2.4k"
    group_b_label: str           # Напр. "64% WR (28 игр)" или "мед. -1.8k"
    effect_value: float          # Delta WR (п.п.) для Fisher, или rank-biserial r (-1..1) для Mann-Whitney
    effect_label: str            # Напр. "-46% к WR" или "r = +0.62"
    p_value: float
    q_value: float               # Benjamini-Hochberg FDR adjusted p-value
    status: str                  # "significant" (q < 0.05) | "nominal" (p < 0.05) | "noise" (p >= 0.05)
    verdict_text: str            # Человекочитаемый вывод
    sample_size: int


@dataclass
class TeamHypothesisReport:
    sample_matches: int
    wins: int
    losses: int
    rows: list[HypothesisTestRow] = field(default_factory=list)
    significant_count: int = 0
    nominal_count: int = 0
    headline: str = ""


def benjamini_hochberg_fdr(p_values: list[float]) -> list[float]:
    """
    Классическая процедура Бенджамини-Хохберга (FDR) для коррекции p-value
    при одновременной проверке m гипотез:
        q_(i) = min(1, min_{j >= i} (m / j) * p_(j))
    """
    m = len(p_values)
    if m == 0:
        return []
    p_arr = np.asarray(p_values, dtype=float)
    p_arr = np.where(np.isfinite(p_arr), np.clip(p_arr, 0.0, 1.0), 1.0)
    order = np.argsort(p_arr)
    sorted_p = p_arr[order]
    ranks = np.arange(1, m + 1, dtype=float)
    raw_q = sorted_p * (m / ranks)
    # Обеспечиваем монотонность справа налево
    monotone_q = np.minimum.accumulate(raw_q[::-1])[::-1]
    monotone_q = np.clip(monotone_q, 0.0, 1.0)
    out = np.empty(m, dtype=float)
    out[order] = monotone_q
    return [float(x) for x in out]


def _fmt_k(val: float) -> str:
    sign = "+" if val > 0 else ""
    if abs(val) >= 1000:
        return f"{sign}{val / 1000.0:.1f}k"
    return f"{sign}{int(round(val))}"


def run_team_hypothesis_tests(matches: list[TeamMatch]) -> TeamHypothesisReport:
    """
    Проводит серию статистических тестов по истории матчей команды:
      1) Бинарные факторы (Fisher Exact 2x2): линии, драфт, темп, фид, вышки, 5-стак, длительность, сторона.
      2) Непрерывные метрики (Mann-Whitney U): NW@10m, Tower Damage, avg IMP, макс. смерти, длительность.
      3) Поправка Бенджамини-Хохберга (q-value) на всё семейство проверенных гипотез.
    """
    n_total = len(matches)
    wins = sum(1 for m in matches if m.is_victory)
    losses = n_total - wins
    if n_total < 4 or wins == 0 or losses == 0:
        return TeamHypothesisReport(
            sample_matches=n_total,
            wins=wins,
            losses=losses,
            headline="Недостаточно матчей (нужно минимум 4 игры с победами и поражениями) для проверки гипотез.",
        )

    # Предрасчёт удобных признаков по каждому матчу
    feats: list[dict] = []
    for m in matches:
        nw = m.nw_leads or []
        nw_10 = nw[10] if len(nw) > 10 else (m.nw_lead_10m or 0)
        nw_25 = nw[25] if len(nw) > 25 else (nw[-1] if nw else 0)
        mid_delta = (nw_25 - nw_10) if len(nw) > 12 else None

        all_p = m.all_players if m.all_players else m.players
        allies = [p for p in all_p if p.is_radiant == m.team_is_radiant]
        our_stack = [p for p in allies if p.is_our_stack] or m.players
        team_td = sum(p.tower_damage for p in allies)
        max_deaths = max((p.deaths for p in our_stack), default=0)
        lanes = (m.top_lane, m.mid_lane, m.bot_lane)
        lanes_lost = sum(1 for x in lanes if x in ("LOSS", "STOMPED"))
        known_lanes = sum(1 for x in lanes if x and x != "UNKNOWN")

        feats.append(
            {
                "win": bool(m.is_victory),
                "mid_lost": m.mid_lane in ("LOSS", "STOMPED") if m.mid_lane and m.mid_lane != "UNKNOWN" else None,
                "top_lost": m.top_lane in ("LOSS", "STOMPED") if m.top_lane and m.top_lane != "UNKNOWN" else None,
                "bot_lost": m.bot_lane in ("LOSS", "STOMPED") if m.bot_lane and m.bot_lane != "UNKNOWN" else None,
                "two_lanes_lost": (lanes_lost >= 2) if known_lanes >= 2 else None,
                "weak_draft": (m.draft_wr_pct < 46.0) if m.draft_wr_pct is not None else None,
                "nw10_behind": (nw_10 <= -2000) if (nw or m.nw_lead_10m is not None) else None,
                "midgame_drop": (mid_delta <= -3000) if mid_delta is not None else None,
                "low_tower_dmg": (team_td < 10000) if allies else None,
                "high_deaths": (max_deaths >= 10) if our_stack else None,
                "five_stack": len(m.players) >= 5,
                "long_game": (m.duration_seconds // 60) >= 45,
                "is_radiant": bool(m.team_is_radiant),
                # Непрерывные метрики
                "nw_10_val": float(nw_10) if (nw or m.nw_lead_10m is not None) else None,
                "team_td_val": float(team_td) if allies else None,
                "avg_imp_val": float(m.avg_imp),
                "dur_min_val": float(m.duration_seconds / 60.0),
                "max_deaths_val": float(max_deaths) if our_stack else None,
            }
        )

    raw_rows: list[dict] = []

    # --- 1. Бинарные факторы: Fisher Exact Test ---
    binary_specs: list[tuple[str, str]] = [
        ("Проигрыш Mid-линии", "mid_lost"),
        ("Проигрыш Top-линии", "top_lost"),
        ("Проигрыш Bot-линии", "bot_lost"),
        ("Проиграно >=2 линий", "two_lanes_lost"),
        ("Слабый пик (Draft < 46%)", "weak_draft"),
        ("Отставание к 10м (NW <= -2k)", "nw10_behind"),
        ("Провал мидгейма (dNW <= -3k)", "midgame_drop"),
        ("Мало урона по вышкам (< 10k)", "low_tower_dmg"),
        ("Фид игрока стака (>=10 смертей)", "high_deaths"),
        ("Игра полным 5-стаком", "five_stack"),
        ("Длинная игра (>=45 мин)", "long_game"),
        ("Сторона Сил Света (Radiant)", "is_radiant"),
    ]

    for label, key in binary_specs:
        valid = [f for f in feats if f[key] is not None]
        g1 = [f for f in valid if f[key] is True]
        g0 = [f for f in valid if f[key] is False]
        if len(g1) < 2 or len(g0) < 2:
            continue
        w1 = sum(1 for f in g1 if f["win"])
        l1 = len(g1) - w1
        w0 = sum(1 for f in g0 if f["win"])
        l0 = len(g0) - w0
        wr1 = (w1 / len(g1)) * 100.0
        wr0 = (w0 / len(g0)) * 100.0
        delta_wr = wr1 - wr0
        _odds, p_val = fisher_exact([[w1, l1], [w0, l0]], alternative="two-sided")
        raw_rows.append(
            {
                "factor_name": label,
                "test_type": "Fisher Exact",
                "group_a_label": f"{wr1:.0f}% WR ({len(g1)} игр)",
                "group_b_label": f"{wr0:.0f}% WR ({len(g0)} игр)",
                "effect_value": round(delta_wr, 1),
                "effect_label": f"{delta_wr:+.0f}% к WR",
                "p_value": float(p_val),
                "sample_size": len(valid),
            }
        )

    # --- 2. Непрерывные метрики: Mann-Whitney U Test ---
    cont_specs: list[tuple[str, str, Callable[[float], str]]] = [
        ("Нетворс на 10-й минуте (NW@10м)", "nw_10_val", _fmt_k),
        ("Командный урон по вышкам", "team_td_val", lambda v: f"{v / 1000.0:.1f}k"),
        ("Средний IMP команды", "avg_imp_val", lambda v: f"{v:+.1f}"),
        ("Макс. смертей у игрока стака", "max_deaths_val", lambda v: f"{v:.0f} см."),
        ("Длительность матча (мин)", "dur_min_val", lambda v: f"{v:.0f}м"),
    ]
    for label, key, fmt in cont_specs:
        v_win = [f[key] for f in feats if f["win"] and f[key] is not None]
        v_loss = [f[key] for f in feats if (not f["win"]) and f[key] is not None]
        if len(v_win) < 3 or len(v_loss) < 3:
            continue
        if len(set(v_win + v_loss)) < 2:
            p_val = 1.0
            r_rb = 0.0
        else:
            res = mannwhitneyu(v_win, v_loss, alternative="two-sided")
            u_stat = float(res.statistic)
            p_val = float(res.pvalue) if np.isfinite(res.pvalue) else 1.0
            # Rank-biserial correlation r in [-1, 1]: >0 означает выше в победах, <0 — выше в поражениях
            r_rb = (2.0 * u_stat) / (len(v_win) * len(v_loss)) - 1.0
        med_w = float(np.median(v_win))
        med_l = float(np.median(v_loss))
        raw_rows.append(
            {
                "factor_name": label,
                "test_type": "Mann–Whitney U",
                "group_a_label": f"Поб: {fmt(med_w)}",
                "group_b_label": f"Пор: {fmt(med_l)}",
                "effect_value": round(r_rb, 2),
                "effect_label": f"r = {r_rb:+.2f}",
                "p_value": p_val,
                "sample_size": len(v_win) + len(v_loss),
            }
        )

    if not raw_rows:
        return TeamHypothesisReport(
            sample_matches=n_total,
            wins=wins,
            losses=losses,
            headline="Недостаточно контрастных факторов в выборке для расчёта p-value.",
        )

    q_vals = benjamini_hochberg_fdr([r["p_value"] for r in raw_rows])
    rows: list[HypothesisTestRow] = []
    for r, q in zip(raw_rows, q_vals):
        p = r["p_value"]
        if q < 0.05:
            status = "significant"
            verdict = "Статистически значимо (FDR)"
        elif p < 0.05:
            status = "nominal"
            verdict = "Сильный тренд (p < 0.05)"
        else:
            status = "noise"
            verdict = "Шум / мало матчей"
        rows.append(
            HypothesisTestRow(
                factor_name=r["factor_name"],
                test_type=r["test_type"],
                group_a_label=r["group_a_label"],
                group_b_label=r["group_b_label"],
                effect_value=r["effect_value"],
                effect_label=r["effect_label"],
                p_value=p,
                q_value=q,
                status=status,
                verdict_text=verdict,
                sample_size=r["sample_size"],
            )
        )

    rows.sort(key=lambda x: (x.q_value, x.p_value))
    sig_cnt = sum(1 for x in rows if x.status == "significant")
    nom_cnt = sum(1 for x in rows if x.status == "nominal")

    top = rows[0]
    if sig_cnt > 0:
        headline = (
            f"Доказанных системных факторов (FDR q < 0.05): {sig_cnt} из {len(rows)}. "
            f"Сильнейший: «{top.factor_name}» ({top.effect_label}, p = {top.p_value:.3f}, q = {top.q_value:.3f})."
        )
    elif nom_cnt > 0:
        headline = (
            f"Заметных трендов (p < 0.05): {nom_cnt} (пока без прохождения строгой FDR на {n_total} играх). "
            f"Лидер: «{top.factor_name}» ({top.effect_label}, p = {top.p_value:.3f})."
        )
    else:
        headline = (
            f"На выборке из {n_total} игр ни один фактор пока не прошёл порог p < 0.05 — "
            "нужно больше матчей, чтобы отделить системные ошибки от шума."
        )

    return TeamHypothesisReport(
        sample_matches=n_total,
        wins=wins,
        losses=losses,
        rows=rows,
        significant_count=sig_cnt,
        nominal_count=nom_cnt,
        headline=headline,
    )
