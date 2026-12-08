#!/usr/bin/env python3
"""layout_oracle.py — ARM check of the ``unread`` claims in ``ffd/events/layouts.py``.

Runs the original ``FieldClass::MoveScript`` from the user's own ``libjniproxy.so``
under Unicorn (``arm_harness.py``) on random synthetic packets of every layout
variant that names an ``unread`` byte or bit field, and checks two things:

* **load trace** — a whole unread byte is never loaded from the packet buffer
  (``MoveScript`` and the routines it runs natively: ``GetBuffTo*``,
  ``ReadScriptVariableParams*``, ``ScriptIf``, ``ScriptShop``, ``ScriptShake``...);
* **mutation** — re-running the same state with the unread byte or bits changed
  leaves the FieldClass and GameClass images, the script frame, the image's own
  data and every stubbed call (name and x0..x7) identical.

A control mutation of a read field must change something in at least one case,
so a harness that observes nothing cannot pass. A case where the packet pointer
reaches a stubbed routine is reported as inconclusive (the stub cannot read).

Nothing from the binary is stored: the packets and states are synthetic and the
report holds counts. Usage::

    python tools/layout_oracle.py --so path/to/libjniproxy.so [--n 60] [--op 0x66,0x2f] [--json out.json]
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
from ffd.events.layouts import LAYOUTS, layout_for  # noqa: E402

SCHEMA = 'fforacle.layout-unread/1'
MOVE_SCRIPT = '_ZN10FieldClass10MoveScriptEPcPi'
NATIVE = ('GetBuffTo', 'MATH_', 'ReadScriptVariableParams', 'GetCharaOfEventID', 'ScriptIf',
          'CheckCondition', 'GetReference', 'GetVariable', 'SetVariable', 'IsFlagEnabled',
          '_ZN10FieldClass7SetFlag', 'SetReferenceFlag', 'SetReferenceVariable', 'CalculateVariable',
          'ScriptShop', 'ScriptShake', 'ScriptEncount', 'ScriptSentence', 'SetEncountEffect', 'IndexToOffset', 'IndexToBit')
BANK2, CHARA_TABLE, CHARA_STRIDE = 0xe9ac, 0xc68, 200
GC_SIZE, FC_SIZE = 0x50000, 0x10000
MAX_INS = 3_000_000


_BUILTIN = set('vwbcahstijlmxynofdegz')


def _arity(name: str) -> int:
    """Integer/pointer register arguments of a mangled function (``this`` counts).

    A small Itanium demangler for parameter lists: builtin types, pointers,
    references, qualifiers, nested and substituted names. Floats travel in s
    registers and are not counted. Unknown manglings fall back to 8.
    """
    if not name.startswith('_Z'):
        return 8
    s, i, method = name, 2, False
    def source_name(i):
        if not s[i].isdigit():
            raise ValueError(s[i])
        n = 0
        while s[i].isdigit():
            n, i = n * 10 + int(s[i]), i + 1
        return i + n
    try:
        if s[i] == 'N':                      # nested: a method or a namespaced function
            i += 1
            while s[i] in 'KVr':
                i += 1
            parts = 0
            while s[i] != 'E':
                i = source_name(i)
                parts += 1
            i += 1
            method = parts > 1               # Class::method (FFD has no namespaces)
        else:
            i = source_name(i)
        count = int(method)

        def one_type(i):
            while s[i] in 'PRKV':
                i += 1
            if s[i] in _BUILTIN:
                return i + 1, s[i] not in 'fde'
            if s[i] == 'S':                  # substitution S_ / S<seq>_
                return s.index('_', i) + 1, True
            if s[i] == 'N':
                return s.index('E', i) + 1, True
            if s[i].isdigit():
                return source_name(i), True
            raise ValueError(s[i])
        if s[i] == 'v' and i + 1 == len(s):
            return count
        while i < len(s):
            start = i
            i, integer = one_type(i)
            # pointers / references are integers whatever they point to
            count += 1 if (integer or s[start] in 'PR') else 0
        return min(count, 8)
    except (IndexError, ValueError):
        return 8


class _StubReturns(dict):
    """Stub return values: 0 or 1 per routine, fixed for one state, so both runs of a
    pair see the same answers while different states reach both sides of a test."""
    def __init__(self, seed):
        super().__init__()
        self.seed = seed

    def get(self, name, default=0):
        if name in self:
            return self[name]
        return int(hashlib.sha256(f'{self.seed}:{name}'.encode()).digest()[0] & 1)


class LayoutOracle(ArmHarness):
    def __init__(self, so_path):
        super().__init__(so_path, native=NATIVE, null_guard=True)
        self.arg_count = 8
        # Restore and compare the writable segments (and the null page) between runs:
        # a routine may write globals or, through a NULL pointer, the first page.
        from elftools.elf.elffile import ELFFile
        with open(so_path, 'rb') as fh:
            self.writable = [(0, 0x10000)] + [
                (g['p_vaddr'], g['p_vaddr'] + g['p_memsz']) for g in ELFFile(fh).iter_segments()
                if g['p_type'] == 'PT_LOAD' and g['p_flags'] & 2]
        self.pristine = [self.read(a, b - a) for a, b in self.writable]

    def run(self, packet: bytes, state_seed: int):
        """One MoveScript run; returns (snapshot, loaded packet offsets, pointer reached a stub)."""
        for (start, _end), data in zip(self.writable, self.pristine):
            self.write(start, data)
        self.clear_heap()
        self.null_hits.clear()
        self.retval = _StubReturns(state_seed) if state_seed & 1 else {}
        r = random.Random(state_seed)
        gc = self.alloc(GC_SIZE)
        self.set_applet(gc)
        fc = self.alloc(FC_SIZE)
        for k in range(32):                                    # bank-2 work variables
            self.w32(fc + BANK2 + 4 * k, r.choice((0, 1, 2, r.randint(0, 63), r.getrandbits(16))))
        for i in range(64):                                    # actors 0..63 exist
            self.w32(fc + CHARA_TABLE + CHARA_STRIDE * i, i)
        frame = self.alloc(0x60)
        self.write(frame, b'\x5a' * 0x60)
        pa = self.alloc(len(packet) + 16)
        self.write(pa, packet)
        loads = set()

        def on_read(_uc, _access, addr, size, _value, _ud):
            loads.update(range(addr - pa, addr - pa + size))
        from unicorn import UC_HOOK_MEM_READ, UcError
        hook = self.uc.hook_add(UC_HOOK_MEM_READ, on_read, begin=pa, end=pa + len(packet) - 1)
        try:
            self.call(MOVE_SCRIPT, fc, pa, frame, max_ins=MAX_INS)
            fault = ''
        except UcError as exc:                                 # same fault in both runs is fine
            fault = str(exc)
        finally:
            self.uc.hook_del(hook)
        pointer_to_stub = any(pa <= a < pa + len(packet) for n, args in self.calls for a in args[:_arity(n)])
        digest = hashlib.sha256()
        for chunk in (self.read(gc, GC_SIZE), self.read(fc, FC_SIZE), self.read(frame, 0x60),
                      *(self.read(a, b - a) for a, b in self.writable), fault.encode()):
            digest.update(chunk)
        calls = [(n, [a & 0xFFFFFFFFFFFFFFFF for a in args[:_arity(n)]]) for n, args in self.calls]
        digest.update(repr(calls).encode())
        self.last = {'gc': self.read(gc, GC_SIZE), 'fc': self.read(fc, FC_SIZE), 'frame': self.read(frame, 0x60),
                     'calls': calls, 'fault': fault}
        return digest.hexdigest(), {o for o in loads if 0 <= o < len(packet)}, pointer_to_stub


def random_packet(opcode, variant, r, tries=200):
    """A packet that ``layout_for`` resolves to exactly this variant."""
    for _ in range(tries):
        data = bytearray([opcode]) + bytearray(r.getrandbits(8) for _ in range(variant.length - 1))
        for offset, value in variant.when:
            data[offset] = value
        if variant.repeat is not None:
            rep = variant.repeat
            count = r.randint(0, min(3, rep.maximum or 3))
            data[rep.count_offset] = count
            data += bytes(r.getrandbits(8) for _ in range(count * rep.size))
        if variant.optional is not None:
            opt = variant.optional
            data[opt.selector] = r.getrandbits(8)
            data += bytes(r.getrandbits(8) for _ in range(sum(
                f.size for bit, f in opt.fields if data[opt.selector] >> bit & 1)))
        if layout_for(bytes(data)) is variant:
            return bytes(data)
    return None


def mutate(packet, field, r):
    data = bytearray(packet)
    if field.bit_mask:
        old = data[field.offset] & field.bit_mask
        new = old
        while new == old:
            new = r.getrandbits(8) & field.bit_mask
        data[field.offset] = (data[field.offset] & ~field.bit_mask) | new
    else:
        old = bytes(data[field.offset:field.offset + field.size])
        new = old
        while new == old:                    # zero, one, all-ones or random: reach "≠ 0" tests too
            new = r.choice((bytes(field.size), (1).to_bytes(field.size, 'big'), b'\xff' * field.size,
                            bytes(r.getrandbits(8) for _ in range(field.size))))
        data[field.offset:field.offset + field.size] = new
    return bytes(data)


def explain(oracle, packet, other, state):
    """Where two runs differ: memory offsets (first few) and call lists."""
    oracle.run(packet, state)
    a = oracle.last
    oracle.run(other, state)
    b = oracle.last
    out = {}
    for key in ('gc', 'fc', 'frame'):
        offs = [i for i in range(len(a[key])) if a[key][i] != b[key][i]]
        if offs:
            out[key] = [hex(o) for o in offs[:8]] + (['…'] if len(offs) > 8 else [])
    if a['calls'] != b['calls']:
        out['calls'] = [(x, y) for x, y in zip(a['calls'], b['calls']) if x != y][:3] or \
            [len(a['calls']), len(b['calls'])]
    if a['fault'] != b['fault']:
        out['fault'] = [a['fault'], b['fault']]
    return out


def check_variant(oracle, opcode, index, variant, n, seed, show=False):
    unread = [f for f in variant.fields if f.role in ('unread', 'ignored')]
    controls = [f for f in variant.fields if f.role in ('value', 'indirect', 'mode', 'block', 'count')
                and not (f.role == 'count')]
    r = random.Random(seed)
    seen = set()
    result = {'opcode': f'0x{opcode:02x}', 'variant': index, 'length': variant.length,
              'unread': [f.name for f in unread], 'cases': 0, 'loaded': {}, 'changed': {}, 'never_loaded': [],
              'inconclusive': 0, 'control_sensitive': 0, 'control': controls[0].name if controls else None}
    for case in range(n):
        packet = random_packet(opcode, variant, r)
        if packet is None:
            result['error'] = 'no packet generated for this variant'
            break
        state = r.getrandbits(32)
        base, loads, to_stub = oracle.run(packet, state)
        result['cases'] += 1
        for f in variant.fields_for(packet):                 # every read field is loaded somewhere
            if f.role not in ('unread', 'ignored') and loads & set(range(f.offset, f.offset + f.size)):
                repeated = variant.repeat is not None and f.offset >= variant.length
                seen.add(f.name.rsplit(' ', 1)[0] if repeated else f.name)
        result['inconclusive'] += to_stub
        for f in unread:
            if f.role == 'unread' and not f.bit_mask and loads & set(range(f.offset, f.offset + f.size)):
                result['loaded'][f.name] = result['loaded'].get(f.name, 0) + 1
            other = mutate(packet, f, r)
            if oracle.run(other, state)[0] != base:
                result['changed'][f.name] = result['changed'].get(f.name, 0) + 1
                if show and result['changed'][f.name] == 1:
                    result.setdefault('diff', {})[f.name] = {
                        'packet': packet.hex(' '), 'mutated': other.hex(' '),
                        'where': explain(oracle, packet, other, state)}
        if controls:
            control = controls[case % len(controls)]
            result['control_sensitive'] += oracle.run(mutate(packet, control, r), state)[0] != base
    expected = {f.name for f in variant.fields if f.role not in ('unread', 'ignored')}
    if variant.repeat is not None:
        expected |= {f.name for f in variant.repeat.fields}
    if variant.optional is not None:
        expected |= {f.name for _, f in variant.optional.fields}
    if not result['inconclusive']:
        result['never_loaded'] = sorted(expected - seen)
    result['ok'] = (not result['loaded'] and not result['changed'] and result['cases'] > 0
                    and not result['never_loaded']
                    and (result['control_sensitive'] > 0 or not controls) and not result['inconclusive']
                    and 'error' not in result)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--so', default=DEFAULT_SO)
    ap.add_argument('--n', type=int, default=40)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--op', default='', help='comma-separated opcodes (default: every layout with unread fields)')
    ap.add_argument('--json', default='')
    ap.add_argument('--explain', action='store_true', help='print where a changed run differs')
    ap.add_argument('--all', action='store_true', help='every variant, not only those with unread fields')
    args = ap.parse_args(argv)
    wanted = {int(x, 16) for x in args.op.split(',') if x}
    oracle = LayoutOracle(args.so)
    results = []
    for opcode, layout in sorted(LAYOUTS.items()):
        if wanted and opcode not in wanted:
            continue
        for index, variant in enumerate(layout.variants):
            if not args.all and not any(f.role in ('unread', 'ignored') for f in variant.fields):
                continue
            res = check_variant(oracle, opcode, index, variant, args.n, args.seed * 1000 + opcode * 10 + index,
                                show=args.explain)
            results.append(res)
            flag = 'ok ' if res['ok'] else 'BAD'
            print(f"{flag} 0x{opcode:02x}/{index} ({layout.name}, {res['cases']} cases): "
                  f"loaded {res['loaded'] or '-'} changed {res['changed'] or '-'} "
                  f"never loaded {res['never_loaded'] or '-'} "
                  f"inconclusive {res['inconclusive']} control {res['control_sensitive']}/{res['cases']}")
            for name, d in res.get('diff', {}).items():
                print(f"    {name}: {d['packet']} -> {d['mutated']}: {d['where']}")
    sha = hashlib.sha256(open(args.so, 'rb').read()).hexdigest()
    summary = {'schema': SCHEMA, 'so_sha256': sha, 'n': args.n, 'seed': args.seed, 'results': results,
               'ok': all(r['ok'] for r in results)}
    print(f"{sum(r['ok'] for r in results)}/{len(results)} variants confirmed; so {sha[:16]}")
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as fh:
            json.dump(summary, fh, indent=1)
    return 0 if summary['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
