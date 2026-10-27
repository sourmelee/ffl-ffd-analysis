"""Effect layer evaluation per tick — ``MtxEfcData::SetViewParam`` and its helpers.

Executable model of the original Android code, ARM-verified byte for byte on the whole
0xb4-byte ``KeyFrameParam`` of every layer by ``tools/effect_oracle.py keyframe`` (spec:
``docs/formats/effects.md`` §3).  Input: one effect record of ``btlefc_sp.dat`` (self-relative
offsets, 24 sections), the frame number ``(int)elapsed`` of its MtxEfcCtrl, the controller's view
size (+0x110) and its base / target MtxObjCtrl (current position +0x1c, size +0x64) plus the
positions captured when the effect started (+0x140 / +0x14c).

Record layout (section index → content; all little-endian):

====  ==========================================================================
 0    duration (i32), layer count (i32)
 1    layers, 16 B: type (0 drawable, 1 event), kind, a, b, track count, first track,
      child flag (+0xc: inherit the previous parent layer's anchor), pad
 2    tracks, 10 B: channel id (unused by the engine), key count, first key,
      loop count, first loop — a layer's track *i* drives channel *i*
 3    keys, 6 B: frame, interpolation (0 step, 1 linear), value index
 4    loops, 6 B: start, end, limit
 6    kind-1 (image) content, 24 B · 8 kind-3 (animation) content, 16 B ·
      9 kind-4 (nested effect) content, 16 B · 10 kind-5 (rectangle) content, 20 B ·
      12 kind-7 (circle) content, 24 B
13    anchors, 4 B · 14 positions, vec3 · 15 polar offsets (angle, radius x, radius y) ·
16    rotation, f32 · 17 scale, vec3 · 18 colour, 4 × f32 · 19 blend mode, i32
20/22 event-layer colours / values · 23 variant count
====  ==========================================================================

Channels (track index): 0 content, 1 anchor, 2 position, 3 polar offset, 4 colour, 5 scale,
6 rotation (degrees), 7 blend mode.

Arithmetic is IEEE single precision and the compiler's fused multiply-adds are kept
(``fma32``): interpolation ``a + w·(b − a)`` and the polar offset are single-rounded.
"""
from __future__ import annotations

import math
import struct
from fractions import Fraction

KFP_SIZE = 0xb4

# ------------------------------------------------------------ f32 arithmetic ----


def f32(x: float) -> float:
    """Round to binary32 (overflow → ±inf, as the FPU does)."""
    try:
        return struct.unpack('<f', struct.pack('<f', x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def _round_f32(fr: Fraction) -> float:
    """Exact rational → nearest-even binary32 (no double rounding)."""
    if fr == 0:
        return 0.0
    s = -1.0 if fr < 0 else 1.0
    a = abs(fr)
    e = a.numerator.bit_length() - a.denominator.bit_length()
    if Fraction(2) ** e > a:
        e -= 1
    e = max(e, -126)                         # subnormals share the minimum exponent
    scaled = a / (Fraction(2) ** (e - 23))
    q, r = divmod(scaled.numerator, scaled.denominator)
    half = Fraction(r, scaled.denominator)
    if half > Fraction(1, 2) or (half == Fraction(1, 2) and q & 1):
        q += 1
    v = q * 2.0 ** (e - 23)
    return s * f32(v) if v < 3.4028235677973366e38 else s * math.inf


def fma32(a: float, b: float, c: float) -> float:
    """``fmadd``: a·b + c rounded once (non-finite operands follow IEEE)."""
    if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(c)):
        return f32(a * b + c)
    return _round_f32(Fraction(a) * Fraction(b) + Fraction(c))


def fms32(a: float, b: float, c: float) -> float:
    """``fmsub``: c − a·b rounded once."""
    if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(c)):
        return f32(c - a * b)
    return _round_f32(Fraction(c) - Fraction(a) * Fraction(b))


