"""Tests for ffd.menus.ability: the ability cells, the ability list, SetJobStatus / ChangeJob,
and the Ability, Job and Formation screens.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built worlds; expected values worked out by hand from
              docs/formats/ability_job.md (not by running the model);
* vectors   — tests/fixtures/menu_ability_vectors.json: synthetic inputs and the outputs of
              the ORIGINAL ARM64 routines (tools/ability_oracle.py);
* oracle    — skip unless unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY=...).
"""

import json
import os
import random
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.menus import ability as A  # noqa: E402
from ffd.menus import ability_vectors as AV  # noqa: E402
from ffd.menus import equip as E  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
VECTORS = os.path.join(HERE, 'fixtures', 'menu_ability_vectors.json')

CHARA = 2


def world(slots=4, party=(CHARA,)):
    """One or more members (side mask 3, job 1), 8 abilities of cost 1 / 2 / 3, a 3-job table,
    a flat level table (thresholds 100·(k+1), HP 0x0100 → 256, MP 0x0010 → 16, stat 20)."""
    w = A.AbilityWorld()
    struct.pack_into('<8i', w.gc, E.PARTY, *(list(party) + [-1] * (8 - len(party))))
    struct.pack_into('<8i', w.gc, E.PARTY + 0x20, *([-1] * 8))
    struct.pack_into('<i', w.gc, A.U.ABIL_COUNT, 16)
    struct.pack_into('<i', w.gc, A.JOB_COUNT, 3)
    for c in party:
        mo = w.m(c)
        w.gc[mo + A.U.M_INDEX] = c
        w.gc[mo + A.M_SIDE] = 3
        w.gc[mo + A.M_JOB] = 1
        w.gc[mo + A.M_JOB_ON] = 1
        struct.pack_into('<h', w.gc, mo + A.M_SLOTS, slots)
    for aid, cost in ((1, 1), (2, 2), (3, 1), (4, 1), (5, 2), (6, 3), (7, 1), (8, 1)):
        w.abilities[E.ABIL_SIZE * aid + A.A_COST] = cost
    for lv in range(A.LEVEL_ROWS):
        o = 9 * lv
        if o + 7 <= len(w.levels):
            struct.pack_into('>hh', w.levels, o + 2, 0x0100, 0x0010)
            w.levels[o + 6] = 20
        to = 0x10 + 9 * lv
        if lv < 0x62 and to + 4 <= len(w.levels):
            struct.pack_into('>I', w.levels, to, 100 * (lv + 1))
    for j in range(3):
        o = E.JOB_SIZE * j
        for k in range(7):
            w.jobs[o + A.J_GROWTH + k] = 100
        w.jobs[o + A.J_SLOTS] = 2
        w.jobs[o + A.J_SIDE] = 3
        w.jobs[o + A.J_AP] = 1
    w.gc[A.LEARNED_JOBS] = 0x07
    return w


def cells(w, c=CHARA):
    return [w.cell(w.m(c), k) for k in range(6)]


