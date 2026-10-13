"""The Ability, Job and Formation screens — reference models of the original Android routines,
checked byte-for-byte by ``tools/ability_oracle.py``.

The model works on the field-use model's GameClass image (:class:`ffd.menus.use.UseWorld`:
members at 0x1a180 + i·0x4c4, items, the bag, the party table, the MenuClass at 0x34460, the
job / ability / magic / command tables) plus the boot §8 level table that
:class:`AbilityWorld` adds (``*(GC+0x213f8)``: EXP thresholds, base HP / MP / stat per level).

Routines (``GameClass::`` unless noted; spec ``docs/formats/ability_job.md``):

* The ability cells (member +0x302 count, +0x304 cells; an ability taking *n* cells (+0x10)
  holds its id in the first and −1 … −(n−1) in the rest): :func:`set_member_slot_ability`,
  :func:`add_member_slot_ability`, :func:`release_member_slot_ability`,
  :func:`is_set_member_slot_ability`, :func:`is_set_member_slot_ability_to_upper`.
* :func:`init_member_ability_slot` (the job's innate list, learned upgrades),
  :func:`create_member_select_ability_list`, :func:`sort_member_select_ability_list`,
  :func:`make_list_ability_set_check` / :func:`is_ability_set_check`.
* :func:`set_job_status` — level from EXP, the cell count, HP / MP / the five stats from the
  level table, the job's growth and the job level, the abilities and spells the job levels
  teach; :func:`change_job` (the equipment goes back to the bag first).
* ``MenuClass::`` :func:`create_select_ability_list`, :func:`ability_func` (the Ability
  screen), :func:`create_job_list`, :func:`get_member_job_lv_max`, :func:`job_func` (the Job
  screen: job change with its before / after preview, raising a job's level cap),
  :func:`formation_func` (rows and order), and the screen openers (``InitMenuMode`` 1 / 2 / 7).
"""

from __future__ import annotations

import struct
from typing import List, Optional

from ..battle.cint import cdiv, s32
from . import equip as E
from . import use as U
from .equip import (ABIL_SIZE, JOB_SIZE, MEMBER_BASE, MEMBER_SIZE, MENU, _i32, _s16, _u16, _u32,
                    _w16, _w32)

# --------------------------------------------------------------- layout ---
LEVEL_PTR = 0x213f8                         # *(GC+0x213f8): boot §8, 9 bytes per level
LEVEL_ROWS = 0x63                           # rows the model's table holds (levels 0..98)
JOB_COUNT = 0x4ddc8                         # number of jobs (int)
LEARNED_JOBS = 0x21524                      # 3 bytes: bit = job id (0..19)
SEL_LIST_N, SEL_LIST = 0x21528, 0x2152c     # CreateMemberSelectAbilityList: count, ids (int)
SET_CHECK = 0x1856c                         # MakeList_AbilitySetCheck: 0x50 bytes of bits (id − 1)
SORT_KEYS = 0x185c0                         # SortMemberSelectAbilityList's keys (i64 per entry)

# member fields
M_JOB, M_SIDE, M_EXP = 0x34, 0x32, 0x38
M_BONUS_HP, M_BONUS_MP, M_BONUS_HP2, M_BONUS_MP2, M_BONUS_STAT = 0x3c, 0x3e, 0x40, 0x42, 0x44
M_EQUIP = 0x4e
M_JOB_ON, M_JOB_PTS, M_JOB_LV, M_JOB_CAP = 0xbc, 0xc0, 0xc4, 0xd8   # +0xc4 / +0xd8: s8 per job
M_LEVEL, M_HP, M_MP = 0x114, 0x118, 0x11c
M_FLAGS = 0x12c
M_ROW = 0x134                               # 0 front, 1 back
M_BASE, M_STATS = 0x1b8, 0x1d4              # 7 ints each: HP, MP, STR, SPD, VIT, INT, MND
M_MAXHP, M_MAXMP = 0x1f0, 0x1f4
M_INNATE_N, M_INNATE = 0x2f4, 0x2f6         # s16 count, 6 × s16
M_SLOTS, M_CELLS = 0x302, 0x304             # s16 count, 6 × s16 cells

# job record fields (0x98 per job, *(GC+0x4ddd0))
J_SIDE, J_GROWTH, J_SLOTS, J_INNATE = 0x10, 0x1d, 0x24, 0x25
J_LEARN_KIND, J_LEARN_ID = 0x54, 0x68       # 20 × u8 kind (1 ability, 2 spell, 3 special), 20 × s16 id
J_ORDER, J_AP = 0x90, 0x91                  # menu order; bit 0: has job levels
LEARN_ABILITY, LEARN_SPELL, LEARN_SPECIAL = 1, 2, 3

# ability fields
A_COST, A_CATEGORY, A_PRIORITY, A_CMD, A_FLAGS, A_SORT, A_SORT_FLAGS = 0x10, 0x14, 0x15, 0x16, 0x24, 0x29, 0x2a

# MenuClass (GameClass + 0x34460)
MN_MODE, MN_ITEMCTRL = 0x14, 0x20
MN_JOB_MODE, MN_CUR, MN_CUR2, MN_FLAG30 = 0x24, 0x28, 0x2c, 0x30
MN_PARTY, MN_NEXT, MN_STATE, MN_FOLLOW = 0x38, 0x3c, 0x40, 0x44
MN_JOB_INDEX = 0x74                         # the member's job in the job list
MN_ABIL_SORT = 0x2d0
MN_NOW, MN_AFTER = 0x308, 0x33c             # the job preview: 7 stats before / after
MN_JOBS, MN_JOBS_N, MN_JOBS_FLAG = 0x370, 0x3c0, 0x3c4
MN_ABIL_SNAPSHOT, MN_CELLS = 0x3d0, 0x3d4   # equip ability when opened; the cells as ints
MN_KEEP = 0x694                             # keep_jobStatus: 5 equipment, 6 cells, HP, MP (ints)
MN_LV_MAX = 0x6c8
MN_MODEL_ID, MN_JOB_MODEL_ID = 0x808, 0x828
MN_FORM_FIRST, MN_FORM_SUB = 0x5f0, 0xc
MN_TAP, MN_TAP2 = 0xba8, 0xbac
MN_SWIPE, MN_SWIPE_DIR = 0xbd0, 0xbd8
MN_SCROLL, MN_ROWS, MN_ROW_H, MN_VIEW_H = 0xbe4, 0xbe8, 0xbf4, 0xbf8
MENU_FLAGS = 0x4deb0                        # bit 0: abilities after a job change; bit 1: then Optimal

# menu modes (+0x14)
MODE_ROOT, MODE_JOB, MODE_ABILITY, MODE_EQUIP = 0, 1, 2, 5
# keys / taps
K_OK, K_CANCEL, K_SORT, K_ANY = E.K_OK, E.K_CANCEL, E.K_SORT, E.K_ANY
K_UP, K_DOWN, K_PREV, K_NEXT = E.K_UP, E.K_DOWN, E.K_PREV, E.K_NEXT
K_LEFT, K_RIGHT, K_LR = 0x10010, 0x40040, 0x50050
B_BACK, B_SORT = 0x186, 0x18a
B_JOB_OK, B_JOB_LV = 0x189, 0x188           # the job preview's OK / level-cap toggle
B_JOB_MODE = 0x45                           # + 0 / 1: Change job / Raise a job's level cap
B_CELL, B_ROW = 10000, 20000
SE_OK, SE_JOB, SE_BUZZER = 1, 2, 3
MSG_BAG_FULL, MSG_JOB_CHANGED, MSG_CAP_UP = 0x190, 0x158, 0x6e
MSG_ALL_MASTER = (0x1e2, 0x1e3)
DIALOG_YES, DIALOG_NO, DIALOG_CANCEL = 100, 0x65, 0x67
CELLS = 6
JOB_LV_MAX = 20


def _s8(b, o): return struct.unpack_from('<b', b, o)[0]


class AbilityWorld(U.UseWorld):
    """The field-use world + the level table (``*(GC+0x213f8)``)."""

    def __init__(self, gc=None, jobs=None, abilities=None, passive=None, magic=None,
                 commands=None, cmd_list=None, cmd_on=None, links=b'\0\0', rand=None,
                 save_enabled=0, teleport_enabled=0, dialog_result=0, levels=None):
        super().__init__(gc, jobs, abilities, passive, magic, commands, cmd_list, cmd_on, links,
                         rand, save_enabled, teleport_enabled, dialog_result)
        self.levels = bytearray(levels) if levels is not None else bytearray(0x10 + 9 * LEVEL_ROWS)

    # -------------------------------------------------------- tables ---
    def job8(self, job: int, off: int) -> int:
        return self.jobs[JOB_SIZE * job + off]

    def job16(self, job: int, off: int) -> int:
        return _s16(self.jobs, JOB_SIZE * job + off)

    def ab8(self, aid: int, off: int) -> int:
        return self.abilities[ABIL_SIZE * aid + off]

    def ab_s8(self, aid: int, off: int) -> int:
        return _s8(self.abilities, ABIL_SIZE * aid + off)

    def n_abilities(self) -> int:
        return _i32(self.gc, U.ABIL_COUNT)

    # ------------------------------------------------------- members ---
    def cell(self, mo: int, k: int) -> int:
        return _s16(self.gc, mo + M_CELLS + 2 * k)

    def set_cell(self, mo: int, k: int, v: int) -> None:
        _w16(self.gc, mo + M_CELLS + 2 * k, v)

    def slots(self, mo: int) -> int:
        return _s16(self.gc, mo + M_SLOTS)

    def innate_n(self, mo: int) -> int:
        return _s16(self.gc, mo + M_INNATE_N)

    def learned_ability(self, mo: int, aid: int) -> bool:
        """The bag's learned abilities (+0x214f4 + bag·0x10) or the member's (+0x9c)."""
        bit = 1 << (aid & 7)
        return bool(self.gc[U.BAG_ABIL + 0x10 * self.bag() + (aid >> 3)] & bit
                    or self.gc[mo + U.M_ABIL_BITS + (aid >> 3)] & bit)

    def member_pos_data(self, pos: int) -> int:
        """GameClass::GetPartyMemberData(pos) — the original dereferences NULL for an empty
        position; the model refuses."""
        mo = self.party_member_data(pos)
        if mo is None:
            raise ValueError(f'empty party position {pos} (the original dereferences NULL)')
        return mo


