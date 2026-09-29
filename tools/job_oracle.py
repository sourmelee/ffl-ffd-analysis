#!/usr/bin/env python3
"""job_oracle.py — run the ORIGINAL job/AP/ability routines under emulation.

Research/verification tool (optional deps ``unicorn`` >= 2, ``pyelftools``),
built on :class:`arm_harness.ArmHarness` (via ``bsc_oracle.Oracle``).
It executes one GameClass routine at a time from **your own** Android
``libjniproxy.so`` against a synthetic ``GameClass`` image and compares the
result with FFOracle's reference model :mod:`ffd.jobs.progression`.

Routines (callees not listed as native are stubbed and recorded)::

    AddAp                      IsMagicLearn / InitMemberAbilitySlot / SetJobStatus stubbed
    IsMemberAddApEnable        leaf
    SetJobStatus(m, b)         InitMemberAbilitySlot / SetMemberEquipStatus / IsMagicLearn stubbed,
                               MATH_* and the recursive SetJobStatus native
    InitMemberAbilitySlot      leaf
    CreateMemberSelectAbilityList, GetPassiveAbilityLearnJobLvFromDivision, IsJobAllMaster
    SetMemberPassiveAbility    AddPassiveAbility native, IsMagicLearn stubbed
    SetMemberCommandAbility, SetMemberMgcLearnParam (IsMagicLearn stubbed)

Usage::

    python tools/job_oracle.py --so <libjniproxy.so> diff [--cases N] [--seed S]
    python tools/job_oracle.py --so <...> retail --boot <boot_data.dat>   # full-corpus differential
    python tools/job_oracle.py --so <...> export-vectors tests/fixtures/job_oracle_vectors.json

``diff``/``export-vectors`` use synthetic tables only (fixture is clean-room:
no game data).  ``retail`` feeds the real boot tables but stores nothing.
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

from bsc_oracle import Oracle, HAVE_DEPS, HEAP, DEFAULT_SO  # noqa: E402
from ffd.jobs import progression as P  # noqa: E402

SYM = {
    'AddAp': '_ZN9GameClass5AddApEii',
    'IsMemberAddApEnable': '_ZN9GameClass19IsMemberAddApEnableER13MEMBER_STATUS',
    'SetJobStatus': '_ZN9GameClass12SetJobStatusER13MEMBER_STATUSb',
    'InitMemberAbilitySlot': '_ZN9GameClass21InitMemberAbilitySlotER13MEMBER_STATUSb',
    'CreateMemberSelectAbilityList': '_ZN9GameClass29CreateMemberSelectAbilityListER13MEMBER_STATUSb',
    'LearnLv': '_ZN9GameClass39GetPassiveAbilityLearnJobLvFromDivisionEiii',
    'IsJobAllMaster': '_ZN9GameClass14IsJobAllMasterER13MEMBER_STATUS',
    'SetMemberPassiveAbility': '_ZN9GameClass23SetMemberPassiveAbilityER13MEMBER_STATUS',
    'SetMemberCommandAbility': '_ZN9GameClass23SetMemberCommandAbilityER13MEMBER_STATUS',
    'SetMemberMgcLearnParam': '_ZN9GameClass22SetMemberMgcLearnParamER13MEMBER_STATUS',
    'AddExp': '_ZN9GameClass6AddExpEii',
    'LevelUp': '_ZN9GameClass7LevelUpEi',
}
IS_MAGIC_LEARN = '_ZN9GameClass12IsMagicLearnER13MEMBER_STATUSi'
NATIVE = ('MATH_', '_ZN9GameClass17AddPassiveAbility')

MEMBER_BASE, MEMBER_SIZE = 0x1a180, 0x4c4


class JobOracle(Oracle):
    JOBS = HEAP + 0x200000
    ABIL = HEAP + 0x210000
    CMDS = HEAP + 0x218000
    LVL = HEAP + 0x220000
    MAGIC = HEAP + 0x230000
    ITEMS_OFF = 0x25380          # item i at GC + ITEMS_OFF + i*0x60 (+0x19 = ability byte)

    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE)
        self.retval[IS_MAGIC_LEARN] = self._is_magic_learn

    # ---------------------------------------------------------- memory ----
    def w8(self, a, v): self.uc.mem_write(a, bytes([v & 0xFF]))
    def w16(self, a, v): self.uc.mem_write(a, struct.pack('<H', v & 0xFFFF))
    def r16(self, a, signed=True):
        return struct.unpack('<h' if signed else '<H', self.uc.mem_read(a, 2))[0]
    def r8s(self, a): return struct.unpack('<b', self.uc.mem_read(a, 1))[0]

    def member(self, idx): return self.GC + MEMBER_BASE + idx * MEMBER_SIZE

    def _is_magic_learn(self, args):
        # Stand-in for IsMagicLearn: "member bit set" (the model's default).
        m, spell = args[1], args[2] & 0xFFFFFFFF
        if spell >= 256:
            return 0
        return self.uc.mem_read(m + 0x5c + (spell >> 3), 1)[0] >> (spell & 7) & 1

    def clear(self):
        self.uc.mem_write(HEAP, b'\0' * 0x300000)
        self.w64(self.syms['g_myApplet'], self.APPCELL)
        self.w64(self.APPCELL, self.GC)
        self.calls = []

    def load_jobs(self, jobs):
        GC = self.GC
        self.w64(GC + 0x4ddd0, self.JOBS); self.w32(GC + 0x4ddc8, len(jobs))
        for n, j in enumerate(jobs):
            a = self.JOBS + n * 0x98
            self.w8(a + 0x10, j.side_mask)
            for off, v in zip((0x11, 0x14, 0x12, 0x15), j.gfx):
                self.w8(a + off, v)
            self.w32(a + 0x18, j.equip_type_mask)
            self.w8(a + 0x1c, j.equip_class)
            self.uc.mem_write(a + 0x1d, bytes(j.growth))
            self.w8(a + 0x24, j.base_slots)
            self.uc.mem_write(a + 0x25, bytes(j.innate))
            for k, e in enumerate(j.learn):
                self.w16(a + 0x2c + 2 * k, e.threshold)
                self.w8(a + 0x54 + k, e.kind)
                self.w16(a + 0x68 + 2 * k, e.ident)
            self.w8(a + 0x90, j.menu_order); self.w8(a + 0x91, j.flags)

    def load_abilities(self, defs):
        self.w64(self.GC + 0x34410, self.ABIL); self.w32(self.GC + 0x34408, len(defs))
        for n, d in enumerate(defs):
            a = self.ABIL + n * 0x30
            for off, v in ((0x10, d.cost), (0x11, d.stat_mask), (0x12, d.stat_flat),
                           (0x13, d.stat_pct), (0x14, d.category), (0x15, d.priority),
                           (0x16, d.command), (0x24, d.flags130), (0x25, d.mod1[0]),
                           (0x27, d.mod1[1]), (0x26, d.mod2[0]), (0x28, d.mod2[1]),
                           (0x29, d.sort_group), (0x2a, d.sort_flags)):
                self.w8(a + off, v)
            self.w16(a + 0x18, d.rank); self.w32(a + 0x1c, d.equip_types)
            self.w16(a + 0x20, d.flags124); self.w16(a + 0x22, d.flags12c)

    def load_commands(self, cmds):
        self.w64(self.GC + 0x343e8, self.CMDS); self.w32(self.GC + 0x343e4, len(cmds))
        for n, c in enumerate(cmds):
            a = self.CMDS + n * 0x30
            self.w32(a + 0x20, c.category_mask)
            self.w16(a + 0x18, c.status_block); self.w16(a + 0x1a, c.weapon_types)
            self.w8(a + 0x16, c.b16); self.w8(a + 0x2a, c.side_mask)
            self.w8(a + 0x2b, c.menu_sort); self.w8(a + 0x2c, c.menu_flags)

    def load_magic(self, cats_levels):
        self.w64(self.GC + 0x343c0, self.MAGIC); self.w32(self.GC + 0x343e0, len(cats_levels))
        for n, (cat, lvl) in enumerate(cats_levels):
            self.w8(self.MAGIC + n * 0x58 + 0x10, cat); self.w8(self.MAGIC + n * 0x58 + 0x11, lvl)

    def load_level_table(self, rows):
        """rows: [(hp, mp, stat, exp_threshold)] — row 0 threshold is ignored by the scan."""
        buf = bytearray(struct.pack('>H', len(rows)))
        for hp, mp, st, ex in rows:
            buf += struct.pack('>hhBi', hp, mp, st, ex)
        buf += b'\x7f\xff\xff\xff' * 4
        self.uc.mem_write(self.LVL, bytes(buf))
        self.w64(self.GC + 0x213f8, self.LVL)

    def put_member(self, idx, m: P.MemberProgress, *, exp=0, bonus=None):
        a = self.member(idx)
        self.w8(a + 0x30, idx); self.w8(a + 0x32, m.side_mask); self.w8(a + 0x34, m.job)
        self.w32(a + 0x38, exp)
        for off, v in (bonus or {}).items():
            self.w16(a + off, v)
        mask = bytearray(32)
        for s in m.magic:
            mask[s >> 3] |= 1 << (s & 7)
        self.uc.mem_write(a + 0x5c, bytes(mask))
        mask = bytearray(16)
        for s in m.abilities:
            mask[s >> 3] |= 1 << (s & 7)
        self.uc.mem_write(a + 0x9c, bytes(mask))
        self.w8(a + 0xbc, 1 if m.job_system else 0); self.w32(a + 0xc0, m.jp)
        for k in range(20):
            self.w8(a + 0xc4 + k, m.job_levels[k]); self.w8(a + 0xd8 + k, m.job_caps[k])
            self.w16(a + 0xec + 2 * k, m.job_ap[k])

    def get_member(self, idx) -> P.MemberProgress:
        a = self.member(idx)
        mm = self.uc.mem_read(a + 0x5c, 32); am = self.uc.mem_read(a + 0x9c, 16)
        return P.MemberProgress(
            job=self.r8(a + 0x34),
            job_levels=[self.r8s(a + 0xc4 + k) for k in range(20)],
            job_caps=[self.r8s(a + 0xd8 + k) for k in range(20)],
            job_ap=[self.r16(a + 0xec + 2 * k) for k in range(20)],
            jp=self.r32(a + 0xc0), side_mask=self.r8(a + 0x32),
            magic={i for i in range(256) if mm[i >> 3] >> (i & 7) & 1},
            abilities={i for i in range(128) if am[i >> 3] >> (i & 7) & 1},
            job_system=bool(self.r8(a + 0xbc) & 1))

    def set_shared(self, abilities, side=0):
        self.w32(self.GC + 0x21730, side)
        mask = bytearray(16)
        for s in abilities:
            mask[s >> 3] |= 1 << (s & 7)
        self.uc.mem_write(self.GC + 0x214f4 + side * 0x10, bytes(mask))

    def set_party(self, slots, side=0):
        self.w32(self.GC + 0x21424, side)
        for s in range(8):
            self.w32(self.GC + 0x21428 + side * 0x20 + s * 4, slots[s] if s < len(slots) else -1)

    # ------------------------------------------------------------ call ----
    def call(self, name, *args, max_ins=2_000_000):
        """Run SYM[name] with this=GameClass (ArmHarness.call does the rest)."""
        return super().call(self.syms[SYM[name]], self.GC, *args, max_ins=max_ins)

    def trace_names(self):
        short = {'_ZN9GameClass21InitMemberAbilitySlotER13MEMBER_STATUSb': 'init_slots',
                 '_ZN9GameClass12SetJobStatusER13MEMBER_STATUSb': 'job_status',
                 '_ZN9GameClass20SetMemberEquipStatusER13MEMBER_STATUS': 'equip_status'}
        return [short[n] for n, _ in self.calls if n in short]


# ---------------------------------------------------------------- synth ----

def synth_job(rng, jid, dense=False):
    learn = []
    for k in range(20):
        kind = rng.choice((0, 0, 1, 1, 2, 2, 3) + ((4,) if not dense else ()))
        if kind == 1:
            ident = rng.choice((rng.randrange(1, 24), rng.randrange(1, 24), rng.randrange(128, 140)))
        elif kind == 2:
            ident = rng.choice((rng.randrange(0, 40), rng.randrange(256, 300)))
        elif kind == 3:
            ident = rng.choice((1, 1, 1, 2))
        else:
            ident = rng.randrange(0, 5)
        thr = rng.choice((rng.randrange(1, 120), rng.randrange(1, 120), 0, -3)) if not dense else rng.randrange(1, 60)
        learn.append(P.LearnEntry(thr, kind, ident))
    return P.JobRecord(id=jid, name='', side_mask=rng.choice((1, 2, 3, 0)),
                       gfx=(0, 0, 0, 0), equip_type_mask=rng.getrandbits(32),
                       growth=tuple(rng.randrange(30, 160) for _ in range(7)), equip_class=jid,
                       base_slots=rng.randrange(0, 5),
                       innate=tuple(rng.choice((0, rng.randrange(1, 24))) for _ in range(6)),
                       learn=tuple(learn), menu_order=rng.randrange(0, 30),
                       flags=rng.choice((0, 1, 2, 3, 3, 3)))


def synth_abilities(rng, n=24, cmds=8):
    out = [P.AbilityDef(0, '', 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, (0, 0), (0, 0), 0, 0)]
    for i in range(1, n):
        out.append(P.AbilityDef(
            id=i, name='', cost=rng.randrange(0, 3), stat_mask=0, stat_flat=0, stat_pct=0,
            category=rng.choice((0, 0, 1, 2, 3)), priority=rng.randrange(0, 5),
            command=rng.choice((0, 0, rng.randrange(1, cmds))), rank=rng.choice((0, 1, 3, 7, 15, -1)),
            equip_types=0, flags124=0, flags12c=0, flags130=rng.choice((0, 0, 1, 4, 8, 5)),
            mod1=(0, 0), mod2=(0, 0), sort_group=0, sort_flags=0))
    return out


def synth_commands(rng, n=8):
    return [P.CommandDef(i, '', 0, 0, 0, 0, 0, 0, 0, 0, rng.getrandbits(20) if i else 0,
                         0, 0, 0, 0, 0, 0) for i in range(n)]


def synth_member(rng, jobs, dense=False):
    m = P.MemberProgress(job=rng.randrange(len(jobs)) if len(jobs) <= 20 else rng.randrange(20))
    for k in range(20):
        m.job_levels[k] = rng.choice((0, rng.randrange(0, 21), 19, 20))
        m.job_caps[k] = rng.choice((rng.randrange(0, 21), 20, 3))
        m.job_ap[k] = rng.randrange(0, 200)
    if dense:
        m.job_levels[m.job] = rng.randrange(0, 20)
        m.job_caps[m.job] = rng.randrange(m.job_levels[m.job], 21)
    m.abilities = {i for i in range(1, 24) if rng.random() < 0.2}
    m.magic = {i for i in range(0, 40) if rng.random() < 0.2}
    m.side_mask = rng.choice((1, 2, 3))
    m.jp = rng.randrange(0, 5)
    return m


# ----------------------------------------------------------------- suites ----

def case_add_ap(o, rng, jobs=None, mode='synth'):
    jobs = jobs or [synth_job(rng, i, dense=rng.random() < 0.6) for i in range(3)]
    m = synth_member(rng, jobs, dense=rng.random() < 0.7)
    shared = {i for i in range(1, 24) if rng.random() < 0.1}
    ap = rng.choice((rng.randrange(0, 60), rng.randrange(0, 999), 999))
    o.clear(); o.load_jobs(jobs); o.set_shared(shared); o.set_party([3])
    o.put_member(3, m)
    before = _member_json(m)
    ret = o.call('AddAp', 0, ap) & 1
    after = o.get_member(3)
    cnt = o.r32(o.GC + 0x17654, signed=True)
    learned = [(o.r16(o.GC + 0x1806c + 2 * i), o.r32(o.GC + 0x1766c + 4 * i, signed=True))
               for i in range(max(0, cnt))]
    return {'fn': 'AddAp', 'jobs': [_job_json(j) for j in jobs] if mode == 'synth' else None,
            'member': before, 'shared': sorted(shared), 'ap': ap,
            'ret': ret, 'after': _member_json(after), 'learned': learned,
            'trace': o.trace_names()}


def check_add_ap(case, jobs=None):
    jobs = jobs or [_job_from(j) for j in case['jobs']]
    m = _member_from(case['member'])
    res = P.add_ap(jobs, m, case['ap'], shared_abilities=case['shared'])
    got = {'ret': int(res.levelled), 'after': _member_json(m),
           'learned': [list(x) for x in res.learned], 'trace': res.trace}
    exp = {'ret': case['ret'], 'after': case['after'],
           'learned': [list(x) for x in case['learned']], 'trace': case['trace']}
    return got == exp, got, exp


def case_enable(o, rng):
    jobs = [synth_job(rng, i, dense=rng.random() < 0.5) for i in range(4)]
    m = synth_member(rng, jobs, dense=rng.random() < 0.6)
    o.clear(); o.load_jobs(jobs); o.put_member(0, m)
    return {'fn': 'IsMemberAddApEnable', 'jobs': [_job_json(j) for j in jobs],
            'member': _member_json(m), 'ret': o.call('IsMemberAddApEnable', o.member(0)) & 1}


def case_job_status(o, rng, full=False):
    jobs = [synth_job(rng, i, dense=True) for i in range(4)]
    m = synth_member(rng, jobs)
    if rng.random() < 0.3:
        m.job = 1; m.job_levels[1] = rng.choice((19, 20))
    rows = [(rng.randrange(-5, 3000), rng.randrange(-5, 900), rng.randrange(0, 255), 0)]
    ex = 0
    for _ in range(98):
        ex += rng.randrange(1, 500)
        rows.append((rng.randrange(-5, 3000), rng.randrange(-5, 900), rng.randrange(0, 255), ex))
    exp_pts = rng.randrange(0, ex + 50)
    bonus = {off: rng.randrange(-20, 60) for off in (0x3c, 0x3e, 0x40, 0x42, 0x44, 0x46, 0x48, 0x4a, 0x4c)}
    o.clear(); o.load_jobs(jobs); o.load_level_table(rows); o.put_member(0, m, exp=exp_pts, bonus=bonus)
    o.call('SetJobStatus', o.member(0), 0)
    a = o.member(0)
    return {'fn': 'SetJobStatus', 'jobs': [_job_json(j) for j in jobs], 'member': _member_json(m),
            'rows': rows, 'exp': exp_pts, 'bonus': {hex(k): v for k, v in bonus.items()},
            'level_index': o.r8(a + 0x114), 'capacity': o.r16(a + 0x302),
            'final': [o.r32(a + 0x1d4 + 4 * i, signed=True) for i in range(7)],
            'plain': [o.r32(a + 0x1b8 + 4 * i, signed=True) for i in range(7)],
            'trace': o.trace_names()}


def _rand_thresholds(rng):
    t = [rng.choice((0, rng.randrange(-5, 5)))]
    ex = 0
    for _ in range(98):
        ex += rng.choice((rng.randrange(1, 500), rng.randrange(1, 500), 0, rng.randrange(-50, 5)))
        t.append(ex)
    if rng.random() < 0.2:
        t[98] = rng.choice((0x7fffffff, 9999999, -1, t[97] - 1))
    return t


def _exp_case(o, rng, fn):
    rows = [(0, 0, 0, t) for t in _rand_thresholds(rng)]
    side = rng.choice((0, 0, 1))
    party = [rng.choice((-1, rng.randrange(0, 0x18), rng.randrange(0, 0x18), rng.randrange(0x18, 0x1e)))
             for _ in range(17)]
    top = max(rows[98][3], 1)
    members = {}
    o.clear(); o.load_level_table(rows)
    o.w32(o.GC + 0x17654, rng.randrange(0, 5))
    o.w32(o.GC + 0x21424, side)
    for i, v in enumerate(party):
        o.w32(o.GC + 0x21428 + 4 * i, v)
    for idx in {v for v in party if v >= 0}:
        exp = rng.choice((0, rng.randrange(0, top + 1), top, rng.randrange(-5, 0), 0x7fffff00))
        lvl = rng.choice((0, rng.randrange(0, 99), 98, 255, rng.randrange(0, 256)))
        members[idx] = (exp, lvl)
        a = o.member(idx)
        o.w32(a + 0x38, exp)
        o.w8(a + 0x114, lvl)
    slot = rng.choice((0, 1, 2, 3, 4, rng.randrange(0, 8), 8, rng.choice((9, -1))))
    gained = rng.choice((0, 1, rng.randrange(1, 5000), rng.randrange(-100, 0), 0x7fffffff))
    case = {'fn': fn, 'thresholds': [r[3] for r in rows], 'side': side, 'party': party,
            'members': {str(k): list(v) for k, v in members.items()}, 'slot': slot}
    if fn == 'AddExp':
        o.call('AddExp', slot, gained)
        case['gained'] = gained
        case['exp_after'] = {str(k): o.r32(o.member(k) + 0x38, signed=True) for k in members}
    else:
        r = o.call('LevelUp', slot) & 0xFFFFFFFF
        case['ret'] = r & 1
        case['learned_count'] = o.r32(o.GC + 0x17654, signed=True)
        case['trace'] = o.trace_names()
    return case


def check_exp_case(c):
    t, party, side, slot = c['thresholds'], c['party'], c['side'], c['slot']
    mem = {int(k): v for k, v in c['members'].items()}
    if c['fn'] == 'AddExp':
        got = {int(k): v[0] for k, v in mem.items()}
        if 0 <= slot < 9:
            idx = P.party_member_index(party, side, slot)
            if idx != -1:
                got[idx] = P.add_exp(t, got[idx], c['gained'])
        exp = {int(k): v for k, v in c['exp_after'].items()}
        return got == exp, got, exp
    up = P.level_up(t, party, side, slot, lambda i: mem[i][0], lambda i: mem[i][1])
    got = {'ret': int(up), 'learned_count': 0, 'trace': ['job_status'] if up else []}
    exp = {k: c[k] for k in got}
    return got == exp, got, exp


def level_index(rows, exp_pts):
    """SetJobStatus's scan: L = number of rows k+1 (k < 98) whose threshold <= exp."""
    L = 0
    while L < 0x62:
        nxt = rows[L + 1][3] if L + 1 < len(rows) else 0x7FFFFFFF
        if exp_pts < nxt:
            break
        L += 1
    return L


