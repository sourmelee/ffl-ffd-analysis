"""Where game files come from: the loaded FFData archives (``obb_files``, Android) and/or a
raw-extracted directory (``Android/raw_obb``).  Nothing here is ever written back."""
from __future__ import annotations

import io
import os
from .cache import ByteLRU
from typing import Optional


class AssetSource:
    def __init__(self, data=None, raw_dir: Optional[str] = None):
        self.data, self.raw_dir = data, raw_dir
        self._img_cache = ByteLRU(64*1024*1024, 128)

    def get(self, name: str) -> Optional[bytes]:
        if self.data is not None:
            b = self.data.in_obb(name) if hasattr(self.data, 'in_obb') else None
            if b is not None:
                return b
        if self.raw_dir:
            p = os.path.join(self.raw_dir, name)
            if os.path.isfile(p):
                with open(p, 'rb') as fh:
                    return fh.read()
        return None

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def describe(self) -> str:
        parts = []
        if self.data is not None and getattr(self.data, 'obb_files', None):
            parts.append(f'obb {os.path.basename(str(self.data.obb_path))}')
        if self.raw_dir:
            parts.append(f'dir {self.raw_dir}')
        return ', '.join(parts) or 'no source'

    def image(self, stem: str):
        """``stem``.dat / .png in any of the three shipped encodings (ICP paletted, raw PNG,
        ``INP\\0`` + PNG) → PIL RGBA image, cached."""
        if stem in self._img_cache:
            return self._img_cache[stem]
        from PIL import Image
        im = None
        for name in (stem + '.dat', stem + '.png'):
            b = self.get(name)
            if b is None:
                continue
            im = decode_image_bytes(b)
            if im is not None:
                break
        self._img_cache[stem] = im
        return im


def decode_image_bytes(b: bytes):
    from PIL import Image
    try:
        if b[:3] == b'ICP':
            from ffd.containers.obb import decode_icp
            b = decode_icp(b)
            if b is None:
                return None
        elif b[:3] == b'INP':
            b = b[4:]
        return Image.open(io.BytesIO(b)).convert('RGBA')
    except Exception:
        return None


def default_raw_dir() -> Optional[str]:
    """``$FFD_RAW_OBB`` or ``<project>/Android/raw_obb`` next to the Python tree, if present."""
    env = os.environ.get('FFD_RAW_OBB')
    if env and os.path.isdir(env):
        return env
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cand = os.path.join(os.path.dirname(here), 'Android', 'raw_obb')
    return cand if os.path.isdir(cand) else None


class FileMap:
    """Name → bytes mapping over an ``AssetSource`` (iteration lists every file name), the shape
    ``ffd.android_export`` / ``ffd.shops.iter_shops`` expect."""

    def __init__(self, src: AssetSource):
        self.src = src
        names = set()
        if src.data is not None and getattr(src.data, 'obb_files', None):
            names.update(src.data.obb_files)
        if src.raw_dir and os.path.isdir(src.raw_dir):
            names.update(n for n in os.listdir(src.raw_dir) if os.path.isfile(os.path.join(src.raw_dir, n)))
        self.names = sorted(names)

    def __iter__(self):
        return iter(self.names)

    def __contains__(self, k):
        return self.src.get(os.path.basename(k)) is not None or self.src.get(k) is not None

    def __getitem__(self, k):
        b = self.src.get(k)
        if b is None:
            b = self.src.get(os.path.basename(k))
        if b is None:
            raise KeyError(k)
        return b