# ============================================================== cells ===

def _clear_cell_run(w: AbilityWorld, mo: int, k: int) -> None:
    """The ability whose run covers cell *k* is removed: its head (k + the negative offset a
    continuation cell holds) and the continuation cells after it become 0."""
    v = w.cell(mo, k)
    if v == 0:
        return
    head = k + (v if v < 0 else 0)
    w.set_cell(mo, head, 0)
    i = head + 1
    while i < w.slots(mo):
        if w.cell(mo, i) >= 0:
            break
        w.set_cell(mo, i, 0)
        i += 1


def _put(w: AbilityWorld, mo: int, k: int, aid: int, cost: int) -> None:
    """Cells k .. k+cost−1 cleared run by run, then the id in k and −1 … −(cost−1) after it."""
    for i in range(cost):
        _clear_cell_run(w, mo, k + i)
    w.set_cell(mo, k, aid)
    for i in range(1, cost):
        w.set_cell(mo, k + i, -i)


def set_member_slot_ability(w: AbilityWorld, mo: int, cell: int, aid: int) -> int:
    """GameClass::SetMemberSlotAbility(member, cell, ability) fx:152774 → 1 set, 0 refused.

    Refused for a negative cell, an id < 1, or when the ability's cells (+0x10) do not fit
    in the member's count (+0x302).  A 0-cell ability is written into the cell as it is (no
    clearing); otherwise every ability overlapping cells cell … cell+cost−1 is removed and the
    run written."""
    cell, aid = s32(cell), s32(aid)
    if cell < 0 or aid < 1:
        return 0
    cost = w.ab8(aid, A_COST)
    if w.slots(mo) < cost + cell:
        return 0
    if cost == 0:
        w.set_cell(mo, cell, aid)
        return 1
    _put(w, mo, cell, aid, cost)
    return 1


def add_member_slot_ability(w: AbilityWorld, mo: int, aid: int) -> int:
    """GameClass::AddMemberSlotAbility(member, ability) fx:157033 → the ability into the first
    empty cell with room for its run (``ReadStartData``).  The return is the original's loop
    flag: 0 when the count is < 1 or no cell qualified, else 1 (also when the id is < 1 or
    the run would not fit — nothing written then)."""
    aid = s32(aid)
    n = w.slots(mo)
    if n < 1:
        return 0
    cost = w.ab8(aid, A_COST)
    k = 0
    while w.cell(mo, k) != 0 or n < k + cost:
        k += 1
        if k == n:
            return 0
    ret = 1 if k < n else 0
    if aid < 1:
        return ret
    if cost + k != n and n <= cost + k:
        return ret
    if cost == 0:
        w.set_cell(mo, k, aid)
        return ret
    _put(w, mo, k, aid, cost)
    return ret


def release_member_slot_ability(w: AbilityWorld, mo: int, cell: int) -> int:
    """GameClass::ReleaseMemberSlotAbility(member, cell) fx:156959 → 1: the run covering the
    cell is removed (an empty cell: cell itself set 0, the continuation cells after it too)."""
    v = w.cell(mo, cell)
    head = cell + (v if v < 0 else 0)
    w.set_cell(mo, head, 0)
    i = head + 1
    while i < w.slots(mo):
        if w.cell(mo, i) >= 0:
            break
        w.set_cell(mo, i, 0)
        i += 1
    return 1


def is_set_member_slot_ability(w: AbilityWorld, mo: int, cell: int, aid: int) -> bool:
    """GameClass::IsSetMemberSlotAbility fx:156702 — the run fits: cell + cost ≤ count."""
    return w.ab8(aid, A_COST) + cell <= w.slots(mo)


def is_set_member_slot_ability_to_upper(w: AbilityWorld, mo: int, cell: int, aid: int) -> int:
    """GameClass::IsSetMemberSlotAbilityToUpper(member, cell, ability) fx:156714 → the cell to
    set the ability at instead (-1 none).  The ability at *cell* is removed first; then for
    u = 0 … cost−1 the start ``max(0, min(count−1−u, cell−u))`` is tried: the first whose
    run fits and whose cost cells are all empty is the answer.  Either way the removed
    ability (when positive, *cell* ≥ 0 and its own run fits there) is put back at *cell*."""
    old = w.cell(mo, cell)
    if old != 0:
        _clear_cell_run(w, mo, cell)
    cost = w.ab8(aid, A_COST)
    hit = -1
    if cost != 0:
        for u in range(cost):
            n = w.slots(mo)
            start = max(0, min(s32(n - 1 - u), s32(cell - u)))
            c = w.ab8(aid, A_COST)
            if start + c <= n and all(w.cell(mo, start + i) == 0 for i in range(c)):
                hit = start
                break
    if old != 0 and cell >= 0 and old >= 1:
        c2 = w.ab8(old, A_COST)
        if c2 + cell <= w.slots(mo):
            if c2 == 0:
                w.set_cell(mo, cell, old)
            else:
                _put(w, mo, cell, old, c2)
    return hit


# ============================================================ the lists ===

def init_member_ability_slot(w: AbilityWorld, mo: int, reset: bool) -> None:
    """GameClass::InitMemberAbilitySlot(member, reset) fx:155295: the innate list (+0x2f4 count,
    +0x2f6 ids) = the job's non-zero bytes +0x25..+0x2a; with *reset* the six cells are
    cleared.  Then each learned ability (ids below 0x80 and the ability count; the bag's or
    the member's) flagged +0x24 bit 2 replaces every innate entry of its category (+0x14)
    with a lower priority (+0x15)."""
    gc = w.gc
    gc[mo + M_INNATE_N:mo + M_INNATE_N + 14] = bytes(14)
    if reset:
        gc[mo + M_CELLS:mo + M_CELLS + 12] = bytes(12)
    job = gc[mo + M_JOB]
    n = 0
    for off in range(J_INNATE, J_INNATE + 6):
        b = w.job8(job, off)
        if b:
            _w16(gc, mo + M_INNATE + 2 * n, b)
            n += 1
    _w16(gc, mo + M_INNATE_N, n)
    for u in range(max(0, w.n_abilities())):
        if u >= 0x80:
            continue
        if not w.learned_ability(mo, u) or not (w.ab8(u, A_FLAGS) >> 2) & 1 or n <= 0:
            continue
        cat = w.ab_s8(u, A_CATEGORY)
        for i in range(n):
            a = _s16(gc, mo + M_INNATE + 2 * i)
            if cat == w.ab_s8(a, A_CATEGORY) and w.ab8(a, A_PRIORITY) < w.ab8(u, A_PRIORITY):
                _w16(gc, mo + M_INNATE + 2 * i, u)


def create_member_select_ability_list(w: AbilityWorld, mo: int, commands_only: bool) -> int:
    """GameClass::CreateMemberSelectAbilityList(member, commands_only) fx:156054 → the list at
    GameClass+0x2152c (count +0x21528; 0x204 bytes cleared): learned abilities 3 … 0x7f (and
    below the ability count) not flagged +0x24 bits 2–3; one with a category (+0x14) replaces
    an entry of the same category and a lower priority (or itself); with *commands_only*
    only abilities with a command (+0x16) are appended."""
    gc = w.gc
    gc[SEL_LIST_N:SEL_LIST_N + 0x204] = bytes(0x204)
    chara = _s8(gc, mo + U.M_INDEX)
    owner = MEMBER_BASE + chara * MEMBER_SIZE
    n = 0
    u = 3
    while u < w.n_abilities():
        if u < 0x80 and w.learned_ability(owner, u) and not w.ab8(u, A_FLAGS) & 0xc:
            cat = w.ab_s8(u, A_CATEGORY)
            replaced = False
            if cat != 0 and n > 0:
                for i in range(n):
                    v = _i32(gc, SEL_LIST + 4 * i)
                    if u == v or (cat == w.ab_s8(v, A_CATEGORY) and w.ab8(v, A_PRIORITY) < w.ab8(u, A_PRIORITY)):
                        _w32(gc, SEL_LIST + 4 * i, u)
                        replaced = True
                        break
            if not replaced and (not commands_only or w.ab8(u, A_CMD) != 0):
                _w32(gc, SEL_LIST + 4 * n, u)
                n = _i32(gc, SEL_LIST_N) + 1
                _w32(gc, SEL_LIST_N, n)
        u += 1
    return n