class TestCells(unittest.TestCase):
    def test_set_runs_and_overlap(self):
        w = world(slots=4)
        mo = w.m(CHARA)
        self.assertEqual(A.set_member_slot_ability(w, mo, 1, 2), 1)      # cost 2 at cell 1
        self.assertEqual(cells(w), [0, 2, -1, 0, 0, 0])
        self.assertEqual(A.set_member_slot_ability(w, mo, 2, 3), 1)      # into its continuation
        self.assertEqual(cells(w), [0, 0, 3, 0, 0, 0])                   # the whole run went
        self.assertEqual(A.set_member_slot_ability(w, mo, 3, 2), 0)      # 3 + 2 > 4: refused
        self.assertEqual(A.set_member_slot_ability(w, mo, 0, 0), 0)      # id < 1
        self.assertEqual(cells(w), [0, 0, 3, 0, 0, 0])

    def test_add_takes_the_first_room(self):
        w = world(slots=4)
        mo = w.m(CHARA)
        A.set_member_slot_ability(w, mo, 0, 1)
        self.assertEqual(A.add_member_slot_ability(w, mo, 5), 1)         # cost 2: cells 1..2
        self.assertEqual(cells(w), [1, 5, -1, 0, 0, 0])
        self.assertEqual(A.add_member_slot_ability(w, mo, 3), 1)         # cost 1: cell 3
        self.assertEqual(cells(w), [1, 5, -1, 3, 0, 0])
        self.assertEqual(A.add_member_slot_ability(w, mo, 4), 0)         # no empty cell

    def test_add_checks_only_the_first_cell(self):
        # the quirk: only the first cell of the run must be empty; what follows is cleared
        w = world(slots=4)
        mo = w.m(CHARA)
        A.set_member_slot_ability(w, mo, 1, 1)
        self.assertEqual(A.add_member_slot_ability(w, mo, 5), 1)
        self.assertEqual(cells(w), [5, -1, 0, 0, 0, 0])

    def test_release_and_upper(self):
        w = world(slots=4)
        mo = w.m(CHARA)
        A.set_member_slot_ability(w, mo, 0, 6)                           # cost 3
        A.release_member_slot_ability(w, mo, 2)                          # a continuation cell
        self.assertEqual(cells(w), [0, 0, 0, 0, 0, 0])
        A.set_member_slot_ability(w, mo, 3, 1)
        # a cost-2 ability asked at cell 3: 3 + 2 > 4 → the cell's own ability is lifted, the
        # starts min(3, 3) = 3 (no: 3 + 2 > 4) then min(2, 2) = 2 (cells 2, 3 empty) → 2;
        # the lifted ability goes back to cell 3
        self.assertEqual(A.is_set_member_slot_ability_to_upper(w, mo, 3, 2), 2)
        self.assertEqual(cells(w), [0, 0, 0, 1, 0, 0])


class TestLists(unittest.TestCase):
    def test_innate_and_upgrade(self):
        w = world()
        mo = w.m(CHARA)
        w.jobs[E.JOB_SIZE * 1 + A.J_INNATE + 1] = 4                      # job 1 innate: [4]
        for aid, cat, pri in ((4, 2, 1), (7, 2, 3)):
            w.abilities[E.ABIL_SIZE * aid + A.A_CATEGORY] = cat
            w.abilities[E.ABIL_SIZE * aid + A.A_PRIORITY] = pri
        w.abilities[E.ABIL_SIZE * 7 + A.A_FLAGS] = 4                     # an upgrade
        w.gc[mo + A.U.M_ABIL_BITS] = 1 << 7                              # learned 7
        A.set_member_slot_ability(w, mo, 0, 1)
        A.init_member_ability_slot(w, mo, True)
        self.assertEqual(w.innate_n(mo), 1)
        self.assertEqual(struct.unpack_from('<h', w.gc, mo + A.M_INNATE)[0], 7)
        self.assertEqual(cells(w), [0] * 6)                              # reset

    def test_select_list(self):
        w = world()
        mo = w.m(CHARA)
        w.gc[mo + A.U.M_ABIL_BITS] = 0b11111000                          # 3..7
        w.abilities[E.ABIL_SIZE * 5 + A.A_FLAGS] = 8                     # hidden
        for aid, cat, pri in ((4, 1, 1), (6, 1, 2)):
            w.abilities[E.ABIL_SIZE * aid + A.A_CATEGORY] = cat
            w.abilities[E.ABIL_SIZE * aid + A.A_PRIORITY] = pri
        n = A.create_member_select_ability_list(w, mo, False)
        ids = [struct.unpack_from('<i', w.gc, A.SEL_LIST + 4 * k)[0] for k in range(n)]
        self.assertEqual(ids, [3, 6, 7])                                 # 6 replaced 4 in place
        A.set_member_slot_ability(w, mo, 0, 7)
        A.make_list_ability_set_check(w, mo)
        self.assertEqual([A.is_ability_set_check(w, a) for a in (3, 6, 7)], [0, 0, 1])


