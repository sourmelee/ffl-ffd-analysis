"""Tilesets browser using the shared lazy graphics catalogue."""
from ..gui_core.asset_gallery import AssetGalleryTab


class TilesetTab(AssetGalleryTab):
    LABEL = 'Tilesets'
    KIND = 'tilesets'
