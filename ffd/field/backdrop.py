"""The field's backdrop: the parallax "far" picture and the BG layer animation.

Reference model of ``FieldClass::DrawFar`` / ``DrawFarOfFore`` / ``DrawFarOfBack`` /
``MoveFar`` / ``MoveFarScroll`` / ``MoveFarAnime`` and ``FieldClass::DrawBGLayerAnime`` /
``MoveBGLayerAnime`` (spec ``docs/formats/maps.md`` "The backdrop"; HIGH: ARM,
``tools/fieldview_oracle.py`` families ``far``, ``farmove``, ``bganim``).  Offsets are
FieldClass (FC) bytes; ``const`` is ``field_constant.dat``.

**Far** (byte FC+0xdaf8 set by the map header; controllers FC+0xdb00 + 8·k, k < 3, loaded by
``LoadFar``; the layer count *n* is the animation count of controller 0's record — one
animation per layer; FC+0xdb20..0xdb2c = ``GetAnimeRect`` of animation 0 as ints x, y, w, h):

* ``DrawFar``: layer 0 is drawn once at (−cam.x, −cam.y) (cam = FC+0xfc14 / +0xfc18, half the
  screen in 2D); layer *k* ≥ 1 by ``DrawFarOfFore(ctrl, FC+0xdb30 + 4k, FC+0xdb3c + 4k,
  n · const[0x98] / 2^k)`` (halved with C truncation each layer).  Without a far the screen is
  filled with the clear colour FC+0xdc24: ``FillRect((int)−cam.x, (int)−cam.y, 640, 384)``.
* ``DrawFarOfFore(ctrl, sx, sy, div)`` (nothing when w or h is 0): a = sx / div, b = sy /
  (2·div) (``sdiv``: ÷0 = 0); ox = (a + w) rem w, oy = (b + h) rem h (C remainders); the picture
  tiles a 3 × 3 grid, columns x ∈ {−ox, w − ox, 2w − ox} kept while x + w ≥ 0 and x < 2w, rows
  y ∈ {oy − h, oy, oy + h} kept while y + h ≥ 0 and y < 2h, drawn row by row at (x − cam.x,
  y − cam.y).  ``DrawFarOfBack(ctrl)`` (no caller in retail) draws a controller at (−cam.x,
  −cam.y).
* ``MoveFarScroll`` (n ≥ 2): the camera's step since the last frame — scroll record
  ``*(int **)(FC+0xdba8)``: [0] / [1] now, [8] / [9] last frame — unwrapped across the map edge
  when |step| > 32·cells − 32 (cells = FC+0xdc18 / +0xdc1c), accumulated in FC+0xdb18 /
  +0xdb1c; layer k's offsets FC+0xdb30 + 4k / +0xdb3c + 4k = the sums rem (w · d_k) / (2h ·
  d_k), d_k = n · const[0x98] / 2^k.  ``MoveFar`` = ``MoveFarScroll`` + ``Exec`` of every
  layer's controller; ``MoveFarAnime`` = the ``Exec`` loop alone.

**BG layer animation** (byte FC+0xdb48; controller FC+0xdb60 with a record; FC+0xdb70..0xdb7c =
the rect x, y, w, h of its animation; offsets FC+0xdb80 / +0xdb84; per-frame speed FC+0xdb54 /
+0xdb58):

* ``MoveBGLayerAnime``: offset = (offset + 32·cells − speed) rem 32·cells per axis; ``Exec``.
* ``DrawBGLayerAnime``: depth test off; rows r from (Y − (h_screen/2 + h)) / h to (Y +
  (h_screen/2 + h)) / h (exclusive), Y = cam.y + offset.y; a row's top y_r = (r·h − Y) ·
  zoom.y and bottom y_r + zoom.y·h are unprojected (``UnProject``) and the row is skipped when
  the top is above 0 or the bottom below the destination height; its left / right ends come
  back through ``Project`` of (0, top) and (screen w, top) with the row's ``UnProjectRatio``
  and the inverse matrices FC+0xf8cc / +0xf90c / +0xf94c; columns c from (X + left − w) / w to
  (X + right + w) / w inclusive, X = cam.x + offset.x; each copy: push, translate((c·w − X) ·
  zoom.x, y_r, 0), scale(zoom.x·(w + 1) / w, zoom.y·(h + 1) / h, 0, 1), the controller drawn
  with its record's half-texel flag set (+0xb4), pop.  One pixel of overlap per copy.
"""

from __future__ import annotations

import struct
from typing import Optional, Sequence

from ffd.effects.keyframe import f32, trunc_i32
from ffd.effects import anime as A
from ffd.field.field_view import FieldWords
from ffd.field.screen import sdiv
from ffd.images import graphics3d as G

