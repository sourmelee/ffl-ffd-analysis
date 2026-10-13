#!/usr/bin/env python3
"""Differential oracle for the Ability, Job and Formation screens (``ffd.menus.ability``).

Runs the ORIGINAL routines of the user's own ``libjniproxy.so`` (arm64) under Unicorn on
random synthetic GameClass images (the field-use oracle's worlds plus a level table, job
records with growth / cells / innate abilities / learn tables, ability records with costs,
categories and priorities, members with job levels, caps, EXP, stat bonuses and ability
cells) and compares every GameClass byte, the return value and the recorded calls (sound
effects, dialogs, model reloads, widget and field calls) with the Python model.

Native inside the composite routines: everything ``tools/use_oracle.py`` runs natively, plus
``SetJobStatus`` (over the case's level table), ``InitMemberAbilitySlot``, the cell routines,
``ChangeJob``, the ability lists and their sort, ``IsJobAllMaster``, ``IsLearnJob``,
``MenuKeySelect``, the equipment helpers the Ability screen calls, and the field's
``SwapPartyMember`` / ``SetPartyMember`` / ``GetMemberPosition``.  Stubbed and recorded: the
models (``ReadPlayerJobModel``, ``MtxAnmCtrl``), dialogs, widgets, ``SetControlMember``.

    python tools/ability_oracle.py diff --n 300
    python tools/ability_oracle.py export-vectors      # tests/fixtures/menu_ability_vectors.json
    python tools/ability_oracle.py export-engine --out FILE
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
from arm_harness import HAVE_DEPS, DEFAULT_SO, HEAP  # noqa: E402
from ffd.menus import ability as A  # noqa: E402
from ffd.menus import ability_vectors as AV  # noqa: E402
from ffd.menus import equip as E  # noqa: E402
from ffd.menus import use as U  # noqa: E402

NATIVE = UO.NATIVE + (
    '_ZN9GameClass20SetMemberSlotAbilityER13MEMBER_STATUSii',
    '_ZN9GameClass20AddMemberSlotAbilityER13MEMBER_STATUSi',
    '_ZN9GameClass24ReleaseMemberSlotAbilityER13MEMBER_STATUSi',
    '_ZN9GameClass22IsSetMemberSlotAbilityER13MEMBER_STATUSii',
    '_ZN9GameClass29IsSetMemberSlotAbilityToUpperER13MEMBER_STATUSii',
    '_ZN9GameClass21InitMemberAbilitySlotER13MEMBER_STATUSb',
    '_ZN9GameClass29CreateMemberSelectAbilityListER13MEMBER_STATUSb',
    '_ZN9GameClass27SortMemberSelectAbilityListER13MEMBER_STATUSi',
    '_ZN9GameClass24MakeList_AbilitySetCheckER13MEMBER_STATUS',
    '_ZN9GameClass17IsAbilitySetCheckEi', '_ZN9GameClass12SetJobStatusER13MEMBER_STATUSb',
    '_ZN9GameClass9ChangeJobER13MEMBER_STATUSi', '_ZN9GameClass9ChangeJobER13MEMBER_STATUSib',
    '_ZN9GameClass14IsJobAllMasterER13MEMBER_STATUS', '_ZN9GameClass10IsLearnJobEi',
    '_ZN9MenuClass23CreateSelectAbilityListEP13MEMBER_STATUS', '_ZN9MenuClass13MenuKeySelectEiiib',
    '_ZN9MenuClass13CreateJobListEP13MEMBER_STATUS', '_ZN9MenuClass17GetMemberJobLvMaxEi',
    '_ZN9MenuClass14keep_jobStatusEP13MEMBER_STATUS', '_ZN9MenuClass14back_jobStatusEP13MEMBER_STATUS',
    '_ZN9MenuClass17IsEquipTakeOffAllEi', '_ZN9MenuClass24SetEquipStrongForAbilityEP13MEMBER_STATUS',
    '_ZN9GameClass29CheckRemoveAbilityEquipChangeER13MEMBER_STATUSii',
    '_ZN9GameClass20IsEquipChangeAbilityEi', '_ZN9MenuClass11AbilityFuncEv', '_ZN9MenuClass7JobFuncEv',
    '_ZN9MenuClass13FormationFuncEv', '_ZN10FieldClass15SwapPartyMemberEii',
    '_ZN10FieldClass14SetPartyMemberEii', '_ZN10FieldClass14SetPartyMemberEiii',
    '_ZN10FieldClass17GetMemberPositionEi', '_ZN9GameClass16SetPartyMemberIDEii',
    '_ZN9GameClass19GetControlMemberPosEv', '_ZN9MenuClass12InitMenuModeEibb')

SYM = {
    'setslot': '_ZN9GameClass20SetMemberSlotAbilityER13MEMBER_STATUSii',
    'addslot': '_ZN9GameClass20AddMemberSlotAbilityER13MEMBER_STATUSi',
    'release': '_ZN9GameClass24ReleaseMemberSlotAbilityER13MEMBER_STATUSi',
    'fits': '_ZN9GameClass22IsSetMemberSlotAbilityER13MEMBER_STATUSii',
    'upper': '_ZN9GameClass29IsSetMemberSlotAbilityToUpperER13MEMBER_STATUSii',
    'initslot': '_ZN9GameClass21InitMemberAbilitySlotER13MEMBER_STATUSb',
    'sellist': '_ZN9GameClass29CreateMemberSelectAbilityListER13MEMBER_STATUSb',
    'sortlist': '_ZN9GameClass27SortMemberSelectAbilityListER13MEMBER_STATUSi',
    'setcheck': '_ZN9GameClass24MakeList_AbilitySetCheckER13MEMBER_STATUS',
    'ischeck': '_ZN9GameClass17IsAbilitySetCheckEi',
    'jobstatus': '_ZN9GameClass12SetJobStatusER13MEMBER_STATUSb',
    'changejob': '_ZN9GameClass9ChangeJobER13MEMBER_STATUSib',
    'allmaster': '_ZN9GameClass14IsJobAllMasterER13MEMBER_STATUS',
    'learnjob': '_ZN9GameClass10IsLearnJobEi',
    'menulist': '_ZN9MenuClass23CreateSelectAbilityListEP13MEMBER_STATUS',
    'joblist': '_ZN9MenuClass13CreateJobListEP13MEMBER_STATUS',
    'lvmax': '_ZN9MenuClass17GetMemberJobLvMaxEi',
    'jobmaster': '_ZN9MenuClass15check_jobMasterEP13MEMBER_STATUSi',
    'joballmaster': '_ZN9MenuClass18check_jobAllMasterEP13MEMBER_STATUS',
    'abilityfunc': '_ZN9MenuClass11AbilityFuncEv', 'jobfunc': '_ZN9MenuClass7JobFuncEv',
    'formfunc': '_ZN9MenuClass13FormationFuncEv', 'open': '_ZN9MenuClass12InitMenuModeEibb',
}

LEVELS = HEAP + 0x1EA000
FWIDGET = HEAP + 0x1EB000
FITEM = HEAP + 0x1EB400
FROWS = HEAP + 0x1EB800
MASK = UO.MASK + [(A.LEVEL_PTR, 8), (E.MENU + 0xc10, 8)]


class AbilityOracle(UO.UseOracle):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path)
        self.native = tuple(NATIVE)
        R = self.retval
        R['_ZN10MenuWidget7GetItemEi'] = lambda a: FITEM if a[0] == FWIDGET else UO.WITEM

    def install(self, w: A.AbilityWorld):
        super().install(w)
        gc = self.GC
        self.write(LEVELS, w.levels)
        self.w64(gc + A.LEVEL_PTR, LEVELS)
        self.w64(UO.MSGTAB + A.MSG_JOB_CHANGED, A.MSG_JOB_CHANGED)
        form = getattr(w, 'form', None)
        if form is not None:
            self.w64(gc + E.MENU + 0xc10, FWIDGET)
            self.w32(FWIDGET + 0x40, form.active)
            self.w32(FWIDGET + 0x48, form.sel)
            self.w32(FWIDGET + 0x4c, form.pos)
            self.w32(FITEM + 0xd0, form.d0)
            self.w64(FITEM + 0xb0, FROWS)
            for k in range(8):
                self.w64(FROWS + 8 * k, FROWS + 0x100 + 0x100 * k)
                self.w8(FROWS + 0x100 + 0x100 * k + 0xb9, form.marks[k])

    def form_marks(self):
        return [self.r8(FROWS + 0x100 + 0x100 * k + 0xb9) for k in range(8)]

    def image(self) -> bytearray:
        b = bytearray(self.read(self.GC, E.GC_SIZE))
        for off, n in MASK:
            b[off:off + n] = bytes(n)
        return b

    def trace(self):
        out = []
        for n, args in self.calls:
            name = demangle(n)
            if name == 'MtxAnmCtrl::SetAnimeID':
                out.append(['SetAnimeID', self.s32(args[1])])
            elif name == 'MtxAnmCtrl::Release':
                out.append(['Release'])
            elif name == 'MtxAnmCtrl::SetParentData':
                out.append(['SetParentData'])
            elif name == 'FieldClass::SetControlMember':
                out.append(['SetControlMember', self.s32(args[1])])
            elif name in ('MenuClass::InitMenuItemCtrl',):
                out.append(['InitMenuItemCtrl'])
            elif name == 'MenuClass::InitMenuItemCtrlSelectParam':
                out.append(['InitMenuItemCtrlSelectParam', self.s32(args[1])])
            elif name == 'GameClass::_sprintf':
                fmt = self.cstr(args[1])
                key = next((v for k, v in UO.MO.PRINTS.items() if fmt.startswith(k)), fmt)
                out.append(['print', key, self.s32(args[2])])
            elif name == 'GameClass::ReadPlayerJobModel':
                out.append(['JobModel', self.s32(args[3]) - 0xb])
            else:
                out += self._one(n, args)
        return out

    def _one(self, n, args):
        save = self.calls
        self.calls = [(n, args)]
        try:
            return UO.UseOracle.trace(self)
        finally:
            self.calls = save


# ------------------------------------------------------------ generators ---

rbits = UO.rbits


def _valid_cells(r, w, mo, n):
    """n cells with well-formed runs (and sometimes junk)."""
    k = 0
    while k < n:
        if r.random() < 0.35:
            w.set_cell(mo, k, 0)
            k += 1
            continue
        aid = r.randint(1, 63)
        c = w.ab8(aid, A.A_COST)
        if c == 0:
            w.set_cell(mo, k, aid)
            k += 1
            continue
        if k + c > n:
            w.set_cell(mo, k, 0)
            k += 1
            continue
        w.set_cell(mo, k, aid)
        for i in range(1, c):
            w.set_cell(mo, k + i, -i)
        k += c
    for k in range(n, A.CELLS):
        w.set_cell(mo, k, r.choice([0, 0, 0, r.randint(-2, 63)]))
    if r.random() < 0.08:
        w.set_cell(mo, r.randint(0, A.CELLS - 1), r.choice([-1, -2, r.randint(1, 63)]))


def rand_ability_world(r, n_members=None):
    u, charas = UO.rand_use_world(r, n_members)
    w = A.AbilityWorld(u.gc, u.jobs, u.abilities, u.passive, u.magic, u.commands, u.cmd_list,
                       u.cmd_on, u.links, u.rand_values, u.save_enabled, u.teleport_enabled,
                       u.dialog_result)
    gc = w.gc
    w.form = None
    # level table: rising thresholds, HP / MP / stat rows
    L = w.levels
    thr = 0
    for lv in range(A.LEVEL_ROWS):
        o = 9 * lv
        if o + 9 <= len(L):
            struct.pack_into('>hh', L, o + 2, r.choice([r.randint(20, 9000), r.randint(-50, 30000)]),
                             r.choice([r.randint(0, 900), r.randint(-20, 2000)]))
            L[o + 6] = r.choice([r.randint(10, 99), r.randint(0, 255)])
        thr += r.choice([r.randint(5, 900), r.randint(0, 50)])
        to = 0x10 + 9 * lv
        if to + 4 <= len(L) and lv < 0x62:
            struct.pack_into('>I', L, to, thr if r.random() > 0.02 else r.getrandbits(32))
    # jobs
    njobs = r.choice([8, 12, 21, 24])
    struct.pack_into('<i', gc, A.JOB_COUNT, njobs)
    for j in range(24):
        o = E.JOB_SIZE * j
        J = w.jobs
        J[o + A.J_SIDE] = r.choice([3, 3, 1, 2, 0, r.randint(0, 255)])
        for k in range(7):
            J[o + A.J_GROWTH + k] = r.choice([100, r.randint(50, 150), r.randint(0, 255)])
        J[o + A.J_SLOTS] = r.choice([0, 1, 2, 2, 3, 4, r.randint(0, 6)])
        for k in range(6):
            J[o + A.J_INNATE + k] = r.choice([0, 0, 0, r.randint(1, 63)])
        for k in range(20):
            J[o + A.J_LEARN_KIND + k] = r.choice([1, 1, 2, 2, 3, 0, r.randint(0, 5)])
            kind = J[o + A.J_LEARN_KIND + k]
            lid = (r.choice([1, 1, 2, r.randint(0, 5)]) if kind == 3 else
                   r.randint(1, 31) if kind == 2 else r.randint(1, 63))
            struct.pack_into('<h', J, o + A.J_LEARN_ID + 2 * k, lid)
        J[o + A.J_ORDER] = r.choice([j, r.randint(0, 30), 5])
        J[o + A.J_AP] = r.choice([1, 1, 1, 0, r.randint(0, 255)])
    # abilities
    for aid in range(1, 64):
        a = E.ABIL_SIZE * aid
        B = w.abilities
        B[a + A.A_COST] = r.choice([0, 1, 1, 1, 2, 2, 3])
        B[a + A.A_CATEGORY] = r.choice([0, 0, r.randint(1, 8), r.randint(1, 4)])
        B[a + A.A_PRIORITY] = r.choice([0, 1, 2, 3, r.randint(0, 9)])
        B[a + A.A_FLAGS] = r.choice([0, 0, 0, 1, 4, 8, 5, r.randint(0, 255)])
        B[a + A.A_SORT] = r.randint(0, 30)
        B[a + A.A_SORT_FLAGS] = r.choice([0, 1, r.randint(0, 255)])
    # learned jobs
    for k in range(3):
        gc[A.LEARNED_JOBS + k] = r.choice([0xff, rbits(r, 8, 0.6), rbits(r, 8, 0.3)])
    # members
    for c in range(E.MEMBERS):
        mo = w.m(c)
        if not any(gc[mo:mo + E.MEMBER_SIZE]):
            continue
        gc[mo + A.M_JOB] = r.choice([r.randint(0, njobs - 1), r.randint(0, 23), 1])
        gc[mo + A.M_JOB_ON] = r.choice([1, 1, 1, 0, 3])
        struct.pack_into('<i', gc, mo + A.M_JOB_PTS, r.choice([0, 0, 1, 3, -1]))
        for j in range(20):
            gc[mo + A.M_JOB_LV + j] = r.choice([0, 0, r.randint(0, 20), 20, r.randint(0, 25)]) & 0xFF
            gc[mo + A.M_JOB_CAP + j] = r.choice([3, 5, r.randint(0, 20), 20, 19]) & 0xFF
        struct.pack_into('<i', gc, mo + A.M_EXP, r.choice([0, r.randint(0, 5000), r.randint(0, 200000),
                                                           r.randint(-5, 5)]))
        for off in (A.M_BONUS_HP, A.M_BONUS_MP, A.M_BONUS_HP2, A.M_BONUS_MP2):
            struct.pack_into('<h', gc, mo + off, r.choice([0, 0, r.randint(0, 300), r.randint(-50, 50)]))
        for k in range(5):
            struct.pack_into('<h', gc, mo + A.M_BONUS_STAT + 2 * k, r.choice([0, 0, r.randint(0, 20)]))
        n = r.choice([0, 1, 2, 3, 3, 4, 5, 6, r.randint(0, 6)])
        struct.pack_into('<h', gc, mo + A.M_SLOTS, n)
        _valid_cells(r, w, mo, n)
        ni = r.choice([0, 1, 2, 3, r.randint(0, 6)])
        struct.pack_into('<h', gc, mo + A.M_INNATE_N, ni)
        for k in range(6):
            struct.pack_into('<h', gc, mo + A.M_INNATE + 2 * k, r.randint(1, 63) if k < ni else r.choice([0, 0, 5]))
        struct.pack_into('<i', gc, mo + A.M_ROW, r.choice([0, 0, 1, 1, 2]))
        for k in range(16):
            gc[mo + U.M_ABIL_BITS + k] = r.choice([0, r.randint(0, 255), 0xff])
    side = w.bag()
    for k in range(16):
        gc[U.BAG_ABIL + 0x10 * side + k] = r.choice([0, r.randint(0, 255), 0xff])
    return w, charas


def _occ(w):
    return [p for p in range(8) if w.party_member(p) != -1]


def _chara(r, w, charas):
    return r.choice(charas)


def case_cells(name):
    def f(o, r, edge=None):
        w, ch = rand_ability_world(r)
        c = r.choice(ch)
        mo = w.m(c)
        n = w.slots(mo)
        cell = r.choice([r.randint(0, max(0, n - 1)), r.randint(0, max(0, n - 1)), r.randint(0, 6), r.choice([-1, 0])])
        aid = r.choice([r.randint(1, 63), r.randint(1, 63), r.randint(-2, 0) if name == 'setslot' else 0])
        if edge == 'dense':                        # crowded cells and multi-cell abilities
            n = r.randint(3, 6)
            struct.pack_into('<h', w.gc, mo + A.M_SLOTS, n)
            _dense_cells(r, w, mo, n)
            big = [a for a in range(1, 64) if w.ab8(a, A.A_COST) >= 2] or [1]
            aid = r.choice(big)
            conts = [k for k in range(n) if w.cell(mo, k) < 0]
            cell = r.choice(conts) if (conts and name == 'release') else r.randint(0, n - 1)
        args = {'chara': c, 'cell': cell, 'aid': aid}
        if name == 'setslot':
            call = lambda: o.call(SYM[name], o.GC, o.member(c), cell, aid)
        elif name == 'addslot':
            args = {'chara': c, 'aid': aid}
            call = lambda: o.call(SYM[name], o.GC, o.member(c), aid)
        elif name == 'release':
            args = {'chara': c, 'cell': max(0, cell)}
            call = lambda: o.call(SYM[name], o.GC, o.member(c), max(0, cell))
        elif name == 'fits':
            call = lambda: o.call(SYM[name], o.GC, o.member(c), cell, aid)
        else:
            aid = max(1, aid)
            cell = max(0, cell)
            args = {'chara': c, 'cell': cell, 'aid': aid}
            call = lambda: o.call(SYM[name], o.GC, o.member(c), cell, aid)
        return UO_run(o, name, w, args, call)
    return f


def _dense_cells(r, w, mo, n):
    """n cells mostly holding runs of 2-3 cells with single gaps (AddMemberSlotAbility's
    first-cell test, release on a continuation cell, the moved-up start)."""
    k = 0
    while k < n:
        if r.random() < 0.3:
            w.set_cell(mo, k, 0)
            k += 1
            continue
        cands = [a for a in range(1, 64) if 1 <= w.ab8(a, A.A_COST) <= n - k]
        if not cands:
            w.set_cell(mo, k, 0)
            k += 1
            continue
        a = r.choice(cands)
        c = w.ab8(a, A.A_COST)
        w.set_cell(mo, k, a)
        for i in range(1, c):
            w.set_cell(mo, k + i, -i)
        k += c


def UO_run(o, name, w, args, call):
    state = AV.encode_world(w)
    w0 = AV.decode_world(state)
    o.install(w)
    ret = call()
    if o.null_hits:
        raise RuntimeError(f'{name}: NULL access {o.null_hits[:3]} args {args}')
    _routine, kind, _fn = AV.CALLS[name]
    wa = A.AbilityWorld(o.image())
    wa.rand_used = len(o._used)
    if getattr(w, 'form', None) is not None:
        wa.form = A.FormWidget(w.form.active, w.form.sel, w.form.pos, w.form.d0, o.form_marks())
    else:
        wa.form = None
    exp = AV.expect_of(w0, wa, AV.ret_value(kind, ret), o.trace())
    vec = {'case': name, 'routine': AV.CALLS[name][0], 'args': args, 'state': state, 'expect': exp}
    ok, probs = AV.replay(vec)
    return ok, probs, vec


def case_simple(name):
    def f(o, r, edge=None):
        w, ch = rand_ability_world(r)
        c = r.choice(ch)
        if name == 'initslot':
            reset = r.randint(0, 1)
            return UO_run(o, name, w, {'chara': c, 'reset': reset},
                          lambda: o.call(SYM[name], o.GC, o.member(c), reset))
        if name == 'sellist':
            cmds = r.randint(0, 1)
            return UO_run(o, name, w, {'chara': c, 'commands': cmds},
                          lambda: o.call(SYM[name], o.GC, o.member(c), cmds))
        if name == 'sortlist':
            A.create_member_select_ability_list(w, w.m(c), bool(r.randint(0, 1)))
            w.hooks.clear()
            mode = r.choice([0, 1, 2, 3, 0, 1, 2])
            return UO_run(o, name, w, {'chara': c, 'mode': mode},
                          lambda: o.call(SYM[name], o.GC, o.member(c), mode))
        if name == 'setcheck':
            A.create_member_select_ability_list(w, w.m(c), False)
            w.hooks.clear()
            return UO_run(o, name, w, {'chara': c}, lambda: o.call(SYM[name], o.GC, o.member(c)))
        if name == 'ischeck':
            for k in range(0x50):
                w.gc[A.SET_CHECK + k] = r.getrandbits(8)
            aid = r.choice([r.randint(1, 63), r.randint(-40, 0), r.randint(64, 600)])
            return UO_run(o, name, w, {'aid': aid}, lambda: o.call(SYM[name], o.GC, aid))
        if name == 'jobstatus':
            init = r.randint(0, 1)
            return UO_run(o, name, w, {'chara': c, 'init': init},
                          lambda: o.call(SYM[name], o.GC, o.member(c), init))
        if name == 'changejob':
            job = r.choice([r.randint(0, 23), r.randint(0, 7)])
            un = r.choice([1, 1, 0])
            return UO_run(o, name, w, {'chara': c, 'job': job, 'unequip': un},
                          lambda: o.call(SYM[name], o.GC, o.member(c), job, un))
        if name == 'allmaster':
            if r.random() < 0.4:
                for j in range(20):
                    w.gc[w.m(c) + A.M_JOB_LV + j] = 20
            return UO_run(o, name, w, {'chara': c}, lambda: o.call(SYM[name], o.GC, o.member(c)))
        if name == 'learnjob':
            job = r.choice([r.randint(0, 19), r.randint(0, 30), -1])
            return UO_run(o, name, w, {'job': job}, lambda: o.call(SYM[name], o.GC, job))
        if name == 'menulist':
            w.set_menu32(A.MN_ABIL_SORT, r.choice([0, 1, 2, -1]))
            return UO_run(o, name, w, {'chara': c}, lambda: o.call(SYM[name], o.GC + E.MENU, o.member(c)))
        if name == 'joblist':
            return UO_run(o, name, w, {'chara': c}, lambda: o.call(SYM[name], o.GC + E.MENU, o.member(c)))
        if name == 'lvmax':
            job = r.randint(0, 19)
            return UO_run(o, name, w, {'job': job}, lambda: o.call(SYM[name], o.GC + E.MENU, job))
        if name == 'jobmaster':
            job = r.randint(0, 19)
            return UO_run(o, name, w, {'chara': c, 'job': job},
                          lambda: o.call(SYM[name], o.GC + E.MENU, o.member(c), job))
        if name == 'joballmaster':
            if r.random() < 0.4 or edge == 'j1':
                for j in range(20):
                    w.gc[w.m(c) + A.M_JOB_LV + j] = 20
                if edge == 'j1':                    # every job mastered but Freelancer
                    struct.pack_into('<i', w.gc, A.JOB_COUNT, r.choice([12, 20]))
                    w.gc[w.m(c) + A.M_JOB_LV + 1] = r.randint(0, 19)
                    w.gc[w.m(c) + A.M_JOB_ON] = 1
                    w.jobs[E.JOB_SIZE + A.J_SIDE] |= w.gc[w.m(c) + A.M_SIDE] or 1
                    w.gc[w.m(c) + A.M_SIDE] = w.gc[w.m(c) + A.M_SIDE] or 1
            return UO_run(o, name, w, {'chara': c}, lambda: o.call(SYM[name], o.GC + E.MENU, o.member(c)))
        raise KeyError(name)
    return f


def _screen_common(r, w):
    UO._screen_common(r, w)
    w.set_menu32(A.MN_ROW_H, r.choice([0, 40, 44]))
    w.set_menu32(A.MN_VIEW_H, r.choice([0, 132, 200]))


def _input(r, w, keys, trigs):
    occupied = _occ(w)
    return E.Input(repeat=r.choice([0, 0, 0] + keys),
                   trigger=r.choice([0, 0, E.K_OK, E.K_OK, E.K_CANCEL, E.K_SORT, 0x200] + trigs),
                   touch=r.choice([0, 0, 0, 1]), icon=r.choice([-1, -1, -1, -1, r.choice(occupied)]),
                   slide=r.choice([0, 0, 0, 0, 1, -1]), dialog=r.choice([0, 0, 0, 0, 0, 0, 1]))


def case_abilityfunc(o, r, edge=None):
    w, ch = rand_ability_world(r)
    _screen_common(r, w)
    occ = _occ(w)
    pos = r.choice(occ)
    w.set_menu32(A.MN_PARTY, pos)
    w.set_menu32(A.MN_NEXT, r.choice(occ))
    w.set_menu32(A.MN_MODE, r.choice([2, 2, 2, 0, 5]))
    mo = w.m(w.party_member(pos))
    A.create_select_ability_list(w, mo)
    w.hooks.clear()
    nin, n = w.innate_n(mo), w.slots(mo)
    total = nin + n
    w.set_menu32(A.MN_CUR, r.choice([r.randint(0, max(0, total - 1)), nin, nin, r.randint(0, 8)]))
    w.set_menu32(A.MN_CUR2, r.choice([0, 0, r.randint(0, max(0, w.menu32(A.MN_ROWS) - 1)), r.randint(0, 9)]))
    w.set_menu32(A.MN_STATE, r.choice([0, 0, 0, 1, 1, 1, 1, 0x14, 0x15, 0x16, 0x17, 3]))
    w.set_menu32(A.MN_ABIL_SORT, r.choice([0, 1, 2, -1, 4]))
    if r.random() < 0.7:
        w.set_menu32(A.MN_ABIL_SNAPSHOT, struct.unpack_from('<I', w.gc, mo + A.M_FLAGS)[0] & 7)
    else:
        w.set_menu32(A.MN_ABIL_SNAPSHOT, r.randint(0, 7))
    w.gc[A.MENU_FLAGS] = r.choice([0, 0, 0, 1, 2, 3])
    cur = w.menu32(A.MN_CUR)
    tap = r.choice([0, 0, 0, A.B_BACK, A.B_SORT, A.B_CELL + cur, A.B_CELL + r.randint(0, 8),
                    A.B_ROW + w.menu32(A.MN_CUR2), A.B_ROW + r.randint(0, 9)])
    w.set_menu32(A.MN_TAP, tap)
    inp = _input(r, w, [E.K_UP, E.K_DOWN, E.K_PREV, E.K_NEXT], [])
    if edge is not None:
        inp = _ability_edge(r, w, mo, edge, inp)
    o.inp = inp
    return UO_run(o, 'abilityfunc', w, UO._args(inp), lambda: o.call(SYM['abilityfunc'], o.GC + E.MENU))


def _quiet(inp, repeat=0, trigger=0):
    """An input with only *repeat* / *trigger* (no touch, icon, slide or dialog)."""
    return E.Input(repeat=repeat, trigger=trigger, touch=0, icon=-1, slide=0, dialog=0)


def _ability_edge(r, w, mo, edge, inp):
    """Targeted Ability-screen frames (the branches random frames rarely reach)."""
    flags = struct.unpack_from('<I', w.gc, mo + A.M_FLAGS)[0] & 7
    nin, n = w.innate_n(mo), w.slots(mo)
    w.set_menu32(A.MN_MODE, 2)
    w.set_menu32(A.MN_SWIPE, 0)
    if edge == 'cancel_flags':                  # after a job change: Cancel = Remove all + Equip
        w.set_menu32(A.MN_STATE, 0)
        w.gc[A.MENU_FLAGS] = r.choice([1, 2, 3])
        if r.random() < 0.4:
            for s_ in range(5):
                it = struct.unpack_from('<h', w.gc, mo + A.M_EQUIP + 2 * s_)[0]
                if it > 0:
                    w.set_count(it, 99)
        w.set_menu32(A.MN_TAP, r.choice([0, 0, A.B_BACK]))
        return _quiet(inp, trigger=E.K_CANCEL if w.menu32(A.MN_TAP) == 0 else 0)
    if edge == 'rows_cont':                     # Up / Down across continuation cells
        n = max(2, n)
        struct.pack_into('<h', w.gc, mo + A.M_SLOTS, n)
        _dense_cells(r, w, mo, n)
        w.set_menu32(A.MN_STATE, 0)
        w.gc[A.MENU_FLAGS] = 0
        w.set_menu32(A.MN_TAP, 0)
        pairs = ([(k, E.K_DOWN) for k in range(n - 1) if w.cell(mo, k) > 0 and w.cell(mo, k + 1) < 0]
                 + [(k, E.K_UP) for k in range(1, n) if w.cell(mo, k) >= 0 and w.cell(mo, k - 1) < 0])
        if pairs and r.random() < 0.8:              # next to a run's continuation cells
            k, key = r.choice(pairs)
            w.set_menu32(A.MN_CUR, nin + k)
            return _quiet(inp, repeat=key)
        w.set_menu32(A.MN_CUR, nin + r.randint(0, n - 1) if r.random() < 0.8 else r.randint(0, nin + n))
        return _quiet(inp, repeat=r.choice([E.K_UP, E.K_DOWN]))
    if edge == 'list_crem':                     # a 2-cell ability over an equip ability in its second cell
        n = max(3, n)
        struct.pack_into('<h', w.gc, mo + A.M_SLOTS, n)
        for k in range(n):
            w.set_cell(mo, k, 0)
        k = r.randint(0, n - 2)
        ones = [a for a in range(1, 64) if w.ab8(a, A.A_COST) == 1]
        twos = [a for a in range(1, 64) if w.ab8(a, A.A_COST) == 2]
        if ones and twos:
            v = r.choice(ones)
            w.set_cell(mo, k + 1, v)
            struct.pack_into('<H', w.abilities, E.ABIL_SIZE * v + E.A_EQUIP, r.randint(1, 7))
            aid = r.choice(twos)
            struct.pack_into('<H', w.abilities, E.ABIL_SIZE * aid + E.A_EQUIP, 0)
            w.gc[w.m(w.chara_at(mo)) + U.M_ABIL_BITS + (aid >> 3)] |= 1 << (aid & 7)
            B = w.abilities
            B[E.ABIL_SIZE * aid + A.A_FLAGS] &= ~0xc & 0xff
        A.create_select_ability_list(w, mo)
        w.hooks.clear()
        w.set_menu32(A.MN_STATE, 1)
        w.set_menu32(A.MN_TAP, 0)
        w.set_menu32(A.MN_CUR, nin + k)
        rows = w.menu32(A.MN_ROWS)
        ids = [struct.unpack_from('<i', w.gc, A.SEL_LIST + 4 * j)[0] for j in range(rows - 1)]
        cand = [j + 1 for j, a in enumerate(ids) if w.ab8(a, A.A_COST) == 2 and not A.is_ability_set_check(w, a)]
        w.set_menu32(A.MN_CUR2, r.choice(cand) if cand else r.randint(0, max(0, rows - 1)))
        if r.random() < 0.7:                       # Remove all blocked: an equipped stack is full
            slot = struct.unpack_from('<h', w.gc, mo + A.M_EQUIP)[0]
            if slot <= 0:
                items = [i for i in range(1, 0x280) if w.count(i) > 0]
                if items:
                    slot = r.choice(items)
                    struct.pack_into('<h', w.gc, mo + A.M_EQUIP, slot)
            if slot > 0:
                w.set_count(slot, 99)
        return _quiet(inp, trigger=E.K_OK)
    if edge == 'list_upper':                    # OK where the run only fits moved up
        n = max(2, n)
        struct.pack_into('<h', w.gc, mo + A.M_SLOTS, n)
        _dense_cells(r, w, mo, n)
        for aid in range(1, 64):
            struct.pack_into('<H', w.abilities, E.ABIL_SIZE * aid + E.A_EQUIP, 0)
        A.create_select_ability_list(w, mo)
        w.hooks.clear()
        w.set_menu32(A.MN_STATE, 1)
        w.set_menu32(A.MN_TAP, 0)
        w.set_menu32(A.MN_CUR, nin + r.choice([n - 1, n - 1, r.randint(0, n - 1)]))
        rows = w.menu32(A.MN_ROWS)
        ids = [struct.unpack_from('<i', w.gc, A.SEL_LIST + 4 * k)[0] for k in range(rows - 1)]
        big = [k + 1 for k, a in enumerate(ids) if w.ab8(a, A.A_COST) >= 2 and not A.is_ability_set_check(w, a)]
        w.set_menu32(A.MN_CUR2, r.choice(big) if big else r.randint(0, max(0, rows - 1)))
        return _quiet(inp, trigger=E.K_OK)
    if edge in ('cancel_optimal', 'switch_optimal'):
        w.set_menu32(A.MN_STATE, 0)
        w.gc[A.MENU_FLAGS] = 0
        w.set_menu32(A.MN_ABIL_SNAPSHOT, flags ^ r.randint(1, 7) if r.random() < 0.8 else flags)
        if r.random() < 0.4:                     # Optimal refused: an equipped stack is full
            for s_ in range(5):
                it = struct.unpack_from('<h', w.gc, mo + A.M_EQUIP + 2 * s_)[0]
                if it > 0:
                    w.set_count(it, 99)
        if edge == 'cancel_optimal':
            w.set_menu32(A.MN_TAP, r.choice([0, 0, A.B_BACK]))
            return _quiet(inp, trigger=E.K_CANCEL if w.menu32(A.MN_TAP) == 0 else 0)
        w.set_menu32(A.MN_TAP, 0)
        return _quiet(inp, repeat=r.choice([E.K_PREV, E.K_NEXT]))
    if edge == 'rows_move':
        w.set_menu32(A.MN_STATE, r.choice([0, 0, 0x14]))
        w.gc[A.MENU_FLAGS] = r.choice([0, 0, 1])
        total = nin + n
        w.set_menu32(A.MN_CUR, r.choice([r.randint(0, max(0, total - 1)), nin, -1, r.randint(0, total + 1)]))
        cur = w.menu32(A.MN_CUR)
        w.set_menu32(A.MN_TAP, r.choice([0, 0, A.B_CELL + cur, A.B_CELL + r.randint(0, max(0, total)),
                                         A.B_CELL + r.randint(0, max(0, total))]))
        rep = r.choice([E.K_UP, E.K_DOWN, E.K_UP, E.K_DOWN]) if w.menu32(A.MN_TAP) == 0 else 0
        return _quiet(inp, repeat=rep, trigger=r.choice([0, 0, 0, 0x200]) if w.menu32(A.MN_STATE) == 0x14 else 0)
    if edge in ('list_ok', 'list_remove'):
        w.set_menu32(A.MN_STATE, r.choice([1, 1, 1, 0x15]))
        w.set_menu32(A.MN_TAP, 0)
        if n > 0:
            w.set_menu32(A.MN_CUR, nin + r.randint(0, n - 1))
        for aid in range(1, 64):                  # equip abilities on some
            if r.random() < 0.25:
                struct.pack_into('<H', w.abilities, E.ABIL_SIZE * aid + E.A_EQUIP, r.randint(1, 7))
        if r.random() < 0.5:                      # Remove all blocked
            for s_ in range(5):
                it = struct.unpack_from('<h', w.gc, mo + A.M_EQUIP + 2 * s_)[0]
                if it > 0:
                    w.set_count(it, r.choice([98, 99]))
        rows = w.menu32(A.MN_ROWS)
        if edge == 'list_remove':
            w.set_menu32(A.MN_CUR2, 0)
            heads = [k for k in range(n) if w.cell(mo, k) > 0]
            if heads and r.random() < 0.8:          # remove an ability (an equip one, often)
                k = r.choice(heads)
                w.set_menu32(A.MN_CUR, nin + k)
                if r.random() < 0.5:
                    struct.pack_into('<H', w.abilities, E.ABIL_SIZE * w.cell(mo, k) + E.A_EQUIP, r.randint(1, 7))
        else:
            # prefer entries the member already has (set-check) and ones that do not fit
            have = [k + 1 for k in range(rows - 1)
                    if A.is_ability_set_check(w, struct.unpack_from('<i', w.gc, A.SEL_LIST + 4 * k)[0])]
            w.set_menu32(A.MN_CUR2, r.choice(([r.choice(have)] if have else []) + [r.randint(0, max(0, rows - 1))] * 3))
        return _quiet(inp, trigger=E.K_OK)
    if edge == 'list_keys':
        w.set_menu32(A.MN_STATE, r.choice([1, 1, 0x15]))
        w.set_menu32(A.MN_CUR2, r.choice([0, 0, r.randint(0, max(0, w.menu32(A.MN_ROWS) - 1)), r.randint(2, 6)]))
        w.set_menu32(A.MN_SCROLL, r.choice([0, 0, 40, 400]))
        w.set_menu32(A.MN_ROW_H, r.choice([40, 44]))
        w.set_menu32(A.MN_VIEW_H, r.choice([132, 200]))
        w.set_menu32(A.MN_TAP, r.choice([0, 0, 0, A.B_ROW + r.randint(0, 9), A.B_CELL + r.randint(0, 6)]))
        rep = r.choice([E.K_UP, E.K_DOWN, E.K_DOWN]) if w.menu32(A.MN_TAP) == 0 else 0
        return _quiet(inp, repeat=rep, trigger=r.choice([0, 0, 0x200]) if w.menu32(A.MN_STATE) == 0x15 else 0)
    raise KeyError(edge)


def case_jobfunc(o, r, edge=None):
    w, ch = rand_ability_world(r)
    _screen_common(r, w)
    occ = _occ(w)
    pos = r.choice(occ)
    w.set_menu32(A.MN_PARTY, pos)
    w.set_menu32(A.MN_MODE, r.choice([1, 1, 1, 0]))
    mo = w.m(w.party_member(pos))
    A.create_job_list(w, mo)
    w.hooks.clear()
    n = w.menu32(A.MN_JOBS_N)
    w.set_menu32(A.MN_CUR, r.choice([r.randint(0, max(0, n - 1)), r.randint(0, max(0, n - 1)), 0, r.randint(0, 12)]))
    w.set_menu32(A.MN_JOB_MODE, r.choice([0, 0, 1, 2]))
    w.set_menu32(A.MN_STATE, r.choice([0, 0, 1, 1, 1, 1, 2, 2, 10, 4]))
    w.set_menu32(A.MN_CUR2, r.choice([0, 1]))
    tap = r.choice([0, 0, 0, A.B_BACK, A.B_JOB_OK, A.B_JOB_LV, A.B_JOB_MODE, A.B_JOB_MODE + 1,
                    A.B_ROW + w.menu32(A.MN_CUR), A.B_ROW + r.randint(0, 12)])
    w.set_menu32(A.MN_TAP, tap)
    w.dialog_result = r.choice([0, 100, 100, 0x65, 0x67, 1])
    if r.random() < 0.15:
        for j in range(20):
            w.gc[mo + A.M_JOB_LV + j] = 20
        w.gc[mo + A.M_JOB_LV + 1] = r.choice([0, 0, 5])
    inp = _input(r, w, [E.K_UP, E.K_DOWN, A.K_LEFT, A.K_RIGHT, E.K_PREV, E.K_NEXT, A.K_LR], [A.K_LR])
    inp.dialog = 0
    if edge is not None:
        inp = _job_edge(r, w, mo, edge, inp)
    o.inp = inp
    return UO_run(o, 'jobfunc', w, UO._args(inp), lambda: o.call(SYM['jobfunc'], o.GC + E.MENU))


def _job_edge(r, w, mo, edge, inp):
    """Targeted Job-screen frames: the list cursor over 5..12 jobs, the cap raise, the
    preview's OK / level view, the all-master grant."""
    gc = w.gc
    w.set_menu32(A.MN_MODE, 1)
    w.set_menu32(A.MN_SWIPE, 0)
    gc[mo + A.M_JOB_ON] = 1
    if edge != 'allmaster':
        gc[mo + A.M_JOB_LV + 1] = r.choice([5, 20, 0])
        gc[mo + A.M_JOB_LV + 2] = r.choice([0, 3])           # not all mastered
    for k in range(3):
        gc[A.LEARNED_JOBS + k] = r.choice([0xff, 0xff, rbits(r, 8, 0.7)])
    side = gc[mo + A.M_SIDE] or 1
    gc[mo + A.M_SIDE] = side
    for j in range(24):
        if r.random() < 0.85:
            w.jobs[E.JOB_SIZE * j + A.J_SIDE] |= side
    A.create_job_list(w, mo)
    w.hooks.clear()
    n = w.menu32(A.MN_JOBS_N)
    w.set_menu32(A.MN_TAP, 0)
    if edge == 'cursor':
        w.set_menu32(A.MN_STATE, 1)
        w.set_menu32(A.MN_JOB_MODE, r.choice([0, 1]))
        w.set_menu32(A.MN_CUR, r.randint(0, max(0, n - 1)) if r.random() < 0.85 else r.randint(0, 12))
        if r.random() < 0.2:
            w.set_menu32(A.MN_TAP, A.B_ROW + r.randint(0, 13))
            return _quiet(inp)
        return _quiet(inp, repeat=r.choice([E.K_UP, E.K_DOWN, E.K_UP, E.K_DOWN, A.K_LEFT, A.K_RIGHT]))
    if edge == 'cursor_keys':                   # the 4-column cursor over 2..19 jobs
        for k in range(3):
            gc[A.LEARNED_JOBS + k] = rbits(r, 8, r.choice([0.3, 0.6, 0.9, 1.0]))
        A.create_job_list(w, mo)
        w.hooks.clear()
        n = w.menu32(A.MN_JOBS_N)
        w.set_menu32(A.MN_STATE, 1)
        w.set_menu32(A.MN_JOB_MODE, 0)
        key = r.choice([E.K_UP, E.K_UP, E.K_DOWN, E.K_DOWN, A.K_LEFT, A.K_RIGHT])
        top = max(0, n - 1)
        cur = {A.K_LEFT: r.choice([0, 0, r.randint(0, top)]),
               A.K_RIGHT: r.choice([top, top, r.randint(0, top)]),
               E.K_UP: r.choice([r.randint(0, 3), r.randint(4, 7), r.randint(8, 10), r.randint(12, max(12, top))]),
               E.K_DOWN: r.choice([r.randint(0, 3), r.randint(4, 7), r.randint(8, 11), r.randint(12, max(12, top))])}[key]
        w.set_menu32(A.MN_CUR, cur)
        return _quiet(inp, repeat=key)
    if edge == 'state0_ok':                     # OK on the mode row (the job system on or off)
        w.set_menu32(A.MN_STATE, 0)
        gc[mo + A.M_JOB_ON] = r.choice([0, 1, 2, 3])
        return _quiet(inp, trigger=E.K_OK)
    if edge == 'preview':                       # OK on a job: the before / after preview
        n = w.slots(mo)
        if n > 0:
            _dense_cells(r, w, mo, n)
            if r.random() < 0.3:
                w.set_cell(mo, r.randint(0, n - 1), r.choice([-1, -2, r.randint(1, 63)]))
        w.set_menu32(A.MN_STATE, 1)
        w.set_menu32(A.MN_JOB_MODE, 0)
        n = w.menu32(A.MN_JOBS_N)
        w.set_menu32(A.MN_CUR, r.randint(0, max(0, n - 1)))
        struct.pack_into('<i', gc, mo + A.M_HP, r.choice([9999, 1, r.randint(1, 500)]))
        return _quiet(inp, trigger=E.K_OK)
    if edge == 'modetap':                       # the mode row's two buttons
        w.set_menu32(A.MN_STATE, 0)
        w.set_menu32(A.MN_JOB_MODE, r.choice([0, 1]))
        w.set_menu32(A.MN_TAP, r.choice([A.B_JOB_MODE, A.B_JOB_MODE + 1]))
        return _quiet(inp)
    if edge == 'state10':                       # the cap-raise dialog's answer
        w.set_menu32(A.MN_STATE, 10)
        w.set_menu32(A.MN_CUR, r.randint(0, max(0, n - 1)))
        w.dialog_result = r.choice([100, 0x65, 0x67, 0x67, 0x67, 0, 1])
        return _quiet(inp)
    if edge == 'capup':
        w.set_menu32(A.MN_STATE, 1)
        w.set_menu32(A.MN_JOB_MODE, 1)
        w.set_menu32(A.MN_CUR, r.randint(0, max(0, n - 1)))
        struct.pack_into('<i', gc, mo + A.M_JOB_PTS, r.choice([1, 1, 3, 0]))
        if n:
            j = w.menu32(A.MN_JOBS + 4 * w.menu32(A.MN_CUR))
            gc[mo + A.M_JOB_CAP + j] = r.choice([3, 19, 20, r.randint(0, 20)])
        return _quiet(inp, trigger=E.K_OK)
    if edge in ('state2', 'state2_ok', 'state2_lv'):
        w.set_menu32(A.MN_STATE, 2)
        jobs = [w.menu32(A.MN_JOBS + 4 * k) for k in range(n)]
        if jobs and r.random() < 0.5:              # the member's own job in the list
            gc[mo + A.M_JOB] = r.choice(jobs)
        own = [k for k, j in enumerate(jobs) if j == gc[mo + A.M_JOB]]
        low = [k for k, j in enumerate(jobs) if j < 2]
        pick = own if edge == 'state2_ok' else low if edge == 'state2_lv' else own + low
        w.set_menu32(A.MN_CUR, r.choice(pick) if (pick and r.random() < 0.6) else r.randint(0, max(0, n - 1)))
        if r.random() < 0.4:                       # Remove all blocked
            for s_ in range(5):
                it = struct.unpack_from('<h', gc, mo + A.M_EQUIP + 2 * s_)[0]
                if it > 0:
                    w.set_count(it, 99)
        k = r.choice({'state2_ok': ['ok', 'tapok'], 'state2_lv': ['lr', 'taplv']}.get(
            edge, ['ok', 'ok', 'tapok', 'lr', 'taplv', 'cancel']))
        if k == 'tapok':
            w.set_menu32(A.MN_TAP, A.B_JOB_OK)
        if k == 'taplv':
            w.set_menu32(A.MN_TAP, A.B_JOB_LV)
        return _quiet(inp, trigger={'ok': E.K_OK, 'lr': A.K_LR, 'cancel': E.K_CANCEL}.get(k, 0))
    if edge == 'allmaster':
        w.set_menu32(A.MN_STATE, 1)
        struct.pack_into('<i', gc, A.JOB_COUNT, r.choice([12, 20]))
        for j in range(20):
            gc[mo + A.M_JOB_LV + j] = 20
        gc[mo + A.M_JOB_LV + 1] = r.choice([0, 0, 5])
        w.jobs[E.JOB_SIZE + A.J_AP] &= 0xfe          # Jobless earns no AP (retail): the grant is reachable
        w.set_menu32(A.MN_SWIPE, r.choice([0, 4]))
        return _quiet(inp, repeat=r.choice([0, E.K_NEXT]))
    raise KeyError(edge)


