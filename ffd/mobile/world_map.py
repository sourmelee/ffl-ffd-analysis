"""FFL Mobile's 3D field (the 3D view ``field_303`` = 1 that op 0x42 switches on — the world
maps, map flag 0x800): camera, fog, the curved ground, the billboard charas and their camera
animations.

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the
jar under the JVM oracle, ``tools/mobile_screen_oracle.py`` part ``world``).  ``i`` =
decompile ``class_10``; some of its methods decompile with merged variables (``method_365``,
``method_373``), the model follows the bytecode.

The DoJa 3D maths (``util3d.Transform`` / ``Vector3D`` / ``FastMath``) is the oracle's stand-in
(Java ``float`` arithmetic, ``StrictMath`` for sin / cos / tan of degrees); :class:`Vec` and
:class:`Mat` mirror it operation for operation.  What is the game's own is everything around
it: the numbers it feeds in and the order of the calls.

* **Camera** (``method_509``): ``setPerspectiveView(1, 1000, 45)``; distance d = 160 /
  tan 22.5° · zoom / 4096 (zoom ``field_422[0]``, 4096 = 1); the eye (0, cos(90 − tilt)·d,
  −sin(90 − tilt)·d − height) looks at (0, 0, −height) (tilt ``field_421[0]`` degrees,
  height = the camera chara's word 5); the up vector is v × (v × z) of the view direction v
  ((0, −1, 0) looking straight down); ``setTransform(lookAt)``; the billboard matrix is its
  transpose without translation; linear fog from d to d + sin(const[157])·160 in
  ``field_419`` (const[164..166], op 0x6e), mode 81.
* **Ground** (``method_365``, per enabled layer): 16 px rows from the camera's far edge to
  its near edge, each bent down a sphere — z = −(sin(80 − y·10/160°)·R − R·sin 80°)·sin(tilt),
  R = 160 / cos 80° — and as wide as the view cone at that depth (``method_514`` ..
  ``method_519``); one quad per cell with a chip (not chip 0 of sheet 0), the texture inset by
  one texel, the first row clipped to the sub-cell scroll; the quads go into up to six
  128-quad primitives, one run per sheet texture, rendered then flushed.
* **Charas** (``method_372`` / ``method_510``..``method_512``): shown when inside the view cone
  (``method_370``), sorted as in 2D; each a billboard of its picture's current part
  (``class_18.method_842``) lifted by the ground's bend, pushed back by a depth from the layer
  and kind, faded with distance near the far edge, its shadow first (flag 8) and a half-alpha
  wading copy (attribute 256).
* **Camera animations** (ops 0x43 tilt [angle, frames, wait], 0x72 zoom [z, frames, wait]
  → 2048 + z·2048/128; clamped to const[153..154] / s16 const[158..161]): each frame the value
  moves by the increments of (target − start)·t / N; at the end triggers (24, 0) / (33, 0).
"""

from __future__ import annotations

import math
import struct
from typing import Callable, List, Optional, Sequence

from ffd.mobile.field_screen import jdiv, jmod, s32, f2i

TAN_22_5 = None


def f32(v: float) -> float:
    return struct.unpack("<f", struct.pack("<f", v))[0]


def fbits(v: float) -> str:
    return struct.pack(">f", v).hex()


def sin_d(deg) -> float:
    return f32(math.sin(math.radians(f32(deg))))


def cos_d(deg) -> float:
    return f32(math.cos(math.radians(f32(deg))))


def tan_d(deg) -> float:
    return f32(math.tan(math.radians(f32(deg))))


def sqrt_f(v) -> float:
    return f32(math.sqrt(f32(v)))


def fadd(a, b):
    return f32(a + b)


def fsub(a, b):
    return f32(a - b)


def fmul(a, b):
    return f32(a * b)


def fdiv(a, b):
    if b == 0:
        if a == 0 or a != a:
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1.0, b)
    return f32(a / b)


