"""FFD Android touch widgets: ``MenuWidget::Draw`` and the ``Draw`` of the widget items it holds,
on the GameClass image.

A ``MenuWidget`` keeps its items in a list (+0x20: nodes ``{next, _, item}``); an item
(``MenuItem`` and subclasses) has its vtable at +0, its id at +8, *visible* at +0xd, *enabled*
at +0x14 and its frame at +0x28 (x, y, w, h floats).  ``MenuWidget::Draw`` draws each visible
item under a scissor of its frame, translated to its corner, through the item's ``Draw``
(vtable +0x60).  ``MenuPanel`` (+0xa8 its own item list, +0x50 / +0x54 its scroll) translates
by both; ``MenuButton`` fills its frame (+0xf: pressed) and centres its label (+0x78).

In a vector the vtable slot holds a **class tag** (:data:`CLASS_TAGS`); the ARM harness writes
the real vtable there before the run and the tag back afterwards.
Spec: ``docs/formats/menu_text.md`` §7.
"""

from __future__ import annotations

import math
from typing import Callable, Dict

from ..effects.keyframe import f32, trunc_i32
from ..images.graphics3d import fma32, fmsub32
from ..text import layout as L
from ..text import tokens as T

#: class tag (the u64 at an item's +0) → class name
CLASSES = ('MenuItem', 'MenuButton', 'MenuPanel', 'JobsMenuButton', 'JobsMenuEquipList', 'JobsMenuMoveButton',
           'JobsMenuMemberInfoItem', 'JobsMenuListControl', 'JobsMenuItemListControl', 'PurchaseItemCell',
           'JobsMenuScrollBar', 'JobsMenuHolizontalBar', 'JobsMenuSlidePad')
TAG_BASE = 0x7A6D_0000_0000_0000
CLASS_TAGS: Dict[str, int] = {c: TAG_BASE + k for k, c in enumerate(CLASSES)}
TAG_CLASS = {v: k for k, v in CLASS_TAGS.items()}
W_ITEMS = 0x20                       # MenuWidget: the item list
I_ID, I_VISIBLE, I_ENABLED, I_X, I_Y, I_W, I_H = 0x8, 0xd, 0x14, 0x28, 0x2c, 0x30, 0x34
P_ITEMS, P_SX, P_SY = 0xa8, 0x50, 0x54   # MenuPanel
B_PRESSED, B_TX, B_TY, B_LABEL = 0xf, 0x50, 0x54, 0x78   # MenuButton


def class_of(mem, item: int) -> str:
    tag = mem.u64(item)
    try:
        return TAG_CLASS[tag]
    except KeyError:
        raise MemoryError(f'widget item {item:#x}: no class tag ({tag:#x})') from None


def items(mem, head: int):
    """The items of a list starting at node *head*."""
    node = head
    while node:
        yield mem.u64(node + 0x10)
        node = mem.u64(node)


def get_item(mem, widget: int, ident: int) -> int:
    """``MenuWidget::GetItem(id)``: the first item with id *ident*, or 0."""
    for it in items(mem, mem.u64(widget + W_ITEMS)):
        if mem.s32(it + I_ID) == ident:
            return it
    return 0


def draw_widget(sc, widget: int) -> None:
    """``MenuWidget::Draw(gfx)``."""
    m, g = sc.mem, sc.g
    for it in items(m, m.u64(widget + W_ITEMS)):
        if not m.u8(it + I_VISIBLE):
            continue
        x, y, w, h = (m.f32(it + o) for o in (I_X, I_Y, I_W, I_H))
        g.push_matrix()
        g.set_scissor(trunc_i32(x), trunc_i32(y), trunc_i32(w), trunc_i32(h))
        g.translate(x, y, 0.0)
        draw_item(sc, it)
        g.reset_scissor()
        g.pop_matrix()


def draw_item(sc, it: int) -> None:
    """The item's ``Draw`` (vtable +0x60)."""
    DRAW[class_of(sc.mem, it)](sc, it)


