"""Text layout above the font — the ``MtxGraphics3D`` and ``GameClass`` string routines, as
``libjniproxy.so`` runs them.

Reference model, ARM-verified by ``tools/text_oracle.py`` (families ``gfx`` and ``game``;
``docs/formats/text_layout.md``).  The font (:class:`ffd.text.font.MtxFont`) draws a string
at a pixel position in the current GL matrices; these routines decide the position.

**MtxGraphics3D** (the font is +0x4b0, the text colour +0x4ac): ``DrawString(s, x, y,
flags)`` binds the atlas, aligns (bit 1 centre on x by width / 2 rounded toward zero, else
bit 2 right; bit 4 centre on y by half the font's row height, else bit 5 bottom — the row
height is (int)(view_i / ratio / scale)), turns (x, y) into viewport pixels through the
modelview and projection exactly as ``UnProject`` does (y counted from the bottom, then flipped:
(int)vh − y), pushes the matrices, sets an orthographic projection over the viewport pixels
(``Ortho(0, (int)vw, (int)vh, 0, 0, 1024)``) and an identity modelview, draws at the truncated
pixel position and pops.  So text is pixel-aligned whatever the 2D matrices; its glyphs are
the physical-pixel bitmaps (``scale`` = the App's screen ratio).  ``DrawStringR`` is the same
with the wrapped size (``GetStringSizeR``) for the alignment and the wrapping draw.
``DrawNumberString(n, x, y, flags, digits, zero)`` formats "%[0][digits]d".

**GameClass** (colour +0x10, the language +0xc, the graphics +0x172f8): ``DrawString(gfx, s,
x, y, flags)`` ignores *gfx* — it aligns with the global graphics' widths and font size (bit 1
centre by width >> 1, rounded down; bit 4 by font size / 2 toward zero) and calls
``drawString``, which copies the colour into the graphics and draws with flags 9 (no
alignment).  ``DrawFrameString`` draws the 8 one-pixel neighbours in the frame colour with the
font's shadow off, then the string, then turns the shadow on.  ``DrawStringMultiLine`` wraps
(``GetStringSizeR`` twice: the count, then the lines), aligns vertically on the block height
(bit 4: h >> 1 rounded down) and draws line i at y + ((int)font size + 2)·i with flags
(flags & 7) | 8.  ``DrawPlayTime(t)`` is hh:mm right-aligned at x from *t* in seconds (at
most 359 999): "%02d" minutes, the colon (a system string, drawn while the frame counter
+0x17540 has bit 2 or 3 set, or when forced), "%d" hours.
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ffd.effects.keyframe import f32, trunc_i32
from ffd.images.graphics3d import GL_MODULATE, Graphics3D, _div
from ffd.text.font import MtxFont

GL_TEXTURE_2D = 0xde1
PLAY_TIME_MAX = 359999           # 99:59:59
DRAW_FLAGS = 9                   # GameClass::drawString's flags: no alignment bits


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _half0(v: int) -> int:
    """C ``v / 2`` (toward zero): ``cinc lt; asr #1``."""
    return _s32(v + (1 if v < 0 else 0)) >> 1


