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
from ffd.battle import script_attack as SA  # noqa: E402
from ffd.battle import scheduler as SC  # noqa: E402
from ffd.battle import status as ST  # noqa: E402
from ffd.battle import vectors as V  # noqa: E402
from ffd.battle import death as DE  # noqa: E402
from ffd.battle import auto as AU  # noqa: E402
from ffd.battle.commands import Command  # noqa: E402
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
BSC = _find('FFD_BSC', ('Android', 'raw_obb', 'bsc.dat'), ('Android', 'proper_obb', 'bsc.dat'))
SO = _find('FFD_LIBJNIPROXY', ('Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so'))
VECTORS = os.path.join(HERE, 'fixtures', 'battle_oracle_vectors.json')
ACTION_VECTORS = os.path.join(HERE, 'fixtures', 'action_oracle_vectors.json')
AI_VECTORS = os.path.join(HERE, 'fixtures', 'action_oracle_ai_vectors.json')
FUSION_VECTORS = os.path.join(HERE, 'fixtures', 'action_oracle_fusion_vectors.json')
WIN_VECTORS = os.path.join(HERE, 'fixtures', 'action_oracle_win_vectors.json')
INITBTL_VECTORS = os.path.join(HERE, 'fixtures', 'action_oracle_initbtl_vectors.json')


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
        a.act = 1 << 14                                       # misses Float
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

    def test_normal_magic_attack(self):
        # BSC ATK_MAGIC (INT) base 32 (Chocobo's kick), L10 INT30, no element / race:
        # d = 32*64 = 2048 (spread 0); 2048*561 >> 6 = 17952; enemy MDEF 0, factor 32/32;
        # dmg_rate 100 -> 17952 >> 6 = 280
        bt = A.Battle(A.Rng([0]))
        a, t = party(level=10, int=30), enemy(hp=900, max_hp=900)
        self.assertEqual(MG.calc_normal_magic_attack_dmg(bt, a, t, True, 32), -280)
        a.race_override, t.race = 0x10, 0x10          # race hit: x24/16
        bt = A.Battle(A.Rng([0]))
        self.assertEqual(MG.calc_normal_magic_attack_dmg(bt, a, t, True, 32), -420)
        bt = A.Battle(A.Rng([0]))
        MG.set_normal_magic_attack(bt, a, t, True, False, 32)
        self.assertEqual(t.hp_delta, -420)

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

    def test_category_17_wrapper_silence_toad_gate(self):
        from ffd.battle.action import magic_blocked

        m = A.Magic()
        m.category = 17
        m.b[0x20] = 0x2a
        a = party()

        self.assertFalse(magic_blocked(a, m))
        a.status |= 1 << 3
        self.assertFalse(magic_blocked(a, m))
        a.status = 1 << 5
        self.assertTrue(magic_blocked(a, m))
        m.b[0x20] |= 1 << 6
        self.assertFalse(magic_blocked(a, m))
        a.status |= 1 << 3
        self.assertTrue(magic_blocked(a, m))
        a.status = 1 << 3
        m.category = 2
        self.assertTrue(magic_blocked(a, m))

    def test_attack_status_bit_zero_makes_spell_sure_hit_without_rng(self):
        m = A.Magic()
        m.target_flags = 0x2a
        m.effect_kind = 0
        m.status_mode = 1
        m.status_mask = 4
        bt = A.Battle(A.Rng(), magic={72: m})
        a = party()
        a.set32(0x46c, 72)
        SA.bsc_set_attack_status(a, 1)

        for t in (enemy(5), enemy(6)):
            self.assertTrue(MG.is_magic_hit(bt, a, t))
            MG.set_magic_damage(bt, a, t)
        self.assertEqual(a.state & 0x2000, 0x2000)
        self.assertEqual(bt.rng.used, [])