def _draw_menu_item(sc, it: int) -> None:
    """``MenuItem::Draw``: nothing."""


def _draw_menu_panel(sc, panel: int) -> None:
    """``MenuPanel::Draw``: its visible items, translated by its scroll and their corner."""
    m, g = sc.mem, sc.g
    for it in items(m, m.u64(panel + P_ITEMS)):
        if not m.u8(it + I_VISIBLE):
            continue
        g.push_matrix()
        g.translate(m.f32(panel + P_SX), m.f32(panel + P_SY), 0.0)
        g.translate(m.f32(it + I_X), m.f32(it + I_Y), 0.0)
        draw_item(sc, it)
        g.pop_matrix()


def _draw_menu_button(sc, b: int) -> None:
    """``MenuButton::Draw``: the frame filled (magenta when pressed, else grey), the label
    centred."""
    m, g = sc.mem, sc.g
    g.colour = 0xff0080 if m.u8(b + B_PRESSED) else 0x80808080
    w, h = m.f32(b + I_W), m.f32(b + I_H)
    g.fill_rect(0, 0, trunc_i32(w), trunc_i32(h))
    g.translate(m.f32(b + B_TX), m.f32(b + B_TY), 0.0)
    g.colour = 0xffffff80
    L.draw_string(g, m.cstr(m.u64(b + B_LABEL)), trunc_i32(f32(w * 0.5)), trunc_i32(f32(h * 0.5)), 0x12)


def _ti(v: float) -> int:
    return trunc_i32(v)


def _fadd(a: float, b: float) -> float:
    return f32(a + b)


def _fmul(a: float, b: float) -> float:
    return f32(a * b)


def _cdiv(a: int, b: int) -> int:
    """C ``a / b`` (0 for b = 0)."""
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def _cmod2(q: int) -> int:
    """C ``q % 2``."""
    return q - _cdiv(q, 2) * 2


def _fdiv(a: float, b: float) -> float:
    """``fdiv`` (IEEE: x / 0 is ±∞, 0 / 0 a NaN)."""
    if b == 0.0:
        if a == 0.0 or a != a:
            return float('nan')
        return math.copysign(float('inf'), a) * math.copysign(1.0, b)
    return f32(a / b)


def _blink(frame: int) -> int:
    """``(frame / 8) % 2`` in C."""
    frame = frame - (1 << 32) if frame & 0x80000000 else frame
    return _cmod2((frame + 7 if frame < 0 else frame) >> 3)


def calc_scroll_min(m, it: int):
    """``MenuItem::CalcScrollMin``: (min(0, −max(+0x48 − w, 0)), the same for +0x4c − h)."""
    def one(content, size):
        d = f32(content - size)
        v = d if d > 0.0 else 0.0
        nv = -v
        return 0.0 if 0.0 < nv else nv
    return one(m.f32(it + 0x48), m.f32(it + I_W)), one(m.f32(it + 0x4c), m.f32(it + I_H))


def _frame_kind(sc, kind: int, w: float, h: float, border_kind: int = 3) -> None:
    """The item's frame: 3 a border window, 2 window frame 0x14, 1 a window (alpha 0xA0)."""
    if kind == border_kind:
        sc.border_window(0, 0, _ti(w), _ti(h), 0xa0, 0, 0, False)
    elif kind == 2:
        sc.window_frame(0x14, 0, 0, _ti(w), _ti(h), 0xa0, -0x100)
    elif kind == 1:
        sc.text.draw_window(sc.g, 0, 0, _ti(w), _ti(h), 0xa0)


def _scroll_arrows(sc, it: int, frame: int, sy_min: float) -> None:
    """The up / down arrows (sprites 6 / 4, +1 on the blink) above and below a scrolled list."""
    m = sc.mem
    b = _blink(frame)
    sy = m.f32(it + 0x54)
    if sy < 0.0:
        sc.icon_size(b + 6)
        sc.draw_icon(b + 6, _fmul(m.f32(it + I_W), 0.5), 0.0, 10, 0, 0xa0, -0x100)
        sy = m.f32(it + 0x54)
    if sy > sy_min:
        sc.icon_size(b + 4)
        sc.draw_icon(b + 4, _fmul(m.f32(it + I_W), 0.5), m.f32(it + I_H), 0x22, 0, 0xa0, -0x100)