def case_formfunc(o, r, edge=None):
    w, ch = rand_ability_world(r, r.choice([2, 3, 4]))
    _screen_common(r, w)
    w.set_menu32(A.MN_MODE, 7)
    w.set_menu32(A.MN_STATE, r.choice([0, 0, 1, 1, 2]))
    w.set_menu32(A.MN_JOB_MODE, r.randint(0, 7))
    w.set_menu32(A.MN_CUR, r.randint(0, 7) if w.menu32(A.MN_STATE) == 1 else r.choice([-1, r.randint(0, 7)]))
    for k in range(8):
        w.set_menu32(0x54 + 4 * k, r.randint(0, 7))
    w.set_menu32(A.MN_TAP, r.choice([0, 0, A.B_BACK]))
    w.set_menu32(A.MN_TAP2, r.choice([0, 0, A.B_ROW + r.randint(0, 7), A.B_ROW + 9]))
    if r.random() < 0.6:
        w.form = A.FormWidget(r.choice([1, 1, 0]), r.randint(0, 7), r.randint(0, 7), -1, [0xee] * 8)
    inp = _input(r, w, [E.K_UP, E.K_DOWN], [A.K_LEFT, A.K_RIGHT])
    inp.dialog = 0
    if edge == 'toggle':                           # the picked row chosen again
        w.set_menu32(A.MN_STATE, 1)
        occ = _occ(w)
        cur = r.choice(occ * 4 + [r.randint(0, 7)])
        w.set_menu32(A.MN_CUR, cur)
        if w.party_member(cur) != -1:              # its row: front, back, or a stray value
            struct.pack_into('<i', w.gc, w.m(w.party_member(cur)) + A.M_ROW, r.choice([1, 1, 0, 2]))
        w.form = A.FormWidget(1, cur if r.random() < 0.8 else r.randint(0, 7), r.randint(0, 7), -1, [0xee] * 8)
        inp = _quiet(inp)
    elif edge == 'rowkeys':                        # Left / Right: front / back row
        w.form = None
        w.set_menu32(A.MN_STATE, r.choice([0, 0, 0, 1]))
        w.set_menu32(A.MN_JOB_MODE, r.choice(_occ(w) + [r.randint(0, 7)]))
        w.set_menu32(A.MN_TAP, 0)
        inp = _quiet(inp, trigger=r.choice([A.K_LEFT, A.K_RIGHT]))
    o.inp = inp
    return UO_run(o, 'formfunc', w, UO._args(inp), lambda: o.call(SYM['formfunc'], o.GC + E.MENU))