def trunc_i32(x: float) -> int:
    """``fcvtzs`` to 32 bits (saturating, NaN → 0)."""
    if x != x:
        return 0
    if x >= 2 ** 31:
        return 2 ** 31 - 1
    if x <= -2 ** 31:
        return -2 ** 31
    return int(x)


def _cmod(a: int, b: int) -> int:
    return a - int(a / b) * b if a >= 0 else -((-a) % b)


# ------------------------------------------------------------- sine table ----
class SineTable:
    """``SinToDeg`` / ``CosToDeg``: a 721-entry table of sin over 0..90° in 1/8° steps (ELF
    0x317480).  About 42 % of the shipped values differ from f32(sin) in the last digits, so
    exactness needs the table extracted from your own libjniproxy.so (``from_so``)."""

    def __init__(self, table):
        assert len(table) == 721
        self.t = [f32(x) for x in table]

    @classmethod
    def from_so(cls, so: bytes, off: int = 0x317480):
        return cls(struct.unpack_from('<721f', so, off))

    @classmethod
    def approximate(cls):
        return cls([math.sin(i * math.pi / 1440) for i in range(721)])

    def _look(self, i: int) -> float:
        i = _cmod(i, 0xb40)
        u = i % 0xb40
        if u <= 0x5a0:
            return self.t[u if u < 0x2d1 else 0x5a0 - u]
        return -self.t[u - 0x5a0 if u <= 0x86f else 0xb40 - u]

    def sin(self, deg: float) -> float:
        return self._look(trunc_i32(f32(f32(deg) * 8.0)))

    def cos(self, deg: float) -> float:
        return self._look(trunc_i32(f32(f32(90.0 - f32(deg)) * 8.0)))


# ---------------------------------------------------------------- record ----
class EffectData:
    """One effect record (``bytes`` starting at the record's section table)."""

    def __init__(self, raw: bytes, base: int = 0):
        self.raw, self.base = raw, base
        self.sec = struct.unpack_from('<24i', raw, base)
        self.duration, self.nlayers = struct.unpack_from('<2i', raw, base + self.sec[0])

    def _at(self, sec, stride, idx, fmt):
        return struct.unpack_from(fmt, self.raw, self.base + self.sec[sec] + stride * idx)

    def layer(self, i):
        return self._at(1, 16, i, '<8h')

    def track(self, j):
        return self._at(2, 10, j, '<5h')

    def key(self, k):
        return self._at(3, 6, k, '<3h')

    def loop(self, k):
        return self._at(4, 6, k, '<3h')

    def blob(self, sec, stride, idx, n):
        o = self.base + self.sec[sec] + stride * idx
        return self.raw[o:o + n]

    def floats(self, sec, stride, idx, n):
        return list(self._at(sec, stride, idx, f'<{n}f'))


# ---------------------------------------------------------------- params ----
class KeyFrameParam:
    """The 0xb4-byte per-layer state (``MtxEfcCtrl`` +0x108, one per layer)."""

    def __init__(self):
        self.b = bytearray(KFP_SIZE)

    def gf(self, o):
        return struct.unpack_from('<f', self.b, o)[0]

    def sf(self, o, v):
        struct.pack_into('<f', self.b, o, v)

    def gi(self, o):
        return struct.unpack_from('<i', self.b, o)[0]

    def si(self, o, v):
        struct.pack_into('<i', self.b, o, v)

    def gh(self, o):
        return struct.unpack_from('<h', self.b, o)[0]


class ObjView:
    """What ``CalcAnchorPosition`` reads of a base / target MtxObjCtrl."""

    def __init__(self, x=0.0, y=0.0, w=32.0, h=48.0):
        self.x, self.y, self.w, self.h = f32(x), f32(y), f32(w), f32(h)