def sort_member_select_ability_list(w: AbilityWorld, mo: int, mode: int) -> None:
    """GameClass::SortMemberSelectAbilityList(member, mode) fx:156144: a key per entry (i64 at
    GameClass+0x185c0) then the original ``QuickSort`` of the list.  Key = id + 1, | (cost
    + 1) << 28 for mode > 1, | (+0x29 + 1) << 16 | (+0x2a bit 0 ? 1 : 2) << 24 for mode ≠ 0;
    for mode 2 (unsigned mode − 1 > 1: modes 0 and ≥ 3) also | (k + 21·j + 1) << 16 where job
    j / innate entry k is the first (job 0..19, entries 0..19 of the job's learn table, kind 1)
    teaching the ability or one of its category (k = 0x14 + … see spec)."""
    gc = w.gc
    n = _i32(gc, SEL_LIST_N)
    mode &= 0xFFFFFFFF
    keys: List[int] = []
    for i in range(max(0, n)):
        aid = _i32(gc, SEL_LIST + 4 * i)
        key = 0
        if mode > 1:
            key = s32((w.ab8(aid, A_COST) * 0x10000000 + 0x10000000) & 0xFFFFFFFF)
        if mode != 0:
            hi = 0x1000000 if w.ab8(aid, A_SORT_FLAGS) & 1 else 0x2000000
            key = s32(((w.ab8(aid, A_SORT) * 0x10000 + 0x10000) | (key & 0xFFFFFFFF) | hi) & 0xFFFFFFFF)
        key = s32(((key & 0xFFFFFFFF) | ((aid + 1) & 0xFFFFFFFF)) & 0xFFFFFFFF)
        if ((mode - 1) & 0xFFFFFFFF) > 1:
            jj, kk = 0, 0
            found = False
            for j in range(20):
                for idx in range(20):
                    kind = w.job8(j, J_LEARN_KIND + idx)
                    if kind != 1:
                        continue
                    lid = w.job16(j, J_LEARN_ID + 2 * idx)
                    cat = w.ab_s8(lid, A_CATEGORY)
                    if (cat == 0 and aid == lid) or (cat != 0 and cat == w.ab_s8(aid, A_CATEGORY)):
                        jj, kk, found = j, idx, True
                        break
                if found:
                    break
            key = s32((((kk + jj * 0x15) * 0x10000 + 0x10000) | (key & 0xFFFFFFFF)) & 0xFFFFFFFF)
        keys.append(key)
        struct.pack_into('<q', gc, SORT_KEYS + 8 * i, key)
    vals = [_i32(gc, SEL_LIST + 4 * i) for i in range(max(0, n))]
    if n > 0:
        U.quick_sort(keys, vals, 0, n - 1)
        for i in range(n):
            _w32(gc, SEL_LIST + 4 * i, vals[i])
            struct.pack_into('<q', gc, SORT_KEYS + 8 * i, keys[i])


def _covered(w: AbilityWorld, aid: int, other: int) -> bool:
    """*other* (set / innate, > 0) is *aid* or an ability of *aid*'s category (≠ 0) with a
    higher priority."""
    if other <= 0:
        return False
    if aid == other:
        return True
    cat = w.ab_s8(aid, A_CATEGORY)
    return cat != 0 and cat == w.ab_s8(other, A_CATEGORY) and w.ab8(aid, A_PRIORITY) < w.ab8(other, A_PRIORITY)


def make_list_ability_set_check(w: AbilityWorld, mo: int) -> None:
    """GameClass::MakeList_AbilitySetCheck(member) fx:153656: 0x50 bytes of bits at
    GameClass+0x1856c (bit id − 1) for each listed ability (> 0) the member already has: in
    the innate list or a cell, itself or a stronger one of its category."""
    gc = w.gc
    gc[SET_CHECK:SET_CHECK + 0x50] = bytes(0x50)
    n = _i32(gc, SEL_LIST_N)
    for i in range(max(0, n)):
        aid = _i32(gc, SEL_LIST + 4 * i)
        if aid <= 0:
            continue
        hit = any(_covered(w, aid, _s16(gc, mo + M_INNATE + 2 * k)) for k in range(max(0, w.innate_n(mo))))
        if not hit:
            hit = any(_covered(w, aid, w.cell(mo, k)) for k in range(max(0, w.slots(mo))))
        if hit:
            b = aid - 1
            o = SET_CHECK + 4 * (b >> 5)
            _w32(gc, o, _u32(gc, o) | (1 << (b & 31)))


def is_ability_set_check(w: AbilityWorld, aid: int) -> int:
    """GameClass::IsAbilitySetCheck(id) fx:153767 — bit id − 1 of +0x1856c (C division)."""
    b = s32(aid - 1)
    word = (b if b >= 0 else s32(aid + 0x1e)) >> 5
    return (_u32(w.gc, SET_CHECK + 4 * word) >> (b & 31)) & 1


# ============================================================== jobs ===

def is_learn_job(w: AbilityWorld, job: int) -> int:
    """GameClass::IsLearnJob(job) fx:155391 — bit *job* of GameClass+0x21524 (jobs 0..19)."""
    job &= 0xFFFFFFFF
    if job > 0x13:
        return 0
    return (w.gc[LEARNED_JOBS + (job >> 3)] >> (job & 7)) & 1


def is_job_all_master(w: AbilityWorld, mo: int) -> int:
    """GameClass::IsJobAllMaster(member) fx:155202 → 1 when the member has job levels
    (+0xbc bit 0) and no job (below the job count) with levels (+0x91 bit 0) open to the
    member's side (+0x10 & member +0x32) is below level 20."""
    gc = w.gc
    if not gc[mo + M_JOB_ON] & 1:
        return 0
    for j in range(max(0, _i32(gc, JOB_COUNT))):
        if w.job8(j, J_AP) & 1 and w.job8(j, J_SIDE) & gc[mo + M_SIDE] and _s8(gc, mo + M_JOB_LV + j) < JOB_LV_MAX:
            return 0
    return 1


def _level_of(w: AbilityWorld, exp: int) -> int:
    lv = 0
    while lv < 0x62:
        o = 0x10 + 9 * lv
        thr = s32(int.from_bytes(w.levels[o:o + 4], 'big'))
        if exp < thr:
            break
        lv += 1
    return lv


def set_job_status(w: AbilityWorld, mo: int, init: bool) -> None:
    """GameClass::SetJobStatus(member, init) fx:152570.

    * Level (+0x114) = the number of level-table thresholds (BE u32 at +0x10 + 9·k, k < 98)
      the EXP (+0x38) has reached.
    * Cells (+0x302) = the job's +0x24, + 2 for job 1 (Freelancer) once its level (+0xc5) is
      20 or more, + 1 for each of the first *job level* learn entries of kind 3 with id 1
      while below 6 (job level = member +0xc4 + job when the job has levels, +0x91 bit 0,
      else 0).  With *init*: :func:`init_member_ability_slot` (cells cleared).
    * From the level row (9 bytes at 9·level): HP = max(1, ((s8 +2) << 16 | +3 << 8) · growth
      +0x1d / 100), MP likewise from +4 / +5 and growth +0x1e, the five stats max(1, +6 · 256
      · growth / 100) (+0x1f … +0x23) — kept ×256 in +0x1b8.. (the base) and +0x1d4..; the
      base adds the stat-up bonuses (HP +0x3c + +0x40, MP +0x3e + +0x42, stats +0x44..+0x4c,
      ×256); the final adds those and job level % of itself.  Both are then >> 8 and clamped
      to 1 … 9999 (HP), 999 (MP), 255 (stats).
    * With *init*, for each learned job (GameClass+0x21524) with levels and a job level > 0:
      its first *job level* learn entries teach — kind 2 a spell (< 256, unless already
      known: ``IsMagicLearn``) into member +0x5c, kind 1 an ability (< 128, unless the bag or
      the member knows it) into member +0x9c, followed by ``InitMemberAbilitySlot(member,
      false)`` and ``SetJobStatus(member, false)``.
    * Last, ``SetMemberEquipStatus``."""
    gc = w.gc
    lv = _level_of(w, _i32(gc, mo + M_EXP))
    gc[mo + M_LEVEL] = lv & 0xFF
    job = gc[mo + M_JOB]
    jl = _s8(gc, mo + M_JOB_LV + job) if w.job8(job, J_AP) & 1 else 0
    slots = w.job8(job, J_SLOTS)
    _w16(gc, mo + M_SLOTS, slots)
    if job == 1 and _s8(gc, mo + M_JOB_LV + 1) > 0x13:
        slots += 2
        _w16(gc, mo + M_SLOTS, slots)
    for k in range(max(0, jl)):
        if (w.job8(job, J_LEARN_KIND + k) == LEARN_SPECIAL and w.job16(job, J_LEARN_ID + 2 * k) == 1
                and s32(slots << 16) >> 16 < 6):
            slots += 1
            _w16(gc, mo + M_SLOTS, slots)
    if init:
        init_member_ability_slot(w, mo, True)
    row = 9 * lv
    L = w.levels
    hp = max(1, cdiv(s32(((struct.unpack_from('<b', L, row + 2)[0] << 16) | (L[row + 3] << 8))
                         * w.job8(job, J_GROWTH)), 100))
    mp = max(1, cdiv(s32(((struct.unpack_from('<b', L, row + 4)[0] << 16) | (L[row + 5] << 8))
                         * w.job8(job, J_GROWTH + 1)), 100))
    st = L[row + 6] * 0x100
    stats = [max(1, cdiv(s32(st * w.job8(job, J_GROWTH + 2 + k)), 100)) for k in range(5)]
    hpb = (_s16(gc, mo + M_BONUS_HP) + _s16(gc, mo + M_BONUS_HP2)) * 0x100
    mpb = (_s16(gc, mo + M_BONUS_MP) + _s16(gc, mo + M_BONUS_MP2)) * 0x100
    sb = [_s16(gc, mo + M_BONUS_STAT + 2 * k) * 0x100 for k in range(5)]
    base = [s32(hp + hpb), s32(mp + mpb)] + [s32(stats[k] + sb[k]) for k in range(5)]
    final = [s32(hpb + hp + cdiv(s32(hp * jl), 100)), s32(mpb + mp + cdiv(s32(mp * jl), 100))]
    final += [s32(stats[k] + cdiv(s32(stats[k] * jl), 100) + sb[k]) for k in range(5)]
    caps = (9999, 999, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF)
    for k in range(7):
        _w32(gc, mo + M_STATS + 4 * k, max(1, min(final[k] >> 8, caps[k])))
        _w32(gc, mo + M_BASE + 4 * k, max(1, min(base[k] >> 8, caps[k])))
    if init:
        for j in range(0x14):
            if not (gc[LEARNED_JOBS + (j >> 3)] >> (j & 7)) & 1 or not w.job8(j, J_AP) & 1:
                continue
            if _s8(gc, mo + M_JOB_LV + j) <= 0:
                continue
            k = 0
            while k < _s8(gc, mo + M_JOB_LV + j):
                kind = w.job8(j, J_LEARN_KIND + k)
                lid = w.job16(j, J_LEARN_ID + 2 * k)
                if kind == LEARN_SPELL:
                    if not U.is_magic_learn(w, mo, lid) and lid < 0x100:
                        o = mo + U.M_MAGIC_BITS + int(lid / 8)
                        gc[o] |= 1 << (lid & 7)
                elif kind == LEARN_ABILITY and lid < 0x80:
                    bit = 1 << (lid & 7)
                    idx = int(lid / 8)
                    if not gc[U.BAG_ABIL + 0x10 * w.bag() + idx] & bit and not gc[mo + U.M_ABIL_BITS + idx] & bit:
                        gc[mo + U.M_ABIL_BITS + idx] |= bit
                        init_member_ability_slot(w, mo, False)
                        set_job_status(w, mo, False)
                k += 1
    w.member_equip_status(w.chara_at(mo))


