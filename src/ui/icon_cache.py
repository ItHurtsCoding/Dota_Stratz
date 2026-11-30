from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap

from src.services.asset_manager import AssetManager, hero_slug, item_slug

HERO_ICON_SIZE = QSize(46, 26)
ITEM_ICON_SIZE = QSize(36, 26)


class IconCache:
    """In-memory кэш QIcon/QPixmap поверх локальной папки images/."""

    def __init__(self, asset_manager: AssetManager | None = None) -> None:
        self.assets = asset_manager or AssetManager()
        self._hero_icons: dict[str, QIcon] = {}
        self._item_icons: dict[str, QIcon] = {}
        self._avatars: dict[tuple[int, int], QPixmap] = {}

    def clear(self) -> None:
        self._hero_icons.clear()
        self._item_icons.clear()
        self._avatars.clear()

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

    def avatar_pixmap(self, steam_account_id: int, size: int = 42, radius: int = 8) -> QPixmap:
        """Возвращает скругленную аватарку игрока (или аккуратную заглушку, если файла еще нет)."""
        key = (int(steam_account_id), int(size))
        cached = self._avatars.get(key)
        if cached is not None:
            return cached

        out = QPixmap(size, size)
        out.fill(Qt.GlobalColor.transparent)

        path = self.assets.get_avatar_path(steam_account_id)
        if path:
            src = QPixmap(str(path))
            if not src.isNull():
                scaled = src.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter = QPainter(out)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
                painter.setClipPath(clip)
                # Центрируем при обрезке
                dx = (size - scaled.width()) // 2
                dy = (size - scaled.height()) // 2
                painter.drawPixmap(dx, dy, scaled)
                painter.end()
                self._avatars[key] = out
                return out

        # Аккуратная темная заглушка со скруглением
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#223042"))
        painter.drawRoundedRect(QRectF(0, 0, size, size), radius, radius)
        painter.end()
        return out
