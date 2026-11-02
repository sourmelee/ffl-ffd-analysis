"""FFL Mobile's text — ``class_20``'s string routines (``j`` in the jar), the number and
format helpers, and the window frame, as the DoJa calls they make.

Reference model, verified on the jar under the JVM oracle (``tools/mobile_screen_oracle.py``
part ``text``; ``docs/formats/text_layout.md`` §"Mobile").  The game draws text with DoJa's
``Graphics.drawString`` in one font (``field_1026``: of the four ``Font.getFont`` types the
tallest with a height ≤ 12); the metrics are DoJa's, so the oracle's stand-in font
(:class:`StandInFont`: 12 px high, ascent 10, 6 px for ASCII and half-width katakana, 12 px
otherwise, and its ``getLineBreak``) is part of the check's contract, like the synthetic font of
the Android oracle.

* ``method_987(g, s, x, y, flags)`` — x by the bounding-box width (bit 1 centre, ``w >> 1``;
  else bit 2 right), y + ascent, then bit 4 up by height >> 1 (else bit 5 up by the height);
  ``drawString``;
* ``method_988`` — the lines of :func:`split_lines` (newline, then wrapped at ``field_896``,
  240 — 217 in the name entry), the block height n·12 + 2·(n − 1) aligned on y (bit 4 half,
  bit 5 whole), line i at y + 14·i with flags (flags & 7) | 8;
* ``method_1043`` the width, ``method_1044`` / ``1045`` the line count and lines (an empty
  string has none; text after the last newline is kept with its newline when it is the only
  line), ``method_1046`` the newline cut (Android's ``MesCut``);
* ``class_5.method_150(n, digits, pad)`` — Android's ``GetNumberString``: the system strings
  230 + d, the top digits cut off, the sign "‐" (U+2010);
* ``method_1145`` (``method_1146`` / ``1147``) — the game's own ``printf``: ``%[-][0][w]``
  ``d`` / ``u`` / ``s`` (``w``, ``D``, ``W``, ``U``, ``S`` alike), the sign put **after** the
  zero padding ("00-5");
* ``method_989(g, x, y, w, h)`` — the window: eight bands from (56, 56, 160) to (16, 16, 88),
  three border lines (180, 248, 120 grey), the four 4 × 4 corners of ``icon_all`` (palette
  slot 0) at (0..4, 40..44).
"""

from __future__ import annotations

from typing import List, Optional, Sequence

from ffd.mobile.draw_queue import Recorder, argb, set_color_of

WRAP_W = 240                    # class_20.field_896
BORDER = (argb(180, 180, 180, 255), argb(248, 248, 248, 255), argb(120, 120, 120, 255))  # field_877
HYPHEN = '‐'


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _jdiv(a: int, b: int) -> int:
    """Java ``/`` on ints (toward zero; ``ArithmeticException`` on 0)."""
    if b == 0:
        from ffd.mobile.field_screen import JavaArithmetic
        raise JavaArithmetic('/ by zero')
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b >= 0) else -q)


def _jrem(a: int, b: int) -> int:
    return _s32(a - _jdiv(a, b) * b)


class StandInFont:
    """The JVM oracle's DoJa ``Font`` (``tools/jvm_oracle/src/com/nttdocomo/ui/Font.java``)."""

    height, ascent, descent = 12, 10, 2

    @staticmethod
    def char_width(c: str) -> int:
        o = ord(c)
        return 6 if o < 0x80 or 0xff61 <= o <= 0xff9f else 12

    def bbox_width(self, s: str) -> int:
        return sum(self.char_width(c) for c in s)

    def line_break(self, s: str, off: int, n: int, width: int) -> int:
        """The index of the first character that does not fit in *width* (at least one on)."""
        w, i, end = 0, off, off + n
        while i < end:
            cw = self.char_width(s[i])
            if w + cw > width:
                break
            w += cw
            i += 1
        if i == off and i < end:
            i += 1
        return i


FONT = StandInFont()


