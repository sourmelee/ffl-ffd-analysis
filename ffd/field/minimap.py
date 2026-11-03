"""The field's mini-map, Android FFD — ``FieldClass``'s mini-map routines as the OpenGL ES calls
they make (the fills natively through ``GameClass::FillRect``, the map image a recorded
``MtxGraphics3D::DrawImage``).

Reference model, ARM-verified by ``tools/minimap_oracle.py`` (``docs/formats/maps.md``
"Minimap").  It works on the menu text's byte image (``ffd.menus.mem``: the GameClass at
``0x5000_0000``) plus a ``FieldClass`` image at :data:`FC`.

The texture (``CreateMiniMapImage``, texture 0x6e) is :func:`ffd.field.chips.minimap_pixels`.
Here: ``InitMiniMap``, ``LoadMiniMap``, ``GetMiniMapStartX`` / ``Y``, ``GetMiniMapRangeX`` /
``Y``, ``MoveMiniMap`` (the 60-cell view around the chara the camera looks at),
``GetMiniMapDistanceX`` / ``Y`` and ``IsValidMiniMapRange`` (a cell's place in the view, across
the wrap of a looping map), ``GetMiniMapFloorPositions`` (the view as four rectangles of the
image — the wrap splits it — and the ``SetMiniMapFloorPositionOutRangeFace*`` rules that drop
the parts past a non-looping edge), ``DrawMiniMap`` and its parts ``DrawMiniMapOfFloor`` (the
backing and the image, 2 px a cell), ``DrawMiniMapOfEvent`` (the events' marks and the five
blinking marks of ``field_constant`` +0x125..), ``DrawMiniMapOfPlayer`` and
``DrawMiniMapOfPoint``.
"""

from __future__ import annotations

from typing import List

from ffd.effects.keyframe import f32
from ffd.menus import mem as M
from ffd.menus import screens_save as SV
from ffd.menus.draw import _s32

FC = M.WORLD_BASE + 0x0060_0000          # where the vectors put the FieldClass
FC_SIZE = 0x10000
CHARAS, CHARA_SIZE, N_CHARAS = 0xc68, 200, 0x40
F_PLAYER = 0x9a68                        # the player's chara (pointer)
F_LOOK = 0x9d78                          # the chara the camera looks at (index)
F_FRAME = 0xc24                          # the frame counter (the marks' blink)
F_W, F_H = 0xdc18, 0xdc1c                # the map's size in cells
F_ON = 0xdc33                            # the map shows a mini-map
F_LAYERS, F_LAYER_N = 0xdc40, 0xdc38     # layer records (0x28: +3 loops in x, +4 in y), count
F_EVENT_N, F_EVENTS = 0xf3d8, 0xf3e0
F_ALPHA = 0xfa28                         # the mini-map's opacity in percent (InitMiniMap: 62)
F_VIEW = 0xfa2c                          # x0, y0, x1, y1: the cells in view (MoveMiniMap)
F_RECTS = 0xfa3c                         # 4 × (x, y, w, h, u, v): GetMiniMapFloorPositions
F_TEX = 0xfa9c                           # the texture id (LoadMiniMap)
GC_SHOW = 0x1a15c                        # the config: the mini-map on
GC_CONST = 0x44c90                       # field_constant
VIEW = 0x3c                              # 60 cells a side


def _div(a: int, b: int) -> int:
    """C ``/`` toward zero, ARM ``sdiv`` (0 for a zero divisor)."""
    a, b = _s32(a), _s32(b)
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b >= 0) else -q)


def _rem(a: int, b: int) -> int:
    """``msub`` after ``sdiv``: a − (a / b)·b (a itself for b = 0)."""
    return _s32(a - _s32(_div(a, b) * b))


def _ftoi(v: float) -> int:
    if v != v:
        return 0
    if v >= 2 ** 31:
        return 0x7FFFFFFF
    if v <= -2 ** 31:
        return -0x80000000
    return int(v)


def _fma(a: float, b: float, c: float) -> float:
    """``fmadd`` (one rounding): exact in double for the small integers here."""
    return f32(float(a) * float(b) + float(c))