def _draw_item_list_control(sc, lc: int) -> None:
    """``JobsMenuItemListControl::Draw``: its frame (+0xa4), the visible rows (+0xb0, +0xac of
    them) that overlap its frame, translated by the scroll (+0x50); the arrows (+0xa8)."""
    m, g = sc.mem, sc.g
    _sx, sy_min = calc_scroll_min(m, lc)
    w, h = m.f32(lc + I_W), m.f32(lc + I_H)
    _frame_kind(sc, m.s32(lc + 0xa4), w, h)
    x, y = m.f32(lc + I_X), m.f32(lc + I_Y)
    g.set_scissor(_ti(x), _ti(y), _ti(w), _ti(h))
    k = 0
    while k < m.s32(lc + 0xac):
        it = m.u64(m.u64(lc + 0xb0) + 8 * k)
        k += 1
        if not it or not m.u8(it + I_VISIBLE):
            continue
        v1 = (_fadd(m.f32(it + I_X), m.f32(lc + 0x50)), _fadd(m.f32(it + I_Y), m.f32(lc + 0x54)))
        v2 = (_fadd(m.f32(lc + I_X), v1[0]), _fadd(m.f32(lc + I_Y), v1[1]))
        a = max(_ti(m.f32(lc + I_X)), _ti(v2[0]))
        b = max(_ti(m.f32(lc + I_Y)), _ti(v2[1]))
        c = min(_ti(_fadd(m.f32(lc + I_X), m.f32(lc + I_W))), _ti(_fadd(v2[0], m.f32(it + I_W))))
        d = min(_ti(_fadd(m.f32(lc + I_Y), m.f32(lc + I_H))), _ti(_fadd(v2[1], m.f32(it + I_H))))
        if c > a and d > b:
            g.push_matrix()
            g.translate(v1[0], v1[1], 0.0)
            draw_item(sc, it)
            g.pop_matrix()
    g.reset_scissor()
    if m.u8(lc + 0xa8):
        _scroll_arrows(sc, lc, m.u32(sc.gc + 0x17540), sy_min)


def _draw_member_info_item(sc, it: int) -> None:
    """``JobsMenuMemberInfoItem::Draw``: dimmed unless +0xbb, a border window (pressed /
    active), the member panel (+0xa4: 0 ``DrawMemberInfo`` in the menu's mode, 1 ``Sub``, 2
    ``Sub2``; +0xa8 the member, +0xb0 its controller), the *all* hand pulsing (+0xb9), the
    hand (+0xb8)."""
    m, t = sc.mem, sc.text
    w, h = m.f32(it + I_W), m.f32(it + I_H)
    if not m.u8(it + 0xbb):
        t.set_color(0x80)
        sc.gc_fill_rect(0, 0, _ti(w), _ti(h))
    ba = m.u8(it + 0xba)
    if ba:
        kind = 2 if m.u8(it + 0xe) else 0
    else:
        kind = 2 if m.u8(it + B_PRESSED) else 0
    sc.border_window(0, 0, _ti(w), _ti(h), 0xff, kind, 0, False)
    p = m.u64(it + 0xa8)
    if p and m.u8(p + 0x30) != 0xff:
        mode = m.s32(it + 0xa4)
        ctrl = m.u64(it + 0xb0)
        if mode == 2:
            sc.draw_member_info_sub(p, ctrl, -0x40, -2)
        elif mode == 1:
            sc.draw_member_info_sub(p, ctrl, -0x40, -2)
        elif mode == 0:
            sc.draw_member_info(p, ctrl, 0, -3, sc.gi(0x34a50))
    if m.u8(it + 0xb9):
        fr = m.s32(sc.gc + 0x17540)
        r = fr - _cdiv(fr, 3) * 3
        v = r * 0xff
        v16 = (v & 0xffff) - 0x10000 if v & 0x8000 else v & 0xffff
        alpha = int(v16 / 2)
        y = _ti(_fadd(_fadd(_fmul(h, 0.5), -16.0), 2.0))
        sc.draw_cursor(2, y, 0, alpha, False, with_alpha=True)
    if m.u8(it + 0xb8):
        sc.draw_cursor(0, _ti(_fadd(_fmul(h, 0.5), -16.0)), 0, 0xff, True, with_alpha=True)


