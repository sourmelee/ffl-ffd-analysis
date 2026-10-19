#!/usr/bin/env python3
"""Differential oracle for the battle command menu and target selection (``ffd.battle.menu``).

Runs the ORIGINAL routines of the user's own ``libjniproxy.so`` (arm64) under Unicorn on
random synthetic worlds (the field-use oracle's GameClass images plus a BattleClass image
with 13 actors, their sprite objects, six list controls with item arrays, six menu widgets,
the touch info and one frame of input) and compares every byte of each image, the objects
the routine created, the return value and the recorded calls with the Python model.

Native: ``CreateTargetIDList``, ``QuickSort``, ``JobsMenuListControl::SetFirstSelectID`` and,
per case, the callees listed in :data:`FAMILY_NATIVE`.  The widget layer is an interface:
``JobsMenuListControl::Create`` / ``Release``, ``JobsMenuListItem::SetMessage`` and
``MenuWidget::GetItem`` are answered by the harness (the model does the same,
``ffd.battle.menu.list_create`` …); constructors, ``MenuWidget`` calls, the list vtable
and the touch panel are stubs whose calls (with their arguments) are compared.

    python tools/btlmenu_oracle.py diff --n 300
    python tools/btlmenu_oracle.py export-vectors      # tests/fixtures/battle_menu_vectors.json
    python tools/btlmenu_oracle.py export-engine --out FILE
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

import use_oracle as UO  # noqa: E402
from battle_oracle import demangle  # noqa: E402
from arm_harness import HAVE_DEPS, DEFAULT_SO, HEAP, STUB_BASE, FRet  # noqa: E402
from ffd.battle import menu as M  # noqa: E402
from ffd.battle import menu_vectors as MV  # noqa: E402
from ffd.menus import equip as E  # noqa: E402
from ffd.menus import use as U  # noqa: E402

assert M.HEAP == HEAP and M.GC_ADDR == UO.UseOracle.GC and M.BC_ADDR == UO.UseOracle.BC

BASE_NATIVE = ('MATH_', '_ZN9MenuClass7IsEquipEiiib', '_ZN9GameClass10IsUseMagicEii',
               '_ZN11BattleClass20GetMagicUseLostValueER6BTLACTR8MGC_DATA',
               '_ZN9GameClass22IsItemSelectForCommandER19COMMANDABILITY_DATAR9ITEM_DATAb',
               '_ZN9GameClass22IsSmallFontUseLanguageEv', '_ZN9GameClass10GetJobDataEi', '_ZN11BattleClass18CreateTargetIDListEPiiiP6BTLACT', '_ZN9GameClass9QuickSortEPiii',
               '_ZN19JobsMenuListControl16SetFirstSelectIDEi', '_ZN9GameClass11GetItemDataEi',
               '_ZN9GameClass10GetMgcDataEi', '_ZN9GameClass21GetCommandAbilityDataEi')

SYM = {
    'addmq': '_ZN11BattleClass12AddMenuQueueER6BTLACT',
    'mqset': '_ZN11BattleClass18IsMenuQueueSettingER6BTLACT',
    'getmq': '_ZN11BattleClass12GetMenuQueueEv',
    'topmq': '_ZN11BattleClass15GetTopMenuQueueEv',
    'resetmq': '_ZN11BattleClass14ResetMenuQueueER6BTLACT',
    'actok': '_ZN11BattleClass17IsActActionEnableER6BTLACT',
    'menustop': '_ZN11BattleClass19CheckBattleMenuStopEv',
    'resetsel': '_ZN11BattleClass20ResetMenuSelectParamEv',
    'updcmd': '_ZN11BattleClass23UpdateMenuCommandScriptEii',
    'startmenu': '_ZN11BattleClass15StartBattleMenuER6BTLACT',
    'endmenu': '_ZN11BattleClass13EndBattleMenuEb',
    'menuexec': '_ZN11BattleClass14BattleMenuExecEv',
    'menumain': '_ZN11BattleClass14BattleMenuMainEv',
    'menuskill': '_ZN11BattleClass15BattleMenuSkillEv',
    'menuitem': '_ZN11BattleClass14BattleMenuItemEv',
    'skillcheck': '_ZN11BattleClass20CheckBattleMenuSkillEv',
    'skillstart': '_ZN11BattleClass20StartBattleMenuSkillEbb',
    'selitem': '_ZN11BattleClass10SelectItemER6BTLACTib',
    'cmdlist': '_ZN11BattleClass19SetBtlPlayerCommandEv',
    'tgtlist': '_ZN11BattleClass18CreateTargetIDListEPiiiP6BTLACT',
    'tgtmode': '_ZN11BattleClass18IsTargetModeEnableEi',
    'tgtok': '_ZN11BattleClass18IsSeleTargetEnableER6BTLACT',
    'settgt': '_ZN11BattleClass15SetSelectTargetEi',
    'onealll': '_ZN11BattleClass22ChangeTargetOne_or_AllEv',
    'moveply': '_ZN11BattleClass22MovePlayerTargetCursorEi',
    'moveenm': '_ZN11BattleClass21MoveEnemyTargetCursorEi',
    'cursormove': '_ZN11BattleClass13GetCursorMoveEv',
    'inittgt': '_ZN11BattleClass16InitTargetCursorEi',
    'starttgt': '_ZN11BattleClass17StartSelectTargetEi',
    'drawcur': '_ZN11BattleClass16DrawTargetCursorEii',
    'tgtdraw': '_ZN11BattleClass16SelectTargetDrawEP13MtxGraphics3D',
    'tgtexec': '_ZN11BattleClass16SelectTargetExecEv',
}

#: extra natives per case
FAMILY_NATIVE = {
    'starttgt': ('_ZN11BattleClass16InitTargetCursorEi',),
    'tgtdraw': ('_ZN11BattleClass16DrawTargetCursorEii',),
    'tgtexec': ('_ZN11BattleClass16InitTargetCursorEi', '_ZN11BattleClass15SetSelectTargetEi',
                '_ZN11BattleClass22ChangeTargetOne_or_AllEv'),
    'skillstart': ('_ZN11BattleClass20CheckBattleMenuSkillEv',),
    'resetmq': ('_ZN11BattleClass12AddMenuQueueER6BTLACT',),
    'menuexec': ('_ZN11BattleClass12AddMenuQueueER6BTLACT',),
    'menumain': ('_ZN11BattleClass12AddMenuQueueER6BTLACT', '_ZN11BattleClass18IsMenuQueueSettingER6BTLACT'),
}
#: BattleClass / GameClass callees recorded with their arguments: name → argument kinds
#: ('i' int, 'b' bool byte, 'a' BTLACT → slot, 'm' MEMBER_STATUS → index)
ARGS = {'StartSelectTarget': 'i', 'EndBattleMenu': 'b', 'StartBattleMenuEquipChange': 'ib',
        'GameClass::MakeListToCommand': 'mibb', 'SetCommand': 'ai', 'StartBattleMenu': 'a',
        'StartBattleMenuSkill': 'bb', 'StartSelectCommand': 'b', 'SetChrWaitAnim': 'a',
        'ClsWaitEffect': 'a', 'AddMenuQueue': 'a', 'SetBtlPlayerAbility': 'a',
        'CheckBattleMenuCommand': 'a', 'SetAutoModeCommand': 'a', 'GameClass::ReserveSoft': 'ii',
        'SelectItem': 'xib'}
PRINTS = dict(UO.MO.PRINTS, **{'GetItemData Err!': 'GetItemData'})

BUTTON = ('_ZN14JobsMenuButtonC1EiiiPKciiii', '_ZN14JobsMenuButtonC2EiiiPKciiii')
MOVEBTN = ('_ZN18JobsMenuMoveButtonC1ENS_16MOVE_BUTTON_TYPEEiiii',
           '_ZN18JobsMenuMoveButtonC2ENS_16MOVE_BUTTON_TYPEEiiii')
SCROLL = ('_ZN17JobsMenuScrollBarC1EP8MenuItemiiiiii', '_ZN17JobsMenuScrollBarC2EP8MenuItemiiiiii')
#: calls that are inputs or lookups, not part of the compared trace
SKIP = {'GameClass::KeyTrigger', 'GameClass::KeyRepeat', 'GameClass::GetSystemMessage',
        'GameClass::GetEnemyData', 'operator new', 'GetTouchInfo', 'MtxTouchPanel::CalcMoveLength',
        'MtxTouchPanel::CalcMovePosition', 'MtxTouchPanel::GetStartPosition',
        'MtxTouchPanel::GetHitStartTouchRectID', 'MtxTouchPanel::StartTouchRectCheck',
        'MtxTouchPanel::SetTouchRect', 'JobsMenuListControl::JobsMenuListItem::SetMessage',
        'MenuWidget::GetItem', 'memcpy', 'memset', 'GetRand'}
WIDGET_CALLS = {'MenuWidget::Finalize': 'WidgetFinalize', 'MenuWidget::Initialize': 'WidgetInitialize',
                'MenuWidget::ResetSelectState': 'ResetSelectState', 'MenuWidget::Draw': 'WidgetDraw',
                'MenuWidget::Update': 'WidgetUpdate'}


def _f(v):
    return struct.unpack('<f', struct.pack('<f', v))[0]


class BtlMenuOracle(UO.UseOracle):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path)
        self.native = BASE_NATIVE
        self.arg_count = 8
        self.world = None
        R = self.retval
        R['_ZN9GameClass16GetSystemMessageEi'] = lambda a: a[1] & 0xFFFFFFFF
        R['_ZN9GameClass12GetEnemyDataEi'] = lambda a: M.ENEMY_ADDR + 8 * ((a[1] & 0xFFFFFFFF) & 0x1FF)
        R['_Znwm'] = self._new
        for n in BUTTON:
            R[n] = self._button
        for n in MOVEBTN:
            R[n] = self._movebtn
        for n in SCROLL:
            R[n] = self._scroll
        R['_Z12GetTouchInfov'] = M.TOUCH_ADDR
        R['_ZN7MtxView12GetTouchInfoEv'] = M.TOUCH_ADDR
        R['_ZN13MtxTouchPanel14CalcMoveLengthEi'] = lambda a: FRet((self.world.inp.move_len,))
        R['_ZN13MtxTouchPanel16CalcMovePositionEi'] = lambda a: FRet((self.world.inp.move_x,
                                                                       self.world.inp.move_y))
        R['_ZN13MtxTouchPanel16GetStartPositionEi'] = lambda a: FRet((self.world.inp.start_x,
                                                                       self.world.inp.start_y))
        R['_ZN13MtxTouchPanel22GetHitStartTouchRectIDEi'] = lambda a: self.world.inp.hit_rect
        R['_ZN10MenuWidget7GetItemEi'] = lambda a: self._get_item(a)
        R['_ZN19JobsMenuListControl6CreateEi'] = self._create
        R['_ZN19JobsMenuListControl7ReleaseEv'] = self._release
        R['_ZN19JobsMenuListControl16JobsMenuListItem10SetMessageEPKc'] = self._setmsg
        R['_ZN9GameClass10KeyTriggerEi'] = lambda a: int(bool(a[1] & self.world.inp.trigger))
        R['_ZN9GameClass9KeyRepeatEi'] = lambda a: int(bool(a[1] & self.world.inp.repeat))
        # fake vtables: the list controls' (+0x10 reset, +0x70 scroll) and the scroll bar's (+0x58)
        n0 = len(self.imports)
        self.vt_slots = {}
        for k, name in enumerate(('ListVt10', 'ListVt70', 'ScrollVt58')):
            addr = STUB_BASE + 8 * (n0 + k)
            self.stub_names[addr] = name
            self.vt_slots[name] = addr
        self.scroll_vt = M.LIST_VT + 0x100

    # ---------------------------------------------------------- stubs ---
    def _seltgt_stub(self, a):
        """SelectTargetExec as BattleMenuExec's callee: answers inp.sub_ret bit0; bit1 = the
        cursor was cancelled (BC+0x7c4c cleared)."""
        if self.world.inp.sub_ret & 2:
            self.w8(M.BC_ADDR + M.B_TGT_ON, 0)
        return self.world.inp.sub_ret & 1

    def _new(self, a):
        return self.world_new(a[0])

    def world_new(self, size):
        addr = M.NEW_ADDR + self._new_top
        self._new_top += (size + 15) & ~15
        return addr

    def _button(self, a):
        self.write(a[0], bytes([M.CTOR_FILL]) * 0xc0)
        return a[0]

    def _movebtn(self, a):
        self.write(a[0], bytes([M.CTOR_FILL]) * 0xb0)
        return a[0]

    def _scroll(self, a):
        self.write(a[0], bytes([M.CTOR_FILL]) * 0xc0)
        self.w64(a[0], self.scroll_vt)
        return a[0]

    def _get_item(self, a):
        k = (a[0] - M.WIDGET_ADDR) // M.WIDGET_SIZE
        la = M.list_addr(k)
        return la if 0 <= k < M.LISTS and self.r32(la + M.L_ID, signed=True) == self.s32(a[1]) else 0

    def _create(self, a):
        la, n = a[0], self.s32(a[1])
        i = (la - M.LIST_ADDR) // M.LIST_SIZE
        base = M.ITEMS_ADDR + M.ITEMS_STRIDE * i
        self.write(base, bytes(M.ITEMS_STRIDE))
        self.write(base, struct.pack('<q', n))
        for k in range(max(0, min(n, M.ITEMS_MAX))):
            self.write(base + 8 + M.ITEM_REC * k, struct.pack('<BxxxiQq', 0, -1, 0, -1))
        self.w64(la + M.L_ITEMS, base + 8)
        self.w32(la + M.L_COUNT, n)
        return 0

    def _release(self, a):
        self.w64(a[0] + M.L_ITEMS, 0)
        return 0

    def _setmsg(self, a):
        self.w64(a[0] + 8, a[1])
        return 0

    # -------------------------------------------------------- install ---
    def install(self, w: M.World):
        super().install(w)
        self.world = w
        self._new_top = 0
        self.write(M.BC_ADDR, w.bc)
        self.write(M.OBJ_ADDR, w.objs)
        self.write(M.LIST_ADDR, w.lists)
        self.write(M.WIDGET_ADDR, w.widgets)
        self.write(M.TOUCH_ADDR, w.touch)
        self.write(M.ITEMS_ADDR, w.itemmem)
        self.write(M.NEW_ADDR, bytes(M.NEW_SIZE))
        for k in range(0x200):
            self.w64(M.ENEMY_ADDR + 8 * k, M.ENAME_BASE + k)
        self.w64(M.LIST_VT + 0x10, self.vt_slots['ListVt10'])
        self.w64(M.LIST_VT + 0x70, self.vt_slots['ListVt70'])
        self.w64(self.scroll_vt + 0x58, self.vt_slots['ScrollVt58'])
        self.w32(self.syms['g_ActivePartyCount'], w.party_count)
        self.w32(self.syms['s_ListRowCountAdj'], w.list_adj)
        self.retval['_ZN11BattleClass18SetAutoModeCommandER6BTLACT'] = w.inp.auto
        self.retval['_ZN11BattleClass16SelectTargetExecEv'] = self._seltgt_stub
        self.retval['_ZN11BattleClass10SelectItemER6BTLACTib'] = w.inp.sub_ret
        self.null_hits = []

    def after(self, w0: M.World) -> M.World:
        wa = M.World(self.image(), w0.magic, w0.commands, self.read(M.BC_ADDR, M.BC_SIZE),
                     self.read(M.OBJ_ADDR, M.OBJ_SIZE * 13), self.read(M.LIST_ADDR, M.LIST_SIZE * M.LISTS),
                     self.read(M.WIDGET_ADDR, M.WIDGET_SIZE * M.WIDGETS), self.read(M.TOUCH_ADDR, M.TOUCH_SIZE),
                     self.read(M.ITEMS_ADDR, M.ITEMS_STRIDE * M.LISTS), w0.inp, w0.party_count, w0.list_adj)
        wa.new = bytearray(self.read(M.NEW_ADDR, M.NEW_SIZE))
        return wa

    # ---------------------------------------------------------- trace ---
    def objref(self, a):
        if M.LIST_ADDR <= a < M.LIST_ADDR + M.LIST_SIZE * M.LISTS and (a - M.LIST_ADDR) % M.LIST_SIZE == 0:
            return ['list', (a - M.LIST_ADDR) // M.LIST_SIZE]
        if M.NEW_ADDR <= a < M.NEW_ADDR + M.NEW_SIZE:
            return ['new', a - M.NEW_ADDR]
        return ['?', a & 0xFFFFFFFF]

    def trace(self):
        s = self.s32
        out = []
        for n, args in self.calls:
            name = demangle(n) if n not in self.vt_slots else n
            if name in SKIP or n in ('_Znwm',):
                continue
            if name in WIDGET_CALLS:
                out.append([WIDGET_CALLS[name], (args[0] - M.WIDGET_ADDR) // M.WIDGET_SIZE])
            elif name == 'MenuWidget::AddItem':
                out.append(['AddItem', (args[0] - M.WIDGET_ADDR) // M.WIDGET_SIZE, self.objref(args[1])])
            elif name == 'JobsMenuListControl::Create':
                out.append(['ListCreate', (args[0] - M.LIST_ADDR) // M.LIST_SIZE, s(args[1])])
            elif name == 'JobsMenuListControl::Release':
                out.append(['ListRelease', (args[0] - M.LIST_ADDR) // M.LIST_SIZE])
            elif n == 'ListVt10':
                out.append(['ListReset', (args[0] - M.LIST_ADDR) // M.LIST_SIZE])
            elif n == 'ListVt70':
                out.append(['ListScroll', (args[0] - M.LIST_ADDR) // M.LIST_SIZE])
            elif n == 'ScrollVt58':
                out.append(['ScrollUpdate', self.objref(args[0])])
            elif name == 'JobsMenuListControl::SetViewEnableItemID':
                out.append(['SetViewEnableItemID', (args[0] - M.LIST_ADDR) // M.LIST_SIZE, s(args[1])])
            elif name == 'JobsMenuButton':
                out.append(['Button', self.objref(args[0]), s(args[1]), s(args[2]), s(args[3]),
                            args[4] & 0xFFFFFFFF, s(args[5]), s(args[6]), s(args[7]), s(args[8])])
            elif name == 'JobsMenuMoveButton':
                out.append(['MoveButton', self.objref(args[0]), s(args[1]), s(args[2]), s(args[3]),
                            s(args[4]), s(args[5])])
            elif name == 'JobsMenuScrollBar':
                out.append(['ScrollBar', self.objref(args[0]), self.objref(args[1]), s(args[2]), s(args[3]),
                            s(args[4]), s(args[5]), s(args[6]), s(args[7])])
            elif name == 'SoundCtrlClass::ReserveSE':
                out.append(['SE', s(args[1])])
            elif name == 'GameClass::DrawCursor':
                out.append(['DrawCursor', s(args[1]), s(args[2]), s(args[3]), s(args[4])])
            elif name == 'GameClass::_sprintf':
                fmt = self.cstr(args[1])
                key = next((v for k, v in PRINTS.items() if fmt.startswith(k)), fmt)
                out.append(['print', key, s(args[2])])
            elif name == '_FREE':
                out.append(['Free'])
            elif name in ARGS:
                row = [name.split('::')[-1]]
                for k, kind in enumerate(ARGS[name]):
                    v = args[1 + k]
                    if kind == 'x':
                        continue
                    if kind == 'i':
                        row.append(s(v))
                    elif kind == 'b':
                        row.append(v & 0xFF)
                    elif kind == 'a':
                        row.append((v - M.actor_addr(0)) // M.ACTOR_SIZE if v else None)
                    elif kind == 'm':
                        row.append((v - M.member_addr(0)) // E.MEMBER_SIZE)
                out.append(row)
            else:
                out.append([name])
        return out


def _stack_arg_patch(o: BtlMenuOracle):
    """The ninth constructor argument (``h``) is on the stack: record it as args[8]."""
    orig = o._button

    def button(a):
        a.append(o.r32(o.sp(), signed=False))
        return orig(a)
    for n in BUTTON:
        o.retval[n] = button


# ================================================================ worlds ===
def _rand_member(r, gc, idx):
    mo = E.MEMBER_BASE + E.MEMBER_SIZE * idx
    gc[mo:mo + 8] = bytes(r.randrange(0x41, 0x5b) for _ in range(8))
    struct.pack_into('<b', gc, mo + M.M_CHARA, idx)
    gc[mo + M.M_HAND] = r.randrange(2)
    struct.pack_into('<h', gc, mo + M.M_LAST_CMD, r.choice((-1, 0, r.randrange(1, 40))))
    struct.pack_into('<i', gc, mo + M.M_LAST_KIND, r.randrange(5))
    struct.pack_into('<i', gc, mo + M.M_LAST_N, r.randrange(3))
    for k in range(4):
        struct.pack_into('<h', gc, mo + M.M_LAST_PICK + 2 * k, r.choice((-1, 0, r.randrange(1, 60))))
        gc[mo + M.M_LAST_HAND + k] = r.randrange(2)
        struct.pack_into('<h', gc, mo + M.M_LAST_MODE + 2 * k, r.choice((0, 1, 4, 5, 8, 9, 11, -1)))
        struct.pack_into('<h', gc, mo + M.M_LAST_SLOT + 2 * k, r.choice((-1, r.randrange(13))))
        struct.pack_into('<h', gc, mo + M.M_LAST_ID + 2 * k, r.choice((-1, -2, -4, -6, r.randrange(13))))


def rand_world(r) -> M.World:
    u, _charas = UO.rand_use_world(r, r.choice((2, 3, 4, 4)))
    w = M.World(u.gc, u.magic, u.commands, jobs=u.jobs)       # (no routine here reads abilities)
    gc = w.gc
    for i in range(8):
        _rand_member(r, gc, i)
    ncmd = len(w.commands) // U.CMD_SIZE
    for cid in range(ncmd):
        o = U.CMD_SIZE * cid
        struct.pack_into('<Q', w.commands, o, 0x7c00_0000 + cid)
        w.commands[o + M.C_TARGET] = r.choice((0, 1, 2, 4, 8, 0x20, r.getrandbits(8)))
        struct.pack_into('<H', w.commands, o + M.C_FLAGS, r.choice((0, 0, 8, 0x10, 0x20, 0x100, 0x200, 0x108,
                                                                     r.getrandbits(16))))
    for sid in range(struct.unpack_from('<i', gc, U.MGC_COUNT)[0]):     # the spells the world uses
        struct.pack_into('<Q', w.magic, U.MGC_SIZE * sid, 0x7d00_0000 + sid)
        w.magic[U.MGC_SIZE * sid + M.G_TARGET] = r.choice((0, 1, 2, 4, 8, 0x20, 0x40, 0x80, r.getrandbits(8)))
        w.magic[U.MGC_SIZE * sid + M.G_COST_TYPE] = r.choice((0, 1, 2, 3, 1, 1))
    for iid in range(1, 0x280):
        o = E.ITEMS + E.ITEM_SIZE * iid
        if any(gc[o + 8:o + E.ITEM_SIZE]) or w.count(iid):
            struct.pack_into('<Q', gc, o, 0x7e00_0000 + iid)
            gc[o + M.I_TARGET] = r.choice((0, 0, 1, 2, 4, 8, r.getrandbits(8)))
    w.party_count = r.choice((0, 1, 2, 3, 4, 4, 5, 5, 5))
    w.list_adj = r.choice((0, 0, 0, 1, 2, 3, -5))
    bc = w.bc
    for slot in range(13):
        a = M.ACTOR_BASE + M.ACTOR_SIZE * slot
        party = slot < 5
        present = r.random() < (0.9 if (party and slot < max(1, w.party_count)) or not party else 0.4)
        bc[a + M.A_PRESENT] = 1 if present else 0
        struct.pack_into('<i', bc, a + M.A_SLOT, slot)
        struct.pack_into('<Q', bc, a + M.A_MEMBER, M.member_addr(slot % 8))
        struct.pack_into('<i', bc, a + M.A_ID, slot if party else r.randrange(0x200))
        side = (0 if party else 1) if r.random() < 0.9 else r.choice((0, 1, 2, -1))
        struct.pack_into('<i', bc, a + M.A_SIDE, side)
        st = 0
        if r.random() < 0.25:
            st |= r.choice((0x40, 0x80, 0xc0, 0x2000, 0x100))
        struct.pack_into('<I', bc, a + M.A_STATUS, st | (r.getrandbits(32) & 0x1e00 if r.random() < 0.1 else 0))
        state = 0
        if r.random() < 0.25:
            state |= r.choice((0x400, 0x20000, 0x20400, 0x2, 0x200000))
        struct.pack_into('<I', bc, a + M.A_STATE, state)
        struct.pack_into('<i', bc, a + M.A_X, r.randrange(-20, 520))
        struct.pack_into('<i', bc, a + M.A_Y, r.randrange(-20, 400))
        if r.random() < 0.9:
            struct.pack_into('<Q', bc, a + M.A_OBJ, M.OBJ_ADDR + M.OBJ_SIZE * slot)
        ob = M.OBJ_SIZE * slot
        for off in (0x1c, 0x20, 0x28, 0x2c, 0xb8, 0xbc, 0xc4, 0xc8):
            struct.pack_into('<f', w.objs, ob + off, _f(r.uniform(-50, 600)))
        for off in (0x64, 0x68, 0xb0, 0xb4):
            struct.pack_into('<f', w.objs, ob + off, _f(r.choice((r.uniform(0, 200), float(r.randrange(0, 120))))))
        w.objs[ob + 0x8e] = r.randrange(2)
        struct.pack_into('<i', bc, a + M.A_DEPTH, r.choice((0, 0, 0, 1, 2)))
        for k in range(4):
            struct.pack_into('<i', bc, a + M.A_PICK + 4 * k, r.choice((0, r.randrange(1, 60), -1)))
    # the BattleClass menu fields
    menu_slot = r.randrange(max(1, w.party_count)) if r.random() < 0.95 else None
    w.set_b64(M.B_ACTOR, M.actor_addr(menu_slot) if menu_slot is not None else 0)
    w.set_b64(M.B_LISTS, M.LIST_ADDR)
    w.set_b64(M.B_WIDGETS, M.WIDGET_ADDR)
    w.set_b64(M.B_TGT_ACTOR, M.actor_addr(r.randrange(13)) if r.random() < 0.8 else 0)
    w.set_b32(M.B_TGT_CLASS, r.getrandbits(8) if r.random() < 0.5 else r.choice((1, 2, 3, 4, 8, 0xc, 0xf, 0x10, 0x20, 0x40, 0x80, 0x84, 0x88)))
    w.set_b32(M.B_TGT_MODE, r.choice((0, 1, 4, 5, 8, 9, 11, 2, -1)))
    w.set_b32(M.B_TGT_MODE0, r.choice((0, 1, 4, 5, 8, 9, 11)))
    w.set_b32(M.B_TGT_SETTLE, r.choice((0, 0, 1, 2, -1)))
    w.set_b32(M.B_FRAME, r.choice((r.randrange(0, 1000), r.randrange(-50, 0))))
    w.set_b32(M.B_START, r.choice((0, 0, 4, 1, 2, 5)))
    w.set_b8(M.B_MEM_CMD, r.randrange(2))
    w.set_b32(M.B_COLS, r.choice((2, 3, 0, 1)))
    # list controls and their items
    for i in range(M.LISTS):
        la = M.LIST_SIZE * i
        struct.pack_into('<Q', w.lists, la, M.LIST_VT)
        struct.pack_into('<i', w.lists, la + M.L_ID, r.choice((3, 4, 5, i)))
        n = r.choice((0, 1, 2, 3, 4, 6, 9))
        struct.pack_into('<i', w.lists, la + M.L_COUNT, n)
        if r.random() < 0.9:
            struct.pack_into('<Q', w.lists, la + M.L_ITEMS, M.items_addr(i))
            base = M.ITEMS_STRIDE * i
            struct.pack_into('<q', w.itemmem, base, n)
            for k in range(n + 1):
                tid = r.choice((-2, -4, -6, r.randrange(13), r.randrange(13), -1, -3, -5))
                struct.pack_into('<BxxxiQi', w.itemmem, base + 8 + M.ITEM_REC * k, r.randrange(2),
                                 r.randrange(-1, 100), r.getrandbits(32), tid)
        struct.pack_into('<i', w.lists, la + M.L_SEL, r.choice((-1, 0, 0, 1, 2, n - 1, n)))
        struct.pack_into('<i', w.lists, la + M.L_ALT, r.choice((-1, 0, 1, 2)))
    w.touch[M.T_PENDING] = r.randrange(2)
    w.touch[M.T_UP] = r.randrange(2)
    w.touch[M.T_FLICK] = r.randrange(2)
    struct.pack_into('<i', w.touch, M.T_FLICK_FRAMES, r.randrange(0, 30))
    return w


def run_case(o: BtlMenuOracle, name: str, w: M.World, args: dict, call):
    state = MV.encode_world(w)
    w0 = MV.decode_world(state)
    o.native = BASE_NATIVE + FAMILY_NATIVE.get(name, ())
    o.install(w)
    ret = call()
    nulls = list(o.null_hits)
    wa = o.after(w0)
    _routine, kind, _fn = MV.CALLS[name]
    exp = MV.expect_of(w0, wa, MV.value(kind, ret), o.trace())
    vec = {'case': name, 'routine': MV.CALLS[name][0], 'args': args, 'state': state, 'expect': exp}
    if nulls:
        return False, [f'NULL access {nulls[:3]}'], vec
    ok, probs = MV.replay(vec)
    return ok, probs, vec


def _menu_slot(w):
    a = w.menu_actor()
    return (a - M.actor_addr(0)) // M.ACTOR_SIZE if a else None


# ================================================================= cases ===
def case_tgtlist(o, r, edge=None):
    w = rand_world(r)
    args = {'out': r.choice((0, 1, 1)), 'kind': r.choice((0, 1, 4, 5, 8, 9, 11, 2, 3, 6, 10, -1)),
            'flags': r.getrandbits(5), 'who': r.choice((-1, r.randrange(13)))}
    if r.random() < 0.3:
        w.set_b64(M.B_ACTOR, 0)
    if edge == 'all8':                                # every monster listed: the 8-wide reverse copy
        for k in range(5, 13):
            a = M.actor_addr(k)
            w.w8(a + M.A_PRESENT, 1)
            w.w64(a + M.A_OBJ, M.OBJ_ADDR + M.OBJ_SIZE * k)
            w.w32(a + M.A_SIDE, r.choice((1, 1, 2)))
            w.w32(a + M.A_STATUS, w.u32(a + M.A_STATUS) & ~0xc0)
        args['kind'] = r.choice((4, 5))
        args['flags'] |= 4
    elif edge == 'self':                              # mode 9 without a menu actor
        w.set_b64(M.B_ACTOR, 0)
        args['kind'] = 9
        args['who'] = r.choice((-1, r.randrange(13)))
    elif edge == 'oddside':                           # party slots on side 1, monsters on side 0
        for k in range(13):
            a = M.actor_addr(k)
            w.w32(a + M.A_SIDE, r.choice((0, 1, 1) if k < 5 else (0, 0, 1)))
        args['kind'] = r.choice((0, 1, 4, 5))
        args['flags'] |= 5
    out = M.NEW_ADDR if args['out'] else 0
    who = M.actor_addr(args['who']) if args['who'] >= 0 else 0
    return run_case(o, 'tgtlist', w, args, lambda: o.call(SYM['tgtlist'], o.BC, out, args['kind'],
                                                           args['flags'], who))


def case_simple(name, argf):
    def f(o, r, edge=None):
        w = rand_world(r)
        args = argf(r, w)
        vals = list(args.values())
        if name == 'tgtok':
            vals = [M.actor_addr(args['slot'])]
        return run_case(o, name, w, args, lambda: o.call(SYM[name], o.BC, *vals))
    return f


def case_settgt(o, r, edge=None):
    if edge != 'odd':
        return _SETTGT_SIMPLE(o, r)
    w = rand_world(r)
    tid = r.choice((12, 12, 0, 4, 5, r.randrange(13)))
    w.w32(M.actor_addr(tid) + M.A_SIDE, r.choice((2, -1, 1, 0, 3)))
    w.set_b32(M.B_TGT_MODE, 77)
    if r.random() < 0.5:                              # "all allies": mode 11 only if it opened in 11
        tid = -2
        w.set_b32(M.B_TGT_MODE0, r.choice((11, 11, 11, 1, 9, 10)))
    args = {'id': tid}
    return run_case(o, 'settgt', w, args, lambda: o.call(SYM['settgt'], o.BC, tid))


def _cur_actor(r, w, party):
    s = r.randrange(max(1, w.party_count)) if party else r.randrange(5, 13)
    w.set_b64(M.B_TGT_ACTOR, M.actor_addr(s))


def case_moveply(o, r, edge=None):
    w = rand_world(r)
    _cur_actor(r, w, r.random() < 0.85)
    args = {'dir': r.choice((1, 2, 1, 2, 0, 3))}
    if edge == 'near':                                # distances around 0x180, ties
        _rich(r, w)
        cur = w.b64(M.B_TGT_ACTOR)
        if not cur or (cur - M.actor_addr(0)) // M.ACTOR_SIZE >= w.party_count:
            cur = M.actor_addr(0)
            w.set_b64(M.B_TGT_ACTOR, cur)
        w.w32(cur + M.A_Y, 500)
        args['dir'] = r.choice((1, 2))
        sgn = -1 if args['dir'] == 1 else 1
        ds = [r.choice((0x13f, 0x140, 0x17f, 0x180, 0x181, 50, 50, 120)) for _ in range(5)]
        for k in range(w.party_count):
            a = M.actor_addr(k)
            if a != cur:
                w.w32(a + M.A_Y, 500 + sgn * ds[k])
    if edge == 'wrap':                                # nobody in that direction: wrap around
        cur = w.b64(M.B_TGT_ACTOR)
        args['dir'] = r.choice((1, 2))
        w.w32(cur + M.A_Y, -100 if args['dir'] == 1 else 1000)
        for k in range(5):
            if r.random() < 0.3:
                w.w32(M.actor_addr(k) + M.A_SIDE, r.choice((1, 2)))
        if r.random() < 0.3:
            w.party_count = max(w.party_count, 1)
    return run_case(o, 'moveply', w, args, lambda: o.call(SYM['moveply'], o.BC, args['dir']))


def case_moveenm(o, r, edge=None):
    w = rand_world(r)
    _cur_actor(r, w, r.random() < 0.3)
    args = {'dir': r.choice((1, 2, 4, 8, 1, 2, 4, 8, 3, 0))}
    if edge == 'axis':                                # monsters on the cursor's row / column, ties
        _rich(r, w)
        cur = M.actor_addr(r.randrange(5, 13))
        w.set_b64(M.B_TGT_ACTOR, cur)
        cx, cy = 200, 150
        w.w32(cur + M.A_X, cx)
        w.w32(cur + M.A_Y, cy)
        args['dir'] = r.choice((1, 2, 4, 8))
        for k in range(5, 13):
            a = M.actor_addr(k)
            if a == cur:
                continue
            w.w32(a + M.A_X, cx + r.choice((0, 0, 30, -30, 60)))
            w.w32(a + M.A_Y, cy + r.choice((0, 0, 30, -30, 60)))
    if edge == 'weight':                              # the across-axis distance counts double
        _rich(r, w)
        cur = M.actor_addr(r.randrange(5, 13))
        w.set_b64(M.B_TGT_ACTOR, cur)
        cx, cy = 200, 150
        w.w32(cur + M.A_X, cx)
        w.w32(cur + M.A_Y, cy)
        d = args['dir'] = r.choice((1, 2, 4, 8))
        sgn = -1 if d in (1, 4) else 1
        others = [k for k in range(5, 13) if M.actor_addr(k) != cur]
        r.shuffle(others)
        for k in others:                              # out of the way
            w.w32(M.actor_addr(k) + M.A_X, cx + 300)
            w.w32(M.actor_addr(k) + M.A_Y, cy + 300 * sgn)
        across, along = r.choice(((40, 10), (30, 20), (25, 15))), r.choice((45, 40, 35))
        pa, pb = M.actor_addr(others[0]), M.actor_addr(others[1])
        if d in (1, 2):                               # A: a little ahead, far across; B: straight ahead
            w.w32(pa + M.A_X, cx + across[0] * r.choice((-1, 1)))
            w.w32(pa + M.A_Y, cy + across[1] * sgn)
            w.w32(pb + M.A_X, cx)
            w.w32(pb + M.A_Y, cy + along * sgn)
        else:
            w.w32(pa + M.A_Y, cy + across[0] * r.choice((-1, 1)))
            w.w32(pa + M.A_X, cx + across[1] * sgn)
            w.w32(pb + M.A_Y, cy)
            w.w32(pb + M.A_X, cx + along * sgn)
    return run_case(o, 'moveenm', w, args, lambda: o.call(SYM['moveenm'], o.BC, args['dir']))


def case_cursormove(o, r, edge=None):
    w = rand_world(r)
    keys = (M.K_LEFT, M.K_RIGHT, M.K_UP, M.K_DOWN, 0x10, 0x40, 0x4, 0x100, 0x10000, 0x80000)
    if r.random() < 0.6:                              # one direction, by either of its two bits
        bits = r.choice(((0x10, 0x10000), (0x40, 0x40000), (0x4, 0x20000), (0x100, 0x80000),
                         (0x4, 0x20000), (0x100, 0x80000), (0, 0)))
        k = r.choice(bits) if r.random() < 0.7 else bits[0] | bits[1]
        w.inp = M.Input(trigger=k, repeat=0) if r.random() < 0.5 else M.Input(trigger=0, repeat=k)
    else:
        w.inp = M.Input(trigger=r.choice((0,) + keys) | (r.choice(keys) if r.random() < 0.2 else 0),
                        repeat=r.choice((0, 0) + keys))
    w.set_b32(M.B_COLS, r.choice((0, 0, 0, 1, 2, 3, 2)))     # 0 columns: up / down are no step
    return run_case(o, 'cursormove', w, {}, lambda: o.call(SYM['cursormove'], o.BC))


def _need_actor(r, w):
    if not w.menu_actor():
        w.set_b64(M.B_ACTOR, M.actor_addr(r.randrange(max(1, w.party_count))))


def _ensure_items(r, w, k):
    """List *k* gets an item array (a null one is a device crash when the routine reads it)."""
    la = M.LIST_SIZE * k
    if not struct.unpack_from('<Q', w.lists, la + M.L_ITEMS)[0]:
        n = struct.unpack_from('<i', w.lists, la + M.L_COUNT)[0]
        struct.pack_into('<Q', w.lists, la + M.L_ITEMS, M.items_addr(k))
        base = M.ITEMS_STRIDE * k
        struct.pack_into('<q', w.itemmem, base, n)
        for j in range(max(0, n) + 1):
            tid = r.choice((-2, -4, -6, r.randrange(13), r.randrange(13), -1))
            struct.pack_into('<BxxxiQi', w.itemmem, base + 8 + M.ITEM_REC * j, r.randrange(2),
                             r.randrange(-1, 100), r.getrandbits(32), tid)


def case_onealll(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    _ensure_items(r, w, w.depth() + 3)
    if edge == 'toggle':                              # singles + an "All" row, the pending touch
        _rich(r, w)
        w.set_b32(M.B_TGT_CLASS, r.choice((3, 0xc, 0xf)))
        la = _settled_list(r, w, r.choice((0, 4)))
        n = w.i32(la + M.L_COUNT)
        ks = [k for k in range(max(0, n)) if M.item_id(w, la, k) in (-2, -4)]
        w.w32(la + M.L_SEL, r.choice(ks + [n, r.randrange(max(1, n)), 0]) if ks else r.randrange(max(1, n)))
        w.w32(la + M.L_ALT, r.choice((-1, -1, 0, 1, 2)))
        if ks and r.random() < 0.5:                   # back from an "All" row: no single remembered
            w.w32(la + M.L_SEL, r.choice(ks))
            w.w32(la + M.L_ALT, r.choice((-1, -5, 0, 1)))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 1)
    return run_case(o, 'onealll', w, {}, lambda: o.call(SYM['onealll'], o.BC))


def case_inittgt(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    args = {'mode': r.choice((0, 1, 4, 5, 8, 9, 11, 2, -1, 0, 4))}
    return run_case(o, 'inittgt', w, args, lambda: o.call(SYM['inittgt'], o.BC, args['mode']))


# each bit of StartSelectTarget's priority (5, 6, 7, 0 … 4) with the lower ones it overrides
_ORDER_FLAGS = (0x20, 0x21, 0x60, 0x30, 0x40, 0x41, 0x42, 0x43, 0x45, 0x50, 0x80, 0x81, 0x84, 0x88,
                0x8c, 0x8a, 0x90, 0x01, 0x03, 0x02, 0x06, 0x04, 0x0c, 0x08, 0x18, 0x10, 0x10, 0x00)


def case_starttgt(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    if r.random() < 0.5 and w.b8(M.B_MEM_CMD):
        a = w.menu_actor()
        d = w.i32(a + M.A_DEPTH)
        m = w.u64(a + M.A_MEMBER)
        w.w16(m + M.M_LAST_PICK + 2 * d, w.i32(a + M.A_PICK + 4 * d))
    args = {'flags': r.choice((r.getrandbits(8), 1 << r.randrange(8), (1 << r.randrange(8)) | (1 << r.randrange(8))))}
    if edge == 'order':                               # combinations that test the bit order
        _rich(r, w)
        w.set_b8(M.B_MEM_CMD, 0)
        args['flags'] = r.choice(_ORDER_FLAGS)
    elif edge == 'memory':                            # the remembered mode / entry
        _rich(r, w)
        w.set_b8(M.B_MEM_CMD, 1)
        a = w.menu_actor()
        d = w.i32(a + M.A_DEPTH)
        m = w.u64(a + M.A_MEMBER)
        w.w16(m + M.M_LAST_PICK + 2 * d, w.i32(a + M.A_PICK + 4 * d))
        w.w16(m + M.M_LAST_MODE + 2 * d, r.choice((0, 1, 4, 5)))
        w.w16(m + M.M_LAST_ID + 2 * d, r.choice((-2, -4, 1, 2, 3, 6, 7, 8, 11)))
        args['flags'] = r.choice((3, 0xc, 0xf, 5))
    return run_case(o, 'starttgt', w, args, lambda: o.call(SYM['starttgt'], o.BC, args['flags']))


def case_drawcur(o, r, edge=None):
    w = rand_world(r)
    args = {'slot': r.randrange(13), 'alpha': r.choice((0, 0xff, 127, r.randrange(256)))}
    if edge == 'bit10':                               # a monster pointing at its fixed point
        _rich(r, w)
        args = {'slot': r.randrange(5, 13), 'alpha': r.choice((0xff, 127))}
        a = M.actor_addr(args['slot'])
        w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) | 0x400)
        w.w32(a + M.A_SIDE, r.choice((1, 1, 0)))
    return run_case(o, 'drawcur', w, args, lambda: o.call(SYM['drawcur'], o.BC, args['slot'], args['alpha']))


def case_tgtdraw(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    w.set_b32(M.B_TGT_SETTLE, 0 if r.random() < 0.5 else r.choice((1, 1, 1, 2, -1)))
    _ensure_items(r, w, w.depth() + 3)
    if edge == 'others':                              # "All" highlighted in mode 11 (not the actor)
        _rich(r, w)
        w.set_b32(M.B_TGT_SETTLE, 0)
        w.set_b32(M.B_TGT_CLASS, r.choice((0x10, 0x12, 3)))
        la = _settled_list(r, w, r.choice((11, 11, 1, 0)))
        w.set_b32(M.B_TGT_MODE0, r.choice((11, 11, 1)))
        n = w.i32(la + M.L_COUNT)
        ks = [k for k in range(max(0, n)) if M.item_id(w, la, k) == -2]
        w.w32(la + M.L_SEL, r.choice(ks) if ks else 0)
    return run_case(o, 'tgtdraw', w, {}, lambda: o.call(SYM['tgtdraw'], o.BC, 0))


def _rich(r, w):
    """Make most actors targetable: 4–5 listed party members, 4–8 listed monsters (the random
    worlds leave the lists short)."""
    w.party_count = r.choice((4, 5, 5))
    for s_ in range(13):
        a = M.actor_addr(s_)
        if s_ < w.party_count or (s_ >= 5 and r.random() < 0.8):
            w.w8(a + M.A_PRESENT, 1)
            w.w64(a + M.A_OBJ, M.OBJ_ADDR + M.OBJ_SIZE * s_)
            w.w32(a + M.A_SIDE, 0 if s_ < 5 else 1)
            w.w32(a + M.A_STATUS, w.u32(a + M.A_STATUS) & ~0xc0)
            w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) & ~0x20400)
    w.set_b32(M.B_TGT_CLASS, w.u32(M.BC_ADDR + M.B_TGT_CLASS) | r.choice((3, 0xc, 0xf, 5, 0xd, 0x7)))


def _settled_list(r, w, mode=None):
    """A target list built the way the game builds it (the model's InitTargetCursor on the
    case's world), then a random highlight / remembered entry."""
    if mode is None:
        mode = r.choice((0, 1, 4, 5, 8, 9, 11, 0, 4))
    M.init_target_cursor(w, mode)
    w.hooks.clear()
    w.new[:] = bytes(M.NEW_SIZE)
    w.new_top = 0
    la = M.list_ctrl(w, w.depth() + 3)
    n = w.i32(la + M.L_COUNT)
    w.w32(la + M.L_SEL, r.choice((-1, 0, 0, max(0, n - 1), r.randrange(max(1, n)), n)))
    w.w32(la + M.L_ALT, r.choice((-1, 0, r.randrange(max(1, n)))))
    if r.random() < 0.1:
        w.w32(la + M.L_COUNT, n + r.choice((-1, 1)))
    return la


def _rand_touch(r, w):
    k = r.random()
    w.set_b8(M.B_TOUCH_DOWN, int(k < 0.35))
    w.set_b8(M.B_TOUCH_UP, int(0.3 < k < 0.7))
    w.set_b8(M.B_TOUCH_DRAG, int(k > 0.6 or r.random() < 0.2))


def _rand_drag(r, w):
    mx = r.choice((0.0, r.uniform(-60, 60), r.choice((-30.0, 30.0, 20.0, -20.0, 21.0))))
    my = r.choice((0.0, r.uniform(-60, 60), r.choice((-30.0, 30.0, 20.0, -20.0, 21.0))))
    w.inp.move_len = _f(r.choice((24.0, 25.0, r.uniform(0, 80), 100.0)))
    w.inp.move_x, w.inp.move_y = _f(mx), _f(my)


def case_tgtexec(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    la = _settled_list(r, w)
    k = w.depth() + 3
    wa = M.WIDGET_SIZE * k
    w.widgets[wa + M.W_BUSY] = int(r.random() < 0.15)
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 1 if r.random() < 0.3 else r.choice((0, 2)))
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT_ID, r.choice((2, 5, 5, -5, -4, -3, -2, 0, 7)))
    n = max(0, w.i32(la + M.L_COUNT))
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT_INDEX, r.randrange(n + 1))
    _rand_touch(r, w)
    _rand_drag(r, w)
    w.inp.trigger = M.K_BACK if r.random() < 0.08 else 0
    w.inp.hit_rect = r.choice((-1, -1, 10000, r.randrange(13), r.randrange(13), r.randrange(13)))
    if edge:
        _tgtexec_edge(r, w, la, wa, edge)
    return run_case(o, 'tgtexec', w, {}, lambda: o.call(SYM['tgtexec'], o.BC))


