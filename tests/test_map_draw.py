"""Tests for how the field draws a map layer (ffd.field.map_draw) and for MtxPrimitive /
DrawPrimitive (ffd.images.graphics3d).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — a 64×64 window over a 4×2 map with exact (power-of-two) matrices; the expected
              rows, runs, vertices and texcoords worked out by hand from docs/formats/maps.md
              "Drawing a layer" (not by running the model);
* vectors   — tests/fixtures/map_draw_vectors.json: synthetic maps and the GL calls of the
              ORIGINAL ARM64 routines (tools/mapdraw_oracle.py);
* oracle    — skip unless unicorn + pyelftools + libjniproxy.so.
"""

import json
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.field import chips as C  # noqa: E402
from ffd.field import map_draw as MD  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIXTURES = os.path.join(HERE, 'fixtures')
TILES = [0x001, 0x002, 0x003, 0x105,
         0x011, 0x000, 0x012, 0x013]


def hx(*vals):
    return struct.pack(f'<{len(vals)}f', *vals).hex()


def scene(tiles=TILES, wrap=(False, False), view=0, nearest=0, names=(3, 4), w=64.0, h=64.0):
    """DrawMapField's 2D set-up: the centred ortho, zoom 1, the camera at the window centre,
    and the exact inverses of the viewport / projection / modelview."""
    world = C.ChipWorld(4, 2, [C.Layer(True, False, False, wrap[0], wrap[1], list(tiles))])
    g = G.Graphics3D(m1=G.mat_ortho(-w / 2, w / 2, h / 2, -h / 2, 0.0, 1024.0))
    g.viewport, g.dest_h = (w, h), int(h)
    inv_vp = [2 / w, 0, 0, 0, 0, -2 / h, 0, 0, 0, 0, 1, 0, -1, 1, 0, 1]
    inv_proj = [w / 2, 0, 0, 0, 0, -h / 2, 0, 0, 0, 0, -512, 0, 0, 0, -512, 1]
    texs = [G.Tex(name=n, pw=512, ph=512, nearest=nearest) for n in names]
    mv = MD.MapView(world, (w, h), (w / 2, h / 2), view, inv_vp, inv_proj, None, texs)
    return mv, g


def draws(g):
    return [c for c in g.gl if c[0] == 'glDrawArrays']


