from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from src.api.stratz_client import StratzAuthError, StratzClient, StratzError
from src.api.valve_client import ValveDatafeedClient
from src.config import get_cache_ttl_minutes, get_stratz_token
from src.database.db import DatabaseManager, utc_now_iso
from src.services.asset_manager import AssetManager
from src.models.domain import (
    Hero,
    HeroItemBuildRow,
    MetaHeroRow,
    PatchInfo,
    PlayerHeroStat,
    SyncReport,
    TeamMatch,
    TeamMatchPlayer,
)


def compute_meta_rows_from_win_day(
    win_day_records: list[dict],
    game_mode: str,
    bracket_id: str,
    position_id: str,
) -> list[MetaHeroRow]:
    """
    Преобразует сырой ответ STRATZ heroStats.winDay в витрину меты:
    - match_count / win_count за последние 7 доступных дней
    - win_rate (%)
    - pick_rate (%) с учетом 10 пиков в каждом матче
    - win_rate_delta (%) = WR последних 3 дней минус WR предыдущих дней
    """
    if not win_day_records:
        return []

    all_days = sorted({int(r.get("day", 0)) for r in win_day_records if r.get("day") is not None})
    recent_7_days = set(all_days[-7:]) if len(all_days) >= 7 else set(all_days)
    recent_3_days = set(all_days[-3:]) if len(all_days) >= 3 else set(all_days)
    older_days = set(all_days[:-3]) if len(all_days) > 3 else set()

    agg_7d: dict[int, list[int]] = defaultdict(lambda: [0, 0])  # [matches, wins]
    agg_3d: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    agg_old: dict[int, list[int]] = defaultdict(lambda: [0, 0])

    for rec in win_day_records:
        hero_id = int(rec.get("heroId") or 0)
        day = int(rec.get("day") or 0)
        matches = int(rec.get("matchCount") or 0)
        wins = int(rec.get("winCount") or 0)
        if hero_id <= 0 or matches <= 0:
            continue

        if day in recent_7_days:
            agg_7d[hero_id][0] += matches
            agg_7d[hero_id][1] += wins
        if day in recent_3_days:
            agg_3d[hero_id][0] += matches
            agg_3d[hero_id][1] += wins
        if day in older_days:
            agg_old[hero_id][0] += matches
            agg_old[hero_id][1] += wins

    total_hero_picks = sum(v[0] for v in agg_7d.values())
    estimated_matches = max(1.0, total_hero_picks / 10.0)
    now = utc_now_iso()

    rows: list[MetaHeroRow] = []
    for hero_id, (matches, wins) in agg_7d.items():
        wr = round((wins / matches) * 100.0, 2) if matches > 0 else 0.0
        pr = round((matches / estimated_matches) * 100.0, 2)

        m3, w3 = agg_3d.get(hero_id, [0, 0])
        mo, wo = agg_old.get(hero_id, [0, 0])
        if m3 > 0 and mo > 0:
            wr_3 = (w3 / m3) * 100.0
            wr_o = (wo / mo) * 100.0
            delta = round(wr_3 - wr_o, 2)
        else:
            delta = 0.0

        rows.append(
            MetaHeroRow(
                hero_id=hero_id,
                hero_name="",
                primary_attr="",
                is_new=False,
                game_mode=game_mode,
                bracket_id=bracket_id,
                position_id=position_id,
                match_count=matches,
                win_count=wins,
                win_rate=wr,
                pick_rate=pr,
                win_rate_delta=delta,
                updated_at=now,
            )
        )

    rows.sort(key=lambda r: (r.win_rate, r.match_count), reverse=True)
    return rows