def _listed_slots(w, lo, hi):
    return [s_ for s_ in range(lo, hi) if M._listed(w, M.actor_addr(s_))]


# (y + h/2) values whose key (y + h/2)·100 + slot differs between one rounding (the original's
# fused multiply-add) and two, for slots 2 … 12 (found by search)
_FMA_KEYS = (163.82998657226562, 163.79998779296875, 81.85999298095703, 163.76998901367188)


def _list_with_all(r, w, ids=(-2, -4, -6), modes=(0, 1, 4, 5, 8), least=1):
    """Re-settle the target list (one of *modes*) until it has one of the "all" entries *ids*
    and at least *least* rows (a few tries); its address or None."""
    for _ in range(12):
        w.set_b32(M.B_TGT_CLASS, w.u32(M.BC_ADDR + M.B_TGT_CLASS)
                  | r.choice((0x3, 0xc, 0xf, 0x1f, 0xa, 0x13, 0x4f, 0x40, 0x4a)))
        la = _settled_list(r, w, r.choice(modes))
        n = w.i32(la + M.L_COUNT)
        if n >= least and any(M.item_id(w, la, k) in ids for k in range(max(0, n))):
            return la
    return None


def _tgtexec_edge(r, w, la, wa, edge):
    _rich(r, w)
    _settled_list(r, w, r.choice((0, 1, 4, 5, 0, 4)))
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 0)
    w.widgets[wa + M.W_BUSY] = 0
    w.inp.trigger = 0
    if edge == 'switch':                              # a sprite of the other side switches the list
        flags = w.u32(M.BC_ADDR + M.B_TGT_CLASS)
        if r.random() < 0.4:                          # the class lacks the other side's single bit
            flags &= ~5
        flags |= r.choice((1, 4, 5, 0))
        w.set_b32(M.B_TGT_CLASS, flags)
        mode = r.choice((0, 1, 4, 5))
        _settled_list(r, w, mode)
        side_lo, side_hi = (0, max(1, w.party_count)) if mode >= 4 else (5, 13)
        cand = _listed_slots(w, side_lo, side_hi) or [r.randrange(side_lo, side_hi)]
        w.inp.hit_rect = r.choice(cand)
        w.set_b8(M.B_TOUCH_DOWN, r.choice((0, 1)))
        w.set_b8(M.B_TOUCH_UP, 1 - w.b8(M.B_TOUCH_DOWN))
    elif edge == 'flick':                             # a vertical drag through the flick gate
        w.set_b8(M.B_TOUCH_DOWN, 0)
        w.set_b8(M.B_TOUCH_UP, 0)
        w.set_b8(M.B_TOUCH_DRAG, 1)
        w.inp.move_len = 40.0
        w.inp.move_x, w.inp.move_y = _f(r.uniform(-15, 15)), r.choice((-30.0, 30.0))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 0)
        w.w8(M.TOUCH_ADDR + M.T_FLICK, r.choice((1, 1, 0)))
        w.w32(M.TOUCH_ADDR + M.T_FLICK_FRAMES, r.choice((10, 11, 15, 20, 21, 25, 30)))
    elif edge == 'allsprite':                         # an "all" entry highlighted, its side tapped
        everyone = r.random() < 0.4
        if everyone or r.random() < 0.3:
            la = _list_with_all(r, w, (-6,) if everyone else (-2, -4, -6)) or la
        n = w.i32(la + M.L_COUNT)
        ks = [k for k in range(max(0, n)) if M.item_id(w, la, k) in ((-6,) if everyone else (-2, -4, -6))]
        if ks:
            w.w32(la + M.L_SEL, r.choice(ks))
        w.inp.hit_rect = r.randrange(13)
        if everyone and r.random() < 0.6:             # a side other than party / monsters
            w.w32(M.actor_addr(w.inp.hit_rect) + M.A_SIDE, r.choice((2, 3, -1)))
        w.set_b8(M.B_TOUCH_UP, r.choice((1, 1, 1, 0)))
        w.set_b8(M.B_TOUCH_DOWN, 1 - w.b8(M.B_TOUCH_UP))
    elif edge == 'drag':                              # drags around the 24 / 20 px thresholds
        w.set_b8(M.B_TOUCH_DOWN, 0)
        w.set_b8(M.B_TOUCH_UP, 0)
        w.set_b8(M.B_TOUCH_DRAG, 1)
        w.inp.move_len = r.choice((24.0, 24.5, 22.0, 30.0, 30.0, 24.0, 22.0))
        kind = r.choice(('h', 'v', 'v', 'diag', 'edge'))
        ax, ay = r.choice({'h': ((30.0, 5.0), (30.0, 22.0)), 'v': ((5.0, 30.0), (22.0, 30.0)),
                           'diag': ((25.0, 25.0), (21.0, 21.0)),
                           'edge': ((21.0, 5.0), (20.0, 5.0), (5.0, 21.0), (5.0, 20.0))}[kind])
        w.inp.move_x, w.inp.move_y = ax * r.choice((-1, 1)), ay * r.choice((-1, 1))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 1)
        if r.random() < 0.8:                          # a list with an "all" entry and room to move
            la = _list_with_all(r, w, modes=(0, 1, 4, 5), least=3) or la
        n = w.i32(la + M.L_COUNT)
        w.w32(la + M.L_SEL, r.randrange(max(1, n)))
    elif edge == 'events':                            # each widget event
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 1)
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT_ID, r.choice((2, 5, -5, -4, -3, -2)))
        n = w.i32(la + M.L_COUNT)
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT_INDEX, r.randrange(max(1, n)))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 1)
    elif edge == 'area':                              # the list area / no rectangle
        w.inp.hit_rect = r.choice((10000, -1, -1))
        w.set_b8(M.B_TOUCH_UP, r.choice((1, 1, 0)))
        w.set_b8(M.B_TOUCH_DOWN, 1 - w.b8(M.B_TOUCH_UP))
        w.w8(M.TOUCH_ADDR + M.T_UP, r.choice((0, 1)))
        n = w.i32(la + M.L_COUNT)
        w.w32(la + M.L_SEL, r.choice((0, n - 1, n, r.randrange(max(1, n)))))
    elif edge == 'keys':                              # sort keys where the fused multiply-add shows
        for s_ in range(13):
            ob = w.u64(M.actor_addr(s_) + M.A_OBJ)
            if ob and r.random() < 0.8:
                c = r.choice(_FMA_KEYS)
                w.wf32(ob + 0x68, 2.0)
                w.wf32(ob + 0x2c, M._f32(c - 1.0))
        w.inp.hit_rect = r.choice((-1, 10000, r.randrange(13)))
        w.set_b8(M.B_TOUCH_UP, r.choice((1, 0)))
        w.set_b8(M.B_TOUCH_DOWN, 1 - w.b8(M.B_TOUCH_UP))
    elif edge == 'listtap':                           # a sprite that is a list entry
        n = w.i32(la + M.L_COUNT)
        ks = [k for k in range(max(0, n)) if 0 <= M.item_id(w, la, k) < 13]
        if ks:
            k = r.choice(ks)
            w.inp.hit_rect = M.item_id(w, la, k)
            w.w32(la + M.L_SEL, k if r.random() < 0.5 else r.choice(ks))
        w.set_b8(M.B_TOUCH_UP, r.choice((1, 0)))
        w.set_b8(M.B_TOUCH_DOWN, r.choice((1, 0)))


