"""FFSeraph native save (*.ffsave) reader/writer: ffd/formats/ffseraph_save.py.

Synthetic files only. Cross-check against files written by FFSeraph itself when
$FFSERAPH_SAVE_DIR holds *.ffsave files with their tools/ffsave_dump output
(*.ffsave.cpp.txt) beside them.
"""
import copy
import glob
import os
import struct
import unittest

from ffd.formats import ffseraph_save as F


def synthetic() -> bytes:
    def member(name, hp, mp):
        img = bytearray(F.MEMBER_SIZE)
        img[:len(name)] = name.encode()
        img[0x34] = 1
        struct.pack_into('<i', img, 0x38, 120)
        for off, v in ((0x118, hp), (0x11c, mp), (0x1f0, 100), (0x1f4, 30)):
            struct.pack_into('<i', img, off, v)
        return img.hex()
    counts = [[0] * 640 for _ in range(3)]
    slots = [[0] * 640 for _ in range(3)]
    counts[0][1], slots[0][1] = 5, 1
    d = {'format': 1, 'extensions': [],
         'meta': {'kind': 'normal', 'engine': '0.1.205', 'game_data': 1, 'artwork': 2, 'saved_at': 3, 'frames': 9000,
                  'map': 1, 'layer': 0, 'x': 66, 'y': 84, 'direction': 1, 'facing': 1, 'debug_profile': 0, 'leader': 'Alpha'},
         'bank': {'base_page': 0, 'page': 0, 'story': 0, 'language': 1, 'message_bank': 0,
                  'flags1': [[0] * 16 for _ in range(6)], 'flags2': [0] * 3, 'flags3': [[0] * 16 for _ in range(6)],
                  'flags4': [0] * 6, 'flags5': 0, 'vars1': [[0] * 80 for _ in range(6)], 'vars3': [0] * 24,
                  'vars4': [[0] * 8 for _ in range(6)]},
         'bags': {'active': 0, 'counts': counts, 'slots': slots},
         'gil': {'side': 0, 'wallets': [300, 0]},
         'party': {'active': 0, 'groups': [[0, 1, -1, -1, -1, -1, -1, -1], [-1] * 8, [-1] * 8]},
         'members': [{'id': 0, 'image': member('Alpha', 80, 20)}, {'id': 1, 'image': member('Beta', 100, 30)}],
         'names': ['Alpha', 'Beta'],
         'pers': {'learned_jobs': 1, 'config': dict.fromkeys(F.CONFIG_NAMES, 0),
                  'shared_abilities': ['00' * 16] * 2, 'shared_magic': ['00' * 32] * 2, 'bag_side': 0,
                  'recollect': [10] * 5, 'rates': {'experience': 100, 'gil': 100, 'ap': 100}},
         'world': {'dungeon': None, 'dungeon_raw': [0] * 4, 'mini_map': [0, 0, 0]},
         'random': {'index': 624, 'state': '01' * 2496, 'draws': 7, 'battle_draws': 3},
         'profiles': {'legacy_frequency_waits': 0, 'legacy_relative_waits': 0, 'legacy_teleport': 0, '_reserved': 0}}
    return F.encode(d)


def rehash(raw: bytes) -> bytes:
    b = bytearray(raw)
    b[24:32] = struct.pack('<Q', F.fnv64(bytes(b[:24]), bytes(b[32:])))
    return bytes(b)


