"""Battle text, Android FFD — every ``BattleClass`` routine that draws text, as the OpenGL ES calls
they make (text natively: ``ffd.text``; windows, icons, sprites, images and effects recorded).

Reference model, ARM-verified by ``tools/btltext_oracle.py`` (``docs/formats/battle_text.md``).
It works on the same byte image as the menu text (``ffd.menus.mem``: the GameClass at
``0x5000_0000``) plus a ``BattleClass`` image at :data:`BC` with its 13 actors (``BTLACT``,
0x840 bytes from +0x1a8: 5 party slots, 8 enemies).

Routines: the top message (``StartTopMessage`` / ``StartTopMessageIcon`` / ``TopMessageExec`` /
``TopMessageDraw``), the bottom message (``StartBottomMessage`` / ``EndBottomMessage`` /
``BottomMsgDraw``), the party window (``DrawPlayerParamWindow``, the target-mode form, the status
icons and messages), the enemy window (``DrawEnemyParamWindow`` with ``CalcEnemyGroup`` /
``CheckEnemyPosition``), the skill info window, the menu windows (``BattleMenuDraw`` and the four
``DrawBattleMenu*``: windows + ``MenuWidget::Draw``), the act cursor, the status counters
(``StatusDispDraw``), the victory window (``BattleScaduleWinDraw``), the result window
(``BattleResultDraw``) and the damage / miss numbers (``PlayDamageEfc`` / ``PlayMissEfc``: the
digits written into the effect's animation controllers).
"""

from __future__ import annotations

from typing import List, Optional

from ffd.menus import mem as M
from ffd.menus import screens_save as SV
from ffd.menus import widgets as W
from ffd.menus.draw import _s32
from ffd.text import tokens as T
from ffd.text.layout import calc_str_line_count, create_str_parse_message

BC = M.WORLD_BASE + 0x0040_0000          # where the vectors put the BattleClass
BC_SIZE = 0x8200
ACT0, ACT_SIZE, N_ACT = 0x1a8, 0x840, 13
PARTY_SLOTS = 5

# BattleClass words
B_PHASE = 0x6dfc                         # 2 the command menu, 3 the victory
B_FADE = 0x6df8                          # the result window's fade alpha
B_STATUS_ON = 0x6de8                     # > 1: StatusDispDraw
B_MENU_ON, B_MENU_OPEN = 0x6e0c, 0x6e0d
B_ICON_ANIM = 0x6e10
B_MENU_MODE = 0x6e18
B_CMD_ABIL = 0x6e28
B_MENU_HIDE = 0x6e30
B_CUR = 0x6e20                           # BTLACT* of the member choosing
B_WIDGET = 0x6e38
B_LISTS, B_LIST2, B_MENUS = 0x6e50, 0x6e68, 0x6e70
B_TARGET_MODE = 0x7c4c
B_TOP_ON, B_TOP_TEXT, B_TOP_TIME, B_TOP_ICON = 0x7c6c, 0x7c6d, 0x7d70, 0x7d74
B_BOTTOM_ON = 0x7d78                     # u16: the low byte on, the high byte "finished"
B_BOTTOM_LINES, B_BOTTOM_N, B_BOTTOM_FIRST = 0x7d80, 0x7d88, 0x7d8c
B_BOTTOM_BLINK, B_BOTTOM_WAIT, B_BOTTOM_MORE = 0x7d9c, 0x7da4, 0x7da8
B_MAGIC_ALL = 0x7dbc                     # bit 0: show every buff icon
B_MAGIC_MIN = 0x7de0                     # a buff's turns below this hide its icon
B_SPEED = 0x7de4
B_FLAGS = 0x7de8                         # bit 2: the sides swapped
B_WIN_STATE, B_WIN_SLOT = 0x6e00, 0x6e04
B_WIN_EXP, B_WIN_GIL, B_WIN_AP = 0x7e04, 0x7e08, 0x7e0c
B_RESULT_ITEMS, B_RESULT_COUNTS = 0x7e30, 0x7e58
B_GROUPS = 0x816c                        # (enemy id, count) × 5 (and one past: the "reserve" row)
B_DIRECT = 0x7db3                        # PlayDamageEfc's kind 3 (else 0)

# BTLACT words
A_ON, A_ID, A_HPMAX, A_HP, A_MP = 0, 0x10, 0x2c, 0x30, 0x38
A_STATUS, A_STATUS2 = 0xb4, 0xb8
A_DMG_FLAGS, A_DMG_HP, A_DMG_MP = 0xbc, 0xc8, 0xd0
A_SPEED = 0x138
A_OBJ = 0x648                            # MtxObjCtrl*: +0x8e shown, +0xb8 / +0xbc x, y, +0xc4 / +0xc8 offsets
GC_ENEMIES = 0x34398                     # GetEnemyData: *(+0x34398) + 0x50·id (+0 the name)
GC_LANG = 0xc

#: ``DAT_00418740``: (status mask, icon) for the party window's status row (.so data)
STATUS_ICONS = ((64, 57), (2, 181), (1, 52), (4, 53), (8, 54), (16, 55), (32, 56))
#: ``DAT_004187b0``: the "Miss" row of texture 2 by language type (.so data)
MISS_ROWS = (0, 1, 2, 3, 4, -1, 1, 2)


def _f32(v):
    from ffd.effects.keyframe import f32
    return f32(v)


def _ftoi(v: float) -> int:
    """``fcvtzs``: float → int toward zero, saturating."""
    if v != v:
        return 0
    if v >= 2 ** 31:
        return 0x7FFFFFFF
    if v <= -2 ** 31:
        return -0x80000000
    return int(v)


