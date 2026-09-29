"""Tests for ``ffd.services.tables`` (the Data Browser service): the probed byte map, the filter
language, cross-references and the AP calculator.  Synthetic tests always run; the retail tier
needs ``Android/raw_obb/boot_data.dat`` (+ ``system_message.dat`` for English names)."""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY)
sys.path.insert(0, PY)

from ffd.services import tables as T  # noqa: E402

RAW = os.environ.get('FFD_RAW_OBB') or os.path.join(PROJECT, 'Android', 'raw_obb')


class TestByteMap(unittest.TestCase):
    def test_probe_finds_every_read(self):
        def dec(b):
            return {'a': b[0], 'w': struct.unpack_from('>H', b, 2)[0], 'flag': bool(b[5] & 0x10),
                    'const': 7}
        bm = T.probe_byte_map(dec, [bytes([1, 9, 0, 5, 3, 0x10, 0, 0])])
        self.assertEqual(bm, {'a': [0], 'w': [2, 3], 'flag': [5]})     # const: no bytes; 1, 4, 6, 7 unread

    def test_decoder_errors_are_skipped(self):
        def dec(b):
            if b[0] == 0xff:
                raise ValueError
            return {'x': b[1]}
        self.assertEqual(T.probe_byte_map(dec, [b'\x00\x02']), {'x': [1]})


class TestFilter(unittest.TestCase):
    def row(self):
        return T.Row(12, 'Elder Dragon', 'エルダードラゴン', 'breathes fire', b'', {'level': 65, 'element': 4, 'tag': 'boss'})

    def test_terms(self):
        r = self.row()
        for q, ok in (('dragon', True), ('level>60', True), ('level>=65 element=4', True), ('level<60', False),
                      ('element!=4', False), ('tag~bo', True), ('element=0x4', True), ('missing=1', False),
                      ('12', True), ('fire', True), ('goblin', False), ('name~elder', True)):
            self.assertEqual(T.match(r, q), ok, q)


class TestLinks(unittest.TestCase):
    def test_link_rules(self):
        n = {'items': 640, 'magic': 512, 'abilities': 113, 'commands': 50}
        self.assertEqual(T._links('items', {'use_magic': 5}, n), [('use magic', 'magic', 5)])
        self.assertEqual(T._links('items', {'use_magic': 0}, n), [])             # 0 = none
        self.assertEqual(T._links('monsters', {'steal_item': 999}, n), [])       # out of range
        self.assertEqual(T._links('jobs', {'learn_table': [(20, 1, 19), (40, 2, 7), (60, 3, 1)]}, n),
                         [('Lv 1 (20 AP)', 'abilities', 19), ('Lv 2 (40 AP)', 'magic', 7)])


def _retail():
    return os.path.isfile(os.path.join(RAW, 'boot_data.dat'))


@unittest.skipUnless(_retail(), 'needs Android/raw_obb/boot_data.dat')
class TestRetailTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.services.assets import AssetSource
        cls.ctx = T.DataContext(AssetSource(raw_dir=RAW))

    def test_counts_and_byte_maps(self):
        counts = {'items': 640, 'magic': 512, 'abilities': 113, 'commands': 50, 'jobs': 33, 'monsters': 645}
        for k, n in counts.items():
            self.assertEqual(len(self.ctx.rows(k)), n, k)
            self.assertTrue(self.ctx.byte_map(k), k)
        bm = self.ctx.byte_map('items')
        self.assertEqual(bm['price'], [1, 2, 3, 4])
        self.assertEqual(bm['use_magic'], [9, 10])
        self.assertEqual(self.ctx.byte_map('magic')['price'], [2, 3, 4, 5])
        self.assertEqual(self.ctx.unread_bytes('monsters'), [])

    def test_english_names_and_links(self):
        if not os.path.isfile(os.path.join(RAW, 'system_message.dat')):
            self.skipTest('system_message.dat not found')
        self.assertEqual(self.ctx.row('items', 1).name, 'Knife')
        gob = self.ctx.row('monsters', 1)
        self.assertEqual(gob.name, 'Goblin')
        self.assertIn(('steal', 'items', 420), gob.links)

    def test_ap_calculator_matches_cumulative_table(self):
        r = T.ap_calculator(self.ctx, 5, 300)          # White Mage: 20 + 40 + 60 + 80 + 100 = 300
        self.assertEqual((r['level'], r['ap_carried']), (5, 0))
        self.assertEqual(r['cumulative'][4], 300)
        r = T.ap_calculator(self.ctx, 5, 10 ** 4, cap=3)
        self.assertEqual(r['level'], 3)

    def test_engine_struct_view_covers_every_body_byte(self):
        # the ARM-probed loaders read the whole body; the toolkit decoders do not (yet)
        for k, n in (('items', 54), ('magic', 54), ('monsters', 64)):
            ev = T.engine_view(self.ctx, k, self.ctx.row(k, 1))
            self.assertEqual(sorted({o for *_x, f in ev for o in f}), list(range(n)), k)
        names = {name: (off, feeds) for off, name, _v, feeds in T.engine_view(self.ctx, 'items', self.ctx.row('items', 1))}
        self.assertEqual(names['price'], (0x14, [1, 2, 3, 4]))
        self.assertEqual(names['use_magic'], (0x1c, [9, 10]))

    def test_export(self):
        import json
        d = json.loads(self.ctx.export('jobs', 'json'))
        self.assertEqual(len(d['rows']), 33)
        self.assertIn('learn_table', d['rows'][5])
        self.assertTrue(self.ctx.export('jobs', 'csv').startswith('id,name,jp,'))


if __name__ == '__main__':
    unittest.main()
