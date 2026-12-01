from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.api.stratz_client import StratzCallResult
from src.config import (
    compute_average_team_rank,
    compute_meta_tier,
    compute_position_meta_tier,
    format_relative_time,
    format_season_rank,
    normalize_steam_id32,
)
from src.database.db import DatabaseManager
from src.models.domain import Hero, Item, PatchInfo
from src.services.asset_manager import AssetManager, hero_slug, item_slug
from src.services.sync_service import (
    SyncService,
    analyze_match_verdict,
    compute_hero_item_builds,
    compute_meta_rows_from_win_day,
    compute_role_meta_entries,
    extract_match_events,
    normalize_lane_outcome,
    reconstruct_skill_order_1_to_10,
)


class FakeValveClient:
    def fetch_heroes(self, language: str = "english"):
        heroes = [
            Hero(hero_id=1, name="npc_dota_hero_antimage", display_name="Anti-Mage", ru_name="Anti-Mage" if language == "russian" else "", primary_attr="Ловкость", is_new=False),
            Hero(hero_id=138, name="npc_dota_hero_muerta", display_name="Muerta", ru_name="Muerta" if language == "russian" else "", primary_attr="Интеллект", is_new=True),
            Hero(hero_id=145, name="npc_dota_hero_kez", display_name="Kez", ru_name="Kez" if language == "russian" else "", primary_attr="Ловкость", is_new=True),
        ]
        return heroes, 200, 42

    def fetch_patches(self, language: str = "english"):
        return [
            PatchInfo(version="7.38", release_timestamp=1740000000, is_latest=False),
            PatchInfo(version="7.42a", release_timestamp=1795507200, is_latest=True),
        ], 200, 35

    def fetch_items(self, language: str = "english"):
        return [
            Item(item_id=1, name="item_blink", display_name="Blink Dagger", is_recipe=False),
            Item(item_id=116, name="item_black_king_bar", display_name="Black King Bar", is_recipe=False),
            Item(item_id=115, name="item_recipe_black_king_bar", display_name="BKB Recipe", is_recipe=True),
        ], 200, 28


class FakeStratzClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch_meta_win_day(self, game_mode="ALL_PICK_RANKED", bracket_id="ALL", position_id="ALL", take_days=14):
        self.calls.append(f"meta:{game_mode}:{bracket_id}:{position_id}")
        records = [
            {"heroId": 1, "day": 1, "matchCount": 100, "winCount": 48},
            {"heroId": 1, "day": 2, "matchCount": 100, "winCount": 48},
            {"heroId": 1, "day": 3, "matchCount": 100, "winCount": 52},
            {"heroId": 1, "day": 4, "matchCount": 100, "winCount": 52},
            {"heroId": 1, "day": 5, "matchCount": 100, "winCount": 52},
            {"heroId": 145, "day": 1, "matchCount": 200, "winCount": 110},
            {"heroId": 145, "day": 5, "matchCount": 200, "winCount": 120},
        ]
        return StratzCallResult(
            data={"heroStats": {"winDay": records}},
            status_code=200,
            duration_ms=110,
            rate_limit_headers={"x-ratelimit-remaining-hour": "1498", "x-ratelimit-limit-hour": "1500"},
        )

    def fetch_hero_item_builds(self, hero_id=1, bracket_id="ALL", position_id="ALL"):
        self.calls.append(f"items:{hero_id}:{bracket_id}:{position_id}")
        return StratzCallResult(
            data={
                "heroStats": {
                    "itemFullPurchase": [
                        {"itemId": 1, "matchCount": 100, "winCount": 55, "time": 12},
                        {"itemId": 1, "matchCount": 100, "winCount": 57, "time": 16},
                        {"itemId": 116, "matchCount": 150, "winCount": 90, "time": 24},
                    ]
                }
            },
            status_code=200,
            duration_ms=85,
            rate_limit_headers={},
        )

    def fetch_team_players(self, steam_account_ids, game_mode="ALL_PICK_RANKED", hero_take=200):
        self.calls.append(f"team:{len(steam_account_ids)}:{game_mode}")
        return StratzCallResult(
            data={
                "players": [
                    {
                        "steamAccountId": steam_account_ids[0],
                        "steamAccount": {"id": steam_account_ids[0], "name": "DendiTest", "seasonRank": 73},
                        "matchCount": 1000,
                        "winCount": 530,
                        "heroesPerformance": [
                            {"heroId": 1, "matchCount": 20, "winCount": 14, "imp": 4.2},
                            {"heroId": 145, "matchCount": 10, "winCount": 4, "imp": -1.5},
                        ],
                    }
                ]
            },
            status_code=200,
            duration_ms=95,
            rate_limit_headers={},
        )

    def fetch_team_matches(self, steam_account_ids, take_per_player=12, game_mode=None):
        self.calls.append(f"matches:{len(steam_account_ids)}:{take_per_player}")
        sample_match = {
            "id": 9000001,
            "startDateTime": 1795910400,
            "durationSeconds": 2450,
            "didRadiantWin": False,
            "gameMode": "ALL_PICK_RANKED",
            "actualRank": 72,
            "parsedDateTime": 1795913000,
            "topLaneOutcome": "DIRE_STOMP",
            "midLaneOutcome": "DIRE_VICTORY",
            "bottomLaneOutcome": "TIE",
            "winRates": [0.51, 0.45, 0.40],
            "radiantNetworthLeads": [0, -200, -500, -800, -1100, -1400, -1800, -2200, -2600, -3000, -3500, -9000],
            "radiantExperienceLeads": [0, -100, -300, -600, -900, -1200, -1600, -2100, -2500, -3100, -4000, -11000],
            "players": [
                {
                    "steamAccountId": steam_account_ids[0],
                    "steamAccount": {"name": "Tester", "seasonRank": 73},
                    "isRadiant": True,
                    "isVictory": False,
                    "heroId": 1,
                    "position": "POSITION_1",
                    "lane": "SAFE_LANE",
                    "imp": -8,
                    "award": "NONE",
                    "kills": 5,
                    "deaths": 7,
                    "assists": 6,
                    "numLastHits": 310,
                    "numDenies": 12,
                    "networth": 18200,
                    "goldPerMinute": 540,
                    "experiencePerMinute": 620,
                    "heroDamage": 21500,
                    "towerDamage": 1800,
                    "item0Id": 1,
                    "item1Id": 116,
                    "item2Id": 0,
                    "item3Id": 0,
                    "item4Id": 0,
                    "item5Id": 0,
                },
                {
                    "steamAccountId": 555000111,
                    "steamAccount": {"name": "EnemyMid", "seasonRank": 74},
                    "isRadiant": False,
                    "isVictory": True,
                    "heroId": 145,
                    "position": "POSITION_2",
                    "lane": "MID_LANE",
                    "imp": 22,
                    "award": "MVP",
                    "kills": 14,
                    "deaths": 2,
                    "assists": 11,
                    "numLastHits": 290,
                    "numDenies": 15,
                    "networth": 24500,
                    "goldPerMinute": 670,
                    "experiencePerMinute": 790,
                    "heroDamage": 34000,
                    "towerDamage": 5200,
                    "item0Id": 1,
                    "item1Id": 116,
                    "item2Id": 0,
                    "item3Id": 0,
                    "item4Id": 0,
                    "item5Id": 0,
                },
            ],
        }
        return StratzCallResult(
            data={"players": [{"steamAccountId": steam_account_ids[0], "matches": [sample_match]}]},
            status_code=200,
            duration_ms=120,
            rate_limit_headers={},
        )

    def fetch_overview_role_meta_7k(self, game_mode: str = "ALL_PICK_RANKED"):
        sample = [
            {"heroId": 145, "matchCount": 6000, "winCount": 3360},
            {"heroId": 1, "matchCount": 4200, "winCount": 2184},
            {"heroId": 138, "matchCount": 2500, "winCount": 1225},
        ]
        return StratzCallResult(
            data={"heroStats": {f"p{i}": sample for i in range(1, 6)}},
            status_code=200,
            duration_ms=90,
            rate_limit_headers={},
        )

    def fetch_batch_role_item_builds(self, hero_pos_pairs, bracket_basic: str = "DIVINE_IMMORTAL"):
        sample_items = [
            {"itemId": 1, "matchCount": 500, "winCount": 280, "time": 12},
            {"itemId": 116, "matchCount": 420, "winCount": 240, "time": 24},
        ]
        return StratzCallResult(
            data={"heroStats": {f"h{i}": sample_items for i in range(len(hero_pos_pairs))}},
            status_code=200,
            duration_ms=80,
            rate_limit_headers={},
        )

    def fetch_hero_matchups(self, hero_ids, bracket_basic: str = "DIVINE_IMMORTAL", take: int = 130):
        out = []
        for hid in hero_ids:
            out.append(
                {
                    "heroId": hid,
                    "with": [{"heroId2": 145 if hid != 145 else 1, "matchCount": 400, "winCount": 228, "synergy": 2.4}],
                    "vs": [
                        {"heroId2": 138, "matchCount": 320, "winCount": 195, "synergy": 4.8},
                        {"heroId2": 1, "matchCount": 280, "winCount": 160, "synergy": 3.1},
                    ],
                }
            )
        return StratzCallResult(
            data={"heroStats": {"matchUp": out}},
            status_code=200,
            duration_ms=70,
            rate_limit_headers={},
        )