class TestJobStatus(unittest.TestCase):
    def test_level_slots_and_stats(self):
        w = world()
        mo = w.m(CHARA)
        struct.pack_into('<i', w.gc, mo + A.M_EXP, 250)                  # thresholds 100, 200: level 2
        w.gc[mo + A.M_JOB_LV + 1] = 20                                   # Freelancer 20: +2 cells
        jo = E.JOB_SIZE * 1
        w.jobs[jo + A.J_LEARN_KIND] = 3                                  # entry 0: a cell
        struct.pack_into('<h', w.jobs, jo + A.J_LEARN_ID, 1)
        struct.pack_into('<h', w.gc, mo + A.M_BONUS_HP, 10)
        A.set_job_status(w, mo, False)
        self.assertEqual(w.gc[mo + A.M_LEVEL], 2)
        self.assertEqual(w.slots(mo), 5)                                 # 2 + 2 + 1
        stats = struct.unpack_from('<7i', w.gc, mo + A.M_STATS)
        # HP: 0x0100 << 8 = 65536 ·100/100, +10·256, + 20 % → (65536 + 2560 + 13107) >> 8 = 317
        self.assertEqual(stats[0], (65536 + 2560 + 13107) >> 8)
        # MP: 0x10 << 8 = 4096 + 20 % = 4915 → 19; STR: 20·256 = 5120 + 1024 → 24
        self.assertEqual(stats[1], 4915 >> 8)
        self.assertEqual(stats[2], (5120 + 1024) >> 8)
        base = struct.unpack_from('<7i', w.gc, mo + A.M_BASE)
        self.assertEqual(base[0], (65536 + 2560) >> 8)                   # no job-level bonus

    def test_change_job_returns_equipment(self):
        w = world()
        mo = w.m(CHARA)
        struct.pack_into('<h', w.gc, mo + A.M_EQUIP, 40)
        w.set_count(40, 98)
        A.set_member_slot_ability(w, mo, 0, 1)
        A.change_job(w, mo, 2)
        self.assertEqual(w.count(40), 99)
        self.assertEqual(struct.unpack_from('<h', w.gc, mo + A.M_EQUIP)[0], 0)
        self.assertEqual(w.gc[mo + A.M_JOB], 2)
        self.assertEqual(cells(w), [0] * 6)                              # SetJobStatus(true)
        self.assertEqual(w.count(0), 4)                                  # empty slots count item 0


