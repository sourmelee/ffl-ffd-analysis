"""FFD Android's field HUD (0.38.0): the widget ``FieldSceneInit`` builds (the touch pad and the
save / menu buttons), the script buttons of op 0xa0, the system-menu resets, and the touch
block of ``MoveMainProcess`` that turns the pad and the buttons into keys.

Reference model, verified on the original ``libjniproxy.so`` under Unicorn
(``tools/hud_oracle.py`` family ``field``; the touch block by ``tools/event_oracle.py`` family
``ftouch``; ``docs/formats/maps.md`` "The field HUD").

**The widget** (FC+0xfbd8, a ``MenuWidget``): first the slide pad (FC+0xfbe0: frame 0, 0, 640,
384, id 1, catches touches anywhere), then the **save** button (FC+0xfbf0: ``JobsMenuButton``
face 3, id 3, system string 0x20 — as wide as its label + 16 at x 0x204 − the label's width, or
0x60 at 0x1b4 when the label is narrower than 0x55 —, y 6, height 0x28) and the **menu** button
(FC+0xfbe8: face 3, id 2, system string 0x1bb, at (0x21c, 6), 0x60 × 0x28), both hidden at
alpha 200; FC+0xfc10 = 5, byte FC+0xfbf8 = 1; an empty second widget FC+0xfc00; eight
``MtxPrimitive`` (4, 1, 0xccc) at FC+0xdbb0; FC+0x40..0x5f, FC+0x60, FC+0xfbd0 cleared.

**Script buttons** (op 0xa0): eight slots — FC+0xfc30 + 8·k the button, FC+0xfc70 + 4·k its
id (−1 free), FC+0xfc90 + k *select* (the confirm key presses it), FC+0xfc98 + k *follow* (it
takes the menu button's shown / alpha / colour each frame); a button is a ``JobsMenuButton``
face 3 with id 0x10000 | id, hidden at alpha 200, its label in font size 14 when wider than
its width − 16, added to the field widget.  ``AddScriptButton`` of an id in use moves and
relabels that button; a new one takes the first slot with no button and a negative id (none
free: nothing).
"""

from __future__ import annotations

from typing import Callable, List, Optional

from ..menus import slide_pad as SP
from ..menus import touch as TC
from ..menus import widgets as W

WIDGET, PAD, MENU_BTN, SAVE_BTN, WIDGET2 = 0xfbd8, 0xfbe0, 0xfbe8, 0xfbf0, 0xfc00
MENU_TOUCH, MENU_WAIT, FRAMES, PRIMS = 0xfbf8, 0xfc10, 0xfbd0, 0xdbb0
SB_ITEMS, SB_IDS, SB_SELECT, SB_FOLLOW, SB_N = 0xfc30, 0xfc70, 0xfc90, 0xfc98, 8
GC_GFX, GC_MENU_ENABLE = 0x172f8, 0x3447c
SYS_SAVE, SYS_MENU = 0x20, 0x1bb
B_FACE, B_ICON, B_ALPHA, B_FONT, B_COLOUR = 0xa4, 0xa8, 0xb0, 0x70, 0x74


class Heap:
    """The routines' ``operator new`` / ``new[]`` / ``_MALLOC``: a bump allocator (nothing is
    reused) over a region of *mem*."""

    def __init__(self, mem, base: int, size: int):
        self.mem, self.top, self.end = mem, base, base + size
        mem.map(base, size)

    def new(self, n: int) -> int:
        a = (self.top + 15) & ~15
        if a + n > self.end:
            raise MemoryError('heap full')
        self.top = a + max(16, n + 16)
        return a


