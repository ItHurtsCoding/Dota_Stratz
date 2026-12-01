from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from src.config import DB_PATH
from src.models.domain import (
    ApiUsageSummary,
    BuildItemStep,
    BuildSkillStep,
    BuildTalentChoice,
    BuildTalentTier,
    Hero,
    HeroItemBuildRow,
    HeroProBuild,
    Item,
    MetaHeroRow,
    PatchInfo,
    PlayerHeroStat,
    PlayerModeSummary,
    RoleMetaEntry,
    TeamMatch,
    TeamMatchPlayer,
    TeamMember,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class DatabaseManager:
    """Локальная SQLite БД: кэширует героев, патчи, мету, команду и расход API."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS heroes (
                    hero_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    ru_name TEXT NOT NULL DEFAULT '',
                    primary_attr TEXT NOT NULL DEFAULT '',
                    is_new INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS patches (
                    version TEXT PRIMARY KEY,
                    release_timestamp INTEGER NOT NULL DEFAULT 0,
                    is_latest INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS items (
                    item_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    ru_name TEXT NOT NULL DEFAULT '',
                    is_recipe INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS meta_hero_items (
                    hero_id INTEGER NOT NULL,
                    bracket_id TEXT NOT NULL,
                    position_id TEXT NOT NULL,
                    item_id INTEGER NOT NULL,
                    match_count INTEGER NOT NULL DEFAULT 0,
                    win_count INTEGER NOT NULL DEFAULT 0,
                    win_rate REAL NOT NULL DEFAULT 0.0,
                    avg_minute REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (hero_id, bracket_id, position_id, item_id)
                );

                CREATE INDEX IF NOT EXISTS idx_meta_hero_items
                    ON meta_hero_items (hero_id, bracket_id, position_id);

                CREATE TABLE IF NOT EXISTS meta_hero_stats (
                    hero_id INTEGER NOT NULL,
                    game_mode TEXT NOT NULL,
                    bracket_id TEXT NOT NULL,
                    position_id TEXT NOT NULL,
                    match_count INTEGER NOT NULL DEFAULT 0,
                    win_count INTEGER NOT NULL DEFAULT 0,
                    win_rate REAL NOT NULL DEFAULT 0.0,
                    pick_rate REAL NOT NULL DEFAULT 0.0,
                    win_rate_delta REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (hero_id, game_mode, bracket_id, position_id)
                );

                CREATE INDEX IF NOT EXISTS idx_meta_filter
                    ON meta_hero_stats (game_mode, bracket_id, position_id);

                CREATE TABLE IF NOT EXISTS team_members (
                    steam_account_id INTEGER PRIMARY KEY,
                    custom_name TEXT NOT NULL,
                    role_note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    slot INTEGER NOT NULL DEFAULT 0,
                    selected_hero_id INTEGER NOT NULL DEFAULT 0,
                    avatar_url TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS player_mode_stats (
                    steam_account_id INTEGER NOT NULL,
                    game_mode TEXT NOT NULL,
                    persona_name TEXT NOT NULL DEFAULT '',
                    season_rank INTEGER,
                    match_count INTEGER NOT NULL DEFAULT 0,
                    win_count INTEGER NOT NULL DEFAULT 0,
                    win_rate REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (steam_account_id, game_mode),
                    FOREIGN KEY (steam_account_id)
                        REFERENCES team_members (steam_account_id)
                        ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS player_hero_stats (
                    steam_account_id INTEGER NOT NULL,
                    game_mode TEXT NOT NULL,
                    hero_id INTEGER NOT NULL,
                    match_count INTEGER NOT NULL DEFAULT 0,
                    win_count INTEGER NOT NULL DEFAULT 0,
                    win_rate REAL NOT NULL DEFAULT 0.0,
                    imp REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (steam_account_id, game_mode, hero_id),
                    FOREIGN KEY (steam_account_id)
                        REFERENCES team_members (steam_account_id)
                        ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS api_usage_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status_code INTEGER NOT NULL DEFAULT 0,
                    cost_units INTEGER NOT NULL DEFAULT 1,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_api_usage_time
                    ON api_usage_log (provider, created_at);

                CREATE TABLE IF NOT EXISTS app_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS team_matches (
                    match_id INTEGER PRIMARY KEY,
                    start_timestamp INTEGER NOT NULL DEFAULT 0,
                    duration_seconds INTEGER NOT NULL DEFAULT 0,
                    game_mode TEXT NOT NULL DEFAULT '',
                    actual_rank INTEGER,
                    team_is_radiant INTEGER NOT NULL DEFAULT 1,
                    is_victory INTEGER NOT NULL DEFAULT 0,
                    is_parsed INTEGER NOT NULL DEFAULT 0,
                    draft_wr_pct REAL,
                    nw_lead_10m INTEGER,
                    nw_lead_end INTEGER,
                    xp_lead_end INTEGER,
                    nw_leads_json TEXT NOT NULL DEFAULT '[]',
                    xp_leads_json TEXT NOT NULL DEFAULT '[]',
                    win_rates_json TEXT NOT NULL DEFAULT '[]',
                    our_kills_json TEXT NOT NULL DEFAULT '[]',
                    enemy_kills_json TEXT NOT NULL DEFAULT '[]',
                    events_json TEXT NOT NULL DEFAULT '[]',
                    top_lane TEXT NOT NULL DEFAULT 'UNKNOWN',
                    mid_lane TEXT NOT NULL DEFAULT 'UNKNOWN',
                    bot_lane TEXT NOT NULL DEFAULT 'UNKNOWN',
                    verdict_tag TEXT NOT NULL DEFAULT '',
                    verdict_reason TEXT NOT NULL DEFAULT '',
                    avg_imp REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_team_matches_time
                    ON team_matches (start_timestamp DESC);

                CREATE TABLE IF NOT EXISTS team_match_players (
                    match_id INTEGER NOT NULL,
                    steam_account_id INTEGER NOT NULL,
                    hero_id INTEGER NOT NULL,
                    is_radiant INTEGER NOT NULL DEFAULT 1,
                    is_victory INTEGER NOT NULL DEFAULT 0,
                    is_our_stack INTEGER NOT NULL DEFAULT 0,
                    persona_name TEXT NOT NULL DEFAULT '',
                    season_rank INTEGER,
                    position TEXT NOT NULL DEFAULT '',
                    lane TEXT NOT NULL DEFAULT '',
                    imp INTEGER NOT NULL DEFAULT 0,
                    award TEXT NOT NULL DEFAULT '',
                    kills INTEGER NOT NULL DEFAULT 0,
                    deaths INTEGER NOT NULL DEFAULT 0,
                    assists INTEGER NOT NULL DEFAULT 0,
                    last_hits INTEGER NOT NULL DEFAULT 0,
                    denies INTEGER NOT NULL DEFAULT 0,
                    networth INTEGER NOT NULL DEFAULT 0,
                    gpm INTEGER NOT NULL DEFAULT 0,
                    xpm INTEGER NOT NULL DEFAULT 0,
                    hero_damage INTEGER NOT NULL DEFAULT 0,
                    tower_damage INTEGER NOT NULL DEFAULT 0,
                    item_ids_csv TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (match_id, steam_account_id, hero_id),
                    FOREIGN KEY (match_id) REFERENCES team_matches (match_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS hero_pro_builds (
                    hero_id INTEGER NOT NULL,
                    bracket_basic TEXT NOT NULL,
                    position_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (hero_id, bracket_basic, position_id)
                );

                CREATE TABLE IF NOT EXISTS overview_role_meta (
                    game_mode TEXT NOT NULL,
                    position_id TEXT NOT NULL,
                    rank_order INTEGER NOT NULL,
                    hero_id INTEGER NOT NULL,
                    match_count INTEGER NOT NULL DEFAULT 0,
                    win_count INTEGER NOT NULL DEFAULT 0,
                    win_rate REAL NOT NULL DEFAULT 0.0,
                    rating INTEGER NOT NULL DEFAULT 50,
                    tier TEXT NOT NULL DEFAULT 'B',
                    build_items_json TEXT NOT NULL DEFAULT '[]',
                    build_win_rate REAL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (game_mode, position_id, hero_id)
                );

                CREATE INDEX IF NOT EXISTS idx_overview_role_meta
                    ON overview_role_meta (game_mode, position_id, rank_order);

                CREATE TABLE IF NOT EXISTS hero_matchups (
                    hero_id INTEGER NOT NULL,
                    bracket_basic TEXT NOT NULL,
                    with_json TEXT NOT NULL DEFAULT '[]',
                    vs_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (hero_id, bracket_basic)
                );

                CREATE TABLE IF NOT EXISTS match_deep_stats (
                    match_id INTEGER PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            # Безопасная миграция team_members
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(team_members)").fetchall()
            }
            if "slot" not in cols:
                conn.execute("ALTER TABLE team_members ADD COLUMN slot INTEGER NOT NULL DEFAULT 0")
            if "selected_hero_id" not in cols:
                conn.execute(
                    "ALTER TABLE team_members ADD COLUMN selected_hero_id INTEGER NOT NULL DEFAULT 0"
                )
            if "avatar_url" not in cols:
                conn.execute(
                    "ALTER TABLE team_members ADD COLUMN avatar_url TEXT NOT NULL DEFAULT ''"
                )

            # Безопасная миграция team_matches (графики NW/XP)
            tm_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(team_matches)").fetchall()
            }
            if "xp_lead_end" not in tm_cols:
                conn.execute("ALTER TABLE team_matches ADD COLUMN xp_lead_end INTEGER")
            if "nw_leads_json" not in tm_cols:
                conn.execute("ALTER TABLE team_matches ADD COLUMN nw_leads_json TEXT NOT NULL DEFAULT '[]'")
            if "xp_leads_json" not in tm_cols:
                conn.execute("ALTER TABLE team_matches ADD COLUMN xp_leads_json TEXT NOT NULL DEFAULT '[]'")
            if "win_rates_json" not in tm_cols:
                conn.execute("ALTER TABLE team_matches ADD COLUMN win_rates_json TEXT NOT NULL DEFAULT '[]'")
            if "our_kills_json" not in tm_cols:
                conn.execute("ALTER TABLE team_matches ADD COLUMN our_kills_json TEXT NOT NULL DEFAULT '[]'")
            if "enemy_kills_json" not in tm_cols:
                conn.execute("ALTER TABLE team_matches ADD COLUMN enemy_kills_json TEXT NOT NULL DEFAULT '[]'")
            if "events_json" not in tm_cols:
                conn.execute("ALTER TABLE team_matches ADD COLUMN events_json TEXT NOT NULL DEFAULT '[]'")

            # Безопасная миграция team_match_players (хранение всех 10 игроков без FK на team_members)
            tmp_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(team_match_players)").fetchall()
            }
            if "is_our_stack" not in tmp_cols:
                conn.executescript(
                    """
                    ALTER TABLE team_match_players RENAME TO team_match_players_old;
                    CREATE TABLE team_match_players (
                        match_id INTEGER NOT NULL,
                        steam_account_id INTEGER NOT NULL,
                        hero_id INTEGER NOT NULL,
                        is_radiant INTEGER NOT NULL DEFAULT 1,
                        is_victory INTEGER NOT NULL DEFAULT 0,
                        is_our_stack INTEGER NOT NULL DEFAULT 0,
                        persona_name TEXT NOT NULL DEFAULT '',
                        season_rank INTEGER,
                        position TEXT NOT NULL DEFAULT '',
                        lane TEXT NOT NULL DEFAULT '',
                        imp INTEGER NOT NULL DEFAULT 0,
                        award TEXT NOT NULL DEFAULT '',
                        kills INTEGER NOT NULL DEFAULT 0,
                        deaths INTEGER NOT NULL DEFAULT 0,
                        assists INTEGER NOT NULL DEFAULT 0,
                        last_hits INTEGER NOT NULL DEFAULT 0,
                        denies INTEGER NOT NULL DEFAULT 0,
                        networth INTEGER NOT NULL DEFAULT 0,
                        gpm INTEGER NOT NULL DEFAULT 0,
                        xpm INTEGER NOT NULL DEFAULT 0,
                        hero_damage INTEGER NOT NULL DEFAULT 0,
                        tower_damage INTEGER NOT NULL DEFAULT 0,
                        item_ids_csv TEXT NOT NULL DEFAULT '',
                        PRIMARY KEY (match_id, steam_account_id, hero_id),
                        FOREIGN KEY (match_id) REFERENCES team_matches (match_id) ON DELETE CASCADE
                    );
                    INSERT OR IGNORE INTO team_match_players (
                        match_id, steam_account_id, hero_id, is_radiant, is_victory,
                        is_our_stack, persona_name, season_rank, position, lane, imp, award,
                        kills, deaths, assists, last_hits, denies, networth, gpm, xpm,
                        hero_damage, tower_damage, item_ids_csv
                    )
                    SELECT
                        match_id, steam_account_id, hero_id, is_radiant, is_victory,
                        1, '', NULL, position, lane, imp, award,
                        kills, deaths, assists, last_hits, denies, networth, gpm, xpm,
                        hero_damage, tower_damage, item_ids_csv
                    FROM team_match_players_old;
                    DROP TABLE team_match_players_old;
                    """
                )

    # ------------------------------------------------------------------
    # App metadata
    # ------------------------------------------------------------------
    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO app_metadata (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def get_meta(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_metadata WHERE key = ?",
                (key,),
            ).fetchone()
            return str(row["value"]) if row else default

    # ------------------------------------------------------------------
    # Heroes & Patches
    # ------------------------------------------------------------------
    def upsert_heroes(self, heroes: list[Hero]) -> int:
        if not heroes:
            return 0
        now = utc_now_iso()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO heroes (hero_id, name, display_name, ru_name, primary_attr, is_new, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(hero_id) DO UPDATE SET
                    name = CASE WHEN excluded.name != '' THEN excluded.name ELSE heroes.name END,
                    display_name = CASE WHEN excluded.display_name != '' THEN excluded.display_name ELSE heroes.display_name END,
                    ru_name = CASE WHEN excluded.ru_name != '' THEN excluded.ru_name ELSE heroes.ru_name END,
                    primary_attr = CASE WHEN excluded.primary_attr != '' THEN excluded.primary_attr ELSE heroes.primary_attr END,
                    is_new = excluded.is_new,
                    updated_at = excluded.updated_at
                """,
                [
                    (
                        h.hero_id,
                        h.name,
                        h.display_name,
                        h.ru_name,
                        h.primary_attr,
                        1 if h.is_new else 0,
                        now,
                    )
                    for h in heroes
                ],
            )
        return len(heroes)

    def get_heroes(self) -> list[Hero]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM heroes ORDER BY hero_id ASC"
            ).fetchall()
        return [
            Hero(
                hero_id=row["hero_id"],
                name=row["name"],
                display_name=row["display_name"],
                ru_name=row["ru_name"],
                primary_attr=row["primary_attr"],
                is_new=bool(row["is_new"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def get_new_heroes(self, limit: int = 5) -> list[Hero]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM heroes
                ORDER BY is_new DESC, hero_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            Hero(
                hero_id=row["hero_id"],
                name=row["name"],
                display_name=row["display_name"],
                ru_name=row["ru_name"],
                primary_attr=row["primary_attr"],
                is_new=bool(row["is_new"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def upsert_patches(self, patches: list[PatchInfo]) -> int:
        if not patches:
            return 0
        with self.connect() as conn:
            conn.execute("UPDATE patches SET is_latest = 0")
            conn.executemany(
                """
                INSERT INTO patches (version, release_timestamp, is_latest)
                VALUES (?, ?, ?)
                ON CONFLICT(version) DO UPDATE SET
                    release_timestamp = excluded.release_timestamp,
                    is_latest = excluded.is_latest
                """,
                [(p.version, p.release_timestamp, 1 if p.is_latest else 0) for p in patches],
            )
        return len(patches)

    def get_latest_patch(self) -> PatchInfo | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT version, release_timestamp, is_latest
                FROM patches
                ORDER BY is_latest DESC, release_timestamp DESC
                LIMIT 1
                """
            ).fetchone()
        if not row:
            return None
        return PatchInfo(
            version=row["version"],
            release_timestamp=row["release_timestamp"],
            is_latest=bool(row["is_latest"]),
        )

    # ------------------------------------------------------------------
    # Items & Hero Item Builds
    # ------------------------------------------------------------------
    def upsert_items(self, items: list[Item]) -> int:
        if not items:
            return 0
        now = utc_now_iso()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO items (item_id, name, display_name, ru_name, is_recipe, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    name = CASE WHEN excluded.name != '' THEN excluded.name ELSE items.name END,
                    display_name = CASE WHEN excluded.display_name != '' THEN excluded.display_name ELSE items.display_name END,
                    ru_name = CASE WHEN excluded.ru_name != '' THEN excluded.ru_name ELSE items.ru_name END,
                    is_recipe = excluded.is_recipe,
                    updated_at = excluded.updated_at
                """,
                [
                    (
                        it.item_id,
                        it.name,
                        it.display_name,
                        it.ru_name,
                        1 if it.is_recipe else 0,
                        now,
                    )
                    for it in items
                ],
            )
        return len(items)

    def get_items(self, include_recipes: bool = False) -> list[Item]:
        where = "" if include_recipes else "WHERE is_recipe = 0"
        with self.connect() as conn:
            rows = conn.execute(f"SELECT * FROM items {where} ORDER BY item_id ASC").fetchall()
        return [
            Item(
                item_id=row["item_id"],
                name=row["name"],
                display_name=row["display_name"],
                ru_name=row["ru_name"],
                is_recipe=bool(row["is_recipe"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def replace_hero_item_builds(
        self,
        hero_id: int,
        bracket_id: str,
        position_id: str,
        rows: list[HeroItemBuildRow],
    ) -> int:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                DELETE FROM meta_hero_items
                WHERE hero_id = ? AND bracket_id = ? AND position_id = ?
                """,
                (hero_id, bracket_id, position_id),
            )
            conn.executemany(
                """
                INSERT INTO meta_hero_items (
                    hero_id, bracket_id, position_id, item_id,
                    match_count, win_count, win_rate, avg_minute, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        hero_id,
                        bracket_id,
                        position_id,
                        r.item_id,
                        r.match_count,
                        r.win_count,
                        r.win_rate,
                        r.avg_minute,
                        now,
                    )
                    for r in rows
                ],
            )
        return len(rows)

    def get_hero_item_builds(
        self,
        hero_id: int,
        bracket_id: str = "ALL",
        position_id: str = "ALL",
        limit: int = 18,
    ) -> list[HeroItemBuildRow]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    b.hero_id,
                    b.item_id,
                    COALESCE(NULLIF(i.display_name, ''), NULLIF(i.ru_name, ''), 'Item #' || b.item_id) AS item_name,
                    COALESCE(i.name, '') AS item_internal_name,
                    b.bracket_id,
                    b.position_id,
                    b.match_count,
                    b.win_count,
                    b.win_rate,
                    b.avg_minute,
                    b.updated_at
                FROM meta_hero_items b
                LEFT JOIN items i ON i.item_id = b.item_id
                WHERE b.hero_id = ? AND b.bracket_id = ? AND b.position_id = ?
                  AND COALESCE(i.is_recipe, 0) = 0
                ORDER BY b.match_count DESC, b.win_rate DESC
                LIMIT ?
                """,
                (hero_id, bracket_id, position_id, limit),
            ).fetchall()

        return [
            HeroItemBuildRow(
                hero_id=row["hero_id"],
                item_id=row["item_id"],
                item_name=row["item_name"],
                item_internal_name=row["item_internal_name"],
                bracket_id=row["bracket_id"],
                position_id=row["position_id"],
                match_count=row["match_count"],
                win_count=row["win_count"],
                win_rate=float(row["win_rate"]),
                avg_minute=float(row["avg_minute"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Meta Hero Stats
    # ------------------------------------------------------------------
    def replace_meta_stats(
        self,
        game_mode: str,
        bracket_id: str,
        position_id: str,
        rows: list[MetaHeroRow],
    ) -> int:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                DELETE FROM meta_hero_stats
                WHERE game_mode = ? AND bracket_id = ? AND position_id = ?
                """,
                (game_mode, bracket_id, position_id),
            )
            conn.executemany(
                """
                INSERT INTO meta_hero_stats (
                    hero_id, game_mode, bracket_id, position_id,
                    match_count, win_count, win_rate, pick_rate, win_rate_delta, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r.hero_id,
                        game_mode,
                        bracket_id,
                        position_id,
                        r.match_count,
                        r.win_count,
                        r.win_rate,
                        r.pick_rate,
                        r.win_rate_delta,
                        now,
                    )
                    for r in rows
                ],
            )
        return len(rows)

    def get_meta_stats(
        self,
        game_mode: str,
        bracket_id: str = "ALL",
        position_id: str = "ALL",
        search_text: str = "",
        limit: int | None = None,
    ) -> list[MetaHeroRow]:
        params: list[object] = [game_mode, bracket_id, position_id]
        search_clause = ""
        if search_text.strip():
            pattern = f"%{search_text.strip().lower()}%"
            search_clause = (
                " AND (LOWER(COALESCE(h.display_name, '')) LIKE ? "
                " OR LOWER(COALESCE(h.ru_name, '')) LIKE ? "
                " OR LOWER(COALESCE(h.name, '')) LIKE ?)"
            )
            params.extend([pattern, pattern, pattern])

        limit_clause = f" LIMIT {int(limit)}" if limit else ""

        query = f"""
            SELECT
                m.hero_id,
                COALESCE(NULLIF(h.display_name, ''), NULLIF(h.ru_name, ''), 'Hero #' || m.hero_id) AS hero_name,
                COALESCE(h.name, '') AS hero_internal_name,
                COALESCE(h.primary_attr, '') AS primary_attr,
                COALESCE(h.is_new, 0) AS is_new,
                m.game_mode,
                m.bracket_id,
                m.position_id,
                m.match_count,
                m.win_count,
                m.win_rate,
                m.pick_rate,
                m.win_rate_delta,
                m.updated_at
            FROM meta_hero_stats m
            LEFT JOIN heroes h ON h.hero_id = m.hero_id
            WHERE m.game_mode = ? AND m.bracket_id = ? AND m.position_id = ?
            {search_clause}
            ORDER BY m.win_rate DESC, m.match_count DESC
            {limit_clause}
        """
        with self.connect() as conn:
            rows = conn.execute(query, params).fetchall()

        return [
            MetaHeroRow(
                hero_id=row["hero_id"],
                hero_name=row["hero_name"],
                primary_attr=row["primary_attr"],
                is_new=bool(row["is_new"]),
                game_mode=row["game_mode"],
                bracket_id=row["bracket_id"],
                position_id=row["position_id"],
                match_count=row["match_count"],
                win_count=row["win_count"],
                win_rate=float(row["win_rate"]),
                pick_rate=float(row["pick_rate"]),
                win_rate_delta=float(row["win_rate_delta"]),
                updated_at=row["updated_at"],
                hero_internal_name=row["hero_internal_name"],
            )
            for row in rows
        ]

    def get_meta_last_updated(self, game_mode: str, bracket_id: str, position_id: str) -> str:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT MAX(updated_at) AS ts
                FROM meta_hero_stats
                WHERE game_mode = ? AND bracket_id = ? AND position_id = ?
                """,
                (game_mode, bracket_id, position_id),
            ).fetchone()
        return str(row["ts"]) if row and row["ts"] else ""

    def count_meta_rows(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM meta_hero_stats").fetchone()
        return int(row["cnt"]) if row else 0

    def get_meta_movers(
        self,
        game_mode: str,
        bracket_id: str = "ALL",
        position_id: str = "ALL",
        limit: int = 6,
    ) -> list[MetaHeroRow]:
        """Топ растущих героев по тренду WR за последние 3 дня."""
        query = """
            SELECT
                m.hero_id,
                COALESCE(NULLIF(h.display_name, ''), NULLIF(h.ru_name, ''), 'Hero #' || m.hero_id) AS hero_name,
                COALESCE(h.name, '') AS hero_internal_name,
                COALESCE(h.primary_attr, '') AS primary_attr,
                COALESCE(h.is_new, 0) AS is_new,
                m.game_mode,
                m.bracket_id,
                m.position_id,
                m.match_count,
                m.win_count,
                m.win_rate,
                m.pick_rate,
                m.win_rate_delta,
                m.updated_at
            FROM meta_hero_stats m
            LEFT JOIN heroes h ON h.hero_id = m.hero_id
            WHERE m.game_mode = ? AND m.bracket_id = ? AND m.position_id = ?
              AND m.match_count >= 500
            ORDER BY m.win_rate_delta DESC, m.win_rate DESC
            LIMIT ?
        """
        with self.connect() as conn:
            rows = conn.execute(query, (game_mode, bracket_id, position_id, int(limit))).fetchall()
            if not rows:
                rows = conn.execute(
                    query.replace("AND m.match_count >= 500", ""),
                    (game_mode, bracket_id, position_id, int(limit)),
                ).fetchall()

        return [
            MetaHeroRow(
                hero_id=row["hero_id"],
                hero_name=row["hero_name"],
                primary_attr=row["primary_attr"],
                is_new=bool(row["is_new"]),
                game_mode=row["game_mode"],
                bracket_id=row["bracket_id"],
                position_id=row["position_id"],
                match_count=row["match_count"],
                win_count=row["win_count"],
                win_rate=float(row["win_rate"]),
                pick_rate=float(row["pick_rate"]),
                win_rate_delta=float(row["win_rate_delta"]),
                updated_at=row["updated_at"],
                hero_internal_name=row["hero_internal_name"],
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Team Members & Stats
    # ------------------------------------------------------------------
    def add_or_update_team_member(
        self,
        steam_account_id: int,
        custom_name: str,
        role_note: str = "",
        slot: int = 0,
        allow_reserve: bool = False,
        swap_if_occupied: bool = True,
    ) -> None:
        now = utc_now_iso()
        sid = int(steam_account_id)
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT slot FROM team_members WHERE steam_account_id = ?",
                (sid,),
            ).fetchone()
            old_slot = int(existing["slot"]) if existing else 0

            target_slot = int(slot)
            if target_slot == 0 and allow_reserve:
                target_slot = 0
            elif target_slot < 1 or target_slot > 5:
                if existing and 1 <= old_slot <= 5:
                    target_slot = old_slot
                else:
                    used_slots = {
                        int(r["slot"])
                        for r in conn.execute("SELECT slot FROM team_members WHERE slot BETWEEN 1 AND 5").fetchall()
                    }
                    target_slot = next((s for s in range(1, 6) if s not in used_slots), 0)

            if 1 <= target_slot <= 5:
                occupant = conn.execute(
                    "SELECT steam_account_id FROM team_members WHERE slot = ? AND steam_account_id != ?",
                    (target_slot, sid),
                ).fetchone()
                if occupant:
                    displaced_slot = old_slot if (swap_if_occupied and 1 <= old_slot <= 5 and old_slot != target_slot) else 0
                    conn.execute(
                        "UPDATE team_members SET slot = ? WHERE steam_account_id = ?",
                        (displaced_slot, int(occupant["steam_account_id"])),
                    )

            conn.execute(
                """
                INSERT INTO team_members (steam_account_id, custom_name, role_note, created_at, slot)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(steam_account_id) DO UPDATE SET
                    custom_name = excluded.custom_name,
                    role_note = excluded.role_note,
                    slot = excluded.slot
                """,
                (sid, custom_name.strip(), role_note.strip(), now, target_slot),
            )

    def set_team_member_hero(self, steam_account_id: int, hero_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE team_members SET selected_hero_id = ? WHERE steam_account_id = ?",
                (int(hero_id), int(steam_account_id)),
            )

    def set_team_member_slot(self, steam_account_id: int, slot: int, swap: bool = True) -> None:
        """Назначает позицию (1..5 или 0=Запас); если новая позиция занята, меняет игроков местами."""
        sid = int(steam_account_id)
        target_slot = int(slot) if 1 <= int(slot) <= 5 else 0
        slot_titles = {
            1: "POS 1 · Carry",
            2: "POS 2 · Mid",
            3: "POS 3 · Offlane",
            4: "POS 4 · Soft Support",
            5: "POS 5 · Hard Support",
        }
        with self.connect() as conn:
            cur = conn.execute(
                "SELECT slot, role_note FROM team_members WHERE steam_account_id = ?",
                (sid,),
            ).fetchone()
            if not cur:
                return
            old_slot = int(cur["slot"] or 0)
            if old_slot == target_slot:
                return

            if 1 <= target_slot <= 5:
                occ = conn.execute(
                    "SELECT steam_account_id, role_note FROM team_members WHERE slot = ? AND steam_account_id != ?",
                    (target_slot, sid),
                ).fetchone()
                if occ:
                    displaced_slot = old_slot if (swap and 1 <= old_slot <= 5) else 0
                    occ_note = str(occ["role_note"] or "")
                    if occ_note in slot_titles.values() or occ_note.startswith("POS "):
                        occ_note = slot_titles.get(displaced_slot, "Запас")
                    conn.execute(
                        "UPDATE team_members SET slot = ?, role_note = ? WHERE steam_account_id = ?",
                        (displaced_slot, occ_note, int(occ["steam_account_id"])),
                    )

            my_note = str(cur["role_note"] or "")
            if not my_note or my_note in slot_titles.values() or my_note.startswith("POS ") or my_note == "Запас":
                my_note = slot_titles.get(target_slot, "Запас")
            conn.execute(
                "UPDATE team_members SET slot = ?, role_note = ? WHERE steam_account_id = ?",
                (target_slot, my_note, sid),
            )

    def rename_team_member(
        self,
        steam_account_id: int,
        custom_name: str,
        role_note: str | None = None,
    ) -> None:
        """Переименовывает игрока команды (и опционально обновляет заметку) без сброса позиции и статистики."""
        clean_name = custom_name.strip()
        if not clean_name:
            return
        with self.connect() as conn:
            if role_note is None:
                conn.execute(
                    "UPDATE team_members SET custom_name = ? WHERE steam_account_id = ?",
                    (clean_name, int(steam_account_id)),
                )
            else:
                conn.execute(
                    "UPDATE team_members SET custom_name = ?, role_note = ? WHERE steam_account_id = ?",
                    (clean_name, role_note.strip(), int(steam_account_id)),
                )

    def remove_team_member(self, steam_account_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM team_members WHERE steam_account_id = ?",
                (steam_account_id,),
            )

    def get_team_members(self) -> list[TeamMember]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM team_members ORDER BY CASE WHEN slot BETWEEN 1 AND 5 THEN slot ELSE 99 END ASC, created_at ASC"
            ).fetchall()
        return [
            TeamMember(
                steam_account_id=row["steam_account_id"],
                custom_name=row["custom_name"],
                role_note=row["role_note"],
                created_at=row["created_at"],
                slot=int(row["slot"] or 0),
                selected_hero_id=int(row["selected_hero_id"] or 0),
                avatar_url=str(row["avatar_url"] or ""),
            )
            for row in rows
        ]

    def save_player_stats(
        self,
        steam_account_id: int,
        game_mode: str,
        persona_name: str,
        season_rank: int | None,
        match_count: int,
        win_count: int,
        hero_stats: list[PlayerHeroStat],
        avatar_url: str = "",
    ) -> None:
        now = utc_now_iso()
        win_rate = round((win_count / match_count) * 100.0, 2) if match_count > 0 else 0.0
        with self.connect() as conn:
            if avatar_url:
                conn.execute(
                    "UPDATE team_members SET avatar_url = ? WHERE steam_account_id = ?",
                    (avatar_url, steam_account_id),
                )
            conn.execute(
                """
                INSERT INTO player_mode_stats (
                    steam_account_id, game_mode, persona_name, season_rank,
                    match_count, win_count, win_rate, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(steam_account_id, game_mode) DO UPDATE SET
                    persona_name = excluded.persona_name,
                    season_rank = excluded.season_rank,
                    match_count = excluded.match_count,
                    win_count = excluded.win_count,
                    win_rate = excluded.win_rate,
                    updated_at = excluded.updated_at
                """,
                (
                    steam_account_id,
                    game_mode,
                    persona_name,
                    season_rank,
                    match_count,
                    win_count,
                    win_rate,
                    now,
                ),
            )
            conn.execute(
                """
                DELETE FROM player_hero_stats
                WHERE steam_account_id = ? AND game_mode = ?
                """,
                (steam_account_id, game_mode),
            )
            conn.executemany(
                """
                INSERT INTO player_hero_stats (
                    steam_account_id, game_mode, hero_id,
                    match_count, win_count, win_rate, imp, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        steam_account_id,
                        game_mode,
                        hs.hero_id,
                        hs.match_count,
                        hs.win_count,
                        hs.win_rate,
                        hs.imp,
                        now,
                    )
                    for hs in hero_stats
                ],
            )

    def get_team_summaries(self, game_mode: str) -> list[PlayerModeSummary]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    tm.steam_account_id,
                    tm.custom_name,
                    tm.role_note,
                    COALESCE(tm.slot, 0) AS slot,
                    COALESCE(tm.selected_hero_id, 0) AS selected_hero_id,
                    COALESCE(tm.avatar_url, '') AS avatar_url,
                    COALESCE(sh.display_name, sh.ru_name, '') AS selected_hero_name,
                    COALESCE(sh.name, '') AS selected_hero_internal_name,
                    sphs.win_rate AS selected_hero_wr,
                    COALESCE(sphs.match_count, 0) AS selected_hero_matches,
                    COALESCE(sm_cur.win_rate, sm_def.win_rate) AS selected_hero_meta_wr,
                    COALESCE(pms.persona_name, '') AS persona_name,
                    pms.season_rank,
                    COALESCE(pms.match_count, 0) AS match_count,
                    COALESCE(pms.win_count, 0) AS win_count,
                    COALESCE(pms.win_rate, 0.0) AS win_rate,
                    COALESCE(pms.updated_at, '') AS updated_at,
                    (
                        SELECT COALESCE(NULLIF(h.display_name, ''), NULLIF(h.ru_name, ''), 'Hero #' || phs.hero_id)
                        FROM player_hero_stats phs
                        LEFT JOIN heroes h ON h.hero_id = phs.hero_id
                        WHERE phs.steam_account_id = tm.steam_account_id
                          AND phs.game_mode = ?
                        ORDER BY phs.match_count DESC, phs.win_rate DESC
                        LIMIT 1
                    ) AS top_hero_name,
                    (
                        SELECT COALESCE(h.name, '')
                        FROM player_hero_stats phs
                        LEFT JOIN heroes h ON h.hero_id = phs.hero_id
                        WHERE phs.steam_account_id = tm.steam_account_id
                          AND phs.game_mode = ?
                        ORDER BY phs.match_count DESC, phs.win_rate DESC
                        LIMIT 1
                    ) AS top_hero_internal_name
                FROM team_members tm
                LEFT JOIN player_mode_stats pms
                    ON pms.steam_account_id = tm.steam_account_id
                   AND pms.game_mode = ?
                LEFT JOIN heroes sh ON sh.hero_id = tm.selected_hero_id
                LEFT JOIN player_hero_stats sphs
                    ON sphs.steam_account_id = tm.steam_account_id
                   AND sphs.game_mode = ?
                   AND sphs.hero_id = tm.selected_hero_id
                LEFT JOIN meta_hero_stats sm_cur
                    ON sm_cur.hero_id = tm.selected_hero_id
                   AND sm_cur.game_mode = ?
                   AND sm_cur.bracket_id = 'ALL'
                   AND sm_cur.position_id = 'ALL'
                LEFT JOIN meta_hero_stats sm_def
                    ON sm_def.hero_id = tm.selected_hero_id
                   AND sm_def.game_mode = 'ALL_PICK_RANKED'
                   AND sm_def.bracket_id = 'ALL'
                   AND sm_def.position_id = 'ALL'
                ORDER BY CASE WHEN tm.slot BETWEEN 1 AND 5 THEN tm.slot ELSE 99 END ASC, tm.created_at ASC
                """,
                (game_mode, game_mode, game_mode, game_mode, game_mode),
            ).fetchall()

        return [
            PlayerModeSummary(
                steam_account_id=row["steam_account_id"],
                custom_name=row["custom_name"],
                role_note=row["role_note"],
                persona_name=row["persona_name"],
                season_rank=row["season_rank"],
                game_mode=game_mode,
                match_count=row["match_count"],
                win_count=row["win_count"],
                win_rate=float(row["win_rate"]),
                top_hero_name=row["top_hero_name"] or "—",
                updated_at=row["updated_at"],
                top_hero_internal_name=row["top_hero_internal_name"] or "",
                slot=int(row["slot"] or 0),
                selected_hero_id=int(row["selected_hero_id"] or 0),
                selected_hero_name=row["selected_hero_name"] or "",
                selected_hero_internal_name=row["selected_hero_internal_name"] or "",
                selected_hero_wr=float(row["selected_hero_wr"]) if row["selected_hero_wr"] is not None else None,
                selected_hero_matches=int(row["selected_hero_matches"] or 0),
                selected_hero_meta_wr=float(row["selected_hero_meta_wr"]) if row["selected_hero_meta_wr"] is not None else None,
                avatar_url=str(row["avatar_url"] or ""),
            )
            for row in rows
        ]

    def get_player_hero_stats(
        self, steam_account_id: int, game_mode: str, limit: int = 120
    ) -> list[PlayerHeroStat]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    phs.steam_account_id,
                    phs.game_mode,
                    phs.hero_id,
                    COALESCE(NULLIF(h.display_name, ''), NULLIF(h.ru_name, ''), 'Hero #' || phs.hero_id) AS hero_name,
                    COALESCE(h.name, '') AS hero_internal_name,
                    phs.match_count,
                    phs.win_count,
                    phs.win_rate,
                    phs.imp,
                    phs.updated_at,
                    COALESCE(m_cur.win_rate, m_def.win_rate) AS meta_win_rate
                FROM player_hero_stats phs
                LEFT JOIN heroes h ON h.hero_id = phs.hero_id
                LEFT JOIN meta_hero_stats m_cur
                    ON m_cur.hero_id = phs.hero_id
                   AND m_cur.game_mode = ?
                   AND m_cur.bracket_id = 'ALL'
                   AND m_cur.position_id = 'ALL'
                LEFT JOIN meta_hero_stats m_def
                    ON m_def.hero_id = phs.hero_id
                   AND m_def.game_mode = 'ALL_PICK_RANKED'
                   AND m_def.bracket_id = 'ALL'
                   AND m_def.position_id = 'ALL'
                WHERE phs.steam_account_id = ? AND phs.game_mode = ?
                ORDER BY phs.match_count DESC, phs.win_rate DESC
                LIMIT ?
                """,
                (game_mode, steam_account_id, game_mode, limit),
            ).fetchall()

        return [
            PlayerHeroStat(
                steam_account_id=row["steam_account_id"],
                game_mode=row["game_mode"],
                hero_id=row["hero_id"],
                hero_name=row["hero_name"],
                match_count=row["match_count"],
                win_count=row["win_count"],
                win_rate=float(row["win_rate"]),
                imp=float(row["imp"]),
                updated_at=row["updated_at"],
                hero_internal_name=row["hero_internal_name"],
                meta_win_rate=float(row["meta_win_rate"]) if row["meta_win_rate"] is not None else None,
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Team Analyzed Matches (STRATZ post-match analytics)
    # ------------------------------------------------------------------
    def upsert_team_matches(self, matches: list[TeamMatch]) -> int:
        if not matches:
            return 0
        now = utc_now_iso()
        with self.connect() as conn:
            for m in matches:
                conn.execute(
                    """
                    INSERT INTO team_matches (
                        match_id, start_timestamp, duration_seconds, game_mode, actual_rank,
                        team_is_radiant, is_victory, is_parsed, draft_wr_pct,
                        nw_lead_10m, nw_lead_end, xp_lead_end, nw_leads_json, xp_leads_json,
                        win_rates_json, our_kills_json, enemy_kills_json, events_json,
                        top_lane, mid_lane, bot_lane,
                        verdict_tag, verdict_reason, avg_imp, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(match_id) DO UPDATE SET
                        duration_seconds = excluded.duration_seconds,
                        game_mode = excluded.game_mode,
                        actual_rank = excluded.actual_rank,
                        team_is_radiant = excluded.team_is_radiant,
                        is_victory = excluded.is_victory,
                        is_parsed = excluded.is_parsed,
                        draft_wr_pct = excluded.draft_wr_pct,
                        nw_lead_10m = excluded.nw_lead_10m,
                        nw_lead_end = excluded.nw_lead_end,
                        xp_lead_end = excluded.xp_lead_end,
                        nw_leads_json = excluded.nw_leads_json,
                        xp_leads_json = excluded.xp_leads_json,
                        win_rates_json = excluded.win_rates_json,
                        our_kills_json = excluded.our_kills_json,
                        enemy_kills_json = excluded.enemy_kills_json,
                        events_json = excluded.events_json,
                        top_lane = excluded.top_lane,
                        mid_lane = excluded.mid_lane,
                        bot_lane = excluded.bot_lane,
                        verdict_tag = excluded.verdict_tag,
                        verdict_reason = excluded.verdict_reason,
                        avg_imp = excluded.avg_imp,
                        updated_at = excluded.updated_at
                    """,
                    (
                        m.match_id,
                        m.start_timestamp,
                        m.duration_seconds,
                        m.game_mode,
                        m.actual_rank,
                        1 if m.team_is_radiant else 0,
                        1 if m.is_victory else 0,
                        1 if m.is_parsed else 0,
                        m.draft_wr_pct,
                        m.nw_lead_10m,
                        m.nw_lead_end,
                        m.xp_lead_end,
                        json.dumps(m.nw_leads),
                        json.dumps(m.xp_leads),
                        json.dumps(m.win_rates),
                        json.dumps(m.our_kills_by_min),
                        json.dumps(m.enemy_kills_by_min),
                        json.dumps(m.events, ensure_ascii=False),
                        m.top_lane,
                        m.mid_lane,
                        m.bot_lane,
                        m.verdict_tag,
                        m.verdict_reason,
                        m.avg_imp,
                        now,
                    ),
                )
                players_to_save = m.all_players if m.all_players else m.players
                conn.execute("DELETE FROM team_match_players WHERE match_id = ?", (m.match_id,))
                for p in players_to_save:
                    csv_items = ",".join(str(i) for i in p.item_ids if i and i > 0)
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO team_match_players (
                            match_id, steam_account_id, hero_id, is_radiant, is_victory,
                            is_our_stack, persona_name, season_rank,
                            position, lane, imp, award, kills, deaths, assists,
                            last_hits, denies, networth, gpm, xpm,
                            hero_damage, tower_damage, item_ids_csv
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            m.match_id,
                            p.steam_account_id,
                            p.hero_id,
                            1 if p.is_radiant else 0,
                            1 if p.is_victory else 0,
                            1 if p.is_our_stack else 0,
                            p.persona_name,
                            p.season_rank,
                            p.position,
                            p.lane,
                            p.imp,
                            p.award,
                            p.kills,
                            p.deaths,
                            p.assists,
                            p.last_hits,
                            p.denies,
                            p.networth,
                            p.gpm,
                            p.xpm,
                            p.hero_damage,
                            p.tower_damage,
                            csv_items,
                        ),
                    )
        return len(matches)

    def count_team_matches(self) -> int:
        """Возвращает общее число матчей команды, сохранённых в локальной БД."""
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM team_matches").fetchone()
        return int(row["cnt"]) if row else 0

    def get_team_matches(
        self,
        steam_account_id: int | None = None,
        party_only: bool = False,
        game_mode: str = "ALL",
        limit: int = 500,
        min_team_players: int | None = None,
    ) -> list[TeamMatch]:
        """Возвращает сохраненные матчи команды (и всех 10 участников для противостояния)."""
        where_parts: list[str] = [
            """EXISTS (
                SELECT 1 FROM team_match_players tmp0
                JOIN team_members tm0 ON tm0.steam_account_id = tmp0.steam_account_id
                WHERE tmp0.match_id = tm.match_id
            )"""
        ]
        params: list[object] = []

        if game_mode and game_mode != "ALL":
            where_parts.append("tm.game_mode = ?")
            params.append(game_mode)

        if steam_account_id and steam_account_id > 0:
            where_parts.append(
                "EXISTS (SELECT 1 FROM team_match_players tmp1 WHERE tmp1.match_id = tm.match_id AND tmp1.steam_account_id = ?)"
            )
            params.append(int(steam_account_id))

        eff_min_team = int(min_team_players) if min_team_players is not None else (2 if party_only else 1)
        if eff_min_team >= 2:
            where_parts.append(
                """(
                    SELECT COUNT(*) FROM team_match_players tmp2
                    JOIN team_members tm2 ON tm2.steam_account_id = tmp2.steam_account_id
                    WHERE tmp2.match_id = tm.match_id
                ) >= ?"""
            )
            params.append(eff_min_team)

        where_sql = " AND ".join(where_parts)
        params.append(int(limit))

        with self.connect() as conn:
            m_rows = conn.execute(
                f"""
                SELECT * FROM team_matches tm
                WHERE {where_sql}
                ORDER BY tm.start_timestamp DESC
                LIMIT ?
                """,
                params,
            ).fetchall()

            if not m_rows:
                return []

            match_ids = [int(r["match_id"]) for r in m_rows]
            # Бьём IN (...) чанками по 400 ID, чтобы не упираться в SQLITE_MAX_VARIABLE_NUMBER (999) на 500–2000 матчах
            p_rows = []
            chunk_size = 400
            for start in range(0, len(match_ids), chunk_size):
                chunk = match_ids[start : start + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                p_rows.extend(
                    conn.execute(
                        f"""
                        SELECT
                            tmp.*,
                            tmem.custom_name AS member_alias,
                            tmem.slot AS member_slot,
                            COALESCE(NULLIF(tmp.persona_name, ''), (
                                SELECT persona_name FROM player_mode_stats pms
                                WHERE pms.steam_account_id = tmp.steam_account_id
                                ORDER BY updated_at DESC LIMIT 1
                            ), '') AS resolved_persona,
                            COALESCE(NULLIF(h.display_name, ''), NULLIF(h.ru_name, ''), 'Hero #' || tmp.hero_id) AS hero_name,
                            COALESCE(h.name, '') AS hero_internal_name
                        FROM team_match_players tmp
                        LEFT JOIN team_members tmem ON tmem.steam_account_id = tmp.steam_account_id
                        LEFT JOIN heroes h ON h.hero_id = tmp.hero_id
                        WHERE tmp.match_id IN ({placeholders})
                        ORDER BY
                            CASE tmp.position
                                WHEN 'POSITION_1' THEN 1
                                WHEN 'POSITION_2' THEN 2
                                WHEN 'POSITION_3' THEN 3
                                WHEN 'POSITION_4' THEN 4
                                WHEN 'POSITION_5' THEN 5
                                ELSE 9
                            END ASC,
                            CASE WHEN tmem.slot BETWEEN 1 AND 5 THEN tmem.slot ELSE 99 END ASC,
                            tmp.networth DESC
                        """,
                        chunk,
                    ).fetchall()
                )

            item_name_map = {
                int(r["item_id"]): str(r["name"] or "")
                for r in conn.execute("SELECT item_id, name FROM items").fetchall()
            }

        all_players_by_match: dict[int, list[TeamMatchPlayer]] = {}
        our_players_by_match: dict[int, list[TeamMatchPlayer]] = {}

        for pr in p_rows:
            mid = int(pr["match_id"])
            raw_csv = str(pr["item_ids_csv"] or "").strip()
            item_ids = [int(x) for x in raw_csv.split(",") if x.isdigit() and int(x) > 0]
            item_names = [item_name_map.get(iid, "") for iid in item_ids]

            is_stack = pr["member_alias"] is not None
            persona = str(pr["resolved_persona"] or "")
            alias = str(pr["member_alias"]) if is_stack else (persona or f"Игрок #{pr['steam_account_id']}")

            p_obj = TeamMatchPlayer(
                match_id=mid,
                steam_account_id=int(pr["steam_account_id"]),
                alias_name=alias,
                persona_name=persona,
                hero_id=int(pr["hero_id"]),
                hero_name=str(pr["hero_name"]),
                hero_internal_name=str(pr["hero_internal_name"]),
                is_radiant=bool(pr["is_radiant"]),
                is_victory=bool(pr["is_victory"]),
                position=str(pr["position"] or ""),
                lane=str(pr["lane"] or ""),
                imp=int(pr["imp"] or 0),
                award=str(pr["award"] or ""),
                kills=int(pr["kills"] or 0),
                deaths=int(pr["deaths"] or 0),
                assists=int(pr["assists"] or 0),
                last_hits=int(pr["last_hits"] or 0),
                denies=int(pr["denies"] or 0),
                networth=int(pr["networth"] or 0),
                gpm=int(pr["gpm"] or 0),
                xpm=int(pr["xpm"] or 0),
                hero_damage=int(pr["hero_damage"] or 0),
                tower_damage=int(pr["tower_damage"] or 0),
                item_ids=item_ids,
                item_internal_names=item_names,
                is_our_stack=is_stack,
                season_rank=int(pr["season_rank"]) if pr["season_rank"] is not None else None,
            )
            all_players_by_match.setdefault(mid, []).append(p_obj)
            if is_stack:
                our_players_by_match.setdefault(mid, []).append(p_obj)

        result: list[TeamMatch] = []
        for mr in m_rows:
            mid = int(mr["match_id"])
            try:
                nw_leads = [int(x) for x in json.loads(mr["nw_leads_json"] or "[]")]
            except Exception:
                nw_leads = []
            try:
                xp_leads = [int(x) for x in json.loads(mr["xp_leads_json"] or "[]")]
            except Exception:
                xp_leads = []
            try:
                win_rates = [float(x) for x in json.loads(mr["win_rates_json"] or "[]")]
            except Exception:
                win_rates = []
            try:
                our_kills = [int(x) for x in json.loads(mr["our_kills_json"] or "[]")]
            except Exception:
                our_kills = []
            try:
                enemy_kills = [int(x) for x in json.loads(mr["enemy_kills_json"] or "[]")]
            except Exception:
                enemy_kills = []
            try:
                events = json.loads(mr["events_json"] or "[]")
                if not isinstance(events, list):
                    events = []
            except Exception:
                events = []

            # Сортируем наших игроков по слоту команды (Pos 1 -> Pos 5) для столбца "Кто играл?"
            our_list = our_players_by_match.get(mid, [])
            result.append(
                TeamMatch(
                    match_id=mid,
                    start_timestamp=int(mr["start_timestamp"] or 0),
                    duration_seconds=int(mr["duration_seconds"] or 0),
                    game_mode=str(mr["game_mode"] or ""),
                    actual_rank=int(mr["actual_rank"]) if mr["actual_rank"] is not None else None,
                    team_is_radiant=bool(mr["team_is_radiant"]),
                    is_victory=bool(mr["is_victory"]),
                    is_parsed=bool(mr["is_parsed"]),
                    draft_wr_pct=float(mr["draft_wr_pct"]) if mr["draft_wr_pct"] is not None else None,
                    nw_lead_10m=int(mr["nw_lead_10m"]) if mr["nw_lead_10m"] is not None else None,
                    nw_lead_end=int(mr["nw_lead_end"]) if mr["nw_lead_end"] is not None else None,
                    xp_lead_end=int(mr["xp_lead_end"]) if mr["xp_lead_end"] is not None else None,
                    nw_leads=nw_leads,
                    xp_leads=xp_leads,
                    win_rates=win_rates,
                    our_kills_by_min=our_kills,
                    enemy_kills_by_min=enemy_kills,
                    events=events,
                    top_lane=str(mr["top_lane"] or "UNKNOWN"),
                    mid_lane=str(mr["mid_lane"] or "UNKNOWN"),
                    bot_lane=str(mr["bot_lane"] or "UNKNOWN"),
                    verdict_tag=str(mr["verdict_tag"] or ""),
                    verdict_reason=str(mr["verdict_reason"] or ""),
                    avg_imp=float(mr["avg_imp"] or 0.0),
                    updated_at=str(mr["updated_at"] or ""),
                    players=our_list,
                    all_players=all_players_by_match.get(mid, []),
                )
            )
        return result

    # ------------------------------------------------------------------
    # Hero Pro Builds (7k+ / Divine-Immortal кэш)
    # ------------------------------------------------------------------
    def save_hero_pro_build(self, build: HeroProBuild) -> None:
        now = utc_now_iso()
        payload = {
            "hero_id": build.hero_id,
            "hero_name": build.hero_name,
            "hero_internal_name": build.hero_internal_name,
            "bracket_basic": build.bracket_basic,
            "position_id": build.position_id,
            "match_count": build.match_count,
            "win_rate": build.win_rate,
            "starting_items": [vars(x) for x in build.starting_items],
            "skill_order": [vars(x) for x in build.skill_order],
            "core_items": [vars(x) for x in build.core_items],
            "situational_items": [vars(x) for x in build.situational_items],
            "talents": [
                {"level": t.level, "left": vars(t.left), "right": vars(t.right)}
                for t in build.talents
            ],
        }
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO hero_pro_builds (hero_id, bracket_basic, position_id, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(hero_id, bracket_basic, position_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    build.hero_id,
                    build.bracket_basic,
                    build.position_id,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                ),
            )

    def get_hero_pro_build(
        self, hero_id: int, bracket_basic: str = "DIVINE_IMMORTAL", position_id: str = "POSITION_2"
    ) -> HeroProBuild | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT payload_json, updated_at
                FROM hero_pro_builds
                WHERE hero_id = ? AND bracket_basic = ? AND position_id = ?
                """,
                (int(hero_id), bracket_basic, position_id),
            ).fetchone()
        if not row:
            return None
        try:
            d = json.loads(row["payload_json"])
        except Exception:
            return None

        return HeroProBuild(
            hero_id=int(d["hero_id"]),
            hero_name=str(d.get("hero_name") or ""),
            hero_internal_name=str(d.get("hero_internal_name") or ""),
            bracket_basic=str(d.get("bracket_basic") or bracket_basic),
            position_id=str(d.get("position_id") or position_id),
            match_count=int(d.get("match_count") or 0),
            win_rate=float(d.get("win_rate") or 0.0),
            starting_items=[BuildItemStep(**x) for x in d.get("starting_items") or []],
            skill_order=[BuildSkillStep(**x) for x in d.get("skill_order") or []],
            core_items=[BuildItemStep(**x) for x in d.get("core_items") or []],
            situational_items=[BuildItemStep(**x) for x in d.get("situational_items") or []],
            talents=[
                BuildTalentTier(
                    level=int(t["level"]),
                    left=BuildTalentChoice(**t["left"]),
                    right=BuildTalentChoice(**t["right"]),
                )
                for t in d.get("talents") or []
            ],
            updated_at=str(row["updated_at"] or ""),
        )

    # ------------------------------------------------------------------
    # Overview 7k+ 5-Role Meta Cache
    # ------------------------------------------------------------------
    def replace_overview_role_meta(
        self,
        game_mode: str,
        by_position: dict[str, list[RoleMetaEntry]],
    ) -> int:
        now = utc_now_iso()
        total = 0
        with self.connect() as conn:
            conn.execute("DELETE FROM overview_role_meta WHERE game_mode = ?", (game_mode,))
            for pos_id, entries in by_position.items():
                rows_to_insert = []
                for rank_idx, e in enumerate(entries, start=1):
                    rows_to_insert.append(
                        (
                            game_mode,
                            pos_id,
                            rank_idx,
                            e.hero_id,
                            e.match_count,
                            e.win_count,
                            e.win_rate,
                            e.rating,
                            e.tier,
                            json.dumps(e.build_items, ensure_ascii=False),
                            e.build_win_rate,
                            now,
                        )
                    )
                conn.executemany(
                    """
                    INSERT INTO overview_role_meta (
                        game_mode, position_id, rank_order, hero_id,
                        match_count, win_count, win_rate, rating, tier,
                        build_items_json, build_win_rate, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows_to_insert,
                )
                total += len(rows_to_insert)
        return total

    def get_overview_role_meta(
        self,
        game_mode: str = "ALL_PICK_RANKED",
        limit_per_role: int = 10,
    ) -> dict[str, list[RoleMetaEntry]]:
        result: dict[str, list[RoleMetaEntry]] = {
            f"POSITION_{i}": [] for i in range(1, 6)
        }
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    o.position_id,
                    o.rank_order,
                    o.hero_id,
                    COALESCE(NULLIF(h.display_name, ''), NULLIF(h.ru_name, ''), 'Hero #' || o.hero_id) AS hero_name,
                    COALESCE(h.name, '') AS hero_internal_name,
                    o.match_count,
                    o.win_count,
                    o.win_rate,
                    o.rating,
                    o.tier,
                    o.build_items_json,
                    o.build_win_rate,
                    o.updated_at
                FROM overview_role_meta o
                LEFT JOIN heroes h ON h.hero_id = o.hero_id
                WHERE o.game_mode = ?
                ORDER BY o.position_id ASC, o.rank_order ASC
                """,
                (game_mode,),
            ).fetchall()

        for row in rows:
            pos = row["position_id"]
            if pos not in result:
                continue
            if len(result[pos]) >= limit_per_role:
                continue
            try:
                build_items = json.loads(row["build_items_json"] or "[]")
            except Exception:
                build_items = []
            result[pos].append(
                RoleMetaEntry(
                    hero_id=int(row["hero_id"]),
                    hero_name=str(row["hero_name"]),
                    hero_internal_name=str(row["hero_internal_name"]),
                    position_id=pos,
                    match_count=int(row["match_count"]),
                    win_count=int(row["win_count"]),
                    win_rate=float(row["win_rate"]),
                    rating=int(row["rating"]),
                    tier=str(row["tier"]),
                    build_items=build_items if isinstance(build_items, list) else [],
                    build_win_rate=(
                        float(row["build_win_rate"]) if row["build_win_rate"] is not None else None
                    ),
                    updated_at=str(row["updated_at"] or ""),
                )
            )
        return result

    # ------------------------------------------------------------------
    # Hero MatchUps Cache (Draft Simulator 9000: with / vs)
    # ------------------------------------------------------------------
    def save_hero_matchups(
        self,
        matchups_by_hero: dict[int, tuple[list[dict], list[dict]]],
        bracket_basic: str = "DIVINE_IMMORTAL",
    ) -> int:
        if not matchups_by_hero:
            return 0
        now = utc_now_iso()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO hero_matchups (hero_id, bracket_basic, with_json, vs_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(hero_id, bracket_basic) DO UPDATE SET
                    with_json = excluded.with_json,
                    vs_json = excluded.vs_json,
                    updated_at = excluded.updated_at
                """,
                [
                    (
                        int(hid),
                        bracket_basic,
                        json.dumps(with_list, ensure_ascii=False),
                        json.dumps(vs_list, ensure_ascii=False),
                        now,
                    )
                    for hid, (with_list, vs_list) in matchups_by_hero.items()
                ],
            )
        return len(matchups_by_hero)

    def get_hero_matchups(
        self,
        hero_ids: list[int],
        bracket_basic: str = "DIVINE_IMMORTAL",
    ) -> dict[int, dict[str, list[dict]]]:
        clean_ids = sorted({int(h) for h in hero_ids if int(h) > 0})
        if not clean_ids:
            return {}
        placeholders = ",".join("?" for _ in clean_ids)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT hero_id, with_json, vs_json, updated_at
                FROM hero_matchups
                WHERE bracket_basic = ? AND hero_id IN ({placeholders})
                """,
                [bracket_basic, *clean_ids],
            ).fetchall()

        out: dict[int, dict[str, list[dict]]] = {}
        for r in rows:
            try:
                w = json.loads(r["with_json"] or "[]")
            except Exception:
                w = []
            try:
                v = json.loads(r["vs_json"] or "[]")
            except Exception:
                v = []
            out[int(r["hero_id"])] = {
                "with": w if isinstance(w, list) else [],
                "vs": v if isinstance(v, list) else [],
            }
        return out

    # ------------------------------------------------------------------
    # Match Deep Stats Cache + Maintenance Helpers
    # ------------------------------------------------------------------
    def save_match_deep_stats(self, match_id: int, players_map: dict[int, dict]) -> None:
        now = utc_now_iso()
        serialized = {str(k): v for k, v in players_map.items()}
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO match_deep_stats (match_id, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (int(match_id), json.dumps(serialized, ensure_ascii=False), now),
            )

    def get_match_deep_stats(self, match_id: int) -> dict[int, dict] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM match_deep_stats WHERE match_id = ?",
                (int(match_id),),
            ).fetchone()
        if not row:
            return None
        try:
            raw = json.loads(row["payload_json"] or "{}")
            return {int(k): v for k, v in raw.items() if isinstance(v, dict)}
        except Exception:
            return None

    def update_match_verdicts(self, updates: list[tuple[int, str, str]]) -> int:
        if not updates:
            return 0
        with self.connect() as conn:
            conn.executemany(
                "UPDATE team_matches SET verdict_tag = ?, verdict_reason = ? WHERE match_id = ?",
                [(tag, reason, int(mid)) for mid, tag, reason in updates],
            )
        return len(updates)

    def get_recent_api_logs(self, limit: int = 12) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT provider, operation, status_code, cost_units, duration_ms, error_message, created_at
                FROM api_usage_log
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def clear_cache_category(self, category: str) -> int:
        table_map = {
            "builds": ("hero_pro_builds", "meta_hero_items"),
            "matchups": ("hero_matchups",),
            "meta": ("meta_hero_stats", "overview_role_meta"),
            "deep_matches": ("match_deep_stats",),
        }
        tables = table_map.get(category)
        if not tables:
            return 0
        removed = 0
        with self.connect() as conn:
            for tbl in tables:
                cur = conn.execute(f"DELETE FROM {tbl}")
                removed += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        return removed

    # ------------------------------------------------------------------
    # API Usage & Token Quota Logging
    # ------------------------------------------------------------------
    def log_api_call(
        self,
        provider: str,
        operation: str,
        status_code: int,
        duration_ms: int,
        cost_units: int = 1,
        error_message: str = "",
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO api_usage_log (
                    provider, operation, status_code, cost_units,
                    duration_ms, error_message, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    provider,
                    operation,
                    status_code,
                    cost_units,
                    duration_ms,
                    error_message[:500],
                    utc_now_iso(),
                ),
            )

    def get_api_usage_summary(self) -> ApiUsageSummary:
        with self.connect() as conn:
            stratz_hour = conn.execute(
                """
                SELECT COALESCE(SUM(cost_units), 0) AS total
                FROM api_usage_log
                WHERE provider = 'STRATZ'
                  AND created_at >= datetime('now', '-1 hour')
                """
            ).fetchone()["total"]

            stratz_day = conn.execute(
                """
                SELECT COALESCE(SUM(cost_units), 0) AS total
                FROM api_usage_log
                WHERE provider = 'STRATZ'
                  AND created_at >= datetime('now', 'start of day')
                """
            ).fetchone()["total"]

            stratz_total = conn.execute(
                """
                SELECT COALESCE(SUM(cost_units), 0) AS total
                FROM api_usage_log
                WHERE provider = 'STRATZ'
                """
            ).fetchone()["total"]

            valve_day = conn.execute(
                """
                SELECT COALESCE(SUM(cost_units), 0) AS total
                FROM api_usage_log
                WHERE provider = 'VALVE'
                  AND created_at >= datetime('now', 'start of day')
                """
            ).fetchone()["total"]

            latest_row = conn.execute(
                """
                SELECT error_message, created_at
                FROM api_usage_log
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()

        last_err = (
            f"[{latest_row['created_at']}] {latest_row['error_message']}"
            if latest_row and latest_row["error_message"]
            else ""
        )
        return ApiUsageSummary(
            stratz_last_hour=int(stratz_hour),
            stratz_today=int(stratz_day),
            stratz_total=int(stratz_total),
            valve_today=int(valve_day),
            last_error=last_err,
            last_sync_meta=self.get_meta("last_sync_meta", "Никогда"),
            last_sync_team=self.get_meta("last_sync_team", "Никогда"),
            last_sync_constants=self.get_meta("last_sync_constants", "Никогда"),
        )