FAR_ON, FAR_CTRLS, FAR_ACC, FAR_RECT, FAR_OX, FAR_OY = 0xdaf8, 0xdb00, 0xdb18, 0xdb20, 0xdb30, 0xdb3c
BGA_ON, BGA_SPEED, BGA_RECT, BGA_OFS = 0xdb48, 0xdb54, 0xdb70, 0xdb80
SCROLL_PTR, CELLS, CAM, CLEAR = 0xdba8, 0xdc18, 0xfc14, 0xdc24
ZOOM, SCREEN = 0xdbb8, 0xc
INV_VP, INV_PROJ, INV_MV = 0xf8cc, 0xf90c, 0xf94c
C_FAR_DIV = 0x98
HALF_TEXEL = A.C_DATA + 0x14


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _rem(a: int, b: int) -> int:
    """``sdiv`` + ``msub``: the C remainder (a when b is 0)."""
    return _s32(a - _s32(sdiv(a, b) * b))


def _half(v: int) -> int:
    """``cinc lt`` + ``asr #1``: v / 2 truncated."""
    v = _s32(v)
    return _s32((v + (1 if v < 0 else 0)) >> 1)


class Backdrop:
    """The FieldClass words plus the far controllers (FC+0xdb00, up to 3) and the BG layer
    controller (FC+0xdb60): ``ffd.field.chara_draw.Ctrl`` objects (None = a null pointer)."""

    def __init__(self, fw: FieldWords, const: bytes, far: Sequence = (), bg=None,
                 scroll: Optional[Sequence[int]] = None, inv=None):
        self.fw, self.const = fw, const
        self.far = list(far) + [None] * (3 - len(far))
        self.bg = bg
        self.scroll = list(scroll or [0] * 10)            # the record FC+0xdba8 points at
        ident = G.identity()
        self.inv = [list(m or ident) for m in (inv or (None, None, None))]

    def layers(self) -> int:
        c = self.far[0]
        return 0 if c is None or c.ad is None else c.ad.n_anims


def _cam(fw: FieldWords):
    return fw.f(CAM), fw.f(CAM + 4)


def _draw_at(ct, g: G.Graphics3D, x: float, y: float) -> None:
    struct.pack_into('<ff', ct.c, A.C_POS, x, y)
    ct.draw(g)


# ------------------------------------------------------------------- far ---
def draw_far(bd: Backdrop, g: G.Graphics3D) -> None:
    """``FieldClass::DrawFar(gfx)``."""
    fw = bd.fw
    cx, cy = _cam(fw)
    if not fw.fc[FAR_ON]:
        g.colour = fw.u32(CLEAR)
        g.fill_rect(trunc_i32(-cx), trunc_i32(-cy), 0x280, 0x180)
        return
    div = _s32(bd.layers() * bd.const[C_FAR_DIV])
    k = 0
    while k < bd.layers():
        ct = bd.far[k]
        if ct is None:
            raise ValueError('a far layer past the three controllers reads FC+0xdb18 as a pointer')
        if k == 0:
            _draw_at(ct, g, -cx, -cy)
        else:
            draw_far_of_fore(bd, g, ct, fw.i32(FAR_OX + 4 * k), fw.i32(FAR_OY + 4 * k), div)
        k += 1
        div = _half(div)


def draw_far_of_back(bd: Backdrop, g: G.Graphics3D, ct) -> None:
    """``DrawFarOfBack(gfx, ctrl)`` (unreferenced in retail)."""
    cx, cy = _cam(bd.fw)
    _draw_at(ct, g, -cx, -cy)


def draw_far_of_fore(bd: Backdrop, g: G.Graphics3D, ct, sx: int, sy: int, div: int) -> None:
    """``DrawFarOfFore(gfx, ctrl, sx, sy, div)``."""
    fw = bd.fw
    w, h = fw.i32(FAR_RECT + 8), fw.i32(FAR_RECT + 12)
    if w == 0 or h == 0:
        return
    a = sdiv(sx, div)
    b = sdiv(sy, _s32(div << 1))
    ox = _rem(_s32(a + w), w)
    oy = _rem(_s32(b + h), h)
    w2, h2 = _s32(w << 1), _s32(h << 1)
    cols = [_s32(-ox), _s32(w - ox), _s32(w2 - ox)]
    keep = [_s32(x + w) >= 0 and x < w2 for x in cols]
    cx, cy = _cam(fw)
    for y in (_s32(oy - h), oy, _s32(oy + h)):
        if not (_s32(y + h) >= 0 and y < h2):
            continue
        for x, ok in zip(cols, keep):
            if ok:
                _draw_at(ct, g, f32(f32(float(x)) - cx), f32(f32(float(y)) - cy))


def _unwrap(now: int, last: int, cells: int) -> int:
    """The camera's step on one axis, taken the short way across the map edge."""
    span = _s32(cells << 5)
    d = _s32(now - last)
    a = d if d >= 0 else _s32(-d)                       # cneg: INT_MIN stays negative
    if a > _s32(span - 32):
        d = _s32(_s32(span + now) - last) if last >= 0 else _s32(now - _s32(span + last))
    return d


