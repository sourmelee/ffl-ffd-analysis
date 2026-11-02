"""FFD Android menu screens, part 2: the Item, Magic and Equip screens (``MenuClass::DrawItem``,
``DrawMenuItem``, ``DrawItemData``, ``DrawItemDetail``, ``DrawUseSelectChar``, ``DrawMagic``,
``DrawMagicHelp``, ``DrawEquip``) on the GameClass image.

The lists read the GameClass list words (+0x17650 the list kind, +0x17654 the count, +0x17658 /
+0x1765c the cursors, +0x1766c the entries, +0x1806c their icons), the bag (``*(+0x25340)``, an
item number per slot) and the item counts (``*(+0x25338)``, one int per item number), the field
command list (``*(+0x34440)``, its count +0x34430, its *usable* bytes ``*(+0x34438)``) and the
global ``s_ListRowCountAdj`` (rows beyond the base list height).  The target window
(``DrawUseSelectChar``) is the touch widget at MenuClass +0xc18 (:mod:`ffd.menus.widgets`).
Spec: ``docs/formats/menu_text.md`` §6.
"""

from __future__ import annotations

from ..text import tokens as T
from .draw import ICONTBL, _s32
from .screens import (GREY, L_ROW_H, L_SCROLL, L_TOP, L_VIEW_H, MN_ANIM_OF, MN_FRAME, MN_SEL_MEMBER,
                      MN_SLIDE_X, MN_STATE, Screens, _cdiv, _half)
from . import widgets as W

GC_LIST_KIND, GC_LIST_N, GC_LIST_CUR, GC_LIST_CUR2 = 0x17650, 0x17654, 0x17658, 0x1765c
GC_LIST, GC_LIST_ICON = 0x1766c, 0x1806c
GC_BAG, GC_COUNTS = 0x25340, 0x25338
GC_CMDS_N, GC_CMDS_OK, GC_CMDS = 0x34430, 0x34438, 0x34440
GC_BATTLE_FLAG = 0x42d01             # DrawMenuItem: the "battle only" items are usable
GC_MENU_FLAGS = 0x4deb0
MN_CUR, MN_CUR2, MN_CUR3 = 0x28, 0x2c, 0x30
MN_ITEM_REC = 0x2bc                  # the Item screen's mode button (record 0x93 + k)
MN_SORT_SHOWN = 0x2cc
MN_SELECT_ALL = 0x2c4                # the target window's *all* button
MN_MAGIC_ALL = 0x2b4
MN_EQUIP_SORT = 0x2d4
MN_MEM_DELTA, MN_MEM_USED = 0x870, 0x884
MN_STAT_OLD, MN_STAT_NEW = 0x308, 0x33c
#: ``MenuClass::g_EquipSortMessageList``: the Equip help line, [cursor · 3 + sort mode]
EQUIP_SORT_MESSAGES = (64, 65, 69, 64, 65, 69, 67, 68, 69, 67, 68, 69, 67, 68, 69)
#: the Item screen's list states (DrawItem): bits of the state
ITEM_LIST_STATES, ITEM_TARGET_STATES = 0x301f, 0x420


def _udiv(a: int, b: int) -> int:
    return 0 if b == 0 else (a & 0xFFFFFFFF) // (b & 0xFFFFFFFF)


