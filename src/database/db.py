from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from src.config import DB_PATH
from src.models.domain import (
    ApiUsageSummary,
    Hero,
    HeroItemBuildRow,
    Item,
    MetaHeroRow,
    PatchInfo,
    PlayerHeroStat,
    PlayerModeSummary,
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
                    created_at TEXT NOT NULL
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

    # ------------------------------------------------------------------
    # Team Members & Stats
    # ------------------------------------------------------------------
    def add_or_update_team_member(
        self, steam_account_id: int, custom_name: str, role_note: str = ""
    ) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO team_members (steam_account_id, custom_name, role_note, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(steam_account_id) DO UPDATE SET
                    custom_name = excluded.custom_name,
                    role_note = excluded.role_note
                """,
                (steam_account_id, custom_name.strip(), role_note.strip(), now),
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
                "SELECT * FROM team_members ORDER BY created_at ASC"
            ).fetchall()
        return [
            TeamMember(
                steam_account_id=row["steam_account_id"],
                custom_name=row["custom_name"],
                role_note=row["role_note"],
                created_at=row["created_at"],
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
    ) -> None:
        now = utc_now_iso()
        win_rate = round((win_count / match_count) * 100.0, 2) if match_count > 0 else 0.0
        with self.connect() as conn:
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
                ORDER BY COALESCE(pms.win_rate, 0.0) DESC, tm.created_at ASC
                """,
                (game_mode, game_mode, game_mode),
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
            )
            for row in rows
        ]

    def get_player_hero_stats(
        self, steam_account_id: int, game_mode: str, limit: int = 30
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
                    phs.updated_at
                FROM player_hero_stats phs
                LEFT JOIN heroes h ON h.hero_id = phs.hero_id
                WHERE phs.steam_account_id = ? AND phs.game_mode = ?
                ORDER BY phs.match_count DESC, phs.win_rate DESC
                LIMIT ?
                """,
                (steam_account_id, game_mode, limit),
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
            )
            for row in rows
        ]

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

            err_row = conn.execute(
                """
                SELECT error_message, created_at
                FROM api_usage_log
                WHERE error_message != ''
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()

        last_err = f"[{err_row['created_at']}] {err_row['error_message']}" if err_row else ""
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
