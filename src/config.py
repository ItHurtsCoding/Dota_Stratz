from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv, set_key

# Версия приложения (с каждым новым изменением +0.0.1; после 1.0.10 -> 1.1.0)
APP_VERSION = "1.6.1"

# Корневая директория для пользовательских данных (.env, data/dota_meta.db, images/)
# и директория встроенных ресурсов (assets/fonts, app_icon) — корректно работает и из Python, и из PyInstaller .exe
IS_FROZEN = bool(getattr(sys, "frozen", False))
PROJECT_ROOT = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)) if IS_FROZEN else PROJECT_ROOT

ASSETS_DIR = BUNDLE_ROOT / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "dota_meta.db"
_user_roster = DATA_DIR / "team_roster.json"
DEFAULT_TEAM_ROSTER_PATH = _user_roster if _user_roster.exists() else (BUNDLE_ROOT / "data" / "team_roster.json")
ENV_PATH = PROJECT_ROOT / ".env"

# Загружаем переменные окружения из .env (если существует)
load_dotenv(dotenv_path=ENV_PATH, override=False)

# Локальное хранилище иконок героев, предметов, способностей, аватаров и иконки приложения
IMAGES_DIR = Path(os.getenv("IMAGES_DIR", str(PROJECT_ROOT / "images")))
HERO_IMAGES_DIR = IMAGES_DIR / "heroes"
ITEM_IMAGES_DIR = IMAGES_DIR / "items"
ABILITY_IMAGES_DIR = IMAGES_DIR / "abilities"
AVATAR_IMAGES_DIR = IMAGES_DIR / "avatars"
_user_ico = IMAGES_DIR / "app_icon.ico"
_user_png = IMAGES_DIR / "app_icon.png"
APP_ICON_ICO = _user_ico if _user_ico.exists() else (BUNDLE_ROOT / "images" / "app_icon.ico")
APP_ICON_PNG = _user_png if _user_png.exists() else (BUNDLE_ROOT / "images" / "app_icon.png")

STRATZ_GRAPHQL_URL = "https://api.stratz.com/graphql"
STRATZ_API_PORTAL_URL = "https://stratz.com/api"
STRATZ_USER_AGENT = "STRATZ_API"

VALVE_HEROLIST_URL = "https://www.dota2.com/datafeed/herolist"
VALVE_HERODATA_URL = "https://www.dota2.com/datafeed/herodata"
VALVE_ITEMLIST_URL = "https://www.dota2.com/datafeed/itemlist"
VALVE_PATCHNOTES_LIST_URL = "https://www.dota2.com/datafeed/patchnoteslist"

HERO_ICON_URLS: tuple[str, ...] = (
    "https://cdn.fastly.steamstatic.com/apps/dota2/images/dota_react/heroes/{slug}.png",
    "https://cdn.stratz.com/images/dota2/heroes/{slug}_horz.png",
)
ITEM_ICON_URLS: tuple[str, ...] = (
    "https://cdn.fastly.steamstatic.com/apps/dota2/images/dota_react/items/{slug}.png",
    "https://cdn.stratz.com/images/dota2/items/{slug}.png",
)
ABILITY_ICON_URLS: tuple[str, ...] = (
    "https://cdn.fastly.steamstatic.com/apps/dota2/images/dota_react/abilities/{slug}.png",
    "https://cdn.stratz.com/images/dota2/abilities/{slug}.png",
)

# Реальные лимиты Default Token STRATZ (подтверждены по заголовкам X-RateLimit-Limit-*)
STRATZ_LIMIT_PER_SECOND = 8
STRATZ_LIMIT_PER_MINUTE = 150
STRATZ_LIMIT_PER_HOUR = 1500
STRATZ_LIMIT_PER_DAY = 15000


@dataclass(frozen=True)
class GameModeOption:
    code: str            # Внутренний код и STRATZ GameModeEnumType
    label: str           # Отображаемое имя в UI
    dota_mode_id: int    # Числовой ID режима в Valve / PlayerMatchesRequestType


