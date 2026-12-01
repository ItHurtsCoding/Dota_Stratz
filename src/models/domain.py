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


@dataclass
class TeamMatchPlayer:
    match_id: int
    steam_account_id: int
    alias_name: str
    persona_name: str
    hero_id: int
    hero_name: str
    hero_internal_name: str
    is_radiant: bool
    is_victory: bool
    position: str
    lane: str
    imp: int
    award: str
    kills: int
    deaths: int
    assists: int
    last_hits: int
    denies: int
    networth: int
    gpm: int
    xpm: int
    hero_damage: int
    tower_damage: int
    item_ids: list[int] = field(default_factory=list)
    item_internal_names: list[str] = field(default_factory=list)
    is_our_stack: bool = False
    season_rank: int | None = None


@dataclass
class TeamMatch:
    match_id: int
    start_timestamp: int
    duration_seconds: int
    game_mode: str
    actual_rank: int | None
    team_is_radiant: bool
    is_victory: bool
    is_parsed: bool
    draft_wr_pct: float | None
    nw_lead_10m: int | None
    nw_lead_end: int | None
    top_lane: str      # STOMP | WIN | TIE | LOSS | STOMPED | UNKNOWN
    mid_lane: str
    bot_lane: str
    verdict_tag: str
    verdict_reason: str
    avg_imp: float
    updated_at: str = ""
    players: list[TeamMatchPlayer] = field(default_factory=list)
    all_players: list[TeamMatchPlayer] = field(default_factory=list)
    nw_leads: list[int] = field(default_factory=list)
    xp_leads: list[int] = field(default_factory=list)
    xp_lead_end: int | None = None
    win_rates: list[float] = field(default_factory=list)        # Поминутный шанс победы нашей команды (0..100%)
    our_kills_by_min: list[int] = field(default_factory=list)   # Убийства нашей команды по минутам
    enemy_kills_by_min: list[int] = field(default_factory=list) # Убийства врагов по минутам
    events: list[dict] = field(default_factory=list)            # Ключевые события: FIRST_BLOOD, TOWER, BARRACKS, TEAMFIGHT, SWING


@dataclass
class BuildItemStep:
    item_id: int
    item_name: str
    item_internal_name: str
    avg_minute: int
    match_count: int
    win_rate: float


@dataclass
class BuildSkillStep:
    level: int
    ability_id: int
    ability_name: str
    ability_slug: str


@dataclass
class BuildTalentChoice:
    ability_id: int
    label: str
    match_count: int
    win_rate: float
    pick_pct: float
    is_recommended: bool = False


@dataclass
class BuildTalentTier:
    level: int  # 10, 15, 20, 25
    left: BuildTalentChoice
    right: BuildTalentChoice


@dataclass
class HeroProBuild:
    hero_id: int
    hero_name: str
    hero_internal_name: str
    bracket_basic: str
    position_id: str
    match_count: int
    win_rate: float
    starting_items: list[BuildItemStep] = field(default_factory=list)
    skill_order: list[BuildSkillStep] = field(default_factory=list)
    core_items: list[BuildItemStep] = field(default_factory=list)
    situational_items: list[BuildItemStep] = field(default_factory=list)
    talents: list[BuildTalentTier] = field(default_factory=list)
    updated_at: str = ""


@dataclass
class RoleMetaEntry:
    """Строка героя в 5-колоночной витрине 7000+ MMR Meta (как на Dota2ProTracker)."""

    hero_id: int
    hero_name: str
    hero_internal_name: str
    position_id: str  # POSITION_1 .. POSITION_5
    match_count: int
    win_count: int
    win_rate: float
    rating: int       # 0..100
    tier: str         # S / A / B / C / D
    build_items: list[dict] = field(default_factory=list)  # [{item_id, item_name, item_internal_name}]
    build_win_rate: float | None = None
    updated_at: str = ""

