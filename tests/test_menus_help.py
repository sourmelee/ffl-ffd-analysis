"""Tests for the Help screen (ffd.menus.help).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases; expected values worked out from docs/formats/help.md (not by
              running the model);
* vectors   — tests/fixtures/menu_help_vectors.json: synthetic inputs and the outputs of the
              ORIGINAL ARM64 routines (tools/help_oracle.py), replayed; the engine projection;
* oracle    — skip unless unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY=...).
"""

import json
import os
import random
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.menus import help as H  # noqa: E402
from ffd.menus import help_engine as HE  # noqa: E402
from ffd.menus import help_vectors as HV  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIXTURE = os.path.join(HERE, 'fixtures', 'menu_help_vectors.json')

LAYOUT = HV.layout_bytes({'count': 467, 'records': {
    str(H.LO_FRAME): [3, 0, 20, 50, 0, 0, 600, 300, 0],
    str(H.B_BACK): [2, 0, 560, 4, 0, 0, 72, 40, 0],
    '7': [1, -2, -30, 40, 200, 9, 100, -20, 0x13]}})


def world(n_cols=16, body=5, mode=H.MODE_HELP):
    """n_cols columns: title 'T<i>' and *body* lines each, laid out one after another."""
    lines, ranges = [], []
    for i in range(n_cols):
        first = len(lines)
        lines += [f'T{i}'] + [f'c{i}l{k}' for k in range(body)]
        ranges.append((first, len(lines) - 1))
    w = H.World(lines=lines, ranges=ranges, n_columns=n_cols, last_column=n_cols - 1, layout=LAYOUT)
    H.load_help(w)
    w.w32(H.MN_CUR_MODE, mode)
    w.w32(H.MN_MODE, mode)
    w.calls.clear()
    return w


class TestData(unittest.TestCase):
    def test_column_entries(self):
        lines = ['T', 'a', '', 'b', '', '', 'X']
        self.assertEqual(H.column_entries(lines, 0, 5), [0, 1, 2, 3, H.END])      # trailing '' dropped
        self.assertEqual(H.column_entries(lines, 4, 5), [H.END])                  # all empty
        self.assertEqual(H.column_entries(lines, 6, 6), [6, H.END])               # title only
        self.assertEqual(H.column_entries(lines, 3, 2), [H.END])                  # one short
        self.assertIsNone(H.column_entries(lines, 3, 1))                          # two short: skipped
        with self.assertRaises(ValueError):
            H.column_entries(lines, 3, 0)

    def test_load_help(self):
        w = H.World(lines=['T', 'a', '', 'U', 'b'], ranges=[(0, 2), (3, 4), (3, 1)], n_columns=3)
        self.assertEqual(H.load_help(w), 1)
        self.assertEqual(w.help.count, 3)
        self.assertEqual(w.help.counts, [3, 3, None])
        self.assertEqual(w.help.columns, [[0, 1, H.END], [3, 4, H.END], None])
        self.assertEqual(w.calls[:3], [['App::setMemoryListType', 3], ['_MALLOC', 12], ['_MALLOC', 24]])

    def test_pages(self):
        # 16 body lines: 18 entries → 1 page; 17 body lines: 19 entries → 2 pages (the second
        # holds only the terminator)
        for body, pages, total, lines0, lines1 in ((16, 1, 17, 17, 1), (17, 2, 18, 17, 1),
                                                    (34, 3, 35, 17, 17)):
            w = world(2, body)
            self.assertEqual(H.get_help_page_count(w, 0), pages, body)
            self.assertEqual(H.get_help_total_line_count(w, 0), total)
            self.assertEqual(H.get_help_line_count(w, 0, 0), lines0)
            self.assertEqual(H.get_help_line_count(w, 0, 1), lines1)
            self.assertEqual(H.get_help_line_count(w, 0, 9), 1)                   # never below 1

    def test_messages(self):
        w = world(3, 4)                     # column 1: lines 5..9 (title 5), terminator
        self.assertEqual(H.get_help_message_column(w, 1), 5)
        self.assertIsNone(H.get_help_message_column(w, 3))
        self.assertEqual(H.get_help_message_line(w, 1, 0, 0), 6)
        self.assertEqual(H.get_help_message_line(w, 1, 0, 3), 9)
        self.assertEqual(H.get_help_message_line(w, 1, 0, 4), H.END)
        self.assertIsNone(H.get_help_message_line(w, 1, 0, 5))
        self.assertEqual(H.get_help_message_line(w, 1, 0, -1), 5)                 # the title
        self.assertEqual(H.get_help_message_line(w, 1, 1, -17), 6)                # 17·page + line

    def test_layout_param(self):
        self.assertEqual([H.layout_param(LAYOUT, 7, k) for k in range(9)],
                         [1, -2, -30, 40, 200, 9, 100, -20, 0x13])
        self.assertEqual(H.layout_param(LAYOUT, 467, 2), -1)
        self.assertEqual(H.layout_param(LAYOUT, -1, 2), -1)
        self.assertEqual(H.layout_param(LAYOUT, 7, 9), -1)


