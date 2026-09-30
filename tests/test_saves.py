"""The original game's save record (``ffd/formats/android_save.py``; docs/formats/saves.md).

The fixture ``tests/fixtures/save_record_vectors.json`` (schema ``fforacle.save.record/1``)
holds outputs of the ORIGINAL ``GameClass::SetGameData`` / ``GetGameData`` on synthetic
GameClass images (``tools/save_oracle.py``), replayed through the model.  No game data.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ffd.formats import android_save as AS  # noqa: E402

VECTORS = os.path.join(HERE, 'fixtures', 'save_record_vectors.json')
SUSPEND_VECTORS = os.path.join(HERE, 'fixtures', 'save_suspend_vectors.json')
GC_SIZE = 0x4e000


def _apply(runs, size, base=None):
    b = bytearray(base if base is not None else bytes(size))
    for off, hx in runs:
        b[off:off + len(hx) // 2] = bytes.fromhex(hx)
    return b


def _runs(b, base=None):
    out, i, n = [], 0, len(b)
    ref = base if base is not None else bytes(n)
    while i < n:
        if b[i] != ref[i]:
            j = i
            while j < n and (b[j] != ref[j] or (j + 1 < n and b[j + 1] != ref[j + 1])):
                j += 1
            out.append([i, bytes(b[i:j]).hex()])
            i = j
        else:
            i += 1
    return out


def _image():
    gc = bytearray(GC_SIZE)
    for i in range(AS.MEMBERS):
        m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
        gc[m + 0x30] = i
        struct.pack_into('<h', gc, m + 0x302, 6)
        struct.pack_into('<ii', gc, m + 0x1f0, 9999, 999)
    return gc


class TestLayout(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(AS.SAVE_SIZE, 0x3b5c)
        self.assertEqual(AS.FIELD_BLOCK_SIZE, 0xbc9)           # 201 flag + 552 variable words
        self.assertEqual(AS.slot_offset(15), 0x37ae4)           # the suspend record
        self.assertEqual(0x1761 + AS.MEMBERS * AS.MEMBER_REC, 0x2af9)

    def test_checksum_and_rejection(self):
        gc, buf = _image(), bytearray(AS.SAVE_SIZE)
        AS.set_game_data(gc, buf)
        self.assertEqual(buf[AS.CHECKSUM], sum(buf[:AS.CHECKSUM]) & 0xff)
        for mutate in (lambda b: b.__setitem__(0x100, b[0x100] ^ 1),
                       lambda b: b.__setitem__(0, 2)):
            bad = bytearray(buf)
            mutate(bad)
            tgt = _image()
            before = bytes(tgt)
            self.assertEqual(AS.get_game_data(tgt, bad), 0)
            self.assertEqual(bytes(tgt), before)                # nothing changes

    def test_round_trip_and_quirks(self):
        gc = _image()
        struct.pack_into('<q', gc, 0x1a130, 123456)              # play time, 15 ticks / s
        struct.pack_into('<I', gc, 0x21488, 0xdeadbeef)
        gc[0x19fe0] = 3                                          # story bank
        m1 = AS.MEMBER_BASE + AS.MEMBER_SIZE
        gc[AS.MEMBER_BASE:AS.MEMBER_BASE + 4] = b'Aki\0'
        struct.pack_into('<HH', gc, AS.MEMBER_BASE + 0x3c, 11, 12)   # member 0 bonuses
        struct.pack_into('<HH', gc, m1 + 0x3c, 50, 60)                # member 1 bonuses
        struct.pack_into('<I', gc, m1 + 0x120, 0x2000 | 0x81)         # bit13 + KO + poison
        struct.pack_into('<ii', gc, m1 + 0x118, 500, 40)
        struct.pack_into('<H', gc, 0x35684, 77)
        struct.pack_into('<i', gc, AS.FC + AS.PAGE_REG, 4)
        struct.pack_into('<i', gc, AS.FC + AS.PAGE_DEFAULT, 1)
        struct.pack_into('<I', gc, AS.FC + 0xea2c + 3 * 0x140 + 8, 0x1234)  # var 1.2, page 3
        buf = bytearray(AS.SAVE_SIZE)
        AS.set_game_data(gc, buf, (126, 8, 30, 12, 0, 5))
        self.assertEqual(struct.unpack_from('<i', gc, AS.FC + AS.PAGE_REG)[0], 1)  # → default
        tgt = _image()
        self.assertEqual(AS.get_game_data(tgt, buf), 1)
        self.assertEqual(struct.unpack_from('<q', tgt, 0x1a130)[0], 123000)  # whole thousands
        self.assertEqual(struct.unpack_from('<I', tgt, 0x21488)[0], 0xdeadbeef)
        self.assertEqual(bytes(tgt[AS.MEMBER_BASE:AS.MEMBER_BASE + 4]), b'Aki\0')
        self.assertEqual(struct.unpack_from('<i', tgt, AS.FC + 0xe464)[0], 3)   # → scenario
        self.assertEqual(struct.unpack_from('<I', tgt, m1 + 0x120)[0], 0x2081)
        self.assertEqual(struct.unpack_from('<I', tgt, AS.FC + 0xea2c + 3 * 0x140 + 8)[0], 0x1234)
        # quirk: every member loads member 0's permanent HP / MP bonus
        self.assertEqual(struct.unpack_from('<HH', tgt, m1 + 0x3c), (11, 12))
        # quirk: the map id is written at 0x2af9 but read from 0x2afb (never written)
        self.assertEqual(struct.unpack_from('<i', tgt, 0x35684)[0], 0)

    def test_ability_reinsertion(self):
        gc, m = _image(), AS.MEMBER_BASE
        struct.pack_into('<6h', gc, m + 0x304, 9, -1, -2, 0, 0, 0)   # a 3-cell ability at 0
        AS._insert_ability(gc, m, 1, 40, 2)                          # overlaps it: cleared whole
        self.assertEqual(struct.unpack_from('<6h', gc, m + 0x304), (0, 40, -1, 0, 0, 0))
        AS._insert_ability(gc, m, 5, 41, 2)                          # would not fit: ignored
        self.assertEqual(struct.unpack_from('<6h', gc, m + 0x304), (0, 40, -1, 0, 0, 0))


class TestVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VECTORS) as fh:
            cls.doc = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.doc['schema'], 'fforacle.save.record/1')
        fams = {v['family'] for v in self.doc['vectors']}
        self.assertEqual(fams, {'set', 'get'})
        self.assertIn(0, [v['ret'] for v in self.doc['vectors'] if v['family'] == 'get'])

    def test_replay(self):
        vecs = self.doc['vectors']
        for n, v in enumerate(vecs):
            with self.subTest(n=n, family=v['family']):
                img = _apply(v['gameclass'], GC_SIZE)
                if v['family'] == 'set':
                    buf = bytearray(AS.SAVE_SIZE)
                    gc = bytearray(img)
                    AS.set_game_data(gc, buf, tuple(v['now']))
                    self.assertEqual(_runs(buf), v['record'])
                    self.assertEqual(hashlib.sha256(buf).hexdigest(), v['record_sha256'])
                    self.assertEqual(_runs(gc, img), v['gameclass_after'])
                else:
                    rec = _apply(vecs[v['record_from']]['record'], AS.SAVE_SIZE)
                    for off, x in v['record_xor']:
                        rec[off] ^= x
                    sizes = {int(k): s for k, s in v['ability_size'].items()}
                    gc, hooks = bytearray(img), []
                    ret = AS.get_game_data(gc, rec, 0, lambda a: sizes.get(a, 0), hooks)
                    self.assertEqual(ret, v['ret'])
                    self.assertEqual([list(h) for h in hooks], v['hooks'])
                    self.assertEqual(_runs(gc, img), v['gameclass_after'])


class TestSuspend(unittest.TestCase):
    def test_layout(self):
        self.assertEqual(AS.RESUME_CHARA_BYTES, 64)
        self.assertEqual(AS.RESUME_SIZE, 0x1801)
        self.assertEqual(AS.SAVE_SIZE + AS.RESUME_SIZE, 0x535d)       # 0x535d..0x5a9b unused
        self.assertEqual(AS.RESUME_CMD_BYTE, 26)

    def test_round_trip_and_checksum(self):
        gc = _image()
        a = AS.FC + AS.CHARA_BASE + 3 * AS.CHARA_SIZE
        struct.pack_into('<i', gc, a + 4 * AS.CHARA_CMD_WORD, 5)
        struct.pack_into('<i', gc, a + 4 * 13, -3)                    # a signed byte word
        struct.pack_into('<i', gc, a + 4 * 0, -1)                     # BE16, sign-extended back
        struct.pack_into('<I', gc, a + 4 * 18, 0xdeadbeef)            # BE32
        gc[AS.FC + AS.CMD_BASE + 5 * AS.CMD_SIZE + 8] = 0x9a          # command byte 2 of list 5
        buf = bytearray(AS.SUSPEND_SIZE)
        AS.set_suspend_data(gc, buf)
        self.assertEqual(buf[AS.SUSPEND_CHECKSUM], sum(buf[1:AS.SUSPEND_CHECKSUM]) & 0xff)
        self.assertFalse(any(buf[AS.SAVE_SIZE + AS.RESUME_SIZE:AS.SUSPEND_CHECKSUM]))
        tgt = _image()
        self.assertEqual(AS.get_suspend_data(tgt, buf), 1)
        self.assertEqual(struct.unpack_from('<iii', tgt, a + 4 * 18)[0], -559038737)
        self.assertEqual(struct.unpack_from('<i', tgt, a + 4 * 13)[0], -3)
        self.assertEqual(struct.unpack_from('<i', tgt, a)[0], -1)
        self.assertEqual(tgt[AS.FC + AS.CMD_BASE + 5 * AS.CMD_SIZE + 8], 0x9a)
        bad = bytearray(buf)
        bad[0x3b5b] ^= 1                                              # record checksum
        self.assertEqual(AS.get_suspend_data(_image(), bad), 0)

    def test_vectors(self):
        with open(SUSPEND_VECTORS) as fh:
            doc = json.load(fh)
        self.assertEqual(doc['schema'], 'fforacle.save.suspend/1')
        vecs = doc['vectors']
        for n, v in enumerate(vecs):
            with self.subTest(n=n, family=v['family']):
                img = _apply(v['gameclass'], GC_SIZE)
                gc = bytearray(img)
                if v['family'] == 'save_suspend':
                    self.assertEqual(v['file_offset'], AS.slot_offset(AS.SUSPEND_SLOT))
                    buf = bytearray(AS.SUSPEND_SIZE)
                    AS.set_suspend_data(gc, buf, tuple(v['now']))
                    self.assertEqual(_runs(buf), v['record'])
                    self.assertEqual(hashlib.sha256(buf).hexdigest(), v['record_sha256'])
                else:
                    buf = _apply(vecs[v['record_from']]['record'], AS.SUSPEND_SIZE)
                    for off, x in v['record_xor']:
                        buf[off] ^= x
                    hooks = []
                    AS.get_suspend_data(gc, buf, 0, lambda a: v['ability_size'], hooks)
                    self.assertEqual([list(h) for h in hooks], v['hooks'])
                self.assertEqual(_runs(gc, img), v['gameclass_after'])


class TestSlotInfo(unittest.TestCase):
    def test_summary(self):
        gc = bytearray(0x75000)
        struct.pack_into('<i', gc, AS.STORY_BANK_COUNT, 16)
        rec = bytearray(AS.SAVE_SIZE)
        rec[0] = 3
        struct.pack_into('>III', rec, 7, 10, 20, 30)          # gil of bags 0, 1, 2
        rec[0x20] = 2                                            # bag 2 in use
        rec[0x13], rec[0x14] = 5, 9
        rec[0x16a1] = 1                                          # party side 1
        rec[0x16a2 + 8:0x16aa + 8] = bytes([4, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff])
        flags = {3: 0x10, 7: 0x10}
        self.assertEqual(AS.load_save_slot_info(gc, 2, rec, lambda i: flags.get(i, 0)), 1)
        base = AS.SLOT_INFO + 2 * AS.SLOT_INFO_SIZE
        self.assertEqual(struct.unpack_from('<I', gc, base)[0], 1)
        self.assertEqual(struct.unpack_from('<I', gc, base + 8)[0], 30)           # bag 2's gil
        self.assertEqual(struct.unpack_from('<i', gc, base + 0x14)[0], 7)         # chapter
        self.assertEqual(struct.unpack_from('<i', gc, AS.SLOT_PARTY_IDS + 0x40)[0], 4)
        self.assertEqual(gc[AS.SLOT_MEMBERS + 2 * AS.SLOT_MEMBERS_SIZE + 0x30], 4)
        rec[0] = 0                                               # an empty slot: 1, not valid
        self.assertEqual(AS.load_save_slot_info(gc, 2, rec), 1)
        self.assertEqual(struct.unpack_from('<I', gc, base)[0], 0)
        rec[0] = 2
        self.assertEqual(AS.load_save_slot_info(gc, 2, rec), 0)

    def test_vectors(self):
        with open(os.path.join(HERE, 'fixtures', 'save_slotinfo_vectors.json')) as fh:
            doc = json.load(fh)
        self.assertEqual(doc['schema'], 'fforacle.save.slotinfo/1')
        self.assertEqual({v['ret'] for v in doc['vectors']}, {0, 1})
        for n, v in enumerate(doc['vectors']):
            with self.subTest(n=n):
                img = _apply(v['gameclass'], doc['gameclass_size'])
                gc, hooks, story = bytearray(img), [], v['story_flags']
                rec = _apply(v['record'], AS.SAVE_SIZE)
                ret = AS.load_save_slot_info(gc, v['slot'], rec,
                                             lambda i: story[i] if 0 <= i < len(story) else 0,
                                             lambda a: v['ability_size'], hooks)
                self.assertEqual(ret, v['ret'])
                self.assertEqual([list(h) for h in hooks], v['hooks'])
                self.assertEqual(_runs(gc, img), v['gameclass_after'])


RETAIL = os.environ.get('FFD_SAVE_BIN') or os.path.join(os.path.dirname(os.path.dirname(HERE)),
                                                      'Android', 'save.bin')


@unittest.skipUnless(os.path.exists(RETAIL), 'no local save.bin (set FFD_SAVE_BIN)')
class TestRetailFile(unittest.TestCase):
    """The user's own save.bin (never committed): every valid slot loads and re-saves
    byte-identically through the model."""

    def test_round_trip(self):
        with open(RETAIL, 'rb') as fh:
            data = fh.read()
        self.assertEqual(len(data), AS.FILE_SIZE)
        self.assertEqual(data[:4], AS.HEADER_MAGIC)
        valid = 0
        for slot in range(16):
            rec = data[AS.slot_offset(slot):AS.slot_offset(slot) + AS.SAVE_SIZE]
            if rec[0] != AS.VERSION or rec[AS.CHECKSUM] != AS.checksum(rec):
                continue
            valid += 1
            gc = _image()
            self.assertEqual(AS.get_game_data(gc, bytearray(rec), 0, lambda a: 1), 1)
            again = bytearray(AS.SAVE_SIZE)
            AS.set_game_data(gc, again, tuple(rec[0x3ae0:0x3ae6]))
            self.assertEqual(bytes(again), rec, f'slot {slot}')
        self.assertGreater(valid, 0)
        sus = data[AS.slot_offset(AS.SUSPEND_SLOT):AS.slot_offset(AS.SUSPEND_SLOT) + AS.SUSPEND_SIZE]
        if sus[0] == AS.VERSION and sus[AS.CHECKSUM] == AS.checksum(sus):
            self.assertEqual(sus[AS.SUSPEND_CHECKSUM], AS.suspend_checksum(sus))
            gc = _image()
            self.assertEqual(AS.get_suspend_data(gc, bytearray(sus), 0, lambda a: 1), 1)
            again = bytearray(AS.SUSPEND_SIZE)
            AS.set_suspend_data(gc, again, tuple(sus[0x3ae0:0x3ae6]))
            self.assertEqual(bytes(again), sus, 'suspend record')


if __name__ == '__main__':
    unittest.main()