class Vec:
    """``util3d.Vector3D`` (the stand-in)."""

    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = f32(x), f32(y), f32(z)

    def set(self, x, y, z):
        self.x, self.y, self.z = f32(x), f32(y), f32(z)

    def copy(self) -> "Vec":
        return Vec(self.x, self.y, self.z)

    def normalize(self):
        l2 = fadd(fadd(fmul(self.x, self.x), fmul(self.y, self.y)), fmul(self.z, self.z))
        n = f32(math.sqrt(l2))
        if n != 0:
            self.x, self.y, self.z = fdiv(self.x, n), fdiv(self.y, n), fdiv(self.z, n)

    def cross(self, v: "Vec"):
        nx = fsub(fmul(self.y, v.z), fmul(self.z, v.y))
        ny = fsub(fmul(self.z, v.x), fmul(self.x, v.z))
        nz = fsub(fmul(self.x, v.y), fmul(self.y, v.x))
        self.set(nx, ny, nz)

    def dot(self, v: "Vec") -> float:
        return fadd(fadd(fmul(self.x, v.x), fmul(self.y, v.y)), fmul(self.z, v.z))


class Mat:
    """``util3d.Transform`` (the stand-in: row-major, float)."""

    def __init__(self):
        self.m = [0.0] * 16
        self.identity()

    def identity(self):
        self.m = [1.0 if i % 5 == 0 else 0.0 for i in range(16)]

    def set_from(self, t: "Mat"):
        self.m = list(t.m)

    def multiply(self, t: "Mat"):
        r = [0.0] * 16
        for i in range(4):
            for j in range(4):
                s = 0.0
                for k in range(4):
                    s = fadd(s, fmul(self.m[i * 4 + k], t.m[k * 4 + j]))
                r[i * 4 + j] = s
        self.m = r

    def transpose(self):
        m = self.m
        for i in range(4):
            for j in range(i + 1, 4):
                m[i * 4 + j], m[j * 4 + i] = m[j * 4 + i], m[i * 4 + j]

    def translate(self, x, y, z):
        t = Mat()
        t.m[3], t.m[7], t.m[11] = f32(x), f32(y), f32(z)
        self.multiply(t)

    def scale(self, x, y, z):
        t = Mat()
        t.m[0], t.m[5], t.m[10] = f32(x), f32(y), f32(z)
        self.multiply(t)

    def look_at(self, pos: Vec, look: Vec, up: Vec):
        f = Vec(fsub(look.x, pos.x), fsub(look.y, pos.y), fsub(look.z, pos.z))
        f.normalize()
        s = f.copy()
        s.cross(up)
        s.normalize()
        u = s.copy()
        u.cross(f)
        self.identity()
        m = self.m
        m[0], m[1], m[2], m[3] = s.x, s.y, s.z, -s.dot(pos)
        m[4], m[5], m[6], m[7] = u.x, u.y, u.z, -u.dot(pos)
        m[8], m[9], m[10], m[11] = -f.x, -f.y, -f.z, f.dot(pos)

    def bits(self) -> List[str]:
        return [struct.pack(">f", v).hex() for v in self.m]


class World3D:
    """The 3D field's state: tilt / zoom animations (``field_421`` / ``field_422``), the
    camera chara's height (``field_411``), the fog colour (``field_419``), field_constant, the
    camera (``field_409``, ``field_412``, eye / look / up, ``field_403`` view, ``field_404``
    billboard, ``field_420`` fog end) and the 2D world it stands on (``field_layers``)."""

    def __init__(self, tilt, zoom, height, fog_colour, const):
        self.tilt: List[int] = list(tilt)
        self.zoom: List[int] = list(zoom)
        self.height, self.fog_colour, self.const = height, fog_colour, const
        self.dist = fdiv(160.0, tan_d(22.5))       # field_409
        self.base = fdiv(160.0, tan_d(22.5))       # field_410
        self.bend = 0                               # field_412
        self.eye, self.look, self.up = Vec(), Vec(), Vec()
        self.view, self.board = Mat(), Mat()
        self.fog_end = 0.0