def case_open(o, r, edge=None):
    w, ch = rand_ability_world(r)
    occ = _occ(w)
    mode = 7 if edge == 'form' else r.choice([1, 2, 2, 7])
    w.set_menu32(A.MN_PARTY, r.choice(occ))
    first, reset = r.randint(0, 1), r.randint(0, 1)
    if mode == 2:
        mo = w.m(w.party_member(w.menu32(A.MN_PARTY)))
        A.create_job_list(w, mo)
        w.hooks.clear()
        n = w.menu32(A.MN_JOBS_N)
        w.set_menu32(A.MN_CUR, r.randint(0, max(0, n - 1)))
        w.set_menu32(A.MN_FOLLOW, r.choice([2, 2, 0, -1]))
        w.gc[A.MENU_FLAGS] = r.choice([0, 1, 3])
    if mode == 7:
        w.set_menu32(A.MN_FORM_SUB, r.choice([0, 0, 0xd]))
    return UO_run(o, 'open', w, {'mode': mode, 'first': first, 'reset': reset},
                  lambda: o.call(SYM['open'], o.GC + E.MENU, mode, first, reset))


CASES = {
    'setslot': case_cells('setslot'), 'addslot': case_cells('addslot'), 'release': case_cells('release'),
    'fits': case_cells('fits'), 'upper': case_cells('upper'),
    'initslot': case_simple('initslot'), 'sellist': case_simple('sellist'), 'sortlist': case_simple('sortlist'),
    'setcheck': case_simple('setcheck'), 'ischeck': case_simple('ischeck'), 'jobstatus': case_simple('jobstatus'),
    'changejob': case_simple('changejob'), 'allmaster': case_simple('allmaster'),
    'learnjob': case_simple('learnjob'), 'menulist': case_simple('menulist'), 'joblist': case_simple('joblist'),
    'lvmax': case_simple('lvmax'), 'jobmaster': case_simple('jobmaster'),
    'joballmaster': case_simple('joballmaster'),
    'abilityfunc': case_abilityfunc, 'jobfunc': case_jobfunc, 'formfunc': case_formfunc, 'open': case_open,
}
EXPORT_N = {'setslot': 10, 'addslot': 10, 'release': 8, 'fits': 4, 'upper': 14, 'initslot': 8, 'sellist': 8,
            'sortlist': 12, 'setcheck': 8, 'ischeck': 6, 'jobstatus': 20, 'changejob': 12, 'allmaster': 6,
            'learnjob': 4, 'menulist': 8, 'joblist': 10, 'lvmax': 4, 'jobmaster': 4, 'joballmaster': 6,
            'abilityfunc': 40, 'jobfunc': 30, 'formfunc': 20, 'open': 16}
