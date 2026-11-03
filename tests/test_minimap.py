"""Tests for the field mini-map (0.36.0).  Android: ``ffd.field.minimap`` (``FieldClass``'s
mini-map: the view, the wrap, the image's four rectangles, the backing, the marks); replay
``ffd.field.minimap_vectors``.  Mobile: ``ffd.mobile.minimap`` (``class_10``'s picture, view and
draw).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases from docs/formats/maps.md "Minimap";
* vectors   — tests/fixtures/minimap_vectors.json (synthetic GameClass + FieldClass worlds and
              what the original ARM routines did, tools/minimap_oracle.py) and
              tests/fixtures/mobile_minimap_vectors.json (synthetic states written into the user's
              jar, tools/mobile_screen_oracle.py --part minimap --minimap-export);
* oracle    — skip unless unicorn + pyelftools + capstone + libjniproxy.so / Java + the jar.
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

from ffd.field import minimap as MM  # noqa: E402
from ffd.field import minimap_vectors as MV  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402
from ffd.menus import mem as M  # noqa: E402
from ffd.mobile import draw_queue as DQ  # noqa: E402
from ffd.mobile import minimap as MP  # noqa: E402
from ffd.text import tokens as T  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIX = os.path.join(HERE, 'fixtures', 'minimap_vectors.json')
MFIX = os.path.join(HERE, 'fixtures', 'mobile_minimap_vectors.json')


def _minimap(W, H, loop_x=False, loop_y=False):
    mem = M.Mem()
    mem.map(M.GC_BASE, M.GC_SIZE)
    mem.map(MM.FC, MM.FC_SIZE)
    pool = M.Pool(mem, M.TABLE_BASE, 0x8000)
    game = T.Game(mem, M.GC_BASE, lambda n: 0, lambda k, n: 0, lambda s: 8 * len(s))
    mm = MM.MiniMap(game, G.Graphics3D(None), lambda: 0, lambda: 0, {})
    mem.w32(MM.FC + MM.F_W, W)
    mem.w32(MM.FC + MM.F_H, H)
    layers = pool.alloc(0x28)
    mem.w8(layers + 3, int(loop_x))
    mem.w8(layers + 4, int(loop_y))
    mem.w64(MM.FC + MM.F_LAYERS, layers)
    mem.w32(MM.FC + MM.F_LAYER_N, 1)
    return mm, mem


def _look(mem, x, y):
    ch = MM.FC + MM.CHARAS
    mem.w32(MM.FC + MM.F_LOOK, 0)
    mem.w32(ch + 0xc, x)
    mem.w32(ch + 0x10, y)


def _rects(mem):
    return [[mem.s32(MM.FC + MM.F_RECTS + 0x18 * k + 4 * j) for j in range(6)] for k in range(4)]


# ============================================================================ Android
class TestView(unittest.TestCase):
    def test_narrow_map_from_zero(self):
        """``MoveMiniMap``: a non-looping axis under 60 cells shows from 0; else 30 cells each
        side of the chara the camera looks at."""
        mm, mem = _minimap(42, 200)
        _look(mem, 18, 100)
        mm.move()
        self.assertEqual(mm.view(), [0, 70, 42, 130])

    def test_start_centres_small_maps(self):
        """``GetMiniMapStartX`` / ``Y``: (6, 6) or (514, 0x34) plus half of what the map lacks of 60."""
        mm, mem = _minimap(40, 61)
        self.assertEqual((mm.start_x(), mm.start_y()), (16, 6))
        mm.globals['g_FiledMiniMapPosition'] = 1
        self.assertEqual((mm.start_x(), mm.start_y()), (524, 0x34))

    def test_distance_wraps(self):
        """On a looping axis a cell is counted across the wrap; else from the view's start."""
        mm, mem = _minimap(100, 100, loop_x=True)
        view = [90, 0, 150, 60]
        self.assertEqual(mm.distance(0, view, 95), 5)
        self.assertEqual(mm.distance(0, view, 10), 20)          # 100 + 10 − 90
        self.assertEqual(mm.distance(1, view, 10), 10)