class FieldHud:
    """The field's HUD on a FieldClass at *fc* (in *mem*, on the routines' heap) with the touch
    model *t* (``ffd.menus.touch.Touch`` with the slide pad installed); *game* the
    ``ffd.text.tokens.Game`` (system strings), *width(s)* ``MtxGraphics3D::GetStringWidth``;
    *calls* receives the recorded calls."""

    def __init__(self, t: TC.Touch, heap: Heap, fc: int, game, width: Callable[[bytes], int],
                 calls: Optional[List[list]] = None):
        self.t, self.mem, self.heap, self.fc, self.game, self.width = t, t.mem, heap, fc, game, width
        self.calls = calls if calls is not None else t.calls

    # ---------------------------------------------------------- objects ---
    def _item(self, cls: str) -> int:
        """``MenuItem::MenuItem`` + ``Initialize`` (what both leave) of a fresh 0xc0 object."""
        m = self.mem
        it = self.heap.new(0xc0)
        m.w64(it, W.CLASS_TAGS[cls])
        m.w16(it + TC.I_SHOWN, 0x101)
        m.w8(it + 0x14, 1)
        m.w8(it + 0x15, 1)
        m.w64(it + 0x70, 0xffffffffffffffff)
        m.w32(it + 0x80, 0x12)
        m.w32(it + 0x98, 0x7f7fffee)
        return it

    def new_widget(self) -> int:
        """``MenuWidget::MenuWidget`` + ``Initialize``: empty; +0x34 and +0x38 set (the widget
        deletes the nodes and the items it removes)."""
        w = self.heap.new(0x50)
        self.mem.w8(w + 0x34, 1)
        self.mem.w8(w + 0x38, 1)
        return w

    def add_item(self, w: int, it: int) -> None:
        """``MenuWidget::AddItem``: a node {next, prev, item} at the tail; the item's widget."""
        m = self.mem
        if not it:
            return
        node = self.heap.new(0x18)
        n = m.s32(w + TC.W_COUNT)
        if n == 0:
            m.w64(w + TC.W_HEAD, node)
        else:
            tail = m.u64(w + TC.W_TAIL)
            m.w64(tail, node)
            m.w64(node + 8, tail)
        m.w64(node + 0x10, it)
        m.w64(it + TC.I_WIDGET, w)
        m.w64(w + TC.W_TAIL, node)
        m.w32(w + TC.W_COUNT, n + 1)

    def remove_item(self, w: int, it: int) -> None:
        """``MenuWidget::RemoveItem``: the item's ``Finalize`` (its label freed), its deletion
        when the widget owns its items (+0x38) and the item does not opt out (+0xa1); unlinked
        (the count is left as it was)."""
        m = self.mem
        if not it:
            return
        for node in TC.nodes(m, w):
            if m.u64(node + 0x10) != it:
                continue
            m.w64(it + 0x78, 0)                       # Finalize (and the deleting destructor's)
            prev, nxt = m.u64(node + 8), m.u64(node)
            if prev:
                m.w64(prev, nxt)
            if nxt:
                m.w64(nxt + 8, prev)
            if m.u64(w + TC.W_HEAD) == node:
                m.w64(w + TC.W_HEAD, nxt)
            if m.u64(w + TC.W_TAIL) == node:
                m.w64(w + TC.W_TAIL, prev)
            m.w64(node, 0)
            m.w64(node + 8, 0)
            return

    def set_text(self, it: int, s: Optional[bytes]) -> None:
        """``MenuItem::SetText``: a copy of *s* (the old one freed)."""
        m = self.mem
        m.w64(it + 0x78, 0)
        if s is not None:
            p = self.heap.new(len(s) + 1)
            m.write(p, bytes(s) + b'\0')
            m.w64(it + 0x78, p)

    def new_button(self, face: int, ident: int, icon: int, text: Optional[bytes], x: int, y: int, w: int,
                   h: int) -> int:
        """``JobsMenuButton(face, id, icon, text, x, y, w, h)``: sound 1, alpha 0xa0, +0xb7 set."""
        m = self.mem
        it = self._item('JobsMenuButton')
        m.w32(it + B_COLOUR, 0xffffffff)
        m.w32(it + W.I_ID, ident)
        m.w32(it + B_FACE, face)
        m.w32(it + B_ICON, icon)
        m.w32(it + TC.B_SE, 1)
        m.w32(it + B_ALPHA, 0xa0)
        m.w32(it + 0xb4, 0x1000000)
        self.set_text(it, text)
        for off, v in ((TC.I_X, x), (TC.I_Y, y), (TC.I_W, w), (TC.I_CW, w), (TC.I_H, h), (TC.I_CH, h)):
            m.wf32(it + off, float(v))
        return it

    def new_pad(self, x: int, y: int, w: int, h: int) -> int:
        m = self.mem
        it = self._item('JobsMenuSlidePad')
        for off, v in ((TC.I_X, x), (TC.I_Y, y), (TC.I_W, w), (TC.I_CW, w), (TC.I_H, h), (TC.I_CH, h)):
            m.wf32(it + off, float(v))
        m.wf32(it + SP.P_RATIO, 1.0)
        return it

    # --------------------------------------------------------------- init ---
    def sysmes(self, i: int) -> bytes:
        """``GameClass::GetSystemMessage(i)`` (its tags expanded, ``ffd.text.tokens``)."""
        from ..text import tokens as T
        return T.get_system_message(self.game, i)

    def scene_init(self) -> None:
        """``FieldSceneInit`` (see the module)."""
        m, fc = self.mem, self.fc
        w = self.new_widget()
        m.w64(fc + WIDGET, w)
        pad = self.new_pad(0, 0, 0x280, 0x180)
        m.w64(fc + PAD, pad)
        m.w32(pad + W.I_ID, 1)
        m.w8(pad + TC.I_ANYWHERE, 1)
        self.add_item(w, pad)
        sw = self.width(self.sysmes(SYS_SAVE))
        bw, bx = (sw + 0x10, 0x204 - sw) if sw > 0x54 else (0x60, 0x1b4)
        save = self.new_button(3, 3, -1, self.sysmes(SYS_SAVE), bx, 6, bw, 0x28)
        m.w64(fc + SAVE_BTN, save)
        m.w16(save + TC.I_SHOWN, 0)
        m.w32(save + B_ALPHA, 200)
        self.add_item(w, save)
        menu = self.new_button(3, 2, -1, self.sysmes(SYS_MENU), 0x21c, 6, 0x60, 0x28)
        m.w64(fc + MENU_BTN, menu)
        m.w16(menu + TC.I_SHOWN, 0)
        m.w32(menu + B_ALPHA, 200)
        self.add_item(w, menu)
        m.w32(fc + MENU_WAIT, 5)
        m.w8(fc + MENU_TOUCH, 1)
        m.w64(fc + WIDGET2, self.new_widget())
        prims = self.heap.new(0x300)
        m.w64(fc + PRIMS, prims)
        for k in range(8):
            self.calls.append(['MtxPrimitive::Init', k, 4, 1, 0xccc])
        m.w32(fc + 0x60, 0)
        m.w32(fc + FRAMES, 0)
        m.write(fc + 0x40, bytes(0x20))

    # ----------------------------------------------------- script buttons ---
    def _slot_of(self, ident: int) -> Optional[int]:
        m, fc = self.mem, self.fc
        for k in range(SB_N):
            if m.u64(fc + SB_ITEMS + 8 * k) and m.s32(fc + SB_IDS + 4 * k) == ident:
                return k
        return None

    def init_script_buttons(self) -> None:
        """``InitScriptButton``: every slot empty, ids −1, flags clear (the buttons not freed)."""
        m, fc = self.mem, self.fc
        m.write(fc + SB_ITEMS, bytes(8 * SB_N))
        for k in range(SB_N):
            m.w32(fc + SB_IDS + 4 * k, -1)
        m.write(fc + SB_SELECT, bytes(16))

    def add_script_button(self, ident: int, text: bytes, x: int, y: int, w: int, h: int, select: bool,
                          follow: bool) -> None:
        m, fc = self.mem, self.fc
        k = self._slot_of(ident)
        if k is not None:
            it = m.u64(fc + SB_ITEMS + 8 * k)
            self.set_text(it, text)
            for off, v in ((TC.I_X, x), (TC.I_Y, y), (TC.I_W, w), (TC.I_H, h)):
                m.wf32(it + off, float(v))
        else:
            k = next((j for j in range(SB_N) if not m.u64(fc + SB_ITEMS + 8 * j)
                      and m.s32(fc + SB_IDS + 4 * j) < 0), None)
            if k is None:
                return
            it = self.new_button(3, ident | 0x10000, -1, text, x, y, w, h)
            m.w16(it + TC.I_SHOWN, 0)
            m.w32(it + B_ALPHA, 200)
            if self.width(text) > w - 0x10:
                m.w32(it + B_FONT, 0xe)
            m.w64(fc + SB_ITEMS + 8 * k, it)
            m.w32(fc + SB_IDS + 4 * k, ident)
            self.add_item(m.u64(fc + WIDGET), it)
        m.w8(fc + SB_SELECT + k, int(bool(select)))
        m.w8(fc + SB_FOLLOW + k, int(bool(follow)))

    def remove_script_button(self, ident: int) -> None:
        """``RemoveScriptButton``: its button out of its widget (``ResetSelectState`` first when
        it is the active item), the slot emptied (id −1, flags clear)."""
        m, fc = self.mem, self.fc
        k = self._slot_of(ident)
        if k is None:
            return
        it = m.u64(fc + SB_ITEMS + 8 * k)
        w = m.u64(it + TC.I_WIDGET)
        if m.u64(w + TC.W_ACTIVE) == it:
            TC.reset_active(self.t, w, select=True)
            w = m.u64(it + TC.I_WIDGET)
        self.remove_item(w, it)
        m.w64(fc + SB_ITEMS + 8 * k, 0)
        m.w32(fc + SB_IDS + 4 * k, -1)
        m.w8(fc + SB_SELECT + k, 0)
        m.w8(fc + SB_FOLLOW + k, 0)

    def release_script_buttons(self) -> None:
        """``ReleaseScriptButton``: every button with an id and a widget removed, its slot emptied."""
        m, fc = self.mem, self.fc
        for k in range(SB_N):
            it = m.u64(fc + SB_ITEMS + 8 * k)
            if it and m.s32(fc + SB_IDS + 4 * k) >= 0 and m.u64(it + TC.I_WIDGET):
                self.remove_item(m.u64(it + TC.I_WIDGET), it)
                m.w64(fc + SB_ITEMS + 8 * k, 0)
                m.w32(fc + SB_IDS + 4 * k, -1)
                m.w8(fc + SB_SELECT + k, 0)
                m.w8(fc + SB_FOLLOW + k, 0)

    def sync_script_buttons(self, waiting: bool, next_mode: bool, player_active: bool) -> None:
        """``SyncScriptButton``: shown (and drawn) only while the player can move with menus
        enabled (GameClass +0x3447c bit 0) and no mode change is pending — and no event waits
        in its root frame (*waiting*); a *follow* button takes the menu button's shown, alpha
        and colour."""
        m, fc = self.mem, self.fc
        on = 0
        if not waiting:
            self.calls.append(['IsUpdateNextMainMode'])
            if not next_mode:
                self.calls.append(['GetChara', 0])
                self.calls.append(['IsMovePlayerActive'])
                if player_active:
                    on = m.u8(self.t.gc + GC_MENU_ENABLE) & 1
        menu = m.u64(fc + MENU_BTN)
        for k in range(SB_N):
            it = m.u64(fc + SB_ITEMS + 8 * k)
            if not it or m.s32(fc + SB_IDS + 4 * k) < 0:
                continue
            m.w8(it + TC.I_SHOWN, on)
            m.w8(it + TC.I_DRAWN, on)
            if m.u8(fc + SB_FOLLOW + k):
                m.w16(it + TC.I_SHOWN, m.u16(menu + TC.I_SHOWN))
                m.w32(it + B_ALPHA, m.s32(menu + B_ALPHA))
                m.w32(it + B_COLOUR, m.u32(menu + B_COLOUR))

    def is_select_push_enabled(self) -> bool:
        """``IsScriptButtonSelectPushEnable``: a script button with *select* is up."""
        m, fc = self.mem, self.fc
        return any(m.u64(fc + SB_ITEMS + 8 * k) and m.s32(fc + SB_IDS + 4 * k) >= 0 and m.u8(fc + SB_SELECT + k)
                   for k in range(SB_N))

    def push_id(self) -> int:
        """``GetPushScriptButtonID`` (= ``GetReferenceEtc`` case 5): the id of the script button
        released on this frame, or −1."""
        m = self.mem
        w = m.u64(self.fc + WIDGET)
        if m.s32(w + TC.W_RESULT) == 1 and m.u32(w + TC.W_RESULT + 4) >> 16 & 1:
            return m.u32(w + TC.W_RESULT + 4) & 0xffff
        return -1

    # ------------------------------------------------------------ resets ---
    def reset_system_menu_state(self) -> None:
        """``ResetSystemMenuState``: the field widget's active item reset (``ResetActiveItem``,
        ``ResetSelectState``), the pad hidden and not steered, the touch's tap consumed."""
        m, fc = self.mem, self.fc
        w = m.u64(fc + WIDGET)
        if not w:
            return
        TC.reset_active(self.t, w)
        TC.reset_active(self.t, w, select=True)
        pad = m.u64(fc + PAD)
        m.w8(pad + SP.P_SHOWN, 0)
        m.w8(pad + SP.P_STEERED, 0)
        m.w8(self.t.ti + TC.T_TAP, 0)

    def reset_system_menu_button_state(self, param: int, clear_tap: bool) -> None:
        """``ResetSystemMenuButtonState(param, tap)``: ``ResetSelectState`` when the menu button
        is the active item; both buttons hidden, alpha 0, colour white at alpha 0; FC+0xfc10 =
        param + 5; with *tap* the touch's tap consumed."""
        m, fc = self.mem, self.fc
        w = m.u64(fc + WIDGET)
        if not w:
            return
        menu = m.u64(fc + MENU_BTN)
        if m.u64(w + TC.W_ACTIVE) == menu:
            TC.reset_active(self.t, w, select=True)
            menu = m.u64(fc + MENU_BTN)
        for b in (menu, m.u64(fc + SAVE_BTN)):
            m.w16(b + TC.I_SHOWN, 0)
            m.w32(b + B_ALPHA, 0)
            m.w32(b + B_COLOUR, 0xffffff00)
        m.w32(fc + MENU_WAIT, param + 5)
        if clear_tap:
            m.w8(self.t.ti + TC.T_TAP, 0)