def _draw_scroll_bar(sc, it: int) -> None:
    """``JobsMenuScrollBar::Draw``: ``DrawScrollBar(+0xa8, +0xa4, +0xac, 0, 0, h)``."""
    m = sc.mem
    sc.scroll_bar(m.s32(it + 0xa8), m.s32(it + 0xa4), m.s32(it + 0xac), 0, 0, _ti(m.f32(it + I_H)))


def _draw_move_button(sc, it: int) -> None:
    """``JobsMenuMoveButton::Draw``: sprite +0xa8, +1 on the blink of its counter +0xac."""
    m = sc.mem
    sc.draw_icon(m.s32(it + 0xa8) + _blink(m.u32(it + 0xac)), 0.0, 0.0, 9, 0, 0xa0, -0x100)


def _draw_jobs_button(sc, b: int) -> None:
    """``JobsMenuButton::Draw``: its face by kind (+0xa4: 1 a window, 2 / 5 / 6 / 7 border windows
    of their states, 3 a button, 4 a two-line underline, 9..12 an arrow sprite), then the icon
    (+0xa8, +1 pressed with +0xb5) and the label (+0x78; +0x70 its font size, +0xbc 0 one line,
    1 / 2 multi-line, +0x80 bits 1 / 2 centred / right, +0x84 the x offset, +0xb6 blinking,
    +0x74 its colour), the hand (+0xb4)."""
    m, g, t = sc.mem, sc.g, sc.text
    w, h = m.f32(b + I_W), m.f32(b + I_H)
    kind = m.s32(b + 0xa4)
    alpha = m.s32(b + 0xb0)
    pressed, active, b7 = m.u8(b + B_PRESSED), m.u8(b + 0x12), m.u8(b + 0xb7)
    if kind == 1:
        t.draw_window(g, 0, 0, _ti(w), _ti(h), alpha)
    elif kind in (2, 7):
        st = 0 if not b7 else (2 if pressed else active)
        sc.border_window(0, 0, _ti(w), _ti(h), alpha, st, 1 if kind == 7 else 0, False)
    elif kind == 3:
        sc.draw_button(0, 0, _ti(w), _ti(h), alpha, bool(pressed or active), -0x100)
    elif kind == 4:
        vx, vy = _fadd(w, -1.0), _fadd(h, -1.0)
        a3, b3, c3 = (0.0, vy, 0.0), (_fmul(0.5, vx), vy, 0.0), (vx, vy, 0.0)
        g.draw_line_c(a3, b3, -1, 0xff)
        g.draw_line_c(b3, c3, 0xff, -1)
        g.reset_scissor()
    elif kind == 5:
        on = False
        if b7:
            on = bool(pressed)
            if m.u8(b + 0xb8):
                on = m.u64(m.u64(b + 0x20) + 8) == b or bool(pressed)
        sc.border_window(0, 0, _ti(w), _ti(h), alpha, 2 if on else 0, 0, False)
    elif kind == 6:
        st, bd = (0, 0) if not b7 else (pressed << 1, active << 1)
        sc.border_window(0, 0, _ti(w), _ti(h), alpha, st, bd, False)
    elif kind in (9, 10, 11, 12):
        vis = m.u8(b + 0xe)
        ident = {9: (8, 9), 10: (10, 11), 11: (0xa9, 0xaa), 12: (0xbe, 0xbd)}[kind][1 if vis else 0]
        sc.draw_icon(ident, 0.0, 0.0, 9, 0, 0xff, -0x100)
    alpha = 0xff if kind != 0 else m.s32(b + 0xb0)
    ic = m.s32(b + 0xa8)
    icon = ic + int(ic >= 0 and bool(m.u8(b + 0xb5)) and bool(pressed))
    icon = icon - (1 << 32) if icon >= 1 << 31 else icon
    label = m.u64(b + B_LABEL)
    iw = 0
    old = 0
    if icon >= 0:
        iw = sc.icon_size(icon)[0]
    tw = (iw + 8 if label else iw) if icon >= 0 else 0
    font = g.font
    if label:
        lab = m.cstr(label)
        if m.s32(b + 0x70) >= 1 and font is not None:
            old = _ti(font.size)
            font.set_size(_ti(f32(float(m.s32(b + 0x70)))))
        mode = m.s32(b + 0xbc)
        if mode == 1:
            tw = tw + L.get_string_width_r(g, lab, -1)
        elif mode == 0:
            tw = tw + L.get_string_width(g, lab)
    x = _ti(m.f32(b + 0x84))
    fl = m.u32(b + 0x80)
    if fl >> 1 & 1:
        x = _ti(_fadd(_fmul(f32(w - float(tw)), 0.5), float(x)))
    elif fl >> 2 & 1:
        x = _ti(_fadd(f32(w - float(tw)), float(x)))
    if icon >= 0:
        sc.draw_icon(icon, float(min(x, 0x28)), _fmul(h, 0.5), 0x11, 0, alpha, -0x100)
        x = iw + x + (8 if label else 0)
    if label:
        fr = m.s32(sc.gc + 0x17540)
        q = _cdiv(fr, 12)
        if not m.u8(b + 0xb6) or q - _cdiv(q, 4) * 4 <= 2:
            t.set_color(m.s32(b + 0x74))
            mode = m.s32(b + 0xbc)
            if mode == 2:
                t.draw_string_multi_line(g, lab, _ti(_fmul(w, 0.5)), _ti(_fmul(h, 0.5)), 0x12, -1)
            elif mode == 1:
                t.draw_string_multi_line(g, lab, x, _ti(_fmul(h, 0.5)), 0x11, -1)
            elif mode == 0:
                t.draw_string(lab, x, _ti(_fmul(h, 0.5)), 0x11)
        if m.s32(b + 0x70) >= 1 and font is not None:
            font.set_size(_ti(f32(float(old))))
    if m.u8(b + 0xb4):
        sc.draw_cursor(0, _ti(_fadd(_fmul(h, 0.5), -16.0)), 0, m.u8(b + 0x74), True, with_alpha=True)


