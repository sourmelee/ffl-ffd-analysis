"""Tests for the menu text (0.34.0).  Android: the tag pipeline (``ffd.text.tokens``), the
``layout.dat`` engine (``ffd.menus.draw``), the menu screens (``ffd.menus.screens`` …
``screens_save``) and the touch widgets (``ffd.menus.widgets``); replay ``ffd.menus.text_vectors``.
Mobile: ``class_5.method_135`` and the ``class_20`` layout engine (``ffd.mobile.menu_text``).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases from docs/formats/menu_text.md (worked out by hand, not by
              running the model);
* vectors   — tests/fixtures/menu_text_vectors.json: synthetic GameClass worlds (members,
              jobs, items, layout records, widgets …), fonts and graphics states, and what the
              ORIGINAL ARM64 routines did with them (tools/menutext_oracle.py);
* oracle    — skip unless unicorn + pyelftools + capstone + libjniproxy.so;
* mobile    — hand-worked Mobile cases; tests/fixtures/mobile_menu_vectors.json (synthetic worlds
              from a seed + cases, and the DoJa calls the user's jar made under the JVM oracle,
              tools/mobile_menu_oracle.py); the live JVM check skips without Java + the jar.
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
from ffd.menus import draw as D  # noqa: E402
from ffd.menus import mem as M  # noqa: E402
from ffd.menus import screens_items as SI  # noqa: E402
from ffd.menus import screens_misc as SX  # noqa: E402
from ffd.menus import screens_save as SV  # noqa: E402
from ffd.menus import screens_shop as SH  # noqa: E402
from ffd.menus import text_vectors as MV  # noqa: E402
from ffd.menus import widgets as W  # noqa: E402
from ffd.mobile import menu_text as MM  # noqa: E402
from ffd.text import tokens as T  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIX = os.path.join(HERE, 'fixtures', 'menu_text_vectors.json')
MFIX = os.path.join(HERE, 'fixtures', 'mobile_menu_vectors.json')


def _world():
    """A GameClass image with a 2-record layout and a pool."""
    mem = M.Mem()
    mem.map(M.GC_BASE, M.GC_SIZE)
    pool = M.Pool(mem, M.TABLE_BASE, 0x4000)
    return mem, pool


def _screens(mem):
    g = G.Graphics3D(None)
    game = T.Game(mem, M.GC_BASE, lambda n: 0, lambda k, n: 0, lambda s: 8 * len(s))
    return SV.SaveScreens(game, g)


# ============================================================================ synthetic
class TestMem(unittest.TestCase):
    def test_packed_round_trip(self):
        mem, pool = _world()
        a = pool.cstr(b'Bartz')
        mem.w32(M.GC_BASE + 0x10, 0xdeadbeef)
        back = M.decode(M.encode(mem))
        self.assertEqual(back.cstr(a), b'Bartz')
        self.assertEqual(back.u32(M.GC_BASE + 0x10), 0xdeadbeef)
        runs = M.decode(M.encode(mem, packed=False))
        self.assertEqual(runs.u32(M.GC_BASE + 0x10), 0xdeadbeef)


class TestLayout(unittest.TestCase):
    def _menu(self):
        mem, pool = _world()
        lay = pool.alloc(2 + 14 * 2)
        mem.write(lay, (2).to_bytes(2, 'big'))
        # record 0: kind 3 (a window) at (10, 20) 100 × 40; record 1: y = −5 (BE s16)
        mem.write(lay + 2, bytes([3, 0, 0, 0, 10, 0, 20, 0, 0, 0, 100, 0, 40, 0]))
        mem.write(lay + 16, bytes([1, 0, 7, 0, 0, 0xff, 0xfb, 0, 0, 0, 1, 0, 1, 0]))
        mem.w64(M.GC_BASE + D.GC_LAYOUT, lay)
        return _screens(mem)

    def test_param(self):
        sc = self._menu()
        self.assertEqual(sc.get_layout_data_param(0, 2), 10)
        self.assertEqual(sc.get_layout_data_param(1, 3), -5)           # sign-extended
        self.assertEqual(sc.get_layout_data_param(1, 1), 7)
        self.assertEqual(sc.get_layout_data_param(2, 0), -1)            # past the count
        self.assertEqual(sc.get_layout_param(5), [0] * 9)

    def test_window_record(self):
        sc = self._menu()
        sc.draw_layout_data(0, 4, 6)
        self.assertEqual(sc.g.gl[-1], ['DrawWindow', 14, 26, 100, 40, 0xff])


class TestWidgets(unittest.TestCase):
    def test_tags_and_items(self):
        mem, pool = _world()
        w = pool.alloc(0x40)
        a, b = pool.alloc(0x100), pool.alloc(0x100)
        mem.w64(a, W.CLASS_TAGS['MenuItem'])
        mem.w64(b, W.CLASS_TAGS['MenuButton'])
        mem.w32(a + W.I_ID, 3)
        mem.w32(b + W.I_ID, 7)
        n1, n2 = pool.alloc(0x18), pool.alloc(0x18)
        mem.w64(n1 + 0x10, a)
        mem.w64(n1, n2)
        mem.w64(n2 + 0x10, b)
        mem.w64(w + W.W_ITEMS, n1)
        self.assertEqual(W.get_item(mem, w, 7), b)
        self.assertEqual(W.get_item(mem, w, 9), 0)
        self.assertEqual(W.class_of(mem, b), 'MenuButton')
        self.assertEqual(len(W.CLASS_TAGS), 13)

    def test_scroll_min(self):
        mem, pool = _world()
        it = pool.alloc(0x100)
        mem.wf32(it + W.I_W, 100.0)
        mem.wf32(it + W.I_H, 50.0)
        mem.wf32(it + 0x48, 300.0)                                     # content 300 wide
        mem.wf32(it + 0x4c, 20.0)                                      # shorter than the frame
        self.assertEqual(W.calc_scroll_min(mem, it), (-200.0, -0.0))

    def test_blink(self):
        self.assertEqual([W._blink(f) for f in (0, 7, 8, 15, 16)], [0, 0, 1, 1, 0])
        self.assertEqual(W._blink(0xfffffff8), -1)                     # (−8 / 8) % 2 in C


class TestScreens(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(len(SI.EQUIP_SORT_MESSAGES), 15)
        self.assertEqual(len(SX.CONFIG_ITEMS), 12)
        self.assertEqual(SH.SHOP_BOB[2], 2)
        self.assertEqual(SV.SAVE_MESSAGES[:6], (53, 56, 58, 58, 42, 53))

    def test_item_row_rule(self):
        """``DrawMenuItem``: a key item (+0x20 bit 3) is usable only with MenuClass +0x1d bit 2
        and the field's save permission; a plain potion (type 5) unless battle-only."""
        mem, pool = _world()
        sc = _screens(mem)
        it = M.GC_BASE + T.GC_ITEMS + 5 * T.ITEM_SIZE
        mem.w16(it + 0x20, 8)
        self.assertEqual(sc.item_row_state(it), (1, -0x7f7f7f01))
        mem.w8(sc.mc + 0x1d, 4)
        sc.save_enabled = lambda: 1
        self.assertEqual(sc.item_row_state(it), (0, -1))
        mem.w16(it + 0x20, 0)
        mem.w8(it + 0x10, 5)
        self.assertEqual(sc.item_row_state(it), (0, -1))
        mem.w16(it + 0x20, 2)                                          # battle-only, in battle
        mem.w8(M.GC_BASE + SI.GC_BATTLE_FLAG, 1)
        self.assertEqual(sc.item_row_state(it), (1, -0x7f7f7f01))

    def test_learn_magic_global(self):
        mem, pool = _world()
        sc = _screens(mem)
        mem.w32(M.GC_BASE + 0x21730, 1)                                # the dark side
        mem.w8(M.GC_BASE + 0x21494 + 0x20 + 1, 0x04)                   # spell 10
        self.assertEqual(sc.is_learn_magic_global(10), 1)
        self.assertEqual(sc.is_learn_magic_global(9), 0)
        self.assertEqual(sc.is_learn_magic_global(0x100), 0)

    def test_help_lines(self):
        """17 lines a page; line −1 of page 0 is the title; past the column's entries NULL."""
        mem, pool = _world()
        sc = _screens(mem)
        col = pool.alloc(8 * 4)
        for k, s in enumerate((b'Title', b'one', b'two', b'')):
            mem.w64(col + 8 * k, pool.cstr(s))
        cols, counts = pool.alloc(8), pool.alloc(4)
        mem.w64(cols, col)
        mem.w32(counts, 4)
        mem.w32(M.GC_BASE + SX.GC_HELP_N, 1)
        mem.w64(M.GC_BASE + SX.GC_HELP_COUNTS, counts)
        mem.w64(M.GC_BASE + SX.GC_HELP_COLS, cols)
        self.assertEqual(mem.cstr(sc.help_column(0)), b'Title')
        self.assertEqual(mem.cstr(sc.help_line(0, 0, 0)), b'one')
        self.assertEqual(mem.cstr(sc.help_line(0, 0, -1)), b'Title')
        self.assertEqual(sc.help_line(0, 0, 3), 0)
        self.assertEqual(sc.help_column(1), 0)