__all__ = ['FieldHud', 'Heap', 'WIDGET', 'PAD', 'MENU_BTN', 'SAVE_BTN', 'WIDGET2', 'SB_ITEMS', 'SB_IDS',
           'SB_SELECT', 'SB_FOLLOW']


# ================================================================== dumps (the checks) ===
def dump(rd, fc: int, cls_of) -> dict:
    """The HUD as the checks compare it, without pointers: the field widget (its items in list
    order — class, bytes +8..+0xc0 with the widget and label pointers zeroed, the label, whose
    widget —, active / last / released as indices, the touched flag, the result, the ownership
    flags, the tail's item), the pad / menu / save / script-button slots as indices, the slot ids
    and flags, FC+0xfc10, FC+0xfbf8, FC+0xfbd0, FC+0x60, FC+0x40..0x5f, the second widget, the
    primitives.  *rd*: ``u8``, ``s32``, ``u32``, ``u64``, ``read``, ``cstr``."""
    w = rd.u64(fc + WIDGET)
    w2 = rd.u64(fc + WIDGET2)
    items, node, seen = [], rd.u64(w + TC.W_HEAD) if w else 0, 0
    while node and seen < 64:
        items.append(rd.u64(node + 0x10))
        node = rd.u64(node)
        seen += 1
    idx = {it: k for k, it in enumerate(items)}

    def ref(p):
        return None if p == 0 else idx.get(p, 'x')

    def owner(p):
        return None if p == 0 else 'w' if p == w else 'w2' if p == w2 else 'x'

    def item(it):
        raw = bytearray(rd.read(it + 8, 0xb8))
        raw[0x18:0x20] = bytes(8)
        raw[0x70:0x78] = bytes(8)
        lab = rd.u64(it + 0x78)
        return [cls_of(it), raw.hex(), None if not lab else rd.cstr(lab).hex(), owner(rd.u64(it + TC.I_WIDGET))]

    def widget(x):
        if not x:
            return None
        tail = rd.u64(x + TC.W_TAIL)
        return {'n': rd.s32(x + TC.W_COUNT), 'touched': rd.u8(x + TC.W_TOUCHED),
                'res': [rd.s32(x + TC.W_RESULT + 4 * k) for k in range(3)],
                'own': [rd.u8(x + 0x34), rd.u8(x + 0x38)], 'head0': rd.u64(x + TC.W_HEAD) == 0,
                'tail': None if not tail else ref(rd.u64(tail + 0x10))}
    out = {'w': widget(w), 'w2': widget(w2), 'items': [item(it) for it in items]}
    if w:
        out.update({'active': ref(rd.u64(w + TC.W_ACTIVE)), 'last': ref(rd.u64(w + TC.W_LAST)),
                    'rel': ref(rd.u64(w + TC.W_RELEASED))})
    out.update({'pad': ref(rd.u64(fc + PAD)), 'menu': ref(rd.u64(fc + MENU_BTN)), 'save': ref(rd.u64(fc + SAVE_BTN)),
                'slots': [ref(rd.u64(fc + SB_ITEMS + 8 * k)) for k in range(SB_N)],
                'ids': [rd.s32(fc + SB_IDS + 4 * k) for k in range(SB_N)], 'flags': rd.read(fc + SB_SELECT, 16).hex(),
                'words': [rd.s32(fc + MENU_WAIT), rd.u8(fc + MENU_TOUCH), rd.s32(fc + FRAMES), rd.s32(fc + 0x60)],
                'low': rd.read(fc + 0x40, 0x20).hex(), 'prims': rd.u64(fc + PRIMS) != 0})
    return out