def _draw_list_control(sc, lc: int) -> None:
    """``JobsMenuListControl::Draw``: a grid of +0xa4 rows × +0xa8 columns of +0xd0 × +0xd4
    cells, scrolled by (+0x50, +0x54), over the entries (+0xc8, 0x18 each: enabled, icon,
    label, number; +0xc0 of them); the selected cell (+0xf8, or +0x100 in state 2) framed, an
    optional header cell spanning the first row (+0xb8); the move hand (+0xb1) and the arrows
    (+0xb0)."""
    m, g, t = sc.mem, sc.g, sc.text
    cw, ch = m.f32(lc + 0xd0), m.f32(lc + 0xd4)
    w, h = m.f32(lc + I_W), m.f32(lc + I_H)
    cols, rows = m.s32(lc + 0xa8), m.s32(lc + 0xa4)
    hr = _fdiv(h, ch)
    y_min = min(0, _ti(fmsub32(f32(f32(float(rows)) - hr), ch, -4.0)))
    k = m.s32(lc + 0xac)
    if k == 2:
        sc.window_frame(0x14, 0, 0, _ti(w), _ti(h), 0xa0, -0x100)
    elif k == 1:
        t.draw_window(g, 0, 0, _ti(w), _ti(h), 0xa0)
    x, y = m.f32(lc + I_X), m.f32(lc + I_Y)
    g.set_scissor(_ti(_fadd(x, 2.0)), _ti(_fadd(y, 2.0)), _ti(_fadd(w, -4.0)), _ti(_fadd(h, -4.0)))
    font = g.font
    old = float(_ti(font.size)) if font is not None else 0.0
    if font is not None and m.s32(lc + 0xb4) >= 1:
        font.set_size(_ti(f32(float(m.s32(lc + 0xb4)))))
    sel_row = sel_col = -1
    ents = m.u64(lc + 0xc8)
    r = 0
    while r < m.s32(lc + 0xa4):
        cols = m.s32(lc + 0xa8)
        s0 = fma32(m.f32(lc + 0xd4), float(r), m.f32(lc + 0x54))
        s1 = float(_ti(s0))
        r_ok = not (_fadd(m.f32(lc + 0xd4), s1) < 0.0) and not (_fadd(m.f32(lc + I_H), -4.0) < s1)
        if r_ok and cols >= 1:
            base = cols * r
            yy = _ti(s0) + 2
            s11 = float(yy)
            c = 0
            while c < m.s32(lc + 0xa8):
                cols = m.s32(lc + 0xa8)
                cw = m.f32(lc + 0xd0)
                c0 = fma32(cw, float(c), m.f32(lc + 0x50))
                c1 = float(_ti(c0))
                s12 = cw
                cell = c
                c += 1
                if _fadd(s12, c1) < 0.0 or _fadd(m.f32(lc + I_W), -4.0) < c1:
                    continue
                s13 = m.f32(lc + 0xd4)
                idx = base + cell
                flags = m.s32(lc + 0xe0)
                header = False
                if m.u8(lc + 0xb8):
                    if idx == 0:
                        header, flags, s12 = True, 0x12, _fmul(s12, float(cols))
                    elif idx < cols:
                        continue
                xx = _ti(c0) + 2
                if idx >= m.s32(lc + 0xc0):
                    sc.border_window(xx, yy, _ti(s12), _ti(s13), 0xa0, 0, 0, m.u8(lc + 0xf5))
                    continue
                sel = m.s32(lc + 0xf8)
                st = m.s32(lc + 0x18)
                state = 0
                if (st != 2 and idx == sel) or (st == 2 and idx == m.s32(lc + 0x100)):
                    if m.u8(lc + 0xe5):
                        state = 2
                    else:
                        e6, e4, f5 = m.u8(lc + 0xe6), m.u8(lc + 0xe4), m.u8(lc + 0xf5)
                        state = f5 if (e6 or not e4 or f5) else 2
                if idx == sel:
                    sel_row, sel_col = r, cell
                e = ents + idx * 0x18
                colour = -1 if m.u8(e) else -0x7f7f7f01
                sc.border_window(xx, yy, _ti(s12), _ti(s13), 0xa0, state, 0, m.u8(lc + 0xf5))
                label = m.u64(e + 8)
                if header:
                    if label:
                        t.draw_string(m.cstr(label), _ti(_fadd(_fmul(s12, 0.5), float(xx))),
                                      _ti(_fadd(_fmul(s13, 0.5), s11)), 0x12)
                    continue
                icon = m.s32(e + 4)
                iw = sc.icon_size(icon)[0] if icon >= 0 else 0
                if label:
                    if m.u8(lc + 0xf4):
                        L.get_string_width_r(g, m.cstr(label), -1)
                    else:
                        L.get_string_width(g, m.cstr(label))
                s14 = float(xx)
                xi = _ti(_fadd(m.f32(lc + 0xd8), s14))
                if icon >= 0:
                    sc.draw_icon(icon, float(xi), _fadd(m.f32(lc + 0xdc), s11), flags, 0, 0xff, -0x100)
                    xi = iw + xi + (8 if m.u64(e + 8) else 0)
                t.set_color(colour)
                label = m.u64(e + 8)
                if label:
                    ly = _ti(_fadd(m.f32(lc + 0xdc), s11))
                    if m.u8(lc + 0xf4):
                        t.draw_string_multi_line(g, m.cstr(label), xi, ly, flags, -1)
                    else:
                        t.draw_string(m.cstr(label), xi, ly, flags)
                n = m.s32(e + 0x14)
                if n >= 1:
                    s = sc.game.sprintf(b'%d', [n])
                    t.draw_string(s, _ti(_fadd(_fadd(s12, s14), -32.0)), _ti(_fadd(_fmul(s13, 0.5), s11)), 0x14)
        r += 1
    if m.s32(lc + 0xb4) > 0 and font is not None:
        font.set_size(_ti(old))
    g.reset_scissor()
    if m.u8(lc + 0xb1):
        g.set_scissor(_ti(_fadd(x, -32.0)), _ti(y), _ti(_fadd(m.f32(lc + I_W), -4.0)), _ti(m.f32(lc + I_H)))
        cw, ch = m.f32(lc + 0xd0), m.f32(lc + 0xd4)
        ry = float(_ti(fma32(ch, float(sel_row), m.f32(lc + 0x54))))
        mx = _ti(fma32(cw, float(sel_col), m.f32(lc + 0x50)))
        my = _ti(_fadd(_fadd(_fmul(ch, 0.5), ry), -16.0))
        sc.draw_move_cursor(mx, my, m.s32(lc + 0x110))
        g.reset_scissor()
    if m.u8(lc + 0xb0):
        _scroll_arrows(sc, lc, m.u32(lc + 0x10c), float(y_min))


