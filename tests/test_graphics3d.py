"""Tests for what MtxGraphics3D hands to OpenGL ES (ffd.images.graphics3d).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built programs; expected GL calls worked out by hand from
              docs/formats/effects.md §4.2 (not by running the model);
* vectors   — tests/fixtures/graphics3d_vectors.json: synthetic programs and the GL calls of the
              ORIGINAL ARM64 routines (tools/gl_oracle.py); the ones marked ``sine`` replay only
              with the sine table of a libjniproxy.so (FFD_LIBJNIPROXY=...);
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

from ffd.effects.keyframe import SineTable  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIXTURES = os.path.join(HERE, 'fixtures')


def hx(*vals):
    return struct.pack(f'<{len(vals)}f', *vals).hex()


def ident():
    return [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


class Matrices(unittest.TestCase):
    def test_translate_loads_and_skips_zero(self):
        g = G.Graphics3D()
        g.translate(0.0, 0.0, 0.0)
        self.assertEqual(g.gl, [])
        g.translate(1.0, 2.0, 3.0)
        m = ident()
        m[12:15] = [1.0, 2.0, 3.0]
        self.assertEqual(g.gl, [['glLoadMatrixf', hx(*m)]])

    def test_push_pop_restores_both_matrices(self):
        g = G.Graphics3D()
        g.push_matrix()
        g.scale(2.0, 2.0, 1.0, 1.0)
        g.pop_matrix()
        self.assertEqual([c[0] for c in g.gl],
                         ['glPushMatrix', 'glLoadMatrixf', 'glMatrixMode', 'glLoadMatrixf',
                          'glMatrixMode', 'glLoadMatrixf', 'glMatrixMode', 'glPopMatrix'])
        self.assertEqual(g.gl[2], ['glMatrixMode', 0x1700])
        self.assertEqual(g.gl[3], ['glLoadMatrixf', hx(*ident())])
        self.assertEqual((g.mode, g.depth), (0, 0))

    def test_push_past_eight_only_counts(self):
        g = G.Graphics3D()
        for _ in range(9):
            g.push_matrix()
        g.translate(5.0, 0.0, 0.0)
        g.gl.clear()
        g.pop_matrix()                       # depth 9 → 8: nothing restored
        self.assertEqual(g.gl, [['glMatrixMode', 0x1700], ['glPopMatrix']])
        self.assertEqual(g.m[0][12], 5.0)
        g.pop_matrix()                       # 8 → 7: slot 7 restored
        self.assertEqual(g.m[0][12], 0.0)

    def test_flip(self):
        g = G.Graphics3D()
        g.flip(0)
        self.assertEqual(g.gl, [])
        g.flip(1)
        self.assertEqual(g.m[0][0], -1.0)
        g.flip(8)                            # outside 1..7: an identity multiply, still loaded
        self.assertEqual(len(g.gl), 2)

    def test_2d_mode(self):
        g = G.Graphics3D()
        g.set_2d_mode_matrix(640.0, 384.0)
        self.assertEqual(g.mode, 0)
        p = g.m[1]
        self.assertAlmostEqual(p[0], 2 / 640)
        self.assertAlmostEqual(p[5], -2 / 384)
        self.assertEqual((p[12], p[13]), (-1.0, 1.0))


class State(unittest.TestCase):
    def test_blend_mode_is_cached(self):
        g = G.Graphics3D(blend=0)
        g.set_blend_mode(2)
        g.set_blend_mode(2)
        g.set_blend_mode(0)
        self.assertEqual(g.gl, [['glEnable', 0xbe2], ['glBlendFunc', 0x302, 1],
                                ['glAlphaFunc', 0x204, '0ad7233c'], ['glDisable', 0xbe2]])

    def test_line_width_scale_only_above_one(self):
        g = G.Graphics3D(line=2.0)
        g.set_line_width(0.5)
        g.set_line_width(2.0)
        self.assertEqual(g.gl, [['glLineWidth', hx(0.5)], ['glLineWidth', hx(4.0)]])

    def test_env_colour_mode_2_clamps_upward(self):
        # mode 2 adds and then takes max(1, ·): every channel below 1 becomes 1
        g = G.Graphics3D(env=G.GL_MODULATE, ecm=2, ec=(0.25, 0.25, 0.25, 0.5))
        t = G.Tex(name=3)
        g.bind_texture_colour(t, [0.5, 0.5, 0.5, 0.5])
        self.assertEqual(g.gl[1], ['glTexEnvi', 0x2300, 0x2200, 0xbe2])
        self.assertEqual(g.gl[2], ['glTexEnvfv', 0x2300, 0x2201, hx(1.0, 1.0, 1.0, 1.0)])
        self.assertEqual(g.gl[3], ['glColor4f', hx(0.0, 0.0, 0.0, 0.5)])   # the additive colour

    def test_plain_bind_uses_the_texture_env(self):
        g = G.Graphics3D(env=G.GL_MODULATE)
        g.bind_texture_colour(G.Tex(name=3), [1.0, 0.5, 0.25, 1.0])
        self.assertEqual(g.gl, [['glBindTexture', 0xde1, 3],
                                ['glColor4f', hx(1.0, 0.5, 0.25, 1.0)]])


class Images(unittest.TestCase):
    def draw(self, orient=0, anchor=9):
        g = G.Graphics3D(env=G.GL_MODULATE)
        g.draw_image_ex(G.Tex(name=5, pw=64, ph=64), 0.0, 0.0, 32.0, 16.0, 0.0, 0.0, 32.0, 16.0,
                        orient, 0xffffffff, anchor)
        return [c for c in g.gl if c[0] == 'glDrawArrays'][0][4]

    def test_quad_and_uvs(self):
        a = self.draw()
        self.assertEqual(a['v'], hx(0, 0, 32, 0, 0, 16, 32, 16))
        self.assertEqual(a['t'], hx(0, 0, 0.5, 0, 0, 0.25, 0.5, 0.25))

    def test_anchor_centre(self):
        self.assertEqual(self.draw(anchor=0x12)['v'], hx(-16, -8, 16, -8, -16, 8, 16, 8))

    def test_orientation_1_mirrors_x(self):
        self.assertEqual(self.draw(orient=1)['v'], hx(32, 0, 0, 0, 32, 16, 0, 16))

    def test_no_texture_name_no_calls(self):
        g = G.Graphics3D()
        g.draw_image_ex(G.Tex(name=0), 0, 0, 8, 8, 0, 0, 8, 8, 0, -1, 9)
        self.assertEqual(g.gl, [])


class Shapes(unittest.TestCase):
    def test_native_fill_circle_colour_order(self):
        # Original FillCircle GL arrays (2026-11-21); the former §3.4 labels
        # contradicted both the ARM trace and this already-correct model.
        g = G.Graphics3D(SineTable.approximate())
        g.fill_circle_c(0, 0, 40.0, 0xff8040c0, 0xff804000, 16)
        draw = next(x for x in g.gl if x[0] == 'glDrawArrays')
        colours = struct.unpack('<72f', bytes.fromhex(draw[4]['c']))
        self.assertEqual(draw[1:4], [6, 0, 18])
        self.assertEqual(colours[:4], (1.0, 0.501960813999176, 0.250980406999588, 0.7529411911964417))
        self.assertTrue(all(alpha == 0 for alpha in colours[7::4]))

    def test_rect_outline_is_inset(self):
        g = G.Graphics3D()
        g.draw_rect(0, 0, 10, 10)
        self.assertEqual(g.gl[-1][4]['v'], hx(0.25, 0.25, 0, 9.75, 0.25, 0, 9.75, 9.75, 0,
                                              0.25, 9.75, 0))

    def test_fan_steps_22_5_degrees(self):
        g = G.Graphics3D(SineTable.approximate())
        g.fill_circle(0, 0, 100.0, 4)        # a quarter: 0°, 22.5°, 45°, 67.5°, closed
        v = struct.unpack('<18f', bytes.fromhex(g.gl[-1][4]['v']))
        self.assertEqual(g.gl[-1][3], 6)
        self.assertAlmostEqual(v[9], 100 * 0.7071, delta=0.1)     # point 2 = 45°
        self.assertEqual(v[15:18], v[3:6])                        # the rim closes


class Vectors(unittest.TestCase):
    def test_vectors(self):
        with open(os.path.join(FIXTURES, 'graphics3d_vectors.json')) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], G.SCHEMA)
        self.assertEqual({v['case'] for v in data['vectors']}, set(G.FAMILIES))
        sine = None
        if os.path.isfile(SO):
            with open(SO, 'rb') as fh:
                sine = SineTable.from_so(fh.read())
        bad, ran = [], 0
        for k, v in enumerate(data['vectors']):
            ok, _ = G.replay(v, sine)
            if ok is None:
                self.assertTrue(v['sine'])
                continue
            ran += 1
            if not ok:
                bad.append((k, v['case']))
        self.assertEqual(bad, [])
        self.assertGreater(ran, 100)


try:
    import gl_oracle as GO
except Exception:                                                   # pragma: no cover
    GO = None


@unittest.skipUnless(GO is not None and GO.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        import random
        o = GO.GLOracle(SO)
        for fam in G.FAMILIES:
            r = random.Random(f'unittest:{fam}')
            for _ in range(4):
                got, exp = GO.run(o, GO.GEN[fam](r))
                self.assertEqual(got, exp, fam)


if __name__ == '__main__':
    unittest.main()
