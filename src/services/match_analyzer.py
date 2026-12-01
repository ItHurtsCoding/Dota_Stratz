from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from src.models.domain import TeamMatch, TeamMatchPlayer

LANE_SCORE_MAP: dict[str, int] = {
    "STOMP": 2,
    "WIN": 1,
    "TIE": 0,
    "LOSS": -1,
    "STOMPED": -2,
    "UNKNOWN": 0,
}

# Ключевые защитные и сейв-артефакты (ID из Dota 2)
BKB_ITEM_ID = 116
CORE_DEFENSIVE_IDS = {116, 123, 147, 256, 226, 100, 273}  # BKB, Linken, Manta, Aeon, Lotus, Eul, Wind Waker
SUPPORT_SAVE_IDS = {102, 254, 100, 226, 256, 267, 116, 1, 229, 231}  # Force, Glimmer, Eul, Lotus, Aeon, Pavise/Solar, BKB, Blink, Solar, Greaves
KEY_TIMING_ITEMS: dict[int, str] = {
    1: "Blink",
    116: "BKB",
    108: "Aghanim",
    147: "Manta",
    145: "Battle Fury",
    137: "Radiance",
    158: "Mjollnir",
    102: "Force Staff",
    254: "Glimmer",
    100: "Eul",
    226: "Lotus",
    231: "Greaves",
    609: "Shard",
}


@dataclass
class StageGrade:
    name: str        # Драфт / Линии 0–10м / Мидгейм 10–25м / Лейт 25м+
    status: str      # good | neutral | bad | na
    summary: str     # Короткая подпись (например "+3.2k NW" или "53%")


@dataclass
class MatchMistake:
    severity: str    # high | medium | info
    category: str    # Throw / Линии / Фарм / Смерти / Объекты / Предметы / Обзор
    text: str
    player_name: str = ""
    minute: int | None = None


@dataclass
class MatchErrorReport:
    verdict_tag: str
    verdict_reason: str
    stages: list[StageGrade] = field(default_factory=list)
    mistakes: list[MatchMistake] = field(default_factory=list)
    peak_nw: int = 0
    peak_min: int = 0
    trough_nw: int = 0
    trough_min: int = 0
    turning_point_min: int | None = None
    turning_point_label: str = ""
    is_throw: bool = False
    is_comeback: bool = False
    team_tower_damage: int = 0


@dataclass
class PlayerErrorTierItem:
    tier: str                      # "S" | "A" | "B" | "C"
    category: str                  # "Фарм / Нетворс", "Смерти", "Импакт", "Участие в драках (KP)", ...
    count: int
    eligible_matches: int
    rate_pct: float                # % матчей, в которых проявилась проблема
    wr_with_error: float | None
    wr_without_error: float | None
    delta_wr: float | None         # Сдвиг WR команды при появлении этой ошибки (п.п.)
    priority_score: float
    evidence_text: str             # Подробное объяснение на основе точных цифр и нормы роли


@dataclass
class PlayerMetricComparison:
    label: str                     # Например "GPM (фарм)" или "Участие (KP)"
    player_value: str              # Например "572" или "64%"
    benchmark_text: str            # Например "норма ~615 · визави 608"
    status: str                    # "good" | "neutral" | "bad"


@dataclass
class PlayerErrorProfile:
    steam_account_id: int
    player_name: str
    matches: int
    wins: int
    win_rate: float
    avg_imp: float
    avg_deaths: float
    avg_kp_pct: float
    avg_tower_dmg: int
    top_mistake: str
    main_position: str = ""
    main_role_label: str = "Универсал"
    avg_gpm: int = 0
    avg_cs_per_min: float = 0.0
    avg_dpm: int = 0
    avg_deaths_per_min: float = 0.0
    summary_reason: str = ""
    error_tier_list: list[PlayerErrorTierItem] = field(default_factory=list)
    metric_comparisons: list[PlayerMetricComparison] = field(default_factory=list)


ROLE_LABELS_EN: dict[str, str] = {
    "POSITION_1": "Carry",
    "POSITION_2": "Mid",
    "POSITION_3": "Offlane",
    "POSITION_4": "Soft Support",
    "POSITION_5": "Hard Support",
}

# Эмпирические ориентиры по позициям (откалиброваны на Ancient–Divine выборке)
ROLE_BENCHMARKS: dict[str, dict[str, float]] = {
    "POSITION_1": {
        "gpm_target": 615.0,
        "gpm_floor": 470.0,
        "gpm_opp_ratio": 0.80,
        "cs_min_target": 8.0,
        "cs_min_floor": 5.8,
        "d_min_target": 0.15,
        "d_min_bad": 0.22,
        "deaths_min_count": 7.0,
        "kp_target": 52.0,
        "dpm_target": 650.0,
        "dpm_floor": 380.0,
        "td_target": 5000.0,
        "td_floor": 1800.0,
    },
    "POSITION_2": {
        "gpm_target": 555.0,
        "gpm_floor": 435.0,
        "gpm_opp_ratio": 0.80,
        "cs_min_target": 6.2,
        "cs_min_floor": 4.4,
        "d_min_target": 0.17,
        "d_min_bad": 0.23,
        "deaths_min_count": 7.0,
        "kp_target": 60.0,
        "kp_bad": 42.0,
        "dpm_target": 720.0,
        "dpm_floor": 440.0,
        "td_target": 2200.0,
        "td_floor": 900.0,
    },
    "POSITION_3": {
        "gpm_target": 505.0,
        "gpm_floor": 390.0,
        "gpm_opp_ratio": 0.78,
        "cs_min_target": 5.5,
        "cs_min_floor": 3.8,
        "d_min_target": 0.19,
        "d_min_bad": 0.27,
        "deaths_min_count": 8.0,
        "kp_target": 60.0,
        "kp_bad": 44.0,
        "dpm_target": 580.0,
        "dpm_floor": 330.0,
        "td_target": 1700.0,
        "td_floor": 0.0,
    },
    "POSITION_4": {
        "gpm_target": 355.0,
        "d_min_target": 0.23,
        "d_min_bad": 0.33,
        "deaths_min_count": 10.0,
        "kp_target": 62.0,
        "kp_bad": 48.0,
        "dpm_target": 420.0,
    },
    "POSITION_5": {
        "gpm_target": 345.0,
        "d_min_target": 0.25,
        "d_min_bad": 0.35,
        "deaths_min_count": 11.0,
        "kp_target": 64.0,
        "kp_bad": 50.0,
        "dpm_target": 390.0,
    },
}


@dataclass
class TeamErrorAnalytics:
    total_matches: int
    wins: int
    losses: int
    win_rate: float
    five_stack_matches: int
    five_stack_wr: float
    party_small_matches: int
    party_small_wr: float
    solo_matches: int
    solo_wr: float
    throw_count: int
    comeback_count: int
    avg_tower_dmg_wins: int
    avg_tower_dmg_losses: int
    loss_reasons: list[tuple[str, int, float]] = field(default_factory=list)  # (tag, count, pct)
    player_profiles: list[PlayerErrorProfile] = field(default_factory=list)
    duo_stats: list[tuple[str, int, float]] = field(default_factory=list)     # ("Захар + Максим", matches, wr)


