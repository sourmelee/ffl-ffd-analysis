"""FFSmith bundle: ``data/btlefc.bin`` and ``data/btlact.bin`` ("FBAC" v1) from
``ffsmith_bake._bake_battle_effects``.

The synthetic tier feeds stand-in item / magic bodies (no game data) and reads FBAC back
with the reader below, which mirrors FFSmith's ``load_btlact`` (``Engine/src/data/
btl_effect.cpp``).  The retail tier needs the user's proper OBB folder
(``Android/proper_obb`` or ``$FFD_PROPER_OBB``) and skips without it."""
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from ffd.android_export import ffsmith_bake as FB  # noqa: E402

OBB = os.environ.get("FFD_PROPER_OBB") or os.path.join(os.path.dirname(PY), "Android", "proper_obb")


def read_fbac(b: bytes) -> dict:
    """Read an FBAC v1 file (asset_pipeline.md §FBAC)."""
    assert b[:4] == b"FBAC"
    ver, ni = struct.unpack_from("<HH", b, 4)
    p = 8
    items = {}
    for _ in range(ni):
        iid, mot, hit, var = struct.unpack_from("<Hhhh", b, p)
        items[iid] = (mot, hit, var)
        p += 8
    (nm,) = struct.unpack_from("<H", b, p)
    p += 2
    magic = {}
    for _ in range(nm):
        mid, start, tgt, var, flags = struct.unpack_from("<HBhBH", b, p)
        magic[mid] = (start, tgt, var, flags)
        p += 8
    assert p == len(b), "trailing bytes"
    return {"version": ver, "items": items, "magic": magic}


def _item_body(motion, hit, variant):
    b = bytearray(54)
    b[47] = motion                                 # -> struct +0x56
    b[48:50] = hit.to_bytes(2, "big")              # -> +0x58
    b[50] = variant & 0xff                         # -> +0x5a (signed byte)
    return bytes(b)


def _magic_body(start, target, variant, flags):
    b = bytearray(64)
    b[0] = start                                   # -> +0x10
    b[37:39] = target.to_bytes(2, "big")           # -> +0x46
    b[39] = variant                                # -> +0x4e
    b[52:54] = flags.to_bytes(2, "big")            # -> +0x56
    return bytes(b)


class TestBattleEffectsSynthetic(unittest.TestCase):
    def _bake(self, files):
        items = [{"body": _item_body(0, 1, 0)}, {"body": _item_body(1, 5, 5)}, None,
                 {"body": _item_body(2, 0, -1)}]
        magic = [None, {"body": _magic_body(1, 34, 0, 0)}, {"body": _magic_body(2, 30, 3, 6)}]
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("ffd.items.parser.parse_items_android", lambda b: items), \
                mock.patch("ffd.abilities.parser.parse_magic_android", lambda b: magic):
            os.makedirs(os.path.join(td, "data"))
            counts = FB._bake_battle_effects(files, td)
            out = {}
            for nm in ("btlefc.bin", "btlact.bin"):
                path = os.path.join(td, "data", nm)
                if os.path.exists(path):
                    with open(path, "rb") as fh:
                        out[nm] = fh.read()
            return counts, out

    def test_layout_round_trips(self):
        counts, out = self._bake({"btlefc_sp.dat": b"\x01\x00\x00\x00efc", "boot_data.dat": b"x"})
        self.assertEqual(out["btlefc.bin"], b"\x01\x00\x00\x00efc")          # verbatim
        d = read_fbac(out["btlact.bin"])
        self.assertEqual(d["version"], 1)
        self.assertEqual(d["items"], {0: (0, 1, 0), 1: (1, 5, 5), 3: (2, 0, -1)})
        self.assertEqual(d["magic"], {1: (1, 34, 0, 0), 2: (2, 30, 3, 6)})
        self.assertEqual(counts, {"effects": 7, "items": 3, "magic": 2})

    def test_missing_inputs(self):
        counts, out = self._bake({})
        self.assertEqual(out, {})
        self.assertEqual(counts, {"effects": 0, "items": 0, "magic": 0})
        counts, out = self._bake({"btlefc_sp.dat": b"abcd"})                   # no boot_data: archive only
        self.assertEqual(set(out), {"btlefc.bin"})


@unittest.skipUnless(os.path.isfile(os.path.join(OBB, "btlefc_sp.dat")), "needs the proper OBB folder")
class TestBattleEffectsRetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = FB._FolderFiles(OBB)
        cls.td = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(cls.td.name, "data"))
        cls.counts = FB._bake_battle_effects(cls.files, cls.td.name)
        with open(os.path.join(cls.td.name, "data", "btlact.bin"), "rb") as fh:
            cls.d = read_fbac(fh.read())
        with open(os.path.join(cls.td.name, "data", "btlefc.bin"), "rb") as fh:
            cls.efc = fh.read()

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_archive_is_verbatim(self):
        self.assertEqual(self.efc, self.files["btlefc_sp.dat"])

    def test_presentation_fields(self):
        """The entries the retail traces play (formats/battle_presentation.md §7): a sword swings
        bank 2 entry 4 with hit effect 4/4; Fire starts with 3/1 and hits with 4/29; Cure 3/0, 4/33."""
        self.assertEqual(self.d["items"][1][:2], (1, 5))
        self.assertEqual(self.d["magic"][25][:2], (2, 30))
        self.assertEqual(self.d["magic"][1][:2], (1, 34))
        self.assertGreater(len(self.d["items"]), 500)
        self.assertGreater(len(self.d["magic"]), 400)


if __name__ == "__main__":
    unittest.main()
