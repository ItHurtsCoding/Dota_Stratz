from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Hero:
    hero_id: int
    name: str
    display_name: str
    ru_name: str = ""
    primary_attr: str = ""
    is_new: bool = False
    updated_at: str = ""

    @property
    def label(self) -> str:
        return self.ru_name or self.display_name or self.name or f"Hero #{self.hero_id}"


@dataclass
class PatchInfo:
    version: str
    release_timestamp: int = 0
    is_latest: bool = False


@dataclass
class Item:
    item_id: int
    name: str
    display_name: str
    ru_name: str = ""
    is_recipe: bool = False
    updated_at: str = ""

    @property
    def label(self) -> str:
        return self.display_name or self.ru_name or self.name or f"Item #{self.item_id}"


@dataclass
class HeroItemBuildRow:
    hero_id: int
    item_id: int
    item_name: str
    item_internal_name: str
    bracket_id: str
    position_id: str
    match_count: int
    win_count: int
    win_rate: float
    avg_minute: float
    updated_at: str = ""


@dataclass
class MetaHeroRow:
    hero_id: int
    hero_name: str
    primary_attr: str
    is_new: bool
    game_mode: str
    bracket_id: str
    position_id: str
    match_count: int
    win_count: int
    win_rate: float
    pick_rate: float
    win_rate_delta: float
    updated_at: str
    hero_internal_name: str = ""


@dataclass
class TeamMember:
    steam_account_id: int
    custom_name: str
    role_note: str = ""
    created_at: str = ""
    slot: int = 0
    selected_hero_id: int = 0
    avatar_url: str = ""


@dataclass
class PlayerModeSummary:
    steam_account_id: int
    custom_name: str
    role_note: str
    persona_name: str
    season_rank: int | None
    game_mode: str
    match_count: int
    win_count: int
    win_rate: float
    top_hero_name: str = "—"
    updated_at: str = ""
    top_hero_internal_name: str = ""
    slot: int = 0
    selected_hero_id: int = 0
    selected_hero_name: str = ""
    selected_hero_internal_name: str = ""
    selected_hero_wr: float | None = None
    selected_hero_matches: int = 0
    selected_hero_meta_wr: float | None = None
    avatar_url: str = ""

    @property
    def display_name(self) -> str:
        if self.custom_name and self.persona_name and self.custom_name != self.persona_name:
            return f"{self.custom_name} ({self.persona_name})"
        return self.custom_name or self.persona_name or str(self.steam_account_id)


@dataclass
class PlayerHeroStat:
    steam_account_id: int
    game_mode: str
    hero_id: int
    hero_name: str
    match_count: int
    win_count: int
    win_rate: float
    imp: float = 0.0
    updated_at: str = ""
    hero_internal_name: str = ""
    meta_win_rate: float | None = None


@dataclass
class ApiUsageSummary:
    stratz_last_hour: int = 0
    stratz_today: int = 0
    stratz_total: int = 0
    valve_today: int = 0
    last_error: str = ""
    last_sync_meta: str = ""
    last_sync_team: str = ""
    last_sync_constants: str = ""


@dataclass
class SyncReport:
    ok: bool
    message: str
    api_calls_made: int = 0
    heroes_updated: int = 0
    meta_rows_updated: int = 0
    team_players_updated: int = 0
    warnings: list[str] = field(default_factory=list)