class TestScriptAttack(unittest.TestCase):
    """BSC ATTACK (0x6E) — expected values worked by hand from battle_resolution.md §7.7."""

    CHOCOBO_KICK = bytes.fromhex('6e 01 00 00 00 0064 00 0020 00 00 0000')    # ATK_MAGIC 100% base 32
    REQUIEM = bytes.fromhex('6e 02 00 00 00 0064 00 0080 00 00 0003')         # ATK_MAGIC_MND base 128, st 3
    TOUCH = bytes.fromhex('6e 01 00 00 00 0000 00 0000 00 00 0000')           # power 0

    def test_attack_status_bits(self):
        a = party()
        SA.bsc_set_attack_status(a, 0x1fff)          # bit12 clears act bit11 set by bit6
        self.assertEqual(a.state, 0xe000)
        self.assertEqual(a.act, 0x20 | 0x40 | 0x80 | 0x1000 | 0x2000 | 0x4000 | 0x8000 | 0x40000)
        a.state |= 0x10001
        a.act |= 0x700 | 0x800 | 0x1
        SA.bsc_clear_attack_status(a)
        self.assertEqual((a.state, a.act), (0x10001, 0x701))

    def test_resolved_list_and_last_attacker(self):
        a, t1, t2, t3 = party(0), enemy(5), enemy(6), party(1)
        a.set32(0x418, 7)
        a.set32(0x46c, 33)
        t1.result = 4                                  # reflected: its alternate stands in
        bt = A.Battle()
        bt.targets, bt.alt_targets = [t1, t2], [t3, None]
        SA.copy_targets(bt, a)
        self.assertEqual(bt.cur_targets, [t3, t2])
        self.assertEqual([(x.hit_by, x.i32(0x4f8), x.i32(0x4fc)) for x in (t1, t2, t3)],
                         [(None, 0, 0), (a, 7, 33), (a, 7, 33)])
        b = A.Battle()
        b.flags_7df0 = 0x200                           # bit9: resolve but do not mark
        u = enemy(7)
        b.targets, b.alt_targets = [u], [None]
        SA.copy_targets(b, a)
        self.assertEqual((b.cur_targets, u.hit_by), ([u], None))

    def test_chocobo_kick(self):
        # L10 INT30: mult = (10 + 2*30)*64/9 + 64 = 561; d = 32*64 = 2048, spread Rand(128) = 0
        # 2048*561 >> 6 = 17952 >> 6 = 280
        bt = A.Battle(A.Rng([0]))
        a, t = party(level=10, int=30), enemy(hp=900, max_hp=900)
        bt.targets = [t]
        self.assertEqual(SA.bsc_attack(bt, a, self.CHOCOBO_KICK), 14)
        self.assertEqual(t.hp_delta, -280)
        self.assertEqual(t.result & 0x19, 0x19)
        self.assertEqual((a.dmg_rate, a.elem_override, a.race_override), (100, 0, 0))

    def test_requiem_mnd_ignores_mdef(self):
        # MND 30 (INT 0): mult 561; d = 128*64 = 8192, spread Rand(409) = 0;
        # 8192*561 >> 6 = 71808; status bit1 = ignore defence: MDEF 200 skipped -> 71808 >> 6 = 1122
        bt = A.Battle(A.Rng([0]))
        a, t = party(level=10, mnd=30), enemy(hp=5000, max_hp=5000, mdef=200, race=0x80)
        bt.targets = [t]
        SA.bsc_attack(bt, a, self.REQUIEM)
        self.assertEqual(t.hp_delta, -1122)
        # without the status bits MDEF applies: 55*71808/255 = 15488 >> 6 = 242
        code = bytearray(self.REQUIEM)
        code[12:14] = b'\0\0'
        bt = A.Battle(A.Rng([0]))
        t2 = enemy(hp=5000, max_hp=5000, mdef=200, race=0x80)
        bt.targets = [t2]
        SA.bsc_attack(bt, party(level=10, mnd=30), bytes(code))
        self.assertEqual(t2.hp_delta, -242)
        self.assertEqual(a.state & 0xe000, 0)          # attack status cleared again

    def test_zero_power_touch(self):
        bt = A.Battle(A.Rng([0]))
        a, t = party(level=10, int=30), enemy(hp=900, max_hp=900)
        bt.targets = [t]
        SA.bsc_attack(bt, a, self.TOUCH)
        self.assertEqual(t.hp_delta, 0)
        self.assertEqual(t.result, 0x11 | 0x20000000)  # "hit", no damage number
        self.assertEqual(t.u32(0x1a4) & 0x82, 0x82)    # hits taken: magic, by a player
        self.assertEqual(bt.cur_targets, [t])          # what ATK_FORMULA / STEAL iterate

    def test_reset_clobbers_attack_mods(self):
        # ATTACK_MODS (0x71) / POWER (0x6F) write the same registers; sub-ops 0-2 reset them
        a, t = party(level=10, int=30), enemy(hp=900, max_hp=900)
        a.state |= 0x2000
        a.dmg_rate, a.elem_override = 150, 4
        bt = A.Battle(A.Rng([0]))
        bt.targets = [t]
        SA.bsc_attack(bt, a, self.TOUCH)
        self.assertEqual((a.state & 0x2000, a.dmg_rate, a.elem_override), (0, 100, 0))
        a.state |= 0x2000
        a.elem_override = 4
        bt = A.Battle(A.Rng([0] * 8))
        bt.targets = [t]
        SA.bsc_attack(bt, a, bytes.fromhex('6e 03 00 00 00 0064 0000'))   # ATK_CAST magic 0: no-op
        self.assertEqual((a.state & 0x2000, a.elem_override), (0x2000, 4))

    def test_cast_hits_original_target(self):
        m = A.Magic()
        m.put(0x22, 1, 'u16')          # HP effect
        m.put(0x24, 1, 'u16')          # damage
        m.put(0x28, 6, 'u16')          # fixed: power x factor
        m.put(0x2a, 3, 'u16')
        m.put(0x2c, 10, 'u16')
        m.put(0x42, 0x4, 'u16')        # flags bit2: sure hit
        m.target_flags = 0xff
        a, t1, t3 = party(0), enemy(5, hp=500, max_hp=500), enemy(6, hp=500, max_hp=500)
        t1.result = 4
        bt = A.Battle(A.Rng([0] * 8), magic={40: m})
        bt.targets, bt.alt_targets = [t1], [t3]
        SA.bsc_attack(bt, a, bytes.fromhex('6e 03 00 00 00 0064 0028'))
        self.assertLess(t1.hp_delta, 0)                # the ORIGINAL target is damaged ...
        self.assertEqual(t3.hp_delta, 0)
        self.assertEqual((bt.cur_targets, t3.hit_by, t1.hit_by), ([t3], a, None))   # ... not the alternate
        self.assertEqual(a.i32(0x46c), 40)
        self.assertEqual(a.dmg_rate, 100)

    def test_formula(self):
        def run(code, rng, t, flags=0):
            bt = A.Battle(A.Rng(rng))
            bt.flags_7df0 = flags
            bt.cur_targets = [t]
            SA.bsc_attack(bt, party(), bytes.fromhex(code), value=SA.bsc_value_subset(bt, {}, lambda k: 0), sel=0)
            return t
        # value 1000 (bank 0) x 150% = 1500; spread lo -5 hi 5: Rand(1000) = 0 -> (0-500)*1500/10000 = -75
        t = run('6e 04 00 00 00 0096 00 fb 05 00 000003e8', [0], enemy(hp=9000, max_hp=9000))
        self.assertEqual((t.hp_delta, t.result), (-1425, 0x19))
        big = '6e 04 00 00 00 0064 00 00 00 00 00007530'           # 30000, no spread (no draw)
        self.assertEqual(run(big, [], enemy()).hp_delta, -9999)
        self.assertEqual(run(big, [], enemy(), 0x10000).hp_delta, -19999)   # 9999 + 20001/2
        t = run('6e 04 01 00 00 0064 01 00 00 00 00001388', [], enemy(mp=0))    # heal MP 5000
        self.assertEqual((t.mp_delta, t.result), (999, 0x29))
        ko = enemy(status=0x80)
        self.assertEqual((run(big, [], ko).hp_delta, ko.result), (0, 2))       # KO: skipped

    def test_steal(self):
        bt = A.Battle()
        t = enemy(5, member_id=77)
        mon = A.Monster()
        mon.set32(0x14, 1003)
        mon.put(0x44, 212, 'i16')
        bt.monsters = {77: mon}
        bt.cur_targets = [t]
        SA.bsc_attack(bt, party(), bytes.fromhex('6e 05 00 00 00 0064 0001'))
        SA.bsc_attack(bt, party(), bytes.fromhex('6e 05 00 00 00 0064 0002'))
        self.assertEqual((bt.stolen_gil, bt.stolen_item), (250, 212))
        self.assertEqual([h[0] for h in bt.hooks], ['GameClass::AddMoney', 'GameClass::AddItem'])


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


