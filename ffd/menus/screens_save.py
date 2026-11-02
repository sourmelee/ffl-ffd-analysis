"""FFD Android menu screens, part 6: the save / load scene, the title, the dialogs and the
cursor sprites (``GameClass::SaveSceneDraw``, ``DrawSaveSlotList``, ``DrawSaveSlot``,
``DrawSaveSlotInfo``, ``DrawSaveIcon``, ``TitleSceneDraw``, ``DialogDraw``, ``InputDialogDraw``,
``DrawCursorSpr``) on the GameClass image.

The save scene's words: +0x4e0d0 the purpose (0 save, 1 load, 5 the copy …), +0x4e0ec the
state, +0x4e0f0 the slot under the cursor, +0x4e0f4 the copy source, +0x4e0e0 / +0x4e0e4 the
fade; per slot (15) a header at +0x4e104 + 0x28·k (+0 used, +4 play time, +0x10 map, +0x14 the
leader's name index into ``*(+0x1a000)``, +0x24 flags) and its party at +0x4e584 + 0x2620·k
(MEMBER_STATUS, 0x4c4 each) with their sprites' controllers at +0x74f08 + 0xf0·(8·(k % 15) + i).
``ReadSaveSceneSlotImage`` (it loads a slot's sprites from the save) is an injected answer;
``MtxEfcCtrl::Draw`` (the title's effect) and ``SpriteClass::ImgUVSet`` are recorded calls.
Spec: ``docs/formats/menu_text.md`` §6.
"""

from __future__ import annotations

from typing import Callable

from ..effects.keyframe import f32, trunc_i32
from ..text import layout as L
from ..text import tokens as T
from . import widgets as W
from .draw import FIXED_RECTS, _s32
from .screens import MENU, _cdiv, _half
from .screens_shop import ShopScreens

GC_SAVE_PURPOSE, GC_SAVE_STATE, GC_SAVE_CUR, GC_SAVE_SRC = 0x4e0d0, 0x4e0ec, 0x4e0f0, 0x4e0f4
GC_SAVE_FADE, GC_SAVE_FADE_T = 0x4e0e0, 0x4e0e4
GC_SLOTS, SLOT_SIZE = 0x4e104, 0x28
GC_SLOT_PARTY, SLOT_PARTY_SIZE = 0x4e584, 0x2620
GC_SLOT_ANIMS, ANIM_SIZE = 0x74f08, 0xf0
GC_NAMES = 0x1a000
#: ``g_SaveSceneMessage`` (.so 0x319d20): the save info's line by purpose
SAVE_MESSAGES = (53, 56, 58, 58, 42, 53, 403, 0)
SAVE_LIST_STATES = (0, 1, 4, 5, 0x15, 0x32, 0x34)
SAVE_INFO_STATES = (2, 3, 10, 0x14, 0x1e, 100)


