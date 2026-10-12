#!/usr/bin/env python3
"""Differential oracle for the equipment rules (``ffd.menus.equip``).

Runs the ORIGINAL routines of the user's own ``libjniproxy.so`` (arm64) under Unicorn on
random synthetic GameClass images (members, items, the bag, the party table, the job and
ability tables) and compares every GameClass byte, the return value and the recorded calls
(sound effects, dialogs, debug prints) with the Python model.  ``SetMemberEquipStatus``,
``AddItem``, ``IsEquip``, ``Equip``, ``MakeSort`` and ``QuickSort`` run natively inside the
composite routines; ``SetMemberPassiveAbility`` is stubbed with the case's
:class:`ffd.menus.equip.Passive`, as in ``tools/battle_oracle.py``.

    python tools/menu_oracle.py diff --n 500
    python tools/menu_oracle.py export-vectors      # tests/fixtures/menu_equip_vectors.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from battle_oracle import BattleOracle, demangle, rand_equip_item  # noqa: E402
from arm_harness import HAVE_DEPS, DEFAULT_SO, HEAP  # noqa: E402
from ffd.battle import actor as A  # noqa: E402
from ffd.menus import equip as E  # noqa: E402
from ffd.menus import vectors as MV  # noqa: E402

NATIVE = ('MATH_', '_ZN9GameClass11GetItemDataEi', '_ZN9GameClass10GetJobDataEi',
          '_ZN9GameClass7AddItemEii', '_ZN9GameClass20SetMemberEquipStatus',
          '_ZN9GameClass20CalcParamLimitAdjustEi', '_ZN9GameClass18GetPartyMemberDataEi',
          '_ZN9GameClass16GetPartyMemberIDEi', '_ZN9GameClass11CalcViewAtcER13MEMBER_STATUS',
          '_ZN9GameClass9QuickSortEPiii', '_ZN9MenuClass7IsEquipEiiib', '_ZN9MenuClass5EquipEiii',
          '_ZN9MenuClass7UnEquipEii', '_ZN9MenuClass8MakeSortEiibi',
          '_ZN9MenuClass14SetEquipStrongEP13MEMBER_STATUS', '_ZN9MenuClass15EquipTakeOffAllEi',
          '_ZN9MenuClass19SetAfterEquipStatusEi', '_ZN9MenuClass20CalcAfterEquipStatusEiii',
          '_ZN9GameClass12GetMemberNumEv', '_ZN9GameClass16GetNextMemberPosEii')

SYM = {
    'isequip': '_ZN9MenuClass7IsEquipEiiib', 'partequip': '_ZN9MenuClass11IsPartEquipEii',
    'bothhand': '_ZN9MenuClass10IsBothHandEii', 'equip': '_ZN9MenuClass5EquipEiii',
    'unequip': '_ZN9MenuClass7UnEquipEii', 'takeoff': '_ZN9MenuClass15EquipTakeOffAllEi',
    'cantakeoff': '_ZN9MenuClass17IsEquipTakeOffAllEi', 'sort': '_ZN9MenuClass8MakeSortEiibi',
    'strong': '_ZN9MenuClass14SetEquipStrongEP13MEMBER_STATUS',
    'strongab': '_ZN9MenuClass24SetEquipStrongForAbilityEP13MEMBER_STATUS',
    'preview': '_ZN9MenuClass20CalcAfterEquipStatusEiii', 'after': '_ZN9MenuClass19SetAfterEquipStatusEi',
    'viewatc': '_ZN9GameClass11CalcViewAtcER13MEMBER_STATUS',
    'remabil': '_ZN9GameClass29CheckRemoveAbilityEquipChangeER13MEMBER_STATUSii',
    'eqabil': '_ZN9GameClass20IsEquipChangeAbilityEi',
    'abil': '_ZN9MenuClass16set_equipAbilityEP13MEMBER_STATUS',
    'abilchg': '_ZN9MenuClass18check_equipAbilityEP13MEMBER_STATUS',
    'screen': '_ZN9MenuClass9EquipFuncEv',
}

PASSIVE = '_ZN9GameClass23SetMemberPassiveAbilityER13MEMBER_STATUS'
MSGTAB = HEAP + 0x1E2000
TOUCH = HEAP + 0x1E3000
#: GameClass words that hold pointers (set by the harness, not part of the image) and the
#: QuickSort work stack (scratch)
MASK = [(0x25338, 16), (0x34398, 8), (0x343c0, 8), (0x34410, 8), (0x4ddd0, 8), (0x4de00, 8),
        (0x199c0, 0x19ec4 - 0x199c0)]
#: debug-print formats -> the model's hook names
PRINTS = {'IsEquip  item err': 'IsEquip item', 'IsEquip  parts err': 'IsEquip parts',
          'IsEquip  chara err': 'IsEquip chara', 'UnEquip  parts err': 'UnEquip parts',
          'SetEquipStrong(': 'SetEquipStrong'}


class MenuOracle(BattleOracle):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE)
        self.world = None
        self.retval[PASSIVE] = self._passive
        self.retval['_ZN9GameClass8_sprintfEPKcz'] = 0
        self.inp = E.Input()
        self.retval['_ZN9GameClass10KeyTriggerEi'] = lambda a: int(bool(a[1] & self.inp.trigger))
        self.retval['_ZN9GameClass9KeyRepeatEi'] = lambda a: int(bool(a[1] & self.inp.repeat))
        self.retval['_ZN9GameClass12IsDialogExecEv'] = lambda a: self.inp.dialog
        self.retval['_ZN9MenuClass22CalcPlayerIconTapIndexEv'] = lambda a: self.inp.icon
        self.retval['_ZN9MenuClass19ChangeCurrentMemberEi'] = lambda a: self.inp.slide
        self.retval['_Z12GetTouchInfov'] = TOUCH

    def _passive(self, args):
        addr = args[1]
        chara = (addr - self.member(0)) // E.MEMBER_SIZE
        p = self.world.passive.get(chara, E.Passive())
        m = A.Member(self.read(addr, E.MEMBER_SIZE))
        p.apply(m)
        self.w32(addr + E.M_TYPES, m.u32(E.M_TYPES))
        self.w32(addr + 0x124, m.u32(0x124))
        self.w32(addr + E.M_FLAGS, m.u32(E.M_FLAGS))
        for k in p.mods:
            self.w32(addr + 0x138 + 4 * k, m.u32(0x138 + 4 * k))
        return 0

    def install(self, w: E.World):
        self.reset()
        self.world = w
        gc = self.GC
        self.write(gc, w.gc)
        jt = self.alloc(len(w.jobs))
        self.write(jt, w.jobs)
        self.w64(gc + E.JOB_PTR, jt)
        at = self.alloc(len(w.abilities))
        self.write(at, w.abilities)
        self.w64(gc + E.ABIL_PTR, at)
        bag = w.bag()
        self.w64(gc + E.BAG_PTRS[0], gc + E.BAG_QTY + E.BAG_STRIDE * bag)
        self.w64(gc + E.BAG_PTRS[1], gc + E.BAG_LIST + E.BAG_STRIDE * bag)
        self.w64(gc + E.MSG_TABLE, MSGTAB)
        for off in (E.MSG_EQUIP_CHANGED, E.MSG_BAG_FULL):
            self.w64(MSGTAB + off, off)
        self.w8(TOUCH + 0x10, self.inp.touch)

    def image(self) -> bytearray:
        b = bytearray(self.read(self.GC, E.GC_SIZE))
        for off, n in MASK:
            b[off:off + n] = bytes(n)
        return b

    def cstr(self, a):
        out = bytearray()
        while len(out) < 80:
            c = self.r8(a + len(out))
            if c == 0:
                break
            out.append(c)
        return out.decode('latin-1')

    def trace(self):
        out = []
        for n, args in self.calls:
            name = demangle(n)
            if name == 'SoundCtrlClass::ReserveSE':
                out.append(['SE', self.s32(args[1])])
            elif name == 'GameClass::StartDialog':
                out.append(['Dialog', self.s32(args[3])])
            elif name == 'MenuClass::ResetWidget':
                out.append(['ResetWidget'])
            elif name == 'MenuClass::MoveSlide':
                out.append(['MoveSlide'])
            elif name == 'GameClass::ReserveSoft':
                out.append(['ReserveSoft', self.s32(args[1]), self.s32(args[2])])
            elif name == 'GameClass::SetRemainDialog':
                out.append(['SetRemainDialog', args[1] & 0xFF])
            elif name == 'GameClass::_sprintf':
                fmt = self.cstr(args[1])
                key = next((v for k, v in PRINTS.items() if fmt.startswith(k)), fmt)
                out.append(['print', key, self.s32(args[2])])
        return out


# ------------------------------------------------------------ generators ---

def pick(r, *opts):
    return r.choice(opts)


def rbits(r, n, p):
    return sum(1 << k for k in range(n) if r.random() < p)


TYPES = [1, 2, 3, 5, 7, 9, 12, 14, 15, 0x10, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x17,
         0x19, 0, 0x18, 0x1a]


def rand_item(r, it: A.Item, weapons_bias=False):
    rand_equip_item(r, it)
    if weapons_bias and r.random() < 0.6:
        it.type = r.choice([1, 2, 3, 5, 9, 14, 0x10])
    else:
        it.type = r.choice(TYPES)
    it.flags = r.choice([0, 0, 0, 1, 2, 4, 4, 3, 5, 6, 7, rbits(r, 16, 0.2)])
    it.job_mask = r.choice([0, 0, 0, rbits(r, 24, 0.5), 1 << r.randint(0, 23), 0xffffff])
    hi = r.random() < 0.15
    for k in range(4):
        it.put(0x38 + 2 * k, r.choice([0, r.randint(0, 255), r.randint(0, 255), r.choice([10, 20, 30]),
                                       r.randint(8, 11), r.randint(8, 11),
                                       r.randint(256, 400) if hi else 7, -r.randint(1, 50) if hi else 9]),
               'i16')


def rand_world(r, n_members=None, weapons_bias=False):
    w = E.World()
    gc = w.gc
    bag = r.choice([0, 0, 0, 1, 2])
    struct.pack_into('<i', gc, E.BAG_NO, bag)
    ids = sorted(r.sample(range(1, 0x280), r.randint(6, 26)))
    for iid in ids:
        it = A.Item()
        rand_item(r, it, weapons_bias)
        gc[E.ITEMS + E.ITEM_SIZE * iid:E.ITEMS + E.ITEM_SIZE * (iid + 1)] = it.b
    free = list(range(0, 60))
    r.shuffle(free)
    for iid in ids:
        n = r.choice([0, 1, 1, 2, r.randint(1, 99), 97, 98, 99])
        w.set_count(iid, n)
        if (n > 0) != (r.random() < 0.04):                  # rarely inconsistent
            w.set_bag_slot(free.pop(), iid)
    # jobs and abilities
    for j in range(24):
        struct.pack_into('<I', w.jobs, E.JOB_SIZE * j + E.JOB_TYPES,
                         r.choice([0xffffffff, rbits(r, 32, 0.6), rbits(r, 32, 0.3), 0]))
        w.jobs[E.JOB_SIZE * j + E.JOB_CLASS] = r.choice([0, r.randint(0, 22), r.randint(0, 31)])
    for aid in range(1, 64):
        a = E.ABIL_SIZE * aid
        w.abilities[a + E.A_COST] = r.choice([0, 1, 1, 2, 3])
        w.abilities[a + E.A_STATMASK] = rbits(r, 8, 0.2)
        w.abilities[a + E.A_FLAT] = r.choice([0, r.randint(0, 20)])
        w.abilities[a + E.A_PCT] = r.choice([0, 0, r.randint(1, 50)])
        w.abilities[a + E.A_CMD] = r.choice([0, 0, r.randint(1, 40)])
        struct.pack_into('<H', w.abilities, a + E.A_EQUIP, r.choice([0, 0, 0, r.randint(1, 7), rbits(r, 16, 0.2)]))
    # members
    k = n_members or r.choice([1, 1, 2, 3])
    charas = r.sample(range(0x18), k)
    eq_pool = ids + [0, 0, 0]
    for c in charas:
        o = w.m(c)
        m = A.Member()
        m.b[E.M_INDEX] = c
        m.b[E.M_HAND] = r.choice([0, 1, 1, 0, 2])
        m.b[E.M_JOB] = r.randint(0, 23)
        m.b[E.M_LEVEL] = r.choice([r.randint(0, 98), 0xff, r.randint(0x80, 0xfe)] if r.random() < 0.1 else [r.randint(0, 98)])
        for kk in range(7):
            m.set32(0x1d4 + 4 * kk, r.choice([r.randint(1, 99), r.randint(1, 255),
                                              r.randint(100, 9999) if kk == 0 else r.randint(1, 999)]))
        m.set32(E.M_HP, r.randint(0, 9999))
        m.set32(E.M_MP, r.randint(0, 999))
        for s in range(5):
            m.put(E.M_EQUIP + 2 * s, r.choice(eq_pool), 'i16')
        m.set32(E.M_LOCK, r.choice([0, 0, 0, rbits(r, 5, 0.25), r.getrandbits(32)]))
        n = r.randint(0, 4)
        m.put(0x310, n, 'u16')
        for i in range(n):
            m.put(0x312 + 2 * i, r.randint(1, 20), 'u16')
        ns = r.randint(0, 6)
        m.put(E.M_SLOTS, ns, 'i16')
        for i in range(ns + 1):
            m.put(E.M_ABIL + 2 * i, r.choice([0, r.randint(1, 63), r.randint(1, 63), 0xffff]), 'u16')
        if r.random() < 0.3:
            for kk in range(13):
                m.set32(E.M_STATS + 4 * kk, r.randint(0, 999))
        gc[o:o + E.MEMBER_SIZE] = m.b
        p = w.passive[c] = E.Passive(
            types=r.choice([0, 0, rbits(r, 24, 0.2), 1 << 15]),
            f124=rbits(r, 16, 0.1),
            f12c=r.choice([0, 0, 2, 4, 4, 6, r.randint(0, 7), rbits(r, 8, 0.35)]),
            mods={kk: r.randint(-5, 30) for kk in r.sample(range(32), r.randint(0, 3))},
            item_f12c={iid: r.choice([2, 4, 1]) for iid in r.sample(ids, r.randint(0, 2))})
        # +0x128 / +0x12c as the last SetMemberEquipStatus left them (mostly)
        if r.random() < 0.8:
            types = struct.unpack_from('<I', w.jobs, E.JOB_SIZE * m.b[E.M_JOB] + E.JOB_TYPES)[0] | p.types
            f = p.f12c
            for s_ in range(5):
                f |= p.item_f12c.get(w.slot(c, s_), 0)
        else:
            types, f = r.getrandbits(32), rbits(r, 8, 0.3)
        struct.pack_into('<II', gc, o + E.M_TYPES, types, f)
    # party
    side = r.randint(0, 1)
    struct.pack_into('<i', gc, E.PARTY_NO, side)
    for s in range(2):
        tab = [-1] * 8
        pos = r.sample(range(8), min(8, len(charas)))
        for p, c in zip(pos, charas):
            tab[p] = c
        struct.pack_into('<8i', gc, E.PARTY + 0x20 * s, *tab)
    for kk in range(5):
        struct.pack_into('<i', gc, E.RECOLLECT + 4 * kk, r.randint(0, 300))
    # the equipment list's stale state
    struct.pack_into('<i', gc, E.L_COUNT, r.randint(0, 5))
    struct.pack_into('<20I', gc, E.L_BITS, *[r.choice([0, 0, r.getrandbits(32)]) for _ in range(20)])
    w.set_menu32(E.MN_BAGFULL, r.choice([0, 0, 1]))
    w.set_menu32(E.MN_ABIL_SNAPSHOT, r.choice([0, r.randint(0, 7), 9]))
    return w, charas


def party_pos(w, chara):
    side = struct.unpack_from('<i', w.gc, E.PARTY_NO)[0]
    tab = struct.unpack_from('<8i', w.gc, E.PARTY + 0x20 * side)
    return tab.index(chara)


# -------------------------------------------------------------- cases ---

def _run(o, name, w, args, call):
    state = MV.encode_world(w)
    before = bytearray(w.gc)
    o.install(w)
    ret = call()
    _routine, kind, _fn = MV.CALLS[name]
    exp = {'gc': MV.changed(before, o.image()), 'ret': MV.ret_value(kind, ret), 'hooks': o.trace()}
    vec = {'case': name, 'routine': MV.CALLS[name][0], 'args': args, 'state': state, 'expect': exp}
    ok, probs = MV.replay(vec)
    return ok, probs, vec


def _any_item(r, w):
    ids = [i for i in range(1, 0x280) if w.gc[E.ITEMS + E.ITEM_SIZE * i + E.I_TYPE] or w.count(i)]
    return r.choice(ids + [r.choice(ids or [1]), r.randint(1, 0x27f)] + ([0, 0x280, -1, 0x7fff] if r.random() < 0.1 else []))


def case_isequip(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch) if r.random() < 0.95 else r.choice([0x18, -1, 100])
    item, part, battle = _any_item(r, w), r.choice([0, 0, 1, 1, 2, 3, 4] + ([5, -1] if r.random() < 0.1 else [])), r.randint(0, 1)
    if 0 <= part < 5 and 0 <= c < 0x18 and r.random() < 0.5:     # an item of the right kind
        kinds = {0: range(1, 0x11), 1: range(1, 0x11), 2: (0x11, 0x12, 0x13), 3: (0x14, 0x15, 0x16), 4: (0x17,)}[part]
        fit = [i for i in range(1, 0x280) if w.itype(i) in kinds]
        item = r.choice(fit) if fit else item
    a = {'item': item, 'part': part, 'chara': c, 'battle': battle}
    return _run(o, 'isequip', w, a, lambda: o.call(SYM['isequip'], o.GC + E.MENU, item, part, c, battle))


def case_partequip(o, r):
    w, ch = rand_world(r)
    c, part = r.choice(ch), r.randint(0, 4)
    return _run(o, 'partequip', w, {'part': part, 'chara': c},
                lambda: o.call(SYM['partequip'], o.GC + E.MENU, part, c))


def case_bothhand(o, r):
    w, ch = rand_world(r)
    c, part = r.choice(ch), r.choice([0, 1, 0, 1, 2, 4])
    return _run(o, 'bothhand', w, {'part': part, 'chara': c},
                lambda: o.call(SYM['bothhand'], o.GC + E.MENU, part, c))


def case_equip(o, r):
    w, ch = rand_world(r, weapons_bias=r.random() < 0.5)
    c = r.choice(ch)
    part = r.choice([0, 0, 1, 1, 2, 3, 4])
    cands = [i for i in range(1, 0x280) if E.is_equip(E.World(w.gc, w.jobs, w.abilities), i, part, c)]
    item = r.choice(cands) if cands and r.random() < 0.8 else _any_item(r, w)
    if 0 < item < 0x280 and r.random() < 0.15:          # allowed, but none in the bag
        w.set_count(item, 0)
    return _run(o, 'equip', w, {'item': item, 'part': part, 'chara': c},
                lambda: o.call(SYM['equip'], o.GC + E.MENU, item, part, c))


def case_unequip(o, r):
    w, ch = rand_world(r)
    c, part = r.choice(ch), r.choice([0, 1, 2, 3, 4, 4] + ([5] if r.random() < 0.1 else []))
    return _run(o, 'unequip', w, {'part': part, 'chara': c},
                lambda: o.call(SYM['unequip'], o.GC + E.MENU, part, c))


def _same_in_both_hands(r, w, c):
    """The same item in both hands with a stack of 97 / 98 (the Remove all threshold)."""
    it = w.slot(c, 0)
    if it > 0 and r.random() < 0.35:
        w.set_slot(c, 1, it)
        w.set_count(it, r.choice([97, 98, 98]))


def case_takeoff(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch)
    _same_in_both_hands(r, w, c)
    pos = party_pos(w, c)
    return _run(o, 'takeoff', w, {'pos': pos}, lambda: o.call(SYM['takeoff'], o.GC + E.MENU, pos))


def case_cantakeoff(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch)
    _same_in_both_hands(r, w, c)
    return _run(o, 'cantakeoff', w, {'chara': c}, lambda: o.call(SYM['cantakeoff'], o.GC + E.MENU, c))


def case_sort(o, r):
    w, ch = rand_world(r, weapons_bias=r.random() < 0.5)
    c, part = r.choice(ch), r.choice([0, 0, 1, 1, 2, 3, 4])
    rem, flags = r.randint(0, 1), r.choice([0, 1, 2, 5, r.randint(0, 7)])
    return _run(o, 'sort', w, {'part': part, 'chara': c, 'remove': rem, 'flags': flags},
                lambda: o.call(SYM['sort'], o.GC + E.MENU, part, c, rem, flags))


def _dual_boundary(r, w, c):
    """A two-hander of power 3m and a stack of one-handers of power 2m (3/4 of the pair = 3m
    exactly), everything else weaker, both hands free: Optimal must keep the pair."""
    m = r.randint(5, 40)
    w.passive[c].f12c |= 4
    w.passive[c].types |= 1
    for i in range(1, 0x280):
        if 1 <= w.itype(i) <= 15:
            struct.pack_into('<h', w.gc, E.ITEMS + E.ITEM_SIZE * i + E.I_SORT, r.randint(0, 2 * m - 1))
    free = [i for i in range(1, 0x280) if not any(w.gc[E.ITEMS + E.ITEM_SIZE * i:E.ITEMS + E.ITEM_SIZE * (i + 1)])
            and w.count(i) == 0]
    th, oh = r.sample(free, 2)
    for iid, flags, power, n in ((th, 1, 3 * m + r.choice([0, 0, 1, -1]), 1), (oh, 6, 2 * m, 2)):
        o = E.ITEMS + E.ITEM_SIZE * iid
        w.gc[o + E.I_TYPE] = 1
        struct.pack_into('<H', w.gc, o + E.I_FLAGS, flags)
        struct.pack_into('<h', w.gc, o + E.I_SORT, power)
        w.set_count(iid, n)
        k = next(k for k in range(E.BAG_SLOTS) if w.bag_slot(k) == 0)
        w.set_bag_slot(k, iid)
    mo = w.m(c)
    struct.pack_into('<I', w.gc, mo + E.M_LOCK, struct.unpack_from('<I', w.gc, mo + E.M_LOCK)[0] & ~3)
    w.set_slot(c, 0, 0)
    w.set_slot(c, 1, 0)


def case_strong(o, r):
    w, ch = rand_world(r, weapons_bias=True)
    c = r.choice(ch)
    if r.random() < 0.4:                              # make dual wield likely
        w.passive[c].f12c |= 4
    if r.random() < 0.15:                             # the Dual Wield pair rule at its boundary
        _dual_boundary(r, w, c)
    if r.random() < 0.2:                              # left-handed with one hand locked (lock-bit quirk)
        mo = w.m(c)
        w.gc[mo + E.M_HAND] = 1
        struct.pack_into('<I', w.gc, mo + E.M_LOCK, r.choice([1, 2]))
    if r.random() < 0.85:                             # mostly not refused by a full stack
        for p in range(5):
            it = w.slot(c, p)
            if it > 0 and w.count(it) > 98:
                w.set_count(it, r.randint(0, 98))
    return _run(o, 'strong', w, {'chara': c}, lambda: o.call(SYM['strong'], o.GC + E.MENU, o.member(c)))


def case_strongab(o, r):
    w, ch = rand_world(r, weapons_bias=True)
    c = r.choice(ch)
    w.set_menu32(0x38, party_pos(w, c))
    return _run(o, 'strongab', w, {'chara': c}, lambda: o.call(SYM['strongab'], o.GC + E.MENU, o.member(c)))


def case_preview(o, r):
    w, ch = rand_world(r)
    c, part = r.choice(ch), r.choice([0, 0, 1, 1, 2, 3, 4])
    item = r.choice([0, _any_item(r, w), _any_item(r, w)])
    item = item if 0 <= item < 0x280 else 0
    return _run(o, 'preview', w, {'chara': c, 'part': part, 'item': item},
                lambda: o.call(SYM['preview'], o.GC + E.MENU, c, part, item))


def case_after(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch)
    o_ = w.m(c)
    for k in range(13):
        struct.pack_into('<i', w.gc, o_ + E.M_STATS + 4 * k, r.choice([r.randint(0, 999), r.randint(-50, 99999)]))
    return _run(o, 'after', w, {'chara': c}, lambda: o.call(SYM['after'], o.GC + E.MENU, c))


def case_viewatc(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch)
    o_ = w.m(c)
    struct.pack_into('<i', w.gc, o_ + E.M_STR, r.choice([r.randint(0, 99), r.randint(100, 255), r.randint(-9, 2000)]))
    struct.pack_into('<i', w.gc, o_ + E.M_ATK, r.choice([r.randint(0, 999), r.randint(-99, 99999)]))
    w.gc[o_ + E.M_LEVEL] = r.choice([r.randint(0, 98), r.randint(0, 255)])
    return _run(o, 'viewatc', w, {'chara': c}, lambda: o.call(SYM['viewatc'], o.GC, o.member(c)))


def case_remabil(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch)
    slot, aid = r.choice([0, 1, 2, 3, r.randint(-2, 7)]), r.choice([r.randint(1, 63), 0, -1])
    return _run(o, 'remabil', w, {'chara': c, 'slot': slot, 'aid': aid},
                lambda: o.call(SYM['remabil'], o.GC, o.member(c), slot, aid))


def case_eqabil(o, r):
    w, _ch = rand_world(r)
    aid = r.choice([r.randint(1, 63), 0, -3])
    return _run(o, 'eqabil', w, {'aid': aid}, lambda: o.call(SYM['eqabil'], o.GC, aid))


def case_abil(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch)
    return _run(o, 'abil', w, {'chara': c}, lambda: o.call(SYM['abil'], o.GC + E.MENU, o.member(c)))


def case_abilchg(o, r):
    w, ch = rand_world(r)
    c = r.choice(ch)
    return _run(o, 'abilchg', w, {'chara': c}, lambda: o.call(SYM['abilchg'], o.GC + E.MENU, o.member(c)))


def case_screen(o, r):
    w, ch = rand_world(r, n_members=r.choice([1, 2, 3, 3]), weapons_bias=r.random() < 0.5)
    c = r.choice(ch)
    pos = party_pos(w, c)
    state = r.choice([0, 1, 1, 1, 2, 2, 2, 2, 10, 11, 3])
    part = r.randint(0, 4)
    w.set_menu32(E.MN_PARTY, pos)
    w.set_menu32(E.MN_PART, part)
    w.set_menu32(E.MN_SORT, r.randint(0, 2))
    w.set_menu32(E.MN_MODE, r.choice([5, 5, 5, 0, 3]))
    w.set_menu32(E.MN_VIEWONLY, r.choice([0, 0, 0, 0, 1]))
    w.set_menu32(E.MN_STATE, state)
    E.make_sort(w, part, c, True, E.EQUIP_SORT_FLAGS[w.menu32(E.MN_SORT) + 3 * part])
    n = struct.unpack_from('<i', w.gc, E.L_COUNT)[0]
    cur = r.randint(0, max(0, n - 1))
    struct.pack_into('<ii', w.gc, E.L_CURSOR, cur, cur)
    w.set_menu32(E.MN_POS, r.choice([cur, cur, r.randint(0, max(0, n - 1))]))
    w.set_menu32(E.MN_ROWS, n)
    w.set_menu32(E.MN_ROW_H, r.choice([0, 40, 44]))
    w.set_menu32(E.MN_VIEW_H, r.choice([0, 132, 200]))
    rh = w.menu32(E.MN_ROW_H)
    w.set_menu32(E.MN_SCROLL, r.choice([0, 0, r.randint(0, 400), rh * max(0, cur - 1), rh * (cur + 1),
                                        rh * (cur + 2) - w.menu32(E.MN_VIEW_H)]))
    w.set_menu32(E.MN_SWIPE, r.choice([0, 0, 0, 4]))
    w.set_menu32(E.MN_SWIPE_DIR, r.choice([1, -1, 0]))
    struct.pack_into('<I', w.gc, E.MENU_FLAGS, r.choice([0, 0, 2, r.getrandbits(8)]))
    for k in range(13):
        w.set_menu32(E.MN_NOW + 4 * k, r.randint(0, 999))
        w.set_menu32(E.MN_AFTER + 4 * k, r.randint(0, 999))
    if r.random() < 0.3:                          # a full stack for the equipped items
        for p in range(5):
            it = w.slot(c, p)
            if it > 0:
                w.set_count(it, 99)
    tap = r.choice([0, 0, 0, E.B_SORT, E.B_BACK, E.B_OPTIMAL, E.B_REMOVE_ALL, E.B_PART + r.randint(0, 4),
                    E.B_ROW + r.randint(0, max(0, n)), E.B_ROW + cur, r.randint(0, 30000)])
    if tap >= E.B_PART and tap < E.B_ROW and tap - E.B_PART >= 5:
        tap = 0
    w.set_menu32(E.MN_TAP, tap)
    side = struct.unpack_from('<i', w.gc, E.PARTY_NO)[0]
    tab = struct.unpack_from('<8i', w.gc, E.PARTY + 0x20 * side)
    occupied = [k for k in range(8) if tab[k] != -1]
    inp = E.Input(repeat=r.choice([0, 0, 0, E.K_UP, E.K_DOWN, E.K_PREV, E.K_NEXT, E.K_UP | E.K_NEXT]),
                  trigger=r.choice([0, 0, E.K_OK, E.K_CANCEL, E.K_SORT, E.K_OK | E.K_CANCEL, 0x200]),
                  touch=r.choice([0, 0, 1]), icon=r.choice([-1, -1, -1, r.choice(occupied)]),
                  slide=r.choice([0, 0, 0, 1, -1]), dialog=int(r.random() < 0.05))
    scenario = r.random()
    if scenario < 0.2:                            # the part state's Optimal / Remove all buttons
        w.set_menu32(E.MN_STATE, r.choice([1, 1, 10]))
        w.set_menu32(E.MN_TAP, r.choice([E.B_OPTIMAL, E.B_REMOVE_ALL]))
        inp = E.Input(trigger=r.choice([0, 0, 0x200]), touch=1, icon=-1)
    elif scenario < 0.4:                          # choosing from the list
        w.set_menu32(E.MN_STATE, r.choice([2, 2, 11]))
        w.set_menu32(E.MN_TAP, r.choice([0, 0, E.B_ROW + cur]))
        inp = E.Input(trigger=r.choice([E.K_OK, E.K_OK, 0]), touch=1, icon=-1)
    elif scenario < 0.5:                          # switching member
        w.set_menu32(E.MN_STATE, 1)
        w.set_menu32(E.MN_TAP, 0)
        inp = E.Input(repeat=r.choice([E.K_PREV, E.K_NEXT, 0, 0]), icon=r.choice([-1, r.choice(occupied)]),
                      slide=r.choice([0, 1, -1]))
    o.inp = inp
    a = {'repeat': inp.repeat, 'trigger': inp.trigger, 'touch': inp.touch, 'icon': inp.icon,
         'slide': inp.slide, 'dialog': inp.dialog}
    return _run(o, 'screen', w, a, lambda: o.call(SYM['screen'], o.GC + E.MENU))


CASES = {'isequip': case_isequip, 'partequip': case_partequip, 'bothhand': case_bothhand,
         'equip': case_equip, 'unequip': case_unequip, 'takeoff': case_takeoff,
         'cantakeoff': case_cantakeoff, 'sort': case_sort, 'strong': case_strong,
         'strongab': case_strongab, 'preview': case_preview, 'after': case_after,
         'viewatc': case_viewatc, 'remabil': case_remabil, 'eqabil': case_eqabil,
         'abil': case_abil, 'abilchg': case_abilchg, 'screen': case_screen}
EXPORT_N = {'isequip': 24, 'equip': 30, 'sort': 16, 'strong': 30, 'strongab': 8, 'preview': 12,
            'takeoff': 10, 'cantakeoff': 8, 'unequip': 10, 'partequip': 6, 'bothhand': 6,
            'after': 4, 'viewatc': 6, 'remabil': 8, 'eqabil': 4, 'abil': 3, 'abilchg': 3, 'screen': 60}


def cmd_diff(o, args):
    names = args.cases.split(',') if args.cases else list(CASES)
    r = random.Random(args.seed)
    bad_total = 0
    for name in names:
        bad, first = 0, None
        for i in range(args.n):
            ok, probs, _v = CASES[name](o, r)
            if not ok:
                bad += 1
                first = first or (i, probs)
        bad_total += bad
        print(f'{name:12s} {args.n - bad:6d}/{args.n} match'
              + (f'   first mismatch #{first[0]}: {first[1][:3]}' if first else ''), flush=True)
    return bad_total


def cmd_export(o, args):
    r = random.Random(args.seed)
    with open(args.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': MV.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android equipment routines '
                    '(libjniproxy.so arm64 under Unicorn, tools/menu_oracle.py). No game data. '
                    'Replay: ffd.menus.vectors.replay.',
           'so_sha256': sha, 'seed': args.seed, 'cases': []}
    for name, fn in CASES.items():
        for _ in range(EXPORT_N.get(name, 4)):
            ok, probs, vec = fn(o, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out['cases'].append(vec)
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} vectors")


# ------------------------------------------------- engine projection ---

#: cases an engine without a GameClass image / SetMemberEquipStatus can replay
ENGINE_CASES = ('isequip', 'partequip', 'bothhand', 'equip', 'unequip', 'takeoff', 'cantakeoff',
                'sort', 'strong', 'strongab', 'viewatc', 'screen')
SCREEN_WORDS = (E.MN_MODE, E.MN_VIEWONLY, E.MN_PART, E.MN_POS, E.MN_PARTY, E.MN_STATE,
                E.MN_TAKEOFF_FAILED, E.MN_SORT, E.MN_TAP, E.MN_SWIPE, E.MN_SWIPE_DIR, E.MN_SCROLL,
                E.MN_ROWS, E.MN_ROW_H, E.MN_VIEW_H)


def _i32(b, o):
    return struct.unpack_from('<i', b, o)[0]


def project_state(gc: bytes, case: str, args: dict) -> dict:
    """The engine-level view of a GameClass image (``contract_equipment.md`` §4)."""
    w = E.World(gc)
    members = []
    for c in range(E.MEMBERS):
        o = w.m(c)
        if not any(gc[o:o + E.MEMBER_SIZE]):
            continue
        members.append([c, struct.unpack_from('<b', gc, o + E.M_INDEX)[0], gc[o + E.M_HAND], gc[o + E.M_JOB]]
                       + [w.slot(c, k) for k in range(5)]
                       + [struct.unpack_from('<I', gc, o + off)[0] for off in (E.M_LOCK, E.M_TYPES, E.M_FLAGS)])
    side = _i32(gc, E.PARTY_NO)
    n = _i32(gc, E.L_COUNT)
    out = {'members': members,
           'count': [[i, w.count(i)] for i in range(E.ITEM_COUNT) if w.count(i)],
           'bag': [[k, w.bag_slot(k)] for k in range(E.BAG_SLOTS) if w.bag_slot(k)],
           'party': list(struct.unpack_from('<8i', gc, E.PARTY + 0x20 * side)),
           'bagfull': w.menu32(E.MN_BAGFULL),
           'list': {'mode': _i32(gc, E.L_MODE), 'count': n,
                    'ids': [_i32(gc, E.L_IDS + 4 * p) for p in range(max(0, min(n, E.BAG_SLOTS + 1)))],
                    'cur': _i32(gc, E.L_CURSOR), 'cur2': _i32(gc, E.L_CURSOR2), 'top': _i32(gc, E.L_TOP),
                    'top2': _i32(gc, E.L_TOP2), 'sel': _i32(gc, E.L_SEL),
                    'bits': list(struct.unpack_from('<20I', gc, E.L_BITS))},
           'screen': [w.menu32(off) for off in SCREEN_WORDS] + [struct.unpack_from('<I', gc, E.MENU_FLAGS)[0]]}
    if case == 'viewatc':
        o = w.m(args['chara'])
        out['viewatc'] = [_i32(gc, o + E.M_STR), gc[o + E.M_LEVEL], _i32(gc, o + E.M_ATK)]
    return out


def project_vector(vec: dict) -> dict:
    from ffd.battle.vectors import unruns
    st = vec['state']
    before = unruns(st['gc'], E.GC_SIZE)
    after = bytearray(before)
    for off, hx in vec['expect']['gc']:
        b = bytes.fromhex(hx)
        after[off:off + len(b)] = b
    w = MV.decode_world(st)
    items = []
    for i in range(E.ITEM_COUNT):
        rec = [w.itype(i), w.iflags(i), w.ijobs(i)] + [w.istat(i, k) for k in range(4)]
        if any(rec):
            items.append([i] + rec)
    jobs = [[struct.unpack_from('<I', w.jobs, E.JOB_SIZE * j + E.JOB_TYPES)[0], w.jobs[E.JOB_SIZE * j + E.JOB_CLASS]]
            for j in range(len(w.jobs) // E.JOB_SIZE)]
    passive = {str(c): [p.types, p.f12c, [[k, v] for k, v in sorted(p.item_f12c.items())]]
               for c, p in sorted(w.passive.items())}
    return {'case': vec['case'], 'args': vec['args'], 'items': items, 'jobs': jobs, 'passive': passive,
            'before': project_state(before, vec['case'], vec['args']),
            'after': project_state(after, vec['case'], vec['args']),
            'ret': vec['expect']['ret'], 'hooks': vec['expect']['hooks']}


def cmd_export_engine(args):
    with open(args.fixture, 'rb') as fh:
        raw = fh.read()
    data = json.loads(raw)
    from ffd import __version__
    out = {'schema': 'ffsmith.menus.equip/1',
           'about': 'Engine-level projection of FFOracle menu_equip_vectors.json (synthetic; '
                    'docs/development/contract_equipment.md section 4). Generated by '
                    'tools/menu_oracle.py export-engine; do not edit.',
           'source': {'fixture': os.path.basename(args.fixture), 'sha256': hashlib.sha256(raw).hexdigest(),
                      'fforacle': __version__, 'schema': data['schema'], 'so_sha256': data['so_sha256']},
           'records': [project_vector(v) for v in data['cases'] if v['case'] in ENGINE_CASES]}
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['records'])} records")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=300)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--cases', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20261012)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'menu_equip_vectors.json'))
    p = sub.add_parser('export-engine', help='project the vectors for an engine (no ARM needed)')
    p.add_argument('--fixture', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                     'menu_equip_vectors.json'))
    p.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    if args.cmd == 'export-engine':
        cmd_export_engine(args)
        return
    if not HAVE_DEPS:
        sys.exit('needs `pip install unicorn pyelftools`')
    o = MenuOracle(args.so)
    if args.cmd == 'diff':
        sys.exit(1 if cmd_diff(o, args) else 0)
    cmd_export(o, args)


if __name__ == '__main__':
    main()