class View:
    """The controller's side of SetViewParam: view size (+0x110), base / target objects (+0x130 /
    +0x138, ``None`` = NULL), their positions captured at start (+0x140 / +0x14c), the nested flag
    (+0x1b: anchors are ignored)."""

    def __init__(self, w=640, h=384, base=None, target=None, base_cap=(0.0, 0.0), target_cap=(0.0, 0.0),
                 nested=False, sine: SineTable = None):
        self.w, self.h = w, h
        self.base, self.target = base, target
        self.base_cap = tuple(f32(v) for v in base_cap)
        self.target_cap = tuple(f32(v) for v in target_cap)
        self.nested = nested
        self.sine = sine or SineTable.approximate()


def _half(n: int) -> int:
    return (n + 1 if n < 0 else n) >> 1


def calc_anchor(v: View, a: bytes):
    """``MtxEfcData::CalcAnchorPosition`` → (x, y) relative to the view centre.  Anchor bytes:
    x source, x alignment, y source, y alignment; source 0 screen, 1/5 base object (current),
    2/6 target object (current), 3 base / 4 target at start; alignment 0/1/2 = min / centre / max
    edge of that reference (screen: 0 / centre / full size; object: ± half its size)."""
    out = []
    for axis, (src, align) in enumerate(((a[0], a[1]), (a[2], a[3]))):
        full = v.w if axis == 0 else v.h
        r = f32(float(-_half(full)))
        size = 0.0
        if src == 0:
            r = f32(r + f32(float(_half(full))))
            size = f32(float(full))
        elif src in (1, 5, 2, 6, 3, 4):
            obj = v.base if src in (1, 5, 3) else v.target
            if obj is not None:
                if src in (3, 4):
                    ref = (v.base_cap if src == 3 else v.target_cap)[axis]
                else:
                    ref = obj.x if axis == 0 else obj.y
                r = f32(ref + r)
                size = obj.w if axis == 0 else obj.h
        sa = align - 256 if align > 127 else align
        out.append(f32(r + f32(f32(size * float(sa - 1)) * 0.5)))
    return out


# -------------------------------------------------------------- evaluation ----
CONTENT = {1: (6, 0x18), 3: (8, 0x10), 4: (9, 0x10), 5: (10, 0x14), 7: (12, 0x18)}


def _set_key(d: EffectData, v: View, kp: KeyFrameParam, kind: int, ch: int, k: int) -> None:
    """``SetKeyViewParam``: copy the value of key ``k`` into channel ``ch``."""
    val = d.key(k)[2]
    if ch == 0:
        if kind in CONTENT:
            sec, n = CONTENT[kind]
            kp.b[0:n] = d.blob(sec, n, val, n)
    elif ch == 1:
        a = d.blob(13, 4, val, 4)
        kp.b[0x40:0x44] = a
        x, y = calc_anchor(v, a)
        kp.sf(0x98, x); kp.sf(0x9c, y); kp.sf(0xa0, 0.0)
        kp.b[0xb0] = 1
    elif ch == 2:
        kp.b[0x44:0x50] = d.blob(14, 12, val, 12)
    elif ch == 3:
        kp.b[0x50:0x5c] = d.blob(15, 12, val, 12)
    elif ch == 4:
        kp.b[0x6c:0x7c] = d.blob(18, 16, val, 16)
    elif ch == 5:
        kp.b[0x60:0x6c] = d.blob(17, 12, val, 12)
    elif ch == 6:
        kp.b[0x5c:0x60] = d.blob(16, 4, val, 4)
    elif ch == 7:
        kp.b[0x7c:0x80] = d.blob(19, 4, val, 4)


def _lerp(src, dst, w):
    return [fma32(w, f32(b - a), a) for a, b in zip(src, dst)]


