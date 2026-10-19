"""Tests for ffd.battle.menu: the battle command menu and target selection.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built worlds; expected values worked out by hand from
              docs/formats/battle_menu.md (not by running the model);
* vectors   — tests/fixtures/battle_menu_vectors.json: synthetic inputs and the outputs of
              the ORIGINAL ARM64 routines (tools/btlmenu_oracle.py);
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

from ffd.battle import menu as M  # noqa: E402
from ffd.battle import menu_vectors as MV  # noqa: E402
from ffd.menus import use as U  # noqa: E402

SO = os.environ.get('FFD_LIBJNIPROXY') or os.path.join(
    PROJECT, 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
VECTORS = os.path.join(HERE, 'fixtures', 'battle_menu_vectors.json')


def world(party=4, monsters=(5, 6, 7)):
    """Party slots 0..party-1 (side 0) and the given monster slots (side 1), all present with a
    sprite object; the menu actor is slot 0 (member 0), depth 0; lists / widgets wired."""
    w = M.World()
    w.party_count = party
    for s in list(range(party)) + list(monsters):
        a = M.actor_addr(s)
        w.w8(a + M.A_PRESENT, 1)
        w.w32(a + M.A_SLOT, s)
        w.w32(a + M.A_SIDE, 0 if s < 5 else 1)
        w.w32(a + M.A_ID, s if s < 5 else 40 + s)
        w.w64(a + M.A_MEMBER, M.member_addr(s % 8))
        w.w64(a + M.A_OBJ, M.OBJ_ADDR + M.OBJ_SIZE * s)
    w.set_b64(M.B_ACTOR, M.actor_addr(0))
    w.set_b64(M.B_LISTS, M.LIST_ADDR)
    w.set_b64(M.B_WIDGETS, M.WIDGET_ADDR)
    for i in range(M.LISTS):
        w.w64(M.list_addr(i), M.LIST_VT)
    return w


def place(w, slot, x, y, ow=0.0, oh=0.0):
    a = M.actor_addr(slot)
    w.w32(a + M.A_X, x)
    w.w32(a + M.A_Y, y)
    o = M.OBJ_ADDR + M.OBJ_SIZE * slot
    w.wf32(o + 0x64, ow)
    w.wf32(o + 0x68, oh)


# =============================================================== targets ===
class TestTargets(unittest.TestCase):
    def test_set_select_target_modes(self):
        w = world()
        for tid, mode0, want in ((-6, 0, 8), (-4, 0, 5), (-2, 11, 11), (-2, 1, 1), (2, 0, 0), (6, 4, 4)):
            w.set_b32(M.B_TGT_MODE0, mode0)
            w.set_b32(M.B_TGT_MODE, 99)
            self.assertEqual(M.set_select_target(w, tid), 1)
            self.assertEqual((w.b32(M.B_TGT_MODE), w.b32(M.B_TGT_ID)), (want, tid))
        self.assertEqual(w.b64(M.B_TGT_ACTOR), M.actor_addr(6))
        w.set_b32(M.B_TGT_MODE, 99)
        M.set_select_target(w, -3)                      # a button id: the mode stays
        self.assertEqual(w.b32(M.B_TGT_MODE), 99)

    def test_class_to_opening_mode(self):
        for flags, mode, entries in ((0x20, 9, [0]), (0x40, 8, [-6]), (0x80 | 8, 5, [-4]), (0x80, 0, []),
                                     (1, 0, [0, 1, 2, 3]), (3, 0, [0, 1, 2, 3, -2]), (2, 1, [-2]),
                                     (4, 4, [7, 6, 5]), (0xc, 4, [7, 6, 5, -4]), (8, 5, [-4]),
                                     (0x10, 11, [-2]), (0, 0, [])):
            w = world()
            for k, s in enumerate((5, 6, 7)):           # left edges 100 / 200 / 300 → 7 first
                place(w, s, 100 * (k + 1), 50)
            M.start_select_target(w, flags)
            la = M.list_ctrl(w, 3)
            got = [M.item_id(w, la, k) for k in range(w.i32(la + M.L_COUNT))]
            self.assertEqual((w.b32(M.B_TGT_MODE), got), (mode, entries), hex(flags))
            self.assertEqual((w.b8(M.B_TGT_ON), w.b32(M.B_TGT_SETTLE)), (1, 1))

    def test_monsters_rightmost_first(self):
        w = world(monsters=(5, 6, 7, 8))
        place(w, 5, 300, 10, 40.0)      # left 280
        place(w, 6, 100, 10, 40.0)      # left 80
        place(w, 7, 300, 90, 40.0)      # left 280, lower: bigger key
        place(w, 8, 250, 10, 0.0)       # left 250
        self.assertEqual(M.create_target_id_list(w, 4, 4 | 8), [7, 5, 8, 6, -4])
        w.w8(M.actor_addr(5) + M.A_STATUS, 0x80)       # KO: not listed
        self.assertEqual(M.create_target_id_list(w, 5, 4), [7, 8, 6])

    def test_one_or_all_toggle(self):
        w = world()
        M.start_select_target(w, 3)                     # allies: 0 1 2 3, then −2
        la = M.list_ctrl(w, 3)
        w.w32(la + M.L_SEL, 2)
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 1)
        M.change_target_one_or_all(w)
        self.assertEqual((w.i32(la + M.L_SEL), w.i32(la + M.L_ALT)), (4, 2))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 1)
        M.change_target_one_or_all(w)
        self.assertEqual(w.i32(la + M.L_SEL), 2)


class TestKeypadCursor(unittest.TestCase):
    def test_enemy_cursor_weights_the_cross_axis(self):
        w = world(monsters=(5, 6, 7))
        place(w, 5, 100, 100)
        place(w, 6, 100, 50)            # straight up: 0² + 50² = 2500
        place(w, 7, 130, 70)            # (30·2)² + 30² = 4500
        w.set_b64(M.B_TGT_ACTOR, M.actor_addr(5))
        self.assertEqual(M.move_enemy_target_cursor(w, 1), 1)
        self.assertEqual(w.b64(M.B_TGT_ACTOR), M.actor_addr(6))
        self.assertEqual(M.move_enemy_target_cursor(w, 1), 0)   # nothing above: no wrap

    def test_party_cursor_wraps(self):
        w = world(party=3, monsters=())
        for s, y in ((0, 10), (1, 20), (2, 30)):
            place(w, s, 0, y)
        w.set_b64(M.B_TGT_ACTOR, M.actor_addr(0))
        self.assertEqual(M.move_player_target_cursor(w, 1), 1)  # up from the top → the last
        self.assertEqual(w.b64(M.B_TGT_ACTOR), M.actor_addr(2))
        self.assertEqual(M.move_player_target_cursor(w, 2), 1)  # down from the bottom → the first
        self.assertEqual(w.b64(M.B_TGT_ACTOR), M.actor_addr(0))


# ================================================================== lists ===
def menu_world(entries, cols):
    w = world()
    cid = 1
    w.commands = bytearray(U.CMD_SIZE * 4)
    struct.pack_into('<H', w.commands, U.CMD_SIZE * cid + M.C_MODE, 4 if cols == 3 else 0)
    w.set_b32(M.B_CMD, cid)
    struct.pack_into('<i', w.gc, M.G_MKLIST_N, len(entries))
    for k, v in enumerate(entries + [0, 0, 0]):
        struct.pack_into('<i', w.gc, M.G_MKLIST + 4 * k, v)
    return w


class TestLists(unittest.TestCase):
    def test_count_rounding(self):
        for entries, cols, want in (([1, 2, 3, 4, 5], 3, 9), ([1] * 8, 3, 12), ([1] * 5, 2, 6),
                                    ([1] * 6, 3, 6), ([1], 2, 2)):
            w = menu_world(entries, cols)
            M.start_battle_menu_skill(w, 1, 1)
            self.assertEqual(w.b32(M.B_LIST_N), want, (entries, cols))

    def test_empty_rows_are_dropped(self):
        w = menu_world([1, 0, 0, 0, 0, 0, 5], 3)
        M.start_battle_menu_skill(w, 1, 1)
        self.assertEqual([w.b32(M.B_LIST + 4 * k) for k in range(5)], [1, 0, 0, 5, -1])
        self.assertEqual(w.b32(M.B_LIST_N), 6)


# =================================================================== menu ===
class TestMenu(unittest.TestCase):
    def test_end_menu_remembers_the_turn(self):
        w = world()
        struct.pack_into('<i', w.gc, M.G_CURSOR_MEMORY, 1)
        w.set_b32(M.B_PHASE, 2)
        w.set_b8(M.B_MENU_ON, 1)
        w.set_b32(M.B_CMD, 7)
        a = w.menu_actor()
        w.w32(a + M.A_DEPTH, 1)
        w.w32(a + M.A_KIND, 1)
        w.w32(a + M.A_PICK, 33)
        w.w32(a + M.A_TMODE, 4)
        w.w64(a + M.A_TPTR, M.actor_addr(6))
        w.w32(a + M.A_TID, 6)
        M.end_battle_menu(w, 1)
        m = M.member_addr(0)
        self.assertEqual((w.i16(m + M.M_LAST_CMD), w.i32(m + M.M_LAST_KIND), w.i32(m + M.M_LAST_N)), (7, 1, 1))
        self.assertEqual((w.i16(m + M.M_LAST_PICK), w.i16(m + M.M_LAST_MODE), w.i16(m + M.M_LAST_SLOT),
                          w.i16(m + M.M_LAST_ID)), (33, 4, 6, 6))
        self.assertEqual(w.i16(m + M.M_LAST_PICK + 2), -1)       # the unused depth: −1
        self.assertEqual((w.menu_actor(), w.b32(M.B_CMD), w.b8(M.B_MENU_ON)), (0, -1, 0))
        self.assertEqual(w.hooks[0], ('SetCommand', 0, 7))

    def test_reset_menu_select_param_is_inverted(self):
        w = world()
        before = bytes(w.bc)
        M.reset_menu_select_param(w)
        self.assertEqual(bytes(w.bc), before)
        w.set_b64(M.B_ACTOR, 0)
        with self.assertRaises(MemoryError):
            M.reset_menu_select_param(w)

    def test_back_from_items_clears_the_play_kind(self):
        for item, kind in ((True, 0), (False, 3)):
            w = world()
            w.w32(w.menu_actor() + M.A_KIND, 3)
            w.inp.trigger = M.K_BACK
            (M.battle_menu_item if item else M.battle_menu_skill)(w)
            self.assertEqual((w.b32(M.B_STATE), w.i32(w.menu_actor() + M.A_KIND)), (1, kind))

    def test_menu_queue_reset_keeps_order(self):
        w = world()
        for i, s in enumerate((2, 1, 3)):
            w.set_b64(M.B_MQ + 8 * i, M.actor_addr(s))
        w.set_b32(M.B_MQ_TAIL, 3)
        M.reset_menu_queue(w, M.actor_addr(1))
        cells = [w.b64(M.B_MQ + 8 * i) for i in range(5)]
        self.assertEqual(cells, [0, 0, 0, M.actor_addr(2), M.actor_addr(3)])
        self.assertEqual((w.b32(M.B_MQ_HEAD), w.b32(M.B_MQ_TAIL)), (3, 5))

    def test_confirm_records_twice_for_bit5(self):
        w = world()
        w.commands = bytearray(U.CMD_SIZE * 4)
        struct.pack_into('<H', w.commands, U.CMD_SIZE * 2 + M.C_FLAGS, 0x20)
        w.set_b32(M.B_PHASE, 2)
        w.set_b8(M.B_MENU_ON, 1)
        w.set_b32(M.B_CMD, 2)
        w.set_b8(M.B_CMD_ON + 2, 1)
        w.set_b32(M.B_STATE, 2)
        w.set_b8(M.B_TGT_ON, 1)
        a = w.menu_actor()
        w.w32(a + M.A_RESULT, 0x80000)
        w.set_b32(M.B_TGT_MODE, 4)
        w.set_b64(M.B_TGT_ACTOR, M.actor_addr(5))
        w.set_b32(M.B_TGT_ID, 5)
        w.inp.sub_ret = 1
        M.battle_menu_exec(w)
        self.assertEqual(w.i32(a + M.A_DEPTH), 2)
        self.assertEqual([w.i32(a + M.A_TMODE + 4 * k) for k in range(2)], [4, 4])
        self.assertEqual(w.hooks[-1], ('EndBattleMenu', 1))


# ================================================================ vectors ===
@unittest.skipUnless(os.path.isfile(VECTORS), 'fixture not built')
class TestVectors(unittest.TestCase):
    def test_all_vectors_replay(self):
        d = json.load(open(VECTORS))
        self.assertEqual(d['schema'], MV.SCHEMA)
        bad = []
        for i, v in enumerate(d['cases']):
            ok, probs = MV.replay(v)
            if not ok:
                bad.append((i, v['case'], probs[:2]))
        self.assertEqual(bad, [])
        self.assertGreaterEqual(len(d['cases']), 300)
        self.assertEqual({v['case'] for v in d['cases']}, set(MV.CALLS))

    def test_engine_projection(self):
        d = json.load(open(VECTORS))
        seen = set()
        for v in d['cases']:
            if v['case'] in seen:
                continue
            seen.add(v['case'])
            rec = MV.project_vector(v)
            self.assertEqual(rec['ret'], v['expect']['ret'])
            for st in (rec['before'], rec['after']):
                self.assertEqual((len(st['actors']), len(st['lists']), len(st['members'])), (13, 6, 8))
            json.dumps(rec)
        self.assertEqual(seen, set(MV.CALLS))


def _oracle():
    try:
        import btlmenu_oracle as bo
    except Exception as e:                              # pragma: no cover
        raise unittest.SkipTest(f'oracle unavailable: {e}')
    if not bo.HAVE_DEPS or not os.path.isfile(SO):
        raise unittest.SkipTest('needs unicorn + pyelftools + libjniproxy.so')
    return bo


class TestArmOracle(unittest.TestCase):
    def test_differential(self):
        bo = _oracle()
        o = bo.BtlMenuOracle(SO)
        bo._stack_arg_patch(o)
        r = random.Random(2468)
        bad = []
        for name, fn in bo.CASES.items():
            for _ in range(3):
                ok, probs, _v = fn(o, r)
                if not ok:
                    bad.append((name, probs[:2]))
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
