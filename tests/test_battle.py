"""Tests for ffd.battle (battle action resolution: hit, damage, status, apply).

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built actors; expected numbers worked out by hand from the
              formulas in docs/formats/battle_resolution.md (not by running the model);
* vectors   — tests/fixtures/battle_oracle_vectors.json: synthetic inputs and the
              outputs of the ORIGINAL ARM64 routines (tools/battle_oracle.py
              export-vectors).  No game data inside;
* retail    — skip unless the user's boot_data.dat exists (FFD_BOOT=...): the
              data-side corroboration of element / status / timed-status bits and
              the item-use magnitudes;
* oracle    — skip unless unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY=...):
              a short differential fuzz of every routine and the loader byte maps.
"""

import json
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.battle import actor as A  # noqa: E402
from ffd.battle import derive as DV  # noqa: E402
from ffd.battle import magic as MG  # noqa: E402
from ffd.battle import physical as P  # noqa: E402
from ffd.battle import status as ST  # noqa: E402
from ffd.battle import vectors as V  # noqa: E402
from ffd.battle.cint import cdiv, param_limit_adjust  # noqa: E402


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
VECTORS = os.path.join(HERE, 'fixtures', 'battle_oracle_vectors.json')


def raw_for(r, n):
    """A GetRand() value that makes GameClass::Rand(n) return r."""
    return r % n if n else 0


def party(slot=0, **kw):
    a = A.Btlact()
    a.present, a.side, a.party_slot, a.member_id = 1, 0, slot, slot
    a.dmg_rate = 100
    a.speed_factor, a.atk_factor, a.phys_taken, a.mag_taken = 16, 32, 32, 32
    a.phys_taken_pct = a.mag_taken_pct = 100
    object.__setattr__(a, 'member', A.Member())
    for k, v in kw.items():
        setattr(a, k, v)
    return a


def enemy(slot=5, **kw):
    a = party(slot, **kw)
    a.side = 1
    object.__setattr__(a, 'member', None)
    for k, v in kw.items():
        setattr(a, k, v)
    return a


# =============================================================== synthetic ===

class TestIntegerSemantics(unittest.TestCase):
    def test_c_division_truncates(self):
        self.assertEqual(cdiv(-7, 2), -3)
        self.assertEqual(cdiv(7, -2), -3)
        self.assertEqual(cdiv(-9, 16), 0)

    def test_param_limit_adjust(self):
        # GameClass::CalcParamLimitAdjust: stats above 99 count half
        self.assertEqual(param_limit_adjust(99), 99)
        self.assertEqual(param_limit_adjust(150), 125)
        self.assertEqual(param_limit_adjust(255), 177)


class TestLoaders(unittest.TestCase):
    def test_item_body_map(self):
        body = bytearray(54)
        body[0] = 0x10                 # shield
        body[9], body[10] = 0x01, 0x2a  # use magic 298
        body[21] = 0x05                # weapon element == armour weakness (same byte)
        body[32], body[33], body[34], body[35] = 9, 30, 2, 1
        body[36] = 0xF6                # STR -10
        it = A.Item.from_body(bytes(body))
        self.assertEqual(it.use_magic, 298)
        self.assertEqual((it.element, it.elem_weak), (5, 5))
        self.assertEqual((it.power, it.acc_or_evade, it.mdef, it.mevade), (9, 30, 2, 1))
        self.assertEqual(it.str, -10)

    def test_monster_body_map(self):
        body = bytearray(64)
        body[18], body[19], body[20], body[21] = 11, 22, 33, 44
        mon = A.Monster.from_body(bytes(body))
        # body[19] is EVASION and body[20] MAGIC DEFENCE (battles.md had them swapped)
        self.assertEqual((mon.defense, mon.evade, mon.mdef, mon.mevade), (11, 22, 33, 44))
        a = DV.enemy_to_btlact(A.Battle(), A.Btlact(), mon, 1)
        self.assertEqual((a.i32(0x58), a.i32(0x5c), a.i32(0x60), a.i32(0x64)), (11, 22, 33, 44))


