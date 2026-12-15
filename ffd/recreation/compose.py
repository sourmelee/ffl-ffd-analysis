"""G3 / M4: recolour a Mobile party drawing layer by layer (composition recipes).

A composition keeps one original Mobile drawing (a battle job sheet or a field
sheet) and replaces the colours of its layer groups (``layers.GROUPS``: body,
identity, outfit, prop). Every group takes a *ramp source*::

    {"palette": 3}                       another palette of the same sheet
    {"member": 3}                        that member's colours: the sheet's own
                                         palette for the member on battle sheets
                                         (Mobile ships all eight on every job
                                         sheet), otherwise borrowed from the
                                         member's battle sheets
    {"sheet": 36, "member": 5}           borrow from another job sheet (entry)
    {"android": "fldchr30_3"}            snap to the Android sheet's colours
    {"ramp": "Ember"}                    a named custom ramp (``DEFAULT_RAMPS``)
    {"colours": ["#201010", "#a04030"]}  an inline ramp

``"base": n`` names the palette whose colours are snapped or ranked (default:
the composition's base palette), so a group spec means the same thing
whichever palette the rest of the sheet uses.

Borrowing and ramps map colours role by role (outline, skin, hair, ...) by
luminance rank: the darkest target index takes the darkest source colour.
Roles come from the reviewed layer labels, else the M3 suggestions.

Ports recipes use it through the normal character conversion: a character
source with ``"compose": {"groups": {...}}`` renders its sheet recoloured,
so the drawing's existing frame mapping applies unchanged. ``freeze`` turns a
composition into explicit palette-index overrides (``"indices"``) so an
accepted recipe no longer depends on local layer labels or the census.
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import layers

SCHEMA = "fforacle.recreation.composition/1"
RAMPS_SCHEMA = "fforacle.recreation.ramps/1"
DEFAULT_RAMPS = layers.ROOT / "local/recreation/ramps.json"
SOURCE_KEYS = ("palette", "member", "sheet", "android", "ramp", "colours")


def luminance(rgb):
    r, g, b = (int(v) for v in rgb[:3])
    return 0.299 * r + 0.587 * g + 0.114 * b


def hex_rgb(value):
    value = value.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"colour {value!r}: use #rrggbb")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def rank_map(targets, colours):
    """Map target indices (index, rgb) onto source colours by luminance rank."""
    if not targets or not colours:
        return {}
    order = sorted(targets, key=lambda t: luminance(t[1]))
    pool = sorted((tuple(int(v) for v in c[:3]) for c in colours), key=luminance)
    n, m = len(order), len(pool)
    return {k: pool[round(i * (m - 1) / (n - 1)) if n > 1 else m // 2] for i, (k, _) in enumerate(order)}


def load_ramps(path=DEFAULT_RAMPS):
    """Named custom ramps: {name: {group or role: [rgb, ...]}} (empty when the file is absent)."""
    path = Path(path)
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema") != RAMPS_SCHEMA:
        raise ValueError(f"{path}: not a {RAMPS_SCHEMA} file")
    out = {}
    for name, parts in raw.get("ramps", {}).items():
        out[name] = {}
        for part, colours in parts.items():
            if part not in layers.GROUPS and part not in layers.ROLES:
                raise ValueError(f"ramp {name}: {part} is not a layer group or role")
            out[name][part] = [hex_rgb(c) if isinstance(c, str) else tuple(c) for c in colours]
    return out


class Context:
    """Party sheets, roles and ramps of one Mobile source set (build once, reuse)."""

    def __init__(self, sheets, labels=None, ramps=None, android=None, names=None):
        self.sheets = sheets
        self.suggestions = layers.suggest(sheets)
        self.labels = labels or {}
        self.ramps = ramps or {}
        self.android = android                 # callable stem -> PIL image or None
        self._roles = {}

    @classmethod
    def from_sources(cls, sources, *, labels=layers.DEFAULT_LABELS, ramps=DEFAULT_RAMPS, android=None):
        sheets = layers.party_sheets(sources, layers.load_bindings())
        return cls(sheets, layers.load_labels(labels), load_ramps(ramps), android)

    def roles(self, sheet):
        if sheet["key"] not in self._roles:
            self._roles[sheet["key"]] = layers.resolve(sheet, self.suggestions, self.labels)
        return self._roles[sheet["key"]]

    def sheet(self, entry, slot=None, kind=None):
        found = [s for s in self.sheets if s["entry"] == int(entry) and (kind is None or s["kind"] == kind)]
        if slot is not None:
            found = [s for s in found if slot in s["slots"]] or found
        if not found:
            raise KeyError(f"no bound Mobile party sheet for chpk entry {entry}")
        return found[0]

    def member_sheets(self, member):
        return [s for s in self.sheets if s["kind"] == "battle" and member in s["members"]]

    def role_colours(self, sheet, slot, role):
        roles, _ = self.roles(sheet)
        pal = sheet["palettes"][slot]
        return [(k, tuple(int(v) for v in pal[k])) for k, r in sorted(roles.items()) if r == role]

    def _borrow_sheet(self, target, member, role, n):
        """The member's battle sheet whose ``role`` has the closest index count (lowest entry on ties)."""
        best = None
        for s in self.member_sheets(member):
            count = len(self.role_colours(s, member, role))
            if count and (best is None or (abs(count - n), s["entry"]) < best[0]):
                best = ((abs(count - n), s["entry"]), s)
        return best[1] if best else None


