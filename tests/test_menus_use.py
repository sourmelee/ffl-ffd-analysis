"""Tests for ffd.menus.use: field item and magic use — HP / MP, item selection and discard,
item effects, spells cast from the menu, the spell lists, the field command list, the Item and
Magic screens.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built worlds; expected values worked out by hand from
              docs/formats/field_use.md (not by running the model);
* vectors   — tests/fixtures/menu_use_vectors.json: synthetic inputs and the outputs of
              the ORIGINAL ARM64 routines (tools/use_oracle.py);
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

from ffd.menus import equip as E  # noqa: E402
from ffd.menus import use as U  # noqa: E402
from ffd.menus import use_vectors as UV  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
VECTORS = os.path.join(HERE, 'fixtures', 'menu_use_vectors.json')

POTION, ETHER, TENT, KEY, SWORD, HP_UP, MP_UP, MEGALIXIR, MEMORY_ITEM = 1, 2, 3, 4, 5, 6, 7, 8, 9
CURE, CURA, RAISE, POISONA, ELIXIR_SPELL, TELEPORT, PROTECT = 1, 2, 3, 4, 5, 6, 7


def world(party=(0, 1, 2)):
    """Members *party* at positions 0.. (side 0, bag 0); base HP 500 / MP 50 / MND 30, level 10."""
    w = U.UseWorld()
    struct.pack_into('<8i', w.gc, E.PARTY, *(list(party) + [-1] * (8 - len(party))))
    struct.pack_into('<8i', w.gc, E.PARTY + 0x20, *([-1] * 8))
    struct.pack_into('<i', w.gc, U.MGC_COUNT, 16)
    for c in party:
        m = w.m(c)
        w.gc[m + U.M_INDEX] = c
        w.gc[m + U.M_LEVEL] = 9
        struct.pack_into('<7i', w.gc, m + 0x1d4, 500, 50, 20, 20, 20, 30, 30)
        struct.pack_into('<7i', w.gc, m + U.M_MAXHP, 500, 50, 20, 20, 20, 30, 30)
        struct.pack_into('<ii', w.gc, m + U.M_HP, 500, 50)
    return w


def set_hp(w, chara, hp, maxhp=None, mp=None, maxmp=None, status=None):
    m = w.m(chara)
    if maxhp is not None:
        struct.pack_into('<i', w.gc, m + U.M_MAXHP, maxhp)
    if maxmp is not None:
        struct.pack_into('<i', w.gc, m + U.M_MAXMP, maxmp)
    struct.pack_into('<i', w.gc, m + U.M_HP, hp)
    if mp is not None:
        struct.pack_into('<i', w.gc, m + U.M_MP, mp)
    if status is not None:
        struct.pack_into('<I', w.gc, m + U.M_STATUS, status)


def hp(w, chara):
    return struct.unpack_from('<i', w.gc, w.m(chara) + U.M_HP)[0]


def mp(w, chara):
    return struct.unpack_from('<i', w.gc, w.m(chara) + U.M_MP)[0]


def status(w, chara):
    return struct.unpack_from('<I', w.gc, w.m(chara) + U.M_STATUS)[0]


def item(w, iid, typ=0, cat=0, use=0, magic=0, event=0, param=0, flags=0, count=1, slot=None):
    o = E.ITEMS + E.ITEM_SIZE * iid
    w.gc[o + U.I_TYPE] = typ
    w.gc[o + U.I_CAT] = cat
    struct.pack_into('<H', w.gc, o + U.I_USE, use)
    struct.pack_into('<H', w.gc, o + U.I_MAGIC, magic)
    struct.pack_into('<H', w.gc, o + U.I_EVENT, event)
    struct.pack_into('<h', w.gc, o + U.I_PARAM, param)
    struct.pack_into('<H', w.gc, o + E.I_FLAGS, flags)
    if count:
        w.set_count(iid, count)
        k = slot if slot is not None else next(k for k in range(E.BAG_SLOTS) if w.bag_slot(k) == 0)
        w.set_bag_slot(k, iid)


def spell(w, sid, kind=0, mode=2, src=0, formula=0, power=0, factor=0, special=0, smode=0,
          mask=0, flags=0, cost=0, use=1, cat=1, level=0, event=0, target=0):
    o = w.mgc(sid)
    b = w.magic
    b[o + U.G_CAT] = cat
    b[o + U.G_LEVEL] = level
    b[o + U.G_COST] = cost
    b[o + U.G_USE] = use
    struct.pack_into('<HhhhhhH', b, o + U.G_KIND, kind, mode, src, formula, power, factor, 0)
    struct.pack_into('<h', b, o + U.G_SPECIAL, special)
    b[o + U.G_EVENT] = event
    b[o + U.G_STMODE] = smode
    struct.pack_into('<HH', b, o + U.G_STMASK, mask, flags)
    b[o + U.G_TARGET] = target


# =============================================================== synthetic ===
class TestHitPoints(unittest.TestCase):
    def test_clamps_and_positions(self):
        w = world()
        set_hp(w, 1, 50, maxhp=100)
        U.add_hit_point(w, 1, 80)
        self.assertEqual(hp(w, 1), 100)
        U.add_hit_point(w, 1, -200)
        self.assertEqual(hp(w, 1), 0)
        before = bytes(w.gc)
        U.add_hit_point(w, 5, 10)                          # an empty position
        U.add_hit_point(w, 8, 10)                          # not a party position
        U.add_magic_point(w, -1, 10)
        self.assertEqual(bytes(w.gc), before)

    def test_max_bonus(self):
        w = world()
        struct.pack_into('<h', w.gc, w.m(2) + U.M_HP_BONUS, 9990)
        U.add_max_hit_point(w, 2, 30)
        self.assertEqual(struct.unpack_from('<h', w.gc, w.m(2) + U.M_HP_BONUS)[0], 9999)
        U.add_max_magic_point(w, 2, -5)
        self.assertEqual(struct.unpack_from('<h', w.gc, w.m(2) + U.M_MP_BONUS)[0], 0)
        self.assertEqual(w.hooks, [('SetJobStatus', 2, 0), ('SetJobStatus', 2, 0)])


class TestItemSelect(unittest.TestCase):
    def test_rules(self):
        w = world()
        item(w, POTION, cat=1, use=U.U_FIELD | U.U_CONSUME, slot=0)
        item(w, KEY, typ=0, slot=1)
        item(w, SWORD, typ=1, slot=2)
        item(w, TENT, cat=0xd, use=U.U_SAVE, slot=3)
        item(w, ETHER, cat=1, use=U.U_FIELD | U.U_NO_USE, slot=4)
        self.assertEqual(U.is_item_select(w, 0), 1)
        self.assertEqual(U.is_item_select(w, 1), 0)         # neither usable nor equipment
        self.assertEqual(U.is_item_select(w, 2), 1)         # equipment: the details
        self.assertEqual(U.is_item_select(w, 5), 0)         # empty slot
        self.assertEqual(U.is_item_select(w, 3), 0)         # a tent needs a save point
        w.set_menu8(U.MN_FLAGS, 4)
        w.save_enabled = 1
        self.assertEqual(U.is_item_select(w, 3), 1)
        self.assertEqual(U.is_item_select(w, 4), 1)
        w.gc[U.NO_USE] = 1
        self.assertEqual(U.is_item_select(w, 4), 0)

    def test_display(self):
        w = world()
        item(w, POTION, cat=1, use=U.U_FIELD)
        item(w, KEY, typ=0)
        item(w, TELEPORT, cat=0xe, use=U.U_FIELD)
        self.assertEqual(U.item_display(w, POTION), (True, 0))
        self.assertEqual(U.item_display(w, KEY), (False, 1))
        self.assertEqual(U.item_display(w, TELEPORT), (False, 1))    # not in the field
        struct.pack_into('<i', w.gc, U.GAME_MODE, 3)
        w.teleport_enabled = 1
        self.assertEqual(U.item_display(w, TELEPORT), (True, 0))
        w.hooks = []
        U.draw_menu_item(w, POTION, 7)
        self.assertEqual(w.hooks, [('Icon', 58), ('Color', U.COLOR_WHITE), ('Text',), ('Value', 7)])


class TestDiscard(unittest.TestCase):
    def test_ask_and_refuse(self):
        w = world()
        item(w, POTION, cat=1, use=1, count=3, slot=0)
        item(w, KEY, flags=U.F_NO_DISCARD, slot=1)
        self.assertEqual(U.is_item_delete(w, 0, True), 1)
        self.assertEqual(w.hooks, [('SE', 1), ('SetUserValue', 0xF, POTION), ('Dialog', 0x30)])
        self.assertEqual(w.count(POTION), 3)
        U.is_item_delete(w, 0, False)
        self.assertEqual(w.count(POTION), 2)
        w.hooks = []
        self.assertEqual(U.is_item_delete(w, 1, True), 1)    # refused, but "an item"
        self.assertEqual(U.is_item_delete(w, 9, True), 0)
        self.assertEqual(w.hooks, [('SE', 3), ('SE', 3)])


class TestUseMagic(unittest.TestCase):
    def test_cure_by_mnd(self):
        # level 10, MND 30: s = 60; ((10 + 60)·256)/9 = 1991; +256 = 2247; 1·10·2247 >> 8 = 87
        w = world()
        spell(w, CURE, kind=1, formula=2, power=10, factor=0, flags=0x20, cost=4)
        set_hp(w, 1, 100, maxhp=400)
        w.set_menu32(U.MN_CASTER, 0)
        w.set_menu32(U.MN_TARGET, 1)
        self.assertEqual(U.use_magic(w, CURE, True), 1)
        self.assertEqual(hp(w, 1), 187)
        self.assertEqual(mp(w, 0), 46)                      # 50 − cost 4
        self.assertIn(('SE', 2), w.hooks)

    def test_full_hp_does_nothing(self):
        w = world()
        spell(w, CURE, kind=1, formula=2, power=10, flags=0x20, cost=4)
        w.set_menu32(U.MN_TARGET, 1)
        self.assertEqual(U.use_magic(w, CURE, True), 0)
        self.assertEqual(mp(w, 0), 50)

    def test_all_targets_halved(self):
        w = world()
        spell(w, CURA, kind=1, formula=6, power=10, factor=20)     # 200, no variance
        set_hp(w, 1, 100, maxhp=1000)
        set_hp(w, 2, 100, maxhp=1000)
        w.set_menu32(U.MN_ALL, 1)
        U.use_magic(w, CURA, False)
        self.assertEqual((hp(w, 1), hp(w, 2)), (300, 300))           # formula 6: no split
        spell(w, CURA, kind=1, formula=0, power=40, factor=1, flags=0x20)
        set_hp(w, 1, 100)
        set_hp(w, 2, 100)
        U.use_magic(w, CURA, False)
        # s = 2: ((10 + 2)·256)/9 = 341; +256 = 597; 40·597 >> 8 = 93; two wounded: 93·500/1000 = 46
        self.assertEqual((hp(w, 1), hp(w, 2)), (146, 146))

    def test_variance_draws(self):
        w = world()
        spell(w, CURE, kind=1, formula=6, power=100, factor=1)
        spell(w, CURA, kind=1, formula=0, power=100, factor=1)
        set_hp(w, 1, 1, maxhp=9999)
        w.set_menu32(U.MN_TARGET, 1)
        w.rand_values = [17]
        U.use_magic(w, CURA, False)
        # s = 2: 100·597 >> 8 = 233; + Rand(max(2, 233·3/100 = 6)) = 17 % 6 = 5
        self.assertEqual(hp(w, 1), 1 + 233 + 5)
        self.assertEqual(w.rand_used, 1)

    def test_revive(self):
        w = world()
        spell(w, RAISE, smode=2, mask=0x80)
        set_hp(w, 1, 0, maxhp=160, status=0x80)
        w.set_menu32(U.MN_TARGET, 1)
        w.rand_values = [7]
        self.assertEqual(U.use_magic(w, RAISE, False), 1)
        self.assertEqual((hp(w, 1), status(w, 1)), (10 + 7, 0))       # Rand(160/16) + 160/16
        self.assertIn(('SE', U.SE_REVIVE), w.hooks)
        self.assertIn(('JobModel', 1), w.hooks)

    def test_stone_needs_the_bit(self):
        w = world()
        spell(w, POISONA, smode=2, mask=0x04)
        set_hp(w, 1, 10, status=0x44)
        w.set_menu32(U.MN_TARGET, 1)
        self.assertEqual(U.use_magic(w, POISONA, False), 0)           # stone: untouched
        spell(w, POISONA, smode=2, mask=0x44)
        self.assertEqual(U.use_magic(w, POISONA, False), 1)
        self.assertEqual(status(w, 1), 0)

    def test_status_set_and_full_restore(self):
        w = world()
        spell(w, PROTECT, smode=1, mask=0x2000 | 0x10)
        w.set_menu32(U.MN_TARGET, 1)
        U.use_magic(w, PROTECT, False)
        self.assertEqual(status(w, 1), 0x2010)
        self.assertEqual(w.hooks[:2], [('SE2', 0x37), ('SE2', 0x2d)])
        self.assertEqual(w.hooks[2:], [('JobModel', 0), ('JobModel', 1), ('JobModel', 2)])
        U.use_magic(w, PROTECT, False)
        self.assertEqual(status(w, 1), 0x2000)                       # bit 4 toggles back
        spell(w, ELIXIR_SPELL, special=3)
        set_hp(w, 1, 3, mp=0)
        U.use_magic(w, ELIXIR_SPELL, False)
        self.assertEqual((hp(w, 1), mp(w, 1)), (500, 50))


class TestItemEffect(unittest.TestCase):
    def test_spell_item_consumed(self):
        w = world()
        spell(w, CURE, kind=1, formula=6, power=50, factor=1)
        item(w, POTION, cat=1, use=U.U_FIELD | U.U_CONSUME, magic=CURE, count=2)
        set_hp(w, 2, 10)
        w.set_menu32(U.MN_TARGET, 2)
        self.assertEqual(U.item_effect(w, POTION, 2, POTION), 1)
        self.assertEqual((hp(w, 2), w.count(POTION)), (60, 1))

    def test_max_hp_up(self):
        w = world()
        item(w, HP_UP, cat=U.CAT_MAXHP, use=U.U_FIELD | U.U_CONSUME, param=100)
        self.assertEqual(U.item_effect(w, HP_UP, 1, HP_UP), 1)
        self.assertEqual(struct.unpack_from('<h', w.gc, w.m(1) + U.M_HP_BONUS)[0], 100)
        self.assertEqual(w.hooks, [('SE', 2), ('SetJobStatus', 1, 0), ('SetJobStatus', 1, 0)])
        self.assertEqual(w.count(HP_UP), 0)
        set_hp(w, 1, 0, status=0x80)
        item(w, HP_UP, cat=U.CAT_MAXHP, use=U.U_FIELD, param=100)
        self.assertEqual(U.item_effect(w, HP_UP, 1, HP_UP), 0)        # KO: refused
        self.assertEqual(U.item_effect(w, HP_UP, 6, HP_UP), 0)        # empty position


class TestUseItem(unittest.TestCase):
    def test_hand_offs(self):
        w = world()
        item(w, POTION, cat=1, use=U.U_FIELD, slot=0)
        item(w, MEGALIXIR, cat=4, use=U.U_FIELD, slot=1)
        item(w, SWORD, typ=1, slot=2)
        item(w, KEY, use=U.U_EVENT_ONLY | U.U_CONSUME, event=5, slot=3)
        item(w, MEMORY_ITEM, cat=U.CAT_MEMORY, use=U.U_FIELD, slot=4)
        for slot, state, all_ok in ((0, 5, 0), (1, 5, 1), (2, 4, None), (4, 6, None)):
            w.set_menu32(U.MN_CUR, slot)
            self.assertEqual(U.use_item(w), 0)
            self.assertEqual(w.menu32(U.MN_STATE), state)
            if all_ok is not None:
                self.assertEqual(w.menu8(U.MN_ALL_OK), all_ok)
        w.hooks = []
        w.set_menu32(U.MN_CUR, 3)
        self.assertEqual(U.use_item(w), 1)
        self.assertEqual(w.hooks, [('print', 'SetItemEvent', 4), ('CallItemEvent', 4)])
        self.assertEqual(w.count(KEY), 0)


class TestLists(unittest.TestCase):
    def test_row_count(self):
        w = world()
        for k in range(5):
            item(w, 10 + k, cat=1, use=1, slot=k)
        w.set_menu32(U.MN_CUR, 9)
        U.calc_item_list_select_count(w)
        self.assertEqual((w.menu32(U.MN_LIST_N), w.menu32(U.MN_CUR), w.menu32(0xbe8)), (6, 5, 3))

    def test_spell_list_selectable(self):
        w = world()
        struct.pack_into('<i', w.gc, U.MGC_COUNT, 8)
        struct.pack_into('<i', w.gc, U.CMD_COUNT, 4)
        c = 1                                               # White Magic: category 1, two columns
        struct.pack_into('<HI', w.commands, U.CMD_SIZE * c + U.C_CMD_MODE, 0, 1 << 1)
        spell(w, CURE, kind=1, cat=1, cost=4)
        spell(w, CURA, kind=1, cat=1, cost=99)              # too expensive
        spell(w, TELEPORT, cat=1, special=U.SP_TELEPORT)    # not in the field
        m = w.m(0)
        for sid in (CURE, CURA, TELEPORT):
            w.gc[m + U.M_MAGIC_BITS + (sid >> 3)] |= 1 << (sid & 7)
            w.gc[m + U.M_CASTABLE + (sid >> 3)] |= 1 << (sid & 7)
        n = U.make_list_mgc(w, 0, c)                        # padded to the two columns
        ids = [struct.unpack_from('<i', w.gc, E.L_IDS + 4 * k)[0] for k in range(n)]
        self.assertEqual(ids, [CURE, CURA, TELEPORT, 0])
        self.assertEqual(struct.unpack_from('<i', w.gc, E.L_COUNT)[0], 4)
        self.assertEqual([U.is_list_select(w, k) for k in range(4)], [1, 0, 0, 0])
        self.assertEqual(struct.unpack_from('<H', w.gc, U.L_ICONS)[0], 0x6a)
        struct.pack_into('<i', w.gc, U.GAME_MODE, 3)
        w.teleport_enabled = 1
        U.make_list_mgc(w, 0, c)
        self.assertEqual([U.is_list_select(w, k) for k in range(3)], [1, 0, 1])

    def test_command_list(self):
        w = world()
        struct.pack_into('<i', w.gc, U.CMD_COUNT, 4)
        struct.pack_into('<i', w.gc, U.ABIL_COUNT, 8)
        w.cmd_list, w.cmd_on = [0] * 4, bytearray(4)
        for cid, cats, sort in ((1, 2, 5), (2, 4, 1), (3, 8, 3)):
            o = U.CMD_SIZE * cid
            struct.pack_into('<I', w.commands, o + U.C_CATS, cats)
            w.commands[o + U.C_SORT] = sort
            w.commands[o + U.C_FIELD] = 1 | 2 | 4
        a = E.ABIL_SIZE * 3                                 # set ability 3 gives command 1
        w.abilities[a + U.A_CMD] = 1
        struct.pack_into('<H', w.abilities, a + U.A_ON, 1)
        m = w.m(0)
        struct.pack_into('<hh', w.gc, m + E.M_SLOTS, 1, 3)
        spell(w, CURE, cat=3)                               # a known spell of category 3
        w.gc[m + U.M_MAGIC_BITS] |= 1 << CURE
        self.assertEqual(U.create_member_menu_command(w, 0), 2)
        self.assertEqual(w.cmd_list[:2], [3, 1])            # sorted by +0x2b: 3 before 5
        self.assertEqual(list(w.cmd_on), [0, 1, 0, 0])      # only command 1 via a set ability


class TestScreens(unittest.TestCase):
    def test_item_target_flow(self):
        w = world()
        spell(w, CURE, kind=1, formula=6, power=30, factor=1)
        item(w, POTION, cat=1, use=U.U_FIELD | U.U_CONSUME, magic=CURE, count=1, slot=0)
        set_hp(w, 1, 10)
        U.calc_item_list_select_count(w)
        U.item_func(w, U.UseInput(trigger=U.K_OK))             # choose the potion
        self.assertEqual((w.menu32(U.MN_STATE), w.menu32(U.MN_TARGET)), (5, 0))
        w.widget = U.Widget()
        U.item_func(w, U.UseInput(repeat=U.K_DOWN))            # to member 1
        self.assertEqual(w.menu32(U.MN_TARGET), 1)
        U.item_func(w, U.UseInput(trigger=U.K_OK))
        self.assertEqual((hp(w, 1), w.count(POTION), w.menu32(U.MN_STATE)), (40, 0, 10))

    def test_magic_cast_until_mp_runs_out(self):
        w = world()
        struct.pack_into('<i', w.gc, U.MGC_COUNT, 8)
        struct.pack_into('<i', w.gc, U.CMD_COUNT, 4)
        w.cmd_list, w.cmd_on = [1, 0, 0, 0], bytearray(4)
        struct.pack_into('<i', w.gc, U.CMD_N, 1)
        struct.pack_into('<I', w.commands, U.CMD_SIZE + U.C_CATS, 2)
        spell(w, CURE, kind=1, formula=6, power=10, factor=1, cost=30, cat=1)
        m = w.m(0)
        w.gc[m + U.M_MAGIC_BITS] |= 1 << CURE
        w.gc[m + U.M_CASTABLE] |= 1 << CURE
        set_hp(w, 1, 1)
        U.make_list_mgc(w, 0, 1)
        w.widget = U.Widget()
        w.set_menu32(U.MN_STATE, 1)
        U.magic_func(w, U.UseInput(trigger=U.K_OK))
        self.assertEqual(w.menu32(U.MN_STATE), 2)
        w.set_menu32(U.MN_TARGET, 1)
        U.magic_func(w, U.UseInput(trigger=U.K_OK))
        self.assertEqual((hp(w, 1), mp(w, 0), w.menu32(U.MN_STATE)), (11, 20, 3))
        U.magic_func(w, U.UseInput())                          # 20 MP < 30: back to the list
        self.assertEqual(w.menu32(U.MN_STATE), 1)


# ================================================================= vectors ===
class TestUseVectors(unittest.TestCase):
    def test_all_vectors_replay(self):
        with open(VECTORS) as fh:
            data = json.load(fh)
        self.assertEqual(data['schema'], UV.SCHEMA)
        bad = [(v['case'], UV.replay(v)[1][:2]) for v in data['cases'] if not UV.replay(v)[0]]
        self.assertEqual(bad, [])
        self.assertEqual({v['case'] for v in data['cases']}, set(UV.CALLS))


# ==================================================================== bake ===
def _retail(name, env=None):
    p = os.environ.get(env or ('FFD_' + name.split('.')[0].upper()))
    if p and os.path.isfile(p):
        return p
    for d in ('raw_obb', 'proper_obb'):
        q = os.path.join(PROJECT, 'Android', d, name)
        if os.path.isfile(q):
            return q
    return None


def read_fuse(b):
    """Parse a data/use.bin ("FUSE" v1 or v2) -- the layout FFSmith's load_use reads.
    v2 (2026-12-02) appends a u32 price to each item record and before each spell's name."""
    assert b[:4] == b'FUSE'
    version = struct.unpack_from('<I', b, 4)[0]
    assert version in (1, 2)
    o = 8
    out = {}

    def u(fmt):
        nonlocal o
        v = struct.unpack_from(fmt, b, o)
        o += struct.calcsize(fmt)
        return v

    def name():
        nonlocal o
        n = b[o]
        o += 1
        o += n
        return b[o - n:o].decode('utf-8')
    (n,) = u('<H')
    out['items'] = [u('<HBBHHHHhhI' if version >= 2 else '<HBBHHHHhh') for _ in range(n)]
    size, n = u('<HH')
    out['magic_size'] = size
    out['magic'] = [(u('<HBBBBHhhhhhhBBHHB') + (u('<I') if version >= 2 else ()), name()) for _ in range(n)]
    (n,) = u('<H')
    out['commands'] = [(u('<HHIBBB'), name()) for _ in range(n)]
    (n,) = u('<H')
    out['abilities'] = [u('<HBBHBBB') for _ in range(n)]
    (n,) = u('<H')
    out['links'] = [u('<HH') for _ in range(n)]
    (n,) = u('<H')
    start = []
    for _ in range(n):
        e = []
        for _k in range(3):
            (m,) = u('<B')
            e.append(list(u(f'<{m}H')) if m else [])
        start.append(e)
    out['start'] = start
    out['end'] = o
    return out


