#!/usr/bin/env python3
"""battle_oracle.py — run the ORIGINAL FFD battle-resolution routines under emulation.

Research/verification tool (optional deps: ``unicorn`` >= 2, ``pyelftools``).
Built on :mod:`arm_harness` (see ``docs/development/arm_oracle.md``).  It maps
**your own** Android ``libjniproxy.so`` at run time, builds a synthetic
``GameClass`` / ``BattleClass`` / ``BTLACT`` image, calls one routine and reads
the result back, so the Toolkit reference model in :mod:`ffd.battle` can be
checked against the machine code itself.  Nothing from the binary is stored;
exported vectors contain only synthetic inputs/outputs.

Sub-commands::

    python tools/battle_oracle.py probe-loaders     # body-byte -> struct-offset maps
    python tools/battle_oracle.py diff [--n 4000]   # differential fuzz vs ffd.battle
    python tools/battle_oracle.py export-vectors    # tests/fixtures/battle_oracle_vectors.json

Environment: ``FFD_LIBJNIPROXY`` (or ``--so``) points at the .so.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from arm_harness import ArmHarness, HAVE_DEPS, DEFAULT_SO, HEAP  # noqa: E402
from ffd.battle import actor as A  # noqa: E402
from ffd.battle import physical as P  # noqa: E402
from ffd.battle import magic as MG  # noqa: E402
from ffd.battle import status as ST  # noqa: E402
from ffd.battle import derive as DV  # noqa: E402
from ffd.battle import vectors as V  # noqa: E402
from ffd.battle.cint import s32  # noqa: E402

#: Callees executed natively.  Everything else is a logged stub.
NATIVE = ('MATH_', '_ZN9GameClass4RandEi', '_ZN9GameClass11GetItemDataEi',
          '_ZN9GameClass10GetMgcDataEi', '_ZN9GameClass12GetEnemyDataEi',
          '_ZN9GameClass20CalcParamLimitAdjustEi',
          '_ZN11BattleClass16CalcElementPointER6BTLACTib',
          '_ZN11BattleClass13CalcRacePointER6BTLACTS1_i',
          '_ZN11BattleClass15CalcRevisionDmgER6BTLACTib',
          '_ZN11BattleClass14IsAtkRangeBackER6BTLACT',
          '_ZN11BattleClass14CheckEquipFlagER6BTLACTi',
          '_ZN11BattleClass17GetCharacterParamER6BTLACTii',
          '_ZN11BattleClass19CalcPhysicAttackDmgER6BTLACTS1_i',
          '_ZN11BattleClass17IsPhysicAttackHitER6BTLACTS1_',
          '_ZN11BattleClass19CalcAttackAddStatusER6BTLACTS1_',
          '_ZN11BattleClass11AddDamageHPEP6BTLACTi',
          '_ZN11BattleClass11AddDamageMPEP6BTLACTi',
          '_ZN11BattleClass16CheckDamageHPMaxER6BTLACT',
          '_ZN11BattleClass16CheckDamageMPMaxER6BTLACT',
          '_ZN11BattleClass19CalcTargetDivDamageEiii',
          '_ZN11BattleClass10IsMagicHitER6BTLACTS1_b',
          '_ZN11BattleClass12CalcMagicDmgER6BTLACTS1_',
          '_ZN11BattleClass17SetUseWeaponParamER6BTLACTi',
          '_ZN11BattleClass17CalcMagicHpDamageER8MGC_DATAR6BTLACTS3_',
          '_ZN11BattleClass17CalcMagicMpDamageER8MGC_DATAR6BTLACTS3_',
          '_ZN11BattleClass13CalcAddStatusEiR6BTLACTb',
          '_ZN11BattleClass15CalcMagicStatusER6BTLACTiii',
          '_ZN11BattleClass14SetMagicStatusER6BTLACTii',
          '_ZN11BattleClass18SetMagicStatusTimeER6BTLACTiib',
          '_ZN11BattleClass9AddStatusER6BTLACT',
          '_ZN11BattleClass9ClsStatusER6BTLACT',
          '_ZN11BattleClass11CalcMyTimerER6BTLACT',
          '_ZN11BattleClass14AddSlowlyStoneER6BTLACTi',
          '_ZN11BattleClass16SetBtlEquipParamER6BTLACT',
          '_ZN11BattleClass9SetTargetER6BTLACTi')

BTLACT_SIZE = 0x840
ACTOR_BASE = 0x1a8
MEMBER_BASE = 0x1a180
MEMBER_SIZE = 0x4c4
ITEM_BASE = 0x25380
ITEM_SIZE = 0x60
MGC_SIZE = 0x58
MON_SIZE = 0x50


class BattleOracle(ArmHarness):
    GC = HEAP                    # GameClass (0x50000: tables up to +0x4dec8)
    BC = HEAP + 0x50000          # BattleClass (0x10000)
    MGC = HEAP + 0x60000         # magic table (512 * 0x58)
    MON = HEAP + 0x6C000         # monster table
    APPCELL = HEAP + 0x7F000
    BUF = HEAP + 0x80000         # loader input buffer
    POOL = HEAP + 0x100000       # _MALLOC pool

    def __init__(self, so_path=DEFAULT_SO, native=NATIVE):
        super().__init__(so_path, native=native)
        self._pool = self.POOL
        self.retval['_Z7_MALLOCi'] = self._malloc

    def _malloc(self, args):
        a = self._pool
        self._pool += (args[0] + 15) & ~15
        return a

    def reset(self):
        self.clear_heap()
        self._brk = HEAP + 0x200000
        self._pool = self.POOL
        self.set_applet(self.GC, self.APPCELL)
        self.w64(self.GC + 0x343c0, self.MGC)
        self.w32(self.GC + 0x343e0, 512)
        self.w64(self.GC + 0x34398, self.MON)

    def actor(self, slot):
        return self.BC + ACTOR_BASE + slot * BTLACT_SIZE

    def member(self, idx):
        return self.GC + MEMBER_BASE + idx * MEMBER_SIZE

    def item(self, iid):
        return self.GC + ITEM_BASE + iid * ITEM_SIZE

    def magic(self, mid):
        return self.MGC + mid * MGC_SIZE

    # ------------------------------------------------------ loader probe ----
    def run_loader(self, which, body, strings):
        """Feed one record to GameClass::Load{Item,Magic,Monster}Data; return struct bytes."""
        sym, toc, size = {
            'item': ('_ZN9GameClass12LoadItemDataEPc', 0x14, ITEM_SIZE),
            'magic': ('_ZN9GameClass13LoadMagicDataEPc', 0x08, MGC_SIZE),
            'monster': ('_ZN9GameClass15LoadMonsterDataEPc', 0x24, MON_SIZE),
        }[which]
        self.reset()
        start = 0x40
        rec = b''.join(bytes([0]) for _ in range(strings)) + bytes(body)
        buf = bytearray(0x40) + struct.pack('>H', 1) + rec + b'\0' * 64
        struct.pack_into('<i', buf, toc, start)
        self.write(self.BUF, buf)
        self.call(sym, self.GC, self.BUF)
        if which == 'item':
            return self.read(self.item(0), size)
        base = self.r64(self.GC + (0x343c0 if which == 'magic' else 0x34398))
        return self.read(base, size)


def probe_enemy_param(o, pattern=None, rand_values=(0,)):
    """Run BattleClass::SetBtlEnemyParam on a patterned monster struct.

    Returns (struct_bytes, btlact_bytes, calls).  Every struct byte gets a
    distinct value so each BTLACT field can be traced back to its source byte.
    """
    o.reset()
    mon = bytearray(pattern) if pattern is not None else bytearray(
        (0x10 + i) & 0xFF for i in range(MON_SIZE))
    o.write(o.MON, mon)
    om = o.alloc(0x40)
    o.retval['_Z13GetObjManagerv'] = om
    o.rand_sequence(rand_values)
    a = o.actor(5)
    native = o.native
    o.native = native + ('_ZN9GameClass12GetEnemyDataEi',)
    try:
        o.call('_ZN11BattleClass16SetBtlEnemyParamER6BTLACTiiii', o.BC, a, 0, 0, 0, 0)
    finally:
        o.native = native
    return bytes(mon), o.read(a, BTLACT_SIZE), list(o.calls)


def probe_loader(o, which, body_len, strings, value=0xA5):
    """Map every body byte to the struct bytes it lands in (single-byte walk)."""
    base = o.run_loader(which, bytes(body_len), strings)
    out = {}
    for k in range(body_len):
        body = bytearray(body_len)
        body[k] = value
        got = o.run_loader(which, body, strings)
        diffs = [(i, got[i]) for i in range(len(got)) if got[i] != base[i]]
        out[k] = diffs
    return base, out


# ============================================================ model bridge ===

ISBOTHHAND = '_ZN9MenuClass10IsBothHandEii'


def install(o, bt, actors):
    """Write a Battle model state (``actors``: slot -> Btlact) into emulator memory."""
    o.reset()
    bc = o.BC
    for side in range(2):
        for k in range(6):
            o.w32(bc + 0x11c + side * 0x18 + 4 * k, bt.side_mod[side][k])
            o.w32(bc + 0x160 + side * 0x18 + 4 * k, bt.side_mod2[side][k])
    o.w32(bc + 0x154, bt.field_element)
    o.w32(bc + 0x158, bt.field_element_pct)
    o.w32(bc + 0x15c, bt.field_element_turns)
    o.w32(bc + 0x7de0, bt.time_unit)
    o.w32(bc + 0x7e8c, bt.atb_base)
    o.w32(bc + 0x7df0, bt.flags_7df0)
    o.w32(bc + 0x7db8, bt.field_magic)
    o.w32(bc + 0x6ce8, bt.wait_count)
    for iid, it in bt.items.items():
        o.write(o.item(iid), it.b)
    for mid, m in bt.magic.items():
        o.write(o.magic(mid), m.b)
    addr = {}
    for slot, a in actors.items():
        data = bytearray(a.b)
        if a.member is not None:
            maddr = o.member(a.member_id)
            o.write(maddr, a.member.b)
            struct.pack_into('<Q', data, 8, maddr)
        else:
            struct.pack_into('<Q', data, 8, 0)
        addr[slot] = o.actor(slot)
        o.write(addr[slot], data)
    for slot, a in actors.items():
        hb = getattr(a, 'hit_by', None)
        o.w64(addr[slot] + 0x4f0, o.actor(hb.party_slot) if hb is not None else 0)
    o.w32(bc + 0x7f08, len(bt.targets))
    for i, x in enumerate(bt.targets):
        o.w64(bc + 0x7f10 + 8 * i, o.actor(x.party_slot) if x is not None else 0)
    used = o.rand_sequence(bt.rng.raw)
    o.retval[ISBOTHHAND] = lambda args: int(bt.both_hand.get((args[1] & 0xFFFFFFFF, s32(args[2])), False))
    return addr, used


PTR_FIELDS = (0x8, 0x4f0, 0x648)


def readback(o, actors):
    """Return {slot: (btlact_bytes_without_ptr, member_bytes_or_None)}."""
    out = {}
    for slot, a in actors.items():
        data = bytearray(o.read(o.actor(slot), BTLACT_SIZE))
        for p_ in PTR_FIELDS:
            data[p_:p_ + 8] = bytes(8)
        mem = o.read(o.member(a.member_id), MEMBER_SIZE) if a.member is not None else None
        out[slot] = (bytes(data), mem)
    return out


def model_state(actors):
    out = {}
    for slot, a in actors.items():
        data = bytearray(a.b)
        for p_ in PTR_FIELDS:
            data[p_:p_ + 8] = bytes(8)
        out[slot] = (bytes(data), a.member.bytes() if a.member is not None else None)
    return out


def diff_bytes(x, y, base=0, limit=12):
    d = [(base + i, x[i], y[i]) for i in range(min(len(x), len(y))) if x[i] != y[i]]
    return d[:limit]


# ------------------------------------------------------------- fuzz states ---

def rbits(r, n, p):
    v = 0
    for i in range(n):
        if r.random() < p:
            v |= 1 << i
    return v


def pick(r, *choices):
    return r.choice(choices)


def rand_member(r):
    m = A.Member()
    m.phys_rev = pick(r, 0, 0, 0, r.randint(-120, 120))
    m.mag_rev = pick(r, 0, 0, 0, r.randint(-120, 120))
    m.mag_cat_pct = pick(r, 0, 0, r.randint(-50, 100))
    m.atk_hp_bonus = pick(r, 0, 0, 0, r.randint(-10, 100))
    m.atk_lowhp_bonus = pick(r, 0, 0, 0, r.randint(-10, 100))
    m.hp_absorb_pct = pick(r, 0, 0, r.randint(0, 100))
    m.mp_convert_pct = pick(r, 0, 0, r.randint(0, 100))
    m.ability_flags = rbits(r, 8, 0.15)
    for k in range(5):
        m.put(0x4e + 2 * k, pick(r, 0, 0, r.randint(1, 12), -1), 'i16')
    return m


def rand_actor(r, side, slot, member_id=None):
    a = A.Btlact()
    a.present = pick(r, 1, 1, 1, 1, 0)
    a.party_slot = slot
    a.side = side
    a.member_id = member_id if member_id is not None else slot
    a.level = r.randint(1, 99)
    a.max_hp = r.randint(1, 9999)
    a.hp = r.randint(0, a.max_hp)
    a.max_mp = r.randint(1, 999)
    a.mp = r.randint(0, a.max_mp)
    for f in ('str', 'vit', 'int', 'mnd', 'spd'):
        setattr(a, f, pick(r, r.randint(1, 99), r.randint(1, 255), 0))
    a.weapon_atk = pick(r, r.randint(0, 150), r.randint(0, 255), 0)
    a.enemy_power = r.randint(0, 255)
    a.hit = r.randint(0, 255)
    a.defense = pick(r, r.randint(0, 100), r.randint(0, 255))
    a.evade = pick(r, r.randint(0, 60), r.randint(0, 255), -r.randint(1, 20))
    a.mdef = r.randint(0, 255)
    a.mevade = r.randint(0, 255)
    for f in ('atk_element', 'elem_weak', 'elem_half', 'elem_null', 'elem_absorb',
              'race_killer', 'race', 'race_resist', 'elem_override', 'race_override'):
        setattr(a, f, rbits(r, 9, 0.12))
    a.add_status = rbits(r, 16, 0.08)
    a.add_status_rate = pick(r, 0, r.randint(0, 100))
    a.status_immune = rbits(r, 16, 0.1)
    a.timed_immune = rbits(r, 18, 0.1)
    a.row = pick(r, 0, 1)
    a.enemy_flags = pick(r, 0, 0, 0, 2, 4)
    a.dmg_rate = pick(r, 100, 100, r.randint(0, 200))
    a.status = rbits(r, 16, 0.07) | (rbits(r, 32, 0.02) & ~0xffff)
    a.state = rbits(r, 32, 0.07)
    a.result = rbits(r, 32, 0.04)
    a.act = rbits(r, 32, 0.12)
    a.hp_delta = pick(r, 0, 0, r.randint(-3000, 3000))
    a.hp_delta_commit = pick(r, 0, 0, r.randint(-2000, 2000))
    a.mp_delta = pick(r, 0, 0, r.randint(-300, 300))
    a.mp_delta_commit = pick(r, 0, 0, r.randint(-200, 200))
    a.speed_factor = pick(r, 16, 24, 8)
    a.atk_factor = pick(r, 32, 40, 24)
    a.phys_taken = pick(r, 32, 24, 40)
    a.phys_taken_pct = pick(r, 100, 100, r.randint(0, 200))
    a.mag_taken = pick(r, 32, 24, 40)
    a.mag_taken_pct = pick(r, 100, 100, r.randint(0, 200))
    a.put(0x154, pick(r, 0, 0, 0, 0, 0, 1), 'u8')
    a.fixed_dmg = r.randint(0, 5000)
    a.put(0x631, pick(r, 0, 0, 0, 0, 0, 0, 0, 1), 'u8')
    a.put(0x630, pick(r, 0, 0, 0, 1), 'u8')
    a.dual_armed = pick(r, 0, 0, 1)
    a.hand0_item = pick(r, 0, r.randint(1, 12))
    a.hand1_item = pick(r, 0, r.randint(1, 12))
    a.hand0_type = pick(r, 0, r.randint(1, 15))
    a.hand1_type = pick(r, 0, r.randint(1, 15))
    a.hand_in_use = pick(r, -1, -1, 0, 1)
    a.weapon_in_use = pick(r, 0, r.randint(1, 12))
    a.blink_count = pick(r, 0, 1, 2)
    a.dmg_rate2 = r.randint(0, 200)
    a.boost_a_pct = pick(r, 0, 150, 200, r.randint(-50, 300))
    a.boost_b_str_pct = pick(r, 0, 150, r.randint(-50, 300))
    a.boost_b_vit_pct = pick(r, 0, 150, r.randint(-50, 300))
    a.elem_shift_mode = r.randint(0, 5)
    a.elem_shift_mask = rbits(r, 9, 0.2)
    a.phys_out_pct = r.randint(0, 300)
    a.phys_in_pct = r.randint(0, 300)
    a.put(0x1a4, rbits(r, 10, 0.1), 'u32')
    # magic / status related
    a.set32(0x46c, r.randint(1, 8))                  # magic id in use
    a.set32(0x468, pick(r, 0, 1, 1, 2))              # action type (2 = item)
    a.set32(0x470, r.randint(1, 12))                 # item id in use
    a.set32(0x160, r.randint(0, 3))
    for off in (0x210, 0x218, 0x248, 0x24c, 0x250):
        a.set32(off, pick(r, 0, 0, 150, r.randint(-50, 300)))
    a.set32(0x134, pick(r, 0, 0, 0, r.randint(1, 8)))
    a.set32(0x220, r.randint(0, 5))
    a.set32(0x228, r.randint(-1, 3))
    a.set32(0x9c, rbits(r, 18, 0.05))
    a.set32(0xd8, rbits(r, 16, 0.05))
    a.set32(0xdc, rbits(r, 16, 0.08))
    a.set32(0xe0, rbits(r, 16, 0.05))
    a.set32(0xe4, rbits(r, 16, 0.08))
    a.set32(0xe8, rbits(r, 18, 0.1))
    for k in range(18):
        a.set32(0xec + 4 * k, r.randint(-2, 40))
    for off in range(0x1b0, 0x1f4, 4):
        a.set32(off, pick(r, 0, r.randint(0, 5000)))
    a.set32(0x1f0, r.randint(0, 99))
    a.set32(0x1f8, r.randint(0, 25))
    a.b[0x504] = pick(r, 0, 0, 1)
    a.b[0x506] = pick(r, 0, 1)
    a.b[0x632] = pick(r, 0, 0, 0, 1)
    a.set32(0x634, r.randint(0, 9999))
    a.set32(0x1ac, r.randint(0, 5))
    if side == 0:
        m = rand_member(r)
        for off in (0x20c, 0x210, 0x254, 0x258):
            m.set32(off, r.randint(0, 200))
        for k in range(2):
            for base in (0x224, 0x228, 0x22c, 0x230, 0x234, 0x238):
                m.put(base + 2 * k, r.randint(0, 200), 'i16')
        m.put(0x244, rbits(r, 9, 0.2), 'i16')
        m.put(0x24e, rbits(r, 9, 0.2), 'i16')
        object.__setattr__(a, 'member', m)
    return a


def rand_magic(r):
    m = A.Magic()
    m.category = pick(r, 0, 1, 2, 2, 3, 4, 17)
    m.hit = pick(r, 100, 100, r.randint(0, 255))
    m.target_flags = r.randint(0, 255)
    m.put(0x22, pick(r, 1, 1, 1, 2, 0, 3, 4, 5), 'u16')
    m.put(0x24, pick(r, 1, 1, 2, 3, 4, 0, 5), 'u16')
    m.put(0x26, pick(r, 0, 2), 'u16')
    m.put(0x28, pick(r, 1, 2, 3, 4, 5, 6, 7, 8, 0, 9), 'u16')
    m.put(0x2a, r.randint(0, 255), 'u16')
    m.put(0x2c, pick(r, 0, 1, r.randint(0, 10), r.randint(0, 150)), 'u16')
    m.set32(0x38, rbits(r, 18, 0.1))
    m.put(0x32, pick(r, r.randint(0, 40), r.randint(0, 100), -r.randint(1, 5)), 'i16')
    m.put(0x34, pick(r, 0, 0, 0, 0, 1, 2, 3, 4, 5), 'u16')
    m.element = rbits(r, 9, 0.15)
    m.b[0x3e] = pick(r, 0, 0, 1, 2, 3)
    m.put(0x40, rbits(r, 16, 0.15), 'u16')
    m.put(0x42, rbits(r, 16, 0.12), 'u16')
    m.put(0x56, rbits(r, 16, 0.1), 'u16')
    m.mp_cost = r.randint(0, 99)
    return m


def rand_battle(r, nrand=8):
    bt = A.Battle(A.Rng([r.getrandbits(32) for _ in range(nrand)]))
    for s in range(2):
        for k in range(6):
            bt.side_mod[s][k] = pick(r, 0, 0, 0, r.randint(-60, 100))
    if r.random() < 0.3:
        bt.field_element = rbits(r, 9, 0.2)
        bt.field_element_pct = r.randint(0, 300)
        bt.field_element_turns = r.randint(0, 3)
    bt.break_limit = r.random() < 0.3
    bt.time_unit = r.randint(1, 400)
    for iid in range(1, 13):
        it = A.Item()
        it.flags = rbits(r, 16, 0.15)
        it.type = r.randint(0, 25)
        bt.items[iid] = it
    for h in (0, 1):
        for slot in range(13):
            if r.random() < 0.2:
                bt.both_hand[(h, slot)] = True
    for mid in range(1, 9):
        bt.magic[mid] = rand_magic(r)
    for iid in range(1, 13):
        bt.items[iid].put(0x1e, pick(r, 0, r.randint(0, 100)), 'u8')
    bt.atb_base = r.randint(1, 300)
    bt.wait_count = r.randint(0, 3)
    bt.field_magic = pick(r, 0, r.randint(1, 8))
    bt.flags_7df0 = rbits(r, 20, 0.1)
    return bt


def rand_pair(r, nrand=8, extra=0):
    bt = rand_battle(r, nrand)
    sa, st = r.choice([(0, 1), (1, 0), (0, 0), (1, 1)])
    a = rand_actor(r, sa, 0 if sa == 0 else 5, member_id=0)
    t = rand_actor(r, st, 1 if st == 0 else 6, member_id=1)
    actors = {a.party_slot: a, t.party_slot: t}
    others = []
    for i in range(extra):
        side = r.randint(0, 1)
        slot = (2 + i) if side == 0 else (7 + i)
        x = rand_actor(r, side, slot, member_id=2 + i)
        actors[slot] = x
        others.append(x)
    if extra or r.random() < 0.5:
        pool = [t] + others
        bt.targets = r.sample(pool, r.randint(1, len(pool)))
    for x in actors.values():
        if r.random() < 0.3:
            object.__setattr__(x, 'hit_by', r.choice(list(actors.values())))
    # keep only table entries an actor can reach (smaller vectors, identical semantics)
    mids, iids = set(), set()
    for x in actors.values():
        mids |= {x.i32(0x46c), x.i32(0x134)}
        iids |= {x.hand0_item, x.hand1_item, x.weapon_in_use, x.i32(0x470)}
        if x.member is not None:
            iids |= {x.member.get(0x4e + 2 * k, 'i16') for k in range(5)}
    bt.magic = {k: v for k, v in bt.magic.items() if k in mids}
    bt.items = {k: v for k, v in bt.items.items() if k in iids}
    return bt, actors, a, t


# ---------------------------------------------------------- differential ---

SYM = {
    'elem': '_ZN11BattleClass16CalcElementPointER6BTLACTib',
    'race': '_ZN11BattleClass13CalcRacePointER6BTLACTS1_i',
    'rev': '_ZN11BattleClass15CalcRevisionDmgER6BTLACTib',
    'rangeback': '_ZN11BattleClass14IsAtkRangeBackER6BTLACT',
    'hit': '_ZN11BattleClass17IsPhysicAttackHitER6BTLACTS1_',
    'crit': '_ZN11BattleClass13CheckCliticalER6BTLACT',
    'pdmg': '_ZN11BattleClass19CalcPhysicAttackDmgER6BTLACTS1_i',
    'addst': '_ZN11BattleClass19CalcAttackAddStatusER6BTLACTS1_',
    'addhp': '_ZN11BattleClass11AddDamageHPEP6BTLACTi',
    'addmp': '_ZN11BattleClass11AddDamageMPEP6BTLACTi',
    'div': '_ZN11BattleClass19CalcTargetDivDamageEiii',
    'swing': '_ZN11BattleClass21SetNormalPhysicAttackER6BTLACTS1_b',
    'cparam': '_ZN11BattleClass17GetCharacterParamER6BTLACTii',
    'mhit': '_ZN11BattleClass10IsMagicHitER6BTLACTS1_b',
    'weapon': '_ZN11BattleClass17SetUseWeaponParamER6BTLACTi',
    'mdmg': '_ZN11BattleClass12CalcMagicDmgER6BTLACTS1_',
    'mhp': '_ZN11BattleClass17CalcMagicHpDamageER8MGC_DATAR6BTLACTS3_',
    'mmp': '_ZN11BattleClass17CalcMagicMpDamageER8MGC_DATAR6BTLACTS3_',
    'caddst': '_ZN11BattleClass13CalcAddStatusEiR6BTLACTb',
    'cmstat': '_ZN11BattleClass15CalcMagicStatusER6BTLACTiii',
    'setmdmg': '_ZN11BattleClass14SetMagicDamageER6BTLACTS1_',
    'setstat': '_ZN11BattleClass14SetMagicStatusER6BTLACTii',
    'addstatus': '_ZN11BattleClass9AddStatusER6BTLACT',
    'clsstatus': '_ZN11BattleClass9ClsStatusER6BTLACT',
    'timer': '_ZN11BattleClass11CalcMyTimerER6BTLACT',
    'apply': '_ZN11BattleClass19ReflectionDamageOneER6BTLACT',
    'settime': '_ZN11BattleClass18SetMagicStatusTimeER6BTLACTiib',
    'equip': '_ZN9GameClass20SetMemberEquipStatusER13MEMBER_STATUS',
    'member': '_ZN11BattleClass15SetMemberStatusER6BTLACTi',
    'equipparam': '_ZN11BattleClass16SetBtlEquipParamER6BTLACT',
    'enemy': '_ZN11BattleClass16SetBtlEnemyParamER6BTLACTiiii',
}

A_GETRAND = '_Z7GetRandv'


def demangle(n):
    """Tiny Itanium demangler for ``_ZN<len>Class<len>MethodE...`` stubs."""
    if not n.startswith('_ZN'):
        return n
    i, parts = 3, []
    while i < len(n) and n[i].isdigit():
        j = i
        while n[j].isdigit():
            j += 1
        ln = int(n[i:j])
        parts.append(n[j:j + ln])
        i = j + ln
    if parts and parts[0] == 'BattleClass':
        parts = parts[1:]
    return '::'.join(parts)


CASES = {}


def case(name):
    def deco(f):
        CASES[name] = f
        return f
    return deco


def run_case(o, name, r):
    """Build one random case, run ARM + model, return (ok, problems, record)."""
    bt, actors, a, t, meta, call_arm = CASES[name](r)
    meta = dict(meta, a=a.party_slot, t=t.party_slot)
    state = V.encode_state(bt, actors)
    addr, used = install(o, bt, actors)
    arm_ret = call_arm(o, addr)
    arm_state = readback(o, actors)
    arm_bc = [o.r32(o.BC + 0x7df0), o.r32(o.BC + 0x7db8), o.r32(o.BC + 0x6ce8)]
    arm_hooks = [demangle(n) for n, _a in o.calls if n not in (A_GETRAND, ISBOTHHAND)]
    exp_actors = {}
    for sl in actors:
        b0 = V.unruns(state['actors'][str(sl)]['b'], A.BTLACT_SIZE)
        m0 = state['actors'][str(sl)]['member']
        exp_actors[str(sl)] = {
            'b': V.changed(b0, arm_state[sl][0]),
            'member': V.changed(V.unruns(m0, A.MEMBER_SIZE), arm_state[sl][1]) if m0 is not None else None}
    expect = {'ret': s32(arm_ret), 'rand_used': len(used), 'bc': arm_bc, 'hooks': arm_hooks,
              'actors': exp_actors}
    vec = {'case': name, 'routine': V.MODEL_CALLS[name][0], 'args': meta, 'state': state, 'expect': expect}
    ok, problems = V.replay(vec)
    return ok, problems, vec


@case('elem')
def _c_elem(r):
    bt, actors, a, t = rand_pair(r)
    elem, phys = rbits(r, 9, 0.25), r.random() < 0.7
    return bt, actors, a, t, {'elem': elem, 'phys': phys}, \
        lambda o, ad: s32(o.call(SYM['elem'], o.BC, ad[t.party_slot], elem, int(phys)))


@case('race')
def _c_race(r):
    bt, actors, a, t = rand_pair(r)
    mask = rbits(r, 9, 0.25)
    return bt, actors, a, t, {'mask': mask}, \
        lambda o, ad: o.call(SYM['race'], o.BC, ad[a.party_slot], ad[t.party_slot], mask)


@case('rev')
def _c_rev(r):
    bt, actors, a, t = rand_pair(r)
    dmg = pick(r, r.randint(0, 9999), r.randint(-500, 500), r.randint(0, 200000))
    phys = r.random() < 0.5
    return bt, actors, a, t, {'dmg': dmg, 'phys': phys}, \
        lambda o, ad: o.call(SYM['rev'], o.BC, ad[a.party_slot], dmg, int(phys))


@case('rangeback')
def _c_rb(r):
    bt, actors, a, t = rand_pair(r)
    if r.random() < 0.2:                         # dual-wield, both hands ranged
        a.dual_armed, a.hand_in_use = 1, -1
        a.hand0_item, a.hand1_item, a.hand0_type, a.hand1_type = 3, 4, 7, 7
        for iid in (3, 4):
            it = bt.items.setdefault(iid, A.Item())
            it.type = 7
            it.flags |= 0x20
    return bt, actors, a, t, {}, lambda o, ad: o.call(SYM['rangeback'], o.BC, ad[a.party_slot]) & 1


@case('hit')
def _c_hit(r):
    bt, actors, a, t = rand_pair(r, 2)
    return bt, actors, a, t, {}, \
        lambda o, ad: o.call(SYM['hit'], o.BC, ad[a.party_slot], ad[t.party_slot]) & 1


@case('crit')
def _c_crit(r):
    bt, actors, a, t = rand_pair(r, 2)
    return bt, actors, a, t, {}, lambda o, ad: o.call(SYM['crit'], o.BC, ad[a.party_slot]) & 1


@case('pdmg')
def _c_pdmg(r):
    bt, actors, a, t = rand_pair(r, 2)
    pct = pick(r, 100, 100, r.randint(-50, 400))
    return bt, actors, a, t, {'pct': pct}, \
        lambda o, ad: s32(o.call(SYM['pdmg'], o.BC, ad[a.party_slot], ad[t.party_slot], pct))


@case('addst')
def _c_addst(r):
    bt, actors, a, t = rand_pair(r, 2)
    return bt, actors, a, t, {}, \
        lambda o, ad: o.call(SYM['addst'], o.BC, ad[a.party_slot], ad[t.party_slot]) & 1


@case('addhp')
def _c_addhp(r):
    bt, actors, a, t = rand_pair(r, 0)
    v = pick(r, r.randint(-9999, 9999), r.randint(-120000, 120000))
    return bt, actors, a, t, {'v': v}, lambda o, ad: o.call(SYM['addhp'], o.BC, ad[t.party_slot], v) * 0


@case('addmp')
def _c_addmp(r):
    bt, actors, a, t = rand_pair(r, 0)
    t.hp_delta = pick(r, r.randint(-20000, 20000), 0)
    v = r.randint(-2000, 2000)
    return bt, actors, a, t, {'v': v}, lambda o, ad: o.call(SYM['addmp'], o.BC, ad[t.party_slot], v) * 0


@case('div')
def _c_div(r):
    bt, actors, a, t = rand_pair(r, 0)
    side, dmg, n = r.randint(0, 1), r.randint(-9999, 99999), r.randint(0, 8)
    return bt, actors, a, t, {'side': side, 'dmg': dmg, 'n': n}, \
        lambda o, ad: s32(o.call(SYM['div'], o.BC, side, dmg, n))


@case('swing')
def _c_swing(r):
    bt, actors, a, t = rand_pair(r, 4)
    heal = r.random() < 0.15
    return bt, actors, a, t, {'heal': heal}, \
        lambda o, ad: o.call(SYM['swing'], o.BC, ad[a.party_slot], ad[t.party_slot], int(heal)) * 0


@case('cparam')
def _c_cparam(r):
    bt, actors, a, t = rand_pair(r, 0)
    idx, k = r.randint(-1, 5), r.randint(0, 8)
    return bt, actors, a, t, {'idx': idx, 'k': k}, \
        lambda o, ad: s32(o.call(SYM['cparam'], o.BC, ad[a.party_slot], idx, k))


@case('mhit')
def _c_mhit(r):
    bt, actors, a, t = rand_pair(r, 2)
    refl = r.random() < 0.3
    return bt, actors, a, t, {'refl': refl}, \
        lambda o, ad: o.call(SYM['mhit'], o.BC, ad[a.party_slot], ad[t.party_slot], int(refl)) & 1


@case('weapon')
def _c_weapon(r):
    bt, actors, a, t = rand_pair(r, 0)
    hand = r.choice([-1, 0, 1])
    return bt, actors, a, t, {'hand': hand}, \
        lambda o, ad: o.call(SYM['weapon'], o.BC, ad[a.party_slot], hand) * 0


@case('mdmg')
def _c_mdmg(r):
    bt, actors, a, t = rand_pair(r, 4, extra=r.randint(0, 3))
    return bt, actors, a, t, {}, \
        lambda o, ad: s32(o.call(SYM['mdmg'], o.BC, ad[a.party_slot], ad[t.party_slot]))


@case('mhp')
def _c_mhp(r):
    bt, actors, a, t = rand_pair(r, 4, extra=r.randint(0, 2))
    mid = a.i32(0x46c)
    return bt, actors, a, t, {}, \
        lambda o, ad: o.call(SYM['mhp'], o.BC, o.magic(mid), ad[a.party_slot], ad[t.party_slot]) * 0


@case('mmp')
def _c_mmp(r):
    bt, actors, a, t = rand_pair(r, 4, extra=r.randint(0, 2))
    mid = a.i32(0x46c)
    return bt, actors, a, t, {}, \
        lambda o, ad: o.call(SYM['mmp'], o.BC, o.magic(mid), ad[a.party_slot], ad[t.party_slot]) * 0


@case('caddst')
def _c_caddst(r):
    bt, actors, a, t = rand_pair(r, 0)
    mask, force = rbits(r, 16, 0.2), r.random() < 0.3
    return bt, actors, a, t, {'mask': mask, 'force': force}, \
        lambda o, ad: o.call(SYM['caddst'], o.BC, mask, ad[t.party_slot], int(force)) & 1


@case('cmstat')
def _c_cmstat(r):
    bt, actors, a, t = rand_pair(r, 2)
    k, tm, n = r.randint(0, 19), r.randint(-3, 60), r.randint(0, 4)
    return bt, actors, a, t, {'k': k, 't_': tm, 'n': n}, \
        lambda o, ad: o.call(SYM['cmstat'], o.BC, ad[t.party_slot], k, tm, n) & 1


@case('setmdmg')
def _c_setmdmg(r):
    bt, actors, a, t = rand_pair(r, 6, extra=r.randint(0, 3))
    return bt, actors, a, t, {}, \
        lambda o, ad: o.call(SYM['setmdmg'], o.BC, ad[a.party_slot], ad[t.party_slot]) * 0


@case('setstat')
def _c_setstat(r):
    bt, actors, a, t = rand_pair(r, 0)
    k, tm = r.randint(0, 19), r.randint(-3, 120)
    return bt, actors, a, t, {'k': k, 't_': tm}, \
        lambda o, ad: o.call(SYM['setstat'], o.BC, ad[t.party_slot], k, tm) & 0xFFFFFFFF


@case('addstatus')
def _c_addstatus(r):
    bt, actors, a, t = rand_pair(r, 3)
    return bt, actors, a, t, {}, lambda o, ad: o.call(SYM['addstatus'], o.BC, ad[t.party_slot]) & 1


@case('clsstatus')
def _c_clsstatus(r):
    bt, actors, a, t = rand_pair(r, 2)
    return bt, actors, a, t, {}, lambda o, ad: o.call(SYM['clsstatus'], o.BC, ad[t.party_slot]) * 0


@case('timer')
def _c_timer(r):
    bt, actors, a, t = rand_pair(r, 0)
    return bt, actors, a, t, {}, lambda o, ad: s32(o.call(SYM['timer'], o.BC, ad[t.party_slot]))


@case('apply')
def _c_apply(r):
    bt, actors, a, t = rand_pair(r, 4)
    return bt, actors, a, t, {}, lambda o, ad: o.call(SYM['apply'], o.BC, ad[t.party_slot]) & 0xFFFFFFFF


@case('settime')
def _c_settime(r):
    bt, actors, a, t = rand_pair(r, 0)
    idx, tm, force = r.randint(0, 17), r.randint(-3, 60), r.random() < 0.3
    return bt, actors, a, t, {'idx': idx, 't_': tm, 'force': force}, \
        lambda o, ad: o.call(SYM['settime'], o.BC, ad[t.party_slot], idx, tm, int(force)) * 0


def rand_equip_item(r, it):
    it.type = pick(r, 1, 2, 5, 9, 15, 16, 17, 19, 20, 22, 23, 0, 24, 25, r.randint(0, 30))
    it.flags = rbits(r, 16, 0.2)
    for k in range(4):
        it.put(0x38 + 2 * k, pick(r, r.randint(0, 120), r.randint(0, 255)), 'u16')
    for k in range(5):
        it.put(0x40 + 2 * k, pick(r, 0, 0, r.randint(-10, 20)), 'i16')
    it.b[0x28] = rbits(r, 8, 0.2)
    for k in range(4):
        it.b[0x29 + k] = rbits(r, 8, 0.15)
    it.b[0x30] = r.randint(0, 100)
    it.b[0x31] = rbits(r, 8, 0.2)
    it.put(0x2e, rbits(r, 16, 0.15), 'u16')
    it.set32(0x34, rbits(r, 18, 0.1))
    it.put(0x4a, pick(r, 0, 0, r.randint(1, 12), 26, 27, 0xffff), 'u16')
    it.put(0x4c, r.randint(-20, 60), 'i16')


class EquipCase:
    """Inputs for SetMemberEquipStatus (shared by the model and the ARM run)."""

    def __init__(self, r):
        self.m = A.Member()
        m = self.m
        m.b[0x114] = r.randint(0, 98)
        m.b[0x33] = r.randint(0, 1)
        m.b[0x34] = r.randint(0, 3)
        for k in range(7):
            m.set32(0x1d4 + 4 * k, pick(r, r.randint(1, 99), r.randint(1, 255), r.randint(100, 9999) if k == 0 else r.randint(1, 999)))
        m.set32(0x118, r.randint(0, 9999))
        m.set32(0x11c, r.randint(0, 999))
        self.items = {}
        for iid in range(1, 25):
            it = A.Item()
            rand_equip_item(r, it)
            self.items[iid] = it
        for s_ in range(5):
            m.put(0x4e + 2 * s_, pick(r, 0, r.randint(1, 24)), 'u16')
        n = r.randint(0, 5)
        m.put(0x310, n, 'u16')
        for i in range(n):
            m.put(0x312 + 2 * i, r.randint(1, 20), 'u16')
        self.abilities = {aid: (rbits(r, 8, 0.2), pick(r, 0, r.randint(0, 20)), pick(r, 0, 0, r.randint(1, 50)),
                                pick(r, 0, 0, r.randint(1, 40))) for aid in range(1, 21)}
        self.flags12c = rbits(r, 8, 0.35)
        self.f124 = rbits(r, 16, 0.1)
        self.mods = {k: r.randint(-5, 30) for k in r.sample(range(32), 4)}
        self.recollect = [r.randint(0, 300) for _ in range(5)]
        self.job_mask = r.getrandbits(32)

    def passive(self, m):
        m.set32(0x124, self.f124)
        m.set32(0x12c, self.flags12c)
        for k, v in self.mods.items():
            m.set32(0x138 + 4 * k, v)


def run_equip_case(o, r):
    c = EquipCase(r)
    o.reset()
    gc = o.GC
    o.w32(gc + 0x343e0, 0)                      # skip the learned-spell pass
    for iid, it in c.items.items():
        o.write(o.item(iid), it.b)
    jt = o.alloc(0x98 * 8)
    o.w64(gc + 0x4ddd0, jt)
    for j in range(8):
        o.w32(jt + j * 0x98 + 0x18, c.job_mask)
    at = o.alloc(0x30 * 32)
    o.w64(gc + 0x34410, at)
    for aid, (mask, flat, pct, cmd) in c.abilities.items():
        o.w8(at + aid * 0x30 + 0x11, mask)
        o.w8(at + aid * 0x30 + 0x12, flat)
        o.w8(at + aid * 0x30 + 0x13, pct)
        o.w8(at + aid * 0x30 + 0x16, cmd)
    for k in range(5):
        o.w32(gc + 0x4deb4 + 4 * k, c.recollect[k])
    maddr = o.member(0)
    o.write(maddr, c.m.b)

    def passive(args):
        pm = A.Member()
        c.passive(pm)
        o.w32(args[1] + 0x124, pm.u32(0x124))
        o.w32(args[1] + 0x12c, pm.u32(0x12c))
        for k in c.mods:
            o.w32(args[1] + 0x138 + 4 * k, pm.u32(0x138 + 4 * k))
        return 0
    o.retval['_ZN9GameClass23SetMemberPassiveAbilityER13MEMBER_STATUS'] = passive
    o.call(SYM['equip'], gc, maddr)
    arm = o.read(maddr, A.MEMBER_SIZE)
    vec = {'case': 'equip', 'routine': 'GameClass::SetMemberEquipStatus',
           'state': {'member': V.runs(c.m.b),
                     'items': {str(k): V.runs(v.b) for k, v in c.items.items()},
                     'abilities': {str(k): list(v) for k, v in c.abilities.items()},
                     'mods': {str(k): v for k, v in c.mods.items()},
                     'f124': c.f124, 'flags12c': c.flags12c, 'recollect': c.recollect,
                     'job_mask': c.job_mask},
           'expect': {'member': V.changed(c.m.b, arm)}}
    ok, probs = V.replay_equip(vec)
    return ok, probs, vec


def run_member_case(o, r):
    c = EquipCase(r)
    bt = A.Battle()
    bt.items = c.items
    m = c.m
    for off in range(0x1f0, 0x264, 4):
        m.set32(off, r.randint(0, 300))
    o.reset()
    idx = r.randint(0, 4)
    o.write(o.member(idx), m.b)
    a = A.Btlact()
    ad = o.actor(0)
    o.call(SYM['member'], o.BC, ad, idx)
    arm = bytearray(o.read(ad, A.BTLACT_SIZE))
    arm[8:16] = bytes(8)
    mine = A.Btlact()
    DV.member_to_btlact(mine, m, idx)
    d = diff_bytes(bytes(arm), mine.bytes())
    ptr_ok = o.r64(ad + 8) == o.member(idx)
    probs = ([f'btlact ' + ' '.join(f'+{x:#x}:{y:#04x}/{z:#04x}' for x, y, z in d)] if d else []) + ([] if ptr_ok else ['+0x8 pointer'])
    return (not probs), probs, c


def run_equipparam_case(o, r):
    c = EquipCase(r)
    bt = A.Battle()
    bt.items = c.items
    o.reset()
    for iid, it in c.items.items():
        o.write(o.item(iid), it.b)
    side = r.randint(0, 1)
    a = A.Btlact()
    a.side = side
    a.member_id = r.randint(0, 3)
    a.present = 1
    if side == 0:
        object.__setattr__(a, 'member', c.m)
        hands = (c.m.get(0x4e, 'i16'), c.m.get(0x50, 'i16'))
        o.write(o.member(a.member_id), c.m.b)
        mp = o.member(a.member_id)
    else:
        mon = A.Monster()
        mon.put(0x4a, pick(r, 0, r.randint(1, 24)), 'u16')
        mon.put(0x4c, pick(r, 0, r.randint(1, 24)), 'u16')
        o.write(o.MON + a.member_id * A.MONSTER_SIZE, mon.b)
        hands = (mon.get(0x4a, 'i16'), mon.get(0x4c, 'i16'))
        mp = 0
    ad = o.actor(0)
    data = bytearray(a.b)
    struct.pack_into('<Q', data, 8, mp)
    o.write(ad, data)
    o.call(SYM['equipparam'], o.BC, ad)
    arm = bytearray(o.read(ad, A.BTLACT_SIZE))
    arm[8:16] = bytes(8)
    DV.btl_equip_param(bt, a, hands)
    mine = bytearray(a.b)
    mine[8:16] = bytes(8)
    d = diff_bytes(bytes(arm), bytes(mine))
    return (not d), ([f'btlact ' + ' '.join(f'+{x:#x}:{y:#04x}/{z:#04x}' for x, y, z in d)] if d else []), c


def run_enemy_case(o, r):
    mon = A.Monster()
    for i in range(8, A.MONSTER_SIZE):
        mon.b[i] = r.getrandbits(8)
    mon.b[0x22], mon.b[0x23] = sorted((r.randint(0, 99), r.randint(0, 99)))[::pick(r, 1, -1)]
    mon.set32(0x0c, r.randint(1, 60000))
    mon.set32(0x14, pick(r, 0, r.randint(1, 5000)))
    mon.put(0x4a, pick(r, 0, r.randint(1, 24)), 'u16')
    mon.put(0x4c, pick(r, 0, r.randint(1, 24)), 'u16')
    c = EquipCase(r)
    bt = A.Battle(A.Rng([r.getrandbits(32) for _ in range(2)]))
    bt.items = c.items
    bt.time_unit = r.randint(1, 300)
    mid = r.randint(0, 3)
    o.reset()
    for iid, it in c.items.items():
        o.write(o.item(iid), it.b)
    o.write(o.MON + mid * A.MONSTER_SIZE, mon.b)
    o.w32(o.BC + 0x7de0, bt.time_unit)
    o.retval['_Z13GetObjManagerv'] = o.alloc(0x40)
    used = o.rand_sequence(bt.rng.raw)
    ad = o.actor(6)
    o.call(SYM['enemy'], o.BC, ad, mid, 0, 0, 0)
    arm = bytearray(o.read(ad, A.BTLACT_SIZE))
    a = A.Btlact()
    DV.enemy_to_btlact(bt, a, mon, mid)
    DV.btl_equip_param(bt, a, (mon.get(0x4a, 'i16'), mon.get(0x4c, 'i16')))
    for k in range(18):
        if (a.u32(0x9c) >> k) & 1:
            ST.set_magic_status(bt, a, k, 10)
    mine = bytearray(a.b)
    # fields the model does not own: pointers, BTLACT::Init defaults, model/anim/position
    skip = set(range(0x8, 0x10)) | set(range(0x628, 0x650)) | set(range(0x650, 0x840))
    diffs = [(i, arm[i], mine[i]) for i in range(0x0, 0x400) if i not in skip and arm[i] != mine[i]]
    probs = []
    if diffs:
        probs.append('btlact ' + ' '.join(f'+{x:#x}:{y:#04x}/{z:#04x}' for x, y, z in diffs[:10]))
    if len(used) != bt.rng.pos:
        probs.append(f'rand arm={len(used)} model={bt.rng.pos}')
    return (not probs), probs, mon


def run_randtgt_case(o, r):
    """BattleClass::SetRandomTarget over a random 13-actor field."""
    bt = A.Battle(A.Rng([r.getrandbits(32) for _ in range(8)]))
    bt.party_count = r.randint(1, 5)
    for iid in range(1, 6):
        it = A.Item()
        it.flags = pick(r, 0, 0x4000, rbits(r, 16, 0.2))
        it.type = 20
        bt.items[iid] = it
    for slot in range(13):
        if r.random() < 0.2:
            continue
        side = 0 if slot < 5 else 1
        x = rand_actor(r, side, slot, member_id=slot)
        x.present = pick(r, 1, 1, 1, 0)
        x.status = pick(r, 0, 0, 0x40, 0x80, rbits(r, 16, 0.1))
        x.state = pick(r, 0, 0, 0x2000000, 0x400, 0x800, 0x20000, rbits(r, 32, 0.05))
        x.row = pick(r, 0, 1)
        if x.member is not None:
            for k in range(5):
                x.member.put(0x4e + 2 * k, pick(r, 0, r.randint(1, 5)), 'i16')
        bt.actors[slot] = x
    side, mask = r.randint(0, 1), rbits(r, 4, 0.3)
    excl = r.choice(list(bt.actors.values())) if bt.actors else None
    addr, used = install(o, bt, bt.actors)
    o.w32(o.syms['g_ActivePartyCount'], bt.party_count)
    o.w64(o.BC + 0x7e90, o.actor(excl.party_slot) if (excl is not None and (mask >> 3) & 1) else 0)
    ret = o.call('_ZN11BattleClass15SetRandomTargetEii', o.BC, side, mask) & 1
    arm = None
    if ret:
        p0 = o.r64(o.BC + 0x7ea0)
        arm = (p0 - o.actor(0)) // BTLACT_SIZE
    got = P.set_random_target(bt, side, mask, excl if (mask >> 3) & 1 else None)
    mine = got.party_slot if got is not None else None
    probs = []
    if (arm if ret else None) != mine:
        probs.append(f'target arm={arm if ret else None} model={mine}')
    if len(used) != bt.rng.pos:
        probs.append(f'rand arm={len(used)} model={bt.rng.pos}')
    return (not probs), probs, None


DERIVE_CASES = {'randtgt': run_randtgt_case, 'equip': run_equip_case, 'member': run_member_case,
                'equipparam': run_equipparam_case, 'enemy': run_enemy_case}


def cmd_diff(o, args):
    names = args.cases.split(',') if args.cases else list(CASES) + list(DERIVE_CASES)
    r = random.Random(args.seed)
    total_bad = 0
    for name in names:
        bad = 0
        first = None
        for i in range(args.n):
            if name in DERIVE_CASES:
                ok, problems, _rec = DERIVE_CASES[name](o, r)
            else:
                ok, problems, _rec = run_case(o, name, r)
            if not ok:
                bad += 1
                if first is None:
                    first = (i, problems)
        total_bad += bad
        print(f'{name:10s} {args.n - bad:6d}/{args.n} match' + (f'   first mismatch #{first[0]}: {first[1][:3]}' if first else ''))
    return total_bad


EXPORT_N = {'swing': 24, 'pdmg': 24, 'mdmg': 24, 'setmdmg': 24, 'apply': 16, 'mhp': 16, 'mmp': 16,
            'addstatus': 16, 'setstat': 16, 'crit': 12, 'hit': 12, 'mhit': 12}


def cmd_export(o, args):
    import hashlib
    r = random.Random(args.seed)
    with open(args.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android battle routines '
                    '(libjniproxy.so arm64, run under Unicorn by tools/battle_oracle.py). '
                    'No game data. Replay: ffd.battle.vectors.replay / replay_equip.',
           'so_sha256': sha, 'seed': args.seed, 'cases': [], 'equip': [], 'loaders': []}
    for name in CASES:
        for _ in range(EXPORT_N.get(name, args.n)):
            ok, probs, vec = run_case(o, name, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out['cases'].append(vec)
    for _ in range(24):
        ok, probs, vec = run_equip_case(o, r)
        if not ok:
            raise SystemExit(f'model disagrees with ARM on equip: {probs}')
        out['equip'].append(vec)
    for which, n, strs in (('item', 54, 2), ('magic', 54, 2), ('monster', 64, 1)):
        for _ in range(6):
            body = bytes(r.getrandbits(8) for _ in range(n))
            st = o.run_loader(which, body, strs)
            out['loaders'].append({'which': which, 'body': body.hex(), 'struct': st.hex()})
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} routine vectors, {len(out['equip'])} equip, "
          f"{len(out['loaders'])} loader")


def cmd_probe(o, args):
    specs = [('item', 54, 2), ('magic', 54, 2), ('monster', 64, 1)]
    result = {}
    for which, n, s in specs:
        base, m = probe_loader(o, which, n, s)
        result[which] = {str(k): [[hex(i), hex(v)] for i, v in d] for k, d in m.items()}
        print(f'== {which}: baseline nonzero =', [(hex(i), b) for i, b in enumerate(base) if b][:12])
        for k, d in m.items():
            print(f'  body[{k:2d}] ->', ' '.join(f'+{i:#04x}={v:#04x}' for i, v in d) or '(unused)')
    if args.json:
        with open(args.json, 'w') as fh:
            json.dump(result, fh, indent=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('probe-loaders')
    p.add_argument('--json')
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=2000)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--cases', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--n', type=int, default=8)
    p.add_argument('--seed', type=int, default=20260921)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'battle_oracle_vectors.json'))
    args = ap.parse_args(argv)
    if not HAVE_DEPS:
        sys.exit('needs `pip install unicorn pyelftools`')
    o = BattleOracle(args.so)
    if args.cmd == 'probe-loaders':
        cmd_probe(o, args)
    elif args.cmd == 'diff':
        sys.exit(1 if cmd_diff(o, args) else 0)
    elif args.cmd == 'export-vectors':
        cmd_export(o, args)


if __name__ == '__main__':
    main()