# ================================================================== the touch block of MoveMainProcess ===
#: CalcSubDir's diagonal (minus the main direction's bit) → its extra key (``MoveMainProcess``'s table)
SUB_KEYS = (0x20000, 0x80000, 0x20000, 0x10000, 0x20000, 0x20000, 0x20000, 0x40000)
DIR_KEYS = {1: 0x20000, 2: 0x80000, 4: 0x10000, 8: 0x40000}      # up, down, left, right
KEY_SELECT, KEY_SAVE, KEY_MENU = 0x100020, 0x200000, 0x400000
GC_KEYS_A, GC_KEYS_B, GC_PAD_TYPE = 0x17544, 0x17548, 0x1a140


class FrameTouch:
    """What ``MoveMainProcess``'s touch block reads and writes, per frame: the touch panel
    (*held* +6, *held2* +7, *up* +0x10, *tap* +0x14, the point *pos*), the field widget's active
    item (*active*: None or the item's name) and result (*result*: kind, id), the pad (*shown*
    +0xa2, *steered* +0xa4, *centre*), the answers of ``CalcDir`` (*dir*, its *length*),
    ``CalcSubDir`` (*sub*), ``GetPadSize`` (*size*), ``IsIPad``, ``GameClass::KeyState``
    (*key_state*), the GameClass's two key masks (*masks*) and pad type, the script-button
    slots (*slots*: [(present, id, select)] × 8), and App +0x2c / +0x30 (*keys*, *trigger*) it
    ORs keys into."""

    def __init__(self, **kw):
        self.held = self.held2 = self.up = self.tap = False
        self.pos = (0.0, 0.0)
        self.active = None
        self.result = (0, 0)
        self.shown = self.steered = False
        self.centre = (0.0, 0.0)
        self.dir, self.length, self.sub, self.size = 0, 0.0, 0, 0.0
        self.ipad = self.key_state = False
        self.masks = (0, 0)
        self.pad_type = 0
        self.slots = [(False, -1, False)] * SB_N
        self.keys = self.trigger = 0
        for k, v in kw.items():
            setattr(self, k, v)