def _mklist_id(r, w, nm, kind):
    """One non-empty MakeListToCommand entry."""
    if kind == 'item':
        return r.choice([k for k in range(1, 0x280) if w.count(k)] or [1])
    return r.randrange(1, nm)


def _rand_mklist(r, w, nm, kind):
    """A MakeListToCommand output (GameClass+0x17654 / +0x1766c): spell or item ids with
    zeros, sometimes whole empty rows."""
    n = r.choice((0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, r.randrange(30)))
    ids = []
    for _ in range(n):
        if r.random() < 0.3:
            ids.append(0)
        elif kind == 'item':
            ids.append(r.choice([k for k in range(1, 0x280) if w.count(k)] or [1]) if r.random() < 0.7
                       else r.randrange(1, 0x280))
        else:
            ids.append(r.randrange(1, nm))
    if n >= 6 and r.random() < 0.5:
        c = r.choice((2, 3))
        k = r.randrange(0, n - c + 1)
        ids[k:k + c] = [0] * c
    struct.pack_into('<i', w.gc, M.G_MKLIST_N, n)
    for k in range(n + 3):
        struct.pack_into('<i', w.gc, M.G_MKLIST + 4 * k, ids[k] if k < n else r.choice((0, 0, 5)))


def _menu_world(r, state=None):
    w = rand_world(r)
    _need_actor(r, w)
    a = w.menu_actor()
    w.w32(a + M.A_DEPTH, r.choice((0, 0, 1)))
    ncmd = len(w.commands) // U.CMD_SIZE
    w.set_b32(M.B_CMD, r.randrange(ncmd))
    w.set_b8(M.B_MENU_ON, r.choice((1, 1, 0)))
    w.set_b32(M.B_STATE, state if state is not None else r.choice((1, 2, 3, 4, 5)))
    if r.random() < 0.3:
        w.w32(a + M.A_ACT, w.u32(a + M.A_ACT) | 0x40000000)
    w.w32(a + M.A_MP, r.choice((0, 5, 20, 99, 999)))
    w.w32(a + M.A_KIND, r.randrange(5))
    st = r.choice((0, 0, 0x8, 0x20, 0x28))
    w.w32(a + M.A_STATUS, (w.u32(a + M.A_STATUS) & ~0x28) | st)
    return w