class ItemScreens(Screens):
    """:class:`ffd.menus.screens.Screens` plus the Item / Magic / Equip screens."""

    # ------------------------------------------------------------ lookups ---
    @property
    def row_adj(self) -> int:
        return _s32(self.globals.get('s_ListRowCountAdj', 0))

    def bag(self, k: int) -> int:
        return self.mem.s32(self.ptr(GC_BAG) + _s32(k) * 4)

    def count(self, item: int) -> int:
        return self.mem.s32(self.ptr(GC_COUNTS) + _s32(item) * 4)

    def list_entry(self, k: int) -> int:
        return self.gi(GC_LIST + _s32(k) * 4)

    def memory(self, k: int) -> int:
        """``GetMemory(k)``: the Recollect pool (+0x4deb4)."""
        return self.gi(0x4deb4 + _s32(k) * 4)

    def is_learn_job(self, j: int) -> int:
        if j & 0xFFFFFFFF > 0x13:
            return 0
        return self.mem.u8(self.gc + (j >> 3) + 0x21524) >> (j & 7) & 1

    def mode_check(self, v: int) -> int:
        return int(self.gi(0x175f8) == v)

    def item_name(self, data: int) -> bytes:
        return self.mem.cstr(self.mem.u64(data))

    def set_user_message(self, k: int, addr: int) -> None:
        self.mem.w64(self.gc + T.GC_STRS + 8 * k, addr)

    def set_user_value(self, k: int, v: int) -> None:
        self.mem.w32(self.gc + T.GC_INTS + 4 * k, v)

    def sysmes_ptr(self, i: int) -> int:
        return self.game.sysmes(i)

    def sprintf_ptr(self, fmt: bytes, args) -> int:
        """``_sprintf``: formatted into the GameClass buffer, the result a temporary copy
        (``_STRDUP_TMP``) — the address of that copy."""
        return self._keep(self.game.sprintf(fmt, args))

    def gc_fill_rect(self, x: int, y: int, w: int, h: int) -> None:
        """``GameClass::FillRect``: the GameClass colour into the graphics, ``FillRect``."""
        self.g.colour = self.text.colour
        self.g.fill_rect(_s32(x), _s32(y), _s32(w), _s32(h))

    def dl(self, rec: int, ox: int = 0, oy: int = 0) -> None:
        self.draw_layout_data(rec, _s32(ox), _s32(oy))

    def dll(self, a: int, b: int, ox: int = 0, oy: int = 0) -> None:
        self.draw_layout_data_list(a, b, _s32(ox), _s32(oy))

    def rect(self, rec: int):
        return self.lp(rec, 2), self.lp(rec, 3), self.lp(rec, 6), self.lp(rec, 7)

    # ------------------------------------------------------------ for the widgets ---
    def icon_size(self, ident: int):
        """``GetIconSize(id)`` (``MtxAnmData::GetUVDataSize`` of the sprite data): an injected
        answer (w, h)."""
        return self.icon_size_fn(ident)

    icon_size_fn = staticmethod(lambda ident: (0, 0))

    def draw_move_cursor(self, x: int, y: int, frame: int) -> None:
        """``GameClass::DrawMoveCursor(x, y, frame)``: the hand at x + 3 − (frame % 16) / 4."""
        c = _s32(frame)
        c = c - int(c / 16) * 16 if c < 0 else c % 16
        dx = (3 - int(c / 4)) & 0xff
        self.uvdata(self.ptr(0x4de58), self.mem.u64(self.ptr(0x4de50) + 0x28), 0, float(_s32(x + dx)),
                    float(_s32(y)), 0.0, 9, 0, -1)

    def uvdata_ex(self, ident, x, y, w, h, a, b, c, d) -> None:
        """``GameClass::DrawIconEx``: ``MtxAnmData::DrawUVDataEx`` (recorded)."""
        self.g._call('DrawUVDataEx', self.ptr(0x4de58), self.mem.u64(self.ptr(0x4de50) + 0x28), _s32(ident),
                     _s32(x), _s32(y), _s32(w), _s32(h), _s32(a), _s32(b), _s32((d & 0xFFFFFF00) | (c & 0xFFFFFFFF)))

    def is_part_equip(self, k: int, member: int) -> bool:
        """``MenuClass::IsPartEquip(slot, member)``: the slot may change."""
        mb = self.gc + _s32(member) * T.MEMBER_SIZE + T.GC_MEMBERS
        return not self._equip_greyed(mb, k)

    def is_both_hand(self, k: int, member: int) -> bool:
        """``MenuClass::IsBothHand(hand, member)``: the hand holds an item that may not be
        removed (a two-handed hold)."""
        if k & 0xFFFFFFFF >= 2:
            return False
        m = self.mem
        mb = self.gc + _s32(member) * T.MEMBER_SIZE + T.GC_MEMBERS
        it = m.s16(mb + k * 2 + 0x4e)
        if it == 0:
            return False
        fl = m.u16(self.gc + it * T.ITEM_SIZE + T.GC_ITEMS + 0x26)
        return bool(fl & 1 or (m.u8(mb + 0x12c) >> 1 & 1 and fl >> 1 & 1))

    def system_save(self, k: int) -> int:
        """``GetSystemSave(k)``: byte *k* of ``*(+0x17570)``."""
        return self.mem.u8(self.ptr(0x17570) + _s32(k))

    # ------------------------------------------------------------ item rows ---
    def item_row_state(self, data: int):
        """``DrawMenuItem``'s rule: (icon offset, colour) — 0 / white when the item may be used
        here, 1 / grey otherwise."""
        m = self.mem
        f = m.u16(data + 0x20)
        if f >> 3 & 1:
            if self.mu8(0x1d) >> 2 & 1 and self.save_enabled() & 1:
                return 0, -1
            return 1, GREY
        battle = bool(f >> 1 & 1) and m.u8(self.gc + GC_BATTLE_FLAG) != 0
        if not f & 1:
            t = m.u8(data + 0x10)
            if t < 0x18:
                if t in (0, 0xf):
                    return 1, GREY
                return (1, GREY) if battle else (0, -1)
            return 1, GREY
        u = m.u8(data + 0x18)
        if u == 0:
            return 1, GREY
        if u == 0xe:
            if self.mode_check(3):
                tele = self.teleport_enabled()
                if not battle and tele & 1:
                    return 0, -1
            return 1, GREY
        if u == 0xd:
            if self.mode_check(3) and not battle:
                return 0, -1
            return 1, GREY
        return (1, GREY) if battle else (0, -1)

    def draw_menu_item(self, data: int, n: int, x: int, y: int, flags: int) -> None:
        """``DrawMenuItem(item, count, x, y, flags)``: the icon (+1 when not usable), the name
        and the count, white when the item may be used here."""
        if data == 0:
            return
        off, colour = self.item_row_state(data)
        t = self.mem.u8(data + 0x10)
        if t < 0x19 and ICONTBL[t]:
            self.draw_icon(off + ICONTBL[t], float(_s32(x + 0x1d)), float(_s32(y)), flags, 0, 0xff, -0x100)
        self.text.set_color(colour)
        self.text.draw_string(self.item_name(data), _s32(x + 0x35), y, (flags & 0x38) | 1)
        self.text.draw_value_string(n, _s32(x + 0x118), y, (flags & 0x38) | 4)

    def draw_item_data(self, data: int, x: int, y: int) -> None:
        """``DrawItemData(item, x, y)``: icon and name."""
        t = self.mem.u8(data + 0x10)
        if t < 0x19 and ICONTBL[t]:
            self.draw_icon(ICONTBL[t], float(_s32(x)), float(_s32(y)), 9, 0, 0xff, -0x100)
        self.text.set_color(-1)
        self.text.draw_string(self.item_name(data), _s32(x + 0x18), y, 9)

    def draw_item_detail(self, data: int) -> None:
        """``DrawItemDetail(item)``: the dimmed screen, a window, the item and the learnt jobs
        (+0x91 bit 1) that may equip it, three per row (grey: not by its type mask +0x18 or the
        item's job mask +0x5c)."""
        m, t = self.mem, self.text
        mask = 0
        for j in range(0x14):
            if self.is_learn_job(j) & 1 and m.u8(self.job_data(j) + 0x91) >> 1 & 1:
                mask |= 1 << j
        t.set_color(0x80)
        self.gc_fill_rect(0, 0, 0x280, 0x180)
        t.draw_window(self.g, 0x68, 0x70, 0x1a0, 0xca, 0xff)
        typ = m.u8(data + 0x10)
        if typ < 0x19 and ICONTBL[typ]:
            self.draw_icon(ICONTBL[typ], 128.0, 128.0, 9, 0, 0xff, -0x100)
        t.set_color(-1)
        t.draw_string(self.item_name(data), 0x98, 0x80, 9)
        t.draw_string(self.sys_string(0x75), 0x80, 0x9c, 9)
        n, y = 0, 0xb8
        for j in range(0x14):
            bit = 1 << j
            if not bit & mask:
                continue
            jd = self.job_data(j)
            t.set_color(-1)
            typ = m.u8(data + 0x10)
            jm = m.u32(data + 0x5c)
            if (typ > 0x17 or typ in (0, 0xf) or not m.u32(jd + 0x18) >> ((typ - 1) & 0x1f) & 1
                    or (jm != 0 and not jm & bit)):
                t.set_color(GREY)
            t.draw_string(self.item_name(jd), _s32(n * 0x80 + (n // 3) * -0x180 + 0x80), y, 9)
            n += 1
            if n % 3 == 0:
                y += 0x14

    def draw_use_select_char(self, all_on: int) -> None:
        """``DrawUseSelectChar(.., all)``: the target window (MenuClass +0xc18): item 0's eight
        member rows take their highlight (+0xb8: the active row, none with *all*) and *all*
        flag (+0xb9) — an empty row neither — then the widget is drawn."""
        m = self.mem
        wp = m.u64(self.mc + 0xc18)
        if wp == 0:
            return
        all_on = bool(all_on & 1)
        it = W.get_item(m, wp, 0)
        if it:
            rows = m.u64(it + 0xb0)
            for k in range(8):
                r = m.u64(rows + 8 * k)
                if r == 0:
                    continue
                if m.u8(r + 0x14) == 0:
                    m.w8(r + 0xb8, 0)
                    m.w8(r + 0xb9, 0)
                else:
                    m.w8(r + 0xb8, int(not all_on and m.u64(it + 0xe0) == r))
                    m.w8(r + 0xb9, int(all_on))
        W.draw_widget(self, wp)

    # ------------------------------------------------------------ the Item screen ---
    def draw_item(self) -> None:
        """``MenuClass::DrawItem``: the bag in two columns (list states 0..4, 12, 13), the
        target window (5, 10), the Memory screen (6); the mode buttons, the help line, the
        detail window (4)."""
        m, t, g = self.mem, self.text, self.g
        for off, v in ((0x6cc, 0x50), (0x6d0, 0x55), (0x6d4, 0x53)):   # the screen's help pages
            m.w32(self.mc + off, v)
        self.draw_menu_bg()
        t.set_color(-1)
        self.dl(0x92)
        st = self.mi(MN_STATE) & 0xFFFFFFFF
        if st < 0xe:
            bit = 1 << st
            if bit & ITEM_LIST_STATES:
                self.dll(0x8e, 0x8f)
                self.draw_widget()
            elif bit & ITEM_TARGET_STATES:
                self.dll(0x90, 0x91)
                self.draw_widget()
            elif st == 6:
                self._memory_head()
        alpha = (self.mi(MN_FRAME) & 1) << 7 | 0x40
        self.draw_widget()
        st = self.mi(MN_STATE) & 0xFFFFFFFF
        if st < 0xe and 1 << st & ITEM_LIST_STATES:
            self.dl(0x93)
            self.dl(0x95)
            self.border_window(*self.rect(0x93), 0xff, 0, 0, False)
            self.border_window(*self.rect(0x95), 0xff, 0, 0, False)
            rec = self.mi(MN_ITEM_REC) + 0x93
            cx, cy, ch = self.lp(rec, 2), self.lp(rec, 3), self.lp(rec, 7)
            s = self.mi(MN_STATE)
            fixed = s in (2, 0xc)
            self.draw_cursor(cx, _s32(cy + _half(ch) - 0x10), 0, 0xff if fixed else alpha, fixed,
                             with_alpha=True)
            st = self.mi(MN_STATE) & 0xFFFFFFFF
        if st < 0xe and 1 << st & ITEM_LIST_STATES:
            self._item_list(alpha)
            st = self.mi(MN_STATE) & 0xFFFFFFFF
        st = _s32(st)
        if st > 4:
            if st in (5, 10):
                self.draw_use_select_char(self.mu8(MN_SELECT_ALL))
            elif st == 6:
                self._memory_body()
            st = self.mi(MN_STATE)
        if st == 2:
            t.set_color(-1)
            self.set_user_message(0, self._keep(T.get_system_message(self.game, self.mi(MN_ITEM_REC) + 0x80)))
            self.dl(0x98)
        elif st == 0xc:
            t.set_color(-1)
            self.set_user_message(0, self._keep(T.get_system_message(self.game, self.mi(MN_SORT_SHOWN) + 0x3d)))
            self.dl(0x98)
        elif st != 6:
            it = self.bag(self.mi(MN_CUR))
            if it > 0:
                data = self.item_data(it)
                n = self.count(it)
                self.set_font_size(0xe)
                t.set_color(-1)
                if self.mi(MN_STATE) in (10, 5):
                    self.set_user_message(0, m.u64(data))
                    self.set_user_value(0, n)
                    self.dll(0x96, 0x97)
                self.set_user_message(0, m.u64(data + 8))
                self.dl(0x98)
                self.set_font_size(0x10)
        if self.mi(MN_STATE) == 4:
            it = self.bag(self.mi(MN_CUR))
            if it > 0:
                self.draw_item_detail(self.item_data(it))

    def _item_list(self, alpha: int) -> None:
        m, g = self.mem, self.g
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        self.rect(0x8e)
        h = self.lp(0x8e, 7)
        adj = self.row_adj
        rh = _cdiv(_s32(h - 4), _s32(adj + 6))
        half = _half(rh)
        n = _s32(adj * 2 + 0xe)
        for k in range(max(0, n)):
            q = _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H))
            idx = _s32(k + q * 2)
            x0 = _s32(self.lp(0x8e, 2) + (k & 1) * 0x126)
            bx = _s32(x0 + 2)
            y0 = self.lp(0x8e, 3)
            rhh = self.mi(L_ROW_H)
            q2 = _cdiv(self.mi(L_SCROLL), rhh)
            by = _s32(y0 + (k >> 1) * rh + (q2 * rhh - self.mi(L_SCROLL)) + 2)
            self.border_window(bx, by, 0x126, rh, 0xff, 0, 0, False)
            my = _s32(by + half)
            it = self.bag(idx)
            if it > 0:
                n_it = m.s32(self.ptr(GC_COUNTS) + (it & 0xFFFFFFFF) * 4)
                self.draw_menu_item(self.item_data(it), n_it, bx, my, 0x11)
            s = self.mi(MN_STATE)
            if s not in (0xc, 2):
                if s == 1 and idx == self.mi(MN_CUR2):
                    self.draw_cursor(x0, _s32(my - 0xc), 0, alpha, False, with_alpha=True)
                if idx == self.mi(MN_CUR):
                    self.draw_cursor(_s32(x0 - 2), _s32(my - 0x10), 0, 0xff, True, with_alpha=True)
        g.reset_scissor()

    def _memory_head(self) -> None:
        """State 6 (the Memory screen) before the common part: its frame, the item and its
        description."""
        m, t, g = self.mem, self.text, self.g
        self.draw_menu_bg()
        self.dll(0x168, 0x16a)
        self.dl(0x16b)
        self.draw_widget()
        t.set_color(-1)
        data = self.item_data(self.bag(self.mi(MN_CUR)))
        self.set_font_size(0xe)
        self.set_user_message(0, m.u64(data))
        self.dl(0x96)
        x, y, w, h = self.rect(0x98)
        g.colour = 0xffffffff
        s = T.parse_message_one_line(self.game, m.cstr(m.u64(data + 8)))
        t.draw_string_multi_line(g, s, x, _s32(y + _half(h)), 0x11, w)
        self.set_font_size(0x10)

    def _memory_body(self) -> None:
        """State 6: the five Recollect stats (+0x870 the item's deltas), then the pool."""
        m, t = self.mem, self.text
        item = self.bag(self.mi(MN_CUR))
        x, y, w, _h = self.rect(0x168)
        dy = 0
        for j in range(5):
            self.border_window(x + 2, _s32(y + 2 + dy), w - 4, 0x32, 0xff, 0, 0, False)
            mem_k = self.memory(j)
            d = self.mi(MN_MEM_DELTA + 4 * j)
            v38 = m.s16(self.item_data(item) + 0x38)
            d2 = self.mi(MN_MEM_DELTA + 4 * j)
            v38b = m.s16(self.item_data(item) + 0x38)
            t.set_color(-1)
            if d2 > 0:
                t.draw_string(self.sys_string(0x1d8), 0x1b4, _s32(dy + 0x6d), 0x12)
            if _s32(mem_k + d + v38 - 0xff) < v38b:
                t.draw_string(self.sys_string(7), 0x23c, _s32(dy + 0x6d), 0x12)
            d3 = self.mi(MN_MEM_DELTA + 4 * j)
            v = m.s16(self.item_data(item) + 0x38)
            mk = self.memory(j)
            v2 = m.s16(self.item_data(item) + 0x38)
            t.set_color(-1 if _s32(d3 + v + mk - 0xff) < v2 else GREY)
            self.set_user_message(0, self._keep(T.get_system_message(self.game, j + 0x5c)))
            self.dl(0x16d, 0, dy)
            t.set_color(-1)
            self.dl(0x16e, 0, dy)
            mk = self.memory(j)
            self.set_user_message(0, self.sprintf_ptr(b'%d', [min(self.mi(MN_MEM_DELTA + 4 * j), _s32(0xff - mk))]))
            self.dl(0x16f, 0, dy)
            dy += 0x32
        x2, y2 = self.lp(0x177, 2), self.lp(0x177, 3)
        dy = 0
        for j in range(5):
            self.set_user_message(0, self._keep(T.get_system_message(self.game, j + 0x5c)))
            self.dl(0x16d, -x2, dy)
            self.set_user_message(0, self.sprintf_ptr(b'%d', [self.memory(j)]))
            self.dl(0x174, 0, dy)
            if self.mi(MN_MEM_DELTA + 4 * j) != 0:
                ix, iy = self.lp(0x176, 2), self.lp(0x176, 3)
                self.draw_icon(0x84, float(_s32(ix + 4)), float(_s32(iy + dy)), 10, 0, 0xff, -0x100)
                v = min(_s32(self.memory(j) + self.mi(MN_MEM_DELTA + 4 * j)), 0xff)
                t.set_color(0xff00ff)
                self.set_user_message(0, self.sprintf_ptr(b'%d', [v]))
                self.dl(0x175, 0, dy)
                t.set_color(-1)
            dy = _s32(dy + y2)
        t.set_color(-1)
        self.item_data(item)
        self.set_user_value(0, _s32(self.count(item) - self.mi(MN_MEM_USED)))
        self.dl(0x97)

    # ------------------------------------------------------------ the Magic screen ---
    def draw_magic_help(self, mid: int, x: int, y: int) -> None:
        """``DrawMagicHelp(spell, x, y)``: name; its class line (+0x10 1..3: kind, separator,
        element +0x11) or, for a fusion (+0x10 0x10), its two parts; the cost (+0x18 1 / 2:
        MP / … and +0x19); the description wrapped at 572."""
        m, t = self.mem, self.text
        md = self.magic_data(mid)
        if mid == 0:
            return
        t.set_color(-1)
        self.set_font_size(0xe)
        y4 = _s32(y + 4)
        t.draw_string(self.item_name(md), _s32(x + 0xc), y4, 9)
        b = m.u8(md + 0x10)
        if 1 <= b <= 3:
            s = self.game.sprintf(b'%s%s%s', [self.sys_string(b + 0x87), self.sys_string(0x1f7),
                                              self.sys_string(m.u8(md + 0x11) + 0xe6)])
            t.draw_string(s, _s32(x + 0x154), y4, 9)
        elif b == 0x10:
            f = self._fusion(mid)
            if f:
                t.set_color(-1)

                def part(kind, ident):
                    if kind == 2:
                        return self.item_name(self.magic_data(ident))
                    if kind == 1:
                        return self.item_name(self.command_data(ident))
                    return b''
                t.draw_string(part(m.s16(f + 4), m.s16(f + 6)), _s32(x + 0x1b8), y4, 0xc)
                t.draw_string(self.sys_string(7), _s32(x + 0x1cc), y4, 10)
                t.draw_string(part(m.s16(f + 8), m.s16(f + 10)), _s32(x + 0x1e0), y4, 9)
        t.set_color(-1)
        c = m.u8(md + 0x18)
        if c in (1, 2):
            label = self.sys_string(0x8b if c == 1 else 0x8c)
            s = self.game.sprintf(b'%d', [m.u8(md + 0x19)])
            t.draw_string(label, _s32(x + 0xb4), y4, 9)
        else:
            s = b''
        t.draw_string(s, _s32(x + 0x118), y4, 0xc)
        t.draw_string_multi_line(self.g, m.cstr(m.u64(md + 8)), _s32(x + 0xc), _s32(y + 0x16), 9, 0x23c)
        self.set_font_size(0x10)

    def _fusion(self, mid: int) -> int:
        """``GetFusionToInvokeMagic(spell)``: its 12-byte fusion entry, or 0."""
        n = self.gi(0x4ddf0)
        a = self.ptr(0x4ddf8)
        for _ in range(max(0, n)):
            if self.mem.s16(a) == mid:
                return a
            a += 12
        return 0

    def draw_magic(self) -> None:
        """``MenuClass::DrawMagic``: states 0 / 1 the member, the spell grid (2 or 3 columns,
        list kind 3), state 0 the command list with its help; the spell help (states ≥ 1) and,
        from state 2, the target window; the caption; the member strip."""
        m, t, g = self.mem, self.text, self.g
        sel = self.mi(MN_SEL_MEMBER)
        p = self.party_member_data(sel)
        self.draw_menu_bg()
        if self.mi(MN_STATE) < 2:
            self.dl(0x9a, self.mi(MN_SLIDE_X), 0)
            self.dl(0x9b)
            rec = 0x9c
        else:
            self.dl(0x9a)
            rec = 0x9f
        self.dl(rec)
        t.set_color(-1)
        self.draw_widget()
        caption = None
        if self.mi(MN_STATE) < 2:
            p2 = self.party_member_data(sel)
            ctrl = self.anim(self.mi(MN_ANIM_OF + sel * 4))
            self.draw_member_info_sub(p2, ctrl, self.mi(MN_SLIDE_X), 0x18)
            x5, y6, w7, h8 = self.rect(0x9b)
            t.draw_window(g, x5, y6, w7, h8, 0xff)
            self.draw_widget()
            g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
            self._spell_grid(x5, y6, h8)
            g.reset_scissor()
            if self.mi(MN_STATE) == 0:
                caption = self.sys_string(0x1a)
                self._command_list()
            elif self.mi(MN_STATE) < 1:
                caption = b''
        if caption is None:
            cmd = self.command_data(m.s32(self.ptr(GC_CMDS) + _s32(self.mi(MN_CUR)) * 4))
            caption = self.item_name(cmd)
            if self.mi(MN_STATE) == 1:
                self.draw_lr(0x9a, False)
            rec = 0x9c if self.mi(MN_STATE) == 1 else 0x9a
            x5, y6 = self.lp(rec, 2), self.lp(rec, 3)
            self.lp(rec, 6)
            self.lp(rec, 7)
            self.draw_magic_help(self.list_entry(self.gi(GC_LIST_CUR)), x5, y6)
            if self.mi(MN_STATE) > 1:
                self.rect(0x90)
                self.draw_use_select_char(int(self.mi(MN_MAGIC_ALL) == 1))
                caption = self.game.sprintf(b'%s  %s', [caption, m.cstr(self.gc + m.s8(p + 0x30) * T.MEMBER_SIZE
                                                                         + T.GC_MEMBERS)])
        x, y = self.lp(0x99, 2), self.lp(0x99, 3)
        self.lp(0x99, 6)
        h = self.lp(0x99, 7)
        t.set_color(-1)
        t.draw_string(caption, _s32(x + 0xc), _s32(y + _half(h)), 0x11)
        self.draw_player_icon_list()

    def _spell_grid(self, x5: int, y6: int, h8: int) -> None:
        m, t = self.mem, self.text
        adj = self.row_adj
        rh = _cdiv(_s32(h8 - 4), _s32(adj + 5))
        scroll = self.mi(L_SCROLL) if self.mi(MN_STATE) == 1 else 0
        cols = 3 if self.gi(GC_LIST_KIND) == 3 else 2
        half = _half(rh)
        n = _s32((adj + 6) * cols)
        if n <= 0:
            return
        colw = _udiv(0x24c, cols)
        for k in range(n):
            rhh = self.mi(L_ROW_H)
            row = _udiv(k, cols)
            q = _cdiv(scroll, rhh)
            ry = _s32(y6 + row * rh)
            cx = _s32((k - row * cols) * colw)
            self.border_window(_s32(x5 + 2 + cx), _s32(ry + (q * rhh - scroll) + 2), colw, rh, 0xff, 0, 0, False)
            q2 = _cdiv(scroll, rh)
            idx = _s32(k + q2 * cols)
            if idx < self.gi(GC_LIST_N):
                my = _s32(ry + half + (q2 * rh - scroll))
                if self.list_entry(idx) != 0:
                    icon = m.s16(self.gc + GC_LIST_ICON + idx * 2)
                    if icon != 0:
                        ok = self.is_list_select(idx)
                        self.draw_icon(_s32((~ok & 1) + icon), float(_s32(cx + 0x1f)), float(my), 0x11, 0, 0xff,
                                       -0x100)
                    t.set_color(-1 if self.is_list_select(idx) & 1 else GREY)
                    t.draw_string(self.item_name(self.magic_data(self.list_entry(idx))), _s32(cx + 0x37), my, 0x11)
                if idx == self.gi(GC_LIST_CUR):
                    self.draw_cursor(_s32(cx - 1), _s32(my - 0x10), 0, 0xff, True, with_alpha=True)

    def _command_list(self) -> None:
        """Magic state 0: the field commands (+0x34440) with their *usable* mark (0x92) and the
        command's help (record 0x9c)."""
        m, t, g = self.mem, self.text, self.g
        self.draw_lr(0x9a, False)
        x, y, w, h = self.rect(0x9b)
        t.set_color(0x80)
        self.gc_fill_rect(x, y, w, h)
        t.draw_window(g, *self.rect(0x9d), 0xff)
        self.draw_widget()
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        n5 = self.gi(GC_CMDS_N)
        x8, y10 = self.lp(0x9d, 2), self.lp(0x9d, 3)
        self.lp(0x9d, 6)
        h11 = self.lp(0x9d, 7)
        rhh = self.mi(L_ROW_H)
        off = _s32(self.mi(L_SCROLL) - _cdiv(self.mi(L_SCROLL), rhh) * rhh)
        adj = self.row_adj
        rh6 = _cdiv(_s32(h11 - 4), _s32(adj + 5))
        if adj > -6:
            yy = _s32(y10 - off + 2)
            for _ in range(adj + 6):
                self.border_window(_s32(x8 + 2), yy, 0xc4, rh6, 0xff, 0, 0, False)
                yy = _s32(yy + rh6)
            rhh = self.mi(L_ROW_H)
            off = _s32(self.mi(L_SCROLL) - _cdiv(self.mi(L_SCROLL), rhh) * rhh)
        half = _half(rh6)
        t.set_color(-1)
        cmds = self.ptr(GC_CMDS)
        if adj > -6:
            yy = _s32(half + y10 - off)
            j = 0
            while True:
                e = _s32(j + _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H)))
                if n5 <= e:
                    break
                name = self.item_name(self.command_data(m.s32(cmds + e * 4)))
                e2 = _s32(j + _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H)))
                if m.u8(self.ptr(GC_CMDS_OK) + m.s32(cmds + e2 * 4)) != 0:
                    self.draw_icon(0x92, float(_s32(x8 + 0x1f)), float(yy), 0x11, 0, 0xff, -0x100)
                t.draw_string(name, _s32(x8 + 0x37), yy, 0x11)
                j += 1
                yy = _s32(yy + rh6)
                if not j - 1 < adj + 5:
                    break
        if n5 > 0:
            self.draw_cursor(_s32(x8 - 1), _s32(y10 + half + self.mi(MN_CUR) * rh6 - self.mi(L_SCROLL) - 0x10), 0,
                             0xff, True, with_alpha=True)
        g.reset_scissor()
        x7, y5, w6 = self.lp(0x9c, 2), self.lp(0x9c, 3), self.lp(0x9c, 6)
        self.lp(0x9c, 7)
        cd = self.command_data(m.s32(cmds + _s32(self.mi(MN_CUR)) * 4))
        t.set_color(-1)
        t.draw_string_multi_line(g, m.cstr(m.u64(cd + 8)), _s32(x7 + 0xc), _s32(y5 + 6), 9, _s32(w6 - 0x18))

    # ------------------------------------------------------------ the Equip screen ---
    def _equip_greyed(self, mb: int, k: int) -> bool:
        """Slot *k* of member *mb*: locked (+0x58 bit k), or a hand (0, 1) holding an item that
        may not be removed (+0x26 bit 0, or bit 1 with the member's +0x12c bit 1)."""
        m = self.mem
        if m.u32(mb + 0x58) >> (k & 0x1f) & 1:
            return True
        if k < 2:
            it = m.s16(mb + (1 if k == 0 else 0) * 2 + 0x4e)
            if it != 0:
                fl = m.u16(self.gc + it * T.ITEM_SIZE + T.GC_ITEMS + 0x26)
                return bool(fl & 1 or (m.u8(mb + 0x12c) >> 1 & 1 and fl >> 1 & 1))
        return False

    def draw_equip(self) -> None:
        """``MenuClass::DrawEquip``: the member, the five slots (grey when locked or held), the
        stats (0xBF..0xC8), state 1 / 10 the slot cursor and the item's help, state 2 / 11
        the candidates with the stat changes (record 0xCC, arrows 0x83..0x85), the list, its
        help (0xCD), the L / R arrows, the member strip."""
        m, t, g = self.mem, self.text, self.g
        p = self.party_member_data(self.mi(MN_SEL_MEMBER))
        slide = self.mi(MN_SLIDE_X)
        m.w64(self.gc + T.GC_MEMBER, p)
        self.draw_menu_bg()
        self.dl(0xa4, slide, 0)
        self.dl(0xa5)
        self.dl(0xa2)
        self.dl(0xa3)
        self.draw_widget()
        m.w64(self.gc + T.GC_ANIMS, self.anim(self.mi(MN_ANIM_OF + self.mi(MN_SEL_MEMBER) * 4)))
        t.set_color(-1)
        self.dl(0xa6)
        self.dll(0xaf, 0xb1, slide, 0)
        self.set_font_size(0xe)
        self.dll(0xb2, 0xbb, slide, 0)
        self.set_font_size(0x10)
        f = m.u32(p + 0x12c)
        if f >> 1 & 1:
            self.dl(0xbc, slide, 0)
        elif f >> 2 & 1:
            self.dl(0xbd, slide, 0)
        frame = self.mi(MN_FRAME)
        dy = 2
        for k in range(5):
            x, y = self.lp(0xa2, 2), self.lp(0xa2, 3)
            self.border_window(_s32(x + 0x5a), _s32(y + dy), 0xdc, 0x2c, 0xff, 0, 0, False)
            mb = self.gc + m.s8(p + 0x30) * T.MEMBER_SIZE + T.GC_MEMBERS
            t.set_color(GREY if self._equip_greyed(mb, k) else -1)
            text_id = k + 0x4a
            if k < 2:
                it = m.s16(mb + k * 2 + 0x4e)
                if it != 0:
                    fl = m.u16(self.gc + it * T.ITEM_SIZE + T.GC_ITEMS + 0x26)
                    if fl & 1 or (m.u8(mb + 0x12c) >> 1 & 1 and fl >> 1 & 1):
                        text_id = 0x49
            self.set_user_message(0, self.sysmes_ptr(text_id))
            self.dl(k + 0xaa)
            if m.s16(p + k * 2 + 0x4e) != 0:
                self.set_user_value(0, m.s16(p + k * 2 + 0x4e))
                self.dl(0xbe, 0, dy - 2)
            dy += 0x2c
        t.set_color(-1)
        self.set_font_size(0xe)
        self.dll(0xbf, 200, slide, 0)
        self.set_font_size(0x10)
        listing, cursor, help_ = False, False, 0
        st = self.mi(MN_STATE)
        if st in (1, 10, 2, 0xb):
            r_ab, r_aa = self.lp(0xab, 3), self.lp(0xaa, 3)
            bx, by = self.lp(0xbe, 2), self.lp(0xbe, 3)
            cy = _s32(by + self.mi(MN_CUR2) * (r_ab - r_aa) - 8)
            if st in (1, 10):
                self.draw_cursor(_s32(bx - 0x20), cy, 0, 0xff, True, with_alpha=True)
                listing = True
                if self.mi(MN_STATE) != 1:
                    help_ = self._keep(self._equip_sort_message())
                else:
                    pid = self.party_member_id(self.mi(MN_SEL_MEMBER))
                    it = m.s16(self.gc + self.mi(MN_CUR2) * 2 + pid * T.MEMBER_SIZE + T.GC_MEMBERS + 0x4e)
                    if it != 0:
                        help_ = m.u64(self.gc + it * T.ITEM_SIZE + T.GC_ITEMS + 8)
            else:
                self.draw_cursor(_s32(bx - 0x20), cy, 0, (frame & 1) << 7 | 0x40, False, with_alpha=True)
                if self.is_list_select(self.mi(MN_CUR3)) & 1:
                    self._equip_changes()
                listing = cursor = True
                if self.mi(MN_STATE) == 2:
                    e = self.list_entry(self.mi(MN_CUR3))
                    if e != 0:
                        help_ = m.u64(self.gc + e * T.ITEM_SIZE + T.GC_ITEMS + 8)
                else:
                    help_ = self._keep(self._equip_sort_message())
        x13, y5 = self.lp(0xa3, 2), self.lp(0xa3, 3)
        self.lp(0xa3, 6)
        self.lp(0xa3, 7)
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        adj = self.row_adj
        if listing:
            if adj > -6:
                self._equip_list(x13, y5)
            if cursor:
                rh = self.mi(L_ROW_H)
                self.draw_cursor(_s32(x13 - 1), _s32(y5 + _half(rh) + self.gi(GC_LIST_CUR2) * rh - self.mi(L_SCROLL)
                                                     - 0x10), 0, 0xff, True, with_alpha=True)
        adj = self.row_adj
        if adj > -6:
            k = -1
            while True:
                rh = self.mi(L_ROW_H)
                k += 1
                q = _cdiv(self.mi(L_SCROLL), rh)
                self.border_window(_s32(x13 + 2), _s32(y5 + 2 + rh * k + (q * rh - self.mi(L_SCROLL))), 0x114, rh, 0xff,
                                   0, 0, False)
                if not k < adj + 5:
                    break
        if not cursor:
            g.colour = 0x7f
            g.fill_rect(_s32(x13 + 2), _s32(y5 + 2), 0x114, _s32(self.mi(L_ROW_H) * (adj + 5)))
        g.reset_scissor()
        if help_ and m.u8(help_) != 0:
            t.set_color(-1)
            self.set_font_size(0xe)
            self.set_user_message(0, help_)
            self.dl(0xcd)
            self.set_font_size(0x10)
        if self.mi(MN_STATE) != 2 and not m.u8(self.gc + GC_MENU_FLAGS) >> 1 & 1:
            self.draw_lr(0xa4, False)
        self.draw_player_icon_list()

    def _equip_sort_message(self) -> bytes:
        k = _s32(self.mi(MN_CUR2) * 3 + self.mi(MN_EQUIP_SORT))
        return T.get_system_message(self.game, EQUIP_SORT_MESSAGES[k])

    def _equip_changes(self) -> None:
        """The stat changes of the candidate (records 0xBF..0xC8, +0x308 old / +0x33c new): an
        up / down / same arrow and the new value in green / red / white."""
        t = self.text
        for rec in range(0xbf, 0xc9):
            x8, x9 = self.lp(rec, 2), self.lp(0xbf, 2)
            y10, y11 = self.lp(rec, 3), self.lp(0xbf, 3)
            k = self.lp(rec, 1)
            old, new = self.mi(MN_STAT_OLD + k * 4), self.mi(MN_STAT_NEW + k * 4)
            c5, i19 = (-1, 0x83) if old <= new else (-0xbdc501, 0x85)
            colour, icon = (c5, i19) if new <= old else (0x4aff4aff, 0x84)
            ix, iy = self.lp(0xc9, 2), self.lp(0xc9, 3)
            self.draw_icon(icon, float(_s32(ix + (x8 - x9))), float(_s32(iy + (y10 - y11))), 9, 0, 0xff, -0x100)
            t.set_color(colour)
            self.set_user_value(0, new)
            self.set_font_size(0xe)
            self.dl(0xcc, x8 - x9, y10 - y11)
            self.set_font_size(0x10)

    def _equip_list(self, x13: int, y5: int) -> None:
        m, t = self.mem, self.text
        j = 0
        while True:
            rh = self.mi(L_ROW_H)
            q = _cdiv(self.mi(L_SCROLL), rh)
            idx = _s32(j + q)
            if idx < self.gi(GC_LIST_N):
                my = _s32(y5 + _half(rh) + rh * j + (q * rh - self.mi(L_SCROLL)))
                t.set_color(-1 if self.is_list_select(idx) & 1 else GREY)
                e = self.list_entry(idx)
                if e == 0:
                    s = b'' if self.gi(GC_LIST_KIND) == 4 else self.sys_string(0x71)
                else:
                    n = self.count(e)
                    ic = ICONTBL[m.u8(self.gc + e * T.ITEM_SIZE + T.GC_ITEMS + 0x10)]
                    s = self.item_name(self.gc + e * T.ITEM_SIZE + T.GC_ITEMS)
                    if ic:
                        ok = self.is_list_select(idx)
                        self.draw_icon((~ok & 1) + ic, float(_s32(x13 + 0x1f)), float(my), 0x11, 0, 0xff, -0x100)
                    t.draw_value_string(n, _s32(x13 + 0xfc), my, 0x14)
                t.draw_string(s, _s32(x13 + 0x37), my, 0x11)
            more = j < self.row_adj + 5
            j += 1
            if not more:
                break


__all__ = ['ItemScreens', 'EQUIP_SORT_MESSAGES']
