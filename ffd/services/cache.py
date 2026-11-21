"""Bounded, disposable presentation caches. No game/parser behavior lives here."""
from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
import tempfile


def weight(value):
    if value is None:
        return 1
    if hasattr(value, "image"):
        return weight(value.image) + 4096
    if hasattr(value, "nbytes"):
        return value.nbytes
    if hasattr(value, "size") and hasattr(value, "mode"):
        return value.width * value.height * max(4, len(value.getbands()))
    return len(value) if isinstance(value, (bytes, bytearray)) else 1024


class ByteLRU(OrderedDict):
    def __init__(self, max_bytes=64*1024*1024, max_items=256):
        super().__init__()
        self.max_bytes, self.max_items, self.bytes = max_bytes, max_items, 0
        self._sizes = {}

    def __setitem__(self, key, value):
        if key in self:
            self.bytes -= self._sizes.pop(key)
            super().__delitem__(key)
        size = weight(value)
        if size > self.max_bytes:
            return
        super().__setitem__(key, value)
        self._sizes[key] = size
        self.bytes += size
        while self.bytes > self.max_bytes or len(self) > self.max_items:
            self.popitem(last=False)

    def __getitem__(self, key):
        result = super().__getitem__(key)
        self.move_to_end(key)
        return result

    def get(self, key, default=None):
        return self[key] if key in self else default

    def popitem(self, last=True):
        key, value = super().popitem(last=last)
        self.bytes -= self._sizes.pop(key)
        return key, value

    def clear(self):
        super().clear()
        self._sizes.clear()
        self.bytes = 0


class GraphicsDiskCache:
    """Content-addressed indexes and thumbnails, capped at 256 MiB / 4096 files."""
    VERSION = "graphics-v1"
    PREFIX = "fforacle-graphics-"

    def __init__(self, root=None, max_bytes=256*1024*1024, max_items=4096):
        self.root = Path(root or os.environ.get("FFORACLE_GUI_CACHE") or
                         Path(__file__).resolve().parents[2]/"data/cache/graphics")
        self.max_bytes, self.max_items = max_bytes, max_items
        self.enabled = True

    def key(self, content):
        if not isinstance(content, bytes):
            content = str(content).encode("utf-8")
        return hashlib.sha256(self.VERSION.encode()+content).hexdigest()

    def _path(self, key, ext):
        return self.root / (self.PREFIX+self.key(key)+ext)

    def get_json(self, key):
        if not self.enabled:
            return None
        try:
            p = self._path(key, ".json")
            data = json.loads(p.read_text(encoding="utf-8"))
            p.touch()
            return data
        except (OSError, ValueError):
            return None

    def get_image(self, key):
        if not self.enabled:
            return None
        try:
            from PIL import Image
            p = self._path(key, ".png")
            with Image.open(p) as im:
                result = im.convert("RGBA")
            p.touch()
            return result
        except (OSError, ValueError):
            return None

    def _write(self, key, ext, writer):
        if not self.enabled:
            return
        temp = None
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.root, suffix=".tmp", delete=False) as f:
                temp = Path(f.name)
            writer(temp)
            os.replace(temp, self._path(key, ext))
            self.prune()
        except OSError:
            pass
        finally:
            if temp and temp.exists():
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass

    def put_json(self, key, value):
        self._write(key, ".json", lambda p: p.write_text(json.dumps(value), encoding="utf-8"))

    def put_image(self, key, image):
        self._write(key, ".png", lambda p: image.save(p, format="PNG"))

    def files(self):
        try:
            return [p for p in self.root.iterdir() if p.is_file()
                    and p.suffix in (".png", ".json") and p.stem.startswith(self.PREFIX)
                    and len(p.stem) == len(self.PREFIX)+64
                    and all(c in "0123456789abcdef" for c in p.stem[len(self.PREFIX):])]
        except OSError:
            return []

    def prune(self):
        files = sorted(self.files(), key=lambda p: p.stat().st_mtime_ns)
        total = sum(p.stat().st_size for p in files)
        count = len(files)
        for p in files:
            if total <= self.max_bytes and count <= self.max_items:
                break
            total -= p.stat().st_size
            p.unlink(missing_ok=True)
            count -= 1

    def clear(self):
        for p in self.files():
            p.unlink(missing_ok=True)