def _fill_list(r, w, n, kind, nm):
    w.set_b32(M.B_LIST_N, n)
    for k in range(n):
        if r.random() < 0.25:
            v = r.choice((0, -1))
        elif kind == 'item':
            v = r.choice([k2 for k2 in range(1, 0x280) if w.count(k2)] or [1]) if r.random() < 0.7 else r.randrange(1, 0x280)
        else:
            v = r.randrange(1, nm)
        w.set_b32(M.B_LIST + 4 * k, v)


def _prep_list(r, w, li, n):
    la = M.LIST_SIZE * li
    struct.pack_into('<Q', w.lists, la + M.L_ITEMS, M.items_addr(li))
    struct.pack_into('<i', w.lists, la + M.L_COUNT, n)
    base = M.ITEMS_STRIDE * li
    w.itemmem[base:base + M.ITEMS_STRIDE] = bytes(M.ITEMS_STRIDE)
    struct.pack_into('<q', w.itemmem, base, n)
    for k in range(n):
        struct.pack_into('<BxxxiQq', w.itemmem, base + 8 + M.ITEM_REC * k, r.randrange(2), r.randrange(-1, 99),
                         r.choice((0, 0x1234)), -1)


def case_skillcheck(o, r, edge=None):
    w = _menu_world(r)
    nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
    st = w.b32(M.B_STATE)
    n = r.choice((0, 1, 2, 4, 6, 9, 12))
    _fill_list(r, w, n, 'item' if st in (3, 4, 5) else 'spell', nm)
    d1 = w.depth() + 1
    la = M.LIST_SIZE * d1
    head = r.random() < 0.4
    cols = r.choice((2, 3))
    _prep_list(r, w, 5 if st in (4, 5) else d1, n + (cols if head and st == 3 else 0) + r.choice((0, 0, 1)))
    if st == 3:
        w.lists[la + M.L_HEAD] = int(head)
        struct.pack_into('<i', w.lists, la + M.L_COLS, cols)
        struct.pack_into('<i', w.lists, la + M.L_HEAD_ID, r.choice((-2, 0, 7)))
    if edge:
        _skillcheck_edge(r, w, edge, nm)
    return run_case(o, 'skillcheck', w, {}, lambda: o.call(SYM['skillcheck'], o.BC))