class TestScreen(unittest.TestCase):
    def test_set_help_dialog(self):
        w = world()
        H.set_help_dialog(w, 9, 2, 0)                    # op 0x76 with flag 0: the page of column 9
        r = w.r32
        self.assertEqual((r(H.H_STATE), r(H.H_NEXT), r(H.H_COLUMN), r(H.H_PAGE), r(H.H_RETURN),
                          r(H.H_TOP_START), r(H.H_TOP)), (2, 2, 9, 2, -1, 0, 3))
        self.assertEqual(w.calls[0], ['_sprintf', H.LOG_FORMAT, 9, 2, -1, 0])
        # the page view: rows of 24 under record 0x179, the column's lines, scroll 0
        self.assertEqual((r(H.L_ROW_H), r(H.L_ROWS), r(H.L_SCROLL), r(H.L_TOP), r(H.L_VIEW_H)),
                         (24, 6, 0, 52, 296))
        w = world()
        H.set_help_dialog(w, 9, 2, 3)                    # topStart is bit 0
        self.assertEqual((w.r32(H.H_STATE), w.r32(H.H_COLUMN), w.r32(H.H_TOP_START)), (1, 0, 1))
        self.assertEqual(w.r32(H.L_ROWS), 16)            # the column list

    def test_column_rows(self):
        w = world()
        H.set_help_dialog(w, 0, 0, 1)
        o = H.W_TABLE
        self.assertEqual([w.r32(o + 4 * j) for j in range(6)], [20000, 22, 52, 588, 44, 8])
        o = H.W_TABLE + 7 * H.W_SIZE
        self.assertEqual([w.r32(o + 4 * j) for j in range(6)], [20007, 22, 52 + 7 * 44, 588, 44, 8])
        o = H.W_TABLE + 8 * H.W_SIZE                     # Back
        self.assertEqual([w.r32(o + 4 * j) for j in range(6)], [0x186, 560, 4, 72, 40, 3])

    def test_column_list_keys(self):
        w = world()
        H.set_help_dialog(w, 0, 0, 1)
        w.inp = H.Input(repeat=H.K_UP)
        self.assertEqual(H.help_func(w), 0)
        self.assertEqual(w.r32(H.H_COLUMN), 15)          # up from 0 wraps
        w.inp = H.Input(trigger=H.K_OK)
        H.help_func(w)
        self.assertEqual(w.r32(H.H_NEXT), 2)             # opens the page next frame
        w.inp = H.Input()
        H.help_func(w)
        self.assertEqual((w.r32(H.H_STATE), w.r32(H.H_PAGE), w.r32(H.L_ROWS)), (2, 0, 6))

    def test_privacy_column(self):
        w = world()
        H.set_help_dialog(w, 14, 0, 1)
        w.w32(H.H_COLUMN, 14)
        w.calls.clear()
        w.inp = H.Input(trigger=H.K_OK)
        self.assertEqual(H.help_func_column(w), 0)
        self.assertEqual(w.r32(H.H_NEXT), 1)             # stays on the list
        names = [c[0] for c in w.calls]
        self.assertIn('CallStaticVoidMethod', names)
        self.assertIn(['NewStringUTF', H.PRIVACY_URL], w.calls)

    def test_cancel(self):
        for ret, closed, mode in ((-1, 1, 11), (8, 0, 12)):
            w = world()
            H.set_help(w, 0, 0, ret, 1)
            w.inp = H.Input(trigger=H.K_CANCEL)
            self.assertEqual(H.help_func_column(w), closed)
            self.assertEqual((w.r32(H.H_NEXT), w.r32(H.MN_MODE)), (0, mode))

    def test_page_keys(self):
        w = world(2, 17)                                 # 2 pages
        H.set_help_dialog(w, 0, 0, 1)
        w.w32(H.H_NEXT, 2)
        H.help_func(w)
        w.inp = H.Input(repeat=0x40040)                  # right
        H.help_func_page(w)
        self.assertEqual(w.r32(H.H_PAGE), 1)
        w.inp = H.Input(repeat=H.K_OK)                   # OK on the last page leaves
        self.assertEqual(H.help_func_page(w), 0)         # opened from the list: back to it
        self.assertEqual(w.r32(H.H_NEXT), 1)
        w.w32(H.H_TOP_START, 0)                          # opened by op 0x76 on the page: closes
        self.assertEqual(H.help_func_page(w), 1)
        self.assertEqual(w.r32(H.H_NEXT), 0)

    def test_back_to_config(self):
        w = world()
        H.set_help(w, 3, 0, 8, 1)
        w.w32(H.MN_MODE, 12)
        w.native_reset = False                           # Config's widgets are not modelled
        H.init_menu_mode(w, 12)
        self.assertEqual((w.r32(H.MN_CUR_MODE), w.r32(H.MN_MODE), w.r32(H.MN_CUR)), (8, 8, 2))

    def test_menu_func_fade(self):
        w = world()
        H.set_help_dialog(w, 0, 0, 1)
        w.inp = H.Input(trigger=H.K_CANCEL)
        w.w32(H.MN_PHASE, 1)
        self.assertEqual(H.menu_func(w), 0)
        self.assertEqual((w.r32(H.MN_PHASE), w.r32(H.MN_PHASE_T)), (2, 1))
        w.inp = H.Input()
        rets = [H.menu_func(w) for _ in range(5)]
        self.assertEqual(rets, [0, 0, 0, 0, 1])          # frames 1..4 fade, the 5th reports closed


