"""Tests for the text layout of both platforms: Android ``ffd.text.font`` / ``layout`` /
``field_text`` (replay ``ffd.text.vectors``) and Mobile ``ffd.mobile.text_layout`` /
``field_text`` (replay ``ffd.mobile.screen_vectors`` families ``text`` and ``fieldtext``).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases from docs/formats/text_layout.md (worked out by hand, not by
              running the model);
* vectors   — tests/fixtures/text_vectors.json: synthetic strings, fonts (a made-up Java),
              graphics states and FieldClass words, and what the ORIGINAL ARM64 routines did
              with them (tools/text_oracle.py); the Mobile families live in
              tests/fixtures/mobile_screen_vectors.json (tests/test_mobile_screen.py replays them);
* oracle    — skip unless unicorn + pyelftools + capstone + libjniproxy.so.
"""

import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)

from ffd.images import graphics3d as G  # noqa: E402
from ffd.mobile import draw_queue as DQ  # noqa: E402
from ffd.mobile import field_text as MFT  # noqa: E402
from ffd.mobile import text_layout as TL  # noqa: E402
from ffd.text import font as F  # noqa: E402
from ffd.text import layout as L  # noqa: E402
from ffd.text import vectors as TV  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIX = os.path.join(HERE, 'fixtures', 'text_vectors.json')


# ============================================================================ Android
class FakeFont:
    """An MtxFont stand-in: a fixed width, a recorded draw."""

    def __init__(self, width=40):
        self.tex_name, self.width = 7, width
        self.view_i, self.ratio, self.scale, self.size, self.view = 24, 1.0, 2.0, 16.0, 24.0
        self.drawn = []

    def get_string_width(self, s):
        return self.width

    def draw_string(self, s, x, y, colour, draw):
        self.drawn.append((s, x, y, colour, draw))
        return 77


def _gfx_2d(w, h):
    g = G.Graphics3D(None)
    g.set_2d_mode_matrix(640.0, 384.0)
    g.viewport = (w, h)
    g.gl = []
    return g


