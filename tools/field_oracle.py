#!/usr/bin/env python3
"""field_oracle.py — field-side gameplay routines of the ORIGINAL FFD engine under emulation.

Families (each run natively in the user's own ``libjniproxy.so`` under Unicorn, diffed against
``ffd/field/hazards.py``):

* ``poison`` — ``FieldClass::IsDamagedPoison`` then (if it says so) ``FieldClass::DamagedPoison``;
* ``floor``  — ``FieldClass::IsDamagedFloor`` then ``FieldClass::DamagedFloor``
  (``IsCharaFlags`` / ``GetFloorAttributeOfChara`` / ``IsAttributeEffect`` stubbed as inputs);
* ``sethp``  — ``FieldClass::SetMemberHp(member, value, absolute)``.

``GameClass::GetPartyMemberData(slot)`` is stubbed to return synthetic MEMBER_STATUS records
(or NULL); ``MATH_MAX`` / ``MATH_MIN`` run natively; the sound calls are recorded.  The table
``field_constant.dat`` is synthetic (random bytes), installed at GameClass+0x44c90 /
FieldClass+0xfbc0.  No game data.

    python tools/field_oracle.py diff [--n N] [--seed S] [--family F]
    python tools/field_oracle.py export-vectors        # tests/fixtures/field_hazard_vectors.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from arm_harness import ArmHarness, DEFAULT_SO  # noqa: E402
from ffd.field import hazards as HZ  # noqa: E402

SCHEMA = 'fforacle.field.hazards/1'
FAMILIES = ('poison', 'floor', 'sethp')
NATIVE = ('_ZN10FieldClass15IsDamagedPoisonEv', '_ZN10FieldClass13DamagedPoisonEv',
          '_ZN10FieldClass14IsDamagedFloorEv', '_ZN10FieldClass12DamagedFloorEv',
          '_ZN10FieldClass11SetMemberHpEP13MEMBER_STATUSib', '_Z8MATH_MAXii', '_Z8MATH_MINii')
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


def replay(vec):
    got = model(vec['state'])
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
    fams = (args.family,) if args.family else FAMILIES
    r = random.Random(args.seed)
    stats, shown, vecs = {}, 0, []
    for i in range(args.n):
        fam = fams[i % len(fams)]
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
            json.dump({'schema': SCHEMA,
                       'about': 'Synthetic field states run through the ORIGINAL FFD Android field-hazard '
                                'routines (libjniproxy.so arm64 under Unicorn); no game data.',
                       'so_sha256': _sha256(args.so), 'seed': args.seed, 'vectors': vecs},
                      fh, separators=(',', ':'))
        print(f'wrote {len(vecs)} vectors to {args.out}')
    return 0 if good == args.n else 1


if __name__ == '__main__':
    sys.exit(main())