# ============================================================================ vectors
@unittest.skipUnless(os.path.isfile(FIX), 'menu_text_vectors.json not exported')
class TestVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIX) as fh:
            cls.doc = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.doc['schema'], MV.SCHEMA)
        fams = {v['case'] for v in self.doc['vectors']}
        self.assertEqual(fams, set(MV.FAMILIES))

    def _family(self, fam):
        bad = []
        for i, v in enumerate(self.doc['vectors']):
            if v['case'] != fam:
                continue
            ok, _ = MV.replay(v)
            if not ok:
                bad.append(i)
        self.assertEqual(bad, [], f'{fam}: {len(bad)} vectors differ')


for _fam in MV.FAMILIES:
    setattr(TestVectors, f'test_{_fam}', lambda self, f=_fam: self._family(f))


# ============================================================================ oracle
def _have_oracle():
    try:
        import unicorn  # noqa: F401
        import elftools  # noqa: F401
        import capstone  # noqa: F401
    except ImportError:
        return False
    return os.path.isfile(SO)


@unittest.skipUnless(_have_oracle(), 'needs unicorn + pyelftools + capstone + libjniproxy.so')
class TestOracle(unittest.TestCase):
    def test_diff(self):
        env = dict(os.environ, FFD_LIBJNIPROXY=SO)
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'menutext_oracle.py'), 'diff', '--n', '3',
                            '--seed', 'unittest'], capture_output=True, text=True, env=env, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