def _interpolate(d: EffectData, v: View, kp: KeyFrameParam, kind: int, ch: int, k: int, f: int) -> None:
    """``SetKeyViewInterpolateParam`` — only for interpolation flag 1; the destination is the
    *next key* for channels 0 and 1 but the *next table entry* (value + 1) for 2–6."""
    fr, ip, val = d.key(k)
    if ch > 6:
        return
    if ch == 0 and kind not in (5, 7):
        return
    if ip != 1:
        raise NotImplementedError(f'interpolation flag {ip}: the original reads uninitialised stack')
    nfr, _nip, nval = d.key(k + 1)
    w = f32(f32(float(f - fr)) / f32(float(nfr - fr)))
    if ch == 0 and kind == 7:
        src = [kp.gf(8), f32(float(kp.gi(0xc))), kp.gf(0x10), kp.gf(0x14)]
        r = struct.unpack_from('<fifi', d.blob(12, 0x18, nval, 0x18), 8)
        dst = [r[0], f32(float(r[1])), r[2], struct.unpack_from('<f', d.blob(12, 0x18, nval, 0x18), 0x14)[0]]
        o = _lerp(src, dst, w)
        kp.sf(8, o[0]); kp.si(0xc, trunc_i32(o[1])); kp.sf(0x10, o[2]); kp.sf(0x14, o[3])
    elif ch == 0:
        src = [kp.gf(8), kp.gf(0xc), kp.gf(0x10)]
        dst = list(struct.unpack_from('<3f', d.blob(10, 0x14, nval, 0x14), 8))
        o = _lerp(src, dst, w)
        kp.sf(8, o[0]); kp.sf(0xc, o[1]); kp.sf(0x10, o[2])
    elif ch == 1:
        src = [kp.gf(0x98), kp.gf(0x9c), kp.gf(0xa0)]
        x, y = calc_anchor(v, d.blob(13, 4, nval, 4))
        o = _lerp(src, [x, y, 0.0], w)
        kp.sf(0x98, o[0]); kp.sf(0x9c, o[1]); kp.sf(0xa0, o[2])
    else:
        sec, n, off = {2: (14, 3, 0x44), 3: (15, 3, 0x50), 4: (18, 4, 0x6c), 5: (17, 3, 0x60), 6: (16, 1, 0x5c)}[ch]
        a = d.floats(sec, 4 * n, val, n)
        b = d.floats(sec, 4 * n, val + 1, n)
        for i, x in enumerate(_lerp(a, b, w)):
            kp.sf(off + 4 * i, x)


def _loop_frame(d: EffectData, tr, f: int) -> int:
    for li in range(tr[3]):
        start, end, limit = d.loop(tr[4] + li)
        if f < start:
            break
        ln = end - start
        if ln != 0 and start <= end and (limit < 1 or f <= limit):
            q = int((f - start) / ln)
            f = (f - start) - q * ln + start
    return f


def _find_key(d: EffectData, tr, f: int):
    n, first = tr[1], tr[2]
    if n <= 0:
        return None
    lo, hi = first, first + n
    while True:
        if hi <= lo:
            if lo == first or lo - 1 < 0:
                return None
            return lo - 1
        s = lo + hi
        mid = (s + 1 if s < 0 else s) >> 1
        kf = d.key(mid)[0]
        if kf - f < 1:
            lo = mid + 1
        else:
            hi = mid
        if kf == f:
            return mid if mid >= 0 else None


