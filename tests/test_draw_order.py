"""Tests for the field draw order (ffd.field.draw_order: SortIndexOfChara, IndexSort,
DrawMapAll's dispatch).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built scenes; expected values worked out by hand from
              docs/formats/maps.md "Draw order" (not by running the model);
* vectors   — tests/fixtures/draw_order_vectors.json: synthetic inputs and the outputs of the
              ORIGINAL ARM64 routines (tools/draworder_oracle.py);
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

from ffd.field import chips as C  # noqa: E402
from ffd.field import draw_order as DO  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIXTURES = os.path.join(HERE, 'fixtures')


def scene(n_layers=1, **kw):
    """A 2×2 map, every layer with tiles of chip 0; field_constant[0x52] = −2."""
    const = bytearray(0x100)
    const[0x52], const[0x53] = 0xfe, 5
    layers = [C.Layer(True, False, False, False, False, [0] * 4, None) for _ in range(n_layers)]
    w = C.ChipWorld(2, 2, layers, const=bytes(const))
    return DO.Scene(w, **kw)


def chara(**kw):
    ch = DO.Chara(0xc00, 0, 1, 1, 0, 0, 0, 0, 48, 48, 0)
    for k, v in kw.items():
        setattr(ch, k, v)
    return ch


class Sort(unittest.TestCase):
    def test_exchange_sort_is_not_stable(self):
        keys, idx = [5, 5, 3], ['a', 'b', 'c']
        DO.index_sort(keys, idx, True)
        self.assertEqual((keys, idx), ([3, 5, 5], ['c', 'b', 'a']))
        keys, idx = [1, 3, 2], [0, 1, 2]
        DO.index_sort(keys, idx, False)
        self.assertEqual((keys, idx), ([3, 2, 1], [1, 2, 0]))

    def test_effect_and_layer_keys(self):
        sc = scene(3, effects=[2], threshold=0)
        self.assertEqual(DO.entries(sc), [(0x4000000, 0x2ffff), (0x2000000, -3),
                                          (0x2000001, 0x30000 - 2), (0x2000002, 0x60000 - 1)])
        sc.view = 1
        self.assertEqual(DO.entries(sc)[0], (0x4000000, 0x20000))

    def test_chara_2d(self):
        sc = scene(charas={4: chara()})
        self.assertEqual(DO.entries(sc)[-1], (0x1000004, 48 + 16 - 2 + 0x10000))
        sc.app = 1
        sc.charas[4].layer = 1                      # no layer 1: cell flags 1, weight 3·1 + 1
        self.assertEqual(DO.chara_key(sc, sc.charas[4]), 62 + 0x40000)
        sc.charas[4].layer = 0
        sc.world.layers[0].tile = [0, 0, 0, 0x101]
        sc.world.records[1][1][2] = 0x1080                                   # 0x1000 wins
        self.assertEqual(DO.chara_key(sc, sc.charas[4]), 62 + 0x70000)
        sc.world.records[1][1][2] = 0x40
        self.assertIsNone(DO.chara_key(sc, sc.charas[4]))
        sc.charas[4].flags = 0x800                                          # not shown
        self.assertEqual(DO.entries(sc), [(0x2000000, -1)])

    def test_shake(self):
        sc = scene(shake=2, shake_xy=(3, 7), charas={0: chara(prio=1)})
        self.assertEqual(DO.chara_key(sc, sc.charas[0]), 48 + 16 + 7 + 5 + 0x10000)
        sc.shake = 0
        sc.charas[0].index = 33
        sc.mask[DO.MASK_BASE + 1] = 1 << 1
        self.assertTrue(DO.is_shake_target(sc, sc.charas[0]))
        sc.charas[0].index = -1                     # word −1 / 32 = 0, bit 31
        self.assertFalse(DO.is_shake_target(sc, sc.charas[0]))
        sc.mask[DO.MASK_BASE] = 1 << 31
        self.assertTrue(DO.is_shake_target(sc, sc.charas[0]))

    def test_chara_3d_ratio(self):
        m2 = [1.0 if i % 5 == 0 else 0.0 for i in range(16)]
        m2[10], m2[14] = 0.0, 0.25                  # z = 0.25, w = 1 → r = 0.25
        sc = scene(view=1, m2=m2, charas={0: chara(layer=0)})
        self.assertEqual(DO.chara_key(sc, sc.charas[0]), -2 + 3072 + 0 + 0x10000)
        sc.m2[14] = 1.5                             # r > 1: not drawn
        self.assertIsNone(DO.chara_key(sc, sc.charas[0]))
        sc.m2[14] = sc.m2[15] = 0.0                 # 0 / 0: NaN is drawn, (int) NaN = 0
        self.assertEqual(DO.chara_key(sc, sc.charas[0]), -2 + 0 + 0x10000)

    def test_draw_list_stops_at_the_empty_slots(self):
        sc = scene(1, effects=[0x1000, 0], charas={2: chara()})
        sc.scroll[1] = [0, 0, 9, 8]
        idx, keys = DO.sort_index(sc)
        self.assertEqual(idx[:3], [0x2000000, 0x4000001, 0x1000002])
        self.assertEqual(keys[-1], 0x1000ffff)       # above the empty key: never drawn
        self.assertEqual(DO.draw_list(sc, idx), [['depth'], ['chips', 0, 9, 8], ['depth'],
                                                 ['efc', 1], ['depth'], ['chara', 2], ['depth']])

    def test_fused_mul(self):
        m = [0.0] * 16
        m[0], m[4] = 1.0 + 2.0 ** -12, 1.0
        # (1 + 2^-12)² + 2^-30 = 1 + 2^-11 + 2^-24 + 2^-30: rounded once, up to
        # 1 + 2^-11 + 2^-23 (a separate multiply would round the square down to 1 + 2^-11)
        out = DO.mul4((1.0 + 2.0 ** -12, 2.0 ** -30, 0.0, 0.0), m)
        self.assertEqual(struct.pack('<f', out[0]),
                         struct.pack('<f', 1.0 + 2.0 ** -11 + 2.0 ** -23))


class Vectors(unittest.TestCase):
    def test_vectors(self):
        with open(os.path.join(FIXTURES, 'draw_order_vectors.json')) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], DO.SCHEMA)
        self.assertEqual({v['case'] for v in data['vectors']}, set(DO.FAMILIES))
        bad = [(k, v['case']) for k, v in enumerate(data['vectors']) if not DO.replay(v)[0]]
        self.assertEqual(bad, [])


try:
    import draworder_oracle as DOR
except Exception:                                                   # pragma: no cover
    DOR = None


@unittest.skipUnless(DOR is not None and DOR.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        import random
        o = DOR.DrawOrderOracle(SO)
        for fam in DO.FAMILIES:
            r = random.Random(f'unittest:{fam}')
            for _ in range(4):
                case = DOR.GEN[fam](r)
                got, exp = DOR.run(o, case)
                self.assertEqual(got, exp, fam)


if __name__ == '__main__':
    unittest.main()