def compute_hero_item_builds(
    raw_purchases: list[dict],
    hero_id: int,
    bracket_id: str,
    position_id: str,
) -> list[HeroItemBuildRow]:
    """
    Агрегирует heroStats.itemFullPurchase по itemId:
    - суммарные покупки (match_count) и победы (win_count)
    - винрейт предмета (%)
    - средневзвешенная минута покупки (avg_minute)
    """
    if not raw_purchases:
        return []

    agg: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])  # [matches, wins, weighted_time]
    for rec in raw_purchases:
        iid = int(rec.get("itemId") or 0)
        mc = int(rec.get("matchCount") or 0)
        wc = int(rec.get("winCount") or 0)
        t_min = float(rec.get("time") or 0.0)
        if iid <= 0 or mc <= 0:
            continue
        agg[iid][0] += mc
        agg[iid][1] += wc
        agg[iid][2] += t_min * mc

    now = utc_now_iso()
    rows: list[HeroItemBuildRow] = []
    for iid, (mc_f, wc_f, wt_f) in agg.items():
        mc = int(mc_f)
        wc = int(wc_f)
        wr = round((wc / mc) * 100.0, 2) if mc > 0 else 0.0
        avg_min = round(wt_f / mc, 1) if mc > 0 else 0.0
        rows.append(
            HeroItemBuildRow(
                hero_id=hero_id,
                item_id=iid,
                item_name="",
                item_internal_name="",
                bracket_id=bracket_id,
                position_id=position_id,
                match_count=mc,
                win_count=wc,
                win_rate=wr,
                avg_minute=avg_min,
                updated_at=now,
            )
        )
    rows.sort(key=lambda r: (r.match_count, r.win_rate), reverse=True)
    return rows


def normalize_lane_outcome(raw_outcome: str | None, team_is_radiant: bool) -> str:
    """
    Переводит STRATZ laneOutcome (RADIANT_STOMP / DIRE_VICTORY / TIE...)
    относительно стороны нашей команды -> STOMP | WIN | TIE | LOSS | STOMPED | UNKNOWN.
    """
    val = str(raw_outcome or "").upper()
    if val == "TIE":
        return "TIE"
    if val not in ("RADIANT_VICTORY", "RADIANT_STOMP", "DIRE_VICTORY", "DIRE_STOMP"):
        return "UNKNOWN"
    is_stomp = "STOMP" in val
    radiant_won = val.startswith("RADIANT_")
    team_won = radiant_won if team_is_radiant else (not radiant_won)
    if team_won:
        return "STOMP" if is_stomp else "WIN"
    return "STOMPED" if is_stomp else "LOSS"


LANE_SCORE_MAP: dict[str, int] = {
    "STOMP": 2,
    "WIN": 1,
    "TIE": 0,
    "LOSS": -1,
    "STOMPED": -2,
    "UNKNOWN": 0,
}