def test_normalize_steam_id32() -> None:
    assert normalize_steam_id32("123456789") == 123456789
    assert normalize_steam_id32(76561198083722517) == 123456789
    assert normalize_steam_id32("https://stratz.com/players/884797802") == 884797802
    assert normalize_steam_id32("https://www.dotabuff.com/players/884797802/") == 884797802
    assert normalize_steam_id32("https://steamcommunity.com/profiles/76561198083722517") == 123456789
    with pytest.raises(ValueError):
        normalize_steam_id32("0")
    with pytest.raises(ValueError):
        normalize_steam_id32("not-an-id")


def test_format_season_rank() -> None:
    assert format_season_rank(73) == "Divine 3"
    assert format_season_rank(80) == "Immortal"
    assert format_season_rank(None) == "Без ранга"
    avg_medal, avg_mmr, spread = compute_average_team_rank([62, 71, 72, 55, 73])
    assert avg_medal == "Ancient 5"
    assert 4000 <= avg_mmr <= 5000
    assert spread == "Legend 5 – Divine 3"


def test_slug_helpers() -> None:
    assert hero_slug("npc_dota_hero_antimage") == "antimage"
    assert hero_slug("kez") == "kez"
    assert item_slug("item_black_king_bar") == "black_king_bar"
    assert item_slug("item_recipe_mjollnir") == "recipe"


def test_compute_meta_rows_delta() -> None:
    records = [
        {"heroId": 1, "day": 1, "matchCount": 100, "winCount": 48},
        {"heroId": 1, "day": 2, "matchCount": 100, "winCount": 48},
        {"heroId": 1, "day": 3, "matchCount": 100, "winCount": 54},
        {"heroId": 1, "day": 4, "matchCount": 100, "winCount": 54},
        {"heroId": 1, "day": 5, "matchCount": 100, "winCount": 54},
    ]
    rows = compute_meta_rows_from_win_day(records, "ALL_PICK_RANKED", "ALL", "ALL")
    assert len(rows) == 1
    assert rows[0].match_count == 500
    assert rows[0].win_count == 258
    assert rows[0].win_rate == 51.6
    assert rows[0].win_rate_delta == 6.0


def test_compute_hero_item_builds() -> None:
    raw = [
        {"itemId": 1, "matchCount": 100, "winCount": 50, "time": 10},
        {"itemId": 1, "matchCount": 100, "winCount": 60, "time": 20},
    ]
    rows = compute_hero_item_builds(raw, hero_id=1, bracket_id="ALL", position_id="ALL")
    assert len(rows) == 1
    assert rows[0].match_count == 200
    assert rows[0].win_rate == 55.0
    assert rows[0].avg_minute == 15.0


def test_sync_service_and_db_pipeline(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "test.db")
    db.add_or_update_team_member(123456789, "Капитан", "Pos 1")

    fake_stratz = FakeStratzClient()
    service = SyncService(db=db, valve_client=FakeValveClient(), stratz_client=fake_stratz)

    report = service.sync_all(game_mode="ALL_PICK_RANKED", bracket_id="ALL", position_id="ALL")
    assert report.ok is True
    assert report.heroes_updated == 3
    assert report.meta_rows_updated == 2
    assert report.team_players_updated == 1
    assert report.api_calls_made == 2
    assert db.get_meta("stratz_x-ratelimit-remaining-hour") == "1498"

    # Проверка справочника предметов и сборки героя
    items = db.get_items(include_recipes=False)
    assert len(items) == 2
    build_rep = service.sync_hero_item_builds(hero_id=1)
    assert build_rep.ok is True
    builds = db.get_hero_item_builds(hero_id=1)
    assert len(builds) == 2
    assert builds[0].item_name == "Blink Dagger"
    assert builds[0].avg_minute == 14.0

    # Проверка меты и internal_name для иконок
    meta = db.get_meta_stats(game_mode="ALL_PICK_RANKED", bracket_id="ALL", position_id="ALL")
    assert len(meta) == 2
    assert meta[0].hero_name == "Kez"
    assert meta[0].hero_internal_name == "npc_dota_hero_kez"

    # Проверка команды
    team = db.get_team_summaries("ALL_PICK_RANKED")
    assert len(team) == 1
    assert team[0].top_hero_name == "Anti-Mage"
    assert team[0].top_hero_internal_name == "npc_dota_hero_antimage"

    # Каскадное удаление
    db.remove_team_member(123456789)
    assert db.get_team_members() == []
    assert db.get_player_hero_stats(123456789, "ALL_PICK_RANKED") == []


def test_tier_and_relative_time() -> None:
    assert compute_meta_tier(55.0, 12.0, 1.5) == "S"
    assert compute_meta_tier(51.5, 8.0, 0.2) == "A"
    assert compute_meta_tier(45.0, 2.0, -1.5) == "D"
    assert format_relative_time("") == "еще не обновлялось"

    # Ringmaster на Pos 3 (Оффлейн): 0.2% игр героя -> без иконки тира ('') и внизу списка!
    rm_p3_tier, rm_p3_score, rm_p3_off = compute_position_meta_tier(
        win_rate=56.0, match_count=85, total_slice_picks=200000,
        win_rate_delta=1.0, position_id="POSITION_3", hero_role_share_pct=0.2,
    )
    assert rm_p3_tier == "" and rm_p3_off is True and rm_p3_score < 0

    # Сильный профильный оффлейнер (Beastmaster Pos 3: 53.5% WR, 5% пиков роли, 92% игр на Pos 3) -> S/A
    bm_tier, bm_score, bm_off = compute_position_meta_tier(
        win_rate=53.5, match_count=10000, total_slice_picks=200000,
        win_rate_delta=0.8, position_id="POSITION_3", hero_role_share_pct=92.0,
    )
    assert bm_tier in ("S", "A") and bm_off is False and bm_score > rm_p3_score

    # Ringmaster на Pos 4 (42% игр героя, 2% пиков роли, 53% WR) -> полноценный тир A/S
    rm_p4_tier, _, rm_p4_off = compute_position_meta_tier(
        win_rate=53.0, match_count=4500, total_slice_picks=200000,
        win_rate_delta=0.5, position_id="POSITION_4", hero_role_share_pct=42.0,
    )
    assert rm_p4_tier in ("S", "A", "B") and rm_p4_off is False


def test_match_verdict_and_lanes() -> None:
    assert normalize_lane_outcome("RADIANT_STOMP", True) == "STOMP"
    assert normalize_lane_outcome("RADIANT_STOMP", False) == "STOMPED"
    assert normalize_lane_outcome("TIE", False) == "TIE"

    tag1, _ = analyze_match_verdict(False, 41.0, 200, "TIE", "WIN", "TIE", 0.0)
    assert tag1 == "Проиграли из-за пика"

    tag2, _ = analyze_match_verdict(False, 52.0, -3400, "STOMPED", "LOSS", "TIE", -5.0)
    assert tag2 == "Проиграли линии"

    tag3, _ = analyze_match_verdict(True, 43.0, -2500, "LOSS", "LOSS", "WIN", 6.0)
    assert tag3 == "Камбэк"