def change_job(w: AbilityWorld, mo: int, job: int, unequip: bool = True) -> int:
    """GameClass::ChangeJob(member, job[, unequip = true]) fx:155136 → 1.  With *unequip* each
    of the five equipment slots goes back to the bag first: unless its item's type is 0x19,
    the item's count + 1 (capped 0..99) — an empty slot counts item 0 — and the bag list
    follows (a count now 0 frees the item's slot; one that was 0 takes the first empty
    slot); the slot becomes 0.  Then job (+0x34) = *job* and ``SetJobStatus(member, true)``."""
    gc = w.gc
    if unequip:
        for s in range(5):
            it = _s16(gc, mo + M_EQUIP + 2 * s)
            if gc[E.ITEMS + E.ITEM_SIZE * it + E.I_TYPE] != E.T_KEY:
                old = w.count(it)
                new = max(min(s32(old + 1), 99), 0)
                w.set_count(it, new)
                if new == 0:
                    for k in range(0x280):
                        if w.bag_slot(k) == it:
                            w.set_bag_slot(k, 0)
                            break
                elif old == 0:
                    for k in range(0x280):
                        if w.bag_slot(k) == 0:
                            w.set_bag_slot(k, it)
                            break
            _w16(gc, mo + M_EQUIP + 2 * s, 0)
    gc[mo + M_JOB] = job & 0xFF
    set_job_status(w, mo, True)
    return 1


# ========================================================== MenuClass ===

Input = E.Input


def create_select_ability_list(w: AbilityWorld, mo: int) -> None:
    """MenuClass::CreateSelectAbilityList(member) fx:175359: the list
    (``create_member_select_ability_list(member, false)``) sorted by the screen's sort mode
    (+0x2d0, at least 0), scroll 0 and list cursor 0, +0xbe8 = count + 1 (the *remove* row
    first), the set-check bits, the equip-ability snapshot +0x3d0 = member +0x12c & 7,
    GameClass+0x4deb0 bit 1 cleared, and the cells copied as ints to +0x3d4.."""
    gc = w.gc
    create_member_select_ability_list(w, mo, False)
    sort_member_select_ability_list(w, mo, max(w.menu32(MN_ABIL_SORT), 0))
    w.set_menu32(MN_SCROLL, 0)
    w.set_menu32(MN_CUR2, 0)
    w.set_menu32(MN_ROWS, _i32(gc, SEL_LIST_N) + 1)
    make_list_ability_set_check(w, mo)
    w.set_menu32(MN_ABIL_SNAPSHOT, _u32(gc, mo + M_FLAGS) & 7)
    _w32(gc, MENU_FLAGS, _u32(gc, MENU_FLAGS) & 0xFFFFFFFD)
    for k in range(max(0, w.slots(mo))):
        w.set_menu32(MN_CELLS + 4 * k, w.cell(mo, k))


def is_ability_change_enable(w: AbilityWorld, mo: int) -> bool:
    """MenuClass::IsAbilityChangeEnable fx:183363 — job levels on (+0xbc bit 0), or a cell."""
    return bool(w.gc[mo + M_JOB_ON] & 1) or w.slots(mo) > 0


def get_free_slot_top(w: AbilityWorld, mo: int) -> int:
    """MenuClass::GetFreeSlotTop fx:175438 — the first cell's row: the innate count (0 when
    the member has no cells)."""
    return w.innate_n(mo) if w.slots(mo) > 0 else 0


def _first_row(w: AbilityWorld, mo: int) -> int:
    return w.innate_n(mo) if w.slots(mo) >= 1 else 0


def _bag_full_dialog(w: AbilityWorld) -> None:
    w.hook('SE', SE_BUZZER)
    w.hook('Dialog', MSG_BAG_FULL)


def _menu_key_select(inp: Input, cur: int, n: int) -> int:
    """MenuClass::MenuKeySelect(cur, vertical, n, wrap=false) fx:183661: Up −1 / Down +1,
    clamped to 0 … n−1."""
    if inp.rep(K_UP):
        v = cur - 1
    else:
        v = cur + (1 if inp.rep(K_DOWN) else 0)
    if v < 0:
        v = 0
    elif n <= v:
        v = n - 1
    return v


def ability_func(w: AbilityWorld, inp: Input) -> int:
    """MenuClass::AbilityFunc fx:178750 — one frame of the Ability screen (returns 0).

    The rows are the innate abilities then the cells (+0x28 = the row).  State 0 moves the
    row (Up / Down; continuation cells are skipped; touch: 10000 + row), changes member (L /
    R, a swipe, an icon, the arrows; with the equip ability changed: Optimal + the Equip
    screen first), Sort (or 0x18a) cycles the list order (+0x2d0), OK on a cell opens the
    list (state 1; on an innate row a buzzer), Cancel leaves (with the equip ability changed:
    Optimal and the Equip screen).  After a job change (GameClass+0x4deb0 bits 0–1) Cancel
    instead removes all equipment and opens the Equip screen with Optimal (+0x44 = 3).
    State 1 is the list (+0x2c: 0 = remove, k = list entry k − 1): OK sets the ability into
    the cell — refused when the member already has it (``IsAbilitySetCheck``), when an equip
    ability would come or go and *Remove all* could not succeed (dialog), when the run does
    not fit even moved up (``IsSetMemberSlotAbilityToUpper``) — then
    ``SetMemberEquipStatus``, the set-check bits and state 0.  States 0x14 / 0x15 wait for a
    key or touch after sorting; 0x16 reopens on +0x3c; 0x17 leaves."""
    gc = w.gc
    pos = w.menu32(MN_PARTY)
    mo = w.member_pos_data(pos)
    if inp.dialog:
        return 0
    st = w.menu32(MN_STATE)
    if st == 0x16:
        w.hook('SetRemainDialog', 0)
        w.set_menu32(MN_PARTY, w.menu32(MN_NEXT))
        mo = w.member_pos_data(w.menu32(MN_NEXT))
        create_select_ability_list(w, mo)
        w.set_menu32(MN_CUR, _first_row(w, mo))
        w.set_menu32(MN_STATE, 0)
        w.hook('ResetWidget')
        return 0
    if st == 0x17:
        w.set_menu32(MN_MODE, 0)
        return 0
    if st in (0x14, 0x15):
        if not (inp.trg(K_ANY) or inp.touch):
            return 0
        st = 0 if st == 0x14 else 1
    elif st not in (0, 1):
        return 0
    if st == 1:
        return _ability_list(w, inp, mo, pos)
    return _ability_rows(w, inp, mo, pos)


