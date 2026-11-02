"""FFD Android menu drawing, shared layer: the ``layout.dat`` engine (``GameClass::DrawLayoutData``
and its helpers), the GameClass text state on the image, and the recorded sprite / image calls.

* :class:`MenuText` — the ``GameClass`` string routines of :mod:`ffd.text.layout` with their
  state on the image: the colour +0x10, the language +0xc, the frame counter +0x17540, the
  system strings (+0x4de00) — a system string drawn through ``GetSystemMessage`` has its tags
  expanded (:mod:`ffd.text.tokens`).
* Recorded calls (``gl``): ``['DrawWindow', x, y, w, h, a]``, ``['DrawUVData', data, textures,
  id, x, y, z (float bits), a, b, c]`` (``MtxAnmData::DrawUVData``: cursors, status and item
  icons), ``['DrawImage', texture, x, y, w, h, u, v, tw, th (float bits), a, b]``
  (``MtxGraphics3D::DrawImage``) and ``['MtxAnmCtrl::Draw', ctrl]`` (its +0x48 / +0x4c written
  first).  ``MtxTextureManager::Get(i)`` (GameClass +0x173f8: +0 the array, 0x78 per texture,
  +8 the count) stores the manager in the texture's +0x70.
* ``DrawLayoutData(gfx, rec, ox, oy)`` — record *rec* of ``layout.dat`` (``*(GameClass +
  0x4de60)``: BE u16 count, 14-byte records) at its position plus (ox, oy), anchored by its
  flags; kinds 1–13 (``docs/formats/menu_text.md``).
"""

from __future__ import annotations

import struct
from typing import List, Optional

from ..effects.keyframe import f32
from ..images.graphics3d import Graphics3D
from ..text import layout as L
from ..text import tokens as T
from .mem import GC_BASE, Mem

GC_COLOUR, GC_LANG, GC_FRAME = 0x10, 0xc, 0x17540
GC_GFX = 0x172f8
GC_TEXMAN = 0x173f8                  # MtxTextureManager: +0 MtxTexture[0x78], +8 count
GC_ANMDATA, GC_ANMCTRL = 0x4de58, 0x4de50   # the system sprite data; its controller (+0x28 textures)
GC_LAYOUT = 0x4de60
GC_COUNTERS, GC_COUNTERS2 = 0x34768, 0x3479c
TEX_SIZE = 0x78
#: ``GameClass::icontbl``: item type → icon (type 0x19: none)
ICONTBL = (58, 60, 62, 64, 66, 68, 70, 72, 74, 76, 78, 80, 82, 84, 86, 88, 90, 92, 94, 96, 98, 100,
           102, 104, 110, 0)
NO_ICON_TYPE = 0x19
#: kind 13: (u, v, w, h) of texture 1 (ELF 0x319bfc)
FIXED_RECTS = ((136, 48, 29, 8), (168, 48, 23, 8), (128, 0, 8, 8), (160, 40, 29, 8))
STATUS_ICONS = range(0x3c, 0x68, 2)  # kind 10: one per bit 0..21


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _hxf(v: float) -> str:
    return struct.pack('<f', f32(v)).hex()


def to_rgba(word: int) -> int:
    """``color4b::ToRGBA``: the bytes r, g, b, a (a little-endian word) as 0xRRGGBBAA."""
    return int.from_bytes((word & 0xFFFFFFFF).to_bytes(4, 'little'), 'big')


# ------------------------------------------------------------------ the text state ---
class _SysmesView:
    """``(+0x4de00)[i]`` as raw bytes (``MenuClass::GetNumberString`` reads them unexpanded)."""

    def __init__(self, game: T.Game):
        self.game = game

    def get(self, i: int, default: bytes = b'') -> bytes:
        a = self.game.sysmes(i)
        return default if a == 0 else self.game.mem.cstr(a)


