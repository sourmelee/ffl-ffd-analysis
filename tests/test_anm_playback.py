"""Tests for animation playback (ffd.effects.anime: MtxAnmData / MtxAnmCtrl) and the party-model
choice (ffd.battle.player_model).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built records and members; expected values worked out by hand from
              docs/formats/animations.md "Playback" / "Bank 0" (not by running the model);
* vectors   — tests/fixtures/anm_playback_vectors.json and player_model_vectors.json:
              synthetic inputs and the outputs of the ORIGINAL ARM64 routines
              (tools/anm_oracle.py, tools/player_model_oracle.py);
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

from ffd.battle import player_model as PM  # noqa: E402
from ffd.effects import anime as A  # noqa: E402
from ffd.effects.archive import AnmRecord  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
FIXTURES = os.path.join(HERE, 'fixtures')


def record():
    """Sprites: 0 = image 0 (0, 0) 4×2, 1 = image 1 (4, 0) 2×2, 2 = image 5 (out of range).
    Animation 0: keys of 2, 3, 1 frames, loop (1, 4) unlimited; animation 1: the same keys,
    loop (1, 4) limited to frame 3."""
    r = AnmRecord(n_anims=2)
    r.bindings = [(3, 38)]
    r.sprites = [[0, 0, 0, 4, 2], [1, 4, 0, 2, 2], [5, 0, 0, 1, 1]]
    r.anims = [[3, 0, 1, 0], [3, 0, 1, 1]]
    r.loops = [[1, 4, 0], [1, 4, 3]]
    r.keys = [[2, 1, 0], [3, 2, 1], [1, 1, 3]]
    r.parts = [[0, -2, -1, 1, 1, 0, bytes((255,) * 4), 0.0],
               [1, 5, 6, 1, 1, 1, bytes((0x80, 0x30, 0x20, 0x10)), 0.0],
               [2, 0, 0, 1, 1, 0, bytes((255,) * 4), 0.0],
               [0, 1, 1, 1, 1, 0, bytes((255,) * 4), 90.0]]
    return A.AnimeData(r.build())


class Playback(unittest.TestCase):
    def setUp(self):
        self.ad = record()

    def test_loops(self):
        self.assertEqual([A.calc_loop_frame(self.ad, 0, f) for f in (0, 1, 3, 4, 5, 9)],
                         [0, 1, 3, 1, 2, 3])
        # limited to frame 3: frame 4 and later run on
        self.assertEqual([A.calc_loop_frame(self.ad, 1, f) for f in (3, 4, 9)], [3, 4, 9])

    def test_keys_hold_the_last(self):
        self.assertEqual([A.calc_frame_index(self.ad, 1, f) for f in (0, 1, 2, 4, 5, 50)],
                         [0, 0, 1, 1, 2, 2])

    def test_draw_calls(self):
        gfx = A.Gfx()
        # frame 2 → key 1: sprite 1 (image 1 = one past the single binding: still drawn) and
        # sprite 2 (image 5: skipped); colour stored A, B, G, R = 0x80, 0x30, 0x20, 0x10
        A.draw_ops(self.ad, gfx, ['t0', 't1'], 1, 2, (0.0, 0.0, 0.0), 0, 0x80808080)
        img = [op for op in gfx.ops if op[0] == 'DrawImageEx']
        self.assertEqual(len(img), 1)
        f = [struct.unpack('<f', bytes.fromhex(x))[0] for x in img[0][1:9]]
        self.assertEqual(f, [0.0, 0.0, 2.0, 2.0, 4.0, 0.0, 2.0, 2.0])
        rgba = tuple(c * 0x80 // 255 for c in (0x10, 0x20, 0x30, 0x80))
        self.assertEqual(img[0][9:], ['t1', 1, int.from_bytes(bytes(rgba), 'big'), 9])
        self.assertEqual(gfx.ops[0], ['Push'])
        gfx = A.Gfx()
        A.draw_ops(self.ad, gfx, ['t0', None], 1, 2)                 # a null texture: skipped
        self.assertFalse([op for op in gfx.ops if op[0] == 'DrawImageEx'])

    def test_rect_is_x_y_w_h(self):
        x, y, w, h = A.anime_rect(self.ad, 0)
        self.assertEqual((x, y, w, h), (-2.0, -1.0, 9.0, 9.0))     # (-2, -1) .. (7, 8)

    def test_controller_time(self):
        c = bytearray(A.CTRL_SIZE)
        c[A.C_RUN] = 1
        struct.pack_into('<f', c, A.C_STEP, 0.5)
        A.ctrl_set_anime_id(c, 3)
        for _ in range(3):
            A.ctrl_exec(c)
        self.assertEqual(struct.unpack_from('<if', c, A.C_ANIM), (3, 1.5))
        c[A.C_RUN] = 0
        A.ctrl_exec(c)
        self.assertEqual(struct.unpack_from('<f', c, A.C_TIME)[0], 1.5)


class PlayerModel(unittest.TestCase):
    def setUp(self):
        m = bytearray(0xc0)
        m[PM.M_VARIANT], m[PM.M_JOB] = 1, 2
        struct.pack_into('<h', m, PM.M_MODEL, 13)
        m[PM.M_PAL], m[PM.M_REC], m[PM.M_JOB_PAL] = 0, 0, 5
        self.m = bytes(m)
        jobs = bytearray(PM.JOB_SIZE * 3)
        jobs[2 * PM.JOB_SIZE + 0x11 + 1] = 31
        jobs[2 * PM.JOB_SIZE + 0x14 + 1] = 1
        self.jobs = bytes(jobs)

    def test_battle_choice(self):
        self.assertEqual(PM.choose_battle(self.m, self.jobs, 0, True, True), (31, 5, 1))
        self.assertEqual(PM.choose_battle(self.m, self.jobs, PM.F_KO, True, True), (13, 0, 0))
        self.assertEqual(PM.choose_battle(self.m, self.jobs, PM.F_KO, False, True), (31, 5, 1))
        self.assertEqual(PM.choose_battle(self.m, self.jobs, 0x30, True, True), (2, 5, 3))
        self.assertEqual(PM.choose_battle(self.m, self.jobs, 0x10, True, True), (4, 5, 0))

    def test_menu_sheet_uses_record_9(self):
        self.assertEqual(PM.choose_menu(self.m, self.jobs, 0, True, True, True), (31, 5, 9))
        self.assertEqual(PM.choose_menu(self.m, self.jobs, 0x20, True, True, True), (2, 5, 3))
        self.assertEqual(PM.key_of(31, 5, 9), 31 | 5 << 16 | 9 << 24)

    def test_chara_image_fallback(self):
        calls = []
        self.assertEqual(PM.chara_image_name(31, 5, False, lambda n: False, calls),
                         'fldchr31_0.dat')
        self.assertEqual(calls, [['isFileExist', 'fldchr31_5.dat']])
        self.assertEqual(PM.chara_image_name(31, 5, True, lambda n: False, []), 'fldchr31_5_1.dat')


class Vectors(unittest.TestCase):
    def check(self, name, mod):
        with open(os.path.join(FIXTURES, name)) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], mod.SCHEMA)
        self.assertEqual({v['case'] for v in data['vectors']}, set(mod.FAMILIES))
        bad = [(k, v['case']) for k, v in enumerate(data['vectors']) if not mod.replay(v)[0]]
        self.assertEqual(bad, [])

    def test_playback(self):
        self.check('anm_playback_vectors.json', A)

    def test_player_model(self):
        self.check('player_model_vectors.json', PM)


try:
    import anm_oracle as AO
    import player_model_oracle as PO
except Exception:                                                   # pragma: no cover
    AO = PO = None


@unittest.skipUnless(AO is not None and AO.HAVE_DEPS and os.path.exists(SO),
                     'needs unicorn + pyelftools + libjniproxy.so')
class Oracle(unittest.TestCase):
    def test_fresh_cases(self):
        import random
        for oracle, mod in ((AO.AnmOracle(SO), AO), (PO.ModelOracle(SO), PO)):
            fams = A.FAMILIES if mod is AO else PM.FAMILIES
            for fam in fams:
                r = random.Random(f'unittest:{fam}')
                for _ in range(20):
                    case = mod.GEN[fam](r)
                    got, exp = mod.run(oracle, case)
                    self.assertEqual(got, exp, fam)


if __name__ == '__main__':
    unittest.main()