class Layer(unittest.TestCase):
    def test_rows_columns_and_runs(self):
        # py = 32: rows −3 … 2; −3 and −2 end below the window (y > 64 after the flip), −1 … 2
        # are drawn (one row of margin each side).  Columns −1 … 3.  Outside the map: the clear
        # chip (none).  Row 0: chips 1, 2, 3 of sheet row 0 → one run; 0x105 → sheet 1.
        # Row 1: 0x11, a hole, 0x12 0x13 → two quads.
        mv, g = scene()
        self.assertEqual(MD.draw_map_chips(mv, g, 0, 0, 0),
                         [[0, 0, 3, 0], [1, 3, 1, 0], [0, 0, 1, 1], [0, 2, 2, 1]])

    def test_quad_vertices_and_half_texel_uvs(self):
        mv, g = scene()
        MD.draw_map_chips(mv, g, 0, 0, 0)
        p = mv.prims[0]
        # the 96-px run from x = 0·32 − 32 to + 96, y = 0 − 32 … 0, z 0; two triangles
        self.assertEqual(p.v[:18], [-32.0, -32.0, 0.0, 64.0, -32.0, 0.0, -32.0, 0.0, 0.0,
                                    64.0, -32.0, 0.0, 64.0, 0.0, 0.0, -32.0, 0.0, 0.0])
        u0, u1, v0, v1 = 32.5 / 512, 127.5 / 512, 0.5 / 512, 31.5 / 512
        self.assertEqual(p.t[:12], [u0, v0, u1, v0, u0, v1, u1, v0, u1, v1, u0, v1])

    def test_sheet_0_drawn_before_sheet_1(self):
        mv, g = scene()
        MD.draw_map_chips(mv, g, 0, 0, 0)
        d = draws(g)
        self.assertEqual([c[3] for c in d], [18, 6])           # 3 quads, then 1
        self.assertTrue(d[1][4]['t'].startswith(hx((5 * 32 + 0.5) / 512, 0.5 / 512)))

    def test_scroll_offsets_move_the_camera(self):
        mv, g = scene()
        q = MD.draw_map_chips(mv, g, 0, 32, 0)                  # one cell right: x 0 … 4
        self.assertEqual(q[:2], [[0, 0, 3, 0], [1, 3, 1, 0]])
        self.assertEqual(mv.prims[0].v[0], -64.0)               # 0·32 − (32 + 32)

    def test_wrapping_layer(self):
        # x = (c0 + W + k) mod W: column −1 shows cell 3, rows −1 / 2 show rows 1 / 0.
        # Row −1: 0x13 | 0x11 | hole | 0x12 0x13; row 0: 0x105 | 0x1 0x2 0x3 | 0x105
        mv, g = scene(wrap=(True, True))
        q = MD.draw_map_chips(mv, g, 0, 0, 0)
        self.assertEqual(q[:6], [[0, -1, 1, -1], [0, 0, 1, -1], [0, 2, 2, -1],
                                 [1, -1, 1, 0], [0, 0, 3, 0], [1, 3, 1, 0]])
        self.assertEqual(sorted({x[3] for x in q}), [-1, 0, 1, 2])

    def test_filters(self):
        for view, nearest, f in ((0, 1, MD.LINEAR), (1, 0, MD.LINEAR), (1, 1, MD.NEAREST)):
            mv, g = scene(view=view, nearest=nearest)
            MD.draw_map_chips(mv, g, 0, 0, 0)
            self.assertEqual([[t.min_filter, t.mag_filter] for t in mv.tex], [[f, f]] * 2)
            self.assertIn(['glTexParameteri', G.GL_TEXTURE_2D, 0x2801, f], g.gl)

    def test_texture_without_name_is_not_bound(self):
        mv, g = scene(names=(0, 4))
        MD.draw_map_chips(mv, g, 0, 0, 0)
        self.assertEqual(mv.tex[0].min_filter, 0)
        self.assertEqual([c for c in g.gl if c[0] == 'glTexParameteri'][0][3], MD.LINEAR)
        self.assertEqual(sum(c == ['glBindTexture', G.GL_TEXTURE_2D, 4] for c in g.gl), 2)

    def test_empty_layer_draws_nothing(self):
        mv, g = scene(tiles=[0] * 8)
        self.assertEqual(MD.draw_map_chips(mv, g, 0, 0, 0), [])
        self.assertEqual(draws(g), [])

    def test_too_wide_a_view_is_refused(self):
        mv, g = scene(w=8192.0)
        with self.assertRaises(ValueError):
            MD.draw_map_chips(mv, g, 0, 0, 0)


class Primitives(unittest.TestCase):
    def test_capacity_and_flags(self):
        p = G.Primitive(flags=2, cap=2)
        for k in range(3):
            p.vertex3f(k, 0, 0)
            p.texcoord2f(0.5, 0.5)                              # no texcoords: flag bit 0 clear
            p.color4d(300, -1, 2, 3)
        self.assertEqual(p.v, [0.0, 0.0, 0.0, 1.0, 0.0, 0.0])
        self.assertEqual((p.t, p.c), ([], [44, 255, 2, 3, 44, 255, 2, 3]))

    def test_draw_counts_the_shortest_array(self):
        g = G.Graphics3D()
        p = G.Primitive(mode=5)
        for k in range(4):
            p.vertex3f(k, 0, 0)
        p.texcoord2f(0, 0)
        p.texcoord2f(1, 1)
        g.draw_primitive(p)
        d = draws(g)[0]
        self.assertEqual(d[1:4], [5, 0, 2])
        self.assertEqual(g.gl[-2:], [['glDisable', G.GL_TEXTURE_2D],
                                     ['glTexEnvi', 0x2300, 0x2200, G.GL_MODULATE]])


class Vectors(unittest.TestCase):
    def test_vectors(self):
        with open(os.path.join(FIXTURES, 'map_draw_vectors.json')) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], MD.SCHEMA)
        self.assertEqual({v['case'] for v in data['vectors']}, set(MD.FAMILIES))
        bad = [(k, v['case']) for k, v in enumerate(data['vectors']) if not MD.replay(v)[0]]
        self.assertEqual(bad, [])
        self.assertGreater(len(data['vectors']), 200)


try:
    import mapdraw_oracle as MO
except Exception:                                                   # pragma: no cover
    MO = None


@unittest.skipUnless(MO is not None and MO.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        import random
        o = MO.MapDrawOracle(SO)
        for fam in MD.FAMILIES:
            r = random.Random(f'unittest:{fam}')
            for _ in range(4):
                got, exp = MO.run(o, MO.GEN[fam](r))
                self.assertEqual(got, exp, fam)


if __name__ == '__main__':
    unittest.main()
