"""The save editor codec (``ffd/formats/save_edit.py``) and CLI (``tools/save_edit.py``).

Synthetic data only; the local-file tier runs on the user's own ``save.bin`` when present
(``../Android/save.bin`` or ``$FFD_SAVE_BIN``) and never writes it.
"""
from __future__ import annotations

import json
import os
import random
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'tools'))

from ffd.formats import android_save as AS  # noqa: E402
from ffd.formats import save_edit as E  # noqa: E402
import save_edit as CLI  # noqa: E402

RETAIL = os.environ.get('FFD_SAVE_BIN') or os.path.join(os.path.dirname(os.path.dirname(HERE)),
                                                      'Android', 'save.bin')


def _image(rng):
    gc = bytearray(rng.randbytes(0x4e000))
    for i in range(AS.MEMBERS):
        m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
        n = rng.randrange(0x30)
        gc[m:m + n] = bytes(rng.randrange(1, 256) for _ in range(n))
        gc[m + n] = 0
        gc[m + 0x30] = rng.randrange(256)
    for off in (AS.FC + AS.PAGE_REG, AS.FC + AS.PAGE_DEFAULT):
        struct.pack_into('<i', gc, off, rng.randrange(6))
    return gc


def _file(rec, suspend=None):
    data = bytearray(AS.FILE_SIZE)
    data[:4] = AS.HEADER_MAGIC
    data[AS.slot_offset(0):AS.slot_offset(0) + AS.SAVE_SIZE] = rec[:AS.SAVE_SIZE]
    if suspend is not None:
        o = AS.slot_offset(AS.SUSPEND_SLOT)
        data[o:o + AS.SUSPEND_SIZE] = suspend
    return E.SaveFile(bytes(data))


class TestCodec(unittest.TestCase):
    def test_writer_output_fully_covered(self):
        rng = random.Random(3)
        for _ in range(6):
            rec = bytearray(AS.SUSPEND_SIZE)
            AS.set_game_data(_image(rng), rec, (126, 1, 2, 3, 4, 5))
            rec = rec[:AS.SAVE_SIZE]
            self.assertEqual(E.encode_record(E.decode_record(rec), bytes(AS.SAVE_SIZE)), rec)

    def test_identity_on_any_bytes(self):
        rng = random.Random(4)
        for _ in range(6):
            rec = bytearray(rng.randbytes(AS.SAVE_SIZE))
            rec[AS.CHECKSUM] = AS.checksum(rec)
            self.assertEqual(E.encode_record(E.decode_record(rec), rec), rec)
            self.assertEqual(json.loads(json.dumps(E.decode_record(rec))), E.decode_record(rec))

    def test_validation(self):
        rec = bytearray(AS.SAVE_SIZE)
        rec[0] = 3
        d = E.decode_record(rec)
        for patch, msg in (({'gil': [1, 2]}, 'gil'), ({'story_bank_max': 200}, 'story_bank_max'),
                           ({'members': [{}] * 23}, 'members'), ({'bogus': 1}, 'unknown'),
                           ({'bags': [{'quantities': {'700': 1}}] * 3}, '0..639'),
                           ({'parties': [[0] * 8, [0] * 8, [0] * 7]}, r'parties\[2\]')):
            with self.subTest(patch=patch):
                with self.assertRaisesRegex(E.SaveEditError, msg):
                    E.encode_record(dict(d, **patch), rec)
        long_name = CLI.set_path(d, 'members.0.name', 'x' * 48)
        with self.assertRaisesRegex(E.SaveEditError, 'max 47'):
            E.encode_record(long_name, rec)

    def test_edits_land_where_the_game_reads(self):
        rec = bytearray(AS.SUSPEND_SIZE)
        gc = bytearray(0x4e000)
        for i in range(AS.MEMBERS):
            gc[AS.MEMBER_BASE + i * AS.MEMBER_SIZE + 0x30] = i
        AS.set_game_data(gc, rec)
        d = E.decode_record(rec)
        for path, v in (('gil.1', 4321), ('bag_in_use', 1), ('members.2.name', 'Dusk'),
                        ('members.2.hp', 55), ('bags.1.quantities.17', 3), ('bags.1.order', [17]),
                        ('event_vm.vars.1.2.5', -7), ('config.bgm_volume', 60)):
            d = CLI.set_path(d, path, v)
        out = E.encode_record(d, rec)
        tgt = bytearray(0x4e000)
        for i in range(AS.MEMBERS):
            m = AS.MEMBER_BASE + i * AS.MEMBER_SIZE
            tgt[m + 0x30] = i
            struct.pack_into('<ii', tgt, m + 0x1f0, 999, 999)
        self.assertEqual(AS.get_game_data(tgt, out), 1)
        m2 = AS.MEMBER_BASE + 2 * AS.MEMBER_SIZE
        self.assertEqual(struct.unpack_from('<I', tgt, 0x21488 + 4)[0], 4321)
        self.assertEqual(struct.unpack_from('<i', tgt, 0x21730)[0], 1)
        self.assertEqual(bytes(tgt[m2:m2 + 5]), b'Dusk\0')
        self.assertEqual(struct.unpack_from('<i', tgt, m2 + 0x118)[0], 55)
        self.assertEqual(struct.unpack_from('<I', tgt, 0x21734 + 0xa00 + 4 * 17)[0], 3)
        self.assertEqual(struct.unpack_from('<i', tgt, 0x23534 + 0xa00)[0], 17)
        self.assertEqual(struct.unpack_from('<i', tgt, AS.FC + 0xea2c + 2 * 0x140 + 20)[0], -7)
        self.assertEqual(struct.unpack_from('<I', tgt, 0x1a138)[0], 60)


