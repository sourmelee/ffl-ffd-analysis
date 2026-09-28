"""Tests for the field image-effect lifecycle (``ffd.effects.lifecycle``).

Tiers (same scheme as the battle suites):
* synthetic — hand-built scenarios with the timings the original shows (always run);
* vectors   — ``tests/fixtures/effect_lifecycle_vectors.json`` (schema
  ``fforacle.field.effect_lifecycle/1``), outputs of the ORIGINAL code, replayed through the model;
* oracle    — live differential against ``libjniproxy.so`` under Unicorn (skips without
  unicorn + pyelftools + the .so, FFD_LIBJNIPROXY=...), plus the retail opening trace
  (needs ``Android/raw_obb/btlefc_sp.dat`` + ``btlanm_sp.dat``).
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

from ffd.battle.actor import OriginalNullDeref  # noqa: E402
from ffd.effects import lifecycle as L  # noqa: E402

VECTORS = os.path.join(HERE, 'fixtures', 'effect_lifecycle_vectors.json')
SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a',
                                                       'libjniproxy.so')
RAW = os.path.join(PROJECT, 'Android', 'raw_obb')


def pkt(bank, entry, low=5, observe=1, x=(320, 150), y=(0, 0)):
    return bytes([0x25, bank, entry, observe, 3, 0, 2]) + struct.pack('>hh', *x) + bytes([2]) + \
        struct.pack('>hh', *y) + bytes([low])


def run(defs, cmds, frames, **kw):
    fx = L.FieldEffects(L.EffectArchive(defs), **kw)
    sc = L.Script(fx, cmds)
    snaps = []
    for n in range(frames):
        L.frame(fx, [sc], n)
        snaps.append((sc.done, sc.wait, [r.state for r in fx.records], [c.elapsed for c in fx.efc_list],
                      list(fx.triggers)))
    return fx, sc, snaps


class TestLifecycleSynthetic(unittest.TestCase):
    """The contract Astra implements (docs/formats/effects.md §2), one behaviour per test."""

    def test_wait15_releases_the_frame_after_the_effect_starts(self):
        fx, sc, s = run({2: {0: L.EffectDef(2)}}, [pkt(2, 0), b'\x57'], 4)
        # frame 0: 0x25 runs, record 1 -> scan sees state 2 -> trigger 0x10 with slot 0, record 2
        self.assertEqual(s[0], (False, (15, 0), [2] + [0] * 12, [1.0], [(0x10, 0)]))
        # frame 1: MoveEvent consumes it and the script continues (here: to its end)
        self.assertTrue(s[1][0])
        self.assertEqual(sc.resumed, [1])
        # the effect keeps running; the record stays 2
        self.assertEqual(s[3][2][0], 2)
        self.assertEqual(s[3][3], [4.0])

    def test_short_effects_hang_the_wait(self):
        for dur in (0, 1):
            _fx, sc, s = run({2: {0: L.EffectDef(dur)}}, [pkt(2, 0), b'\x57'], 6)
            self.assertFalse(sc.done, dur)
            self.assertEqual(s[-1][1], (15, 0))
            self.assertEqual(s[-1][2][0], 1)        # state 1 from the first scan on: no trigger

    def test_auto_release_frees_on_the_duration_tick(self):
        fx, sc, s = run({2: {0: L.EffectDef(2)}}, [pkt(2, 0, low=7), b'\x57'], 3)
        self.assertEqual(s[0][4], [(0x10, 0)])
        self.assertEqual(s[1][2][0], 0)             # controller freed at elapsed 2 -> state 3 -> removed
        self.assertEqual(fx.efc_list, [])
        self.assertEqual(fx.present, [0] * 13)

    def test_without_wait_bit_the_script_does_not_stop(self):
        _fx, sc, s = run({2: {0: L.EffectDef(2)}}, [pkt(2, 0, low=4), b'\x57'], 1)
        self.assertTrue(s[0][0])

    def test_remove_by_observe_id(self):
        fx, sc, s = run({2: {0: L.EffectDef(2)}}, [pkt(2, 0, observe=3), bytes([0x32, 0, 2]), b'\x26\x03', b'\x57'], 5)
        states = [x[2][0] for x in s]
        self.assertEqual(states[:3], [2, 2, 2])
        self.assertEqual(states[3:], [0, 0])        # 0x32 2 releases on frame 3, 0x26 removes at once
        self.assertEqual(fx.efc_list, [])           # the auto-release it forces frees it the same frame

    def test_unknown_effect_crashes_the_original(self):
        with self.assertRaises(OriginalNullDeref):
            run({2: {0: L.EffectDef(2)}}, [pkt(2, 1), b'\x57'], 2)

    def test_actor_exhaustion_skips_the_effect(self):
        fx = L.FieldEffects(L.EffectArchive({2: {0: L.EffectDef(2)}}))
        fx.present[:11] = [1] * 11                  # 11 and 12 free: still works
        self.assertEqual(fx.add_effect(2, 0, 0x3005, 0, 3, -1, -1, 0, 0, 0, 0, 1), 0)
        fx2 = L.FieldEffects(L.EffectArchive({2: {0: L.EffectDef(2)}}))
        fx2.present[:12] = [1] * 12                 # only 12 free: no source actor
        self.assertIsNone(fx2.add_effect(2, 0, 0x3005, 0, 3, -1, -1, 0, 0, 0, 0, 1))

    def test_opening_packet_decode(self):
        a = L.decode_0x25(bytes.fromhex('2507480103000201400096020000000005'))
        self.assertEqual(a, dict(bank=7, entry=72, flags=0x3005, variant=0, draw=3, observe=1,
                                 x1=320, y1=150, x2=0, y2=0))


class TestLifecycleVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VECTORS) as fh:
            cls.data = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.data['schema'], 'fforacle.field.effect_lifecycle/1')
        self.assertGreaterEqual(len(self.data['vectors']), 200)

    def test_replay(self):
        import effect_oracle as E
        bad = [(i, E.replay(v)[1][:2]) for i, v in enumerate(self.data['vectors']) if not E.replay(v)[0]]
        self.assertEqual(bad, [])

    def test_behaviours_covered(self):
        vs = self.data['vectors']
        waits = [[f['event']['wait'][0] for f in v['expect']] for v in vs]
        self.assertTrue(any(15 in w and 0 in w[w.index(15):] for w in waits), 'a released wait 15')
        self.assertTrue(any(w[-1] == 15 and len(set(w[-3:])) == 1 for w in waits), 'a hung wait 15')
        self.assertTrue(any(bytes.fromhex(c)[0] == 0x26 for v in vs for c in v['state']['script']))
        self.assertTrue(any(v['expect'][-1]['textures'] for v in vs))
        self.assertTrue(any(f['anm_used'] for v in vs for f in v['expect']))


def _deps():
    try:
        import unicorn  # noqa: F401
        import elftools  # noqa: F401
    except ImportError:
        return False
    return os.path.isfile(SO)


@unittest.skipUnless(_deps(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestLifecycleOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import effect_oracle as E
        cls.E = E
        cls.o = E.EffectOracle(SO)

    def test_trigger_queue_is_emptied_after_move_event(self):
        self.assertEqual(set(self.E.trigger_clear(self.o)), {0})

    def test_live_differential(self):
        r = random.Random(4242)
        bad = []
        for _ in range(40):
            ok, probs, _v = self.E.run_case(self.o, r)
            if not ok:
                bad.append(probs[:2])
        self.assertEqual(bad, [])

    @unittest.skipUnless(os.path.isfile(os.path.join(RAW, 'btlefc_sp.dat')), 'retail btlefc_sp.dat not found')
    def test_retail_opening(self):
        """The real opening packet on the real archives, 6 frames: lifecycle, every layer's
        KeyFrameParam, the objects' positions and the draw call sequence — model == original."""
        E = self.E

        def rd(p):
            with open(p, 'rb') as fh:
                return fh.read()
        arm, faults = E.retail_trace(self.o)
        self.assertEqual(faults, [])
        mod = E.model_retail_trace(rd(os.path.join(RAW, 'btlefc_sp.dat')), rd(os.path.join(RAW, 'btlanm_sp.dat')), rd(SO))
        for n, (a, m) in enumerate(zip(arm, mod)):
            self.assertEqual(json.loads(json.dumps(m)), json.loads(json.dumps(a)), f'frame {n}')
        self.assertEqual(arm[0]['triggers'], [[0x10, 0]])
        self.assertTrue(arm[1]['event']['done'])
        self.assertEqual(arm[-1]['textures'], [[3, 38, 0]] * 3)
        # the logo: three animation layers of anm 7/3 (ids 3, 0, 1) at screen (320, 150), frame 0/1
        anm = [op for op in arm[0]['ops'] if op[0] == 'anm']
        self.assertEqual([op[2] for op in anm], [3, 0, 1])
        self.assertEqual([op[3] for op in anm], [0.0] * 3)
        self.assertEqual([op[3] for op in arm[1]['ops'] if op[0] == 'anm'], [1.0] * 3)


