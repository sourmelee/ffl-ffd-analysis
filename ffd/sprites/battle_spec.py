"""Party battle sheets: mapping specs derived from the battle animations of both platforms.

Both platforms draw a party member in battle from one animation record of bank 0 over the
member's sheet:

* Mobile: ``btlanm.dat`` bank 0 entry *e* over ``chpk.dat`` entry *m*;
* Android: ``btlanm_sp.dat`` bank 0 entry *e* over ``fldchr{m}_{palette}``
  (``BattleClass::ReadBtlPlayerModel``, c:79170; ``GameClass::LoadCharaImage``).

The job table (boot §6 ``+0x11``/``+0x14``, b1/b2 and b3/b4) gives every job sheet record 1 on
both platforms (Mobile: chpk 30-49 plus the second variants 31, 33, 35, 5, 123...; Android:
fldchr30-49).  Freelancers use the member's own sheet and record (``MEMBER_STATUS`` +0xb6 /
+0xba), the 80 x 144 field sheets that ``character_main.json`` maps.

The records are the same animations: Android animation *a* key *k* part *p* poses what Mobile
animation *a* frame *k* part *p* poses (Mobile 16 x 24 cells, Android 48 x 48 cells holding the
pose at 2x).  :func:`derive` reads, for every Android sprite rectangle, which Mobile region the
same slot shows and where it lands inside the rectangle, by drawing both parts as coordinate
maps (Mobile ``method_841`` at 2x, Android ``DrawImageEx`` with the part's orientation).  An
Android rectangle used by several slots can need different Mobile regions (Android changed a
few poses): the region the most slots need wins, a tie goes to the lowest animation, and the
others are kept as ``alternatives`` in the spec.

:func:`spec_from` turns the result into a ``mobile_to_android`` mapping spec (``frame_map`` keyed
by the Android sprite index of the record, ``android_target.btl_sub`` = the record).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from ..effects.archive import AnmRecord
from ..effects.render import ORIENT
from ..mobile.anim import Anim, parse_anim, transform

PARTY_BANK = 0                    # btlanm.dat / btlanm_sp.dat bank of the party animations
JOB_RECORD = 1                    # bank-0 record every job sheet plays (boot §6 +0x14)
MENU_RECORD = 9                   # Android menus: record 9 over fldchr{m}_{p}_1 (256 x 64)
BATTLE_SIZE = (512, 512)
MENU_SIZE = (256, 64)
JOB_SPEC = "character_battle.json"
MENU_SPEC = "character_battle_menu.json"
SCALE = 2
_W = 4096                         # coordinate-map stride (Mobile sheet x + y * _W)

#: Reviewed names for the 14 cells of a Mobile 112 x 48 job sheet (col, row), from the
#: annotations of ``character_battle.json`` (Warrior, chpk 30 vs fldchr30).
JOB_POSES = {
    (0, 0): "battle idle", (1, 0): "battle ready", (2, 0): "battle attack A",
    (3, 0): "battle attack B", (4, 0): "battle fanfare A", (5, 0): "battle attack C",
    (6, 0): "battle ground", (0, 1): "battle hit", (1, 1): "battle casting A",
    (2, 1): "battle casting B", (3, 1): "battle fanfare B", (4, 1): "battle walk A",
    (5, 1): "battle walk B", (6, 1): "battle walk C",
}


# ------------------------------------------------------------------------------ records
def _toc(pack: bytes, i: int) -> bytes:
    n = int.from_bytes(pack[0:4], "big") // 4
    if not 0 <= i < n - 1:
        return b""
    a = int.from_bytes(pack[4 * i:4 * i + 4], "big")
    b = int.from_bytes(pack[4 * i + 4:4 * i + 8], "big")
    return pack[a:b]


def mobile_record(btlanm: bytes, entry: int, bank: int = PARTY_BANK) -> Optional[Anim]:
    """``btlanm.dat`` bank ``bank`` entry ``entry`` (``None`` when empty)."""
    blob = _toc(_toc(btlanm, bank), entry)
    return parse_anim(blob) if blob else None


def android_record(btlanm_sp: bytes, entry: int, bank: int = PARTY_BANK) -> Optional[AnmRecord]:
    """``btlanm_sp.dat`` bank ``bank`` entry ``entry`` (``None`` when missing)."""
    from ..effects.archive import Archive, anm_record_end
    arc = Archive(btlanm_sp)
    if not (0 <= bank < arc.bank_count() and 0 <= entry < arc.entry_count(bank)):
        return None
    raw, off = arc.record(bank, entry)
    return AnmRecord.parse(raw, off, anm_record_end(arc, bank, entry))


# ------------------------------------------------------------------------------ coordinate maps
def _region_coords(rect: Tuple[int, int, int, int], attr: int) -> np.ndarray:
    """The Mobile sheet coordinates of ``rect`` after the part transform ``attr`` (H x W)."""
    x, y, w, h = rect
    ys, xs = np.mgrid[y:y + h, x:x + w]
    c = (xs + ys * _W).astype(np.int64)
    im = Image.fromarray(np.arange(w * h, dtype=np.int32).reshape(h, w), "I")
    order = np.asarray(transform(im, attr), np.int64)
    return c.reshape(-1)[order]


def _android_dest(w: int, h: int, orient: int, x: int, y: int) -> Tuple[np.ndarray, np.ndarray]:
    """Destination pixel of every texel (h x w) of a part ``DrawImageEx(.., orient, anchor 9)``
    draws at (``x``, ``y``) — ``ffd.effects.render.Canvas.image`` sampling at pixel centres."""
    (sw, sw2, sh, sh2), e1, e2 = ORIENT.get(orient, ORIENT[0])
    ox, oy = x + sw * w + sw2 * h, y + sh * w + sh2 * h
    j, i = np.mgrid[0:h, 0:w]
    s, t = i + 0.5, j + 0.5
    dx = np.floor(ox + e1[0] * s + e2[0] * t).astype(np.int64)
    dy = np.floor(oy + e1[1] * s + e2[1] * t).astype(np.int64)
    return dx, dy


def _cell_map(mob_rect, mx, my, attr, aw, ah, ax, ay, orient) -> np.ndarray:
    """What the texels of an Android sprite (aw x ah, drawn at ax, ay with ``orient``) must hold
    to show the Mobile part (``mob_rect`` at mx, my with ``attr``) at 2x: Mobile coordinates,
    -1 where the Mobile part leaves the texel empty."""
    reg = np.repeat(np.repeat(_region_coords(mob_rect, attr), SCALE, 0), SCALE, 1)
    rh, rw = reg.shape
    dx, dy = _android_dest(aw, ah, orient, ax, ay)
    lx, ly = dx - SCALE * mx, dy - SCALE * my
    ok = (lx >= 0) & (lx < rw) & (ly >= 0) & (ly < rh)
    out = np.full((ah, aw), -1, np.int64)
    out[ok] = reg[ly[ok], lx[ok]]
    return out


@dataclass(frozen=True)
class Source:
    """How one Android rectangle is painted: the Mobile region ``rect`` (x, y, w, h), turned by
    ``transform`` (Mobile part attribute), at 2x with its top-left at (``x``, ``y``) inside the
    rectangle (may be negative: clipped)."""
    rect: Tuple[int, int, int, int]
    transform: int
    x: int
    y: int

    def cell_map(self, aw: int, ah: int) -> np.ndarray:
        reg = np.repeat(np.repeat(_region_coords(self.rect, self.transform), SCALE, 0), SCALE, 1)
        out = np.full((ah, aw), -1, np.int64)
        rh, rw = reg.shape
        x0, y0 = max(0, self.x), max(0, self.y)
        x1, y1 = min(aw, self.x + rw), min(ah, self.y + rh)
        if x0 < x1 and y0 < y1:
            out[y0:y1, x0:x1] = reg[y0 - self.y:y1 - self.y, x0 - self.x:x1 - self.x]
        return out


def fit_source(cmap: np.ndarray, rect: Tuple[int, int, int, int]) -> Optional[Source]:
    """The :class:`Source` that paints ``cmap`` exactly (``None`` when no transform does)."""
    ys, xs = np.nonzero(cmap >= 0)
    if len(ys) == 0:
        return None
    j, i = int(ys[0]), int(xs[0])
    c = int(cmap[j, i])
    ah, aw = cmap.shape
    for t in range(8):
        reg = np.repeat(np.repeat(_region_coords(rect, t), SCALE, 0), SCALE, 1)
        for q, p in zip(*np.nonzero(reg == c)):
            src = Source(tuple(rect), t, i - int(p), j - int(q))
            if np.array_equal(src.cell_map(aw, ah), cmap):
                return src
    return None


# ------------------------------------------------------------------------------ derivation
@dataclass
class Slot:
    """One Android part and the Mobile part in the same place."""
    anim: int
    key: int
    part: int
    mobile_sprite: int
    source: Optional[Source]


@dataclass
class Choice:
    """What one Android sprite rectangle gets."""
    sprite: int
    rect: Tuple[int, int, int, int]                 # Android u, v, w, h
    source: Optional[Source] = None
    slots: List[Slot] = field(default_factory=list)  # the slots ``source`` serves
    alternatives: List[Tuple[Source, List[Slot]]] = field(default_factory=list)
    inside: Optional[int] = None                     # unused rectangle inside sprite ``inside``
    why: str = ""


@dataclass
class Derivation:
    mobile_entry: int
    android_entry: int
    choices: Dict[int, Choice]
    unpaired: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def conflicts(self) -> List[Choice]:
        return [c for c in self.choices.values() if c.alternatives]


def _frames(mob: Anim, a: int):
    return mob.anims[a].frames if a < len(mob.anims) else []


def _keys(rec: AnmRecord, a: int):
    nk, fk, _nl, _fl = rec.anims[a]
    return [rec.keys[fk + k] for k in range(nk)]


def pair_slots(mob: Anim, rec: AnmRecord) -> Tuple[list, List[str]]:
    """Every Android part with its Mobile counterpart — animations, keys and parts pair by
    index: ``[(anim, key, part, Android sprite, Mobile sprite, Source or None, cell map)]``
    and the notes on what does not pair."""
    out, unpaired = [], []
    for a in range(len(rec.anims)):
        keys, frames = _keys(rec, a), _frames(mob, a)
        if not frames:
            if any(k[1] for k in keys):
                unpaired.append(f"animation {a}: Android only")
            continue
        if len(keys) != len(frames):
            unpaired.append(f"animation {a}: {len(keys)} Android keys vs {len(frames)} Mobile frames")
            continue
        for k, (key, fr) in enumerate(zip(keys, frames)):
            parts = rec.parts[key[2]:key[2] + key[1]]
            mparts = [p for p in fr.parts if p.kind == 0]
            if len(parts) != len(mparts):
                unpaired.append(f"animation {a} key {k}: {len(parts)} Android parts vs {len(mparts)} Mobile")
                continue
            for pi, (ap, mp) in enumerate(zip(parts, mparts)):
                s = ap[0]
                if not 0 <= s < len(rec.sprites) or not 0 <= mp.sprite < len(mob.sprites):
                    continue
                _img, u, v, w, h = rec.sprites[s]
                sx, sy, sw, sh, _slot = mob.sprites[mp.sprite]
                cm = _cell_map((sx, sy, sw, sh), mp.x, mp.y, mp.attr, w, h, ap[1], ap[2], ap[5])
                out.append((a, k, pi, s, mp.sprite, fit_source(cm, (sx, sy, sw, sh)), cm))
    return out, unpaired


def _contains(outer, inner) -> bool:
    return (outer[0] <= inner[0] and outer[1] <= inner[1] and inner[0] + inner[2] <= outer[0] + outer[2]
            and inner[1] + inner[3] <= outer[1] + outer[3])


def derive(mob: Anim, rec: AnmRecord, mobile_entry: int = JOB_RECORD,
           android_entry: int = JOB_RECORD, sheet_size: Optional[Tuple[int, int]] = None) -> Derivation:
    """Derive what every Android sprite rectangle of ``rec`` must show to pose like ``mob``.

    Slots group by rectangle (two sprite indices can share one).  The Mobile region that serves
    the most slots wins; a tie goes to the lowest animation (a held pose before a cycle frame).
    Unused rectangles inside a painted one are left to it; rectangles past ``sheet_size`` (the
    texture the record is drawn over) are skipped."""
    pairs, unpaired = pair_slots(mob, rec)
    der = Derivation(mobile_entry, android_entry, {}, unpaired)
    by_rect: Dict[Tuple[int, int, int, int], list] = {}
    for a, k, pi, s, ms, src, cm in pairs:
        _img, u, v, w, h = rec.sprites[s]
        by_rect.setdefault((u, v, w, h), []).append((Slot(a, k, pi, ms, src), cm))
    first: Dict[Tuple[int, int, int, int], int] = {}
    for s, (_img, u, v, w, h) in enumerate(rec.sprites):
        rect = (u, v, w, h)
        ch = Choice(s, rect)
        der.choices[s] = ch
        if sheet_size is not None and (u >= sheet_size[0] or v >= sheet_size[1]):
            ch.why = f"outside the {sheet_size[0]}x{sheet_size[1]} sheet"
            continue
        if rect in first:
            ch.inside = first[rect]
            ch.why = f"same rectangle as sprite {first[rect]}"
            continue
        first[rect] = s
        uses = by_rect.get(rect)
        if not uses:
            for t, (_i2, u2, v2, w2, h2) in enumerate(rec.sprites):
                if t != s and (u2, v2, w2, h2) != rect and _contains((u2, v2, w2, h2), rect) \
                        and by_rect.get((u2, v2, w2, h2)):
                    ch.inside = t
                    ch.why = f"inside sprite {t}, painted with it"
                    break
            else:
                ch.why = "no Mobile slot uses it"
            continue
        groups: List[Tuple[np.ndarray, Optional[Source], List[Slot]]] = []
        for slot, cm in uses:
            for g in groups:
                if np.array_equal(g[0], cm):
                    g[2].append(slot)
                    break
            else:
                groups.append((cm, slot.source, [slot]))
        unfit = [g for g in groups if g[1] is None]
        groups = [g for g in groups if g[1] is not None]
        if unfit:
            der.notes.append(f"sprite {s}: {sum(len(g[2]) for g in unfit)} slot(s) need a region no "
                             "single transform paints")
        if not groups:
            ch.why = "no paintable Mobile region"
            continue
        groups.sort(key=lambda g: (-len(g[2]), min((sl.anim, sl.key) for sl in g[2])))
        pick = groups[0]
        tie = len(groups) > 1 and len(groups[1][2]) == len(pick[2])
        ch.why = "tie, lowest animation" if tie else f"{len(pick[2])} slot(s)"
        ch.source, ch.slots = pick[1], pick[2]
        ch.alternatives = [(g[1], g[2]) for g in groups[1:]]
        for g in groups[1:]:
            der.notes.append(f"sprite {s} ({u},{v}): animation(s) "
                             f"{', '.join(str(sl.anim) for sl in g[2])} would need Mobile "
                             f"{g[1].rect[:2]} at {g[1].x},{g[1].y}")
    for s, ch in der.choices.items():
        if ch.source is None:
            continue
        for t, other in der.choices.items():
            if t < s and other.source is not None and other.rect != ch.rect and _overlap(other.rect, ch.rect):
                der.notes.append(f"sprites {t} and {s} overlap; {s} is painted last")
    return der


def _overlap(a, b) -> bool:
    return min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0]) and min(a[1] + a[3], b[1] + b[3]) > max(a[1], b[1])


# ------------------------------------------------------------------------------ painting / specs
def paint(mobile_sheet: Image.Image, src: Optional[Source], w: int, h: int) -> Image.Image:
    """The w x h Android rectangle ``src`` paints from ``mobile_sheet``."""
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if src is None:
        return out
    x, y, rw, rh = src.rect
    reg = transform(mobile_sheet.convert("RGBA").crop((x, y, x + rw, y + rh)), src.transform)
    reg = reg.resize((reg.width * SCALE, reg.height * SCALE), Image.NEAREST)
    out.paste(reg, (src.x, src.y), reg)
    return out


def convert_sheet(mobile_sheet: Image.Image, der: Derivation, size=(512, 512)) -> Image.Image:
    """The Android sheet ``der`` describes, painted from ``mobile_sheet``."""
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    for ch in der.choices.values():
        if ch.source is not None:
            u, v, w, h = ch.rect
            t = paint(mobile_sheet, ch.source, w, h)
            out.paste(t, (u, v), t)
    return out


def _entry(src: Source, aw: int, ah: int, cell=(16, 24)) -> dict:
    """``mobile_to_android`` frame entry for ``src`` (grid cell when the region is one)."""
    x, y, w, h = src.rect
    cw, chh = cell
    t = src.transform
    tw, th = (h, w) if t & 4 else (w, h)
    dw, dh = tw * SCALE, th * SCALE
    e = {"mobile_col": x // cw, "mobile_row": y // chh,
         "mobile_cells_w": max(1, -(-w // cw)), "mobile_cells_h": max(1, -(-h // chh)),
         "flip_h": t == 1}
    if x % cw or y % chh or w % cw or h % chh:
        e["mobile_rect"] = [x, y, w, h]
    if t not in (0, 1):
        e["transform"] = t
    e["x_offset"] = src.x - (aw - dw) // 2
    e["y_offset"] = src.y - (ah - dh)
    return e


def spec_entries(der: Derivation, poses: Optional[dict] = None, cell=(16, 24),
                 sheet_size: Optional[Tuple[int, int]] = None) -> Dict[str, dict]:
    """``frame_map`` of a mapping spec: one entry per Android sprite of the record."""
    poses = poses or {}
    fm = {}
    for s, ch in sorted(der.choices.items()):
        u, v, w, h = ch.rect
        outside = sheet_size is not None and (u >= sheet_size[0] or v >= sheet_size[1])
        if ch.source is None or outside:
            why = f"outside the {sheet_size[0]}x{sheet_size[1]} sheet" if outside else ch.why
            e = {"mobile_col": None, "mobile_row": None, "mobile_cells_w": 1, "mobile_cells_h": 1,
                 "flip_h": False, "comment": f"({u},{v} {w}x{h}) {why}"}
            fm[str(s)] = e
            continue
        e = _entry(ch.source, w, h, cell)
        x, y = ch.source.rect[:2]
        name = poses.get((x // cell[0], y // cell[1]), f"Mobile ({x},{y})")
        if ch.source.transform not in (0, 1):
            name += f", turned (transform {ch.source.transform})"
        anims = sorted({sl.anim for sl in ch.slots})
        e["comment"] = f"{name}; anims {', '.join(map(str, anims))}"
        if ch.alternatives:
            alts = []
            for alt, slots in ch.alternatives:
                ae = _entry(alt, w, h, cell)
                ax, ay = alt.rect[:2]
                ae["anims"] = sorted({sl.anim for sl in slots})
                ae["comment"] = poses.get((ax // cell[0], ay // cell[1]), f"Mobile ({ax},{ay})")
                alts.append(ae)
            e["alternatives"] = alts
            e["comment"] += f" ({ch.why}; the alternatives pose the other anims like Mobile)"
        fm[str(s)] = e
    return fm


def spec_from(der: Derivation, base: Optional[dict] = None, poses: Optional[dict] = None,
              mobile_size=(112, 48), cell=(16, 24), output_size=BATTLE_SIZE) -> dict:
    """A complete ``mobile_to_android`` battle spec (``base`` keeps its name, ids and the
    other ``android_target`` fields)."""
    import copy
    spec = copy.deepcopy(base) if base else {"name": "char"}
    ms = spec.setdefault("mobile_source", {})
    ms.update(cell_w=cell[0], cell_h=cell[1], cols=mobile_size[0] // cell[0], rows=mobile_size[1] // cell[1])
    at = spec.setdefault("android_target", {})
    at.update(mode="battle", btl_entry=PARTY_BANK, btl_sub=der.android_entry, output_size=list(output_size),
              scale=SCALE, h_align="center", v_align="bottom")
    at.pop("field_anm_entry", None)
    spec["derived_from"] = {"mobile": f"btlanm.dat bank {PARTY_BANK} entry {der.mobile_entry}",
                            "android": f"btlanm_sp.dat bank {PARTY_BANK} entry {der.android_entry}",
                            "by": "ffd.sprites.battle_spec.derive"}
    spec["frame_map"] = spec_entries(der, poses, cell, tuple(output_size))
    spec["extra_frames"] = []
    return spec


def default_specs(mobile_btlanm: bytes, android_btlanm: bytes, base: Optional[dict] = None,
                  menu_base: Optional[dict] = None) -> Tuple[dict, dict, List[Derivation]]:
    """The job-sheet battle spec (Mobile record 1 -> Android record 1, 512 x 512) and its menu
    companion (Mobile record 1 -> Android record 9, ``_1`` sheets, 256 x 64)."""
    mob = mobile_record(mobile_btlanm, JOB_RECORD)
    if mob is None:
        raise LookupError(f"btlanm.dat has no bank {PARTY_BANK} entry {JOB_RECORD}")
    out, ders = [], []
    for entry, size, b in ((JOB_RECORD, BATTLE_SIZE, base), (MENU_RECORD, MENU_SIZE, menu_base)):
        rec = android_record(android_btlanm, entry)
        if rec is None:
            raise LookupError(f"btlanm_sp.dat has no bank {PARTY_BANK} entry {entry}")
        der = derive(mob, rec, JOB_RECORD, entry, size)
        ders.append(der)
        out.append(spec_from(der, b, JOB_POSES, output_size=size))
    battle, menu = out
    battle["companions"] = [{"suffix": "_1", "spec": MENU_SPEC,
                             "comment": "menus (party edit, status, memories) draw record "
                                        f"{MENU_RECORD} over fldchr{{id}}_{{palette}}_1"}]
    menu.setdefault("name", "char_menu")
    return battle, menu, ders


# ------------------------------------------------------------------------------ previews / checks
def mobile_frame(mob: Anim, sheet: Image.Image, anim: int, frame: int, size=(96, 96)) -> Image.Image:
    """Mobile pose (jar drawing, ``method_841``) at 2x, anchor at the centre of ``size``."""
    from ..mobile.anim import render_frame
    W, H = size
    cv = render_frame(mob, {k: sheet for k in range(max(1, len(mob.images)))}, anim, frame,
                      origin=(W // 4, H // 4), size=(W // 2, H // 2))
    return cv.resize((W, H), Image.NEAREST)


def android_frame(rec: AnmRecord, sheet: Image.Image, anim: int, key: int, size=(96, 96)) -> Image.Image:
    """Android pose (FFOracle's ``MtxAnmData`` model) of key ``key``, anchor at the centre."""
    from ..effects.anime import AnimeData
    from ..effects import render as R
    W, H = size
    ad = AnimeData(rec.build(), 0)
    t = sum(k[0] for k in _keys(rec, anim)[:key])
    tex = np.asarray(sheet.convert("RGBA"), np.float32) / 255.0
    px = []
    for bg in ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)):     # opaque texels win over either background
        cv = R.Canvas(W, H, bg)
        cv.blend = 0
        cv.translate(W // 2, H // 2)
        for p in ad.draw(anim, t):
            cv.push()
            cv.translate(p.x, p.y)
            r, g, b, a = p.rgba
            cv.image(tex, 0, 0, p.w, p.h, p.u, p.v, p.w, p.h, p.orient, (r << 24) | (g << 16) | (b << 8) | a, 9)
            cv.pop()
        px.append(cv.px.copy())
    covered = (px[0] == px[1]).all(axis=2)
    rgb = (np.clip(px[0], 0, 1) * 255 + 0.5).astype(np.uint8)
    return Image.fromarray(np.dstack([rgb, covered.astype(np.uint8) * 255]), "RGBA")


def compare(mob: Anim, rec: AnmRecord, mobile_sheet: Image.Image, android_sheet: Image.Image,
            size=(96, 96)) -> List[Tuple[int, int, int]]:
    """(anim, key, differing pixels) for every paired key: the Android model over
    ``android_sheet`` against the Mobile drawing at 2x."""
    out = []
    for a in range(len(rec.anims)):
        frames = _frames(mob, a)
        keys = _keys(rec, a)
        if not frames or len(frames) != len(keys):
            continue
        for k in range(len(keys)):
            m = np.asarray(mobile_frame(mob, mobile_sheet, a, k, size)).astype(int)
            n = np.asarray(android_frame(rec, android_sheet, a, k, size)).astype(int)
            ma, na = m[..., 3] > 0, n[..., 3] > 0
            diff = (ma != na) | (ma & (np.abs(m[..., :3] - n[..., :3]).max(axis=2) > 8))
            out.append((a, k, int(diff.sum())))
    return out


def pose_strip(mob: Anim, rec: AnmRecord, mobile_sheet: Image.Image, android_sheets,
               anims: Optional[Sequence[int]] = None, size=(64, 64), bg=(64, 64, 96, 255),
               marks: Optional[set] = None) -> Image.Image:
    """Every animation key side by side: the Mobile pose (top row), then one row per
    (label, Android sheet) in ``android_sheets`` drawn by the Android record.  ``marks``:
    (anim, key) pairs to outline (e.g. the keys that differ)."""
    from PIL import ImageDraw
    if isinstance(android_sheets, Image.Image):
        android_sheets = [("Android", android_sheets)]
    rows = [("Mobile", None)] + list(android_sheets)
    anims = list(range(len(rec.anims))) if anims is None else list(anims)
    cols = []
    for a in anims:
        frames, keys = _frames(mob, a), _keys(rec, a)
        for k in range(max(len(frames), len(keys))):
            cols.append((a, k, k < len(frames), k < len(keys)))
    W, H = size
    lw = 74
    out = Image.new("RGBA", (lw + max(1, len(cols)) * (W + 2), 14 + len(rows) * (H + 2)), (24, 24, 24, 255))
    d = ImageDraw.Draw(out)
    for r, (label, _sh) in enumerate(rows):
        d.text((2, 14 + r * (H + 2) + H // 2 - 6), label[:12], fill=(200, 200, 200, 255))
    for i, (a, k, has_m, has_a) in enumerate(cols):
        x = lw + i * (W + 2)
        d.text((x + 2, 1), f"{a}.{k}", fill=(220, 220, 220, 255))
        for r, (_label, sheet) in enumerate(rows):
            tile = Image.new("RGBA", size, bg)
            if r == 0 and has_m:
                tile.alpha_composite(mobile_frame(mob, mobile_sheet, a, k, size))
            elif r > 0 and has_a and sheet is not None:
                tile.alpha_composite(android_frame(rec, sheet, a, k, size))
            y = 14 + r * (H + 2)
            out.paste(tile, (x, y))
            if marks and (a, k) in marks and r > 0:
                d.rectangle([x, y, x + W - 1, y + H - 1], outline=(255, 190, 40, 255))
    return out


@dataclass
class JobPort:
    """One Android job sheet ``fldchr{android_model}_{palette}`` and the Mobile sheet that
    draws the same character in that job.

    Android keeps one sheet id per job and draws each party member into its own palette file
    (``_3`` Sarah, ``_5`` Alba... — new bodies, not recolours).  Mobile keeps two sheets per job
    (boot §6 b1 and b3, picked by ``MEMBER_STATUS`` +0x31, chara_set byte 173: the women use
    the second) with the palette = the member's palette (chara_set byte 190)."""
    job: int
    name: str
    palette: int
    character: str
    variant: int
    mobile_model: int
    android_model: int

    @property
    def stem(self) -> str:
        return f"fldchr{self.android_model}_{self.palette}"


def palette_members(chara_set: bytes, android: bool = True) -> Dict[int, Tuple[str, int]]:
    """palette -> (name, job-sheet variant) of the members that change jobs (job 1 at the start)."""
    from ..characters.parser import parse_chara_set_android, parse_chara_set_mobile
    recs = (parse_chara_set_android if android else parse_chara_set_mobile)(chara_set)
    out = {}
    for r in recs:
        if r and r.get("job") == 1 and r.get("f190") is not None and r["f190"] not in out:
            out[r["f190"]] = (r.get("name", ""), int(r.get("f173", 0)))
    return out


def job_ports(mobile_boot: bytes, android_boot: bytes, members: Dict[int, Tuple[str, int]],
              stems: Optional[set] = None) -> List[JobPort]:
    """Every Android job sheet (that exists in ``stems`` when given) with its Mobile source."""
    from ..jobs.parser import parse_jobs_android, parse_jobs_mobile
    mob = {j.get("id"): j.get("body", b"") for j in parse_jobs_mobile(mobile_boot)}
    out = []
    for j in parse_jobs_android(android_boot):
        ab, mb = j.get("body", b""), mob.get(j.get("id"), b"")
        if len(ab) < 5 or len(mb) < 5 or not ab[1]:
            continue
        for pal, (who, var) in sorted(members.items()):
            am = ab[1 + 2 * min(var, 1)]
            mm = mb[1 + 2 * min(var, 1)] or mb[1]
            if not am or not mm:
                continue
            jp = JobPort(j.get("id"), j.get("name", ""), pal, who, var, mm, am)
            if stems is None or jp.stem in stems:
                out.append(jp)
    return out