def _fmt_k(val: int) -> str:
    if abs(val) >= 1000:
        return f"{val / 1000.0:+.1f}k"
    return f"{val:+d}"


def _resolve_player_lane_outcome(match: TeamMatch, pos: str) -> tuple[str, str]:
    """Возвращает (название_линии, исход) для позиции игрока с учётом Radiant / Dire."""
    easy_l = match.bot_lane if match.team_is_radiant else match.top_lane
    hard_l = match.top_lane if match.team_is_radiant else match.bot_lane
    if pos in ("POSITION_1", "POSITION_5"):
        return "Easy Lane", easy_l
    if pos == "POSITION_2":
        return "Mid Lane", match.mid_lane
    if pos in ("POSITION_3", "POSITION_4"):
        return "Hard Lane", hard_l
    return "", "UNKNOWN"


def _evaluate_player_match_flags(
    p: TeamMatchPlayer,
    match: TeamMatch,
    opp: TeamMatchPlayer | None,
    team_kills: int,
    dur_m: float,
) -> list[tuple[str, str, str]]:
    """
    Позиционно-зависимая оценка ошибок одного игрока в конкретном матче.
    Возвращает список (category, severity, human_text).
    - Для саппортов (Pos 4/5) НИКОГДА не штрафуются фарм/нетворс и урон по вышкам,
      а порог смертей сильно смягчён (умирать с хорошим импактом — норма).
    - Для Carry (Pos 1) НЕ штрафуется умеренно низкий KP% (фармить в ранней/мид-игре — норма).
    """
    pos = p.position or ""
    if pos not in ROLE_BENCHMARKS:
        # Если STRATZ не проставил позицию, используем мягкую универсальную проверку только по IMP
        if p.imp <= -15:
            return [("Импакт (IMP)", "high", f"{p.alias_name} ({p.hero_name}): сильная просадка импакта (IMP {p.imp:+d}).")]
        return []

    bm = ROLE_BENCHMARKS[pos]
    is_core = pos in ("POSITION_1", "POSITION_2", "POSITION_3")
    is_support = pos in ("POSITION_4", "POSITION_5")
    kp_pct = ((p.kills + p.assists) / max(1, team_kills)) * 100.0
    d_per_m = p.deaths / max(1.0, dur_m)
    cs_per_m = p.last_hits / max(1.0, dur_m)
    dpm = p.hero_damage / max(1.0, dur_m)
    opp_dpm = (opp.hero_damage / max(1.0, dur_m)) if opp else 0.0
    flags: list[tuple[str, str, str]] = []

    # 1. Фарм / Нетворс — ТОЛЬКО для коров (Pos 1 / 2 / 3)
    if is_core and dur_m >= 18.0:
        gpm_floor = bm["gpm_floor"]
        opp_gpm = opp.gpm if (opp and opp.gpm >= 260) else 0
        opp_thresh = opp_gpm * bm["gpm_opp_ratio"] if opp_gpm > 0 else 0.0
        bad_gpm = (p.gpm > 0) and (
            (opp_thresh > 0 and p.gpm < opp_thresh and p.gpm < bm["gpm_target"] * 0.92)
            or (p.gpm < gpm_floor)
        )
        bad_cs = (pos == "POSITION_1" and cs_per_m < bm["cs_min_floor"] and p.gpm < bm["gpm_target"] * 0.88)
        if bad_gpm or bad_cs:
            if opp_gpm > 0 and p.gpm < opp_gpm:
                diff_pct = int(round((1.0 - p.gpm / max(1, opp_gpm)) * 100.0))
                txt = (
                    f"{p.alias_name} ({p.hero_name}): просел по фарму на -{diff_pct}% vs визави "
                    f"(GPM {p.gpm} vs {opp_gpm}, {cs_per_m:.1f} крипов/м)."
                )
            else:
                txt = (
                    f"{p.alias_name} ({p.hero_name}): низкий темп фарма "
                    f"(GPM {p.gpm}, {cs_per_m:.1f} крипов/м при норме {ROLE_LABELS_EN[pos]} ~{int(bm['gpm_target'])})."
                )
            sev = "high" if (p.gpm < gpm_floor * 0.88 or (opp_gpm > 0 and p.gpm < opp_gpm * 0.72)) else "medium"
            flags.append(("Фарм / Нетворс", sev, txt))

    # 2. Выживаемость / Лишние смерти — строго с учётом позиции и импакта!
    d_bad_rate = bm["d_min_bad"]
    d_min_cnt = int(bm["deaths_min_count"])
    if is_core:
        # Для Offlane прощаем смерти, если игрок в плюсе по импакту (хорошо инициировал)
        offlane_excuse = (pos == "POSITION_3" and p.imp >= 2)
        excessive_vs_opp = (opp is not None and p.deaths >= opp.deaths + 4 and p.deaths >= d_min_cnt)
        if (not offlane_excuse) and ((d_per_m >= d_bad_rate and p.deaths >= d_min_cnt) or excessive_vs_opp):
            sev = "high" if (d_per_m >= d_bad_rate * 1.25 or p.deaths >= d_min_cnt + 3) else "medium"
            flags.append((
                "Смерти",
                sev,
                f"{p.alias_name} ({p.hero_name}): много смертей для {ROLE_LABELS_EN[pos]} "
                f"({p.deaths} см., {d_per_m:.2f}/м при норме ≤ {bm['d_min_target']:.2f}/м).",
            ))
    elif is_support:
        # Для саппортов умирать нормально — фиксируем ТОЛЬКО реальный фид с минусовым импактом
        imp_cut = -2 if pos == "POSITION_4" else -3
        if d_per_m >= d_bad_rate and p.deaths >= d_min_cnt and p.imp <= imp_cut:
            flags.append((
                "Смерти",
                "high" if p.deaths >= d_min_cnt + 3 else "medium",
                f"{p.alias_name} ({p.hero_name}): избыточные смерти с минусом по импакту "
                f"({p.deaths} см., {d_per_m:.2f}/м, IMP {p.imp:+d}).",
            ))

    # 3. Участие в драках (KP%) — ключевой критерий для Pos 2/3/4/5; Carry почти не трогаем
    if dur_m >= 20.0 and team_kills >= 12:
        if pos == "POSITION_1":
            # Для Carry низкий KP% — ошибка ТОЛЬКО если совсем афк (<24%) в затянутой игре (35м+)
            if dur_m >= 35.0 and kp_pct < 24.0:
                flags.append((
                    "Участие в драках (KP)",
                    "medium",
                    f"{p.alias_name} ({p.hero_name}): почти не подключался к дракам в затянутой игре (KP {kp_pct:.0f}%).",
                ))
        else:
            kp_bad = bm.get("kp_bad", 45.0)
            if kp_pct < kp_bad:
                sev = "high" if kp_pct < kp_bad - 12.0 else "medium"
                flags.append((
                    "Участие в драках (KP)",
                    sev,
                    f"{p.alias_name} ({p.hero_name}): низкое участие в убийствах для {ROLE_LABELS_EN[pos]} "
                    f"(KP {kp_pct:.0f}% при норме ≥ {int(bm['kp_target'])}%).",
                ))

    # 4. Импакт (STRATZ IMP) — объективная роль-нормированная метрика для всех 5 позиций
    if p.imp <= -12:
        flags.append((
            "Импакт (IMP)",
            "high" if p.imp <= -18 else "medium",
            f"{p.alias_name} ({p.hero_name}): заметная просадка импакта (IMP {p.imp:+d}).",
        ))

    # 5. Урон по героям (DPM) — для коров (Pos 1/2/3), особенно важно для Mid и Carry
    if is_core and dur_m >= 22.0 and p.imp < 0:
        dpm_floor = bm["dpm_floor"]
        if dpm < dpm_floor or (opp_dpm >= 450 and dpm < opp_dpm * 0.65 and dpm < bm["dpm_target"] * 0.78):
            flags.append((
                "Урон по героям",
                "medium",
                f"{p.alias_name} ({p.hero_name}): низкий урон по героям ({int(dpm)} DPM при норме {ROLE_LABELS_EN[pos]} ~{int(bm['dpm_target'])}).",
            ))

    # 6. Урон по вышкам (Объекты) — ТОЛЬКО Pos 1 и Pos 2 в играх 28м+ (без привязки к исходу для честного ΔWR!)
    if pos in ("POSITION_1", "POSITION_2") and dur_m >= 28.0:
        td_floor = int(bm["td_floor"])
        if p.tower_damage < td_floor:
            flags.append((
                "Урон по вышкам",
                "medium",
                f"{p.alias_name} ({p.hero_name}): мало урона по вышкам ({p.tower_damage:,} за {int(dur_m)}м).".replace(",", " "),
            ))

    # 7. Защитные слоты (коры) / Сейв-слоты (саппорты) в играх 28–30м+ (честная проверка и в победах, и в поражениях)
    if p.item_ids:
        items_set = set(p.item_ids)
        if is_core and dur_m >= 30.0 and p.deaths >= 6 and not (items_set & CORE_DEFENSIVE_IDS):
            flags.append((
                "Защитные слоты",
                "medium",
                f"{p.alias_name} ({p.hero_name}): без BKB/защитного слота при {p.deaths} смертях за {int(dur_m)}м.",
            ))
        elif is_support and dur_m >= 28.0 and not (items_set & SUPPORT_SAVE_IDS):
            flags.append((
                "Сейв / утилити слоты",
                "medium",
                f"{p.alias_name} ({p.hero_name}): без сейв-артефакта (Glimmer / Force / Solar / Lotus / Eul) к {int(dur_m)}м.",
            ))

    # 8. Своя линия (Easy / Mid / Hard) с учётом Radiant / Dire
    lane_nm, lane_out = _resolve_player_lane_outcome(match, pos)
    if lane_out == "STOMPED" or (lane_out == "LOSS" and p.imp <= -6):
        flags.append((
            f"Линия ({lane_nm})",
            "high" if lane_out == "STOMPED" else "medium",
            f"{p.alias_name} ({p.hero_name}): просадка на {lane_nm} к 10-й минуте.",
        ))

    return flags


