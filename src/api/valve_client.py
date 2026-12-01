from __future__ import annotations

import re
import time
import requests

from src.config import (
    PRIMARY_ATTR_MAP,
    VALVE_HERODATA_URL,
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

    @staticmethod
    def _format_talent_label(talent_entry: dict, ability_bonuses: dict[str, dict[str, str]]) -> str:
        """Подставляет числовые special_values и ability bonuses вместо {s:...} в русское описание таланта."""
        raw = str(talent_entry.get("name_loc") or talent_entry.get("name_english_loc") or talent_entry.get("name") or "")
        t_name = str(talent_entry.get("name") or "")
        sv_map: dict[str, str] = {}

        def _fmt_num(v: object) -> str:
            if isinstance(v, float) and v.is_integer():
                return str(int(v))
            if isinstance(v, float):
                return f"{v:g}"
            return str(v)

        for sv in talent_entry.get("special_values") or []:
            key = str(sv.get("name") or "")
            vals = sv.get("values_float") or sv.get("values_int") or []
            if key and vals:
                sv_map[key] = _fmt_num(vals[0])

        # Подмешиваем бонусы из способностей героя (bonuses: [{name: talent_name, value: ...}])
        for b_key, b_val in (ability_bonuses.get(t_name) or {}).items():
            sv_map.setdefault(b_key, b_val)
            sv_map.setdefault(f"bonus_{b_key}", b_val)

        def _repl(match: re.Match) -> str:
            k = match.group(1)
            if k in sv_map:
                return sv_map[k]
            alt = k.replace("bonus_", "")
            if alt in sv_map:
                return sv_map[alt]
            # Регистронезависимый поиск
            low_map = {mk.lower(): mv for mk, mv in sv_map.items()}
            if k.lower() in low_map:
                return low_map[k.lower()]
            if alt.lower() in low_map:
                return low_map[alt.lower()]
            if len(sv_map) == 1:
                return next(iter(sv_map.values()))
            return match.group(0)

        formatted = re.sub(r"\{s:([^}]+)\}", _repl, raw)
        return formatted.replace("%%", "%").strip()

    def fetch_hero_abilities_and_talents(
        self, hero_id: int, language: str = "russian"
    ) -> tuple[list[dict], list[dict], int, int]:
        """
        Возвращает (abilities, talents, http_status, duration_ms) из Valve herodata (0 квот STRATZ).
        abilities: [{id, slug, name, is_ultimate, is_innate}]
        talents:   [{id, slug, label}] (8 талантов в порядке Valve: 10R, 10L, 15R, 15L, 20R, 20L, 25R, 25L)
        """
        t0 = time.perf_counter()
        resp = self.session.get(
            VALVE_HERODATA_URL,
            params={"language": language, "hero_id": int(hero_id)},
            timeout=self.timeout,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        payload = resp.json()

        heroes = payload.get("result", {}).get("data", {}).get("heroes", [])
        if not heroes:
            return [], [], resp.status_code, duration_ms
        h = heroes[0]

        # Собираем карту бонусов талантов из всех способностей героя
        ability_bonuses: dict[str, dict[str, str]] = {}
        abilities: list[dict] = []
        for idx, ab in enumerate(h.get("abilities") or []):
            for sv in ab.get("special_values") or []:
                sv_name = str(sv.get("name") or "")
                for b in sv.get("bonuses") or []:
                    b_name = str(b.get("name") or "")
                    b_val = b.get("value")
                    if b_name and b_val is not None:
                        val_str = str(int(b_val)) if isinstance(b_val, float) and b_val.is_integer() else (f"{b_val:g}" if isinstance(b_val, float) else str(b_val))
                        ability_bonuses.setdefault(b_name, {})[sv_name] = val_str

            aid = int(ab.get("id") or 0)
            slug = str(ab.get("name") or "").strip()
            loc_name = str(ab.get("name_loc") or ab.get("name_english_loc") or slug)
            is_innate = bool(ab.get("ability_is_innate"))
            is_granted = bool(ab.get("ability_is_granted_by_scepter") or ab.get("ability_is_granted_by_shard"))
            max_lvl = int(ab.get("max_level") or 4)
            is_ult = (int(ab.get("type") or 0) == 1) or (max_lvl == 3 and not is_innate and not is_granted)
            abilities.append(
                {
                    "id": aid,
                    "slug": slug,
                    "name": loc_name,
                    "is_ultimate": is_ult,
                    "is_innate": is_innate or is_granted,
                    "order": idx,
                }
            )

        talents: list[dict] = []
        for t in h.get("talents") or []:
            talents.append(
                {
                    "id": int(t.get("id") or 0),
                    "slug": str(t.get("name") or ""),
                    "label": self._format_talent_label(t, ability_bonuses),
                }
            )
        return abilities, talents, resp.status_code, duration_ms
