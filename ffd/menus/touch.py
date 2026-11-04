"""FFD Android touch input for the widgets (0.38.0): the touch panel's words, the ``MenuItem``
touch methods, ``JobsMenuButton``'s, and ``MenuWidget::Update`` — which item a touch goes to.

Reference model, verified on the original ``libjniproxy.so`` under Unicorn
(``tools/hud_oracle.py`` family ``touch``; ``docs/formats/menu_text.md`` §7 "Touch").

**The touch panel** (``GetTouchInfo()``, an ``MtxTouchPanel``): bytes +4 a new touch, +6 held,
+7 a second finger held, +0x10 released, +0x14 a tap the field consumes; the position of touch
*k* is ``(pos[k] − offset) · scale`` (``GetPosition``: +0x20 + 8·k the raw point, +0x67c the
offset, +0x674 the scale; binary32, not fused).

**An item** (``MenuItem``): +8 id, +0xc shown (``Update`` runs), +0xd drawn, +0xe touching,
**+0xf active** (the widget's), +0x10 the touch is inside, +0x11 dragging (moved ≥ 18 units),
+0x12 / +0x13 a toggle and its enable, +0x14 enabled, +0x15 remember as the widget's last,
+0x18 kind, +0x20 its widget, +0x28 its frame (x, y, w, h), +0x38 / +0x3c the touch margins,
+0x48 / +0x4c the content size, +0x50 / +0x54 the scroll, +0x58 the touch-down point, +0x60 the
previous point, +0x68 the current one (item-local), +0x8c the last touch's frames, +0x90 this
one's, +0xa0 catch touches anywhere.  The virtual slots: +0x20 ``Enter``, +0x28 ``Leave``, +0x30
``TouchDown``, +0x38 ``TouchMove``, +0x40 ``TouchUp``, +0x48 ``TouchEnter``, +0x50
``TouchLeave``, +0x58 ``Update``, +0x60 ``Draw``.

**The widget** (``MenuWidget``): +0 the active item, +8 the last remembered, +0x10 the item last
released on, +0x18 touched this frame, +0x20 / +0x28 the item list's head / tail (nodes {next,
prev, item}), +0x30 the count, +0x40 / +0x44 / +0x48 the result (``SetResultParam``: 1, the
item's id, 0 when a button is released on).
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

from ..effects.keyframe import f32, trunc_i32
from ..images.graphics3d import fma32
from . import widgets as W

# the touch panel
T_DOWN, T_HELD, T_HELD2, T_UP, T_TAP = 0x4, 0x6, 0x7, 0x10, 0x14
T_POS, T_SCALE, T_OFF = 0x20, 0x674, 0x67c
T_SIZE = 0x684
# an item
I_SHOWN, I_DRAWN, I_TOUCH, I_ACTIVE, I_INSIDE, I_DRAG = 0xc, 0xd, 0xe, 0xf, 0x10, 0x11
I_TOGGLE, I_TOGGLE_ON, I_ENABLED, I_KEEP, I_KIND, I_WIDGET = 0x12, 0x13, 0x14, 0x15, 0x18, 0x20
I_X, I_Y, I_W, I_H, I_MX, I_MY = 0x28, 0x2c, 0x30, 0x34, 0x38, 0x3c
I_CW, I_CH, I_SX, I_SY, I_DOWN, I_PREV, I_CUR = 0x48, 0x4c, 0x50, 0x54, 0x58, 0x60, 0x68
I_LAST_FRAMES, I_FRAMES, I_ANYWHERE = 0x8c, 0x90, 0xa0
B_SE = 0xac                                       # JobsMenuButton: the sound it reserves
# the widget
W_ACTIVE, W_LAST, W_RELEASED, W_TOUCHED, W_HEAD, W_TAIL, W_COUNT = 0x0, 0x8, 0x10, 0x18, 0x20, 0x28, 0x30
W_RESULT = 0x40
DRAG = 18.0
GC_SOUND = 0xb0                                   # SoundCtrlClass in the GameClass


def position(mem, ti: int, k: int = 0) -> tuple:
    """``MtxTouchPanel::GetPosition(k)``."""
    px, py = mem.f32(ti + T_POS + 8 * k), mem.f32(ti + T_POS + 8 * k + 4)
    return (f32(f32(px - mem.f32(ti + T_OFF)) * mem.f32(ti + T_SCALE)),
            f32(f32(py - mem.f32(ti + T_OFF + 4)) * mem.f32(ti + T_SCALE + 4)))


def length(x: float, y: float) -> float:
    """``vector2::Length``: √(x·x + y·y) with the sum fused."""
    import math
    s = fma32(x, x, f32(y * y))
    return f32(math.sqrt(s)) if s >= 0 else float('nan')


def is_point_in(px: float, py: float, x: float, y: float, w: float, h: float) -> bool:
    """``vector2::IsPointIn(x, y, w, h)``: x ≤ px ≤ x + w and y ≤ py ≤ y + h."""
    r = f32(x + w)
    if not (px >= x) or not (px <= r):
        return False
    if not (py >= y):
        return False
    return py <= f32(y + h)


def nodes(mem, widget: int, reverse: bool = False):
    """The widget's nodes, head first (or tail first, through the prev links)."""
    node = mem.u64(widget + (W_TAIL if reverse else W_HEAD))
    while node:
        yield node
        node = mem.u64(node + (8 if reverse else 0))