def _draw_equip_list(sc, el: int) -> None:
    """``JobsMenuEquipList::Draw``: the two hands (+0xb0 the selected one): their slots, the
    labels (system string 0x4A / 0x4B, 0x49 for a two-handed hold; grey when the hand may not
    change), the held items (+0xa8 → +0x164 / +0x168) with their icons."""
    m, t, g = sc.mem, sc.text, sc.g
    h = m.f32(el + I_H)
    if sc.is_small_font() & 1:
        sc.set_font_size(0xc)
    rec = m.u64(el + 0xa8)
    for k in (0, 1):
        sel = m.u32(el + 0xb0)
        x5 = k * 0x126
        mi = m.s8(m.u64(rec + 8) + 0x30)
        colour = -1 if sc.is_part_equip(k, mi) else -0x7f7f7f01
        text_id = 0x49 if sc.is_both_hand(k, mi) else (k | 0x4a)
        hh = _ti(_fadd(h, -4.0))
        sc.border_window(x5 + 2, 2, 0x3c, hh, 0xa0, int(sel == k), 0, False)
        sc.border_window(x5 + 0x3e, 2, 0xea, hh, 0xa0, int(sel == k), 0, False)
        t.set_color(colour)
        t.draw_string(T.get_system_message(sc.game, text_id), x5 + 0x20,
                      _ti(_fadd(_fmul(_fadd(h, -4.0), 0.5), 2.0)), 0x12)
    if sc.is_small_font() & 1:
        sc.set_font_size(0x10)
    for k, off, ix, tx in ((0, 0x164, 70.0, 0x5c), (1, 0x168, 364.0, 0x182)):
        rec = m.u64(el + 0xa8)
        ok = sc.is_part_equip(k, m.s8(m.u64(rec + 8) + 0x30))
        item = m.s32(m.u64(el + 0xa8) + off)
        if item > 0:
            data = sc.item_data(item)
            yy = _fadd(_fmul(_fadd(m.f32(el + I_H), -4.0), 0.5), 2.0)
            sc.draw_icon(m.u8(data + 0x10) * 2 + 0x3a, ix, yy, 0x11, 0, 0xff, -0x100)
            t.set_color(-1 if ok else -0x7f7f7f01)
            t.draw_string(m.cstr(m.u64(data)), tx, _ti(yy), 0x11)