def check_job_status(case):
    jobs = [_job_from(j) for j in case['jobs']]
    m = _member_from(case['member'])
    rows = case['rows']
    L = level_index(rows, case['exp'])
    J = jobs[m.job]
    jl = m.job_levels[m.job] if J.ap_enabled else 0
    b = {int(k, 16): v for k, v in case['bonus'].items()}
    final, plain = P.job_status_values(
        rows[L][0], rows[L][1], rows[L][2], J.growth, jl, bonus_hp=b[0x3c] + b[0x40],
        bonus_mp=b[0x3e] + b[0x42], bonus_stats=[b[o] for o in (0x44, 0x46, 0x48, 0x4a, 0x4c)])
    got = {'level_index': L, 'capacity': P.slot_capacity(J, m), 'final': list(final),
           'plain': list(plain), 'trace': ['equip_status']}
    exp = {k: case[k] for k in ('level_index', 'capacity', 'final', 'plain', 'trace')}
    return got == exp, got, exp


def case_init_slots(o, rng, defs=None, jobs=None):
    defs = defs or synth_abilities(rng)
    jobs = jobs or [synth_job(rng, i) for i in range(3)]
    m = synth_member(rng, jobs)
    m.abilities = {i for i in range(1, min(len(defs), 128)) if rng.random() < 0.3}
    shared = {i for i in range(1, min(len(defs), 128)) if rng.random() < 0.1}
    o.clear(); o.load_jobs(jobs); o.load_abilities(defs); o.set_shared(shared); o.put_member(0, m)
    o.call('InitMemberAbilitySlot', o.member(0), 0)
    a = o.member(0)
    n = o.r16(a + 0x2f4)
    return {'fn': 'InitMemberAbilitySlot', 'member': _member_json(m), 'shared': sorted(shared),
            'innate': [o.r16(a + 0x2f6 + 2 * i) for i in range(max(0, n))],
            '_defs': defs, '_jobs': jobs}


