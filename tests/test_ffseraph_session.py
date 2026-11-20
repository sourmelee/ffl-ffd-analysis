"""Unified native-container sessions: inspection, preservation and safe editing refusal."""
import struct
import unittest
from types import SimpleNamespace

from ffd.formats import ffseraph_save as F
from ffd.formats.save_edit import SaveEditError
from tests.test_ffseraph_save import synthetic, rehash
from ffd.saves_view.model import edit_native

PAYLOAD = ('FFSERAPH_SESSION 1 "0.1.253"\n10 123 9002 1 -1 0 2\n'
           '0 2 0 0 0 ""\n1 1 0 0 0 "A\\\"B\\\\C"\n')


def session():
    d = F.decode(synthetic())
    d['session'] = F.decode_session(PAYLOAD)
    return F.encode(d)


class TestSession(unittest.TestCase):
    def test_lossless_and_separate_purpose(self):
        raw = session()
        d = F.decode(raw)
        self.assertEqual(F.encode(d, raw), raw)
        self.assertEqual(d['session']['ticks'], 2)
        self.assertEqual(d['session']['actions'], 3)
        self.assertEqual(d['meta']['frames'], 9000)
        self.assertEqual(d['session']['frame'], 9002)
        self.assertEqual(F.persistent_fingerprint(d), F.persistent_fingerprint(F.decode(synthetic())))
        self.assertIn('suspended session', F.summary(d))
        self.assertIn('read-only', F.summary(d))
        self.assertIn('session runtime=0.1.253', '\n'.join(F.dump_lines(d)))

    def test_edits_refused_including_anchor_and_continuation(self):
        raw = session()
        for change in ('gil', 'session', 'payload', 'map'):
            d = F.decode(raw)
            if change == 'gil':
                d['gil']['wallets'][0] += 1
            elif change == 'session':
                d['session']['state'] += 1
            elif change == 'payload':
                d['session']['payload'] += ' '
            else:
                d['meta']['map'] += 1
            with self.subTest(change=change), self.assertRaisesRegex(F.FFSeraphSaveError, 'read-only'):
                F.encode(d, raw)

    def test_malformed_and_future_continuations(self):
        bad = [PAYLOAD.replace('SESSION 1', 'SESSION 2'), PAYLOAD + 'extra',
               PAYLOAD.replace('0 2 0 0 0', '0 12001 0 0 0'),
               PAYLOAD.replace('0 2 0 0 0', '27 2 0 0 0'),
               PAYLOAD.replace('0 2 0 0 0', '0 2 2147483648 0 0'),
               PAYLOAD.replace('0 2 0 0 0', '0 2 0 2 0'),
               PAYLOAD.replace('0.1.253', 'not-an-engine'), PAYLOAD + '\u00e9',
               PAYLOAD.replace('0 2 0 0 0 ""', "0 2 0 0 0 ''")]
        for p in bad:
            with self.subTest(payload=p), self.assertRaises(F.FFSeraphSaveError):
                F.decode_session(p)

    def test_std_quoted_not_shell_quoting(self):
        self.assertEqual(F._session_words('"A\\\"B\\\\C"'), ['A"B\\C'])
        self.assertEqual(F._session_words("'' A\\B"), ["''", 'A\\B'])

    def test_session_must_be_required(self):
        raw = bytearray(session())
        at = 32
        while raw[at:at + 4] != b'SUSP':
            at += 12 + struct.unpack_from('<I', raw, at + 8)[0]
        struct.pack_into('<I', raw, at + 4, 0)
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'required'):
            F.decode(rehash(raw))

    def test_derived_inspection_cannot_be_forged(self):
        d = F.decode(session())
        d['session']['ticks'] += 1
        with self.assertRaisesRegex(F.FFSeraphSaveError, 'read-only'):
            F.encode(d)

    def test_editor_refuses_session_before_applying_commands(self):
        with self.assertRaisesRegex(SaveEditError, 'read-only'):
            edit_native(SimpleNamespace(data=session()), 'party', 0, 0, 1)


if __name__ == '__main__':
    unittest.main()