class TestElementRace(unittest.TestCase):
    def test_points(self):
        bt = A.Battle()
        t = enemy(elem_weak=1, elem_half=2, elem_null=4, elem_absorb=8)
        self.assertEqual(P.calc_element_point(bt, t, 1, True), 24)     # x1.5
        self.assertEqual(P.calc_element_point(bt, t, 2, True), 8)      # x0.5
        self.assertEqual(P.calc_element_point(bt, t, 4, True), 0)
        self.assertEqual(P.calc_element_point(bt, t, 8, True), -16)    # absorb
        self.assertEqual(P.calc_element_point(bt, t, 16, True), 16)
        t.elem_half = 1
        self.assertEqual(P.calc_element_point(bt, t, 1, True), 12)     # weak and half
        bt.field_element, bt.field_element_pct, bt.field_element_turns = 16, 150, 1
        self.assertEqual(P.calc_element_point(bt, t, 16, True), 24)    # battlefield 150 %

    def test_race(self):
        t = enemy(race=4, race_resist=0)
        self.assertEqual(P.calc_race_point(t, 4), 24)
        t.race_resist = 4
        self.assertEqual(P.calc_race_point(t, 4), 12)


class TestPhysicalHit(unittest.TestCase):
    def _hit(self, r, **kw):
        bt = A.Battle(A.Rng([raw_for(r, 10000)]))
        a = party(hit=100)
        t = enemy(evade=10)
        for k, v in kw.items():
            obj, f = k.split('_', 1)
            setattr(a if obj == 'a' else t, f, v)
        return P.is_physic_attack_hit(bt, a, t)

    def test_threshold(self):
        # ((100 - 10) * 10000 + 1480000) / 255 = 9333
        self.assertTrue(self._hit(9333))
        self.assertFalse(self._hit(9334))

    def test_blind_attacker_halves(self):
        self.assertTrue(self._hit(4666, a_status=4))
        self.assertFalse(self._hit(4667, a_status=4))

    def test_blind_target_halves_evasion(self):
        # EVA 10 -> 5: (95 * 10000 + 1480000) / 255 = 9529
        self.assertTrue(self._hit(9529, t_status=4))
        self.assertFalse(self._hit(9530, t_status=4))

    def test_float_and_mini(self):
        bt = A.Battle(A.Rng([9999]))
        a, t = party(hit=0), enemy(evade=255)
        t.status = 0x10                                       # mini: always hit
        self.assertTrue(P.is_physic_attack_hit(bt, a, t))
        t.status = 0x2000                                     # float
        a.act = 1 << 14                                       # ground attack
        self.assertFalse(P.is_physic_attack_hit(bt, a, t))


class TestCritical(unittest.TestCase):
    def _rate(self, a, both=False):
        for r in range(0, 10001, 1):
            bt = A.Battle(A.Rng([r]))
            if both:
                bt.both_hand[(0, a.party_slot)] = True
            if not P.check_critical(bt, a):
                return r
        return None

    def test_rates(self):
        armed = party(act=1 << 11, hand0_type=1)
        self.assertEqual(self._rate(armed), 500)
        self.assertEqual(self._rate(armed, both=True), 800)
        self.assertEqual(self._rate(party(act=1 << 11)), 300)                 # unarmed
        dual = party(act=1 << 11, hand0_type=1, hand1_type=1, dual_armed=1)
        self.assertEqual(self._rate(dual), 300)                               # decompiler error case
        self.assertEqual(self._rate(enemy(act=1 << 11)), 500)
        self.assertEqual(self._rate(party(act=0, hand0_type=1)), 0)            # command can't crit


class TestPhysicalDamage(unittest.TestCase):
    def test_worked_example(self):
        # L10 STR20 W30 vs DEF5 enemy; spread Rand(128) -> 0
        # power = max(64, (3*20 + 10)*4) = 280; base = 30<<6 = 1920; DEF 5<<6 = 320
        # (1920 - 320) * 280 >> 12 = 109
        bt = A.Battle(A.Rng([0]))
        a = party(level=10, str=20, weapon_atk=30)
        t = enemy(defense=5)
        self.assertEqual(P.calc_physic_attack_dmg(bt, a, t, 100), 109)
        self.assertEqual(bt.rng.pos, 1)

    def test_modifiers(self):
        def dmg(**kw):
            bt = A.Battle(A.Rng([0]))
            a = party(level=10, str=20, weapon_atk=30)
            t = enemy(defense=5)
            for k, v in kw.items():
                obj, f = k.split('_', 1)
                setattr(a if obj == 'a' else t, f, v)
            return P.calc_physic_attack_dmg(bt, a, t, 100)
        self.assertEqual(dmg(a_act=1 << 10), 164)              # critical x1.5: 2400*280>>12
        self.assertEqual(dmg(t_phys_taken=24), 82)             # protect: 1200*280>>12
        self.assertEqual(dmg(t_elem_weak=1, a_atk_element=1), 164)
        self.assertEqual(dmg(t_elem_absorb=1, a_atk_element=1), -109)
        self.assertEqual(dmg(a_status=0x200), 164)             # berserk x1.5
        self.assertEqual(dmg(a_status=0x20), 1)                # toad attacker
        self.assertEqual(dmg(t_status=0x20), 262)              # toad target: W<<7, DEF 0

    def test_swing_applies_pending(self):
        bt = A.Battle(A.Rng([0, 0]))
        a = party(level=10, str=20, weapon_atk=30, hit=255)
        t = enemy(defense=5, hp=500, max_hp=500)
        P.set_normal_physic_attack(bt, a, t)
        self.assertEqual(t.hp_delta, -109)
        ST.reflection_damage_one(bt, t)
        self.assertEqual(t.hp, 391)


