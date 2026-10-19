"""Tests for ffd.images.texture: how the Android engine loads ICP / INP files into textures.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built files and Java pixel arrays; expected values worked out by hand from
              docs/formats/sprites.md "ICP container" (not by running the model), plus the
              toolkit's ICP encoder read back the engine's way;
* vectors   — tests/fixtures/texture_vectors.json: synthetic inputs and the outputs of the
              ORIGINAL ARM64 routines (tools/texture_oracle.py);
* oracle    — skip unless unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY=...).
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

from ffd.images import texture as T  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
VECTORS = os.path.join(HERE, 'fixtures', 'texture_vectors.json')

try:
    from PIL import Image
except ImportError:                                                 # pragma: no cover
    Image = None


def argb(a, r, g, b):
    return T._s32(a << 24 | r << 16 | g << 8 | b)


class Basics(unittest.TestCase):
    def test_upper_2pow(self):
        self.assertEqual([T.calc_upper_2pow(n) for n in (-3, 0, 1, 2, 3, 4, 5, 17, 1024, 1025)],
                         [2, 2, 2, 2, 4, 4, 8, 32, 1024, 2048])

    def test_uv_uses_the_physical_size(self):
        t = T.Texture()
        t.w32(T.T_NAME, 3)
        t.w32(T.T_W, 40)
        t.w32(T.T_PW, 64)
        t.w32(T.T_PH, 32)
        self.assertEqual(T.calc_image_draw_uv(t, 16.7, 8.0, 16.0, 8.0),
                         [0.25, 0.25, 0.5, 0.25, 0.25, 0.5, 0.5, 0.5])
        t.w32(T.T_NAME, 0)
        self.assertIsNone(T.calc_image_draw_uv(t, 0, 0, 1, 1))


class Loaders(unittest.TestCase):
    def test_icp_marker_permutation(self):
        # retail marker: pixel 0 = (R, G, B) (2, 1, 0) → the packed bytes are B, G, R
        java = [2, 1, argb(255, 2, 1, 0), argb(255, 0x30, 0x20, 0x10)]
        buf, size = T.load_icp_data_buffer(b'x', T.GL(java=java))
        self.assertEqual(size, 8)
        self.assertEqual(bytes(buf[:6]), bytes((0, 1, 2, 0x10, 0x20, 0x30)))
        # B ≥ 0x80 hands packed byte 0 to slot 3 (alpha); G, R, A name slots 0, 1, 2
        m = argb(2, 1, 0, 0x80)                         # bytes B, G, R, A = 0x80, 0, 1, 2
        java = [2, 1, m, argb(0x44, 0x33, 0x22, 0x11)]
        buf, _ = T.load_icp_data_buffer(b'x', T.GL(java=java))
        self.assertEqual(bytes(buf[3:6]), bytes((0x22, 0x33, 0x44)))

    def test_icp_texture_fields_and_flag(self):
        head = b'ICP' + bytes([0xfe]) + struct.pack('<4h', 3, 2, 4, 2)
        java = [64, 6, argb(255, 2, 1, 0)] + [argb(255, 1, 2, 3)] * (64 * 6 - 1)
        t = T.Texture()
        gl = T.GL(names=[9], java=java)
        self.assertEqual(T.load_texture_from_icp_buffer(t, head + b'png', gl), 1)
        self.assertEqual(struct.unpack_from('<4i', t.b, T.T_W), (3, 2, 4, 2))
        self.assertEqual((t.u32(T.T_KIND), t.b[T.T_FLAG], t.u32(T.T_MIN)), (2, 0, T.GL_LINEAR))
        self.assertIn(('glCompressedTexImage2D', 0xde1, 0, 0x8b96, 4, 2, 0, 8 + 0x400), gl.calls)
        self.assertEqual(gl.calls[0], ('NewByteArray', 3))           # the bytes after the header

    def test_inp_rows_at_power_of_two_stride(self):
        java = [3, 2] + [argb(0xa0 + k, k, 2 * k, 3 * k) for k in range(6)]
        t = T.Texture()
        data = b'INX' + bytes([1]) + b'png'                           # byte 2 is not checked
        self.assertEqual(T.load_texture_from_icp_buffer(t, data, T.GL(java=java)), 1)
        self.assertEqual(struct.unpack_from('<4i', t.b, T.T_W), (3, 2, 4, 2))
        self.assertEqual((t.u32(T.T_KIND), t.b[T.T_FLAG]), (0, 1))
        self.assertEqual(bytes(t.buf[16:20]), bytes((3, 6, 9, 0xa3)))  # row 1 starts at 4·4
        self.assertEqual(T.load_texture_from_icp_buffer(T.Texture(), b'IXP\x01png', T.GL()), 0)

    def test_set_image_clamps_to_the_drawn_size(self):
        t = T.Texture(buf=bytes(4 * 4 * 4))
        t.w32(T.T_NAME, 1)
        for o, v in ((T.T_W, 3), (T.T_H, 2), (T.T_PW, 4), (T.T_PH, 4)):
            t.w32(o, v)
        src = bytes(range(64))
        T.set_image_2d(t, src, 2, 1, 4, 4, 0, 0, 4, 4, T.GL())
        self.assertEqual(bytes(t.buf[24:28]), src[0:4])            # (2, 1): one column fits
        self.assertEqual(bytes(t.buf[28:32]), bytes(4))
        self.assertEqual(bytes(t.buf[40:44]), bytes(4))            # row 2 is past the height

    @unittest.skipIf(Image is None, 'needs Pillow')
    def test_encoder_round_trip_through_the_engine_model(self):
        from ffd.android_export.icp import encode_icp_dat
        im = Image.new('P', (4, 2))
        im.putpalette([0, 0, 0, 200, 10, 20, 5, 6, 7] + [0] * (253 * 3))
        im.putdata([0, 1, 2, 1, 1, 0, 2, 2])
        data = encode_icp_dat(im)
        emb = data[12:]
        t = T.Texture()
        gl = T.GL(java=T.java_load_texture(emb))
        self.assertEqual(T.load_texture_from_icp_buffer(t, data, gl), 1)
        up = bytes(t.buf[4:4 + 8 + 0x400])
        pal = [tuple(up[4 * k:4 * k + 4]) for k in range(256)]
        px = [pal[i][:3] for i in up[0x400:0x400 + 8]]
        self.assertEqual(px, [(0, 0, 0), (200, 10, 20), (5, 6, 7), (200, 10, 20),
                              (200, 10, 20), (0, 0, 0), (5, 6, 7), (5, 6, 7)])


class Vectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VECTORS) as fh:
            cls.data = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.data['schema'], T.SCHEMA)
        self.assertEqual({v['case'] for v in self.data['vectors']}, set(T.FAMILIES))

    def test_replay(self):
        bad = [(k, v['case']) for k, v in enumerate(self.data['vectors']) if not T.replay(v)[0]]
        self.assertEqual(bad, [])


try:
    import texture_oracle as TO
except Exception:                                                   # pragma: no cover
    TO = None


@unittest.skipUnless(TO is not None and TO.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        import random
        o = TO.TextureOracle(SO)
        for fam in T.FAMILIES:
            r = random.Random(f'unittest:{fam}')
            for _ in range(30):
                case = TO.GEN[fam](r)
                got, exp = TO.run(o, case)
                self.assertEqual(got, exp, fam)


if __name__ == '__main__':
    unittest.main()