# Поддерживаемые режимы игры (код -> UI -> числовой ID для запросов игрока)
GAME_MODES: tuple[GameModeOption, ...] = (
    GameModeOption("ALL_PICK_RANKED", "Ranked All Pick", 22),
    GameModeOption("ALL_PICK", "All Pick (Unranked)", 1),
    GameModeOption("SINGLE_DRAFT", "Single Draft", 4),
    GameModeOption("TURBO", "Turbo", 23),
    GameModeOption("CAPTAINS_MODE", "Captains Mode", 2),
    GameModeOption("RANDOM_DRAFT", "Random Draft", 3),
    GameModeOption("ALL_RANDOM", "All Random", 5),
)

GAME_MODES_BY_CODE: dict[str, GameModeOption] = {m.code: m for m in GAME_MODES}

# Фильтр рангов (STRATZ RankBracket)
BRACKET_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ALL", "Все ранги"),
    ("IMMORTAL", "Immortal"),
    ("DIVINE", "Divine"),
    ("ANCIENT", "Ancient"),
    ("LEGEND", "Legend"),
    ("ARCHON", "Archon"),
    ("CRUSADER", "Crusader"),
    ("GUARDIAN", "Guardian"),
    ("HERALD", "Herald"),
)

# Маппинг RankBracket -> RankBracketBasicEnum (требуется для heroStats.itemFullPurchase)
BRACKET_TO_BASIC_BRACKET: dict[str, str] = {
    "HERALD": "HERALD_GUARDIAN",
    "GUARDIAN": "HERALD_GUARDIAN",
    "CRUSADER": "CRUSADER_ARCHON",
    "ARCHON": "CRUSADER_ARCHON",
    "LEGEND": "LEGEND_ANCIENT",
    "ANCIENT": "LEGEND_ANCIENT",
    "DIVINE": "DIVINE_IMMORTAL",
    "IMMORTAL": "DIVINE_IMMORTAL",
}

# Фильтр позиций (STRATZ MatchPlayerPositionType)
POSITION_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ALL", "Все позиции"),
    ("POSITION_1", "Pos 1 (Carry)"),
    ("POSITION_2", "Pos 2 (Mid)"),
    ("POSITION_3", "Pos 3 (Offlane)"),
    ("POSITION_4", "Pos 4 (Soft Support)"),
    ("POSITION_5", "Pos 5 (Hard Support)"),
)

PRIMARY_ATTR_MAP: dict[str, str] = {
    "str": "Сила",
    "agi": "Ловкость",
    "int": "Интеллект",
    "all": "Универсал",
    "0": "Сила",
    "1": "Ловкость",
    "2": "Интеллект",
    "3": "Универсал",
}

MEDAL_TIERS: dict[int, str] = {
    1: "Herald",
    2: "Guardian",
    3: "Crusader",
    4: "Archon",
    5: "Legend",
    6: "Ancient",
    7: "Divine",
    8: "Immortal",
}


def format_season_rank(season_rank: int | None) -> str:
    """Конвертирует числовой ранг STRATZ (например 73 -> Divine 3, 80 -> Immortal)."""
    if not season_rank or season_rank <= 0:
        return "Без ранга"
    tier = season_rank // 10
    star = season_rank % 10
    tier_name = MEDAL_TIERS.get(tier, f"Rank {season_rank}")
    if tier == 8:
        return "Immortal"
    return f"{tier_name} {star}" if star > 0 else tier_name


# Приблизительные пороги MMR для медалей Dota 2 (линейный индекс 0..35: Herald 1 .. Immortal)
MEDAL_STEP_MMR: tuple[int, ...] = (
    150, 300, 460, 610, 770,        # Herald 1–5 (0..4)
    920, 1080, 1230, 1390, 1540,    # Guardian 1–5 (5..9)
    1700, 1850, 2000, 2150, 2310,   # Crusader 1–5 (10..14)
    2460, 2620, 2770, 2930, 3080,   # Archon 1–5 (15..19)
    3230, 3390, 3540, 3700, 3850,   # Legend 1–5 (20..24)
    4000, 4160, 4310, 4460, 4620,   # Ancient 1–5 (25..29)
    4820, 5020, 5220, 5420, 5620,   # Divine 1–5 (30..34)
    6000,                           # Immortal (35)
)


def _season_rank_to_step(season_rank: int) -> int:
    tier = season_rank // 10
    star = season_rank % 10
    if tier >= 8:
        return 35
    if tier < 1:
        return 0
    clamped_star = max(1, min(5, star if star > 0 else 1))
    return (tier - 1) * 5 + (clamped_star - 1)