class TestFormat(unittest.TestCase):
    def setUp(self):
        self.raw = synthetic()

    def test_lossless(self):
        d = F.decode(self.raw)
        self.assertEqual(F.encode(d, self.raw), self.raw)
        self.assertEqual(F.encode(d), self.raw)

    def test_rejects_damage(self):
        for bad in (self.raw[:len(self.raw) // 2], self.raw[:20], self.raw + b'\0',
                    b'XFSV' + self.raw[4:], self.raw[:-3] + bytes([self.raw[-3] ^ 1]) + self.raw[-2:]):
            with self.assertRaises(F.FFSeraphSaveError):
                F.decode(bad)
        future = bytearray(self.raw)
        future[4] = 2
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'newer'):
            F.decode(rehash(bytes(future)))

    def test_extensions(self):
        d = F.decode(self.raw)
        d['_order'].append('ZZZZ')
        d['extensions'].append({'id': 'ZZZZ', 'flags': 0, 'hex': '010203'})
        raw = F.encode(d)
        back = F.decode(raw)
        self.assertEqual(back['extensions'], [{'id': 'ZZZZ', 'flags': 0, 'hex': '010203'}])
        self.assertEqual(F.encode(back, raw), raw)
        required = bytearray(raw)
        at = raw.index(b'ZZZZ')
        required[at + 4] = 1
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'newer'):
            F.decode(rehash(bytes(required)))

    def test_rejects_values(self):
        for edit in (lambda d: d['members'][0].__setitem__('id', 30), lambda d: d['meta'].__setitem__('map', 99999),
                     lambda d: d['bags']['counts'][0].__setitem__(1, 500), lambda d: d['gil']['wallets'].__setitem__(0, -5),
                     lambda d: d['party']['groups'][0].__setitem__(1, 0), lambda d: d['meta'].__setitem__('kind', 'other'),
                     lambda d: d['random'].__setitem__('index', 900), lambda d: d['bank'].__setitem__('page', 9)):
            d = F.decode(self.raw)
            edit(d)
            with self.assertRaises((F.FFSeraphSaveError, ValueError)):
                F.encode(d)


class TestEditing(unittest.TestCase):
    def setUp(self):
        self.file = F.NativeSaveFile(synthetic())

    def edited(self, change):
        d = self.file.decode(0)
        change(d)
        self.file.encode(0, d)
        return self.file.decode(0)

    def test_allowed(self):
        d = self.edited(lambda d: (d['gil']['wallets'].__setitem__(0, 12345), d['members'][0]['fields'].__setitem__('hp', 99),
                                   d['bags']['counts'][0].__setitem__(1, 42), d['members'][1]['fields'].__setitem__('name', 'Gamma'),
                                   d['bank']['flags1'][0].__setitem__(3, 0x80)))
        self.assertEqual(d['gil']['wallets'][0], 12345)
        self.assertEqual(d['members'][0]['fields']['hp'], 99)
        self.assertEqual(d['bags']['counts'][0][1], 42)
        self.assertEqual((d['names'][1], d['members'][1]['fields']['name']), ('Gamma', 'Gamma'))
        self.assertEqual(d['bank']['flags1'][0][3], 0x80)

    def test_refused(self):
        before = self.file.data
        for change in (lambda d: d['members'][0]['fields'].__setitem__('exp', 99999),
                       lambda d: d['members'][0]['fields'].__setitem__('hp', 101),
                       lambda d: d['bags']['counts'][0].__setitem__(2, 3),
                       lambda d: d['bags']['slots'][0].__setitem__(1, 2),
                       lambda d: d['random'].__setitem__('draws', 1),
                       lambda d: d['meta'].__setitem__('frames', 1),
                       lambda d: d['pers'].__setitem__('learned_jobs', 3),
                       lambda d: d['names'].__setitem__(0, 'Other')):
            d = self.file.decode(0)
            change(d)
            with self.assertRaises(F.FFSeraphSaveError):
                self.file.encode(0, d)
        self.assertEqual(self.file.data, before)


@unittest.skipUnless(os.environ.get('FFSERAPH_SAVE_DIR'), 'set FFSERAPH_SAVE_DIR to FFSeraph-written saves')
class TestEngineFiles(unittest.TestCase):
    def test_cross_check(self):
        files = sorted(glob.glob(os.path.join(os.environ['FFSERAPH_SAVE_DIR'], '*.ffsave')))
        self.assertTrue(files)
        for p in files:
            with open(p, 'rb') as fh:
                raw = fh.read()
            d = F.decode(raw)
            self.assertEqual(F.encode(d, raw), raw, p)
            dump = p + '.cpp.txt'
            if os.path.exists(dump):
                with open(dump, encoding='utf-8') as fh:
                    self.assertEqual('\n'.join(F.dump_lines(d)) + '\n', fh.read(), p)


if __name__ == '__main__':
    unittest.main()
