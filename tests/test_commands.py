"""Tests for ffd.battle.commands: the battle command menu, Memorandom and the
Recollect "Memory" pool.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built states; expected values worked out by hand from
              docs/formats/battle_resolution.md §10 (not by running the model);
* vectors   — tests/fixtures/command_oracle_vectors.json: synthetic inputs and the
              outputs of the ORIGINAL ARM64 routines (tools/command_oracle.py);
* retail    — skip unless the user's boot_data.dat exists (FFD_BOOT=...);
* oracle    — skip unless unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY=...).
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
from ffd.battle import commands as C  # noqa: E402
from ffd.battle import vectors as V  # noqa: E402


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
VECTORS = os.path.join(HERE, 'fixtures', 'command_oracle_vectors.json')


def learn(buf_off, m, ids):
    for i in ids:
        m.b[buf_off + (i >> 3)] |= 1 << (i & 7)


def ability(category=0, priority=0, command=0, flags130=0):
    a = C.Ability()
    a.category, a.priority, a.command, a.flags130 = category, priority, command, flags130
    return a


def cmd_list(a):
    out, off = [], 0x2b4
    while a.i32(off) >= 0:
        out.append(a.i32(off))
        off += 4
    return out


# =============================================================== synthetic ===

class TestMemorandom(unittest.TestCase):
    def setUp(self):
        gs = C.GameState(A.Rng([2, 2, 0, 1]))       # Rand(3) -> 2, 2, 0, 1
        gs.ability_count = 10
        gs.abilities = {5: ability(command=6), 6: ability(command=0), 7: ability(command=11),
                        8: ability(category=3, priority=1, command=14),
                        9: ability(category=3, priority=2, command=15)}
        m = A.Member()
        learn(0x9c, m, (5, 6, 7, 8, 9))
        gs.members[0] = m
        a = A.Btlact()
        a.set32(0x10, 0)
        a.set32(0xc0, 0x40000000)                    # Memorandom chosen, not rolled yet
        self.gs, self.a = gs, a

    def test_pool_is_learned_command_abilities_one_per_category(self):
        # 6 grants no command; 9 (priority 2) replaces 8 (priority 1) in place.
        n = C.create_member_select_ability_list(self.gs, self.gs.members[0], True)
        self.assertEqual((n, self.gs.pool[:4]), (3, [5, 7, 9, 0]))

    def test_first_roll_picks_distinct_abilities(self):
        C.set_btl_player_ability(self.gs, self.a)
        a = self.a
        self.assertEqual(self.gs.rng.pos, 4)                 # 2nd draw hit a taken slot
        self.assertEqual([a.i32(0x3f8 + 4 * k) for k in range(4)], [9, 5, 7, -1])
        self.assertEqual(a.i32(0x3f4), 3)
        self.assertEqual(cmd_list(a), [15, 6, 11, C.DEFEND, C.CHANGE])   # no Item
        self.assertEqual(a.i32(0x2b0), 3)                     # count excludes Defend/Change
        self.assertEqual([c for c in range(64) if a.b[0x3b4 + c]], [3, 4, 6, 11, 15])
        self.assertTrue(a.u32(0xc0) >> 29 & 1)
        self.assertEqual(self.gs.pool[:3], [-1, -1, -1])

    def test_reopening_the_menu_keeps_the_picks(self):
        C.set_btl_player_ability(self.gs, self.a)
        pos = self.gs.rng.pos
        C.set_btl_player_ability(self.gs, self.a)
        self.assertEqual(self.gs.rng.pos, pos)
        self.assertEqual(cmd_list(self.a), [15, 6, 11, 3, 4])

    def test_small_pool(self):
        self.gs.members[0].b[0x9c:0xac] = bytes(16)
        learn(0x9c, self.gs.members[0], (7,))
        self.gs.rng = A.Rng([0])
        C.set_btl_player_ability(self.gs, self.a)
        self.assertEqual(cmd_list(self.a), [11, 3, 4])

    def test_choosing_memorandom(self):
        gs = C.GameState()
        gs.commands[34] = C.Command()
        gs.commands[34].flags = 0x401
        menu = C.MenuState()
        menu.set32(0x28, 34)
        a = A.Btlact()
        a.set32(0xc0, 0x20000001)                    # a previous roll's bit29
        a.set32(0x478, 1)
        a.b[0x48d] = 7
        C.start_select_command(gs, menu, a)
        self.assertEqual(a.u32(0xc0), 0x40000001)
        self.assertEqual(a.b[0x48d], 0)
        self.assertEqual(gs.hooks, [('StartBattleMenu',)])

    def test_other_commands(self):
        gs = C.GameState()
        gs.commands[6] = C.Command(); gs.commands[6].menu_mode = 1
        gs.commands[30] = C.Command(); gs.commands[30].target_class = 4
        gs.commands[3] = C.Command()
        menu = C.MenuState()
        for cid, hook in ((6, ('StartBattleMenuSkill', 1, 0)), (30, ('StartSelectTarget', 4)),
                          (3, ('EndBattleMenu', 1))):
            gs.hooks = []
            menu.set32(0x28, cid)
            C.start_select_command(gs, menu, A.Btlact())
            self.assertEqual(gs.hooks, [hook])


class TestCommandMenu(unittest.TestCase):
    def test_normal_list_and_sealed_slots(self):
        gs = C.GameState()
        m = A.Member()
        m.put(0x412, 4, 'i16')
        for k, c in enumerate((1, 22, 2, 3)):
            m.put(0x414 + 2 * k, c, 'i16')
        m.set32(0xac, 0b10)                          # slot 1 disabled
        gs.members[0] = m
        a = A.Btlact()
        C.set_btl_player_ability(gs, a)
        self.assertEqual(cmd_list(a), [1, 22, 2, 3])
        self.assertEqual((a.b[0x3b5], a.b[0x3b4 + 22], a.b[0x3b6], a.b[0x3b7]), (1, 0, 1, 1))
        self.assertEqual(a.i32(0x2b0), 4)

    def test_is_ability_use(self):
        gs = C.GameState()
        c = gs.commands[9] = C.Command()
        c.status_block = 0x8                         # silence
        a = A.Btlact()
        self.assertTrue(C.is_ability_use(gs, a, 9))
        a.set32(0xb4, 0x8)
        self.assertFalse(C.is_ability_use(gs, a, 9))
        a.set32(0xb4, 0)
        c.flags = 0x800                              # blocked at 3 Focus charges
        a.set32(0xb8, 1 << 19)
        a.set32(0x1fc, 3)
        self.assertFalse(C.is_ability_use(gs, a, 9))
        a.set32(0x1fc, 2)
        self.assertTrue(C.is_ability_use(gs, a, 9))
        c.weapon_types = 1 << 5                      # needs a type-5 hand item
        it = gs.items[40] = A.Item()
        it.type = 5
        a.set32(0x164, -1)
        a.set32(0x168, 40)
        self.assertTrue(C.is_ability_use(gs, a, 9))
        it.type = 6
        self.assertFalse(C.is_ability_use(gs, a, 9))

    def test_menu_enable_table(self):
        gs = C.GameState()
        gs.commands[9] = C.Command()
        gs.commands[9].status_block = 0x8
        a = A.Btlact()
        for k, cid in enumerate((1, 9, 3, 4)):
            a.set32(0x2b4 + 4 * k, cid)
        a.set32(0x2b4 + 16, -1)
        a.b[0x3b5] = a.b[0x3b4 + 9] = 1
        a.set32(0xb4, 0x8)
        menu = C.MenuState()
        C.check_battle_menu_command(gs, menu, a)
        self.assertEqual(menu.i32(0x80), 4)
        self.assertEqual([menu.i32(0x84 + 4 * k) for k in range(4)], [1, 9, 3, 4])
        en = menu.b[0x184:0x1c4]
        self.assertEqual((en[1], en[9], en[3], en[4]), (1, 0, 1, 1))


class TestMakeListToCommand(unittest.TestCase):
    def setUp(self):
        gs = C.GameState()
        gs.magic_count = 8
        for sid, cat in enumerate((0, 1, 1, 1, 2, 1, 1, 1)):
            gs.magic[sid] = A.Magic()
            gs.magic[sid].category = cat
        c = gs.commands[6] = C.Command()
        c.category_mask, c.menu_mode = 0b10, 0x2005     # 3 columns, castable-gated
        m = A.Member()
        learn(0x5c, m, (1, 3, 5))
        learn(0x2b4, m, (1,))
        gs.members[0] = m
        self.gs, self.m = gs, m

    def test_normal_needs_the_castable_bit(self):
        self.assertEqual(C.make_list_to_command(self.gs, self.m, 6, False, False), 3)
        self.assertEqual(self.gs.list, [1, 0, 0])

    def test_memorandom_lists_every_known_spell(self):
        self.assertEqual(C.make_list_to_command(self.gs, self.m, 6, False, True), 6)
        self.assertEqual(self.gs.list, [1, 0, 3, 5, 0, 0])
        self.gs.commands[6].menu_flags = 8              # no placeholders
        self.assertEqual(C.make_list_to_command(self.gs, self.m, 6, False, True), 3)
        self.assertEqual(self.gs.list, [1, 3, 5])

    def test_item_filters(self):
        gs = self.gs
        c = gs.commands[2] = C.Command()
        c.category_mask, c.menu_mode = 1, 0x103          # retail Item command
        for iid, typ, uf in ((10, 0, 0x4), (11, 3, 0x4), (12, 0, 0x0), (13, 0x18, 0x4)):
            gs.items[iid] = A.Item()
            gs.items[iid].type = typ
            gs.items[iid].put(0x20, uf, 'u16')
            gs.inventory[iid] = iid
            gs.counts[iid] = 1
        gs.counts[13] = 0
        self.assertEqual(C.make_list_to_command(gs, self.m, 2, False, False), 1)
        self.assertEqual(gs.list, [10])                  # equipment / no bit2 / none owned

    def test_spellblade_link(self):
        gs = C.GameState()
        gs.magic[137] = A.Magic()
        gs.magic[137].category = 12
        gs.magic_links = [(137, 25)]
        m = A.Member()
        self.assertFalse(C.is_magic_learn(gs, m, 137))
        learn(0x5c, m, (25,))
        self.assertTrue(C.is_magic_learn(gs, m, 137))
        gs.magic[137].category = 0                       # links only for categories 1..13
        self.assertFalse(C.is_magic_learn(gs, m, 137))


class TestMemory(unittest.TestCase):
    def test_clamp(self):
        gs = C.GameState()
        gs.memory = [10, 250, 255, 100, 10]
        C.set_memory(gs, 1, 10)
        C.set_memory(gs, 4, -5)
        self.assertEqual(gs.memory, [10, 255, 255, 100, 10])

    def test_confirm_memory_screen(self):
        gs = C.GameState()
        gs.memory = [10, 250, 255, 100, 10]
        gs.inventory[7] = 437
        gs.member_count = 2
        C.update_memory_param(gs, 7, [3, 30, 30, 0, 5], 2)
        self.assertEqual(gs.memory, [13, 255, 255, 100, 15])
        self.assertEqual(gs.hooks, [('GameClass::AddItem', 437, -2),
                                    ('GameClass::SetMemberEquipStatus', 0),
                                    ('GameClass::SetMemberEquipStatus', 1)])

    def test_event_op_7b(self):
        gs = C.GameState()
        gs.memory = [13, 10, 10, 10, 10]
        C.set_party_memory_param(gs, 0, 10, True)
        self.assertEqual(gs.memory[0], 10)
        C.set_party_memory_param(gs, 0, 7, False)
        self.assertEqual(gs.memory[0], 17)
        self.assertEqual(len(gs.hooks), 16)

    def test_memory_screen_press_rules(self):
        gs = C.GameState()
        gs.memory = [250, 10, 10, 10, 10]
        step = C.memory_edit_step(gs, [0] * 5, 0, 0, True, 10, 3)
        self.assertEqual(step, ([10, 0, 0, 0, 0], 1))           # may overshoot 255 by < 10
        self.assertIsNone(C.memory_edit_step(gs, step[0], 1, 0, True, 10, 3))
        self.assertIsNone(C.memory_edit_step(gs, [0] * 5, 0, 0, False, 10, 3))
        self.assertIsNone(C.memory_edit_step(gs, [0] * 5, 3, 1, True, 3, 3))   # none left


class TestRecollect(unittest.TestCase):
    def test_recollect_replaces_base_stats(self):
        from ffd.battle import derive as DV
        m = A.Member()
        for k, v in enumerate((50, 60, 70, 80, 90)):
            m.set32(0x1dc + 4 * k, v)

        def passive(mm):
            mm.set32(0x12c, 8)                        # Recollect (ability flags12c bit3)
        DV.member_equip_status(A.Battle(), m, {}, [120, 300, 10, 44, 255], 0, passive)
        self.assertEqual([m.i32(0x1dc + 4 * k) for k in range(5)], [120, 255, 10, 44, 255])


# ================================================================= vectors ===

class TestCommandVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VECTORS) as fh:
            cls.data = json.load(fh)

    def test_all_vectors_replay(self):
        bad = [(v['case'], V.replay_game(v)[1][:2]) for v in self.data['cases'] if not V.replay_game(v)[0]]
        self.assertEqual(bad, [])

    def test_coverage(self):
        names = {v['case'] for v in self.data['cases']}
        self.assertEqual(names, set(V._game_calls()))
        self.assertIn('so_sha256', self.data)


# ================================================================== retail ===

@unittest.skipUnless(BOOT, 'retail boot_data.dat not found (set FFD_BOOT)')
class TestRetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ffd.jobs import progression as P
        from ffd.items.parser import parse_items_android
        from ffd.abilities.parser import parse_magic_android
        with open(BOOT, 'rb') as fh:
            boot = fh.read()
        cls.boot = boot
        cls.defs = P.parse_ability_defs(boot)
        cls.cmds = P.parse_command_defs(boot)
        cls.jobs = P.parse_job_records(boot)
        gs = C.GameState()
        gs.ability_count = len(cls.defs)
        gs.abilities = {d.id: C.Ability.from_def(d) for d in cls.defs}
        gs.commands = {c.id: C.Command.from_def(c) for c in cls.cmds}
        mg = parse_magic_android(boot)
        gs.magic = {m['id']: A.Magic.from_body(m['body']) for m in mg}
        gs.magic_count = len(mg)
        gs.items = {r['id']: A.Item.from_body(r['body']) for r in parse_items_android(boot)}
        gs.magic_links = C.parse_magic_links(boot)
        cls.gs = gs

    def test_memorandom_is_command_34_only(self):
        self.assertEqual([c.id for c in self.cmds if c.flags24 >> 10 & 1], [34])
        self.assertEqual([d.id for d in self.defs if d.command == 34], [64])
        self.assertEqual([d.id for d in self.defs if d.flags12c >> 3 & 1], [65])   # Recollect

    def test_memorist(self):
        memorist = next(j for j in self.jobs if j.id == 13)
        self.assertEqual(memorist.innate[:2], (64, 65))
        self.assertEqual(sorted(e.ident for e in memorist.learn if e.kind == 1), [64, 65])
        self.assertEqual(memorist.base_slots, 0)

    def test_pool_with_everything_learned(self):
        m = A.Member()
        m.b[0x9c:0xac] = b'\xff' * 16
        self.gs.members[0] = m                       # the learned bits come from members[m+0x30]
        n = C.create_member_select_ability_list(self.gs, m, True)
        pool = self.gs.pool[:n]
        self.assertIn(64, pool)                      # Memorandom can roll itself
        self.assertEqual(len({self.defs[u].command for u in pool}), n)
        self.assertNotIn(0, [self.defs[u].command for u in pool])

    def test_spellblade_links(self):
        links = self.gs.magic_links
        self.assertEqual(len(links), 10)
        self.assertTrue(all(self.gs.magic[a].category == 12 for a, _b in links))
        self.assertTrue(all(self.gs.magic[b].category in (1, 2) for _a, b in links))

    def test_memory_items(self):
        pts = {iid: (self.gs.items[iid].use_category, self.gs.items[iid].get(0x38, 'i16'))
               for iid in range(437, 441)}
        self.assertEqual(pts, {437: (17, 3), 438: (17, 5), 439: (17, 10), 440: (17, 30)})


# ================================================================== oracle ===

def _oracle():
    try:
        import command_oracle
    except Exception:
        return None
    if not (SO and command_oracle.HAVE_DEPS):
        return None
    return command_oracle


@unittest.skipUnless(_oracle(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestArmOracle(unittest.TestCase):
    def test_differential(self):
        co = _oracle()
        o = co.CommandOracle(SO)
        r = random.Random(4321)
        bad = []
        for name, fn in co.CASES.items():
            for _ in range(40):
                ok, probs, _vec = fn(o, r)
                if not ok:
                    bad.append((name, probs[:2]))
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