def _skillcheck_edge(r, w, edge, nm):
    a = w.menu_actor()
    m = w.u64(a + M.A_MEMBER)
    if edge == 'magic':                               # categories, Silence / Toad, cost scaling
        w.set_b32(M.B_STATE, 2)
        n = r.choice((4, 6, 9, 12))
        _fill_list(r, w, n, 'spell', nm)
        _prep_list(r, w, w.depth() + 1, n + 1)
        w.w32(a + M.A_ACT, w.u32(a + M.A_ACT) & ~0x40000000 if r.random() < 0.7 else w.u32(a + M.A_ACT))
        w.w32(a + M.A_STATUS, (w.u32(a + M.A_STATUS) & ~0x28) | r.choice((0, 8, 0x20, 0x28)))
        w.w8(a + M.A_PRESENT, 1)
        w.w32(a + M.A_SIDE, r.choice((0, 0, 1)))
        w.w32(a + M.A_MP, r.choice((0, 3, 10, 30, 99, 5, 10, 20)))
        w.w32(m + 0x190, r.choice((0, 50, -50, 120)))
        w.w32(m + 0x154, r.choice((0, 25, 50)))
        w.w32(m + 0x194, r.choice((0, 50, -30, 150)))
        chara = struct.unpack('<b', bytes([w.r8(m + M.M_CHARA)]))[0]
        for k in range(n):
            sid = w.b32(M.B_LIST + 4 * k)
            if sid > 0:
                g = w.mgc(sid)
                w.magic[g + M.G_CAT] = r.choice((1, 2, 3, 3, 0, 0x10, 0x11, 0x12, 5))
                w.magic[g + M.G_USE] = r.choice((0, 0x20, 0x40, 0x60))
                w.magic[g + M.G_COST_TYPE] = r.choice((0, 1, 2, 3))
                w.magic[g + M.G_COST] = r.choice((0, 1, 5, 10, 20, 60))
                if r.random() < 0.8:
                    w.gc[M.MEMBER_BASE + M.MEMBER_SIZE * chara + M.M_CASTABLE + (sid >> 3)] |= 1 << (sid & 7)
        sids = [w.b32(M.B_LIST + 4 * k) for k in range(n) if w.b32(M.B_LIST + 4 * k) > 0]
        if sids and r.random() < 0.5:                 # the category scaling decides alone
            sid = r.choice(sids)
            g = w.mgc(sid)
            w.magic[g + M.G_CAT] = r.choice((1, 2, 3, 3, 4))
            w.magic[g + M.G_USE] = 0
            w.magic[g + M.G_COST_TYPE] = r.choice((1, 2))
            w.magic[g + M.G_COST] = 10
            w.w32(a + M.A_SIDE, 0)
            w.w32(a + M.A_STATUS, w.u32(a + M.A_STATUS) & ~0x28)
            w.w32(a + M.A_ACT, w.u32(a + M.A_ACT) & ~0x40000000)
            w.w32(a + M.A_MP, r.choice((10, 14, 15)))
            w.w32(m + 0x190, 0)
            w.w32(m + 0x154, 0)
            w.w32(m + 0x194, 50)
            w.gc[M.MEMBER_BASE + M.MEMBER_SIZE * chara + M.M_CASTABLE + (sid >> 3)] |= 1 << (sid & 7)
    elif edge == 'equip':                             # the equipment change: right / left hand
        w.set_b32(M.B_STATE, r.choice((4, 5)))
        n = r.choice((3, 5, 8))
        cands = [k for k in range(1, 0x280) if w.count(k)] or [1]
        w.set_b32(M.B_LIST_N, n)
        for k in range(n):
            w.set_b32(M.B_LIST + 4 * k, r.choice(cands + [0]))
        _prep_list(r, w, 5, n + 1)
        chara = w.i32(a + M.A_ID)
        if 0 <= chara < 0x18:                         # the two hands differ: a lock, the other hand
            mo = w.m(chara)
            lock = struct.unpack_from('<I', w.gc, mo + E.M_LOCK)[0] & ~3
            struct.pack_into('<I', w.gc, mo + E.M_LOCK, lock | r.choice((0, 1, 2, 0)))
            if r.random() < 0.5:
                w.set_slot(chara, r.choice((0, 1)), r.choice(cands + [0]))