class MiniMap(SV.SaveScreens):
    """The mini-map routines on a GameClass + FieldClass image."""

    fc = FC
    #: injected answers (the vector's seeds)
    appear_fn = staticmethod(lambda i: 0)               # FieldClass::CheckEventAppear(i)
    position_fn = staticmethod(lambda rec: 0)           # FieldClass::GetEventPosition(rec)
    flag_fn = staticmethod(lambda bank, n: 0)           # FieldClass::IsFlagEnabled
    ref_fn = staticmethod(lambda a, b, c: 0)            # FieldClass::GetReferenceVariable
    chara_fn = staticmethod(lambda ident: 0)            # FieldClass::GetCharaOfEventID
    texture_fn = staticmethod(lambda ident: 0)          # GetTexture(id)

    # ------------------------------------------------------------ the image ---
    def f32w(self, off: int) -> int:
        return self.mem.s32(self.fc + off)

    def fw(self, off: int, v: int) -> None:
        self.mem.w32(self.fc + off, _s32(v))

    @property
    def W(self) -> int:
        return self.f32w(F_W)

    @property
    def H(self) -> int:
        return self.f32w(F_H)

    def position(self) -> int:
        return _s32(self.globals.get('g_FiledMiniMapPosition', 0))

    def loop(self, axis: int, layer: int = 0) -> bool:
        """``IsLayerLoopXEnable`` / ``Y``: the layer record's byte 3 / 4."""
        m = self.mem
        if 0 <= layer < self.f32w(F_LAYER_N):
            return m.u8(m.u64(self.fc + F_LAYERS) + layer * 0x28 + 3 + axis) != 0
        return False

    def chara_flags(self, ch: int, mask: int) -> bool:
        """``IsCharaFlags``: every bit of *mask* in the chara's +0x48."""
        return (mask & ~self.mem.u32(ch + 0x48)) == 0

    def chara_show(self, ch: int) -> bool:
        """``IsCharaShow``: both bits of 0xc00."""
        return (~self.mem.u32(ch + 0x48) & 0xc00) == 0

    # ------------------------------------------------------------ init / load ---
    def init(self) -> None:
        """``InitMiniMap``."""
        m = self.mem
        self.fw(F_TEX, 0)
        for off in range(F_RECTS, F_RECTS + 0x60, 4):     # the four rectangles
            m.w32(self.fc + off, 0)
        m.w64(self.fc + F_ALPHA, 0x3e)                    # +0xfa28 = 62 %, +0xfa2c (x0) = 0

    # ------------------------------------------------------------ geometry ---
    def origin(self):
        """The top left of the mini-map: (6, 6), or (514, 0x34) on the right."""
        return (514.0, 0x34) if self.position() else (6.0, 6)

    def start_x(self) -> int:
        fx, _ = self.origin()
        return _ftoi(f32(fx + float(max(VIEW - self.W, 0) >> 1)))

    def start_y(self) -> int:
        _, oy = self.origin()
        return _s32(oy + (max(VIEW - self.H, 0) >> 1))

    def range_x(self) -> int:
        return min(VIEW, self.W)

    def range_y(self) -> int:
        return min(VIEW, self.H)

    def move(self) -> None:
        """``MoveMiniMap``: the view around the chara the camera looks at (a map narrower than 60
        cells that does not loop shows from 0)."""
        m = self.mem
        look = self.fc + _s32(self.f32w(F_LOOK)) * CHARA_SIZE + CHARAS
        x, y = m.s32(look + 0xc), m.s32(look + 0x10)
        for axis, size, (a, b), c in ((0, self.W, (F_VIEW, F_VIEW + 8), x), (1, self.H, (F_VIEW + 4, F_VIEW + 12), y)):
            r = min(VIEW, size)
            if not self.loop(axis) and min(VIEW, size) < VIEW:
                self.fw(a, 0)
                self.fw(b, min(VIEW, size))
            else:
                self.fw(a, _s32(c - (r >> 1)))
                self.fw(b, _s32((r >> 1) + c))

    def view(self) -> List[int]:
        return [self.f32w(F_VIEW + 4 * k) for k in range(4)]

    def distance(self, axis: int, rect, v: int) -> int:
        """``GetMiniMapDistanceX`` / ``Y(rect, v)``: cell *v* from the view's start (across the
        wrap on a looping axis)."""
        r0, r1 = rect[axis], rect[axis + 2]
        if not self.loop(axis):
            return _s32(v - max(r0, _s32(r0 - r1)))
        n = self.W if axis == 0 else self.H
        q = _div(_s32(n + r0), n)
        t = _s32(_s32(n + v) + _s32(_s32(q * n) - _s32(n + r0)))
        t = _s32(t - _s32(_div(t, n) * n))
        return _s32(t - (0 if t <= _s32(r1 - r0) else n))

    def is_valid(self, x: int, y: int, w: int, h: int) -> bool:
        """``IsValidMiniMapRange(x, y, w, h)``: a w × h block at (x, y) shows."""
        r = self.view()
        dx, dy = self.distance(0, r, x), self.distance(1, r, y)
        return (_s32(dx + w) >= 1 and dx < _s32(r[2] - r[0]) and _s32(dy + h) >= 1 and dy < _s32(r[3] - r[1]))

    # ------------------------------------------------------------ the floor ---
    def floor_positions(self) -> List[int]:
        """``GetMiniMapFloorPositions``: the four rectangles (x, y, w, h, u, v) of the image
        at +0xfa3c (top left, top right, bottom left, bottom right); returns their addresses
        (the original ``_MALLOC``\\ s an array of four pointers every call)."""
        Wd, Hd = self.W, self.H
        x0, y0, x1, y1 = self.view()

        def first(c0, c1, n):                  # the part up to the wrap
            if c0 < 0:
                return _s32(-c0)
            return _s32(c1 - c0) if c1 < n else _s32(c1 - _s32(c0 + _rem(c1, n)))

        def second(c0, c1, n):                 # the part after it
            if c0 < 0:
                t = c0
            elif c1 < n:
                t = _s32(c0 - c1)
            else:
                t = _s32(c0 - _s32(_div(c1, n) * n))
            return _s32(_s32(c1 - c0) + t)
        w1, h1 = first(x0, x1, Wd), first(y0, y1, Hd)
        w2, h2 = second(x0, x1, Wd), second(y0, y1, Hd)
        u1 = _s32(x0 + (Wd if x0 < 0 else 0))
        v1 = _s32(y0 + (Hd if y0 < 0 else 0))
        rects = [(0, 0, w1, h1, u1, v1), (w1, 0, w2, h1, 0, v1), (0, h1, w1, h2, u1, 0), (w1, h1, w2, h2, 0, 0)]
        for k, rc in enumerate(rects):
            for j, v in enumerate(rc):
                self.fw(F_RECTS + 0x18 * k + 4 * j, v)
        lx, ly = self.loop(0), self.loop(1)
        # the top left part: gone past a non-looping edge
        if (x0 < 0 and not lx) or (y0 < 0 and not ly):
            self._hide(0)
        # the top right part
        if x0 < 0 and y0 < 0:
            if not ly:
                self._hide(1)
        elif x1 >= Wd:
            if (not lx) or (y0 < 0 and not ly):
                self._hide(1)
        self._face_lb()
        self._face_rb()
        return [self.fc + F_RECTS + 0x18 * k for k in range(4)]

    def _hide(self, k: int) -> None:
        self.fw(F_RECTS + 0x18 * k + 8, 0)
        self.fw(F_RECTS + 0x18 * k + 12, 0)

    def _face_lb(self) -> None:
        """``SetMiniMapFloorPositionOutRangeFaceLB(view, bottom left)``."""
        x0, y0, x1, y1 = self.view()
        Hd = self.H
        if x0 < 0 and y0 < 0:
            hide = not self.loop(0)
        elif y1 < Hd:                          # (the original's test reduces to this)
            return
        elif x0 < 0:
            hide = not self.loop(0) or not self.loop(1)
        else:
            hide = not self.loop(1)
        if hide:
            self._hide(2)

    def _face_rb(self) -> None:
        """``SetMiniMapFloorPositionOutRangeFaceRB(view, bottom right)``."""
        x0, y0, x1, y1 = self.view()
        Wd, Hd = self.W, self.H

        def lower():
            if x0 >= 0 or y1 < Hd:
                return None
            return not self.loop(1)
        if x1 < Wd:
            hide = lower()
        elif Hd <= y1:
            hide = True if not self.loop(0) else not self.loop(1)
        elif y0 >= 0:
            hide = lower()
        else:
            hide = not self.loop(0)
        if hide:
            self._hide(3)

    def draw_floor(self) -> None:
        """``DrawMiniMapOfFloor``: a black backing of 120 × 120 at 0.7 of the opacity, then
        the image's rectangles at 2 px a cell."""
        t = self.text
        a = _div(_s32(self.f32w(F_ALPHA) * 0xff), 100)
        t.set_color(t.get_color(0, 0, 0, _ftoi(f32(f32(float(a)) * f32(0.7)))))
        pos = self.position()
        self.gc_fill_rect(0x202 if pos else 6, 0x34 if pos else 6, 0x78, 0x78)
        dx = max(VIEW - self.W, 0)
        dy = max(VIEW - self.H, 0)
        tex = self.texture_fn(self.f32w(F_TEX))
        if tex == 0:
            return
        fx, oy = self.origin()
        sx = float(_ftoi(f32(fx + float(dx >> 1))))
        sy = float(_s32(oy + (dy >> 1)))
        m = self.mem
        for p in self.floor_positions():
            x, y, w, h, u, v = (m.s32(p + 4 * j) for j in range(6))
            if w == 0 or h == 0:
                continue
            fw, fh = f32(float(w)), f32(float(h))
            alpha = _div(_s32(self.f32w(F_ALPHA) * 0xff), 100)
            self.image(tex, _fma(float(x), 2.0, sx), _fma(float(y), 2.0, sy), f32(fw + fw), f32(fh + fh),
                       float(u), float(v), fw, fh, 0, alpha)

    # ------------------------------------------------------------ the marks ---
    def const(self) -> int:
        return self.mem.u64(self.gc + GC_CONST)

    def draw_point(self, colour: int, x: int, y: int, w: int, h: int) -> None:
        """``DrawMiniMapOfPoint(colour, x, y, w, h)``: a block from one cell before (x, y) to
        (x + w, y + h), clamped to the view, in ``field_constant`` colour *colour*."""
        t, m = self.text, self.mem
        r = self.view()
        dx, dy = self.distance(0, r, x), self.distance(1, r, y)
        fx, oy = self.origin()
        sx = float(_ftoi(f32(fx + float(max(VIEW - self.W, 0) >> 1))))
        sy = float(_s32(oy + (max(VIEW - self.H, 0) >> 1)))
        a0 = min(max(_s32(dx - 1), 0), min(VIEW, self.W))
        b0 = min(max(_s32(dy - 1), 0), min(VIEW, self.H))
        a1 = min(max(_s32(dx + w), 0), min(VIEW, self.W))
        b1 = min(max(_s32(dy + h), 0), min(VIEW, self.H))
        c = self.const() + _s32(colour * 3)
        rgb = t.get_color(m.u8(c + 0xbf), m.u8(c + 0xc0), m.u8(c + 0xc1), 0xff) & 0xFFFFFFFF
        alpha = _div(_s32(self.f32w(F_ALPHA) * 0xff), 100)
        t.set_color(t.get_color(rgb >> 24, rgb >> 16 & 0xff, rgb >> 8 & 0xff, alpha))
        ww, hh = f32(float(_s32(a1 - a0))), f32(float(_s32(b1 - b0)))
        self.gc_fill_rect(_ftoi(_fma(float(a0), 2.0, sx)), _ftoi(_fma(float(b0), 2.0, sy)),
                          _ftoi(f32(ww + ww)), _ftoi(f32(hh + hh)))

    def draw_player(self) -> None:
        """``DrawMiniMapOfPlayer``: colour 1 at the player's cell, when its flag 0x800 is set."""
        m = self.mem
        p = m.u64(self.fc + F_PLAYER)
        if self.chara_flags(p, 0x800) and self.is_valid(m.s32(p + 0xc), m.s32(p + 0x10), 1, 1):
            self.draw_point(1, m.s32(p + 0xc), m.s32(p + 0x10), 1, 1)

    def draw_events(self) -> None:
        """``DrawMiniMapOfEvent``: each appearing event with a colour (+0x2f) at its cell (its
        +4 × +5 cells when +7 is set); then, 3 frames in 4 of 8, the marks of
        ``field_constant`` +0x128..+0x12c (flag +0x126 + k, event chara +0x127 + k, colour
        +0x12d + k; not the one variable +0x30 names while flag +0x125 is set)."""
        m = self.mem
        k = 0
        while k < self.f32w(F_EVENT_N):
            rec = m.u64(m.u64(self.fc + F_EVENTS) + 8 * k)
            if self.appear_fn(k) and m.u8(rec + 0x2f):
                colour = m.u8(rec + 0x2f)
                pos = self.position_fn(rec) & 0xFFFFFFFF
                x, y = pos & 0xff, pos >> 8 & 0xff
                w = m.u8(rec + 4) if m.u8(rec + 7) else 1
                h = m.u8(rec + 5) if m.u8(rec + 7) else 1
                if self.is_valid(x, y, w, h):
                    self.draw_point(colour, x, y, w, h)
            k += 1
        f = self.f32w(F_FRAME)
        if _rem((f + 7 if f < 0 else f) >> 3, 4) >= 3:
            return
        c = self.const()
        var = self.ref_fn(0, 0, m.u8(c + 0x30))
        for j in range(5):
            if m.u8(c + 0x128 + j) == 0:
                continue
            if not self.flag_fn(0, _s32(j + m.u8(c + 0x126))):
                continue
            base = m.u8(c + 0x127)
            ch = self.chara_fn(_s32(j + base))
            if ch == 0 or not self.chara_show(ch):
                continue
            if not self.chara_flags(m.u64(self.fc + F_PLAYER), 0x800):
                continue
            if not self.is_valid(m.s32(ch + 0xc), m.s32(ch + 0x10), 1, 1):
                continue
            on = self.flag_fn(0, m.u8(c + 0x125))
            if _s32(var - base) != j or not on:
                self.draw_point(m.u8(c + 0x12d + j), m.s32(ch + 0xc), m.s32(ch + 0x10), 1, 1)

    def visible(self) -> bool:
        """``IsMiniMapVisible``: the map has one and the config shows it."""
        return self.mem.u8(self.fc + F_ON) != 0 and self.gi(GC_SHOW) != 0

    def draw(self) -> None:
        """``DrawMiniMap``: the floor, the events, the player."""
        if not self.visible():
            return
        self.draw_floor()
        self.draw_events()
        self.draw_player()


__all__ = ['MiniMap', 'FC', 'FC_SIZE', 'VIEW']
