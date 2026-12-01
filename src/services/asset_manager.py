from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import requests

from src.config import (
    ABILITY_ICON_URLS,
    ABILITY_IMAGES_DIR,
    AVATAR_IMAGES_DIR,
    HERO_ICON_URLS,
    HERO_IMAGES_DIR,
    ITEM_ICON_URLS,
    ITEM_IMAGES_DIR,
)
from src.models.domain import Hero, Item


def hero_slug(internal_name: str) -> str:
    """'npc_dota_hero_antimage' -> 'antimage'."""
    name = (internal_name or "").strip().lower()
    if name.startswith("npc_dota_hero_"):
        name = name[len("npc_dota_hero_") :]
    return name


def item_slug(internal_name: str) -> str:
    """'item_black_king_bar' -> 'black_king_bar'; рецепты -> 'recipe'."""
    name = (internal_name or "").strip().lower()
    if name.startswith("item_"):
        name = name[len("item_") :]
    if name.startswith("recipe_"):
        return "recipe"
    return name


@dataclass
class DownloadSummary:
    heroes_downloaded: int = 0
    heroes_existing: int = 0
    heroes_failed: int = 0
    items_downloaded: int = 0
    items_existing: int = 0
    items_failed: int = 0


class AssetManager:
    """
    Управляет локальным кэшем иконок героев и предметов в D:\\images.
    Не использует STRATZ GraphQL API (0 расхода квот).
    """

    def __init__(
        self,
        heroes_dir: Path | str = HERO_IMAGES_DIR,
        items_dir: Path | str = ITEM_IMAGES_DIR,
        avatars_dir: Path | str = AVATAR_IMAGES_DIR,
        abilities_dir: Path | str = ABILITY_IMAGES_DIR,
        timeout: float = 10.0,
    ) -> None:
        self.heroes_dir = Path(heroes_dir)
        self.items_dir = Path(items_dir)
        self.avatars_dir = Path(avatars_dir)
        self.abilities_dir = Path(abilities_dir)
        self.timeout = timeout
        self.heroes_dir.mkdir(parents=True, exist_ok=True)
        self.items_dir.mkdir(parents=True, exist_ok=True)
        self.avatars_dir.mkdir(parents=True, exist_ok=True)
        self.abilities_dir.mkdir(parents=True, exist_ok=True)

    def needs_initial_download(self, min_heroes: int = 100, min_items: int = 150) -> bool:
        """Возвращает True, если локальный кэш иконок героев/предметов ещё пустой или неполный."""
        hero_cnt = sum(1 for p in self.heroes_dir.glob("*.png") if p.stat().st_size > 200)
        if hero_cnt < min_heroes:
            return True
        item_cnt = sum(1 for p in self.items_dir.glob("*.png") if p.stat().st_size > 200)
        return item_cnt < min_items

    def get_ability_icon_path(self, ability_slug: str) -> Path | None:
        slug = (ability_slug or "").strip().lower()
        if not slug:
            return None
        path = self.abilities_dir / f"{slug}.png"
        return path if path.exists() and path.stat().st_size > 200 else None

    def download_ability_icons(self, slugs: Iterable[str]) -> int:
        """Быстро докачивает только отсутствующие иконки способностей выбранного героя (0 квот STRATZ)."""
        clean_slugs = sorted({(s or "").strip().lower() for s in slugs if (s or "").strip()})
        downloaded = 0
        if not clean_slugs:
            return 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [
                pool.submit(self._download_one, sl, self.abilities_dir / f"{sl}.png", ABILITY_ICON_URLS)
                for sl in clean_slugs
            ]
            for fut in as_completed(futs):
                if fut.result() == "downloaded":
                    downloaded += 1
        return downloaded

    def get_avatar_path(self, steam_account_id: int) -> Path | None:
        if not steam_account_id:
            return None
        for ext in ("jpg", "png", "webp"):
            p = self.avatars_dir / f"{int(steam_account_id)}.{ext}"
            if p.exists() and p.stat().st_size > 200:
                return p
        return None

    def download_avatar(self, steam_account_id: int, avatar_url: str, force: bool = False) -> Path | None:
        """Скачивает аватарку игрока из Steam CDN в E:\\stratz\\images\\avatars (0 квот STRATZ)."""
        if not steam_account_id or not avatar_url:
            return None
        existing = self.get_avatar_path(steam_account_id)
        if existing and not force:
            return existing

        urls = [avatar_url.strip()]
        if "avatars.steamstatic.com" in avatar_url:
            urls.append(avatar_url.replace("avatars.steamstatic.com", "avatars.fastly.steamstatic.com"))

        headers = {"User-Agent": "Dota2MetaTracker/1.0"}
        for u in urls:
            try:
                resp = requests.get(u, headers=headers, timeout=self.timeout)
                if resp.status_code == 200 and len(resp.content) > 200:
                    head = resp.content[:12]
                    if head.startswith(b"\x89PNG"):
                        ext = "png"
                    elif head.startswith(b"\xff\xd8\xff"):
                        ext = "jpg"
                    elif b"WEBP" in head:
                        ext = "webp"
                    else:
                        continue
                    target = self.avatars_dir / f"{int(steam_account_id)}.{ext}"
                    target.write_bytes(resp.content)
                    return target
            except Exception:
                continue
        return existing

    def get_hero_icon_path(self, internal_name: str) -> Path | None:
        slug = hero_slug(internal_name)
        if not slug:
            return None
        path = self.heroes_dir / f"{slug}.png"
        return path if path.exists() and path.stat().st_size > 200 else None

    def get_item_icon_path(self, internal_name: str) -> Path | None:
        slug = item_slug(internal_name)
        if not slug:
            return None
        path = self.items_dir / f"{slug}.png"
        return path if path.exists() and path.stat().st_size > 200 else None

    def count_cached_icons(self) -> tuple[int, int]:
        heroes_cnt = sum(1 for p in self.heroes_dir.glob("*.png") if p.stat().st_size > 200)
        items_cnt = sum(1 for p in self.items_dir.glob("*.png") if p.stat().st_size > 200)
        return heroes_cnt, items_cnt

    def _download_one(self, slug: str, target_path: Path, url_templates: tuple[str, ...]) -> str:
        """Возвращает 'existing' | 'downloaded' | 'failed'."""
        if target_path.exists() and target_path.stat().st_size > 200:
            return "existing"

        headers = {"User-Agent": "Dota2MetaTracker/1.0"}
        for tpl in url_templates:
            url = tpl.format(slug=slug)
            try:
                resp = requests.get(url, headers=headers, timeout=self.timeout)
                if resp.status_code == 200 and len(resp.content) > 200:
                    # Проверяем PNG/JPEG/WEBP сигнатуру, чтобы не сохранять HTML 404
                    head = resp.content[:12]
                    if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff") or b"WEBP" in head:
                        target_path.write_bytes(resp.content)
                        return "downloaded"
            except Exception:
                continue
        return "failed"

    def download_all(
        self,
        heroes: Iterable[Hero],
        items: Iterable[Item],
        max_workers: int = 12,
    ) -> DownloadSummary:
        """Многопоточная докачка только отсутствующих иконок в D:\\images."""
        summary = DownloadSummary()

        hero_slugs = sorted({hero_slug(h.name) for h in heroes if hero_slug(h.name)})
        item_slugs = sorted({item_slug(it.name) for it in items if item_slug(it.name)})

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            hero_futs = {
                pool.submit(self._download_one, slug, self.heroes_dir / f"{slug}.png", HERO_ICON_URLS): slug
                for slug in hero_slugs
            }
            for fut in as_completed(hero_futs):
                st = fut.result()
                if st == "downloaded":
                    summary.heroes_downloaded += 1
                elif st == "existing":
                    summary.heroes_existing += 1
                else:
                    summary.heroes_failed += 1

            item_futs = {
                pool.submit(self._download_one, slug, self.items_dir / f"{slug}.png", ITEM_ICON_URLS): slug
                for slug in item_slugs
            }
            for fut in as_completed(item_futs):
                st = fut.result()
                if st == "downloaded":
                    summary.items_downloaded += 1
                elif st == "existing":
                    summary.items_existing += 1
                else:
                    summary.items_failed += 1

        return summary