class TestMagic(unittest.TestCase):
    def test_worked_example(self):
        # formula 1, power 14 (a Fire-class spell); L10 INT30 caster
        # mult = ((10 + 60) * 64) / 9 + 64 = 561; d = 14<<6 = 896 (spread 0)
        # 896 * 561 >> 6 = 7854 -> >> 6 = 122 damage
        m = A.Magic()
        m.category, m.hit = 2, 100
        m.put(0x22, 1, 'u16')
        m.put(0x24, 1, 'u16')
        m.put(0x28, 1, 'u16')
        m.put(0x2a, 14, 'u16')
        bt = A.Battle(A.Rng([0]), magic={25: m})
        a = party(level=10, int=30)
        a.set32(0x46c, 25)
        t = enemy(hp=500, max_hp=500)
        self.assertEqual(MG.calc_magic_dmg(bt, a, t), -122)
        t.mdef = 51                                            # x(255-51)/255
        bt = A.Battle(A.Rng([0]), magic={25: m})
        self.assertEqual(MG.calc_magic_dmg(bt, a, t), -98)          # 204*7854/255 = 6283 >> 6

    def test_potion_path(self):
        # formula 6: factor x power = 50 x 2 = 100, mode 2 heal, sure hit
        m = A.Magic()
        m.put(0x22, 1, 'u16')
        m.put(0x24, 2, 'u16')
        m.put(0x28, 6, 'u16')
        m.put(0x2a, 2, 'u16')
        m.put(0x2c, 50, 'u16')
        m.put(0x42, 0x134, 'u16')
        bt = A.Battle(A.Rng([]), magic={298: m})
        a, t = party(0), party(1, hp=10, max_hp=999)
        a.set32(0x46c, 298)
        a.set32(0x468, 2)
        self.assertTrue(MG.is_magic_hit(bt, a, t))
        MG.set_magic_damage(bt, a, t)
        self.assertEqual(t.hp_delta, 100)
        ST.reflection_damage_one(bt, t)
        self.assertEqual(t.hp, 110)

    def test_magic_hit_formula(self):
        # h = 80 - MEVA 10 = 70; stat = INT 40 -> 70*100 + 70*40/2 = 8400
        m = A.Magic()
        m.hit = 80
        m.put(0x28, 1, 'u16')
        for r, want in ((8400, True), (8401, False)):
            bt = A.Battle(A.Rng([raw_for(r, 9999)]), magic={1: m})
            a, t = party(int=40), enemy(mevade=10)
            a.set32(0x46c, 1)
            self.assertEqual(MG.is_magic_hit(bt, a, t), want)


class TestStatus(unittest.TestCase):
    def test_haste_refresh(self):
        bt = A.Battle()
        bt.time_unit = 10
        a = party()
        self.assertEqual(ST.set_magic_status(bt, a, 1, 15), 1)
        self.assertEqual((a.speed_factor, a.i32(0x1b4)), (24, 150))
        self.assertEqual(ST.set_magic_status(bt, a, 1, 5), 0)          # shorter: ignored
        self.assertEqual(a.i32(0x1b4), 150)
        ST.set_magic_status(bt, a, 2, 5)                              # slow overrides
        self.assertEqual((a.speed_factor, a.i32(0x1b4)), (8, 50))

    def test_toad_toggles(self):
        bt = A.Battle()
        a = party()
        for want in (0x20, 0):
            a.status_add_commit = 0x20
            ST.add_status(bt, a)
            self.assertEqual(a.status & 0x20, want)

    def test_phoenix_down_revival(self):
        # KO removal: HP = Rand(max/16) + max/16 (at least 1)
        bt = A.Battle(A.Rng([raw_for(3, 62)]))
        a = party(max_hp=999, hp=0, status=0x80)
        a.status_remove_commit = 0x80
        ST.cls_status(bt, a)
        self.assertEqual(a.hp, 3 + 62)

    def test_float_never_on_enemies(self):
        bt = A.Battle()
        self.assertFalse(MG.calc_magic_status(bt, enemy(), 0, 10, 1))
        self.assertTrue(MG.calc_magic_status(bt, party(), 0, 10, 1))


