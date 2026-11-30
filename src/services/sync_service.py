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
