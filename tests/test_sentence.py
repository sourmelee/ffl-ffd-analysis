"""Tests for the field text boxes' setup (0.37.0).  Android: ``ffd.field.sentence``
(``ScriptSentence``, the inits and releases, ``IsSentenceActive``; ``MoveSentence`` is
tests/test_event_vm.py's); replay ``ffd.text.vectors`` family ``script``.  Mobile:
``ffd.mobile.sentence`` (``class_10.method_322`` and the boxes' state machine in ``method_180``).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-worked cases from docs/formats/text_layout.md "Sentences";
* vectors   — tests/fixtures/sentence_vectors.json (synthetic FieldClass worlds, fonts and op 0x01
              buffers and what the original ARM routines did, tools/text_oracle.py family
              ``script``) and tests/fixtures/mobile_sentence_vectors.json (synthetic boxes, records
              and messages written into the user's jar, tools/mobile_screen_oracle.py --part
              sentence --sentence-export);
* oracle    — skip unless unicorn + pyelftools + capstone + libjniproxy.so / Java + the jar.
"""

import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)

from ffd.field import sentence as SN  # noqa: E402
from ffd.field import vm_vars as VM  # noqa: E402
from ffd.mobile import sentence as MS  # noqa: E402
from ffd.text import vectors as TV  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIX = os.path.join(HERE, 'fixtures', 'sentence_vectors.json')
MFIX = os.path.join(HERE, 'fixtures', 'mobile_sentence_vectors.json')


class LineFont:
    """Lines at the newlines (no wrapping); records the sizes it was set to."""

    def __init__(self):
        self.sizes = []

    def set_size(self, n):
        self.sizes.append(n)

    def get_string_size_r(self, s, max_w, flag):
        lines = s.split(b'\n') if s else []
        return 0, 0, len(lines), lines


def _buf(ident=7, fin=6, shown=30, mode=0, align=1, spacing=2, x=10, y=20, w=200, h=-2, flag=0,
         a=0x102030, b=0x405060):
    buf = bytearray(0x19)
    buf[1:3] = (ident & 0xffff).to_bytes(2, 'big')
    for off, v in ((3, fin), (5, shown), (10, x), (12, y), (14, w), (16, h)):
        buf[off:off + 2] = (v & 0xffff).to_bytes(2, 'big')
    buf[7], buf[8], buf[9], buf[0x12] = mode, align, spacing, flag
    buf[0x13:0x16] = a.to_bytes(3, 'big')
    buf[0x16:0x19] = b.to_bytes(3, 'big')
    return bytes(buf)


def _slot(m, k, off):
    v = m.r32(SN.SLOTS + k * SN.SLOT_SIZE + off)
    return v - (1 << 32) if v & 0x80000000 else v