class Touch:
    """The touch side of a world: the item classes' methods by name, the touch panel at *ti*,
    the GameClass at *gc*; *calls* receives the injected calls (``GetAnimeRect``); the slide
    pad (``ffd.menus.slide_pad``) plugs its methods in."""

    def __init__(self, mem, ti: int, gc: int, calls: Optional[List[list]] = None):
        self.mem, self.ti, self.gc = mem, ti, gc
        self.calls = calls if calls is not None else []
        self.classes: Dict[str, Dict[str, Callable]] = {
            'MenuItem': {}, 'JobsMenuButton': {'TouchUp': self.button_touch_up, 'Update': lambda it: None}}
        self.pad = None

    # ----------------------------------------------------------- dispatch ---
    def virtual(self, it: int, name: str, *a):
        cls = W.class_of(self.mem, it)
        table = self.classes.get(cls)
        if table is None:
            raise NotImplementedError(f'{cls}: touch methods not modelled')
        fn = table.get(name) or getattr(self, 'item_' + name)
        return fn(it, *a)

    # ----------------------------------------------------------- MenuItem ---
    def item_Enter(self, it):
        return None

    def item_Leave(self, it):
        m = self.mem
        m.w8(it + I_TOUCH, 0)
        m.w16(it + I_INSIDE, 0)
        m.w32(it + I_FRAMES, 0)

    def item_TouchDown(self, it, p):
        m = self.mem
        m.w16(it + I_INSIDE, 1)
        m.w8(it + I_TOUCH, 1)
        for off in (I_DOWN, I_PREV, I_CUR):
            m.wf32(it + off, p[0])
            m.wf32(it + off + 4, p[1])
        m.w32(it + I_LAST_FRAMES, m.s32(it + I_FRAMES))
        m.w32(it + I_FRAMES, 0)

    def item_TouchMove(self, it, p):
        m = self.mem
        m.wf32(it + I_PREV, m.f32(it + I_CUR))
        m.wf32(it + I_PREV + 4, m.f32(it + I_CUR + 4))
        m.wf32(it + I_CUR, p[0])
        m.wf32(it + I_CUR + 4, p[1])
        cx, cy = m.f32(it + I_CUR), m.f32(it + I_CUR + 4)
        if m.u8(it + I_DRAG):
            dx, dy = f32(cx - m.f32(it + I_PREV)), f32(cy - m.f32(it + I_PREV + 4))
            if dx == 0.0 and dy == 0.0:
                return
            v = min(0, trunc_i32(f32(dx + m.f32(it + I_SX))))
            v = max(v, trunc_i32(f32(m.f32(it + I_W) - m.f32(it + I_CW))))
            m.wf32(it + I_SX, float(v))
            v = min(0, trunc_i32(f32(dy + m.f32(it + I_SY))))
            v = max(v, trunc_i32(f32(m.f32(it + I_H) - m.f32(it + I_CH))))
            m.wf32(it + I_SY, f32(float(v)))
        else:
            d = length(f32(cx - m.f32(it + I_DOWN)), f32(cy - m.f32(it + I_DOWN + 4)))
            if not d < DRAG:
                m.w8(it + I_DRAG, 1)

    def item_TouchUp(self, it, p):
        m = self.mem
        w = m.u64(it + I_WIDGET)
        if w:
            m.w64(w + W_RELEASED, it)
        m.w8(it + I_INSIDE, 0)
        m.w8(it + I_TOUCH, 0)
        m.wf32(it + I_CUR, p[0])
        m.wf32(it + I_CUR + 4, p[1])
        m.w32(it + I_LAST_FRAMES, m.s32(it + I_FRAMES))
        m.w32(it + I_FRAMES, 0)

    def item_TouchEnter(self, it, p):
        self.mem.w8(it + I_INSIDE, 1)

    def item_TouchLeave(self, it, p):
        m = self.mem
        m.w8(it + I_INSIDE, 0)
        m.w8(it + I_TOUCH, 0)
        m.w32(it + I_LAST_FRAMES, m.s32(it + I_FRAMES))
        m.w32(it + I_FRAMES, 0)

    def item_Update(self, it):
        m = self.mem
        if m.u8(it + I_TOUCH):
            m.w32(it + I_FRAMES, m.s32(it + I_FRAMES) + 1)

    # ----------------------------------------------------- JobsMenuButton ---
    def button_touch_up(self, it, p):
        """``JobsMenuButton::TouchUp``: unless dragged, its sound reserved (``ReserveSE``), the
        toggle flipped when it has one, and — when the widget's last release was this button
        or the button's kind is not 2 — the result (1, id, 0); then ``MenuItem::TouchUp``."""
        m = self.mem
        if not m.u8(it + I_DRAG):
            reserve_se(m, self.gc, m.s32(it + B_SE))
            if m.u8(it + I_TOGGLE_ON):
                m.w8(it + I_TOGGLE, m.u8(it + I_TOGGLE) ^ 1)
            w = m.u64(it + I_WIDGET)
            if w and (m.s32(it + I_KIND) != 2 or m.u64(w + W_RELEASED) == it):
                set_result(m, w, 1, m.s32(it + W.I_ID), 0)
        self.item_TouchUp(it, p)

    # --------------------------------------------------------- MenuWidget ---
    def update(self, w: int) -> None:
        """``MenuWidget::Update``: the result and the touched flag cleared; the items from the
        last added back, each shown and enabled one given the touch in its own coordinates —
        a new touch: (with no active item) the first item it lands on, within the margins, or
        one that catches touches anywhere, becomes active (every other item's +0xf cleared;
        ``Enter``; remembered when +0x15) and gets ``TouchDown`` — the search stops there; a
        release: the active item's ``TouchUp`` (then every active flag ``Leave``-d and cleared),
        any other touched or active item's ``TouchLeave``; held: the active item's ``TouchMove``,
        the others ``TouchEnter`` / ``TouchLeave`` as it crosses their frames; no touch: an
        active or touched item's ``TouchLeave`` (and ``Leave``).  Then every shown item's
        ``Update``, first added first."""
        m, ti = self.mem, self.ti
        m.w64(w + W_RESULT, 0)
        m.w32(w + W_RESULT + 8, 0)
        m.w8(w + W_TOUCHED, 0)
        for node in list(nodes(m, w, reverse=True)):
            it = m.u64(node + 0x10)
            if not m.u8(it + I_SHOWN) or not m.u8(it + I_ENABLED):
                continue
            px, py = position(m, ti)
            p = (f32(px - m.f32(it + I_X)), f32(py - m.f32(it + I_Y)))
            if m.u8(ti + T_DOWN):
                mx, my = m.f32(it + I_MX), m.f32(it + I_MY)
                hit = is_point_in(p[0], p[1], -mx, -my, fma32(mx, 2.0, m.f32(it + I_W)),
                                  fma32(my, 2.0, m.f32(it + I_H)))
                if m.u64(w + W_ACTIVE):
                    continue
                if hit or m.u8(it + I_ANYWHERE):
                    set_active(self, w, it)
                    self.virtual(it, 'TouchDown', p)
                    m.w8(w + W_TOUCHED, 1)
                    break
            elif m.u8(ti + T_UP):
                if m.u64(w + W_ACTIVE) == it:
                    self.virtual(it, 'TouchUp', p)
                    m.w64(w + W_ACTIVE, 0)
                    for n2 in nodes(m, w):
                        o = m.u64(n2 + 0x10)
                        if m.u8(o + I_ACTIVE):
                            self.virtual(o, 'Leave')
                        m.w8(o + I_ACTIVE, 0)
                    m.w8(w + W_TOUCHED, 1)
                elif m.u8(it + I_ACTIVE) or m.u8(it + I_INSIDE):
                    self.virtual(it, 'TouchLeave', p)
                    m.w8(it + I_INSIDE, 0)
                    m.w8(w + W_TOUCHED, 1)
            elif m.u8(ti + T_HELD):
                if it == m.u64(w + W_ACTIVE):
                    self.virtual(it, 'TouchMove', p)
                    m.w8(w + W_TOUCHED, 1)
                elif (p[0] < 0.0 or p[1] < 0.0 or not (p[0] <= m.f32(it + I_W))
                      or not (p[1] <= m.f32(it + I_H))):
                    if m.u8(it + I_INSIDE):
                        self.virtual(it, 'TouchLeave', p)
                elif not m.u8(it + I_INSIDE):
                    self.virtual(it, 'TouchEnter', p)
            else:
                if m.u8(it + I_ACTIVE) or m.u8(it + I_INSIDE):
                    self.virtual(it, 'TouchLeave', p)
                    if m.u8(it + I_ACTIVE):
                        self.virtual(it, 'Leave')
                    m.w8(it + I_ACTIVE, 0)
        for node in list(nodes(m, w)):
            it = m.u64(node + 0x10)
            if m.u8(it + I_SHOWN):
                self.virtual(it, 'Update')


