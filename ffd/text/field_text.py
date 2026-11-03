"""The field's text — ``FieldClass`` message window (and ``SetMessage``, which wraps a message
into its lines), speaker name, map name, money window, timer and the event "sentences", as
``libjniproxy.so`` lays them out and draws them.

Reference model, ARM-verified by ``tools/text_oracle.py`` (family ``field``;
``docs/formats/text_layout.md``).  The text goes down to GL through
:mod:`ffd.text.layout`; windows and icons are images (``GameClass::DrawWindow`` /
``DrawIcon`` / ``MenuWidget::Draw``) and are recorded as calls in the GL log.

FieldClass words (``FieldWords``): the message — +0x340 state (0 off, 1 typing, 2
scrolling a page off, 3 waiting for a key), +0x34c select flags (bit 3: a choice menu),
+0x350 alignment (bits 1 / 2: centre / right, bits 5 / 6: centre / bottom of the block), +0x354
page, +0x358 lines shown on the page, +0x35c characters typed on the current line, +0x360
counter, +0x368 window position (1 at the bottom, y 0x124; else at the top), +0x36c lines, the
lines (+0x370) and the speaker (+0x378); +0x5b0 no name window / the money window, +0x5b1 /
+0x5b4 the map name and its id; the timer +0 (flags), +4 (time in 1/15 s), +8 (animation),
+0xc34 (blink counter); the 16 sentences at +0x5c0 + 0x48·i with their lines at +0xa40 + 8·i;
+0xdc10 the map.  From ``GameClass``'s constant table: [0x64..0x66] the timer's text colour,
[0x67] its blink mask, [0x6b] the wait icon's blink mask, [0x6d] the page-scroll divisor,
[0x70] lines per page.
"""

from __future__ import annotations

from typing import Sequence

from ffd.effects.keyframe import f32
from ffd.field.field_view import FieldWords
from ffd.images.graphics3d import Graphics3D
from ffd.text import layout as L
from ffd.text.layout import GameText, _s32, _tdiv, c_format

WAIT_ICON = 0x95
FONT_H = 12                     # SpriteClass::GetFontH
N_SENTENCES, SENTENCE, SENTENCE_STRIDE, SENTENCE_LINES = 16, 0x5c0, 0x48, 0xa40
LINE_PITCH = 0x18               # the message's line step
SENT_PITCH = 0x14               # a sentence line's height (+ its spacing)


def _u8(fw: FieldWords, off: int) -> int:
    return fw.fc[off]


def _cfg(gt: GameText, i: int) -> int:
    return gt.const[i] if i < len(gt.const) else 0


def _blink(fw: FieldWords, gt: GameText) -> int:
    """1 while (+0x360 & const[0x6b]) is 0: the wait icon two pixels lower."""
    return 1 if fw.i32(0x360) & _cfg(gt, 0x6b) == 0 else 0