EDGES = (('addslot', 'dense'), ('release', 'dense'), ('upper', 'dense'), ('joballmaster', 'j1'),
         ('abilityfunc', 'cancel_flags'), ('abilityfunc', 'rows_cont'), ('abilityfunc', 'list_upper'),
         ('jobfunc', 'cursor_keys'), ('jobfunc', 'state10'), ('jobfunc', 'modetap'), ('jobfunc', 'state0_ok'),
         ('jobfunc', 'preview'), ('open', 'form'), ('jobfunc', 'state2_ok'), ('jobfunc', 'state2_lv'),
         ('abilityfunc', 'list_crem'),
         ('abilityfunc', 'cancel_optimal'), ('abilityfunc', 'switch_optimal'), ('abilityfunc', 'rows_move'),
         ('abilityfunc', 'list_ok'), ('abilityfunc', 'list_remove'), ('abilityfunc', 'list_keys'),
         ('jobfunc', 'cursor'), ('jobfunc', 'capup'), ('jobfunc', 'state2'), ('jobfunc', 'allmaster'),
         ('formfunc', 'toggle'), ('formfunc', 'rowkeys'))
EDGE_N = {'list_ok': 12, 'cursor': 6, 'rows_move': 8, 'state2': 6, 'list_keys': 10, 'dense': 10,
          'cursor_keys': 40, 'rows_cont': 12, 'list_upper': 12, 'capup': 12, 'state10': 12, 'allmaster': 10,
          'cancel_flags': 8, 'j1': 6, 'list_remove': 12, 'modetap': 6, 'toggle': 8, 'rowkeys': 6,
          'state0_ok': 6, 'preview': 10, 'form': 6, 'state2_ok': 10, 'state2_lv': 8, 'list_crem': 10,
          'cancel_optimal': 6, 'switch_optimal': 6}