def _pad_away(t: FrameTouch) -> bool:
    """The touch is at least ``GetPadSize`` from the pad's centre."""
    from ..effects.keyframe import f32
    dx, dy = f32(t.pos[0] - t.centre[0]), f32(t.pos[1] - t.centre[1])
    return not TC.length(dx, dy) < f32(t.size)


def touch_busy(t: FrameTouch, hooks: list) -> None:
    """The touch block while an event runs, a mode change is pending or special 7 counts: a
    released tap is the confirm key (App +0x30 |= 0x100020, the tap consumed); with no active
    item, a shown pad the touch is ``GetPadSize`` or more away from is reset (``ResetActiveItem``,
    ``ResetSelectState``, hidden, not steered, the tap consumed).  (The caller clears byte
    FC+0xfbf8.)"""
    if t.up and t.tap:
        t.trigger |= KEY_SELECT
        t.tap = False
        if t.active is None and t.shown:
            hooks.append(('JobsMenuSlidePad::GetPadSize',))
            if _pad_away(t):
                hooks.append(('MenuWidget::ResetActiveItem',))
                hooks.append(('MenuWidget::ResetSelectState',))
                t.shown = t.steered = False
                t.tap = False


def touch_main(t: FrameTouch, hooks: list) -> None:
    """The touch block on a quiet frame (from the 16th): a button released on — a script button
    (id | 0x10000) with *select* is the confirm key, the save button (3) key 0x200000, the menu
    button (2) key 0x400000, the pad (1: a tap) the confirm key in both words when no *select*
    script button is up and the touch tapped; else the pad's direction once it is past 0.05 of
    the pad (0.005 on an iPad or with pad type 1): up / down / left / right keys 0x20000 /
    0x80000 / 0x10000 / 0x40000 plus the diagonal's second key — held (App +0x2c) and, unless
    the key is masked, already held or the touch did not tap, triggered (App +0x30)."""
    from ..effects.keyframe import f32
    kind, ident = t.result
    if kind == 1:
        ident &= 0xFFFFFFFF
        if ident >> 16 & 1:
            ident &= 0xffff
            for k, (present, sid, select) in enumerate(t.slots):
                if present and sid == ident:
                    if select:
                        t.trigger |= KEY_SELECT
                    break
        elif ident == 3:
            t.trigger |= KEY_SAVE
        elif ident == 2:
            t.trigger |= KEY_MENU
        elif ident == 1:
            if not any(p and s >= 0 and sel for p, s, sel in t.slots) and t.tap:
                t.keys |= KEY_SELECT
                t.trigger |= KEY_SELECT
        return
    hooks.append(('JobsMenuSlidePad::CalcDir',))
    hooks.append(('IsIPad',))
    thr = f32(0.005) if (t.ipad or t.pad_type == 1) else f32(0.05)
    if f32(t.length) < thr:
        return
    d = t.dir & 0xFFFFFFFF
    if d == 0:
        return
    hooks.append(('JobsMenuSlidePad::CalcSubDir',))
    extra = (t.sub & 0xFFFFFFFF) & ~d & 0xFFFFFFFF
    key = DIR_KEYS.get(d, 0)
    none = d not in DIR_KEYS
    j = extra - 1
    if 0 <= j < 8 and 0x8b >> j & 1:
        key |= SUB_KEYS[j]
    elif none:
        return
    if not ((t.masks[0] | t.masks[1]) & key):
        hooks.append(('GameClass::KeyState', key))
        if not t.key_state and t.tap:
            t.trigger |= key
    t.keys |= key


def touch_tail(t: FrameTouch, menu_touch: int, hooks: list) -> None:
    """The end of the frame: when byte FC+0xfbf8 is clear and nothing is active, a held touch
    within ``GetPadSize`` of a shown pad makes the pad active (``SetActiveItem``); otherwise the
    system menu state is reset (``ResetSystemMenuState``).  (The caller sets FC+0xfbf8.)"""
    if menu_touch or t.active is not None or not t.held:
        return
    if t.shown:
        hooks.append(('JobsMenuSlidePad::GetPadSize',))
        if not _pad_away(t):
            hooks.append(('MenuWidget::SetActiveItem',))
            return
    hooks.append(('MenuWidget::ResetActiveItem',))
    hooks.append(('MenuWidget::ResetSelectState',))
    t.shown = t.steered = False
    t.tap = False
