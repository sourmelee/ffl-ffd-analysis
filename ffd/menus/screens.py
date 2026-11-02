"""FFD Android menu screens: the ``MenuClass`` draw routines and the ``GameClass`` member panels,
on the GameClass image (``MenuClass`` at GameClass +0x34460).

Everything that draws text goes down to the GL calls (:mod:`ffd.text.layout`, :mod:`ffd.menus.draw`);
windows, frames, buttons, scroll bars, sprites and images are recorded calls (``gl``):
``['DrawBorderWindow', x, y, w, h, alpha, kind, border, flag]``,
``['DrawWindowFrame', image, x, y, w, h, alpha, colour]``,
``['DrawScrollBar', pos, max, view, x, y, h]``,
``['MtxAnmData::Draw', data, textures, id, frame, x, y, z (float bits), mode, colour]`` and those of
:mod:`ffd.menus.draw`.  ``FieldClass::IsSaveEnabled`` / ``IsTeleportEnabled`` (event code) are
injected answers.  Spec: ``docs/formats/menu_text.md``.
"""

from __future__ import annotations

from typing import Callable, Optional

from ..effects.keyframe import f32
from ..images.graphics3d import Graphics3D
from ..text import layout as L
from ..text import tokens as T
from .draw import Menu, _hxf, _s32, to_rgba

MENU = 0x34460                      # MenuClass inside GameClass
GC_PARTY_SIDE, GC_PARTY = 0x21424, 0x21428
GC_MONEY_SIDE, GC_MONEY = 0x21730, 0x21488
GC_MAPNAMES, GC_MAPCOUNT = 0x1a020, 0x1a030
GC_PLAYTIME = 0x1a130               # s64 milliseconds
GC_MAP = 0x35684                    # the field's map id (FieldClass +0x5b4)
GC_LISTSEL = 0x1856c                # bits: list entries selectable
GC_JOBS_LEARNT = 0x21524
GC_MEMORY = 0x4deb4
GC_MODE = 0x175f8
GC_FUSION_N, GC_FUSION = 0x4ddf0, 0x4ddf8
# MenuClass words
MN_PHASE, MN_PHASE_T, MN_MODE, MN_FRAME = 0x4, 0x8, 0x10, 0x18
MN_ENABLED, MN_CURSOR, MN_SEL_MEMBER, MN_STATE = 0x1c, 0x20, 0x38, 0x40
MN_ANIM_OF, MN_ANIMS = 0x54, 0x748
MN_STATUS_PAGE = 0x3ec
MN_WIDGETS, N_WIDGETS, W_SIZE = 0x8a4, 32, 0x18
MN_PRESS = 0xba4
MN_SLIDE_X = 0xbd4
L_SCROLL, L_ROWS, L_REC, L_TOP, L_ROW_H, L_VIEW_H, L_ID_STEP, L_FLAGS = (
    0xbe4, 0xbe8, 0xbec, 0xbf0, 0xbf4, 0xbf8, 0xbfc, 0xc00)
#: DrawMemberInfo's status icons: (status bit, sprite)
STATUS_ICON_BITS = ((0x1, 0x34), (0x4, 0x35), (0x8, 0x36), (0x10, 0x37), (0x20, 0x38), (0x40, 0x39))
GREY = -0x7f7f7f01                  # 0x808080ff
WHITE = -1


def _cdiv(a: int, b: int) -> int:
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b >= 0) else -q)


def _half(v: int) -> int:
    """C ``v / 2`` toward zero."""
    return int(_s32(v) / 2) if v < 0 else _s32(v) >> 1


