"""FFD Android menu screens, part 4: the menu's dispatcher and the remaining screens —
``MenuClass::DrawMenu`` (by mode +0x10, then the fade), ``DrawConfig``, ``DrawNameInput``,
``DrawWorldMap``, ``DrawMenuItemCtrl``, ``DrawHelpColumn`` / ``DrawHelpPage`` — on the
GameClass image.

* The help text: GameClass +0x7bfd0 the column count, +0x7bfd8 the entry counts, +0x7bfe0 per
  column an array of strings (title, the lines, a terminator); 17 lines a page.
* Config: the option widget (MenuClass +0xc20) and ``MenuClass::g_ConfigItemTable``
  (.so 0x319fcc: 12 × {first id, last id, help string, button id}) — the touched row's button
  is lit and its help shown.
* World map: texture 11 scaled into a 384 × 384 view (+0xc50 / +0xc54 the map's size,
  +0xc58 / +0xc5c its offset, +0xc60 / +0xc64 its zoom), the places (+0xc40, 0x20 each; their
  colours from the map table ``*(+0x44c90)``), two event characters (``FieldClass::
  IsFlagEnabled`` / ``GetCharaOfEventID`` / ``IsCharaShow``: injected answers), the player
  (``*(+0x3eb38)``), the chosen place blinking; then the window and the two place widgets.
Spec: ``docs/formats/menu_text.md`` §6.
"""

from __future__ import annotations

from typing import Callable, Optional

from ..effects.keyframe import f32, trunc_i32
from ..images.graphics3d import fma32
from ..text import layout as L
from ..text import tokens as T
from . import widgets as W
from .draw import _s32
from .screens import (L_ROW_H, L_ROWS, L_SCROLL, L_TOP, L_VIEW_H, MN_MODE, MN_PHASE, MN_PHASE_T, MN_SEL_MEMBER,
                      _cdiv, _half)
from .screens_items import MN_CUR
from .screens_jobs import JobScreens

GC_HELP_N, GC_HELP_COUNTS, GC_HELP_COLS = 0x7bfd0, 0x7bfd8, 0x7bfe0
GC_HELP_SMALL = 0x4de34             # the column drawn in the small font (the licence)
GC_MAP_INFO, GC_PLAYER = 0x44c90, 0x3eb38
HELP_LINES = 0x11
MN_HELP_STATE, MN_HELP_COL = 0x888, 0x890
MN_NAME_MSG, MN_NAME = 0x5e8, 0x5b0
#: ``MenuClass::g_ConfigItemTable`` (.so 0x319fcc): (first, last, help string, button)
CONFIG_ITEMS = ((0x1d1, 0x1d1, 0x202, 0x1a7), (0x1d2, 0x1d2, 0x203, 0x1a8), (0x1b4, 0x1b6, 0x204, 0x1a9),
                (0x1b7, 0x1b8, 0xa6, 0x1aa), (0x1b9, 0x1ba, 0xa2, 0x1ab), (0x1bb, 0x1bc, 0xa5, 0x1ac),
                (0x1bd, 0x1c2, 0xa3, 0x1ad), (0x1c3, 0x1c8, 0xa4, 0x1ae), (0x1cd, 0x1ce, 0x205, 0x1af),
                (0x1cf, 0x1d0, 0x206, 0x1b0), (0x1b1, 0x1b1, 0xa7, 0x1b1), (0x1b2, 0x1b2, 0xa8, 0x1b2))
#: the world map's event characters' sprites (.so 0x31a0a0; only 1 and 2 are drawn)
MAP_CHARA_ICONS = (-1, 167, 166, -1, -1)


