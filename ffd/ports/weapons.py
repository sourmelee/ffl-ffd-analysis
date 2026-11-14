"""Mobile weapon art -> Android (``efcimg0_*`` + ``btlanm_sp`` bank 2 + the swing effects).

On both platforms a weapon swing is an effect layer that names a swing animation and borrows
the equipped weapon's picture:

* Mobile: ``class_16.method_637`` case 2 binds ``bip.dat`` group 0 picture ``item 275[11]``,
  palette ``275[12]``, to ``btlanm.dat`` bank 2 entry *e* when boot_data §13 lists the picture
  for *e* (:func:`ffd.mobile.effects.weapon_lookup`);
* Android: ``BattleClass::EffectPlay`` case 2 (c:77163) loads ``btlanm_sp`` bank 2 entry *e* and
  binds ``efcimg0_{item+0x4e}_{item+0x50}`` (``ReadWeaponImage``) when ``IsWeaponAnimeSetOK``
  (the same §13 table, byte for byte) agrees.  Nothing else reads ``efcimg0_*``: the only other
  bank-2 consumer is the weapon layer, and ``LoadBtlEffectImageData`` is never called.

So the port replaces, for every weapon at once:

1. every ``efcimg0_{e}_{v}`` texture with the Mobile picture *e* / palette *v* at 2x (nearest
   neighbour, power-of-two canvas).  Android drew eleven pictures of its own for fourteen
   items (``v`` past the Mobile palettes, e.g. Excalibur ``2_12``); those get the picture the
   same item shows on Mobile (read from both item tables), else the Mobile palette nearest in
   colour;
2. the nine ``btlanm_sp`` bank-2 swing animations with the Mobile ones (2x).  Each record holds
   first one static pose per Android animation (so an Android effect that is not converted
   still finds its animation ids), then the Mobile animations once per layer flip with the
   flip baked into the parts (the jar's flips are not rigid, ``ffd.ports.effects.flip_part``);
3. (option ``swings``) every Android effect with a weapon layer with its Mobile counterpart,
   the weapon layers converted to Android weapon layers over the new animations
   (:func:`ffd.ports.effects.convert_effect` with ``weapons=``).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from PIL import Image

from ..effects.archive import AnmRecord, EfcRecord, anm_record_end
from ..mobile import effects as ME
from . import effects as PE

WEAPON_BANK = 2                   # btlanm.dat / btlanm_sp bank of the swing animations
WEAPON_GROUP = 0                  # bip.dat group / efcimg group of the weapon pictures
FLIPS = tuple(range(8))
_STEM = re.compile(r"^efcimg0_(\d+)_(\d+)$")


@dataclass
class WeaponLayout:
    """Where the animations of one converted bank-2 record are."""
    entry: int
    compat: List[Tuple[int, int]]            # Android animation i -> Mobile (animation, flip)
    n_mobile: int                            # Mobile animations per flip block
    times: Dict[int, List[int]]              # Mobile animation -> Android start tick of each frame

    def anim_id(self, flip: int, anim: int) -> int:
        return len(self.compat) + (flip & 7) * self.n_mobile + anim

    @property
    def blocks(self) -> Dict[int, int]:
        return {f: len(self.compat) + f * self.n_mobile for f in FLIPS}


@dataclass
class WeaponTexture:
    stem: str
    image: Image.Image
    source: Tuple[int, int]                  # Mobile (picture, palette)
    how: str                                 # "palette", "item", "nearest"


@dataclass
class WeaponPortResult:
    layouts: Dict[int, WeaponLayout]
    textures: Dict[str, WeaponTexture]
    swings: List[tuple] = field(default_factory=list)      # (target, EffectPortResult | error text)
    notes: List[str] = field(default_factory=list)


# ------------------------------------------------------------------------- records
def _picture(btlanm: bytes, entry: int) -> Optional[ME.Picture]:
    b = ME._u32(btlanm, WEAPON_BANK << 2)
    n = ME._u32(btlanm, b) // 4 - 1
    if not 0 <= entry < n:
        return None
    a, nxt = ME._u32(btlanm, b + 4 * entry), ME._u32(btlanm, b + 4 * entry + 4)
    if nxt - a <= 0:
        return None
    pic = ME.Picture()
    pic.load(btlanm, b + a, source=(WEAPON_BANK, entry))
    return pic


def _box(x, y, w, h, attr):
    if attr & 4:
        w, h = h, w
    return x, y, x + w, y + h


def _union(a, b):
    return b if a is None else (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _iou(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def _aspect(a, b) -> float:
    """1 for boxes of the same shape, towards 0 the more they differ."""
    ra = (a[2] - a[0]) / max(1, a[3] - a[1])
    rb = (b[2] - b[0]) / max(1, b[3] - b[1])
    return min(ra, rb) / max(ra, rb) if ra > 0 and rb > 0 else 0.0


def compat_poses(pic: ME.Picture, android: Optional[AnmRecord]) -> List[Tuple[int, int]]:
    """For each animation of the Android record, the Mobile (animation, flip) whose first frame
    matches best: box overlap, the same part orientation, the same box shape, the same index."""
    if android is None:
        return []
    d = pic.data
    inv = {o: t for t, o in enumerate(PE.ORIENT)}
    sizes = []
    for s in range(pic.n_sprites):
        r = pic.o_spr + 1 + (s * 5 if pic.n_images > 1 else s << 2)
        sizes.append((d[r + 2], d[r + 3]))
    mob = []
    for a in range(pic.n_anims):
        pa = pic.o_anm + ME._s16(d, pic.o_anm + 1 + (a << 1))
        if d[pa] == 0:
            continue
        pf = pa + ME._s16(d, pa + 3)
        parts = [p for p in PE._parts(d, pf) if p[0] == 0 and p[1] < len(sizes)]
        if not parts:
            continue
        for f in FLIPS:
            box, attr0 = None, None
            for _k, spr, x, y, attr, _al in parts:
                w, h = sizes[spr]
                x2, y2, at2 = PE.flip_part(x, y, w, h, attr, f)
                box = _union(box, _box(PE.SCALE * x2, PE.SCALE * y2, PE.SCALE * w, PE.SCALE * h, at2))
                attr0 = at2 & 7 if attr0 is None else attr0
            mob.append((a, f, box, attr0))
    out = []
    for i, an in enumerate(android.anims):
        if an[0] < 1 or an[1] >= len(android.keys):
            out.append((0, 0))
            continue
        k = android.keys[an[1]]
        box, attr = None, None
        for p in android.parts[k[2]:k[2] + k[1]]:
            if 0 <= p[0] < len(android.sprites):
                sp = android.sprites[p[0]]
                at = inv.get(p[5], 0)
                box = _union(box, _box(p[1], p[2], sp[3], sp[4], at))
                attr = at if attr is None else attr
        if box is None or not mob:
            out.append((min(i, max(pic.n_anims - 1, 0)), 0))
            continue
        best = max(mob, key=lambda m: (_iou(box, m[2]) + (0.5 if m[3] == attr else 0.0) + 0.5 * _aspect(box, m[2])
                                       + (0.25 if m[0] == i else 0.0), -m[1], -m[0]))
        out.append((best[0], best[1]))
    return out


def weapon_record(btlanm: bytes, entry: int, android: Optional[AnmRecord],
                  notes: Optional[List[str]] = None) -> Tuple[AnmRecord, WeaponLayout]:
    """Mobile ``btlanm.dat`` bank-2 entry -> the Android swing record and its layout."""
    notes = [] if notes is None else notes
    pic = _picture(btlanm, entry)
    if pic is None:
        raise LookupError(f"btlanm.dat bank 2 has no entry {entry}")
    image = pic.ids[0] if pic.ids and pic.ids[0] >= 0 else entry
    binds = [(WEAPON_GROUP, image)] * max(1, pic.n_images)
    bank = PE.TextureBank(group=WEAPON_GROUP)          # weapon records have no fill parts
    rec, times = PE.anim_record(pic, binds, bank, notes, FLIPS)
    compat = compat_poses(pic, android)
    head = []
    for a, f in compat:
        block = rec.anims[f * pic.n_anims + a]
        head.append([1, block[1], 0, len(rec.loops)])     # a static pose: the first frame
    rec.anims = head + rec.anims
    rec.n_anims = len(rec.anims)
    return rec, WeaponLayout(entry, compat, pic.n_anims, times)


# ------------------------------------------------------------------------ textures
def item_pictures(mobile_boot: bytes, android_boot: bytes) -> Dict[Tuple[int, int], Counter]:
    """Android weapon picture (image, palette) -> Counter of the Mobile (image, palette) the
    same items show (item records: Mobile ``field_275[11]`` / ``[12]``, Android +0x4e / +0x50)."""
    from ..mobile import tables as T
    from ..items.parser import parse_items_android
    mt = T.parse_table(mobile_boot, "items")
    at = parse_items_android(android_boot)
    out: Dict[Tuple[int, int], Counter] = {}
    for i in range(min(len(mt), len(at))):
        if not mt[i] or not at[i]:
            continue
        body = at[i].get("body") or b""
        if len(body) < 45:
            continue
        a = (body[43], body[44])
        m = tuple(int(v) for v in mt[i]["field_275"][11:13])
        if a == (0, 0) and m == (0, 0):
            continue
        out.setdefault(a, Counter())[m] += 1
    return out


def _colours(im: Image.Image):
    """(distinct opaque colours, their pixel shares) of a picture."""
    import numpy as np
    a = np.asarray(im.convert("RGBA")).reshape(-1, 4)
    a = a[a[:, 3] > 128][:, :3].astype(float)
    if not len(a):
        return None
    c, n = np.unique(a, axis=0, return_counts=True)
    return c, n / n.sum()


def _chamfer(A, B) -> float:
    import numpy as np
    (ca, wa), (cb, wb) = A, B
    d = np.sqrt(((ca[:, None, :] - cb[None, :, :]) ** 2).sum(-1))
    return float((d.min(1) * wa).sum() + (d.min(0) * wb).sum())


def weapon_textures(bip: bytes, android_stems, mobile_boot: Optional[bytes] = None,
                    android_boot: Optional[bytes] = None,
                    android_image: Optional[Callable[[str], Optional[Image.Image]]] = None,
                    notes: Optional[List[str]] = None) -> Dict[str, WeaponTexture]:
    """New ``efcimg0_{e}_{v}`` textures for every such Android stem the Mobile pictures cover."""
    from ..mobile.images import bip_groups, entry_count, entry_image, variant_count
    notes = [] if notes is None else notes
    groups = bip_groups(bip)
    if not groups:
        raise LookupError("bip.dat has no picture groups")
    g = groups[WEAPON_GROUP]
    n_pics = entry_count(g)
    wanted: Dict[int, List[int]] = {}
    for st in android_stems:
        m = _STEM.match(st)
        if m:
            wanted.setdefault(int(m.group(1)), []).append(int(m.group(2)))
    items = item_pictures(mobile_boot, android_boot) if mobile_boot and android_boot else {}
    out: Dict[str, WeaponTexture] = {}
    cache: Dict[Tuple[int, int], Image.Image] = {}

    def mobile(e, v):
        if (e, v) not in cache:
            im = entry_image(g, ME.jar_entry(g, e), v)
            cache[(e, v)] = None if im is None else PE._texture(im)
        return cache[(e, v)]

    for e in sorted(wanted):
        if e >= n_pics:
            notes.append(f"efcimg0_{e}_*: no Mobile weapon picture {e}; left as it is")
            continue
        nv = max(1, variant_count(g, e))
        for v in sorted(wanted[e]):
            stem = f"efcimg0_{e}_{v}"
            if v < nv:
                src, how = (e, v), "palette"
            else:
                c = items.get((e, v))
                pick = None
                if c:
                    pick = next(((me, mv) for (me, mv), _n in c.most_common() if me == e and mv < nv), None)
                if pick is not None:
                    src, how = pick, "item"
                else:
                    src, how = (e, 0), "nearest"
                    if android_image is not None:
                        own = android_image(stem)
                        ref = _colours(own) if own is not None else None
                        if ref is not None:
                            best = None
                            for k in range(min(nv, 12)):
                                cand = android_image(f"efcimg0_{e}_{k}")
                                ck = _colours(cand) if cand is not None else None
                                if ck is not None:
                                    dk = _chamfer(ref, ck)
                                    if best is None or dk < best[0]:
                                        best = (dk, k)
                            if best is not None:
                                src = (e, best[1])
                notes.append(f"{stem}: Android-only picture; Mobile palette {src[1]} ({how})")
            im = mobile(*src)
            if im is None:
                notes.append(f"{stem}: Mobile picture {src[0]} palette {src[1]} is empty; left as it is")
                continue
            out[stem] = WeaponTexture(stem, im, src, how)
    return out


# --------------------------------------------------------------------------- port
def swing_targets(efc_raw: bytes) -> List[Tuple[int, int]]:
    """Android effects with a weapon layer (kind 3, source 2)."""
    from ..effects.archive import Archive
    arc = Archive(efc_raw)
    out = []
    for b in range(arc.bank_count()):
        for e in range(arc.entry_count(b)):
            try:
                buf, off = arc.record(b, e)
                r = EfcRecord.parse(buf, off)
            except Exception:
                continue
            if any(L[0] == 0 and L[1] in (2, 3) and L[2] == 2 for L in r.layers):
                out.append((b, e))
    return out


def port_weapons(porter: "PE.EffectPorter", files, android_stems, android_boot: Optional[bytes] = None,
                 android_image=None, *, animations=True) -> WeaponPortResult:
    """Replace the swing animations and weapon textures in ``porter`` (records first, so the
    effects converted afterwards can use :attr:`EffectPorter.weapons`)."""
    notes: List[str] = []
    btlanm = files.get("btlanm.dat")
    bip = files.get("bip.dat")
    if not bip:
        raise LookupError("The Mobile source lacks bip.dat for weapon pictures.")
    tex = weapon_textures(bip, android_stems, files.get("boot_data.dat"), android_boot, android_image, notes)
    porter.weapon_textures = {st: t.image for st, t in tex.items()}
    if not animations:
        return WeaponPortResult({}, tex, [], notes)
    if not btlanm:
        raise LookupError("The Mobile source lacks btlanm.dat for weapon animations.")
    layouts: Dict[int, WeaponLayout] = {}
    n_and = porter.anm.entry_count(WEAPON_BANK) if porter.anm.bank_count() > WEAPON_BANK else 0
    b = ME._u32(btlanm, WEAPON_BANK << 2)
    n_mob = ME._u32(btlanm, b) // 4 - 1
    for e in range(min(n_and, n_mob)):
        try:                                        # always the Android original (compat poses)
            android = AnmRecord.parse(porter.anm.raw, porter.anm.record_offset(WEAPON_BANK, e),
                                      anm_record_end(porter.anm, WEAPON_BANK, e))
        except Exception:
            android = None
        try:
            rec, lay = weapon_record(btlanm, e, android, notes)
        except LookupError as ex:
            notes.append(f"swing animation {e}: {ex}")
            continue
        porter.anm.replace(WEAPON_BANK, e, rec.build())
        layouts[e] = lay
    if n_and > n_mob:
        notes.append(f"btlanm_sp bank 2 entries {n_mob}..{n_and - 1} have no Mobile counterpart; left as they are")
    porter.weapons = layouts
    return WeaponPortResult(layouts, tex, [], notes)


def port_swings(porter: "PE.EffectPorter", files, slot_label: str, android_boot: Optional[bytes] = None,
                skip=(), keep=("events", "actors"), log=None) -> List[tuple]:
    """Convert every Android effect with a weapon layer from its Mobile counterpart (after
    :func:`port_weapons`).  ``skip`` = Android (bank, entry) left alone (e.g. effect items)."""
    pairs = {}
    if android_boot and files.get("boot_data.dat"):
        try:
            pairs = PE.effect_pairs(files["boot_data.dat"], android_boot)
        except Exception:
            pairs = {}
    out = []
    for tgt in swing_targets(porter.efc.raw):
        if tgt in skip:
            continue
        mb, me, mv = PE.mobile_source_for(pairs, *tgt)
        try:
            tr = PE.trace_effect(files, mb, me, mv)
            r = porter.port(tr, slot_label, tgt, keep=keep)
            out.append((tgt, r))
        except Exception as ex:                      # the Android effect stays (compat poses)
            out.append((tgt, f"{type(ex).__name__}: {ex}"))
        if log:
            log(tgt, out[-1][1])
    return out


# ------------------------------------------------------------------------ previews
def sample_items(mobile_boot: bytes, android_boot: bytes, entry: int) -> List[Tuple[int, Tuple[int, int]]]:
    """Items that swing with animation ``entry`` on both platforms: (item id, Android picture)."""
    from ..mobile import tables as T
    from ..items.parser import parse_items_android
    look = ME.weapon_lookup(mobile_boot)
    mt = T.parse_table(mobile_boot, "items")
    at = parse_items_android(android_boot)
    out = []
    for i in range(1, min(len(mt), len(at))):
        if not mt[i] or not at[i] or not look(i, entry):
            continue
        body = at[i].get("body") or b""
        if len(body) >= 45:
            out.append((i, (body[43], body[44])))
    return out


def preview_assets(plan, base):
    """The converted files of a :class:`ffd.ports.build.Plan` over the Android base."""
    return PE.OverlayAssets(plan.raw, PE.BaseAssets(base))


def swing_preview(files, base, result, converted_assets, item: Optional[int] = None, frames_max: int = 12,
                  android_boot: Optional[bytes] = None):
    """Mobile / converted / Android rows of one converted swing effect, the acting character
    holding ``item`` (default: the first item both platforms swing with it)."""
    tr0 = result.conversion.trace
    entries = sorted({L.entry for L in tr0.record.layers if L.type == 1 and L.kind == 2})
    android_boot = android_boot or base.file("boot_data.dat")
    pic = None
    if item is None and entries and files.get("boot_data.dat") and android_boot:
        cands = sample_items(files["boot_data.dat"], android_boot, entries[0])
        if cands:
            item, pic = cands[0]
    elif item is not None and android_boot:
        from ..items.parser import parse_items_android
        at = parse_items_android(android_boot)
        if 0 < item < len(at) and at[item]:
            pic = (at[item]["body"][43], at[item]["body"][44])
    tr = PE.trace_effect(files, tr0.bank, tr0.entry, tr0.variant, render=True,
                         weapon=item if item is not None else -1)
    step = max(1, tr.length // max(1, frames_max))
    return PE.preview(tr, converted_assets, result.target, len(result.conversion.kept_layers),
                      PE.BaseAssets(base), frames=range(0, tr.length, step), weapon=pic)


def texture_sheet(result: WeaponPortResult, android_image=None, scale: int = 2) -> Image.Image:
    """Every ported weapon picture under its Android original (one row per picture; a gold
    mark under pictures made for Android-only items)."""
    from PIL import ImageDraw
    rows: Dict[int, List[WeaponTexture]] = {}
    for t in result.textures.values():
        m = _STEM.match(t.stem)
        rows.setdefault(int(m.group(1)), []).append(t)
    cells = []
    for e in sorted(rows):
        row = []
        for t in sorted(rows[e], key=lambda t: int(_STEM.match(t.stem).group(2))):
            a = android_image(t.stem) if android_image else None
            row.append((t, a))
        cells.append(row)
    cw = max((max(t.image.width, a.width if a else 0) for row in cells for t, a in row), default=8) * scale + 6
    rh = [max(((a.height if a else 0) + t.image.height) * scale + 18 for t, a in row) for row in cells]
    ncol = max((len(r) for r in cells), default=1)
    sheet = Image.new("RGBA", (cw * ncol + 6, sum(rh) + 6), (44, 44, 56, 255))
    d = ImageDraw.Draw(sheet)
    y = 4
    for row, h in zip(cells, rh):
        for c, (t, a) in enumerate(row):
            x = 4 + c * cw
            d.text((x, y), t.stem[7:], fill=(220, 220, 220, 255))
            yy = y + 12
            if a is not None:
                sheet.alpha_composite(a.convert("RGBA").resize((a.width * scale, a.height * scale), Image.NEAREST), (x, yy))
                yy += a.height * scale + 2
            sheet.alpha_composite(t.image.resize((t.image.width * scale, t.image.height * scale), Image.NEAREST), (x, yy))
            if t.how != "palette":
                d.rectangle((x, y + h - 5, x + cw - 10, y + h - 4), fill=(230, 180, 40, 255))
        y += h
    return sheet