def set_result(mem, w: int, a: int, b: int, c: int) -> None:
    """``MenuWidget::SetResultParam``."""
    mem.w32(w + W_RESULT, a)
    mem.w32(w + W_RESULT + 4, b)
    mem.w32(w + W_RESULT + 8, c)


def set_active(t: Touch, w: int, item: int) -> None:
    """``MenuWidget::SetActiveItem(item)``: no active item, every item's +0xf cleared; an item
    of the list becomes active (``Enter``, +0xf, remembered at +8 when +0x15)."""
    m = t.mem
    m.w64(w + W_ACTIVE, 0)
    found = False
    for node in nodes(m, w):
        o = m.u64(node + 0x10)
        m.w8(o + I_ACTIVE, 0)
        found |= o == item
    if not m.u64(w + W_HEAD) or not item or not found:
        return
    m.w64(w + W_ACTIVE, item)
    t.virtual(item, 'Enter')
    m.w8(item + I_ACTIVE, 1)
    if m.u8(item + I_KEEP):
        m.w64(w + W_LAST, item)


def reset_active(t: Touch, w: int, select: bool = False) -> None:
    """``MenuWidget::ResetActiveItem`` (and with *select* ``ResetSelectState``, which also
    clears the result): no active item; each active one ``Leave``-d and cleared; +0x18 = 0."""
    m = t.mem
    m.w64(w + W_ACTIVE, 0)
    for node in nodes(m, w):
        o = m.u64(node + 0x10)
        if m.u8(o + I_ACTIVE):
            t.virtual(o, 'Leave')
        m.w8(o + I_ACTIVE, 0)
    m.w8(w + W_TOUCHED, 0)
    if select:
        m.w64(w + W_RESULT, 0)
        m.w32(w + W_RESULT + 8, 0)


def reserve_se(mem, gc: int, se: int) -> None:
    """``SoundCtrlClass::ReserveSE(se)`` (GameClass +0xb0): +0x14 the sound, +0x1d 0, +1 1, +8 2."""
    s = gc + GC_SOUND
    mem.w32(s + 0x14, se)
    mem.w8(s + 0x1d, 0)
    mem.w8(s + 1, 1)
    mem.w32(s + 8, 2)


__all__ = ['Touch', 'position', 'length', 'is_point_in', 'nodes', 'set_result', 'set_active', 'reset_active',
           'reserve_se']