# ------------------------------------------------------------------- strings ---
def string_width(s: str, font=FONT) -> int:
    """``method_1043``."""
    return font.bbox_width(s)


def count_lines(s: str, delim: str = '\n', width: int = WRAP_W, font=FONT) -> int:
    """``method_1044(s, delim)``: the lines after splitting at *delim* and wrapping."""
    n = pos = 0
    while pos < len(s):
        end = s.find(delim, pos)
        if end == -1:
            end = len(s)
        while True:
            pos = font.line_break(s, pos, end - pos, width)
            if pos >= end:
                break
            n += 1
        n += 1
        pos = end + len(delim)
    return n


def split_lines(s: str, delim: str = '\n', width: int = WRAP_W, font=FONT) -> List[str]:
    """``method_1045(s, delim)``."""
    n = count_lines(s, delim, width, font)
    if n == 1:
        return [s]
    out: List[Optional[str]] = [None] * n
    pos = 0
    i = 0
    while i < n:
        end = s.find(delim, pos)
        if end == -1:
            end = len(s)
        while True:
            br = font.line_break(s, pos, end - pos, width)
            if br >= end:
                break
            out[i] = s[pos:br]
            i += 1
            pos = br
        out[i] = s[pos:end]
        pos = end + len(delim)
        i += 1
    return out


def message_line_count(s: str) -> int:
    """``method_1048`` / ``1049``: the newlines + 1 — but **1 for a string that ends with a
    newline** (the loop runs out before it returns the count)."""
    n, i = 1, 0
    while i < len(s):
        i = s.find('\n', i)
        if i == -1:
            return n
        n += 1
        i += 1
    return 1


def message_lines(s: str) -> List[str]:
    """``method_1051(s, out)``: the first ``message_line_count(s)`` newline-separated lines
    (tags expanded in the game; none here)."""
    out = []
    pos = 0
    for _ in range(message_line_count(s)):
        end = s.find('\n', pos)
        end = len(s) if end == -1 else end
        out.append(s[pos:end])
        nxt = s.find('\n', pos)
        pos = (len(s) if nxt == -1 else nxt) + 1
    return out


def mes_cut(s: str, delim: str) -> str:
    """``method_1046(s, delim)``: *s* without the delimiters (one character skipped each)."""
    out = ''
    while True:
        p = s.find(delim)
        if p < 0:
            return out + s
        out += s[:p]
        s = s[p + 1:]


def number_string(n: int, digits: int, pad: bool, sysmes: Sequence[str]) -> str:
    """``class_5.method_150(n, digits, pad)`` with the system strings *sysmes*
    (``field_1040``: digit d is entry 230 + d)."""
    n = _s32(n)
    out = HYPHEN if n < 0 else ''
    if digits > 0:
        p = 1
        for _ in range(1, digits):
            p = _s32(p * 10)
        for k in range(digits):
            d = _jrem(_jdiv(n, p), 10)
            if d == 0:
                if pad or k + 1 == digits:
                    out += sysmes[230]
            else:
                out += sysmes[d + 230]
                pad = True
            p = _jdiv(p, 10)
    return out


def jformat(fmt: str, ints: Sequence[int] = (), strs: Sequence[str] = ()) -> str:
    """``method_1145``: the game's ``printf`` (``method_1146(fmt, i)`` / ``1147(fmt, s, t)``)."""
    ints = [_s32(v) for v in ints]
    out: List[str] = []
    ii = si = 0
    i = 0
    while i < len(fmt):
        c = fmt[i]
        if c != '%':
            out.append(c)
            i += 1
            continue
        i += 1
        c = fmt[i]
        piece = ''
        left = zero = False
        if c == '-':
            left = True
            i += 1
            c = fmt[i]
        if c == '0':
            zero = True
            i += 1
            c = fmt[i]
        width = 0
        if '0' <= c <= '9':
            while '0' <= fmt[i] <= '9':
                width = _s32(width * 10 + ord(fmt[i]) - 48)
                i += 1
        c = fmt[i]
        conv = True
        if c in 'DWdw':
            v = ints[ii]
            if v < 0:
                v = _s32(-v)
                ints[ii] = v
                piece = '-'
            piece += str(v)
            ii += 1
        elif c in 'Uu':
            piece = str(ints[ii])
            ii += 1
        elif c in 'Ss':
            piece = strs[si]
            si += 1
        else:
            out.append(c)
            conv = False
        if conv:
            width -= len(piece)
            fill = '0' if zero else ' '
            if not left and width > 0:
                out.append(fill * width)
            out.append(piece)
            if left and width > 0:
                out.append(fill * width)
        i += 1
    return ''.join(out)