def _div(a: int, b: int) -> int:
    """C ``/`` (toward zero; the ARM ``sdiv`` gives 0 for a zero divisor)."""
    a, b = _s32(a), _s32(b)
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b >= 0) else -q)


class BattleText(SV.SaveScreens):
    """The battle's text routines on a GameClass + BattleClass image."""

    bc = BC
    #: injected answers (the vector's seeds): ``GetUVDataSize`` (x, y, w, h), the touch flag,
    #: ``EffectPlay``
    icon_rect_fn = staticmethod(lambda ident: (0, 0, 0, 0))
    touch_fn = staticmethod(lambda: 0)
    effect_play_fn = staticmethod(lambda *a: 0)
    record_fn = staticmethod(lambda *a: None)

    # ------------------------------------------------------------ the image ---
    def b32(self, off: int) -> int:
        return self.mem.s32(self.bc + off)

    def bu8(self, off: int) -> int:
        return self.mem.u8(self.bc + off)

    def bu32(self, off: int) -> int:
        return self.mem.u32(self.bc + off)

    def bptr(self, off: int) -> int:
        return self.mem.u64(self.bc + off)

    @staticmethod
    def act(k: int) -> int:
        return BC + ACT0 + ACT_SIZE * k

    def party_count(self) -> int:
        return _s32(self.globals.get('g_ActivePartyCount', 0))

    def member_name(self, idx: int) -> bytes:
        return self.mem.cstr(self.gc + T.GC_MEMBERS + _s32(idx) * T.MEMBER_SIZE)

    def icon_rect(self, ident: int):
        """``GameClass::GetIconRect`` (``MtxAnmData::GetUVDataSize``): x, y, w, h."""
        return self.icon_rect_fn(ident)

    def icon_size(self, ident: int):
        x, y, w, h = self.icon_rect_fn(ident)
        return w, h

    def window(self, x, y, w, h, a) -> None:
        self.text.draw_window(self.g, x, y, w, h, a)

    def num(self, v: int) -> bytes:
        """``_sprintf("%d", v)`` (into the GameClass buffer; the copy is only drawn)."""
        return self.game.sprintf(b'%d', [_s32(v)])

    def obj_xy(self, obj: int):
        m = self.mem
        x = _ftoi(_f32(m.f32(obj + 0xb8) + m.f32(obj + 0xc4)))
        y = float(_ftoi(_f32(m.f32(obj + 0xbc) + m.f32(obj + 0xc8))))
        return x, y

    def btl_icon_anime(self, ident: int, frame: int, x: float, y: float, flip: int, alpha: int,
                       status: bool = False) -> None:
        """``GameClass::DrawBtlIconAnime`` / ``DrawBtlStatusAnime``: ``MtxAnmData::Draw`` of the
        battle sprite data (+0x48 / +0xd8 of the system data) with texture set +0x118 / +0x2f8 of the
        controller, recorded."""
        d = self.ptr(0x4de58) + (0xd8 if status else 0x48)
        tex = self.mem.u64(self.ptr(0x4de50) + (0x2f8 if status else 0x118))
        self.anm_data_draw(d, tex, ident, frame, float(x), float(y), 0.0, flip, alpha | 0xffffff00)

    # ------------------------------------------------------------ top message ---
    def start_top_message(self, s: bytes, t: int) -> None:
        m, b = self.mem, self.bc
        m.w8(b + B_TOP_ON, 1)
        if len(s) + 1 > 0x100:
            raise RuntimeError('StartTopMessage: __strcpy_chk aborts')
        m.write(b + B_TOP_TEXT, s + b'\0')
        m.w32(b + B_TOP_TIME, t)
        m.w32(b + B_TOP_ICON, -1)
        if t > 0:
            v = _s32(self.b32(B_SPEED) * t)
            v = (v + 15 if v < 0 else v) >> 4
            m.w32(b + B_TOP_TIME, max(1, v))

    def start_top_message_icon(self, s: bytes, t: int, icon: int) -> None:
        m, b = self.mem, self.bc
        m.w8(b + B_TOP_ON, 1)
        if len(s) + 1 > 0x100:
            raise RuntimeError('StartTopMessageIcon: __strcpy_chk aborts')
        m.write(b + B_TOP_TEXT, s + b'\0')
        m.w32(b + B_TOP_TIME, t)
        m.w32(b + B_TOP_ICON, icon)

    def top_message_exec(self) -> None:
        m, b = self.mem, self.bc
        t = self.b32(B_TOP_TIME)
        if t == -1:
            return
        if t == -2:
            if not self.touch_fn():
                return
            self.record_fn('ReserveSE', 1)
        else:
            if t < -2:
                m.w32(b + B_TOP_TIME, t + 1)
                return
            if t == 0:
                return
            m.w32(b + B_TOP_TIME, t - 1)
            if t - 1 != 0:
                return
        m.w8(b + B_TOP_ON, 0)

    def top_message_draw(self) -> None:
        t = self.text
        self.window(0, 0, 0x280, 0x20, 0xa0)
        t.set_color(-1)
        s = self.mem.cstr(self.bc + B_TOP_TEXT)
        icon = self.b32(B_TOP_ICON)
        if icon < 1:
            x, fl = 0x140, 0x12
        else:
            iw, ih = self.icon_size(icon)
            sw = t.string_width(s)
            a = _s32(0x27e - _s32(sw + iw))
            x = a if a >= 0 else _s32(a + 1)
            self.draw_icon(icon, float(x >> 1), 16.0, 0x11, 0, 0xff, -0x100)
            fl, x = 0x11, _s32((x >> 1) + iw + 2)
        t.draw_string(s, x, 0x10, fl)

    # ------------------------------------------------------------ bottom message ---
    def _free_bottom(self) -> None:
        m, b = self.mem, self.bc
        m.w16(b + B_BOTTOM_ON, 0x100)
        self.bottom = []
        m.w64(b + B_BOTTOM_LINES, 0)
        m.w64(b + B_BOTTOM_N, 0)

    bottom: List[bytes] = []

    def start_bottom_message(self, s: bytes) -> None:
        m, b = self.mem, self.bc
        self._free_bottom()
        m.w16(b + B_BOTTOM_ON, 1)
        m.w32(b + 0x7d98, 0xc)
        m.w64(b + 0x7d9c, 0)
        m.w64(b + 0x7da1, 0)
        m.w32(b + 0x7dac, -1)
        m.w64(b + 0x7d90, 0x1000000000)
        font = self.g.font
        n = calc_str_line_count(font, s, -1)
        m.w32(b + B_BOTTOM_N, n)
        self.bottom = list(create_str_parse_message(font, s, -1))[:n]
        m.w64(b + B_BOTTOM_LINES, BOTTOM_TAG if n >= 0 else 0)
        m.w32(b + B_BOTTOM_FIRST, 0)
        m.w32(b + B_BOTTOM_WAIT, 10)

    def end_bottom_message(self) -> None:
        self._free_bottom()

    def _bottom_line(self, k: int) -> bytes:
        return self.bottom[k]

    def bottom_msg_draw(self) -> None:
        t = self.text
        self.window(0, 0x113, 0x280, 0x6d, 0xff)
        if self.g.font is not None:
            self.g.font.set_size(0x14)
        t.set_color(-1)
        first, n = self.b32(B_BOTTOM_FIRST), self.b32(B_BOTTOM_N)
        for k, y in enumerate((0x11f, 0x135, 0x14b, 0x161)):
            if not first + k < n:
                break
            t.draw_string(self._bottom_line(first + k), 0x78, y, 9)
        if self.g.font is not None:
            self.g.font.set_size(0x10)
        if (self.bu8(0x7d79) == 0 and self.b32(B_BOTTOM_WAIT) < 1 and
                (self.bu8(B_BOTTOM_MORE) != 0 or (self.bptr(B_BOTTOM_LINES) != 0 and first < n))):
            self.icon_size(0x95)
            c = self.b32(B_BOTTOM_BLINK)
            c = c + 7 if c < 0 else c
            self.draw_icon(0x95, 580.0, float(((c >> 2 ^ 0xffffffff) & 2) + 0x17a), 0x24, 0, 0xff, -0x100)

    # ------------------------------------------------------------ the party window ---
    def _member_colour(self, a: int) -> int:
        m = self.mem
        if m.s8(a + A_STATUS) < 0:
            return -0xffff01
        if (m.u8(a + 0xbb) >> 5) & 1 == 0:
            return -1
        return self.text.get_color(0xf2, 0x65, 0x22, 0xff)

    def _is_cur(self, k: int) -> bool:
        cur = self.bptr(B_CUR)
        return self.bu8(B_MENU_OPEN) != 0 and cur != 0 and k == self.mem.u32(cur + 4)

    def _name(self, k: int, a: int, x: int, y: int) -> None:
        t = self.text
        name = self.member_name(self.mem.s32(a + A_ID))
        if not self._is_cur(k):
            t.set_color(-1)
            t.draw_string(name, x, y + 0x118, 9)
        else:
            t.set_color(0xff)
            t.draw_string(name, x, y + 0x118, 9)
            t.set_color(t.get_color(0xf8, 0xf8, 0, 0xff))
            t.draw_string(name, x - 1, y + 0x117, 9)

    def _hp_mp(self, a: int, x_hp: int, x_slash: int, x_max: int, x_mp: int, y: int) -> None:
        t, m = self.text, self.mem
        t.set_color(self._member_colour(a))
        t.draw_string(self.num(m.u32(a + A_HP)), x_hp, y, 0xc)
        t.set_color(-1)
        t.draw_string(b'/', x_slash, y, 9)
        t.draw_string(self.num(m.u32(a + A_HPMAX)), x_max, y, 0xc)
        t.set_color(-1)
        t.draw_string(self.num(m.u32(a + A_MP)), x_mp, y, 0xc)

    def draw_player_param_window(self) -> None:
        m, t = self.mem, self.text
        x0, y0, w0, h0 = self.icon_rect(0x88)
        x1, y1, w1, h1 = self.icon_rect(0x89)
        dx, dy = _s32(x1 - x0), _s32(y1 - y0)
        self.window(0xa8, 0x113, 0x1d8, 0x6d, 0xa0)
        n = self.party_count()
        for k in range(max(n, 0)):
            a = self.act(k)
            row = _div(0x69, n)
            y = _s32(row * k)
            self.border_window(0xaa, y + 0x115, 0x1d2, row, 0xa0, 2 if self._is_cur(k) else 0, 1, 0)
            if m.u8(a + A_ON) == 0:
                continue
            ty = y + 0x118
            self._name(k, a, 0xb4, y)
            self._hp_mp(a, 0x140, 0x144, 0x178, 0x1a2, ty)
            gy = y + 0x11c
            self.draw_icon(0x88, 422.0, float(gy), 9, 0, 0xff, -0x100)
            g = w1
            mode = m.u8(a + 0xbe)
            if mode & 0x30 == 0:
                d = m.s32(a + 0x40c)
                g = _div(_s32(m.s32(a + 0x408) * w1), d) if d != 0 else 0
                g = min(w1, g)
            if g > 0:
                if m.s32(a + 0x408) < m.s32(a + 0x40c) or mode & 0x38 == 0:
                    sp = m.s32(a + A_SPEED)
                    if sp < 0x11:
                        if sp == 0x10:
                            c1, c2 = t.get_color(0xd0, 0xd0, 0xd0, 0xff), (0xf8, 0xf8, 0xf0)
                        else:
                            c1, c2 = t.get_color(0x10, 0xa0, 0xa0, 0xff), (0x28, 0xf8, 0xf8)
                    else:
                        c1, c2 = t.get_color(0xb4, 0x18, 0x18, 0xff), (0xf8, 0x30, 0x30)
                else:
                    c1, c2 = t.get_color(0x28, 0x30, 0x90, 0xff), (0xf8, 0xe0, 0)
                c2 = t.get_color(*c2, 0xff)
                t.set_color(c1)
                self.gc_fill_rect(dx + 0x1a6, dy + gy, g, h1)
                t.set_color(c2)
                self.gc_fill_rect(dx + 0x1a6, dy + y + 0x11d, g, h1 - 2)
                if mode & 0x30:
                    d = m.s32(a + 0x414)
                    g2 = w1
                    if d > 0:
                        g2 = min(w1, _div(_s32(m.s32(a + 0x410) * w1), d))
                    if g2 > 0:
                        t.set_color(t.get_color(0, 0xf8, 0x78, 0xff))
                        self.gc_fill_rect(dx + 0x1a6, dy + gy, g2, h1)
                        t.set_color(t.get_color(0xf8, 0xf8, 0xf8, 0xff))
                        self.gc_fill_rect(dx + 0x1a6, dy + y + 0x11d, g2, h1 - 2)
            self.draw_player_magic_status_icon(a, 0x1de, ty)

    def draw_player_param_window_target_mode(self) -> None:
        m = self.mem
        self.window(0, 0x113, 0x280, 0x6d, 0xa0)
        n = self.party_count()
        for k in range(max(n, 0)):
            a = self.act(k)
            row = _div(0x69, n)
            y = _s32(row * k)
            self.border_window(2, y + 0x115, 0x27a, row, 0xa0, 2 if self._is_cur(k) else 0, 1, 0)
            if m.u8(a + A_ON) == 0:
                continue
            ty = y + 0x118
            self._name(k, a, 0xc, y)
            self._hp_mp(a, 0xac, 0xb0, 0xe4, 0x10e, ty)
            self.draw_player_magic_status_icon(a, 0x116, ty)
            x = 0x176
            for mask, icon in STATUS_ICONS:
                if mask & m.u32(a + A_STATUS):
                    self.draw_icon(icon, float(x), float(ty), 9, 0, 0xff, -0x100)
                x += 0xe
            self.draw_player_error_status2_msg(a, 0x1f8, ty)

    def draw_player_error_status_icon(self, a: int, x: int, y: int) -> None:
        for mask, icon in STATUS_ICONS:
            if mask & self.mem.u32(a + A_STATUS):
                self.draw_icon(icon, float(_s32(x)), float(_s32(y)), 9, 0, 0xff, -0x100)
            x = _s32(x + 0xe)

    def draw_player_error_status2_msg(self, a: int, x: int, y: int) -> None:
        m = self.mem
        s, s2 = m.u32(a + A_STATUS), m.u32(a + A_STATUS2)
        for cond, msg in ((s >> 7 & 1, 0x11f), (s2 & 1, 0x127), (s >> 12 & 1, 0x124), (s >> 11 & 1, 0x123),
                          (s >> 9 & 1, 0x121), (s >> 14 & 1, 0x126), (s >> 10 & 1, 0x122), (s >> 8 & 1, 0x120),
                          (s2 >> 6 & 1, 0x152)):
            if cond:
                break
        else:
            return
        self.text.set_color(-1)
        self.text.draw_string(self.text.get_system_message(msg), x, y, 9)

    def draw_player_magic_status_icon(self, a: int, x: int, y: int) -> None:
        m = self.mem
        lim = self.b32(B_MAGIC_MIN)
        every = self.bu32(B_MAGIC_ALL) & 1

        def hidden(off):
            return m.s32(a + off) < lim and not every
        v = m.s32(a + 0x140)
        i4 = -1 if v == 0x20 or hidden(0x1b8) else (0x71 if v < 0x20 else 0x70)
        v = m.s32(a + 0x144)
        i5 = -1 if v == 0x20 or hidden(0x1bc) else (0x73 if v > 0x20 else 0x72)
        v = m.s32(a + 0x14c)
        i7 = -1 if v == 0x20 or hidden(0x1c0) else (0x75 if v > 0x20 else 0x74)
        s2 = m.u32(a + A_STATUS2)
        if s2 >> 1 & 1:
            i8 = -1 if hidden(0x1b0) else 0x77
        else:
            v = m.s32(a + A_SPEED)
            i8 = -1 if v == 0x10 or hidden(0x1b4) else (0x76 if v > 0xf else 0x78)
        show9, i9 = 0, -1
        if m.u8(a + A_STATUS) & 0xc0 == 0 and s2 >> 5 & 1:
            show9 = (1 if lim <= m.s32(a + 0x1e0) else 0) | (self.bu8(B_MAGIC_ALL))
            i9 = -1 if hidden(0x1e0) else 0x79
        show3, i3 = False, -1
        if s2 >> 7 & 1:
            v = m.s32(a + 0x1cc)
            q = (v + 3 if v < 0 else v) >> 2
            if not (_s32(q * lim) < lim and not every):
                show3 = True
                i3 = 0xb4 if self.gi(GC_LANG) == 2 else 0x7a
        i10 = -1
        if m.s32(a + 0x220) > 0:
            f = m.u32(a + 0x224)
            for bit in range(8):
                if f >> bit & 1:
                    i10 = 0x7b + bit
                    break
        fy = float(_s32(y))
        for icon, dx in ((i4, 0), (i5, 0xe), (i7, 0x1c), (i8, 0x2a)):
            if icon > -1:
                self.draw_icon(icon, float(_s32(x + dx)), fy, 9, 0, 0xff, -0x100)
        if show9 & 1:
            self.draw_icon(i9, float(_s32(x + 0x38)), fy, 9, 0, 0xff, -0x100)
        if show3:
            self.draw_icon(i3, float(_s32(x + 0x46)), fy, 9, 0, 0xff, -0x100)
        if i10 > -1:
            self.draw_icon(i10, float(_s32(x + 0x54)), fy, 9, 0, 0xff, -0x100)

    # ------------------------------------------------------------ the enemy window ---
    def check_enemy_position(self) -> None:
        m = self.mem
        for k in range(5, N_ACT):
            a = self.act(k)
            if m.u8(a) == 0 or m.u8(a + A_STATUS) & 0xc0:
                continue
            m.w32(a + 0xa0, 0)
            ob = m.u64(a + A_OBJ)
            h = m.f32(ob + 0xb4)
            top = _f32(float(m.s32(a + 0x640)) - _f32(h * 0.5))
            for j in range(5, N_ACT):
                if j == k:
                    continue
                b = self.act(j)
                if m.u8(b) == 0 or m.u8(b + A_STATUS) & 0xc0:
                    continue
                ob2 = m.u64(b + A_OBJ)
                top2 = _f32(float(m.s32(b + 0x640)) - _f32(m.f32(ob2 + 0xb4) * 0.5))
                cx = _ftoi(_f32(_f32(m.f32(ob + 0xb0) * 0.5) + float(m.s32(a + 0x63c))))
                cx2 = _ftoi(_f32(_f32(m.f32(ob2 + 0xb0) * 0.5) + float(m.s32(b + 0x63c))))
                if (cx < cx2 and _ftoi(top2) < _ftoi(_f32(_f32(h + float(_ftoi(top))) - 1.0)) and
                        _ftoi(top) < _ftoi(_f32(_f32(h + float(_ftoi(top2))) - 1.0))):
                    m.w32(a + 0xa0, 1)
                    break

    def calc_enemy_group(self) -> None:
        m, b = self.mem, self.bc
        self.check_enemy_position()
        for k in range(5):
            m.w32(b + B_GROUPS + 8 * k, -1)
            m.w32(b + B_GROUPS + 8 * k + 4, 0)
        hidden = groups = 0
        for k in range(5, N_ACT):
            a = self.act(k)
            if m.u8(a) == 0 or m.u8(a + A_STATUS) & 0xc0:
                continue
            if m.u8(a + 0xba) & 1:
                hidden += 1
                continue
            ident = m.s32(a + A_ID)
            for g in range(5):
                gid = m.s32(b + B_GROUPS + 8 * g)
                if gid == ident:
                    m.w32(b + B_GROUPS + 8 * g + 4, m.s32(b + B_GROUPS + 8 * g + 4) + 1)
                    break
                if gid == -1:
                    groups += 1
                    m.w32(b + B_GROUPS + 8 * g, ident)
                    m.w32(b + B_GROUPS + 8 * g + 4, m.s32(b + B_GROUPS + 8 * g + 4) + 1)
                    break
        if hidden > 0:
            m.w32(b + B_GROUPS + 8 * groups, 0xdf)
            m.w32(b + B_GROUPS + 8 * groups + 4, hidden)

    def enemy_name(self, ident: int) -> bytes:
        return self.mem.cstr(self.mem.u64(self.ptr(GC_ENEMIES) + _s32(ident) * 0x50))

    def draw_enemy_param_window(self) -> None:
        m, t = self.mem, self.text
        self.calc_enemy_group()
        self.window(0, 0x113, 0xa8, 0x6d, 0xa0)
        t.set_color(-1)
        for k in range(5):
            ident = m.s32(self.bc + B_GROUPS + 8 * k)
            if ident == -1:
                continue
            y = 0x118 + 0x15 * k
            t.draw_string(self.enemy_name(ident), 6, y, 9)
            n = m.s32(self.bc + B_GROUPS + 8 * k + 4)
            if n > 1:
                t.draw_value_string(n, 0xa2, y, 0xc)

    # ------------------------------------------------------------ the skill info ---
    def draw_skill_info_window(self) -> None:
        m, t = self.mem, self.text
        self.window(0, 0x113, 0x280, 0x19, 0xa0)
        t.set_color(-1)
        cur = self.bptr(B_CUR)
        name = desc = None
        if cur != 0:
            t.draw_string(self.member_name(m.s32(cur + 0x10)), 0x1c, 0x11f, 0x11)
            t.draw_string(t.get_system_message(0x15), 0xe2, 0x11f, 0x11)
            t.draw_string(self.num(m.u32(cur + 0x38)), 0x12a, 0x11f, 0x14)
            name, desc = self._skill_texts(cur)
        self.window(0, 300, 0x280, 0x54, 0xa0)
        t.set_color(-1)
        if name is not None:
            t.draw_string(name, 0x1c, 0x134, 9)
        if desc is not None:
            t.draw_string_multi_line(self.g, desc, 0x1c, 0x150, 9, -1)

    def _skill_texts(self, cur: int):
        m, t = self.mem, self.text
        mode = self.b32(B_MENU_MODE)
        item = None                                   # the id GetItemData shows (> 0)
        if (mode - 4) & 0xFFFFFFFF < 2:
            box = m.u64(self.bptr(B_MENUS) + 0x198)
            if box == 0:
                return None, None
            kind = m.s32(box + 8)
            if kind == 4:
                blk = self.bptr(B_LISTS) + 0x5a0
                sel = m.s32(self.bptr(B_LISTS) + 0x698)
                return self._list_texts(blk, sel, True)
            if kind != 6 or m.u32(self.bptr(B_LIST2) + 0xb0) > 2 or self.bptr(B_CUR) == 0:
                return None, None
            item = m.s16(m.u64(cur + 8) + m.u32(self.bptr(B_LIST2) + 0xb0) * 2 + 0x4e)
        else:
            if mode not in (2, 3):
                return None, None
            items = mode == 3
            lists = self.bptr(B_LISTS)
            if lists == 0:
                return self._list_texts(0, -1, items, empty=True)
            blk0 = lists + m.s32(cur + 0x478) * 0x120
            return self._list_texts(blk0 + 0x120, m.s32(blk0 + 0x218), items)
        if item > 0:
            p = self.item_data(item)
            return m.cstr(m.u64(p)), m.cstr(m.u64(p + 8))
        return None, None

    def _list_texts(self, blk: int, sel: int, items: bool, empty: bool = False):
        m, t = self.mem, self.text
        if empty:
            ident, none = 0, True
        elif sel >= 0 and m.u64(blk + 200) != 0:
            none = False
            ident = m.s32(m.u64(blk + 200) + (sel & 0xFFFFFFFF) * 0x18 + 0x10)
        else:
            none, ident = False, 0
        if not items:
            if ident > 0:
                p = self.magic_data(ident)
                t.draw_string(t.get_system_message(0x8c if m.u8(p + 0x18) == 2 else 0x8b), 0x174, 0x11f, 0x11)
                t.draw_string(self.num(m.u8(p + 0x19)), 0x1e6, 0x11f, 0x14)
                return m.cstr(m.u64(p)), m.cstr(m.u64(p + 8))
            return None, None
        if not none and m.u8(blk + 0xb8) != 0 and ident == m.s32(blk + 0xbc):
            return None, t.get_system_message(0x1e7)
        if ident > 0:
            p = self.item_data(ident)
            return m.cstr(m.u64(p)), m.cstr(m.u64(p + 8))
        return None, None

    # ------------------------------------------------------------ the menus ---
    def battle_menu_draw(self) -> None:
        m = self.mem
        mode = self.b32(B_MENU_MODE)
        if mode == 1:
            if self.b32(B_MENU_HIDE) > 0:
                return
            W.draw_widget(self, self.bptr(B_MENUS))
        elif mode in (2, 3):
            self.window(0, 0x38, 0x280, 0xd8, 0xa0)
            W.draw_widget(self, self.bptr(B_MENUS) + m.s32(self.bptr(B_CUR) + 0x478) * 0x50 + 0x50)
        elif mode in (4, 5):
            self.window(0, 0x38, 0x280, 0x29, 0xa0)
            self.window(0, 0x5f, 0x280, 0xad, 0xa0)
            W.draw_widget(self, self.bptr(B_MENUS) + 400)

    def draw_battle_menu_main(self) -> None:
        W.draw_widget(self, self.bptr(B_MENUS))

    def draw_battle_menu_skill(self) -> None:
        self.window(0, 0x38, 0x280, 0xd8, 0xa0)
        W.draw_widget(self, self.bptr(B_MENUS) + self.mem.s32(self.bptr(B_CUR) + 0x478) * 0x50 + 0x50)

    draw_battle_menu_item = draw_battle_menu_skill

    def draw_battle_menu_equip_change(self) -> None:
        self.window(0, 0x38, 0x280, 0x29, 0xa0)
        self.window(0, 0x5f, 0x280, 0xad, 0xa0)
        W.draw_widget(self, self.bptr(B_MENUS) + 400)

    def draw_menu_act_cursor(self) -> None:
        m = self.mem
        cur = self.bptr(B_CUR)
        if self.bu8(B_MENU_OPEN) == 0 or cur == 0:
            return
        ob = m.u64(cur + A_OBJ)
        if m.u8(ob + 0x8e) == 0:
            return
        x, y = self.obj_xy(ob)
        if self.bu32(B_FLAGS) & 4:
            x = _s32(0x1ea - x)
        self.btl_icon_anime(1, self.b32(B_ICON_ANIM), float(x), y, self.bu32(B_FLAGS) >> 2 & 1, 0xa0)

    # ------------------------------------------------------------ the status counters ---
    def status_disp_draw(self) -> None:
        m = self.mem
        self.text.get_color(0x21, 0x21, 0x21, 0xff)
        tex = self.texture(2)
        for k in range(N_ACT):
            a = self.act(k)
            if m.u8(a) == 0 or m.u8(a + A_STATUS) & 0xc0 or (m.u8(a + 0xb9) >> 2) & 1:
                continue
            ob = m.u64(a + A_OBJ)
            if m.u8(ob + 0x8e) == 0:
                continue
            if m.u8(a + 0x505) and m.u8(a + 0x834) and m.s32(a + 0x838) >= 0:
                x = _ftoi(_f32(m.f32(ob + 0xb8) + m.f32(ob + 0xc4)))
                y = _ftoi(_f32(m.f32(ob + 0xbc) + m.f32(ob + 0xc8)))
                self.btl_icon_anime(m.s32(a + 0x838), _s32(self.b32(0) + m.s32(a + 4) * 2), float(x), float(y),
                                    m.u32(ob + 0x40) & 1, 0xff, status=True)
            if tex and m.u8(a + 0xb8) & 1 and m.u8(a + 0x504) == 0:
                half = _f32(m.f32(ob + 0xb0) * 0.5)
                x = _ftoi(_f32(float(_ftoi(m.f32(ob + 0xb8))) - half))
                y = _ftoi(_f32(_f32(m.f32(ob + 0xbc) + m.f32(ob + 0xc8)) + _f32(m.f32(ob + 0xb4) * -0.5)))
                if m.s32(a + 0x14) == 1:
                    y = _s32(y - 0x10)
                    x = _ftoi(_f32(_f32(half + float(x)) - 16.0))
                v = m.s32(a + 0x1f0)
                fl = self.bu32(B_FLAGS)
                flip = fl >> 2 & 1
                if fl & 4:
                    x = _s32(x + 0x10)
                tens = _div(_div(v, 10), 1) % 10 if _div(v, 10) >= 0 else -((-_div(v, 10)) % 10)
                if 0 < tens:
                    self.image_ex(tex, float(x), float(y), 16.0, 16.0, float(tens * 0x10), 0.0, 15.0, 15.0, flip, -1, 9)
                    v = m.s32(a + 0x1f0)
                    fl = self.bu32(B_FLAGS)
                d = -0x10 if fl & 4 else 0x10
                one = v - _div(v, 10) * 10
                self.image_ex(tex, float(_s32(d + x)), float(y), 16.0, 16.0, float(_s32(one * 0x10)), 0.0, 15.0,
                              15.0, flip, -1, 9)

    def image_ex(self, tex: int, *a) -> None:
        """``MtxGraphics3D::DrawImageEx``, recorded."""
        from ffd.menus.draw import _hxf
        self.g._call('DrawImageEx', tex, *[_hxf(float(q)) for q in a[:8]], *[_s32(q) for q in a[8:]])

    # ------------------------------------------------------------ victory and results ---
    def battle_scadule_win_draw(self) -> None:
        m, t = self.mem, self.text
        st = self.b32(B_WIN_STATE)
        if not (st > 1 and self.b32(B_STATUS_ON) != 3 and st != 300):
            return
        x = 0x10c if self.bu32(B_FLAGS) & 4 else 0
        self.window(x, 0x28, 0x174, 0x48, 0xa0)
        y = 0x38 if self.b32(B_WIN_AP) >= 1 else 0x42
        t.set_color(-1)
        t.draw_string(t.get_system_message(0x74), x | 0x10, y, 0x11)
        t.draw_string(self.num(self.bu32(B_WIN_GIL)), x + 0x164, y, 0x14)
        t.draw_string(t.get_system_message(0x56), x | 0x10, y + 0x14, 0x11)
        t.draw_string(self.num(self.bu32(B_WIN_EXP)), x + 0x164, y + 0x14, 0x14)
        if self.b32(B_WIN_AP) > 0:
            t.draw_string(t.get_system_message(0x67), x | 0x10, y + 0x28, 0x11)
            t.draw_string(self.num(self.bu32(B_WIN_AP)), x + 0x164, y + 0x28, 0x14)
        if self.bu32(B_FLAGS) & 4:
            x = 0x10c
        self.window(x, 0x80, 0x174, 0x84, 0xa0)
        t.draw_string(t.get_system_message(0x1e0), x + 0x94, 0x8c, 0x14)
        t.draw_string(t.get_system_message(0x1de), x + 0xf8, 0x8c, 0x14)
        t.draw_string(t.get_system_message(0x1df), x + 0x164, 0x8c, 0x14)
        t.set_color(-1)
        n = self.party_count()
        y = 0xa0
        for k in range(max(n, 0)):
            a = self.act(k)
            if m.u8(a) != 0:
                p = m.u64(a + 8)
                if p == 0:
                    return
                slot = self.mem.u32(self.bc + B_WIN_SLOT)
                m.w64(self.gc + T.GC_MEMBER, p)
                st = self.b32(B_WIN_STATE)
                if st == 4 and k == slot:
                    t.set_color(-0xff01)
                    s = t.get_system_message(0x1e1)
                else:
                    t.set_color(-1)
                    s = T.get_user_member_string(self.game, 0x10)
                t.draw_string(s, x + 0xf8, y, 0x14)
                t.set_color(-1)
                if ((st - 0x69) & 0xFFFFFFFF) < 0xfffffffd or k != slot:
                    t.set_color(-1)
                    t.draw_string(T.get_user_member_string(self.game, 0x23), x + 0x164, y, 0x14)
                    c = -0xff01 if st == 4 and k == slot else -1
                else:
                    c = -0xff01
                    t.set_color(-0xff01)
                    t.draw_string(t.get_system_message(0x1e1), x + 0x164, y, 0x14)
                t.set_color(c)
                t.draw_string(m.cstr(p), x | 0x10, y, 0x11)
                n = self.party_count()
            y += 0x14

    def battle_result_draw(self) -> None:
        m, t = self.mem, self.text
        self.window(0, 0, 0x280, 0x20, 0xa0)
        t.set_color(-1)
        t.draw_string(t.get_system_message(0x108), 0x140, 0x10, 0x12)
        self.window(0x30, 0x35, 0x220, 200, 0xa0)
        for k in range(10):
            ident = self.bu32(B_RESULT_ITEMS + 4 * k)
            cnt = self.bu32(B_RESULT_COUNTS + 4 * k)
            if _s32(ident) > 0 and _s32(cnt) > 0:
                x = 0x158 if k & 1 else 0x48
                if ident < 0x280:
                    p = self.item_data(ident)
                    t.set_color(-1)
                    y = (k >> 1) * 0x27 + 0x48
                    kind = m.u8(p + 0x10)
                    if kind < 0x18:
                        self.draw_icon(kind * 2 + 0x3a, float(x), float(y), 0x11, 0, 0xff, -0x100)
                    t.draw_string(m.cstr(m.u64(p)), x + 0x10, y, 0x11)
                    t.draw_value_string(_s32(cnt), x + 0xe0, y, 0x14)
        fade = self.b32(B_FADE)
        if fade > 0:
            t.set_color(t.get_color(0, 0, 0, fade))
            self.gc_fill_rect(0, 0, 0x280, 0x180)

    # ------------------------------------------------------------ damage numbers ---
    def _effect_play(self, kind: int, a: int) -> int:
        return self.effect_play_fn(0, kind, self.mem.u64(a + A_OBJ), 0, -1, 7, self.mem.s32(a + 0x17c))

    def _efc_flags(self, e: int, a: int) -> None:
        m = self.mem
        if e != 0 and m.u8(a + 0x83c):
            m.w32(e + 0x2c, 1)

    def _clamp_y(self, e: int, ob: int) -> None:
        m = self.mem
        lim = _f32(_f32(_f32(m.f32(ob + 0x68) * -0.5) + 275.0) - 8.0)
        v = max(16.0, m.f32(e + 0x144))
        m.wf32(e + 0x144, min(lim, v))

    def set_image_list(self, ctrl: int, k: int, tex: int) -> None:
        """``MtxAnmCtrl::SetImageList(k, tex)``: mode +0x20 0 — slot *k* of the list +0x28 (count
        +0xb0); 1 — the single slot +0x28 (allocated when NULL: never in a vector)."""
        m = self.mem
        if k < 0:
            return
        mode = m.u8(ctrl + 0x20)
        if mode == 0:
            if k >= m.s32(ctrl + 0xb0) or m.u64(ctrl + 0x28) == 0:
                return
            p = m.u64(ctrl + 0x28) + 8 * k
        elif mode == 1:
            p = m.u64(ctrl + 0x28)
            if p == 0:
                raise RuntimeError('SetImageList: _MALLOC(8) (outside the model)')
        else:
            return
        m.w64(p, tex)

    def play_damage_efc(self, a: int, hp: bool) -> int:
        m = self.mem
        fl = m.u32(a + A_DMG_FLAGS)
        if hp:
            if not fl >> 4 & 1:
                return 0
            base, v_off = 0, A_DMG_HP
        else:
            if not fl >> 5 & 1:
                return 0
            base, v_off = 0x20, A_DMG_MP
        if fl & 0x30 == 0:
            return 0
        v = m.s32(a + v_off)
        e = self._effect_play(3 if self.bu8(B_DIRECT) else 0, a)
        self._efc_flags(e, a)
        ob = m.u64(a + A_OBJ)
        if m.u8(ob + 0x170):
            m.w32(e + 0x2c, m.u32(e + 0x2c) & 0xfffffffe)
        if self.bu32(B_FLAGS) & 4:
            m.w32(e + 0x2c, m.u32(e + 0x2c) | 1)
        elif e == 0:
            return 0
        self._clamp_y(e, ob)
        av = -v if v < 0 else v
        row = base | 0x10 if v >= 1 else base
        digits, p = 1, 1
        if av >= 10:
            q = 10
            while True:
                digits += 1
                q = _s32(q * 10)
                if not q <= av:
                    break
            p = (q & 0xFFFFFFFF) // 10
        n = m.s32(e + 0x54)
        k = 0
        while k < n:
            if m.s16(m.u64(e + 0x58) + 0x10 * k) == 0:
                c = m.u64(m.u64(e + 0x100) + 8 + 0x20 * k)
                m.w8(c + 0x1b, 0)
                if digits < k:
                    self.set_image_list(c, 0, 0)
                else:
                    d = _div(av, p) if p else 0
                    self.set_image_list(c, 0, self.texture(2))
                    m.wf32(c + 0x3c, float(row))
                    m.wf32(c + 0x40, 15.0)
                    m.wf32(c + 0x44, 15.0)
                    m.w8(c + 0x34, 1)
                    p = (p & 0xFFFFFFFF) // 10
                    m.wf32(c + 0x54, float(_s32((n - digits) * 8 - 8)))
                    m.wf32(c + 0x38, float(_s32((d - _div(d, 10) * 10) * 0x10)))
                n = m.s32(e + 0x54)
                m.w8(c + 0x20, 1)
            k += 1
        return e

    def play_miss_efc(self, a: int) -> int:
        m = self.mem
        e = self._effect_play(1, a)
        self._efc_flags(e, a)
        ob = m.u64(a + A_OBJ)
        if m.u8(ob + 0x170):
            m.w32(e + 0x2c, m.u32(e + 0x2c) & 0xfffffffe)
        if self.bu32(B_FLAGS) & 4:
            m.w32(e + 0x2c, m.u32(e + 0x2c) | 1)
        n = m.s32(e + 0x54)
        k = 0
        while k < n:
            if m.s16(m.u64(e + 0x58) + 0x10 * k) == 0:
                c = m.u64(m.u64(e + 0x100) + 8 + 0x20 * k)
                m.w8(c + 0x1b, 0)
                self.set_image_list(c, 0, self.texture(2))
                m.wf32(c + 0x38, 8.0)
                m.wf32(c + 0x40, 56.0)
                m.wf32(c + 0x44, 16.0)
                m.w8(c + 0x34, 1)
                m.w8(c + 0x20, 1)
                n = m.s32(e + 0x54)
                lang = self.gi(GC_LANG)
                row = MISS_ROWS[lang] if 0 <= lang < len(MISS_ROWS) else 0
                m.wf32(c + 0x3c, float(_s32(row * 0x10 + 0xb0)))
            k += 1
        self._clamp_y(e, m.u64(a + A_OBJ))
        return e


#: the bottom message's line array as the model writes it (the original's is a heap pointer:
#: both sides mask the word and compare the lines' text)
BOTTOM_TAG = 0xB0770000_00000000


__all__ = ['BattleText', 'BC', 'BC_SIZE', 'ACT0', 'ACT_SIZE', 'STATUS_ICONS', 'MISS_ROWS', 'BOTTOM_TAG']
