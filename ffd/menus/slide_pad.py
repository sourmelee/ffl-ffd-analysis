"""FFD Android's slide pad (``JobsMenuSlidePad``, the field's touch pad, 0.38.0): its touches, its
direction, its frame update and its draw.

Reference model, verified on the original ``libjniproxy.so`` under Unicorn
(``tools/hud_oracle.py`` families ``touch``, ``pad`` and ``paddraw``; ``docs/formats/menu_text.md``
§7 "The slide pad").  A ``MenuItem`` (``ffd.menus.touch``) plus +0xa2 shown, +0xa3 held, +0xa4
steered (a direction was taken — the release is then no tap), +0xa8 the frames held, +0xac /
+0xb0 the pad's centre, +0xb4 the time since the last touch (in 30-fps frames), +0xb8 the
screen ratio (``App`` +0x184, written by the field each frame).  The pad's picture is animation
0 of the system sprite data's second record (*(GameClass +0x4de58) + 0x90, ``GetAnimeRect`` →
its width *w* and height *h*): animation 0 the base (frames 1..4 lit toward up / down / left /
right), animation 1 the knob.

**The pad type** (GameClass +0x1a140, the option): 0 appears where the thumb lands and fades out
after ``s_SlidePadEraceTime`` (45) frames without a touch; 1 no pad drawn (the touch alone
steers); 2 fixed at the bottom left (centre (min(w, h)/2 − 4, 384 − that)), always shown;
3 appears where the thumb lands and stays.

**Direction** (``CalcDir``): only while active and held; the touch's offset from the centre,
at least min(w, h)/16 ÷ ratio long (type 2: and shorter than min(w, h)); its angle
``Atan2ToDeg(dx, dy)`` — degrees clockwise from straight down — rounded **up** to an integer:
315..44 down (2), 45..134 right (8), 135..224 up (1), 225..314 left (4); the optional length is
|offset| ÷ (min(w, h) ÷ ratio).  ``CalcSubDir``: 20..70 down-right (10), 110..160 up-right (9),
200..250 up-left (5), 290..340 down-left (6), else 0.
"""

from __future__ import annotations

import math
from typing import Optional

from ..effects.keyframe import f32, trunc_i32
from ..images.graphics3d import fma32
from . import touch as T
from . import widgets as W

GC_PAD_TYPE, GC_FPS, GC_SPRITES = 0x1a140, 0x20, 0x4de58
P_SHOWN, P_HELD, P_STEERED, P_FRAMES, P_CX, P_CY, P_TIME, P_RATIO = 0xa2, 0xa3, 0xa4, 0xa8, 0xac, 0xb0, 0xb4, 0xb8
ERASE_TIME = 45                                   # s_SlidePadEraceTime
DEG = f32(57.29578)                               # Atan2ToDeg's factor (0x42652ee1)
DOWN, UP, LEFT, RIGHT = 2, 1, 4, 8


def _ceil_i32(x: float) -> int:
    """``fcvtps`` to 32 bits (saturating, NaN → 0)."""
    if x != x:
        return 0
    if x >= 2 ** 31:
        return 2 ** 31 - 1
    if x <= -2 ** 31:
        return -2 ** 31
    return math.ceil(x)


def _fdiv(a: float, b: float) -> float:
    """``fdiv`` (binary32): a zero divisor gives ±inf (or NaN), not an exception."""
    if b == 0.0:
        if a != a or a == 0.0:
            return float('nan')
        return math.copysign(math.inf, a) * math.copysign(1.0, b)
    return f32(a / b)


def _cmod(a: int, b: int) -> int:
    r = abs(a) % abs(b)
    return r if a >= 0 else -r


def atan2_deg(x: float, y: float) -> float:
    """``Atan2ToDeg(x, y)`` = ``atan2f(x, y)`` · 57.29578 (atan2f answered as the binary32 of the
    double atan2 in the check)."""
    return f32(f32(math.atan2(x, y)) * DEG)


def degrees(dx: float, dy: float) -> int:
    return _cmod(_ceil_i32(atan2_deg(dx, dy)) + 360, 360)