class SaveScreens(ShopScreens):
    """:class:`ffd.menus.screens_shop.ShopScreens` plus the save scene, the title and the
    dialogs (GameClass routines)."""

    read_slot_image: Callable[[int, int, int, int], int] = staticmethod(lambda k, a, b, c: 0)
    #: string literals of the .so a routine draws, by address (supplied by the caller)
    so_strings: dict = {}

    def so_string(self, addr: int) -> bytes:
        try:
            return self.so_strings[addr]
        except KeyError:
            raise NotImplementedError(f'the .so string at {addr:#x} is not supplied') from None

    # ------------------------------------------------------------ helpers ---
    def _rec16(self, rec: int, off: int) -> int:
        """A layout record's 16-bit field read directly (−1 past the count)."""
        m = self.mem
        lay = self.layout()
        n = (m.s8(lay) << 8) | m.u8(lay + 1)
        if n <= rec:
            return -1
        a = lay + 2 + rec * 14 + off
        return (m.s8(a) << 8) | m.u8(a + 1)

    def _bob(self, frame: int) -> int:
        c = _s32(frame)
        c = c - _cdiv(c, 16) * 16
        c8 = (c & 0xff) - 0x100 if c & 0x80 else c & 0xff
        q = c8 + ((c8 >> 13 & 3) if c8 < 0 else 0)
        q8 = (q & 0xff) - 0x100 if q & 0x80 else q & 0xff
        return (3 - (q8 >> 2)) & 0xff

    def gc_draw_layout_bg(self) -> None:
        """The menu background (``DrawMenuBG``'s two gradients, drawn inline)."""
        self.draw_menu_bg()

    # ------------------------------------------------------------ the save scene ---
    def save_scene_draw(self) -> None:
        """``GameClass::SaveSceneDraw``: the slot list or a slot's info by state, else black;
        then the fade (+0x4e0e0: 0 in, 2 out, seven steps)."""
        g, t = self.g, self.text
        st = self.gi(GC_SAVE_STATE)
        if st in SAVE_LIST_STATES:
            self.draw_save_slot_list()
        elif st in SAVE_INFO_STATES:
            self.draw_save_slot_info(self.gi(GC_SAVE_CUR))
        else:
            t.set_color(-1)
            self.gc_fill_rect(0, 0, 0x280, 0x180)
        ph, tt = self.gi(GC_SAVE_FADE), self.gi(GC_SAVE_FADE_T)
        if ph == 2:
            v = min(7, tt)
        elif ph == 0:
            v = max(0, _s32(7 - tt))
        else:
            return
        if _s32(v * 0xff) < 7:
            return
        g.colour = (_s32(v * 0xff) & 0xFFFFFFFF) // 7
        g.fill_rect(0, 0, 0x280, 0x180)

    def draw_save_slot_list(self) -> None:
        """``DrawSaveSlotList``: the frame, the title and the hint (by purpose), the fifteen
        slots (``DrawSaveSlot``; one slot's sprites loaded per frame)."""
        m, t, g = self.mem, self.text, self.g
        self.draw_menu_bg()
        self.dl(0x11c)
        self.dl(0x11d)
        self.draw_widget()
        purpose = self.gi(GC_SAVE_PURPOSE)
        rec = {0: 0xb1, 5: 0xf8, 1: 0xb2}.get(purpose)
        title = b'' if rec is None else T.parse_message_one_line(self.game, self.sys_string(rec))
        if purpose == 0:
            hint = self.sysmes_ptr(0x1e5)
        elif purpose == 1:
            hint = self.sysmes_ptr(0x1e6)
        elif purpose == 5:
            a = T.parse_message_one_line(self.game, self.sys_string(0xb1))
            b = T.parse_message_one_line(self.game, self.sys_string(0xb4))
            hint = self._keep(self.game.sprintf(b'%s%s', [a, b]))
        else:
            hint = self._keep(b'')
        self.set_user_message(0, self._keep(title))
        self.set_user_message(1, hint)
        t.set_color(-1)
        self.dl(0x11e)
        self.dl(0x11f)
        if self.gi(GC_SAVE_STATE) != 0:
            g.set_scissor(0, self.gi(MENU + 0xbf0), 0x280, self.gi(MENU + 0xbf8))
            go = True
            for k in range(15):
                r = self.draw_save_slot(k, go)
                go = go and not r
            g.reset_scissor()

    def draw_save_slot(self, k: int, load: bool) -> bool:
        """``DrawSaveSlot(k, load)``: slot *k*'s row when on screen — "File n", the hands
        (copy source, cursor), and for a used slot the party's sprites (loaded first when
        *load*), the leader's details (records 0x123..0x135), the map name (``SplitString``
        and joined), the play time; an empty slot record 0x122.  True when it loaded."""
        m, t = self.mem, self.text
        y = _s32(k * 0x58 - self.gi(MENU + 0xbe4))
        if y < -0x58 or self.gi(MENU + 0xbf8) <= y:
            return False
        if self._rec16(0x11c, 3) == -1 and ((m.s8(self.layout()) << 8) | m.u8(self.layout() + 1)) < 0x11d:
            x, yy = 1, -1
        else:
            x, yy = _s32(self._rec16(0x11c, 3) + 2), self._rec16(0x11c, 5)
        self.draw_edge(x, _s32(y + yy + 2), 0x250, 0x58, False)
        s = T.parse_message_one_line(self.game, self.sys_string(0xb6))
        self.set_user_message(2, self._keep(self.game.sprintf(b'%s%d', [s, _s32(k + 1)])))
        t.set_color(-1)
        self.dl(0x120, 0, y)
        data, tex = self.ptr(0x4de58), m.u64(self.ptr(0x4de50) + 0x28)
        if self.gi(GC_SAVE_STATE) == 5 and self.gi(GC_SAVE_SRC) == k:
            ry = self._rec16(0x120, 5)
            self.uvdata(data, tex, 0, float(self._bob(self.gi(0x17540))), float(_s32(y + ry - 4)), 0.0, 9, 0,
                        _s32(self.gi(0x17568) << 7 | 0xffffff40))
        if self.gi(GC_SAVE_CUR) == k:
            ry = self._rec16(0x120, 5)
            self.uvdata(data, tex, 0, float(self._bob(self.gi(0x17540))), float(_s32(y + ry - 8)), 0.0, 9, 0, -1)
        hdr = self.gc + GC_SLOTS + k * SLOT_SIZE
        loaded = 0
        if m.s32(hdr) == 0:
            self.dl(0x122, 0, y)
            return False
        n = _s32(self.globals.get('g_ActivePartyCount', 0))
        leader = 0
        party = self.gc + GC_SLOT_PARTY + k * SLOT_PARTY_SIZE
        anims = self.gc + GC_SLOT_ANIMS + ((k - _cdiv(k, 15) * 15) * 8) * ANIM_SIZE
        if n >= 1:
            need = False
            for i in range(n):
                if m.u8(party + i * T.MEMBER_SIZE + 0x30) != 0xff:
                    need = need or m.s32(anims + i * ANIM_SIZE + 0xb0) == 0
            if need:
                loaded = self.read_slot_image(k, 0, 1, int(load) & 1)
            dx = 0
            for i in range(n):
                p = party + i * T.MEMBER_SIZE
                c = anims + i * ANIM_SIZE
                if m.u8(p + 0x30) != 0xff:
                    if leader == 0:
                        m.w64(self.gc + T.GC_MEMBER, p)
                        leader = p
                    if m.s32(c + 0xb0) > 0:
                        self.set_anime_id(c, 0)
                        m.w64(self.gc + T.GC_ANIMS, c)
                        self.dl(0x136, dx, y)
                dx += 0x30
        t.set_color(-1)
        nm = m.s32(hdr + 0x14)
        names = self.ptr(GC_NAMES)
        if nm == 0 and m.u8(hdr + 0x24) >> 1 & 1:
            self.set_user_message(0, m.u64(names + 8))
        else:
            self.set_user_message(0, m.u64(names + _s32(nm) * 8))
        lang = self.gi(0xc)
        dxn = -0x18 if lang == 1 else (-0xc if lang == 2 else 0)
        self.dl(0x123, dxn, y)
        for rec in (0x126, 0x127, 0x128, 0x129):
            self.dl(rec, 0, y)
        t.set_color(-1)
        self.dl(0x12a, 0, y)
        t.set_color(-1)
        self.dl(0x12b, 0, y)
        t.set_color(-1)
        self.dl(0x12c, 0, y)
        t.set_color(self._hp_colour(leader))
        self.dl(0x12d, 0, y)
        for rec in range(0x12e, 0x133):
            t.set_color(-1)
            self.dl(rec, 0, y)
        if not self.check_job_master(leader, m.u8(leader + 0x34)):
            self.dl(0x133, 0, y)
            self.dl(0x134, 0, y)
        else:
            self.dl(0x135, 0, y)
        mp = m.s32(hdr + 0x10)
        s = self.mem.cstr(m.u64(self.ptr(0x1a020) + mp * 8)) if 0 < mp < self.gi(0x1a030) else b''
        acc = b''
        for piece in T.split_string(self.game, s):
            acc = self.game.sprintf(b'%s%s', [acc, piece])
        self.set_user_message(0, self._keep(acc))
        self.dl(0x137, 0, y)
        m.w32(self.gc + T.GC_INTS, m.s32(hdr + 4))
        self.dl(0x138, 0, y)
        return bool(loaded & 1)

    def draw_save_slot_info(self, k: int) -> None:
        """``DrawSaveSlotInfo(k)``: the confirmation screen for slot *k*: the frames, the
        widget (+0x7bf90), the title line (purpose), the question (string 0x1da in states 2 /
        3, else by purpose), the map name (centred when too wide), the play time (records
        0x14b..0x14e)."""
        m, t, g = self.mem, self.text, self.g
        self.draw_menu_bg()
        for rec in (0x2a, 0x139, 0x13a, 0x13b, 0x13c, 0x13d):
            self.dl(rec)
        w = self.ptr(0x7bf90)
        if w:
            W.draw_widget(self, w)
        self.draw_widget()
        purpose = self.gi(GC_SAVE_PURPOSE) & 0xFFFFFFFF
        line = b''
        if purpose < 6:
            bit = 1 << purpose
            if bit & 0x23:
                s = T.parse_message_one_line(self.game, self.sys_string(0xb6))
                line = self.game.sprintf(b'%s%d', [s, _s32(k + 1)])
            elif bit & 0xc:
                line = T.parse_message_one_line(self.game, self.sys_string(0xfa))
        t.set_color(-1)
        self.set_user_message(0, self._keep(line))
        self.dl(0x13f)
        st = self.gi(GC_SAVE_STATE)
        if st != 0x15:
            t.set_color(-0x33ff01)
            if st & 0xFFFFFFFE == 2:
                q = self.sys_string(0x1da)
            else:
                q = self.sys_string(SAVE_MESSAGES[self.gi(GC_SAVE_PURPOSE)])
            self.set_user_message(0, self._keep(T.parse_message_one_line(self.game, q)))
            self.dl(0x141)
        hdr = self.gc + GC_SLOTS + _s32(k) * SLOT_SIZE
        mp = m.s32(hdr + 0x10)
        s = m.cstr(m.u64(self.ptr(0x1a020) + mp * 8)) if 0 < mp < self.gi(0x1a030) else b''
        x, y, w2, _h = self.rect(0x14a)
        sw = L.get_string_width(g, s)
        g.colour = 0xffffffff
        if w2 < sw:
            L.draw_string(g, s, _s32(x + _half(w2)), y, 10)
        else:
            L.draw_string(g, s, x, y, 9)
        t.set_color(-1)
        m.w32(self.gc + T.GC_INTS, m.s32(hdr + 8))
        m.w32(self.gc + T.GC_INTS + 4, m.s32(hdr + 4))
        for rec in (0x14b, 0x14c, 0x14d, 0x14e):
            self.dl(rec)

    def draw_save_icon(self, k: int, x: int, y: int) -> None:
        """``DrawSaveIcon(k, x, y)``: rectangle *k* of ``FIXED_RECTS`` from texture 1."""
        tex = self.texture(1)
        u, v, w, h = FIXED_RECTS[k]
        self.image(tex, float(x), float(y), float(w), float(h), float(u), float(v), float(w), float(h), 0, 0xff)

    # ------------------------------------------------------------ dialogs ---
    def dialog_draw(self) -> None:
        """``GameClass::DialogDraw``: the dimmed screen (+0x4df14), the window, the title
        (+0x4df00) and the message (+0x4df08, wrapped at 432; the split width 617 meanwhile), the
        buttons (+0x4dee8), the arrow unless a one-button dialog (+0x4def4 = 1)."""
        m, t, g = self.mem, self.text, self.g
        m.w32(self.gc + 0x17584, 0x269)
        if m.u8(self.gc + 0x4df14):
            t.set_color(0x80)
            self.gc_fill_rect(-1, -1, 0x282, 0x182)
        t.draw_window(g, 0x60, 0x60, 0x1c0, 0xa0, 0xff)
        y = 0x90 if self.gi(0x4def4) == 1 else 0xb0
        if self.ptr(0x4df00):
            y += 0x10
        t.set_color(-1)
        title = self.ptr(0x4df00)
        if title:
            s = m.cstr(title)
            t.draw_string_low(s, _s32(0x140 - (t.string_width(s) >> 1)), 0x70)
        msg = self.ptr(0x4df08)
        t.draw_string_multi_line(g, m.cstr(msg) if msg else None, 0x140, y, 0x12, 0x1b0)
        wd = self.ptr(0x4dee8)
        if wd:
            W.draw_widget(self, wd)
        if self.gi(0x4def4) != 1:
            yy = float((self.mem.u32(self.gc + 0x17540) >> 2 & 2) ^ 0xe3)
            self.uvdata(self.ptr(0x4de58), m.u64(self.ptr(0x4de50) + 0x28), 0x95, 491.0, yy, 0.0, 9, 0, -1)
        m.w32(self.gc + 0x17584, 0x280)

    def input_dialog_draw(self) -> None:
        """``GameClass::InputDialogDraw``: the window and the digits (+0x7bfb0, +0x7bfa8 of
        them right to left from x 368), the selected one (+0x7bfac) in red with an outline."""
        t, g = self.text, self.g
        t.draw_window(g, 0x104, 0xb4, 0x78, 0x18, 0xff)
        n = self.gi(0x7bfa8)
        x = 0x170
        k = 0
        while k < n:
            d = self.gi(0x7bfb0 + k * 4)
            if k == self.mem.u32(self.gc + 0x7bfac):
                t.set_color(-0xffff01)
                for dx, dy in ((0, 0xbb), (1, 0xba), (1, 0xbb)):
                    t.draw_string_low(self.game.sprintf(b'%d', [d]), _s32(x + dx), dy)
            t.set_color(-1)
            t.draw_string_low(self.game.sprintf(b'%d', [d]), _s32(k * -8 + 0x170), 0xba)
            k += 1
            x -= 8

    def draw_cursor_spr(self, ident: int, x: int, y: int, a: int = 0, b: int = 0xff, blink: bool = False) -> None:
        """``DrawCursorSpr``: ``SpriteClass::ImgUVSet(1, id (+2 on the blink), x, 8, 40, 16, 16,
        y, a, b)`` (recorded)."""
        d = ((self.mem.u32(self.gc + 0x17540) >> 2 ^ 0xFFFFFFFF) & 2) if blink else 0
        self.g._call('SpriteClass::ImgUVSet', 1, _s32(d + ident), _s32(x), 8, 0x28, 0x10, 0x10, _s32(y), _s32(a),
                     _s32(b))

    # ------------------------------------------------------------ the title ---
    def title_scene_draw(self) -> None:
        """``GameClass::TitleSceneDraw``: the backdrop (faded in from state 2), the effect
        (+0x169f0, recorded), the logo bar with the copyright (system string 0x25; its
        sprite's size injected), the "touch" prompt (state 1, blinking), the menu widget
        (+0x169e8) with its hand, the dialogs (state 2000), the badge (texture 4), the fade
        (states 10 / 11)."""
        m, t, g = self.mem, self.text, self.g
        gc = self.gc
        v = min(self.gi(0x16a08), 0x14)
        if self.gi(0x17634) < 2:
            col = 0xff
        else:
            v = _cdiv(v * 0xff, 0x14)
            col = (v * 0x1000000 | v * 0x10000 | v * 0x100 | 0xff) & 0xFFFFFFFF
        g.colour = col
        g.fill_rect(0, 0, 0x280, 0x180)
        efc = self.ptr(0x169f0)
        m.w64(efc + 0x20, m.u64(gc + 0x169f8))
        m.w32(efc + 0x28, m.u32(gc + 0x16a00))
        g._call('MtxEfcCtrl::Draw', efc)
        cr = self.sys_string(0x25)
        iw = self.icon_size(0xa8)[0]                    # MtxAnmData::GetUVDataSize(0xa8): the logo's size
        w = _s32(L.get_string_width(g, cr) + iw)
        x = _s32(0x27f - w) if _s32(0x27e - w) < 0 else _s32(0x27e - w)
        fx = f32(m.f32(gc + 0x169f8) + float(x >> 1))
        xi = trunc_i32(fx)
        a = _cdiv(min(self.gi(0x169e4), 0x1e) * 0xff, 0x1e)
        c = (_cdiv(a * 0xf0, 0xff) | 0xffffff00) & 0xFFFFFFFF
        g.fill_rect_c(xi + 8, 0x166, w - 0xe, 0xc, 0xffffff00, 0xffffff00, c, c)
        g.fill_rect_c(xi + 8, 0x172, w - 0xe, 0xc, c, c, 0xffffff00, 0xffffff00)
        g.fill_ellipse(xi + 8, 0x172, 24.0, 0xc, 0x5a, 0x10e, c, 0xffffff00, 8)
        g.fill_ellipse(_s32(w + xi - 6), 0x172, 24.0, 0xc, 0x10e, 0x1c2, c, 0xffffff00, 8)
        self.uvdata(self.ptr(0x4de58), m.u64(self.ptr(0x4de50) + 0x28), 0xa8, float(xi), 370.0, 0.0, 0x11, 0, -1)
        g.font.shadow = 0
        t.set_color(a)
        fs = L.get_font_size(g)
        t.draw_string_low(cr, _s32(xi + iw + 2), _s32(0x172 - _half(fs)))
        g.font.shadow = 1
        st = self.gi(0x17634) & 0xFFFFFFFF
        menu = False
        if st < 0xc and 1 << st & 0xc08:
            menu = True
        elif st < 0xc and 1 << st & 0x12:
            lc = efc
            ok = lc == 0 or float(m.s32(lc + 0x50)) <= m.f32(lc + 0x34)
            fr = self.gi(0x17540)
            if ok and st == 1 and fr - _cdiv(fr, 0x1e) * 0x1e < 0x14:
                pr = self.sys_string(0x26)
                L.get_string_width(g, pr)
                t.set_color(-1)
                sw = t.string_width(pr)
                fs = L.get_font_size(g)
                t.draw_string_low(pr, _s32(0x140 - (sw >> 1)), _s32(0x14c - _half(fs)))
            return
        elif st == 0x3e9:
            t.draw_window(g, 4, 0, 0x278, 0x38, 0xff)
            t.set_color(-1)
            t.draw_string_low(self.so_string(LOAD_ERROR_TEXT), 0xc, 8)
            tex = self.texture(1)
            yy = float(_s32((m.u32(gc + 0x17540) >> 2 | 0xfffffffd) + 0x32))
            self.image(tex, 623.0, yy, 12.0, 7.0, 26.0, 49.0, 12.0, 7.0, 0, 0xff)
            return
        elif st == 2000:
            menu = True
        else:
            return
        if menu:
            wd = self.ptr(0x169e8)
            if wd:
                g.font.shadow = 0
                W.draw_widget(self, wd)
                sel = self.gi(0x16a0c)
                if sel >= 0:
                    it = W.get_item(m, wd, sel)
                    if it:
                        x0 = _s32(trunc_i32(f32(m.f32(it + W.I_X) + -16.0)) + self._bob(self.gi(0x17540)))
                        self.uvdata(self.ptr(0x4de58), m.u64(self.ptr(0x4de50) + 0x28), 0, float(x0),
                                    float(trunc_i32(m.f32(it + W.I_Y))), 0.0, 9, 0, -1)
                g.font.shadow = 1
            if self.gi(0x17634) == 2000:
                g.colour = 0x80
                g.fill_rect(0, 0, 0x280, 0x180)
                t.draw_window(g, 0xc4, 0x6a, 0xf8, 0xac, 0xff)
                W.draw_widget(self, self.ptr(0x16a10))
            self.image(self.texture(4), 572.0, 4.0, 64.0, 64.0, 0.0, 0.0, 64.0, 64.0, 0, 0xff)
            st = self.gi(0x17634)
            if st == 0xb:
                v = max(0, _s32(7 - self.gi(0x1764c)))
            elif st == 10:
                v = min(7, self.gi(0x1764c))
            else:
                return
            if _s32(v * 0xff) > 6:
                g.colour = (_s32(v * 0xff) & 0xFFFFFFFF) // 7
                g.fill_rect(0, 0, 0x280, 0x180)


#: the title's state-1001 message (a string literal of the .so: the vectors replace it)
LOAD_ERROR_TEXT = 0x71b26

__all__ = ['SaveScreens', 'SAVE_MESSAGES']