class TestTargeting(unittest.TestCase):
    def _field(self, rows, r):
        bt = A.Battle(A.Rng([r]))
        bt.party_count = len(rows)
        for s, row in enumerate(rows):
            bt.actors[s] = party(s, row=row)
        return bt

    def test_row_weights(self):
        # front row weight 3, back row 2; r = Rand(5); first entry wins for r <= 3
        picks = [P.set_random_target(self._field((0, 1), r), 0, 0).party_slot for r in range(5)]
        self.assertEqual(picks, [0, 0, 0, 0, 1])

    def test_ko_and_decoy(self):
        bt = self._field((0, 0, 0), 2)
        bt.actors[0].status = 0x80                      # KO: skipped unless mask bit2
        bt.actors[2].state = 1 << 25                    # decoy: taken at once
        self.assertEqual(P.set_random_target(bt, 0, 0).party_slot, 2)
        self.assertEqual(bt.rng.pos, 0)


class TestDerive(unittest.TestCase):
    def test_equipment_chain(self):
        # weapon (type 1, ATK 30, ACC 90) + shield (type 16, DEF 5, EVA 30), L10 STR20 SPD15
        bt = A.Battle()
        w, s = A.Item(), A.Item()
        w.type, w.power, w.acc_or_evade = 1, 30, 90
        s.type, s.power, s.acc_or_evade = 16, 5, 30
        bt.items = {1: w, 2: s}
        m = A.Member()
        m.b[0x114] = 9
        for k, v in enumerate((300, 20, 20, 15, 10, 10, 10)):
            m.set32(0x1d4 + 4 * k, v)
        m.put(0x4e, 1, 'u16')
        m.put(0x50, 2, 'u16')
        DV.member_equip_status(bt, m)
        self.assertEqual((m.attack, m.hit, m.defense, m.evade), (35, 91, 5, 30))
        a = DV.member_to_btlact(A.Btlact(), m, 0)
        self.assertEqual((a.i32(0x4c), a.i32(0x54), a.i32(0x58), a.i32(0x5c)), (35, 91, 5, 30))


# ================================================================= vectors ===

class TestOracleVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VECTORS) as fh:
            cls.data = json.load(fh)

    def test_routines(self):
        bad = []
        seen = set()
        for v in self.data['cases']:
            ok, probs = V.replay(v)
            seen.add(v['case'])
            if not ok:
                bad.append((v['case'], probs[:2]))
        self.assertEqual(bad, [])
        self.assertEqual(seen, set(V.MODEL_CALLS))

    def test_member_equip_status(self):
        for v in self.data['equip']:
            ok, probs = V.replay_equip(v)
            self.assertTrue(ok, probs)

    def test_loaders(self):
        for v in self.data['loaders']:
            body = bytes.fromhex(v['body'])
            cls = {'item': A.Item, 'magic': A.Magic, 'monster': A.Monster}[v['which']]
            got = cls.from_body(body).bytes()
            want = bytes.fromhex(v['struct'])
            start = 0x10 if v['which'] != 'monster' else 0x08
            self.assertEqual(got[start:], want[start:], v['which'])


# ================================================================== retail ===

