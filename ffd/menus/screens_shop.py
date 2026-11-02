"""FFD Android menu screens, part 5: the shop (``MenuClass::DrawShop`` and its pieces) on the
GameClass image.

The shop's words: GameClass +0x19ec4 the kind (0 items, else spells), +0x19ec8 the stock's
size, +0x19ed8 the stock (item or spell numbers), +0x19ecc the shop's name (a field message:
``FieldClass::GetMessageData`` — ``StrParseMessageOneLine`` of ``*(FieldClass +0x380)[n]``);
MenuClass +0x20 Buy / Sell, +0x24 the stock cursor, +0x28 / +0x2c / +0x30 the count, the item
and the price, +0x2dc the members' marks (1 can equip, 2 / 3 better / worse, 4 learnt), +0x2fc
the equipped count, +0x300 / +0x302 / +0x303 flags, +0x304 the item of the detail window.
Spec: ``docs/formats/menu_text.md`` §6.
"""

from __future__ import annotations

from ..text import tokens as T
from .draw import ICONTBL, _s32
from .screens import GREY, L_ID_STEP, L_ROW_H, L_SCROLL, L_TOP, L_VIEW_H, MN_ANIM_OF, MN_CURSOR, MN_FRAME, MN_STATE, \
    _cdiv, _half
from .screens_items import GC_COUNTS, GC_LIST, GC_LIST_CUR, GC_LIST_ICON, GC_LIST_KIND, GC_LIST_N
from .screens_misc import MiscScreens
from ..text import layout as L

GC_SHOP_KIND, GC_SHOP_N, GC_SHOP_NAME, GC_SHOP = 0x19ec4, 0x19ec8, 0x19ecc, 0x19ed8
GC_FIELD = 0x350d0
#: the members' mark bob (.so 0x6f9a0), by (frame % 8) / 2 — −3..3 (a negative frame reads the
#: three words before the table)
SHOP_BOB = {-3: -1, -2: 0, -1: 0, 0: 0, 1: 1, 2: 2, 3: 2}