def case_skillstart(o, r, edge=None):
    w = _menu_world(r, r.choice((1, 2, 3, 3)))
    nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
    cid = w.b32(M.B_CMD)
    item = r.random() < 0.5
    o_ = U.CMD_SIZE * cid
    cats = struct.unpack_from('<I', w.commands, o_ + M.C_CATS)[0]
    struct.pack_into('<I', w.commands, o_ + M.C_CATS, (cats | 1) if item else (cats & ~1))
    struct.pack_into('<H', w.commands, o_ + M.C_MODE, r.choice((0, 2, 4, 6, 1, 3, 7, r.getrandbits(16))))
    _rand_mklist(r, w, nm, 'item' if item else 'spell')
    args = {'build': r.choice((1, 1, 1, 0)), 'keep': r.choice((0, 0, 1))}
    a = w.menu_actor()
    m = w.u64(a + M.A_MEMBER)
    if r.random() < 0.5:                          # the remembered pick is in the list
        k = r.randrange(max(1, struct.unpack_from('<i', w.gc, M.G_MKLIST_N)[0]))
        w.w16(m + M.M_LAST_PICK + 2 * w.depth(), struct.unpack_from('<i', w.gc, M.G_MKLIST + 4 * k)[0])
    if r.random() < 0.3:
        w.w16(m + r.choice((0x4e, 0x50)), w.i16(m + M.M_LAST_PICK + 2 * w.depth()))
    if edge == 'counts':                          # the empty-row compaction and the count rounding
        args = {'build': 1, 'keep': r.choice((0, 1))}
        mode = struct.unpack_from('<H', w.commands, o_ + M.C_MODE)[0]
        cols3 = r.random() < 0.7
        struct.pack_into('<H', w.commands, o_ + M.C_MODE, (mode | 4) if cols3 else (mode & ~4))
        c = 3 if cols3 else 2
        kind = 'item' if item else 'spell'
        ids = [_mklist_id(r, w, nm, kind) for _ in range(r.choice((5, 8, 10, 11, 4, 7)))]
        if r.random() < 0.6:                      # a row start with two (or three) empty entries
            q = r.randrange(0, max(1, len(ids) // c - 1))
            gap = [0, 0] + ([0] if r.random() < 0.5 else [_mklist_id(r, w, nm, kind)])
            ids[q * c:q * c] = gap
        struct.pack_into('<i', w.gc, M.G_MKLIST_N, len(ids))
        for k in range(len(ids) + 3):
            struct.pack_into('<i', w.gc, M.G_MKLIST + 4 * k, ids[k] if k < len(ids) else r.choice((0, 0, 5)))
    if edge == 'equipmem':                        # remembered from a hand: the equipment change
        args = {'build': 1, 'keep': r.choice((0, 0, 1))}
        w.set_b8(M.B_MEM_CMD, 1)
        struct.pack_into('<I', w.commands, o_ + M.C_CATS, cats | 1)
        w.w8(m + M.M_LAST_HAND + w.depth(), r.choice((1, 1, 0)))
        w.w16(m + r.choice((0x4e, 0x50, 0x50, 0x52)), w.i16(m + M.M_LAST_PICK + 2 * w.depth()))
    if not args['build']:
        d1 = w.depth() + 1
        _fill_list(r, w, r.choice((0, 2, 4)), 'item' if item else 'spell', nm)
        _prep_list(r, w, d1, w.b32(M.B_LIST_N) + 3)
        struct.pack_into('<i', w.lists, M.LIST_SIZE * d1 + M.L_COLS, r.choice((2, 3)))
    return run_case(o, 'skillstart', w, args, lambda: o.call(SYM['skillstart'], o.BC, args['build'], args['keep']))


def case_selitem(o, r, edge=None):
    w = _menu_world(r, 3)
    args = {'item': r.choice((0, -1, r.randrange(1, 0x280), r.choice([k for k in range(1, 0x280) if w.count(k)] or [1])))}
    args['keep'] = r.choice((0, 1))
    cid = w.b32(M.B_CMD)
    if r.random() < 0.6:                          # make the item acceptable to the command
        o_ = U.CMD_SIZE * cid
        struct.pack_into('<H', w.commands, o_ + M.C_MODE,
                         struct.unpack_from('<H', w.commands, o_ + M.C_MODE)[0] | 0x100)
        if args['item'] > 0:
            io = E.ITEMS + E.ITEM_SIZE * args['item']
            struct.pack_into('<H', w.gc, io + 0x20, struct.unpack_from('<H', w.gc, io + 0x20)[0] | 4)
    if args['item'] > 0 and r.random() < 0.5:
        io = E.ITEMS + E.ITEM_SIZE * args['item']
        nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
        struct.pack_into('<HH', w.gc, io + M.I_MAGIC_A, r.randrange(nm), r.randrange(nm))
    if edge == 'accept':                              # accepted: every play kind / class source
        o_ = U.CMD_SIZE * cid
        if args['item'] < 1:
            args['item'] = r.randrange(1, 0x280)
        io = E.ITEMS + E.ITEM_SIZE * args['item']
        struct.pack_into('<H', w.commands, o_ + M.C_MODE, struct.unpack_from('<H', w.commands, o_ + M.C_MODE)[0] | 0x100)
        struct.pack_into('<H', w.gc, io + 0x20, struct.unpack_from('<H', w.gc, io + 0x20)[0] | 4)
        struct.pack_into('<H', w.commands, o_ + M.C_FLAGS, r.choice((0, 0x100, 0x200, 8, 0x108, 0x208)))
        w.gc[io + M.I_TARGET] = r.choice((0, 0, 2, 4))
        nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
        for k in range(nm):
            if r.random() < 0.3:
                w.magic[U.MGC_SIZE * k + M.G_TARGET] = 0
    a = w.menu_actor()
    return run_case(o, 'selitem', w, args, lambda: o.call(SYM['selitem'], o.BC, a, args['item'], args['keep']))


def case_cmdlist(o, r, edge=None):
    w = _menu_world(r)
    ncmd = len(w.commands) // U.CMD_SIZE
    n = r.choice((0, 1, 3, 4, 5, 6, 4))
    w.set_b32(M.B_CMD_N, n)
    for k in range(n):
        w.set_b32(M.B_CMDS + 4 * k, r.randrange(ncmd))
    struct.pack_into('<i', w.gc, 0xc, r.choice((0, 1, 2, 3, 3, 3, 4, 6, 8, 9, 40, -1)))  # the language
    return run_case(o, 'cmdlist', w, {}, lambda: o.call(SYM['cmdlist'], o.BC))


def _rand_queue(r, w):
    n = w.party_count
    for i in range(M.MQ_LEN):
        w.set_b64(M.B_MQ + 8 * i, 0)
    h = r.randrange(M.MQ_LEN)
    k = r.choice((0, 0, 1, 2, 3, 4, 6))
    for j in range(k):
        slot = r.choice(list(range(max(1, n))) + [r.randrange(13)])
        w.set_b64(M.B_MQ + 8 * ((h + j) % M.MQ_LEN), 0 if r.random() < 0.08 else M.actor_addr(slot))
    w.set_b32(M.B_MQ_HEAD, h)
    w.set_b32(M.B_MQ_TAIL, (h + k) % M.MQ_LEN)
    for i in range(M.MQ_LEN):
        if r.random() < 0.05:
            w.set_b64(M.B_MQ + 8 * i, M.actor_addr(r.randrange(13)))
    for i in range(M.MQ_LEN):
        w.set_b64(M.B_MQ_TMP + 8 * i, r.choice((0, M.actor_addr(r.randrange(13)))))


def _rand_actor_flags(r, w, a):
    w.w32(a + M.A_STATUS, w.u32(a + M.A_STATUS) | r.choice((0, 0, 0, 0x40, 0x80, 0x200, 0x400, 0x800, 0x1000, 0x100)))
    w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) | r.choice((0, 0, 0, 2, 1 << 21, 1 << 23, 1 << 24, 1 << 25, 1 << 28,
                                                           0x20000, 0x1000000, r.getrandbits(32))))
    w.w32(a + M.A_STOP, r.choice((0, 0, 0, 1, -3, 5)))
    w.w32(a + M.A_RESULT, w.u32(a + M.A_RESULT) | (0x80000 if r.random() < 0.8 else 0) | r.getrandbits(8))
    w.w32(a + M.A_ACT, r.choice((0, 0x100, 0x100000, 0x40000000, r.getrandbits(32))))


def _one_flag(r, w, a):
    """At most one blocking condition, so each bit of the "can act" masks decides alone."""
    w.w32(a + M.A_STATUS, 0)
    w.w32(a + M.A_STATE, 0)
    w.w32(a + M.A_STOP, 0)
    w.w32(a + M.A_RESULT, 0x80000)
    k = r.choice(('none', 'status', 'status', 'status', 'state', 'stop', 'result'))
    if k == 'status':
        w.w32(a + M.A_STATUS, r.choice((0x40, 0x80, 0x100, 0x200, 0x400, 0x200, 0x400, 0x800, 0x1000, 0x2000)))
    elif k == 'state':
        w.w32(a + M.A_STATE, 2)
    elif k == 'stop':
        w.w32(a + M.A_STOP, r.choice((1, 5)))
    elif k == 'result':
        w.w32(a + M.A_RESULT, 0)


def case_slotfn(name):
    def f(o, r, edge=None):
        w = rand_world(r)
        _rand_queue(r, w)
        slot = r.choice(list(range(max(1, w.party_count))) + [r.randrange(13)])
        args = {'slot': slot}
        a = M.actor_addr(slot)
        _rand_actor_flags(r, w, a)
        if edge == 'flags':
            _one_flag(r, w, a)
        return run_case(o, name, w, args, lambda: o.call(SYM[name], o.BC, a))
    return f


def case_nullary(name):
    def f(o, r, edge=None):
        w = rand_world(r)
        _rand_queue(r, w)
        _need_actor(r, w)
        _rand_actor_flags(r, w, w.menu_actor())
        w.set_b32(M.B_PHASE, r.choice((2, 2, 2, 3, 0)))
        if name == 'menustop' and r.random() < 0.1:
            w.set_b64(M.B_ACTOR, 0)
        if edge == 'flags':                           # one blocking status / state bit at a time
            a = w.menu_actor() or M.actor_addr(0)
            w.set_b64(M.B_ACTOR, a)
            w.set_b32(M.B_PHASE, 2)
            _one_flag(r, w, a)
        return run_case(o, name, w, {}, lambda: o.call(SYM[name], o.BC))
    return f


def case_updcmd(o, r, edge=None):
    w = rand_world(r)
    args = {'cmd': r.randrange(0, 0x40)}
    return run_case(o, 'updcmd', w, args, lambda: o.call(SYM['updcmd'], o.BC, args['cmd'], r.randrange(9)))


def case_startmenu(o, r, edge=None):
    w = rand_world(r)
    slot = r.randrange(max(1, w.party_count))
    a = M.actor_addr(slot)
    _rand_actor_flags(r, w, a)
    for k in range(0x60):
        w.w8(a + M.A_REC + k, r.getrandbits(8) if r.random() < 0.3 else 0)
    w.w32(a + M.A_WAIT, r.randrange(3))
    w.w32(a + M.A_SONG, r.randrange(3))
    if r.random() < 0.4:                              # singing / dancing when the menu opens
        w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) | 1 << 21)
        w.w32(a + M.A_SONG, r.choice((1, 2, 5)))
    return run_case(o, 'startmenu', w, {'slot': slot}, lambda: o.call(SYM['startmenu'], o.BC, a))


def case_endmenu(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    a = w.menu_actor()
    _rand_actor_flags(r, w, a)
    w.set_b8(M.B_MENU_ON, r.choice((1, 1, 1, 0)))
    w.set_b32(M.B_PHASE, r.choice((2, 2, 2, 3)))
    w.set_b32(M.B_CMD, r.randrange(30))
    w.set_b32(M.B_CONTROL, r.getrandbits(32))
    struct.pack_into('<i', w.gc, M.G_CURSOR_MEMORY, r.choice((1, 1, 0, 2)))
    d = r.choice((0, 1, 2, 2, 4))
    w.w32(a + M.A_DEPTH, d)
    w.w32(a + M.A_KIND, r.randrange(5))
    for k in range(4):
        w.w32(a + M.A_PICK + 4 * k, r.randrange(-1, 200))
        w.w8(a + M.A_HAND + k, r.randrange(3))
        w.w32(a + M.A_TMODE + 4 * k, r.choice((0, 1, 4, 5, 8, 9, 11)))
        w.w64(a + M.A_TPTR + 8 * k, r.choice((0, M.actor_addr(r.randrange(13)))))
        w.w32(a + M.A_TID + 4 * k, r.choice((-2, -4, -6, r.randrange(13))))
    args = {'commit': r.choice((0, 1, 1))}
    if edge == 'config':                              # only option value 1 remembers
        w.set_b8(M.B_MENU_ON, 1)
        w.set_b32(M.B_PHASE, 2)
        args['commit'] = 1
        struct.pack_into('<i', w.gc, M.G_CURSOR_MEMORY, r.choice((0, 1, 2, -1)))
    if edge == 'memo':                                # a Memorandom pick (act bit30) committed with
        w.set_b8(M.B_MENU_ON, 1)                      # the memory on: only the reset is written
        w.set_b32(M.B_PHASE, 2)
        args['commit'] = 1
        struct.pack_into('<i', w.gc, M.G_CURSOR_MEMORY, 1)
        act = w.u32(a + M.A_ACT) & ~0x40000000
        w.w32(a + M.A_ACT, act | (0x40000000 if r.random() < 0.7 else 0))
        m = w.u64(a + M.A_MEMBER)
        for k in range(0x494, 0x4c4):                 # a stale record, so every reset byte shows
            w.w8(m + k, r.getrandbits(8))
    return run_case(o, 'endmenu', w, args, lambda: o.call(SYM['endmenu'], o.BC, args['commit']))


def case_menuexec(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    _rand_queue(r, w)
    a = w.menu_actor()
    _rand_actor_flags(r, w, a)
    if r.random() < 0.6:
        w.w32(a + M.A_STATUS, w.u32(a + M.A_STATUS) & ~0x1ec0)
        w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) & ~2)
        w.w32(a + M.A_STOP, 0)
        w.w32(a + M.A_RESULT, w.u32(a + M.A_RESULT) | 0x80000)
    w.set_b32(M.B_PHASE, r.choice((2, 2, 2, 2, 3)))
    w.set_b32(M.B_DELAY, r.choice((0, 0, 1, 1, 2, 4, -1)))
    w.set_b32(M.B_STATE, r.choice((0, 1, 2, 3, 4, 5, 6, -1)))
    w.set_b8(M.B_TGT_ON, r.choice((0, 0, 1)))
    w.set_b8(M.B_SWITCH, r.choice((0, 1)))
    w.set_b8(M.B_MENU_ON, r.choice((1, 1, 1, 0)))
    ncmd = len(w.commands) // U.CMD_SIZE
    cid = r.randrange(ncmd)
    w.set_b32(M.B_CMD, cid)
    w.set_b8(M.B_CMD_ON + cid, r.choice((1, 1, 1, 0)))
    w.set_b32(M.B_TGT_SETTLE, r.choice((0, 1, 2)))
    w.set_b32(M.B_MENU_FRAMES, r.randrange(100))
    struct.pack_into('<i', w.gc, M.G_CURSOR_MEMORY, r.choice((1, 1, 0)))
    n = r.choice((0, 2, 4, 5))
    w.set_b32(M.B_CMD_N, n)
    for k in range(n):
        w.set_b32(M.B_CMDS + 4 * k, r.randrange(ncmd))
    if n and r.random() < 0.5:
        w.w16(w.u64(a + M.A_MEMBER) + M.M_LAST_CMD, w.b32(M.B_CMDS + 4 * r.randrange(n)))
    w.inp = M.Input(trigger=r.choice((0, 0, M.K_SWITCH, 2, 0x80)), auto=r.choice((0, 0, 0, 1)),
                    sub_ret=r.choice((0, 1, 1, 2)))
    w.w32(a + M.A_DEPTH, r.choice((0, 0, 1, 2)))
    w.set_b32(M.B_TGT_MODE, r.choice((0, 1, 4, 5, 8, 9, 11)))
    w.set_b32(M.B_TGT_MODE0, r.choice((0, 1, 4, 5, 8, 9, 11)))
    w.set_b32(M.B_TGT_ID, r.choice((-2, -4, -6, r.randrange(13))))
    if edge:
        _menuexec_edge(r, w, a, edge)
    return run_case(o, 'menuexec', w, {}, lambda: o.call(SYM['menuexec'], o.BC))