class TestStatusLifecycle(unittest.TestCase):
    """Periodic statuses and the scheduler pass — hand-worked from battle_resolution.md §8.5."""

    def _bt(self, rng=(), tu=100):
        bt = A.Battle(A.Rng(list(rng)))
        bt.time_unit, bt.atb_base = tu, 50
        return bt

    def test_poison_and_venom_tick(self):
        # tick when the poison timer (-speed per pass) runs out: maxHP/16 - VIT*maxHP/3200 (>= 1)
        for status, vit, want in ((1, 0, 100), (2, 0, 200), (1, 64, 68), (1, 250, 1)):
            bt = self._bt()
            a = party(max_hp=1600, hp=1600, status=status, vit=vit, spd=50)
            a.set32(0x1d8, 16)
            self.assertEqual(ST.check_chr_status_interval(bt, {0: a}), 1)
            self.assertEqual((a.hp_delta, a.result & 0x11), (-want, 0x11))
            self.assertEqual((bt.dmg_phase, bt.apply_pending), (1, 1))
            # next tick in 5/4 of a turn: CalcMyTimer = (100*50/50)<<4 = 1600 -> 2000
            self.assertEqual(a.i32(0x1d8), 2000)

    def test_poison_waits_for_its_timer_and_stop(self):
        bt = self._bt()
        a = party(max_hp=1600, hp=1600, status=1, spd=50)
        a.set32(0x1d8, 17)
        self.assertEqual(ST.check_chr_status_interval(bt, {0: a}), 0)   # 17 - 16 = 1: not yet
        self.assertEqual(a.hp_delta, 0)
        a.set32(0x1d8, 1)
        a.state |= 2                                                    # Stopped: frozen
        a.set32(0x1b0, 5)
        self.assertEqual(ST.check_chr_status_interval(bt, {0: a}), 0)
        self.assertEqual(a.i32(0x1d8), 1)

    def test_regen_tick(self):
        # SetMagicStatus(regen, 32): timer = time_unit, -2 per pass, a tick when it was < 2:
        # 32 ticks of maxHP/64, one every time_unit/2 + 1 passes
        bt = self._bt(tu=4)
        a = party(max_hp=640, hp=100)
        ST.set_magic_status(bt, a, 4, 32)
        ticks = [ST.check_magic_status_interval(bt, a, 4) for _ in range(4)]
        self.assertEqual(ticks, [0, 0, 3, 0])         # 4 -> 2 -> 0 -> tick (reload 4) -> 2
        self.assertEqual((a.hp_delta, a.i32(0x1cc)), (10, 31))

    def test_regen_and_poison_same_pass(self):
        # both set (not add) the pending HP; poison runs after the timed statuses
        bt = self._bt(tu=4)
        a = party(max_hp=640, hp=100, status=1, spd=50)
        ST.set_magic_status(bt, a, 4, 32)
        a.set32(0x1c8, 1)
        a.set32(0x1d8, 1)
        ST.check_chr_status_interval(bt, {0: a})
        self.assertEqual(a.hp_delta, -40)             # 640/16, the regen +10 is lost
        self.assertEqual(bt.regen_display, 1)

    def test_sap_hits_hp_directly(self):
        bt = self._bt(tu=6)
        a = party(max_hp=1280, hp=500)
        ST.set_magic_status(bt, a, 5, 16)            # timer (6*16)/6 = 16 -> one tick per pass here
        self.assertEqual(ST.check_magic_status_interval(bt, a, 5), 0)
        self.assertEqual((a.hp, a.hp_delta, a.i32(0x1d4)), (490, 0, 15))
        a.hp = 5
        self.assertEqual(ST.check_magic_status_interval(bt, a, 5), 2)   # dies
        self.assertEqual(a.hp, 0)
        self.assertEqual([h[0] for h in bt.hooks][-2:], ['DeadBtlCharacter', 'SetChrWaitAnim'])

    def test_doom_countdown(self):
        # count shown = 1; the timer runs down by the speed factor, reload (time_unit*32)/5
        bt = self._bt(tu=5)
        a = party(max_hp=100, hp=100)
        a.state |= 1
        a.set32(0x1ec, 16)
        a.set32(0x1f0, 1)
        self.assertEqual(ST.check_magic_status_interval(bt, a, 17), 0)   # 16-16 = 0: count 1 -> 0
        self.assertEqual((a.i32(0x1f0), a.i32(0x1ec)), (0, 32))
        self.assertEqual(ST.check_magic_status_interval(bt, a, 17), 0)   # 32 -> 16
        self.assertEqual(ST.check_magic_status_interval(bt, a, 17), 2)   # 0: count 0 -> death
        self.assertEqual((a.state & 1, bt.hooks[-1][0]), (0, 'DeadBtlCharacter'))

    def test_sleep_wake_roll(self):
        # acc >= 80000 wakes for sure; below, wake iff acc/32 > Rand(10000)
        bt = self._bt(rng=[0])
        a = party(status=0x800, mnd=40, spd=50)
        a.set32(0x230, 1)
        a.set32(0x234, 80000)
        ST.check_chr_status_interval(bt, {0: a})
        self.assertEqual((a.status & 0x800, a.i32(0x230), a.i32(0x234)), (0, 0, 0))
        bt = self._bt(rng=[raw_for(300, 10000)])
        a = party(status=0x800, mnd=40, spd=50)
        a.set32(0x230, 1)
        a.set32(0x234, 9600)                          # 9600/32 = 300 <= 300: still asleep
        ST.check_chr_status_interval(bt, {0: a})
        self.assertEqual(a.status & 0x800, 0x800)
        self.assertEqual(a.i32(0x234), 9600 + (4000 + 51200) // 16)     # grows with MND
        self.assertEqual(a.i32(0x230), 400)           # CalcMyTimer/4

    def test_confuse_berserk_count_turns(self):
        bt = self._bt()
        a = party(status=0x600, spd=50)
        a.set32(0x13c, 100)
        a.set32(0x238, 2)
        a.set32(0x23c, 1)
        ST.init_atb_wait(bt, a)                       # one turn: berserk ends, confuse 2 -> 1
        self.assertEqual((a.status & 0x600, a.i32(0x238)), (0x400, 1))
        ST.init_atb_wait(bt, a)
        self.assertEqual(a.status & 0x600, 0)
        self.assertEqual(a.i32(0x40c), 1600)          # threshold = CalcMyTimer * 100%

    def test_atb_pass(self):
        # gauge += speed factor; a player at the threshold joins the menu queue, an enemy
        # charges time_unit/8 more, then joins the command queue; the next pass starts its turn
        bt = self._bt()
        bt.hooks_off = 1
        p, e = party(0, spd=50), enemy(5, spd=50)
        for x in (p, e):
            x.set32(0x40c, 32)
            x.set32(0x408, 16)
        actors = {0: p, 5: e}
        SC.battle_scadule_main(bt, actors)
        self.assertEqual((p.result >> 19 & 7, e.result >> 19 & 7), (1, 2))
        self.assertEqual(bt.menu_queue[0], p)
        self.assertEqual((e.i32(0x410), e.i32(0x414)), (0, 12))
        e.set32(0x410, 0)
        SC.battle_scadule_main(bt, actors)            # 16 of 12: ready
        self.assertEqual((e.result >> 19 & 7, bt.cmd_queue[0], bt.cmd_tail), (4, e, 1))
        SC.battle_scadule_main(bt, actors)            # pop: the enemy's AI turn starts
        self.assertEqual(bt.cmd_head, 1)
        self.assertTrue(e.result & 0x2000000)
        self.assertEqual(bt.tick_count, 3)

    def test_status_tick_blocks_the_atb(self):
        bt = self._bt()
        bt.hooks_off = 1
        p = party(0, spd=50, status=1, max_hp=1600, hp=1600)
        p.set32(0x1d8, 1)
        p.set32(0x40c, 32)
        p.set32(0x408, 16)
        SC.battle_scadule_main(bt, {0: p})
        self.assertEqual((p.i32(0x408), bt.tick_count, p.hp_delta), (16, 0, -100))

    def test_battle_start_gauges(self):
        # normal start: gauge = threshold * Rand(8) / 24; preemptive: party full, enemies x2 threshold
        bt = self._bt(rng=[7, 7])
        bt.party_count = 1
        p, e = party(0, spd=50), enemy(5, spd=50)
        for x in (p, e):
            x.set32(0x13c, 100)                       # next-turn delay % (BTLACT::Init default)
        SC.set_start_atb(bt, {0: p, 5: e})
        self.assertEqual(bt.atb_base, 50)
        self.assertEqual((p.i32(0x40c), p.i32(0x408), e.i32(0x408)), (1600, 466, 466))
        bt = self._bt()
        bt.party_count, bt.start_flags = 1, 1
        p, e = party(0, spd=50), enemy(5, spd=50)
        for x in (p, e):
            x.set32(0x13c, 100)
        SC.set_start_atb(bt, {0: p, 5: e})
        self.assertEqual((p.i32(0x408), e.i32(0x408), e.i32(0x40c)), (1600, 0, 3200))

    def test_ko_keeps_party_mini_toad(self):
        bt = self._bt()
        p, e = party(status=0x3f3f), enemy(status=0x3f3f)
        for x in (p, e):
            x.state = 0xffffffff
            ST.cls_dead_chr_status(bt, x)
        self.assertEqual((p.status, e.status), (0x0030, 0x0000))   # stone/KO bits are set by the caller
        self.assertEqual(p.state, 0x430000)



class TestDeathLifecycle(unittest.TestCase):
    """KO, death scripts, revival and the battle-end decision — hand-worked from
    battle_resolution.md §8.6 (every routine below runs as its model)."""

    NATIVE = frozenset({'ClearCommand', 'ClsChrGuard', 'ClsDeadChrStatus', 'InitATBWait', 'ResetAction',
                        'AddEnemyDropData', 'AddDropItem', 'DeadBtlCharacter', 'ReturnBtlCharacter',
                        'ReflectionDamageOne', 'AddMenuQueue', 'AddCommandQueue', 'CheckBattleEnd',
                        'DamageActionExec', 'ReflectionDamage'})

    def _bt(self, *actors, rng=()):
        bt = A.Battle(A.Rng(list(rng)))
        bt.native = self.NATIVE
        bt.time_unit, bt.atb_base = 100, 50
        bt.exp_rate = bt.gil_rate = bt.ap_rate = 100
        bt.party_count = sum(1 for x in actors if x.side == 0)
        bt.actors = {x.party_slot: x for x in actors}
        bt.enemy_count = sum(1 for x in actors if x.side == 1)
        bt.phase = 2
        return bt

    def _monster(self, bt, x, exp=100, gil=40, ap=3):
        m = A.Monster()
        m.set32(0x10, exp)
        m.set32(0x14, gil)
        m.b[0x18] = ap
        bt.monsters[7] = m
        x.set32(0x10, 7)
        x.set32(0x18, -1)                        # no battle script

    def test_enemy_dies_and_pays(self):
        p0, e = party(0, max_hp=100, hp=100, spd=50), enemy(5, max_hp=300, hp=0, spd=50)
        bt = self._bt(p0, e)
        self._monster(bt, e)
        object.__setattr__(e, 'obj_visible', 1)
        e.set32(0xbc, e.result | 0x200000)       # was waiting in the command queue
        bt.cmd_queue[0], bt.cmd_tail = e, 1
        DE.dead_btl_character(bt, e, True)
        self.assertTrue(e.status & 0x80)
        self.assertEqual((e.hp, bt.enemy_count, bt.control_flags & 0x4000), (0, 0, 0x4000))
        self.assertEqual((bt.exp_total, bt.gil_total, bt.ap_total), (100, 40, 3))
        self.assertEqual(bt.cmd_queue[0], None)  # ClearCommand took it out of the queue
        self.assertEqual(e.result & 0x380000, 0)
        self.assertIn('SetStartAction', [h[0] for h in bt.hooks])   # death animation (drawn)

    def test_death_script_defers(self):
        e = enemy(5, max_hp=300, hp=0)
        bt = self._bt(party(0, hp=1), e)
        self._monster(bt, e)
        e.set32(0x18, 3)
        bt.bsc_hooks = {3: (-1, -1, -1, 40)}     # bank-0 hook 3
        DE.dead_btl_character(bt, e, True)
        self.assertEqual((e.status & 0x80, e.result >> 28 & 1, bt.enemy_count), (0, 1, 1))
        # the death script's END_ACTION: mode 3 -> DeadBtlCharacter(owner, False)
        e.set32(0xc0, e.act | 0x200)
        bt.script_top = 0
        DE.end_action(bt, 0, 3, e)
        self.assertEqual((e.status & 0x80, e.act >> 9 & 1, bt.enemy_count, bt.script_top), (0x80, 0, 0, -1))

    def test_no_death_byte(self):
        e = enemy(5, max_hp=300, hp=0)
        e.b[0x62f] = 1
        bt = self._bt(party(0, hp=1), e)
        DE.dead_btl_character(bt, e, True)
        self.assertEqual((e.status & 0x80, bt.enemy_count), (0, 1))

    def test_ko_keeps_party_mini_but_not_enemy_mini(self):
        p0, e = party(0, max_hp=100, hp=0, status=0x10 | 0x400 | 0x1), enemy(5, max_hp=100, hp=0, status=0x10)
        bt = self._bt(p0, e)
        self._monster(bt, e)
        for x in (p0, e):
            DE.dead_btl_character(bt, x, False)
        self.assertEqual(p0.status & 0xffff, 0x90)   # Mini kept, Confuse / Poison gone, KO on
        self.assertEqual(e.status & 0xffff, 0x80)

    def test_battle_end(self):
        def decide(pst, est):
            p0, e = party(0, hp=1, status=pst), enemy(5, hp=1, status=est)
            bt = self._bt(p0, e)
            return DE.check_battle_end(bt), bt.phase, bt.control_flags & 0x300
        self.assertEqual(decide(0, 0), (0, 2, 0))
        self.assertEqual(decide(0x80, 0), (1, 4, 0x200))      # defeat
        self.assertEqual(decide(0x40, 0), (1, 4, 0x200))      # all party Stone = defeat
        self.assertEqual(decide(0x800, 0x80), (1, 3, 0x100))  # asleep party still wins
        self.assertEqual(decide(0x80, 0x80), (1, 4, 0x200))   # both gone: the party is checked first
        # an actor that is not present does not count; a hidden (off-field) one does
        p0, p1, e = party(0, hp=1, status=0x80), party(1, hp=1), enemy(5, hp=1)
        p1.present = 0
        bt = self._bt(p0, p1, e)
        self.assertEqual(DE.check_battle_end(bt), 1)

    def _revive(self, t, rng, special=0):
        t.status_remove = 0x80                   # a KO-removing spell (status mode 2, mask 0x80)
        t.set32(0xbc, t.result | 0x41)
        if special == 1:
            t.hp_delta = 9999                    # Araise: magic special 1
        bt = self._bt(t, *( [enemy(5, hp=1)] if t.side == 0 else [party(0, hp=1)] ), rng=rng)
        bt.dmg_phase = 1
        DE.damage_action_exec(bt)
        self.assertTrue(t.result >> 10 & 1)
        DE.reflection_damage(bt)
        return t

    def test_raise_party(self):
        # ClsStatus revival: HP += max(Rand(maxHP/16) + maxHP/16, 1); ReturnBtlCharacter clears KO
        t = self._revive(party(1, max_hp=1600, hp=0, status=0x80), [raw_for(37, 100)])
        self.assertEqual((t.hp, t.status & 0x80), (137, 0))
        self.assertEqual(t.state >> 29 & 1, 1)               # HP <= max/8

    def test_araise_and_enemy_revival_are_full(self):
        t = self._revive(party(1, max_hp=1600, hp=0, status=0x80), [raw_for(37, 100)], special=1)
        self.assertEqual(t.hp, 1600)
        e = enemy(5, max_hp=900, hp=0, status=0x80)
        e.set32(0x18, -1)
        t = self._revive(e, [])
        self.assertEqual((t.hp, t.status & 0x80), (900, 0))  # monsters always come back at full HP

    def test_commit_marks_counter_eligible(self):
        t = party(1, max_hp=100, hp=100)
        t.hp_delta = -30
        t.set32(0xbc, 0x19)
        bt = self._bt(t, enemy(5, hp=1))
        bt.dmg_phase = 1
        self.assertEqual(DE.damage_action_exec(bt), 0)
        self.assertEqual((t.hp_delta, t.hp_delta_commit, t.result & 0x800fff), (0, -30, 0x800400))
        bt.flags_7df0 = 1                         # a counterattack's damage: no new counter chance
        t.hp_delta = -5
        t.set32(0xbc, 0x19)
        bt.dmg_phase = 1
        DE.damage_action_exec(bt)
        self.assertEqual(t.result & 0x800000, 0)

    def test_lethal_hit_kills_through_the_pipeline(self):
        e = enemy(5, max_hp=50, hp=20)
        bt = self._bt(party(0, hp=1), e)
        self._monster(bt, e)
        e.hp_delta = -25
        e.set32(0xbc, 0x19)
        bt.dmg_phase = 1
        DE.damage_action_exec(bt)
        self.assertEqual(DE.reflection_damage(bt) & 1, 1)
        self.assertEqual((e.hp, e.status & 0x80, bt.enemy_count), (0, 0x80, 0))
        self.assertEqual(DE.check_battle_end(bt), 1)
        self.assertEqual(bt.phase, 3)


class TestAutoActions(unittest.TestCase):
    """Confuse / Berserk automatic actions and targeting — battle_resolution.md §8.7."""

    NATIVE = frozenset({'SetCommand', 'AddCommandQueue', 'AddMenuQueue'})

    def _bt(self, *actors, rng=()):
        bt = A.Battle(A.Rng(list(rng)))
        bt.native = self.NATIVE
        bt.time_unit, bt.atb_base = 100, 50
        bt.party_count = sum(1 for x in actors if x.side == 0)
        bt.actors = {x.party_slot: x for x in actors}
        att = Command()
        att.b[0x26], att.b[0x1c] = 1, 0x85       # "Attack": default action 1, charge 0 %
        att.put(0x14, 100, 'i16')
        bt.commands = {1: att}
        return bt

    def test_confused_player_roll(self):
        for raw, mode in ((6999, 2), (7000, 6)):
            a = party(0, status=0x400, spd=50)
            bt = self._bt(a, enemy(5, hp=1), rng=[raw])
            self.assertEqual(AU.check_player_auto_command(bt, a), 1)
            self.assertEqual((a.i32(0x490), a.i32(0x474), a.i32(0x478)), (mode, 1, 1))
            self.assertIs(a.ptr(bt, 0x4a0), a)
            # Attack charges 0 % of a turn, but Confuse forces a quarter turn: (100*50/50 << 4) / 4
            self.assertEqual((a.i32(0x414), a.result >> 20 & 1), (400, 1))

    def test_berserk_player_targets_the_front_monster(self):
        a = party(0, status=0x200, spd=50)
        e5, e6 = enemy(5, hp=1), enemy(6, hp=1)
        bt = self._bt(a, e5, e6)
        self.assertEqual(AU.check_player_auto_command(bt, a), 1)
        self.assertEqual((a.i32(0x490), a.ptr(bt, 0x4a0)), (4, None))
        self.assertEqual(bt.rng.pos, 0)                       # no roll
        for x, pos in ((e5, 40), (e6, 90)):                  # e6's left edge is further right
            object.__setattr__(x, 'obj_visible', 1)
            object.__setattr__(x, 'obj_size', (20.0, 20.0))
            x.set32(0x63c, pos)
        AU.set_atk_target_buf(bt, 4, a, None, 0)
        self.assertEqual([x.party_slot for x in bt.targets], [6])

    def test_berserk_confused_all_attack(self):
        a = party(0, status=0x600, spd=50)
        a.set32(0x2b4, 49)
        a.set32(0x2b8, -1)
        bt = self._bt(a, enemy(5, hp=1), rng=[7000])
        allc = Command()
        allc.b[0x26], allc.b[0x1c] = 1, 0x88     # an Attack whose target class has bit3
        bt.commands[49] = allc
        AU.check_player_auto_command(bt, a)
        self.assertEqual(a.i32(0x490), 5)

    def test_not_confused_uses_own_script(self):
        a = party(0, spd=50)
        bt = self._bt(a, enemy(5, hp=1))
        self.assertEqual(AU.check_player_auto_command(bt, a), 0)
        self.assertEqual([h[0] for h in bt.hooks], ['StartBattleScript'])

    def test_enemy_auto_action(self):
        e = enemy(5, status=0x200)
        bt = self._bt(party(0, hp=1), e)
        self.assertEqual(AU.check_enemy_auto_action(bt, e), 1)
        self.assertEqual((e.i32(0x434), e.i32(0x420), bt.play_action, bt.rng.pos), (2, 1, 1, 0))
        e = enemy(5, status=0x400)
        e.set32(0x18, 9)
        bt = self._bt(party(0, hp=1), e, rng=[100])
        bt.bsc_hooks = {9: (-1, -1, 12, -1)}     # a "confused" hook: the script decides
        self.assertEqual(AU.check_enemy_auto_action(bt, e), 0)
        bt.bsc_hooks = {9: (-1, -1, -1, -1)}
        self.assertEqual(AU.check_enemy_auto_action(bt, e), 1)
        self.assertEqual(e.i32(0x434), 6)        # Rand <= 6999: a fellow monster

    def test_confused_random_party_includes_self(self):
        a, b = party(0, hp=1), party(1, hp=1)
        bt = self._bt(a, b, rng=[0])
        AU.set_atk_target_buf(bt, 2, a, None, 0)
        self.assertEqual([x.party_slot for x in bt.targets], [0])

    def test_start_script_entry(self):
        a = enemy(5, status=0x400)
        bt = self._bt(party(0, hp=1), a)
        bt.bsc_hooks, bt.bsc_offsets, bt.script_top = {3: (-1, -1, 12, -1)}, {3: 0x100}, -1
        self.assertEqual(SC.start_battle_script(bt, 0, a, 4, 3), (1, 0x100 + 4 + 12))   # hook 2
        self.assertEqual((a.i32(0x19c), bt.script_top, bt.seq), (0, 0, 1))
        a.status = 0
        self.assertEqual(SC.start_battle_script(bt, 0, a, 4, 3), (1, 0x108))            # the body
        self.assertEqual(a.i32(0x19c), 1)
        self.assertEqual(SC.start_battle_script(bt, 0, a, 3, 3), (0, None))             # no hook 3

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


class TestActionVectors(unittest.TestCase):
    """Whole-action vectors: a synthetic battle state run frame by frame through the
    ORIGINAL BattleScadule (or, for the escape driver, BattleMain's
    CheckEscape → IsBtlWait → BattleScadule gate), compared against the model in
    ffd.battle.action / ffd.battle.escape — actor bytes, lists, frames, the pending
    table, RNG draws and the order of every stubbed presentation call."""

    @classmethod
    def setUpClass(cls):
        with open(ACTION_VECTORS) as fh:
            cls.data = json.load(fh)

    def test_schema(self):
        self.assertEqual(self.data['schema'], 'fforacle.battle.action/1')

    def test_whole_actions(self):
        bad = []
        for i, v in enumerate(self.data['vectors']):
            ok, probs = V.replay_action(v)
            if not ok:
                bad.append((i, v['kind'], probs[:2]))
        self.assertEqual(bad, [])

    def test_kinds_and_drivers_covered(self):
        kinds = {v['kind'] for v in self.data['vectors']}
        drivers = {v.get('driver', 'scadule') for v in self.data['vectors']}
        self.assertLessEqual({'cmd', 'magic', 'auto', 'script', 'react', 'solo', 'backup', 'stance',
                              'escape', 'phase5', 'init'}, kinds)
        self.assertEqual(drivers, {'scadule', 'escape', 'init'})

    def test_escape_vectors_reach_phase_5(self):
        """At least one held-button run escapes (phase 5) and one run is refused."""
        escaped = refused = 0
        for v in self.data['vectors']:
            if v.get('driver') != 'escape':
                continue
            bcx = v['expect']['bcx']
            aux = v['expect']['aux']['bcx2']
            escaped += bcx.get('phase') == 5 or bcx.get('control_flags', 0) & 0x400 != 0
            refused += aux.get('msg_on') == 1
        self.assertTrue(escaped, 'no vector escapes')
        self.assertTrue(refused, 'no vector shows "Can\'t escape"')


class TestAIVectors(unittest.TestCase):
    """Kind ``ai``: random battle scripts over the whole BSC op set (ai_gen) run as a
    monster's script frame by the ORIGINAL BattleScadule, compared with ffd.battle.bsc_exec
    — plus the battle vars / flags / TARGET_SAVE memory / saved list / BSC scalars
    (``aux['bsc']``).  Replaying needs ``GameClass::_color_tbl`` from the user's
    libjniproxy.so (flash colours); without it the vectors are skipped."""

    @classmethod
    def setUpClass(cls):
        with open(AI_VECTORS) as fh:
            cls.data = json.load(fh)

    def test_schema_and_kind(self):
        self.assertEqual(self.data['schema'], 'fforacle.battle.action/1')
        self.assertEqual({v['kind'] for v in self.data['vectors']}, {'ai'})
        self.assertTrue(all('bsc' in v['state']['aux'] and 'bsc' in v['expect']['aux']
                            for v in self.data['vectors']))

    def test_scripts(self):
        from ffd.battle.bsc_exec import load_color_table
        if load_color_table() is None:
            self.skipTest('needs libjniproxy.so (FFD_LIBJNIPROXY) for GameClass::_color_tbl')
        bad = []
        for i, v in enumerate(self.data['vectors']):
            ok, probs = V.replay_action(v)
            if not ok:
                bad.append((i, probs[:2]))
        self.assertEqual(bad, [])

    def test_op_coverage(self):
        """Every op the executor models appears in some vector's script."""
        from ffd.bsc.disasm import decode_instruction
        seen = set()
        for v in self.data['vectors']:
            fr = v['state']['aux']['frames'][0]
            img = bytes.fromhex(v['state']['aux']['bsc_image'])
            pc = fr['pc']
            while pc < len(img):
                op = img[pc]
                seen.add(op)
                if op in (0x00, 0xfe, 0xff):
                    break
                pc += decode_instruction(img, pc).length
        want = {0x00, 0x01, 0x02, 0x07, 0x08, 0x09, 0x0a, 0x0b, 0x1e, 0x37, 0x3d, 0x47, 0x48,
                0x64, 0x65, 0x68, 0x6e, 0x6f, 0x71, 0xf5, 0xf6, 0xff}
        self.assertLessEqual(want, seen)

    def test_join_party_covered(self):
        """Some vectors run JOIN_PARTY into a free slot (SetBtlPlayerParam on a live actor)."""
        joins = [v for v in self.data['vectors'] if 'FieldClass::SetPartyMember' in v['expect']['hooks']]
        self.assertTrue(joins)


class TestSongs(unittest.TestCase):
    """CalcBattleFieldParam (battle_resolution.md §8.13): the side tables rebuilt from the
    singing actors — strongest song wins, the other-side flag, the second table, the regen
    timers; the whole-action vectors read both tables back after every run."""

    def _song(self, mid, mask, amt, amt12=0, neg=0, other=0, second=False):
        m = A.Magic()
        m.put(0x2e, mask, 'i16')
        m.put(0x2a, amt, 'i16')
        m.put(0x2c, amt12, 'i16')
        m.put(0x24, neg, 'i16')
        m.put(0x26, other, 'i16')
        m.put(0x42, 0x800 if second else 0, 'u16')
        return m

    def test_tables(self):
        bt = A.Battle()
        bt.time_unit = 100
        bt.magic = {1: self._song(1, 0b101001, 20), 2: self._song(2, 0b000001, 50),
                    3: self._song(3, 0b000110, 10, amt12=7, neg=1, other=2),
                    4: self._song(4, 0b100000, 15, second=True)}
        singers = [(0, 1), (1, 2), (5, 3), (6, 4)]
        bt.actors = {}
        for slot, mid in singers:
            a = party(slot) if slot < 5 else enemy(slot)
            a.set32(0xb8, a.state | 0x200000)
            a.set32(0x500, mid)
            bt.actors[slot] = a
        ST.calc_battle_field_param(bt)
        self.assertEqual(bt.side_mod[0], [50, -7, -7, 20, 0, 20])       # strongest level song wins
        self.assertEqual(bt.side_mod[1], [0, 0, 0, 0, 0, 15])
        self.assertEqual(bt.side_mod2, [[0] * 6, [0, 0, 0, 0, 0, 15]])
        self.assertEqual(bt.hp_regen_timer, 0)                           # HP regen present: kept
        bt.actors[5].set32(0xb8, bt.actors[5].state & ~0x200000)
        ST.calc_battle_field_param(bt)
        self.assertEqual(bt.hp_regen_timer, 400)                         # none left: 4·time_unit

    def test_vectors_read_tables(self):
        with open(ACTION_VECTORS) as fh:
            data = json.load(fh)
        self.assertTrue(any(any(v for row in x['expect']['aux']['side'] for v in row)
                            for x in data['vectors']))


class TestScreen(unittest.TestCase):
    """Screen layers and shakes (battle_resolution.md §8.16): ShakeExec's RNG draws,
    ScreenEffectExec's flash / fade counters, the critical-hit area flash, and the ARM
    routine families shake / scrfx / bgexec in the routine fixture."""

    def test_shake_draws_rng_each_period(self):
        from ffd.battle import screen as SCR
        bt = A.Battle(A.Rng([5, 6, 7, 8, 9, 10]))
        for k, v in enumerate((1, 0, 0, 4, 0, 0, 2)):      # on, x, y, amp x 4, amp y 0, counter, period 2
            bt.set_bcw(0xe4 + 4 * k, v)
        SCR.shake_exec(bt, 0xe4)                            # counter 1 < period: nothing drawn
        self.assertEqual((bt.rng.pos, bt.bcw(0xf8)), (0, 1))
        SCR.shake_exec(bt, 0xe4)                            # period reached: Rand(4) (+1: x was 0)
        self.assertEqual(bt.rng.pos, 1)
        self.assertEqual((bt.bcw(0xe8), bt.bcw(0xf8), bt.bcw(0xe4)), (5 % 4 + 1, 0, 3))
        SCR.shake_exec(bt, 0xe4)
        SCR.shake_exec(bt, 0xe4)                            # bit1 set: negative offset
        self.assertEqual((bt.rng.pos, bt.bcw(0xe8), bt.bcw(0xe4)), (2, -(6 % 4), 1))

    def test_flash_repeats_then_ends(self):
        from ffd.battle import action as AC, screen as SCR
        bt = A.Battle(A.Rng([0]))
        AC.start_area_flash(bt, -1, 1, 2)                  # the critical-hit flash shape
        self.assertEqual([bt.bcw(o) for o in (0x6c, 0x70, 0x74, 0x78)], [-1, 1, 1, 2])
        self.assertEqual(bt.screen_fx1 & 0x30, 0x30)
        seen = []
        for _ in range(8):
            SCR.screen_effect_exec(bt, 0x50)
            seen.append((bt.screen_fx1 & 0x30, bt.bcw(0x70), bt.bcw(0x78)))
        self.assertEqual(seen[:6], [(0x30, 0, 2), (0x30, 1, 1), (0x30, 0, 1), (0x00, 1, 0),
                                    (0x00, 1, 0), (0x00, 1, 0)])

    def test_fade_loops_and_one_shot(self):
        from ffd.battle import screen as SCR
        bt = A.Battle(A.Rng([0]))
        bt.set_bcw(0xa8, 0x3)                               # on + fading, one-shot
        bt.set_bcw(0xbc, 1)
        SCR.screen_effect_exec(bt, 0xa8)
        self.assertEqual((bt.screen_fx2, bt.bcw(0xbc)), (3, 0))
        SCR.screen_effect_exec(bt, 0xa8)
        self.assertEqual(bt.screen_fx2, 2)                  # layer off
        bt.set_bcw(0xa8, 0x7)                               # looping: bit3 toggles, reload
        bt.set_bcw(0xc0, 4)
        SCR.screen_effect_exec(bt, 0xa8)
        self.assertEqual((bt.screen_fx2, bt.bcw(0xbc)), (0xf, 4))

    def test_fixture_families(self):
        with open(VECTORS) as fh:
            cases = json.load(fh)['cases']
        fam = {c['case'] for c in cases}
        self.assertTrue({'shake', 'scrfx', 'bgexec'} <= fam)
        for c in cases:
            if c['case'] in ('shake', 'scrfx', 'bgexec'):
                ok, probs = V.replay(c)
                self.assertTrue(ok, (c['case'], probs))


class TestFusion(unittest.TestCase):
    """Fusion (battle_resolution.md §8.12): CheckInvokeFusion on synthetic tables, the
    whole-action vectors of kind ``fusion`` (the fused cast frame by frame through the
    ORIGINAL BattleScadule) and the retail table."""

    def _setup(self, recs, learned=(), castable=(11,)):
        from ffd.battle import action as AC
        bt = A.Battle(A.Rng([0] * 16))
        a = party(0)
        a.member.b[0x30] = 0
        for sp in castable:
            a.member.b[0x2b4 + (sp >> 3)] |= 1 << (sp & 7)
        for sp in learned:
            a.member.b[0x5c + (sp >> 3)] |= 1 << (sp & 7)
        bt.actors = {0: a}
        bt.fusions = list(recs)
        bt.fusion_count = len(recs)
        return AC, bt, a

    def test_roll_and_partner(self):
        AC, bt, a = self._setup([(155, 255, 2, 10, 2, 11)])
        self.assertEqual(AC.check_invoke_fusion(bt, a, 2, 10), 155)   # either order of the pair
        self.assertEqual(bt.rng.pos, 1)
        AC, bt, a = self._setup([(155, 255, 2, 11, 2, 10)])
        self.assertEqual(AC.check_invoke_fusion(bt, a, 2, 10), 155)
        AC, bt, a = self._setup([(155, 255, 2, 10, 2, 11)], castable=())
        self.assertEqual(AC.check_invoke_fusion(bt, a, 2, 10), -1)    # partner not castable

    def test_learned_and_chance(self):
        AC, bt, a = self._setup([(155, 255, 2, 10, 2, 11)], learned=(155,))
        self.assertEqual(AC.check_invoke_fusion(bt, a, 2, 10), -1)
        self.assertEqual(bt.rng.pos, 0)                               # learned: no draw at all
        AC, bt, a = self._setup([(155, 0, 2, 10, 2, 11)])
        self.assertEqual(AC.check_invoke_fusion(bt, a, 2, 10), -1)    # Rand(256) < 0 never
        self.assertEqual(bt.rng.pos, 1)

    def test_vectors(self):
        with open(FUSION_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual({v['kind'] for v in data['vectors']}, {'fusion'})
        fired = [v for v in data['vectors'] if 0x153 in v['expect']['aux']['messages']]
        self.assertGreater(len(fired), 10)
        bad = [(i, V.replay_action(v)[1][:2]) for i, v in enumerate(data['vectors'])
               if not V.replay_action(v)[0]]
        self.assertEqual(bad, [])

    @unittest.skipUnless(BOOT, 'retail boot_data.dat not found (set FFD_BOOT)')
    def test_retail_table(self):
        from ffd.battle.fusion import parse_fusions
        with open(BOOT, 'rb') as fh:
            recs = parse_fusions(fh.read())
        self.assertEqual(len(recs), 50)
        self.assertEqual((recs[0].magic, recs[0].chance), (0, 0))       # dummy
        self.assertTrue(all(155 <= r.magic <= 203 for r in recs[1:]))
        self.assertTrue(all({r.a_type, r.b_type} <= {1, 2} for r in recs))


class TestVictory(unittest.TestCase):
    """The end phases (battle_resolution.md §8.17): BattleScaduleWin's rewards and state
    machine, Lose's Game Over rule, and the whole-action vectors of kind ``win``."""

    def _bt(self, n=3):
        from ffd.battle import victory as VI
        bt = A.Battle(A.Rng([0] * 8))
        bt.actors = {s: party(s) for s in range(n)}
        bt.party_count = n
        bt.native = frozenset(V.ACTION_NATIVE)
        return VI, bt

    def test_rewards(self):
        VI, bt = self._bt(3)
        bt.actors[2].status |= 0x80                                  # KO: no share, no bonus
        bt.actors[0].member.set32(0x164, 50)                         # +50 % EXP
        bt.actors[1].member.set32(0x160, 10)                         # +10 % gil
        bt.actors[2].member.set32(0x160, 100)
        bt.exp_total, bt.gil_total, bt.ap_total = 101, 200, 3
        bt.gc_results = {'GameClass::IsMemberAddApEnable': [0, 1]}
        bt.phase_step = 1
        VI.battle_scadule_win(bt)
        self.assertEqual((bt.exp_total, bt.gil_total, bt.ap_total), (75, 220, 3))   # (101+50)/2
        self.assertEqual(bt.phase_step, 2)
        self.assertIn(('GameClass::AddMoney', 220), bt.hooks)

    def test_no_ap_taker_zeroes_ap_and_min_one_exp(self):
        VI, bt = self._bt(2)
        bt.exp_total, bt.gil_total, bt.ap_total = 1, 0, 9
        bt.phase_step = 1
        VI.battle_scadule_win(bt)
        self.assertEqual((bt.exp_total, bt.ap_total), (1, 0))       # 1 // 2 → at least 1
        VI, bt = self._bt(2)
        bt.phase_step = 1                                             # nothing to give: fade, 300
        VI.battle_scadule_win(bt)
        self.assertEqual((bt.phase_step, bt.screen_fx2 & 0xf, bt.fx2_b8), (300, 3, 0xff))

    def test_level_up_message_then_results(self):
        VI, bt = self._bt(1)
        bt.exp_total, bt.phase_step = 5, 2
        bt.gc_results = {'GameClass::LevelUp': [1]}
        for _ in range(4):
            VI.battle_scadule_win(bt)
        self.assertIn(('GameClass::AddExp', 0, 5), bt.hooks)
        self.assertIn(('GameClass::GetSystemMessage', 0x103), bt.hooks)
        self.assertEqual((bt.phase_step, bt.result_wait_timer), (200, 8))

    def test_lose_game_over_unless_allowed(self):
        from ffd.battle import victory as VI
        for flags, mode in ((0, 1), (2, 0)):
            bt = A.Battle(A.Rng([0]))
            bt.encounter_flags = flags
            for _ in range(3):
                VI.battle_scadule_lose(bt)
            self.assertEqual((bt.return_mode, bt.main_state), (mode, 4))

    def test_vectors(self):
        with open(WIN_VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual({v['kind'] for v in data['vectors']}, {'win'})
        calls = [c[0] for v in data['vectors'] for c in v['expect']['aux']['win']['gc_calls']]
        for name in ('GameClass::AddExp', 'GameClass::AddAp', 'GameClass::AddMoney'):
            self.assertIn(name, calls)
        bad = [(i, V.replay_action(v)[1][:2]) for i, v in enumerate(data['vectors'])
               if not V.replay_action(v)[0]]
        self.assertEqual(bad, [])


class TestEndBattle(unittest.TestCase):
    """BattleScene states 3 / 4 (battle_resolution.md §8.18): the item window and EndBattle,
    and the ARM routine families result / endbattle / scene."""

    def _bt(self, victory=True):
        from ffd.battle import victory as VI
        bt = A.Battle(A.Rng([0]))
        a = party(0)
        a.max_hp, a.hp, a.max_mp, a.mp = 100, 40, 50, 10
        a.status = 0x2 | 0x4 | 0x100                            # Venom, Blind, a battle-only bit
        a.member.set32(0x1f0, 90)
        a.member.set32(0x1f4, 50)
        a.member.set32(0x174, 1)                                 # 1 % of 100 → at least 1
        bt.actors, bt.party_count = {0: a}, 1
        bt.control_flags = 0x100 if victory else 0x400
        bt.return_mode = 3
        return VI, bt, a

    def test_writeback_recovery_and_statuses(self):
        VI, bt, a = self._bt()
        VI.end_battle(bt)
        m = a.member
        self.assertEqual((m.i32(0x118), m.i32(0x11c)), (41, 10))  # +max(1, 100·1/100)
        self.assertEqual(m.i32(0x120), 0x1 | 0x4)                # Venom → Poison; 0x100 dropped
        self.assertEqual((bt.main_state, bt.scene_state, bt.start_flags), (0, 0, 0))
        self.assertEqual(bt.hooks[-1], ('GameClass::ModeChange', 3))

    def test_no_recovery_without_victory(self):
        VI, bt, a = self._bt(victory=False)                      # escaped (bit10)
        VI.end_battle(bt)
        self.assertEqual(a.member.i32(0x118), 40)

    def test_return_mode_after_allowed_defeat(self):
        VI, bt, a = self._bt(victory=False)
        bt.control_flags, bt.encounter_flags, bt.return_mode = 0x200, 0xa, 7
        VI.end_battle(bt)
        self.assertEqual(bt.hooks[-1], ('GameClass::ModeChange', 3))

    def test_item_window_steps(self):
        from ffd.battle import victory as VI
        bt = A.Battle(A.Rng([0]))
        bt.drop_items[:3], bt.drop_nums[:3] = [5, 0, 7], [2, 1, 0]
        bt.main_state = 3
        VI.battle_result(bt)
        self.assertEqual([h for h in bt.hooks if h[0] == 'GameClass::AddItem'], [('GameClass::AddItem', 5, 2)])
        self.assertEqual((bt.scene_step, bt.result_wait_timer, bt.wait_flags & 1), (2, 6, 1))
        n = 0
        while bt.scene_step == 2:
            VI.battle_result(bt)
            n += 1
        self.assertEqual((n, bt.scene_timer), (11, 0xff))
        VI.battle_result(bt)
        self.assertEqual(bt.main_state, 4)

    def test_fixture_families(self):
        with open(VECTORS) as fh:
            cases = [c for c in json.load(fh)['cases'] if c['case'] in ('result', 'endbattle', 'scene')]
        self.assertEqual({c['case'] for c in cases}, {'result', 'endbattle', 'scene'})
        for c in cases:
            ok, probs = V.replay(c)
            self.assertTrue(ok, (c['case'], probs))


class TestOriginalNullDeref(unittest.TestCase):
    """contradictions #50: where the original goes through a NULL BTLACT pointer the model
    raises ``OriginalNullDeref`` instead of inventing a result (the whole-action oracle's
    null guard requires both sides to agree)."""

    def test_reflected_target_without_alternate(self):
        from ffd.battle import action as AC
        bt = A.Battle()
        a, t = party(0), enemy(5)
        t.set32(0xbc, t.result | 4)                  # result bit2: reflected by an earlier spell
        bt.targets, bt.alt_targets = [t], []         # SetAtkTargetBuf cleared the alternates
        AC.resolve_targets(bt)
        self.assertEqual(bt.cur_targets, [None])
        with self.assertRaises(A.OriginalNullDeref):
            AC.stamp_hit_by(bt, a)
        bt.flags_7df0 |= 0x200                       # counterattack running: no stamp, no deref here
        AC.stamp_hit_by(bt, a)

    def test_clean_target_is_untouched(self):
        from ffd.battle import action as AC
        bt = A.Battle()
        a, t = party(0), enemy(5)
        bt.targets, bt.alt_targets = [t], []
        AC.resolve_targets(bt)
        AC.stamp_hit_by(bt, a)
        self.assertIs(t.hit_by, a)


class TestBSCPlayerModel(unittest.TestCase):
    """PLAYER_MODEL (0x38), ARM BattleScriptExec c:75067–75140."""

    def _execute(self, actor, selected, model, p3, p4):
        from ffd.battle.bsc_exec import battle_script_exec

        bt = A.Battle()
        bt.actors[selected] = actor
        bt.bsc_image = b'\x00' * 16 + bytes((0x38, model >> 8, model & 0xff, p3, p4, 0x02, 0x00))
        bt.frames[0] = {'pc': 16, 'sel': selected}
        bt.script_top = 0
        bt.frame_seq[0] = bt.seq
        return bt, battle_script_exec(bt)

    def test_player_model_writes_member_and_runs_hooks_in_order(self):
        actor = party(0)
        bt, ret = self._execute(actor, 0, 17, 0x7a, 0xf4)

        self.assertEqual(ret, 1)
        self.assertEqual(bt.frames[0]['pc'], 23)
        self.assertEqual((actor.member.b[0xb0], actor.member.get(0xb2, 'i16'),
                          actor.member.b[0xb4], actor.member.b[0xb5]),
                         (1, 17, 0x7a, 0xf4))
        self.assertEqual(bt.hooks, [('SetBtlPlayerModel',), ('SetChrWaitAnim',)])

    def test_zero_model_clears_override_and_still_reloads(self):
        actor = party(0)
        actor.member.b[0xb0] = 1
        actor.member.put(0xb2, 17, 'i16')

        bt, ret = self._execute(actor, 0, 0, 0x12, 0x34)

        self.assertEqual(ret, 1)
        self.assertEqual((actor.member.b[0xb0], actor.member.get(0xb2, 'i16'),
                          actor.member.b[0xb4], actor.member.b[0xb5]),
                         (0, 0, 0x12, 0x34))
        self.assertEqual(bt.hooks, [('SetBtlPlayerModel',), ('SetChrWaitAnim',)])

    def test_enemy_does_not_change_player_model(self):
        actor = enemy(5)

        bt, ret = self._execute(actor, 5, 17, 0x7a, 0xf4)

        self.assertEqual(ret, 1)
        self.assertEqual(bt.hooks, [])

    def test_party_without_member_matches_native_null_dereference(self):
        from ffd.battle.bsc_exec import battle_script_exec

        actor = party(0)
        actor.member = None
        bt = A.Battle()
        bt.actors[0] = actor
        bt.bsc_image = b'\x00' * 16 + bytes((0x38, 0, 17, 0x7a, 0xf4, 0x02, 0x00))
        bt.frames[0] = {'pc': 16, 'sel': 0}
        bt.frame_seq[0] = bt.seq

        with self.assertRaisesRegex(A.OriginalNullDeref, 'BSC PLAYER_MODEL'):
            battle_script_exec(bt)

        self.assertEqual(bt.frames[0]['pc'], 16)
        self.assertEqual(bt.hooks, [])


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

    @unittest.skipUnless(BSC, 'retail bsc.dat not found (set FFD_BSC)')
    def test_retail_attack_corpus(self):
        # every distinct retail ATTACK instruction, original BattleScriptExec vs the model
        with open(BSC, 'rb') as fh:
            data = fh.read()
        boot = None
        if BOOT:
            with open(BOOT, 'rb') as fh:
                boot = fh.read()
        res = self.bo.corpus_attack(self.o, data, k=2, seed=7, boot_data=boot)
        self.assertEqual({k: v[2] for k, v in res.items()}, {k: 0 for k in res})
        self.assertEqual(set(res), {0, 1, 2, 3, 4, 5})

    def test_differential_whole_actions(self):
        """A short whole-action / escape fuzz straight against the ARM (all scenario kinds)."""
        import action_oracle as AO
        r = random.Random(4321)
        bad = []
        for kind in AO.ACTION_KINDS + AO.ESCAPE_KINDS:
            for _ in range(3):
                ok, probs, vec = AO.run_case(self.o, r, kind)
                if not ok:
                    bad.append((kind, probs[:2]))
        self.assertEqual(bad, [])

    def test_loader_maps(self):
        r = random.Random(99)
        for which, n, strs, cls, start in (('item', 54, 2, A.Item, 0x10), ('magic', 54, 2, A.Magic, 0x10),
                                           ('monster', 64, 1, A.Monster, 0x08)):
            for _ in range(20):
                body = bytes(r.getrandbits(8) for _ in range(n))
                arm = self.o.run_loader(which, body, strs)
                self.assertEqual(cls.from_body(body).bytes()[start:], arm[start:], which)


class TestInitBtl(unittest.TestCase):
    """BattleScene state 0 (battle_resolution.md §8.19): InitBtl, SetBtlEnemyParam,
    InitBtlPlayerParam, AppearBtlCharacter — ARM whole-action kind ``initbtl``."""

    def test_speed_tables(self):
        from ffd.battle import start as STT
        self.assertEqual(STT.TIME_UNIT, (60, 76, 90, 100, 112, 124))
        self.assertEqual(STT.MSG_UNIT, (16, 24, 32, 40, 48, 56))

    def test_btlact_init_is_a_partial_reset(self):
        a = A.Btlact()
        a.b[:] = bytes([0xAA]) * len(a.b)
        DV.btlact_init(a)
        kept = [0x10, 0xc4, 0x155, 0x15d, 0x174, 0x2b0, 0x444, 0x48c, 0x4c0, 0x4d4, 0x4e0,
                0x500, 0x507, 0x60c, 0x633, 0x650, 0x835]
        for off in kept:                                  # outside every reset range
            self.assertEqual(a.b[off], 0xAA, hex(off))
        for lo, hi in DV.INIT_RANGES:
            for off in range(lo, hi):
                if not any(o <= off < o + 4 for o, _ in DV.INIT_DEFAULTS):
                    self.assertEqual(a.b[off], 0, hex(off))

    def test_vectors(self):
        with open(INITBTL_VECTORS) as fh:
            data = json.load(fh)
        vs = data['vectors']
        self.assertEqual({v['kind'] for v in vs}, {'initbtl'})
        st = [v['state']['aux']['start'] for v in vs]
        # coverage: formation scripts, reserve / model-0x42 monsters, back attacks,
        # formation party tables, every speed index
        self.assertTrue(any(s['formation_script'] for s in st))
        self.assertTrue(any(e[3] & 1 for s in st for e in s['formation']))
        self.assertTrue(any(e[3] & 2 for s in st for e in s['formation']))
        self.assertTrue(any(s['start_flags'] & 2 for s in st))
        self.assertTrue(any(s['formation_party'] for s in st))
        self.assertTrue(any(h[0] == 'FieldClass::SetPartyMember'
                            for v in vs for h in v['expect']['hook_args']))
        for v, s in zip(vs, st):
            ex = v['expect']['aux']['start']
            self.assertEqual(ex['main_state'], 1)
            self.assertEqual(ex['time_unit'], (60, 76, 90, 100, 112, 124)[s['battle_speed']])
        bad = [(i, V.replay_action(v)[1][:2]) for i, v in enumerate(vs)
               if not V.replay_action(v)[0]]
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