class ShopScreens(MiscScreens):
    """:class:`ffd.menus.screens_misc.MiscScreens` plus the shop."""

    def field_message(self, n: int) -> bytes:
        """``FieldClass::GetMessageData(n)``: field message *n*, its tags expanded."""
        tab = self.mem.u64(self.gc + GC_FIELD + 0x380)
        return T.parse_message_one_line(self.game, self.mem.cstr(self.mem.u64(tab + _s32(n) * 8)))

    def is_learn_magic_global(self, k: int) -> int:
        """``IsLearnMagicGlobal(k)``: bit k of the party side's learnt-spell bits (+0x21494)."""
        if k > 0xff:
            return 0
        q = (k + 7 if k < 0 else k) >> 3
        return self.mem.u8(self.gc + q + _s32(self.gi(0x21730) * 0x20) + 0x21494) >> (k & 7) & 1

    # ------------------------------------------------------------ the screen ---
    def draw_shop(self) -> None:
        """``MenuClass::DrawShop``: the frame, the money, the Buy / Sell hand, then by state:
        0 the stock (and its help, the counts), 2 / 4 the count, 3 / 5 the confirmation, 6 the
        bag to sell, 7 / 8 the count to sell; the detail window (+0x303)."""
        self.draw_shop_bg()
        self.text.set_color(-1)
        self.draw_shop_top_money()
        self.draw_shop_top_cursor()
        st = self.mi(MN_STATE)
        if st == 0:
            self.draw_shop_chara()
            self.draw_shop_item_buy()
            self.draw_shop_item_info()
            self.draw_shop_item_etc_right_buy()
        elif st in (2, 4):
            self.draw_shop_chara()
            self.draw_shop_item_count()
            self.draw_shop_item_info()
            self.draw_shop_item_etc_right_buy()
        elif st in (3, 5):
            self.draw_shop_chara()
            self.draw_shop_item_confirm()
            self.draw_shop_item_info()
        elif st == 6:
            self.draw_shop_item_seal()
            self.draw_shop_item_info()
            self.draw_shop_item_etc_right_seal()
        elif st in (7, 8):
            self.draw_shop_item_count()
            self.draw_shop_item_info()
            self.draw_shop_item_etc_right_seal()
        if self.mu8(0x303):
            self.draw_item_detail(self.item_data(self.mi(0x304)))

    def draw_shop_top_message(self) -> None:
        """``DrawShopTopMessage``: only the colour (white)."""
        self.text.set_color(-1)

    def draw_shop_top_cursor(self) -> None:
        """``DrawShopTopCursor``: the hand on Buy / Sell (+0x20), dimmed on odd frames."""
        alpha = 0x40 if self.mi(MN_FRAME) & 1 else 0xc0
        x, y = self.lp(0x151, 2), self.lp(0x151, 3)
        self.lp(0x151, 6)
        h = self.lp(0x151, 7)
        self.draw_cursor(_s32(x + self.mi(MN_CURSOR) * 0xe7 + 4), _s32(y + _half(h) - 0x10), 0, alpha, False,
                         with_alpha=True)

    def draw_shop_bg(self) -> None:
        """``DrawShopBg``: the frames, the shop's name, the Buy / Sell tabs (the other one
        dimmed; Sell grey unless +0x300)."""
        g, t = self.g, self.text
        self.draw_menu_bg()
        self.dl(0x151)
        self.dl(0x152)
        x4, y5, w6 = self.lp(0x14f, 2), self.lp(0x14f, 3), self.lp(0x14f, 6)
        self.lp(0x14f, 7)
        t.set_color(-1)
        t.draw_string(self.field_message(self.gi(GC_SHOP_NAME)), _s32(x4 + _half(w6)), _s32(y5 + 6), 10)
        st = self.mi(MN_STATE) & 0xFFFFFFFF
        if st < 6:
            kind = self.gi(GC_SHOP_KIND)
            self.dl(0x153)
            self.dl(0x154)
            if kind == 0:
                self.dl(0x155)
            self.dl(0x156)
        elif (st - 6) & 0xFFFFFFFF <= 2:
            self.dl(0x157)
            self.dl(0x155)
            self.dl(0x156)
            self.dl(0x158)
        self.draw_widget()
        x7, y4 = self.lp(0x151, 2), self.lp(0x151, 3)
        self.lp(0x151, 6)
        h5 = self.lp(0x151, 7)
        y6, h2 = _s32(y4 + 2), _s32(h5 - 4)
        ym = _s32(y4 + _half(h5))
        self.border_window(_s32(x7 + 2), y6, 0xe7, h2, 0xff, 0, 0, False)
        st = self.mi(MN_STATE)
        dim = st not in (0, 6) and self.mi(MN_CURSOR) != 0
        t.set_color(GREY if dim else -1)
        t.draw_string(self.sys_string(0xc8), _s32(x7 + 0x75), ym, 0x12)
        if dim:
            g.colour = 0x80
            g.fill_rect(_s32(x7 + 2), y6, 0xe7, h2)
        self.border_window(_s32(x7 + 0xe9), y6, 0xe7, h2, 0xff, 0, 0, False)
        st = self.mi(MN_STATE)
        dim = st not in (0, 6) and self.mi(MN_CURSOR) != 1
        t.set_color(-1 if self.mu8(0x300) and not dim else GREY)
        t.draw_string(self.sys_string(0xc9), _s32(x7 + 0x15c), ym, 0x12)
        if dim:
            g.colour = 0x80
            g.fill_rect(_s32(x7 + 0xe9), y6, 0xe7, h2)

    def draw_shop_top_money(self) -> None:
        """``DrawShopTopMoney``: "Gil" and the money."""
        t = self.text
        x, y = self.lp(0x152, 2), self.lp(0x152, 3)
        self.lp(0x152, 6)
        h = self.lp(0x152, 7)
        t.set_color(-1)
        self.set_font_size(0xe)
        y = _s32(y + _half(h))
        t.draw_string(self.sys_string(0x74), _s32(x + 0xc), y, 0x11)
        t.draw_value_string(self.money(), _s32(x + 0x9a), y, 0x14)
        self.set_font_size(0x10)

    def draw_shop_chara(self) -> None:
        """``DrawShopChara``: the party's sprites down the side with their marks (+0x2dc),
        bobbing with the frame."""
        m = self.mem
        x3, y4 = self.lp(0x154, 2), self.lp(0x154, 3)
        self.lp(0x154, 6)
        h5 = self.lp(0x154, 7)
        n = _s32(self.globals.get('g_ActivePartyCount', 0))
        if n <= 0:
            return
        step = _cdiv(_s32(h5 - 6), _s32(n << 1))
        y = _s32(step + y4)
        fr = self.mi(MN_FRAME)
        r = fr - _cdiv(fr, 8) * 8
        bob = SHOP_BOB[_cdiv(r, 2)]
        k = 0
        while k < n:
            if self.party_member_id(k) != -1:
                c = self.anim(self.mi(MN_ANIM_OF + k * 4))
                m.wf32(c + 0x48, float(_s32(x3 + 0x20)))
                m.wf32(c + 0x4c, float(_s32(y + 5)))
                self.anm_draw(c)
                mark = self.mi(0x2dc + k * 4)
                icon = None
                if mark == 1:
                    icon, yy = 0xaa, _s32(y + 2)
                elif mark == 2:
                    icon, yy = 0x93, _s32(y - bob - 4)
                elif mark == 3:
                    icon, yy = 0x94, _s32(y + bob + 8)
                elif mark == 4:
                    icon, yy = 0x92, y
                if icon is not None:
                    self.draw_icon(icon, float(_s32(x3 + 0x34)), float(yy), 9, 0, 0xff, -0x100)
            k += 1
            y = _s32(y + step * 2)

    def draw_shop_item_buy(self) -> None:
        """``DrawShopItemBuy``: six rows of the stock (items, or spells greyed once learnt),
        icon, price, the hand on +0x24."""
        m, t, g = self.mem, self.text, self.g
        x5, y6 = self.lp(0x153, 2), self.lp(0x153, 3)
        self.lp(0x153, 6)
        self.lp(0x153, 7)
        s1, r2 = self.mi(L_SCROLL), self.mi(L_ROW_H)
        q9 = _cdiv(s1, r2)
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        for dy in range(2, 0x10a, 0x2c):
            rh = self.mi(L_ROW_H)
            q = _cdiv(self.mi(L_SCROLL), rh)
            self.border_window(_s32(x5 + 2), _s32(y6 + dy + (q * rh - self.mi(L_SCROLL))), 0x1ec, 0x2c, 0xff, 0, 0,
                               False)
        y = _s32(y6 - (s1 - q9 * r2) + 0x10)
        for k in range(6):
            if self.gi(GC_SHOP_N) <= k:
                break
            q = _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H))
            e = self.gi(GC_SHOP + (k + q) * 4)
            if self.gi(GC_SHOP_KIND) == 0:
                colour = -1
                data = self.gc + e * T.ITEM_SIZE + T.GC_ITEMS
                icon = ICONTBL[m.u8(data + 0x10)]
            else:
                data = self.magic_data(e)
                colour = GREY if self.is_learn_magic_global(e) & 1 else -1
                icon = m.u8(data + 0x10) * 2 + 0x68
            price = m.s32(data + 0x14)
            t.set_color(colour)
            t.draw_string(m.cstr(m.u64(data)), _s32(x5 + 0x3e), y, 9)
            if icon:
                self.draw_icon(icon, float(_s32(x5 + 0x26)), float(y), 9, 0, 0xff, -0x100)
            t.draw_value_string(price, _s32(x5 + 0x1d0), y, 0xc)
            if k + q == self.mi(0x24):
                self.draw_cursor(_s32(x5 + 2), _s32(y - 8), 0, 0xff, True, with_alpha=True)
            y = _s32(y + 0x2c)
        g.reset_scissor()

    def draw_shop_item_info(self) -> None:
        """``DrawShopItemInfo``: the item's description, or the spell's class line, cost and
        description."""
        m, t, g = self.mem, self.text, self.g
        x1, y2, w3, h4 = self.rect(0x156)
        self.set_font_size(0xe)
        cur = self.mi(0x24)
        st = self.mi(MN_STATE) & 0xFFFFFFFF
        if self.gi(GC_SHOP_KIND) == 0 or (st - 6) & 0xFFFFFFFF < 3:
            tab = GC_LIST if st > 5 else GC_SHOP
            desc = m.cstr(m.u64(self.gc + self.gi(tab + _s32(cur) * 4) * T.ITEM_SIZE + T.GC_ITEMS + 8))
            t.set_color(-1)
            t.draw_string_multi_line(g, desc, _s32(x1 + 0xc), _s32(y2 + _half(h4)), 0x11, -1)
        else:
            e = self.gi(GC_SHOP + _s32(cur) * 4)
            if e != 0:
                x4 = _s32(w3 + x1 - 0x98)
                md = self.magic_data(e)
                t.set_color(-1)
                b = m.u8(md + 0x10)
                s6 = b''
                if 1 <= b <= 3:
                    s6 = self.game.sprintf(b'%s%s%s', [self.sys_string(b + 0x87), self.sys_string(0x1f7),
                                                       self.sys_string(m.u8(md + 0x11) + 0xe6)])
                    t.draw_string(s6, x4, _s32(y2 + 3), 9)
                t.set_color(-1)
                c = m.u8(md + 0x18)
                if c in (1, 2):
                    s6 = self.sys_string(0x8b if c == 1 else 0x8c)
                    s7 = self.game.sprintf(b'%d', [m.u8(md + 0x19)])
                else:
                    s7 = b''
                t.draw_string(s6, x4, _s32(y2 + 0x15), 9)
                t.draw_string(s7, _s32(w3 + x1 - 0x10), _s32(y2 + 0x15), 0xc)
                t.draw_string_multi_line(g, m.cstr(m.u64(md + 8)), _s32(x1 + 10), _s32(y2 + 0x14), 0x11,
                                         _s32(w3 - 0xa8))
        self.set_font_size(0x10)

    def _counts_column(self, n_have: int, n_equipped, x: int, y: int, w: int) -> None:
        """"Have" (string 0xCC) and, with *n_equipped*, "Equipped" (0xD1) right-aligned."""
        t, g = self.text, self.g
        wa = L.get_string_width(g, self.sys_string(0xcc))
        wb = L.get_string_width(g, self.sys_string(0xd1))
        x4 = _s32(w + x - 9)
        x1 = _s32((w + x) - max(wa, wb) - 0x29)
        t.draw_string(self.sys_string(0xcc), x1, y, 0x11)
        t.draw_value_string(n_have, x4, y, 0x14)
        if n_equipped is not None:
            t.draw_string(self.sys_string(0xd1), x1, _s32(y - 0x12), 0x11)
            t.draw_value_string(n_equipped, x4, _s32(y - 0x12), 0x14)

    def draw_shop_item_etc_right_buy(self) -> None:
        """``DrawShopItemEtcRightBuy`` (item shops): how many the bag holds and (+0x302) how
        many are equipped (+0x2fc)."""
        if self.gi(GC_SHOP_KIND) == 1:
            return
        x1, y2, w3, h4 = self.rect(0x156)
        it = self.mi(0x2c)
        n = 0 if it == -1 else self.mem.s32(self.ptr(GC_COUNTS) + _s32(it) * 4)
        y = _s32(y2 + _half(h4))
        self.text.set_color(-1)
        self.set_font_size(0xe)
        if self.mu8(0x302):
            y = _s32(y + 7)
        self._counts_column(n, self.mi(0x2fc) if self.mu8(0x302) else None, x1, y, w3)
        self.set_font_size(0x10)

    def draw_shop_item_count(self) -> None:
        """``DrawShopItemCount``: the item, "×" (0xD0) and the count (+0x28), the price (+0x30)
        and "Gil" (0xCB) — shifted left when selling."""
        m, t = self.mem, self.text
        n, it, price = self.mi(0x28), self.mi(0x2c), self.mi(0x30)
        dx = -0x60 if (self.mi(MN_STATE) - 7) & 0xFFFFFFFF <= 1 else 0
        data = self.gc + it * T.ITEM_SIZE + T.GC_ITEMS
        ic = ICONTBL[m.u8(data + 0x10)]
        if ic:
            self.draw_icon(ic, float(_s32(dx + 0xcc)), 164.0, 9, 0, 0xff, -0x100)
        t.set_color(-1)
        t.draw_string(m.cstr(m.u64(data)), _s32(dx + 0xe4), 0xa4, 9)
        t.set_color(-1)
        t.draw_string(self.sys_string(0xd0), _s32(dx + 0x1d8), 0xa4, 9)
        t.draw_value_string(n, _s32(dx + 0x200), 0xa4, 0xc)
        t.set_color(-1)
        t.draw_value_string(price, _s32(dx + 0x1f0), 0xe8, 0xc)
        t.draw_string(self.sys_string(0xcb), _s32(dx + 0x1f0), 0xe8, 9)

    def draw_shop_item_confirm(self) -> None:
        """``DrawShopItemConfirm`` (spell shops): the spell and its price."""
        m, t = self.mem, self.text
        price = self.mi(0x30)
        md = self.magic_data(self.mi(0x2c))
        self.draw_icon(m.u8(md + 0x10) * 2 + 0x68, 204.0, 164.0, 9, 0, 0xff, -0x100)
        t.set_color(-1)
        t.draw_string(m.cstr(m.u64(md)), 0xe4, 0xa4, 9)
        t.set_color(-1)
        t.draw_value_string(price, 0x1f0, 0xe8, 0xc)
        t.draw_string(self.sys_string(0xcb), 0x1f0, 0xe8, 9)

    def draw_shop_item_seal(self) -> None:
        """``DrawShopItemSeal``: the bag to sell from, +0xbfc columns of 294 px (the GameClass
        list), counts, icons, the hand."""
        m, t, g = self.mem, self.text, self.g
        x7, y8 = self.lp(0x157, 2), self.lp(0x157, 3)
        self.lp(0x157, 6)
        self.lp(0x157, 7)
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        cols = self.mi(L_ID_STEP)
        if cols >= 0:
            x7 = _s32(x7 + 0x120)
            i = 0
            while True:
                q5 = _cdiv(i, cols)
                rh = self.mi(L_ROW_H)
                q6 = _cdiv(self.mi(L_SCROLL), rh)
                x4 = _s32(x7 + cols * q5 * -0x126)
                y11 = _s32(y8 + 2 + rh * q5 + (q6 * rh - self.mi(L_SCROLL)))
                self.border_window(_s32(x4 - 0x11e), y11, 0x126, 0x2c, 0xff, 0, 0, False)
                idx = _s32(i + self.mi(L_ID_STEP) * _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H)))
                if idx < self.gi(GC_LIST_N):
                    e = self.list_entry(idx)
                    if self.gi(GC_LIST_KIND) & 0xFFFFFFFE == 4 and e != 0:
                        name = m.cstr(m.u64(self.gc + e * T.ITEM_SIZE + T.GC_ITEMS))
                        n = self.count(e)
                    else:
                        name, n = b'', 0
                    y2 = _s32(y11 + 0x10)
                    icon = m.s16(self.gc + GC_LIST_ICON + idx * 2)
                    if icon != 0:
                        ok = self.is_list_select(idx)
                        self.draw_icon(_s32((~ok & 1) + icon), float(_s32(x4 - 0xff)), float(y2), 9, 0, 0xff, -0x100)
                    t.set_color(-1 if self.is_list_select(idx) & 1 else GREY)
                    t.draw_string(name, _s32(x4 - 0xe6), y2, 9)
                    if n != -1:
                        t.draw_value_string(n, x4, y2, 0xc)
                    if idx == self.gi(GC_LIST_CUR):
                        self.draw_cursor(_s32(x4 - 0x11e), _s32(y11 + 8), 0, 0xff, True, with_alpha=True)
                cols = self.mi(L_ID_STEP)
                x7 = _s32(x7 + 0x126)
                more = i < _s32(cols * 6)
                i += 1
                if not more:
                    break
        g.reset_scissor()

    def draw_shop_item_etc_right_seal(self) -> None:
        """``DrawShopItemEtcRightSeal``: the sell price (half the price; 1 for +0x26 bit 4),
        the bag's count and, for equipment (types 1..0x17 but 0xF), how many the party wears."""
        m, t = self.mem, self.text
        it = self.mi(0x2c)
        data = self.gc + it * T.ITEM_SIZE + T.GC_ITEMS
        if m.u16(data + 0x26) >> 4 & 1:
            price = 1
        else:
            price = _half(m.s32(data + 0x14))
        t.set_color(-1)
        self.set_font_size(0xe)
        x3, y4, w5, h6 = self.rect(0x158)
        y4 = _s32(y4 + _half(h6))
        t.draw_string(self.sys_string(0xcf), _s32(x3 + 5), y4, 0x11)
        t.draw_value_string(price, _s32(x3 + w5 - 5), y4, 0x14)
        n = 0 if it == -1 else self.mem.s32(self.ptr(GC_COUNTS) + _s32(it) * 4)
        typ = m.u8(data + 0x10)
        equip = typ != 0xf and 1 <= typ <= 0x17
        worn = 0
        if equip:
            for k in range(8):
                mid = self.party_member_id(k)
                if mid != -1:
                    mb = self.gc + mid * T.MEMBER_SIZE + T.GC_MEMBERS
                    worn += sum(1 for j in range(5) if m.s16(mb + 0x4e + 2 * j) == it)
        x1, y2, w3, h4 = self.rect(0x156)
        y = _s32(y2 + _half(h4))
        if equip:
            y = _s32(y + 7)
        self._counts_column(n, worn if equip else None, x1, y, w3)
        self.set_font_size(0x10)


__all__ = ['ShopScreens']
