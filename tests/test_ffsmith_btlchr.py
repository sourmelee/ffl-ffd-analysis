"""FFSmith bundle: ``data/btlchr.bin`` ("FBCH" v1) from ``ffsmith_bake._bake_battle_chars``.

The synthetic tier feeds the baker stand-in parsers (no game data) and reads the file back
with the reader below, which mirrors FFSmith's ``load_btlchr`` (``Engine/src/data/
battle_chr.cpp``).  The retail tier needs the user's proper OBB folder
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


def read_fbch(b: bytes) -> dict:
    """Read an FBCH v1 file (asset_pipeline.md §FBCH)."""
    p = [0]

    def take(fmt):
        v = struct.unpack_from("<" + fmt, b, p[0])
        p[0] += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    assert b[:4] == b"FBCH"
    p[0] = 4
    ver, n = take("H"), take("H")
    recs = []
    for _ in range(n):
        sprites = [take("4H") for _ in range(take("H"))]
        anims = []
        for _ in range(take("H")):
            loops = [take("3h") for _ in range(take("B"))]
            keys = []
            for _ in range(take("H")):
                dur, n_parts = take("h"), take("B")
                keys.append((dur, [take("3hB") for _ in range(n_parts)]))
            anims.append((loops, keys))
        recs.append((sprites, anims))
    jobs = {}
    for _ in range(take("H")):
        jid = take("H")
        jobs[jid] = take("4B")
    chars = {}
    for _ in range(take("H")):
        cid = take("H")
        chars[cid] = (take("H"),) + take("4B")
    mons = {}
    for _ in range(take("H")):
        mid = take("H")
        mons[mid] = take("B")
    assert p[0] == len(b), "trailing bytes"
    return {"version": ver, "records": recs, "jobs": jobs, "chars": chars, "monsters": mons}


class _Rec:
    """Stand-in for ``AnmRecord``: one sprite, one animation (a loop + two keys)."""
    sprites = [[0, 1, 1, 48, 48], [0, 51, 1, 48, 32]]
    anims = [[2, 0, 1, 0]]                       # nkeys, first key, nloops, first loop
    loops = [[0, 10, 0]]
    keys = [[4, 1, 0], [6, 1, 1]]                # duration, nparts, first part
    parts = [[0, -24, -24, 1, 1, 0, b"\xff" * 4, 0.0],
             [1, -24, -16, 1, 1, 4, b"\xff" * 4, 0.0]]

    @classmethod
    def parse(cls, raw, off=0, end=None):
        return cls()


class _Arc:
    def __init__(self, raw):
        pass

    def entry_count(self, bank):
        return 2

    def record(self, bank, entry):
        return b"", 0


class TestBattleCharsSynthetic(unittest.TestCase):
    def _bake(self, files):
        boot = bytearray(64)
        boot[59] = 3                                  # monster body[59]: record 2
        files = dict(files, **{"btlanm_sp.dat": b"x", "boot_data.dat": bytes(boot), "chara_set.dat": b"x"})
        jobs = [{"id": 1, "body": bytes(126)},                                  # Freelancer: no model
                {"id": 2, "body": bytes([0, 30, 1, 31, 1]) + bytes(121)}]
        chars = [{"id": 0, "f186": 13, "f187": 0, "f189": 0, "f190": 3, "f173": 1},
                 {"id": 5, "f186": 18, "f187": 2, "f189": 4, "f190": 5, "f173": 0}]
        mons = [{"id": 48, "body_offset": 0, "model": 532, "variant": 0},
                {"id": 7, "body_offset": 0, "model": 20, "variant": 0}]          # static: not listed
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("ffd.effects.archive.Archive", _Arc), \
                mock.patch("ffd.effects.archive.AnmRecord", _Rec), \
                mock.patch("ffd.effects.archive.anm_record_end", lambda *a: None), \
                mock.patch("ffd.jobs.parser.parse_jobs_android", lambda b: jobs), \
                mock.patch("ffd.characters.parser.parse_chara_set_android", lambda b: chars), \
                mock.patch("ffd.ports.android.monster_records", lambda b: mons):
            os.makedirs(os.path.join(td, "data"))
            sheets = FB._bake_battle_chars(files, td)
            with open(os.path.join(td, "data", "btlchr.bin"), "rb") as fh:
                return sheets, read_fbch(fh.read())

    def test_layout_round_trips(self):
        _sheets, d = self._bake({})
        self.assertEqual(d["version"], 1)
        self.assertEqual(len(d["records"]), 2)
        sprites, anims = d["records"][0]
        self.assertEqual(sprites, [(1, 1, 48, 48), (51, 1, 48, 32)])
        loops, keys = anims[0]
        self.assertEqual(loops, [(0, 10, 0)])
        self.assertEqual(keys, [(4, [(0, -24, -24, 0)]), (6, [(1, -24, -16, 4)])])
        self.assertEqual(d["jobs"], {1: (0, 0, 0, 0), 2: (30, 1, 31, 1)})
        self.assertEqual(d["chars"], {0: (13, 0, 0, 3, 1), 5: (18, 2, 4, 5, 0)})
        self.assertEqual(d["monsters"], {48: 3})

    def test_sheets_only_name_files_that_exist(self):
        files = {n: b"png" for n in ("fldchr30_0.png", "fldchr30_3.png", "fldchr31_5.png",
                                     "fldchr13_0.png", "fldchr18_0.png", "fldchr2_0.png",
                                     "fldchr20_0.png")}
        sheets, _d = self._bake(files)
        # job sheets: every palette file present; own sheets: the member palette or palette 0;
        # Toad (2) / Mini (4): the job palette or palette 0, nothing without any file;
        # party-style monster 48: fldchr20_0
        self.assertEqual(sheets, {(30, 0), (30, 3), (31, 5), (13, 0), (18, 0), (2, 0), (20, 0)})

    def test_missing_inputs_bake_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "data"))
            self.assertEqual(FB._bake_battle_chars({}, td), set())
            self.assertFalse(os.path.exists(os.path.join(td, "data", "btlchr.bin")))


@unittest.skipUnless(os.path.isfile(os.path.join(OBB, "btlanm_sp.dat")), "needs the proper OBB folder")
class TestBattleCharsRetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = FB._FolderFiles(OBB)
        cls.td = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(cls.td.name, "data"))
        cls.sheets = FB._bake_battle_chars(cls.files, cls.td.name)
        with open(os.path.join(cls.td.name, "data", "btlchr.bin"), "rb") as fh:
            cls.d = read_fbch(fh.read())

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_job_record_geometry(self):
        sprites, anims = self.d["records"][1]
        self.assertEqual(sprites[0], (1, 1, 48, 48))
        self.assertGreaterEqual(len(anims), 16)
        self.assertTrue(all(keys for rec in self.d["records"] for _l, keys in rec[1]))

    def test_rules_columns(self):
        self.assertEqual(self.d["jobs"][2][:2], (30, 1))          # Warrior: fldchr30, record 1
        for m0, r0, m1, r1 in self.d["jobs"].values():
            if m0:
                self.assertEqual((r0, r1), (1, 1))
        self.assertEqual(self.d["chars"][0][:3], (13, 0, 0))      # Sol: own sheet 13, record 0
        self.assertEqual(self.d["monsters"][48], 3)               # model 532 -> fldchr20 record 2
        self.assertEqual(len(self.d["monsters"]), 19)

    def test_sheets_exist(self):
        for m, p in self.sheets:
            self.assertIn(f"fldchr{m}_{p}.png", self.files)


if __name__ == "__main__":
    unittest.main()