def camera(w: World3D, log: list, target: str) -> None:
    """``method_509(g)``."""
    tilt, zoom, h = w.tilt[0], w.zoom[0], w.height
    log.append([target, "setPerspectiveView", fbits(1.0), fbits(1000.0), fbits(45.0)])
    w.dist = fdiv(fmul(fdiv(160.0, tan_d(22.5)), float(zoom)), 4096.0)
    a = float(s32(90 - tilt))
    w.eye.set(0.0, fmul(cos_d(a), w.dist), fsub(fmul(-sin_d(a), w.dist), float(h)))
    w.look.set(0.0, 0.0, float(-h))
    v = Vec(fsub(w.look.x, w.eye.x), fsub(w.look.y, w.eye.y), fsub(w.look.z, w.eye.z))
    v.normalize()
    if v.x == 0.0 and v.y == 0.0:
        w.up.set(0.0, -1.0, 0.0)
    else:
        side = v.copy()
        side.cross(Vec(0.0, 0.0, 1.0))
        w.up = v.copy()
        w.up.cross(side)
    w.view.look_at(w.eye, w.look, w.up)
    log.append([target, "setTransform", w.view.bits()])
    w.board.set_from(w.view)
    w.board.transpose()
    for i in (3, 7, 11, 12, 13, 14):
        w.board.m[i] = 0.0
    w.fog_end = fadd(w.dist, fmul(sin_d(float(w.const[157])), 160.0))
    log.append([target, "setFog", [81, fbits(w.dist), fbits(w.fog_end), s32(w.fog_colour)]])


# ----------------------------------------------------------- the view cone ---
def _far_rows(w: World3D) -> int:                     # method_519(method_517())
    v = f2i(fdiv(fmul(sin_d(float(w.tilt[0])), float(w.bend)), 2.0))
    return (jdiv(s32(s32(160 + w.bend + v + 24) * w.zoom[0]) >> 12, 16) << 4) + 8


def _depth(w: World3D, cy, ybase) -> int:              # method_514(method_513(cy, ybase))
    d = f2i(fsub(float(s32(ybase - cy)), w.eye.y))
    t = fadd(float(s32(d * d)), fmul(w.eye.z, w.eye.z))
    r = fsub(fmul(sqrt_f(fdiv(t, 100.0)), 10.0), fadd(w.dist, float(w.height)))
    return jdiv(f2i(r), 38) << 4


def _half_width(w: World3D, depth, cy, ybase, y) -> int:   # method_518(method_516(...))
    v = s32(f2i(fmul(float(depth), sin_d(float(w.tilt[0])))) * s32(y - cy))
    v = jdiv(v, s32(ybase - cy))
    v = jdiv(s32(v * 3), 2) if y < cy else jdiv(s32(v << 1), 3)
    return s32(s32(120 + w.bend + v + 16) * w.zoom[0]) >> 12


def _sphere(r, rs, s, y) -> int:
    return -f2i(fmul(fsub(fmul(sin_d(float(s32(80 - jdiv(s32(y * 10), 160)))), float(r)), float(rs)), s))