# ============================================================================ mobile
def _mlayout(recs, n=None):
    """A Mobile layout table: ``{index: (kind, v5, x, y, v6, v7, v8, v9, flags)}``, the rest kind 0."""
    n = n if n is not None else (max(recs) + 1 if recs else 0)
    out = bytearray(n.to_bytes(2, 'big', signed=True))
    for i in range(n):
        k, v5, x, y, v6, v7, v8, v9, fl = recs.get(i, (0, 0, 0, 0, 0, 0, 0, 0, 0))
        out += bytes([k]) + v5.to_bytes(2, 'big', signed=True) + bytes([x]) + y.to_bytes(2, 'big', signed=True)
        out += bytes([v6, v7, v8]) + v9.to_bytes(2, 'big', signed=True) + bytes([fl])
    return bytes(out)


def _mworld(layout):
    sys_ = [f's{k}' for k in range(240)]
    for k in range(10):
        sys_[230 + k] = str(k)
    member = {171: 'Bartz', 172: 0, 176: 0, 197: [20, 3], 198: [20, 5], 199: [7, 8], 200: 9, 201: 50,
              212: [80] * 13, 203: 0, 208: 0}
    return {'sys': sys_, 'layout': layout, 'jobs': [{241: 'Knight', 255: 1, 251: [10] * 20}], 'items': [{}] * 640,
            'magic': [], 'abil': [], 'cmds': [], 'sp16': [], 'members': [member] * 20, 'exp': b'', 'f286': []}


def _mcase(o=None, j=None):
    oo = {'93': 10, '95': 0, '136': False}
    oo.update({str(k): v for k, v in (o or {}).items()})
    jj = {'883': 0, '896': 240}
    jj.update({str(k): v for k, v in (j or {}).items()})
    return {'o': oo, 'j': jj, 'pics': [None] * 20, 'slots': [0], 'n_img': 1, 'u_int': [0] * 16,
            'u_str': [None] * 16, 'u_mem': None, 'fmt_i': [0] * 4, 'fmt_s': [''] * 4,
            'x': {'f292': '', 'f356': 0, 'm415': False, 'm416': False}}