class MenuText(L.GameText):
    """:class:`ffd.text.layout.GameText` with its words on the GameClass image."""

    def __init__(self, game: T.Game, g: Graphics3D):
        self.game = game
        self.g = g
        self.sysmes = _SysmesView(game)
        self.const = bytes(0x100)
        self.money = 0
        self.map_names = []
        self.scene = 0
        self.sin = lambda v: 0

    @property
    def mem(self) -> Mem:
        return self.game.mem

    @property
    def colour(self) -> int:
        return self.mem.u32(self.game.gc + GC_COLOUR)

    @colour.setter
    def colour(self, v: int) -> None:
        self.mem.w32(self.game.gc + GC_COLOUR, v)

    @property
    def lang(self) -> int:
        return self.mem.s32(self.game.gc + GC_LANG)

    @lang.setter
    def lang(self, v: int) -> None:
        self.mem.w32(self.game.gc + GC_LANG, v)

    @property
    def blink(self) -> int:
        return self.mem.u32(self.game.gc + GC_FRAME)

    @blink.setter
    def blink(self, v: int) -> None:
        self.mem.w32(self.game.gc + GC_FRAME, v)

    @property
    def colon(self) -> bytes:
        return self.sysmes.get(4)

    @colon.setter
    def colon(self, v) -> None:
        pass

    def get_system_message(self, i: int) -> bytes:
        return T.get_system_message(self.game, i)

    # the routines that format through GameClass::_sprintf (its buffer is in the image)
    def draw_value_string(self, v: int, x: int, y: int, flags: int) -> int:
        """``DrawValueString(v, x, y, flags)``: ``_sprintf("%d")``, ``DrawString``."""
        return self.draw_string(self.game.sprintf(b'%d', [v]), x, y, flags)

    def draw_play_time(self, t: int, x: int, y: int, force: int) -> None:
        """``DrawPlayTime``: the minutes through a stack buffer, the hours through
        ``_sprintf``."""
        t = min(_s32(t), L.PLAY_TIME_MAX)
        mins = L._cdiv(t, 60)
        mm = L.c_format(b'%02d', [_s32(mins - L._cdiv(mins, 60) * 60)])
        x = _s32(x)
        self.draw_string_low(mm, _s32(x - self.string_width(mm)), y)
        x = _s32(x - self.string_width(mm))
        colon = self.colon
        if self.blink & 0xc or force & 1:
            self.draw_string_low(colon, _s32(x - self.string_width(colon)), y)
        wc = self.string_width(colon)
        hh = self.game.sprintf(b'%d', [L._cdiv(t, 3600)])
        self.draw_string_low(hh, _s32(x - _s32(wc + self.string_width(hh))), y)