def _ability_rows(w: AbilityWorld, inp: Input, mo: int, pos: int) -> int:
    gc = w.gc
    tap = w.menu32(MN_TAP)
    ok = inp.trg(K_SORT)
    if ok or tap == B_SORT:
        w.hook('SE', SE_OK)
        mode = E._crem(s32(w.menu32(MN_ABIL_SORT) + 1), 3)
        w.set_menu32(MN_ABIL_SORT, mode)
        sort_member_select_ability_list(w, mo, mode)
        make_list_ability_set_check(w, mo)
        return _after_sort(w, inp, mo, 0x14, ok)
    new = pos
    if (gc[MENU_FLAGS] & 3) == 0:
        w.hook('ReserveSoft', 0x12, 1)
        if E.member_count(w) > 1:
            w.hook('MoveSlide')
        if inp.trg(K_OK) or tap == w.menu32(MN_CUR) + B_CELL:
            ok = True
        elif inp.trg(K_CANCEL) or tap == B_BACK:
            w.hook('SE', SE_OK)
            if w.menu32(E.MN_ABIL_SNAPSHOT) == _u32(gc, mo + M_FLAGS) & 7:
                set_job_status(w, mo, False)
                w.set_menu32(MN_MODE, 0)
            elif E.set_equip_strong_for_ability(w, w.chara_at(mo)):
                w.member_equip_status(w.chara_at(mo))
                set_job_status(w, mo, False)
                w.member_equip_status(w.chara_at(mo))
                w.set_menu32(MN_MODE, MODE_EQUIP)
            ok = False
        else:
            ok = False
            d = None
            if inp.rep(K_PREV):
                d, i = -1, pos - 1
            elif inp.rep(K_NEXT):
                d, i = 1, pos + 1
            elif w.menu32(MN_SWIPE) == 4:
                d = s32(-w.menu32(MN_SWIPE_DIR))
                i = s32(pos - w.menu32(MN_SWIPE_DIR))
            elif inp.icon >= 0:
                new = inp.icon
            elif inp.slide != 0:
                d, i = inp.slide, s32(pos + inp.slide)
            if d is not None:
                new = E.next_member_pos(w, i, d)
        if new != w.menu32(MN_PARTY):
            w.hook('SE', SE_OK)
            w.set_menu32(MN_NEXT, new)
            if w.menu32(E.MN_ABIL_SNAPSHOT) == _u32(gc, mo + M_FLAGS) & 7:
                w.set_menu32(MN_PARTY, new)
                mo = w.member_pos_data(new)
                create_select_ability_list(w, mo)
                w.set_menu32(MN_CUR, _first_row(w, mo))
            elif E.set_equip_strong_for_ability(w, w.chara_at(mo)):
                w.member_equip_status(w.chara_at(mo))
                set_job_status(w, mo, False)
                w.member_equip_status(w.chara_at(mo))
                w.set_menu32(MN_MODE, MODE_EQUIP)
            w.hook('ResetWidget')
    else:
        w.hook('ReserveSoft', 0x12, 0xe)
        if inp.trg(K_OK) or tap == w.menu32(MN_CUR) + B_CELL:
            ok = True
        elif inp.trg(K_CANCEL) or tap == B_BACK:
            if E.equip_take_off_all(w, w.menu32(MN_PARTY)) == 0:
                w.hook('SE', SE_OK)
                w.set_menu32(MN_MODE, MODE_EQUIP)
                w.set_menu32(MN_FOLLOW, 3)
                _w32(gc, MENU_FLAGS, _u32(gc, MENU_FLAGS) | 2)
            else:
                _bag_full_dialog(w)
            ok = False
        else:
            ok = False
    return _rows_tail(w, inp, mo, ok)


def _after_sort(w: AbilityWorld, inp: Input, mo: int, state: int, ok: bool) -> int:
    """The tail both sort branches share: scroll and list cursor 0, the wait state (0x14 /
    0x15: the next key or touch returns to state 0 / 1), ``ResetWidget``."""
    w.set_menu32(MN_SCROLL, 0)
    w.set_menu32(MN_CUR2, 0)
    w.set_menu32(MN_STATE, state)
    w.hook('ResetWidget')
    return 0


def _rows_tail(w: AbilityWorld, inp: Input, mo: int, ok: bool) -> int:
    gc = w.gc
    if w.menu32(MN_STATE) == 0x14 and w.menu32(MN_MODE) == MODE_ABILITY:
        w.set_menu32(MN_STATE, 0)
        w.hook('ResetWidget')
    if ok:
        w.hook('SE', SE_OK)
        if w.menu32(MN_CUR) < w.innate_n(mo):
            w.hook('SE', SE_BUZZER)
            return 0
        w.set_menu32(MN_STATE, 1)
        w.hook('ResetWidget')
        return 0
    cur = w.menu32(MN_CUR)
    if inp.rep(K_UP):
        d = -1
    elif inp.rep(K_DOWN):
        d = 1
    else:
        t = (w.menu32(MN_TAP) - B_CELL) & 0xFFFFFFFF
        if (t >> 4) > 0x270:
            return 0
        d = s32(t - cur)
        if d == 0:
            return 0
    if cur < 0:
        return 0
    n_in = w.innate_n(mo)
    total = w.slots(mo) + n_in
    k = 0
    while True:
        if total <= cur + k:
            target = cur + k
            break
        cand = d + cur + k
        if 0 <= cand < total and n_in <= cand and w.cell(mo, k + d + cur - n_in) < 0:
            k += d
            continue
        target = cand
        break
    target = s32(target)
    if target < 0 or total <= target or cur == target:
        return 0
    if n_in <= target and w.cell(mo, target - n_in) < 0:
        return 0
    w.hook('SE', SE_OK)
    w.set_menu32(MN_CUR, target)
    return 0


def _ability_list(w: AbilityWorld, inp: Input, mo: int, pos: int) -> int:
    gc = w.gc
    w.hook('ReserveSoft', 0x12, 1)
    tap = w.menu32(MN_TAP)
    key = inp.trg(K_SORT)
    if key or tap == B_SORT:
        w.hook('SE', SE_OK)
        mode = E._crem(s32(w.menu32(MN_ABIL_SORT) + 1), 3)
        w.set_menu32(MN_ABIL_SORT, mode)
        sort_member_select_ability_list(w, mo, mode)
        make_list_ability_set_check(w, mo)
        return _after_sort(w, inp, mo, 0x15, key)
    if inp.trg(K_OK) or tap == w.menu32(MN_CUR2) + B_ROW:
        w.hook('SE', SE_OK)
        cell = s32(w.menu32(MN_CUR) - w.innate_n(mo))
        chara = _s8(gc, mo + U.M_INDEX)
        sel = w.menu32(MN_CUR2)
        if sel != 0:
            aid = _i32(gc, SEL_LIST + 4 * (sel - 1))
            if is_ability_set_check(w, aid):
                w.hook('SE', SE_BUZZER)
                return _list_tail(w)
            if ((E.is_equip_change_ability(w, aid) or E.is_equip_change_ability(w, w.cell(mo, cell)))
                    and not E.is_equip_take_off_all(w, chara)):
                _bag_full_dialog(w)
                return _list_tail(w)
            if not is_set_member_slot_ability(w, mo, cell, aid):
                up = is_set_member_slot_ability_to_upper(w, mo, cell, aid)
                if up >= 0 and set_member_slot_ability(w, mo, up, aid):
                    w.set_menu32(MN_CUR, up + w.innate_n(mo))
                    return _list_set(w, mo)
                w.hook('SE', SE_BUZZER)
                return _list_tail(w)
            r = E.check_remove_ability_equip_change(w, w.chara_at(mo), cell, aid)
            if r & 1 and not E.is_equip_take_off_all(w, chara):
                _bag_full_dialog(w)
                return _list_tail(w)
            set_member_slot_ability(w, mo, cell, aid)
            return _list_set(w, mo)
        v = w.cell(mo, cell)
        if v < 1:
            w.hook('SE', SE_BUZZER)
            return _list_tail(w)
        if E.is_equip_change_ability(w, v) and not E.is_equip_take_off_all(w, chara):
            _bag_full_dialog(w)
            return _list_tail(w)
        release_member_slot_ability(w, mo, cell)
        return _list_set(w, mo)
    if inp.trg(K_CANCEL) or tap == B_BACK:
        w.hook('SE', SE_OK)
        return _list_close(w)
    t = (tap - B_CELL) & 0xFFFFFFFF
    if (t >> 4) <= 0x270:
        w.set_menu32(MN_CUR, t)
        w.hook('SE', SE_OK)
        return _list_close(w)
    cur = w.menu32(MN_CUR2)
    new = _menu_key_select(inp, cur, w.menu32(MN_ROWS))
    w.set_menu32(MN_CUR2, new)
    if tap > 19999:
        new = s32(tap - B_ROW)
        w.set_menu32(MN_CUR2, new)
    if cur != new:
        w.hook('SE', SE_OK)
        rh = w.menu32(MN_ROW_H)
        y = s32(rh * new)
        if y < w.menu32(MN_SCROLL):
            w.set_menu32(MN_SCROLL, y)
        else:
            y = s32(s32(rh + rh * new) - w.menu32(MN_VIEW_H))
            if w.menu32(MN_SCROLL) < y:
                w.set_menu32(MN_SCROLL, y)
    return _list_tail(w)


def _list_set(w: AbilityWorld, mo: int) -> int:
    w.member_equip_status(w.chara_at(mo))
    make_list_ability_set_check(w, mo)
    return _list_close(w)


def _list_close(w: AbilityWorld) -> int:
    w.set_menu32(MN_STATE, 0)
    w.hook('ResetWidget')
    return _list_tail(w)