def cmd_diff(o, args):
    """``--cases a,b`` (default all); ``name:edge`` runs one targeted scenario (``--cases
    edges`` = every scenario of :data:`EDGES`)."""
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
    r = random.Random(args.seed)
    with open(args.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': AV.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android Ability / Job / Formation '
                    'routines (libjniproxy.so arm64 under Unicorn, tools/ability_oracle.py). No game '
                    'data. Replay: ffd.menus.ability_vectors.replay.',
           'so_sha256': sha, 'seed': args.seed, 'cases': []}
    for name, fn in CASES.items():
        for _ in range(EXPORT_N.get(name, 4)):
            ok, probs, vec = fn(o, r)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out['cases'].append(vec)
    for name, edge in EDGES:
        for _ in range(EDGE_N.get(edge, 6)):
            ok, probs, vec = CASES[name](o, r, edge=edge)
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name} ({edge}): {probs}')
            out['cases'].append(vec)
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} vectors")


# ------------------------------------------------------- engine projection ---

def _i32(b, o):
    return struct.unpack_from('<i', b, o)[0]


def _s16s(b, o, n):
    return list(struct.unpack_from(f'<{n}h', b, o))


class _LogWorld(A.AbilityWorld):
    """Records every SetMemberEquipStatus result (what an engine's own stat code supplies)."""

    def member_equip_status(self, chara):
        super().member_equip_status(chara)
        mo = self.m(chara)
        g = self.gc
        self.equip_log.append([chara] + [_i32(g, mo + o) for o in (A.M_HP, A.M_MP)]
                              + list(struct.unpack_from('<II', g, mo + E.M_TYPES))
                              + [list(struct.unpack_from('<7i', g, mo + A.M_STATS)),
                                 list(struct.unpack_from('<13i', g, mo + A.M_MAXHP))])