class TestKeyframeVectors(unittest.TestCase):
    """``tests/fixtures/effect_keyframe_vectors.json`` (``fforacle.effect.keyframe/1``):
    SetViewParam's KeyFrameParam bytes and MtxEfcData::Draw's call sequence per frame."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(HERE, 'fixtures', 'effect_keyframe_vectors.json')) as fh:
            cls.data = json.load(fh)
        cls.sine = None
        if os.path.isfile(SO):
            from ffd.effects import keyframe as K
            with open(SO, 'rb') as fh:
                cls.sine = K.SineTable.from_so(fh.read())

    def test_schema(self):
        self.assertEqual(self.data['schema'], 'fforacle.effect.keyframe/1')

    def test_replay(self):
        import effect_oracle as E
        bad = skipped = 0
        for v in self.data['vectors']:
            ok, _p = E.replay_kf(v, self.sine)
            if ok is None:
                skipped += 1
            elif not ok:
                bad += 1
        self.assertEqual(bad, 0)
        self.assertLess(skipped, len(self.data['vectors']))

    def test_channels_covered(self):
        """Every channel and layer kind the retail data uses appears with keys, loops and
        interpolation."""
        from ffd.effects import keyframe as K
        kinds, chans, interp = set(), set(), set()
        for v in self.data['vectors']:
            d = K.EffectData(bytes.fromhex(v['state']['record']))
            for li in range(d.nlayers):
                L_ = d.layer(li)
                kinds.add(L_[1])
                for c in range(L_[4]):
                    t = d.track(L_[5] + c)
                    if t[1]:
                        chans.add(c)
                        interp.update(d.key(t[2] + k)[1] for k in range(t[1]))
        self.assertLessEqual({1, 3, 4, 5, 7}, kinds)
        self.assertEqual(chans, set(range(8)))
        self.assertEqual(interp, {0, 1})


@unittest.skipUnless(_deps(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestKeyframeOracle(unittest.TestCase):
    def test_live_differential(self):
        import effect_oracle as E
        from ffd.effects import keyframe as K
        o = E.EffectOracle(SO)
        with open(SO, 'rb') as fh:
            sine = K.SineTable.from_so(fh.read())
        r = random.Random(777)
        bad = []
        for _ in range(25):
            ok, probs, _v = E.run_kf_case(o, r, sine)
            if ok is False:
                bad.append(probs[:2])
        self.assertEqual(bad, [])

if __name__ == '__main__':
    unittest.main()