class Menu:
    """One menu frame's context: the game image, the global graphics, the text state."""

    def __init__(self, game: T.Game, g: Graphics3D):
        self.game, self.g = game, g
        self.text = MenuText(game, g)

    @property
    def mem(self) -> Mem:
        return self.game.mem

    @property
    def gc(self) -> int:
        return self.game.gc

    def ptr(self, off: int) -> int:
        return self.mem.u64(self.gc + off)

    # ------------------------------------------------------------ recorded ---
    def uvdata(self, data: int, textures: int, ident: int, x: float, y: float, z: float = 0.0,
               a: int = 9, b: int = 0, c: int = -1) -> None:
        self.g._call('DrawUVData', data, textures, _s32(ident), _hxf(x), _hxf(y), _hxf(z), _s32(a),
                     _s32(b), _s32(c))

    def sys_uvdata(self, ident: int, x: int, y: int) -> None:
        """A sprite of the system sprite data (+0x4de58) with its controller's textures."""
        self.uvdata(self.ptr(GC_ANMDATA), self.mem.u64(self.ptr(GC_ANMCTRL) + 0x28), ident,
                    float(_s32(x)), float(_s32(y)))

    def image(self, tex: int, x, y, w, h, u, v, tw, th, a: int, b: int) -> None:
        self.g._call('DrawImage', tex, *[_hxf(float(q)) for q in (x, y, w, h, u, v, tw, th)], _s32(a),
                     _s32(b))

    def anm_draw(self, ctrl: int) -> None:
        self.g._call('MtxAnmCtrl::Draw', ctrl)

    def texture(self, i: int) -> int:
        """``MtxTextureManager::Get(i)`` of the manager at GameClass +0x173f8."""
        man = self.gc + GC_TEXMAN
        if i < 0 or i >= self.mem.s32(man + 8):
            return 0
        t = self.mem.u64(man) + (i & 0xFFFFFFFF) * TEX_SIZE
        self.mem.w64(t + 0x70, man)
        return t

    # ------------------------------------------------------------ layout ---
    def layout(self) -> int:
        return self.ptr(GC_LAYOUT)

    def layout_count(self) -> int:
        p = self.layout()
        return self.mem.u8(p) << 8 | self.mem.u8(p + 1)

    def get_layout_data_param(self, rec: int, k: int) -> int:
        """``GetLayoutDataParam(rec, k)``: field *k* of record *rec* (0 kind, 1 parameter, 2 x,
        3 y, 4 u, 5 v, 6 w, 7 h, 8 flags; 16-bit fields sign-extended), −1 out of range."""
        if rec < 0 or rec >= self.layout_count() or not 0 <= k < 9:
            return -1
        a = self.layout() + 2 + rec * 14
        m = self.mem
        if k in (0, 4, 5, 8):
            return m.u8(a + {0: 0, 4: 7, 5: 8, 8: 13}[k])
        o = {1: 1, 2: 3, 3: 5, 6: 9, 7: 11}[k]
        v = m.u8(a + o) << 8 | m.u8(a + o + 1)
        return v - 0x10000 if v & 0x8000 else v

    def get_layout_param(self, rec: int) -> List[int]:
        """``GetLayoutParam(rec)``: the record as 9 ints (kind, parameter, x, y, u, v, w, h,
        flags; zeros out of range)."""
        if rec < 0 or rec >= self.layout_count():
            return [0] * 9
        return [self.get_layout_data_param(rec, k) for k in range(9)]

    def draw_layout_cursor(self, kind: int, x: int, y: int) -> None:
        """``DrawLayoutCursor(gfx, kind, x, y)``: kind 0 the bobbing hand (x + 3 − frame%16 / 4),
        1..4 the blinking corners (sprites 6 / 4 / 8 / 10, +1 on frame bit 3)."""
        if not 0 <= kind <= 4:
            return
        frame = self.mem.u32(self.gc + GC_FRAME)
        blink = frame >> 3 & 1
        if kind == 0:
            c = _s32(frame)
            c = c - int(c / 16) * 16 if c < 0 else c % 16
            q = int(c / 4)
            x = _s32(x + ((3 - q) & 0xff))
            ident = 0
        else:
            ident = blink | (6, 4, 8, 10)[kind - 1]
        self.sys_uvdata(ident, x, y)

    def draw_layout_data(self, rec: int, ox: int, oy: int) -> None:
        """``DrawLayoutData(gfx, rec, ox, oy)``."""
        m, gc = self.mem, self.gc
        if rec < 0 or rec >= self.layout_count():
            return
        a = self.layout() + 2 + rec * 14
        flags = m.u8(a + 13)
        w = m.u8(a + 9) << 8 | m.u8(a + 10)
        h = _be16s(m, a + 11)
        x = _s32((m.u8(a + 3) << 8 | m.u8(a + 4)) + ox)
        if flags & 7 == 4:
            x = _s32(w + x)
        elif flags & 7 == 2:
            x = _s32(x + (w >> 1))
        y = _s32(m.u8(a + 6) + oy + m.s8(a + 5) * 0x100)
        if flags & 0x38 == 0x20:
            y = _s32(h + y)
        elif flags & 0x38 == 0x10:
            y = _s32(y + int(h / 2))
        kind = m.u8(a)
        if not 1 <= kind <= 13:
            return
        tf = flags & 0x3f
        param = _be16s(m, a + 1)
        text = self.text

        def draw_text(s: Optional[bytes]):
            if not flags & 0x40:
                text.draw_string(s, x, y, tf)
            else:
                text.draw_string_multi_line(self.g, s, x, y, tf, w)
        if kind == 1:
            draw_text(m.cstr(m.u64(self.ptr(T.GC_SYSMES) + _s32(param * 8))))
        elif kind == 2:
            t = self.texture(param)
            self.image(t, x, y, w, h, m.u8(a + 7), m.u8(a + 8), w, h, 0, 0xff)
        elif kind == 3:
            text.draw_window(self.g, x, y, w, h, 0xff)
        elif kind == 4:
            s = m.u64(gc + _s32(param * 8) + T.GC_STRS)
            if s:
                draw_text(m.cstr(s))
        elif kind == 5:
            draw_text(T.get_user_member_string(self.game, param))
        elif kind == 6:
            c = m.u64(gc + _s32(param * 8) + T.GC_ANIMS)
            if c:
                m.wf32(c + 0x48, float(x))
                m.wf32(c + 0x4c, float(y))
                self.anm_draw(c)
        elif kind == 7:
            text.draw_play_time(m.s32(gc + _s32(param * 4) + T.GC_INTS), x, y, 0 if flags & 0x80 else 1)
        elif kind == 8:
            s = self.game.sprintf(b'%d', [m.s32(gc + _s32(param * 4) + T.GC_INTS)])
            text.draw_string(s, x, y, tf)
        elif kind == 9:
            self.draw_layout_cursor(param, x, y)
        elif kind == 10:
            bits = m.u32(gc + _s32(param * 4) + T.GC_INTS)
            for k, ident in enumerate(STATUS_ICONS):
                if bits >> k & 1:
                    self.sys_uvdata(ident, x, y)
                    x = _s32(x + 0x10)
        elif kind == 11:
            u = m.s32(gc + _s32(param * 4) + T.GC_INTS)
            if u > 0:
                if u >= T.ITEM_COUNT:
                    raise MemoryError('GetItemData Err! IndexOver (a NULL item)')
                item = gc + u * T.ITEM_SIZE + T.GC_ITEMS
                typ = m.u8(item + 0x10)
                if typ != NO_ICON_TYPE:
                    self.sys_uvdata(ICONTBL[typ], x, y)
                fs = L.get_font_size(self.g)
                text.draw_string_low(m.cstr(m.u64(item)), _s32(x + 0x18), _s32(y - int(fs / 2) + 8))
        elif kind == 12:
            base = gc + (GC_COUNTERS2 if param > 0xc else GC_COUNTERS)
            k = param - int(param / 13) * 13
            s = self.game.sprintf(b'%d', [m.s32(base + k * 4)])
            draw_text(s)
        elif kind == 13:
            t = self.texture(1)
            u, v, rw, rh = FIXED_RECTS[param]
            self.image(t, x, y, rw, rh, u, v, rw, rh, 0, 0xff)

    def draw_layout_data_list(self, first: int, last: int, ox: int, oy: int) -> None:
        """``DrawLayoutDataList(first, last, ox, oy)``: records first..last inclusive."""
        while first <= last:
            self.draw_layout_data(first, ox, oy)
            first += 1

    def draw_menu_bg(self) -> None:
        """``DrawMenuBG(gfx)``: two 320 × 384 gradients, left and right."""
        c1, c2, c3 = to_rgba(0xff382018), to_rgba(0xff9c5c50), to_rgba(0xff382018)
        self.g.fill_rect_c(0, 0, 0x140, 0x180, c1, c2, c1, c2)
        self.g.fill_rect_c(0x140, 0, 0x140, 0x180, c2, c3, c2, c3)


def _be16s(m: Mem, a: int) -> int:
    v = m.u8(a) << 8 | m.u8(a + 1)
    return v - 0x10000 if v & 0x8000 else v


__all__ = ['Menu', 'MenuText', 'to_rgba', 'ICONTBL', 'FIXED_RECTS']