class Screens(Menu):
    """The menu screens: :class:`ffd.menus.draw.Menu` plus the MenuClass words and the injected
    field answers."""

    def __init__(self, game: T.Game, g: Graphics3D,
                 save_enabled: Optional[Callable[[], int]] = None,
                 teleport_enabled: Optional[Callable[[], int]] = None,
                 globals_: Optional[dict] = None):
        super().__init__(game, g)
        self.save_enabled = save_enabled or (lambda: 0)
        self.teleport_enabled = teleport_enabled or (lambda: 0)
        self.globals = dict(globals_ or {})
        self.keep: Callable[[bytes], int] = lambda s: 0

    # ------------------------------------------------------------ words ---
    @property
    def mc(self) -> int:
        return self.gc + MENU

    def mi(self, off: int) -> int:
        return self.mem.s32(self.mc + off)

    def mu8(self, off: int) -> int:
        return self.mem.u8(self.mc + off)

    def gi(self, off: int) -> int:
        return self.mem.s32(self.gc + off)

    def lp(self, rec: int, k: int) -> int:
        return self.get_layout_data_param(rec, k)

    # ------------------------------------------------------------ lookups ---
    def party_member_id(self, k: int) -> int:
        side = self.gi(GC_PARTY_SIDE)
        return self.mem.s32(self.gc + _s32(k * 4) + _s32(side * 0x20) + GC_PARTY)

    def party_member_data(self, k: int) -> int:
        """``GetPartyMemberData(k)``: the member in slot *k* of the active side, or 0."""
        if not 0 <= k < 8:
            return 0
        mid = self.party_member_id(k)
        if mid == -1:
            return 0
        return self.gc + mid * T.MEMBER_SIZE + T.GC_MEMBERS

    def member_num(self) -> int:
        return sum(1 for k in range(8) if self.party_member_id(k) != -1)

    def money(self) -> int:
        return self.mem.s32(self.gc + _s32(self.gi(GC_MONEY_SIDE) * 4) + GC_MONEY)

    def map_name(self, i: int) -> bytes:
        if 0 < i < self.gi(GC_MAPCOUNT):
            return self.mem.cstr(self.mem.u64(self.ptr(GC_MAPNAMES) + (i & 0xFFFFFFFF) * 8))
        return b''

    def job_data(self, j: int) -> int:
        return self.ptr(T.GC_JOBS) + _s32(j) * 0x98

    def item_data(self, i: int) -> int:
        """``GetItemData(i)``: the item, or 0 past 0x27F (the error message through
        ``_sprintf``)."""
        if not 0 <= i < T.ITEM_COUNT:
            self.game.sprintf(b'GetItemData Err!  IndexOver : %d', [i])
            return 0
        return self.gc + i * T.ITEM_SIZE + T.GC_ITEMS

    def passive_data(self, k: int) -> int:
        return self.ptr(T.GC_PAS_ABIL) + _s32(k) * 0x30

    def command_data(self, k: int) -> int:
        return self.ptr(T.GC_CMD_ABIL) + _s32(k) * 0x30

    def magic_data(self, k: int) -> int:
        return self.ptr(T.GC_MAGIC) + _s32(k) * 0x58

    def is_list_select(self, k: int) -> int:
        q = _cdiv(k, 32) if k < 0 else k >> 5
        return self.mem.u32(self.gc + q * 4 + GC_LISTSEL) >> (k & 0x1f) & 1

    def is_small_font(self) -> int:
        return self.text.is_small_font_use_language()

    def set_font_size(self, size: int) -> None:
        if self.g.font is not None:
            self.g.font.set_size(size)

    def sys_string(self, i: int) -> bytes:
        """The raw system string *i* (``*(+0x4de00)[i]``)."""
        return self.mem.cstr(self.game.sysmes(i))

    def anim(self, k: int) -> int:
        """MenuClass anim controller *k* (+0x748)."""
        return self.mem.u64(self.mc + MN_ANIMS + _s32(k) * 8)

    # ------------------------------------------------------------ recorded ---
    def border_window(self, x, y, w, h, alpha, kind, border, flag) -> None:
        self.g._call('DrawBorderWindow', _s32(x), _s32(y), _s32(w), _s32(h), _s32(alpha), _s32(kind),
                     _s32(border), int(bool(flag)))

    def window_frame(self, image, x, y, w, h, alpha, colour) -> None:
        self.g._call('DrawWindowFrame', _s32(image), _s32(x), _s32(y), _s32(w), _s32(h), _s32(alpha),
                     _s32(colour))

    def scroll_bar(self, pos, mx, view, x, y, h) -> None:
        self.g._call('DrawScrollBar', *[_s32(v) for v in (pos, mx, view, x, y, h)])

    def anm_data_draw(self, data, textures, ident, frame, x, y, z, mode, colour) -> None:
        self.g._call('MtxAnmData::Draw', data, textures, _s32(ident), _s32(frame), _hxf(x), _hxf(y),
                     _hxf(z), _s32(mode), _s32(colour))

    def set_anime_id(self, ctrl: int, ident: int) -> None:
        """``MtxAnmCtrl::SetAnimeID``: +0x84 the animation, +0x88 the time 0."""
        self.mem.w32(ctrl + 0x84, ident)
        self.mem.w32(ctrl + 0x88, 0)

    def draw_icon(self, ident: int, x: float, y: float, a: int, b: int, c: int, d: int) -> None:
        """``GameClass::DrawIcon(gfx, id, x, y, mode, frame, alpha, colour)``: a system sprite."""
        self.uvdata(self.ptr(0x4de58), self.mem.u64(self.ptr(0x4de50) + 0x28), ident, x, y, 0.0, a, b,
                    (d & 0xFFFFFF00) | (c & 0xFFFFFFFF))

    def draw_button(self, x, y, w, h, alpha, pressed, colour) -> None:
        """``GameClass::DrawButton``: window frame 0x2C (pressed) or 0x24."""
        self.window_frame(0x2c if pressed else 0x24, x, y, w, h, alpha, colour)

    def draw_cursor(self, x: int, y: int, frame: int = 0, alpha: int = -1, bob: bool = False,
                    with_alpha: bool = False) -> None:
        """``GameClass::DrawCursor`` (all four): the hand at (x + bob, y)."""
        dx = 0
        if bob:
            c = _s32(self.mem.u32(self.gc + 0x17540))
            c = c - int(c / 16) * 16 if c < 0 else c % 16
            dx = (3 - int(c / 4)) & 0xff
        b, cc = (frame, (alpha | 0xffffff00)) if with_alpha else (0, -1)
        self.uvdata(self.ptr(0x4de58), self.mem.u64(self.ptr(0x4de50) + 0x28), 0,
                    float(_s32(x + dx)), float(_s32(y)), 0.0, 9, b, cc)

    # ------------------------------------------------------------ small pieces ---
    def draw_lr(self, rec: int, force: bool) -> None:
        """``DrawLR(rec, force)``: the L / R arrows at the sides of record *rec* (only with more
        than one member unless *force*), blinking with the menu frame."""
        x, w, y, h = self.lp(rec, 2), self.lp(rec, 6), self.lp(rec, 3), self.lp(rec, 7)
        if not force and self.member_num() < 2:
            return
        fy = float(_s32(y + _half(h) - 8))
        blink = int(self.mi(MN_FRAME) & 0xc == 0)
        self.draw_icon(blink | 8, float(_s32(x + 2)), fy, 9, 0, 0xff, -0x100)
        self.draw_icon(blink | 10, float(_s32(x + w - 0x12)), fy, 9, 0, 0xff, -0x100)

    def draw_edge_rec(self, rec: int) -> None:
        """``DrawEdge(rec)``."""
        self.border_window(self.lp(rec, 2), self.lp(rec, 3), self.lp(rec, 6), self.lp(rec, 7), 0xff, 0, 0,
                           False)

    def draw_edge(self, x, y, w, h, border: bool) -> None:
        """``DrawEdge(x, y, w, h, border)``."""
        self.border_window(x, y, w, h, 0xff, 0, int(border) & 1, False)

    def draw_flat_button_rec(self, rec: int, on: bool) -> None:
        """``DrawFlatButton(rec, on)``: frame 0x99 (on) or 0x1C over record *rec*."""
        self.window_frame(0x99 if on else 0x1c, self.lp(rec, 2), self.lp(rec, 3), self.lp(rec, 6),
                          self.lp(rec, 7), 0xff, -0x100)

    def draw_flat_button(self, x, y, w, h, on: bool) -> None:
        self.window_frame(0x99 if on else 0x1c, x, y, w, h, 0xff, -0x100)

    def draw_scroll_cursor(self) -> None:
        """``DrawScrollCursor``: the up / down arrows of the scrolling list (+0xbe4..)."""
        rec = self.mi(L_REC)
        x, w = self.lp(rec, 2), self.lp(rec, 6)
        y, h = self.lp(rec, 3), self.lp(rec, 7)
        scroll = self.mi(L_SCROLL)
        off = -0x28 if self.mu8(0xc02) & 1 else -0x10
        cx = _s32(x + _half(w) + off)
        if scroll > 0:
            self.draw_layout_cursor(1, cx, _s32(y + 4))
            scroll = self.mi(L_SCROLL)
        if scroll < _s32(self.mi(L_ROW_H) * self.mi(L_ROWS) - self.mi(L_VIEW_H)):
            self.draw_layout_cursor(2, cx, _s32(y + h - 0xc))

    def draw_menu_animation(self, k: int, x: int, y: int) -> None:
        """``Draw_MenuAnimation(k, x, y)``: anim controller *k* at (x + 8, y + 12)."""
        c = self.anim(k)
        self.mem.wf32(c + 0x48, float(_s32(x + 8)))
        self.mem.wf32(c + 0x4c, float(_s32(y + 0xc)))
        self.anm_draw(c)

    def draw_player_icon_list(self) -> None:
        """``DrawPlayerIconList``: one 44 × 24 box per party slot (right-aligned), the member's
        field sprite (anim 0x12, 0x13 for member 11) scaled by its controller, the selected
        member (+0x38) highlighted."""
        n = self.globals.get('g_ActivePartyCount', 0)
        count = n
        if n < 8:
            k = n
            while k != 8:
                if self.party_member_id(k) != -1:
                    count = k + 1
                k += 1
            if count < 1:
                return
        x = _s32(count * -0x2c + 0x296)
        for k in range(count):
            mid = self.party_member_id(k)
            if mid == -1:
                self.border_window(x - 0x16, 0, 0x2c, 0x18, 0xff, 0, 1, False)
            else:
                ctrl = self.anim(self.mi(MN_ANIM_OF + k * 4))
                sel = k == (self.mi(MN_SEL_MEMBER) & 0xFFFFFFFF)
                self.border_window(x - 0x16, 0, 0x2c, 0x18, 0xff, int(sel), 1, False)
                self.g.push_matrix()
                self.g.translate(f32(float(x)), 12.0, 0.0)
                m = self.mem
                self.g.scale(m.f32(ctrl + 0x68), m.f32(ctrl + 0x6c), m.f32(ctrl + 0x70), 1.0)
                self.anm_data_draw(ctrl + 0xa0, m.u64(ctrl + 0x28), 0x13 if mid == 0xb else 0x12, 0,
                                   0.0, 0.0, 0.0, 0, -1 if sel else -0x80)
                self.g.pop_matrix()
            x = _s32(x + 0x2c)

    # ------------------------------------------------------------ member panels ---
    def _hp_colour(self, p: int) -> int:
        """Red at 0 HP, yellow at or under an eighth, else white."""
        m = self.mem
        if m.s32(p + 0x118) == 0:
            return -0xffff01
        q = _cdiv(m.s32(p + 0x1f0), 8) if m.s32(p + 0x1f0) < 0 else m.s32(p + 0x1f0) >> 3
        return -1 if q < m.s32(p + 0x118) else -0xd9add01

    def _face(self, p: int) -> int:
        """The face animation: 9 (KO or a status sign bit), 3 (HP at or under an eighth), 0."""
        m = self.mem
        if m.s32(p + 0x118) == 0 or m.s8(p + 0x120) < 0:
            return 9
        q = _cdiv(m.s32(p + 0x1f0), 8) if m.s32(p + 0x1f0) < 0 else m.s32(p + 0x1f0) >> 3
        return 3 if m.s32(p + 0x118) <= q else 0

    def check_job_master(self, p: int, job: int) -> bool:
        """``MenuClass::check_jobMaster(member, job)``: the master flag (+0xbc bit 0) and job
        level 20."""
        if p == 0 or not self.mem.u8(p + 0xbc) & 1:
            return False
        return self.mem.s8(p + _s32(job) + 0xc4) > 0x13

    def draw_member_info(self, p: int, ctrl: int, x: int, y: int, mode: int) -> None:
        """``GameClass::DrawMemberInfo(member, ctrl, x, y, mode)``: records 1..4, then mode 0 the
        stats (5..12, HP coloured), mode 1 the job records 13..21 (14..16 only for a master,
        17 in yellow for one); the portrait frames and controller (record 0x16); the status
        icons."""
        m, t = self.mem, self.text
        m.w64(self.gc + T.GC_MEMBER, p)
        t.set_color(-1)
        for rec in (1, 2, 3, 4):
            self.draw_layout_data(rec, x, y)
        if mode == 0:
            t.set_color(-1)
            self.draw_layout_data(5, x, y)
            t.set_color(self._hp_colour(p))
            self.draw_layout_data(6, x, y)
            for rec in range(7, 0xd):
                t.set_color(-1)
                self.draw_layout_data(rec, x, y)
        elif mode == 1:
            for rec in range(0xd, 0x16):
                if 0xe <= rec <= 0x10:
                    if not self.check_job_master(p, m.u8(p + 0x34)):
                        colour = -1
                    else:
                        continue
                elif rec == 0x11:
                    if not self.check_job_master(p, m.u8(p + 0x34)):
                        continue
                    colour = -0xff01
                else:
                    colour = -1
                t.set_color(colour)
                self.draw_layout_data(rec, x, y)
        if ctrl:
            self.set_anime_id(ctrl, self._face(p))
            self.window_frame(0x99, 8, y + 8, 0x48, 0x38, 0xff, -0x100)
            self.window_frame(0x1c, (m.s32(p + 0x134) << 4) | 9, y + 9, 0x36, 0x36, 0xff, -0x100)
            m.w64(self.gc + T.GC_ANIMS, ctrl)
            self.draw_layout_data(0x16, _s32(m.s32(p + 0x134) << 4), y)
        ix = _s32(x + 0x60)
        for bit, ident in STATUS_ICON_BITS:
            if bit & m.u32(p + 0x120):
                self.sys_uvdata(ident, ix, y + 0x30)
            ix = _s32(ix + 0x10)

    def draw_member_info_sub(self, p: int, ctrl: int, x: int, y: int) -> None:
        """``DrawMemberInfoSub`` / ``Sub2`` (the same): records 0x17..0x22 at x + 30 (HP
        coloured), the face (0x23), the status icons in two rows of three."""
        m, t = self.mem, self.text
        m.w64(self.gc + T.GC_MEMBER, p)
        t.set_color(-1)
        x1 = _s32(x + 0x1e)
        for rec in (0x17, 0x18, 0x19, 0x1a):
            self.draw_layout_data(rec, x1, y)
        t.set_color(-1)
        self.draw_layout_data(0x1b, x1, y)
        t.set_color(self._hp_colour(p))
        self.draw_layout_data(0x1c, x1, y)
        for rec in range(0x1d, 0x23):
            t.set_color(-1)
            self.draw_layout_data(rec, x1, y)
        self.set_anime_id(ctrl, self._face(p))
        m.w64(self.gc + T.GC_ANIMS, ctrl)
        self.draw_layout_data(0x23, x, y)
        for k, (bit, ident) in enumerate(STATUS_ICON_BITS):
            if bit & m.u32(p + 0x120):
                row = k // 3
                ix = (((k - row * 3) * 0x10 - 0x70) & 0xf0) + x
                self.sys_uvdata(ident, _s32(ix), _s32(y + 8 + row * 0x16))

    # ------------------------------------------------------------ abilities ---
    def draw_ability_data(self, data: int, x: int, y: int, colour: int, flags: int) -> None:
        """``DrawAbilityData(data, x, y, colour, flags)``: the ability's icons (+0x2a bit 0:
        0x86; unless +0x24 bit 1: 0x95 + its class) and name; no ability: system string 9."""
        m, t = self.mem, self.text
        t.set_color(colour)
        if data == 0:
            name = m.cstr(self.game.sysmes(9))
        else:
            if m.u8(data + 0x2a) & 1:
                self.draw_icon(0x86, float(_s32(x)), float(_s32(y)), flags, 0, 0xff, -0x100)
            if not m.u8(data + 0x24) >> 1 & 1:
                self.draw_icon(m.u8(data + 0x10) + 0x95, float(_s32(x + 6)), float(_s32(y)), flags, 0, 0xff,
                               -0x100)
            name = m.cstr(m.u64(data))
        t.draw_string(name, _s32(x + 0x18), y, flags)

    def draw_ability_window(self, p: int, x: int, y: int, sel: int, window: bool, text: bool,
                            compact: bool) -> int:
        """``DrawAbilityWindow(member, x, y, sel, window, text, compact)``: the set abilities
        (+0x2f4 count, +0x2f6 ids; rows of 20, or 72 / count) and the second list (+0x302,
        +0x304; rows of 20 or 42, an entry spanning its ability's +0x10 rows); returns the
        middle y of row *sel* (−1 if not drawn)."""
        m, t = self.mem, self.text
        n1 = m.s16(p + 0x2f4)
        res = -1
        if n1 >= 1:
            if compact:
                rh = 0x14
            else:
                rh = _cdiv(0x48, max(n1, 1))
                n1 = m.s16(p + 0x2f4)
            total = _s32(rh * n1 + 4)
            if window:
                t.draw_window(self.g, x, y, 0x158, total, 0xff)
            res = -1
            if text:
                t.set_color(-1)
                self.set_font_size(0xc)
                t.draw_string(self.sys_string(0x1d2), _s32(x + 0x3d), _s32(y + _half(total) - 7), 10)
                if not compact:
                    self.set_font_size(0x10)
                k = 0
                ry = _s32(y + 2)
                while k < m.s16(p + 0x2f4):
                    data = self.passive_data(m.s16(p + k * 2 + 0x2f6))
                    s8 = (rh & 0xff) - 0x100 if rh & 0x80 else rh & 0xff
                    mid = _s32(int(s8 / 2) + ry)
                    self.border_window(x + 0x74, ry, 0xe2, rh, 0xff, 0, int(compact), False)
                    self.draw_ability_data(data, _s32(x + 0x80), mid, -0x33ff01, 0x11)
                    if sel == k:
                        res = mid
                    k += 1
                    ry = _s32(ry + rh)
            y = _s32(total + y)
        if m.s16(p + 0x302) > 0:
            rh = 0x14 if compact else 0x2a
            total = (rh * m.u16(p + 0x302) + 4) & 0xFFFFFFFF
            if window:
                t.draw_window(self.g, x, y, 0x158, _s32(total), 0xff)
            if text:
                t.set_color(-1)
                self.set_font_size(0xc)
                t.draw_string(self.sys_string(0x18), _s32(x + 0x3d), _s32(y + (total >> 1) - 7), 10)
                if not compact:
                    self.set_font_size(0x10)
                k = 0
                while k < m.s16(p + 0x302):
                    e = m.s16(p + k * 2 + 0x304)
                    if e < 1:
                        data, span = 0, 1
                    else:
                        data = self.passive_data(m.u16(p + k * 2 + 0x304))
                        span = m.u8(data + 0x10)
                    ry = _s32(y + 2 + k * rh)
                    mid = _s32(ry + ((span * rh & 0xFFFFFFFF) >> 1))
                    self.border_window(x + 0x74, ry, 0xe2, span * rh, 0xff, 0, int(compact), False)
                    self.draw_ability_data(data, _s32(x + 0x80), mid, -1, 0x11)
                    if k + m.s16(p + 0x2f4) == sel:
                        res = mid
                    k += span
        return res

    # ------------------------------------------------------------ the touch widgets ---
    def draw_widget(self) -> None:
        """``MenuClass::DrawWidget``: the 32 touch widgets (+0x8a4: id, x, y, w, h, flags) — the
        pressed one (+0xba4) as a two-part gradient (a list row scrolled and clipped), buttons
        (flag 2) as frames, labels (flag 1: the layout record's string, an icon for Back /
        Up / Down); the scroll bar of the list (+0xc02 bit 0)."""
        m, t, g = self.mem, self.text, self.g
        for k in range(N_WIDGETS):
            w = self.mc + MN_WIDGETS + k * W_SIZE
            wid = m.s32(w)
            if wid == 0:
                continue
            flags = m.u32(w + 0x14)
            wx, wy, ww, wh = m.s32(w + 4), m.s32(w + 8), m.s32(w + 0xc), m.s32(w + 0x10)
            if not flags >> 1 & 1:
                if flags >> 3 & 1:
                    q = _cdiv(self.mi(L_SCROLL), self.mi(L_ROW_H))
                    wid = _s32(wid + self.mi(L_ID_STEP) * q)
                if wid == self.mi(MN_PRESS):
                    c1, c2, c3 = to_rgba(0xffcc8b76), to_rgba(0xffe1a87f), to_rgba(0xffe38a6b)
                    yy = wy
                    if m.u8(w + 0x14) >> 3 & 1:
                        g.set_scissor(0, self.mi(L_TOP), 0x280, self.mi(L_VIEW_H))
                        rh = self.mi(L_ROW_H)
                        q = _cdiv(self.mi(L_SCROLL), rh)
                        yy = _s32(yy + (q * rh - self.mi(L_SCROLL)))
                    hh = _half(wh)
                    g.fill_rect_c(wx, yy, ww, hh, c1, c1, c2, c2)
                    g.fill_rect_c(wx, _s32(hh + yy), ww, _s32(wh - hh), c2, c2, c3, c3)
                    if m.u8(w + 0x14) >> 3 & 1:
                        g.reset_scissor()
            else:
                up = flags & 4 == 0
                self.draw_button(wx, wy, ww, wh, 0xff, up and wid == self.mi(MN_PRESS),
                                 -0x100 if up else -0x7f7f8000)
            if m.u8(w + 0x14) & 1:
                wid = m.s32(w)
                icon = {0x186: 1, 0x143: 3, 0x142: 2}.get(wid)
                off = 0
                if icon is not None:
                    self.draw_icon(icon, float(_s32(wx + 0x10)), float(_s32(wy + _half(wh))), 0x11, 0, 0xff,
                                   -0x100 if flags & 4 == 0 else -0x7f7f8000)
                    off = 8
                t.set_color(GREY if flags & 4 else -1)
                s = self.lp(wid, 1)
                t.draw_string(m.cstr(m.u64(self.ptr(T.GC_SYSMES) + _s32(s * 8))),
                              _s32(wx + off + _half(ww)), _s32(wy + _half(wh)), 0x12)
        if self.mu8(0xc02) & 1:
            rec = self.mi(L_REC)
            mx = max(_s32(self.mi(L_ROW_H) * self.mi(L_ROWS) - self.mi(L_VIEW_H)), 0)
            x, w, y, h = self.lp(rec, 2), self.lp(rec, 6), self.lp(rec, 3), self.lp(rec, 7)
            self.scroll_bar(self.mi(L_SCROLL), mx, self.mi(L_VIEW_H), x + w - 0x28, y + 8, h - 0x10)

    # ------------------------------------------------------------ the main menu ---
    def _command_colour(self, k: int) -> int:
        """Command *k* (record 0x33 + k): grey unless enabled (+0x1c bit k + 1); Save (9) also
        needs the field's save permission, Save and 8 not in the E3 demo."""
        if not (self.mi(MN_ENABLED) & 0xFFFFFFFF) >> (k & 0x1f) >> 1 & 1:
            return GREY
        if k < 8:
            return -1
        e3 = self.globals.get('g_IsE3Mode', 0)
        if k == 9:
            return -1 if not e3 and self.save_enabled() & 1 else GREY
        return -1 if k == 8 and not e3 else GREY

    def draw_main_menu(self, mode: int) -> None:
        """``DrawMainMenu(mode)``: the background, the frame (0x2A), the column (0x2B / 0x2C;
        mode 7 0x2D / 0x2E; the member-select state 0x2F / 0x30), the widgets; the ten
        commands; then the money (0x25..0x27), the map name (0x24, centred when too wide), the
        play time (0x29) and the hand on the current command — or, in mode 7, the commands under
        a dimmed scissor and the caption (string 0x23) — or, choosing a member, its prompt."""
        m, t, g = self.mem, self.text, self.g
        self.draw_menu_bg()
        self.draw_layout_data(0x2a, 0, 0)
        if mode == 7:
            self.draw_layout_data(0x2d, 0, 0)
            last = 0x2e
        elif mode == 0 and self.mi(MN_STATE) == 1:
            self.draw_layout_data(0x2f, 0, 0)
            last = 0x30
        else:
            self.draw_layout_data(0x2b, 0, 0)
            last = 0x2c
        self.draw_layout_data(last, 0, 0)
        self.draw_widget()

        def commands():
            for k in range(10):
                t.set_color(self._command_colour(k))
                rec = k + 0x33
                self.draw_layout_data(rec, 0, 0)
                self.border_window(self.lp(rec, 2), self.lp(rec, 3), self.lp(rec, 6), self.lp(rec, 7), 0xff, 0,
                                   0, False)
        if mode == 7:
            sx, sy, sw, sh = self.lp(0x2d, 2), self.lp(0x2d, 3), self.lp(0x2d, 6), self.lp(0x2d, 7)
            g.set_scissor(sx, sy, sw, sh)
            commands()
            t.set_color(0x80)
            g.colour = 0x80
            g.fill_rect(sx, sy, sw, sh)
            g.reset_scissor()
            x, y, w, h = self.lp(0x3e, 2), self.lp(0x3e, 3), self.lp(0x3e, 6), self.lp(0x3e, 7)
            if self.is_small_font() & 1 and g.font is not None:
                self.set_font_size(0xc)
            t.set_color(-0x33ff01)
            s = self.sys_string(0x23)
            sw2 = L.get_string_width_r(g, s, w)
            t.draw_string_multi_line(g, s, _s32(x + _half(w) - _half(sw2)), _s32(y + _half(h)), 0x11, w)
            if g.font is not None:
                self.set_font_size(0x10)
            return
        frame = self.mi(MN_FRAME) & 0xFFFFFFFF
        if mode == 0 and self.mi(MN_STATE) == 1:
            t.set_color(-1)
            m.w64(self.gc + T.GC_STRS, self.game.sysmes(self.mi(MN_CURSOR) + 0x17))
            self.draw_layout_data(0x31, 0, 0)
            return
        commands()
        t.set_color(-1)
        m.w32(self.gc + T.GC_INTS, self.money())
        self.draw_layout_data_list(0x25, 0x27, 0, 0)
        name = self.map_name(self.gi(GC_MAP))
        t.set_color(-1)
        x, y, w = self.lp(0x24, 2), self.lp(0x24, 3), self.lp(0x24, 6)
        self.lp(0x24, 7)
        if L.get_string_width(g, name) > w:
            x, fl = _s32(x + _half(w)), 10
        else:
            fl = 9
        L.draw_string(g, name, x, y, fl)
        t.set_color(-1)
        ms = self.mem.u64(self.gc + GC_PLAYTIME)
        ms = ms - (1 << 64) if ms >> 63 else ms
        secs = int(ms / 1000)
        m.w32(self.gc + T.GC_INTS, secs)
        self.draw_layout_data(0x29, 0, 0)
        if mode == 0:
            rec = self.mi(MN_CURSOR) + 0x33
            cx, cy, ch = self.lp(rec, 2), self.lp(rec, 3), self.lp(rec, 7)
            alpha = 0xff if self.mi(MN_STATE) == 0 else ((frame & 1) << 7 | 0x40)
            self.draw_cursor(cx - 8, _s32(cy + _half(ch) - 0x10), 0, alpha, self.mi(MN_STATE) == 0,
                             with_alpha=True)

    # ------------------------------------------------------------ the status screen ---
    def draw_status(self, p: int, k: int) -> None:
        """``DrawStatus(member, k)``: page +0x3ec — 0 the stats (records 0xD5..0x106: the job
        level and points, the stat changes in colour), 1 the equipment (0x10F..0x114: greyed
        when locked or not usable) and the abilities (``DrawAbilityWindow``, the command list
        under string 0x5A); the member strip."""
        m, t = self.mem, self.text
        ctrl = self.anim(k)
        slide = self.mi(MN_SLIDE_X)
        m.w64(self.gc + T.GC_MEMBER, p)
        m.w64(self.gc + T.GC_ANIMS, ctrl)
        self.draw_menu_bg()
        self.draw_layout_data(0xd0, slide, 0)
        self.draw_widget()
        t.set_color(-1)
        s = T.get_system_message(self.game, self.mi(MN_STATUS_PAGE) + 0x97)
        m.w64(self.gc + T.GC_STRS, self._keep(s))
        self.draw_layout_data(0xd2, 0, 0)
        self.draw_layout_data(0xd3, slide, 0)
        self.set_anime_id(ctrl, self._face(p))
        self.draw_layout_data(0xd4, slide, 0)
        page = self.mi(MN_STATUS_PAGE)
        if page == 1:
            self._status_equipment(p, slide)
        elif page == 0:
            self._status_stats(p, slide)
        self.draw_player_icon_list()

    def _keep(self, s: bytes) -> int:
        """A heap string the original keeps a pointer to (``SetUserMessage`` of a parsed one):
        the model's scratch pool (the user-message slots are compared by contents)."""
        return self.keep(s)

    def _status_equipment(self, p: int, slide: int) -> None:
        m, t = self.mem, self.text
        self.draw_layout_data_list(0x115, 0x116, slide, 0)
        self.set_font_size(0xc)
        ex, ey = self.lp(0x115, 2), self.lp(0x115, 3)
        self.lp(0x115, 6)
        self.lp(0x115, 7)
        mb = self.gc + m.s8(p + 0x30) * T.MEMBER_SIZE + T.GC_MEMBERS
        dy = 0
        for k in range(5):
            self.border_window(ex + 0x74 + slide, ey + 2 + dy, 0xe2, 0x14, 0xff, 0, 1, False)
            mb = self.gc + m.s8(p + 0x30) * T.MEMBER_SIZE + T.GC_MEMBERS
            locked = m.u32(mb + 0x58) >> (k & 0x1f) & 1
            colour = -1
            if locked:
                colour = GREY
            elif k < 2:
                item = m.s16(mb + (1 if k == 0 else 0) * 2 + 0x4e)
                if item != 0:
                    fl = m.u16(self.gc + item * T.ITEM_SIZE + T.GC_ITEMS + 0x26)
                    if fl & 1 or (m.u8(mb + 0x12c) >> 1 & 1 and fl >> 1 & 1):
                        colour = GREY
            t.set_color(colour)
            text_id = k + 0x4a
            if k < 2:
                item = m.s16(mb + k * 2 + 0x4e)
                if item != 0:
                    fl = m.u16(self.gc + item * T.ITEM_SIZE + T.GC_ITEMS + 0x26)
                    if fl & 1 or (m.u8(mb + 0x12c) >> 1 & 1 and fl >> 1 & 1):
                        text_id = 0x49
            m.w64(self.gc + T.GC_STRS, self.game.sysmes(text_id))
            self.draw_layout_data(k + 0x10f, slide, 0)
            if m.s16(p + k * 2 + 0x4e) != 0:
                m.w32(self.gc + T.GC_INTS, m.s16(p + k * 2 + 0x4e))
                self.draw_layout_data(0x114, slide, dy)
            dy += 0x14
        self.set_font_size(0x10)
        ax, ay, ah = self.lp(0x115, 2), self.lp(0x115, 3), self.lp(0x115, 6)
        ah = self.lp(0x115, 7)
        self.draw_ability_window(p, _s32(slide + ax), _s32(ay + ah + 0x10), -1, True, True, True)
        bx, by, bw = self.lp(0x116, 2), self.lp(0x116, 3), self.lp(0x116, 6)
        self.lp(0x116, 7)
        for dy in range(0x12, 0xee, 0x14):
            self.border_window(bx + 2 + slide, by + dy, bw - 4, 0x14, 0xff, 0, 1, False)
        t.set_color(-1)
        self.set_font_size(0xc)
        cx = _s32(bx + _half(bw))
        t.draw_string(self.sys_string(0x5a), _s32(slide + cx), _s32(by + 10), 0x12)
        n = m.s16(p + 0x412)
        yy = _s32(by + 0x1c)
        for k in range(max(0, n)):
            data = self.command_data(m.s16(p + k * 2 + 0x414))
            t.draw_string(m.cstr(m.u64(data)), _s32(slide + cx), yy, 0x12)
            yy = _s32(yy + 0x14)
        self.set_font_size(0x10)

    def _status_stats(self, p: int, slide: int) -> None:
        m, t = self.mem, self.text
        rec = 0xd5
        while True:
            t.set_color(-1)
            nxt = rec
            draw = rec
            skip = False
            if rec == 0xdc:
                t.set_color(0xe9ffff)
            elif rec == 0xde:
                job = m.u8(p + 0x34)
                self.draw_layout_data(0xde, slide, 0)
                if not m.u8(p + 0xbc) & 1 or m.s8(p + job + 0xc4) < 0x14:
                    if not m.u8(self.job_data(job) + 0x91) & 1:
                        draw = nxt = 0xe2
                    elif m.s8(p + job + 0xc4) > 0x13:
                        t.set_color(-0xff01)
                        draw, nxt = 0x107, 0xe2
                    else:
                        self.draw_layout_data(0xdf, slide, 0)
                        self.draw_layout_data(0xe0, slide, 0)
                        t.set_color(GREY if m.s8(p + job + 0xd8) == 0x14 else 0xe9ffff)
                        draw, nxt = 0xe1, 0xe2
                else:
                    t.set_color(-0xff01)
                    draw, nxt = 0x107, 0xe2
            elif rec in (0xe7, 0xe8):
                job = m.u8(p + 0x34)
                if m.u8(self.job_data(job) + 0x91) & 1 and m.s8(p + job + 0xc4) > 0:
                    if rec == 0xe8:
                        m.w32(self.gc + T.GC_INTS, m.s8(p + job + 0xc4))
                        s = T.get_system_message(self.game, 0x5b)
                        m.w64(self.gc + T.GC_STRS, self._keep(s))
                else:
                    skip = True
            elif rec == 0xea:
                t.set_color(self._hp_colour(p))
            elif rec in (0xf2, 0xf4, 0xf6, 0xf8, 0xfa):
                k = ((rec + 0xe) >> 1 & 0x7f) + 2
                d = _s32(m.s32(p + k * 4 + 0x1f0) - m.s32(p + k * 4 + 0x1d4))
                if d >= 1:
                    t.set_color(0xff00ff)
                elif d < 0:
                    t.set_color(-0xffff01)
            elif rec == 0x106:
                m.w32(self.gc + T.GC_INTS, m.s32(self.job_data(m.u8(p + 0x34)) + 0x18))
            if not skip:
                self.draw_layout_data(draw, slide, 0)
            rec = nxt + 1
            if not nxt < 0x106:
                break


__all__ = ['Screens', 'MENU']
