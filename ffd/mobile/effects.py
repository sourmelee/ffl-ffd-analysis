"""FFL Mobile battle effects — the jar's effect engine, transcribed.

Three classes of the jar make a battle effect:

* ``class_12`` (``g``) — an *effect*: a record of ``btlefc.dat`` (bank, entry) with layers,
  per-layer key tracks, an event table (screen flashes, sounds) and palette variants.
  ``method_533`` parses, ``method_540`` starts, ``method_543`` advances one frame,
  ``method_544`` re-anchors followers.
* ``class_4`` (``p``) — a battle *object*: position, linear / curved moves, wobble and orbit
  (``method_79`` .. ``method_84``).  Every effect layer drives one object.
* ``class_18`` (``a``) — the object's picture: a single image with a source rectangle
  (kind 0), a ``btlanm.dat`` animation (kind 1, see :mod:`ffd.mobile.anim`) or a filled
  rectangle (kind 2).  ``method_840`` is the clock, ``method_841`` draws.

``class_16`` owns the pools and runs, once per battle frame (15 fps): every effect's
``method_543`` (``method_631``), every object's ``method_84`` (``method_626``), the
followers (``method_632``) and the background flash (``method_598`` on ``field_534``);
drawing enqueues every object's picture by priority (``method_627`` → ``class_0``).

:class:`Engine` reproduces that loop; :func:`render` draws a frame the way the oracle's
DoJa stub does (integer alpha blending), so frames can be compared with the jar
pixel for pixel (``tools/mobile_oracle.py effects``).

Coordinates are the battle area: 240 × 184, y down.  Real handsets used a vendor
``FastMath``; the stub (and this model) use exact float32 ``sin`` / ``cos`` in degrees, so
wobbling / orbiting moves may differ by a pixel on hardware (MEDIUM).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .anim import parse_anim, DOJA_FLIP  # noqa: F401  (DOJA_FLIP documented for renderers)

AREA = (240, 184)


# ---- Java arithmetic --------------------------------------------------------------------

def jdiv(a: int, b: int) -> int:
    """Java ``int`` division (truncates toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def jmod(a: int, b: int) -> int:
    return a - jdiv(a, b) * b


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def ftoi(x: float) -> int:
    """Java ``(int)`` of a float (truncation; NaN -> 0)."""
    if x != x:
        return 0
    return int(x)


def fsin(deg) -> float:
    return f32(math.sin(math.radians(f32(deg))))


def fcos(deg) -> float:
    return f32(math.cos(math.radians(f32(deg))))


def _s16(b: bytes, o: int) -> int:
    v = (b[o] << 8) | b[o + 1]
    return v - 0x10000 if v & 0x8000 else v


def _s8(v: int) -> int:
    return v - 256 if v & 0x80 else v


def _u32(b: bytes, o: int) -> int:
    return int.from_bytes(b[o:o + 4], "big")


# ---- class_18: a picture ------------------------------------------------------------------

class Picture:
    """``class_18`` state (field names in comments are the decompile's)."""

    def __init__(self):
        # tween state is never cleared by method_821 (pooled objects keep it); fresh = 0
        self.tw = [0] * 10            # 834..843: from x,y,w,h, to x,y,w,h, t, n
        self.atw = [0, 0, 0, 0]       # 846..849: from a, to a, t, n
        self.plays = 0                # model only: how often method_833 restarted an animation
        self.reset()

    def reset(self):                  # method_821
        self.kind = 0                 # 821
        self.slots: Optional[List[int]] = None   # 824 (image slot per anim image)
        self.ids: Optional[List[int]] = None     # 823 (image ids of the animation)
        self.n_images = 0             # 825
        self.n_sprites = 0            # 826
        self.n_anims = 0              # 827
        self.loaded = False           # 828
        self.rect_locked = False      # 829
        self.rx = self.ry = self.rw = self.rh = 0   # 830..833
        self.special = 0              # 844
        self.special_t = 0            # 845
        self.x = self.y = 0           # 850, 851
        self.ox = self.oy = 0         # 852, 853
        self.align_x = 2              # 854
        self.align_y = 2              # 855
        self.anim = 0                 # 856
        self.frame = 0                # 857
        self.forced = -1              # 858
        self.counter = 0              # 859
        self.ticks = 0                # 860
        self.speed = 16               # 861
        self.alpha = 255              # 862
        self.color = 0                # 863
        self.prio = 0                 # 864
        self.flags = 0                # 865
        self.data: Optional[bytes] = None   # 866
        self.o_img = self.o_spr = self.o_anm = 0   # 867..869
        self.source = None            # which pack the animation came from (model only)

    def set_flag(self, v):            # method_822
        self.flags |= v

    def clear_flag(self, v):          # method_823
        self.flags &= ~v

    def bind(self, slot: int, img: int):   # method_828
        if self.kind == 0:
            if self.slots is None:
                self.n_images = 1
                self.slots = [img]
        else:
            self.slots[slot] = img

    def set_rect(self, x, y, w, h):   # method_829
        self.rx, self.ry, self.rw, self.rh = x, y, w, h

    def copy_from(self, o: "Picture"):   # method_830
        self.reset()
        self.kind = o.kind
        self.n_images = o.n_images
        if self.kind == 1:
            self.ids = list(o.ids)
        self.slots = list(o.slots[:self.n_images]) if o.slots is not None else None
        self.o_img, self.o_spr, self.o_anm = o.o_img, o.o_spr, o.o_anm
        self.n_sprites, self.n_anims = o.n_sprites, o.n_anims
        self.rx, self.ry, self.rw, self.rh = o.rx, o.ry, o.rw, o.rh
        self.data = o.data
        self.source = o.source

    def clone_from(self, o: "Picture"):   # method_831
        self.copy_from(o)
        self.loaded = o.loaded
        self.flags = o.flags & 15

    def load(self, data: bytes, off: int, source=None):   # method_832
        self.reset()
        self.data = data
        self.kind = 1
        self.o_img = off + _s16(data, off)
        self.o_spr = off + _s16(data, off + 2)
        self.o_anm = off + _s16(data, off + 4)
        n = data[self.o_img]
        self.n_images = n
        has = data[self.o_img + 1] != 0
        self.ids = [(_s16(data, self.o_img + 2 + 2 * k) if has else -1) for k in range(n)]
        self.slots = list(self.ids)
        self.n_sprites = data[self.o_spr]
        self.n_anims = data[self.o_anm]
        self.source = source

    def play(self, anim: int):        # method_833
        if 0 <= anim < self.n_anims:
            self.plays += 1
            self.anim = anim
            self.frame = 0
            self.counter = 0
            self.ticks = 0
            self.speed = 16
            self.alpha = 255
            self.flags &= ~16

    def tween_rect(self, x, y, w, h, n):   # method_834
        if n > 0:
            self.tw[0:4] = [self.rx, self.ry, self.rw, self.rh]
            self.tw[4:8] = [x, y, w, h]
            self.tw[8], self.tw[9] = 0, n
            self.set_flag(128)

    def tween_size(self, w, h, n):    # method_835 (x/y keep their old tween ends)
        if n > 0:
            self.tw[2], self.tw[3] = self.rw, self.rh
            self.tw[6], self.tw[7] = w, h
            self.tw[8], self.tw[9] = 0, n
            self.set_flag(128)

    def tween_alpha(self, a, b, n):   # method_836
        if n > 0:
            self.atw = [a, b, 0, n]
            self.set_flag(64)

    def tick(self):                   # method_840
        self.ticks += 1
        if self.flags & 48:
            return
        if self.special != 0:
            self.special_t += 1
        if self.kind in (0, 2, 3) and self.flags & 128:
            t, n = self.tw[8], self.tw[9]
            self.rx = self.tw[0] + jdiv((self.tw[4] - self.tw[0]) * t, n)
            self.ry = self.tw[1] + jdiv((self.tw[5] - self.tw[1]) * t, n)
            self.rw = self.tw[2] + jdiv((self.tw[6] - self.tw[2]) * t, n)
            self.rh = self.tw[3] + jdiv((self.tw[7] - self.tw[3]) * t, n)
            self.tw[8] += 1
            if self.tw[8] > self.tw[9]:
                self.clear_flag(128)
        if self.flags & 64:
            a, b, t, n = self.atw
            self.alpha = a + jdiv((b - a) * t, n)
            self.atw[2] += 1
            if self.atw[2] > n:
                self.clear_flag(64)
        if self.kind == 1:
            d = self.data
            pa = self.o_anm + _s16(d, self.o_anm + 1 + (self.anim << 1))
            while True:
                pf = pa + _s16(d, pa + 3 + (self.frame << 1))
                need = d[pf] << 4
                if self.counter < need:
                    self.counter += self.speed
                    return
                self.counter -= need
                lf, lt = d[pa + 1], d[pa + 2]
                if lt - lf > 0 and self.frame == lt:
                    self.frame = lf
                else:
                    self.frame += 1
                if self.frame >= d[pa]:
                    self.frame -= 1

    def current_frame(self) -> int:
        return self.forced if self.forced >= 0 else self.frame


# ---- class_4: an object -------------------------------------------------------------------

class Obj:
    def __init__(self, ident: int = 0):
        self.ident = ident
        self.pic = Picture()
        self.reset()

    def reset(self):                  # method_76
        self.active = False           # 52
        self.actor = False            # 53 (an actor's own object: never freed by effects)
        self.clone = False            # 54
        self.f55 = False
        self.ax = self.ay = 0         # 56, 57 (anchor point)
        self.px = self.py = 0         # 58, 59 (position)
        self.sx = self.sy = 0         # 60, 61 (move start)
        self.cx1 = self.cy1 = 0       # 62, 63 (curve control points)
        self.cx2 = self.cy2 = 0       # 64, 65
        self.tx = self.ty = 0         # 66, 67 (move end)
        self.dx = self.dy = 0         # 68, 69 (offset from the move start, after wobble/orbit)
        self.flags = 0                # 70
        self.mt = 0                   # 71 (move clock)
        self.mn = 0                   # 72 (move length)
        self.after_anim = -1          # 73
        self.wk = self.wa = self.wt = self.wn = 0     # 74..77 (wobble axis, amplitude, clock, length)
        self.oa = self.os = self.or0 = self.or1 = 0   # 78..81 (orbit angle, step, radius from, to)
        self.ot = self.on = 0         # 82, 83
        self.pic.reset()

    def set_flag(self, v):            # method_77
        self.flags |= v

    def clear_flag(self, v):          # method_78
        self.flags &= ~v

    def anchor(self, x, y):           # method_79
        self.ax, self.ay = x, y

    def place(self, x, y):            # method_80
        self.px = self.sx = self.tx = x
        self.py = self.sy = self.ty = y
        self.mt = self.mn = 0

    def move(self, x, y, n, after=-1):   # method_81
        self.flags &= ~257
        self.flags |= 1
        self.sx, self.sy = self.px, self.py
        self.tx, self.ty = x, y
        self.mt, self.mn, self.after_anim = 0, n, after

    def curve(self, x1, y1, x2, y2, x3, y3, n):   # method_82
        self.flags &= ~257
        self.flags |= 256
        self.sx, self.sy = self.px, self.py
        self.cx1, self.cy1, self.cx2, self.cy2 = x1, y1, x2, y2
        self.tx, self.ty = x3, y3
        self.mt, self.mn = 0, n

    def wobble(self, axis, amp, n):   # method_83
        self.flags &= ~14
        self.flags |= 2
        self.wk, self.wa, self.wt, self.wn = axis, amp, 0, n

    def update(self):                 # method_84
        if self.flags & 128:
            return
        mirror = (self.flags & 16) != 0
        if self.flags & 4096:
            mirror = not mirror
        if self.flags & 1:
            if self.mt >= self.mn:
                self.px, self.py = self.tx, self.ty
                if self.after_anim >= 0:
                    self.pic.play(self.after_anim)
                    self.after_anim = -1
                self.flags &= ~1
            else:
                self.px = self.sx + jdiv((self.tx - self.sx) * self.mt, self.mn)
                self.py = self.sy + jdiv((self.ty - self.sy) * self.mt, self.mn)
                self.mt += 1
        elif self.flags & 256:
            if self.mt >= self.mn:
                self.px, self.py = self.cx2, self.cy2
                self.flags &= ~256
            else:
                u = jdiv(self.mt << 8, self.mn)
                self.px = curve(self.sx, self.cx1, self.cx2, self.tx, u)
                self.py = curve(self.sy, self.cy1, self.cy2, self.ty, u)
                self.mt += 1
        x, y = self.px, self.py
        if self.flags & 6:
            if self.wt >= self.wn:
                self.wa = self.wt = self.wn = 0
                self.flags &= ~6
            else:
                a = jdiv(self.wt * 180, self.wn)
                if self.flags & 4:
                    a <<= 1
                s = f32(fsin(jmod(a, 360)) * self.wa)
                if self.wk == 0:
                    y = ftoi(f32(float(y) - s))
                elif self.wk == 1:
                    x = ftoi(f32(float(x) - (s if not mirror else -s)))
                elif self.wk == 2:
                    vx = f32(float(self.tx - self.sx))
                    vy = f32(float(self.ty - self.sy))
                    d = f32(f32(vx * vx) + f32(vy * vy))
                    if d != 0.0:
                        d = f32(math.sqrt(d))
                        vx = f32(f32(vx * s) / d)
                        ny = f32(f32(vy * s) / d)
                        x = ftoi(f32(float(x) - (ny if not mirror else -ny)))
                        y = ftoi(f32(float(y) + vx))
                self.wt += 1
        if self.flags & 8:
            if self.ot >= self.on:
                self.ot = self.on = 0
                self.flags &= ~8
            else:
                r = self.or0 + jdiv((self.or1 - self.or0) * self.ot, self.on)
                ang = self.oa + self.os * self.ot
                s = f32(fsin(ang) * r)
                x = ftoi(f32(float(x) + (s if not mirror else -s)))
                y = ftoi(f32(float(y) - f32(fcos(ang) * r)))
                self.ot += 1
        self.dx = x - self.sx
        self.dy = y - self.sy
        p = self.pic
        p.x, p.y = x, y
        if mirror:
            p.set_flag(2)
        else:
            p.clear_flag(2)
        if self.flags & 32:
            p.set_flag(4)
        else:
            p.clear_flag(4)
        if self.flags & 64:
            p.set_flag(8)
        else:
            p.clear_flag(8)
        p.tick()


def curve(a, b, c, d, u):             # class_20.method_968 (cubic through b..c, 8.8 fixed point)
    u2 = (u * u) >> 8
    u3 = (u2 * u) >> 8
    pb, pc = b << 8, c << 8
    tb = jdiv((c - a) << 8, 2)
    tc = jdiv((d - b) << 8, 2)
    if a == b:
        tb = (tb << 1) - tc
    elif c == d:
        tc = (tc << 1) - tb
    return (((u3 << 1) - u2 * 3 + 256) * pb + (u3 * -2 + u2 * 3) * pc
            + (u3 - (u2 << 1) + u) * tb + (u3 - u2) * tc) >> 8 >> 8


# ---- class_12: an effect record ----------------------------------------------------------

@dataclass
class Layer:
    type: int                         # 453: 0 image, 1 object / animation, 2 fill, 3
    ident: int                        # 454: source kind << 12 | entry
    loops: List[Tuple[int, int]]      # 452: per track (start, end)
    keys: List[List[Tuple[int, int]]] # 450/451: per track [(frame, record)]
    key_pos: List[int] = field(default_factory=list)   # byte offsets of each track's keys

    @property
    def kind(self) -> int:
        return (self.ident >> 12) & 15

    @property
    def entry(self) -> int:
        return self.ident & 4095


@dataclass
class EffectRecord:
    data: bytes
    base: int
    duration: int                     # 447
    params: int                       # 448[0]: param table (after its count)
    n_params: int                     # 448[1]
    motions: int                      # 448[3]
    n_motions: int                    # 448[4]
    events: int                       # 448[6]
    n_events: int                     # 448[7]
    events_wide: bool                 # 448[8]
    variants: int                     # 448[9]
    n_variants: int                   # 448[10]
    variants_wide: bool               # 448[11]
    layers: List[Layer]
    bank: int = -1
    entry: int = -1

    def param(self, k: int) -> int:
        return _s16(self.data, self.params + (k << 1)) + self.params

    def motion(self, k: int) -> int:
        return _s16(self.data, self.motions + (k << 1)) + self.motions

    def event(self, k: int) -> int:
        if not self.events_wide:
            return self.data[self.events + k] + self.events
        return _s16(self.data, self.events + (k << 1)) + self.events

    def variant_palette(self, variant: int, layer: int, image: int) -> int:   # method_536
        d = self.data
        if not self.variants_wide:
            p = d[self.variants + variant] + self.variants
        else:
            p = _s16(d, self.variants + (variant << 1)) + self.variants
        p += d[p + layer]
        return d[p + image]


def record_offset(btlefc: bytes, bank: int, entry: int) -> int:
    """``method_637``'s lookup; -1 when the record is absent."""
    if not (0 <= bank < _u32(btlefc, 0) // 4 - 1):
        return -1
    b = _u32(btlefc, bank << 2)
    if not (0 <= entry < _u32(btlefc, b) // 4 - 1):
        return -1
    a = _u32(btlefc, b + (entry << 2))
    nxt = _u32(btlefc, b + ((entry + 1) << 2))
    if nxt - a <= 0:
        return -1
    return a + b


def iter_records(btlefc: bytes):
    """(bank, entry) of every non-empty effect record."""
    for bank in range(_u32(btlefc, 0) // 4 - 1):
        b = _u32(btlefc, bank << 2)
        for entry in range(_u32(btlefc, b) // 4 - 1):
            if record_offset(btlefc, bank, entry) >= 0:
                yield bank, entry


def parse_record(btlefc: bytes, bank: int, entry: int) -> Optional[EffectRecord]:
    """``method_533`` on the record ``method_637`` finds."""
    off = record_offset(btlefc, bank, entry)
    if off < 0:
        return None
    d = btlefc
    base = off
    dur = _s16(d, off)
    p = off + 2
    params = _s16(d, p) + base
    n_params = _s16(d, params)
    params += 2
    p += 2
    motions = _s16(d, p) + base
    n_motions = _s16(d, motions)
    motions += 2
    p += 2
    events = _s16(d, p) + base
    v = d[events]
    n_events, ev_wide = v & 127, (v & 128) != 0
    events += 1
    p += 2
    variants = _s16(d, p) + base
    v = d[variants]
    n_var, var_wide = v & 127, (v & 128) != 0
    variants += 1
    p += 2
    n_layers = d[p]
    p += 1
    layers = []
    for _ in range(n_layers):
        flag = d[p]
        ltype = flag & 3
        ident = _s16(d, p + 1) & 0xFFFF
        p += 3
        loops = []
        for t in range(2):
            if flag & (1 << (7 - t)):
                loops.append((d[p], d[p + 1]))
                p += 2
            else:
                loops.append((0, 0))
        keys, kpos = [], []
        for t in range(2):
            n = d[p]
            kpos.append(p + 1)
            keys.append([(d[p + 1 + 2 * k], d[p + 2 + 2 * k]) for k in range(n)])
            p += 1 + 2 * n
        layers.append(Layer(ltype, ident, loops, keys, kpos))
    return EffectRecord(d, base, dur, params, n_params, motions, n_motions, events, n_events, ev_wide,
                        variants, n_var, var_wide, layers, bank, entry)


# ---- the engine (class_16's pools and frame loop) ----------------------------------------

@dataclass
class ImageRef:
    """What an image slot holds: ``pack`` 'bip0' / 'bip1' / 'bip2' / 'img_etc' / 'ene' / 'chpk'."""
    pack: str
    entry: int
    palette: int = 0


class Effect:
    """A running ``class_12``."""

    def __init__(self, rec: EffectRecord, engine: "Engine"):
        self.rec = rec
        self.engine = engine
        n = len(rec.layers)
        self.objs: List[Optional[Obj]] = [None] * n   # 462
        self.lflags = [0] * n          # 463
        self.prio0 = [-1] * n          # 464
        self.cursor = [0] * (2 * n)    # 459
        self.mstate = [0] * (3 * n)    # 460
        self.alive = True              # 455
        self.wait = 0                  # 456
        self.eflags = 0                # 457
        self.ev = 0                    # 458
        self.t = 0                     # 461
        self.base: Optional[Obj] = None    # 467
        self.target: Optional[Obj] = None  # 470
        self.bx = self.by = 0          # 468, 469
        self.tx = self.ty = 0          # 471, 472
        self.margin_x = self.margin_y = 0  # 475, 476
        self.kept = False              # 443
        self.queued: List["Effect"] = []
        self.trace: Optional[list] = None  # model only: key events, see :meth:`_motion_track`

    # -- method_540
    def start(self):
        self.alive = True
        self.wait = 0
        self.eflags = 0
        self.t = 0
        self.ev = 0
        for i, o in enumerate(self.objs):
            self.cursor[2 * i] = self.cursor[2 * i + 1] = 0
            self.mstate[3 * i:3 * i + 3] = [0, 0, 0]
            self.prio0[i] = o.pic.prio if o is not None else -1
        if self.base is not None:
            self.bx, self.by = self.base.pic.x, self.base.pic.y
        if self.target is not None:
            self.tx, self.ty = self.target.pic.x, self.target.pic.y

    # -- method_539
    def _point(self, src, ha, va, x, y, lf) -> Tuple[int, int]:
        mx = (self.eflags & 2) != 0
        my = (self.eflags & 4) != 0
        ox, oy = x, y
        if src == 1 and self.base is not None:
            o = self.base
            if lf & 1:
                if lf & 512:
                    px, py = self.bx, self.by
                else:
                    px, py = o.pic.x, o.pic.y
            else:
                px, py = o.ax, o.ay
            ox = x + _half(ha, o.pic.rw)
            oy = y + _half(va, o.pic.rh)
        elif src == 2 and self.target is not None:
            o = self.target
            if lf & 1:
                if lf & 1024:
                    px, py = self.tx, self.ty
                else:
                    px, py = o.pic.x, o.pic.y
            else:
                px, py = o.ax, o.ay
            ox = x + _half(ha, o.pic.rw)
            oy = y + _half(va, o.pic.rh)
        else:
            px = py = 0
        if src != 0:
            px = px - ox if mx else px + ox
            py = py - oy if my else py + oy
        else:
            px += ox
            py += oy
        if self.eflags & 512:
            ax = px + x if mx else px - x
            ay = py + y if my else py - y
            cx = cy = False
            if ax < self.margin_x:
                px, cx = self.margin_x, True
            elif ax > 240 - self.margin_x:
                px, cx = 240 - self.margin_x, True
            if ay < self.margin_y:
                py, cy = self.margin_y, True
            elif ay > 184 - self.margin_y:
                py, cy = 184 - self.margin_y, True
            if cx:
                px = px - x if mx else px + x
            if cy:
                py = py - y if my else py + y
        return px, py

    def _key(self, track: int, idx: int) -> int:
        """method_541: the record index of key ``idx`` of a track, -1 outside."""
        li, t = divmod(track, 2)
        keys = self.rec.layers[li].keys[t]
        return keys[idx][1] if 0 <= idx < len(keys) else -1

    def _loop(self, track: int, t: int) -> int:   # method_542
        li, k = divmod(track, 2)
        start, end = self.rec.layers[li].loops[k]
        v = t
        if end - start > 0 and t > start:
            v = start + jmod(t - start, end - start)
            if v == start:
                for i, (fr, _r) in enumerate(self.rec.layers[li].keys[k]):
                    if fr == v:
                        self.cursor[track] = i
                        break
        return v

    # -- method_543
    def update(self):
        if self.eflags & 1:
            return
        self.wait -= 1
        if self.wait + 1 > 0:
            return
        rec, d = self.rec, self.rec.data
        if self.ev < rec.n_events:
            p = rec.event(self.ev)
            if self.t == d[p]:
                fl = d[p + 1]
                p += 2
                if fl & 120:
                    col = _u32(d, p)
                    if fl & 8:
                        self.engine.flash_fade(col, col, 0)
                    if fl & 16:
                        self.engine.flash_off()
                    if fl & 32:
                        nxt = self._next_event_with(self.t + 1, 64)
                        if nxt >= 0:
                            self.engine.flash_fade(col, _u32(d, nxt + 1), d[nxt] - self.t)
                    if fl & 64:
                        self.engine.flash_fade(col, col, 0)
                    p += 4
                if fl & 1:
                    if not self.eflags & 256:
                        self.engine.sound(d[p])
                    p += 1
                if fl & 2:
                    self.engine.flash_burst(_u32(d, p))
                    p += 4
                if fl & 4:
                    if d[p] == 1:
                        self._release_queued()
                    elif d[p] == 2:
                        self.engine.command2()
                self.ev += 1
        for li in range(len(rec.layers)):
            self._param_track(li)
            self._motion_track(li)
        self.t += 1
        if self.t >= rec.duration:
            if self.queued:
                self._release_queued()
            self.alive = False

    def _next_event_with(self, frm: int, bit: int) -> int:
        rec, d = self.rec, self.rec.data
        for k in range(rec.n_events):
            p = rec.event(k)
            if d[p] >= frm and d[p + 1] & bit:
                return p
        return -1

    def _release_queued(self):        # method_538
        for e in self.queued:
            e.eflags &= ~1
            for o in e.objs:
                if o is not None:
                    o.clear_flag(128)
        self.queued = []

    def _param_track(self, li: int):
        tr = li << 1
        rec, d = self.rec, self.rec.data
        L = rec.layers[li]
        t = self._loop(tr, self.t)
        cur = self.cursor[tr]
        if cur >= len(L.keys[0]):
            return
        fr, ri = L.keys[0][cur]
        if t != fr:
            return
        if cur + 1 < len(L.keys[0]):
            dt = L.keys[0][cur + 1][0] - t
            nri = L.keys[0][cur + 1][1]
        else:
            dt, nri = 0, -1
        if 0 <= ri < rec.n_params:
            self._apply_param(li, ri, nri, dt)
            if self.trace is not None:
                self.trace.append(("param", self.t, li, ri))
        self.cursor[tr] += 1

    def _apply_param(self, li, ri, nri, dt):
        rec, d = self.rec, self.rec.data
        ltype = rec.layers[li].type
        lf = self.lflags[li]
        o = self.objs[li]
        if o is None:
            return
        pic = o.pic
        q = rec.param(ri)
        a, b = d[q], d[q + 1]
        q += 2
        vis = a & 3
        if not lf & 4:
            fx = (a & 128) != 0
            fy = (a & 64) != 0
            ft = (a & 32) != 0
            if self.eflags & 8:
                fx = not fx
            if self.eflags & 16:
                fy = not fy
            (o.set_flag if fx else o.clear_flag)(16)
            (o.set_flag if fy else o.clear_flag)(32)
            (o.set_flag if ft else o.clear_flag)(64)
        if vis == 1:
            pic.set_flag(32)
        else:
            pic.clear_flag(32)
            if ltype == 0:
                if not pic.rect_locked:
                    pic.rx, pic.ry, pic.rw, pic.rh = d[q], d[q + 1], d[q + 2], d[q + 3]
                q += 4
            elif ltype == 1:
                pic.play(d[q])
                q += 1
                if vis == 0:
                    if a & 16:
                        pic.speed = d[q]
                        q += 1
                elif vis == 2:
                    pic.frame = d[q]
                    pic.set_flag(16)
                    q += 1
            elif ltype == 2:
                pic.color = (((d[q] << 16) | (d[q + 1] << 8) | d[q + 2]) << 8) & 0xFFFFFFFF
                q += 3
                pic.rw, pic.rh = d[q], d[q + 1]
                q += 2
            elif ltype == 3:
                q += 1
                pic.rw, pic.rh = d[q], d[q + 1]
                q += 2
            if b & 64:
                al = d[q]
                q += 1
                if self.base is not None and lf & 2048:
                    al = jdiv(self.base.pic.alpha * al, 255)
                if self.target is not None and lf & 4096:
                    al = jdiv(self.target.pic.alpha * al, 255)
                pic.alpha = al
            elif b & 32:
                al = 255
                if self.base is not None and lf & 2048:
                    al = jdiv(self.base.pic.alpha * 255, 255)
                if self.target is not None and lf & 4096:
                    al = jdiv(self.target.pic.alpha * al, 255)
                pic.alpha = al
            if b & 128:
                pic.prio = d[q]
                q += 1
            elif self.prio0[li] >= 0:
                pic.prio = self.prio0[li]
            if b & 16:
                pic.align_x = 1 << ((b >> 2) & 3)
                pic.align_y = 1 << (b & 3)
            else:
                pic.align_x = pic.align_y = 2
            if 0 <= nri < rec.n_params:
                q2 = rec.param(nri)
                na, nb = d[q2], d[q2 + 1]
                q2 += 2
                nvis = na & 3
                if ltype == 0:
                    if not pic.rect_locked and a & 16:
                        pic.tween_rect(d[q2], d[q2 + 1], d[q2 + 2], d[q2 + 3], dt)
                    q2 += 4
                elif ltype == 1:
                    q2 += 1
                    if nvis == 0:
                        if na & 16:
                            q2 += 1
                    elif nvis == 2:
                        q2 += 1
                elif ltype == 2:
                    if a & 16:
                        pic.tween_size(d[q2 + 3], d[q2 + 4], dt)
                    q2 += 5
                elif ltype == 3:
                    if a & 16:
                        pic.tween_size(d[q2 + 1], d[q2 + 2], dt)
                    q2 += 3
                if b & 32:
                    al = 255
                    if nb & 64:
                        al = d[q2]
                    if self.base is not None and lf & 2048:
                        al = jdiv(self.base.pic.alpha * al, 255)
                    if self.target is not None and lf & 4096:
                        al = jdiv(self.target.pic.alpha * al, 255)
                    pic.tween_alpha(pic.alpha, al, dt)

    def _motion_track(self, li: int):
        tr = (li << 1) + 1
        rec, d = self.rec, self.rec.data
        L = rec.layers[li]
        t = self._loop(tr, self.t)
        cur = self.cursor[tr]
        if cur >= len(L.keys[1]):
            return
        if t != L.keys[1][cur][0]:
            return
        prev = self._key(tr, cur - 1)
        this = self._key(tr, cur)
        nxt = self._key(tr, cur + 1)
        nxt2 = self._key(tr, cur + 2)
        self.cursor[tr] += 1
        o = self.objs[li]
        if o is None:
            return
        q = rec.motion(this)
        m = d[q]
        mx, my = _s16(d, q + 1), _s16(d, q + 3)
        self.mstate[li * 3:li * 3 + 3] = [m, mx, my]
        q += 5
        fl = d[q]
        q += 1
        self.lflags[li] = (self.lflags[li] & ~3) | ((m >> 2) & 3)
        x0, y0 = self._point(m & 3, (m >> 4) & 3, (m >> 6) & 3, mx, my, self.lflags[li])
        o.place(x0, y0)
        amp = axis = 0
        if fl & 6:
            amp = _s8(d[q])
            axis = d[q + 1]
            q += 2
        if fl & 8:
            oa, os_, or0, or1 = _s16(d, q), _s16(d, q + 2), d[q + 4], d[q + 5]
        if self.trace is not None:
            # ("motion", frame, layer, mode, x, y, move flags, layer flags, frames to the next key)
            n_next = (L.keys[1][cur + 1][0] - t) if cur + 1 < len(L.keys[1]) else None
            self.trace.append(("motion", self.t, li, m, mx, my, fl, self.lflags[li], n_next))
        if self.cursor[tr] >= len(L.keys[1]):
            return
        n = L.keys[1][cur + 1][0] - t
        q2 = rec.motion(nxt)
        if fl & 1:
            m2 = d[q2]
            lf2 = (self.lflags[li] & ~3) | ((m2 >> 2) & 3)
            x1, y1 = self._point(m2 & 3, (m2 >> 4) & 3, (m2 >> 6) & 3, _s16(d, q2 + 1), _s16(d, q2 + 3), lf2)
            o.move(x1, y1, n, -1)
        elif fl & 16:
            m2 = d[q2]
            lf2 = (self.lflags[li] & ~3) | ((m2 >> 2) & 3)
            xb, yb = self._point(m2 & 3, (m2 >> 4) & 3, (m2 >> 6) & 3, _s16(d, q2 + 1), _s16(d, q2 + 3), lf2)
            if d[q2 + 5] & 16 and nxt2 >= 0:
                q3 = rec.motion(nxt2)
                m3 = d[q3]
                lf3 = (self.lflags[li] & ~3) | ((m3 >> 2) & 3)
                xc, yc = self._point(m3 & 3, (m3 >> 4) & 3, (m3 >> 6) & 3, _s16(d, q3 + 1), _s16(d, q3 + 3), lf3)
                o.curve(x0, y0, xb, yb, xc, yc, n)
            elif prev >= 0 and d[rec.motion(prev) + 5] & 16:
                q3 = rec.motion(nxt2)
                m3 = d[q3]
                lf3 = (self.lflags[li] & ~3) | ((m3 >> 2) & 3)
                xc, yc = self._point(m3 & 3, (m3 >> 4) & 3, (m3 >> 6) & 3, _s16(d, q3 + 1), _s16(d, q3 + 3), lf3)
                o.place(xc, yc)
                o.curve(x0, y0, xb, yb, xb, yb, n)
            else:
                o.move(xb, yb, n, -1)
        if fl & 2:
            o.wobble(axis, amp, n)
        elif fl & 4:
            o.flags = (o.flags & ~14) | 4
            o.wk, o.wa, o.wt, o.wn = axis, amp, 0, n
        if fl & 8:
            o.flags = (o.flags & ~14) | 8
            o.oa, o.os, o.or0, o.or1, o.ot, o.on = oa, os_, or0, or1, 0, n

    # -- method_544
    def follow(self):
        for li, o in enumerate(self.objs):
            if self.lflags[li] & 2 and o is not None:
                m, x, y = self.mstate[3 * li:3 * li + 3]
                px, py = self._point(m & 3, (m >> 4) & 3, (m >> 6) & 3, x, y, self.lflags[li])
                o.pic.x = px + o.dx
                o.pic.y = py + o.dy


def _half(mode: int, size: int) -> int:   # class_12.method_531
    if mode == 1:
        return -(size >> 1)
    return size >> 1 if mode == 2 else 0


class EffectUnavailable(Exception):
    """The effect cannot start in this chapter (the jar would throw)."""


class Engine:
    """``class_16``'s effect side: the object list, running effects, image slots and the
    background flash (``field_534``).

    ``weapon(item, anim_entry) -> (bip0 entry, palette) | None`` resolves a swing layer's
    picture (``method_637`` case 2; :func:`weapon_lookup` builds one from boot_data)."""

    def __init__(self, btlefc: bytes, btlanm: bytes, party_left: bool = False,
                 weapon: Optional[Callable[[int, int], Optional[Tuple[int, int]]]] = None):
        self.btlefc = btlefc
        self.btlanm = btlanm
        self.party_left = party_left          # class_16.field_607 & 4: new layers draw mirrored
        self.weapon = weapon
        self.objects: List[Obj] = []          # method_624 order = update / draw order
        self.effects: List[Effect] = []
        self.flash = [0] * 11                 # field_534
        self.sounds: List[Tuple[int, int]] = []
        self.frame = 0
        self.slots: Dict[int, ImageRef] = {}  # image slot id -> what it holds
        self._slot_of: Dict[Tuple, int] = {}
        self._next_obj = 0
        self.exists: Optional[Callable[[ImageRef], bool]] = None   # e.g. PackImages.exists

    # -- objects / slots
    def new_obj(self) -> Obj:                 # method_624
        o = Obj(self._next_obj)
        self._next_obj += 1
        o.active = True
        self.objects.append(o)
        return o

    def actor(self, x: int, y: int) -> Obj:
        """An actor's own object (``field_53``): placed and anchored at (x, y), never freed
        by effects.  Run one :meth:`step` before starting effects so its picture holds
        the position, as in battle."""
        o = self.new_obj()
        o.actor = True
        o.place(x, y)
        o.anchor(x, y)
        return o

    def party_actor(self, x: int, y: int, chpk: int, palette: int = 0, anim: int = 0,
                    index: int = 0) -> Obj:
        """A party member as the battle sets one up (``method_647`` / ``method_648``): a
        ``btlanm.dat`` bank-0 animation over the ``chpk.dat`` sheet, box 16 × 24,
        priority 2 + index."""
        o = self.actor(x, y)
        self._anim(o.pic, 0, anim)
        o.pic.bind(0, self.slot(ImageRef("chpk", chpk, palette)))
        o.pic.rw, o.pic.rh = 16, 24
        o.pic.prio = 2 + index if 0 <= index < 5 else 1
        if self.party_left:
            o.pic.set_flag(1)
        return o

    def monster_actor(self, x: int, y: int, model: int, palette: int, size: Tuple[int, int]) -> Obj:
        """A monster drawn from one picture (``method_649`` without ``field_800``): the whole
        ``ene.dat`` picture, rectangle locked, priority 1."""
        o = self.actor(x, y)
        o.pic.rect_locked = True
        o.pic.set_rect(0, 0, size[0], size[1])
        ref = _monster_ref(model)
        o.pic.bind(0, self.slot(ImageRef(ref.pack, ref.entry, palette)))
        o.pic.prio = 1
        if self.party_left:
            o.pic.set_flag(1)
        return o

    def free_obj(self, o: Obj):               # method_625
        if o.actor or o not in self.objects:
            return
        self.objects.remove(o)

    def slot(self, ref: ImageRef) -> int:
        key = (ref.pack, ref.entry, ref.palette)
        if key not in self._slot_of:
            s = 26 + len(self._slot_of)
            self._slot_of[key] = s
            self.slots[s] = ref
        return self._slot_of[key]

    def image(self, kind: int, entry: int, palette: int) -> int:   # method_747
        if kind == 3:
            ref = ImageRef("img_etc", entry, palette)
            if self.exists is not None and not self.exists(ref):
                # method_747 returns -1 and method_637 then indexes the slot table with it
                raise EffectUnavailable(f"img_etc.dat entry {entry} is not in this chapter")
            return self.slot(ref)
        return self.slot(ImageRef(f"bip{kind}", entry, palette))

    def _anim(self, pic: Picture, bank: int, entry: int):          # method_633
        d = self.btlanm
        b = _u32(d, bank << 2)
        pic.load(d, b + _u32(d, b + (entry << 2)), source=(bank, entry))

    def _layout(self, o: Obj, prio: int):     # method_634
        p = o.pic
        p.prio = prio
        p.set_flag(32)
        p.set_rect(0, 0, 0, 0)
        if self.party_left:
            p.set_flag(1)
        o.place(-2048, -2048)

    # -- method_637
    def start(self, bank: int, entry: int, base: Optional[Obj] = None, target: Optional[Obj] = None,
              variant: int = -1, prio: int = 7, weapon: int = -1, eflags: int = 0) -> Optional[Effect]:
        """Start effect (bank, entry) from ``base`` at ``target``.  ``variant`` picks a palette
        set, ``weapon`` is the actor's weapon item (swing layers), ``eflags`` the caller's
        ``method_534`` flags (2 mirror x positions, 4 mirror y, 8 flip x, 16 flip y, 256 mute)."""
        rec = parse_record(self.btlefc, bank, entry)
        if rec is None:
            return None
        ef = Effect(rec, self)
        ef.base, ef.target = base, target
        use_var = 0 <= variant < rec.n_variants
        nb = nt = 0
        for li, L in enumerate(rec.layers):
            kind, ent = L.kind, L.entry
            if L.type == 0:
                o = ef.objs[li] = self.new_obj()
                if not ent & 2048:
                    pal = rec.variant_palette(variant, li, 0) if use_var else 0
                    o.pic.bind(0, self.image(kind, ent, pal))
                self._layout(o, prio)
            elif L.type == 1:
                if kind in (0, 1):
                    actor = base if kind == 0 else target
                    first = nb == 0 if kind == 0 else nt == 0
                    if first:
                        ef.objs[li] = actor
                        ef.lflags[li] |= 768 if kind == 0 else 1280
                        if kind == 0:
                            nb += 1
                        else:
                            nt += 1
                        continue
                    if actor is None:
                        continue
                    # an after-image of the actor; the jar flags both kinds 2816 (base alpha)
                    o = ef.objs[li] = self.new_obj()
                    self._layout(o, actor.pic.prio - 1)
                    ef.lflags[li] |= 2816
                    o.pic.clone_from(actor.pic)
                    o.clone = True
                elif kind == 5:
                    o = ef.objs[li] = self.new_obj()
                    self._anim(o.pic, kind, ent)
                    for k, ident in enumerate(o.pic.ids):
                        if ident >= 0:
                            o.pic.bind(k, self.slot(_monster_ref(ident)))
                    self._layout(o, prio)
                elif kind == 2:
                    o = ef.objs[li] = self.new_obj()
                    self._anim(o.pic, kind, ent)
                    w = self.weapon(weapon, ent) if self.weapon else None
                    img = self.slot(ImageRef("bip0", w[0], w[1])) if w else -1
                    for k in range(o.pic.n_images):
                        o.pic.bind(k, img)
                    self._layout(o, prio)
                else:
                    o = ef.objs[li] = self.new_obj()
                    self._anim(o.pic, kind, ent)
                    for k, ident in enumerate(o.pic.ids):
                        ik, ie = (ident >> 12) & 15, ident & 4095
                        if not ie & 2048:
                            pal = rec.variant_palette(variant, li, k) if use_var else 0
                            o.pic.bind(k, self.image(ik, ie, pal))
                    self._layout(o, prio)
            elif L.type == 2:
                o = ef.objs[li] = self.new_obj()
                self._layout(o, prio)
                o.pic.kind = 2
        ef.start()
        ef.eflags |= eflags
        self.effects.append(ef)
        return ef

    # -- the frame
    def step(self):
        """One battle frame: method_631, method_626, method_632, method_598."""
        for ef in list(self.effects):
            if not ef.alive and not ef.kept:
                self.effects.remove(ef)
                for o in ef.objs:
                    if o is not None and not o.actor and not (o is ef.base or o is ef.target):
                        self.free_obj(o)
            else:
                ef.update()
        for o in self.objects:
            if o.active:
                o.update()
        for ef in self.effects:
            ef.follow()
        self._flash_tick()
        self.frame += 1

    # -- background flash (field_534; method_598 / 599 / 600 / 601)
    def flash_fade(self, c0: int, c1: int, n: int):   # method_613
        f = self.flash
        f[0] |= 3
        f[1], f[2] = c0 & 0xFFFFFF, c1 & 0xFFFFFF
        f[3], f[4] = (c0 >> 24) & 0xFF, (c1 >> 24) & 0xFF
        f[5] = f[6] = n
        f[0] &= ~12

    def flash_off(self):                      # method_614
        self.flash[0] &= ~51

    def flash_burst(self, col: int):          # method_615 -> method_600(.., 1, 0)
        f = self.flash
        f[0] |= 48
        f[7] = col
        f[8] = f[9] = 1
        f[10] = 0

    def sound(self, sid: int):
        self.sounds.append((self.frame, sid))

    def command2(self):                       # method_726 (battle-side; not modelled)
        pass

    def _flash_tick(self):                    # method_598
        f = self.flash
        if f[0] & 32:
            if f[8] > 0:
                f[8] -= 1
            elif f[10] != 0:
                f[10] -= 1
                f[8] = f[9]
                if f[10] <= 0:
                    f[0] &= ~16
                    if f[10] == 0:
                        f[0] &= ~32
            else:
                f[0] &= ~48
        if f[0] & 2:
            if f[5] > 0:
                f[5] -= 1
                return
            if f[0] & 4:
                f[5] = f[6]
                if f[0] & 8:
                    f[0] &= ~1
                f[0] ^= 8
                return
            f[0] &= ~1

    def flash_fill(self) -> Optional[Tuple[int, int, int, int]]:   # method_599 -> (r, g, b, a)
        f = self.flash
        if f[0] & 32 and f[8] == 0:
            c = f[7]
            return (c >> 16) & 255, (c >> 8) & 255, c & 255, 192
        if f[0] & 2:
            c0, c1, a = f[1], f[2], f[3]
            r, g, b = (c0 >> 16) & 255, (c0 >> 8) & 255, c0 & 255
            t = f[5] if f[5] >= 0 else 0
            if not f[0] & 8:
                t = f[6] - t
            if f[6] > 0:
                r += jdiv((((c1 >> 16) & 255) - r) * t, f[6])
                g += jdiv((((c1 >> 8) & 255) - g) * t, f[6])
                b += jdiv(((c1 & 255) - b) * t, f[6])
                a = f[3] + jdiv((f[4] - f[3]) * t, f[6])
            return r, g, b, a
        return None

    def draw_list(self) -> List[Picture]:
        """``method_627``: pictures in draw order (priority buckets 0..11, list order within)."""
        pics = [o.pic for o in self.objects if o.active and not o.flags & 128]
        out = []
        for prio in range(12):
            out += [p for p in pics if p.prio == prio]
        return out


def weapon_lookup(boot: bytes) -> Callable[[int, int], Optional[Tuple[int, int]]]:
    """``method_637`` case 2: the swing animation's picture for a weapon item.

    The item's ``field_275[11]`` / ``[12]`` name a ``bip.dat`` group-0 entry and palette; it
    is used only when boot_data §13 (``j.field_1075``: s16 count, then 16 bytes per swing
    animation listing picture + 1, zero-terminated) lists that picture for the animation.
    Without a weapon (item ≤ 0) the jar checks picture 0, palette 0."""
    from . import tables
    items = tables.parse_table(boot, "items")
    sec = tables.section(boot, 13)
    count = _s16(sec, 0) if len(sec) >= 2 else 0

    def look(item: int, anim: int) -> Optional[Tuple[int, int]]:
        img = pal = 0
        if 0 < item < len(items) and items[item] is not None:
            img, pal = items[item]["field_275"][11], items[item]["field_275"][12]
        if not (0 <= anim < count):
            return None
        p = 2 + (anim << 4)
        for k in range(16):
            v = sec[p + k]
            if v == 0:
                break
            if v - 1 == img:
                return img, pal
        return None

    return look


def _monster_ref(model: int) -> ImageRef:     # class_16.method_655 / method_646
    if model >= 512:
        return ImageRef("chpk", model - 512, 0)
    return ImageRef("ene", model, 0)


# ---- drawing (class_18.method_841 into the oracle stub's integer canvas) ------------------

class Canvas:
    """RGB canvas with the DoJa stub's blending: ``(c*a + d*(255-a)) // 255`` per channel,
    alpha 0 skipped, transparent source pixels skipped (``Graphics.put`` / ``blit``)."""

    def __init__(self, w=240, h=184, fill=(255, 255, 255)):
        import numpy as np
        self.np = np
        self.w, self.h = w, h
        self.px = np.empty((h, w, 3), dtype=np.int32)
        self.px[:, :] = fill
        self.clip = (0, 0, w, h)
        self._src = {}

    def _region(self, x, y, w, h):
        cx0, cy0, cx1, cy1 = self.clip
        x0, y0 = max(x, cx0), max(y, cy0)
        x1, y1 = min(x + w, cx1), min(y + h, cy1)
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1, y1

    def fill(self, x, y, w, h, r, g, b, a):
        if a == 0 or w <= 0 or h <= 0:
            return
        reg = self._region(x, y, w, h)
        if reg is None:
            return
        x0, y0, x1, y1 = reg
        d = self.px[y0:y1, x0:x1]
        c = self.np.array((r & 255, g & 255, b & 255), dtype=self.np.int32)
        if a == 255:
            d[:] = c
        else:
            d[:] = (c * a + d * (255 - a)) // 255

    def _rgba(self, img):
        key = id(img)
        if key not in self._src:
            self._src[key] = (img, self.np.asarray(img.convert("RGBA"), dtype=self.np.int32))
        return self._src[key][1]

    def blit(self, img, dx, dy, sx, sy, bw, bh, flip=0, alpha=255):
        """``Graphics.drawImage(img, dx, dy, sx, sy, bw, bh)`` with the stub's flip modes
        (4 = 90° counter-clockwise, 6 = clockwise, 7 = transpose, 5 = anti-transpose)."""
        np = self.np
        if img is None or bw <= 0 or bh <= 0 or alpha <= 0:
            return
        a = self._rgba(img)
        H, W = a.shape[:2]
        S = np.zeros((bh, bw, 4), dtype=np.int32)          # out-of-image texels stay transparent
        u0, v0 = max(sx, 0), max(sy, 0)
        u1, v1 = min(sx + bw, W), min(sy + bh, H)
        if u1 > u0 and v1 > v0:
            S[v0 - sy:v1 - sy, u0 - sx:u1 - sx] = a[v0:v1, u0:u1]
        if flip == 1:
            F = S[:, ::-1]
        elif flip == 2:
            F = S[::-1, :]
        elif flip == 3:
            F = S[::-1, ::-1]
        elif flip == 7:
            F = S.transpose(1, 0, 2)
        elif flip == 4:
            F = S.transpose(1, 0, 2)[::-1, :]
        elif flip == 6:
            F = S.transpose(1, 0, 2)[:, ::-1]
        elif flip == 5:
            F = S.transpose(1, 0, 2)[::-1, ::-1]
        else:
            F = S
        fh, fw = F.shape[:2]
        reg = self._region(dx, dy, fw, fh)
        if reg is None:
            return
        x0, y0, x1, y1 = reg
        F = F[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
        d = self.px[y0:y1, x0:x1]
        m = F[:, :, 3] > 0
        if not m.any():
            return
        c = F[:, :, :3]
        if alpha >= 255:
            ea = F[:, :, 3:4]
        else:
            ea = np.full(F.shape[:2] + (1,), alpha, dtype=np.int32)
        out = (c * ea + d * (255 - ea)) // 255
        d[m] = out[m]

    def image(self):
        from PIL import Image
        return Image.fromarray(self.px.astype(self.np.uint8), "RGB")

    def rgb_bytes(self) -> bytes:
        return self.px.astype(self.np.uint8).tobytes()


class JarCrash(Exception):
    """Data the jar cannot draw (it throws; e.g. a sprite attribute byte above 7 indexes
    ``class_18.field_820[8]``).  Raised only by ``strict`` drawing; otherwise such parts
    use the low three bits."""


def draw_picture(cv: Canvas, p: Picture, images: Callable[[int], object], strict: bool = False):
    """``class_18.method_841`` (``field_844`` effects 0 only; the battle uses 1..4 for actors)."""
    if not ((p.slots is not None) or p.kind in (2, 3)):
        return
    if p.flags & 32:
        return
    mirror_screen = 0
    fx = fy = ft = False
    if p.flags & 1:
        mirror_screen = 1
        fx = True
    if p.flags & 2:
        fx = not fx
    if p.flags & 4:
        fy = True
    if p.flags & 8:
        ft = True
        if mirror_screen:
            fx, fy = not fx, not fy
    alpha = p.alpha
    if alpha <= 0:
        return
    x0 = p.x + p.ox
    y0 = p.y + p.oy
    if mirror_screen:
        x0 = 240 - x0
    if p.kind == 0:
        if p.slots is None or p.slots[0] < 0:
            return
        img = images(p.slots[0])
        if img is None:
            return
        x, y, w, h = x0, y0, p.rw, p.rh
        if p.align_x & 2:
            x -= w >> 1
        elif p.align_x & 4:
            x -= w
        if p.align_y & 2:
            y -= h >> 1
        elif p.align_y & 4:
            y -= h
        if w > 0 and h > 0:
            a = (1 if fx else 0) ^ (2 if fy else 0) ^ (4 if ft else 0)
            if x + w >= 0 and x <= 240 and y + h >= 0 and y <= 320:
                cv.blit(img, x, y, p.rx, p.ry, w, h, DOJA_FLIP[a], alpha)
        return
    if p.kind == 1:
        d = p.data
        pa = p.o_anm + _s16(d, p.o_anm + 1 + (p.anim << 1))
        pf = pa + _s16(d, pa + 3 + (p.current_frame() << 1))
        n = d[pf + 1]
        q = pf + 2
        for _ in range(n):
            fl = d[q]
            q += 1
            kind = fl & 3
            attr = 0
            pa_ = 255
            if kind == 0:
                spr = d[q]
                q += 1
                if fl & 8:
                    x = _s8(d[q]) << 3; q += 1
                elif fl & 128:
                    x = _s8(d[q]); q += 1
                else:
                    x = _s16(d, q); q += 2
                if fl & 4:
                    y = _s8(d[q]) << 3; q += 1
                elif fl & 64:
                    y = _s8(d[q]); q += 1
                else:
                    y = _s16(d, q); q += 2
                if fl & 32:
                    attr = d[q]; q += 1
                if fl & 16:
                    pa_ = d[q]; q += 1
                if p.n_images > 1:
                    r = p.o_spr + 1 + spr * 5
                    slot_i = d[r + 4]
                else:
                    r = p.o_spr + 1 + (spr << 2)
                    slot_i = 0
                sx, sy, w, h = d[r], d[r + 1], d[r + 2], d[r + 3]
                if p.slots is None or p.slots[slot_i] < 0:
                    continue
                img = images(p.slots[slot_i])
                if img is None:
                    continue
            elif kind == 1:
                x, y = _s16(d, q), _s16(d, q + 2)
                w, h = d[q + 4], d[q + 5]
                rgb = (d[q + 6], d[q + 7], d[q + 8])
                q += 9
            else:
                continue
            if fx:
                x = -x
                if attr & 4:
                    x -= h
                    attr ^= 2
                else:
                    x -= w
                    attr ^= 1
            if fy:
                y = -y
                if attr & 4:
                    y -= w
                    attr ^= 1
                else:
                    y -= h
                    attr ^= 2
            if ft:
                t = x
                x = y
                y = -t - h if attr & 4 else -t - w
                attr ^= 4
            x += x0
            y += y0
            a2 = jdiv(alpha * pa_, 255)
            vis = (x + h >= 0 and y + w >= 0) if attr & 4 else (x + w >= 0 and y + h >= 0)
            if not (vis and x <= 240 and y <= 320):
                continue
            if attr > 7 and strict:
                raise JarCrash(f"sprite attribute {attr} (animation {p.source}, frame {p.current_frame()})")
            if kind == 0:
                cv.blit(img, x, y, sx, sy, w, h, DOJA_FLIP[attr & 7], a2)
            else:
                if attr & 4:
                    w, h = h, w
                cv.fill(x, y, w, h, rgb[0], rgb[1], rgb[2], a2)
        return
    if p.kind == 2:
        x, y, w, h = x0, y0, p.rw, p.rh
        if p.align_x & 2:
            x -= w >> 1
        elif p.align_x & 4:
            x -= w
        if p.align_y & 2:
            y -= h >> 1
        elif p.align_y & 4:
            y -= h
        c = p.color
        cv.fill(x, y, w, h, (c >> 24) & 255, (c >> 16) & 255, (c >> 8) & 255, alpha)


def draw(engine: Engine, images: Callable[[int], object], cv: Canvas, strict: bool = False,
         actors: bool = True, flash: bool = True):
    """``method_599(field_534, 184, 0)`` + ``method_627`` + ``class_0.method_3``: the flash
    fill (priority 0, enqueued first) and every picture, by priority bucket 0..11.
    ``actors`` / ``flash`` False leave out the actors' own pictures / the background flash."""
    items: List[Tuple[int, int, object]] = []
    fl = engine.flash_fill() if flash else None
    if fl is not None:
        items.append((0, 0, fl))
    skip = set() if actors else {id(o.pic) for o in engine.objects if o.actor}
    for k, p in enumerate(engine.draw_list()):
        if id(p) in skip:
            continue
        items.append((p.prio, k + 1, p))
    for _prio, _o, it in sorted(items, key=lambda t: (t[0], t[1])):
        if isinstance(it, tuple):
            r, g, b, a = it
            cv.fill(0, 0, 240, 184, r, g, b, a)
        else:
            draw_picture(cv, it, images, strict)


_SOURCES: Dict[int, tuple] = {}


def render(engine: Engine, images: Callable[[int], object], background=(255, 255, 255), as_canvas=False,
           strict: bool = False, actors: bool = True, flash: bool = True):
    """One battle-area frame (240 × 184) over ``background``; a PIL image (or the Canvas)."""
    cv = Canvas(240, 184, background)
    cv._src = _SOURCES
    if len(_SOURCES) > 4096:
        _SOURCES.clear()
    draw(engine, images, cv, strict, actors, flash)
    return cv if as_canvas else cv.image()


class PackImages:
    """Image slot -> RGBA picture, from a chapter's Mobile files (``ffd.mobile.images``).

    ``jar_empty=True`` loads what the handset loads for an *empty* entry: ``class_2.method_45``
    checks the sub-table at the entry's offset, which for an empty entry is the next entry's,
    so the next non-empty entry's picture appears (``chpk`` sheets fall back to entry 2
    instead, ``method_646``).  ``False`` gives nothing for an empty entry."""

    def __init__(self, files, engine: Engine, jar_empty: bool = True):
        from .images import bip_groups
        self.files = files
        self.engine = engine
        self.jar_empty = jar_empty
        self._bip = bip_groups(files["bip.dat"]) if files.get("bip.dat") else None
        self._cache = {}

    def __call__(self, slot: int):
        ref = self.engine.slots.get(slot)
        if ref is None:
            return None
        key = (ref.pack, ref.entry, ref.palette)
        if key not in self._cache:
            from .images import entry_image
            entry = ref.entry
            if ref.pack.startswith("bip"):
                pack = self._bip[int(ref.pack[3:])] if self._bip else None
            elif ref.pack == "img_etc":
                pack = self.files.get("img_etc.dat")
            elif ref.pack == "ene":
                pack = self.files.get("ene.dat")
            else:
                pack = self.files.get("chpk.dat")
                if pack and not _has_entry(pack, entry):
                    entry = 2                     # method_646: a missing sheet falls back to entry 2
            if pack and self.jar_empty:
                entry = jar_entry(pack, entry)
            try:
                self._cache[key] = entry_image(pack, entry, ref.palette) if pack else None
            except Exception:
                self._cache[key] = None
        return self._cache[key]

    def exists(self, ref: ImageRef) -> bool:
        """Whether the jar could load ``ref`` (an effect naming a missing picture fails to start)."""
        old = self.engine.slots.get(-1)
        self.engine.slots[-1] = ref
        try:
            return self(-1) is not None
        finally:
            if old is None:
                del self.engine.slots[-1]
            else:
                self.engine.slots[-1] = old


def jar_entry(pack: bytes, entry: int) -> int:
    """The entry whose picture ``class_2.method_46`` really loads for ``entry`` (the next
    non-empty one when ``entry`` is empty; ``entry`` itself when none follows)."""
    n = _u32(pack, 0) // 4 - 1
    e = entry
    while 0 <= e < n and not _has_entry(pack, e):
        e += 1
    return e if 0 <= e < n else entry


def _has_entry(pack: bytes, entry: int) -> bool:
    p = entry << 2
    if p + 8 > len(pack):
        return False
    return _u32(pack, p + 4) - _u32(pack, p) > 0