def _cdiv(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _tdiv(a: int, b: int) -> int:
    """``sdiv``: toward zero, 0 for a zero divisor, INT_MIN / −1 wraps."""
    return 0 if b == 0 else _s32(_cdiv(a, b))


def _hxf(v: float) -> str:
    import struct
    return struct.pack('<f', f32(v)).hex()


# ================================================================== printf ===
_SPEC = re.compile(rb'%(%|(0?)(\d*)([ds]))')


def c_format(fmt: bytes, args: Sequence) -> bytes:
    """The ``printf`` conversions the game's text routines pass to ``__vsprintf_chk``:
    ``%d`` with an optional ``0`` flag and width (``%02d``, ``DrawNumberString``'s ``%0Nd`` /
    ``%Nd``), ``%s`` and ``%%`` — C rules (the sign before zero padding).  Any other
    conversion raises ValueError: no text routine uses one."""
    out = bytearray()
    it = iter(args)
    pos = 0
    for m in _SPEC.finditer(fmt):
        lit = fmt[pos:m.start()]
        if b'%' in lit:
            raise ValueError(f'c_format: unsupported conversion in {fmt!r}')
        out += lit
        pos = m.end()
        if m.group(1) == b'%':
            out += b'%'
            continue
        zero, width, conv = m.group(2), m.group(3), m.group(4)
        v = next(it)
        if conv == b's':
            sign, body = b'', bytes(v)
        else:
            v = _s32(v)
            sign, body = (b'-' if v < 0 else b''), str(abs(v)).encode()
        pad = (int(width) if width else 0) - len(sign) - len(body)
        if zero:
            out += sign + b'0' * pad + body
        else:
            out += b' ' * pad + sign + body
    if b'%' in fmt[pos:]:
        raise ValueError(f'c_format: unsupported conversion in {fmt!r}')
    out += fmt[pos:]
    return bytes(out)


# =========================================================== MtxGraphics3D ===
def _bind_font(g: Graphics3D, font: MtxFont) -> None:
    """``MtxTexture::Bind`` of the atlas, +0x568 = its name, ``SetTextureEnvMode(MODULATE)``."""
    g._call('glBindTexture', GL_TEXTURE_2D, font.tex_name)
    g.bound = font.tex_name
    g.set_texture_env_mode(GL_MODULATE)


def font_row_height(font: MtxFont) -> int:
    """(int)((float)view_i / ratio / scale): the height bits 4 / 5 align on."""
    return trunc_i32(_div(_div(f32(float(font.view_i)), font.ratio), font.scale))


def _screen_draw(g: Graphics3D, x: int, y: int) -> Tuple[int, int]:
    """(x, y) to viewport pixels (``UnProject``, y flipped), then push and set the pixel
    projection; returns the truncated pixel position."""
    sx, sy, _z = g.unproject((f32(float(x)), f32(float(y)), 0.0))
    vh = f32(float(trunc_i32(g.viewport[1])))
    sy = f32(vh - sy)
    g.push_matrix()
    g.set_matrix_mode(1)
    g.load_identity()
    g.ortho(0.0, f32(float(trunc_i32(g.viewport[0]))), vh, 0.0, 0.0, 1024.0)
    g.set_matrix_mode(0)
    g.load_identity()
    return trunc_i32(sx), trunc_i32(sy)


def draw_string(g: Graphics3D, s: bytes, x: int, y: int, flags: int) -> int:
    """``MtxGraphics3D::DrawString(s, x, y, flags)``: the font's return (the width)."""
    font = g.font
    if font is None:
        return 0
    _bind_font(g, font)
    x, y = _s32(x), _s32(y)
    if flags & 2:
        x = _s32(x - _half0(font.get_string_width(s)))
    elif flags & 4:
        x = _s32(x - font.get_string_width(s))
    if flags & 0x10:
        y = _s32(y - _half0(font_row_height(font)))
    elif flags & 0x20:
        y = _s32(y - font_row_height(font))
    px, py = _screen_draw(g, x, y)
    r = font.draw_string(s, px, py, g.colour, True)
    g.set_texture_env_mode(GL_MODULATE)
    g.pop_matrix()
    return r


def draw_string_r(g: Graphics3D, s: Optional[bytes], x: int, y: int, flags: int,
                  max_w: int) -> None:
    """``MtxGraphics3D::DrawStringR(s, x, y, flags, max_w)``: aligned on the wrapped block
    (bit 4: h / 2 toward zero), drawn by ``MtxFont::DrawStringR``."""
    font = g.font
    if font is None:
        return
    _bind_font(g, font)
    w, h, _n, _out = font.get_string_size_r(s, max_w)
    x, y = _s32(x), _s32(y)
    if flags & 2:
        x = _s32(x - _half0(w))
    elif flags & 4:
        x = _s32(x - w)
    if flags & 0x10:
        y = _s32(y - _half0(h))
    elif flags & 0x20:
        y = _s32(y - h)
    px, py = _screen_draw(g, x, y)
    font.draw_string_r(s, px, py, g.colour, True, max_w)
    g.set_texture_env_mode(GL_MODULATE)
    g.pop_matrix()
    g.set_texture_env_mode(GL_MODULATE)


def get_string_width(g: Graphics3D, s: bytes) -> int:
    """``MtxGraphics3D::GetStringWidth``: binds the atlas, then the font's width."""
    font = g.font
    _bind_font(g, font)
    r = font.get_string_width(s)
    g.set_texture_env_mode(GL_MODULATE)
    return r


def get_string_width_r(g: Graphics3D, s: Optional[bytes], max_w: int) -> int:
    """``GetStringWidthR``: the wrapped block's width (no bind)."""
    return g.font.get_string_size_r(s, max_w)[0]


def get_string_height_r(g: Graphics3D, s: Optional[bytes], max_w: int) -> int:
    """``GetStringHeightR``: the wrapped block's height (no bind)."""
    return g.font.get_string_size_r(s, max_w)[1]


def get_font_size(g: Graphics3D) -> int:
    return trunc_i32(g.font.size)


def get_font_view_size(g: Graphics3D) -> int:
    return trunc_i32(g.font.view)


def number_format(digits: int, zero: bool) -> bytes:
    """``DrawNumberString``'s format: "%" + "0" (zero) + digits (if ≥ 1) + "d"."""
    return b'%' + (b'0' if zero else b'') + (str(_s32(digits)).encode() if _s32(digits) >= 1 else b'') + b'd'


def draw_number_string(g: Graphics3D, n: int, x: int, y: int, flags: int, digits: int,
                       zero: int) -> None:
    """``MtxGraphics3D::DrawNumberString(n, x, y, flags, digits, zero)``."""
    draw_string(g, c_format(number_format(digits, bool(zero & 1)), [n]), x, y, flags)


# =============================================================== GameClass ===
class GameText:
    """The ``GameClass`` words the string routines use: the colour (+0x10), the language
    (+0xc), the graphics (+0x172f8), the frame counter (+0x17540, a byte here), the colon of
    the play time (the system string at (+0x4de00)->+0x20)."""

    def __init__(self, g: Graphics3D, colour: int = 0xffffffff, lang: int = 0, blink: int = 0,
                 colon: bytes = b':', sysmes: Optional[Dict[int, bytes]] = None,
                 const: bytes = bytes(0x100), money: int = 0,
                 map_names: Sequence[bytes] = (), scene: int = 0,
                 sin: Optional[Callable[[int], int]] = None):
        self.g = g
        self.colour = colour & 0xFFFFFFFF
        self.lang = lang
        self.blink = blink & 0xff
        self.colon = colon
        self.sysmes = dict(sysmes or {})          # (+0x4de00)[id]: the system strings
        self.const = bytes(const)                 # *(+0x44c90): the constant table
        self.money = money                        # GetMoney
        self.map_names = list(map_names)          # (+0x1a020)[id], the count at +0x1a030
        self.scene = scene                        # +0x19fe0
        self.sin = sin or (lambda v: 0)           # GetSin (a table in the game; injected)

    # ------------------------------------------------------ recorded calls ---
    @staticmethod
    def draw_window(g: Graphics3D, x: int, y: int, w: int, h: int, a: int) -> None:
        """``GameClass::DrawWindow(gfx, x, y, w, h, a)`` — a window image, recorded."""
        g._call('DrawWindow', _s32(x), _s32(y), _s32(w), _s32(h), _s32(a))

    @staticmethod
    def draw_icon(g: Graphics3D, icon: int, x: float, y: float, a: int, b: int, c: int,
                  d: int) -> None:
        """``GameClass::DrawIcon(gfx, icon, x, y, ...)`` — an icon image, recorded."""
        g._call('DrawIcon', icon, _hxf(x), _hxf(y), a, b, c, d)

    # ------------------------------------------------------ lookups ---
    def get_system_message(self, i: int) -> bytes:
        """``GetSystemMessage(i)``: ``StrParseMessageOneLine`` of the system string — the
        same string when it has no ``<`` tag (tags are not modelled)."""
        return self.sysmes.get(i, b'')

    def get_map_name(self, i: int) -> bytes:
        i = _s32(i)
        return self.map_names[i] if 1 <= i < len(self.map_names) else b''

    @staticmethod
    def mes_cut(s: bytes, delim: bytes) -> bytes:
        """``MesCut(s, delim)``: *s* without its *delim* characters (one byte skipped per
        match, whatever the delimiter's length)."""
        out = b''
        while True:
            p = s.find(delim)
            if p < 0:
                return out + s
            out += s[:p]
            s = s[p + 1:]

    def number_string(self, n: int, digits: int, pad: int) -> bytes:
        """``MenuClass::GetNumberString(n, digits, pad)``: the digits as system strings
        0xE6 + d, most significant first, *digits* of them (the higher ones cut off); leading
        zeros only with *pad*, the last digit always; "-" before a negative number."""
        n, digits = _s32(n), _s32(digits)
        out = b'-' if n < 0 else b''
        if digits < 1:
            return out
        p = 1
        for _ in range(digits - 1):
            p = _s32(p * 10)
        started = bool(pad & 1)
        for k in range(digits):
            d = _s32(_tdiv(n, p) - _tdiv(_tdiv(n, p), 10) * 10)
            if d != 0:
                out += self.sysmes.get(0xe6 + d, b'')
                started = True
            elif started or k + 1 == digits:
                out += self.sysmes.get(0xe6, b'')
            if len(out) >= 0x40:
                raise RuntimeError('GetNumberString: __strcat_chk aborts (a 0x40-byte buffer)')
            p = _tdiv(p, 10)
        return out

    # ----------------------------------------------------------- colours ---
    def set_color(self, c: int) -> None:
        """``setColor`` / ``SetColor(gfx, c)``: +0x10 and the graphics' text colour."""
        self.colour = c & 0xFFFFFFFF
        self.g.colour = c & 0xFFFFFFFF

    @staticmethod
    def get_color(r: int, g: int, b: int, a: int) -> int:
        return _s32((r << 24) | ((g << 16) & 0xFFFFFFFF) | ((b << 8) & 0xFFFFFFFF) | (a & 0xFFFFFFFF))

    @staticmethod
    def get_system_color(c: int) -> int:
        return _s32(c)

    def is_small_font_use_language(self) -> int:
        """1 for language types 1 and 2."""
        lang = self.lang & 0xFFFFFFFF
        return 1 if lang < 9 and (6 >> lang) & 1 else 0

    # ----------------------------------------------------------- strings ---
    def string_width(self, s: bytes) -> int:
        """``stringWidth`` / ``GetStringWidth`` (via ``App::stringWidth``)."""
        return get_string_width(self.g, s)

    def draw_string_low(self, s: bytes, x: int, y: int) -> int:
        """``drawString(s, x, y)``: the colour into the graphics, ``DrawString(.., 9)``."""
        self.g.colour = self.colour
        return draw_string(self.g, s, x, y, DRAW_FLAGS)

    def draw_string(self, s: bytes, x: int, y: int, flags: int) -> int:
        """``DrawString([gfx,] s, x, y, flags)`` (the *gfx* argument is not used)."""
        x, y = _s32(x), _s32(y)
        if flags & 2:
            x = _s32(x - (self.string_width(s) >> 1))
        elif flags & 4:
            x = _s32(x - self.string_width(s))
        if flags & 0x10:
            y = _s32(y - _half0(get_font_size(self.g)))
        elif flags & 0x20:
            y = _s32(y - get_font_size(self.g))
        return self.draw_string_low(s, x, y)

    def draw_value_string(self, v: int, x: int, y: int, flags: int) -> int:
        """``DrawValueString(v, x, y, flags)``: "%d" through ``_sprintf``."""
        return self.draw_string(c_format(b'%d', [v]), x, y, flags)

    def draw_frame_string(self, s: bytes, x: int, y: int, flags: int, colour: int,
                          frame: int) -> None:
        """``DrawFrameString(s, x, y, flags, colour, frame)``: the outline, then the string."""
        font = self.g.font
        font.shadow = 0
        self.set_color(frame)
        x, y = _s32(x), _s32(y)
        for dx, dy in ((-1, 1), (-1, 0), (-1, -1), (0, 1), (0, -1), (1, 1), (1, 0), (1, -1)):
            self.draw_string(s, _s32(x + dx), _s32(y + dy), flags)
        self.set_color(colour)
        self.draw_string(s, x, y, flags)
        self.g.font.shadow = 1

    def draw_string_multi_line(self, g: Graphics3D, s: Optional[bytes], x: int, y: int,
                               flags: int, max_w: int) -> None:
        """``DrawStringMultiLine(gfx, s, x, y, flags, max_w)`` (the font is *gfx*'s; the lines
        go through ``DrawString``, so the global graphics)."""
        font = g.font
        if font is None:
            return
        _w, h, n, _ = font.get_string_size_r(s, max_w, True)
        n = n or 0
        if n < 1:
            return
        _w2, _h2, _n2, lines = font.get_string_size_r(s, max_w, True)
        y = _s32(y)
        if flags & 0x10:
            y = _s32(y - (h >> 1))
        elif flags & 0x20:
            y = _s32(y - h)
        fl = (flags & 7) | 8
        for i in range(n):
            step = _s32(trunc_i32(font.size) + 2)
            self.draw_string(lines[i], x, _s32(step * i + y), fl)

    def draw_play_time(self, t: int, x: int, y: int, force: int) -> None:
        """``DrawPlayTime(gfx, t, x, y, force)``: hh:mm right-aligned at x (t in seconds)."""
        t = min(_s32(t), PLAY_TIME_MAX)
        mins = _cdiv(t, 60)
        mm = c_format(b'%02d', [_s32(mins - _cdiv(mins, 60) * 60)])
        x = _s32(x)
        self.draw_string_low(mm, _s32(x - self.string_width(mm)), y)
        x = _s32(x - self.string_width(mm))
        if self.blink & 0xc or force & 1:
            self.draw_string_low(self.colon, _s32(x - self.string_width(self.colon)), y)
        wc = self.string_width(self.colon)
        hh = c_format(b'%d', [_cdiv(t, 3600)])
        self.draw_string_low(hh, _s32(x - _s32(wc + self.string_width(hh))), y)


def calc_str_line_count(font: MtxFont, s: Optional[bytes], max_w: int) -> int:
    """``GameClass::CalcStrLineCount(font, s, max_w)``: the wrapped line count."""
    n = font.get_string_size_r(s, max_w, True)[2]
    return n or 0


def create_str_parse_message(font: MtxFont, s: Optional[bytes], max_w: int) -> List[bytes]:
    """``GameClass::CreateStrParseMessage(font, s, max_w, out)``: the wrapped lines."""
    return font.get_string_size_r(s, max_w, True)[3]


__all__ = ['c_format', 'draw_string', 'draw_string_r', 'get_string_width', 'get_string_width_r',
           'get_string_height_r', 'get_font_size', 'get_font_view_size', 'draw_number_string',
           'number_format', 'font_row_height', 'GameText', 'calc_str_line_count',
           'create_str_parse_message']