class MiscScreens(JobScreens):
    """:class:`ffd.menus.screens_jobs.JobScreens` plus the dispatcher and the remaining menu
    screens; the field queries of the world map are injected (``is_flag_enabled(bank, n)``,
    ``chara_of_event(id) → address``, ``is_chara_show(address)``)."""

    is_flag_enabled: Callable[[int, int], int] = staticmethod(lambda bank, n: 0)
    chara_of_event: Callable[[int], int] = staticmethod(lambda ident: 0)
    is_chara_show: Callable[[int], int] = staticmethod(lambda addr: 0)
    shop: Optional[Callable[[], None]] = None

    # ------------------------------------------------------------ the dispatcher ---
    def draw_menu(self) -> None:
        """``MenuClass::DrawMenu``: the screen of mode +0x10, then the fade (phase +4: 0 in,
        2 out over five steps of +8)."""
        g = self.g
        mode = self.mi(MN_MODE)
        if mode in (0, 7, 9):
            self.draw_main_menu(mode)
            self.draw_menu_item_ctrl(0)
        elif mode == 1:
            self.draw_job()
        elif mode == 2:
            self.draw_ability()
        elif mode == 3:
            self.draw_item()
        elif mode == 4:
            self.draw_magic()
        elif mode == 5:
            self.draw_equip()
        elif mode == 6:
            sel = self.mi(MN_SEL_MEMBER)
            self.draw_status(self.party_member_data(sel), sel)
            self.draw_lr(0xd0, False)
        elif mode == 8:
            self.draw_config()
        elif mode == 10:
            self.draw_menu_bg()
        elif mode == 11:
            st = self.mi(MN_HELP_STATE) & 0xFFFFFFFF
            if st < 2:
                self.draw_help_column()
            elif st == 2:
                self.draw_help_page()
        elif mode == 13:
            self.draw_shop()
        elif mode == 15:
            self.draw_name_input()
        elif mode == 16:
            self.draw_world_map()
        phase, t = self.mi(MN_PHASE), self.mi(MN_PHASE_T)
        if phase == 2:
            v = min(5, t)
        elif phase == 0:
            v = max(0, _s32(5 - t))
        else:
            return
        if v < 1:
            return
        g.colour = _s32(v * 0x33) & 0xFFFFFFFF
        g.fill_rect(0, 0, 0x280, 0x180)

    def draw_shop(self) -> None:
        raise NotImplementedError('DrawShop: see ffd.menus.screens_shop')

    # ------------------------------------------------------------ small screens ---
    def draw_menu_item_ctrl(self, k: int) -> None:
        """``DrawMenuItemCtrl(k)``: widget *k* (+0xc10 + 8k); for the main menu's member list
        (k 0) its eight rows take the party's members and their controllers (+0x344b4 the
        animation index per slot, +0x34ba8 the controllers) first."""
        m = self.mem
        if k & 0xFFFFFFFF >= 3:
            return
        w = m.u64(self.mc + 0xc10 + 8 * k)
        if not w:
            return
        if k == 0:
            it = W.get_item(m, w, 0)
            if it:
                rows = m.u64(it + 0xb0)
                for j in range(8):
                    r = m.u64(rows + 8 * j)
                    m.w64(r + 0xa8, self.party_member_data(j))
                    m.w64(r + 0xb0, m.u64(self.gc + _s32(self.gi(0x344b4 + 4 * j)) * 8 + 0x34ba8))
        W.draw_widget(self, w)

    def draw_config(self) -> None:
        """``MenuClass::DrawConfig``."""
        m, t = self.mem, self.text
        self.draw_menu_bg()
        self.dll(0x19a, 0x19b)
        self.draw_widget()
        t.set_color(-1)
        self.dl(self.mi(MN_CUR) + 0x19c)
        w = m.u64(self.mc + 0xc20)
        if not w:
            return
        W.draw_widget(self, w)
        sel_id, help_ = -1, -1
        for lo, hi, hs, bid in CONFIG_ITEMS:
            it = W.get_item(m, w, bid)
            if it and m.u8(it + 0xb4):
                sel_id, help_ = m.s32(it + 8), hs
        cur = m.u64(w + 8)
        if cur:
            for k, (lo, hi, hs, bid) in enumerate(CONFIG_ITEMS):
                iv = m.s32(cur + 8)
                hit = None
                if iv < lo or hi < iv:
                    if iv == bid:
                        hit = iv
                else:
                    hit = bid
                if hit is not None:
                    it = W.get_item(m, w, hit)
                    if it and sel_id != m.s32(it + 8):
                        for b in range(0x1a7, 0x1b3):
                            o = W.get_item(m, w, b)
                            if o:
                                m.w8(o + 0xb4, 0)
                        m.w8(it + 0xb4, 1)
                        help_ = hs
                if k == len(CONFIG_ITEMS) - 1:
                    break
                cur = m.u64(w + 8)
        if help_ >= 0:
            t.set_color(-1)
            self.set_user_message(0, self._keep(T.get_system_message(self.game, help_)))
            self.dl(0x1a1)

    def draw_name_input(self) -> None:
        """``MenuClass::DrawNameInput``: the prompt (+0x5e8), the name (+0x5b0) over a 1-px
        underline, the character (anim 0)."""
        m, t, g = self.mem, self.text, self.g
        self.draw_menu_bg()
        self.dl(0x15b)
        t.set_color(-1)
        self.set_user_message(0, m.u64(self.mc + MN_NAME_MSG))
        self.dll(0x15d, 0x15e)
        self.dl(0x161)
        m.w64(self.gc + T.GC_ANIMS, self.anim(0))
        self.dl(0x15f)
        x, y, w, h = self.rect(0x160)
        self.gc_fill_rect(x, _s32(h + y), w, 1)
        g.colour = 0xffffffff
        L.draw_string(g, m.cstr(self.mc + MN_NAME), x, _s32(y + _half(h)), 0x11)
        self.draw_widget()

    # ------------------------------------------------------------ help ---
    def help_column(self, col: int) -> int:
        """``GetHelpMessageColumn(col)``: the column's title, 0 past the count."""
        if col < self.gi(GC_HELP_N):
            return self.mem.u64(self.mem.u64(self.ptr(GC_HELP_COLS) + _s32(col) * 8))
        return 0

    def help_line(self, col: int, page: int, line: int) -> int:
        """``GetHelpMessageLine(col, page, line)``: entry 17·page + line + 1, 0 past the last."""
        if col < self.gi(GC_HELP_N):
            i = _s32(page * HELP_LINES + line)
            if i < _s32(self.mem.s32(self.ptr(GC_HELP_COUNTS) + _s32(col) * 4) - 1):
                return self.mem.u64(self.mem.u64(self.ptr(GC_HELP_COLS) + _s32(col) * 8) + _s32(i + 1) * 8)
        return 0

    def draw_help_column(self) -> None:
        """``DrawHelpColumn``: eight 588 × 44 rows of column titles (record 0x17b), the chosen
        column's mark (0x17c), scrolled and clipped."""
        g, t = self.g, self.text
        self.draw_menu_bg()
        self.dl(0x179)
        t.set_color(-1)
        self.draw_widget()
        self.dl(0x17a)
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        x4, y5 = self.lp(0x179, 2), self.lp(0x179, 3)
        self.lp(0x179, 6)
        self.lp(0x179, 7)
        dy = 0
        for k in range(8):
            q = _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H))
            title = self.help_column(_s32(k + q))
            rh = self.mi(L_ROW_H)
            r = _s32(self.mi(L_SCROLL) - _cdiv(self.mi(L_SCROLL), rh) * rh)
            off = _s32(dy - r)
            self.border_window(_s32(x4 + 2), _s32(y5 + 2 + dy - r), 0x24c, 0x2c, 0xff, 0, 0, False)
            self.set_user_message(0, title)
            t.set_color(-1)
            self.dl(0x17b, 0x20, _s32(off + 8))
            if _s32(k + q) == self.mi(MN_HELP_COL):
                self.dl(0x17c, 0, off)
            dy += 0x2c
        g.reset_scissor()

    def draw_help_page(self) -> None:
        """``DrawHelpPage``: the column's title (0x17e) and its lines (0x17f, 24 px apart,
        scrolled), the small-font column (+0x4de34) at 12 px."""
        g, t = self.g, self.text
        self.draw_menu_bg()
        self.dl(0x179)
        t.set_color(-1)
        self.draw_widget()
        col = self.mi(MN_HELP_COL)
        self.set_user_message(0, self.help_column(col))
        self.dl(0x17e)
        small = col == self.gi(GC_HELP_SMALL)
        if small:
            self.set_font_size(0xc)
        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
        vh, rh = self.mi(L_VIEW_H), self.mi(L_ROW_H)
        if _cdiv(vh, rh) >= -1:
            y, i = 4, 0
            while True:
                if i < self.mi(L_ROWS):
                    q = _cdiv(self.mi(L_SCROLL), rh)
                    self.set_user_message(0, self.help_line(self.mi(MN_HELP_COL), 0, _s32(i + q)))
                    rh = self.mi(L_ROW_H)
                    q2 = _cdiv(self.mi(L_SCROLL), rh)
                    self.dl(0x17f, 0x20, _s32(y + (q2 * rh - self.mi(L_SCROLL))))
                    vh, rh = self.mi(L_VIEW_H), self.mi(L_ROW_H)
                n = _cdiv(vh, rh)
                y += 0x18
                last = i
                i += 1
                if not last <= n:
                    break
        g.reset_scissor()
        if self.mi(MN_HELP_COL) == self.gi(GC_HELP_SMALL):
            self.set_font_size(0x10)

    # ------------------------------------------------------------ the world map ---
    def draw_world_map(self) -> None:
        """``MenuClass::DrawWorldMap``."""
        m, g = self.mem, self.g
        tex = self.texture(0xb)
        if tex:
            tw, th = m.s32(tex + 0x38), m.s32(tex + 0x3c)
            mc = self.mc
            sx = f32(f32(384.0 / float(tw)) * m.f32(mc + 0xc60)) if tw else float('inf')
            sy = f32(f32(384.0 / float(th)) * m.f32(mc + 0xc64)) if th else float('inf')
            g.set_scissor(0, 0, 0x180, 0x180)
            g.push_matrix()
            g.translate(f32(m.f32(mc + 0xc58) + 0.0), f32(m.f32(mc + 0xc5c) + 0.0), 0.0)
            g.scale(sx, sy, 0.0, 1.0)
            self.image(tex, 0.0, 0.0, float(tw), float(th), 0.0, 0.0, float(tw), float(th), 0, 0xff)
            g.pop_matrix()
            lc = m.u64(mc + 0xc38)
            sel = -1
            if lc:
                i = m.s32(lc + 0xf8)
                if 0 <= i < m.s32(lc + 0xc0):
                    sel = m.s32(m.u64(lc + 0xc8) + i * 0x18 + 0x10)
            kx = f32(float(_s32(tw - 0x24)) / float(m.s32(mc + 0xc50))) if m.s32(mc + 0xc50) else W._fdiv(
                float(_s32(tw - 0x24)), 0.0)
            ky = f32(float(_s32(th - 0x24)) / float(m.s32(mc + 0xc54))) if m.s32(mc + 0xc54) else W._fdiv(
                float(_s32(th - 0x24)), 0.0)
            md = m.s32(mc + 0xc48)
            kind = 2 if md == 0 else (3 if md == 1 else -1)
            info = self.ptr(GC_MAP_INFO)

            def pos(x, y):
                px = fma32(fma32(float(x), kx, 18.0), sx, m.f32(mc + 0xc58))
                py = fma32(fma32(float(y), ky, 18.0), sy, m.f32(mc + 0xc5c))
                return px, py

            def colour(k):
                r, gg, b = (m.u8(info + ((k * 3 + 0xbf + o) & 0xFFFFFFFF)) for o in (0, 1, 2))
                return (r << 24 | gg << 16 | b << 8 | 0xff) & 0xFFFFFFFF
            lit = False
            places = m.u64(mc + 0xc40)
            k = 0
            while k < m.s32(mc + 0xc4c):
                e = places + 0x20 * k
                if m.u8(e) and m.s32(e + 4) == kind:
                    px, py = pos(m.s32(e + 0xc), m.s32(e + 0x10))
                    g.colour = colour(kind)
                    if (sel & 0xFFFFFFFF) == k:
                        lit = True
                    else:
                        g.fill_rect(trunc_i32(px), trunc_i32(py), trunc_i32(f32(m.f32(mc + 0xc60) * 2)),
                                    trunc_i32(f32(m.f32(mc + 0xc64) * 2)))
                k += 1
            fr = self.gi(0x17540)
            r = _cdiv(fr, 6)
            r = r - _cdiv(r, 4) * 4
            if r < 2:
                for k in (1, 2):
                    info = self.ptr(GC_MAP_INFO)
                    if not m.u8(info + k + 0x128):
                        continue
                    if not self.is_flag_enabled(0, k + m.u8(info + 0x126)) & 1:
                        continue
                    ch = self.chara_of_event(k + m.u8(self.ptr(GC_MAP_INFO) + 0x127))
                    if not ch or not self.is_chara_show(ch) & 1:
                        continue
                    px, py = pos(m.s32(ch + 0xc), m.s32(ch + 0x10))
                    self.draw_icon(MAP_CHARA_ICONS[k], px, py, 0x22, 0, 0xff, -0x100)
                fr = self.gi(0x17540)
                r = _cdiv(fr, 6)
                r = r - _cdiv(r, 4) * 4
            if r <= 2:
                pl = self.ptr(GC_PLAYER)
                px, py = pos(m.s32(pl + 0xc), m.s32(pl + 0x10))
                self.draw_icon(0xa5, px, py, 0x22, 0, 0xff, -0x100)
            if lit and sel >= 0:
                e = places + 0x20 * (sel & 0xFFFFFFFF)
                px, py = pos(m.s32(e + 0xc), m.s32(e + 0x10))
                g.colour = colour(m.s32(e + 4))
                fr = self.gi(0x17540)
                q = (fr + 7 if fr < 0 else fr) >> 3
                if q - _cdiv(q, 4) * 4 <= 2:
                    zx, zy = m.f32(mc + 0xc60), m.f32(mc + 0xc64)
                    g.fill_rect(trunc_i32(f32(px - 2.0)), trunc_i32(f32(py - 2.0)),
                                trunc_i32(f32(f32(zx + zx) + 4.0)), trunc_i32(f32(f32(zy + zy) + 4.0)))
                self.anm_data_draw(self.ptr(0x4de58), m.u64(self.ptr(0x4de50) + 0x28), 1, self.gi(0x17540), px, py,
                                   0.0, 0, -1)                  # DrawIconAnime(1, frame, x, y, 9, 0, 0xff, -0x100)
            g.reset_scissor()
        self.text.draw_window(g, 0x184, 0x2c, 0xfc, 0x124, 0xff)
        W.draw_widget(self, m.u64(self.mc + 0xc28))
        W.draw_widget(self, m.u64(self.mc + 0xc30))


__all__ = ['MiscScreens', 'CONFIG_ITEMS']
