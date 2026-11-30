from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap

from src.services.asset_manager import AssetManager, hero_slug, item_slug

HERO_ICON_SIZE = QSize(46, 26)
ITEM_ICON_SIZE = QSize(36, 26)


class IconCache:
    """In-memory кэш QIcon поверх локальной папки D:\\images."""

    def __init__(self, asset_manager: AssetManager | None = None) -> None:
        self.assets = asset_manager or AssetManager()
        self._hero_icons: dict[str, QIcon] = {}
        self._item_icons: dict[str, QIcon] = {}

    def clear(self) -> None:
        self._hero_icons.clear()
        self._item_icons.clear()

    def hero_icon(self, internal_name: str) -> QIcon:
        slug = hero_slug(internal_name)
        if not slug:
            return QIcon()
        cached = self._hero_icons.get(slug)
        if cached is not None:
            return cached

        path = self.assets.get_hero_icon_path(slug)
        if not path:
            return QIcon()

        pix = QPixmap(str(path))
        if pix.isNull():
            return QIcon()

        scaled = pix.scaled(
            HERO_ICON_SIZE,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        icon = QIcon(scaled)
        self._hero_icons[slug] = icon
        return icon

    def item_icon(self, internal_name: str) -> QIcon:
        slug = item_slug(internal_name)
        if not slug:
            return QIcon()
        cached = self._item_icons.get(slug)
        if cached is not None:
            return cached

        path = self.assets.get_item_icon_path(slug)
        if not path:
            return QIcon()

        pix = QPixmap(str(path))
        if pix.isNull():
            return QIcon()

        scaled = pix.scaled(
            ITEM_ICON_SIZE,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        icon = QIcon(scaled)
        self._item_icons[slug] = icon
        return icon