# ============================================================================ Android
class TestAndroid(unittest.TestCase):
    def setUp(self):
        self.m = VM.FieldMem()
        SN.init_sentence_info(self.m)
        self.strings = {}
        SN.init_sentence(self.m, self.strings)

    def test_word_is_signed(self):
        """``GetBuffToWord``: big-endian and signed."""
        self.assertEqual(SN.get_buff_to_word(b'\x00\x80\x00', 1), -32768)
        self.assertEqual(SN.get_buff_to_word(b'\x01\x02', 0), 0x102)

    def test_first_free_slot(self):
        """The first slot whose state is 0 takes the buffer; its lines go under its number."""
        m, calls = self.m, []
        m.w32(SN.SLOTS + 4, 2)                                   # slot 0 busy
        font = LineFont()
        ret = SN.script_sentence(m, _buf(mode=2, fin=7), font, False, lambda i: b'one\ntwo', self.strings, calls)
        self.assertEqual(ret, SN.SLOTS + SN.SLOT_SIZE)
        self.assertEqual(m.fc[SN.ACTIVE], 1)
        self.assertEqual(calls, [['GetMessageData', 7]])
        self.assertEqual(self.strings[1], [b'one', b'two'])
        self.assertEqual([_slot(m, 1, o) for o in (4, 8, 0xc, 0x10, 0x14, 0x18, 0x1c)], [1, 1, 0, 2, 7, 30, 3])
        self.assertEqual([_slot(m, 1, o) for o in (0x2c, 0x30, 0x34, 0x38, 0x3c, 0x40)],
                         [10, 20, 200, -2, 0x102030, 0x405060])
        self.assertEqual(_slot(m, 1, 0x44), 4)                   # a way out (frames out > 0)
        self.assertEqual(font.sizes, [])

    def test_no_frames_in_and_none_shown(self):
        """No frames in: straight to state 2; no frames shown: flag 2 (a key ends it)."""
        m = self.m
        SN.script_sentence(m, _buf(fin=0, shown=0, flag=5), LineFont(), True, lambda i: b'x', self.strings, [])
        self.assertEqual([_slot(m, 0, o) for o in (4, 8, 0x44)], [2, 2, 1 | 2])

    def test_small_font(self):
        font = LineFont()
        SN.script_sentence(self.m, _buf(), font, True, lambda i: b'x', self.strings, [])
        self.assertEqual(font.sizes, [14, 16])

    def test_all_busy(self):
        m = self.m
        for k in range(SN.N_SLOTS):
            m.w32(SN.SLOTS + k * SN.SLOT_SIZE + 4, 1)
        self.assertTrue(SN.is_sentence_active(m))
        self.assertEqual(SN.script_sentence(m, _buf(), LineFont(), False, lambda i: b'x', self.strings, []), 0)
        self.assertEqual(m.fc[SN.ACTIVE], 1)

    def test_active_ands_the_states(self):
        """``IsSentenceActive`` as compiled: true only when all 16 slots are in use."""
        m = self.m
        m.w32(SN.SLOTS + 4, 1)
        self.assertFalse(SN.is_sentence_active(m))

    def test_release_by_the_index_word(self):
        """``ReleaseSentence(slot)`` frees the table of the slot's index word, not its number."""
        m, hooks = self.m, []
        m.w32(SN.SLOTS, 3)                                       # slot 0's index word
        m.w32(SN.SLOTS + 0x10, 2)
        self.strings[0] = [b'a', b'b']
        self.strings[3] = [b'c', b'd']
        SN.release_sentence(m, self.strings, 0, hooks)
        self.assertEqual(self.strings[0], [b'a', b'b'])
        self.assertIsNone(self.strings[3])
        self.assertEqual(hooks, [('_FREE', 3, 0), ('_FREE', 3, 1), ('_FREE', 3)])

    def test_release_all_restores_the_indices(self):
        m = self.m
        m.fc[SN.ACTIVE] = 1
        m.w32(SN.SLOTS + 5 * SN.SLOT_SIZE, 9)
        m.w32(SN.SLOTS + 5 * SN.SLOT_SIZE + 4, 2)
        SN.release_sentences(m, self.strings, [])
        self.assertEqual(m.fc[SN.ACTIVE], 0)
        self.assertEqual([_slot(m, k, 0) for k in range(SN.N_SLOTS)], list(range(SN.N_SLOTS)))
        self.assertEqual(_slot(m, 5, 4), 0)


@unittest.skipUnless(os.path.isfile(FIX), 'sentence_vectors.json not exported')
class TestVectors(unittest.TestCase):
    def test_replay(self):
        with open(FIX) as fh:
            doc = json.load(fh)
        self.assertEqual(doc['schema'], TV.SCHEMA)
        self.assertEqual({v['case'] for v in doc['vectors']}, {'script'})
        self.assertGreaterEqual(len(doc['vectors']), 100)
        for i, vec in enumerate(doc['vectors']):
            ok, got = TV.replay(vec)
            self.assertTrue(ok, f"vector {i}: {vec['args']['ops']}")