class TestTouch(unittest.TestCase):
    def list_world(self, scroll=0):
        w = world()
        H.set_help_dialog(w, 0, 0, 1)
        w.w32(H.L_SCROLL, scroll)
        w.calls.clear()
        return w

    def test_tap_on_a_scrolled_row(self):
        w = self.list_world(88)                          # two rows scrolled past
        w.inp = H.Input(touching=1, x=100.0, y=150.0)    # visual row 2 → column 4
        H.move_widget(w)
        self.assertEqual((w.r32(H.T_DOWN), w.r32(H.T_PRESS), w.r32(H.T_HOLD)), (20004, 20004, 1))
        w.inp = H.Input()
        H.move_widget(w)
        self.assertEqual(w.r32(H.T_TAP), 20004)
        self.assertEqual(w.r32(H.T_DOWN), 0)

    def test_drag_cancels_the_press(self):
        w = self.list_world(88)
        w.inp = H.Input(touching=1, x=100.0, y=150.0)
        H.move_widget(w)
        w.inp = H.Input(touching=1, x=100.0, y=154.5)    # more than 4 px from the start
        H.move_widget(w)
        self.assertEqual((w.r32(H.T_PRESS), w.r32(H.T_HIT)), (0, 0))
        self.assertEqual(w.rf(H.L_VEL), 4.5)
        self.assertEqual(w.r32(H.L_SCROLL), 83)          # 88 − 4.5, truncated

    def test_inertia_and_clamp(self):
        w = self.list_world(400)                         # max = 16·44 − 296 = 408
        w.wf(H.L_VEL, -20.0)
        w.inp = H.Input()
        H.move_widget(w)
        self.assertEqual((w.r32(H.L_SCROLL), w.rf(H.L_VEL)), (408, 0.0))
        w = self.list_world(100)
        w.wf(H.L_VEL, 1.05)                              # ×0.9 → below 1 → 0
        H.move_widget(w)
        self.assertEqual((w.r32(H.L_SCROLL), w.rf(H.L_VEL)), (100, 0.0))

    def test_slide_locks(self):
        w = self.list_world(44)
        w.w32(H.MN_SLIDE, 4)
        w.w32(H.T_PRESS, 7)
        w.inp = H.Input(touching=1, x=100.0, y=150.0)
        H.move_widget(w)
        self.assertEqual((w.r32(H.T_PRESS), w.r32(H.L_SCROLL), w.calls), (0, 44, [['GetTouchInfo']]))


