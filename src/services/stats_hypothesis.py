from __future__ import annotations

"""
Data Science модуль проверки статистических гипотез (A/B и причин поражений команды):
  - Точный тест Фишера (scipy.stats.fisher_exact) для бинарных факторов 2x2 + Effect Size (Delta WR%)
  - U-тест Манна-Уитни (scipy.stats.mannwhitneyu) для непрерывных метрик (Победы vs Поражения) + Rank-Biserial r
  - Поправка на множественные сравнения Бенджамини-Хохберга (Benjamini-Hochberg FDR -> q-value)
  - Корректное разделение линий Dota 2 с учётом стороны Radiant / Dire:
      Easy Lane (Pos 1 Carry + Pos 5 Hard Support): Bot за Radiant, Top за Dire
      Mid Lane  (Pos 2 Mid):                        Mid за обе стороны
      Hard Lane (Pos 3 Offlane + Pos 4 Soft Sup):   Top за Radiant, Bot за Dire
"""

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from scipy.stats import fisher_exact, mannwhitneyu

from src.models.domain import TeamMatch


def resolve_team_lanes(match: TeamMatch) -> tuple[str, str, str]:
    """
    Возвращает исходы линий (easy_lane, mid_lane, hard_lane) с учётом стороны команды:
      - Radiant: Easy = Bot (Pos 1+5), Mid = Mid (Pos 2), Hard = Top (Pos 3+4)
      - Dire:    Easy = Top (Pos 1+5), Mid = Mid (Pos 2), Hard = Bot (Pos 3+4)
    """
    if match.team_is_radiant:
        return match.bot_lane, match.mid_lane, match.top_lane
    return match.top_lane, match.mid_lane, match.bot_lane


@dataclass
class LaneStatsRow:
    lane_label: str          # "Easy Lane (Pos 1+5)" | "Mid Lane (Pos 2)" | "Hard Lane (Pos 3+4)"
    games: int
    lane_won: int
    lane_tied: int
    lane_lost: int
    lane_win_pct: float      # % выигранных линий (WIN / STOMPED_FOR)
    match_wr_when_won: float | None
    match_wr_when_lost: float | None


@dataclass
class HypothesisTestRow:
    factor_name: str
    test_type: str               # "Fisher Exact" | "Mann–Whitney U"
    group_a_label: str           # "9% побед (11 игр)" или "Победы: 25.3k"
    group_b_label: str           # "77% побед (13 игр)" или "Поражения: 3.8k"
    effect_value: float          # Delta WR (п.п.) для Fisher, или rank-biserial r (-1..1) для Mann-Whitney
    effect_label: str            # "-68% к WR" или "r = +0.85"
    p_value: float
    q_value: float               # Benjamini-Hochberg FDR adjusted p-value
    confidence_pct: int          # Понятная игроку шкала уверенности: round((1 - p) * 100)
    status: str                  # "significant" (q < 0.05) | "nominal" (p < 0.05) | "noise" (p >= 0.05)
    verdict_text: str            # "Доказано (FDR)" | "Сильный сигнал" | "Пока шум"
    plain_explanation: str       # Человекочитаемое объяснение простым языком
    actionable: bool = True      # True = игровой рычаг (линии/мидгейм/объекты/пик), False = пост-фактум метрика
    sample_size: int = 0