def _draw_horizontal_bar(sc, it: int) -> None:
    """``JobsMenuHolizontalBar::Draw``: a slider — the track, the filled part (+0xa8 of +0xa4,
    the knob +0xac wide) and the knob."""
    m, g = sc.mem, sc.g
    w, h = m.f32(it + I_W), m.f32(it + I_H)
    g.colour = 0xff
    g.fill_rect(1, 1, _ti(_fadd(w, -1.0)), _ti(_fadd(h, -1.0)))
    sc.border_window(0, 0, _ti(w), _ti(h), 0xff, 0, 0, False)
    v = 0
    n = m.s32(it + 0xa4)
    if n != 0:
        a = m.s32(it + 0xa8) * _ti(f32(_fadd(m.f32(it + I_W), -4.0) - float(m.s32(it + 0xac))))
        a = (a & 0xFFFFFFFF) - (1 << 32) if a & 0x80000000 else a & 0xFFFFFFFF
        v = _cdiv(a, n)
    hh = _ti(_fadd(m.f32(it + I_H), -4.0))
    g.fill_rect_c(2, 2, v, hh, 0xc8c8ff, -1, 0xc8c8ff, -1)
    sc.uvdata_ex(0xb3, _ti(float(v + 2)), 2, m.s32(it + 0xac), hh, 9, 0, 0xff, -1)
    sc.window_frame(0xab, v + 2, 2, m.s32(it + 0xac), hh, 0xff, -1)