def case_select(o, rng, defs=None):
    defs = defs or synth_abilities(rng)
    learned = {i for i in range(1, min(len(defs), 128)) if rng.random() < 0.4}
    cmd_only = rng.random() < 0.3
    m = P.MemberProgress(abilities=learned)
    o.clear(); o.load_abilities(defs); o.set_shared(set()); o.put_member(0, m)
    n = o.call('CreateMemberSelectAbilityList', o.member(0), int(cmd_only)) & 0xFFFFFFFF
    return {'fn': 'CreateMemberSelectAbilityList', 'learned': sorted(learned), 'commands_only': cmd_only,
            'list': [o.r32(o.GC + 0x2152c + 4 * i, signed=True) for i in range(n)], '_defs': defs}


def case_passives(o, rng, defs=None, cmds=None, jobs=None, magic=None):
    defs = defs or synth_abilities(rng)
    cmds = cmds or synth_commands(rng)
    jobs = jobs or [synth_job(rng, i) for i in range(3)]
    magic = magic or [(rng.randrange(0, 20), rng.randrange(0, 9)) for _ in range(64)]
    m = synth_member(rng, jobs)
    m.abilities = {i for i in range(1, min(len(defs), 128)) if rng.random() < 0.3}
    known = {s for s in range(len(magic)) if s < 256 and rng.random() < 0.3}
    cap = rng.randrange(0, 7)
    slots = [rng.choice((0, rng.randrange(1, len(defs)), -1)) for _ in range(6)]
    items = [rng.choice((0, 0, rng.randrange(1, 6))) for _ in range(5)]
    item_ab = {i: rng.randrange(0, len(defs)) for i in range(1, 6)}
    innate = [rng.randrange(1, len(defs)) for _ in range(rng.randrange(0, 4))]
    o.clear(); o.load_abilities(defs); o.load_commands(cmds); o.load_magic(magic)
    m.magic = set(known)
    o.set_shared(set()); o.put_member(0, m)
    a = o.member(0)
    o.w16(a + 0x2f4, len(innate))
    for i, v in enumerate(innate):
        o.w16(a + 0x2f6 + 2 * i, v)
    o.w16(a + 0x302, cap)
    for i, v in enumerate(slots):
        o.w16(a + 0x304 + 2 * i, v)
    for i, it in enumerate(items):
        o.w16(a + 0x4e + 2 * i, it)
    for it, ab in item_ab.items():
        o.w8(o.GC + JobOracle.ITEMS_OFF + it * 0x60 + 0x19, ab)
    o.call('SetMemberPassiveAbility', a)
    n = o.r16(a + 0x310)
    sel = [o.r16(a + 0x312 + 2 * i) for i in range(n)]
    levels = [o.r16(a + 0x28c + 2 * i, signed=False) for i in range(20)]
    o.call('SetMemberCommandAbility', a)
    nc = o.r16(a + 0x412)
    commands = [o.r16(a + 0x414 + 2 * i) for i in range(nc)]
    o.call('SetMemberMgcLearnParam', a)
    usable = bytes(o.uc.mem_read(a + 0x2b4, 32))
    castable = [s for s in range(256) if usable[s >> 3] >> (s & 7) & 1]
    return {'fn': 'Passives', 'learned': sorted(m.abilities), 'known_magic': sorted(known),
            'magic': magic, 'innate': innate, 'capacity': cap, 'slots': slots,
            'item_abilities': [item_ab[i] for i in items if i], 'selected': sel,
            'levels': levels, 'commands': commands, 'castable': castable,
            '_defs': defs, '_cmds': cmds}


