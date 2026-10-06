"""Mobile battle effects -> Android effect data (``btlefc_sp`` + ``btlanm_sp`` + ``efcimg``).

The Android battle effects were made from the Mobile ones: the archives have the same banks,
an Android layer of kind 3 ``(a, b)`` is a Mobile animation layer ``(kind, entry)``, a kind-1
layer is a Mobile image layer, ``efcimg{g}_{e}_{v}`` is the HD redraw of Mobile ``bip.dat``
group *g* entry *e* palette *v* (group 3 = ``img_etc.dat``), and the shared effect ids of
magic, items and abilities are the same on both platforms (``docs/development/ports.md``).

A port therefore *replaces the drawing* of an Android effect with the Mobile one and keeps
everything the Android battle decides: when the effect plays, who it plays on, its sound and
damage timing (the event layers) and, by default, the layers that move the acting characters
and their weapons.

How a Mobile effect is converted (:func:`convert_effect`):

1. It is played by the jar-exact model (:mod:`ffd.mobile.effects`) with a party member and a
   monster at their usual Mobile places, and every layer's state is recorded per Mobile
   frame (:func:`trace_effect`).  Curves, wobbles, orbits, rectangle and alpha tweens, loops
   and the animation clocks are all resolved by the model, so the converted effect looks
   like the Mobile one frame for frame (15 fps: every Mobile frame lasts two Android ticks).
2. Each drawn Mobile layer becomes an Android layer: animations -> kind 3 over a new
   ``btlanm_sp`` record (bank 4), images -> kind 1, fills -> kind 5.  Channel 0 holds the
   content (fixed animation frames, so the Mobile clock is kept exactly), channel 1 the anchor
   (the base / target object or the screen, with the Mobile alignment), channel 2 the offset
   from that anchor, channel 4 the colour / alpha.  Layers are ordered by their Mobile
   priority.
3. Pictures are scaled 2x (nearest neighbour) into new textures ``efcimg2_{1000+}_0`` and the
   animations into new ``btlanm_sp`` records, so the Android originals that other effects use
   are never touched.

Weapon layers become Android weapon layers over the ported swing animations when the weapon
port is part of the conversion (``weapons=``, :mod:`.weapons`); otherwise the Android record's
own weapon layers stay.  What is not carried over: Mobile screen flashes and sounds (the
Android event layers do their own) and after-images of the actors.  Each conversion lists
what it dropped in its notes.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PIL import Image

from ..effects.archive import Archive, EfcRecord, AnmRecord
from ..mobile import effects as ME

SCALE = 2                     # Android pixels per Mobile pixel
TICKS = 2                     # Android ticks per Mobile frame (30 Hz vs 15 fps)
MOBILE_AREA = (240, 184)
ANDROID_VIEW = (640, 384)
CANON_BASE = (200, 120)       # Mobile party member, front row (class_16: x 200, y 70 + 25 i)
CANON_TARGET = (70, 100)      # a monster on the left
TEX_GROUP = 2
TEX_FIRST = 1000              # first new efcimg entry (retail group 2 ends at 154)
ANM_BANK = 4                  # btlanm_sp bank for converted animations
#: Mobile sprite attribute (bit 1 mirror x, 2 mirror y, 4 transpose) -> DrawImageEx orientation
#: (class_18.field_820 to DoJa flip modes, the stub's modes to the Android edge vectors)
ORIENT = (0, 1, 2, 3, 4, 7, 5, 6)
#: Mobile alignment mode (class_12.method_531: 0 centre, 1 -size/2, 2 +size/2) -> Android anchor alignment
ALIGN = {0: 1, 1: 0, 2: 2, 3: 1}


def android_point(p) -> Tuple[float, float]:
    """A Mobile battle-area point on the Android 640 x 384 view (centres matched, 2x)."""
    return (ANDROID_VIEW[0] / 2 + SCALE * (p[0] - MOBILE_AREA[0] / 2),
            ANDROID_VIEW[1] / 2 + SCALE * (p[1] - MOBILE_AREA[1] / 2))


# ------------------------------------------------------------------------------- trace
@dataclass
class LayerState:
    drawn: bool
    kind: int                  # picture kind (class_18.field_821)
    anim: int
    frame: int
    flip: int                  # bit 1 mirror x, 2 mirror y, 4 transpose (layer level)
    rect: Tuple[int, int, int, int]
    color: int
    alpha: int
    prio: int
    align: Tuple[int, int]
    pos: Tuple[int, int]
    slots: Optional[tuple]


@dataclass
class Trace:
    files: dict
    bank: int
    entry: int
    variant: int
    record: ME.EffectRecord
    engine: ME.Engine
    effect: ME.Effect
    images: ME.PackImages
    frames: List[List[Optional[LayerState]]] = field(default_factory=list)
    events: list = field(default_factory=list)
    base: Optional[ME.Obj] = None
    target: Optional[ME.Obj] = None
    base_start: Tuple[int, int] = (0, 0)
    target_start: Tuple[int, int] = (0, 0)
    actor_pos: list = field(default_factory=list)      # per frame ((base x, y), (target x, y))
    pictures: list = field(default_factory=list)       # per frame RGBA picture (render=True)

    @property
    def length(self) -> int:
        return len(self.frames)


def _snapshot(o: Optional[ME.Obj]) -> Optional[LayerState]:
    if o is None:
        return None
    p = o.pic
    drawn = (o.active and not o.flags & 128 and not p.flags & 32 and p.alpha > 0
             and (p.slots is not None or p.kind in (2, 3)) and p.kind != 3)
    flip = (1 if p.flags & 2 else 0) | (2 if p.flags & 4 else 0) | (4 if p.flags & 8 else 0)
    return LayerState(drawn, p.kind, p.anim, p.current_frame(), flip, (p.rx, p.ry, p.rw, p.rh),
                      p.color, p.alpha, p.prio, (p.align_x, p.align_y), (p.x + p.ox, p.y + p.oy),
                      tuple(p.slots) if p.slots is not None else None)


def trace_effect(files, bank: int, entry: int, variant: int = -1, monster: Optional[int] = None,
                 party: Tuple[int, int] = (0, 0), base_pos=CANON_BASE, target_pos=CANON_TARGET,
                 prio: int = 7, render: bool = False, weapon: int = -1) -> Trace:
    """Play Mobile effect (bank, entry) with a party member acting on a monster and record
    every layer per frame.  ``party`` = (chpk sheet, btlanm bank-0 animation set);
    ``render`` also keeps every frame as drawn by the Mobile model without the actors and the
    background flash (``Trace.pictures``, 240 x 184, transparent background); ``weapon`` is the
    acting character's weapon item (swing layers show its picture; -1: none — the layers are
    traced all the same).

    Some effects pose the acting character with animations its animation set lacks (the jar
    throws as well); those are traced with a plain, unanimated party member — the
    character's own layers are not converted anyway."""
    if party is not None:
        try:
            return _trace(files, bank, entry, variant, monster, party, base_pos, target_pos, prio, render, weapon)
        except IndexError:
            pass
    try:
        return _trace(files, bank, entry, variant, monster, None, base_pos, target_pos, prio, render, weapon)
    except IndexError:
        raise ME.EffectUnavailable(f"effect {bank}:{entry} reads animation data past its end in this chapter "
                                   f"(the handset throws too); port it from another chapter") from None