def _list_tail(w: AbilityWorld) -> int:
    if w.menu32(MN_STATE) != 0x15 or w.menu32(MN_MODE) != MODE_ABILITY:
        return 0
    w.set_menu32(MN_STATE, 1)
    w.hook('ResetWidget')
    return 0


# ============================================================ the Job screen ===

def create_job_list(w: AbilityWorld, mo: int) -> None:
    """MenuClass::CreateJobList(member) fx:175197: with job levels on (+0xbc bit 0), the jobs
    1 … count−1 the party has learned (GameClass+0x21524) and open to the member's side (job
    +0x10 & member +0x32) into +0x370.. (count +0x3c0), ordered by +0x90 (selection order
    that swaps on a strictly smaller key); the 14 job models are released and reloaded
    (presentation), +0x74 = the member's job's index, +0x3c4 = 0."""
    gc = w.gc
    w.set_menu32(MN_JOBS_N, 0)
    if not gc[mo + M_JOB_ON] & 1:
        return
    n_jobs = _i32(gc, JOB_COUNT)
    for j in range(1, max(1, n_jobs)):
        if is_learn_job(w, j) and w.job8(j, J_SIDE) & gc[mo + M_SIDE]:
            n = w.menu32(MN_JOBS_N)
            w.set_menu32(MN_JOBS + 4 * n, j)
            w.set_menu32(MN_JOBS_N, n + 1)
    n = w.menu32(MN_JOBS_N)
    if n > 1:
        i = 0
        while i < n - 1:
            k = i
            while k < n:
                a = w.menu32(MN_JOBS + 4 * i)
                b = w.menu32(MN_JOBS + 4 * k)
                if w.job8(b, J_ORDER) < w.job8(a, J_ORDER):
                    w.set_menu32(MN_JOBS + 4 * i, b)
                    w.set_menu32(MN_JOBS + 4 * k, a)
                k += 1
            i += 1
    for k in range(14):
        w.hook('DisposeImage', k + 0x13)
        w.set_menu32(MN_JOB_MODEL_ID + 4 * k, -1)
    w.set_menu32(MN_JOB_INDEX, 0)
    cur = gc[mo + M_JOB]
    for k in range(w.menu32(MN_JOBS_N)):
        j = w.menu32(MN_JOBS + 4 * k)
        if j == cur:
            w.set_menu32(MN_JOB_INDEX, k)
        gc[mo + M_JOB] = j & 0xFF
        w.hook('JobModel', k + 8)
        w.set_menu32(MN_JOB_MODEL_ID + 4 * k, 0)
        w.hook('SetAnimeID', 0)
    gc[mo + M_JOB] = cur
    w.hook('SetParentData')
    w.set_menu8(MN_JOBS_FLAG, 0)


def get_member_job_lv_max(w: AbilityWorld, job: int) -> int:
    """MenuClass::GetMemberJobLvMax(job) fx:183090 — the highest level (s8 +0xc4 + job; at
    least 0 from position 0) among the party positions 0..7 holding a member."""
    best = 0
    for p in range(8):
        mo = w.party_member_data(p)
        if mo is None:
            continue
        v = _s8(w.gc, mo + M_JOB_LV + job)
        if p == 0:
            best = v if v >= 0 else 0
        elif v > best:
            best = v
    return best


def keep_job_status(w: AbilityWorld, mo: int) -> None:
    """MenuClass::keep_jobStatus fx:182931: the five equipment slots, the six cells and HP /
    MP into +0x694.. (ints); the equipment slots cleared (the cells stay)."""
    gc = w.gc
    for k in range(5):
        w.set_menu32(MN_KEEP + 4 * k, _s16(gc, mo + M_EQUIP + 2 * k))
    for k in range(CELLS):
        w.set_menu32(MN_KEEP + 0x14 + 4 * k, w.cell(mo, k))
    w.set_menu32(MN_KEEP + 0x2c, _i32(gc, mo + M_HP))
    w.set_menu32(MN_KEEP + 0x30, _i32(gc, mo + M_MP))
    gc[mo + M_EQUIP:mo + M_EQUIP + 10] = bytes(10)


def back_job_status(w: AbilityWorld, mo: int) -> None:
    """MenuClass::back_jobStatus fx:182964: the kept equipment back, each kept cell that is
    not 0 through ``SetMemberSlotAbility(member, k, value)`` (continuation values are
    refused there), HP / MP back, ``SetMemberEquipStatus``."""
    gc = w.gc
    for k in range(5):
        _w16(gc, mo + M_EQUIP + 2 * k, w.menu32(MN_KEEP + 4 * k))
    for k in range(CELLS):
        v = w.menu32(MN_KEEP + 0x14 + 4 * k)
        if v != 0:
            set_member_slot_ability(w, mo, k, v)
    _w32(gc, mo + M_HP, w.menu32(MN_KEEP + 0x2c))
    _w32(gc, mo + M_MP, w.menu32(MN_KEEP + 0x30))
    w.member_equip_status(w.chara_at(mo))


def check_job_master(w: AbilityWorld, mo: Optional[int], job: int) -> bool:
    """MenuClass::check_jobMaster(member, job) fx:183038 — job levels on and level ≥ 20."""
    if mo is None or not w.gc[mo + M_JOB_ON] & 1:
        return False
    return _s8(w.gc, mo + M_JOB_LV + job) > 0x13


def check_job_all_master(w: AbilityWorld, mo: int) -> int:
    """MenuClass::check_jobAllMaster(member) fx:183057 → 1 when every job 2 … count−1 open to
    the member's side is at level 20 (job levels on)."""
    gc = w.gc
    j = 2
    while j < _i32(gc, JOB_COUNT):
        if w.job8(j, J_SIDE) & gc[mo + M_SIDE]:
            if not gc[mo + M_JOB_ON] & 1 or _s8(gc, mo + M_JOB_LV + j) < 0x14:
                return 0
        j += 1
    return 1


def _job_model_anim(w: AbilityWorld, mo: int) -> None:
    cur = w.menu32(MN_CUR)
    same = w.menu32(MN_JOBS + 4 * cur) == w.gc[mo + M_JOB]
    w.hook('SetAnimeID', 0 if same else 0xe)