# ------------------------------------------------------------------- drawing ---
def set_colour(rec: Recorder, target: str, colour: int) -> None:
    """``method_986(g, argb)``."""
    rec.add(target, 'setColor', set_color_of(colour))


def draw_string(rec: Recorder, target: str, s: str, x: int, y: int, flags: int, font=FONT) -> None:
    """``method_987(g, s, x, y, flags)``."""
    if flags & 2:
        x = _s32(x - (font.bbox_width(s) >> 1))
    elif flags & 4:
        x = _s32(x - font.bbox_width(s))
    y = _s32(y + font.ascent)
    if flags & 16:
        y = _s32(y - (font.height >> 1))
    elif flags & 32:
        y = _s32(y - font.height)
    rec.add(target, 'drawString', s, x, y)


def draw_string_lines(rec: Recorder, target: str, s: str, x: int, y: int, flags: int,
                      width: int = WRAP_W, font=FONT) -> None:
    """``method_988(g, s, x, y, flags)``."""
    lines = split_lines(s, '\n', width, font)
    n = len(lines)
    fl = flags & 7 | 8
    if flags & 48:
        h = _s32(n * 12 + ((n - 1) << 1))
        if flags & 16:
            y = _s32(y - (h >> 1))
        elif flags & 32:
            y = _s32(y - h)
    for i, ln in enumerate(lines):
        draw_string(rec, target, ln, x, _s32(y + i * 14), fl, font)


def draw_window(rec: Recorder, target: str, x: int, y: int, w: int, h: int) -> None:
    """``method_989(g, x, y, w, h)``: nothing unless w and h are positive."""
    if w <= 0 or h <= 0:
        return
    for k in range(8):
        set_colour(rec, target, argb(56 - _jdiv(k * 40, 7), 56 - _jdiv(k * 40, 7), 160 - _jdiv(k * 72, 7), 255))
        rec.add(target, 'fillRect', _s32(x + 3), _s32(y + 3 + _jdiv(_s32((h - 6) * k), 8)), _s32(w - 6),
                _jdiv(_s32(h - 6 + 7), 8))
    for k in range(3):
        set_colour(rec, target, BORDER[k])
        rec.add(target, 'drawLine', _s32(x + 3), _s32(y + k), _s32(x + w - 3), _s32(y + k))
        rec.add(target, 'drawLine', _s32(x + 3), _s32(y + h - 3 + k), _s32(x + w - 3), _s32(y + h - 3 + k))
        rec.add(target, 'drawLine', _s32(x + k), _s32(y + 3), _s32(x + k), _s32(y + h - 3))
        rec.add(target, 'drawLine', _s32(x + w - 3 + k), _s32(y + 3), _s32(x + w - 3 + k), _s32(y + h - 3))
    rec.draw_image(target, 'slot0', x, y, 0, 40, 4, 4)
    rec.draw_image(target, 'slot0', _s32(x + w - 4), y, 4, 40, 4, 4)
    rec.draw_image(target, 'slot0', x, _s32(y + h - 4), 0, 44, 4, 4)
    rec.draw_image(target, 'slot0', _s32(x + w - 4), _s32(y + h - 4), 4, 44, 4, 4)


__all__ = ['StandInFont', 'FONT', 'WRAP_W', 'string_width', 'count_lines', 'split_lines', 'mes_cut',
           'message_line_count', 'message_lines',
           'number_string', 'jformat', 'set_colour', 'draw_string', 'draw_string_lines', 'draw_window']