@dataclass
class TeamHypothesisReport:
    sample_matches: int
    wins: int
    losses: int
    rows: list[HypothesisTestRow] = field(default_factory=list)
    lane_summary: list[LaneStatsRow] = field(default_factory=list)
    takeaways: list[tuple[str, str, str]] = field(default_factory=list)  # (level, title, body)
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
    Проводит User-Friendly статистический анализ матчей команды:
      1) Разбор линий с учётом Radiant / Dire: Easy Lane (Pos 1+5), Mid Lane (Pos 2), Hard Lane (Pos 3+4).
      2) Бинарные факторы (Fisher Exact 2x2): Easy/Mid/Hard линии, драфт, мидгейм, вышки, фид, 5-стак, длительность.
      3) Непрерывные метрики (Mann-Whitney U): NW@10m, урон по вышкам, макс. смерти, длительность, IMP.
      4) Поправка Бенджамини-Хохберга (q-value) + готовые понятные карточки выводов (takeaways).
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

    # Предрасчёт признаков по каждому матчу (с корректными Easy / Mid / Hard линиями!)
    feats: list[dict] = []
    for m in matches:
        easy_l, mid_l, hard_l = resolve_team_lanes(m)
        nw = m.nw_leads or []
        nw_10 = nw[10] if len(nw) > 10 else (m.nw_lead_10m or 0)
        nw_25 = nw[25] if len(nw) > 25 else (nw[-1] if nw else 0)
        mid_delta = (nw_25 - nw_10) if len(nw) > 12 else None

        all_p = m.all_players if m.all_players else m.players
        allies = [p for p in all_p if p.is_radiant == m.team_is_radiant]
        our_stack = [p for p in allies if p.is_our_stack] or m.players
        team_td = sum(p.tower_damage for p in allies)
        max_deaths = max((p.deaths for p in our_stack), default=0)
        lanes = (easy_l, mid_l, hard_l)
        lanes_lost = sum(1 for x in lanes if x in ("LOSS", "STOMPED"))
        known_lanes = sum(1 for x in lanes if x and x != "UNKNOWN")

        feats.append(
            {
                "win": bool(m.is_victory),
                "easy_lane": easy_l,
                "mid_lane": mid_l,
                "hard_lane": hard_l,
                "easy_lost": easy_l in ("LOSS", "STOMPED") if easy_l and easy_l != "UNKNOWN" else None,
                "mid_lost": mid_l in ("LOSS", "STOMPED") if mid_l and mid_l != "UNKNOWN" else None,
                "hard_lost": hard_l in ("LOSS", "STOMPED") if hard_l and hard_l != "UNKNOWN" else None,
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

    # --- 0. Сводка по 3 игровым линиям: Easy Lane (Pos 1+5), Mid Lane (Pos 2), Hard Lane (Pos 3+4) ---
    lane_summary: list[LaneStatsRow] = []
    for lbl, lkey in (
        ("Easy Lane (Pos 1 + 5)", "easy_lane"),
        ("Mid Lane (Pos 2)", "mid_lane"),
        ("Hard Lane (Pos 3 + 4)", "hard_lane"),
    ):
        known = [f for f in feats if f[lkey] and f[lkey] != "UNKNOWN"]
        if not known:
            continue
        lw = [f for f in known if f[lkey] in ("WIN", "STOMP", "STOMPED_FOR")]
        lt = [f for f in known if f[lkey] == "TIE"]
        ll = [f for f in known if f[lkey] in ("LOSS", "STOMPED")]
        wr_won = round(sum(1 for f in lw if f["win"]) / len(lw) * 100.0, 0) if lw else None
        wr_lost = round(sum(1 for f in ll if f["win"]) / len(ll) * 100.0, 0) if ll else None
        lane_summary.append(
            LaneStatsRow(
                lane_label=lbl,
                games=len(known),
                lane_won=len(lw),
                lane_tied=len(lt),
                lane_lost=len(ll),
                lane_win_pct=round(len(lw) / len(known) * 100.0, 1),
                match_wr_when_won=wr_won,
                match_wr_when_lost=wr_lost,
            )
        )

    raw_rows: list[dict] = []

    # --- 1. Бинарные факторы: Fisher Exact Test (2x2) ---
    binary_specs: list[tuple[str, str, bool]] = [
        ("Проигрыш Easy Lane (Pos 1 + 5)", "easy_lost", True),
        ("Проигрыш Mid Lane (Pos 2)", "mid_lost", True),
        ("Проигрыш Hard Lane (Pos 3 + 4)", "hard_lost", True),
        ("Проиграно 2+ линии к 10-й минуте", "two_lanes_lost", True),
        ("Отставание по золоту к 10м (<= -2k)", "nw10_behind", True),
        ("Провал мидгейма (10–25м, <= -3k NW)", "midgame_drop", True),
        ("Слабый урон команды по вышкам (< 10k)", "low_tower_dmg", True),
        ("Слабый пик по STRATZ (Draft < 46%)", "weak_draft", True),
        ("Много смертей у игрока стака (10+)", "high_deaths", True),
        ("Игра полным 5-стаком (5 игроков)", "five_stack", True),
        ("Затянутая игра (45+ минут)", "long_game", True),
        ("Игра за Силы Света (Radiant)", "is_radiant", False),
    ]

    for label, key, actionable in binary_specs:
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
        plain = (
            f"Когда фактор есть: {wr1:.0f}% побед ({w1} из {len(g1)}). "
            f"Без него: {wr0:.0f}% побед ({w0} из {len(g0)}). "
            f"Сдвиг винрейта: {delta_wr:+.0f}%."
        )
        raw_rows.append(
            {
                "factor_name": label,
                "test_type": "Fisher Exact",
                "group_a_label": f"{wr1:.0f}% побед ({len(g1)} игр)",
                "group_b_label": f"{wr0:.0f}% побед ({len(g0)} игр)",
                "effect_value": round(delta_wr, 1),
                "effect_label": f"{delta_wr:+.0f}% к WR",
                "p_value": float(p_val),
                "plain_explanation": plain,
                "actionable": actionable,
                "sample_size": len(valid),
            }
        )

    # --- 2. Непрерывные метрики: Mann-Whitney U Test ---
    cont_specs: list[tuple[str, str, Callable[[float], str], bool]] = [
        ("Нетворс на 10-й минуте (NW@10м)", "nw_10_val", _fmt_k, True),
        ("Командный урон по вышкам", "team_td_val", lambda v: f"{v / 1000.0:.1f}k", True),
        ("Макс. смертей у игрока стака", "max_deaths_val", lambda v: f"{v:.0f} см.", True),
        ("Длительность матча (мин)", "dur_min_val", lambda v: f"{v:.0f}м", True),
        ("Средний IMP команды (индикатор)", "avg_imp_val", lambda v: f"{v:+.1f}", False),
    ]
    for label, key, fmt, actionable in cont_specs:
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
            r_rb = (2.0 * u_stat) / (len(v_win) * len(v_loss)) - 1.0
        med_w = float(np.median(v_win))
        med_l = float(np.median(v_loss))
        plain = (
            f"В победах медиана {fmt(med_w)}, в поражениях — {fmt(med_l)} "
            f"(сила отличия r = {r_rb:+.2f})."
        )
        raw_rows.append(
            {
                "factor_name": label,
                "test_type": "Mann–Whitney U",
                "group_a_label": f"Победы: {fmt(med_w)}",
                "group_b_label": f"Поражения: {fmt(med_l)}",
                "effect_value": round(r_rb, 2),
                "effect_label": f"связь {r_rb:+.2f}",
                "p_value": p_val,
                "plain_explanation": plain,
                "actionable": actionable,
                "sample_size": len(v_win) + len(v_loss),
            }
        )

    if not raw_rows:
        return TeamHypothesisReport(
            sample_matches=n_total,
            wins=wins,
            losses=losses,
            lane_summary=lane_summary,
            headline="Недостаточно контрастных факторов в выборке для расчёта статистики.",
        )

    q_vals = benjamini_hochberg_fdr([r["p_value"] for r in raw_rows])
    rows: list[HypothesisTestRow] = []
    for r, q in zip(raw_rows, q_vals):
        p = r["p_value"]
        conf = max(0, min(99, int(round((1.0 - p) * 100.0))))
        if q < 0.05:
            status = "significant"
            verdict = "Доказано (FDR)"
        elif p < 0.05:
            status = "nominal"
            verdict = "Сильный сигнал"
        else:
            status = "noise"
            verdict = "Пока шум"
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
                confidence_pct=conf,
                status=status,
                verdict_text=verdict,
                plain_explanation=r["plain_explanation"],
                actionable=r["actionable"],
                sample_size=r["sample_size"],
            )
        )

    rows.sort(key=lambda x: (not x.actionable, x.q_value, x.p_value))
    sig_rows = [x for x in rows if x.status == "significant"]
    nom_rows = [x for x in rows if x.status == "nominal"]
    noise_rows = [x for x in rows if x.status == "noise" and x.actionable]

    # Формируем 3 понятных карточки-вывода простым языком для игроков
    takeaways: list[tuple[str, str, str]] = []
    actionable_sig = [x for x in sig_rows if x.actionable]
    for r in actionable_sig[:2]:
        lvl = "danger" if (r.test_type == "Fisher Exact" and r.effect_value < 0) else "good"
        takeaways.append(
            (
                lvl,
                f"Доказано: {r.factor_name} ({r.effect_label})",
                f"{r.plain_explanation} Надёжность: {r.confidence_pct}% (q={r.q_value:.3f} после поправки FDR).",
            )
        )

    actionable_nom = [x for x in nom_rows if x.actionable]
    if actionable_nom and len(takeaways) < 3:
        r = actionable_nom[0]
        takeaways.append(
            (
                "warn",
                f"Сильный сигнал: {r.factor_name} ({r.effect_label})",
                f"{r.plain_explanation} Сигнал яркий (p={r.p_value:.3f}), но нужно ещё ~10 игр для строгой FDR.",
            )
        )

    if noise_rows and len(takeaways) < 3:
        sample_noise = ", ".join(f"«{x.factor_name.split(' (')[0]}»" for x in noise_rows[:2])
        takeaways.append(
            (
                "info",
                "Что пока НЕ доказано (шум выборки)",
                f"Факторы {sample_noise} пока имеют p >= 0.05 — на {n_total} играх это может быть случайностью, не делайте по ним резких выводов.",
            )
        )

    top_act = actionable_sig[0] if actionable_sig else (actionable_nom[0] if actionable_nom else rows[0])
    if actionable_sig:
        headline = (
            f"Найдено доказанных игровых причин (FDR q < 0.05): {len(actionable_sig)}. "
            f"Главная точка роста — «{top_act.factor_name}» ({top_act.effect_label}, надёжность {top_act.confidence_pct}%)."
        )
    elif actionable_nom:
        headline = (
            f"Есть {len(actionable_nom)} ярких тренда (p < 0.05), главный — «{top_act.factor_name}» "
            f"({top_act.effect_label}). Накопите больше игр для подтверждения по FDR."
        )
    else:
        headline = (
            f"На выборке из {n_total} игр системных перекосов пока не выявлено (все p >= 0.05) — "
            "нужно больше матчей, чтобы отделить реальные ошибки от случайности."
        )

    return TeamHypothesisReport(
        sample_matches=n_total,
        wins=wins,
        losses=losses,
        rows=rows,
        lane_summary=lane_summary,
        takeaways=takeaways,
        significant_count=len(sig_rows),
        nominal_count=len(nom_rows),
        headline=headline,
    )