def check_passives(case, defs, cmds):
    cats = {case['magic'][s][0] for s in case['known_magic']}
    st = P.collect_passives(None, defs, cmds, case['learned'], case['slots'], case['capacity'],
                            case['item_abilities'], cats, innate=case['innate'])
    got = {'selected': st.selected, 'levels': st.command_levels,
           'commands': P.battle_commands(st, defs),
           'castable': P.castable_spells(case['magic'], case['known_magic'], st.command_levels)}
    exp = {k: case[k] for k in got}
    return got == exp, got, exp


def check_init_slots(case, defs, jobs):
    m = _member_from(case['member'])
    got = P.innate_abilities(jobs[m.job], defs, set(case['shared']) | m.abilities)
    return got == case['innate'], got, case['innate']


def check_select(case, defs):
    got = P.selectable_abilities(defs, case['learned'], case['commands_only'])
    return got == case['list'], got, case['list']


def case_learnlv(o, rng):
    defs = synth_abilities(rng)
    jobs = [synth_job(rng, 0)]
    jobs = [P.JobRecord(**{**jobs[0].__dict__, 'learn': tuple(
        P.LearnEntry(e.threshold, e.kind, e.ident % len(defs)) for e in jobs[0].learn)})]
    aid, cat = rng.randrange(0, len(defs)), rng.randrange(0, 4)
    o.clear(); o.load_jobs(jobs); o.load_abilities(defs)
    r = o.call('LearnLv', 0, aid, cat) & 0xFFFFFFFF
    r = r - (1 << 32) if r & 0x80000000 else r
    return {'fn': 'LearnLv', 'job': _job_json(jobs[0]), 'ability': aid, 'category': cat,
            'ret': r, '_defs': defs}