class FieldText:
    """A field's text pieces: the FieldClass words, its strings and the game context."""

    def __init__(self, fw: FieldWords, gt: GameText, lines: Sequence[bytes] = (),
                 name: bytes = b'', sentences: Sequence[Sequence[bytes]] = ()):
        self.fw, self.gt = fw, gt
        self.lines = list(lines)                 # +0x370
        self.name = name                         # +0x378
        self.sentences = [None if s is None else list(s) for s in sentences] + \
            [[] for _ in range(N_SENTENCES - len(sentences))]

    @property
    def g(self) -> Graphics3D:
        return self.gt.g

    # -------------------------------------------------------------- message ---
    def set_message(self, font, msg: bytes, name: bytes, pos: int, auto: int, style: int,
                    align: int, flags: int, paged: int, cont: int) -> None:
        """``SetMessage(a, b, pos, auto, style, align, flags, paged, cont)`` with the message
        ``GetMessageData(a, b)`` = *msg* and the speaker ``GetMessageNameData(a, b)`` = *name*:
        the lines wrapped at 0x18C design units in the App's font at size 20 (language types 0
        and 5: newlines only), the message words.  *cont* keeps the current page above the
        new lines — which are shifted down by a page **in place, front to back**, so a
        continued message longer than a page repeats its first lines; *paged* takes the
        style from const[0x6e].  The state: 2 (turning the page) for *cont*, else 1 (typing)
        — or 3 (waiting, the page shown at once) when const[0x6e] is 0, the cleared style."""
        fw, gt = self.fw, self.gt
        per = _cfg(gt, 0x70)
        old, old_n = self.lines, fw.i32(0x36c)
        start = _s32(fw.i32(0x354) * per)
        for off in range(0x340, 0x370, 4):            # InitMessageInfo
            fw.set_i(off, 0)
        fw.set_i(0x34c, 6)
        font.set_size(20)
        lang = gt.lang
        width = -1 if lang in (0, 5) else 0x18c
        n = L.calc_str_line_count(font, msg, width)
        total = _s32((per if cont & 1 else 0) + n)
        rest = _s32(old_n - start)
        self.name = name
        lines = list(L.create_str_parse_message(font, msg, width))
        lines += [b''] * max(0, total - len(lines))
        if cont & 1:
            for i in range(n):
                lines[i + per] = lines[i]
            for i in range(per):
                lines[i] = old[start + i] if i < rest else b''
            fw.set_i(0x340, 2)
            fw.set_i(0x358, per)
        else:
            fw.set_i(0x358, 0)
            fw.set_i(0x340, 1)
            if fw.i32(0x348) == _cfg(gt, 0x6e):
                fw.set_i(0x340, 3)
                fw.set_i(0x358, min(per, total))
        self.lines = lines
        fw.set_i(0x344, fw.i32(0x340))
        fw.set_i(0x348, _cfg(gt, 0x6e) if paged & 1 else style)
        fw.set_i(0x350, align)
        fw.set_i(0x354, 0)
        fw.set_i(0x360, 0)
        fw.set_i(0x364, auto)
        fw.set_i(0x36c, total)
        fw.set_i(0x34c, flags)
        fw.set_i(0x368, pos)
        font.set_size(16)

    def message_window_start_y(self) -> int:
        """``GetMessageWindowStartY``: 0x124 at the bottom (+0x368 == 1), else 0."""
        return 0x124 if self.fw.i32(0x368) == 1 else 0

    def draw_message(self, g: Graphics3D) -> None:
        """``DrawMessage``: the name window (unless +0x5b0), the text, the wait icon (state 3)."""
        fw, gt = self.fw, self.gt
        if fw.i32(0x340) == 0:
            return
        y = self.message_window_start_y()
        if not _u8(fw, 0x5b0):
            self.draw_message_name(g, 0, y)
        self.draw_message_text(g, 0, y)
        if fw.i32(0x340) == 3:
            g._call('GetIconSize', WAIT_ICON)
            gt.draw_icon(g, WAIT_ICON, 544.0, f32(float(_s32(y + 2 * _blink(fw, gt) + 0x56))),
                         0x24, 0, 200, -0x100)

    def draw_message_icon(self, g: Graphics3D, x: int, y: int) -> None:
        """``DrawMessageIcon(gfx, x, y)``: the wait icon at (x + 0x220, y + 0x56 (+2))."""
        fw, gt = self.fw, self.gt
        if fw.i32(0x340) != 3:
            return
        g._call('GetIconSize', WAIT_ICON)
        gt.draw_icon(g, WAIT_ICON, f32(float(_s32(x + 0x220))),
                     f32(float(_s32(y + 2 * _blink(fw, gt) + 0x56))), 0x24, 0, 200, -0x100)

    def draw_message_window(self, g: Graphics3D, x: int, y: int) -> None:
        """``DrawMessageWindow``: the 0x1E0 × 0x5C window at (x + 0x50, y)."""
        self.gt.draw_window(g, _s32(x + 0x50), y, 0x1e0, 0x5c, 200)

    def draw_message_select(self, g: Graphics3D) -> None:
        """``DrawMessageSelect``: the choice menu (``MenuWidget::Draw``) when +0x34c bit 3."""
        if _u8(self.fw, 0x34c) & 8:
            g._call('MenuWidget::Draw')

    def draw_message_name(self, g: Graphics3D, x: int, y: int) -> None:
        """``DrawMessageName``: the speaker in a window max(width + 0x30, 0xA0) wide, 0x24
        above the text window (0x5C at the top), centred, size 20."""
        fw, gt = self.fw, self.gt
        name = self.name
        if len(name) < 1:
            return
        if g.font is not None:
            g.font.set_size(20)
        w = max(_s32(gt.string_width(name) + 0x30), 0xa0)
        pos = fw.i32(0x368)
        if pos == 1:
            y = _s32(y - 0x24)
        elif pos == 0:
            y = _s32(y - 0x5c)
        x = _s32(x + 0x50)
        gt.draw_window(g, x, y, w, 0x24, 200)
        gt.set_color(-1)
        gt.draw_string(name, _s32(x + L._half0(w)), _s32(y + 0x12), 0x12)
        if g.font is not None:
            g.font.set_size(16)

    def _line_x(self, w: int, flags: int) -> int:
        if not flags & 6:
            return 0x7a
        d = _s32(0x18c - w)
        return _s32((d if not flags & 2 else L._half0(d)) + 0x7a)

    def draw_message_text(self, g: Graphics3D, x: int, y: int) -> None:
        """``DrawMessageText``: the window, a scissor, the page's lines (0x18 apart, size 20)
        and, while typing, the current line's first +0x35C + 1 bytes."""
        fw, gt = self.fw, self.gt
        gt.draw_window(g, _s32(x + 0x50), y, 0x1e0, 0x5c, 200)
        off = 0xc
        if fw.i32(0x340) == 2:
            off = _s32(_tdiv(_s32(fw.i32(0x360) * -0x50), _cfg(gt, 0x6d)) + 0xc)
        g.set_scissor(_s32(x + 0x52), _s32(y + 8), 0x1dc, 0x4d)
        if g.font is not None:
            g.font.set_size(20)
        yy = _s32(y + off)
        per = _cfg(gt, 0x70)
        end = min(_s32(fw.i32(0x354) * per + fw.i32(0x358)), fw.i32(0x36c))
        start = _s32(fw.i32(0x354) * per)
        flags = fw.i32(0x350)
        if flags & 0x60:
            t = min(_s32(_s32(end - start) * 24), 0x44)
            d = _s32(0x44 - t)
            yy = _s32((L._half0(d) if flags & 0x20 else d) + yy)
        gt.set_color(-1)
        for i in range(start, end):
            s = self.lines[i]
            w = gt.string_width(s)
            gt.draw_string(s, self._line_x(w, flags), yy, 9)
            yy = _s32(yy + LINE_PITCH)
        if fw.i32(0x340) == 1:
            s = self.lines[end]
            lx = self._line_x(gt.string_width(s), flags)
            typed = fw.i32(0x35c)
            if typed < len(s):
                if not 0 <= typed + 1 < 0x80:       # a zeroed 0x80-byte buffer, no terminator added
                    raise RuntimeError('DrawMessageText: 0x80 typed bytes leave the line buffer '
                                       'unterminated (undefined), more abort __memcpy_chk')
                gt.draw_string(s[:max(0, typed + 1)], lx, yy, 9)
            else:
                gt.draw_string(s, lx, yy, 9)
        if g.font is not None:
            g.font.set_size(16)
        g.reset_scissor()

    # -------------------------------------------------------------- map name ---
    def draw_map_name(self, g: Graphics3D) -> None:
        """``DrawMapName``: the map's name (newlines cut) centred in a 640 × 36 window."""
        fw, gt = self.fw, self.gt
        if not _u8(fw, 0x5b1) or fw.i32(0x5b4) < 1:
            return
        if g.font is not None:
            g.font.set_size(20)
        gt.draw_window(g, 0, 8, 0x280, 0x24, 200)
        g.colour = 0xffffffff
        s = gt.mes_cut(gt.get_map_name(fw.i32(0x5b4)), b'\n')
        L.draw_string(g, s, 0x140, 0x1a, 0x12)
        if g.font is not None:
            g.font.set_size(16)

    # -------------------------------------------------------------- money ---
    def draw_money_window(self, g: Graphics3D) -> None:
        """``DrawMoneyWindow``: "%d %s" (the money, system string 0xCB) right-aligned in a
        window by the message window (0x10C − 12 at the bottom, 0x5C at the top)."""
        fw, gt = self.fw, self.gt
        if not _u8(fw, 0x5b0):
            return
        s = c_format(b'%d %s', [gt.money, gt.get_system_message(0xcb)])
        w9 = FONT_H * 9
        h = FONT_H + 0x18
        pos = fw.i32(0x368)
        y = 0x10c - FONT_H if pos == 1 else (0x5c if pos == 0 else 0)
        gt.draw_window(g, 0x28, y, w9 + 0x3c, h, 200)
        gt.set_color(-1)
        gt.draw_string(s, w9 + 0x4c, _s32(y + L._half0(h)), 0x14)

    # -------------------------------------------------------------- timer ---
    def draw_timer(self, g: Graphics3D) -> None:
        """``DrawTimer``: a box and mm:ss (system string 5 between, ``GetNumberString`` digits),
        bit 3 the slide-in animation (+8: 0..4 open, 5..9 flash, 10..14 move to the corner),
        bit 0 a blinking label in white."""
        fw, gt = self.fw, self.gt
        flags = _u8(fw, 0)
        if not flags & 2:
            return
        bg = gt.get_color(0, 0, 0, 0x80)
        text = -1 if flags & 1 else gt.get_color(_cfg(gt, 0x64), _cfg(gt, 0x65), _cfg(gt, 0x66), 0xff)
        x, y, w = 0x22e, 0x16e, 0x52
        if flags & 8:
            a = fw.u32(8)
            if a <= 4:
                w = (((a * 0x52) & 0xfffe) * 0xcccd & 0xFFFFFFFF) >> 18
                y = 0xb7
                x = ((0x280 - w) & 0xFFFFFFFF) >> 1 & 0x7fff
            elif (a - 5) & 0xFFFFFFFF <= 4:
                k = a - 5
                text = gt.get_color(k * 0x33, k * 0x33, k * 0x33, 0xff)
                s = _s32(gt.sin((((k & 0x1ff) << 7) * 0xcccd & 0xFFFFFFFF) >> 18))
                v = _s32((s << 8) - s) >> 8
                bg = gt.get_color(v, v, v, 0x80)
                x, y = 0x117, 0xb7
            elif (a - 10) & 0xFFFFFFFF <= 4:
                k = a - 10
                x = ((((k * 0x117) & 0xffff) * 0xcccd & 0xFFFFFFFF) >> 18) + 0x117
                y = ((((k * 0xb7) & 0xffff) * 0xcccd & 0xFFFFFFFF) >> 18) + 0xb7
                text = -1
            else:
                text = -1
        g.colour = bg & 0xFFFFFFFF
        g.fill_rect(x, y, w, 0x12)
        if fw.i32(8) < 5:
            return
        g.colour = text & 0xFFFFFFFF
        if not flags & 1 or fw.i32(0xc34) & _cfg(gt, 0x67):
            L.draw_string(g, gt.get_system_message(5), x + 0x21, y + 1, 9)
        t = fw.i32(4)
        L.draw_string(g, gt.number_string(_tdiv(t, 900), 2, True), x + 1, y + 1, 9)
        secs = _tdiv(t, 15)
        L.draw_string(g, gt.number_string(_s32(secs - _tdiv(secs, 60) * 60), 2, True), x + 0x31, y + 1, 9)

    # -------------------------------------------------------------- sentences ---
    def _small_font(self) -> bool:
        gt = self.gt
        return ((gt.lang - 1) & 0xFFFFFFFF) <= 1 and gt.scene == 0xe and self.fw.i32(0xdc10) == 0x57d

    def draw_sentence(self, g: Graphics3D) -> None:
        """``DrawSentence``: the 16 event sentence boxes (state 0 off, 1 fading / scrolling
        in, 2 shown, 3 fading / scrolling out), each in a scissor, its lines 0x14 + spacing
        apart, from colour B to colour A over the fade-in (mode 0: the whole box, mode 2: line
        by line) or scrolled up through the box (mode 1)."""
        fw, gt = self.fw, self.gt
        gg = gt.g
        if self._small_font() and gg.font is not None:
            gg.font.set_size(14)
        for i in range(N_SENTENCES):
            self._draw_one(g, i)
        if ((gt.lang - 1) & 0xFFFFFFFF) < 2 and gt.scene == 0xe and fw.i32(0xdc10) == 0x57d \
                and gg.font is not None:
            gg.font.set_size(16)

    def _draw_one(self, g: Graphics3D, i: int) -> None:
        fw, gt = self.fw, self.gt
        b = SENTENCE + SENTENCE_STRIDE * i

        def f(off):
            return fw.i32(b + off)
        ca, cb = fw.u32(b + 0x38), fw.u32(b + 0x3c)
        a = [ca & 0xff, ca >> 8 & 0xff, ca >> 16 & 0xff]
        bb = [cb & 0xff, cb >> 8 & 0xff, cb >> 16 & 0xff]
        state, t, n, mode, align = f(0), f(8), f(0xc), f(0x1c), f(0x20)
        sp, x0, y0, w, h = f(0x24), f(0x28), f(0x2c), f(0x30), f(0x34)
        y = y0
        col = list(a)

        def lerp(frm, to, num, den):
            return [_s32(_tdiv(_s32(num * _s32(to[k] - frm[k])), den) + frm[k]) for k in range(3)]

        def block():
            return max(h, _s32(_s32((sp + 0x14) * n) - sp))
        st = state & 0xFFFFFFFF
        if st == 0:
            return
        if st == 1:
            if mode == 1:
                y = _s32(_s32(h + y) - _tdiv(_s32(t * block()), f(0x10)))
            elif mode == 0:
                col = lerp(bb, a, t, f(0x10))
        elif st == 2:
            if gt.scene == 0xf and fw.i32(0xdc10) == 0xc8:
                gt.draw_window(g, 0, _s32(y - 8), 0x80, 0x38, 0xa0)
            if mode == 1:
                y = _s32(_s32(y - block()) + h)
        elif st == 3:
            if mode == 1:
                v = block()
                y = _s32(_s32(y + h) - _s32(v + _tdiv(_s32(t * h), f(0x18))))
            elif mode == 0:
                col = lerp(a, bb, t, f(0x18))
        g.set_scissor(x0, y0, w, h)
        lines = self.sentences[i]
        j = 0
        while j < n:
            skip = False
            if mode == 2:
                if state == 3:
                    col = lerp(a, bb, t, f(0x18))
                elif state == 1:
                    din = f(0x10)
                    k = min(_s32(t - _tdiv(_s32(din * j), n)), _tdiv(din, n))
                    if k < 0:
                        skip = True
                    else:
                        col = lerp(bb, a, _s32(n * k), din)
            nxt = _s32(y + SENT_PITCH)
            if not skip and not nxt < f(0x2c):
                if y >= _s32(f(0x34) + f(0x2c)):
                    break
                gt.set_color(gt.get_color(col[2], col[1], col[0], 0xff))
                if align in (0, 1, 2):                     # (other alignments read nothing)
                    if lines is None:                      # the table freed (InitSentence): a NULL read
                        raise RuntimeError('DrawSentence: no string table (a crash)')
                    s = lines[j] if j < len(lines) else b''
                if align == 0:
                    gt.draw_string(s, _s32(f(0x28) + L._half0(f(0x30))), y, 0xa)
                elif align == 2:
                    gt.draw_string(s, _s32(f(0x30) + f(0x28)), y, 0xc)
                elif align == 1:
                    gt.draw_string(s, f(0x28), y, 9)
            j += 1
            y = _s32(nxt + f(0x24))
            n = f(0xc)
        g.reset_scissor()


__all__ = ['FieldText', 'WAIT_ICON', 'FONT_H']