def test_reconstruct_skill_order_1_to_10() -> None:
    abilities = [
        {"id": 5023, "slug": "earthshaker_fissure", "name": "Fissure", "is_ultimate": False, "is_innate": False},
        {"id": 5024, "slug": "earthshaker_enchant_totem", "name": "Enchant Totem", "is_ultimate": False, "is_innate": False},
        {"id": 5025, "slug": "earthshaker_aftershock", "name": "Aftershock", "is_ultimate": False, "is_innate": False},
        {"id": 5026, "slug": "earthshaker_echo_slam", "name": "Echo Slam", "is_ultimate": True, "is_innate": False},
    ]
    min_rows = [
        {"abilityId": 5024, "level": 1, "matchCount": 9000},
        {"abilityId": 5025, "level": 2, "matchCount": 8500},
        {"abilityId": 5023, "level": 4, "matchCount": 7000},
    ]
    max_rows = [
        {"abilityId": 5025, "level": 7, "matchCount": 8000},
        {"abilityId": 5024, "level": 10, "matchCount": 7500},
        {"abilityId": 5023, "level": 14, "matchCount": 5000},
    ]
    steps = reconstruct_skill_order_1_to_10(abilities, min_rows, max_rows)
    assert len(steps) == 10
    assert [s.ability_id for s in steps] == [5024, 5025, 5025, 5023, 5025, 5026, 5025, 5024, 5024, 5024]


def test_compute_role_meta_entries() -> None:
    raw = [
        {"heroId": 50, "matchCount": 40000, "winCount": 22120},  # 55.3% high vol -> S
        {"heroId": 102, "matchCount": 9000, "winCount": 4680},  # 52.0% solid -> A
        {"heroId": 1, "matchCount": 4000, "winCount": 1840},    # 46.0% weak -> D/C
        {"heroId": 99, "matchCount": 12, "winCount": 12},       # 100% tiny sample -> filtered out
    ]
    entries = compute_role_meta_entries(raw, position_id="POSITION_5", limit=5)
    assert entries[0].hero_id == 50
    assert entries[0].tier == "S"
    assert entries[0].rating >= 90
    assert entries[1].hero_id == 102
    assert all(e.hero_id != 99 for e in entries)