def _trace(files, bank, entry, variant, monster, party, base_pos, target_pos, prio, render, weapon=-1) -> Trace:
    efc, anm = files["btlefc.dat"], files["btlanm.dat"]
    eng = ME.Engine(efc, anm, weapon=ME.weapon_lookup(files["boot_data.dat"]) if "boot_data.dat" in files else None)
    imgs = ME.PackImages(files, eng)
    eng.exists = imgs.exists
    ene = files.get("ene.dat")
    if monster is None and ene:
        monster = next((e for e in range(ME._u32(ene, 0) // 4 - 1) if ME._has_entry(ene, e)), 0)
    msize = (32, 32)
    if ene and monster is not None:
        from ..mobile.images import entry_image
        im = entry_image(ene, ME.jar_entry(ene, monster), 0)
        if im is not None:
            msize = im.size
    base = None
    if party is not None:
        try:
            base = eng.party_actor(base_pos[0], base_pos[1], party[0], 0, party[1], 2)
        except (IndexError, struct.error):        # no btlanm bank 0 (synthetic data)
            eng.objects.pop()
    if base is None:
        base = eng.actor(base_pos[0], base_pos[1])
        base.pic.rw, base.pic.rh, base.pic.prio = 16, 24, 2
    tgt = eng.monster_actor(target_pos[0], target_pos[1], monster or 0, 0, msize)
    eng.step()
    ef = eng.start(bank, entry, base, tgt, variant, prio, weapon)
    if ef is None:
        raise LookupError(f"Mobile effect {bank}:{entry} is not in this chapter")
    ef.trace = []
    tr = Trace(files, bank, entry, variant, ef.rec, eng, ef, imgs, base=base, target=tgt,
               base_start=(base.pic.x, base.pic.y), target_start=(tgt.pic.x, tgt.pic.y))
    for _k in range(ef.rec.duration):
        eng.step()
        tr.frames.append([_snapshot(o) for o in ef.objs])
        tr.actor_pos.append(((base.pic.x, base.pic.y), (tgt.pic.x, tgt.pic.y)))
        if render:
            tr.pictures.append(mobile_picture(eng, imgs))
        if not ef.alive:
            break
    tr.events = list(ef.trace)
    return tr


_KEY = (255, 0, 255)


def mobile_picture(eng: ME.Engine, imgs: ME.PackImages) -> Image.Image:
    """The effect layers of the current frame (no actors, no flash) as an RGBA picture.  Drawn
    twice over two different backgrounds to recover coverage and colour (alpha blending)."""
    import numpy as np
    a = ME.render(eng, imgs, (0, 0, 0), as_canvas=True, actors=False, flash=False).px
    b = ME.render(eng, imgs, (255, 255, 255), as_canvas=True, actors=False, flash=False).px
    alpha = 255 - (b - a).max(axis=2)                    # c*a + d*(1-a): difference = 255*(1-a)
    alpha = np.clip(alpha, 0, 255)
    rgb = np.where(alpha[..., None] > 0, (a * 255) // np.maximum(alpha[..., None], 1), 0)
    out = np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


# -------------------------------------------------------------------------- textures
class TextureBank:
    """New ``efcimg`` textures (2x, power-of-two canvas) keyed by the Mobile picture."""

    def __init__(self, first: int = TEX_FIRST, group: int = TEX_GROUP, taken=()):
        self.group, self.next = group, first
        self.taken = set(taken)
        self.by_key: Dict[tuple, int] = {}
        self.images: Dict[int, Image.Image] = {}

    def _alloc(self) -> int:
        while self.next in self.taken:
            self.next += 1
        e = self.next
        self.next += 1
        return e

    def add(self, key: tuple, img: Image.Image) -> int:
        if key in self.by_key:
            return self.by_key[key]
        e = self._alloc()
        self.by_key[key] = e
        self.images[e] = img
        return e

    def picture(self, slot_label: str, images: ME.PackImages, ref: ME.ImageRef) -> Optional[int]:
        key = (slot_label, ref.pack, ref.entry, ref.palette)
        if key in self.by_key:
            return self.by_key[key]
        old = images.engine.slots.get(-1)
        images.engine.slots[-1] = ref
        try:
            im = images(-1)
        finally:
            if old is None:
                images.engine.slots.pop(-1, None)
            else:
                images.engine.slots[-1] = old
        if im is None:
            return None
        return self.add(key, _texture(im))

    def white(self, w: int, h: int) -> int:
        """A white texture at least w x h (fill parts are white sprites tinted by their colour)."""
        size = (_pow2(max(8, w)), _pow2(max(8, h)))
        cur = self.by_key.get(("white",))
        if cur is not None and self.images[cur].width >= size[0] and self.images[cur].height >= size[1]:
            return cur
        if cur is not None:
            size = (max(size[0], self.images[cur].width), max(size[1], self.images[cur].height))
            self.images[cur] = Image.new("RGBA", size, (255, 255, 255, 255))
            return cur
        return self.add(("white",), Image.new("RGBA", size, (255, 255, 255, 255)))

    def stem(self, e: int) -> str:
        return f"efcimg{self.group}_{e}_0"


def _pow2(n: int) -> int:
    p = 1
    while p < n:
        p <<= 1
    return p


def _texture(im: Image.Image) -> Image.Image:
    im = im.convert("RGBA")
    big = im.resize((im.width * SCALE, im.height * SCALE), Image.NEAREST)
    can = Image.new("RGBA", (_pow2(big.width), _pow2(big.height)), (0, 0, 0, 0))
    can.paste(big, (0, 0))
    return can


# ------------------------------------------------------------------------ animations
def _anim_timeline(data: bytes, o_anm: int, a: int) -> Tuple[int, List[int], int, int]:
    """(frame count, frame start times in Mobile frames, loop from, loop to) of animation a."""
    pa = o_anm + ME._s16(data, o_anm + 1 + (a << 1))
    n = data[pa]
    t, starts = 0, []
    for f in range(n):
        starts.append(t)
        t += data[pa + ME._s16(data, pa + 3 + (f << 1))]
    starts.append(t)
    return n, starts, data[pa + 1], data[pa + 2]


def flip_part(x: int, y: int, w: int, h: int, attr: int, flip: int) -> Tuple[int, int, int]:
    """A part as ``class_18.method_841`` draws it under the layer flips (bit 1 mirror x, 2 mirror
    y, 4 transpose): the jar moves the part and *toggles* its attribute bits, which is not a
    rigid transform once flips combine, so converted animations carry the result per flip."""
    if flip & 1:
        x = -x
        if attr & 4:
            x -= h
            attr ^= 2
        else:
            x -= w
            attr ^= 1
    if flip & 2:
        y = -y
        if attr & 4:
            y -= w
            attr ^= 1
        else:
            y -= h
            attr ^= 2
    if flip & 4:
        t = x
        x = y
        y = -t - h if attr & 4 else -t - w
        attr ^= 4
    return x, y, attr


def _parts(d: bytes, pf: int):
    """(kind, sprite or (w, h, rgb), x, y, attr, alpha) of one class_18 frame."""
    q = pf + 2
    for _ in range(d[pf + 1]):
        fl = d[q]
        q += 1
        kind = fl & 3
        if kind == 0:
            spr = d[q]
            q += 1
            if fl & 8:
                x = ME._s8(d[q]) << 3; q += 1
            elif fl & 128:
                x = ME._s8(d[q]); q += 1
            else:
                x = ME._s16(d, q); q += 2
            if fl & 4:
                y = ME._s8(d[q]) << 3; q += 1
            elif fl & 64:
                y = ME._s8(d[q]); q += 1
            else:
                y = ME._s16(d, q); q += 2
            attr, alpha = 0, 255
            if fl & 32:
                attr = d[q]; q += 1
            if fl & 16:
                alpha = d[q]; q += 1
            yield 0, spr, x, y, attr, alpha
        elif kind == 1:
            x, y = ME._s16(d, q), ME._s16(d, q + 2)
            yield 1, (d[q + 4], d[q + 5], (d[q + 6], d[q + 7], d[q + 8])), x, y, 0, 255
            q += 9


def anim_record(pic: ME.Picture, bindings: List[Tuple[int, int]], textures: TextureBank,
                notes: List[str], flips=(0,)) -> Tuple[AnmRecord, Dict[int, List[int]]]:
    """A Mobile ``class_18`` animation as an Android ``btlanm_sp`` record.

    The record holds one block of animations per layer flip in ``flips`` (animation
    ``block * n_anims + a``), each with the flip baked into its parts (:func:`flip_part`), so
    the Android layers draw unflipped.  Returns the record and, per animation, the Android
    start time of each Mobile frame (for fixed-frame keys)."""
    d = pic.data
    # images without a picture (None) are dropped: the jar skips their parts (slot < 0)
    remap = {}
    for k, b in enumerate(bindings):
        if b is not None:
            remap[k] = len(remap)
    rec = AnmRecord(n_anims=pic.n_anims * len(flips), bindings=[b for b in bindings if b is not None])
    multi = pic.n_images > 1
    sizes = []
    drawn = []
    for s in range(pic.n_sprites):
        r = pic.o_spr + 1 + (s * 5 if multi else s << 2)
        slot = d[r + 4] if multi else 0
        rec.sprites.append([remap.get(slot, -1), d[r] * SCALE, d[r + 1] * SCALE, d[r + 2] * SCALE, d[r + 3] * SCALE])
        sizes.append((d[r + 2], d[r + 3]))
        drawn.append(slot in remap)
    fills: Dict[Tuple[int, int], int] = {}
    times: Dict[int, List[int]] = {}
    for flip in flips:
        for a in range(pic.n_anims):
            n, starts, _lf, _lt = _anim_timeline(d, pic.o_anm, a)
            times[a] = [TICKS * t for t in starts]
            first_key = len(rec.keys)
            # no loops: effect layers show fixed frames (the Mobile clock, loops included, is
            # resolved by the trace) and an Android time loop would fold a forced frame back
            pa = pic.o_anm + ME._s16(d, pic.o_anm + 1 + (a << 1))
            for f in range(n):
                pf = pa + ME._s16(d, pa + 3 + (f << 1))
                first_part = len(rec.parts)
                for kind, what, x, y, attr, alpha in _parts(d, pf):
                    if kind == 0:
                        if what >= len(sizes) or not drawn[what]:
                            continue
                        w, h = sizes[what]
                        x, y, attr = flip_part(x, y, w, h, attr, flip)
                        if attr > 7:
                            notes.append(f"animation part attribute {attr} (the jar cannot draw it) uses {attr & 7}")
                        rec.parts.append([what, x * SCALE, y * SCALE, 1, 1, ORIENT[attr & 7],
                                          bytes((alpha, 255, 255, 255)), 0.0])
                    else:
                        w, h, rgb = what
                        x, y, attr = flip_part(x, y, w, h, 0, flip)
                        if attr & 4:
                            w, h = h, w
                        key = (w, h)
                        if key not in fills:
                            fills[key] = len(rec.sprites)
                            rec.sprites.append([None, 0, 0, w * SCALE, h * SCALE])
                        rec.parts.append([fills[key], x * SCALE, y * SCALE, 1, 1, 0,
                                          bytes((255, rgb[2], rgb[1], rgb[0])), 0.0])
                rec.keys.append([TICKS * d[pf], len(rec.parts) - first_part, first_part])
            rec.anims.append([n, first_key, 0, len(rec.loops)])
    if fills:
        mw = max(w for w, _h in fills) * SCALE
        mh = max(h for _w, h in fills) * SCALE
        widx = len(rec.bindings)
        rec.bindings.append((textures.group, textures.white(mw, mh)))
        for sp in rec.sprites:
            if sp[0] is None:
                sp[0] = widx
    return rec, times


# --------------------------------------------------------------------------- record
def _f32s(*v) -> bytes:
    return struct.pack(f"<{len(v)}f", *v)


@dataclass
class _Track:
    keys: List[Tuple[int, int, bytes]] = field(default_factory=list)   # (frame, interpolation, value)


@dataclass
class EffectConversion:
    record: EfcRecord
    anims: List[Tuple[int, AnmRecord]]                    # (local id, record) to append to bank ANM_BANK
    layer_anims: Dict[int, int]                           # Android layer index -> local anim id
    notes: List[str]
    trace: Trace
    kept_layers: List[int]                                # Android layers carried over
    mobile_layers: Dict[int, int]                         # Android layer index -> Mobile layer


def _anchor(src: int, ha: int, va: int, lf: int) -> bytes:
    """Mobile anchor (class_12.method_539 source + alignment) -> Android anchor bytes."""
    if src == 0:
        return bytes((0, 1, 0, 1))
    follow = bool(lf & 2)
    if src == 1:
        code = 1 if follow else 3
    else:
        code = 2 if follow else 4
    return bytes((code, ALIGN[ha], code, ALIGN[va]))


def _anchor_point(tr: Trace, src: int, ha: int, va: int, lf: int, k: int) -> Tuple[float, float]:
    """Where the Android anchor sits, in Mobile coordinates (for the residual offset)."""
    if src == 0:
        return MOBILE_AREA[0] / 2, MOBILE_AREA[1] / 2
    o = tr.base if src == 1 else tr.target
    if lf & 2:          # follow: the object's current position at frame k
        x, y = tr.actor_pos[min(k, len(tr.actor_pos) - 1)][src - 1]
    else:
        x, y = tr.base_start if src == 1 else tr.target_start
    return x + ME._half(ha, o.pic.rw), y + ME._half(va, o.pic.rh)


def convert_effect(tr: Trace, android: Optional[EfcRecord], textures: TextureBank, slot_label: str,
                   keep: Tuple[str, ...] = ("events", "actors", "weapons"), keep_variants="auto",
                   smooth: bool = False, weapons: Optional[dict] = None) -> EffectConversion:
    """Build the Android record for a traced Mobile effect (see the module docstring).

    ``android`` is the record being replaced (its event / actor / weapon layers are kept per
    ``keep``); ``keep_variants`` keeps its variant colour transforms (``"auto"``: only when no
    Mobile palette is baked in); ``smooth`` interpolates offsets between Mobile frames instead
    of stepping.  ``weapons`` (``{bank-2 entry: ffd.ports.weapons.WeaponLayout}``, when the
    Mobile swing animations are ported too) converts the Mobile weapon layers into Android
    weapon layers over those animations; the Android weapon layers are then dropped."""
    if keep_variants in ("auto", None):
        keep_variants = tr.variant < 0
    notes: List[str] = []
    eng, ef = tr.engine, tr.effect
    rec = EfcRecord(duration=TICKS * tr.record.duration)
    kept: List[int] = []
    if android is not None:
        rec.duration = max(rec.duration, android.duration)
        rec.values = dict(android.values)
        rec.variants = android.variants if keep_variants else b"\0\0\0\0"
        bound = {0: False, 1: False}
        for li, L in enumerate(android.layers):
            t, kind, a = L[0], L[1], L[2]
            take = False
            if t != 0:
                take = "events" in keep
            elif kind in (2, 3) and a in (0, 1) and not bound[a]:
                bound[a] = True
                take = "actors" in keep
            elif kind in (2, 3) and a == 2:
                take = "weapons" in keep and not weapons
            if take:
                kept.append(li)
                nl = list(L)
                nl[5] = len(rec.tracks)
                for t_ in android.layer_tracks(li):
                    nt = list(t_)
                    nt[2] = len(rec.keys)
                    rec.keys += [list(k) for k in android.track_keys(t_)]
                    nt[4] = len(rec.loops)
                    rec.loops += [list(x) for x in android.track_loops(t_)]
                    rec.tracks.append(nt)
                rec.layers.append(nl)
    # Mobile layers, ordered by priority (class_0 buckets) then layer order
    order = []
    for li, o in enumerate(ef.objs):
        if o is None:
            continue
        L = tr.record.layers[li]
        if L.type == 1 and L.kind in (0, 1):
            if not o.clone:
                continue                     # the acting character / target itself
            notes.append(f"layer {li}: after-image of the {'base' if L.kind == 0 else 'target'} not converted")
            continue
        if L.type == 1 and L.kind == 2 and not (weapons and L.entry in weapons):
            notes.append(f"layer {li}: weapon swing left to the Android weapon layer")
            continue
        if L.type == 3:
            continue
        states = [fr[li] for fr in tr.frames]
        if not any(s is not None and s.drawn for s in states):
            continue
        prio = next(s.prio for s in states if s is not None and s.drawn)
        order.append((prio, li))
    order.sort()
    anims: List[Tuple[int, AnmRecord]] = []
    layer_anims: Dict[int, int] = {}
    mobile_layers: Dict[int, int] = {}
    # pass 1: which animation record (source + pictures) each animation layer needs, and
    # which layer flips it is drawn with
    akeys: Dict[int, tuple] = {}
    abinds: Dict[tuple, list] = {}
    aflips: Dict[tuple, set] = {}
    apics: Dict[tuple, ME.Picture] = {}
    for _prio, li in order:
        L = tr.record.layers[li]
        if L.type != 1 or L.kind == 2:            # weapon layers use the ported swing records
            continue
        pic = ef.objs[li].pic
        binds, refs = [], []
        for k in range(pic.n_images):
            sl = pic.slots[k] if pic.slots and k < len(pic.slots) else -1
            ref = eng.slots.get(sl) if sl is not None and sl >= 0 else None
            refs.append(ref)
            e = textures.picture(slot_label, tr.images, ref) if ref else None
            binds.append((textures.group, e) if e is not None else None)
            if ref is not None and e is None:
                notes.append(f"layer {li}: picture {ref.pack} #{ref.entry} is missing in {slot_label}")
        key = (pic.source, tuple((r.pack, r.entry, r.palette) if r else None for r in refs))
        akeys[li] = key
        abinds[key] = binds
        apics[key] = pic
        aflips.setdefault(key, set()).update(st.flip for st in (fr[li] for fr in tr.frames)
                                             if st is not None and st.drawn)
    # pass 2: the records (one block of animations per flip)
    blocks: Dict[tuple, Dict[int, int]] = {}
    atimes: Dict[tuple, dict] = {}
    alocal: Dict[tuple, int] = {}
    for key, pic in apics.items():
        flips = sorted(aflips[key]) or [0]
        arec, times = anim_record(pic, abinds[key], textures, notes, flips)
        alocal[key] = len(anims)
        anims.append((len(anims), arec))
        blocks[key] = {f: i * pic.n_anims for i, f in enumerate(flips)}
        atimes[key] = times
    # pass 3: the layers
    for _prio, li in order:
        L = tr.record.layers[li]
        o = ef.objs[li]
        states = [fr[li] for fr in tr.frames]
        pic = o.pic
        times = block = None
        if L.type == 1 and L.kind == 2:
            lay = weapons[L.entry]
            times, block = lay.times, lay.blocks
            kind, a, b = 3, 2, L.entry                 # the equipped weapon's picture (ReadWeaponImage)
        elif L.type == 1:
            key = akeys[li]
            times, block = atimes[key], blocks[key]
            kind, a, b = 3, ANM_BANK, alocal[key]     # b is fixed when the record is appended
        elif L.type == 0:
            ref = eng.slots.get(pic.slots[0]) if pic.slots else None
            e = textures.picture(slot_label, tr.images, ref) if ref else None
            if e is None:
                notes.append(f"layer {li}: image layer without a picture")
                continue
            kind, a, b = 1, textures.group, e
        else:
            kind, a, b = 5, 0, 0
        ai = len(rec.layers)
        mobile_layers[ai] = li
        if kind == 3 and a == ANM_BANK:
            layer_anims[ai] = b
        tracks = [_Track() for _ in range(5)]
        _content_track(tracks[0], kind, states, times, block)
        _position_tracks(tracks[1], tracks[2], tr, li, states, kind, smooth)
        _colour_track(tracks[4], kind, states)
        first = len(rec.tracks)
        for ch, t in enumerate(tracks):
            sec = {0: _content_section(kind), 1: 13, 2: 14, 3: 15, 4: 18}[ch]
            fk = len(rec.keys)
            for fr, ip, val in t.keys:
                rec.keys.append([fr, ip, rec.add_value(sec, val)])
            rec.tracks.append([ch, len(t.keys), fk, 0, len(rec.loops)])
        rec.layers.append([0, kind, a, b, len(tracks), first, 0, 0])
    if any(e[0] == "motion" and e[6] & 14 for e in tr.events):
        notes.append("curved / wobbling / orbiting paths are sampled per Mobile frame")
    return EffectConversion(rec, anims, layer_anims, sorted(set(notes)), tr, kept, mobile_layers)


def _content_section(kind: int) -> int:
    return {1: 6, 3: 8, 5: 10}[kind]


def _content_value(kind: int, s: Optional[LayerState], times, block=None) -> bytes:
    vis = 1 if (s is not None and s.drawn) else 0
    if kind == 3:
        if s is None or not vis:
            return struct.pack("<ihhhhf", 0, 1, 0, 0, 0, 1.0)
        ts = times.get(s.anim, [0]) if times else [0]
        start = ts[min(s.frame, len(ts) - 1)] if ts else 0
        anim = (block or {}).get(s.flip, 0) + s.anim
        return struct.pack("<ihhhhf", vis, 1, anim, start, 0, 1.0)
    if kind == 1:
        if s is None:
            return struct.pack("<i4fi", 0, 0, 0, 0, 0, 0)
        rx, ry, rw, rh = s.rect
        vis = vis if rw > 0 and rh > 0 else 0
        return struct.pack("<i4fi", vis, rx * SCALE, ry * SCALE, rw * SCALE, rh * SCALE, ORIENT[s.flip & 7])
    if s is None:
        return struct.pack("<ii3f", 0, 1, 0, 0, 0)
    rw, rh = s.rect[2], s.rect[3]
    return struct.pack("<ii3f", vis if rw > 0 and rh > 0 else 0, 1, rw * SCALE, rh * SCALE, 0.0)


def _content_track(t: _Track, kind: int, states, times, block=None) -> None:
    last = None
    for k, s in enumerate(states):
        v = _content_value(kind, s, times, block)
        if v != last:
            t.keys.append((TICKS * k, 0, v))
            last = v
    if not t.keys:
        t.keys.append((0, 0, _content_value(kind, None, times, block)))


def _align_shift(s: LayerState, kind: int) -> Tuple[float, float]:
    """Mobile draws images / fills from an aligned corner; Android draws them centred."""
    if kind == 3:
        return 0.0, 0.0
    w, h = s.rect[2], s.rect[3]
    ax, ay = s.align
    dx = w / 2 if ax & 1 else (-w / 2 if ax & 4 else 0.0)
    dy = h / 2 if ay & 1 else (-h / 2 if ay & 4 else 0.0)
    if ax & 2:
        dx = (w / 2) - (w >> 1)
    if ay & 2:
        dy = (h / 2) - (h >> 1)
    return dx, dy


def _position_tracks(t1: _Track, t2: _Track, tr: Trace, li: int, states, kind: int, smooth: bool) -> None:
    motions = [e for e in tr.events if e[0] == "motion" and e[2] == li]
    # anchor keys: one per Mobile motion key, linear while the layer moves to the next one;
    # before its first motion key a layer sits where class_16.method_634 put it (off screen)
    segs = []
    if not motions or motions[0][1] > 0:
        segs.append((0, 0, 0, 0, 0, False))
        t1.keys.append((0, 0, _anchor(0, 0, 0, 0)))
    for i, (_t, k, _li, m, x, y, fl, lf, n) in enumerate(motions):
        src, ha, va = m & 3, (m >> 4) & 3, (m >> 6) & 3
        lf = (lf & ~3) | ((m >> 2) & 3)
        moving = bool(fl & 17) and n is not None and i + 1 < len(motions)
        segs.append((k, src, ha, va, lf, moving))
        t1.keys.append((TICKS * k, 1 if moving else 0, _anchor(src, ha, va, lf)))
    last = None
    for k, s in enumerate(states):
        if s is None:
            continue
        si = max((i for i, sg in enumerate(segs) if sg[0] <= k), default=None)
        if si is None:
            continue
        k0, src, ha, va, lf, moving = segs[si]
        ax, ay = _anchor_point(tr, src, ha, va, lf, k)
        if moving:
            k1, src1, ha1, va1, lf1, _m = segs[si + 1]
            bx, by = _anchor_point(tr, src1, ha1, va1, lf1, k)
            w = (k - k0) / (k1 - k0) if k1 > k0 else 0.0
            ax, ay = ax + (bx - ax) * w, ay + (by - ay) * w
        sx, sy = _align_shift(s, kind)
        v = _f32s((s.pos[0] + sx - ax) * SCALE, (s.pos[1] + sy - ay) * SCALE, 0.0)
        if v != last:
            t2.keys.append((TICKS * k, 1 if smooth else 0, v))
            last = v


def _colour_track(t: _Track, kind: int, states) -> None:
    last = None
    for k, s in enumerate(states):
        if s is None:
            continue
        a = s.alpha / 255.0
        if kind == 5:
            c = s.color
            v = _f32s(((c >> 24) & 255) / 255.0, ((c >> 16) & 255) / 255.0, ((c >> 8) & 255) / 255.0, a)
        else:
            v = _f32s(1.0, 1.0, 1.0, a)
        if v != last:
            t.keys.append((TICKS * k, 0, v))
            last = v


# ------------------------------------------------------------------------- apply
@dataclass
class EffectPortResult:
    target: Tuple[int, int]
    conversion: EffectConversion
    anim_entries: Dict[int, int]          # local anim id -> btlanm_sp entry in bank ANM_BANK


class EffectPorter:
    """Applies effect conversions to copies of the Android archives and collects textures."""

    def __init__(self, efc_raw: bytes, anm_raw: bytes, taken_textures=()):
        self.efc = Archive(efc_raw)
        self.anm = Archive(anm_raw)
        self.textures = TextureBank(taken=taken_textures)
        self.results: List[EffectPortResult] = []
        self._anm_ids: Dict[bytes, int] = {}         # identical converted records are shared
        self.weapons: Optional[dict] = None          # bank-2 entry -> WeaponLayout (ffd.ports.weapons)
        self.weapon_textures: Dict[str, Image.Image] = {}

    def android_record(self, bank: int, entry: int) -> Optional[EfcRecord]:
        if not (0 <= bank < self.efc.bank_count() and 0 <= entry < self.efc.entry_count(bank)):
            return None
        buf, off = self.efc.record(bank, entry)
        return EfcRecord.parse(buf, off)

    def port(self, tr: Trace, slot_label: str, target: Tuple[int, int], **kw) -> EffectPortResult:
        bank, entry = target
        android = self.android_record(bank, entry)
        kw.setdefault("weapons", self.weapons)
        conv = convert_effect(tr, android, self.textures, slot_label, **kw)
        ids = {}
        for local, arec in conv.anims:
            data = arec.build()
            if data not in self._anm_ids:
                self._anm_ids[data] = self.anm.append(ANM_BANK, data)
            ids[local] = self._anm_ids[data]
        for ai, local in conv.layer_anims.items():
            conv.record.layers[ai][3] = ids[local]
        data = conv.record.build()
        if android is not None:
            self.efc.replace(bank, entry, data)
        else:
            while self.efc.entry_count(bank) < entry:
                self.efc.append(bank, EfcRecord(duration=1).build())
            self.efc.append(bank, data)
        res = EffectPortResult(target, conv, ids)
        self.results.append(res)
        return res

    def files(self) -> Dict[str, object]:
        """name -> bytes (archives) or PIL image (textures, by stem)."""
        out: Dict[str, object] = {"btlefc_sp.dat": self.efc.to_bytes(), "btlanm_sp.dat": self.anm.to_bytes()}
        for e, im in self.textures.images.items():
            out[self.textures.stem(e)] = im
        out.update(self.weapon_textures)
        return out


# ---------------------------------------------------------------------- verification
class OverlayAssets:
    """An ``ffd.services.assets.AssetSource`` look-alike: converted files over a base source."""

    def __init__(self, files: Dict[str, object], base=None):
        self.files, self.base = files, base
        self._cache = {}

    def get(self, name: str) -> Optional[bytes]:
        v = self.files.get(name)
        if isinstance(v, (bytes, bytearray)):
            return bytes(v)
        return self.base.get(name) if self.base is not None else None

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def image(self, stem: str):
        v = self.files.get(stem)
        if isinstance(v, Image.Image):
            return v.convert("RGBA")
        for ext in (".dat", ".png"):
            b = self.files.get(stem + ext)
            if isinstance(b, (bytes, bytearray)):
                if stem not in self._cache:
                    from ..services.assets import decode_image_bytes
                    self._cache[stem] = decode_image_bytes(bytes(b))
                return self._cache[stem]
        return self.base.image(stem) if self.base is not None else None

    def describe(self) -> str:
        return "converted effects"


def android_frames(assets, bank: int, entry: int, ticks, tr: Trace, bg=(0.0, 0.0, 0.0), hide=frozenset(),
                   weapon: Optional[Tuple[int, int]] = None):
    """Render ticks of an Android record with FFOracle's Android effect model, the base and
    target objects placed where the traced Mobile actors stand (``android_point``);
    ``weapon`` = the (picture, palette) the weapon layers show (``ReadWeaponImage``)."""
    from ..effects import keyframe as K
    from ..services.effects import EffectSession

    class _S(EffectSession):
        def _view(self, frame: int = 0):
            # the objects stand where the Mobile actors stand at that frame (so layers that
            # follow a moving actor are compared against the same spot); start positions are
            # the captured ones (anchors 3 / 4)
            k = min(max(frame, 0) // TICKS, len(tr.actor_pos) - 1) if tr.actor_pos else -1
            bp, tp = (tr.actor_pos[k] if k >= 0 else (tr.base_start, tr.target_start))
            b, t = android_point(bp), android_point(tp)
            b0, t0 = android_point(tr.base_start), android_point(tr.target_start)
            bs = (tr.base.pic.rw * SCALE, tr.base.pic.rh * SCALE)
            ts = (tr.target.pic.rw * SCALE, tr.target.pic.rh * SCALE)
            return K.View(self.w, self.h, K.ObjView(b[0], b[1], *bs), K.ObjView(t[0], t[1], *ts),
                          b0, t0, False, self.sine)

        def _advance_to(self, n: int):
            if n < self._frame:
                self.reset()
            while self._frame < n:
                self._frame += 1
                K.set_view_param(self.data, self._kps, self._frame, self._view(self._frame))

    s = _S(assets)
    s.bg = bg
    s.weapon = weapon
    s.load(bank, entry)
    s.base_pos, s.target_pos = list(android_point(tr.base_start)), list(android_point(tr.target_start))
    return [s.render(n, hide=set(hide)).image for n in ticks]


def compare(tr: Trace, assets, bank: int, entry: int, threshold: int = 48, hide=frozenset(), save=None,
            weapon: Optional[Tuple[int, int]] = None):
    """Per Mobile frame k: the Mobile picture (2x, centred on 640 x 384) against the Android
    model at tick 2k.  Returns [(k, IoU of the drawn pixels, share of drawn pixels whose
    colour differs by more than ``threshold``)].  ``tr`` must be traced with ``render=True``."""
    import numpy as np
    if not tr.pictures:
        raise ValueError("trace the effect with render=True first")
    out = []
    ox = ANDROID_VIEW[0] // 2 - SCALE * MOBILE_AREA[0] // 2
    oy = ANDROID_VIEW[1] // 2 - SCALE * MOBILE_AREA[1] // 2
    frames = android_frames(assets, bank, entry, [TICKS * k for k in range(len(tr.pictures))], tr, hide=hide,
                            weapon=weapon)
    for k, (mp, ap) in enumerate(zip(tr.pictures, frames)):
        big = mp.resize((mp.width * SCALE, mp.height * SCALE), Image.NEAREST)
        can = Image.new("RGBA", ANDROID_VIEW, (0, 0, 0, 0))
        can.paste(big, (ox, oy))
        m = np.asarray(can).astype(int)
        mob = (m[..., :3] * m[..., 3:4]) // 255
        mm = mob.max(axis=2) > 8                   # both masks: brightness over black
        a = np.asarray(ap.convert("RGB")).astype(int)
        am = a.max(axis=2) > 8
        inside = np.zeros(am.shape, bool)            # Mobile shows only its battle area
        inside[oy:oy + SCALE * MOBILE_AREA[1], ox:ox + SCALE * MOBILE_AREA[0]] = True
        am &= inside
        union = mm | am
        if not union.any():
            out.append((k, 1.0, 0.0))
            continue
        iou = float((mm & am).sum()) / float(union.sum())
        diff = np.abs(mob - a).max(axis=2) > threshold
        out.append((k, iou, float((diff & union).sum()) / float(union.sum())))
        if save is not None:
            w = Image.new("RGB", (ANDROID_VIEW[0] * 2, ANDROID_VIEW[1]))
            w.paste(Image.fromarray(np.clip(mob, 0, 255).astype(np.uint8), "RGB"), (0, 0))
            w.paste(ap.convert("RGB"), (ANDROID_VIEW[0], 0))
            w.save(f"{save}_{k:03d}.png")
    return out


class BaseAssets:
    """``AssetSource`` look-alike over an :class:`ffd.ports.android.AndroidBase`."""

    def __init__(self, base):
        self.base = base

    def get(self, name: str) -> Optional[bytes]:
        return self.base.file(name)

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def image(self, stem: str):
        return self.base.original_image(stem)

    def describe(self) -> str:
        return "Android base"


def mobile_frame(pic: Image.Image, bg=(0, 0, 0)) -> Image.Image:
    """A traced Mobile picture (240 x 184 RGBA) at 2x, centred on the 640 x 384 Android view."""
    can = Image.new("RGB", ANDROID_VIEW, bg)
    big = pic.resize((pic.width * SCALE, pic.height * SCALE), Image.NEAREST)
    can.paste(big, (ANDROID_VIEW[0] // 2 - big.width // 2, ANDROID_VIEW[1] // 2 - big.height // 2), big)
    return can


def _mark_actors(im: Image.Image, tr: Trace) -> Image.Image:
    """Dim outlines where the base (party member) and target (monster) stand."""
    from PIL import ImageDraw
    im = im.convert("RGB")
    d = ImageDraw.Draw(im)
    for o, pos, col in ((tr.base, tr.base_start, (70, 110, 160)), (tr.target, tr.target_start, (160, 90, 70))):
        x, y = android_point(pos)
        w, h = o.pic.rw * SCALE, o.pic.rh * SCALE
        d.rectangle((x - w / 2, y - h / 2, x + w / 2 - 1, y + h / 2 - 1), outline=col)
    return im


def preview(tr: Trace, converted_assets, target: Tuple[int, int], kept: int, original_assets=None,
            frames=None, bg=(0, 0, 0), marks: bool = True, weapon: Optional[Tuple[int, int]] = None,
            original_weapon: Optional[Tuple[int, int]] = None):
    """Rows of frames for a converted effect: Mobile (2x), the converted record and the Android
    original, both rendered by FFOracle's Android effect model (the kept Android layers are
    left out of the converted row; actors are not drawn).  ``tr`` must be traced with
    ``render=True``.  Returns ``{"mobile": [...], "converted": [...], "android": [...]}``."""
    frames = list(range(tr.length)) if frames is None else list(frames)
    out = {"mobile": [mobile_frame(tr.pictures[k], bg) for k in frames if k < len(tr.pictures)]}
    fbg = tuple(c / 255.0 for c in bg)
    out["converted"] = android_frames(converted_assets, target[0], target[1], [TICKS * k for k in frames], tr,
                                      bg=fbg, hide=set(range(kept)), weapon=weapon)
    out["android"] = []
    if original_assets is not None:
        try:
            out["android"] = android_frames(original_assets, target[0], target[1], [TICKS * k for k in frames], tr,
                                            bg=fbg, weapon=original_weapon or weapon)
        except Exception:
            out["android"] = []
    if marks:
        for k in out:
            out[k] = [_mark_actors(im, tr) for im in out[k]]
    return out


def contact_sheet(rows: Dict[str, list], scale: float = 0.5, labels=True) -> Image.Image:
    """The rows of :func:`preview` as one picture (frames left to right)."""
    keys = [k for k in ("mobile", "converted", "android") if rows.get(k)]
    if not keys:
        return Image.new("RGB", (64, 32))
    w = int(ANDROID_VIEW[0] * scale)
    h = int(ANDROID_VIEW[1] * scale)
    n = max(len(rows[k]) for k in keys)
    sheet = Image.new("RGB", (w * n + 2 * (n - 1), (h + 2) * len(keys)), (40, 40, 48))
    for r, k in enumerate(keys):
        for i, im in enumerate(rows[k]):
            sheet.paste(im.convert("RGB").resize((w, h), Image.NEAREST), (i * (w + 2), r * (h + 2)))
    return sheet


# ------------------------------------------------------------------------- pairing
#: magic effect slots (class_16.method_754 / the cast effect at c:10630): slots 0..2 play
#: bank 4 (field_166[k] - 1, palette field_167[k]); slot 3 is the caster's bank-1 effect
MAGIC_SLOTS = ((0, 4), (1, 4), (2, 4), (3, 1))


def effect_pairs(mobile_boot: bytes, android_boot: bytes) -> Dict[Tuple[int, int], list]:
    """Which Mobile effect each Android effect replaces, read from the spells both games share.

    The magic records have the same layout on both platforms (``ffd.mobile.tables``); for
    every spell and effect slot, the Android record ``(bank, entry)`` it plays is paired with
    the Mobile ``(bank, entry, palette variant)`` the same spell plays.  Returns
    ``{android (bank, entry): [(mobile (bank, entry, variant), spell id, android variant), ...]}``
    — usually the same id; Android split some palette variants into ids of their own."""
    from ..mobile import tables as T
    from ..abilities.parser import parse_magic_android
    mm = T.parse_table(mobile_boot, "magic")
    am = parse_magic_android(android_boot)
    offs = T.body_offsets(T.MAGIC)
    out: Dict[Tuple[int, int], list] = {}
    for sid, m in enumerate(mm):
        if not m or sid >= len(am) or not am[sid].get("body"):
            continue
        body = am[sid]["body"]
        for k, bank in MAGIC_SLOTS:
            o, n, _t = offs[f"field_166[{k}]"]
            a_e = int.from_bytes(body[o:o + n], "big", signed=(n == 2)) - 1
            a_v = body[offs[f"field_167[{k}]"][0]]
            m_e = int(m["field_166"][k]) - 1
            m_v = int(m["field_167"][k])
            if a_e < 0 or m_e < 0:
                continue
            out.setdefault((bank, a_e), []).append(((bank, m_e, m_v), sid, a_v))
    return out


def mobile_source_for(pairs: Dict[Tuple[int, int], list], bank: int, entry: int) -> Tuple[int, int, int]:
    """The Mobile (bank, entry, variant) to port onto Android (bank, entry): the spell pairing
    when it names a different Mobile record or a palette, else the same id without a palette."""
    cands = pairs.get((bank, entry)) or []
    for (mb, me, mv), _sid, _av in cands:
        if (mb, me) == (bank, entry):
            return bank, entry, -1 if mv == 0 else mv
    for (mb, me, mv), _sid, _av in cands:
        return mb, me, mv
    return bank, entry, -1