def case_all_master(o, rng):
    jobs = [synth_job(rng, i) for i in range(20)]
    m = synth_member(rng, jobs)
    if rng.random() < 0.5:
        m.job_levels = [20 if rng.random() < 0.9 else rng.randrange(0, 21) for _ in range(20)]
    m.job_system = rng.random() < 0.9
    o.clear(); o.load_jobs(jobs); o.put_member(0, m)
    return {'fn': 'IsJobAllMaster', 'jobs': [_job_json(j) for j in jobs], 'member': _member_json(m),
            'ret': o.call('IsJobAllMaster', o.member(0)) & 1}


# ------------------------------------------------------------ (de)serialise ----

def _job_json(j):
    return [j.side_mask, j.equip_type_mask, list(j.growth), j.equip_class, j.base_slots,
            list(j.innate), [[e.threshold, e.kind, e.ident] for e in j.learn], j.menu_order, j.flags]


def _job_from(v, jid=0):
    side, eq, growth, ecls, slots, innate, learn, order, flags = v
    return P.JobRecord(jid, '', side, (0, 0, 0, 0), eq, tuple(growth), ecls, slots, tuple(innate),
                       tuple(P.LearnEntry(*e) for e in learn), order, flags)


def _member_json(m):
    return {'job': m.job, 'lv': list(m.job_levels), 'cap': list(m.job_caps), 'ap': list(m.job_ap),
            'jp': m.jp, 'ab': sorted(m.abilities), 'mg': sorted(m.magic), 'side': m.side_mask,
            'sys': int(m.job_system)}


