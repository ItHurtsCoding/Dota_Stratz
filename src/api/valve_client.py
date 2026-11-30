from __future__ import annotations

import time
import requests

from src.config import (
    PRIMARY_ATTR_MAP,
    VALVE_HEROLIST_URL,
    VALVE_ITEMLIST_URL,
    VALVE_PATCHNOTES_LIST_URL,
)
from src.models.domain import Hero, Item, PatchInfo


class ValveDatafeedClient:
    """
    Клиент официального фида dota2.com/datafeed.
    Не требует API-ключа и НЕ тратит лимиты STRATZ.
    Используется для получения списка героев (включая новых) и актуальных патчей.
    """

    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Dota2MetaTracker/1.0"})

    def fetch_heroes(self, language: str = "english") -> tuple[list[Hero], int, int]:
        """Возвращает (список героев, http_status, duration_ms)."""
        t0 = time.perf_counter()
        resp = self.session.get(
            VALVE_HEROLIST_URL,
            params={"language": language},
            timeout=self.timeout,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        payload = resp.json()

        raw_heroes = payload.get("result", {}).get("data", {}).get("heroes", [])
        if not raw_heroes:
            return [], resp.status_code, duration_ms

        # Последние 3 добавленных в Dota 2 героя (максимальные hero_id) помечаем как NEW
        sorted_ids = sorted(int(h["id"]) for h in raw_heroes if "id" in h)
        newest_ids = set(sorted_ids[-3:]) if len(sorted_ids) >= 3 else set(sorted_ids)

        heroes: list[Hero] = []
        for item in raw_heroes:
            hero_id = int(item["id"])
            attr_raw = str(item.get("primary_attr", "")).lower()
            loc_name = str(item.get("name_loc") or item.get("name_english_loc") or "")
            en_name = str(item.get("name_english_loc") or loc_name)
            heroes.append(
                Hero(
                    hero_id=hero_id,
                    name=str(item.get("name", "")),
                    display_name=en_name,
                    ru_name=loc_name if language == "russian" else "",
                    primary_attr=PRIMARY_ATTR_MAP.get(attr_raw, attr_raw),
                    is_new=hero_id in newest_ids,
                )
            )
        return heroes, resp.status_code, duration_ms

    def fetch_patches(self, language: str = "english") -> tuple[list[PatchInfo], int, int]:
        """Возвращает (список патчей, http_status, duration_ms)."""
        t0 = time.perf_counter()
        resp = self.session.get(
            VALVE_PATCHNOTES_LIST_URL,
            params={"language": language},
            timeout=self.timeout,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        payload = resp.json()

        raw_patches = payload.get("patches", [])
        patches: list[PatchInfo] = []
        for item in raw_patches:
            version = str(item.get("patch_number") or item.get("patch_name") or "").strip()
            if not version:
                continue
            ts = int(item.get("patch_timestamp") or 0)
            patches.append(PatchInfo(version=version, release_timestamp=ts, is_latest=False))

        if patches:
            patches.sort(key=lambda p: p.release_timestamp)
            patches[-1].is_latest = True
        return patches, resp.status_code, duration_ms

    def fetch_items(self, language: str = "english") -> tuple[list[Item], int, int]:
        """Возвращает (список предметов, http_status, duration_ms) из Valve Datafeed."""
        t0 = time.perf_counter()
        resp = self.session.get(
            VALVE_ITEMLIST_URL,
            params={"language": language},
            timeout=self.timeout,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        payload = resp.json()

        raw_items = payload.get("result", {}).get("data", {}).get("itemabilities", [])
        items: list[Item] = []
        for entry in raw_items:
            if "id" not in entry:
                continue
            item_id = int(entry["id"])
            internal_name = str(entry.get("name") or "").strip()
            en_name = str(entry.get("name_english_loc") or entry.get("name_loc") or internal_name)
            loc_name = str(entry.get("name_loc") or en_name)
            is_recipe = "recipe_" in internal_name.lower() or "recipe" in en_name.lower()
            items.append(
                Item(
                    item_id=item_id,
                    name=internal_name,
                    display_name=en_name,
                    ru_name=loc_name if language == "russian" else "",
                    is_recipe=is_recipe,
                )
            )
        return items, resp.status_code, duration_ms
