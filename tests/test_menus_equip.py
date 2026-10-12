"""Tests for ffd.menus.equip: the equipment rules, the equipment list, Optimal, the preview,
the Equip screen and the battle Equip list.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built worlds; expected values worked out by hand from
              docs/formats/equipment.md (not by running the model);
* vectors   — tests/fixtures/menu_equip_vectors.json: synthetic inputs and the outputs of
              the ORIGINAL ARM64 routines (tools/menu_oracle.py);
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

from ffd.field import progression_ops as PG  # noqa: E402
from ffd.field import vm_vars as VM  # noqa: E402
from ffd.menus import equip as E  # noqa: E402
from ffd.menus import vectors as MV  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
VECTORS = os.path.join(HERE, 'fixtures', 'menu_equip_vectors.json')

SWORD, SWORD2, SWORD3, GREATSWORD, SHIELD = 10, 12, 14, 15, 40
HELM, HELM2, HELM3, HELM4, ARMOR, RING, KEY = 20, 21, 22, 23, 60, 70, 50


def world(classes=(3,)):
    """Member 0 (job 0, right-handed) alone in the party; job 0 may equip every type."""
    w = E.World()
    struct.pack_into('<I', w.jobs, E.JOB_TYPES, 0xffffffff)
    w.jobs[E.JOB_CLASS] = classes[0]
    m = w.m(0)
    w.gc[m + E.M_INDEX] = 0
    struct.pack_into('<I', w.gc, m + E.M_TYPES, 0xffffffff)
    struct.pack_into('<8i', w.gc, E.PARTY, 0, -1, -1, -1, -1, -1, -1, -1)
    return w


def item(w, iid, typ, flags=0, stats=(0, 0, 0, 0), jobs=0, count=1):
    o = E.ITEMS + E.ITEM_SIZE * iid
    w.gc[o + E.I_TYPE] = typ
    struct.pack_into('<H', w.gc, o + E.I_FLAGS, flags)
    struct.pack_into('<4h', w.gc, o + E.I_SORT, *stats)
    struct.pack_into('<I', w.gc, o + E.I_JOBS, jobs)
    if count:
        w.set_count(iid, count)
        k = next(k for k in range(E.BAG_SLOTS) if w.bag_slot(k) == 0)
        w.set_bag_slot(k, iid)


def flags12c(w, v, chara=0):
    struct.pack_into('<I', w.gc, w.m(chara) + E.M_FLAGS, v)


# =============================================================== synthetic ===
class TestIsEquip(unittest.TestCase):
    def test_slots_by_type(self):
        w = world()
        item(w, SWORD, 1)
        item(w, HELM, 0x11)
        item(w, ARMOR, 0x14)
        item(w, RING, 0x17)
        self.assertEqual(E.is_equip(w, SWORD, 0, 0), 1)
        self.assertEqual(E.is_equip(w, SWORD, 2, 0), 0)          # a weapon is not a hat
        self.assertEqual(E.is_equip(w, HELM, 2, 0), 1)
        self.assertEqual(E.is_equip(w, HELM, 3, 0), 0)
        self.assertEqual(E.is_equip(w, ARMOR, 3, 0), 1)
        self.assertEqual(E.is_equip(w, RING, 4, 0), 1)
        self.assertEqual(E.is_equip(w, RING, 0, 0), 0)

    def test_bad_arguments_print_and_refuse(self):
        w = world()
        self.assertEqual(E.is_equip(w, 0, 0, 0), 0)
        self.assertEqual(E.is_equip(w, 1, 5, 0), 0)
        self.assertEqual(E.is_equip(w, 1, 0, 24), 0)
        self.assertEqual([h[1] for h in w.hooks], ['IsEquip item', 'IsEquip parts', 'IsEquip chara'])

    def test_lock_and_type_mask(self):
        w = world()
        item(w, HELM, 0x11)
        struct.pack_into('<I', w.gc, w.m(0) + E.M_LOCK, 1 << 2)
        self.assertEqual(E.is_equip(w, HELM, 2, 0), 0)
        struct.pack_into('<I', w.gc, w.m(0) + E.M_LOCK, 0)
        struct.pack_into('<I', w.gc, w.m(0) + E.M_TYPES, ~(1 << 0x10) & 0xffffffff)   # no type 0x11
        self.assertEqual(E.is_equip(w, HELM, 2, 0), 0)

    def test_job_mask_overrides_the_type_mask(self):
        w = world(classes=(3,))                      # equip class 3 -> item job bit 4
        struct.pack_into('<I', w.gc, w.m(0) + E.M_TYPES, 0)
        item(w, RING, 0x17, jobs=1 << 4)
        item(w, RING + 1, 0x17, jobs=1 << 5)
        item(w, RING + 2, 0x17)
        self.assertEqual(E.is_equip(w, RING, 4, 0), 1)
        self.assertEqual(E.is_equip(w, RING + 1, 4, 0), 0)
        self.assertEqual(E.is_equip(w, RING + 2, 4, 0), 0)     # no job mask: +0x128 bit 22

    def test_two_handed_beside_a_shield(self):
        w = world()
        item(w, GREATSWORD, 1, flags=1)
        item(w, SHIELD, 0x10)
        w.set_slot(0, 1, SHIELD)
        self.assertEqual(E.is_equip(w, GREATSWORD, 0, 0), 1)                # menus: allowed
        self.assertEqual(E.is_equip(w, GREATSWORD, 0, 0, battle=True), 0)   # battle: hand must be empty

    def test_second_weapon_needs_dual_wield(self):
        w = world()
        item(w, SWORD, 1)
        item(w, SWORD2, 2)
        item(w, SWORD3, 2, flags=4)
        w.set_slot(0, 1, SWORD)
        self.assertEqual(E.is_equip(w, SWORD2, 0, 0), 0)
        flags12c(w, 4)
        self.assertEqual(E.is_equip(w, SWORD2, 0, 0), 1)
        self.assertEqual(E.is_equip(w, SWORD2, 0, 0, battle=True), 0)      # in battle: item bit 2
        self.assertEqual(E.is_equip(w, SWORD3, 0, 0, battle=True), 1)

    def test_other_hand_two_handed_blocks_the_hand(self):
        w = world()
        item(w, GREATSWORD, 1, flags=1)
        item(w, SHIELD, 0x10)
        w.set_slot(0, 1, GREATSWORD)
        self.assertEqual(E.is_equip(w, SHIELD, 0, 0), 0)
        self.assertEqual(E.is_part_equip(w, 0, 0), 0)
        self.assertEqual(E.is_both_hand(w, 1, 0), 1)
        item(w, SWORD2, 2, flags=2)                  # grip-able: both hands only with grip
        w.set_slot(0, 1, SWORD2)
        self.assertEqual(E.is_part_equip(w, 0, 0), 1)
        flags12c(w, 2)
        self.assertEqual(E.is_part_equip(w, 0, 0), 0)


class TestEquipThroughTheBag(unittest.TestCase):
    def test_swap(self):
        w = world()
        item(w, SWORD, 1, count=2)
        item(w, SWORD2, 2, count=0)
        w.set_slot(0, 0, SWORD2)
        self.assertEqual(E.equip(w, SWORD, 0, 0), 1)
        self.assertEqual((w.slot(0, 0), w.count(SWORD), w.count(SWORD2)), (SWORD, 1, 1))
        self.assertIn(SWORD2, [w.bag_slot(k) for k in range(8)])

    def test_full_stack_refuses_the_swap(self):
        w = world()
        item(w, SWORD, 1, count=2)
        item(w, SWORD2, 2, count=99)
        w.set_slot(0, 0, SWORD2)
        self.assertEqual(E.equip(w, SWORD, 0, 0), 0)
        self.assertEqual((w.slot(0, 0), w.count(SWORD), w.count(SWORD2)), (SWORD2, 2, 99))
        self.assertEqual(w.menu32(E.MN_BAGFULL), 1)

    def test_two_handed_empties_the_other_hand(self):
        w = world()
        item(w, GREATSWORD, 1, flags=1)
        item(w, SHIELD, 0x10, count=0)
        w.set_slot(0, 1, SHIELD)
        self.assertEqual(E.equip(w, GREATSWORD, 0, 0), 1)
        self.assertEqual((w.slot(0, 0), w.slot(0, 1), w.count(SHIELD)), (GREATSWORD, 0, 1))

    def test_nothing_in_the_bag(self):
        w = world()
        item(w, SWORD, 1, count=0)
        self.assertEqual(E.equip(w, SWORD, 0, 0), 0)

    def test_key_items_stay_on(self):
        w = world()
        item(w, KEY, 0x19, count=0)
        w.set_slot(0, 4, KEY)
        self.assertEqual(E.unequip(w, 4, 0), 0)
        self.assertEqual(w.slot(0, 4), KEY)


class TestRemoveAll(unittest.TestCase):
    def test_same_item_in_both_hands_needs_two_free(self):
        w = world()
        item(w, SWORD, 1, count=98)
        w.set_slot(0, 0, SWORD)
        w.set_slot(0, 1, SWORD)
        self.assertEqual(E.is_equip_take_off_all(w, 0), 0)
        self.assertEqual(E.equip_take_off_all(w, 0), 1)
        self.assertEqual(w.hooks, [('SE', E.SE_BUZZER)])
        w.set_count(SWORD, 97)
        self.assertEqual(E.equip_take_off_all(w, 0), 0)
        self.assertEqual((w.slot(0, 0), w.slot(0, 1), w.count(SWORD)), (0, 0, 99))

    def test_locked_slots_stay(self):
        w = world()
        item(w, HELM, 0x11, count=0)
        item(w, ARMOR, 0x14, count=0)
        w.set_slot(0, 2, HELM)
        w.set_slot(0, 3, ARMOR)
        struct.pack_into('<I', w.gc, w.m(0) + E.M_LOCK, 1 << 3)
        self.assertEqual(E.equip_take_off_all(w, 0), 0)
        self.assertEqual((w.slot(0, 2), w.slot(0, 3)), (0, ARMOR))


class TestEquipmentList(unittest.TestCase):
    def test_armour_order(self):
        w = world()
        item(w, HELM, 0x11, stats=(5, 0, 0, 0))
        item(w, HELM2, 0x11, stats=(9, 0, 0, 0))
        item(w, HELM3, 0x11, stats=(9, 3, 0, 0))
        item(w, HELM4, 0x11, stats=(9, 3, 1, 0))
        E.make_sort(w, 2, 0, True, 1)
        self.assertEqual(E.list_ids(w), [0, HELM4, HELM3, HELM2, HELM])
        self.assertEqual(struct.unpack_from('<iiii', w.gc, E.L_MODE + 8), (0, 0, 0, -1))

    def test_hands_weapons_first_unless_flag(self):
        w = world()
        item(w, SHIELD, 0x10, stats=(50, 0, 0, 0))
        item(w, SWORD, 1, stats=(30, 0, 0, 0))
        E.make_sort(w, 0, 0, False, 0)
        self.assertEqual(E.list_ids(w), [SWORD, SHIELD])
        E.make_sort(w, 0, 0, False, 1)
        self.assertEqual(E.list_ids(w), [SHIELD, SWORD])


class TestOptimal(unittest.TestCase):
    def test_fills_every_slot(self):
        w = world()
        item(w, SWORD, 1, stats=(30, 0, 0, 0))
        item(w, SWORD3, 1, stats=(45, 0, 0, 0))
        item(w, SHIELD, 0x10, stats=(8, 0, 0, 0))
        item(w, HELM, 0x11, stats=(5, 0, 0, 0))
        item(w, HELM2, 0x11, stats=(9, 0, 0, 0))
        item(w, ARMOR, 0x14, stats=(12, 0, 0, 0))
        item(w, RING, 0x17, stats=(1, 0, 0, 0))
        self.assertEqual(E.set_equip_strong(w, 0), 1)
        self.assertEqual([w.slot(0, k) for k in range(5)], [SWORD3, SHIELD, HELM2, ARMOR, RING])

    def _dual(self, pair_power):
        w = world()
        w.passive[0] = E.Passive(f12c=4)             # dual wield
        item(w, GREATSWORD, 1, flags=1, stats=(100, 0, 0, 0))
        item(w, SWORD3, 1, stats=(pair_power, 0, 0, 0), count=2)
        self.assertEqual(E.set_equip_strong(w, 0), 1)
        return [w.slot(0, k) for k in range(2)]

    def test_dual_wield_pair_beats_a_two_hander(self):
        self.assertEqual(self._dual(70), [SWORD3, SWORD3])      # 140 · 3/4 = 105 >= 100

    def test_dual_wield_keeps_the_two_hander(self):
        self.assertEqual(self._dual(60), [GREATSWORD, 0])       # 120 · 3/4 = 90 < 100

    def test_refused_by_a_full_stack(self):
        w = world()
        item(w, SWORD, 1, count=99)
        w.set_slot(0, 0, SWORD)
        self.assertEqual(E.set_equip_strong(w, 0), 0)
        self.assertEqual(w.slot(0, 0), SWORD)


class TestPreview(unittest.TestCase):
    def test_view_attack(self):
        w = world()
        m = w.m(0)
        struct.pack_into('<i', w.gc, m + E.M_STR, 120)
        struct.pack_into('<i', w.gc, m + E.M_ATK, 50)
        w.gc[m + E.M_LEVEL] = 39
        self.assertEqual(E.calc_view_atc(w.gc, m), 50 + 10 + 110 + 3)
        struct.pack_into('<i', w.gc, m + E.M_STR, 99)
        self.assertEqual(E.calc_view_atc(w.gc, m), 50 + 10 + 99 + 3)

    def test_preview_leaves_equipment_and_bag(self):
        w = world()
        item(w, GREATSWORD, 1, flags=1, stats=(100, 0, 0, 0))
        item(w, SHIELD, 0x10, count=0)
        w.set_slot(0, 1, SHIELD)
        E.calc_after_equip_status(w, 0, 0, GREATSWORD)
        self.assertEqual((w.slot(0, 0), w.slot(0, 1), w.count(GREATSWORD)), (0, SHIELD, 1))
        self.assertGreater(w.menu32(E.MN_AFTER + 4 * 7), 100)    # the attack shown includes it


class TestEquipScreen(unittest.TestCase):
    def _screen(self, state, part=0):
        w = world()
        item(w, SWORD, 1, stats=(30, 0, 0, 0))
        item(w, SWORD3, 1, stats=(45, 0, 0, 0))
        w.set_menu32(E.MN_MODE, E.EQUIP_MODE)
        w.set_menu32(E.MN_STATE, state)
        w.set_menu32(E.MN_PART, part)
        return w

    def test_ok_opens_the_list(self):
        w = self._screen(1)
        E.equip_func(w, E.Input(trigger=E.K_OK))
        self.assertEqual(w.menu32(E.MN_STATE), 2)
        self.assertEqual(E.list_ids(w), [0, SWORD3, SWORD])
        self.assertEqual(struct.unpack_from('<i', w.gc, E.L_CURSOR)[0], 1)

    def test_up_wraps_the_part(self):
        w = self._screen(1, part=0)
        E.equip_func(w, E.Input(repeat=E.K_UP))
        self.assertEqual(w.menu32(E.MN_PART), 4)

    def test_choosing_equips_and_returns(self):
        w = self._screen(1)
        E.equip_func(w, E.Input(trigger=E.K_OK))
        E.equip_func(w, E.Input(trigger=E.K_OK))      # cursor on entry 1 = the best sword
        self.assertEqual((w.slot(0, 0), w.menu32(E.MN_STATE)), (SWORD3, 1))

    def test_optimal_is_a_touch_button(self):
        w = self._screen(1)
        w.set_menu32(E.MN_TAP, E.B_OPTIMAL)
        E.equip_func(w, E.Input())
        self.assertEqual(w.slot(0, 0), SWORD3)


class TestBattleList(unittest.TestCase):
    def test_remove_entry_goes_to_the_right_column(self):
        w = world()
        item(w, SWORD, 1)
        item(w, SWORD2, 2, count=0)
        item(w, SHIELD, 0x10)
        item(w, SWORD3, 1, count=0)
        w.set_slot(0, 0, SWORD3)
        hand, mode, ent, en = E.battle_equip_list(w, 0, 0)
        self.assertEqual((hand, mode), (0, 4))
        self.assertEqual(ent, [SWORD, SHIELD, -1, 0])
        self.assertEqual(en, [True, True, False, True])


class TestEventOp(unittest.TestCase):
    def test_op_09_runs_the_rules(self):
        gc = bytearray(E.GC_SIZE)
        w = E.World.wrap(gc)
        struct.pack_into('<I', w.jobs, E.JOB_TYPES, 0xffffffff)
        struct.pack_into('<I', gc, w.m(0) + E.M_TYPES, 0xffffffff)
        item(w, SWORD, 1)
        p = PG.Prog(equip_result=E.event_equip_result(w))
        PG.run_prog_op(gc, VM.FieldMem(), bytes([0x09, 0, 0, 0, 0, 0, 0, SWORD]), p)
        self.assertEqual((w.slot(0, 0), w.count(SWORD)), (SWORD, 0))


# ================================================================= vectors ===
class TestEquipVectors(unittest.TestCase):
    def test_all_vectors_replay(self):
        with open(VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], MV.SCHEMA)
        bad = [(v['case'], MV.replay(v)[1][:2]) for v in data['cases'] if not MV.replay(v)[0]]
        self.assertEqual(bad, [])
        self.assertEqual({v['case'] for v in data['cases']}, set(MV.CALLS))


# ================================================================== oracle ===
def _oracle():
    try:
        import menu_oracle
    except Exception:
        return None
    if not (os.path.exists(SO) and menu_oracle.HAVE_DEPS):
        return None
    return menu_oracle


@unittest.skipUnless(_oracle(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestArmOracle(unittest.TestCase):
    def test_differential(self):
        mo = _oracle()
        o = mo.MenuOracle(SO)
        r = random.Random(1357)
        bad = []
        for name, fn in mo.CASES.items():
            for _ in range(15):
                ok, probs, _v = fn(o, r)
                if not ok:
                    bad.append((name, probs[:2]))
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
