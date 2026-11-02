"""FFL Mobile's field text — the text pieces of ``i.method_197`` (decompile ``class_10``): the
play-time box, the map name, the message window and its speaker, the choice box, the five
scrolling text boxes and the money box, as draw-queue entries; and ``method_310``, which cuts a
new message into its lines (Android's ``SetMessage``).

Reference model, verified on the jar under the JVM oracle (``tools/mobile_screen_oracle.py``
part ``fieldtext``; ``docs/formats/text_layout.md`` §"Mobile field text").  Everything is
queued (:class:`ffd.mobile.draw_queue.DrawQueue`; text kind 7 at flags 9 unless noted, windows
kind 9, clips kind 8, the wait icon and the choice hand regions of palette slot 0) and drawn by
the replay through :mod:`ffd.mobile.text_layout`.

The state (``class_10`` statics): ``field_277`` the play-time box (bit 1 on, bit 0 white /
blinking label, bit 3 the animation ``field_279``), ``field_278`` the time in 1/15 s,
``field_319`` the blink counter; ``field_291`` / ``field_292`` the map name; ``field_283`` the
message — [0] state (1 typing, 2 scrolling a page off, 3 waiting), [3] bit 3 the choice box,
[4] alignment (bits 1 / 2 centre / right, bits 5 / 6 centre / bottom), [5] page, [6] lines
shown, [7] characters typed, [8] counter, [10] position (1 bottom, y 264; else top), [11] lines
— its lines ``field_284`` and speaker ``field_285``; ``field_288`` / ``field_289`` /
``field_286`` the choice box; ``field_294`` / ``field_295`` the text boxes; ``field_290`` the
money box.  ``field_437`` is the field constant table ([99..102] the play-time colour and blink
mask, [106] the wait icon's blink mask, [108] the scroll divisor, [111] lines per page).
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from ffd.mobile import text_layout as T
from ffd.mobile.draw_queue import DrawQueue, argb

FONT_H = 12                     # class_0.method_11: the queue font's height
_jdiv, _jrem, _s32 = T._jdiv, T._jrem, T._s32


class MobileFieldText:
    """The ``class_10`` text state and the system strings (``field_1040``, tags expanded)."""

    def __init__(self, *, const: bytes, sysmes, money: int = 0,
                 timer=(0, 0, 0, 0), map_name: Optional[str] = None,
                 msg: Optional[Sequence[int]] = None, lines: Sequence[str] = (), name: str = '',
                 choice=(0, 0, 0, 0, 0, 0), choice_ids: Sequence[int] = (),
                 choice_texts: Sequence[str] = (), boxes: Sequence[Sequence[int]] = (),
                 box_lines: Sequence[Sequence[str]] = (), money_on: bool = False,
                 sin: Optional[Callable[[int], int]] = None):
        self.const = bytes(const)
        self.sysmes = dict(sysmes) if isinstance(sysmes, dict) else list(sysmes)   # j.field_1040
        self.money = money
        self.flags277, self.time, self.anim, self.blink = timer        # 277, 278, 279, 319
        self.map_name = map_name                                       # 291 (None: off) / 292
        self.msg = list(msg) if msg is not None else [0] * 12          # 283
        self.lines, self.name = list(lines), name                      # 284 / 285
        self.choice = list(choice)                                     # 288
        self.choice_ids = list(choice_ids)                             # 289[i][0]
        self.choice_texts = list(choice_texts)                         # 286
        self.boxes = [list(b) for b in boxes]                          # 294
        self.box_lines = [list(b) for b in box_lines]                  # 295
        self.money_on = money_on                                       # 290
        if sin is None:
            from ffd.mobile.field_screen import sine as sin
        self.sin = sin                                                 # j.method_1012

    def _c(self, i: int) -> int:
        return self.const[i] if i < len(self.const) else 0

    # -------------------------------------------------------------- message setup ---
    def set_message(self, text: str, name: str, pos: int, auto: int, style: int, align: int,
                    flags: int, paged: bool, cont: bool) -> None:
        """``method_310`` (Android's ``SetMessage``): *text* (``method_303``: the event's
        string or a system string) cut at its newlines — no wrapping — and *name* the speaker;
        *cont* keeps the current page above the new lines, which are shifted down a page **in
        place, front to back** (a continued message longer than a page repeats its first
        lines), state 2; else state 1 — 3 (the page at once) when const[109] is 0."""
        m, c = self.msg, self._c
        per = c(111)
        old = self.lines
        start = _s32(m[5] * per)
        rest = _s32(m[11] - start)
        for k in range(12):                           # method_297
            m[k] = 0
        m[3] |= 6
        n = T.message_line_count(text)
        total = n + (per if cont else 0)
        self.name = name
        lines: List[Optional[str]] = [None] * total
        lines[:n] = T.message_lines(text)
        if cont:
            for i in range(n):
                lines[per + i] = lines[i]
            for i in range(per):
                if i < rest:
                    if old is None:
                        from ffd.mobile.field_screen import JavaNull
                        raise JavaNull('field_284 is null')
                    lines[i] = old[start + i]
                else:
                    lines[i] = ''
            m[0], m[6] = 2, per
        else:
            m[0], m[6], m[7] = 1, 0, 0
            if m[2] == c(109):
                m[0] = 3
                m[6] = per if per < total else total
        self.lines = lines
        m[1] = m[0]
        m[2] = c(109) if paged else style
        m[4], m[5], m[8], m[9], m[10], m[11], m[3] = align, 0, 0, auto, pos, total, flags

    # -------------------------------------------------------------- play time ---
    def draw_timer(self, q: DrawQueue) -> None:
        """The play-time box (``field_277`` bit 1): mm:ss in a 62 × 14 box at (178, 306), the
        animation (bit 3, ``field_279``: 0..4 opening, 5..9 flashing, 10..14 moving down)."""
        f = self.flags277
        if not f & 2:
            return
        x, y, w = 178, 306, 62
        text = -1
        bg = argb(0, 0, 0, 128)
        if not f & 1:
            text = argb(self._c(99), self._c(100), self._c(101), 255)
        a = self.anim
        if f & 8:
            if 0 <= a < 5:
                w = _jdiv(62 * a, 5)
                x = _jdiv(240 - w, 2)
                y = 153
            elif 5 <= a < 10:
                k = a - 5
                x, y = 89, 153
                v = _jdiv(k * 255, 5)
                text = argb(v, v, v, 255)
                s = _s32(self.sin(_jdiv(k << 7, 5)) * 255) >> 8
                bg = argb(s, s, s, 128)
            else:
                if 10 <= a < 15:
                    k = a - 10
                    x = 89 + _jdiv(k * 89, 5)
                    y = 153 + _jdiv(k * 153, 5)
                text = -1
        q.fill(x, y, w, 14, 6, bg)
        if a >= 5:
            show = True
            if f & 1:
                show = (self.blink & self._c(102)) != 0
            if show:
                q.text(self.sysmes[5], x + 1 + 24, y + 1, 6, text)
            t = self.time
            q.text(T.number_string(_jdiv(_jdiv(t, 15), 60), 2, True, self.sysmes), x + 1, y + 1, 6, text)
            q.text(T.number_string(_jrem(_jdiv(t, 15), 60), 2, True, self.sysmes), x + 1 + 36, y + 1, 6, text)

    # -------------------------------------------------------------- map name ---
    def draw_map_name(self, q: DrawQueue) -> None:
        """``field_291``: a 224 × 28 window at (8, 4), the name (newlines cut) centred at
        (120, 12) (flags 10)."""
        if self.map_name is None:
            return
        q.window(8, 4, 224, 28, 6)
        q.text(T.mes_cut(self.map_name, '\n'), 120, 12, 6, -1, 10)

    # -------------------------------------------------------------- message ---
    def _base(self) -> int:
        return 264 if self.msg[10] == 1 else 0

    @staticmethod
    def _line_x(w: int, flags: int) -> int:
        if not flags & 6:
            return 8
        return 8 + (_jdiv(224 - w, 2) if flags & 2 else 224 - w)

    def draw_message(self, q: DrawQueue) -> None:
        """``field_283[0] != 0``: the speaker's window above (top: 56 up), the 240 × 56 text
        window, the page's lines 14 apart in a clip, the typed line's first ``[7]``
        characters, the wait icon."""
        m = self.msg
        if m[0] == 0:
            return
        base = self._base()
        if len(self.name) > 0:
            w = 16 + T.string_width(self.name)
            h = 16 + FONT_H
            y = base
            if m[10] == 0:
                y -= 56
            elif m[10] == 1:
                y -= h
            q.window(0, y, w, h, 8)
            q.text(self.name, 8, y + 8, 8, -1)
        q.window(0, base, 240, 56, 8)
        off = 0
        if m[0] == 2:
            off = _jdiv(_s32(-48 * m[8]), self._c(108))
        q.clip(4, base + 4, 232, 48, 8)
        yy = _s32(off + 8 + base)
        per = self._c(111)
        a = _s32(m[5] * per + m[6])
        end = a if a < m[11] else m[11]
        start = _s32(m[5] * per)
        flags = m[4]
        if flags & 96:
            n = _s32(end - start)
            hh = n * 14 if n * 14 < 40 else 40
            yy = _s32(yy + (_jdiv(40 - hh, 2) if flags & 32 else 40 - hh))
        for i in range(start, end):
            s = self.lines[i]
            q.text(s, self._line_x(T.string_width(s), flags), yy, 8, -1)
            yy = _s32(yy + 14)
        if m[0] == 1:
            s = self.lines[end]
            x = self._line_x(T.string_width(s), flags)
            if m[7] < len(s):
                if m[7] < 0:
                    raise IndexError('substring(0, negative)')
                s = s[:m[7]]
            q.text(s, x, yy, 8, -1)
        q.clip(0, 0, 240, 320, 8)
        if m[0] == 3:
            d = 0 if m[8] & self._c(106) & 255 else 2
            q.slot_region(0, 227, base + 56 - 7 - d, 26, 49, 12, 7, 8)

    def draw_choice(self, q: DrawQueue) -> None:
        """``field_283[3]`` bit 3: the choices (yes / no: system strings 1, 2) right-aligned in
        a window as wide as the widest + 16, and the hand at the cursor ``field_288[2]``."""
        if not self.msg[3] & 8:
            return
        c = self.choice
        n = c[3]
        if c[0] == 0:
            strs: List[Optional[str]] = [None] * n
            strs[0] = self.sysmes[1]
            strs[1] = self.sysmes[2]
        else:
            strs = [self.choice_texts[self.choice_ids[i]] for i in range(n)]
        h = _s32(n * 14 + 16)
        wmax = 0
        for s in strs:
            if s is None:                            # yes / no with more than two entries
                from ffd.mobile.field_screen import JavaNull
                raise JavaNull('getBBoxWidth(null)')
            v = T.string_width(s) + 16
            wmax = wmax if wmax > v else v
        x = 240 - wmax
        y = 56 if self.msg[10] == 0 else (264 - h if self.msg[10] == 1 else 0)
        q.window(x, y, wmax, h, 8)
        for i, s in enumerate(strs):
            q.text(s, x + 8, y + 8 + i * 14, 8, -1)
        q.slot_region(0, x - 8, _s32(y + 8 + c[2] * 14), 8, 40, 16, 16, 8, 0, 255)

    # -------------------------------------------------------------- text boxes ---
    def draw_boxes(self, q: DrawQueue) -> None:
        """The five ``field_294`` boxes: [0] state (1 in, 2 shown, 3 out), [2] counter, [3]
        lines, [4] / [6] in / out frames, [7] mode (0 fade, 1 scroll, 2 line by line), [8]
        alignment (0 centre, 1 left, 2 right), [9] spacing, [10..13] the clip, [14] / [15]
        colours A / B; lines 12 + spacing apart from [11]."""
        for b, lines in zip(self.boxes, self.box_lines + [[]] * (5 - len(self.box_lines))):
            self._box(q, b, lines)

    def _box(self, q: DrawQueue, v: Sequence[int], lines: Sequence[str]) -> None:
        y = v[11]
        A = (v[14] >> 16 & 255, v[14] >> 8 & 255, v[14] & 255)
        B = (v[15] >> 16 & 255, v[15] >> 8 & 255, v[15] & 255)
        col = list(A)

        def block():
            t = _s32(v[3] * (12 + v[9]) - v[9])
            return v[13] if v[13] > t else t
        st, mode = v[0], v[7]
        if st == 0:
            return
        if st == 1:
            if mode == 0:
                col = [_s32(B[k] + _jdiv(_s32((A[k] - B[k]) * v[2]), v[4])) for k in range(3)]
            elif mode == 1:
                y = _s32(y + v[13] - _jdiv(_s32(block() * v[2]), v[4]))
        elif st == 2:
            if mode == 1:
                y = _s32(y + v[13] - block())
        elif st == 3:
            if mode == 0:
                col = [_s32(A[k] + _jdiv(_s32((B[k] - A[k]) * v[2]), v[6])) for k in range(3)]
            elif mode == 1:
                y = _s32(y + (v[13] - block()) - _jdiv(_s32(v[13] * v[2]), v[6]))
        q.clip(v[10], v[11], v[12], v[13], 6)
        j = 0
        while j < v[3]:
            skip = False
            if mode == 2:
                if st == 1:
                    k = _s32(v[2] - _jdiv(_s32(j * v[4]), v[3]))
                    lim = _jdiv(v[4], v[3])
                    k = k if k < lim else lim
                    if k < 0:
                        skip = True
                    else:
                        col = [_s32(B[i] + _jdiv(_s32(_s32((A[i] - B[i]) * k) * v[3]), v[4])) for i in range(3)]
                elif st == 3:
                    col = [_s32(A[i] + _jdiv(_s32((B[i] - A[i]) * v[2]), v[6])) for i in range(3)]
            if not skip and y + 12 >= v[11]:
                if y >= v[11] + v[13]:
                    break
                c = argb(col[0], col[1], col[2], 255)
                s = lines[j]
                if v[8] == 0:
                    q.text(s, v[10] + _jdiv(v[12], 2), y, 6, c, 10)
                elif v[8] == 1:
                    q.text(s, v[10], y, 6, c)
                elif v[8] == 2:
                    q.text(s, v[10] + v[12], y, 6, c, 12)
            j += 1
            y = _s32(y + 12 + v[9])
        q.clip(0, 0, 240, 320, 6)

    # -------------------------------------------------------------- money ---
    def draw_money(self, q: DrawQueue) -> None:
        """``field_290``: system string 116 and the money right-aligned in a 124 × 28 window
        by the message window (56 at the top, 264 − 28 at the bottom)."""
        if not self.money_on:
            return
        s = T.jformat('%d', [self.money])
        w, h = FONT_H * 9 + 16, FONT_H + 16
        y = 56 if self.msg[10] == 0 else (264 - h if self.msg[10] == 1 else 0)
        q.window(0, y, w, h, 8)
        q.text(self.sysmes[116], 8, y + 8, 8, -1)
        q.text(s, w - 8, y + 8, 8, -1, 12)


__all__ = ['MobileFieldText', 'FONT_H']
