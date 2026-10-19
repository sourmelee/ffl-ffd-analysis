"""Tests for ffd.field.chips: the map chips (sheets, records, flags, animation, lookups, minimap).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built worlds; expected values worked out by hand from docs/formats/maps.md
              "Chips" (not by running the model);
* vectors   — tests/fixtures/field_chips_vectors.json: synthetic inputs and the outputs of the
              ORIGINAL arm64 routines (tools/chip_oracle.py);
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
from ffd.field import chip_vectors as V  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
VECTORS = os.path.join(HERE, 'fixtures', 'field_chips_vectors.json')


def capk(*sections):
    """A capk.dat of the given sections, each (records [(A, B)], trailer b0, b1)."""
    body, offs = b'', []
    toc = 4 * (len(sections) + 2)
    for recs, b0, b1 in sections:
        offs.append(toc + len(body))
        body += struct.pack('>H', len(recs))
        for a, b in recs:
            body += struct.pack('>I', a) + b.to_bytes(3, 'big')
        body += bytes([b0, b1])
    return struct.pack('<I', len(sections)) + b''.join(struct.pack('<I', o) for o in offs) + \
        struct.pack('<I', toc + len(body)) + body


def world(w=4, h=3, tiles=None, plane=None, n_layers=1, **kw):
    layers = [C.Layer(True, False, plane is not None, False, False,
                      list(tiles or [0] * (w * h)), list(plane) if plane else None)
              for _ in range(n_layers)]
    const = bytearray(0x100)
    for k, v in kw.pop('const', {}).items():
        const[k] = v
    return C.ChipWorld(w, h, layers, const=bytes(const), **kw)


def record(chip, words=None):
    r = [chip] + [0] * 10
    for k, v in (words or {}).items():
        r[k] = v
    return r


class Loading(unittest.TestCase):
    def test_record_fields(self):
        # pass 0x0f, animated, ping-pong, 4 frames, speed 2, terrain bg 0x12, variant 15,
        # minimap class 3; flags BLOCK | DAMAGE | WATER, palette animation
        a = 0x0f | 1 << 8 | 1 << 9 | 4 << 11 | 2 << 15 | 0x12 << 18 | 15 << 24 | 3 << 28
        self.assertEqual(a, 0x3F49230F)
        buf = capk(([], 0, 0), ([(a, 0x800411), (0, 0x7fffff)], 0xab, 0xe5))
        w = world()
        w.records[1][5] = record(0x105, {2: 9})            # beyond the count: kept
        C.load_chip_attribute(w, buf, 1, 1)
        self.assertEqual(w.records[1][0], [0x100, 0x0f, 0x411, 1, 1, 4, 2, 0x12, 15, 3, 1])
        self.assertEqual(w.records[1][1], [0x101, 0, 0x7fffff, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(w.records[1][5][2], 9)
        self.assertEqual(w.tinfo[1], [0xab, 0x05, 3, 2])     # b1 0xe5: & 31, >> 5 & 3, count

    def test_chip_image_files(self):
        w = world(slots=[[-1, 0, 0, 0], [7, 1, 0, 0]])
        C.load_chip_image(w, 1, 7, 1, lambda n: True)        # same pair, clean: recycled
        self.assertEqual(w.hooks, [('print', 'chipID=1/7 paletteID=1 recycle')])
        w.hooks = []
        C.load_chip_image(w, 0, 12, 2, lambda n: False)      # no mc12_2.dat: mc12_0.dat
        self.assertEqual(w.slots[0], [12, 2, 0, 0])
        self.assertEqual(w.hooks[:2], [('isFileExist', 'mc12_2.dat'),
                                       ('LoadTextureFromICPFile', 0x6c, 'mc12_0.dat')])
        w.hooks = []
        C.load_chip_image(w, 1, -1, 0, lambda n: True)
        self.assertEqual(w.hooks, [('print', 'chipID=1/-1 not-use')])
        self.assertEqual(w.slots[1][0], -1)
        self.assertEqual(C.use_chip_image_count(w), 1)


class Lookups(unittest.TestCase):
    def test_chip_id_split(self):
        self.assertEqual((C.chip_to_image(0x105), C.chip_to_inner(0x105)), (1, 5))
        w = world(tiles=[0, 0x105, 0, 0] + [0] * 8)
        self.assertEqual(C.chip_id_of_position(w, 0, 1, 0), 0x105)
        self.assertEqual(C.attr_of_position(w, 0, 1, 0), (1, 5))
        self.assertEqual(C.chip_id_of_position(w, 0, 4, 0), 0)          # x = W: outside
        self.assertEqual(C.chip_id_of_position(w, 1, 1, 0), 0)          # no such layer

    def test_flags_plane_overrides_chip(self):
        w = world(tiles=[3] * 12, plane=[0, 9] + [0] * 10)
        w.records[0][3] = record(3, {2: C.F_COUNTER})
        self.assertEqual(C.floor_attribute_of_position(w, 0, 0, 0), C.F_COUNTER)
        self.assertEqual(C.floor_attribute_of_position(w, 0, 1, 0), 1280)   # effect 9
        self.assertEqual(C.field_attribute_of_position(w, 0, 0, 0), 0)
        self.assertEqual(C.floor_attribute_of_position(w, 0, -1, 0), 1)
        self.assertEqual(C.field_attribute_of_position(w, 0, 0, 3), 1)

    def test_layer_of_position(self):
        w = world(tiles=[1, 2, 3, 4] + [0] * 8, n_layers=3)
        for chip, f in ((1, C.F_LAYER0), (2, C.F_LAYER1), (3, C.F_LAYER2), (4, C.F_BLOCK)):
            w.records[0][chip] = record(chip, {2: f})
        self.assertEqual([C.layer_of_position(w, 2, x, 0) for x in range(4)], [0, 1, 2, 2])
        self.assertEqual(C.layer_of_position(w, 1, 0, 2), 1)                # chip 0: unchanged


class Animation(unittest.TestCase):
    def test_loop_and_ping_pong(self):
        w = world(const={C.CONST_SPEED + 2: 2})
        loop = record(0x20, {3: 1, 4: 0, 5: 4, 6: 2})
        pp = record(0x40, {3: 1, 4: 1, 5: 4, 6: 2})
        frames = []
        for t in range(7):
            w.frame = 2 * t + 1                                  # speed 2: t = frame // 2
            frames.append((C.current_frame(w, loop) - 0x20, C.current_frame(w, pp) - 0x40))
        self.assertEqual([f for f, _ in frames], [0, 1, 2, 3, 0, 1, 2])
        self.assertEqual([f for _, f in frames], [0, 1, 2, 3, 2, 1, 0])
        self.assertEqual(C.current_frame(w, record(0x60, {4: 2, 5: 4, 6: 2})), 0x60)
        w.const = bytes(0x100)                                   # speed 0: frame 0
        self.assertEqual(C.current_frame(w, loop), 0x20)

    def test_update_chip_ids(self):
        w = world(tiles=[5] * 12, clear=0x107, const={C.CONST_SPEED: 1}, frame=6)
        w.records[0][5] = record(5, {3: 1, 5: 4})                # animated loop of 4
        w.records[1][7] = record(0x107)
        self.assertEqual(C.update_chip_id_of_position(w, 0, 0, 0), 5 + 2)
        self.assertEqual(C.update_chip_id_of_position(w, 0, -1, 0), 0x107)  # the clear chip
        self.assertEqual(C.update_chip_id_of_position(w, 1, -1, 0), C.CLEAR_NONE)
        w.clear = 0
        self.assertEqual(C.update_chip_id_of_position(w, 0, 4, 0), C.CLEAR_NONE)
        self.assertEqual(C.clear_chip_id(w), C.CLEAR_NONE)

    def test_pixel_offsets_and_wrap(self):
        w = world(tiles=list(range(1, 13)))
        self.assertEqual(C.update_chip_id(w, 0, 1, 1, 31, 0), 6)        # cell (1, 1)
        self.assertEqual(C.update_chip_id(w, 0, 1, 1, -1, 0), 5)        # floor: (0, 1)
        self.assertEqual(C.update_chip_id(w, 0, 3, 0, 32, 0), C.CLEAR_NONE)
        w.layers[0].wrap_x = True
        self.assertEqual(C.update_chip_id(w, 0, 3, 0, 32, 0), 1)        # (4, 0) → (0, 0)
        self.assertEqual(C.update_chip_id(w, 0, 0, 0, -32, 0), 4)       # (−1, 0) → (3, 0)


class Minimap(unittest.TestCase):
    def test_colours(self):
        const = {C.CONST_MINI_N: 2, C.CONST_MINI_RGB: 1, C.CONST_MINI_RGB + 1: 2,
                 C.CONST_MINI_RGB + 2: 3, C.CONST_MINI_RGB + 3: 10, C.CONST_MINI_RGB + 4: 20,
                 C.CONST_MINI_RGB + 5: 30, C.CONST_MINI_CLASS + 4: 1}
        w = world(2, 1, tiles=[0, 9], const=const)
        w.records[0][9] = record(9, {9: 4})                      # class 4 → colour 1
        self.assertEqual(C.minimap_pixels(w, 2, 1), bytes([1, 2, 3, 0, 10, 20, 30, 255]))
        self.assertEqual(C.minimap_pixels(w, 4, 1)[8:], bytes([1, 2, 3, 0, 10, 20, 30, 255]))
        w.layers[0].wrap_y = True
        self.assertEqual(C.minimap_hooks(w, 2, 1)[3], ('SetWrapMode', 0x812f, 0x2901))


class Vectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VECTORS) as fh:
            cls.data = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.data['schema'], V.SCHEMA)
        fams = {v['case'] for v in self.data['vectors']}
        self.assertEqual(fams, set(V.FAMILIES))
        fns = {v['args']['fn'] for v in self.data['vectors'] if v['case'] == 'lookup'}
        self.assertEqual(fns, set(V.LOOKUPS))

    def test_replay(self):
        bad = []
        for k, vec in enumerate(self.data['vectors']):
            ok, got = V.replay(vec)
            if not ok:
                bad.append((k, vec['case'], vec['args'].get('fn')))
        self.assertEqual(bad, [])


try:
    import chip_oracle as CO
except Exception:                                                   # pragma: no cover
    CO = None


@unittest.skipUnless(CO is not None and CO.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        import random
        o = CO.ChipOracle(SO)
        for fam in V.FAMILIES:
            r = random.Random(f'unittest:{fam}')
            for _ in range(40):
                case = CO.GEN[fam](r)
                got, exp = CO.run(o, case)
                self.assertEqual(got, exp, (fam, case['args'].get('fn')))


if __name__ == '__main__':
    unittest.main()