@unittest.skipUnless(_retail('boot_data.dat') and _retail('chara_set.dat'), 'needs the retail boot_data.dat + chara_set.dat')
class TestBakeUse(unittest.TestCase):
    def test_fuse_layout(self):
        import tempfile
        from ffd.android_export.ffsmith_bake import _bake_use_rules
        boot = open(_retail('boot_data.dat'), 'rb').read()
        cs = open(_retail('chara_set.dat'), 'rb').read()
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, 'data'))
            n = _bake_use_rules(boot, cs, td)
            b = open(os.path.join(td, 'data', 'use.bin'), 'rb').read()
        f = read_fuse(b)
        self.assertEqual(f['end'], len(b))
        self.assertEqual(len(f['items']), n)
        potion = next(r for r in f['items'] if r[4] == 298)
        self.assertTrue(potion[5] & U.U_FIELD)              # usable in the field
        cure = dict((r[0][0], r) for r in f['magic'])[298][0]
        self.assertEqual((cure[8], cure[9], cure[10]), (6, 2, 50))  # formula 6, power 2 x 50
        abil = {r[0]: r for r in f['abilities']}
        self.assertEqual(abil[49][2], 8)                    # White / Black Lv1: command 8
        self.assertEqual((abil[49][5], abil[49][6]), (8, 1))   # category 8, priority 1
        self.assertEqual(f['start'][1][0], [49, 67])        # Aigis: learned abilities
        self.assertEqual(f['start'][1][2], [49, 67])        # ... set in her ability cells


# ================================================================== oracle ===
def _oracle():
    try:
        import use_oracle
    except Exception:
        return None
    if not (os.path.exists(SO) and use_oracle.HAVE_DEPS):
        return None
    return use_oracle


@unittest.skipUnless(_oracle(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestArmOracle(unittest.TestCase):
    def test_differential(self):
        uo = _oracle()
        o = uo.UseOracle(SO)
        r = random.Random(2468)
        bad = []
        for name, fn in uo.CASES.items():
            for _ in range(8):
                ok, probs, _v = fn(o, r)
                if not ok:
                    bad.append((name, probs[:2]))
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
