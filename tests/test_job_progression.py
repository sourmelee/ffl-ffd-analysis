"""Tests for ffd.jobs.progression (AP → job level → abilities → slots → commands).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built records; expected values worked out by hand from the
              decompilation (docs/formats/job_progression.md), not from the model;
* vectors   — tests/fixtures/job_oracle_vectors.json: 480 cases produced by
              running the ORIGINAL ARM64 routines on synthetic tables
              (tools/job_oracle.py export-vectors).  No game data inside;
* retail    — skip unless the user's boot_data.dat exists (FFD_BOOT=...);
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

from ffd.jobs import progression as P  # noqa: E402


def _find(env, *rel):
    p = os.environ.get(env)
    if p and os.path.isfile(p):
        return p
    for r in rel:
        q = os.path.join(PROJECT, *r)
        if os.path.isfile(q):
            return q
    return None


BOOT = _find('FFD_BOOT', ('Android', 'raw_obb', 'boot_data.dat'), ('Android', 'proper_obb', 'boot_data.dat'))
SO = _find('FFD_LIBJNIPROXY', ('Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so'))
VECTORS = os.path.join(HERE, 'fixtures', 'job_oracle_vectors.json')


def job_body(learn=(), *, side=3, equip=0, growth=(100,) * 7, equip_class=0, slots=2,
             innate=(), order=0, flags=3):
    b = bytearray(126)
    b[0] = side
    struct.pack_into('>I', b, 5, equip)
    b[9:16] = bytes(growth)
    b[16], b[17] = equip_class, slots
    b[18:18 + len(innate)] = bytes(innate)
    for k, (thr, kind, ident) in enumerate(learn):
        struct.pack_into('>hBh', b, 24 + 5 * k, thr, kind, ident)
    b[124], b[125] = order, flags
    return bytes(b)


def mkjob(jid=0, learn=(), **kw):
    learn = list(learn) + [(1, 0, 0)] * (20 - len(learn))
    return P.decode_job_record(job_body(learn, **kw), jid)


def member(job=0, lv=0, cap=20, ap=0, **kw):
    m = P.MemberProgress(job=job, **kw)
    m.job_levels[job], m.job_caps[job], m.job_ap[job] = lv, cap, ap
    return m


def ability(i, cost=1, cat=0, prio=0, cmd=0, rank=0, f130=0):
    return P.AbilityDef(i, '', cost, 0, 0, 0, cat, prio, cmd, rank, 0, 0, 0, f130, (0, 0), (0, 0), 0, 0)


def command(i, mask=0):
    return P.CommandDef(i, '', 0, 0, 0, 0, 0, 0, 0, 0, mask, 0, 0, 0, 0, 0, 0)


class TestRecords(unittest.TestCase):
    def test_job_record_layout(self):
        j = P.decode_job_record(job_body([(10, 1, 4), (20, 0, 0), (35, 2, 84)], side=2,
                                         equip=0x00648462, equip_class=1, innate=(4, 5),
                                         order=2, flags=3), 2)
        self.assertEqual((j.side_mask, j.equip_type_mask, j.equip_class, j.base_slots),
                         (2, 0x00648462, 1, 2))
        self.assertEqual(j.innate, (4, 5, 0, 0, 0, 0))
        self.assertEqual(j.learn[0], P.LearnEntry(10, 1, 4))
        self.assertEqual(j.learn[2], P.LearnEntry(35, 2, 84))
        self.assertEqual((j.menu_order, j.flags, j.ap_enabled, j.listed), (2, 3, True, True))
        self.assertEqual(j.cumulative_ap()[:3], [10, 30, 65])

    def test_ability_and_command_layout(self):
        body = bytes([2, 0, 0, 0, 6, 3, 6, 0, 7] + [0] * 8 + [0x0c, 12, 50, 0, 0, 0x0b, 1])
        d = P.decode_ability_record(body, 21)
        self.assertEqual((d.cost, d.category, d.priority, d.command, d.rank), (2, 6, 3, 6, 7))
        self.assertEqual((d.flags130, d.mod1, d.sort_group, d.sort_flags), (0x0c, (12, 50), 0x0b, 1))
        self.assertFalse(d.selectable)
        c = P.decode_command_record(bytes.fromhex(
            '0064040064101ee80000002005000000020005020000000003'), 6)
        self.assertEqual((c.status_block, c.category_mask, c.menu_flags, c.side_mask),
                         (0x1ee8, 0x2, 3, 0))


class TestAddAp(unittest.TestCase):
    def setUp(self):
        self.jobs = [mkjob(0, [(10, 0, 0), (20, 0, 0), (30, 0, 0), (40, 0, 0)])]

    def test_carry_cap_and_discard(self):
        m = member(cap=3)
        r = P.add_ap(self.jobs, m, 25)          # 25 ≥ 10 → Lv1, 15 < 20 → stop, keep 15
        self.assertEqual((r.levelled, m.job_levels[0], m.job_ap[0]), (True, 1, 15))
        r = P.add_ap(self.jobs, m, 5)           # 20 ≥ 20 → Lv2, 0 < 30 → stop
        self.assertEqual((r.levelled, m.job_levels[0], m.job_ap[0]), (True, 2, 0))
        r = P.add_ap(self.jobs, m, 100)         # Lv3 == cap → leftover 70 discarded
        self.assertEqual((r.levelled, m.job_levels[0], m.job_ap[0], r.levels_gained), (True, 3, 0, 1))
        self.assertFalse(P.is_member_add_ap_enable(self.jobs[0], m))
        r = P.add_ap(self.jobs, m, 50)          # called anyway: gate passes, nothing to gain, AP zeroed
        self.assertEqual((r.levelled, m.job_levels[0], m.job_ap[0]), (False, 3, 0))

    def test_insufficient_keeps_ap(self):
        m = member(ap=3)
        r = P.add_ap(self.jobs, m, 4)
        self.assertEqual((r.levelled, m.job_levels[0], m.job_ap[0], r.trace), (False, 0, 7, []))

    def test_mastery(self):
        jobs = [mkjob(0, [(1, 0, 0)] * 20)]
        m = member(lv=18)
        r = P.add_ap(jobs, m, 10)
        self.assertEqual((r.levelled, m.job_levels[0], m.job_ap[0], r.levels_gained), (True, 20, 0, 2))
        self.assertFalse(P.is_member_add_ap_enable(jobs[0], m))

    def test_learn_kinds_and_messages(self):
        jobs = [mkjob(0, [(1, 1, 5), (1, 2, 30), (1, 3, 1), (1, 1, 5), (1, 2, 30),
                          (1, 2, 300), (1, 1, 130)])]
        m = member()
        r = P.add_ap(jobs, m, 7)
        self.assertEqual(r.learned, [(1, 5), (2, 30), (3, 1), (2, 300), (1, 130)])
        self.assertEqual((m.abilities, m.magic, m.job_levels[0]), ({5}, {30}, 7))
        self.assertEqual(r.trace, ['init_slots', 'job_status'] + ['job_status'] * 7)

    def test_shared_ability_is_silent(self):
        jobs = [mkjob(0, [(1, 1, 5)])]
        m = member()
        r = P.add_ap(jobs, m, 1, shared_abilities={5})
        self.assertEqual((r.learned, m.abilities, m.job_levels[0]), ([], set(), 1))

    def test_disabled_job_gate(self):
        jobs = [mkjob(0, [(10, 1, 4)], flags=2)]
        m = member(ap=3)
        r = P.add_ap(jobs, m, 50)
        self.assertEqual((r.levelled, m.job_ap[0], m.job_levels[0]), (False, 3, 0))
        self.assertFalse(P.is_member_add_ap_enable(jobs[0], m))

    def test_level20_gate_reads_kind_bytes(self):
        # At Lv20 the entry gate reads +0x54 (kinds[0] | kinds[1] << 8) as the "threshold".
        m = member(lv=20, ap=7)
        P.add_ap([mkjob(0, [(1, 1, 3), (1, 0, 0)])], m, 5)
        self.assertEqual(m.job_ap[0], 0)                  # gate passed → AP zeroed
        m = member(lv=20, ap=7)
        P.add_ap([mkjob(0, [(1, 0, 0), (1, 0, 0)])], m, 5)
        self.assertEqual(m.job_ap[0], 7)                  # gate failed → untouched


class TestSlotsAndStats(unittest.TestCase):
    def test_capacity(self):
        learn = [(1, 0, 0)] * 9 + [(1, 3, 1)] + [(1, 0, 0)] * 8 + [(1, 3, 1), (1, 0, 0)]
        j = mkjob(4, learn, slots=2)
        for lv, want in ((9, 2), (10, 3), (18, 3), (19, 4), (20, 4)):
            self.assertEqual(P.slot_capacity(j, member(job=4, lv=lv)), want, lv)
        self.assertEqual(P.slot_capacity(mkjob(4, learn, slots=5), member(job=4, lv=20)), 6)
        self.assertEqual(P.slot_capacity(mkjob(4, learn, slots=2, flags=2), member(job=4, lv=20)), 2)

    def test_jobless_bonus(self):
        jobless = mkjob(1, [], slots=4, flags=2)
        self.assertEqual(P.slot_capacity(jobless, member(job=1, lv=19)), 4)
        self.assertEqual(P.slot_capacity(jobless, member(job=1, lv=20)), 6)

    def test_job_level_stat_bonus(self):
        final, plain = P.job_status_values(100, 50, 20, (150, 33, 100, 100, 100, 100, 100), 10,
                                           bonus_hp=2)
        # HP: 100*256*150/100 = 38400; +10% → 42240; +2*256 → 42752 >> 8 = 167
        self.assertEqual(final, (167, 18, 22, 22, 22, 22, 22))
        self.assertEqual(plain, (152, 16, 20, 20, 20, 20, 20))
        final, _ = P.job_status_values(9000, 5000, 250, (150, 150, 150, 100, 100, 100, 100), 20)
        self.assertEqual(final[:3], (9999, 999, 255))


class TestMenuCapsMastery(unittest.TestCase):
    def test_job_menu(self):
        jobs = [mkjob(i, [], side=s, order=o) for i, (s, o) in
                enumerate([(0, 0), (3, 1), (1, 9), (2, 3), (3, 5), (1, 3)])]
        self.assertEqual(P.job_menu(jobs, 0b111110, 1), [1, 5, 4, 2])
        self.assertEqual(P.job_menu(jobs, 0b111110, 2), [1, 3, 4])
        self.assertEqual(P.job_menu(jobs, 0b000010, 3), [1])

    def test_caps_and_jp(self):
        j = mkjob(2, [])
        m = member(job=2, cap=3, jp=1)
        self.assertTrue(P.raise_job_cap(j, m, 2))
        self.assertEqual((m.job_caps[2], m.jp), (4, 0))
        self.assertFalse(P.raise_job_cap(j, m, 2))
        m = member(job=2, cap=20, jp=5)
        self.assertFalse(P.can_raise_job_cap(j, m, 2))
        self.assertFalse(P.can_raise_job_cap(mkjob(2, [], flags=2), member(job=2, cap=3, jp=5), 2))
        m = P.MemberProgress(jp=250)
        P.add_jp(m, 10); self.assertEqual(m.jp, 255)
        P.add_jp(m, -300); self.assertEqual(m.jp, 0)
        m.job_system = False; P.add_jp(m, 3); self.assertEqual(m.jp, 0)
        self.assertEqual(P.new_game_caps(), [3] * 20)

    def test_all_master(self):
        jobs = [mkjob(0, [], flags=0), mkjob(1, [], flags=2), mkjob(2, [], side=1),
                mkjob(3, [], side=2), mkjob(4, [], side=3)]
        m = P.MemberProgress(side_mask=1)
        m.job_levels[2] = m.job_levels[4] = 20
        self.assertTrue(P.is_job_all_master(jobs, m))
        m.job_levels[4] = 19
        self.assertFalse(P.is_job_all_master(jobs, m))
        m.job_levels[4] = 20; m.job_system = False
        self.assertFalse(P.is_job_all_master(jobs, m))

    def test_rewards(self):
        party = [P.RewardMember(True, True, exp_pct=10, ap_pct=50), P.RewardMember(True, False),
                 P.RewardMember(False, True, ap_pct=100)]
        r = P.battle_rewards(101, 100, 20, party)
        self.assertEqual((r['exp_each'], r['gil'], r['ap'], r['ap_receivers']), (55, 100, 30, [0]))
        r = P.battle_rewards(1, 0, 20, [P.RewardMember(True, False)] * 2)
        self.assertEqual((r['exp_each'], r['ap'], r['ap_receivers']), (1, 0, []))


class TestAbilitiesToCommands(unittest.TestCase):
    def setUp(self):
        self.defs = [ability(0), ability(1, cmd=1), ability(2, cmd=2),
                     ability(3, cost=2, cat=6, prio=1, cmd=6, rank=1),   # White Lv1
                     ability(4, cost=2, cat=6, prio=2, cmd=6, rank=3),   # White Lv2
                     ability(5),                                         # Counter-like passive
                     ability(6, cost=2, cat=9, cmd=11, rank=1),          # Battle Arts
                     ability(7, cost=2, cat=6, prio=8, cmd=6, rank=0xff, f130=0x0c),  # hidden Lv8
                     ability(8, cmd=12, f130=0x01)]                      # magic-derived
        self.cmds = [command(i, {6: 0b10, 11: 1 << 5, 12: 1 << 16}.get(i, 0)) for i in range(13)]

    def test_equip_list_dedupes_family(self):
        self.assertEqual(P.selectable_abilities(self.defs, {3, 4, 5, 6, 7}), [4, 5, 6])
        self.assertEqual(P.selectable_abilities(self.defs, {3, 4, 5, 6}, commands_only=True), [4, 6])

    def test_innate_upgrade(self):
        job = mkjob(0, [], innate=(3, 6))
        self.assertEqual(P.innate_abilities(job, self.defs, {4}), [3, 6])   # 4 lacks flags bit2
        self.assertEqual(P.innate_abilities(job, self.defs, {7}), [7, 6])   # hidden Lv8 upgrades

    def test_commands_and_spell_levels(self):
        job = mkjob(0, [], innate=(6,))
        st = P.collect_passives(job, self.defs, self.cmds, learned={3, 4, 5}, slots=[5, 3, -1, 0],
                                capacity=3)
        self.assertEqual(st.selected, [1, 6, 5, 3])
        self.assertEqual(P.battle_commands(st, self.defs), [1, 11, 6, 2, 3, 4])
        # equipping Lv1 still grants every learned same-cost level of the command (1 | 3)
        self.assertEqual(st.command_levels[1], 0b11)
        magic = [(1, 1), (1, 2), (1, 3), (1, 0), (5, 1)]
        self.assertEqual(P.castable_spells(magic, {0, 1, 2, 3}, st.command_levels), [0, 1, 3])
        st = P.collect_passives(job, self.defs, self.cmds, learned=set(), slots=[], capacity=0,
                                known_magic_categories={16})
        self.assertIn(12, P.battle_commands(st, self.defs))

    def test_same_command_keeps_higher_rank(self):
        st = P.PassiveState()
        for u in (4, 3):
            P.add_passive(st, u, self.defs, self.cmds, set())
        self.assertEqual(st.selected, [4])


@unittest.skipUnless(os.path.isfile(VECTORS), 'tests/fixtures/job_oracle_vectors.json missing')
class TestAgainstARMVectors(unittest.TestCase):
    def test_all_vectors(self):
        import job_oracle
        with open(VECTORS) as fh:
            cases = json.load(fh)['cases']
        self.assertGreaterEqual(len(cases), 400)
        bad = [(i, c['fn']) for i, c in enumerate(cases) if not job_oracle.check_case(c)]
        self.assertEqual(bad, [])
        fns = {c['fn'] for c in cases}
        self.assertEqual(fns, {'AddAp', 'IsMemberAddApEnable', 'SetJobStatus', 'InitMemberAbilitySlot',
                               'CreateMemberSelectAbilityList', 'Passives', 'LearnLv',
                               'IsJobAllMaster', 'AddExp', 'LevelUp'})


@unittest.skipUnless(BOOT, 'retail boot_data.dat not found (set FFD_BOOT)')
class TestRetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BOOT, 'rb') as fh:
            cls.boot = fh.read()
        cls.jobs = P.parse_job_records(cls.boot)
        cls.defs = P.parse_ability_defs(cls.boot)

    def test_structural_invariants(self):
        import job_progression
        jobs, defs, cmds, magic = job_progression.load(self.boot)
        bad = [n for n, ok, _ in job_progression.validate(jobs, defs, cmds, magic) if not ok]
        self.assertEqual(bad, [])

    def test_known_rows(self):
        wm = self.jobs[5]
        self.assertEqual(wm.learn[0], P.LearnEntry(20, 1, 19))
        self.assertEqual(self.defs[19].command, 6)
        self.assertEqual(sum(e.threshold for e in self.jobs[2].learn), 4790)
        self.assertEqual(wm.innate[0], 25)
        # Light-side menu with jobs 1..18 learned: Red Mage sorts before White (menu_order 5)
        self.assertEqual(P.job_menu(self.jobs, 0x7FFFE, 1), [1, 2, 3, 4, 8, 5, 6, 7, 9, 11, 13, 15, 17])
        self.assertEqual(P.job_menu(self.jobs, 0x7FFFE, 2), [1, 2, 3, 4, 8, 5, 6, 7, 10, 12, 14, 16, 18])

    def test_new_game_cap_from_scenario(self):
        from ffd.boot.scenario import parse_scenario_android
        caps = {r['tail'][5 + 10] for r in parse_scenario_android(self.boot)}
        self.assertEqual(caps, {3})


try:
    import job_oracle
    HAVE_ORACLE = job_oracle.HAVE_DEPS and SO is not None
except Exception:  # pragma: no cover
    HAVE_ORACLE = False


@unittest.skipUnless(HAVE_ORACLE, 'unicorn/pyelftools or libjniproxy.so missing')
class TestAgainstOriginalARM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = job_oracle.JobOracle(SO)

    def test_synthetic_differential(self):
        _, fails, by = job_oracle.diff(self.o, 120, 99)
        self.assertEqual(fails, [], by)

    @unittest.skipUnless(BOOT, 'retail boot_data.dat not found')
    def test_retail_differential(self):
        with open(BOOT, 'rb') as fh:
            stats = job_oracle.retail(self.o, fh.read(), 15)
        self.assertEqual({k: f for k, (t, f) in stats.items() if f}, {})


if __name__ == '__main__':
    unittest.main()