class SlidePad:
    """The pad's methods on a :class:`ffd.menus.touch.Touch` world (installed into its class
    table); *rect* answers ``GetAnimeRect`` → (x, y, w, h)."""

    def __init__(self, t: T.Touch, rect):
        self.t, self.mem, self.rect_fn = t, t.mem, rect
        t.classes['JobsMenuSlidePad'] = {'TouchDown': self.touch_down, 'TouchMove': self.touch_move,
                                         'TouchUp': self.touch_up, 'TouchLeave': self.touch_leave,
                                         'Update': self.update}
        t.pad = self

    # ------------------------------------------------------------- world ---
    def kind(self) -> int:
        return self.mem.s32(self.t.gc + GC_PAD_TYPE)

    def anm(self) -> int:
        return self.mem.u64(self.t.gc + GC_SPRITES) + 0x90

    def rect(self):
        self.t.calls.append(['GetAnimeRect', self.anm(), 0])
        return tuple(f32(v) for v in self.rect_fn())

    def offset(self, it):
        m = self.mem
        return (f32(m.f32(it + T.I_CUR) - m.f32(it + P_CX)), f32(m.f32(it + T.I_CUR + 4) - m.f32(it + P_CY)))

    # ----------------------------------------------------------- touches ---
    def touch_down(self, it, p):
        """``TouchDown``: the item's; type 1 — the centre is the touch, shown off, held on, not
        steered; types 0 / 3 — a pad already shown keeps its centre when the touch is within
        max(w, h)/2 of it, else the centre moves to the touch; shown and held on, not steered,
        the held frames 0.  Type 2 keeps everything."""
        m = self.mem
        self.t.item_TouchDown(it, p)
        k = self.kind()
        if k == 1:
            self._centre_to_down(it)
            m.w8(it + P_STEERED, 0)
            m.w16(it + P_SHOWN, 0x100)
            return
        if k not in (0, 3):
            return
        if m.u8(it + P_SHOWN):
            _x, _y, w, h = self.rect()
            r = max(f32(w * 0.5), f32(h * 0.5))
            dx, dy = self.offset(it)
            if fma32(dx, dx, f32(dy * dy)) > f32(r * r):
                self._centre_to_down(it)
        else:
            self._centre_to_down(it)
        m.w8(it + P_STEERED, 0)
        m.w32(it + P_FRAMES, 0)
        m.w16(it + P_SHOWN, 0x101)

    def _centre_to_down(self, it):
        m = self.mem
        m.wf32(it + P_CX, m.f32(it + T.I_DOWN))
        m.wf32(it + P_CY, m.f32(it + T.I_DOWN + 4))

    def touch_move(self, it, p):
        """``TouchMove``: the item's; types 0 / 3 — held on when shown; a move of less than
        min(w, h)/16 from the touch-down point takes no direction; type 1 always looks; a
        direction shows the pad and marks it steered."""
        m = self.mem
        self.t.item_TouchMove(it, p)
        k = self.kind()
        if k in (0, 3):
            dx = f32(m.f32(it + T.I_CUR) - m.f32(it + T.I_DOWN))
            dy = f32(m.f32(it + T.I_CUR + 4) - m.f32(it + T.I_DOWN + 4))
            _x, _y, w, h = self.rect()
            lim = min(f32(w * 0.0625), f32(h * 0.0625))
            if m.u8(it + P_SHOWN):
                m.w8(it + P_HELD, 1)
            if fma32(dx, dx, f32(dy * dy)) < f32(lim * lim):
                return
        elif k != 1:
            return
        if self.calc_dir(it):
            m.w8(it + P_SHOWN, 1)
            m.w8(it + P_STEERED, 1)

    def touch_up(self, it, p):
        """``TouchUp``: the item's; not steered → the result (1, id, 0) — a tap; held off."""
        m = self.mem
        self.t.item_TouchUp(it, p)
        w = m.u64(it + T.I_WIDGET)
        if not m.u8(it + P_STEERED) and w:
            T.set_result(m, w, 1, m.s32(it + W.I_ID), 0)
        m.w8(it + P_HELD, 0)

    def touch_leave(self, it, p):
        self.t.item_TouchLeave(it, p)
        self.mem.w8(it + P_HELD, 0)

    # --------------------------------------------------------- direction ---
    def calc_dir(self, it, out: Optional[list] = None) -> int:
        """``CalcDir(float *len)`` (see the module)."""
        m = self.mem
        if not m.u8(it + T.I_ACTIVE) or not m.u8(it + P_HELD):
            return 0
        if self.kind() == 2:
            dx, dy = self.offset(it)
            d = T.length(dx, dy)
            _x, _y, w, h = self.rect()
            if not d < min(w, h):
                return 0
        dx, dy = self.offset(it)
        _x, _y, w, h = self.rect()
        lim = _fdiv(min(f32(w * 0.0625), f32(h * 0.0625)), m.f32(it + P_RATIO))
        if not fma32(dx, dx, f32(dy * dy)) >= f32(lim * lim):
            return 0
        deg = degrees(dx, dy)
        if out is not None:
            out.append(_fdiv(T.length(dx, dy), _fdiv(min(w, h), m.f32(it + P_RATIO))))
        if not 45 <= deg <= 315:
            return DOWN
        if deg < 135:
            return RIGHT
        return LEFT if deg >= 225 else UP

    def calc_sub_dir(self, it) -> int:
        m = self.mem
        if not m.u8(it + T.I_ACTIVE) or not m.u8(it + P_HELD):
            return 0
        deg = degrees(*self.offset(it))
        for lo, v in ((20, RIGHT | DOWN), (110, RIGHT | UP), (200, LEFT | UP), (290, LEFT | DOWN)):
            if lo <= deg <= lo + 50:
                return v
        return 0

    def calc_angle(self, it) -> float:
        """``CalcAngle``: the offset's angle in whole degrees as ``CalcDir`` takes it (active or not)."""
        return float(degrees(*self.offset(it)))

    def calc_length(self, it) -> float:
        return T.length(*self.offset(it)) if self.mem.u8(it + T.I_ACTIVE) else 0.0

    def calc_move(self, it):
        return self.offset(it) if self.mem.u8(it + T.I_ACTIVE) else (0.0, 0.0)

    def pad_size(self) -> float:
        _x, _y, w, h = self.rect()
        return min(w, h)

    # ------------------------------------------------------------- frame ---
    def update(self, it):
        """``Update``: the held frames count while held (else 0); the idle time 0 while active,
        else + 30 / fps; type 2 places the pad (shown, held; not steered unless touching); type
        0 hides it once idle for ``ERASE_TIME``; types 0 / 3 (idle) keep the centre within
        [w/2 − 18, 658 − w/2] × [h/2 − 18, 402 − h/2]."""
        m, gc = self.mem, self.t.gc
        m.w32(it + P_FRAMES, m.s32(it + P_FRAMES) + 1 if m.u8(it + P_HELD) else 0)
        act = m.u8(it + T.I_ACTIVE)
        if act:
            t = 0.0
            m.wf32(it + P_TIME, 0.0)
        else:
            t = f32(m.f32(it + P_TIME) + _fdiv(30.0, f32(float(m.s32(gc + GC_FPS)))))
            m.wf32(it + P_TIME, t)
        k = self.kind()
        if k == 3:
            if act:
                return
        elif k == 2:
            _x, _y, w, h = self.rect()
            s = min(w, h)
            m.w16(it + P_SHOWN, 0x101)
            if not m.u8(it + T.I_TOUCH):
                m.w8(it + P_STEERED, 0)
            c = f32(f32(s * 0.5) + -4.0)
            m.wf32(it + P_CX, c)
            m.wf32(it + P_CY, f32(384.0 - c))
            return
        elif k == 0:
            if act:
                return
            if not t < float(ERASE_TIME):
                m.w8(it + P_SHOWN, 0)
        else:
            return
        _x, _y, w, h = self.rect()
        hw = f32(w * 0.5)
        lo = f32(hw + -18.0)
        cx = m.f32(it + P_CX)
        if cx < lo:
            m.wf32(it + P_CX, lo)
        else:
            hi = f32(658.0 - hw)
            if not cx <= hi:
                m.wf32(it + P_CX, hi)
        hh = f32(h * 0.5)
        lo = f32(hh + -18.0)
        cy = m.f32(it + P_CY)
        if cy < lo:
            m.wf32(it + P_CY, lo)
        else:
            hi = f32(402.0 - hh)
            if not cy <= hi:
                m.wf32(it + P_CY, hi)

    # -------------------------------------------------------------- draw ---
    def alpha(self, it) -> int:
        m = self.mem
        if m.u8(it + T.I_ACTIVE):
            return 0xa0
        if self.kind() != 0:
            return 0x6a
        third = int(ERASE_TIME / 3)
        t = m.f32(it + P_TIME)
        if not t > float(third * 2):
            return 0x6a
        a = max(1, third)
        b = max(0, trunc_i32(f32(t - float(third * 2))))
        c = max(0, a - b)
        return c * 0x6a // a

    def draw(self, it, sc, g):
        """``Draw``: nothing while hidden (or type 1 idle); at the centre: the base (animation 0,
        frame 0) in white at the alpha (0xa0 active, 0x6a idle — type 0 fading over the last
        third of the erase time); then idle (or a second finger down) the knob centred (type 0:
        0xc8c8c8 at the alpha; types 2 / 3: 0xc8c8c8a0; type 1 none), else the lit frame of the
        direction and the knob toward the touch, at most min(w, h)/2 − 18 out (type 2: nothing
        when the touch is min(w, h) or more away)."""
        m = self.mem
        if not m.u8(it + P_SHOWN):
            return
        k = self.kind()
        act = m.u8(it + T.I_ACTIVE)
        if k == 1 and not act:
            return
        a = self.alpha(it)
        g.push_matrix()
        g.translate(m.f32(it + P_CX), m.f32(it + P_CY), 0.0)
        d = self.calc_dir(it) if act else 0
        _x, _y, w, h = self.rect()
        off = self.offset(it)
        data, colour = self.anm(), a | 0xffffff00
        tex = sc.texture(3)
        sc.anm_data_draw(data, tex, 0, 0, 0.0, 0.0, 0.0, 0, colour)
        if not act or m.u8(self.t.ti + T.T_HELD2):
            if k in (2, 3):
                sc.anm_data_draw(data, sc.texture(3), 1, 0, 0.0, 0.0, 0.0, 0, 0xc8c8c8a0)
            elif k == 0:
                sc.anm_data_draw(data, sc.texture(3), 1, 0, 0.0, 0.0, 0.0, 0, a | 0xc8c8c800)
            g.pop_matrix()
            return
        if k == 2:
            ln = T.length(*off) if act else 0.0
            _x, _y, w2, h2 = self.rect()
            if not ln < min(w2, h2):
                g.pop_matrix()
                return
        if d:
            fr = 1 if d & 1 else 2 if d & 2 else 3 if d & 4 else (d >> 1) & 4
            sc.anm_data_draw(data, sc.texture(3), 0, fr, 0.0, 0.0, 0.0, 0, colour)
        v = [off[0], off[1], 0.0]
        ln = f32(math.sqrt(fma32(0.0, 0.0, fma32(v[0], v[0], f32(v[1] * v[1])))))
        lim = f32(min(f32(w * 0.5), f32(h * 0.5)) + -18.0)
        s = min(ln, lim)
        inv = f32(1.0 / ln) if ln > 0.0 else 0.0
        v = [f32(f32(c * inv) * s) for c in v]
        sc.anm_data_draw(data, sc.texture(3), 1, 0, v[0], v[1], v[2], 0, colour)
        g.pop_matrix()


__all__ = ['SlidePad', 'degrees', 'atan2_deg', 'ERASE_TIME', 'GC_PAD_TYPE', 'GC_FPS', 'GC_SPRITES']