def ground(w: World3D, wd, sc, log: list, target: str, tex_name: Callable[[int], Optional[str]]) -> None:
    """``method_365(g)``: the ground quads of each enabled layer (``wd``: ``LayerWorld``;
    *tex_name(sheet)*: the sheet's texture or None)."""
    from ffd.mobile.field_layers import value
    for L in (0, 1):
        if not wd.flag(1 << L):
            continue
        sx, sy = sc[L + 20], sc[L + 22]
        used = [False] * 6
        count, which = [128, 128], [-1, -1]
        prims = [None] * 6
        w.bend = jdiv(f2i(fmul(float(w.height), cos_d(float(w.tilt[0])))), 38) << 4
        cx, cy = s32(sx + 120), s32(sy + 160)
        k = _far_rows(w)
        y0 = s32(cy - k - 8)
        y1 = s32(cy + k + 8)
        r = f2i(fmul(fdiv(1.0, cos_d(80.0)), 160.0))
        rs = f2i(fmul(sin_d(80.0), float(r)))
        top = jdiv(y0, 16) << 4
        if y0 <= 0:
            top -= 16
        depth = _depth(w, cy, top)
        s = sin_d(float(w.tilt[0]))
        a13 = jmod(abs(sy), 16)
        if sy < 0 and a13 != 0:
            a13 = 16 - jmod(abs(sy), 16)
        a14 = jmod(abs(sy), 16)
        if sy < 0:
            a14 = 16 - jmod(abs(sy), 16)
        ybase = jdiv(cy, 16) << 4
        row = top
        while row < y1:
            hw = _half_width(w, depth, cy, top, row)
            x0, x1 = s32(cx - hw - 8), s32(cx + hw + 8)
            ya = s32(row - ybase)
            za = _sphere(r, rs, s, ya)
            yb = s32(ya + 16)
            zb = _sphere(r, rs, s, yb)
            ya2, yb2 = s32(ya + 16), s32(yb + 16)
            za2, zb2 = _sphere(r, rs, s, ya2), _sphere(r, rs, s, yb2)
            ya = s32(ya - jdiv(s32(a13 * s32(ya2 - ya)), 16))
            yb = s32(yb - jdiv(s32(a13 * s32(yb2 - yb)), 16))
            za = s32(za - jdiv(s32(a13 * s32(za2 - za)), 16))
            zb = s32(zb - jdiv(s32(a13 * s32(zb2 - zb)), 16))
            if za + 16 > zb:
                if row == top:
                    ya = s32(ya + a14)
                col = jdiv(x0, 16) << 4
                while col < x1:
                    gx, gy = jdiv(col, 16), jdiv(row, 16)
                    if wd.flag(0x1000000 << L):
                        gx = jmod(s32(gx + wd.w), wd.w)
                    if wd.flag(0x4000000 << L):
                        gy = jmod(s32(gy + wd.h), wd.h)
                    v = value(wd, L, gx, gy)
                    col_next = s32(col + 16)
                    if v != -2:
                        sheet = v >> 8
                        if not 0 <= sheet < 2:
                            raise IndexError(f"texture {sheet}")
                        chip = v & 0xFF
                        if tex_name(sheet) is not None and (chip != 0 or sheet != 0):
                            qx0 = s32(col - cx)
                            qx1 = s32(qx0 + 16)
                            u = (chip & 15) << 4
                            vv = chip >> 4 << 4
                            u0, u1, v0, v1 = u + 1, u + 15, vv + 1, vv + 15
                            skip = False
                            if row == top:
                                v0 += a14
                                if v1 - v0 <= 0:
                                    skip = True
                            if not skip:
                                if which[sheet] == -1 or count[sheet] >= 128:
                                    p = next((i for i in range(6) if not used[i]), -1)
                                    if p == -1:
                                        raise IndexError("primitive -1")
                                    prims[p] = {"v": [0] * 1536, "t": [0] * 1024, "tex": tex_name(sheet)}
                                    used[p] = True
                                    which[sheet], count[sheet] = p, 0
                                pr = prims[which[sheet]]
                                n = count[sheet] % 128
                                pr["v"][n * 12:n * 12 + 12] = [qx0, ya, za, qx1, ya, za, qx1, yb, zb, qx0, yb, zb]
                                pr["t"][n * 8:n * 8 + 8] = [u0, v0, u1, v0, u1, v1, u0, v1]
                                count[sheet] += 1
                    col = col_next
            row = s32(row + 16)
        for i in range(6):
            if used[i]:
                p = prims[i]
                log.append([target, "renderObject3D",
                            {"blend": 0, "transparency": fbits(1.0), "perspective": False, "type": 4,
                             "param": 12304, "count": 128, "texture": p["tex"], "v": p["v"], "t": p["t"]},
                            None])
        log.append([target, "flushBuffer"])