class TestFile(unittest.TestCase):
    def test_guarded_writes_keep_each_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 's.bin')
            E.write_edited_file(path, b'original')
            first = E.write_edited_file(path, b'first edit', original=b'original')
            second = E.write_edited_file(path, b'second edit', original=b'first edit')
            self.assertEqual((first.name, second.name), ('s.bin.bak', 's.bin.bak.2'))
            self.assertEqual((first.read_bytes(), second.read_bytes()), (b'original', b'first edit'))
            self.assertIsNone(E.write_edited_file(path, b'second edit', original=b'second edit'))
            with self.assertRaisesRegex(E.SaveEditError, 'changed on disk'):
                E.write_edited_file(path, b'stale edit', original=b'original')
            with open(path, 'rb') as fh:
                self.assertEqual(fh.read(), b'second edit')

    def test_suspend_checksums_and_slots(self):
        sus = bytearray(AS.SUSPEND_SIZE)
        gc = bytearray(0x4e000)
        AS.set_suspend_data(gc, sus)
        f = _file(sus, sus)
        d = f.decode(15)
        self.assertTrue(d['resume']['suspend_checksum_ok'])
        d = CLI.set_path(d, 'resume.tail', 5)
        d = CLI.set_path(d, 'gil.0', 10)
        f.encode(15, d)
        raw = f.raw_slot(15)
        self.assertEqual(raw[AS.CHECKSUM], AS.checksum(raw))
        self.assertEqual(raw[AS.SUSPEND_CHECKSUM], AS.suspend_checksum(raw))
        self.assertEqual(f.decode(15)['resume']['tail'], 5)
        with self.assertRaises(E.SaveEditError):
            f.copy_slot(0, 15)
        with self.assertRaises(E.SaveEditError):
            f.encode(0, dict(f.decode(0), resume={}))
        f.copy_slot(0, 4)
        self.assertEqual(f.state(4), 'ok')
        f.clear_slot(4)
        self.assertEqual(f.state(4), 'empty')

    def test_cli_set_apply_and_refusals(self):
        sus = bytearray(AS.SUSPEND_SIZE)
        AS.set_suspend_data(bytearray(0x4e000), sus)
        with tempfile.TemporaryDirectory() as tmp:
            src, out, patch = (os.path.join(tmp, n) for n in ('s.bin', 'o.bin', 'p.json'))
            _file(sus, sus).save(src)
            self.assertEqual(CLI.main(['set', src, '--slot', '0', 'gil.2=99', '-o', out]), 0)
            self.assertEqual(E.SaveFile.load(out).decode(0)['gil'][2], 99)
            with open(patch, 'w') as fh:
                json.dump({'members': {'5': {'exp': 1000}}}, fh)
            self.assertEqual(CLI.main(['apply', out, '--slot', '0', patch, '--in-place']), 0)
            self.assertTrue(os.path.exists(out + '.bak'))
            self.assertEqual(E.SaveFile.load(out).decode(0)['members'][5]['exp'], 1000)
            self.assertEqual(CLI.main(['set', src, '--slot', '0', 'gil.0=1', '-o', src]), 2)
            self.assertEqual(CLI.main(['set', src, '--slot', '0', 'members.0.hp=70000', '-o', out]), 2)

    def test_selftest_model(self):
        self.assertEqual(CLI.main(['selftest', '--n', '4']), 0)


@unittest.skipUnless(os.path.exists(RETAIL), 'no local save.bin (set FFD_SAVE_BIN)')
class TestRetailEditor(unittest.TestCase):
    def test_identity(self):
        f = E.SaveFile.load(RETAIL)
        g = E.SaveFile(bytes(f.data))
        for s in range(E.FILE_SLOTS):
            if f.state(s) == 'ok':
                g.encode(s, json.loads(json.dumps(f.decode(s))))
        self.assertEqual(g.data, f.data)


if __name__ == '__main__':
    unittest.main()