def _member_from(d):
    return P.MemberProgress(job=d['job'], job_levels=list(d['lv']), job_caps=list(d['cap']),
                            job_ap=list(d['ap']), jp=d['jp'], abilities=set(d['ab']),
                            magic=set(d['mg']), side_mask=d['side'], job_system=bool(d['sys']))


def _defs_json(defs):
    return [[d.cost, d.category, d.priority, d.command, d.rank, d.flags130] for d in defs]


def defs_from(v):
    return [P.AbilityDef(i, '', c, 0, 0, 0, cat, pr, cmd, rk, 0, 0, 0, f, (0, 0), (0, 0), 0, 0)
            for i, (c, cat, pr, cmd, rk, f) in enumerate(v)]


def cmds_from(v):
    return [P.CommandDef(i, '', 0, 0, 0, 0, 0, 0, 0, 0, mask, 0, 0, 0, 0, 0, 0)
            for i, mask in enumerate(v)]


def check_case(c):
    """Re-run one exported vector through the reference model."""
    fn = c['fn']
    if fn == 'AddAp':
        return check_add_ap(c)[0]
    if fn == 'IsMemberAddApEnable':
        jobs = [_job_from(j, i) for i, j in enumerate(c['jobs'])]
        m = _member_from(c['member'])
        return int(P.is_member_add_ap_enable(jobs[m.job], m)) == c['ret']
    if fn == 'SetJobStatus':
        return check_job_status(c)[0]
    if fn in ('AddExp', 'LevelUp'):
        return check_exp_case(c)[0]
    if fn == 'IsJobAllMaster':
        jobs = [_job_from(j, i) for i, j in enumerate(c['jobs'])]
        return int(P.is_job_all_master(jobs, _member_from(c['member']))) == c['ret']
    if fn == 'LearnLv':
        return P.learn_level_for(_job_from(c['job']), defs_from(c['defs']), c['ability'],
                                 c['category']) == c['ret']
    if fn == 'InitMemberAbilitySlot':
        jobs = [_job_from(j, i) for i, j in enumerate(c['jobs'])]
        return check_init_slots(c, defs_from(c['defs']), jobs)[0]
    if fn == 'CreateMemberSelectAbilityList':
        return check_select(c, defs_from(c['defs']))[0]
    if fn == 'Passives':
        return check_passives(c, defs_from(c['defs']), cmds_from(c['cmds']))[0]
    raise ValueError(fn)