# ------------------------------------------------------------------ charas ---
def in_view(w: World3D, wd, sc, c) -> bool:
    """``method_370`` on the 3D field (shown and inside the view cone)."""
    if c[18] & 3072 != 3072:
        return False
    L, px, py = c[2], c[21], c[22]
    cx, cy = s32(sc[L] + 120), s32(sc[L + 2] + 160)
    k = _far_rows(w)
    y0 = s32(cy - k - 8)
    span = s32(s32(cy + k + 8) - y0)
    rel = s32(py - y0)
    if wd.flag(0x4000000 << L):
        rel = jmod(s32(s32(py + (wd.h << 4)) - y0), s32(wd.h << 4))
    if not (rel >= 0 and rel < span):
        return False
    top = jdiv(y0, 16) << 4
    if y0 < 0:
        top -= 16
    hw = _half_width(w, _depth(w, cy, top), cy, top, s32(rel - cy))     # (sic: rel − cy)
    x0 = s32(cx - hw - 8)
    xs = s32(s32(cx + hw + 8) - x0)
    rx = s32(px - x0)
    if wd.flag(0x1000000 << L):
        rx = jmod(s32(s32(px + (wd.w << 4)) - x0), s32(wd.w << 4))
    return rx >= 0 and rx < xs


def billboard_quad(p) -> Optional[tuple]:
    """``class_18.method_842(v, t)``: the quad (12 vertex ints, 8 texture ints) of the last
    image part of the picture's current frame (None: nothing written)."""
    from ffd.mobile.effects import _s16
    d = p.data
    if p.flags & 32 or p.alpha <= 0 or p.kind != 1:
        return None
    fx, fy, ft = bool(p.flags & 2), bool(p.flags & 4), bool(p.flags & 8)
    x0, y0 = s32(p.x + p.ox), s32(p.y + p.oy)
    pa = p.o_anm + _s16(d, p.o_anm + 1 + (p.anim << 1))
    pf = pa + _s16(d, pa + 3 + (p.current_frame() << 1))
    q = pf + 2
    out = None
    sb = lambda v: v - 256 if v > 127 else v                           # noqa: E731
    for _ in range(d[pf + 1]):
        fl = d[q]
        q += 1
        if fl & 3 != 0:
            continue
        attr = 0
        spr = d[q]
        q += 1
        if fl & 8:
            x = sb(d[q]) << 3; q += 1
        elif fl & 128:
            x = sb(d[q]); q += 1
        else:
            x = _s16(d, q); q += 2
        if fl & 4:
            y = sb(d[q]) << 3; q += 1
        elif fl & 64:
            y = sb(d[q]); q += 1
        else:
            y = _s16(d, q); q += 2
        if fl & 32:
            attr = d[q]; q += 1
        if fl & 16:
            q += 1
        r = p.o_spr + 1 + (spr * 5 if p.n_images > 1 else spr << 2)
        sx, sy, bw, bh = d[r], d[r + 1], d[r + 2], d[r + 3]
        if fx:
            x = -x
            if attr & 4:
                x -= bh
                attr ^= 2
            else:
                x -= bw
                attr ^= 1
        if fy:
            y = -y
            if attr & 4:
                y -= bw
                attr ^= 1
            else:
                y -= bh
                attr ^= 2
        if ft:
            t = x
            x = y
            y = -t - bh if attr & 4 else -t - bw
            attr ^= 4
        x, y = s32(x + x0), s32(y + y0)
        a = b = c = e = 0                       # var28, var20, var21, var22
        if attr == 1:
            a, e = -1, 1; x += bw
        elif attr == 2:
            a, e = 1, -1; y += bh
        elif attr == 3:
            a, e = -1, -1; x += bw; y += bh
        elif attr == 4:
            b, c = 1, -1; y += bw
        elif attr == 5:
            b, c = -1, 1; x += bh
        elif attr == 6:
            b, c = 1, 1
        elif attr == 7:
            b, c = -1, -1; x += bh; y += bw
        else:
            a, e = 1, 1
        v = [x, y, 0, x + bw * a, y + bw * c, 0, x + bw * a + bh * b, y + bw * c + bh * e, 0,
             x + bh * b, y + bh * e, 0]
        t = [sx, sy, sx + bw, sy, sx + bw, sy + bh, sx, sy + bh]
        out = ([s32(k) for k in v], t)
    return out