def analyze_match_verdict(
    is_victory: bool,
    draft_wr_pct: float | None,
    nw_lead_10m: int | None,
    top_lane: str,
    mid_lane: str,
    bot_lane: str,
    avg_imp: float,
) -> tuple[str, str]:
    """
    Формирует понятный вердикт матча:
    где проиграли из-за пика, где из-за линий, где слили мидгейм/лейт, а где сделали камбэк.
    """
    lanes = [top_lane, mid_lane, bot_lane]
    known_lanes = [l for l in lanes if l != "UNKNOWN"]
    lane_score = sum(LANE_SCORE_MAP.get(l, 0) for l in lanes)
    lanes_won = sum(1 for l in lanes if l in ("WIN", "STOMP"))
    lanes_lost = sum(1 for l in lanes if l in ("LOSS", "STOMPED"))
    stomped_against = sum(1 for l in lanes if l == "STOMPED")
    stomped_for = sum(1 for l in lanes if l == "STOMP")

    nw10_txt = ""
    if nw_lead_10m is not None:
        nw10_k = nw_lead_10m / 1000.0
        nw10_txt = f"NW 10м: {nw10_k:+.1f}k"

    draft_txt = f"Пик {draft_wr_pct:.0f}%" if draft_wr_pct is not None else ""
    lanes_txt = f"Линии {lanes_won}-{lanes_lost}" if known_lanes else ""

    def _join(*parts: str) -> str:
        return " · ".join(p for p in parts if p)

    if not is_victory:
        bad_draft = draft_wr_pct is not None and draft_wr_pct < 45.0
        bad_lanes = lane_score <= -2 or stomped_against >= 1 or (nw_lead_10m is not None and nw_lead_10m <= -2500)

        if bad_draft and bad_lanes:
            return "Проиграли пик + линии", _join(draft_txt, lanes_txt, nw10_txt)
        if bad_draft:
            return "Проиграли из-за пика", _join(draft_txt, lanes_txt or "линии ровные", nw10_txt)
        if bad_lanes:
            extra = "стомп линии" if stomped_against >= 1 else lanes_txt
            return "Проиграли линии", _join(extra, nw10_txt, draft_txt)
        if avg_imp <= -6.0:
            return "Низкий импакт", _join(f"Средний IMP {avg_imp:+.1f}", lanes_txt, draft_txt)
        return "Слили мидгейм / лейт", _join(draft_txt, lanes_txt, nw10_txt)

    # Победа
    if lane_score <= -2 or (nw_lead_10m is not None and nw_lead_10m <= -2000) or (draft_wr_pct is not None and draft_wr_pct < 44.0):
        return "Камбэк", _join(draft_txt, lanes_txt, nw10_txt)
    if lane_score >= 3 or stomped_for >= 1:
        return "Стомп линий", _join(lanes_txt, nw10_txt, f"IMP {avg_imp:+.1f}")
    if draft_wr_pct is not None and draft_wr_pct >= 55.0:
        return "Перепикали", _join(draft_txt, lanes_txt, nw10_txt)
    return "Уверенная победа", _join(lanes_txt, nw10_txt, f"IMP {avg_imp:+.1f}")