# ============================================================================ Mobile
def _rec(ident=0, fin=4, shown=0, mode=0, x=3, y=-1, w=100, h=40, flag=0):
    rec = [0] * 21
    rec[1], rec[2] = ident >> 8, ident & 255
    rec[3], rec[4], rec[5], rec[6], rec[7], rec[8] = fin, shown, mode, 1, 2, x
    rec[9], rec[10] = (y >> 8) & 255, y & 255
    rec[11], rec[12], rec[13], rec[14] = w, (h >> 8) & 255, h & 255, flag
    rec[15:21] = [1, 2, 3, 4, 5, 6]
    return rec


class TestMobile(unittest.TestCase):
    def test_setup(self):
        """``method_322``: the first box off takes the record; mode 2 divides the frames out."""
        boxes = [[0] * MS.WORDS for _ in range(MS.N)]
        boxes[0][0] = 3
        lines = [None] * MS.N
        k = MS.setup(boxes, lines, _rec(fin=9, mode=2), lambda i: 'a\nb\nc')
        self.assertEqual(k, 1)
        v = boxes[1]
        self.assertEqual(v[:7], [1, 1, 0, 3, 9, 0, 3])
        self.assertEqual(v[10:14], [3, -1, 100, 40])
        self.assertEqual(v[14:], [0x010203, 0x040506, 2 | 4])
        self.assertEqual(lines[1], ['a', 'b', 'c'])

    def test_setup_all_busy(self):
        boxes = [[1] + [0] * (MS.WORDS - 1) for _ in range(MS.N)]
        self.assertIsNone(MS.setup(boxes, [None] * MS.N, _rec(), lambda i: 'x'))

    def test_key_ends_a_box_without_frames(self):
        """Flag 2 (no frames shown): the box stays until a key, then goes out (flag 4)."""
        v = [2, 2, 5, 1, 4, 0, 4, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2 | 4]
        boxes = [list(v)] + [[0] * MS.WORDS for _ in range(MS.N - 1)]
        self.assertEqual(MS.move(boxes, True, False), (True, False))
        self.assertEqual(boxes[0][1], 2)
        self.assertEqual(MS.move(boxes, True, True), (True, False))
        self.assertEqual(boxes[0][1], 3)

    def test_all_clear(self):
        """No box on: ``method_320`` clears them and the trigger (10, 0) is queued."""
        boxes = [[0] * MS.WORDS for _ in range(MS.N)]
        boxes[2][5] = 7
        self.assertEqual(MS.move(boxes, True, False), (False, True))
        self.assertEqual(boxes[2][5], 0)
        self.assertEqual(MS.move(boxes, False, False), (False, False))


@unittest.skipUnless(os.path.isfile(MFIX), 'mobile_sentence_vectors.json not exported')
class TestMobileVectors(unittest.TestCase):
    def test_replay(self):
        with open(MFIX) as fh:
            doc = json.load(fh)
        self.assertEqual(doc['schema'], MS.SCHEMA)
        self.assertEqual({v['family'] for v in doc['vectors']}, {'setup', 'move'})
        for i, vec in enumerate(doc['vectors']):
            ok, got = MS.replay(vec)
            self.assertTrue(ok, f"vector {i} ({vec['family']})")


def _have_arm():
    try:
        import unicorn  # noqa: F401
        import elftools  # noqa: F401
        import capstone  # noqa: F401
    except ImportError:
        return False
    return os.path.isfile(SO)


def _have_jvm():
    from ffd.mobile import jvm as MJ
    return MJ.available()


@unittest.skipUnless(_have_arm(), 'needs unicorn + pyelftools + capstone + libjniproxy.so')
class TestOracle(unittest.TestCase):
    def test_diff(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'text_oracle.py'), '--so', SO, 'diff',
                            '--family', 'script', '--n', '6', '--seed', 'unittest'],
                           capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


@unittest.skipUnless(_have_jvm(), "needs Java + the user's FFL Mobile jar")
class TestMobileOracle(unittest.TestCase):
    def test_diff(self):
        r = subprocess.run([sys.executable, os.path.join(PY_ROOT, 'tools', 'mobile_screen_oracle.py'), '--part',
                            'sentence', '--n', '30', '--seed', '4243'], capture_output=True, text=True, timeout=1800)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