def _finish(case):
    """Replace in-memory table objects by JSON-able forms."""
    if '_defs' in case:
        case['defs'] = _defs_json(case.pop('_defs'))
    if '_cmds' in case:
        case['cmds'] = [c.category_mask for c in case.pop('_cmds')]
    if '_jobs' in case:
        case['jobs'] = [_job_json(j) for j in case.pop('_jobs')]
    return case


def generate(o, n, seed):
    rng = random.Random(seed)
    plan = [('AddAp', lambda: case_add_ap(o, rng), 6),
            ('IsMemberAddApEnable', lambda: case_enable(o, rng), 2),
            ('SetJobStatus', lambda: case_job_status(o, rng), 2),
            ('AddExp', lambda: _exp_case(o, rng, 'AddExp'), 1),
            ('LevelUp', lambda: _exp_case(o, rng, 'LevelUp'), 1),
            ('InitMemberAbilitySlot', lambda: case_init_slots(o, rng), 1),
            ('CreateMemberSelectAbilityList', lambda: case_select(o, rng), 1),
            ('Passives', lambda: case_passives(o, rng), 2),
            ('LearnLv', lambda: case_learnlv(o, rng), 1),
            ('IsJobAllMaster', lambda: case_all_master(o, rng), 1)]
    total_w = sum(w for _, _, w in plan)
    out = []
    for name, fn, w in plan:
        for _ in range(max(1, n * w // total_w)):
            out.append(_finish(fn()))
    return out


def diff(o, n=400, seed=1):
    cases = generate(o, n, seed)
    fails = [c for c in cases if not check_case(c)]
    by = {}
    for c in cases:
        by.setdefault(c['fn'], [0, 0])[0] += 1
    for c in fails:
        by[c['fn']][1] += 1
    return cases, fails, by


def retail(o, boot, n=200, seed=7):
    """Differential over the real tables (nothing is written to disk)."""
    rng = random.Random(seed)
    jobs = P.parse_job_records(boot)[:20]
    defs = P.parse_ability_defs(boot)
    cmds = P.parse_command_defs(boot)
    from ffd.abilities.parser import parse_magic_android
    magic = [(r['body'][0], r['body'][1]) for r in parse_magic_android(boot)]
    stats = {}

    def tally(name, ok):
        s = stats.setdefault(name, [0, 0]); s[0] += 1; s[1] += (not ok)

    for _ in range(n):
        c = case_add_ap(o, rng, jobs=jobs, mode='retail')
        tally('AddAp(retail jobs)', check_add_ap(c, jobs)[0])
        c = case_init_slots(o, rng, defs=defs, jobs=jobs)
        tally('InitMemberAbilitySlot(retail)', check_init_slots(c, defs, jobs)[0])
        c = case_select(o, rng, defs=defs)
        tally('CreateMemberSelectAbilityList(retail)', check_select(c, defs)[0])
        c = case_passives(o, rng, defs=defs, cmds=cmds, jobs=jobs, magic=magic)
        tally('Passives+Commands+Castable(retail)', check_passives(c, defs, cmds)[0])
    # every job walked from level 0 to its cap with a stream of AP awards
    for J in jobs:
        if not J.ap_enabled:
            continue
        for trial in range(10):
            m = P.MemberProgress(job=J.id, job_caps=[20] * 20)
            mm = P.MemberProgress(job=J.id, job_caps=[20] * 20)
            o.clear(); o.load_jobs(jobs); o.set_shared(set()); o.set_party([2]); o.put_member(2, m)
            ok = True
            while m.job_levels[J.id] < 20:
                ap = rng.randrange(1, 120)
                r1 = o.call('AddAp', 0, ap) & 1
                r2 = P.add_ap(jobs, mm, ap).levelled
                m = o.get_member(2)
                if int(r2) != r1 or _member_json(m) != _member_json(mm):
                    ok = False
                    break
            tally('AddAp level 0→20 walk', ok)
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=DEFAULT_SO)
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff'); d.add_argument('--cases', type=int, default=800)
    d.add_argument('--seed', type=int, default=1)
    r = sub.add_parser('retail'); r.add_argument('--boot', required=True)
    r.add_argument('--cases', type=int, default=200)
    e = sub.add_parser('export-vectors'); e.add_argument('out')
    e.add_argument('--cases', type=int, default=1200); e.add_argument('--seed', type=int, default=20260921)
    a = ap.parse_args(argv)
    o = JobOracle(a.so)
    if a.cmd == 'diff':
        _, fails, by = diff(o, a.cases, a.seed)
        for k, (t, f) in by.items():
            print(f'{k:32s} {t - f:5d}/{t:<5d}')
        for c in fails[:5]:
            print('FAIL', json.dumps(c)[:600])
        return 1 if fails else 0
    if a.cmd == 'retail':
        with open(a.boot, 'rb') as fh:
            stats = retail(o, fh.read(), a.cases)
        bad = 0
        for k, (t, f) in stats.items():
            print(f'{k:40s} {t - f:5d}/{t:<5d}')
            bad += f
        return 1 if bad else 0
    cases, fails, by = diff(o, a.cases, a.seed)
    if fails:
        print(f'{len(fails)} disagreements — not exporting'); return 1
    with open(a.out, 'w') as fh:
        json.dump({'schema': 'fforacle.jobs.progression/1',
                   'source': 'tools/job_oracle.py (ARM64 libjniproxy.so, synthetic tables)',
                   'seed': a.seed, 'cases': cases}, fh, separators=(',', ':'))
    print(f'wrote {len(cases)} vectors to {a.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