class SyncService:
    """Координирует обновление локальной БД из Valve Datafeed и STRATZ GraphQL."""

    def __init__(
        self,
        db: DatabaseManager,
        valve_client: ValveDatafeedClient | None = None,
        stratz_client: StratzClient | None = None,
        asset_manager: AssetManager | None = None,
    ) -> None:
        self.db = db
        self.valve = valve_client or ValveDatafeedClient()
        self._injected_stratz = stratz_client
        self.assets = asset_manager or AssetManager()

    def _get_stratz_client(self) -> StratzClient:
        if self._injected_stratz is not None:
            return self._injected_stratz
        return StratzClient(token=get_stratz_token())

    def _save_rate_limit_headers(self, headers: dict[str, str]) -> None:
        lower = {k.lower(): v for k, v in headers.items()}
        for key in (
            "x-ratelimit-remaining-hour",
            "x-ratelimit-limit-hour",
            "x-ratelimit-remaining-day",
            "x-ratelimit-limit-day",
        ):
            if key in lower:
                self.db.set_meta(f"stratz_{key}", str(lower[key]))

    def is_cache_stale(self, game_mode: str, bracket_id: str, position_id: str) -> bool:
        """Проверяет, устарела ли витрина меты в БД (TTL из .env)."""
        ts_str = self.db.get_meta_last_updated(game_mode, bracket_id, position_id)
        if not ts_str:
            return True
        try:
            dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        except ValueError:
            return True
        age_minutes = (datetime.now(timezone.utc) - dt).total_seconds() / 60.0
        return age_minutes >= get_cache_ttl_minutes()

    def sync_constants(self) -> tuple[int, list[str]]:
        """
        Обновляет справочник героев и список патчей.
        Приоритет: Valve Datafeed (0 токенов STRATZ), резерв: STRATZ constants.
        """
        warnings: list[str] = []
        heroes_count = 0

        try:
            heroes, status, ms = self.valve.fetch_heroes("english")
            self.db.log_api_call("VALVE", "herolist_en", status, ms, cost_units=1)
            heroes_count = self.db.upsert_heroes(heroes)
        except Exception as exc:
            self.db.log_api_call("VALVE", "herolist", 0, 0, cost_units=1, error_message=str(exc))
            warnings.append(f"Valve herolist недоступен: {exc}")

        try:
            patches, status, ms = self.valve.fetch_patches("english")
            self.db.log_api_call("VALVE", "patchnoteslist", status, ms, cost_units=1)
            self.db.upsert_patches(patches)
        except Exception as exc:
            self.db.log_api_call("VALVE", "patchnoteslist", 0, 0, cost_units=1, error_message=str(exc))
            warnings.append(f"Valve patchnoteslist недоступен: {exc}")

        if hasattr(self.valve, "fetch_items"):
            try:
                items, status, ms = self.valve.fetch_items("english")
                self.db.log_api_call("VALVE", "itemlist_en", status, ms, cost_units=1)
                self.db.upsert_items(items)
            except Exception as exc:
                self.db.log_api_call("VALVE", "itemlist_en", 0, 0, cost_units=1, error_message=str(exc))
                warnings.append(f"Valve itemlist недоступен: {exc}")

        # Резервный вариант через STRATZ, если Valve не ответил и героев в БД нет
        if heroes_count == 0 and not self.db.get_heroes() and get_stratz_token():
            try:
                stratz = self._get_stratz_client()
                res = stratz.fetch_constants()
                self.db.log_api_call("STRATZ", "constants", res.status_code, res.duration_ms, cost_units=1)
                const = res.data.get("constants") or {}
                raw_heroes = const.get("heroes") or []
                sorted_ids = sorted(int(h["id"]) for h in raw_heroes if "id" in h)
                newest = set(sorted_ids[-3:])
                heroes = [
                    Hero(
                        hero_id=int(h["id"]),
                        name=str(h.get("name", "")),
                        display_name=str(h.get("displayName", "")),
                        is_new=int(h["id"]) in newest,
                    )
                    for h in raw_heroes
                ]
                heroes_count = self.db.upsert_heroes(heroes)
                raw_versions = const.get("gameVersions") or []
                patches = [
                    PatchInfo(
                        version=str(v.get("name", "")),
                        release_timestamp=int(v.get("asOfDateTime") or 0),
                    )
                    for v in raw_versions
                    if v.get("name")
                ]
                if patches:
                    patches.sort(key=lambda p: p.release_timestamp)
                    patches[-1].is_latest = True
                    self.db.upsert_patches(patches)
            except Exception as exc:
                self.db.log_api_call("STRATZ", "constants", 0, 0, cost_units=1, error_message=str(exc))
                warnings.append(f"Резервный STRATZ constants не удался: {exc}")

        if heroes_count > 0:
            self.db.set_meta("last_sync_constants", utc_now_iso())

        return heroes_count, warnings

    def sync_meta(
        self,
        game_mode: str = "ALL_PICK_RANKED",
        bracket_id: str = "ALL",
        position_id: str = "ALL",
    ) -> SyncReport:
        """Загружает дневную мету из STRATZ (1 запрос) и обновляет SQLite."""
        stratz = self._get_stratz_client()
        op_name = f"heroStats.winDay({game_mode},{bracket_id},{position_id})"
        try:
            res = stratz.fetch_meta_win_day(
                game_mode=game_mode,
                bracket_id=bracket_id,
                position_id=position_id,
                take_days=14,
            )
            self.db.log_api_call("STRATZ", op_name, res.status_code, res.duration_ms, cost_units=1)
            self._save_rate_limit_headers(res.rate_limit_headers)
        except StratzError as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=str(exc), api_calls_made=1)
        except Exception as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=f"Сетевая ошибка STRATZ: {exc}", api_calls_made=1)

        raw_records = (res.data.get("heroStats") or {}).get("winDay") or []
        rows = compute_meta_rows_from_win_day(
            raw_records,
            game_mode=game_mode,
            bracket_id=bracket_id,
            position_id=position_id,
        )
        saved = self.db.replace_meta_stats(game_mode, bracket_id, position_id, rows)
        self.db.set_meta("last_sync_meta", utc_now_iso())

        if saved == 0:
            return SyncReport(
                ok=True,
                message=(
                    f"STRATZ не хранит глобальную дневную мету для среза {game_mode}/{bracket_id}/{position_id} "
                    "(доступна для Ranked All Pick, All Pick, Turbo; статистика команды работает во всех режимах)."
                ),
                api_calls_made=1,
                meta_rows_updated=0,
            )

        return SyncReport(
            ok=True,
            message=f"Мета обновлена: {saved} героев ({game_mode}).",
            api_calls_made=1,
            meta_rows_updated=saved,
        )

    def sync_hero_item_builds(
        self,
        hero_id: int,
        bracket_id: str = "ALL",
        position_id: str = "ALL",
    ) -> SyncReport:
        """Загружает популярные предметы героя (1 запрос STRATZ) и сохраняет в SQLite."""
        stratz = self._get_stratz_client()
        op_name = f"heroStats.itemFullPurchase({hero_id},{bracket_id},{position_id})"
        try:
            res = stratz.fetch_hero_item_builds(
                hero_id=hero_id,
                bracket_id=bracket_id,
                position_id=position_id,
            )
            self.db.log_api_call("STRATZ", op_name, res.status_code, res.duration_ms, cost_units=1)
            self._save_rate_limit_headers(res.rate_limit_headers)
        except StratzError as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=str(exc), api_calls_made=1)
        except Exception as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=f"Сетевая ошибка STRATZ: {exc}", api_calls_made=1)

        raw = (res.data.get("heroStats") or {}).get("itemFullPurchase") or []
        rows = compute_hero_item_builds(raw, hero_id=hero_id, bracket_id=bracket_id, position_id=position_id)
        saved = self.db.replace_hero_item_builds(hero_id, bracket_id, position_id, rows)
        return SyncReport(
            ok=True,
            message=f"Сборка предметов обновлена ({saved} предметов).",
            api_calls_made=1,
            meta_rows_updated=saved,
        )

    def sync_team(self, game_mode: str = "ALL_PICK_RANKED") -> SyncReport:
        """Загружает статистику всей команды одним batch-запросом STRATZ и обновляет SQLite."""
        members = self.db.get_team_members()
        if not members:
            return SyncReport(
                ok=True,
                message="Список команды пуст — добавьте Steam ID на вкладке «Моя команда».",
                api_calls_made=0,
            )

        ids = [m.steam_account_id for m in members]
        stratz = self._get_stratz_client()
        op_name = f"players.batch({len(ids)},{game_mode})"
        try:
            res = stratz.fetch_team_players(steam_account_ids=ids, game_mode=game_mode)
            self.db.log_api_call("STRATZ", op_name, res.status_code, res.duration_ms, cost_units=1)
            self._save_rate_limit_headers(res.rate_limit_headers)
        except StratzError as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=str(exc), api_calls_made=1)
        except Exception as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=f"Сетевая ошибка STRATZ: {exc}", api_calls_made=1)

        players_data = res.data.get("players") or []
        updated_count = 0
        now = utc_now_iso()

        for pdata in players_data:
            if not pdata:
                continue
            sid = int(pdata.get("steamAccountId") or 0)
            if sid <= 0:
                continue

            acc = pdata.get("steamAccount") or {}
            persona_name = str(acc.get("name") or "")
            avatar_url = str(acc.get("avatar") or "")
            season_rank = acc.get("seasonRank")
            is_anonymous = bool(acc.get("isAnonymous"))

            if avatar_url:
                self.assets.download_avatar(sid, avatar_url)

            raw_heroes = pdata.get("heroesPerformance") or []
            hero_stats: list[PlayerHeroStat] = []
            mode_matches = 0
            mode_wins = 0

            for hr in raw_heroes:
                hid = int(hr.get("heroId") or 0)
                mc = int(hr.get("matchCount") or 0)
                wc = int(hr.get("winCount") or 0)
                if hid <= 0 or mc <= 0:
                    continue
                mode_matches += mc
                mode_wins += wc
                wr = round((wc / mc) * 100.0, 2)
                imp = round(float(hr.get("imp") or 0.0), 1)
                hero_stats.append(
                    PlayerHeroStat(
                        steam_account_id=sid,
                        game_mode=game_mode,
                        hero_id=hid,
                        hero_name="",
                        match_count=mc,
                        win_count=wc,
                        win_rate=wr,
                        imp=imp,
                        updated_at=now,
                    )
                )

            # Если у игрока закрыта история матчей в Dota 2 (isAnonymous), берем общую статистику профиля
            if mode_matches == 0 and is_anonymous:
                mode_matches = int(pdata.get("matchCount") or 0)
                mode_wins = int(pdata.get("winCount") or 0)

            self.db.save_player_stats(
                steam_account_id=sid,
                game_mode=game_mode,
                persona_name=persona_name,
                season_rank=int(season_rank) if season_rank is not None else None,
                match_count=mode_matches,
                win_count=mode_wins,
                hero_stats=hero_stats,
                avatar_url=avatar_url,
            )
            updated_count += 1

        self.db.set_meta("last_sync_team", utc_now_iso())
        return SyncReport(
            ok=True,
            message=f"Команда обновлена: {updated_count} игроков ({game_mode}).",
            api_calls_made=1,
            team_players_updated=updated_count,
        )

    def sync_team_matches(
        self,
        take_per_player: int = 12,
        game_mode: str | None = None,
    ) -> SyncReport:
        """
        Загружает последние проанализированные матчи для всех игроков команды
        ЗА 1 ОДИН batch-запрос STRATZ и сохраняет в локальную SQLite БД.
        """
        members = self.db.get_team_members()
        if not members:
            return SyncReport(
                ok=True,
                message="Список команды пуст — добавьте SteamID64 игроков.",
                api_calls_made=0,
            )

        team_ids = {m.steam_account_id for m in members}
        stratz = self._get_stratz_client()
        mode_arg = None if (not game_mode or game_mode == "ALL") else game_mode
        op_name = f"players.matches.batch({len(team_ids)},take={take_per_player})"

        try:
            res = stratz.fetch_team_matches(
                steam_account_ids=sorted(team_ids),
                take_per_player=take_per_player,
                game_mode=mode_arg,
            )
            self.db.log_api_call("STRATZ", op_name, res.status_code, res.duration_ms, cost_units=1)
            self._save_rate_limit_headers(res.rate_limit_headers)
        except StratzError as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=str(exc), api_calls_made=1)
        except Exception as exc:
            self.db.log_api_call("STRATZ", op_name, 0, 0, cost_units=1, error_message=str(exc))
            return SyncReport(ok=False, message=f"Сетевая ошибка STRATZ: {exc}", api_calls_made=1)

        # Дедуплицируем матчи по match_id (совместные игры приходят от нескольких игроков)
        raw_matches_by_id: dict[int, dict] = {}
        for p_block in res.data.get("players") or []:
            if not p_block:
                continue
            for m in p_block.get("matches") or []:
                if not m or not m.get("id"):
                    continue
                mid = int(m["id"])
                if mid not in raw_matches_by_id:
                    raw_matches_by_id[mid] = m

        parsed_matches: list[TeamMatch] = []
        for mid, m in raw_matches_by_id.items():
            all_players = m.get("players") or []
            our_players_raw = [p for p in all_players if int(p.get("steamAccountId") or 0) in team_ids]
            if not our_players_raw:
                continue

            team_is_radiant = bool(our_players_raw[0].get("isRadiant"))
            did_radiant_win = bool(m.get("didRadiantWin"))
            is_victory = did_radiant_win if team_is_radiant else (not did_radiant_win)

            win_rates = m.get("winRates") or []
            draft_wr_pct: float | None = None
            if win_rates:
                r0 = float(win_rates[0])
                draft_wr_pct = round((r0 if team_is_radiant else (1.0 - r0)) * 100.0, 1)

            nw_leads_raw = [int(x) for x in (m.get("radiantNetworthLeads") or [])]
            xp_leads_raw = [int(x) for x in (m.get("radiantExperienceLeads") or [])]
            # Нормализуем графики относительно стороны нашей команды (>0 = ведем мы, <0 = враги)
            nw_leads = nw_leads_raw if team_is_radiant else [-x for x in nw_leads_raw]
            xp_leads = xp_leads_raw if team_is_radiant else [-x for x in xp_leads_raw]

            nw_lead_10m: int | None = None
            nw_lead_end: int | None = None
            xp_lead_end: int | None = None
            if nw_leads:
                idx10 = 10 if len(nw_leads) > 10 else len(nw_leads) - 1
                nw_lead_10m = nw_leads[idx10]
                nw_lead_end = nw_leads[-1]
            if xp_leads:
                xp_lead_end = xp_leads[-1]

            top_lane = normalize_lane_outcome(m.get("topLaneOutcome"), team_is_radiant)
            mid_lane = normalize_lane_outcome(m.get("midLaneOutcome"), team_is_radiant)
            bot_lane = normalize_lane_outcome(m.get("bottomLaneOutcome"), team_is_radiant)

            all_player_objs: list[TeamMatchPlayer] = []
            our_player_objs: list[TeamMatchPlayer] = []
            imps: list[int] = []

            for p in all_players:
                psid = int(p.get("steamAccountId") or 0)
                is_stack = psid in team_ids
                imp_val = int(p.get("imp") or 0)
                if is_stack:
                    imps.append(imp_val)
                s_acc = p.get("steamAccount") or {}
                item_ids = [
                    int(p.get(f"item{i}Id") or 0)
                    for i in range(6)
                    if int(p.get(f"item{i}Id") or 0) > 0
                ]
                p_obj = TeamMatchPlayer(
                    match_id=mid,
                    steam_account_id=psid,
                    alias_name="",
                    persona_name=str(s_acc.get("name") or ""),
                    hero_id=int(p.get("heroId") or 0),
                    hero_name="",
                    hero_internal_name="",
                    is_radiant=bool(p.get("isRadiant")),
                    is_victory=bool(p.get("isVictory")),
                    position=str(p.get("position") or ""),
                    lane=str(p.get("lane") or ""),
                    imp=imp_val,
                    award=str(p.get("award") or ""),
                    kills=int(p.get("kills") or 0),
                    deaths=int(p.get("deaths") or 0),
                    assists=int(p.get("assists") or 0),
                    last_hits=int(p.get("numLastHits") or 0),
                    denies=int(p.get("numDenies") or 0),
                    networth=int(p.get("networth") or 0),
                    gpm=int(p.get("goldPerMinute") or 0),
                    xpm=int(p.get("experiencePerMinute") or 0),
                    hero_damage=int(p.get("heroDamage") or 0),
                    tower_damage=int(p.get("towerDamage") or 0),
                    item_ids=item_ids,
                    is_our_stack=is_stack,
                    season_rank=int(s_acc["seasonRank"]) if s_acc.get("seasonRank") is not None else None,
                )
                all_player_objs.append(p_obj)
                if is_stack:
                    our_player_objs.append(p_obj)

            avg_imp = round(sum(imps) / len(imps), 1) if imps else 0.0
            verdict_tag, verdict_reason = analyze_match_verdict(
                is_victory=is_victory,
                draft_wr_pct=draft_wr_pct,
                nw_lead_10m=nw_lead_10m,
                top_lane=top_lane,
                mid_lane=mid_lane,
                bot_lane=bot_lane,
                avg_imp=avg_imp,
            )

            parsed_matches.append(
                TeamMatch(
                    match_id=mid,
                    start_timestamp=int(m.get("startDateTime") or 0),
                    duration_seconds=int(m.get("durationSeconds") or 0),
                    game_mode=str(m.get("gameMode") or ""),
                    actual_rank=int(m["actualRank"]) if m.get("actualRank") is not None else None,
                    team_is_radiant=team_is_radiant,
                    is_victory=is_victory,
                    is_parsed=bool(m.get("parsedDateTime")),
                    draft_wr_pct=draft_wr_pct,
                    nw_lead_10m=nw_lead_10m,
                    nw_lead_end=nw_lead_end,
                    xp_lead_end=xp_lead_end,
                    nw_leads=nw_leads,
                    xp_leads=xp_leads,
                    top_lane=top_lane,
                    mid_lane=mid_lane,
                    bot_lane=bot_lane,
                    verdict_tag=verdict_tag,
                    verdict_reason=verdict_reason,
                    avg_imp=avg_imp,
                    players=our_player_objs,
                    all_players=all_player_objs,
                )
            )

        saved = self.db.upsert_team_matches(parsed_matches)
        self.db.set_meta("last_sync_matches", utc_now_iso())
        return SyncReport(
            ok=True,
            message=f"Загружено матчей команды: {saved} (потрачен ровно 1 запрос STRATZ).",
            api_calls_made=1,
            meta_rows_updated=saved,
        )

    def sync_all(
        self,
        game_mode: str = "ALL_PICK_RANKED",
        bracket_id: str = "ALL",
        position_id: str = "ALL",
        include_constants: bool = True,
    ) -> SyncReport:
        """
        Полный цикл обновления при запуске или по кнопке «Обновить»:
        1) Справочник героев и патчей (Valve Datafeed -> 0 STRATZ запросов)
        2) Мета героев в выбранном режиме/ранге/роли (1 STRATZ запрос)
        3) Статистика команды в выбранном режиме (1 STRATZ запрос, если есть игроки)
        Итого: 1–2 STRATZ запроса за полное обновление!
        """
        warnings: list[str] = []
        heroes_updated = 0
        if include_constants or not self.db.get_heroes():
            heroes_updated, const_warnings = self.sync_constants()
            warnings.extend(const_warnings)

        # Если STRATZ токен еще не вставлен — корректно сообщаем, оставляя данные Valve в БД
        if self._injected_stratz is None and not get_stratz_token():
            return SyncReport(
                ok=True,
                message=(
                    f"Справочник Valve обновлен ({heroes_updated} героев). "
                    "Вставьте STRATZ API ключ для загрузки меты и команды."
                ),
                heroes_updated=heroes_updated,
                warnings=warnings,
            )

        meta_rep = self.sync_meta(game_mode=game_mode, bracket_id=bracket_id, position_id=position_id)
        if not meta_rep.ok:
            warnings.append(meta_rep.message)

        team_rep = self.sync_team(game_mode=game_mode)
        if not team_rep.ok:
            warnings.append(team_rep.message)

        overall_ok = meta_rep.ok and team_rep.ok
        parts = []
        if heroes_updated:
            parts.append(f"героев: {heroes_updated}")
        if meta_rep.meta_rows_updated:
            parts.append(f"мета: {meta_rep.meta_rows_updated}")
        if team_rep.team_players_updated:
            parts.append(f"команда: {team_rep.team_players_updated}")

        summary_msg = (
            f"Синхронизация завершена ({', '.join(parts) or 'без изменений'})."
            if overall_ok
            else f"Обновлено с предупреждениями: {'; '.join(warnings)}"
        )
        return SyncReport(
            ok=overall_ok,
            message=summary_msg,
            api_calls_made=meta_rep.api_calls_made + team_rep.api_calls_made,
            heroes_updated=heroes_updated,
            meta_rows_updated=meta_rep.meta_rows_updated,
            team_players_updated=team_rep.team_players_updated,
            warnings=warnings,
        )
