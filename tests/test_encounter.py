"""Tests for ``ffd.services.encounter`` (Battle Sandbox, retail encounters) and the
``Battle.overrides`` seam it relies on.  The retail tier needs ``Android/raw_obb``
(boot_data.dat, bsc.dat, form.bin)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from ffd.battle import actor as A  # noqa: E402

RAW = os.environ.get('FFD_RAW_OBB') or os.path.join(os.path.dirname(PY), 'Android', 'raw_obb')


class TestOverrides(unittest.TestCase):
    def test_default_empty_and_native_only(self):
        bt = A.Battle()
        self.assertEqual(bt.overrides, {})
        bt.overrides['X'] = lambda: 7
        self.assertEqual(A.call(bt, 'X', lambda: 1), 0)          # not native: hook, override ignored
        self.assertEqual(bt.hooks[-1], ('X',))
        bt.native = frozenset({'X'})
        self.assertEqual(A.call(bt, 'X', lambda: 1), 7)


def _retail():
    return all(os.path.isfile(os.path.join(RAW, f)) for f in ('boot_data.dat', 'bsc.dat', 'form.bin'))


@unittest.skipUnless(_retail(), 'needs Android/raw_obb boot_data.dat + bsc.dat + form.bin')
class TestRetailEncounter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.services.assets import AssetSource
        from ffd.services import encounter as E
        cls.E = E
        cls.gd = E.GameData(AssetSource(raw_dir=RAW))

    def test_two_goblins(self):
        E = self.E
        e = E.Encounter(self.gd, 0, 1, [E.MemberSpec(1, 10)] * 4, seed=1)
        self.assertEqual([self.gd.formations[0][1]['enemies'][k]['enemy_id'] for k in (0, 1)], [1, 1])
        e.run()
        self.assertEqual(e.bt.phase, 3)                          # victory
        # Goblin: EXP 10, gil 3, AP 1 each (monster body) — the totals the result screen pays
        self.assertEqual((e.bt.exp_total, e.bt.gil_total, e.bt.ap_total), (20, 6, 2))
        self.assertIsNone(e.stopped)

    def test_manual_player_input(self):
        E = self.E
        e = E.Encounter(self.gd, 0, 1, [E.MemberSpec(1, 10)] * 2, player='manual', seed=3)
        e.run()
        self.assertIsNotNone(e.waiting)
        slot = e.waiting
        e.choose(slot, 1, e.targets(1)[0])
        self.assertIsNone(e.waiting)
        e.step(5)
        self.assertEqual(e.actors[slot].i32(0x474), 1)          # the queued command

    def test_script_ai_runs_retail_monsters(self):
        """The whole-action BSC executor models every op: every retail monster script is
        runnable, and a formation with script AI runs frames without a 'not modelled' stop."""
        cov = self.E.ai_coverage(self.gd)
        self.assertEqual(cov['blocked'], [])                   # every op is modelled
        E = self.E
        sid = cov['ok'][0]
        for b, f, rec in self.gd.formation_list():
            if any(x['enemy_id'] == sid for x in rec['enemies']):
                e = E.Encounter(self.gd, b, f, [E.MemberSpec(1, 1)] * 4, ai='script')
                e.run(3000)
                self.assertIsNone(e.stopped)
                break

if __name__ == '__main__':
    unittest.main()