class AndroidStrings(unittest.TestCase):
    def test_printf(self):
        self.assertEqual(L.c_format(b'%02d', [5]), b'05')
        self.assertEqual(L.c_format(b'%d', [-2 ** 31]), b'-2147483648')
        self.assertEqual(L.c_format(b'%03d|%4d|%%', [-5, 7]), b'-05|   7|%')   # the sign before the zeros
        self.assertEqual(L.c_format(b'%d %s', [12, b'Gil']), b'12 Gil')
        for fmt in (b'%-4d', b'%x', b'%.2d', b'%ld', b'100%'):              # no text routine uses these
            with self.assertRaises(ValueError):
                L.c_format(fmt, [7])

    def test_number_format(self):
        self.assertEqual(L.number_format(2, True), b'%02d')
        self.assertEqual(L.number_format(0, False), b'%d')
        self.assertEqual(L.number_format(-1, True), b'%0d')

    def test_number_string(self):
        sm = {0xe6 + d: b'D%d' % d for d in range(10)}
        gt = L.GameText(G.Graphics3D(None), sysmes=sm)
        self.assertEqual(gt.number_string(5, 2, 1), b'D0D5')
        self.assertEqual(gt.number_string(5, 2, 0), b'D5')
        self.assertEqual(gt.number_string(0, 3, 0), b'D0')         # the last digit always
        self.assertEqual(gt.number_string(1234, 2, 1), b'D3D4')    # the top digits cut off
        self.assertEqual(gt.number_string(5, 2, 2), b'D5')         # pad is bit 0
        self.assertEqual(gt.number_string(-7, 1, 0), b'-')         # entry 0xE6 − 7 is empty here

    def test_colours_and_language(self):
        self.assertEqual(L.GameText.get_color(1, 2, 3, 4), 0x01020304)
        self.assertEqual(L.GameText.get_color(-1, 0, 0, 0), -16777216)
        gt = L.GameText(G.Graphics3D(None))
        for lang, small in ((0, 0), (1, 1), (2, 1), (3, 0), (8, 0), (-1, 0)):
            gt.lang = lang
            self.assertEqual(gt.is_small_font_use_language(), small, lang)

    def test_mes_cut(self):
        self.assertEqual(L.GameText.mes_cut(b'ab\ncd\n', b'\n'), b'abcd')
        self.assertEqual(L.GameText.mes_cut(b'xyz', b'\n'), b'xyz')
        self.assertEqual(L.GameText.mes_cut(b'a--b', b'--'), b'a-b')   # one byte skipped per match
        self.assertEqual(L.GameText.mes_cut(b'\nA\n\nB', b'\n'), b'AB')

    def test_utf8(self):
        s = 'aあ\U0001F600'.encode() + b'\0'
        self.assertEqual([F.utf8_size(s, i) for i in (0, 1, 4)], [1, 3, 4])
        self.assertEqual(F.utf8_char(s, 1), 0x8281e3)                # the bytes, little-endian
        self.assertEqual(F.length_mls(s), 3)
        self.assertEqual(F.length_mls(b'ab\xfecd\0'), 2)              # 0xFE ends it
        self.assertEqual(F.pointer_of_index(s, 0, 2), 4)
        self.assertIsNone(F.pointer_of_index(b'\xff\0', 0, 1))

    def test_word_end(self):
        s = b'one two-three\0'
        self.assertEqual(F.calc_word_end(s, 0, 1), 3)                # words in language 1
        self.assertEqual(F.calc_word_end(s, 4, 1), 8)                # a hyphen ends the word after it
        self.assertEqual(F.calc_word_end(s, 0, 0), 1)                # one char per word in 0

    def test_upper2pow(self):
        self.assertEqual([F.upper2pow(n) for n in (-5, 0, 1, 2, 3, 15, 16, 17)], [2, 2, 2, 2, 4, 16, 16, 32])
        with self.assertRaises(RuntimeError):
            F.upper2pow((1 << 30) + 1)


class AndroidDrawString(unittest.TestCase):
    def test_half_toward_zero(self):
        self.assertEqual([L._half0(v) for v in (5, -3, -4, 0)], [2, -1, -2, 0])
        self.assertEqual(L.font_row_height(FakeFont()), 12)        # (int)(24 / 1 / 2)

    def test_centre_on_a_double_size_screen(self):
        g = _gfx_2d(1280.0, 768.0)
        g.font = FakeFont(width=40)
        g.colour = 0x11223344
        r = L.draw_string(g, b'Hi', 100, 0, 2)                      # x − 40 / 2 = 80 → 160 px
        self.assertEqual(r, 77)
        self.assertEqual(g.font.drawn, [(b'Hi', 160, 0, 0x11223344, True)])
        names = [c[0] for c in g.gl]
        self.assertEqual(names[:1], ['glBindTexture'])
        self.assertEqual(names[names.index('glPushMatrix'):names.index('glPushMatrix') + 6],
                         ['glPushMatrix', 'glMatrixMode', 'glLoadMatrixf', 'glLoadMatrixf', 'glMatrixMode',
                          'glLoadMatrixf'])
        self.assertEqual(names[-1], 'glPopMatrix')
        self.assertEqual(g.mode, 0)
        self.assertEqual(g.depth, 0)

    def test_right_and_no_font(self):
        g = _gfx_2d(640.0, 384.0)
        g.font = FakeFont(width=30)
        L.draw_string(g, b'x', 100, 0, 4)
        self.assertEqual(g.font.drawn[-1][1:3], (70, 0))
        g.font = None
        self.assertEqual(L.draw_string(g, b'x', 1, 2, 0), 0)