def _billboard(w: World3D, log, target, pic, prim, tex, x, y, h, depth, alpha, board: Mat,
               scale: float, cut: int) -> None:
    """``method_512``."""
    pic.x = pic.y = 0
    prim["blend"] = 0 if alpha == 100 else 32
    prim["transparency"] = fbits(float(alpha))
    prim["perspective"] = True
    prim["texture"] = tex
    q = billboard_quad(pic)
    if q is not None:
        prim["v"][0:12], prim["t"][0:8] = q
    v, t = prim["v"], prim["t"]
    r = f2i(fmul(fdiv(1.0, cos_d(80.0)), 160.0))
    rs = f2i(fmul(sin_d(80.0), float(r)))
    x, y = s32(x - 120), s32(y - 160)
    s, c = sin_d(float(w.tilt[0])), cos_d(float(w.tilt[0]))
    z1 = _sphere(r, rs, s, s32(y + v[1]))
    z0 = _sphere(r, rs, s, y)
    zc = jdiv(s32(z1 + z0), 2)
    fx, fy = float(x), float(y)
    zz = float(s32(zc + h))
    ty = fadd(fy, fmul(s, float(depth)))
    tz = fsub(zz, fmul(c, float(depth)))
    v[7] = s32(v[7] - cut)
    v[10] = s32(v[10] - cut)
    t[5] = s32(t[5] - cut)
    t[7] = s32(t[7] - cut)
    m = Mat()
    m.translate(fx, ty, tz)
    m.multiply(board)
    out = Mat()
    out.set_from(w.view)
    out.multiply(m)
    out.scale(scale, scale, scale)
    log.append([target, "setTransform", out.bits()])
    log.append([target, "renderObject3D", dict(prim, v=list(v), t=list(t)), None])


def draw_chara_3d(w: World3D, wd, sc, shake, c, cam, log, target, pictures, prims, shadow_prims,
                  textures, shadow_pic, shadow_tex) -> None:
    """``method_510(g, chara)``."""
    from ffd.mobile.field_charas import attribute, lift, screen_x, screen_y, sb
    if c[1] == -1 or textures(c[1]) is None:
        return
    pic = pictures(c[20])
    if c is not cam:
        k92, kk = w.const[92], sb(w.const[81 + c[10]])
        depth = s32(k92 + c[2] + kk) if cam[2] < c[2] else s32(-s32(k92 - c[2] - kk) - 1)
    else:
        depth = 0
    x, y, h = screen_x(wd, sc, shake, c), screen_y(wd, sc, shake, c), lift(c)
    L, py = c[2], c[22]
    near = s32(sc[L + 2] + 160)
    edge = s32(near - _far_rows(w) - 8)
    span = s32(near - edge) >> 2
    rel = s32(py - edge)
    if wd.flag(0x4000000 << L):
        rel = jmod(s32(s32(py + (wd.h << 4)) - edge), s32(wd.h << 4))
    fade = jdiv(s32(rel * 100), span) if 0 <= rel < span else 100
    alpha = jdiv(s32(jdiv(s32(c[27] * 100), w.const[87]) * fade), 100)
    upright = c[18] & 32 == 32
    if c[18] & 8 == 8:
        _billboard(w, log, target, shadow_pic, shadow_prims(c[20]), shadow_tex, x, y, 0, s32(depth - 1),
                   jdiv(s32(alpha * 50), 100), Mat(), fdiv(fmul(fdiv(w.dist, w.base), 4096.0), 4096.0), 0)
    cut = 0
    planes = getattr(wd, "planes", None)
    if attribute(wd, planes, c[2], c[3], c[4]) & 256:
        cut = min(max(s32(h + 8), 0), 8)
        _billboard(w, log, target, pic, prims(c[20]), textures(c[1]), x, y, h, depth, jdiv(alpha, 2),
                   w.board, 1.0 if upright else fdiv(w.dist, w.base), 0)
    _billboard(w, log, target, pic, prims(c[20]), textures(c[1]), x, y, h, depth, alpha, w.board,
               1.0 if upright else fdiv(w.dist, w.base), cut)