def job_func(w: AbilityWorld, inp: Input) -> int:
    """MenuClass::JobFunc fx:178237 — one frame of the Job screen (returns 0).

    State 0: the mode row (+0x24: 0 change job, 1 raise a job's level cap; taps 0x45 / 0x46
    or L / R), member switching (``SelectMember``: the new member's job list), OK → the job
    list (state 1) when the member has job levels (+0xbc bit 0).  State 1: once every job is
    mastered and Freelancer (+0xc5) is still 0, it becomes 20 (dialog, SE 2,
    ``SetJobStatus``); else the list cursor (Left / Right ±1 with wrap, Up / Down by rows of
    4 within 12, taps 20000 + k), member switching, Cancel → state 0, OK on a job: in mode 0
    the before / after preview (state 2: the stats with the job, computed by changing the
    job and back), in mode 1 a yes / no dialog to raise the job's level cap (needs a point,
    +0xc0, a job with levels and cap < 20) → state 10.  State 2: L / R or tap 0x188 toggles
    the job-level view (+0x2c, +0x6c8 = the party's highest level of that job), Cancel →
    state 1, OK on another job: *Remove all* (bag full: dialog) then the Ability screen with
    the job change (+0x14 = 2, +0x44 = 2).  State 10: yes → cap + 1, a point spent."""
    gc = w.gc
    pos = w.menu32(MN_PARTY)
    mo = w.member_pos_data(pos)
    w.hook('ReserveSoft', 0, 1)
    st = w.menu32(MN_STATE)
    tap = w.menu32(MN_TAP)
    if st == 0:
        if not (inp.trg(K_OK) or tap == w.menu32(MN_JOB_MODE) + B_JOB_MODE):
            if ((tap - B_JOB_MODE) & 0xFFFFFFFF) < 2:
                w.hook('SE', SE_OK)
                w.set_menu32(MN_JOB_MODE, tap - B_JOB_MODE)
                return 0
            r = U.select_member(w, inp, True)
            if r & 1:
                if w.menu32(MN_MODE) == MODE_JOB:
                    return 0
                for k in range(14):
                    w.hook('DisposeImage', k + 0x13)
                    w.set_menu32(MN_JOB_MODEL_ID + 4 * k, -1)
                w.hook('Release')
                return 0
            new = w.menu32(MN_PARTY)
            if pos == new:
                if not inp.rep(K_LR):
                    return 0
                w.hook('SE', SE_OK)
                w.set_menu32(MN_JOB_MODE, E._crem(s32(w.menu32(MN_JOB_MODE) + 1), 2))
                return 0
            create_job_list(w, w.member_pos_data(new))
            w.set_menu32(MN_CUR, 0)
            return 0
        if gc[mo + M_JOB_ON] & 1:
            w.hook('SE', SE_OK)
            w.set_menu32(MN_STATE, 1)
            w.hook('ResetWidget')
            return 0
        w.hook('SE', SE_BUZZER)
        return 0
    if st == 1:
        if is_job_all_master(w, mo) and gc[mo + M_JOB_LV + 1] == 0:
            if w.menu32(MN_SWIPE) != 0:
                U.select_member(w, inp, True)
                return 0
            gc[mo + M_JOB_LV + 1] = 0x14
            w.hook('Dialog', MSG_ALL_MASTER[1])
            w.hook('SE', SE_JOB)
            set_job_status(w, mo, False)
            return 0
        if inp.trg(K_CANCEL) or tap == B_BACK:
            w.hook('SE', SE_OK)
            w.set_menu32(MN_STATE, 0)
            w.hook('ResetWidget')
            return 0
        r = U.select_member(w, inp, True)
        cur = w.menu32(MN_CUR)
        if not r & 1:
            if tap != cur + B_ROW:
                if pos != w.menu32(MN_PARTY):
                    mo2 = w.member_pos_data(w.menu32(MN_PARTY))
                    if gc[mo2 + M_JOB_ON] & 1:
                        create_job_list(w, mo2)
                        w.set_menu32(MN_CUR, 0)
                        return 0
                    w.set_menu32(MN_STATE, 0)
                    w.hook('ResetWidget')
                    return 0
                n = w.menu32(MN_JOBS_N)
                if n < 2:
                    return 0
                if inp.rep(K_RIGHT):
                    w.hook('SE', SE_OK)
                    q = cdiv(s32(cur + 1), n) if n != 0 else 0
                    w.set_menu32(MN_CUR, s32(cur + 1 - q * n))
                    return 0
                if inp.rep(K_LEFT):
                    w.hook('SE', SE_OK)
                    w.set_menu32(MN_CUR, cur - 1)
                    if cur > 0:
                        return 0
                    w.set_menu32(MN_CUR, n - 1)
                    return 0
                ucur = cur & 0xFFFFFFFF
                if inp.rep(K_UP):
                    if cur < 4:
                        new = cur + 8
                        if n < 9:
                            new = cur
                        if (n <= cur + 8 or n < 9) and 4 < n:
                            new = cur + 4
                        if n <= new:
                            new = cur
                    elif ucur < 8:
                        return _job_cursor(w, cur - 4)
                    else:
                        new = (0xb if ucur > 10 else cur) - 4
                elif inp.rep(K_DOWN):
                    if cur < 4:
                        new = cur + 4
                        if n <= new:
                            new = cur
                    elif ucur < 8:
                        new = cur + 4
                        if n <= cur + 4:
                            new = cur - 4
                        return _job_cursor(w, new)
                    else:
                        new = (0xb if ucur > 10 else cur) - 8
                else:
                    if tap < B_ROW or n + B_ROW <= tap:
                        return 0
                    w.hook('SE', SE_OK)
                    w.set_menu32(MN_CUR, tap - B_ROW)
                    return 0
                if new == cur:
                    return 0
                return _job_cursor(w, new)
        job = w.menu32(MN_JOBS + 4 * cur)
        if w.menu32(MN_JOB_MODE) == 1:
            if (_i32(gc, mo + M_JOB_PTS) > 0 and w.job8(job, J_AP) & 1
                    and _s8(gc, mo + M_JOB_CAP + job) < 0x14):
                w.hook('SetUserValue', 0, job)
                w.hook('SE', SE_OK)
                w.hook('Dialog', MSG_CAP_UP)
                w.hook('DialogSelectSE', 2)
                w.set_menu32(MN_STATE, 10)
                w.hook('ResetWidget')
                return 0
            w.hook('SE', SE_BUZZER)
            return 0
        if w.menu32(MN_JOB_MODE) != 0:
            return 0
        if not gc[mo + M_JOB_ON] & 1:
            w.hook('SE', SE_BUZZER)
            return 0
        w.hook('SE', SE_OK)
        w.set_menu32(MN_STATE, 2)
        w.hook('ResetWidget')
        w.set_menu32(MN_CUR2, 0)
        w.set_menu32(MN_FLAG30, 0)
        w.set_menu32(MN_SCROLL, 0)
        hp0, mp0 = _i32(gc, mo + M_HP), _i32(gc, mo + M_MP)
        for k in range(7):
            w.set_menu32(MN_NOW + 4 * k, _i32(gc, mo + M_STATS + 4 * k))
        keep_job_status(w, mo)
        old = gc[mo + M_JOB]
        change_job(w, mo, w.menu32(MN_JOBS + 4 * w.menu32(MN_CUR)) & 0xFF)
        for k in range(7):
            w.set_menu32(MN_AFTER + 4 * k, _i32(gc, mo + M_STATS + 4 * k))
        change_job(w, mo, old)
        back_job_status(w, mo)
        _w32(gc, mo + M_HP, min(hp0, _i32(gc, mo + M_MAXHP)))
        _w32(gc, mo + M_MP, min(mp0, _i32(gc, mo + M_MAXMP)))
        _job_model_anim(w, mo)
        return 0
    if st == 2:
        cur = w.menu32(MN_CUR)
        if not (inp.trg(K_OK) or tap == B_JOB_OK):
            lr = inp.trg(K_LR)
            if (lr or tap == B_JOB_LV) and w.menu32(MN_JOBS_N) > 0:
                job = w.menu32(MN_JOBS + 4 * cur)
                if job < 2:
                    return 0
                w.set_menu32(MN_LV_MAX, get_member_job_lv_max(w, job))
                w.set_menu32(MN_SCROLL, 0)
                w.set_menu32(MN_ROWS, 0x14)
                w.hook('SE', SE_OK)
                w.set_menu32(MN_CUR2, w.menu32(MN_CUR2) ^ 1)
                return 0
            if not (inp.trg(K_CANCEL) or tap == B_BACK):
                return 0
            w.hook('SE', SE_OK)
            w.set_menu32(MN_STATE, 1)
            w.hook('ResetWidget')
            w.hook('SetAnimeID', 0)
            return 0
        w.set_menu32(0x3c8, 0)
        if w.menu32(MN_JOBS + 4 * cur) != gc[mo + M_JOB]:
            if E.equip_take_off_all(w, w.menu32(MN_PARTY)) != 0:
                _bag_full_dialog(w)
                return 0
            w.hook('SE', SE_OK)
            w.set_menu32(MN_MODE, MODE_ABILITY)
            w.set_menu32(MN_FOLLOW, 2)
            return 0
        w.hook('SE', SE_BUZZER)
        return 0
    if st == 10:
        r = w.dialog_result
        if r in (DIALOG_CANCEL, DIALOG_NO):
            w.set_menu32(MN_STATE, 1)
        elif r == DIALOG_YES:
            job = w.menu32(MN_JOBS + 4 * w.menu32(MN_CUR))
            o = mo + M_JOB_CAP + job
            gc[o] = (gc[o] + 1) & 0xFF
            w.set_menu32(MN_STATE, 1)
            _w32(gc, mo + M_JOB_PTS, _i32(gc, mo + M_JOB_PTS) - 1)
        else:
            return 0
        w.hook('ResetWidget')
        return 0
    return 0


def _job_cursor(w: AbilityWorld, new: int) -> int:
    w.hook('SE', SE_OK)
    w.set_menu32(MN_CUR, new)
    return 0


# ====================================================== the Formation screen ===

class FormWidget:
    """The Formation screen's touch list (MenuClass +0xc10, 0 = none): a row was chosen
    (+0x40 = 1) and which (+0x48); +0x4c / item 0 +0xd0 belong to the drag-to-change-row
    gesture (not modelled: item 0 +0xd0 must differ from +0x48).  ``marks`` are what the
    routine writes into the eight row items (+0xb9: picked-row highlight)."""

    def __init__(self, active=0, sel=0, pos=0, d0=-1, marks=None):
        self.active, self.sel, self.pos, self.d0 = active, sel, pos, d0
        self.marks = list(marks) if marks is not None else [0] * 8

    def to_json(self):
        return [self.active, self.sel, self.pos, self.d0, list(self.marks)]

    @classmethod
    def from_json(cls, d):
        return cls(*d)


def _party_id(w: AbilityWorld, pos: int) -> int:
    """GameClass::GetPartyMemberID(pos) — no bounds check."""
    return w.party_member(pos)


def _set_party_id(w: AbilityWorld, pos: int, chara: int) -> None:
    side = _i32(w.gc, E.PARTY_NO)
    _w32(w.gc, E.PARTY + 0x20 * side + 4 * pos, chara)


def _control_pos(w: AbilityWorld) -> int:
    return next((s for s in range(8) if w.party_member(s) != -1), 0)


def _member_position(w: AbilityWorld, chara: int) -> int:
    if chara == -1:
        return -1
    return next((s for s in range(8) if w.party_member(s) == chara), -1)


def set_party_member(w: AbilityWorld, pos: int, chara: int, value: int) -> None:
    """FieldClass::SetPartyMember(pos, chara, value) (``ffd.field.party_ops``): nothing for a
    position ≥ 8 or a member already in the party; else the position takes *chara*, a real
    member's row (+0x134) = *value*, and the field's control member is reset when *pos* is
    at or before the first occupied position."""
    if (pos & 0xFFFFFFFF) >= 8 or _member_position(w, chara) != -1:
        return
    _set_party_id(w, pos, chara)
    if w.party_member(pos) != -1:
        _w32(w.gc, w.m(w.party_member(pos)) + M_ROW, value)
    cp = _control_pos(w)
    if pos <= cp:
        w.hook('SetControlMember', _control_pos(w))


def swap_party_member(w: AbilityWorld, a: int, b: int) -> None:
    """FieldClass::SwapPartyMember(a, b) fx:120538: both positions emptied, then each takes
    the other's member with row 0 (``set_party_member``)."""
    if ((a | b) & 0xFFFFFFFF) >= 8:
        return
    u1, u2 = w.party_member(a), w.party_member(b)
    set_party_member(w, a, -1, 0)
    set_party_member(w, b, -1, 0)
    va = _i32(w.gc, w.m(w.party_member(a)) + M_ROW) if w.party_member(a) != -1 else 0
    set_party_member(w, a, u2, va)
    vb = _i32(w.gc, w.m(w.party_member(b)) + M_ROW) if w.party_member(b) != -1 else 0
    set_party_member(w, b, u1, vb)