def set_view_param(d: EffectData, kps: list, frame: int, v: View) -> list:
    """``MtxEfcData::SetViewParam`` for one controller tick (``frame`` = (int)elapsed; event
    layers are ignored in the field — the event controller is NULL).  Updates ``kps`` (one
    KeyFrameParam per layer) and returns, per layer, whether channel 0 found a key (the flag
    that drives the bound-object update)."""
    found = []
    for li in range(d.nlayers):
        L = d.layer(li)
        if L[0] != 0:
            found.append(False)
            continue
        kp = kps[li]
        b = kp.b
        struct.pack_into('<I', b, 0x40, 0x1000100)
        b[0x00:0x40] = bytes(0x40)
        b[0x44:0x50] = bytes(12)
        kp.sf(0x50, 0.0)
        b[0x54:0x5c] = bytes(8)
        kp.sf(0x5c, 0.0)
        struct.pack_into('<3f', b, 0x60, 1.0, 1.0, 1.0)
        b[0x98:0xb0] = bytes(0x18)
        kp.si(0x7c, 1)
        struct.pack_into('<4f', b, 0x6c, 1.0, 1.0, 1.0, 1.0)
        b[0xb0] = 0
        kp.sf(0x90, 0.0)
        got = False
        for ch in range(L[4]):
            tr = d.track(L[5] + ch)
            f = _loop_frame(d, tr, frame)
            k = _find_key(d, tr, f)
            if k is None:
                continue
            if v.nested and ch == 1:
                continue
            _set_key(d, v, kp, L[1], ch, k)
            fr, ip, _val = d.key(k)
            if ip != 0 and fr < f and k + 1 < tr[2] + tr[1]:
                _interpolate(d, v, kp, L[1], ch, k, f)
            if ch == 0:
                got = True
                kp.sf(0x94, f32(float(fr)))
                kp.sf(0x90, f32(float(f)))
        # final position = position + polar offset (fused)
        b[0xa4:0xb0] = b[0x44:0x50]
        rx, ry, ang = kp.gf(0x54), kp.gf(0x58), kp.gf(0x50)
        if rx != 0.0:
            kp.sf(0xa4, fma32(rx, v.sine.cos(ang), kp.gf(0xa4)))
        if ry != 0.0:
            kp.sf(0xa8, fms32(ry, v.sine.sin(ang), kp.gf(0xa8)))
        found.append(got)
    return found


# -------------------------------------------------------------------- draw ----
DEG2RAD = f32(0.017453292)


def from_rgba(c: int):
    """``color4f::FromRGBA``: 0xRRGGBBAA → floats /255."""
    c &= 0xffffffff
    return [f32(f32(float(v)) / 255.0) for v in (c >> 24, (c >> 16) & 0xff, (c >> 8) & 0xff, c & 0xff)]


def to_rgba(col) -> int:
    """``color4f::ToRGBA``: ``(int)(r·255) << 24 | (int)(g·255) << 16 | (int)(b·255) << 8 | (int)(a·255)``
    — no clamping or masking, so out-of-range channels bleed into their neighbours."""
    r, g, b, a = (trunc_i32(f32(x * 255.0)) for x in col)
    return ((r << 24) | ((g << 16) & 0xffffffff) | ((b << 8) & 0xffffffff) | (a & 0xffffffff)) & 0xffffffff


class DrawCtrl:
    """The MtxEfcCtrl fields ``MtxEfcData::Draw`` reads: view (+0x110), position (+0x20),
    flip (+0x2c, 1 when the base object is mirrored), colour (+0x30 RGBA, −1 = white),
    nested (+0x1b), variant (+0x118), matrix (``True``: the field passes FieldClass+0xdbd0 and
    the layer position goes through SetTransposeMatrix), and per layer what is bound:
    image (kind 1), MtxAnmCtrl (kind 3), nested controller (kind 4)."""

    def __init__(self, w=640, h=384, pos=(0.0, 0.0, 0.0), flip=0, color=0xffffffff, nested=False,
                 variant=-1, matrix=True, bound=None):
        self.w, self.h, self.pos, self.flip, self.color = w, h, pos, flip, color
        self.nested, self.variant, self.matrix = nested, variant, matrix
        self.bound = bound or {}