class AndroidGameText(unittest.TestCase):
    def test_frame_string(self):
        g = _gfx_2d(640.0, 384.0)
        g.font = FakeFont()
        gt = L.GameText(g)
        gt.draw_frame_string(b'A', 10, 0, 0, 0xffffffff, 0x000000ff)
        pos = [(d[1], d[2]) for d in g.font.drawn]
        self.assertEqual(len(pos), 9)
        self.assertEqual(pos[-1], (10, 0))
        self.assertEqual([d[3] for d in g.font.drawn[:8]], [0xff] * 8)
        self.assertEqual(g.font.drawn[-1][3], 0xffffffff)
        self.assertEqual(g.font.shadow, 1)

    def test_play_time(self):
        g = _gfx_2d(640.0, 384.0)
        g.font = FakeFont(width=10)
        gt = L.GameText(g, colon=b':', blink=4)
        gt.draw_play_time(3725, 200, 0, 0)        # 1:02 — minutes (3725 / 60) % 60 = 2, hours 1
        self.assertEqual([d[0] for d in g.font.drawn], [b'02', b':', b'1'])
        self.assertEqual([d[1] for d in g.font.drawn], [190, 180, 170])
        g.font.drawn.clear()
        gt.blink = 0x10                            # bits 2 / 3 clear: no colon
        gt.draw_play_time(400000, 200, 0, 0)       # clamped to 359 999: 99:59
        self.assertEqual([d[0] for d in g.font.drawn], [b'59', b'99'])


class AndroidFieldText(unittest.TestCase):
    def _ft(self, **words):
        from ffd.field.field_view import FieldWords
        from ffd.text.field_text import FieldText
        g = _gfx_2d(640.0, 384.0)
        fw = FieldWords()
        for off, v in words.items():
            fw.set_i(int(off[1:], 16), v)
        gt = L.GameText(g)
        return FieldText(fw, gt), g

    def test_start_y_window_select(self):
        ft, g = self._ft(x368=1)
        self.assertEqual(ft.message_window_start_y(), 0x124)
        ft.fw.set_i(0x368, 2)
        self.assertEqual(ft.message_window_start_y(), 0)
        ft.draw_message_window(g, 4, 20)
        self.assertEqual(g.gl[-1], ['DrawWindow', 0x54, 20, 0x1e0, 0x5c, 200])
        ft.draw_message_select(g)
        self.assertEqual(g.gl[-1], ['DrawWindow', 0x54, 20, 0x1e0, 0x5c, 200])
        ft.fw.fc[0x34c] = 8
        ft.draw_message_select(g)
        self.assertEqual(g.gl[-1], ['MenuWidget::Draw'])

    def test_set_message_continued(self):
        class LineFont:                            # lines at the newlines; records the sizes and width
            def __init__(self):
                self.sizes, self.widths = [], []

            def set_size(self, n):
                self.sizes.append(n)

            def get_string_size_r(self, s, max_w, want_lines=False):
                self.widths.append(max_w)
                lines = s.split(b'\n')
                return 0, 0, len(lines), lines
        ft, g = self._ft(x36c=4, x354=1)
        ft.gt.const = bytes(0x70) + bytes([2]) + bytes(0x8f)        # two lines a page
        ft.gt.lang = 1
        ft.lines = [b'o0', b'o1', b'o2', b'o3']
        font = LineFont()
        ft.set_message(font, b'a\nb\nc', b'Bartz', 1, 0, 0, 0, 0, 0, 1)
        # the new lines shifted down a page front to back: c's slot gets a again
        self.assertEqual(ft.lines, [b'o2', b'o3', b'a', b'b', b'a'])
        self.assertEqual((ft.fw.i32(0x340), ft.fw.i32(0x358), ft.fw.i32(0x36c)), (2, 2, 5))
        self.assertEqual(font.widths, [0x18c, 0x18c])
        self.assertEqual(font.sizes, [20, 16])
        self.assertEqual(ft.name, b'Bartz')

    def test_set_message_paged(self):
        ft, g = self._ft()
        ft.gt.const = bytes(0x100)                  # const[0x6e] = 0: the paged style
        ft.gt.lang = 0                              # language type 0: newlines only

        class F:
            widths = []

            def set_size(self, n):
                pass

            def get_string_size_r(self, s, max_w, want_lines=False):
                self.widths.append(max_w)
                return 0, 0, 1, [s]
        f = F()
        ft.set_message(f, b'x', b'', 0, 30, 2, 0, 8, 0, 0)
        self.assertEqual(f.widths[0], -1)
        self.assertEqual((ft.fw.i32(0x340), ft.fw.i32(0x358), ft.fw.i32(0x348), ft.fw.i32(0x364)), (3, 0, 2, 30))

    def test_timer_box_only(self):
        ft, g = self._ft()
        ft.fw.fc[0] = 2                            # on, animation off, +8 = 0 < 5: no digits
        ft.draw_timer(g)
        self.assertEqual(g.colour, 0x80)          # GetColor(0, 0, 0, 0x80)
        self.assertEqual(g.gl[-1][0], 'glDrawArrays')