def _android_colours(image, limit=32):
    rgba = np.asarray(image.convert("RGBA")).reshape(-1, 4)
    rgb = rgba[rgba[:, 3] >= 128, :3]
    if not len(rgb):
        return []
    colours, counts = np.unique(rgb, axis=0, return_counts=True)
    return [tuple(int(v) for v in c) for c in colours[np.argsort(-counts)[:limit]]]


def _nearest(colour, pool):
    c = np.array(colour, np.float64)
    p = np.array(pool, np.float64)
    d = ((p - c) ** 2 * (2, 4, 3)).sum(1)
    return tuple(int(v) for v in p[int(d.argmin())])


def palette(ctx, sheet, base_slot, groups):
    """Composed 256-colour palette for ``sheet`` starting from palette ``base_slot``; returns (palette, notes)."""
    pal = sheet["palettes"][base_slot].copy()
    notes = []
    for group, spec in (groups or {}).items():
        if group not in layers.GROUPS:
            raise ValueError(f"unknown layer group {group!r}")
        if not isinstance(spec, dict) or not set(spec) & set(SOURCE_KEYS) or set(spec) - set(SOURCE_KEYS) - {"base"}:
            raise ValueError(f"{group}: give one ramp source ({', '.join(SOURCE_KEYS)}) and optionally a base palette")
        start = int(spec.get("base", base_slot))
        if not 0 <= start < len(sheet["palettes"]):
            raise ValueError(f"{group}: base palette {start} is not on this sheet")
        for role in layers.GROUPS[group]:
            targets = ctx.role_colours(sheet, start, role)
            if not targets:
                continue
            mapping = {}
            if "palette" in spec or ("member" in spec and "sheet" not in spec and sheet["kind"] == "battle"
                                     and int(spec["member"]) < len(sheet["palettes"])):
                slot = int(spec.get("palette", spec.get("member")))
                if not 0 <= slot < len(sheet["palettes"]):
                    raise ValueError(f"{group}: palette {slot} is not on this sheet")
                mapping = {k: tuple(int(v) for v in sheet["palettes"][slot][k]) for k, _ in targets}
            elif "member" in spec:
                member = int(spec["member"])
                src = ctx.sheet(spec["sheet"], kind="battle") if "sheet" in spec else ctx._borrow_sheet(sheet, member, role, len(targets))
                if src is None:
                    notes.append(f"{group}/{role}: no battle sheet for member {member}, kept")
                    continue
                if member >= len(src["palettes"]):
                    raise ValueError(f"{group}: member {member} has no palette on chpk {src['entry']}")
                mapping = rank_map(targets, [c for _, c in ctx.role_colours(src, member, role)])
                if src is not sheet:
                    notes.append(f"{group}/{role} borrowed from chpk {src['entry']} member {member}")
            elif "android" in spec:
                image = ctx.android(spec["android"]) if ctx.android else None
                if image is None:
                    raise ValueError(f"{group}: Android sheet {spec['android']} is not available")
                pool = _android_colours(image)
                mapping = {k: _nearest(c, pool) for k, c in targets}
            else:
                if "ramp" in spec:
                    ramp = ctx.ramps.get(spec["ramp"])
                    if ramp is None:
                        raise ValueError(f"{group}: no custom ramp named {spec['ramp']!r}")
                    colours = ramp.get(role) or ramp.get(group)
                else:
                    colours = [hex_rgb(c) if isinstance(c, str) else tuple(c) for c in spec["colours"]]
                if not colours:
                    notes.append(f"{group}/{role}: ramp has no colours for it, kept")
                    continue
                mapping = rank_map(targets, colours)
            for k, c in mapping.items():
                pal[k] = c
    return pal, notes