def _step_to_season_rank(step: int) -> int:
    s = max(0, min(35, int(step)))
    if s >= 35:
        return 80
    tier = (s // 5) + 1
    star = (s % 5) + 1
    return tier * 10 + star


def compute_average_team_rank(season_ranks: list[int | None]) -> tuple[str, int, str]:
    """
    Вычисляет средний рейтинг команды по корректной 5-звёздочной шкале медалей Dota 2.
    Возвращает: (название средней медали, ~средний MMR, строка диапазона 'Min – Max').
    """
    valid = [int(r) for r in season_ranks if r is not None and int(r) >= 11]
    if not valid:
        return "Без ранга", 0, ""

    steps = [_season_rank_to_step(r) for r in valid]
    avg_step = int(round(sum(steps) / len(steps)))
    avg_medal = format_season_rank(_step_to_season_rank(avg_step))
    avg_mmr = int(round(sum(MEDAL_STEP_MMR[st] for st in steps) / len(steps) / 10.0) * 10)

    min_medal = format_season_rank(_step_to_season_rank(min(steps)))
    max_medal = format_season_rank(_step_to_season_rank(max(steps)))
    spread = min_medal if min_medal == max_medal else f"{min_medal} – {max_medal}"
    return avg_medal, avg_mmr, spread


def format_relative_time(utc_iso: str) -> str:
    """Преобразует UTC-строку 'YYYY-MM-DD HH:MM:SS' в понятный локальный формат."""
    if not utc_iso or utc_iso == "Никогда":
        return "еще не обновлялось"
    try:
        dt_utc = datetime.strptime(utc_iso.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return utc_iso
    now_utc = datetime.now(timezone.utc)
    diff_sec = max(0, int((now_utc - dt_utc).total_seconds()))
    if diff_sec < 60:
        return "только что"
    if diff_sec < 3600:
        return f"{diff_sec // 60} мин назад"
    if diff_sec < 86400:
        hours = diff_sec // 3600
        return f"{hours} ч назад"
    local_dt = dt_utc.astimezone()
    return local_dt.strftime("%d.%m в %H:%M")


def compute_meta_tier(win_rate: float, pick_rate: float, delta: float) -> str:
    """Вычисляет базовый тир героя (S / A / B / C / D) по винрейту, популярности и тренду."""
    score = (win_rate - 50.0) * 2.0 + min(pick_rate, 20.0) * 0.14 + max(-2.0, min(delta, 2.5)) * 0.6
    if win_rate >= 53.0 or score >= 6.8:
        return "S"
    if win_rate >= 51.2 or score >= 3.2:
        return "A"
    if win_rate >= 49.0 or score >= -1.0:
        return "B"
    if win_rate >= 46.8 or score >= -5.0:
        return "C"
    return "D"


META_TIER_ORDER: dict[str, int] = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1, "": 0}


def compute_position_meta_tier(
    win_rate: float,
    match_count: int,
    total_slice_picks: int,
    win_rate_delta: float,
    position_id: str = "ALL",
    hero_role_share_pct: float | None = None,
) -> tuple[str, float, bool]:
    """
    Умный позиционный тир-алгоритм для вкладки «Мета и билды».
    Возвращает: (tier: 'S'|'A'|'B'|'C'|'D'|'', sort_score, is_off_role).
    - Для конкретной позиции (Pos 1–5) герои с малой долей матчей на роли (<0.45% пиков роли)
      или непрофильной долей (<5% собственных игр героя на этой роли — например Ringmaster Pos 3)
      НЕ получают иконку тира (tier='') и опускаются в самый низ списка.
    - Для профильных героев учитывает сглаженный WR, популярность на роли, тренд 3д и профильность.
    """
    pos_share_pct = (match_count / max(1, total_slice_picks)) * 100.0

    if position_id != "ALL":
        too_few_on_role = total_slice_picks >= 10000 and (pos_share_pct < 0.45 or match_count < 120)
        off_profile_role = hero_role_share_pct is not None and hero_role_share_pct < 5.0
        if too_few_on_role or off_profile_role:
            # Без иконки тира и далеко внизу таблицы
            sub = (hero_role_share_pct or 0.0) * 0.1 + pos_share_pct
            return "", -1000.0 + sub, True

    # Байесовское сглаживание винрейта к 50%, чтобы малая выборка не залетала в S-тир
    prior_m = max(350.0, total_slice_picks * 0.004) if total_slice_picks >= 10000 else 100.0
    wins_est = match_count * (win_rate / 100.0)
    smoothed_wr = ((wins_est + prior_m * 0.5) / (match_count + prior_m)) * 100.0

    wr_term = (smoothed_wr - 50.0) * 5.0
    if position_id != "ALL":
        share_term = min(24.0, pos_share_pct * 3.6)
        niche_penalty = -8.0 if (total_slice_picks >= 10000 and pos_share_pct < 1.0) else 0.0
        affinity_term = 0.0
        if hero_role_share_pct is not None:
            if hero_role_share_pct >= 30.0:
                affinity_term = 3.0
            elif hero_role_share_pct < 12.0:
                affinity_term = -6.0
    else:
        share_term = min(22.0, pos_share_pct * 9.0)
        niche_penalty = -6.0 if (total_slice_picks >= 50000 and pos_share_pct < 0.25) else 0.0
        affinity_term = 0.0

    delta_term = max(-4.0, min(5.0, win_rate_delta * 1.4))
    score = max(10.0, min(100.0, 44.0 + wr_term + share_term + delta_term + affinity_term + niche_penalty))

    if score >= 82.0:
        tier = "S"
    elif score >= 68.0:
        tier = "A"
    elif score >= 54.0:
        tier = "B"
    elif score >= 40.0:
        tier = "C"
    else:
        tier = "D"

    sort_score = META_TIER_ORDER[tier] * 1000.0 + score
    return tier, sort_score, False


STEAM_ID64_BASE = 76561197960265728


def steam_id32_to_64(steam_account_id: int) -> int:
    """Конвертирует 32-битный Steam Account ID (Friend ID) в 64-битный SteamID64."""
    sid = int(steam_account_id)
    if sid <= 0:
        return 0
    return sid if sid >= STEAM_ID64_BASE else (sid + STEAM_ID64_BASE)


def normalize_steam_id32(raw_value: str | int) -> int:
    """
    Принимает SteamID32 (Friend ID), SteamID64 или ссылку STRATZ/Dotabuff/OpenDota/Steam
    и возвращает 32-битный Steam Account ID.
    """
    text = str(raw_value).strip()
    if not text:
        raise ValueError("Пустой Steam Account ID")

    # Поддержка ссылок вида https://stratz.com/players/884797802 или .../profiles/7656119...
    url_match = re.search(r"(?:players|profiles)/(\d+)", text)
    if url_match:
        text = url_match.group(1)

    if not text.isdigit():
        raise ValueError(f"Некорректный Steam Account ID: {raw_value}")

    val = int(text)
    steam64_base = 76561197960265728
    if val >= steam64_base:
        val -= steam64_base
    if val <= 0 or val > 4294967295:
        raise ValueError(f"Некорректный Steam Account ID: {raw_value}")
    return val


def get_stratz_token() -> str:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    raw = os.getenv("STRATZ_API_TOKEN", "").strip()
    if not raw or len(raw) < 20 or raw.lower().startswith(("your_", "paste_", "put_", "replace_")):
        return ""
    return raw


def save_stratz_token(token: str) -> None:
    token = token.strip()
    if not ENV_PATH.exists():
        ENV_PATH.write_text(
            "STRATZ_API_TOKEN=\nAUTO_SYNC_ON_STARTUP=true\nCACHE_TTL_MINUTES=60\n",
            encoding="utf-8",
        )
    set_key(str(ENV_PATH), "STRATZ_API_TOKEN", token)
    os.environ["STRATZ_API_TOKEN"] = token


def save_env_setting(key: str, value: str) -> None:
    if not ENV_PATH.exists():
        ENV_PATH.write_text(
            "STRATZ_API_TOKEN=\nAUTO_SYNC_ON_STARTUP=true\nCACHE_TTL_MINUTES=60\n",
            encoding="utf-8",
        )
    set_key(str(ENV_PATH), key, value)
    os.environ[key] = value


def get_auto_sync_on_startup() -> bool:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    return os.getenv("AUTO_SYNC_ON_STARTUP", "true").strip().lower() in {"1", "true", "yes", "on"}


def get_cache_ttl_minutes() -> int:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    try:
        return max(1, int(os.getenv("CACHE_TTL_MINUTES", "60")))
    except ValueError:
        return 60