class TestScreens(unittest.TestCase):
    def test_ability_screen_set(self):
        w = world()
        mo = w.m(CHARA)
        w.gc[mo + A.U.M_ABIL_BITS] = 1 << 3
        w.set_menu32(A.MN_MODE, A.MODE_ABILITY)
        A.create_select_ability_list(w, mo)
        w.set_menu32(A.MN_CUR, 0)
        A.ability_func(w, A.Input(trigger=A.K_OK))                       # OK on cell 0 → list
        self.assertEqual(w.menu32(A.MN_STATE), 1)
        w.set_menu32(A.MN_CUR2, 1)                                       # ability 3
        A.ability_func(w, A.Input(trigger=A.K_OK))
        self.assertEqual(w.cell(mo, 0), 3)
        self.assertEqual(w.menu32(A.MN_STATE), 0)
        w.set_menu32(A.MN_STATE, 1)
        w.hooks.clear()
        A.ability_func(w, A.Input(trigger=A.K_OK))                       # already set: buzzer
        self.assertIn(('SE', A.SE_BUZZER), w.hooks)

    def test_job_preview_and_change(self):
        w = world()
        mo = w.m(CHARA)
        w.jobs[E.JOB_SIZE * 2 + A.J_GROWTH] = 200                        # job 2: double HP
        A.set_job_status(w, mo, True)
        struct.pack_into('<i', w.gc, mo + A.M_HP, 100)
        w.set_menu32(A.MN_MODE, A.MODE_JOB)
        A.open_job_screen(w)
        self.assertEqual([w.menu32(A.MN_JOBS + 4 * k) for k in range(w.menu32(A.MN_JOBS_N))], [1, 2])
        w.set_menu32(A.MN_STATE, 1)
        w.set_menu32(A.MN_CUR, 1)
        A.job_func(w, A.Input(trigger=A.K_OK))
        self.assertEqual(w.menu32(A.MN_STATE), 2)
        self.assertEqual(w.menu32(A.MN_NOW), 256)
        self.assertEqual(w.menu32(A.MN_AFTER), 512)
        self.assertEqual(w.gc[mo + A.M_JOB], 1)                          # back to the old job
        self.assertEqual(struct.unpack_from('<i', w.gc, mo + A.M_HP)[0], 100)
        A.job_func(w, A.Input(trigger=A.K_OK))
        self.assertEqual((w.menu32(A.MN_MODE), w.menu32(A.MN_FOLLOW)), (A.MODE_ABILITY, 2))
        A.open_ability_screen(w)
        self.assertEqual(w.gc[mo + A.M_JOB], 2)
        self.assertIn(('Dialog', A.MSG_JOB_CHANGED), w.hooks)

    def test_formation_swap_and_rows(self):
        w = world(party=(2, 5, 7))
        A.open_formation_screen(w)
        self.assertEqual((w.menu32(A.MN_JOB_MODE), w.menu32(A.MN_CUR)), (0, -1))
        A.formation_func(w, A.Input(trigger=A.K_RIGHT))                  # member 2 → back row
        self.assertEqual(struct.unpack_from('<i', w.gc, w.m(2) + A.M_ROW)[0], 1)
        f = A.FormWidget(1, 0)
        A.formation_func(w, A.Input(), f)                                # pick position 0
        f = A.FormWidget(1, 2)
        A.formation_func(w, A.Input(), f)                                # swap with position 2
        self.assertEqual([w.party_member(p) for p in range(3)], [7, 5, 2])
        self.assertEqual(struct.unpack_from('<i', w.gc, w.m(2) + A.M_ROW)[0], 1)   # rows follow
        self.assertEqual(w.menu32(A.MN_STATE), 0)


# ================================================================= vectors ===
@unittest.skipUnless(os.path.exists(VECTORS), 'no menu_ability_vectors.json')
class TestVectors(unittest.TestCase):
    def test_all_vectors_replay(self):
        d = json.load(open(VECTORS))
        self.assertEqual(d['schema'], AV.SCHEMA)
        bad = []
        for i, v in enumerate(d['cases']):
            ok, probs = AV.replay(v)
            if not ok:
                bad.append((i, v['case'], probs[:2]))
        self.assertEqual(bad, [])
        self.assertGreaterEqual(len(d['cases']), 200)
        self.assertEqual({v['case'] for v in d['cases']}, set(AV.CALLS))


    def test_engine_projection(self):
        import ability_oracle as AO
        d = json.load(open(VECTORS))
        seen = set()
        for v in d['cases']:
            if v['case'] in seen or not AO._engine_ok(v):
                continue
            seen.add(v['case'])
            rec = AO.project_vector(v)
            self.assertEqual(rec['ret'], v['expect']['ret'])
            for st in (rec['before'], rec['after']):
                self.assertTrue(all(len(m) == 26 for m in st['members']))
                self.assertEqual(len(st['list']['bits']), 20)
            for e in rec['equip_log']:
                self.assertEqual((len(e), len(e[5]), len(e[6])), (7, 7, 13))
        self.assertEqual(seen, set(AV.CALLS))