def render(ctx, sheet, base_slot, groups):
    """RGBA sheet image of the composition (index 0 transparent)."""
    pal, _ = palette(ctx, sheet, base_slot, groups)
    index = sheet["index"]
    return Image.fromarray(np.dstack([pal[index].astype(np.uint8), ((index > 0) * 255).astype(np.uint8)]), "RGBA")


_CONTEXTS = {}


def context_for(sources, base=None):
    """Cached Context per Mobile source set; Android colours come from ``base`` when given."""
    key = id(sources)
    if key not in _CONTEXTS:
        _CONTEXTS.clear()
        _CONTEXTS[key] = Context.from_sources(sources)
    ctx = _CONTEXTS[key]
    if base is not None:
        ctx.android = base.original_image
    return ctx


def _frozen_image(source, sources, indices):
    from ..mobile.images import entry_image
    pack = sources.pack(source["slot"], "chpk.dat")
    if pack is None:
        raise LookupError(f"{source['slot']}: no chpk.dat")
    image = entry_image(pack, int(source["entry"]), int(source.get("palette", 0)), indexed=True)
    if image is None:
        raise LookupError(f"{source['slot']}: chpk entry {source['entry']} is empty")
    index = np.asarray(image)
    pal = np.array(image.getpalette()[:768], np.int32).reshape(256, 3)
    for k, colour in indices.items():
        pal[int(k)] = hex_rgb(colour)
    return Image.fromarray(np.dstack([pal[index].astype(np.uint8), ((index > 0) * 255).astype(np.uint8)]), "RGBA")


def freeze(source, sources, base=None):
    """Self-contained form of a composition: the changed palette indices, no layer roles needed."""
    spec = source["compose"]
    if "indices" in spec:
        return dict(spec)
    ctx = context_for(sources, base)
    sheet = ctx.sheet(source["entry"], source.get("slot"))
    slot = int(source.get("palette", 0)) if sheet["kind"] == "battle" else 0
    pal, _ = palette(ctx, sheet, slot, spec.get("groups"))
    start = sheet["palettes"][slot]
    changed = {str(k): "#%02x%02x%02x" % tuple(int(v) for v in pal[k])
               for k in layers.used_indices(sheet) if tuple(pal[k]) != tuple(start[k])}
    return {"schema": SCHEMA, "indices": changed, "from_groups": spec.get("groups", {})}


def composed_image(source, sources, base=None):
    """Ports hook: the character source's Mobile sheet with ``source['compose']`` applied.

    ``{"indices": {"7": "#rrggbb"}}`` (a frozen composition) only overrides palette
    entries and needs no layer roles, so it works on any checkout with the
    scratchpads; ``{"groups": ...}`` resolves roles from the local M3 state."""
    spec = source["compose"]
    if spec.get("schema", SCHEMA) != SCHEMA:
        raise ValueError(f"composition: expected {SCHEMA}")
    if "indices" in spec:
        return _frozen_image(source, sources, spec["indices"])
    ctx = context_for(sources, base)
    sheet = ctx.sheet(source["entry"], source.get("slot"))
    slot = sheet["slot_of"].get(int(source.get("palette", 0)), int(source.get("palette", 0)) if sheet["kind"] == "battle" else 0)
    return render(ctx, sheet, slot, spec.get("groups"))
