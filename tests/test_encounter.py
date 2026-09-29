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
        exp0 = [m.i32(0x38) for m in e.members]
        e.run()
        self.assertEqual(e.bt.phase, 3)                          # victory
        # Goblin: EXP 10, gil 3, AP 1 each (monster body) — the pools at the victory
        self.assertEqual((e.result['exp'], e.result['gil'], e.result['ap']), (20, 6, 2))
        self.assertIsNone(e.stopped)
        # the whole end: 20 EXP split over 4, gil committed to the bag side, no drops → no item
        # window → EndBattle → ModeChange(3) (back to the field); HP written back
        self.assertEqual(e.returned, 3)
        self.assertEqual((e.bt.main_state, e.bt.scene_state), (0, 0))
        self.assertEqual(e.gil, 6)
        self.assertEqual([m.i32(0x38) - x for m, x in zip(e.members, exp0)], [5] * 4)
        self.assertEqual([m.i32(0x118) for m in e.members],
                         [min(e.actors[s].hp, m.i32(0x1f0)) for s, m in enumerate(e.members)])

    def test_level_up_and_job_level(self):
        E = self.E
        e = E.Encounter(self.gd, 0, 1, [E.MemberSpec(2, 1)] * 2, seed=2)   # job cap 3
        J = self.gd.jobs[2]
        for m in e.members:                                      # just below level 2 / job level 1
            m.set32(0x38, 40)
            m.put(0xec + 4, J.learn[0].threshold - 1, 'i16')
        e.run()
        self.assertEqual(e.returned, 3)
        self.assertEqual([m.get(0x114, 'i8') for m in e.members], [1, 1])      # level byte 1 = Lv 2
        self.assertEqual([m.b[0xc4 + 2] for m in e.members], [1, 1])           # job level 1
        msgs = [h[1] for h in e.bt.hooks if h[0] == 'GameClass::GetSystemMessage']
        self.assertIn(0x103, msgs)                               # level up
        self.assertIn(0x105, msgs)                               # job level up

    def test_item_window_and_recovery(self):
        """Drops enter the bag in BattleScene state 3; a victory recovers HP by member +0x174."""
        E = self.E
        e = E.Encounter(self.gd, 0, 2, [E.MemberSpec(1, 30)] * 4, seed=5)
        for m in e.members:
            m.set32(0x174, 50)                                   # "+50 % HP after battle"
        e.run()
        self.assertEqual((e.result['end'], e.returned), (3, 3))  # item window, then the field
        items = [(i, n) for i, n in zip(e.bt.drop_items, e.bt.drop_nums) if i > 0 and n > 0]
        self.assertTrue(items)
        for i, n in items:
            self.assertGreaterEqual(e.economy.counts.get(i, 0), min(n, 99))
        for s, m in enumerate(e.members):
            a = e.actors[s]
            if a.status & 0xc0:
                continue
            want = min(m.i32(0x1f0), a.hp + max(1, a.max_hp * 50 // 100))
            self.assertEqual(m.i32(0x118), want)

    def test_defeat_game_over_or_allowed(self):
        E = self.E
        b, f, _rec = self.gd.formation_list()[1500]
        e = E.Encounter(self.gd, b, f, [E.MemberSpec(1, 1)] * 2, seed=5)
        e.run()
        self.assertEqual((e.result['phase'], e.returned), (4, 1))           # Game Over → title
        self.assertEqual([m.i32(0x120) & 0x80 for m in e.members], [0x80, 0x80])   # KO persists
        e = E.Encounter(self.gd, b, f, [E.MemberSpec(1, 1)] * 2, seed=5, encounter_flags=2)
        e.run()
        self.assertEqual((e.result['phase'], e.returned), (4, 3))           # defeat allowed → field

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
