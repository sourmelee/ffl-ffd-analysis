"""Backgrounds browser using the shared lazy graphics catalogue."""
from ..gui_core.asset_gallery import AssetGalleryTab


class BackgroundTab(AssetGalleryTab):
    LABEL = 'Backgrounds'
    KIND = 'backgrounds'
