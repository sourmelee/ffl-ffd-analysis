"""Tests for how the field draws a chara (ffd.field.chara_draw) and for UnProjectRatio1 /
SetScissor / ResetScissor (ffd.images.graphics3d).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — a 4 × 4 map, one chara with a one-part animation and exact (power-of-two)
              matrices; the screen points, alphas, wading split and scissor rectangles worked
              out by hand from docs/formats/maps.md "Drawing a chara" (not by running the model);
* vectors   — tests/fixtures/chara_draw_vectors.json: synthetic scenes and the GL calls of the
              ORIGINAL ARM64 routines (tools/charadraw_oracle.py); the ones marked ``sine``
              replay only with the sine table of a libjniproxy.so (FFD_LIBJNIPROXY=...);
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

from ffd.effects import anime as A  # noqa: E402
from ffd.effects.keyframe import SineTable  # noqa: E402
from ffd.field import chara_draw as CD  # noqa: E402
from ffd.field import chips as C  # noqa: E402
from ffd.field import draw_order as DO  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIXTURES = os.path.join(HERE, 'fixtures')


def record():
    """One image, one 16 × 24 sprite, one animation of one key with one part at (−8, −24)."""
    sec0 = struct.pack('<Ihh', 1, 1, 1) + struct.pack('<hh', 0, 0)
    sprites = struct.pack('<5h', 0, 0, 0, 16, 24)
    anims = struct.pack('<4i', 1, 0, 0, 0)
    keys = struct.pack('<hhi', 10, 1, 0)
    parts = struct.pack('<6h', 0, -8, -24, 1, 1, 0) + b'\xff' * 4 + struct.pack('<f', 0.0)
    offs, body = [], b''
    for s in (sec0, sprites, anims, b'', keys, parts):
        offs.append(24 + len(body))
        body += s
    return struct.pack('<6i', *offs) + body


def ctrl_bytes(colour=0xffffffff):
    c = bytearray(A.CTRL_SIZE)
    c[A.C_VISIBLE] = 1
    for off in (A.C_SCALE2, A.C_SCALE2 + 4, A.C_SCALE2 + 8, A.C_SCALE1, A.C_SCALE1 + 4,
                A.C_SCALE1 + 8):
        struct.pack_into('<f', c, off, 1.0)
    struct.pack_into('<i', c, A.C_OVERRIDE, -1)
    struct.pack_into('<I', c, A.C_COLOUR, colour)
    return bytes(c)


def scene(flags=0, view=0, height=0, px=48, py=16, cx=1, cy=0, wrap=False, cam=(0.0, 0.0),
          chflags=0xc00, level=4, den=4, zoom=(1.0, 1.0, 1.0), fade=(0.0, 0.0, 0.0)):
    rec = [[[0] * 11 for _ in range(256)] for _ in range(2)]
    rec[0][1][2] = flags
    const = bytearray(0x100)
    const[CD.ALPHA_DEN] = den
    world = C.ChipWorld(4, 4, [C.Layer(True, False, False, wrap, False, [1] * 16)],
                        records=rec, const=bytes(const))
    ch = DO.Chara(chflags, 0, cx, cy, height, 0, 0, 0, px, py, 0)
    sc = DO.Scene(world, view, cam=cam, charas={0: ch})
    tex = G.Tex(name=5, pw=64, ph=64, nearest=1)
    ct = CD.Ctrl(ctrl_bytes(), record(), 0, [tex, None])
    sh = CD.Ctrl(ctrl_bytes(), record(), 0, [G.Tex(name=6, pw=64, ph=64), None])
    return CD.CharaView(sc, (640.0, 384.0), zoom, fade, {0: (0, level)}, {0: ct}, {0: sh}), ch


def rect():
    return (-8.0, -24.0, 16.0, 24.0)


class ScreenPoint(unittest.TestCase):
    def test_basic(self):
        # x = +0x34 + px − (scroll + camera) = 48; y = py + 16 = 32; alpha 4 · 255 / 4
        cv, ch = scene()
        self.assertEqual(CD.screen_point(cv, ch, rect()), (48, 32, 255, 0))

    def test_alpha_levels(self):
        cv, ch = scene(level=2)
        self.assertEqual(CD.screen_point(cv, ch, rect())[2], 127)       # 510 / 4
        cv, ch = scene(den=0)
        self.assertEqual(CD.screen_point(cv, ch, rect())[2], 0)         # no level count

    def test_height_lifts_only_in_2d(self):
        cv, ch = scene(height=10)
        self.assertEqual(CD.screen_point(cv, ch, rect())[1], 22)
        cv, ch = scene(height=10, view=1)
        self.assertEqual(CD.screen_point(cv, ch, rect())[1], 32)        # height becomes z

    def test_hidden_and_wading_cells(self):
        cv, ch = scene(flags=0x40)
        self.assertIsNone(CD.screen_point(cv, ch, rect()))
        cv, ch = scene(flags=0x100)
        self.assertEqual(CD.screen_point(cv, ch, rect())[3], 1)
        cv, ch = scene(flags=0x100, height=16)                           # high enough: dry
        self.assertEqual(CD.screen_point(cv, ch, rect())[3], 0)

    def test_cull_by_the_screen_width(self):
        cv, ch = scene(px=649)                                           # 649 − 8 > 640
        self.assertIsNone(CD.screen_point(cv, ch, rect()))
        cv, ch = scene(px=648)                                           # 648 − 8 = 640: kept
        self.assertIsNotNone(CD.screen_point(cv, ch, rect()))

    def test_wrap_seam(self):
        # W = 4 → 128 px; x = (120 + 128) mod 128 + 600 = 720, off the right side; the seam
        # point ((120 + 16 + 128) mod 128) + 600 − 16 = 592 is on the screen and is kept
        cv, ch = scene(px=120, cx=3, wrap=True, cam=(-600.0, 0.0))
        self.assertEqual(CD.screen_point(cv, ch, rect())[0], 592)
        cv, ch = scene(px=120, cx=3, wrap=False, cam=(-600.0, 0.0))
        self.assertIsNone(CD.screen_point(cv, ch, rect()))


class Drawing(unittest.TestCase):
    def gfx(self, m1=None):
        g = G.Graphics3D(m1=m1)
        g.viewport, g.ratio = (640.0, 384.0), (1.0, 1.0)
        return g

    def test_body_colour_and_position(self):
        cv, ch = scene(level=2)
        g = self.gfx()
        self.assertEqual(CD.draw_chara(cv, g, ch), (48, 32, 127, 0))
        ct = cv.ctrls[0]
        self.assertEqual(struct.unpack_from('<I', ct.c, A.C_COLOUR)[0], 0xffffff7f)
        self.assertEqual(bytes(ct.c[A.C_POS:A.C_POS + 12]), bytes(12))
        t = G.mat_translate(48.0, 32.0, 0.0)
        self.assertEqual(g.gl[:2], [['glPushMatrix'], ['glLoadMatrixf', G._arr(t)]])
        self.assertEqual(len([c for c in g.gl if c[0] == 'glDrawArrays']), 1)

    def test_shadow_first_at_half_alpha(self):
        cv, ch = scene(chflags=0xc08)
        g = self.gfx()
        CD.draw_chara(cv, g, ch)
        self.assertEqual(struct.unpack_from('<I', cv.shadows[0].c, A.C_COLOUR)[0], 0xffffff7f)
        binds = [c[2] for c in g.gl if c[0] == 'glBindTexture']
        self.assertEqual(binds[:1], [6])                                 # the shadow's sheet
        self.assertEqual(len([c for c in g.gl if c[0] == 'glDrawArrays']), 2)

    def test_zoom_undone_unless_flag_0x20(self):
        scaled = G._arr(G.mat_mul(G.mat_translate(48.0, 32.0, 0.0),
                                  G.mat_scale(0.5, 0.5, 1.0, 1.0)))
        for chflags, loaded in ((0xc00, True), (0xc20, False)):
            cv, ch = scene(chflags=chflags, zoom=(2.0, 2.0, 1.0))
            g = self.gfx()
            CD.draw_chara(cv, g, ch)
            self.assertEqual(g.gl[2] == ['glLoadMatrixf', scaled], loaded)

    def test_filters(self):
        for view, f in ((0, CD.LINEAR), (1, CD.NEAREST)):
            cv, ch = scene(view=view)
            CD.draw_chara(cv, self.gfx(), ch)
            t = cv.ctrls[0].tex[0]
            self.assertEqual((t.min_filter, t.mag_filter), (f, f))

    def test_3d_fade(self):
        # a = 0, b = 200 → m = 100; s = 50; range 50; w = 70 (m1[15]) → (50 − 20) / 50 · 255
        m1 = G.identity()
        m1[15] = 70.0
        cv, ch = scene(view=1, fade=(0.0, 200.0, 0.0), level=4)
        CD.draw_chara(cv, self.gfx(m1), ch)
        self.assertEqual(struct.unpack_from('<I', cv.ctrls[0].c, A.C_COLOUR)[0], 0xffffff99)

    def test_wading_split(self):
        # m1: y' = 1 − y / 128.  Anchor (48, 112); the water line (0, −16) → y 96 → 0.25 →
        # window y 192 + 48 = 240 → 144 from the top.  Half alpha below, full above.
        m1 = G.identity()
        m1[5], m1[13] = -1.0 / 128, 1.0
        cv, ch = scene(flags=0x100, py=96)
        g = self.gfx(m1)
        CD.draw_chara(cv, g, ch)
        self.assertEqual([c for c in g.gl if c[0] == 'glScissor'],
                         [['glScissor', 0, 0, 640, 240], ['glScissor', 0, 239, 640, 145]])
        self.assertEqual(len([c for c in g.gl if c[0] == 'glDrawArrays']), 2)
        self.assertEqual((g.scissor_on, g.scissor_rect[0]), (0, (0.0, 0.0, 640.0, 145.0)))


class Graphics(unittest.TestCase):
    def test_scissor_in_viewport_pixels(self):
        g = G.Graphics3D()
        g.viewport, g.ratio = (1280.0, 768.0), (0.5, 0.5)
        g.set_scissor(10, 20, 100, 50)
        g.reset_scissor()
        self.assertEqual(g.gl, [['glEnable', G.GL_SCISSOR_TEST], ['glScissor', 20, 628, 200, 100],
                                ['glDisable', G.GL_SCISSOR_TEST]])
        self.assertEqual(g.scissor_rect[0], (10.0, 20.0, 100.0, 50.0))

    def test_unproject_ratio1(self):
        m1 = G.identity()
        m1[15] = 2.0
        g = G.Graphics3D(m1=m1)
        self.assertEqual(g.unproject_ratio1((4.0, 6.0, 8.0)), [2.0, 3.0, 4.0, 2.0])


class Vectors(unittest.TestCase):
    def test_vectors(self):
        with open(os.path.join(FIXTURES, 'chara_draw_vectors.json')) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], CD.SCHEMA)
        self.assertEqual({v['case'] for v in data['vectors']}, set(CD.FAMILIES))
        sine = None
        if os.path.isfile(SO):
            with open(SO, 'rb') as fh:
                sine = SineTable.from_so(fh.read())
        bad, ran = [], 0
        for k, v in enumerate(data['vectors']):
            ok, _ = CD.replay(v, sine)
            if ok is None:
                self.assertTrue(v['state']['sine'])
                continue
            ran += 1
            if not ok:
                bad.append((k, v['case']))
        self.assertEqual(bad, [])
        self.assertGreater(ran, 250)


try:
    import charadraw_oracle as MO
except Exception:                                                   # pragma: no cover
    MO = None


@unittest.skipUnless(MO is not None and MO.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        import random
        o = MO.CharaDrawOracle(SO)
        for fam in CD.FAMILIES:
            r = random.Random(f'unittest:{fam}')
            for _ in range(4):
                got, exp = MO.run(o, MO.GEN[fam](r))
                self.assertEqual(got, exp, fam)


if __name__ == '__main__':
    unittest.main()