def draw_ops(d: EffectData, kps: list, c: DrawCtrl, tag_layers: bool = False) -> list:
    """``MtxEfcData::Draw`` as an ordered list of graphics operations (the matrix stack is the
    field's centred 2D ortho: x right, y down, (0, 0) = screen centre).  Kind-3 layers emit
    ``('anm', layer, anime_id, frame, flip, rgba)`` — the MtxAnmCtrl fields set right before
    ``MtxAnmCtrl::Draw``.  Nested (kind 4) layers and the variant environment colour are not
    modelled (raise).  *tag_layers* adds a ``('layer', k)`` marker before each drawn layer (for
    ``ffd.images.graphics3d.apply_efc_ops``)."""
    ops = [('push',)]
    x, y, z = c.pos
    if not c.nested:
        x = f32(x + f32(float(_half(c.w))))
        y = f32(y + f32(float(_half(c.h))))
    ops.append(('translate', x, y, z))
    base_col = from_rgba(c.color)
    parent = None
    for li in range(d.nlayers):
        L = d.layer(li)
        if L[0] != 0:
            continue
        if c.variant >= 0 and not c.nested:
            raise NotImplementedError('variant environment colour')
        kp = kps[li]
        col = list(base_col)
        if tag_layers:
            ops.append(('layer', li))
        ops.append(('push',))
        ops.append(('blend', kp.gi(0x7c)))
        child = L[6] != 0
        if child and li > 1:
            p = parent
            if not c.nested and p is not None and p.b[0xb0]:
                ops.append(('translate', p.gf(0x98), p.gf(0x9c), p.gf(0xa0)))
            ops.append(('flip', c.flip))
            ops.append(('translate', *(p.gf(o) if p else 0.0 for o in (0xa4, 0xa8, 0xac))))
            ops.append(('rotate', f32((p.gf(0x5c) if p else 0.0) * DEG2RAD)))
            ops.append(('scale', *((p.gf(o) if p else 1.0) for o in (0x60, 0x64, 0x68)), 1.0))
            pc = [p.gf(o) for o in (0x6c, 0x70, 0x74, 0x78)] if p else [1.0] * 4
            col = [f32(a * b) for a, b in zip(pc, col)]
        if not c.nested and kp.b[0xb0]:
            ops.append(('translate', kp.gf(0x98), kp.gf(0x9c), kp.gf(0xa0)))
        if not child or li == 0:
            ops.append(('flip', c.flip))
        ops.append(('transpose' if c.matrix else 'translate', kp.gf(0xa4), kp.gf(0xa8), kp.gf(0xac)))
        ops.append(('rotate', f32(kp.gf(0x5c) * DEG2RAD)))
        ops.append(('scale', kp.gf(0x60), kp.gf(0x64), kp.gf(0x68), 1.0))
        col = [f32(kp.gf(o) * v) for o, v in zip((0x6c, 0x70, 0x74, 0x78), col)]
        kind = L[1]
        alpha = col[3]
        vis = kp.gi(0) == 1 and alpha > 0.0
        if kind == 1 and vis and c.bound.get(li):
            w_, h_ = kp.gf(0xc), kp.gf(0x10)
            ops.append(('image', f32(w_ * -0.5), f32(h_ * -0.5), w_, h_, kp.gf(4), kp.gf(8), kp.gi(0x14), to_rgba(col)))
        elif kind == 3 and vis and c.bound.get(li):
            fr = f32(float(kp.gh(8)))
            if kp.gh(4) == 0:
                fr = fma32(kp.gf(0xc), f32(kp.gf(0x90) - kp.gf(0x94)), fr)
            ops.append(('anm', li, kp.gh(6), fr, kp.gh(0xa), to_rgba(col)))
        elif kind == 4 and not c.nested and vis and c.bound.get(li):
            raise NotImplementedError('nested effect layer draw')
        elif kind == 5 and vis:
            w_, h_ = kp.gf(8), kp.gf(0xc)
            ops.append(('rect_fill' if kp.gi(4) else 'rect', trunc_i32(f32(w_ * -0.5)), trunc_i32(f32(h_ * -0.5)),
                        trunc_i32(w_), trunc_i32(h_), to_rgba(col)))
        elif kind == 7 and vis:
            if kp.gi(4) == 0:
                ops.append(('circle', kp.gf(8), kp.gi(0xc), to_rgba(col)))
            else:
                inner = [col[0], col[1], col[2], f32(kp.gf(0x14) * alpha)]
                outer = [col[0], col[1], col[2], f32(kp.gf(0x10) * alpha)]
                ops.append(('circle_fill', kp.gf(8), to_rgba(outer), to_rgba(inner), kp.gi(0xc)))
        ops.append(('pop',))
        if not child:
            parent = kp
    ops.append(('blend', 1))
    ops.append(('pop',))
    return ops
