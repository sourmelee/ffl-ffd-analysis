"""Characters browser using the shared lazy graphics catalogue."""
from ..gui_core.asset_gallery import AssetGalleryTab


class CharacterTab(AssetGalleryTab):
    LABEL = 'Characters'
    KIND = 'characters'