class AndroidFixture(unittest.TestCase):
    def test_replay(self):
        if not os.path.isfile(FIX):
            self.skipTest('fixture missing')
        with open(FIX, encoding='utf-8') as fh:
            d = json.load(fh)
        self.assertEqual(d['schema'], TV.SCHEMA)
        fams = {}
        for vec in d['vectors']:
            ok, got = TV.replay(vec)
            self.assertTrue(ok, (vec['case'], str(vec)[:300], str(got)[:300]))
            fams[vec['case']] = fams.get(vec['case'], 0) + 1
        self.assertEqual(set(fams), set(TV.FAMILIES))
        self.assertGreaterEqual(min(fams.values()), 100)
        self.assertTrue(any('hang' in v['expect']['ret'] for v in d['vectors'] if v['case'] == 'font'))


@unittest.skipUnless(os.path.isfile(SO), 'libjniproxy.so not found (FFD_LIBJNIPROXY)')
class Oracle(unittest.TestCase):
    def test_diff(self):
        try:
            import capstone  # noqa: F401
            import elftools  # noqa: F401
            import unicorn  # noqa: F401
        except ImportError:
            self.skipTest('needs unicorn + pyelftools + capstone')
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'text_oracle.py'), '--so', SO,
                            'diff', '--n', '8'], capture_output=True, text=True, timeout=3600)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])


# ============================================================================ Mobile
class MobileStrings(unittest.TestCase):
    def _draw(self, *a):
        rec = DQ.Recorder()
        TL.draw_string(rec, 't', *a)
        return rec.calls[-1]

    def test_draw_string_flags(self):
        self.assertEqual(self._draw('AB', 100, 20, 2), ['t', 'drawString', 'AB', 94, 30])
        self.assertEqual(self._draw('AB', 100, 20, 4 | 16), ['t', 'drawString', 'AB', 88, 24])
        self.assertEqual(self._draw('アB', 100, 20, 32), ['t', 'drawString', 'アB', 100, 18])

    def test_lines(self):
        self.assertEqual(TL.split_lines('a\nb'), ['a', 'b'])
        self.assertEqual(TL.split_lines('a\n'), ['a\n'])           # one line keeps its newline
        self.assertEqual(TL.split_lines(''), [])
        self.assertEqual(TL.count_lines('\n\n'), 2)
        self.assertEqual(TL.split_lines('\n\n'), ['', ''])
        self.assertEqual(TL.split_lines('ア' * 21), ['ア' * 20, 'ア'])   # 240 px: 20 full-width

    def test_multi_line_block(self):
        rec = DQ.Recorder()
        TL.draw_string_lines(rec, 't', 'a\nb', 10, 100, 16)        # h = 2·12 + 2 = 26: y − 13
        self.assertEqual(rec.calls, [['t', 'drawString', 'a', 10, 97], ['t', 'drawString', 'b', 10, 111]])

    def test_printf(self):
        self.assertEqual(TL.jformat('%05d', [-5]), '000-5')          # the sign after the padding
        self.assertEqual(TL.jformat('%-4d|', [7]), '7   |')
        self.assertEqual(TL.jformat('%x', []), 'x')
        self.assertEqual(TL.jformat('%3s', [], ['ab']), ' ab')
        self.assertEqual(TL.jformat('%d', [-2 ** 31]), '--2147483648')

    def test_number_string(self):
        sm = {k: f'<{k}>' for k in range(220, 240)}
        self.assertEqual(TL.number_string(5, 2, True, sm), '<230><235>')
        self.assertEqual(TL.number_string(5, 2, False, sm), '<235>')
        self.assertEqual(TL.number_string(0, 3, False, sm), '<230>')
        self.assertEqual(TL.number_string(-7, 1, False, sm), '‐<223>')

    def test_window(self):
        rec = DQ.Recorder()
        TL.draw_window(rec, 't', 0, 0, 16, 14)
        self.assertEqual(rec.calls[0], ['t', 'setColor', DQ.color_of_rgb(56, 56, 160, 255)])
        self.assertEqual(rec.calls[1], ['t', 'fillRect', 3, 3, 10, 1])
        self.assertEqual(rec.calls[-1], ['t', 'drawImage', 'slot0', 255, 12, 10, 4, 44, 4, 4])
        rec = DQ.Recorder()
        TL.draw_window(rec, 't', 0, 0, 0, 14)
        self.assertEqual(rec.calls, [])


