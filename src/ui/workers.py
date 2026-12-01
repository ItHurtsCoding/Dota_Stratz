from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from src.models.domain import SyncReport
from src.services.asset_manager import AssetManager
from src.services.sync_service import SyncService


class SyncWorker(QThread):
    """Фоновый поток для синхронизации БД и скачивания иконок без фризов UI."""

    finished_report = Signal(object)  # SyncReport
    progress_message = Signal(str)

    def __init__(
        self,
        sync_service: SyncService,
        mode: str = "all",
        game_mode: str = "ALL_PICK_RANKED",
        bracket_id: str = "ALL",
        position_id: str = "ALL",
        include_constants: bool = True,
        hero_id: int = 0,
        hero_ids: list[int] | None = None,
        match_id: int = 0,
        asset_manager: AssetManager | None = None,
        target_matches: int = 500,
        team_only: bool = True,
        min_team_players: int = 2,
    ) -> None:
        super().__init__()
        self.sync_service = sync_service
        self.mode = mode
        self.game_mode = game_mode
        self.bracket_id = bracket_id
        self.position_id = position_id
        self.include_constants = include_constants
        self.hero_id = hero_id
        self.hero_ids = hero_ids or []
        self.match_id = match_id
        self.asset_manager = asset_manager
        self.target_matches = target_matches
        self.team_only = team_only
        self.min_team_players = min_team_players

    def run(self) -> None:
        try:
            if self.mode == "meta":
                report = self.sync_service.sync_meta(
                    game_mode=self.game_mode,
                    bracket_id=self.bracket_id,
                    position_id=self.position_id,
                )
            elif self.mode == "team":
                report = self.sync_service.sync_team(game_mode=self.game_mode)
            elif self.mode == "team_matches":
                report = self.sync_service.sync_team_matches(
                    target_matches=self.target_matches,
                    team_only=self.team_only,
                    min_team_players=self.min_team_players,
                    game_mode=None,
                    progress_callback=self.progress_message.emit,
                )
            elif self.mode == "hero_items":
                report = self.sync_service.sync_hero_item_builds(
                    hero_id=self.hero_id,
                    bracket_id=self.bracket_id,
                    position_id=self.position_id,
                )
            elif self.mode == "pro_build":
                report = self.sync_service.sync_hero_pro_build(
                    hero_id=self.hero_id,
                    bracket_basic=self.bracket_id,
                    position_id=self.position_id,
                )
            elif self.mode == "overview_meta":
                report = self.sync_service.sync_overview_role_meta(
                    game_mode=self.game_mode,
                    top_builds_per_role=5,
                )
            elif self.mode == "draft_matchups":
                report = self.sync_service.sync_draft_matchups(
                    hero_ids=self.hero_ids,
                    bracket_basic=self.bracket_id or "DIVINE_IMMORTAL",
                )
            elif self.mode == "match_deep":
                report = self.sync_service.sync_match_deep_stats(match_id=self.match_id)
            elif self.mode == "assets":
                assets = self.asset_manager or AssetManager()
                heroes = self.sync_service.db.get_heroes()
                items = self.sync_service.db.get_items(include_recipes=False)
                if not heroes or not items:
                    self.sync_service.sync_constants()
                    heroes = self.sync_service.db.get_heroes()
                    items = self.sync_service.db.get_items(include_recipes=False)
                s = assets.download_all(heroes=heroes, items=items, max_workers=16)
                report = SyncReport(
                    ok=True,
                    message=(
                        f"Иконки обновлены (images/): герои +{s.heroes_downloaded} "
                        f"(всего {s.heroes_downloaded + s.heroes_existing}), "
                        f"предметы +{s.items_downloaded} "
                        f"(всего {s.items_downloaded + s.items_existing})."
                    ),
                    api_calls_made=0,
                )
            else:
                report = self.sync_service.sync_all(
                    game_mode=self.game_mode,
                    bracket_id=self.bracket_id,
                    position_id=self.position_id,
                    include_constants=self.include_constants,
                )
        except Exception as exc:
            report = SyncReport(ok=False, message=f"Неожиданная ошибка синхронизации: {exc}")
        self.finished_report.emit(report)
