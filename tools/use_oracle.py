#!/usr/bin/env python3
"""Differential oracle for field item and magic use (``ffd.menus.use``).

Runs the ORIGINAL routines of the user's own ``libjniproxy.so`` (arm64) under Unicorn on
random synthetic GameClass images (the equipment oracle's members, items, bag, party, job and
ability tables, plus a synthetic magic table, command table, field command list and spell
links) and compares every GameClass byte, the return value, the recorded calls (sound
effects, dialogs, item events, job-status and model reloads, debug prints), the number of
``GetRand`` values used and the command list with the Python model.

Native inside the composite routines: ``AddHitPoint`` / ``AddMagicPoint`` / ``AddMax*``,
``UseMagic`` (in ``ItemEffect``), ``SetMemberEquipStatus`` (``SetMemberPassiveAbility``
stubbed as in ``tools/menu_oracle.py``), ``GameClass::Rand`` over a ``GetRand`` sequence,
``CalcTargetDivDamage``, ``AddItem``, ``MakeListToCommand``, ``IsMagicLearn``, ``QuickSort``,
``GetNextMemberPos``, ``IsListSelect``, ``CalcItemListSelectCount``, ``SortItem``.  Stubbed
and recorded: ``SetJobStatus``, ``CallItemEvent``, ``ReadPlayerJobModel``, ``StartDialog``,
the widgets.  ``IsSaveEnabled`` / ``IsTeleportEnabled`` / ``GetDialogResult`` answer from the
case.

    python tools/use_oracle.py diff --n 400
    python tools/use_oracle.py export-vectors      # tests/fixtures/menu_use_vectors.json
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

import menu_oracle as MO  # noqa: E402
from battle_oracle import demangle  # noqa: E402
from arm_harness import HAVE_DEPS, DEFAULT_SO, HEAP  # noqa: E402
from ffd.menus import equip as E  # noqa: E402
from ffd.menus import use as U  # noqa: E402
from ffd.menus import use_vectors as UV  # noqa: E402

NATIVE = MO.NATIVE + (
    '_ZN9GameClass11AddHitPointEii', '_ZN9GameClass13AddMagicPointEii',
    '_ZN9GameClass14AddMaxHitPointEii', '_ZN9GameClass16AddMaxMagicPointEii',
    '_ZN9MenuClass8UseMagicEib', '_ZN9MenuClass10ItemEffectEP9ITEM_DATAii',
    '_ZN9GameClass4RandEi', '_ZN11BattleClass19CalcTargetDivDamageEiii',
    '_ZN9GameClass10GetMgcDataEi', '_ZN9GameClass17MakeListToCommandER13MEMBER_STATUSibb',
    '_ZN9GameClass12IsMagicLearnER13MEMBER_STATUSi', '_ZN9GameClass12IsMagicLearnEii',
    '_ZN9GameClass23SetPartyMemberJobStatusEi', '_ZN9GameClass20GetPartyMemberIDListEv',
    '_ZN9GameClass12InitTempListEv', '_ZN9GameClass12IsListSelectEi',
    '_ZN9MenuClass23CalcItemListSelectCountEv', '_ZN9GameClass9ModeCheckEi',
    '_ZN9GameClass8SortItemE', '_ZN9MenuClass13CalcSortValueEP9ITEM_DATAii', '_ZN9GameClass12MakeList_MgcER13MEMBER_STATUSib',
    '_ZN9MenuClass12IsItemSelectEi', '_ZN9MenuClass12IsItemDeleteEib', '_ZN9MenuClass7UseItemEi',
    '_ZN9MenuClass12SelectMemberEii', '_ZN9GameClass23CreateMemberMenuCommandER13MEMBER_STATUS',
    '_ZN9GameClass9SetMemoryEii', '_ZN9GameClass9GetMemoryEi', '_ZN9GameClass11CheckMemoryEi',
    '_ZN9MenuClass17UpdateMemoryParamEv', '_ZN9MenuClass18InitMemoryEditInfoEv',
    '_ZN9MenuClass18GetItemMemoryParamEi', '_ZN9MenuClass16CreateMemoryListEv',
    '_ZN9MenuClass26SetMemoryEditDialogConfirmEv', '_ZN9MenuClass9MagicFuncEv',
    '_ZN9MenuClass8ItemFuncEv')

SYM = {
    'addhp': '_ZN9GameClass11AddHitPointEii', 'addmp': '_ZN9GameClass13AddMagicPointEii',
    'addmaxhp': '_ZN9GameClass14AddMaxHitPointEii', 'addmaxmp': '_ZN9GameClass16AddMaxMagicPointEii',
    'select': '_ZN9MenuClass12IsItemSelectEi', 'delete': '_ZN9MenuClass12IsItemDeleteEib',
    'useitem': '_ZN9MenuClass7UseItemEi', 'effect': '_ZN9MenuClass10ItemEffectEP9ITEM_DATAii',
    'magic': '_ZN9MenuClass8UseMagicEib', 'potential': '_ZN9MenuClass16IsPotencialMagicEP13MEMBER_STATUSP8MGC_DATA',
    'listsel': '_ZN9GameClass12IsListSelectEi', 'count': '_ZN9MenuClass23CalcItemListSelectCountEv',
    'mklist': '_ZN9GameClass12MakeList_MgcER13MEMBER_STATUSib',
    'commands': '_ZN9GameClass23CreateMemberMenuCommandER13MEMBER_STATUS',
    'draw': '_ZN9MenuClass12DrawMenuItemEP9ITEM_DATAiiii',
    'itemfunc': '_ZN9MenuClass8ItemFuncEv', 'magicfunc': '_ZN9MenuClass9MagicFuncEv',
}

MSGTAB = MO.MSGTAB
TOUCH = MO.TOUCH
CMDTAB = HEAP + 0x1E4000
CMDLIST = HEAP + 0x1E6000
CMDON = HEAP + 0x1E6800
LINKS = HEAP + 0x1E7000
WIDGET = HEAP + 0x1E8000
WITEM = HEAP + 0x1E8400
ROWS = HEAP + 0x1E8800
MGCTAB = HEAP + 0x380000            # 0x280 spells (BattleOracle.MGC has room for 558)
#: GameClass words that hold pointers (set by the harness, not part of the image) and the
#: QuickSort work stack (scratch)
MASK = MO.MASK + [(U.CMD_PTR, 8), (U.CMD_ON_PTR, 8), (U.CMD_LIST_PTR, 8), (U.LINKS_PTR, 8),
                  (U.MENU + 0xc18, 8)]


class UseOracle(MO.MenuOracle):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path)
        self.native = tuple(NATIVE)
        R = self.retval
        R['_ZN10FieldClass13IsSaveEnabledEv'] = lambda a: self.world.save_enabled
        R['_ZN10FieldClass17IsTeleportEnabledEv'] = lambda a: self.world.teleport_enabled
        R['_ZN9GameClass15GetDialogResultEv'] = lambda a: self.world.dialog_result
        R['_ZN9GameClass16GetSystemMessageEi'] = lambda a: a[1] & 0xFFFFFFFF
        R['_ZN9GameClass18ReadPlayerJobModelER13MEMBER_STATUSR10MtxAnmCtrliibbib'] = 0
        R['_ZN10MenuWidget7GetItemEi'] = WITEM
        R['memset'] = self._memset
        self.enable_null_guard()

    def _memset(self, a):
        if a[2]:
            self.write(a[0], bytes([a[1] & 0xFF]) * a[2])
        return a[0]

    def install(self, w: U.UseWorld):
        super().install(w)
        gc = self.GC
        self.write(MGCTAB, w.magic)
        self.w64(gc + U.MGC_PTR, MGCTAB)
        self.write(CMDTAB, w.commands)
        self.w64(gc + U.CMD_PTR, CMDTAB)
        self.write(CMDLIST, struct.pack(f'<{len(w.cmd_list)}i', *w.cmd_list))
        self.w64(gc + U.CMD_LIST_PTR, CMDLIST)
        self.write(CMDON, bytes(w.cmd_on))
        self.w64(gc + U.CMD_ON_PTR, CMDON)
        self.write(LINKS, w.links + bytes(8))
        self.w64(gc + U.LINKS_PTR, LINKS)
        self._used = self.rand_sequence(w.rand_values)
        if w.widget is not None:
            install_widget(self, w.widget)
        self.null_hits = []

    def image(self) -> bytearray:
        b = bytearray(self.read(self.GC, E.GC_SIZE))
        for off, n in MASK:
            b[off:off + n] = bytes(n)
        return b

    def cmd_after(self, n):
        return list(struct.unpack(f'<{n}i', self.read(CMDLIST, 4 * n))), list(self.read(CMDON, n))

    def trace(self):
        out = []
        for n, args in self.calls:
            name = demangle(n)
            if name == 'SoundCtrlClass::ReserveSE':
                out.append(['SE', self.s32(args[1])])
            elif name == 'SoundCtrlClass::ReserveSE2':
                out.append(['SE2', self.s32(args[1])])
            elif name == 'GameClass::StartDialog':
                out.append(['Dialog', self.s32(args[3])])
            elif name == 'GameClass::SetJobStatus':
                out.append(['SetJobStatus', (args[1] - self.member(0)) // E.MEMBER_SIZE, args[2] & 1])
            elif name == 'GameClass::SetUserValue':
                out.append(['SetUserValue', self.s32(args[1]), self.s32(args[2])])
            elif name == 'FieldClass::CallItemEvent':
                out.append(['CallItemEvent', self.s32(args[1])])
            elif name == 'GameClass::ReadPlayerJobModel':
                out.append(['JobModel', self.s32(args[3]) - 0xb])
            elif name in ('MenuClass::ResetWidget', 'MenuClass::MoveSlide', 'MenuClass::ReadMenuImage_All'):
                out.append([name.split('::')[1]])
            elif name == 'GameClass::ReserveSoft':
                out.append(['ReserveSoft', self.s32(args[1]), self.s32(args[2])])
            elif name == 'GameClass::SetDialogSelectSE':
                out.append(['DialogSelectSE', self.s32(args[1])])
            elif name == 'GameClass::SetRemainDialog':
                out.append(['SetRemainDialog', args[1] & 0xFF])
            elif name == 'GameClass::CreateMemberMenuCommand':
                out.append(['CreateMemberMenuCommand', (args[1] - self.member(0)) // E.MEMBER_SIZE])
            elif name == 'PaletteCtrlClass::DisposeImage':
                out.append(['DisposeImage', self.s32(args[1])])
            elif name == 'GameClass::DrawIcon':
                out.append(['Icon', self.s32(args[2])])
            elif name == 'GameClass::SetColor':
                out.append(['Color', args[1] & 0xFFFFFFFF])
            elif name == 'GameClass::DrawString':
                out.append(['Text'])
            elif name == 'GameClass::DrawValueString':
                out.append(['Value', self.s32(args[1])])
            elif name == 'memset':
                pass
            elif name == 'GameClass::_sprintf':
                fmt = self.cstr(args[1])
                out.append(['print', fmt.split(':')[0] if fmt.startswith('SetItemEvent') else fmt,
                            self.s32(args[2])])
        return out


def _rowptr(k):
    return ROWS + 0x400 + 0x10 * k


def install_widget(o, wd: U.Widget):
    o.w64(o.GC + U.MENU + 0xc18, WIDGET)
    o.w32(WIDGET + 0x40, wd.active)
    o.w32(WIDGET + 0x44, wd.kind)
    o.w32(WIDGET + 0x48, wd.row)
    o.w64(WITEM + 0xb0, ROWS)
    for k in range(8):
        o.w64(ROWS + 8 * k, _rowptr(k))
    o.w64(WITEM + 0xe0, 0 if wd.sel == -1 else _rowptr(wd.sel) if wd.sel >= 0 else 0x1234)


def read_widget(o) -> U.Widget:
    sel = o.r64(WITEM + 0xe0)
    k = next((k for k in range(8) if _rowptr(k) == sel), None)
    return U.Widget(o.r32(WIDGET + 0x40, True), o.r32(WIDGET + 0x44, True), o.r32(WIDGET + 0x48, True),
                    -1 if sel == 0 else k if k is not None else -2)


# ------------------------------------------------------------ generators ---

def rbits(r, n, p):
    return sum(1 << k for k in range(n) if r.random() < p)


def rand_spell(r, w: U.UseWorld, sid: int, nm: int, ncmd: int):
    o = w.mgc(sid)
    b = w.magic
    b[o + U.G_CAT] = r.choice([1, 1, 2, 2, 3, r.randint(0, 19), r.randint(0, 40)])
    b[o + U.G_LEVEL] = r.choice([1, 2, 3, r.randint(0, 8), r.randint(0, 40)])
    b[o + U.G_COST] = r.choice([0, r.randint(1, 20), r.randint(1, 99), 255])
    b[o + U.G_USE] = r.choice([1, 1, 1, 0, 0x11, 0x10, rbits(r, 8, 0.4)])
    pk = r.random()
    kind = r.choice([1, 1, 1, 2, 2, 0, 3, 0x101]) if pk < 0.9 else r.randint(0, 0xffff)
    struct.pack_into('<H', b, o + U.G_KIND, kind)
    struct.pack_into('<h', b, o + U.G_MODE, r.choice([2, 2, 2, 2, 0, 1, 3, -2]))
    struct.pack_into('<h', b, o + U.G_SRC, r.choice([0, 0, 2, 2, 1]))
    struct.pack_into('<h', b, o + U.G_FORMULA, r.choice([0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 0x103]))
    struct.pack_into('<h', b, o + U.G_POWER, r.choice([r.randint(0, 50), r.randint(0, 255), r.randint(-20, 20),
                                                       r.randint(0, 200), 100, 0x7fff, r.randint(-0x8000, 0x7fff)]))
    struct.pack_into('<h', b, o + U.G_FACTOR, r.choice([0, 1, 2, r.randint(0, 20), r.randint(-5, 300)]))
    struct.pack_into('<h', b, o + U.G_SPECIAL, r.choice([0, 0, 0, 1, 2, 3, 7, 7, r.randint(-2, 9)]))
    b[o + U.G_EVENT] = r.choice([0, 0, 0, 0, 1, r.randint(1, 255)])
    b[o + U.G_STMODE] = r.choice([0, 0, 0, 1, 2, 2, r.randint(0, 255)])
    struct.pack_into('<H', b, o + U.G_STMASK, r.choice([0, 0x80, 0x40, 0xc0, 0x20, 0x30, 0x2000, 0x10, 0x8000,
                                                        rbits(r, 16, 0.2), rbits(r, 16, 0.5), 0xffff]))
    struct.pack_into('<H', b, o + U.G_FLAGS, r.choice([0, 0, 0x20, rbits(r, 16, 0.3)]))
    b[o + U.G_TARGET] = r.choice([0, 2, 2, rbits(r, 8, 0.4)])


def rand_use_world(r, n_members=None, nm=None):
    w0, charas = MO.rand_world(r, n_members or r.choice([1, 2, 3, 3, 4]))
    w = U.UseWorld(w0.gc, w0.jobs, w0.abilities, w0.passive)
    gc = w.gc
    nm = nm or r.choice([16, 24, 32])
    struct.pack_into('<i', gc, U.MGC_COUNT, nm)
    ncmd = r.choice([8, 16, 24])
    w.commands = bytearray(U.CMD_SIZE * ncmd)
    w.cmd_list = [r.choice([0, 0, r.randint(0, ncmd - 1)]) for _ in range(ncmd)]
    w.cmd_on = bytearray(r.choice([0, 0, 1]) for _ in range(ncmd))
    struct.pack_into('<i', gc, U.CMD_COUNT, ncmd)
    struct.pack_into('<i', gc, U.ABIL_COUNT, 64)
    for sid in range(1, nm):
        rand_spell(r, w, sid, nm, ncmd)
    for cid in range(1, ncmd):
        o = U.CMD_SIZE * cid
        c = w.commands
        struct.pack_into('<H', c, o + U.C_CMD_MODE, r.choice([0, 1, 5, 4, 0x2001, rbits(r, 16, 0.3)]))
        struct.pack_into('<I', c, o + U.C_CATS, r.choice([2, 4, 8, 1, 3, 6, 0, 1 << r.randint(0, 19),
                                                          rbits(r, 20, 0.15)]))
        c[o + U.C_SIDE] = r.choice([0, 0, 1, 2, 3, r.randint(0, 255)])
        c[o + U.C_SORT] = r.choice([r.randint(0, 5), r.randint(0, 255), 3])
        c[o + U.C_FIELD] = r.choice([0, 1, 3, 5, 7, 7, 8 | 7, rbits(r, 8, 0.5)])
    # abilities: commands / visibility
    for aid in range(1, 64):
        a = E.ABIL_SIZE * aid
        w.abilities[a + U.A_CMD] = r.choice([0, 0, r.randint(1, ncmd - 1)])
        struct.pack_into('<H', w.abilities, a + U.A_ON, r.choice([0, 1, 1, r.randint(0, 0xffff)]))
        w.abilities[a + U.A_HIDE] = r.choice([0, 0, 0, 4, 8, r.randint(0, 255)])
    # items: use fields
    for iid in range(1, 0x280):
        o = E.ITEMS + E.ITEM_SIZE * iid
        if not any(gc[o:o + E.ITEM_SIZE]) and w.count(iid) == 0:
            continue
        gc[o + U.I_CAT] = r.choice([0, 0, 1, 2, 4, 4, 7, 8, 0xd, 0xe, 0x11, 9, r.randint(0, 0x14)])
        struct.pack_into('<H', gc, o + U.I_EVENT, r.choice([0, 0, 0, 0, r.randint(1, 50)]))
        struct.pack_into('<H', gc, o + U.I_MAGIC, r.choice([0, r.randint(1, nm - 1), r.randint(1, nm - 1)]))
        struct.pack_into('<H', gc, o + U.I_USE, r.choice([0, 1, 1, 0x11, 0x11, 0x13, 0x19, 0x30, 0x20, 8, 2,
                                                          rbits(r, 9, 0.3)]))
        if r.random() < 0.3:
            struct.pack_into('<H', gc, o + E.I_FLAGS, struct.unpack_from('<H', gc, o + E.I_FLAGS)[0] | 8)
        if r.random() < 0.3:
            gc[o + U.I_TYPE] = r.choice([0, 0, 0x18, 0x19, 0x0f, 0x1a, 0xff])
    # members
    for c in range(E.MEMBERS):
        mo = w.m(c)
        if not any(gc[mo:mo + E.MEMBER_SIZE]):
            continue
        mx = r.choice([r.randint(1, 9999), r.randint(20, 999), 9999, 9998, r.randint(1, 50)])
        mm = r.choice([r.randint(0, 999), r.randint(1, 99), 999, 998, 0])
        struct.pack_into('<ii', gc, mo + U.M_MAXHP, mx, mm)
        st = r.choice([0, 0, 0, 0, 0x80, 0x40, 0x20, 0x08, 0xc0, 0x10, rbits(r, 32, 0.1), rbits(r, 16, 0.3)])
        hp = 0 if st & 0x80 and r.random() < 0.8 else r.choice([mx, mx, r.randint(0, mx), r.randint(0, mx),
                                                                 1, mx - 1, mx + 5])
        mp = r.choice([mm, mm, r.randint(0, mm), 0, mm + 3])
        struct.pack_into('<iiI', gc, mo + U.M_HP, hp, mp, st)
        gc[mo + U.M_LEVEL] = r.choice([r.randint(0, 98), r.randint(0, 255)])
        struct.pack_into('<ii', gc, mo + U.M_INT, r.randint(0, 255), r.randint(0, 255))
        struct.pack_into('<hh', gc, mo + U.M_HP_BONUS, r.choice([0, r.randint(0, 500), 9990, -3]),
                         r.choice([0, r.randint(0, 99), 995, -2]))
        for k in range(32):
            struct.pack_into('<h', gc, mo + U.M_POTENTIAL + 2 * k, r.choice([0, -1, r.randint(-0x8000, 0x7fff)]))
        for k in range(64):
            gc[mo + U.M_CASTABLE + k] = r.choice([0xff, 0xff, 0, r.randint(0, 255)])
        for k in range(32):
            gc[mo + U.M_MAGIC_BITS + k] = r.choice([0, 0, 0xff, r.randint(0, 255)])
        for k in range(16):
            gc[mo + U.M_ABIL_BITS + k] = r.choice([0, 0, r.randint(0, 255)])
        n = r.randint(0, 4)
        struct.pack_into('<h', gc, mo + U.M_INNATE_N, n)
        for k in range(n):
            struct.pack_into('<h', gc, mo + U.M_INNATE + 2 * k, r.randint(0, 63))
        gc[mo + U.M_SIDE] = r.choice([0, 1, 2, 3, r.randint(0, 255)])
    side = w.bag()
    for k in range(32):
        gc[U.BAG_MAGIC + 0x20 * side + k] = r.choice([0, 0, r.randint(0, 255)])
    for k in range(16):
        gc[U.BAG_ABIL + 0x10 * side + k] = r.choice([0, 0, r.randint(0, 255)])
    # spell links
    links = []
    for _ in range(r.choice([0, 0, 2, 5])):
        a = r.randint(1, nm - 1)
        links.append((a, r.randint(0, a - 1) if a > 0 else 0))
    w.links = struct.pack('>H', len(links)) + b''.join(struct.pack('>HH', a, b) for a, b in links)
    if r.random() < 0.5:                                # a stale list (MakeList_Mgc clears it)
        for k in range(r.randint(1, 40)):
            struct.pack_into('<i', gc, E.L_IDS + 4 * k, r.randint(0, nm - 1))
            struct.pack_into('<H', gc, U.L_ICONS + 2 * k, r.choice([0x6a, 0x6c, 7]))
        struct.pack_into('<iii', gc, E.L_CURSOR, r.randint(0, 9), r.randint(0, 9), r.randint(0, 9))
        struct.pack_into('<ii', gc, E.L_TOP2, r.randint(-1, 9), r.randint(0, 9))
    gc[U.NO_USE] = r.choice([0, 0, 1])
    struct.pack_into('<i', gc, U.GAME_MODE, r.choice([3, 3, 3, 0, 4]))
    w.menu8(U.MN_FLAGS)
    w.set_menu8(U.MN_FLAGS, r.choice([0, 4, 4, r.randint(0, 255)]))
    w.save_enabled = r.randint(0, 1)
    w.teleport_enabled = r.randint(0, 1)
    w.rand_values = [r.getrandbits(32) for _ in range(16)]
    w.set_menu32(U.MN_ALL, r.choice([0, 0, 1, 1, 2]))
    occupied = [p for p in range(8) if w.party_member(p) != -1]
    w.set_menu32(U.MN_TARGET, r.choice(occupied + [r.randint(0, 7)]))
    w.set_menu32(U.MN_CASTER, r.choice(occupied))
    return w, charas


def _bag_slots(w):
    return [k for k in range(E.BAG_SLOTS) if w.bag_slot(k) != 0]


# -------------------------------------------------------------- cases ---

def _run(o, name, w, args, call):
    state = UV.encode_world(w)
    w0 = UV.decode_world(state)
    o.install(w)
    ret = call()
    if o.null_hits:
        raise RuntimeError(f'{name}: NULL access {o.null_hits[:3]} args {args}')
    _routine, kind, _fn = UV.CALLS[name]
    wa = U.UseWorld(o.image())
    wa.rand_used = len(o._used)
    n = len(w.cmd_list)
    wa.cmd_list, cmd_on = o.cmd_after(n)
    wa.cmd_on = bytearray(cmd_on)
    if w.widget is not None:
        wa.widget = read_widget(o)
    exp = UV.expect_of(w0, wa, UV.ret_value(kind, ret), o.trace())
    vec = {'case': name, 'routine': UV.CALLS[name][0], 'args': args, 'state': state, 'expect': exp}
    ok, probs = UV.replay(vec)
    return ok, probs, vec


def _pos(r, w):
    occ = [p for p in range(8) if w.party_member(p) != -1]
    return r.choice(occ + occ + [r.randint(0, 7), r.choice([-1, 8, 9, 100])] if r.random() < 0.15 else occ)


def case_add(name):
    def f(o, r):
        w, _ch = rand_use_world(r)
        pos = _pos(r, w)
        if name in ('addhp', 'addmp'):
            n = r.choice([r.randint(-200, 200), 9999, 999, -9999, r.randint(-2 ** 31, 2 ** 31 - 1), 0x7fffffff])
        else:
            n = r.choice([r.randint(-50, 50), 10, 30, 9999, -9999, r.randint(-40000, 40000)])
        return _run(o, name, w, {'pos': pos, 'n': n}, lambda: o.call(SYM[name], o.GC, pos, n))
    return f


def case_select(o, r, edge=None):
    w, _ch = rand_use_world(r)
    slots = _bag_slots(w)
    slot = r.choice(slots + [r.randint(0, 639)]) if slots else 0
    iid = w.bag_slot(slot)
    if edge == 'nouse' and slots:                       # a field item flagged "no use" while the flag is up
        slot = r.choice(slots)
        iid = w.bag_slot(slot)
        o_ = E.ITEMS + E.ITEM_SIZE * iid
        w.gc[o_ + U.I_TYPE] = 0
        struct.pack_into('<H', w.gc, o_ + U.I_USE, r.choice([0x3, 0x13]))
        w.gc[U.NO_USE] = 1
    elif 0 < iid < 0x280 and r.random() < 0.4:        # a save-point item (tent)
        o_ = E.ITEMS + E.ITEM_SIZE * iid
        w.gc[o_ + U.I_TYPE] = 0
        struct.pack_into('<H', w.gc, o_ + U.I_USE, r.choice([0x838, 0x8, 0xa, 0x9]))
        w.set_menu8(U.MN_FLAGS, r.choice([4, 4, 0]))
    return _run(o, 'select', w, {'slot': slot}, lambda: o.call(SYM['select'], o.GC + E.MENU, slot))


def case_delete(o, r):
    w, _ch = rand_use_world(r)
    slots = _bag_slots(w)
    slot = r.choice(slots + [r.randint(0, 639)]) if slots else 0
    ask = r.randint(0, 1)
    return _run(o, 'delete', w, {'slot': slot, 'ask': ask},
                lambda: o.call(SYM['delete'], o.GC + E.MENU, slot, ask))


def case_useitem(o, r):
    w, _ch = rand_use_world(r)
    slots = _bag_slots(w)
    if not slots:
        w.set_bag_slot(0, 1)
        slots = [0]
    w.set_menu32(U.MN_CUR, r.choice(slots))
    w.set_menu32(U.MN_STATE, r.choice([0, 0, 1]))
    iid = w.bag_slot(w.menu32(U.MN_CUR))
    if 0 < iid < 0x280 and r.random() < 0.3:
        o_ = E.ITEMS + E.ITEM_SIZE * iid
        w.gc[o_ + U.I_TYPE] = 0
        w.gc[o_ + U.I_CAT] = r.choice([0x11, 0x11, 4])
        struct.pack_into('<H', w.gc, o_ + U.I_USE, r.choice([1, 0x211]))
    elif 0 < iid < 0x280 and r.random() < 0.4:          # event-only items, kept or consumed
        o_ = E.ITEMS + E.ITEM_SIZE * iid
        w.gc[o_ + U.I_TYPE] = 0
        struct.pack_into('<H', w.gc, o_ + U.I_USE, r.choice([0x21, 0x20, 0x31, 0x838]))
        struct.pack_into('<H', w.gc, o_ + U.I_EVENT, r.choice([0, 3]))
    return _run(o, 'useitem', w, {}, lambda: o.call(SYM['useitem'], o.GC + E.MENU))


def _valid_targets(r, w):
    occ = [p for p in range(8) if w.party_member(p) != -1]
    w.set_menu32(U.MN_TARGET, r.choice(occ))
    return occ


def case_effect(o, r):
    w, _ch = rand_use_world(r)
    occ = _valid_targets(r, w)
    ids = [i for i in range(1, 0x280) if w.count(i)] or [1]
    data = r.choice(ids)
    iid = data if r.random() < 0.85 else r.choice(ids)
    pos = r.choice(occ + occ + [w.menu32(U.MN_TARGET)])
    if r.random() < 0.08:
        pos = r.choice([-1, 9, 100] + ([8] if w.party_member(8) == -1 else []))
    if r.random() < 0.5:                                # stat-up items at the caps
        w.gc[E.ITEMS + E.ITEM_SIZE * data + U.I_CAT] = r.choice([7, 8])
        if 0 <= pos < 8 and w.party_member(pos) != -1 and r.random() < 0.7:
            mo = w.member_off(pos)
            w.gc[mo + U.M_STATUS] &= 0x3f
            struct.pack_into('<ii', w.gc, mo + U.M_MAXHP, r.choice([9998, 9999, 500]), r.choice([998, 999, 50]))
    return _run(o, 'effect', w, {'data': data, 'pos': pos, 'iid': iid},
                lambda: o.call(SYM['effect'], o.GC + E.MENU, o.item(data), pos, iid))


def case_magic(o, r, edge=None):
    w, _ch = rand_use_world(r, 3 if edge == 'split2' else None)
    _valid_targets(r, w)
    nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
    spell = r.randint(0, nm - 1)
    scen = {'split2': 0.1, 'formula': 0.3, 'cure': 0.6}.get(edge, r.random())
    if scen < 0.25:                                     # a restore cast on everyone
        o_ = w.mgc(spell)
        struct.pack_into('<Hhh', w.magic, o_ + U.G_KIND, r.choice([1, 2]), 2, r.choice([0, 2]))
        struct.pack_into('<h', w.magic, o_ + U.G_FORMULA, r.choice([0, 1, 2, 3, 7]))
        w.set_menu32(U.MN_ALL, 1)
        for p in range(8):
            if w.party_member(p) != -1 and r.random() < 0.8:
                mo = w.member_off(p)
                w.gc[mo + U.M_STATUS] &= 0x3f
                mx = struct.unpack_from('<i', w.gc, mo + U.M_MAXHP)[0]
                struct.pack_into('<i', w.gc, mo + U.M_HP, r.randint(0, max(0, mx - 1)))
    elif scen < 0.45:                                   # formulas 3..5 on another member
        o_ = w.mgc(spell)
        struct.pack_into('<Hhhhh', w.magic, o_ + U.G_KIND, 1, 2, r.choice([2, 2, 0]), r.choice([3, 4, 5]),
                         r.choice([30, 50, 100]))
        w.magic[o_ + U.G_STMODE] = 0
        w.set_menu32(U.MN_ALL, 0)
        occ = [p for p in range(8) if w.party_member(p) != -1]
        others = [p for p in occ if p != w.menu32(U.MN_CASTER)] or occ
        t = r.choice(others)
        w.set_menu32(U.MN_TARGET, t)
        mo = w.member_off(t)
        w.gc[mo + U.M_STATUS] &= 0x3f
        mx = r.randint(100, 9000)
        struct.pack_into('<ii', w.gc, mo + U.M_HP, r.randint(1, mx - 1), struct.unpack_from('<i', w.gc, mo + U.M_MP)[0])
        struct.pack_into('<i', w.gc, mo + U.M_MAXHP, mx)
    elif scen < 0.75:                                   # cures: stone, KO with a tiny max HP
        w.set_menu32(U.MN_ALL, 1)
        o_ = w.mgc(spell)
        struct.pack_into('<H', w.magic, o_ + U.G_KIND, 0)
        w.magic[o_ + U.G_STMODE] = 2
        struct.pack_into('<H', w.magic, o_ + U.G_STMASK, r.choice([0x80, 0x80, 0x84, 0x04, 0x44, 0x40, 0x3]))
        for p in range(8):
            if w.party_member(p) != -1:
                mo = w.member_off(p)
                st = r.choice([0x40, 0x44, 0x80, 0x84, 0x4, 0])
                struct.pack_into('<I', w.gc, mo + U.M_STATUS, st)
                if st & 0x80:
                    struct.pack_into('<ii', w.gc, mo + U.M_HP, 0, struct.unpack_from('<i', w.gc, mo + U.M_MP)[0])
                    struct.pack_into('<i', w.gc, mo + U.M_MAXHP, r.choice([1, 5, 15, 15, 16, 17, 160]))
                    w.set_menu32(U.MN_ALL, 1)
    if edge == 'split2':                                # exactly two wounded living members: the split by 2
        o_ = w.mgc(spell)
        struct.pack_into('<Hhhhhh', w.magic, o_ + U.G_KIND, 1, 2, 0, r.choice([0, 1, 2]), r.randint(1, 8), 0)
        w.magic[o_ + U.G_STMODE] = 0
        struct.pack_into('<h', w.magic, o_ + U.G_SPECIAL, 0)
        occ = [p for p in range(8) if w.party_member(p) != -1]
        caster = r.choice(occ)
        w.set_menu32(U.MN_CASTER, caster)
        for p in occ:                                   # the caster's stats are recomputed (HP clamped
            mo = w.member_off(p)                        # to its max: full); room enough for the others
            w.gc[mo + U.M_STATUS] &= 0x3f
            w.gc[mo + U.M_LEVEL] = r.randint(0, 98)
            struct.pack_into('<i', w.gc, mo + U.M_MAXHP, 9999)
            struct.pack_into('<i', w.gc, mo + U.M_HP, 9999 if p == caster else r.randint(1, 5000))
    menu = r.randint(0, 1)
    return _run(o, 'magic', w, {'spell': spell, 'menu': menu},
                lambda: o.call(SYM['magic'], o.GC + E.MENU, spell, menu))


def case_potential(o, r):
    w, ch = rand_use_world(r)
    c = r.choice(ch)
    nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
    spell = r.randint(0, nm - 1)
    w.magic[w.mgc(spell) + U.G_CAT] = r.randint(0, 31)
    return _run(o, 'potential', w, {'chara': c, 'spell': spell},
                lambda: o.call(SYM['potential'], o.GC + E.MENU, o.member(c), MGCTAB + w.mgc(spell)))


def case_listsel(o, r):
    w, _ch = rand_use_world(r)
    for k in range(20):
        struct.pack_into('<I', w.gc, E.L_BITS + 4 * k, r.getrandbits(32))
    i = r.choice([r.randint(0, 639), r.randint(-40, -1), r.randint(0, 31)])
    return _run(o, 'listsel', w, {'i': i}, lambda: o.call(SYM['listsel'], o.GC, i))


def case_count(o, r):
    w, _ch = rand_use_world(r)
    if r.random() < 0.3:
        for k in range(E.BAG_SLOTS):
            if r.random() < 0.5:
                w.set_bag_slot(k, 0)
    w.set_menu32(U.MN_CUR, r.choice([0, r.randint(0, 80), r.randint(0, 639), 700]))
    return _run(o, 'count', w, {}, lambda: o.call(SYM['count'], o.GC + E.MENU))


def case_mklist(o, r, edge=None):
    w, ch = rand_use_world(r)
    c = r.choice(ch)
    n = len(w.cmd_list)
    cmd = r.randint(0, n - 1)
    if edge or r.random() < 0.5:                        # Teleport, toads and their cure
        struct.pack_into('<i', w.gc, U.GAME_MODE, 3 if edge else r.choice([3, 3, 0]))
        w.teleport_enabled = 0 if edge else r.randint(0, 1)
        mo = w.m(c)
        w.gc[mo + U.M_STATUS] = r.choice([0x20, 0x20, 0])
        struct.pack_into('<i', w.gc, mo + U.M_MP, 999)
        for sid in range(1, struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]):
            if r.random() < 0.5:
                o_ = w.mgc(sid)
                w.magic[o_ + U.G_USE] |= 1
                w.magic[o_ + U.G_COST] = 0
                w.gc[mo + U.M_CASTABLE + (sid >> 3)] |= 1 << (sid & 7)
                k = r.random()
                if k < 0.3:
                    struct.pack_into('<h', w.magic, o_ + U.G_SPECIAL, 7)
                elif k < 0.6:
                    w.magic[o_ + U.G_STMODE] = 1
                    struct.pack_into('<H', w.magic, o_ + U.G_STMASK, r.choice([0x20, 0x10]))
    if edge == 'teleport':                              # a known, castable Teleport in the list, off the field's permission
        mo = w.m(c)
        struct.pack_into('<I', w.gc, mo + U.M_STATUS, 0)
        cat = r.choice([1, 2, 3])
        struct.pack_into('<I', w.commands, U.CMD_SIZE * cmd + U.C_CATS, 1 << cat)
        struct.pack_into('<H', w.commands, U.CMD_SIZE * cmd + U.C_CMD_MODE, r.choice([0, 4]))
        nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
        for sid in r.sample(range(1, min(nm, 256)), 3):
            o_ = w.mgc(sid)
            w.magic[o_ + U.G_CAT] = cat
            w.magic[o_ + U.G_USE] |= 1
            w.magic[o_ + U.G_COST] = 0
            struct.pack_into('<h', w.magic, o_ + U.G_SPECIAL, 7)
            w.gc[mo + U.M_MAGIC_BITS + (sid >> 3)] |= 1 << (sid & 7)
            w.gc[mo + U.M_CASTABLE + (sid >> 3)] |= 1 << (sid & 7)
    return _run(o, 'mklist', w, {'chara': c, 'cmd': cmd},
                lambda: o.call(SYM['mklist'], o.GC, o.member(c), cmd))


def case_commands(o, r):
    w, ch = rand_use_world(r)
    c = r.choice(ch)
    return _run(o, 'commands', w, {'chara': c}, lambda: o.call(SYM['commands'], o.GC, o.member(c)))


def case_draw(o, r, edge=None):
    w, _ch = rand_use_world(r)
    ids = [i for i in range(1, 0x280) if w.count(i)] or [1]
    iid = r.choice(ids)
    if edge == 'cat0d':                                 # a field-only category outside the field
        o_ = E.ITEMS + E.ITEM_SIZE * iid
        w.gc[o_ + U.I_TYPE] = 0
        w.gc[o_ + U.I_CAT] = 0xd
        struct.pack_into('<H', w.gc, o_ + U.I_USE, 1)
        w.gc[U.NO_USE] = 0
        struct.pack_into('<i', w.gc, U.GAME_MODE, r.choice([0, 4]))
    elif r.random() < 0.3:
        w.gc[E.ITEMS + E.ITEM_SIZE * iid + U.I_TYPE] = r.randint(0, 0x1a)
    elif r.random() < 0.5:                              # field-only categories
        o_ = E.ITEMS + E.ITEM_SIZE * iid
        w.gc[o_ + U.I_TYPE] = 0
        w.gc[o_ + U.I_CAT] = r.choice([0xd, 0xd, 0xe, 0xe, 0, 1])
        struct.pack_into('<H', w.gc, o_ + U.I_USE, r.choice([1, 3, 1]))
        struct.pack_into('<i', w.gc, U.GAME_MODE, r.choice([3, 0]))
    n = w.count(iid)
    return _run(o, 'draw', w, {'iid': iid, 'n': n},
                lambda: o.call(SYM['draw'], o.GC + E.MENU, o.item(iid), n, 40, 60, 0))


def _screen_common(r, w):
    w.set_menu32(U.MN_MODE, r.choice([0, 3, 3, 3, 1]))
    w.set_menu32(U.MN_ROW_H, r.choice([0, 40, 44]))
    w.set_menu32(U.MN_VIEW_H, r.choice([0, 132, 200]))
    w.set_menu32(U.MN_SCROLL, r.choice([0, 0, r.randint(0, 400)]))
    w.set_menu32(U.MN_SWIPE, r.choice([0, 0, 0, 4]))
    w.set_menu32(U.MN_SWIPE_DIR, r.choice([1, -1, 0]))


def _input(r, w, keys):
    occupied = [k for k in range(8) if w.party_member(k) != -1]
    return E.Input(repeat=r.choice([0, 0, 0] + keys), trigger=r.choice([0, 0, E.K_OK, E.K_OK, E.K_CANCEL, E.K_SORT,
                                                                        U.K_ALL, 0x200, E.K_OK | E.K_CANCEL]),
                   touch=r.choice([0, 0, 0, 1]), icon=r.choice([-1, -1, -1, -1, r.choice(occupied)]),
                   slide=r.choice([0, 0, 0, 0, 1, -1]), dialog=0)


def _args(inp):
    return {'repeat': inp.repeat, 'trigger': inp.trigger, 'touch': inp.touch, 'icon': inp.icon,
            'slide': inp.slide, 'dialog': inp.dialog}


def _widget(r, w):
    occ = [k for k in range(8) if w.party_member(k) != -1]
    if r.random() < 0.6:
        return U.Widget(0, 0, 0, r.choice([-1, -1, r.randint(0, 7)]))
    row = r.choice(occ + [r.randint(0, 7)])
    return U.Widget(r.choice([1, 1, 0, 2]), r.choice([0, 0, 1, 1, 2]), row,
                    r.choice([-1, row, row, r.randint(0, 7), -2]))


def case_itemfunc(o, r, edge=None):
    w, ch = rand_use_world(r)
    _screen_common(r, w)
    calc = U.UseWorld(w.gc)
    U.calc_item_list_select_count(calc)
    w.gc = calc.gc
    n = w.menu32(U.MN_LIST_N)
    slots = _bag_slots(w)
    cur = r.choice(slots + [r.randint(0, max(0, n - 1))]) if slots else 0
    if cur >= n:
        cur = max(0, n - 1)
    w.set_menu32(U.MN_CUR, cur)
    w.set_menu32(U.MN_CUR2, r.choice([cur, r.randint(0, max(0, n - 1))]))
    state = r.choice([0, 0, 0, 0, 0, 0, 1, 2, 2, 3, 3, 4, 5, 5, 5, 5, 5, 6, 6, 6, 6, 10, 12, 13, 7])
    w.set_menu32(U.MN_STATE, state)
    w.set_menu32(U.MN_ITEM_MODE, r.choice([0, 0, 0, 1, 2, 2]))
    w.set_menu8(U.MN_ALL_OK, r.choice([0, 0, 1]))
    occ = [p for p in range(8) if w.party_member(p) != -1]
    w.set_menu32(U.MN_TARGET, r.choice(occ) if state != 6 else r.randint(0, 5))
    w.set_menu32(U.MN_DELAY, r.choice([0, 1, 2, 6, -1]))
    w.set_menu32(U.MN_PICKED, r.choice([0, 20000 + r.randint(0, max(0, n - 1)), 20000 + cur]))
    w.set_menu8(U.MN_DRAGGING, r.choice([0, 0, 1]))
    w.set_menu32(U.MN_HOLD_FRAMES, r.choice([0, 0, 29, 30, 60]))
    w.set_menu32(U.MN_HOLD_ROW, r.choice([0, 20000 + r.randint(0, max(0, n - 1)), 20000 + cur]))
    struct.pack_into('<i', w.gc, U.SORT_MODE, r.randint(0, 2))
    struct.pack_into('<i', w.gc, U.MEMBER_N, r.choice([0, 0, len(ch), 4]))
    for k in range(5):
        struct.pack_into('<i', w.gc, U.MEMORY + 4 * k, r.choice([10, 10, r.randint(10, 255), 255, 250]))
    tap = r.choice([0, 0, 0, U.B_BACK, U.B_USE, U.B_SORT, U.B_DISCARD, 20000 + cur, 20000 + cur,
                    20000 + r.randint(0, max(0, n - 1)), U.B_ALL, U.B_MEMORY_OK,
                    20000 + r.randint(0, 9)])
    w.set_menu32(U.MN_TAP, tap)
    w.set_menu32(U.MN_HELD_TAP, r.choice([0, 0, 20000 + r.randint(0, 9), 20000 + r.randint(0, 9)]))
    if state == 6:
        iid = w.bag_slot(cur)
        if 0 < iid < 0x280:
            struct.pack_into('<h', w.gc, E.ITEMS + E.ITEM_SIZE * iid + U.I_PARAM, r.choice([3, 5, 10, 30, r.randint(-5, 300)]))
        w.set_menu32(U.MN_MEM_DIALOG, r.choice([0, 0, 0, 1, 1, 2]))
        w.set_menu32(U.MN_MEM_IMAGES, r.choice([0, 4, 4, 2]))
        for k in range(5):
            w.set_menu32(U.MN_MEM_DELTA + 4 * k, r.choice([0, 0, 3, 10, 30, -5]))
        w.set_menu32(U.MN_MEM_USED, r.choice([0, 0, 1, 2, 5]))
    if state in (5, 6) or r.random() < 0.1:
        w.widget = _widget(r, w)
    w.dialog_result = r.choice([0, 100, 100, 0x65, 0x67, 1])
    inp = _input(r, w, [E.K_UP, E.K_DOWN, U.K_LEFT, U.K_RIGHT, E.K_UP | E.K_DOWN])
    scen = 0.9 if edge == 'memcap' else r.random()
    if scen < 0.35:                                     # the list: choosing a usable item
        w.set_menu32(U.MN_STATE, 0)
        iid = w.bag_slot(cur)
        if 0 < iid < 0x280:
            o_ = E.ITEMS + E.ITEM_SIZE * iid
            w.gc[o_ + U.I_TYPE] = r.choice([0, 0, 0, 0x18, 1])
            w.gc[o_ + U.I_CAT] = r.choice([1, 2, 4, 5, 7, 8, 0x11, 0x11, 9, 13, 3])
            struct.pack_into('<H', w.gc, o_ + U.I_USE, r.choice([1, 0x11, 0x11, 0x15, 0x31, 0x21, 0x13, 0x819]))
            struct.pack_into('<H', w.gc, o_ + U.I_EVENT, r.choice([0, 0, 0, r.randint(1, 9)]))
        w.set_menu32(U.MN_ITEM_MODE, r.choice([0, 0, 0, 0, 2, 1]))
        w.set_menu32(U.MN_TAP, r.choice([0, 20000 + cur]))
        inp = E.Input(trigger=r.choice([E.K_OK, E.K_OK, 0]) if w.menu32(U.MN_TAP) == 0 else 0, icon=-1)
    elif scen < 0.55:                                   # the list: moving, long press, tap a row
        w.set_menu32(U.MN_STATE, 0)
        w.set_menu32(U.MN_TAP, r.choice([0, 0, 20000 + r.randint(0, max(0, n - 1)), 20000 + cur]))
        inp = E.Input(repeat=r.choice([0, E.K_UP, E.K_DOWN, U.K_LEFT, U.K_RIGHT, U.K_LEFT | E.K_DOWN]),
                      trigger=r.choice([0, 0, 0, E.K_CANCEL, E.K_SORT]), touch=r.choice([0, 1]), icon=-1)
    elif scen < 0.65:                                   # the mode buttons, the mode row
        w.set_menu32(U.MN_STATE, r.choice([0, 0, 2, 2]))
        w.set_menu32(U.MN_TAP, r.choice([U.B_USE, U.B_SORT, U.B_DISCARD, U.B_BACK, 0]))
        inp = E.Input(repeat=r.choice([0, 0, U.K_LEFT, U.K_RIGHT]), trigger=r.choice([0, 0, E.K_OK, E.K_OK]), icon=-1)
    elif scen < 0.69:                                   # Sort (the bag order cycles)
        w.set_menu32(U.MN_STATE, r.choice([0, 0, 12]))
        w.set_menu32(U.MN_TAP, U.B_SORT)
        inp = E.Input(icon=-1)
    elif scen < 0.72:                                   # a long press picks the item up
        w.set_menu32(U.MN_STATE, 0)
        w.set_menu32(U.MN_TAP, r.choice([0, 0x10]))
        w.set_menu32(U.MN_HOLD_FRAMES, r.choice([30, 31, 29]))
        w.set_menu32(U.MN_HOLD_ROW, 20000 + r.randint(0, max(0, n - 1)))
        inp = E.Input(icon=-1)
    elif scen < 0.78:                                   # a *use?* dialog answered
        w.set_menu32(U.MN_STATE, 13)
        w.dialog_result = r.choice([100, 100, 100, 0x65])
        iid = w.bag_slot(cur)
        if 0 < iid < 0x280:
            o_ = E.ITEMS + E.ITEM_SIZE * iid
            w.gc[o_ + U.I_TYPE] = 0
            struct.pack_into('<H', w.gc, o_ + U.I_USE, r.choice([0x31, 0x21, 0x11, 1]))
            w.gc[o_ + U.I_CAT] = r.choice([1, 4, 0x11, 12])
        inp = E.Input(icon=-1)
    elif scen < 0.86:                                   # the target window: the all button, empty rows
        w.set_menu32(U.MN_STATE, 5)
        w.set_menu8(U.MN_ALL_OK, r.choice([1, 1, 0]))
        w.widget = U.Widget(r.choice([1, 1, 0]), r.choice([1, 1, 0]), r.randint(0, 7), r.choice([-1, r.randint(0, 7)]))
        w.set_menu32(U.MN_TAP, r.choice([0, U.B_ALL, 20000 + r.randint(0, 7)]))
        inp = E.Input(trigger=r.choice([0, 0, E.K_OK]), repeat=r.choice([0, E.K_DOWN]), icon=-1)
    elif scen < 0.94:                                   # the Memory screen's +/- buttons
        w.set_menu32(U.MN_STATE, 6)
        w.set_menu32(U.MN_MEM_DIALOG, 0)
        k = r.randint(0, 4)
        w.set_menu32(U.MN_HELD_TAP, 20000 + 2 * k + r.choice([1, 1, 0]))
        w.set_menu32(U.MN_TAP, 0)
        if edge == 'memcap' and slots and cur < n and not 0 < w.bag_slot(cur) < 0x280:
            cur = r.choice([k_ for k_ in slots if k_ < n] or [cur])
            w.set_menu32(U.MN_CUR, cur)
        iid = w.bag_slot(cur)
        if 0 < iid < 0x280:
            struct.pack_into('<h', w.gc, E.ITEMS + E.ITEM_SIZE * iid + U.I_PARAM, r.choice([3, 5, 10, 30]))
            w.set_count(iid, r.choice([1, 2, 5, 99]))
        w.set_menu32(U.MN_MEM_USED, r.choice([0, 0, 1]))
        mem = r.choice([10, 50, 200, 250, 252])
        struct.pack_into('<i', w.gc, U.MEMORY + 4 * k, mem)
        w.set_menu32(U.MN_MEM_DELTA + 4 * k, r.choice([0, 3, 254 - mem, 255 - mem, 256 - mem]))
        if edge == 'memcap' and 0 < iid < 0x280:        # + exactly at the cap (value + delta = 255)
            w.set_menu32(U.MN_HELD_TAP, 20000 + 2 * k + 1)
            w.set_menu32(U.MN_MEM_USED, 0)
            w.set_count(iid, r.choice([1, 5]))
            w.set_menu32(U.MN_MEM_DELTA + 4 * k, 255 - mem)
        inp = E.Input(repeat=r.choice([0, 0, E.K_UP]), icon=-1)
    if state == 5 and w.widget is None:
        w.widget = U.Widget()
    o.inp = inp
    return _run(o, 'itemfunc', w, _args(inp), lambda: o.call(SYM['itemfunc'], o.GC + E.MENU))


def case_magicfunc(o, r):
    w, ch = rand_use_world(r)
    _screen_common(r, w)
    occ = [p for p in range(8) if w.party_member(p) != -1]
    pos = r.choice(occ)
    w.set_menu32(U.MN_CASTER, pos)
    chara = w.party_member(pos)
    # a consistent command list and spell list (the model builds them: the inputs only)
    U.create_member_menu_command(w, chara)
    nc = struct.unpack_from('<i', w.gc, U.CMD_N)[0]
    if nc == 0 and r.random() < 0.7:
        cid = r.randint(1, len(w.cmd_list) - 1)
        w.cmd_list[0] = cid
        struct.pack_into('<i', w.gc, U.CMD_N, 1)
        nc = 1
    cur = r.randint(0, max(0, nc - 1))
    w.set_menu32(U.MN_CUR, cur)
    if nc:
        U.make_list_mgc(w, chara, w.cmd_list[cur])
    w.hooks = []
    n = struct.unpack_from('<i', w.gc, E.L_COUNT)[0]
    lc = r.randint(0, max(0, n - 1))
    struct.pack_into('<i', w.gc, E.L_CURSOR, lc)
    w.set_menu32(U.MN_COLS, r.choice([2, 3, 3, 0]))
    state = r.choice([0, 0, 0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 5])
    w.set_menu32(U.MN_STATE, state)
    w.set_menu32(U.MN_ALL, r.choice([0, 0, 1]))
    w.set_menu32(U.MN_TARGET, r.choice(occ))
    w.set_menu32(U.MN_ROWS, r.randint(0, 10))
    tap = r.choice([0, 0, 0, U.B_BACK, 20000 + cur, 20000 + lc, 20000 + r.randint(0, max(0, n)),
                    U.B_ALL, 20000 + r.randint(0, 7), 20000 + w.menu32(U.MN_TARGET)])
    w.set_menu32(U.MN_TAP, tap)
    if state == 2 or r.random() < 0.1:
        w.widget = _widget(r, w)
    inp = _input(r, w, [E.K_UP, E.K_DOWN, U.K_LEFT, U.K_RIGHT, E.K_PREV, E.K_NEXT, U.K_ALL_HELD])
    scen = r.random()
    if scen < 0.5 and n > 0:                            # a castable spell under the cursor
        sel = [k for k in range(n) if U.is_list_select(w, k)]
        if not sel and r.random() < 0.8:
            mo = w.m(chara)
            w.gc[mo + U.M_STATUS] &= 0x17
            for k in range(n):
                sid = struct.unpack_from('<i', w.gc, E.L_IDS + 4 * k)[0]
                if 0 < sid < 512:
                    o_ = w.mgc(sid)
                    w.magic[o_ + U.G_USE] |= 1
                    w.magic[o_ + U.G_COST] = r.choice([0, 0, 1, 5])
                    w.gc[mo + U.M_CASTABLE + (sid >> 3)] |= 1 << (sid & 7)
            U.make_list_mgc(w, chara, w.cmd_list[cur])
            w.hooks = []
            sel = [k for k in range(n) if U.is_list_select(w, k)]
        if sel and r.random() < 0.85:
            lc = r.choice(sel)
            struct.pack_into('<i', w.gc, E.L_CURSOR, lc)
            sid = struct.unpack_from('<i', w.gc, E.L_IDS + 4 * lc)[0]
            if 0 < sid < 512 and r.random() < 0.3:          # a field-event spell (Teleport-like)
                w.magic[w.mgc(sid) + U.G_EVENT] = r.randint(1, 9)
                w.magic[w.mgc(sid) + U.G_COST] = r.choice([0, 255])
                w.magic[w.mgc(sid) + U.G_USE] |= r.choice([0, 0x10])
        if scen < 0.2:                                  # choose it
            w.set_menu32(U.MN_STATE, 1)
            w.set_menu32(U.MN_TAP, r.choice([0, 20000 + lc]))
            inp = E.Input(trigger=E.K_OK if w.menu32(U.MN_TAP) == 0 else 0, icon=-1)
        elif scen < 0.35:                               # the target window by touch
            w.set_menu32(U.MN_STATE, 2)
            w.widget = U.Widget(1, r.choice([0, 0, 1]), r.choice(occ), r.choice([-1, -1, -2] + occ))
            if w.widget.kind == 0 and r.random() < 0.5:
                w.widget.sel = w.widget.row
            inp = E.Input(icon=-1)
        else:                                           # the target window by keys
            w.set_menu32(U.MN_STATE, r.choice([2, 2, 2, 3]))
            w.widget = U.Widget(0, 0, 0, r.choice([-1, r.choice(occ)]))
            inp = E.Input(repeat=r.choice([0, 0, E.K_UP, E.K_DOWN, E.K_DOWN, U.K_ALL_HELD]),
                          trigger=r.choice([E.K_OK, E.K_OK, 0, U.K_ALL, E.K_CANCEL]), icon=-1)
    elif scen < 0.58:                                   # the target window: tapping a member row
        w.set_menu32(U.MN_STATE, 2)
        w.widget = U.Widget(0, 0, 0, -1)
        empty = [p for p in range(8) if w.party_member(p) == -1] or [0]
        w.set_menu32(U.MN_ALL, r.choice([0, 1]))
        w.set_menu32(U.MN_TAP, 20000 + r.choice(empty + occ))
        inp = E.Input(icon=-1)
    elif scen < 0.65:                                   # the spell list: moving, switching member
        w.set_menu32(U.MN_STATE, 1)
        inp = E.Input(repeat=r.choice([U.K_LEFT, U.K_RIGHT, E.K_UP, E.K_DOWN, E.K_PREV, E.K_NEXT, 0]),
                      trigger=r.choice([0, 0, E.K_CANCEL]), icon=r.choice([-1, -1, -1, r.choice(occ)]),
                      slide=r.choice([0, 0, 1, -1]))
    o.inp = inp
    return _run(o, 'magicfunc', w, _args(inp), lambda: o.call(SYM['magicfunc'], o.GC + E.MENU))


CASES = {'addhp': case_add('addhp'), 'addmp': case_add('addmp'), 'addmaxhp': case_add('addmaxhp'),
         'addmaxmp': case_add('addmaxmp'), 'select': case_select, 'delete': case_delete,
         'useitem': case_useitem, 'effect': case_effect, 'magic': case_magic,
         'potential': case_potential, 'listsel': case_listsel, 'count': case_count,
         'mklist': case_mklist, 'commands': case_commands, 'draw': case_draw,
         'itemfunc': case_itemfunc, 'magicfunc': case_magicfunc}
EXPORT_N = {'addhp': 4, 'addmp': 4, 'addmaxhp': 4, 'addmaxmp': 4, 'select': 12, 'delete': 8,
            'useitem': 14, 'effect': 24, 'magic': 50, 'potential': 4, 'listsel': 4, 'count': 4,
            'mklist': 16, 'commands': 14, 'draw': 16, 'itemfunc': 70, 'magicfunc': 56}


#: forced scenarios exported after the random ones (each EDGE_N times): the corners a random
#: draw reaches too rarely to pin down (found by mutating ffd/menus/use.py)
EDGES = (('magic', 'split2'), ('magic', 'cure'), ('magic', 'formula'), ('select', 'nouse'),
         ('mklist', 'teleport'), ('draw', 'cat0d'), ('itemfunc', 'memcap'))
EDGE_N = 3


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
    out = {'schema': UV.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android field item / magic '
                    'use routines (libjniproxy.so arm64 under Unicorn, tools/use_oracle.py). '
                    'No game data. Replay: ffd.menus.use_vectors.replay.',
           'so_sha256': sha, 'seed': args.seed, 'cases': []}
    for name, fn in CASES.items():
        for _ in range(EXPORT_N.get(name, 4)):
            ok, probs, vec = fn(o, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out['cases'].append(vec)
    for name, edge in EDGES:
        for _ in range(EDGE_N):
            ok, probs, vec = CASES[name](o, r, edge=edge)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name} ({edge}): {probs}')
            out['cases'].append(vec)
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} vectors")


# ------------------------------------------------- engine projection ---

#: MenuClass words an engine keeps for the two screens (contract_field_use.md §4)
MENU_WORDS = (U.MN_MODE, U.MN_CUR, U.MN_CUR2, U.MN_TARGET, U.MN_CASTER, U.MN_STATE, U.MN_DELAY,
              U.MN_GONE, 0x74, U.MN_ALL, U.MN_ITEM_MODE, U.MN_LIST_N, U.MN_SORT_SHOWN,
              U.MN_MEM_DIALOG, U.MN_MEM_IMAGES) + tuple(U.MN_MEM_DELTA + 4 * k for k in range(5)) + (
              U.MN_MEM_USED, U.MN_HOLD_ROW, U.MN_TAP, U.MN_HELD_TAP, U.MN_HOLD_FRAMES, U.MN_PICKED,
              U.MN_SWIPE, U.MN_SWIPE_DIR, U.MN_SCROLL, U.MN_ROWS, U.MN_ROW_H, U.MN_VIEW_H, U.MN_COLS,
              U.MN_SCROLL_SAVE)
MENU_BYTES = (U.MN_FLAGS, U.MN_ALL_OK, U.MN_DRAGGING)


def _i32(b, o):
    return struct.unpack_from('<i', b, o)[0]


class _LogWorld(U.UseWorld):
    """Records every SetMemberEquipStatus result (what an engine's own stat code supplies)."""

    def member_equip_status(self, chara):
        super().member_equip_status(chara)
        mo = self.m(chara)
        g = self.gc
        self.equip_log.append([chara] + [_i32(g, mo + off) for off in (U.M_HP, U.M_MP, U.M_MAXHP, U.M_MAXMP,
                                                                       U.M_INT, U.M_MND)]
                              + [bytes(g[mo + U.M_CASTABLE:mo + U.M_CASTABLE + 0x40]).hex(),
                                 list(struct.unpack_from('<32h', g, mo + U.M_POTENTIAL))])


def project_state(w: U.UseWorld) -> dict:
    g = w.gc
    members = []
    for c in range(E.MEMBERS):
        mo = w.m(c)
        if not any(g[mo:mo + E.MEMBER_SIZE]):
            continue
        ni = max(0, struct.unpack_from('<h', g, mo + U.M_INNATE_N)[0])
        ns = max(0, struct.unpack_from('<h', g, mo + U.M_SLOTS)[0])
        members.append([c, struct.unpack_from('<b', g, mo + U.M_INDEX)[0], struct.unpack_from('<b', g, mo + U.M_LEVEL)[0]]
                       + [_i32(g, mo + off) for off in (U.M_HP, U.M_MP)] + [struct.unpack_from('<I', g, mo + U.M_STATUS)[0]]
                       + [_i32(g, mo + off) for off in (U.M_MAXHP, U.M_MAXMP, U.M_INT, U.M_MND)]
                       + list(struct.unpack_from('<hh', g, mo + U.M_HP_BONUS)) + [g[mo + U.M_SIDE]]
                       + [bytes(g[mo + U.M_MAGIC_BITS:mo + U.M_MAGIC_BITS + 32]).hex(),
                          bytes(g[mo + U.M_ABIL_BITS:mo + U.M_ABIL_BITS + 16]).hex(),
                          bytes(g[mo + U.M_CASTABLE:mo + U.M_CASTABLE + 0x40]).hex(),
                          list(struct.unpack_from('<32h', g, mo + U.M_POTENTIAL)),
                          list(struct.unpack_from(f'<{ni}h', g, mo + U.M_INNATE)),
                          list(struct.unpack_from(f'<{ns}h', g, mo + E.M_ABIL))])
    side = w.bag()
    n = _i32(g, E.L_COUNT)
    ids = [_i32(g, E.L_IDS + 4 * k) for k in range(E.BAG_SLOTS)]
    icons = [struct.unpack_from('<H', g, U.L_ICONS + 2 * k)[0] for k in range(E.BAG_SLOTS)]

    def trim(v):          # through the count, and any stale entry beyond it
        last = max((k + 1 for k, x in enumerate(v) if x), default=0)
        return v[:max(0, min(max(n, last), E.BAG_SLOTS))]
    return {'members': members,
            'count': [[i, w.count(i)] for i in range(E.ITEM_COUNT) if w.count(i)],
            'bag': [[k, w.bag_slot(k)] for k in range(E.BAG_SLOTS) if w.bag_slot(k)],
            'party': list(struct.unpack_from('<8i', g, E.PARTY + 0x20 * _i32(g, E.PARTY_NO))),
            'bag_magic': bytes(g[U.BAG_MAGIC + 0x20 * side:U.BAG_MAGIC + 0x20 * side + 32]).hex(),
            'bag_abil': bytes(g[U.BAG_ABIL + 0x10 * side:U.BAG_ABIL + 0x10 * side + 16]).hex(),
            'game': [g[U.NO_USE], _i32(g, U.GAME_MODE), _i32(g, U.SORT_MODE), _i32(g, U.MEMBER_N),
                     _i32(g, U.MGC_COUNT), _i32(g, U.CMD_COUNT), _i32(g, U.ABIL_COUNT)]
                    + [_i32(g, U.MEMORY + 4 * k) for k in range(5)],
            'menu': [w.menu32(o) for o in MENU_WORDS] + [w.menu8(o) for o in MENU_BYTES],
            'list': {'mode': _i32(g, E.L_MODE), 'count': n, 'cur': _i32(g, E.L_CURSOR),
                     'cur2': _i32(g, E.L_CURSOR2), 'top': _i32(g, E.L_TOP), 'top2': _i32(g, E.L_TOP2),
                     'sel': _i32(g, E.L_SEL),
                     'ids': trim(ids), 'icons': trim(icons),
                     'bits': list(struct.unpack_from('<20I', g, E.L_BITS))},
            'cmd_n': _i32(g, U.CMD_N), 'cmd_list': list(w.cmd_list), 'cmd_on': list(w.cmd_on),
            'widget': w.widget.to_json() if w.widget is not None else None}


def _engine_ok(vec: dict) -> bool:
    """Records an engine without the whole MEMBER_STATUS image can replay: no list entry whose
    castable bit would lie past +0x2f3 (ids >= 512: item ids in a magic list)."""
    for st in (UV.decode_world(vec['state']),):
        g = st.gc
        n = _i32(g, E.L_COUNT)
        if any(_i32(g, E.L_IDS + 4 * k) >= 512 for k in range(max(0, min(n, 640)))):
            return False
    w, _r = UV.run(vec)
    n = _i32(w.gc, E.L_COUNT)
    return not any(_i32(w.gc, E.L_IDS + 4 * k) >= 512 for k in range(max(0, min(n, 640))))


def project_vector(vec: dict) -> dict:
    w0 = UV.decode_world(vec['state'])
    lw = _LogWorld(w0.gc, w0.jobs, w0.abilities, w0.passive, w0.magic, w0.commands, w0.cmd_list,
                   w0.cmd_on, w0.links, w0.rand_values, w0.save_enabled, w0.teleport_enabled, w0.dialog_result)
    lw.widget = U.Widget.from_json(w0.widget.to_json()) if w0.widget is not None else None
    lw.equip_log = []
    _routine, kind, fn = UV.CALLS[vec['case']]
    ret = UV.ret_value(kind, int(fn(lw, vec['args']) or 0))
    assert ret == vec['expect']['ret'] and [list(h) for h in lw.hooks] == vec['expect']['hooks']
    g = w0.gc
    items = []
    for i in range(E.ITEM_COUNT):
        o = E.ITEMS + E.ITEM_SIZE * i
        rec = [g[o + U.I_TYPE], g[o + U.I_CAT], struct.unpack_from('<H', g, o + U.I_EVENT)[0],
               struct.unpack_from('<H', g, o + U.I_MAGIC)[0], struct.unpack_from('<H', g, o + U.I_USE)[0],
               struct.unpack_from('<H', g, o + E.I_FLAGS)[0]] + list(struct.unpack_from('<hh', g, o + U.I_PARAM))
        if any(rec):
            items.append([i] + rec)
    magic = []
    for sid in range(len(w0.magic) // U.MGC_SIZE):
        b = w0.magic
        o = w0.mgc(sid)
        if not any(b[o:o + U.MGC_SIZE]):
            continue
        magic.append([sid, b[o + U.G_CAT], b[o + U.G_LEVEL], b[o + U.G_COST], b[o + U.G_USE]]
                     + list(struct.unpack_from('<Hhhhhh', b, o + U.G_KIND))
                     + [struct.unpack_from('<h', b, o + U.G_SPECIAL)[0], b[o + U.G_EVENT], b[o + U.G_STMODE]]
                     + list(struct.unpack_from('<HH', b, o + U.G_STMASK)) + [b[o + U.G_TARGET]])
    cmds = []
    for cid in range(len(w0.commands) // U.CMD_SIZE):
        c = w0.commands
        o = U.CMD_SIZE * cid
        rec = [struct.unpack_from('<H', c, o + U.C_CMD_MODE)[0], struct.unpack_from('<I', c, o + U.C_CATS)[0],
               c[o + U.C_SIDE], c[o + U.C_SORT], c[o + U.C_FIELD]]
        if any(rec):
            cmds.append([cid] + rec)
    abil = []
    for aid in range(len(w0.abilities) // E.ABIL_SIZE):
        a = E.ABIL_SIZE * aid
        rec = [w0.abilities[a + U.A_CMD], struct.unpack_from('<H', w0.abilities, a + U.A_ON)[0],
               w0.abilities[a + U.A_HIDE]]
        if any(rec):
            abil.append([aid] + rec)
    return {'case': vec['case'], 'args': vec['args'], 'items': items, 'magic': magic, 'commands': cmds,
            'abilities': abil, 'links': [list(x) for x in U._links(w0)],
            'answers': [w0.save_enabled, w0.teleport_enabled, w0.dialog_result], 'rand': w0.rand_values,
            'before': project_state(w0), 'after': project_state(lw),
            'ret': vec['expect']['ret'], 'hooks': vec['expect']['hooks'],
            'rand_used': vec['expect']['rand_used'], 'equip_log': lw.equip_log}


def cmd_export_engine(args):
    with open(args.fixture, 'rb') as fh:
        raw = fh.read()
    data = json.loads(raw)
    from ffd import __version__
    recs = [project_vector(v) for v in data['cases'] if _engine_ok(v)]
    out = {'schema': 'ffsmith.menus.use/1',
           'about': 'Engine-level projection of FFOracle menu_use_vectors.json (synthetic; '
                    'docs/development/contract_field_use.md section 4). Generated by '
                    'tools/use_oracle.py export-engine; do not edit.',
           'source': {'fixture': os.path.basename(args.fixture), 'sha256': hashlib.sha256(raw).hexdigest(),
                      'fforacle': __version__, 'schema': data['schema'], 'so_sha256': data['so_sha256']},
           'records': recs}
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(recs)} records ({len(data['cases']) - len(recs)} not engine-level)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=300)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--cases', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20261013)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'menu_use_vectors.json'))
    p = sub.add_parser('export-engine', help='project the vectors for an engine (no ARM needed)')
    p.add_argument('--fixture', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                     'menu_use_vectors.json'))
    p.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    if args.cmd == 'export-engine':
        cmd_export_engine(args)
        return
    if not HAVE_DEPS:
        sys.exit('needs `pip install unicorn pyelftools`')
    o = UseOracle(args.so)
    if args.cmd == 'diff':
        sys.exit(1 if cmd_diff(o, args) else 0)
    cmd_export(o, args)


if __name__ == '__main__':
    main()