MENU_END = 0xc10                            # MenuClass words 0 .. 0xc0c (the widget pointer excluded)


def project_state(w: A.AbilityWorld) -> dict:
    g = w.gc
    members = []
    for c in range(E.MEMBERS):
        mo = w.m(c)
        if not any(g[mo:mo + E.MEMBER_SIZE]):
            continue
        members.append([c, struct.unpack_from('<b', g, mo + E.M_INDEX)[0], g[mo + E.M_HAND], g[mo + A.M_JOB],
                        g[mo + A.M_SIDE], _i32(g, mo + A.M_EXP), _s16s(g, mo + A.M_BONUS_HP, 4),
                        _s16s(g, mo + A.M_BONUS_STAT, 5), _s16s(g, mo + A.M_EQUIP, 5),
                        struct.unpack_from('<I', g, mo + E.M_LOCK)[0]]
                       + list(struct.unpack_from('<II', g, mo + E.M_TYPES))
                       + [g[mo + A.M_JOB_ON], _i32(g, mo + A.M_JOB_PTS),
                          list(struct.unpack_from('<20b', g, mo + A.M_JOB_LV)),
                          list(struct.unpack_from('<20b', g, mo + A.M_JOB_CAP)),
                          g[mo + A.M_LEVEL], _i32(g, mo + A.M_HP), _i32(g, mo + A.M_MP), _i32(g, mo + A.M_ROW),
                          list(struct.unpack_from('<7i', g, mo + A.M_BASE)),
                          list(struct.unpack_from('<7i', g, mo + A.M_STATS)),
                          list(struct.unpack_from('<13i', g, mo + A.M_MAXHP)),
                          bytes(g[mo + U.M_MAGIC_BITS:mo + U.M_MAGIC_BITS + 32]).hex(),
                          bytes(g[mo + U.M_ABIL_BITS:mo + U.M_ABIL_BITS + 16]).hex(),
                          _s16s(g, mo + A.M_INNATE_N, 14)])
    side = w.bag()
    n_sel = _i32(g, A.SEL_LIST_N)
    sel = [_i32(g, A.SEL_LIST + 4 * k) for k in range(128)]
    last = max((k + 1 for k, x in enumerate(sel) if x), default=0)
    lc = _i32(g, E.L_COUNT)
    return {'members': members,
            'count': [[i, w.count(i)] for i in range(E.ITEM_COUNT) if w.count(i)],
            'bag': [[k, w.bag_slot(k)] for k in range(E.BAG_SLOTS) if w.bag_slot(k)],
            'party': list(struct.unpack_from('<8i', g, E.PARTY + 0x20 * _i32(g, E.PARTY_NO))),
            'bag_magic': bytes(g[U.BAG_MAGIC + 0x20 * side:U.BAG_MAGIC + 0x20 * side + 32]).hex(),
            'bag_abil': bytes(g[U.BAG_ABIL + 0x10 * side:U.BAG_ABIL + 0x10 * side + 16]).hex(),
            'game': [_i32(g, A.JOB_COUNT), _i32(g, U.ABIL_COUNT)] + list(g[A.LEARNED_JOBS:A.LEARNED_JOBS + 3])
                    + [struct.unpack_from('<I', g, A.MENU_FLAGS)[0]],
            'sel': [n_sel, sel[:max(0, min(128, max(n_sel, last)))]],
            'list': {'mode': _i32(g, E.L_MODE), 'ids': [_i32(g, E.L_IDS + 4 * k) for k in range(max(0, min(lc, 640)))],
                     'cur': _i32(g, E.L_CURSOR), 'cur2': _i32(g, E.L_CURSOR2), 'top': _i32(g, E.L_TOP),
                     'top2': _i32(g, E.L_TOP2), 'sel': _i32(g, E.L_SEL),
                     'bits': list(struct.unpack_from('<20I', g, E.L_BITS))},
            'menu': [[o, w.menu32(o)] for o in range(0, MENU_END, 4) if w.menu32(o)],
            'form': w.form.to_json() if getattr(w, 'form', None) is not None else None}