def _can_act(w, a):
    w.w32(a + M.A_STATUS, w.u32(a + M.A_STATUS) & ~0x1ec0)
    w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) & ~2)
    w.w32(a + M.A_STOP, 0)
    w.w32(a + M.A_RESULT, w.u32(a + M.A_RESULT) | 0x80000)


def _menuexec_edge(r, w, a, edge):
    _can_act(w, a)
    w.set_b32(M.B_PHASE, 2)
    w.set_b32(M.B_DELAY, 0)
    w.inp.auto = 0
    cid = w.b32(M.B_CMD)
    if edge == 'confirm':                             # a target confirmed: the depth record(s)
        w.set_b32(M.B_STATE, r.choice((1, 2, 3)))
        w.set_b8(M.B_TGT_ON, 1)
        w.set_b8(M.B_CMD_ON + cid, 1)
        w.set_b8(M.B_MENU_ON, 1)
        w.inp.sub_ret = 1
        w.inp.trigger = 0
        struct.pack_into('<H', w.commands, U.CMD_SIZE * cid + M.C_FLAGS,
                         r.choice((0, 0x10, 0x20, 0x30, 0x10, r.getrandbits(16))))
        w.w32(a + M.A_DEPTH, r.choice((0, 0, 1)))
        w.set_b64(M.B_TGT_ACTOR, r.choice((0, M.actor_addr(r.randrange(13)))))
    elif edge == 'cancel':                            # the target cursor cancelled
        w.set_b32(M.B_STATE, r.choice((1, 2, 3)))
        w.set_b8(M.B_TGT_ON, 1)
        w.set_b8(M.B_CMD_ON + cid, 1)
        w.inp.sub_ret = r.choice((2, 2, 0))
        w.inp.trigger = 0
    elif edge == 'states':                            # each menu state's handler
        w.set_b32(M.B_STATE, r.choice((1, 2, 3, 4, 5)))
        w.set_b8(M.B_TGT_ON, 0)
        w.set_b8(M.B_CMD_ON + cid, r.choice((1, 1, 0)))
        w.inp.trigger = 0
    elif edge == 'open':                              # state 0: the cursor memory search
        w.set_b32(M.B_STATE, 0)
        w.set_b8(M.B_TGT_ON, 0)
        struct.pack_into('<i', w.gc, M.G_CURSOR_MEMORY, 1)
        n = r.choice((2, 4, 5))
        w.set_b32(M.B_CMD_N, n)
        ncmd = len(w.commands) // U.CMD_SIZE
        for k in range(n):
            w.set_b32(M.B_CMDS + 4 * k, r.randrange(1, ncmd))
        m = w.u64(a + M.A_MEMBER)
        w.w16(m + M.M_LAST_CMD, w.b32(M.B_CMDS + 4 * r.randrange(n)) if r.random() < 0.7 else r.randrange(1, 40))
        w.inp.trigger = 0
    elif edge == 'switch':                            # key 0x82 passes the menu on
        w.set_b8(M.B_SWITCH, 1)
        w.set_b32(M.B_STATE, r.choice((1, 2, 3)))
        w.inp.trigger = M.K_SWITCH
        if r.random() < 0.3:                          # nobody waiting: the key does nothing
            w.set_b32(M.B_MQ_TAIL, w.b32(M.B_MQ_HEAD))
        elif w.b32(M.B_MQ_HEAD) == w.b32(M.B_MQ_TAIL):
            h = w.b32(M.B_MQ_HEAD)
            p = M.actor_addr(r.randrange(max(1, w.party_count)))
            w.set_b64(M.B_MQ + 8 * h, p)
            w.set_b32(M.B_MQ_TAIL, (h + 1) % M.MQ_LEN)
            if r.random() < 0.7:
                _can_act(w, p)
        w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) | (r.choice((0, 1)) << 25))


def _menu_input(r, w, k, list_id, n_rows=None):
    """Widget k's frame result + touch flags + a drag for the menu input handlers."""
    wa = M.WIDGET_SIZE * k
    w.widgets[wa + M.W_BUSY] = int(r.random() < 0.1)
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 1 if r.random() < 0.35 else r.choice((0, 2)))
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT_ID, r.choice((2, 3, 4, 7, 7, 3, 4, 0)))
    la = M.LIST_SIZE * k
    n = max(0, struct.unpack_from('<i', w.lists, la + M.L_COUNT)[0])
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT_INDEX, r.randrange(max(1, n)))
    struct.pack_into('<i', w.lists, la + M.L_ID, list_id if r.random() < 0.9 else 9)
    _rand_touch(r, w)
    _rand_drag(r, w)
    w.inp.trigger = M.K_BACK if r.random() < 0.08 else 0
    w.inp.start_x = _f(r.uniform(-20, 520))
    w.inp.start_y = _f(r.uniform(-20, 400))
    w.inp.sub_ret = r.choice((0, 1, 1))
    w.touch[M.T_UP] = int(r.random() < 0.7)


def case_menumain(o, r, edge=None):
    w = rand_world(r)
    _need_actor(r, w)
    _rand_queue(r, w)
    for s_ in range(max(1, w.party_count)):
        a = M.actor_addr(s_)
        if not w.u64(a + M.A_OBJ):
            w.w64(a + M.A_OBJ, M.OBJ_ADDR + M.OBJ_SIZE * s_)
        _rand_actor_flags(r, w, a)
        if r.random() < 0.5:
            w.w32(a + M.A_STATUS, w.u32(a + M.A_STATUS) & ~0x18c0)
            w.w32(a + M.A_STATE, w.u32(a + M.A_STATE) & ~2)
            w.w32(a + M.A_STOP, 0)
    w.set_b64(M.B_MOVE_L, M.NEW_ADDR + 0x800)
    w.set_b64(M.B_MOVE_R, M.NEW_ADDR + 0x900)
    w.set_b8(M.B_SWITCH, r.choice((0, 1, 1)))
    w.set_b8(M.B_MEM_ON, r.choice((0, 1)))
    ncmd = len(w.commands) // U.CMD_SIZE
    n = r.choice((1, 3, 4, 5))
    w.set_b32(M.B_CMD_N, n)
    for k in range(n + 1):
        cid = r.randrange(ncmd)
        w.set_b32(M.B_CMDS + 4 * k, cid)
        w.set_b8(M.B_CMD_ON + cid, r.choice((1, 1, 0)))
    _prep_list(r, w, 0, n)
    struct.pack_into('<i', w.lists, M.L_SEL, r.choice((-1, 0, r.randrange(n), n - 1, n)))
    _menu_input(r, w, 0, M.EV_CMD)
    if r.random() < 0.4:
        w.w16(w.u64(w.menu_actor() + M.A_MEMBER) + M.M_LAST_CMD, w.b32(M.B_CMDS + 4 * r.randrange(n)))
    if edge:
        _menumain_edge(r, w, edge)
    return run_case(o, 'menumain', w, {}, lambda: o.call(SYM['menumain'], o.BC))


def _ensure_queue(r, w, slots=None):
    if w.b32(M.B_MQ_HEAD) == w.b32(M.B_MQ_TAIL):
        h = w.b32(M.B_MQ_HEAD)
        for j, s_ in enumerate(slots or [r.randrange(max(1, w.party_count))]):
            w.set_b64(M.B_MQ + 8 * ((h + j) % M.MQ_LEN), M.actor_addr(s_))
        w.set_b32(M.B_MQ_TAIL, (h + len(slots or [0])) % M.MQ_LEN)


def _menumain_edge(r, w, edge):
    wa = 0
    cur = w.menu_actor()
    w.w32(cur + M.A_STATE, w.u32(cur + M.A_STATE) | (r.choice((0, 1)) << 25))
    w.widgets[wa + M.W_BUSY] = 0
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 0)
    w.set_b8(M.B_SWITCH, 1)
    struct.pack_into('<i', w.lists, M.L_ID, M.EV_CMD)
    if edge == 'swipe':                               # horizontal swipe: pass the menu on
        w.set_b8(M.B_TOUCH_DOWN, 0)
        w.set_b8(M.B_TOUCH_UP, 0)
        w.set_b8(M.B_TOUCH_DRAG, 1)
        w.inp.move_len = 40.0
        w.inp.move_x, w.inp.move_y = r.choice((-35.0, 35.0)), _f(r.uniform(-10, 10))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, r.choice((1, 1, 0)))
        w.w8(M.TOUCH_ADDR + M.T_FLICK, 1)
        w.w32(M.TOUCH_ADDR + M.T_FLICK_FRAMES, r.choice((15, 20, 11)))
        _ensure_queue(r, w)
        if r.random() < 0.6:
            _can_act(w, w.b64(M.B_MQ + 8 * w.b32(M.B_MQ_HEAD)) or M.actor_addr(0))
    elif edge == 'sprite':                            # a tap on a party sprite
        w.set_b8(M.B_TOUCH_UP, 1)
        w.set_b8(M.B_TOUCH_DOWN, 0)
        pc = max(1, w.party_count)
        w.party_count = pc
        slot = r.randrange(pc)
        if r.random() < 0.7:
            h = w.b32(M.B_MQ_HEAD)
            w.set_b64(M.B_MQ + 8 * h, M.actor_addr(slot))
            if w.b32(M.B_MQ_TAIL) == h:
                w.set_b32(M.B_MQ_TAIL, (h + 1) % M.MQ_LEN)
        _ensure_queue(r, w)
        a = M.actor_addr(slot)
        if r.random() < 0.3:                          # a tapped member that is not waiting
            for k in range(M.MQ_LEN):
                if w.b64(M.B_MQ + 8 * k) == a:
                    w.set_b64(M.B_MQ + 8 * k, M.actor_addr(r.randrange(5, 13)))
            n = w.b32(M.B_CMD_N)
            sel = r.randrange(n)
            struct.pack_into('<i', w.lists, M.L_SEL, sel)
            w.set_b8(M.B_CMD_ON + w.b32(M.B_CMDS + 4 * sel), 1)
        w.w8(a + M.A_PRESENT, 1)
        ob = w.u64(a + M.A_OBJ)
        w.w8(ob + 0x8e, 1)
        bw = M._cvt(M._f32(w.f32(ob + 0xb0) + 40.0))
        cx = M._cvt(M._f32(w.f32(ob + 0xb8) + w.f32(ob + 0xc4)))
        h = M._cvt(M._f32(w.f32(ob + 0xb4)))
        w.set_b32(M.B_START, w.b32(M.B_START) & ~4 | r.choice((0, 4)))
        if w.b32(M.B_START) & 4:
            cx = 0x1ea - cx
        top = M._cvt(M._f32(w.f32(ob + 0xbc) + w.f32(ob + 0xc8))) - h // 2
        w.inp.start_x = _f(cx + r.uniform(-bw / 2 - 3, bw / 2 + 3))
        w.inp.start_y = _f(top + r.uniform(-3, h + 3))
        if r.random() < 0.5:                          # on / just past a box edge
            x0 = cx - bw // 2
            w.inp.start_x = float(r.choice((x0 - 2, x0 - 1, x0, x0 + bw, x0 + bw + 1, x0 + bw + 2)))
            w.inp.start_y = float(top + h // 2)
        if r.random() < 0.6:
            _can_act(w, a)
        w.w32(w.menu_actor() + M.A_STATE, w.u32(w.menu_actor() + M.A_STATE) | (r.choice((0, 1)) << 25))
    elif edge == 'button':                            # the member button (event 7) / a list tap (3)
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 1)
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT_ID, r.choice((7, 7, 3)))
        _ensure_queue(r, w)
        if r.random() < 0.6:
            _can_act(w, w.b64(M.B_MQ + 8 * w.b32(M.B_MQ_HEAD)) or M.actor_addr(0))
    elif edge == 'vswipe':                            # vertical swipe: the highlight moves
        w.set_b8(M.B_TOUCH_DOWN, 0)
        w.set_b8(M.B_TOUCH_UP, 0)
        w.set_b8(M.B_TOUCH_DRAG, 1)
        w.inp.move_len = 40.0
        w.inp.move_x, w.inp.move_y = _f(r.uniform(-10, 10)), r.choice((-35.0, 35.0))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 1)
        n = w.b32(M.B_CMD_N)
        struct.pack_into('<i', w.lists, M.L_SEL, r.choice((0, n - 1, r.randrange(n))))
    elif edge == 'lift':                              # a lift on the list picks the command
        w.set_b8(M.B_TOUCH_UP, 1)
        w.set_b8(M.B_TOUCH_DOWN, r.choice((0, 1)))
        w.set_b8(M.B_SWITCH, r.choice((0, 1)))
        n = w.b32(M.B_CMD_N)
        sel = r.randrange(n)
        struct.pack_into('<i', w.lists, M.L_SEL, sel)
        w.set_b8(M.B_MEM_ON, r.choice((0, 1)))
        if r.random() < 0.7:                          # the member's last command is this one
            w.w16(w.u64(w.menu_actor() + M.A_MEMBER) + M.M_LAST_CMD, w.b32(M.B_CMDS + 4 * sel))