def _draw_purchase_cell(sc, it: int) -> None:
    """``PurchaseItemCell::Draw``: a border window, the product's name (+0xa8 → +0, white
    when +0x29) wrapped, its price (+0x10) or, once bought (system save byte 0x19 + +0xb0),
    system string 0x156; the hand (+0xf)."""
    m, g = sc.mem, sc.g
    w, h = m.f32(it + I_W), m.f32(it + I_H)
    sc.border_window(0, 0, _ti(w), _ti(h), 0xff, m.u8(it + 0xe) << 1, 0, False)
    p = m.u64(it + 0xa8)
    if p:
        g.colour = 0xffffffff if m.u8(p + 0x29) else 0x808080ff
        L.draw_string_r(g, m.cstr(m.u64(p)), 0x20, _ti(_fmul(h, 0.5)), 0x11, _ti(_fadd(_fadd(w, -32.0), -100.0)))
        if sc.system_save(m.s32(it + 0xb0) + 0x19) == 0:
            s2 = m.u64(p + 0x10)
            s = m.cstr(s2) if s2 else None
        else:
            s = T.get_system_message(sc.game, 0x156)
        if s is not None:
            L.draw_string(g, s, _ti(_fadd(m.f32(it + I_W), -16.0)), _ti(_fmul(m.f32(it + I_H), 0.5)), 0x14)
    if m.u8(it + B_PRESSED):
        sc.draw_cursor(2, _ti(_fadd(_fmul(m.f32(it + I_H), 0.5), -16.0)), 0, 0xff, True, with_alpha=True)


def _draw_slide_pad(sc, it: int) -> None:
    raise NotImplementedError('JobsMenuSlidePad::Draw needs the touch panel and the pad\'s sprite rect: '
                              'ffd.menus.slide_pad.SlidePad.draw (0.38.0)')


DRAW: Dict[str, Callable] = {
    'MenuItem': _draw_menu_item, 'MenuPanel': _draw_menu_panel, 'MenuButton': _draw_menu_button,
    'JobsMenuItemListControl': _draw_item_list_control, 'JobsMenuMemberInfoItem': _draw_member_info_item,
    'JobsMenuScrollBar': _draw_scroll_bar, 'JobsMenuMoveButton': _draw_move_button,
    'JobsMenuButton': _draw_jobs_button, 'JobsMenuListControl': _draw_list_control,
    'JobsMenuEquipList': _draw_equip_list, 'JobsMenuHolizontalBar': _draw_horizontal_bar,
    'PurchaseItemCell': _draw_purchase_cell, 'JobsMenuSlidePad': _draw_slide_pad}

__all__ = ['CLASSES', 'CLASS_TAGS', 'get_item', 'draw_widget', 'draw_item', 'class_of']