def move_far_scroll(bd: Backdrop) -> None:
    """``FieldClass::MoveFarScroll``."""
    fw = bd.fw
    n = bd.layers()
    if n < 2:
        return
    p = bd.scroll
    sx = _s32(_unwrap(p[0], p[8], fw.i32(CELLS)) + fw.i32(FAR_ACC))
    sy = _s32(_unwrap(p[1], p[9], fw.i32(CELLS + 4)) + fw.i32(FAR_ACC + 4))
    w, h = fw.i32(FAR_RECT + 8), fw.i32(FAR_RECT + 12)
    div = _s32(n * bd.const[C_FAR_DIV])
    for k in range(1, n):
        div = _half(div)
        fw.set_i(FAR_OX + 4 * k, _rem(sx, _s32(w * div)))
        fw.set_i(FAR_OY + 4 * k, _rem(sy, _s32(_s32(div * h) << 1)))
    fw.set_i(FAR_ACC, sx)
    fw.set_i(FAR_ACC + 4, sy)


def move_far_anime(bd: Backdrop) -> None:
    """``FieldClass::MoveFarAnime``: every layer's controller ``Exec``."""
    for k in range(bd.layers()):
        A.ctrl_exec(bd.far[k].c)


def move_far(bd: Backdrop) -> None:
    """``FieldClass::MoveFar``."""
    move_far_scroll(bd)
    move_far_anime(bd)


# ------------------------------------------------------------- BG layer ---
def _bg_live(bd: Backdrop) -> bool:
    return bool(bd.fw.fc[BGA_ON]) and bd.bg is not None and bd.bg.ad is not None


def move_bg_layer_anime(bd: Backdrop) -> None:
    """``FieldClass::MoveBGLayerAnime``."""
    if not _bg_live(bd):
        return
    fw = bd.fw
    for k in (0, 1):
        span = _s32(fw.i32(CELLS + 4 * k) << 5)
        v = _s32(_s32(fw.i32(BGA_OFS + 4 * k) + span) - fw.i32(BGA_SPEED + 4 * k))
        fw.set_i(BGA_OFS + 4 * k, _rem(v, span))
    A.ctrl_exec(bd.bg.c)


def draw_bg_layer_anime(bd: Backdrop, g: G.Graphics3D) -> None:
    """``FieldClass::DrawBGLayerAnime(gfx)``."""
    fw = bd.fw
    if not fw.fc[BGA_ON]:
        return
    g.set_depth_test(0)
    if bd.bg is None or bd.bg.ad is None:
        return
    ct = bd.bg
    w, h = fw.i32(BGA_RECT + 8), fw.i32(BGA_RECT + 12)
    hf, wf = f32(float(h)), f32(float(w))
    cx, cy = _cam(fw)
    Y = f32(cy + f32(float(fw.i32(BGA_OFS + 4))))
    reach = f32(f32(fw.f(SCREEN + 4) * 0.5) + hf)
    r0 = trunc_i32(G._div(f32(Y - reach), hf))
    r1 = trunc_i32(G._div(f32(Y + reach), hf))
    if r0 >= r1:
        return
    zx, zy = fw.f(ZOOM), fw.f(ZOOM + 4)
    sxk = G._div(f32(zx * f32(float(_s32(w + 1)))), wf)
    syk = G._div(f32(zy * f32(float(_s32(h + 1)))), hf)
    zyh = f32(zy * hf)
    X = f32(cx + f32(float(fw.i32(BGA_OFS))))
    for r in range(r0, r1):
        y_r = f32(f32(f32(float(_s32(r * h))) - Y) * zy)
        top = g.unproject((0.0, y_r, 0.0))[1]
        bot = g.unproject((0.0, f32(zyh + y_r), 0.0))[1]
        if top < 0.0:
            continue
        if bot > f32(float(g.dest_h)):
            continue
        v4 = g.unproject_ratio((0.0, y_r, 0.0))
        left = g.project((0.0, top), v4, *bd.inv)[0]
        right = g.project((fw.f(SCREEN), top), v4, *bd.inv)[0]
        c0 = trunc_i32(G._div(f32(f32(X + left) - wf), wf))
        c1 = trunc_i32(G._div(f32(f32(X + right) + wf), wf))
        if c0 > c1:
            continue
        x = _s32(w * c0)
        for _k in range(c1 - c0 + 1):
            g.push_matrix()
            g.translate(f32(f32(f32(float(x)) - X) * fw.f(ZOOM)), y_r, 0.0)
            g.scale(sxk, syk, 0.0, 1.0)
            ct.c[HALF_TEXEL] = 1
            ct.draw(g)
            ct.c[HALF_TEXEL] = 0
            g.pop_matrix()
            x = _s32(x + w)