def case_menulist(name, item):
    def f(o, r, edge=None):
        w = _menu_world(r, 3 if item else 2)
        nm = struct.unpack_from('<i', w.gc, U.MGC_COUNT)[0]
        n = r.choice((1, 2, 4, 6, 9))
        _fill_list(r, w, n, 'item' if item else 'spell', nm)
        for k in range(n):
            w.set_b8(M.B_LIST_ON + k, r.choice((1, 1, 0)))
        d1 = w.depth() + 1
        la = M.LIST_SIZE * d1
        head = item and r.random() < 0.5
        cols = r.choice((2, 3))
        total = n + (cols if head else 0)
        _prep_list(r, w, d1, total)
        w.lists[la + M.L_HEAD] = int(head)
        struct.pack_into('<i', w.lists, la + M.L_COLS, cols)
        struct.pack_into('<i', w.lists, la + M.L_ROWS, -(-total // cols))
        if head:
            base = M.ITEMS_STRIDE * d1 + 8
            for k in range(cols):
                struct.pack_into('<i', w.itemmem, base + M.ITEM_REC * k + 0x10, -2 if k == 0 else -1)
        struct.pack_into('<i', w.lists, la + M.L_SEL, r.choice((-1, 0, r.randrange(total), total - 1, total)))
        _menu_input(r, w, d1, M.EV_SKILL)
        if edge:
            _menulist_edge(r, w, d1, la, head, edge)
        return run_case(o, name, w, {}, lambda: o.call(SYM[name], o.BC))
    return f


def _menulist_edge(r, w, d1, la, head, edge):
    wa = M.WIDGET_SIZE * d1
    w.widgets[wa + M.W_BUSY] = 0
    struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 0)
    struct.pack_into('<i', w.lists, la + M.L_ID, M.EV_SKILL)
    w.inp.trigger = 0
    total = struct.unpack_from('<i', w.lists, la + M.L_COUNT)[0]
    if edge == 'flick':                               # a drag through the flick gate (grid move)
        w.set_b8(M.B_TOUCH_DOWN, 0)
        w.set_b8(M.B_TOUCH_UP, 0)
        w.set_b8(M.B_TOUCH_DRAG, 1)
        w.inp.move_len = 40.0
        w.inp.move_x = r.choice((-30.0, 30.0, 5.0, 20.0, -20.0))
        w.inp.move_y = r.choice((-30.0, 30.0, 5.0, 20.0, -20.0))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, r.choice((0, 0, 1)))
        w.w8(M.TOUCH_ADDR + M.T_FLICK, r.choice((1, 1, 0)))
        w.w32(M.TOUCH_ADDR + M.T_FLICK_FRAMES, r.choice((10, 11, 15, 20, 21, 25)))
        cols = struct.unpack_from('<i', w.lists, la + M.L_COLS)[0]
        if r.random() < 0.3:                          # the widget's row count is an input too
            rows = struct.unpack_from('<i', w.lists, la + M.L_ROWS)[0]
            struct.pack_into('<i', w.lists, la + M.L_ROWS, max(1, rows - 1))
        if head and r.random() < 0.5:                 # moves into / along the header row
            sel = r.randrange(min(total, 2 * cols))
        else:
            sel = r.randrange(max(1, total))
        struct.pack_into('<i', w.lists, la + M.L_SEL, sel)
    elif edge == 'grid':                              # one grid step: every direction, the 20 px
        w.set_b8(M.B_TOUCH_DOWN, 0)                   # threshold, the last row, the header row
        w.set_b8(M.B_TOUCH_UP, 0)
        w.set_b8(M.B_TOUCH_DRAG, 1)
        w.inp.move_len = 40.0
        w.inp.move_x = r.choice((-30.0, 30.0, 0.0, 20.0, -20.0, 21.0))
        w.inp.move_y = r.choice((-30.0, 30.0, 0.0, 20.0, -20.0, 21.0))
        w.w8(M.TOUCH_ADDR + M.T_PENDING, 1)
        cols = struct.unpack_from('<i', w.lists, la + M.L_COLS)[0]
        rows = struct.unpack_from('<i', w.lists, la + M.L_ROWS)[0]
        if r.random() < 0.4:                          # the widget reports a row less
            rows = max(1, rows - 1)
            struct.pack_into('<i', w.lists, la + M.L_ROWS, rows)
        k = r.random()
        if head and k < 0.5:                          # into / along the header row
            sel = r.randrange(min(total, 2 * cols))
        elif k < 0.8:                                 # the last rows
            sel = r.randrange(max(0, total - 2 * cols), total)
        else:
            sel = r.randrange(max(1, total))
        struct.pack_into('<i', w.lists, la + M.L_SEL, sel)
    elif edge == 'event':                             # the widget's list event (the header row too)
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT, 1)
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT_ID, r.choice((4, 4, 2)))
        struct.pack_into('<i', w.widgets, wa + M.W_EVENT_INDEX,
                         0 if head and r.random() < 0.5 else r.randrange(max(1, w.b32(M.B_LIST_N))))
    elif edge == 'lift':                              # a lift on an entry (the header row too)
        w.set_b8(M.B_TOUCH_UP, 1)
        w.set_b8(M.B_TOUCH_DOWN, 0)
        w.w8(M.TOUCH_ADDR + M.T_UP, r.choice((1, 1, 1, 0)))
        struct.pack_into('<i', w.lists, la + M.L_SEL, 0 if head and r.random() < 0.4 else r.randrange(max(1, total)))
        n = w.b32(M.B_LIST_N)
        for k in range(n):
            w.set_b8(M.B_LIST_ON + k, r.choice((1, 1, 1, 0)))
        w.inp.sub_ret = r.choice((0, 1, 3, 2))          # SelectItem's answer: bit0 = accepted


_SETTGT_SIMPLE = case_simple('settgt', lambda r, w: {'id': r.choice((-6, -4, -2, -1, -3, -5, 13, 100,
                                                                   r.randrange(13), r.randrange(13)))})


CASES = {
    'menumain': case_menumain, 'menuskill': case_menulist('menuskill', False),
    'menuitem': case_menulist('menuitem', True),
    'addmq': case_slotfn('addmq'), 'mqset': case_slotfn('mqset'), 'resetmq': case_slotfn('resetmq'),
    'actok': case_slotfn('actok'), 'getmq': case_nullary('getmq'), 'topmq': case_nullary('topmq'),
    'menustop': case_nullary('menustop'), 'resetsel': case_nullary('resetsel'), 'updcmd': case_updcmd,
    'startmenu': case_startmenu, 'endmenu': case_endmenu, 'menuexec': case_menuexec,
    'skillcheck': case_skillcheck, 'skillstart': case_skillstart, 'selitem': case_selitem,
    'cmdlist': case_cmdlist,
    'tgtlist': case_tgtlist,
    'tgtexec': case_tgtexec,
    'tgtmode': case_simple('tgtmode', lambda r, w: {'mode': r.choice((0, 1, 4, 5, 2, 3, 8, 9, 11, -1))}),
    'tgtok': case_simple('tgtok', lambda r, w: {'slot': r.randrange(13)}),
    'settgt': lambda o, r, edge=None: case_settgt(o, r, edge),
    'onealll': case_onealll,
    'moveply': case_moveply, 'moveenm': case_moveenm, 'cursormove': case_cursormove,
    'inittgt': case_inittgt, 'starttgt': case_starttgt,
    'drawcur': case_drawcur, 'tgtdraw': case_tgtdraw,
}
EXPORT_N = {'tgtexec': 24, 'menuexec': 20, 'menumain': 20, 'menuskill': 14, 'menuitem': 14,
            'skillstart': 16, 'skillcheck': 14, 'inittgt': 12, 'starttgt': 12, 'tgtdraw': 10,
            'selitem': 12, 'endmenu': 20, 'startmenu': 14, 'tgtlist': 12, 'moveenm': 10, 'moveply': 10,
            'resetsel': 2, 'updcmd': 3, 'getmq': 4, 'topmq': 3, 'actok': 4, 'cmdlist': 16,
            'cursormove': 20}
EDGES = (('tgtlist', 'all8'), ('tgtlist', 'oddside'), ('tgtlist', 'self'), ('moveply', 'wrap'),
         ('tgtexec', 'switch'), ('tgtexec', 'flick'), ('tgtexec', 'allsprite'), ('tgtexec', 'listtap'),
         ('tgtexec', 'drag'), ('tgtexec', 'events'), ('tgtexec', 'area'), ('tgtexec', 'keys'),
         ('settgt', 'odd'), ('onealll', 'toggle'), ('moveply', 'near'), ('moveenm', 'axis'),
         ('moveenm', 'weight'),
         ('starttgt', 'order'), ('starttgt', 'memory'), ('drawcur', 'bit10'), ('tgtdraw', 'others'),
         ('skillcheck', 'magic'), ('skillcheck', 'equip'), ('menustop', 'flags'), ('actok', 'flags'),
         ('endmenu', 'config'),
         ('menuexec', 'confirm'), ('menuexec', 'cancel'), ('menuexec', 'open'), ('menuexec', 'switch'),
         ('menuexec', 'states'), ('menumain', 'vswipe'), ('menumain', 'button'), ('menuitem', 'event'),
         ('menuskill', 'event'), ('menumain', 'swipe'), ('menumain', 'sprite'), ('menumain', 'lift'),
         ('menuskill', 'flick'), ('menuskill', 'grid'), ('menuitem', 'grid'), ('menuskill', 'lift'),
         ('menuitem', 'flick'), ('menuitem', 'lift'), ('skillstart', 'equipmem'), ('skillstart', 'counts'),
         ('selitem', 'accept'), ('endmenu', 'memo'))
EDGE_N = {'all8': 6, 'oddside': 6, 'wrap': 6, 'switch': 10, 'flick': 10, 'allsprite': 10, 'listtap': 10,
          'confirm': 12, 'cancel': 6, 'open': 8, 'swipe': 8, 'sprite': 12, 'lift': 10, 'equipmem': 14,
          'accept': 12, 'self': 6, 'states': 10, 'vswipe': 8, 'button': 10, 'drag': 20, 'events': 12,
          'area': 10, 'odd': 12, 'toggle': 14, 'near': 12, 'axis': 12, 'order': 28, 'memory': 12,
          'bit10': 10, 'others': 10, 'magic': 16, 'equip': 14, 'keys': 10,
          'grid': 16, 'event': 10, 'counts': 14, 'flags': 20, 'weight': 14, 'config': 12, 'memo': 12}


def cmd_diff(o, args):
    names = args.cases.split(',') if args.cases else list(CASES)
    if names == ['edges']:
        names = [f'{n}:{e}' for n, e in EDGES]
    r = random.Random(args.seed)
    bad_total = 0
    for name in names:
        bad, first = 0, None
        case, _, edge = name.partition(':')
        for i in range(args.n):
            ok, probs, _v = CASES[case](o, r, edge=edge or None)
            if not ok:
                bad += 1
                first = first or (i, probs)
        bad_total += bad
        print(f'{name:28s} {args.n - bad:6d}/{args.n} match'
              + (f'   first mismatch #{first[0]}: {first[1][:3]}' if first else ''), flush=True)
    return bad_total


def cmd_export(o, args):
    with open(args.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': MV.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android battle-menu / target-selection '
                    'routines (libjniproxy.so arm64 under Unicorn, tools/btlmenu_oracle.py). No game data. '
                    'Replay: ffd.battle.menu_vectors.replay.',
           'so_sha256': sha, 'seed': args.seed, 'cases': []}
    for name, fn in CASES.items():
        r = random.Random(f'{args.seed}:{name}')         # one stream per group: editing one
        for _ in range(EXPORT_N.get(name, 8)):          # generator leaves the others' vectors
            ok, probs, vec = fn(o, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out['cases'].append(vec)
    for name, edge in EDGES:
        r = random.Random(f'{args.seed}:{name}:{edge}')
        for _ in range(EDGE_N.get(edge, 6)):
            ok, probs, vec = CASES[name](o, r, edge=edge)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name} ({edge}): {probs}')
            out['cases'].append(vec)
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} vectors")


def cmd_export_engine(args):
    """Project the fixture's vectors into the engine view (``fforacle.battle.menu.engine/1``;
    no ARM needed): every vector → :func:`ffd.battle.menu_vectors.project_vector`."""
    with open(args.fixture) as fh:
        fx = json.load(fh)
    out = {'schema': MV.ENGINE_SCHEMA,
           'about': 'Engine view of tests/fixtures/battle_menu_vectors.json (contract: '
                    'docs/development/contract_battle_menu.md). Synthetic data only.',
           'source_schema': fx['schema'], 'so_sha256': fx['so_sha256'],
           'cases': [MV.project_vector(v) for v in fx['cases']]}
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} records")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=300)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--cases', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20261014)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'battle_menu_vectors.json'))
    p = sub.add_parser('export-engine', help='project the vectors for an engine (no ARM needed)')
    p.add_argument('--fixture', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                     'battle_menu_vectors.json'))
    p.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    if args.cmd == 'export-engine':
        cmd_export_engine(args)
        return 0
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = BtlMenuOracle(args.so)
    _stack_arg_patch(o)
    if args.cmd == 'diff':
        return 1 if cmd_diff(o, args) else 0
    if args.cmd == 'export-vectors':
        cmd_export(o, args)
    return 0


if __name__ == '__main__':
    sys.exit(main())
