"""Retail reference wardrobe for the Character Creator.

Original Mobile battle-sprite components from the semantic component library,
offered as a second, clearly labeled wardrobe. Items keep their source
provenance and stay in the ``retail`` namespace: the Creator shows and
composites them but refuses to save or export a character that wears one,
so retail pixels never enter custom projects, exports or packs.

The library is a local file built by ``tools/character_retail_wardrobe.py``.
Its components are unreviewed proposals (``status: pending``); cells follow the
Mobile 7 x 2 battle grid, which has the Creator's battle cell size.
"""
import base64
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .body_project import CELL

SCHEMA = "fforacle.character_workshop.retail_wardrobe/1"
NAMESPACE = "retail"
SOURCE = "Retail reference wardrobe"
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "local" / "character_retail_wardrobe.json"
GRIDS = {"battle": (7, 2)}
SLOTS = {"outfit": ("upper", "lower"), "identity": ("face",)}
LAYERS = {"outfit": "Clothing", "identity": "Front accessories"}
CATEGORIES = {"outfit": "Retail outfit", "identity": "Retail identity"}
MAX_BYTES = 64 * 1024 * 1024


class RetailWardrobeError(ValueError):
    pass


@dataclass(frozen=True, eq=False)
class RetailItem:
    key: str
    name: str
    category: str
    slots: tuple
    variants: tuple
    outfit: str
    layer: str
    record_sha256: str
    status: str
    provenance: tuple
    cells: dict = field(repr=False)
    style: str = "retail"
    retail: bool = True

    @property
    def revision(self):
        return self.record_sha256


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _cell(blob):
    try:
        raw = base64.b64decode(blob, validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            if image.size != CELL:
                raise RetailWardrobeError("A retail cell must match the Creator cell size")
            return image.convert("RGBA")
    except (ValueError, OSError) as exc:
        raise RetailWardrobeError(f"Invalid retail cell image: {exc}") from exc


def parse(data):
    """Validate a decoded library and return its items in file order."""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or data.get("namespace") != NAMESPACE:
        raise RetailWardrobeError("Choose an FFOracle retail wardrobe library")
    items, keys = [], set()
    for row in data.get("items", ()):
        role = row.get("role")
        key = row.get("key")
        if role not in SLOTS or not isinstance(key, str) or not key.startswith("retail:") or key in keys:
            raise RetailWardrobeError("Retail wardrobe items need a unique retail: key and a known role")
        keys.add(key)
        cells, names, provenance = {}, [], []
        for variant in row.get("variants", ()):
            name = variant.get("name")
            if not isinstance(name, str) or not name or name in names:
                raise RetailWardrobeError(f"{key}: variants need distinct names")
            names.append(name)
            provenance.append((name, json.dumps(variant.get("source", {}), sort_keys=True)))
            for kind, by_index in variant.get("cells", {}).items():
                if kind not in GRIDS:
                    raise RetailWardrobeError(f"{key}: unsupported sheet kind {kind}")
                cols, rows = GRIDS[kind]
                for index, blob in by_index.items():
                    if not str(index).isdigit() or not 0 <= int(index) < cols * rows:
                        raise RetailWardrobeError(f"{key}: cell {index} is outside the {kind} grid")
                    cells[(kind, name, int(index))] = _cell(blob)
        if not names:
            raise RetailWardrobeError(f"{key}: no variants")
        items.append(RetailItem(key, str(row.get("name") or key), CATEGORIES[role], SLOTS[role], tuple(names),
                                str(row.get("outfit") or SOURCE), LAYERS[role], hashlib.sha256(_canonical(row)).hexdigest(),
                                str(row.get("status", "pending")), tuple(provenance), cells))
    return tuple(items)


_CACHE = {}


def load(path=None):
    """Load the library at ``path`` (default: local/character_retail_wardrobe.json); absent means empty."""
    path = Path(path or DEFAULT_PATH)
    try:
        stat = path.stat()
    except OSError:
        return ()
    if stat.st_size > MAX_BYTES:
        raise RetailWardrobeError("Retail wardrobe library exceeds the size limit")
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    if key not in _CACHE:
        _CACHE.clear()
        _CACHE[key] = parse(json.loads(path.read_text(encoding="utf-8")))
    return _CACHE[key]


def inventory(path=None):
    return {item.key: item for item in load(path)}


def lookup(key, path=None):
    return inventory(path).get(key) if isinstance(key, str) and key.startswith("retail:") else None


def search(category=None, query="", outfit=None, path=None):
    terms = query.casefold().split()
    return [item for item in load(path)
            if (not category or item.category == category) and (not outfit or item.outfit == outfit)
            and all(term in f"{item.name} {item.category} {item.outfit} {' '.join(item.variants)}".casefold()
                    for term in terms)]


def paint(item, variant, pose, kind):
    """Return the retail pixels for a pose, or None where the library has no cell."""
    if variant not in item.variants or kind not in GRIDS:
        return None
    cols, _ = GRIDS[kind]
    x, y = pose.rect[:2]
    cell = item.cells.get((kind, variant, (y // CELL[1]) * cols + x // CELL[0]))
    return cell.copy() if cell is not None else None


def is_retail(item):
    return bool(getattr(item, "retail", False))


def refuse_retail(parts, action):
    names = [part.item.name for part in parts if is_retail(part.item)]
    if names:
        raise RetailWardrobeError(f"{action} is unavailable while retail reference items are equipped "
                                  f"({', '.join(names)}). Remove them first; retail pixels stay out of custom projects.")