# ==================================================================== bake ===
def _retail(name):
    p = os.environ.get('FFD_' + name.split('.')[0].upper())
    if p and os.path.isfile(p):
        return p
    for d in ('raw_obb', 'proper_obb'):
        q = os.path.join(PROJECT, 'Android', d, name)
        if os.path.isfile(q):
            return q
    return None


def read_fabj(b):
    """Parse a data/ability.bin ("FABJ" v1 or v2) -- the layout FFSmith's load_ability reads.
    v2 (2026-12-02) appends both modifier type/value pairs to each ability record."""
    assert b[:4] == b'FABJ'
    version = struct.unpack_from('<I', b, 4)[0]
    assert version in (1, 2)
    o = 8

    def u(fmt):
        nonlocal o
        v = struct.unpack_from(fmt, b, o)
        o += struct.calcsize(fmt)
        return v

    def name():
        nonlocal o
        n = b[o]
        o += 1 + n
        return b[o - n:o].decode('utf-8')
    (n,) = u('<H')
    levels = b[o:o + n]
    o += n
    (n,) = u('<H')
    jobs = []
    for _ in range(n):
        jid, side, types, cls = u('<HBIB')
        growth = list(u('<7B'))
        (slots,) = u('<B')
        innate = list(u('<6B'))
        learn = [u('<hBh') for _ in range(20)]
        order, flags = u('<BB')
        jobs.append({'id': jid, 'side': side, 'types': types, 'cls': cls, 'growth': growth, 'slots': slots,
                     'innate': innate, 'learn': learn, 'order': order, 'flags': flags, 'name': name()})
    (n,) = u('<H')
    abil = [(u('<HBbBBIHBBB') + (u('<4B') if version >= 2 else ()), name()) for _ in range(n)]
    return {'levels': levels, 'jobs': jobs, 'abilities': abil, 'end': o}


@unittest.skipUnless(_retail('boot_data.dat'), 'needs the retail boot_data.dat')
class TestBakeAbility(unittest.TestCase):
    def test_fabj_layout(self):
        import tempfile
        from ffd.android_export.ffsmith_bake import _bake_ability_rules
        boot = open(_retail('boot_data.dat'), 'rb').read()
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, 'data'))
            n = _bake_ability_rules(boot, td)
            b = open(os.path.join(td, 'data', 'ability.bin'), 'rb').read()
        f = read_fabj(b)
        self.assertEqual(f['end'], len(b))
        self.assertEqual(len(f['jobs']), n)
        t = [struct.unpack_from('<I', boot, 4 * i)[0] for i in range(10)]
        self.assertEqual(f['levels'], boot[t[8]:t[9]])      # the level table as the game copies it
        warrior = next(j for j in f['jobs'] if j['id'] == 2)
        self.assertEqual((warrior['side'], warrior['slots'], warrior['order'], warrior['flags'] & 1), (3, 2, 2, 1))
        self.assertEqual(warrior['learn'][0], (10, 1, 4))  # job level 1: Battle Arts for 10 AP
        abil = {r[0][0]: r[0] for r in f['abilities']}
        self.assertEqual(len(f['abilities']), 113)
        self.assertEqual((abil[108][1], abil[108][2], abil[108][3], abil[108][7]), (2, 6, 8, 12))   # White Magic Lv8


# ================================================================== oracle ===
def _oracle():
    try:
        import ability_oracle
    except Exception:
        return None
    if not (os.path.exists(SO) and ability_oracle.HAVE_DEPS):
        return None
    return ability_oracle


@unittest.skipUnless(_oracle(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestArmOracle(unittest.TestCase):
    def test_differential(self):
        ao = _oracle()
        o = ao.AbilityOracle(SO)
        r = random.Random(1357)
        bad = []
        for name, fn in ao.CASES.items():
            for _ in range(6):
                ok, probs, _v = fn(o, r)
                if not ok:
                    bad.append((name, probs[:2]))
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