class TestMobileLayout(unittest.TestCase):
    def test_params(self):
        m = MM.MenuModel(_mworld(_mlayout({1: (3, -2, 200, -7, 1, 2, 30, 40, 9)})), _mcase())
        self.assertEqual([m.P(1, k) for k in range(9)], [3, -2, 200, -7, 1, 2, 30, 40, 9])
        self.assertEqual(m.P(2, 0), -1)                                 # past the count
        self.assertEqual(m.P(1, 9), -1)

    def test_clock(self):
        """Kind 7: hours right-aligned at x + 12 (flags 12), the colon (system string 4: flag bit 7
        clear = always), minutes zero-padded at x + 18; y + the stand-in font's ascent (10)."""
        m = MM.MenuModel(_mworld(_mlayout({0: (7, 0, 10, 20, 0, 0, 0, 0, 0)})), _mcase())
        m.u_int[0] = 3725                                              # 1 h 02 min
        m.R(0)
        self.assertEqual(m.rec.calls, [['target', 'drawString', '1', 16, 30],
                                       ['target', 'drawString', 's4', 22, 30],
                                       ['target', 'drawString', '02', 28, 30]])

    def test_member_job_level(self):
        """Kind 5 selector 3: a mastered job (level ≥ 20) shows system string 105 — except while
        ``j.a:Z`` is set (the party-select list, a flag the decompile drops)."""
        m = MM.MenuModel(_mworld(_mlayout({0: (5, 3, 0, 0, 0, 0, 0, 0, 9)})), _mcase())
        m.u_mem = m.members[0]
        m.R(0)
        m.raw_level = True
        m.R(0)
        self.assertEqual([c[2] for c in m.rec.calls], ['s105', '20'])

    def test_party_select_empty_row(self):
        """Screen 14's list cursor sits 6 px lower on an empty row (``j.d[f147[4]] == -1``:
        present in the bytecode, missing from the decompile)."""
        lay = _mlayout({480: (0, 0, 0, 0, 0, 0, 0, 30, 0), 485: (0, 0, 0, 20, 0, 0, 0, 30, 0),
                        488: (0, 0, 40, 100, 0, 0, 0, 0, 0), 489: (0, 0, 50, 200, 0, 0, 0, 0, 0)}, 500)
        for empty, want in ((-1, 200 + 2 * 20 + 6), (3, 200 + 2 * 20)):
            l919 = [0] * 640
            l919[2] = empty
            case = _mcase({93: 14, 147: [0, 1, 0, 0, 2, 0], 113: 0},
                          {919: MM.sparse(l919), 915: 4, 997: 0, 998: [[0, -1, -1, -1, -1]] * 2})
            out = MM.run(_mworld(lay), case)
            self.assertFalse(out['err'])
            last = [c for c in out['list'] if c[1] == 'drawImage'][-1]
            self.assertEqual(last[3:6], [255, 50, want])

    def test_arrows(self):
        """``class_5.method_149``: shown with two or more members; the bob (field_95 & 6)."""
        m = MM.MenuModel(_mworld(_mlayout({})), _mcase({95: 2}, {997: 0, 998: [[0, 1, -1, -1, -1]] * 2}))
        m.m149(24, 0, 224, False)
        self.assertEqual([c[4:6] for c in m.rec.calls], [[1, 26], [0, 24], [225, 26], [224, 24]])


@unittest.skipUnless(os.path.isfile(MFIX), 'mobile_menu_vectors.json not exported')
class TestMobileVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MFIX) as fh:
            cls.doc = json.load(fh)

    def test_schema_and_worlds(self):
        self.assertEqual(self.doc['schema'], MM.SCHEMA)
        for seed, h in list(self.doc['world_sha256'].items())[:6]:    # the generator is pinned
            self.assertEqual(MM.world_hash(MM.synth_world(int(seed), self.doc['dims'])), h)
        screens = {v['case']['o']['93'] for v in self.doc['vectors']}
        self.assertTrue({0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 13, 14, 15} <= screens)

    def test_replay(self):
        bad = [i for i, v in enumerate(self.doc['vectors']) if not MM.replay(v, self.doc['dims'])[0]]
        self.assertEqual(bad, [], f'{len(bad)} Mobile menu vectors differ')


def _have_jvm():
    try:
        from ffd.mobile import jvm as MJ
    except ImportError:
        return False
    return MJ.available()


@unittest.skipUnless(_have_jvm(), 'needs Java + the user\'s FFL Mobile jar')
class TestMobileOracle(unittest.TestCase):
    def test_diff(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'mobile_menu_oracle.py'), '--n', '40',
                            '--seed', '4242'], capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