def _row_of(w: AbilityWorld, pos: int) -> int:
    c = w.party_member(pos) if 0 <= pos < 8 else -1
    return _i32(w.gc, w.m(c) + M_ROW) if c != -1 else 0


def formation_func(w: AbilityWorld, inp: Input, widget: Optional[FormWidget] = None) -> int:
    """MenuClass::FormationFunc fx:181457 — one frame of the Formation screen (states 0 / 1;
    +0x24 the cursor position, +0x28 the picked one or −1).

    The touch list (*widget*): every row item's highlight = state 1 and the picked row; a
    chosen row in state 0 is picked (SE 1, state 1); in state 1 the same row again toggles
    that member's row (+0x134 ^ 1), another row swaps the two positions
    (``SwapPartyMember``; rows follow their members; the model slots +0x54.. swap; +0x4c =
    3·distance, +0x48 = 0) — two empty positions: buzzer — then state 0 and nothing picked.
    Keys: Cancel unpicks (state 1) or leaves (state 0); Up / Down move the cursor over the 8
    positions with wrap; Right / Left put the member under the cursor in the back / front
    row (state 0); a second touch id 20000 + k (+0xbac) moves the cursor."""
    gc = w.gc
    st = w.menu32(MN_STATE)
    if st > 1:
        return 0
    w.hook('ReserveSoft', 0, 1)
    if widget is not None:
        for k in range(8):
            widget.marks[k] = int(st == 1 and w.menu32(MN_CUR) == k)
        if widget.active == 1:
            sel = widget.sel
            if sel == widget.d0:
                raise ValueError('FormationFunc: the drag gesture is not modelled')
            w.set_menu32(MN_JOB_MODE, sel)
            if st == 0:
                w.hook('SE', SE_OK)
                w.set_menu32(MN_STATE, 1)
                w.set_menu32(MN_CUR, sel)
                w.hook('ResetWidget')
                return 0
            a, b = w.menu32(MN_JOB_MODE), w.menu32(MN_CUR)
            if _party_id(w, a) == -1 and _party_id(w, b) == -1:
                w.hook('SE', SE_BUZZER)
            else:
                w.hook('SE', SE_OK)
                if a == b:
                    c = w.party_member(a)
                    o = w.m(c) + M_ROW
                    _w32(gc, o, _u32(gc, o) ^ 1)
                    w.set_menu32(MN_CUR, -1)
                else:
                    w.hook('ReserveSoft', 0, 0)
                    w.set_menu32(0x48, 0)
                    w.set_menu32(0x4c, abs(s32(a - b)) * 3)
                    ra, rb = _row_of(w, a), _row_of(w, b)
                    swap_party_member(w, a, b)
                    ma, mb = w.menu32(0x54 + 4 * a), w.menu32(0x54 + 4 * b)
                    w.set_menu32(0x54 + 4 * a, mb)
                    w.set_menu32(0x54 + 4 * b, ma)
                    if _party_id(w, a) != -1:
                        _w32(gc, w.m(w.party_member(a)) + M_ROW, rb)
                    if _party_id(w, b) != -1:
                        _w32(gc, w.m(w.party_member(b)) + M_ROW, ra)
                    w.set_menu32(MN_CUR, -1)
                w.set_menu32(MN_STATE, 0)
                w.hook('ResetWidget')
            w.hook('InitMenuItemCtrlSelectParam', 0)
            return 0
    tap = w.menu32(MN_TAP)
    if inp.trg(K_CANCEL) or tap == B_BACK:
        if st == 1:
            w.hook('SE', SE_OK)
            w.set_menu32(MN_STATE, 0)
            w.set_menu32(MN_CUR, -1)
            w.hook('ResetWidget')
            return 0
        w.hook('SE', SE_OK)
        w.set_menu32(MN_MODE, 0)
        return 0
    cur = w.menu32(MN_JOB_MODE)
    if inp.rep(K_UP):
        w.hook('SE', SE_OK)
        w.set_menu32(MN_JOB_MODE, E._crem(s32(cur + 7), 8))
        return 0
    if inp.rep(K_DOWN):
        w.hook('SE', SE_OK)
        w.set_menu32(MN_JOB_MODE, E._crem(s32(cur + 1), 8))
        return 0
    for key, frm, to in ((K_RIGHT, 0, 1), (K_LEFT, 1, 0)):
        if inp.trg(key):
            if _party_id(w, cur) == -1 or st != 0:
                return 0
            o = w.m(w.party_member(cur)) + M_ROW
            if _i32(gc, o) != frm:
                return 0
            w.hook('SE', SE_OK)
            _w32(gc, o, to)
            return 0
    t2 = w.menu32(MN_TAP2)
    if (t2 & 0xFFFFFFFF) >> 3 != 0x9c4:
        return 0
    w.set_menu32(MN_JOB_MODE, t2 - B_ROW)
    return 0


# ============================================================ the openers ===

def _open_head(w: AbilityWorld) -> None:
    for off in (MN_SCROLL, MN_ROWS, 0xc04, 0xc08):
        w.set_menu32(off, 0)


def _open_tail(w: AbilityWorld, state: int, reset: bool) -> None:
    w.set_menu32(MN_STATE, state)
    w.hook('ResetWidget')
    if reset:
        w.set_menu32(4, 0)
        w.set_menu32(8, 0)
    w.set_menu32(0x18, 0)


def open_job_screen(w: AbilityWorld, reset: bool = False) -> int:
    """MenuClass::InitMenuMode(1, …) fx:172996: mode row 0, cursor 0, the job list of the
    member at +0x38, state 0."""
    _open_head(w)
    w.set_menu32(MN_JOB_MODE, 0)
    w.set_menu32(MN_CUR, 0)
    create_job_list(w, w.member_pos_data(w.menu32(MN_PARTY)))
    _open_tail(w, 0, reset)
    return 1


def open_ability_screen(w: AbilityWorld, reset: bool = False) -> int:
    """MenuClass::InitMenuMode(2, …): GameClass+0x4deb0 bit 0 cleared; with +0x44 = 2 (from
    the Job screen) the job change happens here — ``ChangeJob(member, the chosen job)``,
    bit 0 set, the member's model reloaded, the job models released, dialog 0x158, +0x44 = 0.
    Then the ability list, the first cell row, state 0."""
    gc = w.gc
    _open_head(w)
    pos = w.menu32(MN_PARTY)
    mo = w.member_pos_data(pos)
    _w32(gc, MENU_FLAGS, _u32(gc, MENU_FLAGS) & 0xFFFFFFFE)
    if w.menu32(MN_FOLLOW) == 2:
        change_job(w, mo, w.menu32(MN_JOBS + 4 * w.menu32(MN_CUR)) & 0xFF)
        _w32(gc, MENU_FLAGS, _u32(gc, MENU_FLAGS) | 1)
        if w.party_member(pos) != -1:
            w.hook('JobModel', pos)
            w.hook('SetAnimeID', 0)
            w.set_menu32(MN_MODEL_ID + 4 * pos, 0)
            w.set_menu32(0x54 + 4 * pos, pos)
        for k in range(14):
            w.hook('DisposeImage', k + 0x13)
            w.set_menu32(MN_JOB_MODEL_ID + 4 * k, -1)
        w.hook('Release')
        w.hook('Dialog', MSG_JOB_CHANGED)
        w.set_menu32(MN_FOLLOW, 0)
    create_select_ability_list(w, mo)
    w.set_menu32(MN_CUR, _first_row(w, mo))
    _open_tail(w, 0, reset)
    return 1


def open_formation_screen(w: AbilityWorld, first: bool = False, reset: bool = False) -> int:
    """MenuClass::InitMenuMode(7, first, …): on the first opening the touch list is built
    (+0x5f0 = 0, +0x20 = 2); every member's model reloaded (+0x54 + 4·k = k); cursor = the
    first occupied position, nothing picked (+0x28 = −1); state = 1 when +0xc is 0xd (the
    list rebuilt, +0x20 = 4), else 0."""
    _open_head(w)
    if first:
        w.set_menu32(MN_FORM_FIRST, 0)
        w.set_menu32(MN_ITEMCTRL, 2)
        w.hook('InitMenuItemCtrl')
    for k in range(8):
        if w.party_member(k) != -1:
            w.hook('JobModel', k)
            w.hook('SetAnimeID', 0)
            w.set_menu32(MN_MODEL_ID + 4 * k, 0)
            w.set_menu32(0x54 + 4 * k, k)
    w.set_menu32(MN_JOB_MODE, E.next_member_pos(w, 0, 1))
    w.set_menu32(MN_CUR, -1)
    sub = w.menu32(MN_FORM_SUB)
    if sub == 0xd:
        w.hook('InitMenuItemCtrl')
        w.set_menu32(MN_ITEMCTRL, 4)
    w.set_menu32(MN_SWIPE_DIR, 0)
    w.set_menu32(MN_SWIPE, 0)
    w.set_menu32(MN_SWIPE + 4, 0)
    _open_tail(w, 1 if sub == 0xd else 0, reset)
    return 1