def _engine_ok(vec: dict) -> bool:
    """Records an engine without the whole MEMBER_STATUS image can replay: no member with more
    than six cells before or after (cells 6, 7 would be +0x310 / +0x312, the selected-ability
    list), no innate count beyond six."""
    w0 = AV.decode_world(vec['state'])
    w1, _r = AV.run(vec)
    for w in (w0, w1):
        for c in range(E.MEMBERS):
            mo = w.m(c)
            if not any(w.gc[mo:mo + E.MEMBER_SIZE]):
                continue
            if not 0 <= w.slots(mo) <= A.CELLS or not 0 <= w.innate_n(mo) <= 6:
                return False
    return True


def project_vector(vec: dict) -> dict:
    w0 = AV.decode_world(vec['state'])
    lw = _LogWorld(w0.gc, w0.jobs, w0.abilities, w0.passive, w0.magic, w0.commands, w0.cmd_list, w0.cmd_on,
                   w0.links, w0.rand_values, w0.save_enabled, w0.teleport_enabled, w0.dialog_result, w0.levels)
    lw.widget = w0.widget
    lw.form = A.FormWidget.from_json(w0.form.to_json()) if w0.form is not None else None
    lw.equip_log = []
    _routine, kind, fn = AV.CALLS[vec['case']]
    ret = AV.ret_value(kind, int(fn(lw, vec['args']) or 0))
    assert ret == vec['expect']['ret'] and [list(h) for h in lw.hooks] == vec['expect']['hooks'], vec['case']
    g = w0.gc
    items = []
    for i in range(E.ITEM_COUNT):
        o = E.ITEMS + E.ITEM_SIZE * i
        rec = [g[o + E.I_TYPE], struct.unpack_from('<H', g, o + E.I_FLAGS)[0], struct.unpack_from('<I', g, o + E.I_JOBS)[0]] \
            + [struct.unpack_from('<h', g, o + 0x38 + 2 * k)[0] for k in range(4)]
        if any(rec):
            items.append([i] + rec)
    J = w0.jobs
    jobs = []
    for j in range(len(J) // E.JOB_SIZE):
        o = E.JOB_SIZE * j
        rec = [J[o + A.J_SIDE], struct.unpack_from('<I', J, o + E.JOB_TYPES)[0], J[o + E.JOB_CLASS],
               list(J[o + A.J_GROWTH:o + A.J_GROWTH + 7]), J[o + A.J_SLOTS], list(J[o + A.J_INNATE:o + A.J_INNATE + 6]),
               list(J[o + A.J_LEARN_KIND:o + A.J_LEARN_KIND + 20]), _s16s(J, o + A.J_LEARN_ID, 20),
               J[o + A.J_ORDER], J[o + A.J_AP]]
        jobs.append([j] + rec)
    B = w0.abilities
    abil = []
    for aid in range(len(B) // E.ABIL_SIZE):
        a = E.ABIL_SIZE * aid
        rec = [B[a + A.A_COST], struct.unpack_from('<b', B, a + A.A_CATEGORY)[0], B[a + A.A_PRIORITY], B[a + A.A_CMD],
               struct.unpack_from('<H', B, a + E.A_EQUIP)[0], B[a + A.A_FLAGS], B[a + A.A_SORT], B[a + A.A_SORT_FLAGS]]
        if any(rec):
            abil.append([aid] + rec)
    spells = [[sid, w0.magic[w0.mgc(sid) + U.G_CAT]] for sid in range(min(0x100, len(w0.magic) // U.MGC_SIZE))
              if w0.magic[w0.mgc(sid) + U.G_CAT]]
    return {'case': vec['case'], 'args': vec['args'], 'items': items, 'jobs': jobs, 'abilities': abil,
            'spells': spells, 'links': [list(x) for x in U._links(w0)], 'levels': bytes(w0.levels).hex(),
            'dialog': w0.dialog_result, 'before': project_state(w0), 'after': project_state(lw),
            'ret': vec['expect']['ret'], 'hooks': vec['expect']['hooks'], 'equip_log': lw.equip_log}


def cmd_export_engine(args):
    with open(args.fixture, 'rb') as fh:
        raw = fh.read()
    data = json.loads(raw)
    from ffd import __version__
    recs = [project_vector(v) for v in data['cases'] if _engine_ok(v)]
    out = {'schema': 'ffsmith.menus.ability/1',
           'about': 'Engine-level projection of FFOracle menu_ability_vectors.json (synthetic; '
                    'docs/development/contract_ability_job.md section 4). Generated by '
                    'tools/ability_oracle.py export-engine; do not edit.',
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
    p.add_argument('--seed', type=int, default=20261014)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'menu_ability_vectors.json'))
    p = sub.add_parser('export-engine', help='project the vectors for an engine (no ARM needed)')
    p.add_argument('--fixture', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                     'menu_ability_vectors.json'))
    p.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    if args.cmd == 'export-engine':
        cmd_export_engine(args)
        return 0
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = AbilityOracle(args.so)
    if args.cmd == 'diff':
        return 1 if cmd_diff(o, args) else 0
    if args.cmd == 'export-vectors':
        cmd_export(o, args)
    return 0


if __name__ == '__main__':
    sys.exit(main())