def draw_charas_3d(w: World3D, wd, sc, shake, charas, cam, log, target, **kw) -> None:
    """``method_372(g)``: the charas in view, ordered as in 2D, then ``flushBuffer``."""
    from ffd.mobile.field_charas import chara_y, sb, selection_sort, NONE_KEY
    idx, keys = [-1] * 32, [NONE_KEY] * 32
    n = 0
    for k in range(32):
        if in_view(w, wd, sc, charas[k]):
            idx[n] = k
            n += 1
    for i in range(n):
        c = charas[idx[i]]
        keys[i] = s32(chara_y(shake, c) + sb(w.const[81 + c[10]]))
    selection_sort(keys, idx)
    for k in idx:
        if k == -1:
            break
        draw_chara_3d(w, wd, sc, shake, charas[k], cam, log, target, **kw)
    log.append([target, "flushBuffer"])


# ------------------------------------------------------------------ update ---
def tilt_to(w: World3D, angle: int, frames: int) -> None:
    """``method_505`` (op 0x43): clamped to const[153..154]."""
    lo, hi = w.const[153], w.const[154]
    a = min(max(angle, lo), hi)
    w.tilt[1], w.tilt[2], w.tilt[4], w.tilt[3] = w.tilt[0], a, frames, 0
    if frames == 0:
        w.tilt[0] = a


def zoom_to(w: World3D, z: int, frames: int) -> None:
    """``method_507`` (op 0x72: z = 2048 + b·2048/128): clamped to s16 const[158] / [160]."""
    from ffd.mobile.field_screen import s16
    lo, hi = s16(w.const, 158), s16(w.const, 160)
    a = min(max(z, lo), hi)
    w.zoom[1], w.zoom[2], w.zoom[4], w.zoom[3] = w.zoom[0], a, frames, 0
    if frames == 0:
        w.zoom[0] = a


def _animate(a: List[int]) -> bool:
    a[3] = s32(a[3] + 1)
    t = a[3]
    k = min(max(t - 1, 0), s32(a[4] - 1))
    d = s32(a[2] - a[1])
    a[0] = s32(s32(a[0] - jdiv(s32(k * d), a[4])) + jdiv(s32(t * d), a[4]))
    return a[3] == a[4]


def update_3d(w: World3D, wd, cam, view: List[int], trigger: Callable[[int, int], None]) -> None:
    """The 3D part of ``method_180``: the camera chara's height, the tilt / zoom animations
    (triggers 24 / 33 at the end) and the mini-map window ``field_424`` (cells around the
    camera chara, or the whole map when it is under 80 cells and does not wrap)."""
    w.height = cam[5]
    if w.tilt[3] < w.tilt[4] and _animate(w.tilt):
        trigger(24, 0)
    if w.zoom[3] < w.zoom[4] and _animate(w.zoom):
        trigger(33, 0)
    mw, mh = min(80, wd.w), min(80, wd.h)
    if not wd.flag(0x1000000) and mw < 80:
        view[0], view[2] = 0, mw
    else:
        view[0], view[2] = s32(cam[3] - (mw >> 1)), s32(cam[3] + (mw >> 1))
    if not wd.flag(0x4000000) and mh < 80:
        view[1], view[3] = 0, mh
    else:
        view[1], view[3] = s32(cam[4] - (mh >> 1)), s32(cam[4] + (mh >> 1))


__all__ = ["World3D", "Vec", "Mat", "camera", "ground", "fbits", "in_view", "billboard_quad",
           "draw_chara_3d", "draw_charas_3d", "tilt_to", "zoom_to", "update_3d"]