@unittest.skipUnless(BOOT, 'retail boot_data.dat not found (set FFD_BOOT)')
class TestRetailCorroboration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.abilities.parser import parse_magic_android
        from ffd.items.parser import parse_items_android
        from ffd.monsters.parser import parse_monsters_android
        with open(BOOT, 'rb') as fh:
            boot = fh.read()
        cls.magic = {r['id']: A.Magic.from_body(r['body']) for r in parse_magic_android(boot) if r and r['body']}
        cls.items = {r['id']: A.Item.from_body(r['body']) for r in parse_items_android(boot) if r}
        cls.mons = [r['body'] for r in parse_monsters_android(boot) if r and r.get('body') and any(r['body'])]

    def test_element_bits(self):
        # Fire, Blizzard, Thunder, Holy, Quake, Dark, Aero, Water (magic ids)
        want = {25: 0x01, 26: 0x02, 27: 0x04, 23: 0x10, 43: 0x40, 170: 0x08, 278: 0x20, 432: 0x80}
        self.assertEqual({k: self.magic[k].element for k in want}, want)

    def test_timed_status_bits(self):
        # Haste, Slow, Stop, Regen, Bio(sap), Protect, Shell, Blink, Reflect
        want = {18: 1, 4: 2, 38: 3, 17: 4, 36: 5, 8: 8, 15: 10, 14: 12, 21: 13}
        self.assertEqual({k: self.magic[k].timed_mask for k in want}, {k: 1 << b for k, b in want.items()})
        # accessories: Feather Boots = Float (bit0), Hermes Sandals = Haste, rings
        auto = {402: 0x1, 396: 0x2, 409: 0x100, 410: 0x400, 411: 0x2000, 413: 0x10}
        self.assertEqual({k: self.items[k].auto_timed for k in auto}, auto)

    def test_status_word_bits(self):
        # add: Poison, Silence, Mini, Toad, Break(stone), Death, Berserk, Confuse, Sleep
        add = {28: 0x1, 5: 0x8, 6: 0x10, 30: 0x20, 35: 0x40, 44: 0x80, 16: 0x200, 11: 0x400, 29: 0x800}
        self.assertEqual({k: (self.magic[k].b[0x3e], self.magic[k].status_mask) for k in add},
                         {k: (1, m) for k, m in add.items()})
        # item cures: Eye Drops blind, Gold Needle stone+petrifying, Cross curse
        cure = {310: 0x4, 305: 0x140, 312: 0x4000}
        self.assertEqual({k: self.magic[k].status_mask for k in cure}, cure)

    def test_item_use_magnitudes(self):
        # item body[9..10] -> magic id -> HP/MP restored (formula 6, mode 2)
        want = {420: (100, 0), 421: (500, 0), 422: (2000, 0), 423: (0, 50), 424: (0, 150),
                425: (9999, 999)}
        got = {}
        for iid in want:
            it = self.items[iid]
            m = self.magic[it.use_magic]
            bt = A.Battle(A.Rng([0] * 4), magic={it.use_magic: m}, items={iid: it})
            a, t = party(0), party(1, max_hp=9999, hp=1, max_mp=999)
            a.set32(0x46c, it.use_magic)
            a.set32(0x468, 2)
            a.set32(0x470, iid)
            MG.set_magic_damage(bt, a, t)
            got[iid] = (t.hp_delta, t.mp_delta)
        self.assertEqual(got, want)

    def test_monster_evasion_is_round(self):
        # evasion-type stats (body[19], body[21]) are overwhelmingly multiples of 5;
        # the defence-type stats (body[18], body[20]) are not
        def share(i):
            nz = [b[i] for b in self.mons if b[i]]
            return sum(1 for v in nz if v % 5 == 0) / len(nz)
        self.assertGreater(share(19), 0.8)
        self.assertGreater(share(21), 0.7)
        self.assertLess(share(18), 0.6)
        self.assertLess(share(20), 0.6)


# ================================================================== oracle ===

def _oracle():
    try:
        import battle_oracle
    except Exception:
        return None
    if not (SO and battle_oracle.HAVE_DEPS):
        return None
    return battle_oracle


@unittest.skipUnless(_oracle(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestArmOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bo = _oracle()
        cls.o = cls.bo.BattleOracle(SO)

    def test_differential_all_routines(self):
        r = random.Random(1234)
        bad = []
        for name in list(self.bo.CASES):
            for _ in range(40):
                ok, probs, _vec = self.bo.run_case(self.o, name, r)
                if not ok:
                    bad.append((name, probs[:2]))
        for name, fn in self.bo.DERIVE_CASES.items():
            for _ in range(60):
                ok, probs, _rec = fn(self.o, r)
                if not ok:
                    bad.append((name, probs[:2]))
        self.assertEqual(bad, [])

    def test_loader_maps(self):
        r = random.Random(99)
        for which, n, strs, cls, start in (('item', 54, 2, A.Item, 0x10), ('magic', 54, 2, A.Magic, 0x10),
                                           ('monster', 64, 1, A.Monster, 0x08)):
            for _ in range(20):
                body = bytes(r.getrandbits(8) for _ in range(n))
                arm = self.o.run_loader(which, body, strs)
                self.assertEqual(cls.from_body(body).bytes()[start:], arm[start:], which)


if __name__ == '__main__':
    unittest.main()
