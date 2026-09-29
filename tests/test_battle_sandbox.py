"""Tests for ``ffd.services.battle`` (Battle Sandbox): stepping a vector frame by frame must
end exactly where the batch replay ends — every shipped conformance vector, whole-action and
routine, matches the ORIGINAL's recorded outputs through the sandbox — and the probe must
leave the session untouched."""
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ffd.services import battle as B  # noqa: E402


class TestSandbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = B.load_library()

    def test_library(self):
        src = {e.source for e in self.lib}
        self.assertEqual(src, {'action', 'routine'})
        self.assertGreaterEqual(sum(e.source == 'action' for e in self.lib), 150)

    def test_every_vector_matches_when_stepped(self):
        t0 = time.time()
        bad = []
        for e in self.lib:
            s = B.Session(e)
            while not s.finished:
                s.step()
            ok, probs = s.verdict()
            if not ok:
                bad.append((e.label, probs[:2]))
            self.assertEqual(len(s.snapshots), s.n_steps + 1)
        self.assertEqual(bad, [])
        self.assertLess(time.time() - t0, 120)

    def test_snapshots_and_diffs(self):
        e = next(x for x in self.lib if x.source == 'action' and x.kind == 'magic')
        s = B.Session(e)
        s.run()
        moved = [(k, sl) for k in range(1, len(s.snapshots)) for sl in s.actors if s.changed_bytes(sl, k)]
        self.assertTrue(moved)
        k, sl = moved[0]
        names = {n for n, _o, _k, v, p, _c, _e in s.fields(sl, k) if v != p}
        self.assertTrue(names or s.unnamed_changes(sl, k))

    def test_probe_is_side_effect_free(self):
        e = next(x for x in self.lib if x.source == 'action' and x.kind == 'magic')
        s = B.Session(e)
        before = ({k: bytes(a.b) for k, a in s.actors.items()}, list(s.bt.rng.used), s.bt.rng.pos)
        r = s.probe(0, 5, 'physical', 100)
        self.assertIn('damage', r)
        m = sorted(s.bt.magic)[0]
        self.assertIn('damage', s.probe(0, 5, 'magic', m))
        self.assertEqual(({k: bytes(a.b) for k, a in s.actors.items()}, list(s.bt.rng.used), s.bt.rng.pos), before)


if __name__ == '__main__':
    unittest.main()