def analyze_match_detailed(
    match: TeamMatch,
    deep_stats: dict[int, dict] | None = None,
) -> MatchErrorReport:
    """
    Многофакторный алгоритм анализа матча v2:
    - 4 стадии игры: Драфт -> Линии (0–10м) -> Мидгейм (10–25м) -> Лейт (25м+)
    - Детекция Throw (слив перевеса), мидгейм-камбэков, провала на HG, недофарма, лишних смертей,
      низкого урона по вышкам, низкого KP% и отсутствия защитных слотов.
    - При наличии deep_stats (1 запрос STRATZ) добавляет CS@10м, тайминги предметов, варды и стаки.
    """
    lanes = [match.top_lane, match.mid_lane, match.bot_lane]
    known_lanes = [l for l in lanes if l != "UNKNOWN"]
    lane_score = sum(LANE_SCORE_MAP.get(l, 0) for l in lanes)
    lanes_won = sum(1 for l in lanes if l in ("WIN", "STOMP"))
    lanes_lost = sum(1 for l in lanes if l in ("LOSS", "STOMPED"))
    stomped_against = sum(1 for l in lanes if l == "STOMPED")
    stomped_for = sum(1 for l in lanes if l == "STOMP")

    nw = match.nw_leads or []
    wrs = match.win_rates or []
    dur_min = max(1, match.duration_seconds // 60)

    peak_nw, peak_min = (0, 0)
    trough_nw, trough_min = (0, 0)
    if nw:
        peak_min, peak_nw = max(enumerate(nw), key=lambda kv: kv[1])
        trough_min, trough_nw = min(enumerate(nw), key=lambda kv: kv[1])

    peak_wr = max(wrs) if wrs else (match.draft_wr_pct or 50.0)
    nw_10 = nw[10] if len(nw) > 10 else (match.nw_lead_10m or 0)
    nw_25 = nw[25] if len(nw) > 25 else (nw[-1] if nw else 0)
    nw_end = nw[-1] if nw else (match.nw_lead_end or 0)
    mid_delta = nw_25 - nw_10 if len(nw) > 12 else 0
    late_delta = nw_end - nw_25 if len(nw) > 26 else 0

    # Поиск переломной минуты (максимальный 2-минутный сдвиг NW или winRates)
    turning_min: int | None = None
    turning_label = ""
    if len(nw) >= 6:
        best_mag = 0
        best_m = None
        best_diff = 0
        for m in range(4, len(nw)):
            diff = nw[m] - nw[max(0, m - 2)]
            # В поражении ищем максимальное падение, в победе — максимальный рывок
            is_dir = (diff < 0) if not match.is_victory else (diff > 0)
            if is_dir and abs(diff) > best_mag:
                best_mag = abs(diff)
                best_m = m
                best_diff = diff
        if best_m is not None and best_mag >= 2500:
            turning_min = best_m
            turning_label = f"{best_m:02d}:00 ({_fmt_k(best_diff)} NW за 2м)"

    # Собираем союзников и врагов
    all_p = match.all_players if match.all_players else match.players
    allies = [p for p in all_p if p.is_radiant == match.team_is_radiant]
    enemies = [p for p in all_p if p.is_radiant != match.team_is_radiant]
    our_stack = [p for p in allies if p.is_our_stack] or match.players

    team_kills = max(1, sum(p.kills for p in allies))
    team_deaths = max(1, sum(p.deaths for p in allies))
    team_tower_dmg = sum(p.tower_damage for p in allies)
    enemy_by_pos = {p.position: p for p in enemies if p.position}

    # --- 1. Оценка 4 стадий ---
    stages: list[StageGrade] = []
    # Драфт
    if match.draft_wr_pct is not None:
        d_st = "good" if match.draft_wr_pct >= 52.5 else ("bad" if match.draft_wr_pct < 46.0 else "neutral")
        stages.append(StageGrade("Драфт", d_st, f"{match.draft_wr_pct:.0f}%"))
    else:
        stages.append(StageGrade("Драфт", "na", "—"))

    # Линии (0–10м)
    if known_lanes or nw:
        l_st = "good" if (lane_score >= 2 or nw_10 >= 2200) else ("bad" if (lane_score <= -2 or stomped_against >= 1 or nw_10 <= -2200) else "neutral")
        l_sum = f"{lanes_won}-{lanes_lost} · {_fmt_k(nw_10)}" if known_lanes else _fmt_k(nw_10)
        stages.append(StageGrade("Линии 0–10м", l_st, l_sum))
    else:
        stages.append(StageGrade("Линии 0–10м", "na", "—"))

    # Мидгейм (10–25м)
    if len(nw) > 13:
        m_st = "good" if mid_delta >= 2800 else ("bad" if mid_delta <= -2800 else "neutral")
        stages.append(StageGrade("Мидгейм 10–25м", m_st, f"{_fmt_k(mid_delta)} NW"))
    else:
        stages.append(StageGrade("Мидгейм 10–25м", "na", "короткий"))

    # Лейт (25м+)
    if len(nw) > 26:
        lt_st = "good" if late_delta >= 3000 else ("bad" if late_delta <= -3000 else "neutral")
        stages.append(StageGrade("Лейт 25м+", lt_st, f"{_fmt_k(late_delta)} NW"))
    else:
        stages.append(StageGrade("Лейт 25м+", "na", "<25м"))

    # --- 2. Флаги Throw / Comeback и точный вердикт v2 ---
    is_throw = (not match.is_victory) and (peak_nw >= 4500 or peak_wr >= 68.0)
    is_comeback = match.is_victory and (trough_nw <= -4500 or lane_score <= -2 or (match.draft_wr_pct is not None and match.draft_wr_pct < 44.0))

    nw10_txt = f"NW 10м: {_fmt_k(nw_10)}" if nw else ""
    draft_txt = f"Пик {match.draft_wr_pct:.0f}%" if match.draft_wr_pct is not None else ""
    lanes_txt = f"Линии {lanes_won}-{lanes_lost}" if known_lanes else ""

    def _join(*parts: str) -> str:
        return " · ".join(p for p in parts if p)

    worst_core = min(
        [p for p in our_stack if p.position in ("POSITION_1", "POSITION_2", "POSITION_3")] or our_stack,
        key=lambda p: p.imp,
        default=None,
    )

    if not match.is_victory:
        bad_draft = match.draft_wr_pct is not None and match.draft_wr_pct < 45.5
        bad_lanes = lane_score <= -2 or stomped_against >= 1 or nw_10 <= -2500

        if is_throw:
            if dur_min >= 30 and team_tower_dmg < 9500 and peak_nw >= 5000:
                verdict_tag = "Не дожали / провал на HG"
                verdict_reason = _join(f"Пик {_fmt_k(peak_nw)} на {peak_min}м", f"Урон по вышкам {team_tower_dmg:,}".replace(",", " "))
            else:
                verdict_tag = "Слили преимущество (Throw)"
                verdict_reason = _join(f"Вели {_fmt_k(peak_nw)} на {peak_min}м", f"итог {_fmt_k(nw_end)}", turning_label)
        elif bad_draft and bad_lanes:
            verdict_tag = "Проиграли пик + линии"
            verdict_reason = _join(draft_txt, lanes_txt, nw10_txt)
        elif bad_lanes:
            verdict_tag = "Проиграли линии"
            verdict_reason = _join("стомп линии" if stomped_against >= 1 else lanes_txt, nw10_txt, draft_txt)
        elif mid_delta <= -4500 and nw_10 > -2000:
            verdict_tag = "Рассыпались в мидгейме"
            verdict_reason = _join(f"Мидгейм {_fmt_k(mid_delta)} NW", lanes_txt, turning_label)
        elif bad_draft:
            verdict_tag = "Проиграли из-за пика"
            verdict_reason = _join(draft_txt, lanes_txt or "линии ровные", nw10_txt)
        elif worst_core is not None and (worst_core.imp <= -18 or worst_core.deaths >= 12):
            verdict_tag = "Провал кора / фид"
            verdict_reason = _join(f"{worst_core.alias_name}: IMP {worst_core.imp:+d}, {worst_core.deaths} см.", lanes_txt)
        elif match.avg_imp <= -6.0:
            verdict_tag = "Низкий импакт"
            verdict_reason = _join(f"Средний IMP {match.avg_imp:+.1f}", lanes_txt, draft_txt)
        else:
            verdict_tag = "Слили мидгейм / лейт"
            verdict_reason = _join(draft_txt, lanes_txt, f"Лейт {_fmt_k(late_delta)}" if len(nw) > 26 else nw10_txt)
    else:
        if trough_nw <= -4500:
            verdict_tag = "Мидгейм-камбэк"
            verdict_reason = _join(f"Отыграли {_fmt_k(trough_nw)} с {trough_min}м", f"итог {_fmt_k(nw_end)}")
        elif is_comeback:
            verdict_tag = "Камбэк"
            verdict_reason = _join(draft_txt, lanes_txt, nw10_txt)
        elif lane_score >= 3 or stomped_for >= 1:
            verdict_tag = "Стомп линий"
            verdict_reason = _join(lanes_txt, nw10_txt, f"IMP {match.avg_imp:+.1f}")
        elif match.draft_wr_pct is not None and match.draft_wr_pct >= 55.0:
            verdict_tag = "Перепикали"
            verdict_reason = _join(draft_txt, lanes_txt, nw10_txt)
        else:
            verdict_tag = "Уверенная победа"
            verdict_reason = _join(lanes_txt, nw10_txt, f"IMP {match.avg_imp:+.1f}")

    # --- 3. Детектор конкретных ошибок матча ---
    mistakes: list[MatchMistake] = []

    if is_throw:
        mistakes.append(
            MatchMistake(
                severity="high",
                category="Throw",
                text=f"Упущено преимущество {_fmt_k(peak_nw)} NW (пик на {peak_min:02d}:00) — команда не реализовала темп.",
                minute=peak_min,
            )
        )
    if (not match.is_victory) and turning_min is not None:
        mistakes.append(
            MatchMistake(
                severity="high",
                category="Перелом",
                text=f"Ключевой провал матча произошёл около {turning_label}.",
                minute=turning_min,
            )
        )
    if (not match.is_victory) and dur_min >= 28 and team_tower_dmg < 9000:
        mistakes.append(
            MatchMistake(
                severity="high",
                category="Объекты",
                text=f"Критически низкий урон команды по вышкам ({team_tower_dmg:,} за {dur_min}м) — не конвертировали карту в снос строений.".replace(",", " "),
            )
        )
    if stomped_against >= 1:
        easy_l = match.bot_lane if match.team_is_radiant else match.top_lane
        hard_l = match.top_lane if match.team_is_radiant else match.bot_lane
        bad_l_names = [
            n
            for n, code in (("Easy Lane", easy_l), ("Mid Lane", match.mid_lane), ("Hard Lane", hard_l))
            if code == "STOMPED"
        ]
        mistakes.append(
            MatchMistake(
                severity="high",
                category="Линии",
                text=f"Разгром на линии ({', '.join(bad_l_names)}) к 10-й минуте ({_fmt_k(nw_10)} NW).",
                minute=10,
            )
        )

    # Персональные ошибки наших игроков стака (строго с учётом позиции игрока в этом матче!)
    for p in our_stack:
        opp = enemy_by_pos.get(p.position)
        for cat, sev, txt in _evaluate_player_match_flags(p, match, opp, team_kills, float(dur_min)):
            mistakes.append(
                MatchMistake(
                    severity=sev,
                    category=cat,
                    player_name=p.alias_name,
                    text=txt,
                )
            )

        # Глубокие метрики (если загружен Глубокий разбор матча за 1 запрос STRATZ)
        if deep_stats and p.steam_account_id in deep_stats:
            ds = deep_stats[p.steam_account_id]
            cs10 = int(ds.get("cs10") or 0)
            target_cs10 = 54 if p.position == "POSITION_1" else (52 if p.position == "POSITION_2" else (44 if p.position == "POSITION_3" else 0))
            if target_cs10 > 0 and 0 < cs10 < target_cs10 - 12:
                mistakes.append(
                    MatchMistake(
                        severity="medium",
                        category="Лейнинг",
                        player_name=p.alias_name,
                        text=f"{p.alias_name} ({p.hero_name}): слабый CS к 10-й минуте ({cs10} крипов при ориентире ~{target_cs10}).",
                        minute=10,
                    )
                )
            if p.position in ("POSITION_4", "POSITION_5") and dur_min >= 25:
                obs = int(ds.get("obs_wards") or 0)
                sen = int(ds.get("sen_wards") or 0)
                dew = int(ds.get("dewards") or 0)
                stacks = int(ds.get("stacks") or 0)
                if p.position == "POSITION_5" and (obs + sen) < 10:
                    mistakes.append(
                        MatchMistake(
                            severity="medium",
                            category="Обзор",
                            player_name=p.alias_name,
                            text=f"{p.alias_name} (Pos 5): мало вардов за {dur_min}м (Obs {obs}, Sen {sen}, девардов {dew}).",
                        )
                    )
                if stacks == 0 and dur_min >= 25 and not match.is_victory:
                    mistakes.append(
                        MatchMistake(
                            severity="info",
                            category="Фарм",
                            player_name=p.alias_name,
                            text=f"{p.alias_name} ({p.hero_name}): 0 стаков крипов для коров за всю игру.",
                        )
                    )

    # Сортируем: сначала high, потом medium, потом info; ограничиваем до самых важных 7
    sev_order = {"high": 0, "medium": 1, "info": 2}
    mistakes.sort(key=lambda x: (sev_order.get(x.severity, 3), x.minute if x.minute is not None else 999))
    mistakes = mistakes[:7]

    if not mistakes:
        mistakes.append(
            MatchMistake(
                severity="info",
                category="Итог",
                text="Критичных системных ошибок не выявлено — ровная, дисциплинированная игра команды.",
            )
        )

    return MatchErrorReport(
        verdict_tag=verdict_tag,
        verdict_reason=verdict_reason,
        stages=stages,
        mistakes=mistakes,
        peak_nw=peak_nw,
        peak_min=peak_min,
        trough_nw=trough_nw,
        trough_min=trough_min,
        turning_point_min=turning_min,
        turning_point_label=turning_label,
        is_throw=is_throw,
        is_comeback=is_comeback,
        team_tower_damage=team_tower_dmg,
    )


def compute_team_error_analytics(matches: list[TeamMatch]) -> TeamErrorAnalytics:
    """
    Агрегирует паттерны ошибок команды и позиционно-калиброванные точки роста каждого игрока:
      - Учитывает реальную позицию игрока (Carry / Mid / Offlane / Soft / Hard Support) в КАЖДОМ матче.
      - Сравнивает метрики игрока с нормой его роли и средним прямым оппонентом (визави) на той же позиции.
      - Строит персональный тир-лист ошибок (Тир S / A / B / C) по частоте и реальному влиянию на винрейт.
    """
    total = len(matches)
    wins = sum(1 for m in matches if m.is_victory)
    losses = total - wins
    wr = round(wins / total * 100.0, 1) if total else 0.0

    five = [m for m in matches if len(m.players) >= 5]
    small_p = [m for m in matches if 2 <= len(m.players) <= 4]
    solo = [m for m in matches if len(m.players) <= 1]

    def _wr(lst: list[TeamMatch]) -> float:
        return round(sum(1 for x in lst if x.is_victory) / len(lst) * 100.0, 1) if lst else 0.0

    loss_counter: Counter[str] = Counter()
    throw_count = 0
    comeback_count = 0
    td_wins: list[int] = []
    td_losses: list[int] = []

    p_agg: dict[int, dict] = defaultdict(
        lambda: {
            "name": "",
            "matches": 0,
            "wins": 0,
            "imp_sum": 0.0,
            "deaths_sum": 0,
            "d_min_sum": 0.0,
            "kp_sum": 0.0,
            "td_sum": 0,
            "gpm_sum": 0.0,
            "cs_min_sum": 0.0,
            "dpm_sum": 0.0,
            "pos_counter": Counter(),
            # Сравнение с прямым оппонентом по позиции в каждом матче
            "opp_n": 0,
            "opp_gpm_sum": 0.0,
            "opp_cs_min_sum": 0.0,
            "opp_deaths_sum": 0.0,
            "opp_kp_sum": 0.0,
            "opp_dpm_sum": 0.0,
            "opp_td_sum": 0.0,
            # Сейв/защитные слоты и исход своей линии
            "item_check_games": 0,
            "has_def_or_save": 0,
            "lane_known": 0,
            "lane_won": 0,
            "lane_lost": 0,
            # По каждой категории ошибки: сколько матчей, побед с ней, и средние метрики именно в этих матчах
            "cat_stats": defaultdict(
                lambda: {
                    "count": 0,
                    "wins": 0,
                    "gpm_sum": 0.0,
                    "opp_gpm_sum": 0.0,
                    "opp_gpm_n": 0,
                    "cs_min_sum": 0.0,
                    "deaths_sum": 0.0,
                    "d_min_sum": 0.0,
                    "kp_sum": 0.0,
                    "imp_sum": 0.0,
                    "dpm_sum": 0.0,
                    "td_sum": 0.0,
                    "pos_counter": Counter(),
                }
            ),
        }
    )
    duo_agg: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])  # [matches, wins]

    for m in matches:
        rep = analyze_match_detailed(m)
        if rep.is_throw:
            throw_count += 1
        if rep.is_comeback:
            comeback_count += 1
        if m.is_victory:
            td_wins.append(rep.team_tower_damage)
        else:
            td_losses.append(rep.team_tower_damage)
            loss_counter[rep.verdict_tag] += 1

        dur_m = max(1.0, m.duration_seconds / 60.0)
        all_p = m.all_players if m.all_players else m.players
        allies = [p for p in all_p if p.is_radiant == m.team_is_radiant]
        enemies = [p for p in all_p if p.is_radiant != m.team_is_radiant]
        team_kills = max(1, sum(p.kills for p in allies))
        enemy_kills = max(1, sum(p.kills for p in enemies))
        enemy_by_pos = {p.position: p for p in enemies if p.position}

        our_sorted = sorted(m.players, key=lambda x: x.alias_name)
        for p in our_sorted:
            st = p_agg[p.steam_account_id]
            st["name"] = p.alias_name or p.persona_name or str(p.steam_account_id)
            st["matches"] += 1
            won_i = 1 if m.is_victory else 0
            st["wins"] += won_i

            kp_pct = ((p.kills + p.assists) / team_kills) * 100.0
            d_min = p.deaths / dur_m
            cs_min = p.last_hits / dur_m
            dpm = p.hero_damage / dur_m

            st["imp_sum"] += p.imp
            st["deaths_sum"] += p.deaths
            st["d_min_sum"] += d_min
            st["kp_sum"] += kp_pct
            st["td_sum"] += p.tower_damage
            st["gpm_sum"] += p.gpm
            st["cs_min_sum"] += cs_min
            st["dpm_sum"] += dpm
            if p.position in ROLE_BENCHMARKS:
                st["pos_counter"][p.position] += 1

            opp = enemy_by_pos.get(p.position)
            if opp is not None:
                st["opp_n"] += 1
                st["opp_gpm_sum"] += opp.gpm
                st["opp_cs_min_sum"] += opp.last_hits / dur_m
                st["opp_deaths_sum"] += opp.deaths
                st["opp_kp_sum"] += ((opp.kills + opp.assists) / enemy_kills) * 100.0
                st["opp_dpm_sum"] += opp.hero_damage / dur_m
                st["opp_td_sum"] += opp.tower_damage

            # Проверка защитных / сейв-слотов по роли в играх 28м+
            if dur_m >= 28.0 and p.item_ids and p.position in ROLE_BENCHMARKS:
                st["item_check_games"] += 1
                iset = set(p.item_ids)
                req_set = SUPPORT_SAVE_IDS if p.position in ("POSITION_4", "POSITION_5") else CORE_DEFENSIVE_IDS
                if iset & req_set:
                    st["has_def_or_save"] += 1

            # Исход своей линии игрока с учётом Radiant / Dire
            _lnm, l_out = _resolve_player_lane_outcome(m, p.position or "")
            if l_out != "UNKNOWN":
                st["lane_known"] += 1
                if l_out in ("WIN", "STOMP"):
                    st["lane_won"] += 1
                elif l_out in ("LOSS", "STOMPED"):
                    st["lane_lost"] += 1

            # Вычисляем позиционно-зависимые ошибки для этого игрока (без обрезки до 7!)
            p_flags = _evaluate_player_match_flags(p, m, opp, team_kills, dur_m)
            seen_cats: set[str] = set()
            for cat, _sev, _txt in p_flags:
                # Унифицируем название линии в общую категорию «Линия (0–10м)» для тир-листа
                norm_cat = "Линия (0–10м)" if cat.startswith("Линия (") else cat
                if norm_cat in seen_cats:
                    continue
                seen_cats.add(norm_cat)
                cs = st["cat_stats"][norm_cat]
                cs["count"] += 1
                cs["wins"] += won_i
                cs["gpm_sum"] += p.gpm
                if opp and opp.gpm > 0:
                    cs["opp_gpm_sum"] += opp.gpm
                    cs["opp_gpm_n"] += 1
                cs["cs_min_sum"] += cs_min
                cs["deaths_sum"] += p.deaths
                cs["d_min_sum"] += d_min
                cs["kp_sum"] += kp_pct
                cs["imp_sum"] += p.imp
                cs["dpm_sum"] += dpm
                cs["td_sum"] += p.tower_damage
                if p.position in ROLE_BENCHMARKS:
                    cs["pos_counter"][p.position] += 1

        # Парная статистика (дуо)
        for i in range(len(our_sorted)):
            for j in range(i + 1, len(our_sorted)):
                pair = (our_sorted[i].alias_name, our_sorted[j].alias_name)
                duo_agg[pair][0] += 1
                if m.is_victory:
                    duo_agg[pair][1] += 1

    loss_reasons = [
        (tag, cnt, round(cnt / max(1, losses) * 100.0, 1))
        for tag, cnt in loss_counter.most_common()
    ]

    profiles: list[PlayerErrorProfile] = []
    for sid, st in p_agg.items():
        mc = st["matches"]
        if mc <= 0:
            continue

        main_pos = st["pos_counter"].most_common(1)[0][0] if st["pos_counter"] else ""
        main_role_lbl = ROLE_LABELS_EN.get(main_pos, "Универсал")
        bm = ROLE_BENCHMARKS.get(main_pos, ROLE_BENCHMARKS["POSITION_3"])
        is_support_main = main_pos in ("POSITION_4", "POSITION_5")

        avg_imp = round(st["imp_sum"] / mc, 1)
        avg_deaths = round(st["deaths_sum"] / mc, 1)
        avg_d_min = round(st["d_min_sum"] / mc, 2)
        avg_kp = round(st["kp_sum"] / mc, 1)
        avg_td = int(round(st["td_sum"] / mc))
        avg_gpm = int(round(st["gpm_sum"] / mc))
        avg_cs_min = round(st["cs_min_sum"] / mc, 1)
        avg_dpm = int(round(st["dpm_sum"] / mc))

        opp_n = max(1, st["opp_n"])
        has_opp = st["opp_n"] >= 3
        opp_gpm_avg = int(round(st["opp_gpm_sum"] / opp_n)) if has_opp else 0
        opp_deaths_avg = round(st["opp_deaths_sum"] / opp_n, 1) if has_opp else 0.0
        opp_kp_avg = round(st["opp_kp_sum"] / opp_n, 0) if has_opp else 0.0
        opp_dpm_avg = int(round(st["opp_dpm_sum"] / opp_n)) if has_opp else 0
        opp_td_avg = int(round(st["opp_td_sum"] / opp_n)) if has_opp else 0

        # Строим тир-лист ошибок игрока (S / A / B / C) по частоте и реальному влиянию на винрейт
        tier_items: list[PlayerErrorTierItem] = []
        for cat, cs in st["cat_stats"].items():
            cnt = cs["count"]
            if cnt <= 0:
                continue
            rate_pct = round(cnt / mc * 100.0, 1)
            # Отсекаем редкий шум (<3% при большой выборке — например случайные 3–4 игры на нетипичной роли)
            if mc >= 40 and rate_pct < 3.0:
                continue
            if mc >= 20 and cnt < 2:
                continue

            # Берём реальную позицию, на которой чаще всего срабатывала ЭТА категория ошибки
            cat_pos = cs["pos_counter"].most_common(1)[0][0] if cs["pos_counter"] else main_pos
            cat_role_lbl = ROLE_LABELS_EN.get(cat_pos, main_role_lbl)
            cat_bm = ROLE_BENCHMARKS.get(cat_pos, bm)
            cat_is_sup = cat_pos in ("POSITION_4", "POSITION_5")

            wr_with = round(cs["wins"] / cnt * 100.0, 1)
            other_n = mc - cnt
            if other_n >= 2:
                wr_without = round((st["wins"] - cs["wins"]) / other_n * 100.0, 1)
                delta_wr = round(wr_with - wr_without, 1)
            else:
                wr_without = None
                delta_wr = None

            # Приоритет: частота × сила падения винрейта (объективно выделяет то, что реально мешает побеждать)
            wr_impact_mult = 1.0
            if delta_wr is not None:
                wr_impact_mult = max(0.45, min(2.3, 0.75 + max(0.0, -delta_wr) / 30.0))
            priority = round(rate_pct * wr_impact_mult, 1)

            # Конкретные доказательства «на основе чего выявлена ошибка» строго под роль, где она возникла!
            c_gpm = int(round(cs["gpm_sum"] / cnt))
            c_opp_gpm = int(round(cs["opp_gpm_sum"] / cs["opp_gpm_n"])) if cs["opp_gpm_n"] > 0 else 0
            c_cs = cs["cs_min_sum"] / cnt
            c_d = cs["deaths_sum"] / cnt
            c_dm = cs["d_min_sum"] / cnt
            c_kp = cs["kp_sum"] / cnt
            c_imp = cs["imp_sum"] / cnt
            c_dpm = int(round(cs["dpm_sum"] / cnt))
            c_td = int(round(cs["td_sum"] / cnt))

            if cat == "Фарм / Нетворс":
                opp_part = f" vs визави {c_opp_gpm}" if c_opp_gpm > 0 else ""
                ev_txt = (
                    f"В играх на {cat_role_lbl}: GPM {c_gpm}{opp_part} ({c_cs:.1f} крипов/м) "
                    f"при ориентире роли ~{int(cat_bm['gpm_target'])} GPM."
                )
            elif cat == "Смерти":
                note_sup = "с минусовым импактом " if cat_is_sup else ""
                ev_txt = (
                    f"В играх на {cat_role_lbl}: {c_d:.1f} см. ({c_dm:.2f}/м) {note_sup}при IMP {c_imp:+.1f} "
                    f"(ориентир роли ≤ {cat_bm['d_min_target']:.2f} см/м)."
                )
            elif cat == "Участие в драках (KP)":
                ev_txt = (
                    f"В играх на {cat_role_lbl}: KP {c_kp:.0f}% "
                    f"(общий KP игрока {avg_kp:.0f}%, ориентир роли ≥ {int(cat_bm['kp_target'])}%)."
                )
            elif cat == "Импакт (IMP)":
                ev_txt = (
                    f"В этих играх средний IMP {c_imp:+.1f} (заметно ниже нормы роли 0; "
                    f"общий средний IMP игрока: {avg_imp:+.1f})."
                )
            elif cat == "Урон по вышкам":
                ev_txt = (
                    f"В играх на {cat_role_lbl} (28м+): всего {c_td:,} урона по строениям "
                    f"(ориентир роли ~{int(cat_bm.get('td_target', 3000)):,}).".replace(",", " ")
                )
            elif cat == "Урон по героям":
                ev_txt = (
                    f"В играх на {cat_role_lbl}: {c_dpm} урона/мин "
                    f"(ориентир роли ~{int(cat_bm.get('dpm_target', 550))} DPM)."
                )
            elif cat == "Сейв / утилити слоты":
                ev_txt = (
                    f"В играх на {cat_role_lbl} (28м+) не было сейв-артефакта "
                    "(Glimmer / Force Staff / Solar / Lotus / Eul)."
                )
            elif cat == "Защитные слоты":
                ev_txt = (
                    f"В играх на {cat_role_lbl} (30м+) без BKB / Linken / Manta при {c_d:.1f} смертях."
                )
            elif cat == "Линия (0–10м)":
                ln_wr = round(st["lane_won"] / st["lane_known"] * 100.0) if st["lane_known"] > 0 else 0
                ev_txt = (
                    f"Просадка на своей линии к 10-й минуте (общий % побед линии игрока: {ln_wr}%)."
                )
            else:
                ev_txt = f"Проявилось в {cnt} из {mc} матчей ({rate_pct:.0f}%)."

            tier_items.append(
                PlayerErrorTierItem(
                    tier="C",
                    category=cat,
                    count=cnt,
                    eligible_matches=mc,
                    rate_pct=rate_pct,
                    wr_with_error=wr_with,
                    wr_without_error=wr_without,
                    delta_wr=delta_wr,
                    priority_score=priority,
                    evidence_text=ev_txt,
                )
            )

        tier_items.sort(key=lambda x: (x.priority_score, x.count), reverse=True)
        for idx_t, ti in enumerate(tier_items):
            if (idx_t < 2 and ti.priority_score >= 34.0) or (idx_t == 0 and ti.priority_score >= 22.0):
                ti.tier = "S"
            elif ti.priority_score >= 20.0:
                ti.tier = "A"
            elif ti.priority_score >= 10.0:
                ti.tier = "B"
            else:
                ti.tier = "C"

        # Метрики-ориентиры строго под позицию игрока (саппортам не показываем фарм, Carry не штрафуем за KP)
        comparisons: list[PlayerMetricComparison] = []
        if main_pos in ("POSITION_1", "POSITION_2", "POSITION_3"):
            gpm_t = int(bm["gpm_target"])
            gpm_st = "good" if avg_gpm >= gpm_t * 0.96 else ("bad" if avg_gpm < gpm_t * 0.85 else "neutral")
            gpm_bm = f"норма ~{gpm_t}" + (f" · визави {opp_gpm_avg}" if has_opp else "")
            comparisons.append(PlayerMetricComparison("GPM (фарм)", str(avg_gpm), gpm_bm, gpm_st))

            cs_t = bm["cs_min_target"]
            cs_st = "good" if avg_cs_min >= cs_t * 0.95 else ("bad" if avg_cs_min < cs_t * 0.80 else "neutral")
            comparisons.append(PlayerMetricComparison("Крипы / мин", f"{avg_cs_min:.1f}", f"норма ~{cs_t:.1f}", cs_st))

            d_t = bm["d_min_target"]
            d_st = "good" if avg_d_min <= d_t * 1.05 else ("bad" if avg_d_min >= bm["d_min_bad"] * 0.92 else "neutral")
            d_bm = f"норма ≤ {d_t:.2f}/м" + (f" · визави {opp_deaths_avg:.1f}" if has_opp else "")
            comparisons.append(PlayerMetricComparison("Смерти / игру", f"{avg_deaths:.1f} ({avg_d_min:.2f}/м)", d_bm, d_st))

            if main_pos == "POSITION_1":
                td_t = int(bm["td_target"])
                td_st = "good" if avg_td >= td_t * 0.85 else ("bad" if avg_td < td_t * 0.50 else "neutral")
                td_bm = f"норма ~{td_t:,}".replace(",", " ") + (f" · визави {opp_td_avg:,}".replace(",", " ") if has_opp else "")
                comparisons.append(PlayerMetricComparison("Урон по вышкам", f"{avg_td:,}".replace(",", " "), td_bm, td_st))
            else:
                dpm_t = int(bm["dpm_target"])
                dpm_st = "good" if avg_dpm >= dpm_t * 0.92 else ("bad" if avg_dpm < dpm_t * 0.72 else "neutral")
                dpm_bm = f"норма ~{dpm_t}" + (f" · визави {opp_dpm_avg}" if has_opp else "")
                comparisons.append(PlayerMetricComparison("Урон / мин", f"{avg_dpm}", dpm_bm, dpm_st))

            if main_pos in ("POSITION_2", "POSITION_3"):
                kp_t = int(bm["kp_target"])
                kp_st = "good" if avg_kp >= kp_t * 0.95 else ("bad" if avg_kp < bm.get("kp_bad", 44.0) + 4 else "neutral")
                comparisons.append(PlayerMetricComparison("Участие (KP)", f"{avg_kp:.0f}%", f"норма ≥ {kp_t}%", kp_st))
        else:
            # Саппорты (Pos 4 / Pos 5) — оцениваем KP%, смерти по норме саппорта, сейв-слоты и свою линию!
            kp_t = int(bm["kp_target"])
            kp_st = "good" if avg_kp >= kp_t * 0.96 else ("bad" if avg_kp < bm.get("kp_bad", 48.0) + 4 else "neutral")
            kp_bm = f"норма ≥ {kp_t}%" + (f" · визави {opp_kp_avg:.0f}%" if has_opp else "")
            comparisons.append(PlayerMetricComparison("Участие (KP)", f"{avg_kp:.0f}%", kp_bm, kp_st))

            d_t = bm["d_min_target"]
            d_st = "good" if avg_d_min <= d_t * 1.05 else ("bad" if avg_d_min >= bm["d_min_bad"] * 0.90 else "neutral")
            d_bm = f"норма саппорта ≤ {d_t:.2f}/м" + (f" · визави {opp_deaths_avg:.1f}" if has_opp else "")
            comparisons.append(PlayerMetricComparison("Смерти / игру", f"{avg_deaths:.1f} ({avg_d_min:.2f}/м)", d_bm, d_st))

            if st["item_check_games"] > 0:
                save_pct = round(st["has_def_or_save"] / st["item_check_games"] * 100.0)
                sv_st = "good" if save_pct >= 75 else ("bad" if save_pct < 55 else "neutral")
                comparisons.append(PlayerMetricComparison("Сейв-слоты (28м+)", f"{save_pct}%", "норма ≥ 75% игр", sv_st))

            if st["lane_known"] > 0:
                ln_pct = round(st["lane_won"] / st["lane_known"] * 100.0)
                ln_st = "good" if ln_pct >= 48 else ("bad" if ln_pct < 32 else "neutral")
                ln_name = "Easy Lane" if main_pos == "POSITION_5" else "Hard Lane"
                comparisons.append(PlayerMetricComparison(f"Побед {ln_name}", f"{ln_pct}%", f"{st['lane_won']}В из {st['lane_known']}", ln_st))

        imp_st = "good" if avg_imp >= 2.0 else ("bad" if avg_imp <= -3.0 else "neutral")
        comparisons.append(PlayerMetricComparison("Средний IMP", f"{avg_imp:+.1f}", "норма ≥ 0.0", imp_st))

        if tier_items:
            top_item = tier_items[0]
            top_mk = f"[{top_item.tier}] {top_item.category}"
            dwr_part = f" ({top_item.delta_wr:+.0f}% к WR)" if top_item.delta_wr is not None else ""
            summary_reason = f"{top_item.category}: {top_item.rate_pct:.0f}% игр{dwr_part} — {top_item.evidence_text}"
        else:
            top_mk = "Стабильная игра"
            summary_reason = f"Критичных системных ошибок для роли {main_role_lbl} не выявлено."

        profiles.append(
            PlayerErrorProfile(
                steam_account_id=sid,
                player_name=st["name"],
                matches=mc,
                wins=st["wins"],
                win_rate=round(st["wins"] / mc * 100.0, 1),
                avg_imp=avg_imp,
                avg_deaths=avg_deaths,
                avg_kp_pct=avg_kp,
                avg_tower_dmg=avg_td,
                top_mistake=top_mk,
                main_position=main_pos,
                main_role_label=main_role_lbl,
                avg_gpm=avg_gpm,
                avg_cs_per_min=avg_cs_min,
                avg_dpm=avg_dpm,
                avg_deaths_per_min=avg_d_min,
                summary_reason=summary_reason,
                error_tier_list=tier_items[:6],
                metric_comparisons=comparisons[:5],
            )
        )
    profiles.sort(key=lambda p: (p.matches, p.avg_imp), reverse=True)

    duo_list = [
        (f"{a} + {b}", mc, round(wc / mc * 100.0, 1))
        for (a, b), (mc, wc) in duo_agg.items()
        if mc >= 3
    ]
    duo_list.sort(key=lambda x: (x[2], x[1]), reverse=True)

    return TeamErrorAnalytics(
        total_matches=total,
        wins=wins,
        losses=losses,
        win_rate=wr,
        five_stack_matches=len(five),
        five_stack_wr=_wr(five),
        party_small_matches=len(small_p),
        party_small_wr=_wr(small_p),
        solo_matches=len(solo),
        solo_wr=_wr(solo),
        throw_count=throw_count,
        comeback_count=comeback_count,
        avg_tower_dmg_wins=int(round(sum(td_wins) / len(td_wins))) if td_wins else 0,
        avg_tower_dmg_losses=int(round(sum(td_losses) / len(td_losses))) if td_losses else 0,
        loss_reasons=loss_reasons,
        player_profiles=profiles,
        duo_stats=duo_list[:6],
    )