def test_extract_match_events() -> None:
    events = extract_match_events(
        team_is_radiant=True,
        first_blood_time=89,
        tower_deaths=[
            {"time": 646, "npcId": 26, "isRadiant": False, "attacker": 135},  # Dire T1 Top -> ours
            {"time": 1800, "npcId": 39, "isRadiant": True, "attacker": 59},  # Radiant Mid Melee Rax -> enemy
        ],
        our_kills_by_min=[0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 4],
        enemy_kills_by_min=[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        nw_leads=[0, 100, 200, 300, 400, 500, 600, 700, 800, 900, 5200],
    )
    kinds = [e["kind"] for e in events]
    assert "FIRST_BLOOD" in kinds
    assert "TOWER" in kinds
    assert "BARRACKS" in kinds
    assert "TEAMFIGHT" in kinds
    tower_ev = next(e for e in events if e["kind"] == "TOWER")
    assert tower_ev["is_ours"] is True and "T1 Топ" in tower_ev["label"]
    rax_ev = next(e for e in events if e["kind"] == "BARRACKS")
    assert rax_ev["is_ours"] is False and "Казармы" in rax_ev["label"]


def test_draft_simulator_evaluation(tmp_path: Path) -> None:
    from src.services.draft_analyzer import DraftSlotInput, evaluate_team_draft

    db = DatabaseManager(db_path=tmp_path / "draft.db")
    service = SyncService(db=db, valve_client=FakeValveClient(), stratz_client=FakeStratzClient())
    db.add_or_update_team_member(123456789, "Tester", "Pos 1 · Керри", slot=1)
    service.sync_all(game_mode="ALL_PICK_RANKED")
    # Догружаем синергии в кэш
    mu_rep = service.sync_draft_matchups([1, 138, 145])
    assert mu_rep.ok is True and mu_rep.api_calls_made == 1
    # Повторный вызов берет из кэша (0 запросов)
    mu_rep2 = service.sync_draft_matchups([1, 138, 145])
    assert mu_rep2.api_calls_made == 0

    heroes = {h.hero_id: h for h in db.get_heroes()}
    slots = [
        DraftSlotInput(1, "Керри", 123456789, "Богдан", heroes[1]),
        DraftSlotInput(2, "Мидер", 0, "Артём", heroes[145]),
        DraftSlotInput(3, "Оффлейн", 0, "Сергей", heroes[138]),
    ]
    ev = evaluate_team_draft(db, slots, game_mode="ALL_PICK_RANKED")
    assert 5 <= ev.score <= 100
    assert ev.verdict_level in ("good", "normal", "bad")
    assert len(ev.pick_reports) == 3
    assert ev.pick_reports[0].has_matchup_data is True

    # Проверка жёстких порогов личного пула (<50 плохо / 50-150 норм / 150+ хорошо) и позиции (Dark Seer на Pos 5)
    from src.models.domain import PlayerHeroStat, RoleMetaEntry
    ds = Hero(hero_id=55, name="npc_dota_hero_dark_seer", display_name="Dark Seer", primary_attr="Универсал")
    db.upsert_heroes([ds])
    db.replace_overview_role_meta(
        "ALL_PICK_RANKED",
        {
            "POSITION_1": [RoleMetaEntry(55, "Dark Seer", "npc_dota_hero_dark_seer", "POSITION_1", 10, 5, 50.0, 20, "D")],
            "POSITION_2": [RoleMetaEntry(55, "Dark Seer", "npc_dota_hero_dark_seer", "POSITION_2", 50, 25, 50.0, 25, "D")],
            "POSITION_3": [RoleMetaEntry(55, "Dark Seer", "npc_dota_hero_dark_seer", "POSITION_3", 4000, 2100, 52.5, 82, "A")],
            "POSITION_4": [RoleMetaEntry(55, "Dark Seer", "npc_dota_hero_dark_seer", "POSITION_4", 40, 20, 50.0, 25, "D")],
            "POSITION_5": [RoleMetaEntry(55, "Dark Seer", "npc_dota_hero_dark_seer", "POSITION_5", 15, 7, 46.7, 18, "D")],
        },
    )
    db.save_player_stats(
        steam_account_id=123456789,
        game_mode="ALL_PICK_RANKED",
        persona_name="Tester",
        season_rank=72,
        match_count=300,
        win_count=160,
        hero_stats=[
            PlayerHeroStat(123456789, "ALL_PICK_RANKED", 1, "Anti-Mage", 110, 62, 56.4, 8.0),
            PlayerHeroStat(123456789, "ALL_PICK_RANKED", 145, "Kez", 80, 42, 52.5, 2.0),
            PlayerHeroStat(123456789, "ALL_PICK_RANKED", 138, "Muerta", 50, 26, 52.0, 1.0),
            PlayerHeroStat(123456789, "ALL_PICK_RANKED", 55, "Dark Seer", 12, 6, 50.0, 0.0),
        ],
    )
    bad_ev = evaluate_team_draft(
        db,
        [
            DraftSlotInput(1, "Carry", 123456789, "Богдан", heroes[1]),
            DraftSlotInput(2, "Mid", 123456789, "Артём", heroes[145]),
            DraftSlotInput(3, "Offlane", 123456789, "Сергей", heroes[138]),
            DraftSlotInput(5, "Hard Support", 123456789, "Захар", ds),
        ],
        game_mode="ALL_PICK_RANKED",
    )
    assert bad_ev.pick_reports[0].personal_tier == "good"    # 110 >= 100 (зелёный)
    assert bad_ev.pick_reports[1].personal_tier == "okay"    # 75 <= 80 < 100 (оранжевый)
    assert bad_ev.pick_reports[2].personal_tier == "normal"  # 35 <= 50 < 75 (жёлтый)
    assert bad_ev.pick_reports[3].personal_tier == "bad"     # 12 < 35 (красный)
    assert bad_ev.pick_reports[3].role_fit_status == "terrible"
    assert bad_ev.pick_reports[3].main_role_name == "Offlane"
    assert any("Dark Seer" in c and "Ужасный выбор на позицию" in c for c in bad_ev.cons)


def test_generate_random_draft_strict_positions(tmp_path: Path) -> None:
    import random
    from src.models.domain import PlayerHeroStat, RoleMetaEntry
    from src.services.draft_analyzer import generate_random_draft

    db = DatabaseManager(tmp_path / "rand_draft.db")
    hero_specs = [
        (1, "Anti-Mage", "POSITION_1"),
        (6, "Drow Ranger", "POSITION_1"),
        (13, "Puck", "POSITION_2"),
        (17, "Storm Spirit", "POSITION_2"),
        (55, "Dark Seer", "POSITION_3"),
        (129, "Mars", "POSITION_3"),
        (7, "Earthshaker", "POSITION_4"),
        (26, "Lion", "POSITION_4"),
        (5, "Crystal Maiden", "POSITION_5"),
        (50, "Dazzle", "POSITION_5"),
    ]
    db.upsert_heroes(
        [
            Hero(hid, f"npc_dota_hero_{hid}", name, name, "agi", 0, None)
            for hid, name, _pos in hero_specs
        ]
    )
    role_meta: dict[str, list[RoleMetaEntry]] = {f"POSITION_{i}": [] for i in range(1, 6)}
    for hid, name, main_pos in hero_specs:
        for i in range(1, 6):
            pos = f"POSITION_{i}"
            mc = 3000 if pos == main_pos else 15
            wr = 53.0 if pos == main_pos else 44.0
            tier = "S" if pos == main_pos else "D"
            role_meta[pos].append(
                RoleMetaEntry(hid, name, f"npc_dota_hero_{hid}", pos, mc, int(mc * wr / 100), wr, 85 if pos == main_pos else 20, tier)
            )
    db.replace_overview_role_meta("ALL_PICK_RANKED", role_meta)

    # У игрока 1 (Carry) наигран Anti-Mage (200 игр) и непрофильный Dark Seer (300 игр — не должен попасть на Carry!)
    db.add_or_update_team_member(101, "CarryPlayer", "Pos 1 · Carry", slot=1)
    db.save_player_stats(
        steam_account_id=101,
        game_mode="ALL_PICK_RANKED",
        persona_name="CarryPlayer",
        season_rank=72,
        match_count=500,
        win_count=280,
        hero_stats=[
            PlayerHeroStat(101, "ALL_PICK_RANKED", 1, "Anti-Mage", 200, 120, 60.0, 5.0),
            PlayerHeroStat(101, "ALL_PICK_RANKED", 55, "Dark Seer", 300, 200, 66.7, 9.0),
        ],
    )

    slot_accounts = {1: 101, 2: 0, 3: 0, 4: 0, 5: 0}
    expected_by_slot = {
        1: {1, 6},
        2: {13, 17},
        3: {55, 129},
        4: {7, 26},
        5: {5, 50},
    }
    for mode in ("best_mixed", "our_best", "meta", "meta_near"):
        picked = generate_random_draft(
            db, slot_accounts, mode=mode, game_mode="ALL_PICK_RANKED", rng=random.Random(42)
        )
        assert len(picked) == 5
        assert len(set(picked.values())) == 5  # все 5 уникальны
        for slot, hid in picked.items():
            assert hid in expected_by_slot[slot], f"mode={mode}, slot={slot} got off-role hero {hid}"
        if mode == "our_best":
            assert picked[1] == 1  # Anti-Mage (строго на Carry), а НЕ Dark Seer!

    # Проверка exclude_hero_ids для вражеского рандома (не пересекается с союзниками)
    ally_set = {1, 13, 55, 7, 5}
    enemy_picked = generate_random_draft(
        db, {}, mode="meta_near", game_mode="ALL_PICK_RANKED", exclude_hero_ids=ally_set, rng=random.Random(9)
    )
    assert len(enemy_picked) == 5
    assert set(enemy_picked.values()).isdisjoint(ally_set)


def test_draft_push_warning_and_stage_curves(tmp_path: Path) -> None:
    from src.services.draft_analyzer import DraftSlotInput, evaluate_team_draft

    db = DatabaseManager(tmp_path / "stages.db")
    hero_list = [
        Hero(44, "npc_dota_hero_phantom_assassin", "Phantom Assassin", "Phantom Assassin", "agi", 0, None),
        Hero(13, "npc_dota_hero_puck", "Puck", "Puck", "int", 0, None),
        Hero(129, "npc_dota_hero_mars", "Mars", "Mars", "str", 0, None),
        Hero(14, "npc_dota_hero_pudge", "Pudge", "Pudge", "str", 0, None),
        Hero(119, "npc_dota_hero_dark_willow", "Dark Willow", "Dark Willow", "int", 0, None),
        Hero(67, "npc_dota_hero_spectre", "Spectre", "Spectre", "agi", 0, None),
        Hero(74, "npc_dota_hero_invoker", "Invoker", "Invoker", "int", 0, None),
        Hero(33, "npc_dota_hero_enigma", "Enigma", "Enigma", "all", 0, None),
        Hero(86, "npc_dota_hero_rubick", "Rubick", "Rubick", "int", 0, None),
        Hero(111, "npc_dota_hero_oracle", "Oracle", "Oracle", "int", 0, None),
        Hero(70, "npc_dota_hero_ursa", "Ursa", "Ursa", "agi", 0, None),
        Hero(59, "npc_dota_hero_huskar", "Huskar", "Huskar", "str", 0, None),
        Hero(77, "npc_dota_hero_lycan", "Lycan", "Lycan", "str", 0, None),
        Hero(100, "npc_dota_hero_tusk", "Tusk", "Tusk", "str", 0, None),
        Hero(85, "npc_dota_hero_undying", "Undying", "Undying", "str", 0, None),
    ]
    db.upsert_heroes(hero_list)
    hmap = {h.hero_id: h for h in hero_list}

    # 1. Драфт с Phantom Assassin: Tower Damage в ЖЁЛТОМ предупреждении (warnings), а НЕ в красных рисках!
    pa_ev = evaluate_team_draft(
        db,
        [
            DraftSlotInput(1, "Carry", 0, "P1", hmap[44]),
            DraftSlotInput(2, "Mid", 0, "P2", hmap[13]),
            DraftSlotInput(3, "Offlane", 0, "P3", hmap[129]),
            DraftSlotInput(4, "Soft Support", 0, "P4", hmap[14]),
            DraftSlotInput(5, "Hard Support", 0, "P5", hmap[119]),
        ],
    )
    assert any("Phantom Assassin" in w and "Tower Damage" in w for w in pa_ev.warnings)
    assert not any("Слабый урон по вышкам" in c for c in pa_ev.cons)
    assert [s.label for s in pa_ev.stage_stats] == ["Laning", "Early game", "Mid game", "Late game", "End game"]
    # При 0 личных играх pure_draft_score (без пула) должен быть существенно выше общего score
    assert pa_ev.pure_draft_score > pa_ev.score + 15
    assert pa_ev.pure_draft_label in ("Хороший", "Нормальный", "Плохой")

    # 2. Жадный лейт-драфт: проседает Laning, пик в End game
    late_ev = evaluate_team_draft(
        db,
        [
            DraftSlotInput(1, "Carry", 0, "P1", hmap[67]),
            DraftSlotInput(2, "Mid", 0, "P2", hmap[74]),
            DraftSlotInput(3, "Offlane", 0, "P3", hmap[33]),
            DraftSlotInput(4, "Soft Support", 0, "P4", hmap[86]),
            DraftSlotInput(5, "Hard Support", 0, "P5", hmap[111]),
        ],
    )
    by_code = {s.code: s for s in late_ev.stage_stats}
    assert by_code["laning"].is_dip is True
    assert by_code["end"].score > by_code["laning"].score + 20

    # 3. Темпо-пуш драфт: пик в Early game, проседает в End game
    early_ev = evaluate_team_draft(
        db,
        [
            DraftSlotInput(1, "Carry", 0, "P1", hmap[70]),
            DraftSlotInput(2, "Mid", 0, "P2", hmap[59]),
            DraftSlotInput(3, "Offlane", 0, "P3", hmap[77]),
            DraftSlotInput(4, "Soft Support", 0, "P4", hmap[100]),
            DraftSlotInput(5, "Hard Support", 0, "P5", hmap[85]),
        ],
    )
    by_code2 = {s.code: s for s in early_ev.stage_stats}
    assert by_code2["end"].is_dip is True
    assert by_code2["early"].score > by_code2["end"].score + 25
    # Ursa + Huskar + Lycan — элитные рошан-киллеры -> «Очень быстрый» Рошан (>=78)
    assert early_ev.roshan_score >= 78
    assert early_ev.roshan_level == "strong"
    assert early_ev.roshan_score > pa_ev.roshan_score


def test_match_analyzer_v2_throw_and_comeback() -> None:
    from src.models.domain import TeamMatch, TeamMatchPlayer
    from src.services.match_analyzer import analyze_match_detailed, compute_team_error_analytics
    from src.ui.styles import build_stylesheet

    p1 = TeamMatchPlayer(
        match_id=1, steam_account_id=10, alias_name="Богдан", persona_name="Vilmarey",
        hero_id=1, hero_name="Anti-Mage", hero_internal_name="npc_dota_hero_antimage",
        is_radiant=True, is_victory=False, position="POSITION_1", lane="SAFE_LANE",
        imp=-20, award="", kills=2, deaths=11, assists=4, last_hits=180, denies=5,
        networth=15000, gpm=410, xpm=480, hero_damage=12000, tower_damage=400,
        item_ids=[63, 145], is_our_stack=True,
    )
    e1 = TeamMatchPlayer(
        match_id=1, steam_account_id=99, alias_name="Enemy", persona_name="Enemy",
        hero_id=6, hero_name="Drow", hero_internal_name="npc_dota_hero_drow_ranger",
        is_radiant=False, is_victory=True, position="POSITION_1", lane="SAFE_LANE",
        imp=25, award="MVP", kills=15, deaths=2, assists=10, last_hits=310, denies=12,
        networth=26000, gpm=650, xpm=720, hero_damage=35000, tower_damage=9000,
        item_ids=[116], is_our_stack=False,
    )
    # Матч, где команда вела +9.5k NW, а потом проиграла (Throw!)
    throw_match = TeamMatch(
        match_id=1, start_timestamp=1790000000, duration_seconds=2400, game_mode="ALL_PICK_RANKED",
        actual_rank=65, team_is_radiant=True, is_victory=False, is_parsed=True,
        draft_wr_pct=43.0, nw_lead_10m=1500, nw_lead_end=-6000,
        top_lane="WIN", mid_lane="TIE", bot_lane="WIN",
        verdict_tag="", verdict_reason="", avg_imp=-10.0,
        players=[p1], all_players=[p1, e1],
        nw_leads=[0, 500, 1000, 1500, 2000, 3000, 5000, 7000, 9500, 8000, 4000, 1000, -2000, -4000, -6000],
    )
    rep = analyze_match_detailed(throw_match)
    assert rep.is_throw is True
    assert "Throw" in rep.verdict_tag or "HG" in rep.verdict_tag
    assert len(rep.stages) == 4
    assert any(m.category == "Throw" for m in rep.mistakes)
    assert any("Фарм" in m.category for m in rep.mistakes)

    # Камбэк с -7k в мидгейме
    cb_match = TeamMatch(
        match_id=2, start_timestamp=1790001000, duration_seconds=2200, game_mode="ALL_PICK_RANKED",
        actual_rank=65, team_is_radiant=True, is_victory=True, is_parsed=True,
        draft_wr_pct=50.0, nw_lead_10m=-1000, nw_lead_end=12000,
        top_lane="TIE", mid_lane="LOSS", bot_lane="WIN",
        verdict_tag="", verdict_reason="", avg_imp=12.0,
        players=[p1], all_players=[p1, e1],
        nw_leads=[0, -500, -1000, -3000, -7000, -5000, -1000, 4000, 9000, 12000],
    )
    rep2 = analyze_match_detailed(cb_match)
    assert rep2.is_comeback is True
    assert rep2.verdict_tag == "Мидгейм-камбэк"

    an = compute_team_error_analytics([throw_match, cb_match])
    assert an.total_matches == 2 and an.throw_count == 1 and an.comeback_count == 1
    assert "#05070a" in build_stylesheet("oled", 1.0)
    assert "#f1f5f9" in build_stylesheet("light", 1.15)


def test_gui_headless_smoke(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["AUTO_SYNC_ON_STARTUP"] = "false"

    from PySide6.QtWidgets import QApplication
    from src.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    db = DatabaseManager(db_path=tmp_path / "ui.db")
    service = SyncService(db=db, valve_client=FakeValveClient(), stratz_client=FakeStratzClient())
    db.add_or_update_team_member(123456789, "Tester", "Pos 2 · Мид", slot=2)
    service.sync_all(game_mode="ALL_PICK_RANKED")
    service.sync_hero_item_builds(hero_id=145)
    ov_rep = service.sync_overview_role_meta(game_mode="ALL_PICK_RANKED", top_builds_per_role=3)
    assert ov_rep.ok is True and ov_rep.api_calls_made == 2
    m_rep = service.sync_team_matches(take_per_player=5)
    assert m_rep.ok is True and m_rep.api_calls_made == 1
    db.set_team_member_hero(123456789, 1)

    assets = AssetManager(heroes_dir=tmp_path / "heroes", items_dir=tmp_path / "items")
    win = MainWindow(db=db, sync_service=service, asset_manager=assets)

    # Проверяем все вкладки (Обзор, Мета, Команда, Матчи, Билды 7k+, Настройки)
    assert win.overview_page.columns_layout.count() == 5
    assert win.meta_page.table.rowCount() == 2
    assert win.meta_page.rendered_items_count == 2
    assert win.team_page._cards[2].steam_account_id == 123456789
    assert win.team_page.heroes_table.rowCount() == 2
    assert win.matches_page.table.rowCount() == 1

    # Проверяем, что выпадающий список героев на вкладке «Команда» открывается с самого верха
    # и что поиск героя фильтрует комбобокс и пул в «Команде» и «Draft Simulator 9000»
    win._switch_page(2)
    win.team_page.hero_combo.setCurrentIndex(win.team_page.hero_combo.count() - 1)
    win.team_page.hero_combo.showPopup()
    app.processEvents()
    sb = win.team_page.hero_combo.view().verticalScrollBar()
    assert sb is None or sb.value() == sb.minimum()
    win.team_page.hero_combo.hidePopup()

    win.team_page.hero_search_input.setText("kez")
    assert win.team_page.hero_combo.count() == 1
    assert win.team_page.hero_combo.currentData() == 145
    win.team_page.hero_search_input.clear()

    win._switch_page(5)
    slot1 = win.draft_page._cards[1]
    slot1.search_input.setText("muerta")
    assert slot1.hero_combo.count() == 1
    slot1._on_search_enter()
    assert slot1.current_hero_id() == 138
    assert slot1.search_input.text() == ""

    # Регрессионный тест: клик по MatchPlayerColumnCard не падает с RuntimeError (C++ object already deleted)
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from src.ui.match_widgets import MatchPlayerColumnCard

    win._switch_page(3)
    app.processEvents()
    cards = win.matches_page.detail_scroll.findChildren(MatchPlayerColumnCard)
    assert len(cards) >= 1
    ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(10, 10),
        QPointF(10, 10),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    cards[0].mousePressEvent(ev)
    app.processEvents()

    # Переключение всех 7 вкладок и режимов не ломает UI
    for idx in range(7):
        win._switch_page(idx)
    idx_sd = win.mode_combo.findData("SINGLE_DRAFT")
    win.mode_combo.setCurrentIndex(idx_sd)
    assert win.current_game_mode() == "SINGLE_DRAFT"

    win.close()
    win.deleteLater()
    app.processEvents()
    app.quit()


def test_bootstrap_default_team_roster_and_assets_check(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication

    from src.config import DEFAULT_TEAM_ROSTER_PATH
    from src.services.asset_manager import AssetManager
    from src.ui.main_window import MainWindow

    assert DEFAULT_TEAM_ROSTER_PATH.exists(), "data/team_roster.json must exist in repo"

    empty_db = DatabaseManager(tmp_path / "fresh_friend.db")
    empty_assets = AssetManager(
        heroes_dir=tmp_path / "h",
        items_dir=tmp_path / "i",
        avatars_dir=tmp_path / "a",
        abilities_dir=tmp_path / "ab",
    )
    assert empty_assets.needs_initial_download() is True
    assert empty_db.get_team_members() == []

    app = QApplication.instance() or QApplication([])
    sync = SyncService(empty_db)
    win = MainWindow(empty_db, sync, asset_manager=empty_assets)
    app.processEvents()

    members = empty_db.get_team_members()
    assert len(members) == 5
    assert [m.slot for m in members] == [1, 2, 3, 4, 5]
    assert empty_db.get_meta("default_roster_imported") == "1"

    win.close()
    win.deleteLater()
    app.processEvents()


def test_ds_hypothesis_testing_and_fdr() -> None:
    from src.models.domain import TeamMatch, TeamMatchPlayer
    from src.services.stats_hypothesis import benjamini_hochberg_fdr, run_team_hypothesis_tests

    # 1. Проверка Benjamini-Hochberg FDR
    qs = benjamini_hochberg_fdr([0.001, 0.04, 0.50, 0.90])
    assert qs[0] < 0.01
    assert qs[0] <= qs[1] <= qs[2] <= qs[3] <= 1.0

    # 2. Синтетические 20 матчей: проигрыш мида жестко связан с поражениями (10/10 поражений vs 10/10 побед)
    matches: list[TeamMatch] = []
    for i in range(20):
        is_win = i < 10
        p = TeamMatchPlayer(
            match_id=i + 1, steam_account_id=10, alias_name="P1", persona_name="P1",
            hero_id=1, hero_name="AM", hero_internal_name="npc_dota_hero_antimage",
            is_radiant=True, is_victory=is_win, position="POSITION_1", lane="SAFE_LANE",
            imp=15 if is_win else -15, award="", kills=8 if is_win else 1, deaths=2 if is_win else 11,
            assists=5, last_hits=200, denies=5, networth=20000, gpm=600, xpm=650,
            hero_damage=20000, tower_damage=18000 if is_win else 2000, item_ids=[], is_our_stack=True,
        )
        matches.append(
            TeamMatch(
                match_id=i + 1, start_timestamp=1700000000 + i * 3600, duration_seconds=2100,
                game_mode="ALL_PICK_RANKED", team_is_radiant=True, is_victory=is_win,
                actual_rank=72, is_parsed=True, draft_wr_pct=52.0 if is_win else 48.0,
                top_lane="TIE", mid_lane="WIN" if is_win else "LOSS", bot_lane="TIE",
                nw_lead_10m=2500 if is_win else -2500, nw_lead_end=15000 if is_win else -15000,
                xp_lead_end=10000 if is_win else -10000, avg_imp=15.0 if is_win else -15.0,
                verdict_tag="Уверенная победа" if is_win else "Проиграли линии",
                verdict_reason="",
                nw_leads=[0] * 10 + ([2500] * 16 if is_win else [-2500] * 16),
                players=[p], all_players=[p],
            )
        )

    rep = run_team_hypothesis_tests(matches)
    assert rep.significant_count >= 1
    mid_row = next(r for r in rep.rows if "Mid" in r.factor_name)
    assert mid_row.status == "significant"
    assert mid_row.p_value < 0.001
    assert mid_row.q_value < 0.01
    assert mid_row.effect_value <= -90.0


def test_ds_recsys_pick_recommender_bayes_svd(tmp_path: Path) -> None:
    from src.models.domain import PlayerHeroStat, RoleMetaEntry
    from src.services.draft_recommender import bayesian_personal_wr, recommend_picks_for_slot

    # 1. Empirical Bayes: 3/3 (100% WR) стягивается ниже, чем 120/200 (60% WR)
    b_small = bayesian_personal_wr(3, 3)
    b_large = bayesian_personal_wr(120, 200)
    assert b_large > b_small

    # 2. RecSys на БД с matchUp (SVD + прямые контрпики + закрытие дыр)
    db = DatabaseManager(tmp_path / "recsys.db")
    specs = [
        (1, "Anti-Mage", "POSITION_1"),
        (70, "Ursa", "POSITION_1"),
        (44, "Phantom Assassin", "POSITION_1"),
        (13, "Puck", "POSITION_2"),
        (129, "Mars", "POSITION_3"),
        (14, "Pudge", "POSITION_4"),
        (119, "Dark Willow", "POSITION_5"),
        (12, "Phantom Lancer", "POSITION_1"),
    ]
    db.upsert_heroes([Hero(h, f"npc_dota_hero_{h}", nm, nm, "agi", 0, None) for h, nm, _ in specs])
    rm = {f"POSITION_{i}": [] for i in range(1, 6)}
    for h, nm, mpos in specs:
        for i in range(1, 6):
            pos = f"POSITION_{i}"
            mc = 3000 if pos == mpos else 10
            rm[pos].append(RoleMetaEntry(h, nm, f"npc_dota_hero_{h}", pos, mc, int(mc * 0.53), 53.0, 82 if pos == mpos else 20, "A" if pos == mpos else "D"))
    db.replace_overview_role_meta("ALL_PICK_RANKED", rm)

    db.add_or_update_team_member(101, "Carry", "Pos 1", slot=1)
    db.save_player_stats(
        101, "ALL_PICK_RANKED", "Carry", 72, 300, 175,
        [
            PlayerHeroStat(101, "ALL_PICK_RANKED", 70, "Ursa", 120, 74, 61.7, 6.0),
            PlayerHeroStat(101, "ALL_PICK_RANKED", 1, "Anti-Mage", 3, 3, 100.0, 4.0),
        ],
    )
    # Ursa синергирует с Puck/Mars и контрит Phantom Lancer
    db.save_hero_matchups(
        {
            70: (
                [{"hero_id": 13, "match_count": 200, "synergy": 2.8}, {"hero_id": 129, "match_count": 200, "synergy": 2.4}],
                [{"hero_id": 12, "match_count": 300, "synergy": 3.5}],
            )
        },
        bracket_basic="DIVINE_IMMORTAL",
    )

    rep = recommend_picks_for_slot(
        db=db, target_slot=1, target_account_id=101, target_player_name="Carry",
        ally_slots={2: 13, 3: 129, 4: 14, 5: 119}, enemy_hero_ids=[12],
        game_mode="ALL_PICK_RANKED", top_k=3,
    )
    assert rep.svd_rank >= 2
    assert len(rep.recommendations) >= 2
    # Ursa должна занять #1 (высокий Bayes WR + синергия + контрпик + Рошан + Laning)
    assert rep.recommendations[0].hero_id == 70
    assert rep.recommendations[0].enemy_counter_avg == 3.5
    # Запрещенные (уже выбранный враг PL #12 и офф-роль герои) не должны попадать в рекомендации
    assert all(r.hero_id != 12 and r.hero_id in (1, 70, 44) for r in rep.recommendations)


def test_ds_easy_hard_lane_mapping_and_ml_shap(tmp_path: Path) -> None:
    from src.models.domain import TeamMatch
    from src.services.draft_analyzer import DraftSlotInput, evaluate_team_draft
    from src.services.draft_ml_model import predict_draft_win_probability
    from src.services.stats_hypothesis import resolve_team_lanes

    # 1. Radiant: Easy = Bot (Pos 1+5), Hard = Top (Pos 3+4); Dire: Easy = Top, Hard = Bot
    m_rad = TeamMatch(
        match_id=1, start_timestamp=0, duration_seconds=2000, game_mode="ALL_PICK_RANKED",
        team_is_radiant=True, is_victory=True, actual_rank=70, is_parsed=True,
        draft_wr_pct=50.0, top_lane="LOSS", mid_lane="TIE", bot_lane="WIN",
        nw_lead_10m=0, nw_lead_end=0, xp_lead_end=0, avg_imp=0.0, verdict_tag="", verdict_reason="",
    )
    m_dire = TeamMatch(
        match_id=2, start_timestamp=0, duration_seconds=2000, game_mode="ALL_PICK_RANKED",
        team_is_radiant=False, is_victory=True, actual_rank=70, is_parsed=True,
        draft_wr_pct=50.0, top_lane="LOSS", mid_lane="TIE", bot_lane="WIN",
        nw_lead_10m=0, nw_lead_end=0, xp_lead_end=0, avg_imp=0.0, verdict_tag="", verdict_reason="",
    )
    assert resolve_team_lanes(m_rad) == ("WIN", "TIE", "LOSS")    # Radiant: Easy=WIN(bot), Hard=LOSS(top)
    assert resolve_team_lanes(m_dire) == ("LOSS", "TIE", "WIN")   # Dire:    Easy=LOSS(top), Hard=WIN(bot)

    # 2. ML P(Win) + точная аддитивность SHAP (base_prob + sum(SHAP) == win_prob)
    db = DatabaseManager(tmp_path / "ml_shap.db")
    hero_list = [
        Hero(42, "npc_dota_hero_skeleton_king", "Wraith King", "Wraith King", "str", 0, None),
        Hero(13, "npc_dota_hero_puck", "Puck", "Puck", "int", 0, None),
        Hero(129, "npc_dota_hero_mars", "Mars", "Mars", "str", 0, None),
        Hero(14, "npc_dota_hero_pudge", "Pudge", "Pudge", "str", 0, None),
        Hero(50, "npc_dota_hero_dazzle", "Dazzle", "Dazzle", "all", 0, None),
    ]
    db.upsert_heroes(hero_list)
    slots = [
        DraftSlotInput(1, "Carry", 0, "P1", hero_list[0]),
        DraftSlotInput(2, "Mid", 0, "P2", hero_list[1]),
        DraftSlotInput(3, "Offlane", 0, "P3", hero_list[2]),
        DraftSlotInput(4, "Soft Support", 0, "P4", hero_list[3]),
        DraftSlotInput(5, "Hard Support", 0, "P5", hero_list[4]),
    ]
    ev = evaluate_team_draft(db, slots, "ALL_PICK_RANKED")
    ml = predict_draft_win_probability(db, slots, ev, game_mode="ALL_PICK_RANKED")
    assert 5.0 <= ml.win_prob_pct <= 95.0
    assert 0.55 <= ml.cv_roc_auc <= 1.0
    assert 0.05 <= ml.cv_brier <= 0.30
    assert len(ml.contributions) >= 8
    # Точная аддитивность SHAP с точностью округления до 0.5%
    reconstructed = ml.base_prob_pct + sum(c.shap_pct for c in ml.contributions)
    assert abs(reconstructed - ml.win_prob_pct) <= 0.6


def test_paginated_team_only_match_import(tmp_path: Path) -> None:
    """Проверяет постраничный импорт матчей команды (skip/isParty, фильтр solo, дедуп, target cap, чанки БД)."""
    db = DatabaseManager(tmp_path / "paginated.db")
    db.upsert_heroes([Hero(i, f"npc_dota_hero_h{i}", f"Hero {i}", f"Hero {i}", "str", 0, None) for i in range(1, 12)])
    db.add_or_update_team_member(101, "P1", "Pos 1", slot=1)
    db.add_or_update_team_member(102, "P2", "Pos 2", slot=2)

    def _raw_match(mid: int, ts: int, sids: list[int]) -> dict:
        return {
            "id": mid,
            "startDateTime": ts,
            "durationSeconds": 2100,
            "didRadiantWin": True,
            "gameMode": "ALL_PICK_RANKED",
            "actualRank": 70,
            "parsedDateTime": ts + 100,
            "topLaneOutcome": "RADIANT_VICTORY",
            "midLaneOutcome": "TIE",
            "bottomLaneOutcome": "DIRE_VICTORY",
            "winRates": [0.55, 0.60],
            "radiantNetworthLeads": [0, 1200],
            "radiantExperienceLeads": [0, 1400],
            "players": [
                {
                    "steamAccountId": sid,
                    "isRadiant": True,
                    "isVictory": True,
                    "heroId": idx + 1,
                    "position": f"POSITION_{idx + 1}",
                    "lane": "SAFE_LANE",
                    "imp": 5,
                    "kills": 5,
                    "deaths": 2,
                    "assists": 10,
                    "networth": 15000,
                    "goldPerMinute": 500,
                    "experiencePerMinute": 600,
                    "heroDamage": 18000,
                    "towerDamage": 4000,
                }
                for idx, sid in enumerate(sids)
            ],
        }

    class _PagedStratz:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def fetch_team_matches(self, steam_account_ids, take_per_player=100, game_mode=None, skip=0, is_party=None):
            self.calls.append({"take": take_per_player, "skip": skip, "is_party": is_party})
            if skip == 0:
                # 6 соло-матчей (должны отфильтроваться!) + 16 командных матчей (дублируются у обоих игроков)
                # Итого на 1-й странице 16 < target(22), поэтому сервис ОБЯЗАН запросить 2-ю страницу (skip=22)!
                p1_matches = [_raw_match(99990 + i, 9000 + i, [101, 777]) for i in range(6)] + [
                    _raw_match(2000 + i, 5000 + i, [101, 102]) for i in range(take_per_player - 6)
                ]
                p2_matches = [_raw_match(98990 + i, 9000 + i, [102, 888]) for i in range(6)] + [
                    _raw_match(2000 + i, 5000 + i, [101, 102]) for i in range(take_per_player - 6)
                ]
            else:
                # 2-я страница: ещё 10 командных матчей -> всего 26, но обрежется до target=22
                p1_matches = [_raw_match(3000 + i, 4000 + i, [101, 102]) for i in range(10)]
                p2_matches = []
            return StratzCallResult(
                data={
                    "players": [
                        {"steamAccountId": 101, "matches": p1_matches},
                        {"steamAccountId": 102, "matches": p2_matches},
                    ]
                },
                status_code=200,
                duration_ms=20,
                rate_limit_headers={},
            )

    fake_stratz = _PagedStratz()
    svc = SyncService(db=db, stratz_client=fake_stratz)
    progress_msgs: list[str] = []
    rep = svc.sync_team_matches(
        target_matches=22,
        team_only=True,
        min_team_players=2,
        progress_callback=progress_msgs.append,
    )
    assert rep.ok is True
    assert rep.api_calls_made == 2
    assert len(fake_stratz.calls) == 2
    assert all(c["is_party"] is True for c in fake_stratz.calls)
    assert fake_stratz.calls[1]["skip"] > 0
    assert len(progress_msgs) >= 2

    saved = db.get_team_matches(limit=500, min_team_players=2)
    assert len(saved) == 22
    # Соло-матчи 99990..99995 и 98990..98995 не должны попасть в БД
    assert all(m.match_id < 98000 for m in saved)
    # Должны сохраниться именно самые свежие по start_timestamp
    assert saved[0].start_timestamp >= saved[-1].start_timestamp
    # Фильтр 5-стак корректно возвращает 0 (т.к. в тестовой команде только 2 игрока)
    assert db.get_team_matches(limit=500, min_team_players=5) == []


def test_roster_swap_rename_reserve_and_steam64(tmp_path: Path) -> None:
    """Проверяет добавление по SteamID64, перестановку позиций (swap), переименование и Запас."""
    from src.config import steam_id32_to_64

    sid32 = 297735625
    sid64 = steam_id32_to_64(sid32)
    assert sid64 == 76561198258001353
    assert normalize_steam_id32(str(sid64)) == sid32

    db = DatabaseManager(tmp_path / "roster.db")
    db.add_or_update_team_member(101, "Богдан", "POS 1 · Carry", slot=1)
    db.add_or_update_team_member(102, "Артём", "POS 2 · Mid", slot=2)
    db.add_or_update_team_member(103, "Сергей", "POS 3 · Offlane", slot=3)
    db.add_or_update_team_member(106, "Стэндин", "Запас", slot=0, allow_reserve=True)
    db.set_team_member_hero(101, 42)

    members = {m.steam_account_id: m for m in db.get_team_members()}
    assert members[106].slot == 0  # Остался в Запасе, не занял слот 4

    # 1. Swap: Богдан (Pos 1) -> Pos 3 => Сергей автоматически переходит на Pos 1!
    db.set_team_member_slot(101, 3, swap=True)
    members = {m.steam_account_id: m for m in db.get_team_members()}
    assert members[101].slot == 3
    assert members[103].slot == 1
    assert members[102].slot == 2

    # 2. Переименование сохраняет позицию и выбранного героя
    db.rename_team_member(101, "Богдан (Offlane)", "Капитан")
    members = {m.steam_account_id: m for m in db.get_team_members()}
    assert members[101].custom_name == "Богдан (Offlane)"
    assert members[101].role_note == "Капитан"
    assert members[101].slot == 3
    assert members[101].selected_hero_id == 42

    # 3. Игрок из Запаса (106) встаёт на Pos 2 => Артём (102) уходит в Запас (0)
    db.set_team_member_slot(106, 2, swap=True)
    members = {m.steam_account_id: m for m in db.get_team_members()}
    assert members[106].slot == 2
    assert members[102].slot == 0


def test_team_hero_ds_and_font_presets(tmp_path: Path) -> None:
    """Проверяет DS-оценку героев команды (Empirical Bayes + STRATZ связки) и пресеты шрифтов."""
    from src.models.domain import PlayerHeroStat, PlayerModeSummary
    from src.services.team_hero_ds import evaluate_player_pool_for_team
    from src.ui.fonts import FONT_PRESETS, resolve_font_preset
    from src.ui.styles import build_stylesheet

    db = DatabaseManager(tmp_path / "team_ds.db")
    db.upsert_heroes([
        Hero(42, "npc_dota_hero_skeleton_king", "Wraith King", "Wraith King", "str", 0, None),
        Hero(129, "npc_dota_hero_mars", "Mars", "Mars", "str", 0, None),
        Hero(54, "npc_dota_hero_life_stealer", "Lifestealer", "Lifestealer", "str", 0, None),
    ])
    db.add_or_update_team_member(101, "Богдан", "POS 1 · Carry", slot=1)
    db.add_or_update_team_member(103, "Сергей", "POS 3 · Offlane", slot=3)
    # Сохраняем сильную STRATZ-синергию Mars + Lifestealer (+4.4%)
    db.save_hero_matchups(
        {129: ([{"hero_id": 54, "match_count": 500, "win_count": 300, "synergy": 4.4}], [])},
        bracket_basic="DIVINE_IMMORTAL",
    )

    player = PlayerModeSummary(
        steam_account_id=101,
        custom_name="Богдан",
        role_note="POS 1 · Carry",
        persona_name="Vilmarey",
        season_rank=62,
        game_mode="ALL_PICK_RANKED",
        match_count=1000,
        win_count=530,
        win_rate=53.0,
        top_hero_name="Lifestealer",
        top_hero_internal_name="npc_dota_hero_life_stealer",
        updated_at="",
        slot=1,
    )
    pool = [
        PlayerHeroStat(
            steam_account_id=101, game_mode="ALL_PICK_RANKED",
            hero_id=54, hero_name="Lifestealer", hero_internal_name="npc_dota_hero_life_stealer",
            match_count=150, win_count=96, win_rate=64.0, imp=9.0, meta_win_rate=51.5,
        ),
        PlayerHeroStat(
            steam_account_id=101, game_mode="ALL_PICK_RANKED",
            hero_id=42, hero_name="Wraith King", hero_internal_name="npc_dota_hero_skeleton_king",
            match_count=2, win_count=2, win_rate=100.0, imp=2.0, meta_win_rate=50.0,
        ),
    ]
    insights = evaluate_player_pool_for_team(
        db=db,
        player=player,
        pool=pool,
        teammate_picks=[("Сергей", 129, "Mars")],
    )
    assert set(insights.keys()) == {54, 42}
    # Empirical Bayes не даёт 2 играм (100% WR) обогнать проверенного мейна (150 игр, 64% WR + синергия с Mars!)
    assert insights[54].ds_score > insights[42].ds_score
    assert insights[42].bayes_wr < 70.0
    assert "Mars" in insights[54].synergy_short

    # Все 6 пресетов шрифтов корректно генерируют QSS
    assert len(FONT_PRESETS) >= 6
    for key, _lbl, ui_fam, disp_fam in FONT_PRESETS:
        assert resolve_font_preset(key) == (ui_fam, disp_fam)
        qss = build_stylesheet("dark", 1.0, key)
        assert f'"{ui_fam}"' in qss


def test_role_calibrated_player_error_tier_list() -> None:
    """Проверяет позиционные нормы: саппорта не штрафуют за нетворс и нормальные смерти, а Carry — за низкий KP%."""
    from src.models.domain import TeamMatch, TeamMatchPlayer
    from src.services.match_analyzer import compute_team_error_analytics

    def _p(
        mid: int, sid: int, name: str, pos: str, is_rad: bool, is_stack: bool,
        gpm: int, lh: int, k: int, d: int, a: int, imp: int, td: int, items: list[int],
    ) -> TeamMatchPlayer:
        return TeamMatchPlayer(
            match_id=mid, steam_account_id=sid, alias_name=name, persona_name=name,
            hero_id=1, hero_name="Hero", hero_internal_name="npc_dota_hero_axe",
            is_radiant=is_rad, is_victory=True, position=pos, lane="SAFE_LANE",
            imp=imp, award="", kills=k, deaths=d, assists=a, last_hits=lh, denies=5,
            networth=gpm * 35, gpm=gpm, xpm=gpm + 80, hero_damage=18000, tower_damage=td,
            item_ids=items, is_our_stack=is_stack,
        )

    matches: list[TeamMatch] = []
    for i in range(6):
        mid = 7000 + i
        # Carry с низким KP (30%, что норма для Carry!) и слабым GPM (410 vs вражеский 650)
        carry = _p(mid, 101, "CarryP", "POSITION_1", True, True, gpm=410, lh=180, k=4, d=3, a=5, imp=-2, td=3500, items=[116])
        # Hard Support с низким GPM (290), 9 смертями за 36м, но отличным KP (70%) и IMP (+5) + Glimmer (254)
        sup5 = _p(mid, 105, "Sup5P", "POSITION_5", True, True, gpm=290, lh=35, k=2, d=9, a=19, imp=5, td=120, items=[254])
        ally_filler = _p(mid, 202, "Ally", "POSITION_2", True, False, gpm=550, lh=220, k=24, d=4, a=6, imp=8, td=3000, items=[116])
        en_carry = _p(mid, 301, "EnCarry", "POSITION_1", False, False, gpm=650, lh=300, k=8, d=4, a=5, imp=4, td=4000, items=[116])
        en_sup5 = _p(mid, 305, "EnSup5", "POSITION_5", False, False, gpm=310, lh=40, k=1, d=10, a=10, imp=0, td=100, items=[254])
        matches.append(
            TeamMatch(
                match_id=mid, start_timestamp=1700000000 + i * 3600, duration_seconds=36 * 60,
                game_mode="ALL_PICK_RANKED", actual_rank=70, team_is_radiant=True,
                is_victory=(i < 3), is_parsed=True, draft_wr_pct=50.0,
                top_lane="TIE", mid_lane="TIE", bot_lane="WIN",
                nw_lead_10m=500, nw_lead_end=1000, xp_lead_end=1000, avg_imp=1.5,
                verdict_tag="", verdict_reason="",
                players=[carry, sup5],
                all_players=[carry, sup5, ally_filler, en_carry, en_sup5],
            )
        )

    an = compute_team_error_analytics(matches)
    by_name = {p.player_name: p for p in an.player_profiles}

    # Саппорт Pos 5 НЕ должен получать штрафы за Фарм/Нетворс, Урон по вышкам или нормальные смерти саппорта!
    sup_cats = {t.category for t in by_name["Sup5P"].error_tier_list}
    assert "Фарм / Нетворс" not in sup_cats
    assert "Урон по вышкам" not in sup_cats
    assert "Смерти" not in sup_cats
    assert by_name["Sup5P"].top_mistake == "Стабильная игра"

    # Carry НЕ должен штрафоваться за KP 30%, но ДОЛЖЕН получить Фарм / Нетворс в тир-листе с объяснением!
    carry_cats = {t.category for t in by_name["CarryP"].error_tier_list}
    assert "Участие в драках (KP)" not in carry_cats
    assert "Фарм / Нетворс" in carry_cats
    farm_item = next(t for t in by_name["CarryP"].error_tier_list if t.category == "Фарм / Нетворс")
    assert farm_item.tier == "S"
    assert "GPM" in farm_item.evidence_text
