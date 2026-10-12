"""Tests for ffd.ui.layout (``layout.dat``, the original menus' element table).

Tiers: synthetic (hand-built records, expected values from
docs/development/menus_ui_survey.md) and retail (skip unless the user's layout.dat is found:
FFD_LAYOUT=... or Android/proper_obb/layout.dat).
"""

import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)

from ffd.ui import layout as L  # noqa: E402


def _find():
    p = os.environ.get('FFD_LAYOUT')
    if p and os.path.exists(p):
        return p
    for d in ('proper_obb', 'raw_obb'):
        q = os.path.join(PROJECT, 'Android', d, 'layout.dat')
        if os.path.exists(q):
            return q
    return None


RETAIL = _find()


def rec(kind, param, x, y, u, v, w, h, flags):
    return struct.pack('>BHHhBBHHB', kind, param, x, y, u, v, w, h, flags)


class TestSynthetic(unittest.TestCase):
    def setUp(self):
        data = struct.pack('>H', 2) + rec(1, 0x123, 10, -4, 0, 0, 100, 20, L.H_RIGHT | L.V_MIDDLE) \
            + rec(2, 7, 300, 200, 16, 32, 48, 24, L.H_CENTRE | L.V_BOTTOM) + rec(3, 0, 1, 2, 0, 0, 3, 4, 0)
        self.lay = L.parse_layout(data)

    def test_fields(self):
        r = self.lay.get(0)
        self.assertEqual((r.kind, r.param, r.x, r.y, r.w, r.h), (1, 0x123, 10, -4, 100, 20))
        self.assertEqual((self.lay.get(1).u, self.lay.get(1).v), (16, 32))

    def test_anchor(self):
        self.assertEqual(self.lay.get(0).origin(5, 5), (5 + 10 + 100, 5 - 4 + 10))
        self.assertEqual(self.lay.get(1).origin(), (300 + 24, 200 + 24))

    def test_records_past_count_are_refused(self):
        self.assertEqual(len(self.lay.records), 3)
        self.assertEqual([r.index for r in self.lay.unused], [2])
        with self.assertRaises(IndexError):
            self.lay.get(2)

    def test_too_short(self):
        with self.assertRaises(ValueError):
            L.parse_layout(b'\x00')


@unittest.skipUnless(RETAIL, 'retail layout.dat not found (set FFD_LAYOUT)')
class TestRetail(unittest.TestCase):
    def test_shape(self):
        with open(RETAIL, 'rb') as fh:
            lay = L.parse_layout(fh.read())
        self.assertEqual((lay.count, len(lay.records), len(lay.unused)), (467, 558, 91))
        self.assertTrue(all(0 <= r.kind <= 13 for r in lay.records))


if __name__ == '__main__':
    unittest.main()