class TestFloor(unittest.TestCase):
    def test_four_rectangles_across_the_wrap(self):
        """``GetMiniMapFloorPositions``: a view past the right edge of a 100-cell looping map is
        the image's columns 70..99 then 0..29."""
        mm, mem = _minimap(100, 100, loop_x=True)
        for k, v in enumerate((70, 10, 130, 70)):
            mem.w32(MM.FC + MM.F_VIEW + 4 * k, v)
        mm.floor_positions()
        self.assertEqual(_rects(mem), [[0, 0, 30, 60, 70, 10], [30, 0, 30, 60, 0, 10],
                                       [0, 60, 30, 0, 70, 0], [30, 60, 30, 0, 0, 0]])

    def test_past_a_flat_edge_is_dropped(self):
        """The same view on a map that does not loop: the part after the edge has no size."""
        mm, mem = _minimap(100, 100)
        for k, v in enumerate((70, 10, 130, 70)):
            mem.w32(MM.FC + MM.F_VIEW + 4 * k, v)
        mm.floor_positions()
        self.assertEqual(_rects(mem)[1][2:4], [0, 0])


@unittest.skipUnless(os.path.isfile(FIX), 'minimap_vectors.json not exported')
class TestVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIX) as fh:
            cls.doc = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.doc['schema'], MV.SCHEMA)
        self.assertEqual({v['case'] for v in self.doc['vectors']}, set(MV.FAMILIES))

    def test_replay(self):
        for i, vec in enumerate(self.doc['vectors']):
            ok, got = MV.replay(vec)
            self.assertTrue(ok, f"vector {i} ({vec['case']}): {vec['args']['ops']}")


# ============================================================================ Mobile
class TestMobile(unittest.TestCase):
    def test_view(self):
        """``method_180`` (3D field): 40 cells each side of the camera chara; from 0 on a
        non-looping axis under 80."""
        self.assertEqual(MP.move(256, 50, 0, 100, 20), [60, 0, 140, 50])
        self.assertEqual(MP.move(256, 50, MP.LOOP_Y, 100, 20), [60, -5, 140, 45])

    def test_point_one_cell_before(self):
        """``method_527``: a 1 × 1 mark covers the cell before and the cell itself (2 px)."""
        const = bytearray(1024)
        const[184:187] = bytes((10, 20, 30))
        s = MP.MiniMapState(100, 100, 0, [0, 0, 80, 80], [[0] * 6] * 4, 100, 61, bytes(const))
        q = DQ.DrawQueue()
        MP.point(s, q, 0, 10, 20, 1, 1)
        self.assertEqual(q.view()[0][:2], [5, 6])
        e = q.entries[0]
        self.assertEqual((e.x, e.y, e.a, e.b), (152 + 9, 232 + 19, 2, 2))


@unittest.skipUnless(os.path.isfile(MFIX), 'mobile_minimap_vectors.json not exported')
class TestMobileVectors(unittest.TestCase):
    def test_replay(self):
        with open(MFIX) as fh:
            doc = json.load(fh)
        self.assertEqual(doc['schema'], MP.SCHEMA)
        for i, vec in enumerate(doc['vectors']):
            ok, got = MP.replay(vec)
            self.assertTrue(ok, f"vector {i} ({vec['family']})")


def _have_arm():
    try:
        import unicorn  # noqa: F401
        import elftools  # noqa: F401
        import capstone  # noqa: F401
    except ImportError:
        return False
    return os.path.isfile(SO)


def _have_jvm():
    from ffd.mobile import jvm as MJ
    return MJ.available()


@unittest.skipUnless(_have_arm(), 'needs unicorn + pyelftools + capstone + libjniproxy.so')
class TestOracle(unittest.TestCase):
    def test_diff(self):
        env = dict(os.environ, FFD_LIBJNIPROXY=SO)
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'minimap_oracle.py'), 'diff', '--n', '4',
                            '--seed', 'unittest'], capture_output=True, text=True, env=env, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


@unittest.skipUnless(_have_jvm(), "needs Java + the user's FFL Mobile jar")
class TestMobileOracle(unittest.TestCase):
    def test_diff(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'mobile_screen_oracle.py'), '--part',
                            'minimap', '--n', '30', '--seed', '4243'], capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
