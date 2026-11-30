from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv, set_key

# Корневая директория проекта (E:\stratz)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "dota_meta.db"
ENV_PATH = PROJECT_ROOT / ".env"

# Загружаем переменные окружения из .env (если существует)
load_dotenv(dotenv_path=ENV_PATH, override=False)

# Локальное хранилище иконок героев и предметов (по умолчанию D:\images)
IMAGES_DIR = Path(os.getenv("IMAGES_DIR", r"D:\images"))
HERO_IMAGES_DIR = IMAGES_DIR / "heroes"
ITEM_IMAGES_DIR = IMAGES_DIR / "items"

STRATZ_GRAPHQL_URL = "https://api.stratz.com/graphql"
STRATZ_USER_AGENT = "STRATZ_API"

VALVE_HEROLIST_URL = "https://www.dota2.com/datafeed/herolist"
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

# Фильтр позиций (STRATZ MatchPlayerPositionType)
POSITION_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ALL", "Все позиции"),
    ("POSITION_1", "Pos 1 (Керри)"),
    ("POSITION_2", "Pos 2 (Мид)"),
    ("POSITION_3", "Pos 3 (Оффлейн)"),
    ("POSITION_4", "Pos 4 (Софт-саппорт)"),
    ("POSITION_5", "Pos 5 (Хард-саппорт)"),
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
    """Конвертирует числовой ранг STRATZ (например 73 -> Divine III, 80 -> Immortal)."""
    if not season_rank or season_rank <= 0:
        return "Без ранга"
    tier = season_rank // 10
    star = season_rank % 10
    tier_name = MEDAL_TIERS.get(tier, f"Rank {season_rank}")
    if tier == 8:
        return "Immortal"
    return f"{tier_name} {star}" if star > 0 else tier_name


def normalize_steam_id32(raw_value: str | int) -> int:
    """Принимает SteamID32 (Friend ID) или SteamID64 и возвращает SteamID32."""
    val = int(str(raw_value).strip())
    steam64_base = 76561197960265728
    if val >= steam64_base:
        val -= steam64_base
    if val <= 0 or val > 4294967295:
        raise ValueError(f"Некорректный Steam Account ID: {raw_value}")
    return val


def get_stratz_token() -> str:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    return os.getenv("STRATZ_API_TOKEN", "").strip()


def save_stratz_token(token: str) -> None:
    token = token.strip()
    if not ENV_PATH.exists():
        ENV_PATH.write_text(
            "STRATZ_API_TOKEN=\nAUTO_SYNC_ON_STARTUP=true\nCACHE_TTL_MINUTES=60\n",
            encoding="utf-8",
        )
    set_key(str(ENV_PATH), "STRATZ_API_TOKEN", token)
    os.environ["STRATZ_API_TOKEN"] = token


def get_auto_sync_on_startup() -> bool:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    return os.getenv("AUTO_SYNC_ON_STARTUP", "true").strip().lower() in {"1", "true", "yes", "on"}


def get_cache_ttl_minutes() -> int:
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    try:
        return max(1, int(os.getenv("CACHE_TTL_MINUTES", "60")))
    except ValueError:
        return 60
