"""Retail reference wardrobe for the Character Creator.

Original Mobile battle-sprite components from the semantic component library,
offered as a second, clearly labeled wardrobe. Items keep their source
provenance and stay in the ``retail`` namespace: the Creator shows and
composites them but refuses to save or export a character that wears one,
so retail pixels never enter custom projects, exports or packs.

The library is a local file built by ``tools/character_retail_wardrobe.py``.
Cells follow the Mobile 7 x 2 battle grid, which has the Creator's battle cell
size. Items are either RGBA cells per variant (component-mask library, always
``pending``) or, for the layer library built from the recreation kit's M3 roles,
one set of *indexed* cells per item plus a palette per variant, so variants are
true palette swaps of the original drawing (``status: reviewed`` once every
index of the item has a reviewed role).

Retail pixels never enter custom projects: saving a character that wears a
retail item is refused, and a sheet export is only allowed into the local
working folder (``LOCAL``), where it gets a ``.retail.json`` sidecar naming the
items, their provenance and, when they come from one drawing, the composition
recipe that rebuilds the sheet.
"""
import base64
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from .body_project import CELL

SCHEMA = "fforacle.character_workshop.retail_wardrobe/1"
NAMESPACE = "retail"
SOURCE = "Retail reference wardrobe"
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "local" / "character_retail_wardrobe.json"
LOCAL = DEFAULT_PATH.parent
EXPORT_SCHEMA = "fforacle.character_workshop.retail_export/1"
GRIDS = {"battle": (7, 2)}
SLOTS = {"outfit": ("upper", "lower"), "identity": ("face",), "body": ("retail_body",), "prop": ("front_accessory",)}
LAYERS = {"outfit": "Clothing", "identity": "Front hair", "body": "Clothing", "prop": "Front accessories"}
CATEGORIES = {"outfit": "Retail outfit", "identity": "Retail identity", "body": "Retail body", "prop": "Retail prop"}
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
    indexed: dict = field(default_factory=dict, repr=False)
    palettes: dict = field(default_factory=dict, repr=False)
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


def _indexed(blob):
    try:
        raw = base64.b64decode(blob, validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            if image.size != CELL or image.mode not in ("L", "P"):
                raise RetailWardrobeError("An indexed retail cell must be an L or P image of the Creator cell size")
            return np.asarray(image).astype(np.uint8)          # L values and P indices are both palette indices
    except (ValueError, OSError) as exc:
        raise RetailWardrobeError(f"Invalid indexed retail cell: {exc}") from exc


def _variant_palette(key, value):
    out = {}
    for k, colour in value.items():
        if not str(k).isdigit() or not 0 < int(k) < 256 or not isinstance(colour, str) or len(colour) != 7 or colour[0] != "#":
            raise RetailWardrobeError(f"{key}: variant palettes map indices 1-255 to #rrggbb")
        out[int(k)] = tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return out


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
        cells, names, provenance, indexed, palettes = {}, [], [], {}, {}
        for kind, by_index in (row.get("indexed") or {}).items():
            if kind not in GRIDS:
                raise RetailWardrobeError(f"{key}: unsupported sheet kind {kind}")
            cols, rows = GRIDS[kind]
            for index, blob in by_index.items():
                if not str(index).isdigit() or not 0 <= int(index) < cols * rows:
                    raise RetailWardrobeError(f"{key}: cell {index} is outside the {kind} grid")
                indexed[(kind, int(index))] = _indexed(blob)
        for variant in row.get("variants", ()):
            name = variant.get("name")
            if not isinstance(name, str) or not name or name in names:
                raise RetailWardrobeError(f"{key}: variants need distinct names")
            names.append(name)
            provenance.append((name, json.dumps(variant.get("source", {}), sort_keys=True)))
            if "palette" in variant:
                if not indexed:
                    raise RetailWardrobeError(f"{key}: palette variants need indexed cells")
                palettes[name] = _variant_palette(key, variant["palette"])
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
                                str(row.get("status", "pending")), tuple(provenance), cells, indexed, palettes))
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
    index = (y // CELL[1]) * cols + x // CELL[0]
    cell = item.cells.get((kind, variant, index))
    if cell is not None:
        return cell.copy()
    drawing, colours = item.indexed.get((kind, index)), item.palettes.get(variant)
    if drawing is None or colours is None:
        return None
    lut = np.zeros((256, 4), np.uint8)
    for k, rgb in colours.items():
        lut[k] = (*rgb, 255)
    lut[0] = 0
    return Image.fromarray(lut[drawing], "RGBA")


def source_of(item, variant):
    """Provenance record of a variant (decoded ``source`` JSON)."""
    return json.loads(dict(item.provenance).get(variant, "{}"))


def composition(parts):
    """Composition recipe rebuilding the equipped retail layers, when they all come from one drawing."""
    retail = [part for part in parts if is_retail(part.item)]
    sources = [source_of(part.item, part.variant) for part in retail]
    if not retail or any("compose" not in src for src in sources):
        return None
    sheets = {(src.get("sheet"), src.get("entry"), src.get("slot")) for src in sources}
    if len(sheets) != 1:
        return None
    sheet, entry, slot = sheets.pop()
    groups = {}
    for src in sources:
        groups.update(src["compose"])
    lead = next((src for src in sources if "body" in src["compose"]),
                next((src for src in sources if "outfit" in src["compose"]), sources[0]))
    base = lead["compose"].get("body", lead["compose"].get("outfit", {}))
    palette = base.get("palette", base.get("base", lead.get("base_palette", 0)))
    return {"schema": "fforacle.recreation.composition/1", "sheet": sheet, "slot": slot, "entry": entry,
            "palette": palette, "groups": groups}


def is_retail(item):
    return bool(getattr(item, "retail", False))


def in_local(path):
    """True when ``path`` lies inside the local working folder (retail exports stay there)."""
    try:
        Path(path).resolve().relative_to(LOCAL.resolve())
        return True
    except ValueError:
        return False


def export_note(parts, path):
    """Sidecar for a local retail export: items, variants, provenance and the composition recipe."""
    retail = [part for part in parts if is_retail(part.item)]
    return {"schema": EXPORT_SCHEMA, "namespace": NAMESPACE, "image": Path(path).name,
            "note": "Contains original Mobile pixels. Local reference only; do not distribute.",
            "items": [{"key": part.key, "name": part.item.name, "variant": part.variant, "status": part.item.status,
                       "source": source_of(part.item, part.variant)} for part in retail],
            "composition": composition(parts)}


def refuse_retail(parts, action, hint="Remove them first; retail pixels stay out of custom projects."):
    names = [part.item.name for part in parts if is_retail(part.item)]
    if names:
        raise RetailWardrobeError(f"{action} is unavailable while retail reference items are equipped "
                                  f"({', '.join(names)}). {hint}")
