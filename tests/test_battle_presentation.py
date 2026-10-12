"""Battle presentation (``ffd.battle.presentation``): resting poses, moves, effect-driven poses.

* ``TestPresentationModels`` — hand-built cases of the behaviour FFSmith and FFSeraph rely on
  (no game data, no ARM).
* ``TestPresentationVectors`` — ``tests/fixtures/battle_presentation_vectors.json``
  (``fforacle.battle.presentation/1``, ``tools/presentation_oracle.py export-vectors``): the
  ORIGINAL SetChrWaitAnim / MovePos + MtxObjCtrl::Exec / SetViewParam's bound-object writes on
  synthetic states, replayed through the models.  objlayer vectors with polar offsets need the
  SinToDeg table of your own libjniproxy.so and are skipped without it.
* ``TestPresentationOracle`` — a live differential (needs unicorn + pyelftools + the .so).
"""
import json
import os
import random
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY)
sys.path.insert(0, PY)
sys.path.insert(0, os.path.join(PY, 'tools'))

from ffd.battle import presentation as P  # noqa: E402
from ffd.battle.actor import Btlact  # noqa: E402

VECTORS = os.path.join(HERE, 'fixtures', 'battle_presentation_vectors.json')
SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a',
                                                       'libjniproxy.so')


def _deps():
    try:
        import unicorn  # noqa: F401
        import elftools  # noqa: F401
    except ImportError:
        return False
    return os.path.isfile(SO)


def _obj(x, y, anim=0, flip=0):
    o = P.ObjCtrl()
    o.b[0x19] = o.b[0x1a] = 1
    o.b[P.ANM + P.A_EXEC] = 1
    o.sf(0x28, x)
    o.sf(0x2c, y)
    o.set32(0x40, flip)
    for i in range(4):
        o.sf(0x44 + 4 * i, 1.0)
    o.sf(P.ANM + P.A_SPEED, 1.0)
    o.set32(P.ANM + P.A_OVR, -1)
    o.set32(0x19c, -1)
    P.set_anime_id(o, anim)
    return o


def _actor(side=0, animated=1):
    a = Btlact()
    a.b[0] = 1
    a.set32(0x14, side)
    a.b[0x628] = animated
    return a


class TestPresentationModels(unittest.TestCase):
    def test_step_forward_is_two_frames_of_the_walk_cycle(self):
        a, o = _actor(), _obj(400.0, 80.0)
        self.assertEqual(P.move_pos(a, o, 376, 80, -1, 0), 1)        # |dx| / 12 = 2 frames
        self.assertEqual((o.anim, o.u32(0x40)), (P.WALK, 0))          # dx > 0: facing stays 0
        xs = []
        for _ in range(3):
            P.obj_exec(o)
            xs.append((o.f(0x28), o.f(0xb8), o.anim))
        # the drawn copy (+0xb8) is taken before the step: it lags one frame
        self.assertEqual(xs, [(388.0, 400.0, 13), (376.0, 388.0, 13), (376.0, 376.0, 0)])

    def test_walking_back_faces_right_and_short_moves_jump(self):
        a, o = _actor(), _obj(376.0, 80.0)
        P.move_pos(a, o, 400, 80, -1, 0)
        self.assertEqual(o.u32(0x40), 1)                              # dx < 0: sign bit
        a2, o2 = _actor(), _obj(395.0, 80.0, anim=4)
        self.assertEqual(P.move_pos(a2, o2, 400, 80, -1, 0), 1)       # 5 px: 0 frames → jump
        self.assertEqual((o2.f(0x28), o2.anim, o2.b[0x178]), (400.0, 0, 0))
        a3, o3 = _actor(), _obj(400.0, 80.0)
        self.assertEqual(P.move_pos(a3, o3, 400, 80, -1, 0), 0)       # already there

    def test_monster_moves_keep_their_facing(self):
        a, o = _actor(side=1, animated=0), _obj(100.0, 80.0, flip=0)
        P.move_pos(a, o, 160, 80, -1, -1)
        self.assertEqual((o.u32(0x40), o.anim), (0, P.WALK))

    def test_resting_poses(self):
        cases = [((0, 0), 0), ((0x80, 0), 9), ((0x1, 0), 3), ((0x40, 0), 3), ((0x10, 0x20000), 0), ((0, 0x1), 3),
                 ((0, 0x100000), 1), ((0, 0x20000), 10), ((0x20, 0x20000), 0)]
        for (st, sw), want in cases:
            a, o = _actor(), _obj(400.0, 80.0, anim=4)
            a.set32(0xb4, st)
            a.set32(0xb8, sw)
            P.chr_wait_anim(0, a, o, [], P.EfcList())
            self.assertEqual(o.anim, want, (hex(st), hex(sw)))

    def test_run_away_pose_and_mirrored_side(self):
        a, o = _actor(), _obj(400.0, 80.0)
        P.chr_wait_anim(1, a, o, [], P.EfcList())                     # BC+0x7dec bit 0: running
        self.assertEqual((o.anim, o.u32(0x40) & 1, a.b[0x62b]), (P.WALK, 1, 1))
        a, o = _actor(), _obj(400.0, 80.0)
        a.b[0xbd] = 0x80                                              # +0xbc bit 15 (set while confused)
        P.chr_wait_anim(1, a, o, [], P.EfcList())
        self.assertEqual((o.anim, o.u32(0x40) & 1, o.b[0x170]), (0, 1, 1))

    def test_status_overlay_priority(self):
        a = _actor()
        a.set32(0xb4, (1 << 3) | (1 << 2) | (1 << 9))
        P.chr_status_disp(a, [])
        self.assertEqual((a.b[0x834], a.i32(0x838), a.b[0x505]), (1, 10, 1))   # bit 9 beats 3 and 2
        a.set32(0xb4, 0x80)                                           # KO: no overlay
        P.chr_status_disp(a, [])
        self.assertEqual(a.b[0x834], 0)

    def test_status_effect_starts_once(self):
        a, o = _actor(), _obj(400.0, 80.0)
        a.set32(0x190, 1)
        a.set32(0x194, 4)
        efc = P.EfcList(active=[7], flags={7: [1, 0, 0]}, play_result=7)
        hooks = []
        P.chr_wait_anim(0, a, o, hooks, efc)
        self.assertEqual(hooks[-1][0], 'EffectPlay')
        self.assertEqual(int.from_bytes(a.b[0x188:0x190], 'little'), 7)
        self.assertEqual(efc.flags[7][:2], [0, 1])                    # not auto-released, flagged
        hooks = []
        P.chr_wait_anim(0, a, o, hooks, efc)                          # already playing: no second one
        self.assertNotIn('EffectPlay', [h[0] for h in hooks])

    def test_pack_round_trip(self):
        frames = [bytes(8).hex(), bytes([0, 1, 1, 0, 0, 0, 0, 2]).hex(), bytes([0, 1, 1, 0, 0, 0, 0, 2]).hex()]
        packed = P.pack_frames(frames)
        self.assertEqual(packed[1], [[1, '0101'], [7, '02']])
        self.assertEqual(packed[2], [])
        self.assertEqual(P.unpack_frames(packed), frames)


class TestPresentationVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VECTORS) as fh:
            cls.data = json.load(fh)
        cls.sine = None
        if os.path.isfile(SO):
            from ffd.effects import keyframe as K
            with open(SO, 'rb') as fh:
                cls.sine = K.SineTable.from_so(fh.read())

    def test_schema(self):
        self.assertEqual(self.data['schema'], P.SCHEMA)
        cases = {v['case'] for v in self.data['vectors']}
        self.assertEqual(cases, {'presentation_wait', 'presentation_move', 'presentation_objlayer'})

    def test_replay(self):
        bad, skipped = [], 0
        for i, v in enumerate(self.data['vectors']):
            ok, why = P.replay(v, self.sine)
            if ok is None:
                skipped += 1
            elif not ok:
                bad.append((i, v['case'], why))
        self.assertEqual(bad, [])
        self.assertLess(skipped, len(self.data['vectors']) // 4)

    def test_coverage(self):
        """Every resting pose, the status-effect start and release, moves, jumps and no-ops,
        animation layers and child layers bound to objects."""
        from ffd.effects import keyframe as K
        anims, hooks, rets, kind3, child = set(), set(), set(), 0, 0
        for v in self.data['vectors']:
            e = P.unpack_expect(v['case'], v['expect'])
            if v['case'] == 'presentation_wait':
                anims.add(struct.unpack_from('<i', bytes.fromhex(e['obj']), P.ANM + P.A_ANIM)[0])
                hooks.update(h[0] for h in e['hooks'])
            elif v['case'] == 'presentation_move':
                rets.add(e['ret'])
            else:
                d = K.EffectData(bytes.fromhex(v['state']['record']))
                for li in v['state']['binds']:
                    L_ = d.layer(int(li))
                    kind3 += L_[0] == 0 and L_[1] == 3
                    child += L_[0] == 0 and L_[6] != 0
        self.assertLessEqual({0, 1, 3, 9, 10, 13}, anims)
        self.assertEqual(hooks, {'SetStatusPal', 'EffectPlay', 'Finalize', 'Initialize'})
        self.assertEqual(rets, {0, 1})
        self.assertGreater(kind3, 10)
        self.assertGreater(child, 10)


@unittest.skipUnless(_deps(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestPresentationOracle(unittest.TestCase):
    def test_live_differential(self):
        import effect_oracle as EO
        import presentation_oracle as PO
        from ffd.effects import keyframe as K
        o, eo = PO.UnitOracle(SO), EO.EffectOracle(SO)
        with open(SO, 'rb') as fh:
            sine = K.SineTable.from_so(fh.read())
        r = random.Random(4242)
        bad = []
        for fam in PO.FAMILIES:
            for _ in range(15):
                ok, vec, model = PO.run_unit(fam, o, eo, r, sine)
                if not ok:
                    bad.append((fam, PO._diff(vec['expect'], model)))
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