class MobileFieldText(unittest.TestCase):
    def _ft(self, **kw):
        const = bytearray(256)
        const[111], const[106] = 3, 8
        return MFT.MobileFieldText(const=bytes(const), sysmes={}, **kw)

    def test_map_name(self):
        q = DQ.DrawQueue()
        self._ft(map_name='Town\nName').draw_map_name(q)
        self.assertEqual(q.view(), [[9, 6, 8, 4, 224, 28], [7, 6, 'TownName', 120, 12, -1, 10]])

    def test_waiting_message(self):
        q = DQ.DrawQueue()
        msg = [3, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 1]
        self._ft(msg=msg, lines=['Hi']).draw_message(q)
        self.assertEqual(q.view(), [[9, 8, 0, 264, 240, 56], [8, 8, 4, 268, 232, 48],
                                    [7, 8, 'Hi', 8, 272, -1, 9], [8, 8, 0, 0, 240, 320],
                                    [3, 8, 0, 227, 311, 26, 49, 12, 7, 0, 255]])

    def test_message_lines(self):
        self.assertEqual(TL.message_line_count('a\nb'), 2)
        self.assertEqual(TL.message_line_count('a\nb\n'), 1)      # a trailing newline: one line
        self.assertEqual(TL.message_lines('a\nb\n'), ['a'])
        self.assertEqual(TL.message_lines(''), [''])

    def test_set_message_continued(self):
        const = bytearray(256)
        const[111] = 2
        msg = [0] * 12
        msg[5], msg[11] = 1, 4
        ft = MFT.MobileFieldText(const=bytes(const), sysmes={}, msg=msg, lines=['o0', 'o1', 'o2', 'o3'])
        ft.set_message('a\nb\nc', 'Bartz', 1, 0, 0, 0, 0, False, True)
        self.assertEqual(ft.lines, ['o2', 'o3', 'a', 'b', 'a'])
        self.assertEqual((ft.msg[0], ft.msg[6], ft.msg[11], ft.msg[10]), (2, 2, 5, 1))

    def test_money(self):
        q = DQ.DrawQueue()
        ft = self._ft(money=-5, money_on=True, msg=[0] * 12)
        ft.sysmes[116] = 'G'
        ft.draw_money(q)
        self.assertEqual(q.view(), [[9, 8, 0, 56, 124, 28], [7, 8, 'G', 8, 64, -1, 9], [7, 8, '-5', 116, 64, -1, 12]])


if __name__ == '__main__':
    unittest.main()