class TestDraw(unittest.TestCase):
    def test_page_rows(self):
        w = world(16, 30)
        H.set_help_dialog(w, 15, 0, 0)                   # the last column: the small font
        w.calls.clear()
        H.draw_help_page(w)
        lines = [c for c in w.calls if c[:2] == ['DrawLayoutData', H.LO_LINE]]
        self.assertEqual(len(lines), 296 // 24 + 2)
        self.assertEqual([c[3] for c in lines[:3]], [4, 28, 52])
        self.assertIn(['MtxFont::SetSize', 12, 0], w.calls)
        self.assertEqual(w.calls[-1], ['MtxFont::SetSize', 16, 0])

    def test_column_rows(self):
        w = world()
        H.set_help_dialog(w, 3, 0, 1)
        w.w32(H.H_COLUMN, 3)
        w.w32(H.L_SCROLL, 50)                            # one row past, 6 px into the next
        w.calls.clear()
        H.draw_help_column(w)
        wins = [c for c in w.calls if c[0] == 'DrawBorderWindow']
        self.assertEqual(len(wins), 8)
        self.assertEqual(wins[0][1:5], [22, 52 - 6, 588, 44])
        self.assertIn(['DrawLayoutData', H.LO_ROW_CURSOR, 0, 44 * 2 - 6], w.calls)


def _msd(sections):
    """A synthetic multi-section .msd: 16 LE u32 offsets (last = file size)."""
    body, offs = b'', []
    base = 4 * 16
    for k in range(15):
        offs.append(base + len(body))
        body += sections.get(k, b'')
    offs.append(base + len(body))
    return struct.pack('<16I', *offs) + body


class TestRetailText(unittest.TestCase):
    def test_parse(self):
        recs = [['T-ja', 'Title', 'f'], ['l-ja', 'Line one', 'f'], ['', '', ''], ['x', 'Line 3', 'x'],
                ['', '', '']]
        sec3 = struct.pack('>h', len(recs))
        for r in recs:
            for li in range(6):
                s = (r[li] if li < 3 else '').encode()
                sec3 += struct.pack('>h', len(s)) + s + b'\0'
        sec14 = struct.pack('>h', 2) + struct.pack('>4h', 0, 4, 2, 2)
        lines, ranges = H.parse_help_text(_msd({3: sec3, 14: sec14}), lang=1)
        self.assertEqual(lines, [b'Title', b'Line one', b'', b'Line 3', b''])
        self.assertEqual(ranges, [(0, 4), (2, 2)])
        cols = H.help_columns(lines, ranges)
        self.assertEqual((cols[0].title, cols[0].lines, cols[0].small), ('Title', ['Line one', '', 'Line 3'], False))
        self.assertEqual((cols[1].title, cols[1].lines, cols[1].small), ('', [], True))


class TestVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIXTURE) as fh:
            cls.d = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.d['schema'], H.SCHEMA)
        self.assertEqual(len(self.d['so_sha256']), 64)
        fams = {v['case'] for v in self.d['vectors']}
        self.assertEqual(fams, set(H.FAMILIES))
        self.assertGreater(sum(1 for v in self.d['vectors'] if v.get('edge')), 100)

    def test_replay(self):
        bad = [(v['routine'], i) for i, v in enumerate(self.d['vectors']) if not HV.replay(v)[0]]
        self.assertEqual(bad, [])

    def test_engine_projection(self):
        for v in self.d['vectors'][::7]:
            p = HE.project_vector(v)
            self.assertEqual(set(p['before']), {'menu', 'help', 'widgets', 'touch', 'list'})
            json.dumps(p)


try:
    import help_oracle as HO
except Exception:                                                   # pragma: no cover
    HO = None


@unittest.skipUnless(HO is not None and HO.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        o = HO.HelpOracle(SO)
        for fam in H.FAMILIES:
            r = random.Random(f'unittest:{fam}')
            for _ in range(15):
                got, exp = HO.run(o, HO.GEN[fam](r))
                self.assertEqual(got, exp, fam)


if __name__ == '__main__':
    unittest.main()
