#!/usr/bin/env python3
"""field_oracle.py — field-side gameplay routines of the ORIGINAL FFD engine under emulation.

Families (each run natively in the user's own ``libjniproxy.so`` under Unicorn, diffed against
``ffd/field/hazards.py``):

* ``poison`` — ``FieldClass::IsDamagedPoison`` then (if it says so) ``FieldClass::DamagedPoison``;
* ``floor``  — ``FieldClass::IsDamagedFloor`` then ``FieldClass::DamagedFloor``
  (``IsCharaFlags`` / ``GetFloorAttributeOfChara`` / ``IsAttributeEffect`` stubbed as inputs);
* ``sethp``  — ``FieldClass::SetMemberHp(member, value, absolute)``;
* ``var`` / ``flag`` — ``GetVariable`` / ``SetVariable`` and ``IsFlagEnabled`` / ``SetFlag`` /
  ``SetReferenceFlag`` on every bank (the page register random 0..5);
* ``ref``  — ``GetReference`` (targets 1, 2, 3, 8, 9, 10, 0xf with ``GameClass::Rand`` native,
  0x10, 0x12, the subsystem targets stubbed, invalid targets);
* ``calc`` — ``SetReferenceVariable`` (every op incl. / and % by 0, every bank, immediate / flag
  / variable / random right-hand sides);
* ``if``   — ``ScriptIf`` (op 0x3d with random indirection masks, operators 0..9);
* ``subref`` — ``GetReferenceParty`` / ``Item`` / ``Etc`` / ``MapPosition`` with the GameClass
  party / money / learning / Memory / item-data calls, the save / scene-effect state and the
  map's chip / floor lookups stubbed from a synthetic world (``ffd/field/references.py``);
* ``op``   — ``MoveScript`` running the party-state ops 0x07 AddMoney, 0x08 AddItem, 0x10 / 0x11
  member HP / MP, 0x12 member condition, 0x13 full heal (``ffd/field/party_ops.py``;
  ``GameClass::GetPartyMemberData`` / ``GetPartyMemberID`` / ``AddMoney`` / ``AddItem`` stubbed);
* ``party`` — ``MoveScript`` running the party-table ops 0x14 (entry list), 0x17 (whole lineup),
  0x18 (add / remove one member) with the GameClass party table, member records and every
  FieldClass / GameClass party routine native (only ``SetControlMember`` — the player sprite —
  stubbed);
* ``vmop`` — ``MoveScript`` running the VM data ops 0x03, 0x04, 0x06, 0x3f, 0x40, 0x5e, 0x6b,
  0x6e, 0x70 (``ffd/field/vm_ops.py``) on the VM state of the families above;
* ``prog`` — ``MoveScript`` running the progression ops 0x09, 0x0b, 0x0d, 0x0e, 0x6d, 0x73, 0x7c
  (``ffd/field/progression_ops.py``) with the GameClass learn / job / JP / level routines native
  (``SetJobStatus`` / ``InitMemberAbilitySlot`` / ``ChangeJob`` / ``MenuClass::Equip`` /
  ``UnEquip`` / ``AddItem`` recorded);
* ``flow`` — ``MoveScript`` running the flow / wait / screen / audio ops 0x2a, 0x2b, 0x2c, 0x32,
  0x34–0x3a, 0x57, 0x66, 0x67, 0x75, 0x96 (``ffd/field/flow_ops.py``; the script frame
  compared);
* ``side`` — ``MoveScript`` running op 0x71 (party side / item bag) with ``SetUsePartyNumber`` /
  ``SetUseItemBagNo`` / ``InitControlMember`` / ``GetControlMemberPos`` native.

(the VM families are diffed against ``ffd/field/vm_vars.py``.)

``GameClass::GetPartyMemberData(slot)`` is stubbed to return synthetic MEMBER_STATUS records
(or NULL); ``MATH_MAX`` / ``MATH_MIN`` run natively; the sound calls are recorded.  The table
``field_constant.dat`` is synthetic (random bytes), installed at GameClass+0x44c90 /
FieldClass+0xfbc0.  No game data.

    python tools/field_oracle.py diff [--n N] [--seed S] [--family F]
    python tools/field_oracle.py export-vectors --family poison,floor,sethp --seed 20261007 --n 180
    python tools/field_oracle.py export-vectors --family var,flag,ref,calc,if --seed 20261008 --n 250 \
           --out tests/fixtures/field_vm_vectors.json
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
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from arm_harness import ArmHarness, DEFAULT_SO  # noqa: E402
from ffd.field import hazards as HZ  # noqa: E402
from ffd.field import vm_vars as VM  # noqa: E402
from ffd.field import handover as HO  # noqa: E402
from ffd.field import references as RF  # noqa: E402
from ffd.field import party_ops as PO  # noqa: E402
from ffd.field import vm_ops as VO  # noqa: E402
from ffd.field import progression_ops as PG  # noqa: E402
from ffd.field import flow_ops as FL  # noqa: E402
from ffd.field import dialog_ops as DG  # noqa: E402
from ffd.field import party_data_ops as PD  # noqa: E402

SCHEMA = 'fforacle.field.hazards/1'
VM_SCHEMA = 'fforacle.field.vm/1'
FAMILIES = ('poison', 'floor', 'sethp', 'var', 'flag', 'ref', 'calc', 'if', 'subref', 'op', 'party', 'side', 'vmop', 'prog', 'flow', 'dialog', 'pdata')
VM_FAMILIES = ('var', 'flag', 'ref', 'calc', 'if', 'subref', 'op', 'party', 'side', 'vmop', 'prog', 'flow', 'dialog', 'pdata')
NATIVE = ('_ZN10FieldClass15IsDamagedPoisonEv', '_ZN10FieldClass13DamagedPoisonEv',
          '_ZN10FieldClass14IsDamagedFloorEv', '_ZN10FieldClass12DamagedFloorEv',
          '_ZN10FieldClass11SetMemberHpEP13MEMBER_STATUSib', '_Z8MATH_MAXii', '_Z8MATH_MINii',
          '_ZN10FieldClass11GetVariableEii', '_ZN10FieldClass11SetVariableEiii',
          '_ZN10FieldClass13IsFlagEnabledEii', '_ZN10FieldClass7SetFlagEiib',
          '_ZN10FieldClass16SetReferenceFlagEiii', '_ZN10FieldClass12GetReferenceEiiii',
          '_ZN10FieldClass20SetReferenceVariableEiiiiiii', '_ZN10FieldClass17CalculateVariableEiii',
          '_ZN10FieldClass14CheckConditionEiii', '_ZN10FieldClass8ScriptIfEPcPi',
          '_ZN10FieldClass18GetReferenceBattleEiii', '_ZN9GameClass4RandEi',
          '_Z13GetBuffToWordPci', '_Z13GetBuffToLongPci')
LO, HI = 0xe460, 0xf4a0          # the FieldClass range the VM families compare
GC_WORDS = (VM.GC_LANG, VM.GC_BANK, VM.GC_FLAG5, 0x4cb6c)
REF_STUBS = {'_ZN10FieldClass17GetReferenceCharaEiii': 'GetReferenceChara',
             '_ZN10FieldClass17GetReferencePartyEiii': 'GetReferenceParty',
             '_ZN10FieldClass17GetReferenceEventEiii': 'GetReferenceEvent',
             '_ZN10FieldClass16GetReferenceItemEiii': 'GetReferenceItem',
             '_ZN10FieldClass15GetReferenceEtcEiii': 'GetReferenceEtc',
             '_ZN10FieldClass23GetReferenceMapPositionEiii': 'GetReferenceMapPosition',
             '_ZN10FieldClass15GetReferenceMapEiii': 'GetReferenceMap'}
SE = {'_ZN14SoundCtrlClass9ReserveSEEi': 'SoundCtrlClass::ReserveSE',
      '_ZN14SoundCtrlClass10ReserveSE2Ei': 'SoundCtrlClass::ReserveSE2'}
N_WORDS = 256


class FieldOracle(ArmHarness):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE, null_guard=True)

    def is_native(self, name):
        return name in self.native

    def setup(self):
        self.clear_heap()
        self.null_hits.clear()
        self.retval = {}
        self.A = self.alloc(0x50000)
        self.set_applet(self.A)
        self.F = self.alloc(0x10000)

    def hooks(self):
        return [[SE[n], self.s32(a[1])] for n, a in self.calls if n in SE]


def _pick(r, *xs):
    return r.choice(xs)


def _status(r):
    return _pick(r, 0, 0, 1, 1, 1, 0x80, 0x81, 0x40, 0x41, 0x2000, 0x2001, 0xc1, 0x101,
                 r.getrandbits(16), r.getrandbits(32))


def _member(r):
    mx = _pick(r, r.randint(1, 9999), r.randint(1, 60), 1, 9999)
    hp = _pick(r, mx, r.randint(0, mx), 1, 0, r.randint(-5, mx + 20))
    return [hp, mx, _status(r)]


def _party(r):
    return [None if r.random() < 0.25 else _member(r) for _ in range(8)]


def _fc(r):
    fc = bytearray(r.getrandbits(8) for _ in range(0x90))
    fc[0x83] = _pick(r, 0, 1, 10, 16, 32, r.randint(0, 255))
    fc[0x84] = _pick(r, 0, 1, 4, 10, r.randint(0, 255))
    fc[0x85] = _pick(r, 0, 1, 4, 8, r.randint(0, 255))
    fc[0x2f] = _pick(r, 16, r.randrange(N_WORDS))
    return bytes(fc)


def gen(r, fam):
    st = {'family': fam, 'fc': _fc(r).hex(), 'party': _party(r)}
    if fam == 'poison':
        k = bytes.fromhex(st['fc'])[0x85]
        steps = _pick(r, 0, k, 2 * k, 3 * k + 1, r.randint(-3, 300), k - 1 if k else 0)
        st['words'] = {str(bytes.fromhex(st['fc'])[0x2f]): steps}
    elif fam == 'floor':
        st['flag40'] = r.random() < 0.8
        st['effect10'] = r.random() < 0.8
    else:
        st['member'] = _member(r)
        st['value'] = _pick(r, 0, -1, 1, -9999, 9999, r.randint(-500, 500), r.getrandbits(31))
        st['absolute'] = r.random() < 0.5
    return st


def _install(o, st):
    fc = bytes.fromhex(st['fc'])
    t = o.alloc(len(fc) + 16)
    o.write(t, fc)
    o.w64(o.A + 0x44c90, t)
    o.w64(o.F + 0xfbc0, t)
    for k, v in st.get('words', {}).items():
        o.w32(o.F + 0xe7ac + 4 * int(k), v)
    recs = []
    for m in st['party']:
        if m is None:
            recs.append(0)
            continue
        a = o.alloc(0x400)
        o.w32(a + 0x118, m[0]); o.w32(a + 0x1f0, m[1]); o.w32(a + 0x120, m[2])
        recs.append(a)
    o.retval['_ZN9GameClass18GetPartyMemberDataEi'] = \
        lambda a: recs[a[1] & 0xffffffff] if (a[1] & 0xffffffff) < len(recs) else 0
    return recs


def _read(o, a):
    return [o.r32(a + 0x118, True), o.r32(a + 0x1f0, True), o.r32(a + 0x120)]


def arm(o, st):
    o.setup()
    fam = st['family']
    recs = _install(o, st)
    out = {}
    if fam == 'poison':
        out['is'] = o.call('_ZN10FieldClass15IsDamagedPoisonEv', o.F) & 1
        hooks = []
        if out['is']:
            o.call('_ZN10FieldClass13DamagedPoisonEv', o.F)
            hooks = o.hooks()
        out['hooks'] = hooks
    elif fam == 'floor':
        o.retval['_ZN10FieldClass12IsCharaFlagsEPii'] = int(st['flag40'])
        o.retval['_ZN10FieldClass24GetFloorAttributeOfCharaEPi'] = 7
        o.retval['_ZN10FieldClass17IsAttributeEffectEii'] = int(st['effect10'])
        out['is'] = o.call('_ZN10FieldClass14IsDamagedFloorEv', o.F) & 1
        hooks = []
        if out['is']:
            o.call('_ZN10FieldClass12DamagedFloorEv', o.F)
            hooks = o.hooks()
        out['hooks'] = hooks
    else:
        a = o.alloc(0x400)
        m = st['member']
        o.w32(a + 0x118, m[0]); o.w32(a + 0x1f0, m[1]); o.w32(a + 0x120, m[2])
        o.call('_ZN10FieldClass11SetMemberHpEP13MEMBER_STATUSib', o.F, a, st['value'], int(st['absolute']))
        out['member'] = _read(o, a)
    out['party'] = [None if p == 0 else _read(o, p) for p in recs]
    out['null'] = len(o.null_hits)
    return out


def _members(party):
    return [None if m is None else HZ.Member(m[0], m[1], m[2] & 0xFFFFFFFF) for m in party]


def _dump(ms):
    return [None if m is None else [m.hp, m.max_hp, m.status & 0xFFFFFFFF] for m in ms]


def model(st):
    fam = st['family']
    fc = bytes.fromhex(st['fc'])
    party = _members(st['party'])
    out = {}
    if fam == 'poison':
        words = [0] * N_WORDS
        for k, v in st.get('words', {}).items():
            words[int(k)] = v & 0xFFFFFFFF
        out['is'] = int(HZ.is_damaged_poison(fc, words, party))
        hooks = []
        if out['is']:
            HZ.damaged_poison(fc, party, hooks)
        out['hooks'] = [list(h) for h in hooks]
    elif fam == 'floor':
        out['is'] = int(HZ.is_damaged_floor(st['flag40'], st['effect10'], party))
        hooks = []
        if out['is']:
            HZ.damaged_floor(fc, party, hooks)
        out['hooks'] = [list(h) for h in hooks]
    else:
        m = st['member']
        mm = HZ.Member(m[0], m[1], m[2] & 0xFFFFFFFF)
        v = st['value'] & 0xFFFFFFFF
        HZ.set_member_hp(mm, v - (1 << 32) if v & 0x80000000 else v, st['absolute'])
        out['member'] = [mm.hp, mm.max_hp, mm.status & 0xFFFFFFFF]
    out['party'] = _dump(party)
    out['null'] = 0
    return out




# ---------------------------------------------------------------- VM families ----
def _vm_state(r, fam):
    st = {'family': fam}
    fc = {hex(o): r.getrandbits(32) if r.random() < 0.5 else r.randint(0, 3)
          for o in range(LO, HI, 4)}
    fc[hex(VM.PAGE_REG)] = _pick(r, 0, 1, 2, 3, 4, 5)
    fc[hex(VM.PAGE_DEFAULT)] = _pick(r, 0, 1, 5)
    st['fc'] = fc
    st['dc36'] = _pick(r, 0, 1, 7)
    st['gc'] = {hex(k): _pick(r, 0, 1, 5, r.getrandbits(32)) for k in GC_WORDS}
    st['desc'] = bytes(r.getrandbits(8) for _ in range(0x40)).hex()
    st['areas'] = [r.getrandbits(16) for _ in range(6 * 8)]
    st['rand'] = [r.getrandbits(32) for _ in range(4)]
    return st


def _bank(r):
    return _pick(r, 0, 0, 1, 2, 2, 3, 4, 5, 5, -1, 6, r.randint(-3, 9))


def _idx(r, bank):
    if bank == 5:
        return _pick(r, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, -1)
    lim = {0: 128, 1: 80, 2: 32, 3: 24, 4: 8}.get(bank, 8)
    return _pick(r, 0, 1, r.randrange(lim), lim - 1)


def _fidx(r, bank):
    lim = {0: 128, 1: 512, 2: 96, 3: 512, 4: 32}.get(bank, 32)
    return _pick(r, 0, 31, 32, r.randrange(lim), lim - 1, -1, -33)


def _ref(r):
    t = _pick(r, 1, 2, 3, 3, 8, 9, 10, 0xf, 0x10, 0x12, 4, 5, 7, 0xb, 0x11, 0xc, 0x13, 20)
    if t == 1:
        b = _pick(r, 0, 1, 2, 3, 4, 5, 6)
        return [t, r.randint(0, 3), b, _fidx(r, b)]
    if t == 3:
        b = _bank(r)
        return [t, r.randint(0, 3), b, _idx(r, b)]
    if t == 8:
        return [t, r.randint(0, 3), _pick(r, 0, 1, 2, 3, 4), _pick(r, 0, 1, 2, 3, 4)]
    if t == 0xf:
        k = r.randint(-5, 50)
        return [t, 0, k, k + _pick(r, 0, 1, 5, 100, -3)]
    if t == 0x12:
        return [t, r.randrange(8), r.randrange(6), 0]
    return [t, r.randint(-3, 300), r.randint(-3, 300), _pick(r, 0, 1, -1, r.getrandbits(31))]


def vm_gen(r, fam):
    st = _vm_state(r, fam)
    if fam == 'var':
        b = _bank(r)
        st['call'] = [_pick(r, 'get', 'set'), b, _idx(r, b), _pick(r, 0, 1, 0xfe, 0xff, 300, -1, r.getrandbits(32))]
    elif fam == 'flag':
        b = _pick(r, 0, 1, 2, 3, 4, 5, -1, 6)
        st['call'] = [_pick(r, 'is', 'set', 'ref'), b, _fidx(r, b), _pick(r, 0, 1, 2, 3, -1)]
    elif fam == 'ref':
        st['call'] = _ref(r)
    elif fam == 'calc':
        b = _pick(r, 0, 1, 2, 3, 4, 5, 5, -1)
        st['call'] = [b, _idx(r, b), _pick(r, 0, 1, 2, 3, 4, 4, 5, 5, 6, 7, 8, 9, -1)] + \
            _pick(r, [9, 0, 0, 0], [9, 0, 0, _pick(r, 1, -1, 7, 0x80000000 - (1 << 32))], _ref(r), _ref(r))
    else:
        op = bytearray(26)
        op[0] = 0x3d
        op[1] = _pick(r, 0, 0, r.getrandbits(7))
        lt, rt = _ref(r), _ref(r)
        op[2], op[3] = r.getrandbits(8), lt[0]
        op[4:6] = (lt[1] & 0xffff).to_bytes(2, 'big'); op[6:8] = (lt[2] & 0xffff).to_bytes(2, 'big')
        op[8:12] = (lt[3] & 0xffffffff).to_bytes(4, 'big')
        op[0xc], op[0xd] = r.getrandbits(8), rt[0]
        op[0xe:0x10] = (rt[1] & 0xffff).to_bytes(2, 'big'); op[0x10:0x12] = (rt[2] & 0xffff).to_bytes(2, 'big')
        op[0x12:0x16] = (rt[3] & 0xffffffff).to_bytes(4, 'big')
        op[0x16:0x18] = _pick(r, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9).to_bytes(2, 'big')
        op[0x18:0x1a] = r.randint(0, 40).to_bytes(2, 'big')
        if op[1]:                  # indirect operands: the intended value moves into a bank-2 slot
            slots = list(range(32))
            r.shuffle(slots)
            for bit, (a, n) in enumerate(((4, 2), (6, 2), (8, 4), (0xe, 2), (0x10, 2), (0x12, 4), (0x16, 2))):
                if op[1] >> bit & 1:
                    val = int.from_bytes(op[a:a + n], 'big', signed=True)
                    k = slots.pop()
                    st['fc'][hex(VM.VAR_BASE[2][0] + 4 * k)] = val & 0xFFFFFFFF
                    op[a:a + n] = k.to_bytes(n, 'big')
        st['op'] = bytes(op).hex()
    return st


VMOP_CODES = (0x03, 0x03, 0x03, 0x04, 0x04, 0x06, 0x3f, 0x40, 0x40, 0x5e, 0x6b, 0x6b, 0x6b, 0x6e, 0x70)
VMOP_GC = (VO.DUNGEON, VO.DUNGEON + 4, VO.DUNGEON + 8, VO.DUNGEON + 12, VO.APP_FLAGS)


def _indirect(r, st, vals, mask, taken):
    """Move the operands selected by mask into free bank-2 slots; returns the op operands."""
    out = []
    for j, v in enumerate(vals):
        if mask >> j & 1:
            k = r.choice([x for x in range(32) if x not in taken])
            taken.add(k)
            st['fc'][hex(VM.VAR_BASE[2][0] + 4 * k)] = v & 0xFFFFFFFF
            out.append(k)
        else:
            out.append(v)
    return out


def vmop_gen(r):
    st = _vm_state(r, 'vmop')
    st['fc0'] = bytes(r.getrandbits(8) for _ in range(12)).hex()
    st['f9d0'] = r.getrandbits(32)
    st['gcx'] = {hex(k): _pick(r, 0, 0xffffffff, r.getrandbits(32)) for k in VMOP_GC}
    code = r.choice(VMOP_CODES)
    taken = set()
    s16 = lambda v: (v & 0xffff).to_bytes(2, 'big')  # noqa: E731
    if code == 0x03:
        b = _pick(r, 0, 1, 2, 3, 4, 5, 5, -1)
        ref = _ref(r)
        vals = [b, _idx(r, b), _pick(r, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, -1), ref[1], ref[2], ref[3]]
        vals = [v if j == 5 else max(-0x8000, min(0x7fff, v)) for j, v in enumerate(vals)]
        mask = _pick(r, 0, 0, 0, r.getrandbits(6))
        ops = _indirect(r, st, vals, mask, taken)
        op = bytes([3, ref[0] & 0xff, mask]) + b''.join(s16(v) for v in ops[:5]) + \
            (ops[5] & 0xffffffff).to_bytes(4, 'big')
    elif code == 0x04:
        b = _pick(r, 0, 1, 2, 3, 4, 5, -1, 6)
        vals = [b, max(-0x8000, _fidx(r, b)), _pick(r, 0, 1, 2, 3, -1)]
        mask = _pick(r, 0, 0, r.getrandbits(3))
        op = bytes([4, mask]) + b''.join(s16(v) for v in _indirect(r, st, vals, mask, taken))
    elif code == 0x06:
        mask = _pick(r, 0, 0, r.getrandbits(2))
        vals = [r.randint(0, 99), r.randint(0, 59)]
        op = bytes([6, _pick(r, 0, 0, 1, 2, 3), _pick(r, 0, 1), _pick(r, 0, 1), mask]) + \
            b''.join(s16(v) for v in _indirect(r, st, vals, mask, taken))
    elif code == 0x3f:
        op = bytes([0x3f]) + s16(_pick(r, 0, 1, 7, r.randint(-5, 300)))
    elif code == 0x40:
        n = _pick(r, 0, 1, 2, 3, 5)
        op = bytes([0x40, n]) + b''.join(s16(r.randint(-3, 300)) for _ in range(max(n, 1)))
    elif code == 0x5e:
        mask = _pick(r, 0, 0, r.getrandbits(4))
        vals = [_pick(r, -1, 0, r.randint(0, 300)) for _ in range(4)]
        op = bytes([0x5e, mask]) + b''.join(s16(v) for v in _indirect(r, st, vals, mask, taken))
    elif code == 0x6b:
        bank = _pick(r, 0, 1, 2, 2, 3, 4, 5, 6, 0xff)
        n = _pick(r, 0, 1, 2, 5, 8)
        body = b''
        for _ in range(n):
            idx = _idx(r, bank if bank < 6 else 0)
            body += s16(idx) + (_pick(r, 0, 1, -1, 0xfe, 0xff, r.getrandbits(32)) & 0xffffffff).to_bytes(4, 'big')
        op = bytes([0x6b, bank, n]) + body
    elif code == 0x6e:
        op = bytes([0x6e]) + r.getrandbits(32).to_bytes(4, 'big')
    else:
        op = bytes([0x70]) + s16(r.getrandbits(16)) + s16(_pick(r, 0x7ff, 0xffff, r.getrandbits(16)))
    st['op'] = op.hex()
    return st


def _vm_install(o, st):
    F, A = o.F, o.A
    for k, v in st['fc'].items():
        o.w32(F + int(k, 16), v)
    o.w8(F + 0xdc36, st['dc36'])
    for k, v in st['gc'].items():
        o.w32(A + int(k, 16), v)
    d = o.alloc(0x40); o.write(d, bytes.fromhex(st['desc'])); o.w64(A + 0x44c90, d)
    ar = o.alloc(4 * len(st['areas']))
    for i, v in enumerate(st['areas']):
        o.w32(ar + 4 * i, v)
    o.w64(F + 0xac8, ar)
    o.rand_sequence(st['rand'])


def vm_arm(o, st):
    o.setup()
    _vm_install(o, st)
    fam, F = st['family'], o.F
    ret = None
    c = st.get('call')
    if fam == 'var':
        if c[0] == 'get':
            ret = o.call('_ZN10FieldClass11GetVariableEii', F, c[1], c[2]) & 0xFFFFFFFF
        else:
            o.call('_ZN10FieldClass11SetVariableEiii', F, c[1], c[2], c[3])
    elif fam == 'flag':
        if c[0] == 'is':
            ret = o.call('_ZN10FieldClass13IsFlagEnabledEii', F, c[1], c[2]) & 1
        elif c[0] == 'set':
            o.call('_ZN10FieldClass7SetFlagEiib', F, c[1], c[2], c[3] & 1)
        else:
            o.call('_ZN10FieldClass16SetReferenceFlagEiii', F, c[1], c[2], c[3])
    elif fam == 'ref':
        ret = o.call('_ZN10FieldClass12GetReferenceEiiii', F, *c) & 0xFFFFFFFF
    elif fam == 'calc':
        o.call('_ZN10FieldClass20SetReferenceVariableEiiiiiii', F, *c)
    elif fam == 'vmop':
        o.write(F, bytes.fromhex(st['fc0']))
        o.w32(F + VO.OP_6E, st['f9d0'])
        for k, v in st['gcx'].items():
            o.w32(o.A + int(k, 16), v)
        op = bytes.fromhex(st['op'])
        a = o.alloc(len(op) + 16); o.write(a, op)       # retail 0x6b ops run to 105 bytes
        fr = o.alloc(0x40)
        for i in range(0x10):
            o.w32(fr + 4 * i, 0x5a5a5a5a)
        o.native = NATIVE + OP_NATIVE + ('_ZN9GameClass11DegeonResetEiiii',)
        try:
            o.call('_ZN10FieldClass10MoveScriptEPcPi', F, a, fr)
        finally:
            o.native = NATIVE
        ret = {'frame': [o.r32(fr + 4 * i, True) for i in range(0x10)], 'fc0': o.read(F, 12).hex(),
               'f9d0': o.r32(F + VO.OP_6E), 'gcx': {hex(k): o.r32(o.A + k) for k in VMOP_GC}}
    else:
        op = bytes.fromhex(st['op'])
        a = o.alloc(32); o.write(a, op)
        fr = o.alloc(0x40)
        for i in range(0x10):
            o.w32(fr + 4 * i, 0x5a5a5a5a)
        o.call('_ZN10FieldClass8ScriptIfEPcPi', F, a, fr)
        ret = None if o.r32(fr + 0x18) == 0x5a5a5a5a else o.r32(fr + 0x18, True)
    pre = {int(k, 16): v & 0xFFFFFFFF for k, v in st['fc'].items()}
    fc = {hex(off): o.r32(F + off) for off in range(LO, HI, 4)
          if o.r32(F + off) != pre.get(off, 0)}
    out = {'ret': ret, 'fc': fc, 'dc36': o.r8(F + 0xdc36),
           'gc': {hex(k): o.r32(o.A + k) for k in GC_WORDS},
           'prints': sum(1 for n, _ in o.calls if '_sprintf' in n),
           'hooks': [[REF_STUBS[n]] + [o.s32(x) for x in a[1:4]] for n, a in o.calls if n in REF_STUBS],
           'rand_used': sum(1 for n, _ in o.calls if n == '_Z7GetRandv'),
           'null': len(o.null_hits)}
    return out


def vm_model(st):
    fam = st['family']
    m = VM.FieldMem()
    for k, v in st['fc'].items():
        m.w32(int(k, 16), v)
    m.fc[0xdc36] = st['dc36']
    m.gc = {int(k, 16): v & 0xFFFFFFFF for k, v in st['gc'].items()}
    seq = list(st['rand'])
    used = [0]

    def rand(n):
        n = VM._s32(n)
        if n == 0:
            return 0
        x = seq[used[0]] & 0x7fffffff if used[0] < len(seq) else 0
        used[0] += 1
        return x - VM._cdiv(x, n) * n

    desc = bytes.fromhex(st['desc'])

    def battle(p2, k, i):
        words = [m.r32(VM.VAR_BASE[0][0] + 4 * j) for j in range(256)]
        v = HO.get_reference_battle(words, desc, m.gc.get(0x4cb6c, 0), k, i)
        ok = k in (2, 3) or (k == 0 and i in (0, 1, 2)) or (k == 1 and i in (0, 1, 2, 3))
        if not ok:
            m.prints += 1
        return v
    refs = dict(rand=rand, battle=battle, areas=st['areas'])
    ret = None
    c = st.get('call')
    if fam == 'var':
        if c[0] == 'get':
            ret = VM.get_variable(m, c[1], c[2])
        else:
            VM.set_variable(m, c[1], c[2], c[3])
    elif fam == 'flag':
        if c[0] == 'is':
            ret = VM.is_flag_enabled(m, c[1], c[2])
        elif c[0] == 'set':
            VM.set_flag(m, c[1], c[2], bool(c[3] & 1))
        else:
            VM.set_reference_flag(m, c[1], c[2], c[3])
    elif fam == 'ref':
        ret = VM.get_reference(m, *c, **refs)
    elif fam == 'calc':
        VM.set_reference_variable(m, *c, **refs)
    elif fam == 'vmop':
        m.fc[0:12] = bytes.fromhex(st['fc0'])
        m.w32(VO.OP_6E, st['f9d0'])
        gcw = {int(k, 16): v for k, v in st['gcx'].items()}
        frame = [0x5a5a5a5a] * 0x10
        VO.run_vm_op(m, bytes.fromhex(st['op']), frame, gcw, **refs)
        ret = {'frame': [VM._s32(v) for v in frame], 'fc0': bytes(m.fc[0:12]).hex(),
               'f9d0': m.r32(VO.OP_6E), 'gcx': {hex(k): gcw[k] & 0xFFFFFFFF for k in VMOP_GC}}
    else:
        ret = VM.script_if(m, bytes.fromhex(st['op']), **refs)
    pre = {int(k, 16): v & 0xFFFFFFFF for k, v in st['fc'].items()}
    fc = {hex(off): m.r32(off) for off in range(LO, HI, 4) if m.r32(off) != pre.get(off, 0)}
    return {'ret': ret, 'fc': fc, 'dc36': m.fc[0xdc36],
            'gc': {hex(k): m.gc.get(k, 0) for k in GC_WORDS},
            'prints': m.prints, 'hooks': [list(h) for h in m.hooks], 'rand_used': used[0], 'null': 0}


# ------------------------------------------------------------- subref family ----
SUB_SYM = {5: '_ZN10FieldClass17GetReferencePartyEiii', 7: '_ZN10FieldClass16GetReferenceItemEiii',
           0xb: '_ZN10FieldClass15GetReferenceEtcEiii', 0xe: '_ZN10FieldClass23GetReferenceMapPositionEiii'}
SUB_HOOKS = {'_ZN9GameClass16GetPartyMemberIDEi': ('GameClass::GetPartyMemberID', 1),
             '_ZN9GameClass19GetControlMemberPosEv': ('GameClass::GetControlMemberPos', 0),
             '_ZN9GameClass12GetMemberNumEv': ('GameClass::GetMemberNum', 0),
             '_ZN9GameClass8GetMoneyEv': ('GameClass::GetMoney', 0),
             '_ZN9GameClass10IsLearnJobEi': ('GameClass::IsLearnJob', 1),
             '_ZN9GameClass18IsLearnMagicGlobalEi': ('GameClass::IsLearnMagicGlobal', 1),
             '_ZN9GameClass9GetMemoryEi': ('GameClass::GetMemory', 1),
             '_ZN9GameClass11GetItemDataEi': ('GameClass::GetItemData', 1),
             '_ZN9GameClass22GetSaveSceneResultCodeEv': ('GameClass::GetSaveSceneResultCode', 0),
             '_ZN10FieldClass20GetSceneEffectActiveEv': ('FieldClass::GetSceneEffectActive', 0),
             '_ZN10FieldClass19GetChipIDOfPositionEiii': ('FieldClass::GetChipIDOfPosition', 3),
             '_ZN10FieldClass28GetAppearEventDataOfPositionEiii': ('FieldClass::GetAppearEventDataOfPosition', 3),
             '_ZN10FieldClass10GetEventIDEPc': ('FieldClass::GetEventID', 0),
             '_ZN10FieldClass30GetChipAttributeInfoOfPositionEiii': ('FieldClass::GetChipAttributeInfoOfPosition', 3),
             '_ZN10FieldClass27GetFloorAttributeOfPositionEiii': ('FieldClass::GetFloorAttributeOfPosition', 3)}
N_ITEMS = 24


def sub_gen(r):
    st = {'family': 'subref'}
    st['player'] = {'8': r.randint(0, 3), '12': r.randint(0, 255), '16': r.randint(0, 255),
                    '96': _pick(r, 0, 1, r.getrandbits(32))}
    st['map_id'] = r.randint(0, 3000)
    st['party_ids'] = [_pick(r, -1, r.randint(0, 20)) for _ in range(8)]
    st['control_pos'] = _pick(r, 0, 1, 4, r.randint(-2, 9))
    st['member_num'] = r.randint(0, 8)
    st['money'] = _pick(r, 0, r.randint(0, 9999999), r.getrandbits(32))
    st['learned_jobs'] = sorted(r.sample(range(30), r.randint(0, 6)))
    st['learned_magic'] = sorted(r.sample(range(300), r.randint(0, 20)))
    st['memory'] = {str(k): r.getrandbits(16) for k in r.sample(range(40), 5)}
    st['gc_25348'] = [r.getrandbits(32) for _ in range(4)]
    st['items'] = {str(k): bytes(r.getrandbits(8) for _ in range(0x60)).hex() for k in range(N_ITEMS)}
    st['bag_slot'] = [_pick(r, -1, -1, r.randint(0, 50)) for _ in range(N_ITEMS)]
    st['bag_count'] = [r.randint(0, 99) for _ in range(N_ITEMS)]
    st['field_frames'] = _pick(r, 0, r.randint(0, 10 ** 6), r.getrandbits(32))
    st['play_time'] = _pick(r, 0, r.randint(0, 10 ** 9), r.getrandbits(40), r.getrandbits(63))
    st['story_bank'] = r.randint(0, 15)
    st['save_code'] = r.randint(-2, 5)
    st['scene_effect'] = r.randint(0, 2)
    st['menu'] = [_pick(r, 1, 1, 0, 2), _pick(r, 0x10005, 0x1ffff, 0x5, r.getrandbits(32))]
    chips = {}
    for _ in range(4):
        pos = (r.randint(0, 3), r.randint(0, 255), r.randint(0, 255))
        chips[pos] = {'id': r.getrandbits(16), 'event': _pick(r, None, r.randint(0, 300)),
                      'floor': r.getrandbits(8), 'attr': [r.getrandbits(32) for _ in range(4)]}
    st['chip'] = [[list(k), v] for k, v in chips.items()]
    t = _pick(r, 5, 5, 7, 7, 0xb, 0xe)
    if t == 5:
        k = _pick(r, 0, 1, 1, 2, 2, 3, 4, 5, 6, 7, 8, -1)
        i = _pick(r, 0, 1, 2, 3, 4, 5, 6, 7, -1, r.randint(0, 40))
        p2 = r.randint(-2, 300)
    elif t == 7:
        k = _pick(r, 0, 0, 1, 2, 3, 3, 4, 5, 6, 7, -1)
        i = _pick(r, 0, 1, 2, 3, 4, 8, 9, -1)
        p2 = r.randrange(N_ITEMS)
    elif t == 0xb:
        k = _pick(r, 0, 0, 1, 2, 3, 4, 4, 5, -1)
        i = _pick(r, 0, 1, 2, 3, 4, 5, 6, 10, -1)
        if (k == 3 and 0 <= i < 10) or (k == 4 and i in (0, 1, 2)):
            i = 11 if k == 3 else 3
        p2 = r.randint(0, 5)
    else:
        k = _pick(r, 0, 1, 2, 3, 4, 5, 6, 7, -1)
        l, x, y = r.choice(list(chips)) if r.random() < 0.8 else (r.randint(0, 15), r.randint(0, 255), r.randint(0, 255))
        i = x | y << 8 | l << 20 | (r.getrandbits(8) << 24 if r.random() < 0.3 else 0)
        p2 = 0
    st['call'] = [t, p2, k, i]
    # only the queried item record is ever read (GetItemData(p2)); keep the vectors small
    st['items'] = {str(p2): st['items'][str(p2)]} if t == 7 else {}
    return st


def _world(st):
    w = RF.World()
    w.player = {int(k): v for k, v in st['player'].items()}
    w.map_id, w.party_ids, w.control_pos = st['map_id'], st['party_ids'], st['control_pos']
    w.member_num, w.money = st['member_num'], st['money']
    w.learned_jobs, w.learned_magic = set(st['learned_jobs']), set(st['learned_magic'])
    w.memory = {int(k): v for k, v in st['memory'].items()}
    w.gc_25348 = st['gc_25348']
    w.items = {int(k): bytes.fromhex(v) for k, v in st['items'].items()}
    w.bag_slot = dict(enumerate(st['bag_slot']))
    w.bag_count = dict(enumerate(st['bag_count']))
    w.field_frames, w.play_time, w.story_bank = st['field_frames'], st['play_time'], st['story_bank']
    w.save_code, w.scene_effect, w.menu = st['save_code'], st['scene_effect'], tuple(st['menu'])
    w.chip = {tuple(k): v for k, v in st['chip']}
    return w


def sub_arm(o, st):
    o.setup()
    F, A = o.F, o.A
    pl = o.alloc(0x100)
    for k, v in st['player'].items():
        o.w32(pl + int(k), v)
    o.w64(F + 0x9a68, pl)
    o.w32(F + 0xdc10, st['map_id'])
    o.w32(F + 4, st['field_frames'])
    mn = o.alloc(0x80)
    o.w32(mn + 0x40, st['menu'][0]); o.w32(mn + 0x44, st['menu'][1])
    o.w64(F + 0xfbd8, mn)
    for j, v in enumerate(st['gc_25348']):
        o.w32(A + 0x25348 + 4 * j, v)
    slot = o.alloc(4 * N_ITEMS); cnt = o.alloc(4 * N_ITEMS)
    for j in range(N_ITEMS):
        o.w32(slot + 4 * j, st['bag_slot'][j]); o.w32(cnt + 4 * j, st['bag_count'][j])
    o.w64(A + 0x25340, slot); o.w64(A + 0x25338, cnt)
    o.w64(A + 0x1a130, st['play_time'])
    o.w32(A + 0x19fe0, st['story_bank'])
    items = {}
    for k, v in st['items'].items():
        a = o.alloc(0x60); o.write(a, bytes.fromhex(v)); items[int(k)] = a
    zero = o.alloc(0x60)
    chips = {tuple(k): v for k, v in st['chip']}
    evp = {}
    for pos, c in chips.items():
        if c['event'] is not None:
            evp[pos] = o.alloc(16)
    evid = {a: chips[p]['event'] for p, a in evp.items()}
    attrs = {}
    for pos, c in chips.items():
        a = o.alloc(0x30)
        for off, v in zip((4, 0x1c, 0x20, 0x24), c['attr']):
            o.w32(a + off, v)
        attrs[pos] = a
    zattr = o.alloc(0x30)
    s32 = o.s32
    pos3 = lambda a: (s32(a[1]), s32(a[2]), s32(a[3]))  # noqa: E731
    R = o.retval
    R['_ZN9GameClass16GetPartyMemberIDEi'] = lambda a: st['party_ids'][s32(a[1])] if 0 <= s32(a[1]) < 8 else 0
    R['_ZN9GameClass19GetControlMemberPosEv'] = st['control_pos']
    R['_ZN9GameClass12GetMemberNumEv'] = st['member_num']
    R['_ZN9GameClass8GetMoneyEv'] = st['money']
    R['_ZN9GameClass10IsLearnJobEi'] = lambda a: int(s32(a[1]) in st['learned_jobs'])
    R['_ZN9GameClass18IsLearnMagicGlobalEi'] = lambda a: int(s32(a[1]) in st['learned_magic'])
    R['_ZN9GameClass9GetMemoryEi'] = lambda a: st['memory'].get(str(s32(a[1])), 0)
    R['_ZN9GameClass11GetItemDataEi'] = lambda a: items.get(s32(a[1]), zero)
    R['_ZN9GameClass22GetSaveSceneResultCodeEv'] = st['save_code']
    R['_ZN10FieldClass20GetSceneEffectActiveEv'] = st['scene_effect']
    R['_ZN10FieldClass19GetChipIDOfPositionEiii'] = lambda a: chips.get(pos3(a), {}).get('id', 0)
    R['_ZN10FieldClass28GetAppearEventDataOfPositionEiii'] = lambda a: evp.get(pos3(a), 0)
    R['_ZN10FieldClass10GetEventIDEPc'] = lambda a: evid.get(a[1], 0)
    R['_ZN10FieldClass30GetChipAttributeInfoOfPositionEiii'] = lambda a: attrs.get(pos3(a), zattr)
    R['_ZN10FieldClass27GetFloorAttributeOfPositionEiii'] = lambda a: chips.get(pos3(a), {}).get('floor', 0)
    t, p2, k, i = st['call']
    o.native = NATIVE + tuple(SUB_SYM.values())      # native only in this family
    try:
        ret = o.call(SUB_SYM[t], F, p2, k, i) & 0xFFFFFFFF
    finally:
        o.native = NATIVE
    hooks = []
    for n, a in o.calls:
        if n in SUB_HOOKS:
            name, na = SUB_HOOKS[n]
            hooks.append([name] + [s32(x) for x in a[1:1 + na]])
    return {'ret': ret, 'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'hooks': hooks,
            'null': len(o.null_hits)}


def sub_model(st):
    w = _world(st)
    t, p2, k, i = st['call']
    ret = RF.SUBREF[t](w, p2, k, i)
    return {'ret': ret, 'prints': w.prints, 'hooks': [list(h) for h in w.hooks], 'null': 0}


# ----------------------------------------------------------------- op family ----
OP_NATIVE = ('_ZN10FieldClass10MoveScriptEPcPi', '_ZN10FieldClass17GetMemberPositionEi',
             '_ZN10FieldClass11SetMemberMpEP13MEMBER_STATUSib',
             '_ZN10FieldClass18SetMemberConditionEP13MEMBER_STATUSibb',
             '_ZN10FieldClass31ReadScriptVariableParamsOfShortEPciiPi', '_Z13GetBuffToLongPci')
OP_HOOKS = {'_ZN9GameClass8AddMoneyEi': ('GameClass::AddMoney', 1),
            '_ZN9GameClass7AddItemEii': ('GameClass::AddItem', 2)}


def op_gen(r):
    st = {'family': 'op'}
    st['party'] = [None if r.random() < 0.2 else
                   [_pick(r, 0, 1, r.randint(0, 9999)), _pick(r, 1, r.randint(1, 9999), 9999),
                    _pick(r, 0, r.randint(0, 999)), _pick(r, 0, r.randint(1, 999), 999),
                    _pick(r, 0, 0, 1, 2, 0x40, 0x80, 0x81, 0xc0, 0x2000, 0x20ff, r.getrandbits(16), r.getrandbits(32))]
                   for _ in range(8)]
    for mb in st['party']:
        if mb is not None:
            mb[0] = min(mb[0], mb[1]); mb[2] = min(mb[2], mb[3])
    st['party_ids'] = [_pick(r, -1, r.randint(0, 12)) for _ in range(8)]
    ids = [c for c in st['party_ids'] if c != -1]
    st['bank2'] = [_pick(r, 0, 1, r.randint(-20, 20), r.choice(ids) if ids else 0, r.getrandbits(16)) for _ in range(32)]
    code = _pick(r, 7, 8, 0x10, 0x10, 0x11, 0x11, 0x12, 0x12, 0x13, 0x13)
    chara = r.choice(ids) if ids and r.random() < 0.8 else r.randint(0, 20)
    if code == 7:
        ind = _pick(r, 0, 0, 1)
        v = r.randrange(32) if ind else _pick(r, 100, 1000, -50, r.randint(-99999, 99999))
        op = bytes([7, ind]) + (v & 0xffffffff).to_bytes(4, 'big')
    elif code == 8:
        mask = _pick(r, 0, 0, 1, 2, 3)
        a = r.randrange(32) if mask & 1 else r.randint(0, 500)
        b = r.randrange(32) if mask & 2 else _pick(r, 1, 3, 5, -1, 99)
        op = bytes([8, mask]) + (a & 0xffff).to_bytes(2, 'big') + (b & 0xffff).to_bytes(2, 'big')
    elif code in (0x10, 0x11):
        fl = r.getrandbits(4)
        c = r.randrange(32) if fl & 4 else chara
        v = r.randrange(32) if fl & 8 else _pick(r, 1000, 999, -10, 50, 9999, -9999, 0)
        op = bytes([code, fl, c]) + (v & 0xffff).to_bytes(2, 'big')
    elif code == 0x12:
        fl = r.getrandbits(4)
        c = r.randrange(32) if fl & 2 else chara
        mask = _pick(r, 0x20ff, 0x7f, 1, 0x80, 0x40, 0xc0, 0x8000, r.getrandbits(16))
        op = bytes([code, fl, c]) + mask.to_bytes(2, 'big')
    else:
        op = bytes([0x13, _pick(r, 0xff, 0xff, chara & 0xff, 0x7f)])
    st['op'] = op.hex()
    return st


def op_arm(o, st):
    o.setup()
    F = o.F
    recs = []
    for mb in st['party']:
        if mb is None:
            recs.append(0)
            continue
        a = o.alloc(0x400)
        for off, v in zip((0x118, 0x1f0, 0x11c, 0x1f4, 0x120), mb):
            o.w32(a + off, v)
        recs.append(a)
    for k, v in enumerate(st['bank2']):
        o.w32(F + VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        o.w32(F + VM.WORK + 4 * k, 0x5a5a5a5a)
    s32 = o.s32
    o.retval['_ZN9GameClass18GetPartyMemberDataEi'] = lambda a: recs[s32(a[1])] if 0 <= s32(a[1]) < 8 else 0
    o.retval['_ZN9GameClass16GetPartyMemberIDEi'] = lambda a: st['party_ids'][s32(a[1])] if 0 <= s32(a[1]) < 8 else -1
    op = bytes.fromhex(st['op'])
    pa = o.alloc(32); o.write(pa, op)
    fr = o.alloc(0x40)
    o.native = NATIVE + OP_NATIVE
    try:
        o.call('_ZN10FieldClass10MoveScriptEPcPi', F, pa, fr)
    finally:
        o.native = NATIVE
    party = [None if a == 0 else [o.r32(a + off, True) for off in (0x118, 0x1f0, 0x11c, 0x1f4)] + [o.r32(a + 0x120)]
             for a in recs]
    hooks = [[OP_HOOKS[n][0]] + [s32(x) for x in a[1:1 + OP_HOOKS[n][1]]] for n, a in o.calls if n in OP_HOOKS]
    return {'party': party, 'work': [o.r32(F + VM.WORK + 4 * k) for k in range(10)],
            'frame': [o.r32(fr + 4 * k) for k in range(16)], 'hooks': hooks, 'null': len(o.null_hits)}


def op_model(st):
    m = VM.FieldMem()
    for k, v in enumerate(st['bank2']):
        m.w32(VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        m.w32(VM.WORK + 4 * k, 0x5a5a5a5a)
    party = [None if mb is None else HZ.Member(hp=mb[0], max_hp=mb[1], status=mb[4] & 0xFFFFFFFF, mp=mb[2], max_mp=mb[3])
             for mb in st['party']]
    hooks = []
    PO.run_op(m, bytes.fromhex(st['op']), party, st['party_ids'], hooks)
    return {'party': [None if mb is None else [mb.hp, mb.max_hp, mb.mp, mb.max_mp, mb.status & 0xFFFFFFFF] for mb in party],
            'work': [m.r32(VM.WORK + 4 * k) for k in range(10)], 'frame': [0] * 16,
            'hooks': [list(h) for h in hooks], 'null': 0}


# -------------------------------------------------------------- party family ----
PT_NATIVE = OP_NATIVE + (
    '_ZN10FieldClass20InitEntryPartyMemberEv', '_ZN10FieldClass19AddEntryPartyMemberEi',
    '_ZN10FieldClass17RemovePartyMemberEi', '_ZN10FieldClass14SetPartyMemberEiii',
    '_ZN10FieldClass21GetPartyEmptyPositionEv', '_ZN10FieldClass13IsMemberExistEi',
    '_ZN10FieldClass12GetCharaDataEii', '_ZN10FieldClass12GetCharaDataEiii',
    '_ZN9GameClass16SetPartyMemberIDEii', '_ZN9GameClass16GetPartyMemberIDEi',
    '_ZN9GameClass18GetPartyMemberDataEi', '_ZN9GameClass19GetControlMemberPosEv',
    '_ZN9GameClass11GetMemberNoEi', '_ZN10FieldClass15PartyMemberAwayEv',
    '_ZN10FieldClass17IsMemberConditionEP13MEMBER_STATUSi',
    '_ZN10FieldClass18SetMemberConditionEP13MEMBER_STATUSib')


def pt_gen(r):
    st = {'family': 'party', 'side': r.randint(0, 1)}
    ids = list(range(24))
    r.shuffle(ids)
    st['tables'] = [[_pick(r, -1, -1, ids.pop()) for _ in range(8)] for _ in range(2)]
    st['members'] = [[_pick(r, 0, 1, r.randint(0, 999)),
                      _pick(r, 0, 0, 0, 0x80, 0x40, 0x81, 0x2000, r.getrandbits(16)),
                      r.randint(0, 5)] for _ in range(24)]
    st['entry'] = [r.getrandbits(8) for _ in range(3)]
    st['bank2'] = [_pick(r, 0, 1, r.randint(0, 23), r.randint(0, 7)) for _ in range(32)]
    code = _pick(r, 0x14, 0x17, 0x17, 0x18, 0x18, 0x18, 0x18)
    ch = lambda: _pick(r, r.randint(0, 23), r.randint(0, 23), -1)  # noqa: E731
    if code == 0x14:
        n = r.randint(0, 6)
        op = bytes([0x14, n] + [_pick(r, r.randint(0, 23), r.randint(0, 23), r.randint(24, 40)) for _ in range(n)])
    elif code == 0x17:
        op = bytes([0x17] + [b for _ in range(5) for b in ((ch() & 0xff), r.randint(0, 5))])
    else:
        mask = _pick(r, 0, 0, r.getrandbits(4))
        vals = [r.randint(0, 23), _pick(r, 0, 1, 1), r.randint(0, 5), r.randint(0, 7)]
        slots = r.sample(range(32), 4)
        for k, v in enumerate(vals):                   # an indirect operand's value lives in bank 2
            if mask >> k & 1:
                st['bank2'][slots[k]] = v
        op = bytes([0x18, r.getrandbits(3), mask] + [slots[k] if mask >> k & 1 else v for k, v in enumerate(vals)])
    st['op'] = op.hex()
    return st


def pt_arm(o, st):
    o.setup()
    F, A = o.F, o.A
    o.w32(A + PO.PARTY_SIDE, st['side'])
    for sd, tab in enumerate(st['tables']):
        for k, v in enumerate(tab):
            o.w32(A + PO.PARTY_TABLE + 0x20 * sd + 4 * k, v)
    for i, (hp, stt, val) in enumerate(st['members']):
        b = A + PO.MEMBER_BASE + PO.MEMBER_SIZE * i
        o.w32(b + 0x118, hp); o.w32(b + 0x120, stt); o.w32(b + 0x134, val)
    for k, v in enumerate(st['entry']):
        o.w8(A + PO.ENTRY_BITS + k, v)
    for k, v in enumerate(st['bank2']):
        o.w32(F + VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        o.w32(F + VM.WORK + 4 * k, 0x5a5a5a5a)
    pa = o.alloc(32); o.write(pa, bytes.fromhex(st['op']))
    fr = o.alloc(0x40)
    o.native = NATIVE + PT_NATIVE
    try:
        o.call('_ZN10FieldClass10MoveScriptEPcPi', F, pa, fr)
    finally:
        o.native = NATIVE
    s32 = o.s32
    return {'tables': [[o.r32(A + PO.PARTY_TABLE + 0x20 * sd + 4 * k, True) for k in range(8)] for sd in range(2)],
            'members': [[o.r32(A + PO.MEMBER_BASE + PO.MEMBER_SIZE * i + off, True) for off in (0x118, 0x120, 0x134)]
                        for i in range(24)],
            'entry': [o.r8(A + PO.ENTRY_BITS + k) for k in range(3)],
            'work': [o.r32(F + VM.WORK + 4 * k) for k in range(10)],
            'hooks': [['FieldClass::SetControlMember', s32(a[1])] for n, a in o.calls
                      if n == '_ZN10FieldClass16SetControlMemberEi'],
            'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'null': len(o.null_hits)}


def pt_model(st):
    m = VM.FieldMem()
    for k, v in enumerate(st['bank2']):
        m.w32(VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        m.w32(VM.WORK + 4 * k, 0x5a5a5a5a)
    members = {}
    for i, (hp, stt, val) in enumerate(st['members']):
        mb = HZ.Member(hp=hp, max_hp=0, status=stt & 0xFFFFFFFF)
        mb.value = val
        members[i] = mb
    tables = [list(t) for t in st['tables']]
    ps = PO.PartyState(tables[st['side']], members, st['entry'])
    PO.run_party_op(m, bytes.fromhex(st['op']), ps)
    tables[st['side']] = ps.slots
    return {'tables': tables,
            'members': [[members[i].hp, VM._s32(members[i].status), members[i].value] for i in range(24)],
            'entry': ps.entry, 'work': [m.r32(VM.WORK + 4 * k) for k in range(10)],
            'hooks': [list(h) for h in ps.hooks], 'prints': ps.prints, 'null': 0}


# --------------------------------------------------------------- side family ----
SD_NATIVE = PT_NATIVE + ('_ZN9GameClass17SetUsePartyNumberEi', '_ZN9GameClass15SetUseItemBagNoEi',
                         '_ZN10FieldClass17InitControlMemberEv')


def sd_gen(r):
    st = {'family': 'side', 'side': r.randint(0, 2), 'bag': r.randint(0, 2)}
    ids = list(range(24))
    r.shuffle(ids)
    st['tables'] = [[_pick(r, -1, -1, ids.pop() if ids else -1) for _ in range(8)] for _ in range(3)]
    if r.random() < 0.2:
        st['tables'][r.randint(0, 2)] = [-1] * 8
    fl = _pick(r, 1, 2, 3, 3, r.getrandbits(8))
    side = _pick(r, 0, 1, 2, r.randint(0, 2))
    if not fl & 1:
        side = _pick(r, side, r.randint(0, 255))                  # ignored without bit 0
    bag = _pick(r, 0, 1, 2, r.randint(0, 5))
    st['op'] = bytes([0x71, fl, side, bag]).hex()
    return st


def sd_arm(o, st):
    o.setup()
    F, A = o.F, o.A
    o.w32(A + PO.PARTY_SIDE, st['side'])
    for sd, tab in enumerate(st['tables']):
        for k, v in enumerate(tab):
            o.w32(A + PO.PARTY_TABLE + 0x20 * sd + 4 * k, v)
    o.w32(A + PO.BAG_NO, st['bag'])
    o.w64(A + PO.BAG_PTRS[0], A + PO.BAG_IDS + st['bag'] * PO.BAG_STRIDE)
    o.w64(A + PO.BAG_PTRS[1], A + PO.BAG_COUNTS + st['bag'] * PO.BAG_STRIDE)
    pa = o.alloc(16); o.write(pa, bytes.fromhex(st['op']))
    fr = o.alloc(0x40)
    o.native = NATIVE + SD_NATIVE
    try:
        o.call('_ZN10FieldClass10MoveScriptEPcPi', F, pa, fr)
    finally:
        o.native = NATIVE
    s32 = o.s32
    return {'side': o.r32(A + PO.PARTY_SIDE, True), 'bag': o.r32(A + PO.BAG_NO, True),
            'bag_ptrs': [o.r64(A + p) - A for p in PO.BAG_PTRS],
            'tables': [[o.r32(A + PO.PARTY_TABLE + 0x20 * sd + 4 * k, True) for k in range(8)] for sd in range(3)],
            'hooks': [['FieldClass::SetControlMember', s32(a[1])] for n, a in o.calls
                      if n == '_ZN10FieldClass16SetControlMemberEi'],
            'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'null': len(o.null_hits)}


def sd_model(st):
    ss = PO.SideState(st['side'], st['tables'], st['bag'])
    PO.run_side_op(bytes.fromhex(st['op']), ss)
    return {'side': ss.side, 'bag': ss.bag, 'bag_ptrs': ss.bag_ptrs, 'tables': ss.tables,
            'hooks': [list(h) for h in ss.hooks], 'prints': 0, 'null': 0}


# --------------------------------------------------------------- prog family ----
PG_NATIVE = OP_NATIVE + (
    '_ZN9GameClass10LearnMagicEii', '_ZN9GameClass11ForgetMagicEii',
    '_ZN9GameClass16LearnMagicGlobalEi', '_ZN9GameClass17ForgetMagicGlobalEi',
    '_ZN9GameClass12LearnAbilityEii', '_ZN9GameClass13ForgetAbilityEii',
    '_ZN9GameClass18LearnAbilityGlobalEi', '_ZN9GameClass19ForgetAbilityGlobalEi',
    '_ZN9GameClass8LearnJobEi', '_ZN9GameClass9ForgetJobEi', '_ZN9GameClass5AddJpEii',
    '_ZN9GameClass5SetLVEii', '_ZN10FieldClass14SetMemberLevelEiib', '_ZN9GameClass10IsLearnJobEi',
    '_ZN9GameClass16GetPartyMemberIDEi')
PG_CODES = (0x0d, 0x0d, 0x0e, 0x0e, 0x6d, 0x73, 0x73, 0x7c, 0x7c, 0x0b, 0x09, 0x09, 0x09)
PG_SPAN = 0x50000
PG_EXP = 9 * 256 + 16


def _runs(b, base=None):
    out, i, n = [], 0, len(b)
    ref = base if base is not None else bytes(n)
    while i < n:
        if b[i] != ref[i]:
            j = i
            while j < n and (b[j] != ref[j] or (j + 1 < n and b[j + 1] != ref[j + 1])):
                j += 1
            out.append([i, bytes(b[i:j]).hex()])
            i = j
        else:
            i += 1
    return out


def _apply_runs(runs, size):
    b = bytearray(size)
    for off, hx in runs:
        b[off:off + len(hx) // 2] = bytes.fromhex(hx)
    return b


def pg_gen(r):
    gc = bytearray(PG_SPAN)
    for i in range(24):
        m = PG.MEMBER_BASE + PG.MEMBER_SIZE * i
        gc[m + PG.M_MAGIC:m + PG.M_MAGIC + 32] = r.randbytes(32) if r.random() < 0.5 else bytes(32)
        gc[m + PG.M_ABIL:m + PG.M_ABIL + 16] = r.randbytes(16) if r.random() < 0.5 else bytes(16)
        struct.pack_into('<I', gc, m + PG.M_ENABLE, _pick(r, 0, 1, 1, r.getrandbits(32)))
        struct.pack_into('<i', gc, m + PG.M_JP, _pick(r, 0, 5, 250, 255, r.randint(0, 255)))
        gc[m + PG.M_LEVEL] = _pick(r, 0, 1, 10, 49, 98, r.randint(0, 98))
        struct.pack_into('<i', gc, m + PG.M_EXP, r.getrandbits(31))
        mh, mm = _pick(r, 9999, r.randint(1, 9999)), _pick(r, 999, r.randint(0, 999))
        struct.pack_into('<iiii', gc, m + PG.M_HP, _pick(r, mh, r.randint(0, 9999)), 0, 0, 0)
        struct.pack_into('<i', gc, m + PG.M_MP, _pick(r, mm, r.randint(0, 999)))
        struct.pack_into('<ii', gc, m + PG.M_MAXHP, mh, mm)
        for k in range(5):
            struct.pack_into('<h', gc, m + PG.M_EQUIP + 2 * k, _pick(r, 0, r.randint(1, 63)))
    gc[PG.JOBS_MASK:PG.JOBS_MASK + 3] = r.randbytes(3)
    bag = r.randint(0, 2)
    struct.pack_into('<i', gc, PG.BAG_NO, bag)
    gc[PG.BAG_MAGIC:PG.BAG_MAGIC + 0x60] = r.randbytes(0x60)
    gc[PG.BAG_ABIL:PG.BAG_ABIL + 0x30] = r.randbytes(0x30)
    struct.pack_into('<i', gc, PG.MEMBER_COUNT, _pick(r, 24, 24, 0, r.randint(1, 24)))
    side = r.randint(0, 2)
    struct.pack_into('<i', gc, PG.PARTY_SIDE, side)
    ids = list(range(24)); r.shuffle(ids)
    for sd in range(3):
        for k in range(8):
            struct.pack_into('<i', gc, PG.PARTY_TABLE + 0x20 * sd + 4 * k, _pick(r, -1, ids.pop() if ids else -1, r.randint(0, 23)))
    for it in range(64):
        struct.pack_into('<H', gc, PG.ITEM_FLAGS + 0x60 * it, _pick(r, 0, 0, 1, r.getrandbits(16)))
    st = {'family': 'prog', 'gc': _runs(gc), 'exp': r.randbytes(PG_EXP).hex(),
          'bank2': [_pick(r, 0, 1, r.randint(0, 23), r.randint(-3, 29), r.randint(1, 63)) for _ in range(32)],
          'equip_rv': [r.randint(0, 1) for _ in range(4)]}
    code = r.choice(PG_CODES)
    mem = lambda: _pick(r, r.randint(0, 23), r.randint(0, 23), r.randint(24, 40))  # noqa: E731
    s16 = lambda v: (v & 0xffff).to_bytes(2, 'big')  # noqa: E731
    if code == 0x0e:
        op = bytes([0x0e, mem()]) + s16(_pick(r, 0, 7, 8, 255, 256, r.randint(0, 300), -1, -9)) + bytes([r.getrandbits(2)])
    elif code == 0x0d:
        op = bytes([0x0d, mem(), _pick(r, 0, 7, 127, 128, r.randint(0, 255)), r.getrandbits(2)])
    elif code == 0x6d:
        op = bytes([0x6d, r.getrandbits(8), _pick(r, 0, 7, 19, 20, 23, r.randint(0, 40)), r.getrandbits(2)])
    elif code == 0x73:
        fl = _pick(r, 0, 1, r.getrandbits(4))
        op = bytes([0x73, fl, r.randrange(32) if fl & 4 else mem(), r.randrange(32) if fl & 8 else _pick(r, 1, 5, 200, 255)])
    elif code == 0x7c:
        fl = _pick(r, 0, 1, 2, 3, r.getrandbits(4))
        lv = r.randrange(32) if fl & 8 else (_pick(r, 1, 5, 50, 99, 0, -1, r.randint(-5, 128)) if fl & 2
                                             else _pick(r, 0, 1, 5, -1, r.randint(-5, 29)))
        op = bytes([0x7c, fl, r.randrange(32) if fl & 4 else mem()]) + s16(lv)
    elif code == 0x0b:
        mask = _pick(r, 0, 0, r.getrandbits(2))
        op = bytes([0x0b, mask]) + s16(r.randrange(32) if mask & 1 else mem()) + \
            s16(r.randrange(32) if mask & 2 else _pick(r, r.randint(0, 19), r.randint(0, 25), -1))
    else:
        mask = _pick(r, 0, 0, 0, r.getrandbits(2))
        st['equip_rv'] = [_pick(r, 0, 0, 0, 1) for _ in range(4)]
        op = bytes([0x09, _pick(r, 1, 1, 0), _pick(r, 0, 0, 1, 1, r.randint(2, 4)), mask]) + \
            s16(r.randrange(32) if mask & 1 else _pick(r, r.randint(0, 23), r.randint(0, 23), r.randint(24, 40))) + \
            s16(r.randrange(32) if mask & 2 else _pick(r, 0, r.randint(1, 63), r.randint(1, 63)))
    st['op'] = op.hex()
    return st


def pg_arm(o, st):
    o.setup()
    F, A = o.F, o.A
    o.write(A, _apply_runs(st['gc'], PG_SPAN))
    tab = o.alloc(PG_EXP); o.write(tab, bytes.fromhex(st['exp'])); o.w64(A + PG.EXP_TABLE_PTR, tab)
    for k, v in enumerate(st['bank2']):
        o.w32(F + VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        o.w32(F + VM.WORK + 4 * k, 0x5a5a5a5a)
    seq = list(st['equip_rv'])
    o.retval['_ZN9MenuClass5EquipEiii'] = lambda a: seq.pop(0) if seq else 0
    o.retval['_ZN9MenuClass7UnEquipEii'] = lambda a: seq.pop(0) if seq else 0
    op = bytes.fromhex(st['op'])
    pa = o.alloc(len(op) + 16); o.write(pa, op)
    fr = o.alloc(0x40)
    o.native = NATIVE + PG_NATIVE
    try:
        o.call('_ZN10FieldClass10MoveScriptEPcPi', F, pa, fr)
    finally:
        o.native = NATIVE
    s32 = o.s32
    mi = lambda p: (p - A - PG.MEMBER_BASE) // PG.MEMBER_SIZE  # noqa: E731
    hooks = []
    for n, a in o.calls:
        if 'SetJobStatus' in n:
            hooks.append(['GameClass::SetJobStatus', mi(a[1]), a[2] & 1])
        elif 'InitMemberAbilitySlot' in n:
            hooks.append(['GameClass::InitMemberAbilitySlot', mi(a[1]), a[2] & 1])
        elif 'ChangeJob' in n:
            hooks.append(['GameClass::ChangeJob', mi(a[1]), s32(a[2])])
        elif n == '_ZN9MenuClass5EquipEiii':
            hooks.append(['MenuClass::Equip', s32(a[1]), s32(a[2]), s32(a[3])])
        elif n == '_ZN9MenuClass7UnEquipEii':
            hooks.append(['MenuClass::UnEquip', s32(a[1]), s32(a[2])])
        elif n == '_ZN9GameClass7AddItemEii':
            hooks.append(['GameClass::AddItem', s32(a[1]), s32(a[2])])
    after = bytearray(o.read(A, PG_SPAN))
    struct.pack_into('<Q', after, PG.EXP_TABLE_PTR, 0)
    return {'gc': _runs(after, _apply_runs(st['gc'], PG_SPAN)),
            'work': [o.r32(F + VM.WORK + 4 * k) for k in range(10)], 'hooks': hooks,
            'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'null': len(o.null_hits)}


def pg_model(st):
    gc = _apply_runs(st['gc'], PG_SPAN)
    base = bytes(gc)
    fm = VM.FieldMem()
    for k, v in enumerate(st['bank2']):
        fm.w32(VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        fm.w32(VM.WORK + 4 * k, 0x5a5a5a5a)
    exp = bytes.fromhex(st['exp'])
    seq = list(st['equip_rv'])
    p = PG.Prog(exp_table=lambda lvl: struct.unpack_from('>I', exp, 9 * lvl + 7)[0],
                equip_result=lambda *a: seq.pop(0) if seq else 0)
    PG.run_prog_op(gc, fm, bytes.fromhex(st['op']), p)
    return {'gc': _runs(gc, base), 'work': [fm.r32(VM.WORK + 4 * k) for k in range(10)],
            'hooks': [list(h) for h in p.hooks], 'prints': p.prints, 'null': 0}


# --------------------------------------------------------------- flow family ----
FL_NATIVE = OP_NATIVE + ('_ZN9GameClass8GetColorEiiii', '_Z14GetBuffToFloatPci')
FL_CODES = (0x57, 0x66, 0x66, 0x67, 0x32, 0x2a, 0x2a, 0x2b, 0x2c, 0x34, 0x35, 0x35, 0x36, 0x36,
            0x37, 0x38, 0x39, 0x3a, 0x75, 0x96, 0x96)
FL_HOOKS = {'_ZN10FieldClass7SetFadeEiiii': ('FieldClass::SetFade', 4),
            '_ZN10FieldClass11ScriptShakeEPc': ('FieldClass::ScriptShake', 0),
            '_ZN10FieldClass14EventIDToIndexEi': ('FieldClass::EventIDToIndex', 1),
            '_ZN14SoundCtrlClass10BGMFadeSetEii': ('SoundCtrlClass::BGMFadeSet', 2),
            '_ZN14SoundCtrlClass10ReserveBGMEib': ('SoundCtrlClass::ReserveBGM', 2),
            '_ZN14SoundCtrlClass9ReserveSEEi': ('SoundCtrlClass::ReserveSE', 1),
            '_ZN14SoundCtrlClass13ReserveJINGLEEi': ('SoundCtrlClass::ReserveJINGLE', 1)}


def fl_gen(r):
    st = {'family': 'flow',
          'fcw': {hex(k): _pick(r, 0, 1, 2, r.getrandbits(32)) for k in FL.FC_WORDS},
          'bank2': [_pick(r, 0, 1, r.randint(-5, 150), r.getrandbits(16)) for _ in range(32)],
          'events': {str(r.randint(0, 300)): r.randint(0, 40) for _ in range(6)}}
    code = r.choice(FL_CODES)
    s16 = lambda v: (v & 0xffff).to_bytes(2, 'big')  # noqa: E731
    if code == 0x66:
        mask = _pick(r, 0, 0, r.getrandbits(2))
        ev = r.choice([int(k) for k in st['events']] + [r.randint(0, 300)])
        vals = [ev, r.randint(0, 30)]
        ops = []
        for j, v in enumerate(vals):
            if mask >> j & 1:
                k = r.randrange(16) + 16 * j
                st['bank2'][k] = v
                ops.append(k)
            else:
                ops.append(v)
        op = bytes([0x66, r.getrandbits(8), mask]) + s16(ops[0]) + s16(ops[1])
    elif code == 0x67:
        op = bytes([0x67]) + r.getrandbits(32).to_bytes(4, 'big')
    elif code == 0x32:
        op = bytes([0x32]) + s16(_pick(r, 0, 8, 15, r.randint(-3, 400)))
    elif code == 0x2a:
        op = bytes([0x2a, r.getrandbits(8), r.getrandbits(8)] + [r.getrandbits(8) for _ in range(4)]) + \
            s16(_pick(r, 0, 15, 30, r.randint(-2, 300))) + bytes([_pick(r, 0, 1, 2)])
    elif code == 0x2b:
        op = bytes([0x2b] + [r.getrandbits(8) for _ in range(3)] + [_pick(r, 0, 15, 0x80, r.getrandbits(8))])
    elif code == 0x2c:
        op = bytes([0x2c] + [r.getrandbits(8) for _ in range(6)])
        st['fcw'][hex(FL.SHAKE_STATE)] = _pick(r, 0, 1, 1, 2)
    elif code == 0x34:
        op = bytes([0x34, r.getrandbits(8), _pick(r, 0, 1)]) + s16(_pick(r, 0, 30, 60, r.randint(-5, 500)))
    elif code in (0x35, 0x36, 0x75):
        ind = _pick(r, 0, 0, 1)
        v = r.randrange(32) if ind else _pick(r, 0, 1, 24, 99, 100, 101, r.randint(-5, 300))
        op = bytes([code, ind]) + s16(v)
    elif code in (0x39, 0x3a):
        op = bytes([code, r.getrandbits(8)])
    elif code == 0x96:                                  # SetScreenFilter (22 bytes)
        f = lambda v: struct.pack('>f', v)              # noqa: E731
        op = bytes([0x96, _pick(r, 0, 1, 2, 2, 3, r.getrandbits(8))]) + r.getrandbits(32).to_bytes(4, 'big') + \
            f(_pick(r, 0.5, 1.0, 0.8, 1.5, r.uniform(-2, 3))) + bytes([_pick(r, 0, 0, 1, r.getrandbits(8)),
                                                                     _pick(r, 0, 0, 1, r.getrandbits(8))]) + \
            s16(_pick(r, 30, 0, -1, r.getrandbits(16))) + r.getrandbits(32).to_bytes(4, 'big') + \
            f(_pick(r, 0.5, 0.0, r.uniform(-9, 9)))
    else:
        op = bytes([code])
    st['op'] = op.hex()
    return st


def fl_arm(o, st):
    o.setup()
    F = o.F
    for k, v in st['fcw'].items():
        o.w32(F + int(k, 16), v)
    for k, v in enumerate(st['bank2']):
        o.w32(F + VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        o.w32(F + VM.WORK + 4 * k, 0x5a5a5a5a)
    evs = {int(k): v for k, v in st['events'].items()}
    o.retval['_ZN10FieldClass14EventIDToIndexEi'] = lambda a: evs.get(o.s32(a[1]), -1)
    op = bytes.fromhex(st['op'])
    pa = o.alloc(len(op) + 16); o.write(pa, op)
    fr = o.alloc(0x60)
    for i in range(0x11):
        o.w32(fr + 4 * i, 0x5a5a5a5a)
    o.native = NATIVE + FL_NATIVE
    try:
        o.call('_ZN10FieldClass10MoveScriptEPcPi', F, pa, fr)
    finally:
        o.native = NATIVE
    hooks = []
    for n, a in o.calls:
        if n in FL_HOOKS:
            label, k = FL_HOOKS[n]
            args = [o.s32(x) for x in a[1:1 + k]]
            if n.endswith('ReserveBGMEib'):
                args[1] &= 1
            if n.endswith('SetFadeEiiii'):
                args[2] &= 0xFFFFFFFF
            hooks.append([label] + args)
    return {'frame': [o.r32(fr + 4 * i, True) for i in range(0x11)],
            'fcw': {hex(k): o.r32(F + k) for k in FL.FC_WORDS},
            'work': [o.r32(F + VM.WORK + 4 * k) for k in range(10)], 'hooks': hooks,
            'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'null': len(o.null_hits)}


def fl_model(st):
    m = VM.FieldMem()
    for k, v in st['fcw'].items():
        m.w32(int(k, 16), v)
    for k, v in enumerate(st['bank2']):
        m.w32(VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        m.w32(VM.WORK + 4 * k, 0x5a5a5a5a)
    evs = {int(k): v for k, v in st['events'].items()}
    frame = [0x5a5a5a5a] * 0x11
    hooks = []
    FL.run_flow_op(m, bytes.fromhex(st['op']), frame, hooks, lambda e: evs.get(e, -1))
    return {'frame': [VM._s32(v) for v in frame], 'fcw': {hex(k): m.r32(k) for k in FL.FC_WORDS},
            'work': [m.r32(VM.WORK + 4 * k) for k in range(10)],
            'hooks': [list(h) for h in hooks], 'prints': 0, 'null': 0}


# ------------------------------------------------------------- dialog family ----
DG_CODES = (0x00, 0x00, 0x00, 0x01, 0x01, 0x02, 0x02, 0x30, 0x31, 0x3b, 0x3b, 0x3c, 0x3c, 0x76, 0x6c,
            0x16, 0x51, 0xaa, 0x54, 0x77, 0x78, 0x78, 0xa0, 0xa1)
#: hook name → (label, integer args after ``this`` in registers, bool args on the stack)
DG_HOOKS = {'_ZN10FieldClass10SetMessageEiiiiiiibb': ('FieldClass::SetMessage', 7, 2),
            '_ZN10FieldClass14ScriptSentenceEPc': ('FieldClass::ScriptSentence', 0, 0),
            '_ZN10FieldClass18SetMessageNextModeEi': ('FieldClass::SetMessageNextMode', 1, 0),
            '_ZN10FieldClass15SetMessageYesNoEiii': ('FieldClass::SetMessageYesNo', 3, 0),
            '_ZN10FieldClass14SetDivergeInfoEiiii': ('FieldClass::SetDivergeInfo', 4, 0),
            '_ZN10FieldClass15SetDivergeParamEiii': ('FieldClass::SetDivergeParam', 3, 0),
            '_ZN10FieldClass18StartMessageSelectEv': ('FieldClass::StartMessageSelect', 0, 0),
            '_ZN9GameClass10DelTriggerEi': ('GameClass::DelTrigger', 1, 0),
            '_ZN10FieldClass17SetMessageDivergeEi': ('FieldClass::SetMessageDiverge', 1, 0),
            '_ZN9MenuClass13SetHelpDialogEiib': ('MenuClass::SetHelpDialog', 3, 0),
            '_ZN10FieldClass16SetMenuNameInputEiiii': ('FieldClass::SetMenuNameInput', 4, 0),
            '_ZN10FieldClass14GetMessageDataEii': ('FieldClass::GetMessageData', 2, 0),
            '_ZN10FieldClass15AddScriptButtonEiPKciiiibb': ('FieldClass::AddScriptButton', 7, 1),
            '_ZN10FieldClass18RemoveScriptButtonEi': ('FieldClass::RemoveScriptButton', 1, 0)}
MSG_TOKEN = 0x7000_0000


def dg_gen(r):
    st = {'family': 'dialog', 'fc': {hex(k): _pick(r, 0, 1, r.getrandbits(32)) for k in (0x5b0, 0x5b4, 0xfca8)},
          'frame3': _pick(r, 0, 5, r.randint(-2, 60)), 'sentence': _pick(r, None, 0, 1, 3, r.getrandbits(8)),
          'active': _pick(r, 0, 1)}
    code = r.choice(DG_CODES)
    s16 = lambda v: (v & 0xffff).to_bytes(2, 'big')  # noqa: E731
    w = lambda: s16(_pick(r, 0, 1, r.randint(-3, 2000)))  # noqa: E731
    b = lambda: r.getrandbits(8)  # noqa: E731
    if code == 0x00:
        op = bytes([0]) + w() + bytes([_pick(r, 0, 0, 1, 2, b())]) + w() + bytes([b(), _pick(r, 0, 1, 2, 3, 4, 5, r.getrandbits(8))])
    elif code == 0x01:
        op = bytes([1]) + r.randbytes(r.randint(2, 20))
    elif code == 0x02:
        op = bytes([2, _pick(r, 0, 1, b())]) + w()
    elif code in (0x30, 0x77, 0x78, 0xa1):
        op = bytes([code, _pick(r, 0, 1, b())])
    elif code == 0x3b:
        op = bytes([0x3b]) + w() + bytes([r.getrandbits(4)]) + w()
    elif code == 0x3c:
        n = _pick(r, 0, 1, 2, 3, 4)
        op = bytes([0x3c, r.getrandbits(2), n]) + b''.join(w() + w() for _ in range(n))
    elif code == 0x76:
        op = bytes([0x76, _pick(r, 0, 1, b()), b(), b()])
    elif code == 0x6c:
        op = bytes([0x6c]) + w() + w() + bytes([b(), b()])
    elif code == 0xa0:
        op = bytes([0xa0, b(), _pick(r, 0, 1, 2)]) + w() + w() + w() + w() + w() + bytes([_pick(r, 0, 1, b()), _pick(r, 0, 1)])
    else:
        op = bytes([code])
    st['op'] = op.hex()
    return st


def dg_arm(o, st):
    from unicorn.arm64_const import UC_ARM64_REG_SP
    from arm_harness import ARG_REGS
    o.setup()
    F = o.F
    for k, v in st['fc'].items():
        o.w32(F + int(k, 16), v)
    for k in range(10):
        o.w32(F + VM.WORK + 4 * k, 0x5a5a5a5a)
    hooks = []

    def rec(name):
        label, nreg, nstk = DG_HOOKS[name]

        def fn(_a):
            regs = [o.uc.reg_read(rg) for rg in ARG_REGS[1:1 + nreg]]
            sp = o.uc.reg_read(UC_ARM64_REG_SP)
            args = [o.s32(v) for v in regs] + [o.r8(sp + 8 * k) & 1 for k in range(nstk)]
            if name.endswith('SetMessageEiiiiiiibb'):      # this + 7 ints in x0..x7, 2 bools on the stack
                args[5] &= 0xFFFFFFFF
            if name.endswith('AddScriptButtonEiPKciiiibb'):
                t = regs[1]
                args[1] = ['msg', (t >> 16) & 0xff, o.s32(t & 0xffff) if t & 0x8000 == 0 else (t & 0xffff) - 0x10000]
                args[6] &= 1                               # bool in w7, the second on the stack
            if name.endswith('SetHelpDialogEiib'):
                args[2] &= 1
            hooks.append([label] + args)
            if name.endswith('ScriptSentenceEPc'):
                if st['sentence'] is None:
                    return 0
                p = o.alloc(0x50); o.w8(p + 0x44, st['sentence']); return p
            if name.endswith('GetMessageDataEii'):
                return MSG_TOKEN | (o.s32(regs[0]) & 0xff) << 16 | (o.s32(regs[1]) & 0xffff)
            return 0
        return fn
    for n in DG_HOOKS:
        o.retval[n] = rec(n)
    o.retval['_ZN10FieldClass15IsMessageActiveEv'] = lambda a: st['active']
    op = bytes.fromhex(st['op'])
    pa = o.alloc(len(op) + 16); o.write(pa, op)
    fr = o.alloc(0x60)
    for i in range(0x11):
        o.w32(fr + 4 * i, 0x5a5a5a5a)
    o.w32(fr + 12, st['frame3'])
    o.native = NATIVE + OP_NATIVE
    try:
        o.call('_ZN10FieldClass10MoveScriptEPcPi', F, pa, fr)
    finally:
        o.native = NATIVE
    return {'frame': [o.r32(fr + 4 * i, True) for i in range(0x11)],
            'fc': {hex(k): o.r32(F + k) for k in (0x5b0, 0x5b4, 0xfca8)},
            'work': [o.r32(F + VM.WORK + 4 * k) for k in range(10)], 'hooks': hooks,
            'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'null': len(o.null_hits)}


def dg_model(st):
    m = VM.FieldMem()
    for k, v in st['fc'].items():
        m.w32(int(k, 16), v)
    for k in range(10):
        m.w32(VM.WORK + 4 * k, 0x5a5a5a5a)
    frame = [0x5a5a5a5a] * 0x11
    frame[3] = st['frame3']
    d = DG.Dialog(st['sentence'], bool(st['active']))
    DG.run_dialog_op(m, bytes.fromhex(st['op']), frame, d)
    hooks = []
    for h in d.hooks:
        h = list(h)
        if h[0] == 'FieldClass::AddScriptButton':
            h[2] = list(h[2])
        hooks.append(h)
    return {'frame': [VM._s32(v) for v in frame], 'fc': {hex(k): m.r32(k) for k in (0x5b0, 0x5b4, 0xfca8)},
            'work': [m.r32(VM.WORK + 4 * k) for k in range(10)], 'hooks': hooks, 'prints': 0, 'null': 0}


# -------------------------------------------------------------- pdata family ----
PD_NATIVE = OP_NATIVE + (
    '_ZN9GameClass14MargePartyDataEv', '_ZN9GameClass9MargeItemEv', '_ZN9GameClass8SortItemEi',
    '_ZN9GameClass9QuickSortEPiii', '_ZN9MenuClass13CalcSortValueEP9ITEM_DATAii',
    '_ZN9GameClass17MargeLearnAbilityEv', '_ZN9GameClass15MargeLearnMagicEv',
    '_ZN9GameClass9SetMemoryEii', '_ZN9GameClass9GetMemoryEi',
    '_ZN10FieldClass19SetPartyMemoryParamEiib', '_ZN9GameClass20SetMemberEquipStatusEi',
    '_ZN10FieldClass16SetEncountEffectEi', '_ZN10FieldClass16SetEncountEffectEii')
PD_CODES = (0x6f, 0x6f, 0x6f, 0x7b, 0x7b, 0x7b, 0xab, 0x74)
PD_SCRATCH = (0x199c0, 0x19ec4)          # QuickSort's work stack


def pd_gen(r):
    gc = bytearray(PG_SPAN)
    for b in range(3):
        struct.pack_into('<i', gc, PD.GIL + 4 * b, _pick(r, 0, 100, 99_999_999, r.randint(0, 10 ** 8), r.getrandbits(31)))
        gc[PD.MAGIC_TAB + 0x20 * b:PD.MAGIC_TAB + 0x20 * (b + 1)] = r.randbytes(0x20)
        gc[PD.ABIL_TAB + 0x10 * b:PD.ABIL_TAB + 0x10 * (b + 1)] = r.randbytes(0x10)
        for _ in range(_pick(r, 0, 3, 20, 60)):
            iid = r.randrange(PD.BAG_SLOTS)
            struct.pack_into('<i', gc, PD.BAG_QTY + PD.BAG_STRIDE * b + 4 * iid, _pick(r, 1, 5, 99, 98, r.randint(-5, 150)))
        for k in range(20):
            struct.pack_into('<i', gc, PD.BAG_LIST + PD.BAG_STRIDE * b + 4 * k, r.randrange(PD.BAG_SLOTS))
    bag = r.randint(0, 2)
    struct.pack_into('<i', gc, PD.BAG_NO, bag)
    used = {i for b in range(3) for i in range(PD.BAG_SLOTS)
            if struct.unpack_from('<i', gc, PD.BAG_QTY + PD.BAG_STRIDE * b + 4 * i)[0]}
    for iid in sorted(used | {r.randrange(PD.BAG_SLOTS) for _ in range(20)}):   # only records in play
        rec = PD.ITEMS + PD.ITEM_SIZE * iid
        gc[rec + 0x10] = _pick(r, 0, 0, 1, 5, 13, 14, 15, 16, 17, 23, 24, 0x19, r.getrandbits(8))
        gc[rec + 0x18] = _pick(r, 0, 3, 17, 18, r.getrandbits(8))
        struct.pack_into('<H', gc, rec + 0x20, _pick(r, 0, 1, 8, 9, 0x200, 0x209, r.getrandbits(16)))
        struct.pack_into('<hh', gc, rec + 0x38, r.randint(-50, 300), r.randint(-50, 300))
    struct.pack_into('<i', gc, PD.SORT_MODE, _pick(r, 0, 1, 2, 3, r.randint(-7, 9)))
    for i in range(5):
        struct.pack_into('<i', gc, PD.MEMORY + 4 * i, _pick(r, 10, 10, 50, 255, r.randint(0, 300)))
    for m in range(24):
        struct.pack_into('<i', gc, PD.MEMBER_BASE + PD.MEMBER_SIZE * m + 0x58, r.getrandbits(8))
    st = {'family': 'pdata', 'gc': _runs(gc), 'order': [r.randint(0, 0xffff) for _ in range(18)],
          'enc': [[r.randint(-40, 200) for _ in range(4)] for _ in range(3)],
          'bank2': [_pick(r, 0, 1, 4, r.randint(-3, 300)) for _ in range(32)],
          'fc': {hex(PD.ENC + 4 * k): r.getrandbits(32) for k in range(6)}}
    code = r.choice(PD_CODES)
    s16 = lambda v: (v & 0xffff).to_bytes(2, 'big')  # noqa: E731
    if code == 0x7b:
        fl = _pick(r, 3, 2, 0, 1, r.getrandbits(4))
        idx = r.randrange(32) if fl & 4 else _pick(r, 0, 1, 2, 3, 4)
        if fl & 4:
            st['bank2'][idx] = r.randint(0, 4)
        v = r.randrange(32) if fl & 8 else _pick(r, 10, 0, 5, -5, 100, 300, r.randint(-300, 300))
        op = bytes([0x7b, fl, idx]) + s16(v)
    elif code == 0xab:
        mask = _pick(r, 0, 0, 1)
        m = r.randint(0, 23)
        if mask:
            k = r.randrange(32); st['bank2'][k] = m; m = k
        op = bytes([0xab, mask]) + s16(m) + s16(r.randint(-0x8000, 0x7fff))
    elif code == 0x74:
        op = bytes([0x74, r.randint(0, 3)]) + s16(r.getrandbits(16))
    else:
        op = bytes([0x6f])
    st['op'] = op.hex()
    return st


def pd_arm(o, st):
    o.setup()
    F, A = o.F, o.A
    o.write(A, _apply_runs(st['gc'], PG_SPAN))
    t = o.syms['g_NormalItemSortOrderTable']
    for i, v in enumerate(st['order']):
        o.w32(t + 4 * i, v)
    for name, vals in zip(('_ZN10FieldClass20s_EncountEffectTimesE', '_ZN10FieldClass25s_EncountEffectFadeStartsE',
                           '_ZN10FieldClass20s_EncountEffectFlagsE'), st['enc']):
        for i, v in enumerate(vals):
            o.w32(o.syms[name] + 4 * i, v)
    for k, v in st['fc'].items():
        o.w32(F + int(k, 16), v)
    for k, v in enumerate(st['bank2']):
        o.w32(F + VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        o.w32(F + VM.WORK + 4 * k, 0x5a5a5a5a)
    def memset(a):
        if a[2] & 0xffffffff:
            o.write(a[0], bytes([a[1] & 0xff]) * (a[2] & 0xffffffff))
        return a[0]
    o.retval['memset'] = memset
    op = bytes.fromhex(st['op'])
    pa = o.alloc(len(op) + 16); o.write(pa, op)
    fr = o.alloc(0x40)
    o.native = NATIVE + PD_NATIVE
    try:
        o.call('_ZN10FieldClass10MoveScriptEPcPi', F, pa, fr, max_ins=50_000_000)
    finally:
        o.native = NATIVE
    after = bytearray(o.read(A, PG_SPAN))
    for p in PD.BAG_PTRS:
        v = struct.unpack_from('<Q', after, p)[0]
        if v:
            struct.pack_into('<Q', after, p, (v - A) & (1 << 64) - 1)
    after[PD_SCRATCH[0]:PD_SCRATCH[1]] = bytes(PD_SCRATCH[1] - PD_SCRATCH[0])
    hooks = [['GameClass::SetMemberEquipStatus', (a[1] - A - PD.MEMBER_BASE) // PD.MEMBER_SIZE]
             for n, a in o.calls if n == '_ZN9GameClass20SetMemberEquipStatusER13MEMBER_STATUS']
    return {'gc': _runs(after, _apply_runs(st['gc'], PG_SPAN)),
            'fc': {hex(PD.ENC + 4 * k): o.r32(F + PD.ENC + 4 * k) for k in range(6)},
            'work': [o.r32(F + VM.WORK + 4 * k) for k in range(10)], 'hooks': hooks,
            'prints': sum(1 for n, _ in o.calls if '_sprintf' in n), 'null': len(o.null_hits)}


def pd_model(st):
    gc = _apply_runs(st['gc'], PG_SPAN)
    base = bytes(gc)
    fm = VM.FieldMem()
    for k, v in st['fc'].items():
        fm.w32(int(k, 16), v)
    for k, v in enumerate(st['bank2']):
        fm.w32(VM.VAR_BASE[2][0] + 4 * k, v)
    for k in range(10):
        fm.w32(VM.WORK + 4 * k, 0x5a5a5a5a)
    hooks = []
    PD.run_pdata_op(gc, fm, bytes.fromhex(st['op']), hooks, st['order'], st['enc'])
    return {'gc': _runs(gc, base), 'fc': {hex(PD.ENC + 4 * k): fm.r32(PD.ENC + 4 * k) for k in range(6)},
            'work': [fm.r32(VM.WORK + 4 * k) for k in range(10)],
            'hooks': [list(h) for h in hooks], 'prints': 0, 'null': 0}


def replay(vec):
    st = vec['state']
    try:
        got = (pd_model(st) if st['family'] == 'pdata' else
               dg_model(st) if st['family'] == 'dialog' else
               fl_model(st) if st['family'] == 'flow' else
               pg_model(st) if st['family'] == 'prog' else
               sd_model(st) if st['family'] == 'side' else
               pt_model(st) if st['family'] == 'party' else
               op_model(st) if st['family'] == 'op' else
               sub_model(st) if st['family'] == 'subref' else
               vm_model(st) if st['family'] in VM_FAMILIES else model(st))
    except NotImplementedError as e:
        return False, [f'model refused: {e}']
    exp = vec['expect']
    probs = [f'{k}: {got.get(k)!r} != {exp[k]!r}' for k in exp if got.get(k) != exp[k]]
    return not probs, probs


def _sha256(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('diff', 'export-vectors'))
    ap.add_argument('--so', default=DEFAULT_SO)
    ap.add_argument('--n', type=int, default=300)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--family', default=None)
    ap.add_argument('--show', type=int, default=3)
    ap.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                  'field_hazard_vectors.json'))
    args = ap.parse_args(argv)
    o = FieldOracle(args.so)
    fams = tuple(args.family.split(',')) if args.family else FAMILIES
    r = random.Random(args.seed)
    stats, shown, vecs = {}, 0, []
    for i in range(args.n):
        fam = fams[i % len(fams)]
        if fam == 'pdata':
            st = pd_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': pd_arm(o, st)}
        elif fam == 'dialog':
            st = dg_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': dg_arm(o, st)}
        elif fam == 'flow':
            st = fl_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': fl_arm(o, st)}
        elif fam == 'prog':
            st = pg_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': pg_arm(o, st)}
        elif fam == 'vmop':
            st = vmop_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': vm_arm(o, st)}
        elif fam == 'side':
            st = sd_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': sd_arm(o, st)}
        elif fam == 'party':
            st = pt_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': pt_arm(o, st)}
        elif fam == 'op':
            st = op_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': op_arm(o, st)}
        elif fam == 'subref':
            st = sub_gen(r)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': sub_arm(o, st)}
        elif fam in VM_FAMILIES:
            st = vm_gen(r, fam)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': vm_arm(o, st)}
        else:
            st = gen(r, fam)
            vec = {'case': 'field', 'family': fam, 'state': st, 'expect': arm(o, st)}
        vec = json.loads(json.dumps(vec))
        ok, probs = replay(vec)
        s = stats.setdefault(fam, [0, 0])
        s[0 if ok else 1] += 1
        if not ok and shown < args.show:
            shown += 1
            print(f'case {i} ({fam}):')
            for p in probs[:5]:
                print('   ', p[:300])
        if args.cmd == 'export-vectors':
            if not ok:
                print(f'model mismatch at case {i}')
                return 2
            vecs.append(vec)
    good = sum(s[0] for s in stats.values())
    print(f'{good}/{args.n} match {stats}')
    if args.cmd == 'export-vectors':
        with open(args.out, 'w') as fh:
            json.dump({'schema': VM_SCHEMA if set(fams) <= set(VM_FAMILIES) else SCHEMA,
                       'about': 'Synthetic field states run through the ORIGINAL FFD Android field routines '
                                'routines (libjniproxy.so arm64 under Unicorn); no game data.',
                       'so_sha256': _sha256(args.so), 'seed': args.seed, 'vectors': vecs},
                      fh, separators=(',', ':'))
        print(f'wrote {len(vecs)} vectors to {args.out}')
    return 0 if good == args.n else 1


if __name__ == '__main__':
    sys.exit(main())
