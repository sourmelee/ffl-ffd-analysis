#!/usr/bin/env python3
"""bsc_oracle.py — run the ORIGINAL ``BattleClass::BattleScriptExec`` under emulation.

Research/verification tool (optional dependencies: ``unicorn`` >= 2,
``pyelftools``).  It loads **your own** copy of the Android ``libjniproxy.so``
(arm64-v8a) into a Unicorn ARM64 CPU, applies the ELF dynamic relocations,
replaces every callee except a whitelist of pure helpers with a stub that
returns a configurable value, builds a minimal ``BattleClass`` object and runs
one script frame.  Nothing from the binary is stored or redistributed.

Why: it is independent evidence.  The toolkit's opcode table / reference VM
(``ffd.bsc``) is derived from reading the decompilation; this tool asks the
machine code itself.  It already caught one decompiler error (CALC op > 8).

Usage::

    python tools/bsc_oracle.py --so "../Android/FF DIMENSIONS/lib/arm64-v8a/libjniproxy.so" lengths
    python tools/bsc_oracle.py --so ... diff          # reference-VM differential suite
    python tools/bsc_oracle.py --so ... run 0901... # run raw hex, print state

Evidence notes (2026-09-21): named ELF symbols are used for every anchor
(``_ZN11BattleClass16BattleScriptExecEv`` @ VA 0x38c4d8 in the verified build,
SHA-256 4c6dec4c…93e).  Ghidra addresses in the project exports are VA+0x100000.
"""

from __future__ import annotations

import argparse
import itertools
import os
import struct
import sys

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                     UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X30,
                                     UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_TPIDR_EL0)
    from elftools.elf.elffile import ELFFile
    from elftools.elf.relocation import RelocationSection
    HAVE_DEPS = True
except ImportError:                                   # pragma: no cover
    HAVE_DEPS = False

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

PAGE = 0x1000
STUB_BASE = 0x1000_0000
HEAP = 0x2000_0000
STACK = 0x3000_0000
STACK_SZ = 0x100000
RET_SENTINEL = 0x4000_0000

#: Callees executed natively (pure w.r.t. the BattleClass object).
NATIVE = ('GetBuffToWord', 'GetBuffToLong', 'BSC_GetFlag', 'BSC_SetFlag', 'BSC_GetValue',
          'BSC_SetValue', 'BSC_GetStatus', 'BSC_SetStatus', 'BSC_SearchCharacter',
          'BSC_GetParamValue', 'BSC_SetParamValue', 'BSC_GetOtherValue',
          'BSC_SetOtherValue', 'MATH_', '_ZN9GameClass4RandEi')

DEFAULT_SO = os.path.join(os.path.dirname(os.path.dirname(HERE)),
                          'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')


def _align(x):
    return (x + PAGE - 1) & ~(PAGE - 1)


class Oracle:
    """Minimal harness around the original BattleScriptExec."""

    BC = HEAP                 # BattleClass object
    GC = HEAP + 0x10000       # GameClass object
    OBJ = HEAP + 0x80000      # per-actor MtxObjCtrl stand-ins
    MEM = HEAP + 0x90000      # per-actor MEMBER_STATUS stand-ins
    WEB = HEAP + 0xE0000      # self-pointing scratch page (menu pointer chains)
    APPCELL = HEAP + 0xF0000  # g_myApplet -> cell -> GameClass*
    SCRIPT = HEAP + 0x100000  # script buffer

    def __init__(self, so_path=DEFAULT_SO, native=NATIVE):
        if not HAVE_DEPS:
            raise RuntimeError("bsc_oracle needs `pip install unicorn pyelftools`")
        self._fh = open(so_path, 'rb')
        self.elf = ELFFile(self._fh)
        self.syms, self.fstarts = {}, {}
        for s in self.elf.get_section_by_name('.dynsym').iter_symbols():
            if s['st_value']:
                self.syms[s.name] = s['st_value']
                if s['st_info']['type'] == 'STT_FUNC':
                    self.fstarts[s['st_value']] = s.name
        uc = self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        loads = [g for g in self.elf.iter_segments() if g['p_type'] == 'PT_LOAD']
        uc.mem_map(0, max(_align(g['p_vaddr'] + g['p_memsz']) for g in loads))
        for g in loads:
            uc.mem_write(g['p_vaddr'], g.data())
        dynsym = self.elf.get_section_by_name('.dynsym')
        self.imports = {}
        uc.mem_map(STUB_BASE, 0x100000)
        for sec in self.elf.iter_sections():
            if not isinstance(sec, RelocationSection):
                continue
            for r in sec.iter_relocations():
                add = r['r_addend'] if r.is_RELA() else 0
                if r['r_info_type'] == 1027:          # R_AARCH64_RELATIVE
                    val = add
                else:
                    sym = dynsym.get_symbol(r['r_info_sym'])
                    if sym['st_value']:
                        val = sym['st_value'] + add
                    else:
                        slot = self.imports.setdefault(sym.name, STUB_BASE + 8 * len(self.imports))
                        val = slot + add
                uc.mem_write(r['r_offset'], struct.pack('<Q', val))
        uc.mem_write(STUB_BASE, bytes.fromhex('000080d2c0035fd6') * max(1, len(self.imports)))
        self.stub_names = {v: k for k, v in self.imports.items()}
        uc.mem_map(HEAP, 0x400000)
        uc.mem_map(STACK, STACK_SZ)
        uc.mem_map(RET_SENTINEL, PAGE)
        self.native = tuple(native)
        self.retval = {}
        self.calls = []
        self.bse = self.syms['_ZN11BattleClass16BattleScriptExecEv']
        uc.hook_add(UC_HOOK_CODE, self._hook)
        self._fh.close()

    def _hook(self, uc, addr, size, _):
        if addr in self.fstarts and addr != self.bse:
            name = self.fstarts[addr]
            if any(n in name for n in self.native):
                return
        elif STUB_BASE <= addr < STUB_BASE + 0x100000:
            name = self.stub_names.get(addr, '?')
        else:
            return
        args = [uc.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                         UC_ARM64_REG_X3, UC_ARM64_REG_X4)]
        self.calls.append((name, args))
        rv = self.retval.get(name, 0)
        if callable(rv):
            rv = rv(args)
        uc.reg_write(UC_ARM64_REG_X0, rv & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    # memory helpers
    def w32(self, a, v): self.uc.mem_write(a, struct.pack('<I', v & 0xFFFFFFFF))
    def w64(self, a, v): self.uc.mem_write(a, struct.pack('<Q', v))
    def r32(self, a, signed=False):
        return struct.unpack('<i' if signed else '<I', self.uc.mem_read(a, 4))[0]
    def r8(self, a): return self.uc.mem_read(a, 1)[0]
    def actor(self, slot): return self.BC + 0x1a8 + slot * 0x840

    def reset(self, script, pc, mode=4, party=1, actors=((0, 0, 0), (5, 1, 1)),
              selected=5, owner=5):
        """actors: iterable of (slot, is_enemy, chara_or_monster_id)."""
        self.uc.mem_write(HEAP, b'\0' * 0x100000)
        self.uc.mem_write(self.SCRIPT, bytes(script) + b'\0' * 64)
        self.w64(self.syms['g_myApplet'], self.APPCELL)
        self.w64(self.APPCELL, self.GC)
        self.w32(self.syms['g_ActivePartyCount'], party)
        self.uc.mem_write(self.WEB, struct.pack('<Q', self.WEB) * 0x200)
        bc = self.BC
        self.w64(bc + 0x6e40, self.WEB)
        for slot, enemy, ident in actors:
            a = self.actor(slot)
            self.uc.mem_write(a, b'\x01')
            self.w32(a + 4, slot); self.w32(a + 0x10, ident); self.w32(a + 0x14, enemy)
            self.w64(a + 8, self.MEM + slot * 0x800)
            self.w64(a + 0x648, self.OBJ + slot * 0x400)
        self.w32(bc + 0x81c0, 0)
        self.w32(bc + 0x8130, 0)
        self.w64(bc + 0x81b8, self.SCRIPT)
        fr = bc + 0x81cc
        for off, v in ((0, 0), (4, mode), (8, 1), (0xc, owner), (0x10, selected), (0x14, pc),
                       (0x18, 0xff), (0x1c, owner), (0x20, owner), (0x24, -1), (0x28, -1)):
            self.w32(fr + off, v)
        self.calls = []

    def run(self, max_ins=500000):
        uc = self.uc
        uc.reg_write(UC_ARM64_REG_SP, STACK + STACK_SZ - 0x1000)
        uc.reg_write(UC_ARM64_REG_X0, self.BC)
        uc.reg_write(UC_ARM64_REG_X30, RET_SENTINEL)
        uc.reg_write(UC_ARM64_REG_TPIDR_EL0, STACK)
        uc.emu_start(self.bse, RET_SENTINEL, count=max_ins)
        top = self.r32(self.BC + 0x81c0, signed=True)
        return {'ret': uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF, 'top': top,
                'pc': self.r32(self.BC + 0x81cc + 0x14, signed=True),
                'selected': self.r32(self.BC + 0x81cc + 0x10, signed=True),
                'waits': self.r32(self.BC + 0x7df4)}


# ------------------------------------------------------------------ suites ---
START = 16


def verify_lengths(o: Oracle):
    """Every opcode / sub-op shape: resume PC from the ARM code vs ffd.bsc."""
    from ffd.bsc.opcodes import OPCODES, IF_SUBOPS, ATTACK_SUBOPS
    pad = b'\x52' * 64
    out = []

    def run(code):
        o.reset(b'\0' * START + bytes(code) + pad, START)
        return o.run()

    for op in range(256):
        if op not in OPCODES and op not in (0x09, 0x65, 0x6E):
            r = run([op]); out.append((f'{op:02x}', (r['top'], r['pc']) == (-1, START)))
            continue
        subs = ([None] if op not in (0x09, 0x6E)
                else list(IF_SUBOPS if op == 0x09 else ATTACK_SUBOPS) + [6, 0xFF])
        for sub in subs:
            label = f'{op:02x}' + ('' if sub is None else f'/{sub}')
            if op == 0x09:
                spec = IF_SUBOPS.get(sub); L = spec.length + 1 if spec else 4
                code = bytearray([0x09, sub] + [0] * (L - 2))
                code[L - 2:L] = struct.pack('>h', 12)
                r = run(code)
                out.append((label, r['top'] == 0 and r['pc'] in (START + L + 1, START + L - 2 + 12 + 1)))
                continue
            if op == 0x6E:
                spec = ATTACK_SUBOPS.get(sub); L = 7 + (spec.length - 1 if spec else 0)
                code = bytearray([0x6E, sub] + [0] * (L - 2))
            elif op == 0x65:
                code, L = bytearray([0x65, 2, 1, 1, 0, 5, 1, 1, 0, 6]), 10
            else:
                L = OPCODES[op].length
                code = bytearray([op] + [0] * (L - 1))
            if op in (0x00, 0xFE, 0xFF, 0x68):
                r = run(code); out.append((label, (r['top'], r['pc']) == (-1, START))); continue
            if op in (0xF0, 0xF1, 0xF2, 0xFD):
                r = run(code); out.append((label, (r['top'], r['pc']) == (0, START + 1))); continue
            if op == 0x01:
                code[1:3] = struct.pack('>h', 10)
                r = run(code); out.append((label, (r['top'], r['pc']) == (0, START + 12))); continue
            r = run(code)
            ok = r['top'] == 0 and (r['pc'] == START + L or
                                    (r['pc'] == START + L + 1 and r['waits'] & 4))
            out.append((label, ok))
    return out


def differential(o: Oracle, quick=False):
    """Reference VM (ffd.bsc.vm) vs ARM on the pure subset. Returns (ok, total, fails)."""
    from ffd.bsc.vm import BscVM, BscHost, Frame, s32
    FLAGS, VARS = o.BC + 0x874c, o.BC + 0x87cc
    STATUS_OFF = {0: 0xb4, 1: 0xb8, 6: 0x84, 7: 0x1a4, 8: 0x1a8, 9: 0x94}

    class Mirror(BscHost):
        def __init__(self, flags=None, vars_=None, rand_value=0):
            self.flags, self.vars = dict(flags or {}), dict(vars_ or {})
            self.actors = {0: (0, 0), 5: (1, 1)}; self.party = 1
            self.rand_value, self.status, self.actions = rand_value, {}, []
        def get_flag(self, fr, bank, key): return bool(self.flags.get(key)) if bank == 2 else False
        def set_flag(self, fr, bank, key, v):
            if bank == 2: self.flags[key] = int(v)
        def get_value(self, fr, bank, key):
            if bank == 0: return key
            if bank == 3: return self.vars.get(key, 0)
            if bank == 5:
                lo, hi = (key >> 16) & 0xFFFF, key & 0xFFFF
                return lo if hi < lo else self.rand(hi - lo + 1) + lo
            return 0
        def set_value(self, fr, bank, key, v):
            if bank == 3: self.vars[key] = s32(v)
        def var(self, key): return self.vars.get(key, 0)
        def rand(self, n): return (self.rand_value & 0x7FFFFFFF) % n if n else 0
        def get_status(self, fr, f): return self.status.get((fr.selected, f), 0)
        def clear_status(self, fr, f, m): self.status[(fr.selected, f)] = self.get_status(fr, f) & ~m & 0xFFFFFFFF
        def search(self, fr, kind, ident):
            if kind == 0: return fr.owner
            rng = range(self.party) if kind == 1 else range(5, 13) if kind == 2 else ()
            for s in rng:
                if s in self.actors and self.actors[s][1] == ident: return s
            return None
        def set_action(self, fr, t, i): self.actions.append((t, i)); return False

    fails, total = [], 0

    def both(code, h, rand_value=0, party=1):
        o.reset(b'\0' * START + code + b'\x52' * 32, START,
                actors=tuple((s, e, i) for s, (e, i) in h.actors.items()), party=party)
        for k, v in h.flags.items(): o.uc.mem_write(FLAGS + k, bytes([v]))
        for k, v in h.vars.items(): o.w32(VARS + 4 * k, v)
        for (slot, f), v in h.status.items():
            o.w32(o.actor(slot) + STATUS_OFF.get(f, 0x6c + 4 * (f - 1)), v)
        o.retval['_Z7GetRandv'] = rand_value
        o.retval['_ZN11BattleClass13BSC_SetActionEii'] = 0
        r = o.run()
        vm = BscVM(b'\0' * START + code + b'\x52' * 32, h)
        fr = Frame(bank=0, mode=4, priority=1, owner=5, selected=5, pc=START, attacker=5, target=5)
        vm.push(fr)
        ret = vm.exec()
        py = (ret, vm.top, fr.pc if vm.top >= 0 else None, fr.selected)
        arm = (r['ret'], r['top'], r['pc'] if r['top'] >= 0 else None, r['selected'])
        return py, arm

    def check(label, py, arm):
        nonlocal total
        total += 1
        if py != arm:
            fails.append((label, py, arm))

    vals = [-2147483648, -5, -1, 0, 1, 5, 30, 100, 2147483647] if quick else \
        [-2147483648, -70000, -5, -1, 0, 1, 2, 5, 30, 99, 100, 65536, 2147483647]
    for cmp, a, b in itertools.product(range(8), vals, vals):
        code = bytes([9, 1, 3]) + struct.pack('>i', 4) + bytes([cmp, 0]) + struct.pack('>i', b) + struct.pack('>h', 12)
        py, arm = both(code, Mirror(vars_={4: a})); check(f'IF_CMP {cmp} {a} {b}', py, arm)
    for op, d, s in itertools.product(range(10), vals, vals):
        code = bytes([8, 3]) + struct.pack('>i', 9) + bytes([op, 0]) + struct.pack('>i', s)
        h = Mirror(vars_={9: d}); py, arm = both(code, h)
        check(f'CALC {op} {d} {s}', py + (h.vars.get(9),), arm + (o.r32(VARS + 36, True),))
    for b0, inv, clr in itertools.product((0, 1), repeat=3):
        code = bytes([9, 0, 2, 0, 7, inv, clr]) + struct.pack('>h', 12)
        h = Mirror(flags={7: b0}); py, arm = both(code, h)
        check(f'IF_FLAG {b0}{inv}{clr}', py + (h.flags.get(7),), arm + (o.r8(FLAGS + 7),))
    for b0, mode in itertools.product((0, 1), range(4)):
        h = Mirror(flags={7: b0}); py, arm = both(bytes([7, 2, 0, 7, mode]), h)
        check(f'FLAG {b0} {mode}', py + (h.flags.get(7),), arm + (o.r8(FLAGS + 7),))
    for f, st, mask, mode, clr in itertools.product((0, 1, 7), (0, 1, 3, 0x80, 0xFF00),
                                                    (1, 2, 3, 0x80, 0xC0), range(4), (0, 1)):
        code = bytes([9, 2, f]) + struct.pack('>I', mask) + bytes([mode, clr]) + struct.pack('>h', 12)
        h = Mirror(); h.status[(5, f)] = st; py, arm = both(code, h)
        check(f'IF_STATUS {f} {st} {mask} {mode} {clr}',
              py + (h.status[(5, f)],), arm + (o.r32(o.actor(5) + STATUS_OFF[f]),))
    for weights in ((90, 10), (1, 1, 1), (0, 5, 0), (50, 0), (3,), (60, 30, 10)):
        for r in range(sum(weights)):
            code = bytes([0x65, len(weights)]) + b''.join(
                bytes([w, 1]) + struct.pack('>h', 100 + k) for k, w in enumerate(weights))
            h = Mirror(rand_value=r); py, arm = both(code, h, r)
            got = [(s32(c[1][1]), s32(c[1][2])) for c in o.calls if 'BSC_SetAction' in c[0]]
            check(f'RANDOM {weights} r={r}', py + (tuple(h.actions),), arm + (tuple(got),))
    for lo, hi, r in itertools.product((0, 1, 35, 100), (0, 45, 100, 255), (0, 7, 99, 12345)):
        code = bytes([8, 3]) + struct.pack('>i', 2) + bytes([0, 5]) + struct.pack('>HH', lo, hi)
        h = Mirror(rand_value=r); py, arm = both(code, h, r)
        check(f'RAND {lo}..{hi} r={r}', py + (h.vars.get(2),), arm + (o.r32(VARS + 8, True),))
    for kind, ident in itertools.product(range(5), (-1, 0, 1, 48, 99)):
        h = Mirror(); h.actors = {0: (0, 0), 1: (0, 1), 5: (1, 48), 6: (1, 99)}; h.party = 2
        code = bytes([0x0B, kind, 0]) + struct.pack('>h', ident) + bytes([9, 4, 0, 0, 0, 0, 0, 12])
        py, arm = both(code, h, party=2); check(f'SELECT {kind} {ident}', py, arm)
    return total - len(fails), total, fails


def export_vectors(o: Oracle, path: str):
    """Record ARM-derived test vectors (synthetic programs only) as JSON.

    Each vector: program hex (placed at offset 16, then 0x52 padding),
    initial battle_var / battle_flag / selected-actor status words, the rand()
    value the stubbed GetRand returns, and the ARM results: return value,
    stack top, saved PC, selected actor, final vars/flags/status and the
    (type, id) pairs passed to BSC_SetAction. ``tests/test_bsc.py`` replays
    them through ffd.bsc.vm without needing unicorn or the binary.
    """
    import json
    FLAGS, VARS = o.BC + 0x874c, o.BC + 0x87cc
    STATUS_OFF = {0: 0xb4, 1: 0xb8, 7: 0x1a4}
    vecs = []

    def rec(family, code, vars_=None, flags=None, status=None, rand_value=0,
            actors=((0, 0, 0), (5, 1, 1)), party=1, watch_vars=(), watch_flags=()):
        o.reset(b'\0' * START + code + b'\x52' * 32, START, actors=actors, party=party)
        for k, v in (flags or {}).items(): o.uc.mem_write(FLAGS + k, bytes([v]))
        for k, v in (vars_ or {}).items(): o.w32(VARS + 4 * k, v)
        for f, v in (status or {}).items(): o.w32(o.actor(5) + STATUS_OFF[f], v)
        o.retval['_Z7GetRandv'] = rand_value
        o.retval['_ZN11BattleClass13BSC_SetActionEii'] = 0
        r = o.run()
        acts = [[struct.unpack('<i', struct.pack('<I', c[1][1] & 0xFFFFFFFF))[0],
                 struct.unpack('<i', struct.pack('<I', c[1][2] & 0xFFFFFFFF))[0]]
                for c in o.calls if 'BSC_SetAction' in c[0]]
        vecs.append({
            'family': family, 'code': code.hex(), 'actors': [list(a) for a in actors],
            'party': party, 'rand': rand_value,
            'vars': {str(k): v for k, v in (vars_ or {}).items()},
            'flags': {str(k): v for k, v in (flags or {}).items()},
            'status': {str(k): v for k, v in (status or {}).items()},
            'expect': {'ret': r['ret'], 'top': r['top'],
                       'pc': r['pc'] if r['top'] >= 0 else None,
                       'selected': r['selected'],
                       'vars': {str(k): o.r32(VARS + 4 * k, True) for k in watch_vars},
                       'flags': {str(k): o.r8(FLAGS + k) for k in watch_flags},
                       'status': {str(f): o.r32(o.actor(5) + STATUS_OFF[f]) for f in (status or {})},
                       'actions': acts}})

    vals = [-2147483648, -5, -1, 0, 1, 7, 30, 100, 2147483647]
    for cmp, a, b in itertools.product(range(8), vals, vals):
        code = bytes([9, 1, 3]) + struct.pack('>i', 4) + bytes([cmp, 0]) + struct.pack('>i', b) + struct.pack('>h', 12)
        rec('if_cmp', code, vars_={4: a})
    for op, d, sv in itertools.product(range(10), vals, vals):
        code = bytes([8, 3]) + struct.pack('>i', 9) + bytes([op, 0]) + struct.pack('>i', sv)
        rec('calc', code, vars_={9: d}, watch_vars=(9,))
    for b0, inv, clr in itertools.product((0, 1), repeat=3):
        rec('if_flag', bytes([9, 0, 2, 0, 7, inv, clr]) + struct.pack('>h', 12), flags={7: b0}, watch_flags=(7,))
    for b0, mode in itertools.product((0, 1), range(4)):
        rec('flag', bytes([7, 2, 0, 7, mode]), flags={7: b0}, watch_flags=(7,))
    for f, st, mask, mode, clr in itertools.product((0, 1, 7), (0, 1, 3, 0x80), (1, 2, 3, 0xC0), range(4), (0, 1)):
        code = bytes([9, 2, f]) + struct.pack('>I', mask) + bytes([mode, clr]) + struct.pack('>h', 12)
        rec('if_status', code, status={f: st})
    for weights in ((90, 10), (1, 1, 1), (0, 5, 0), (60, 30, 10), (3,)):
        for r in range(sum(weights)):
            code = bytes([0x65, len(weights)]) + b''.join(
                bytes([w, 1]) + struct.pack('>h', 100 + k) for k, w in enumerate(weights))
            rec('random_action', code, rand_value=r)
    for lo, hi, r in itertools.product((0, 1, 35, 100), (0, 45, 100), (0, 7, 12345)):
        code = bytes([8, 3]) + struct.pack('>i', 2) + bytes([0, 5]) + struct.pack('>HH', lo, hi)
        rec('rand_value', code, rand_value=r, watch_vars=(2,))
    actors = ((0, 0, 0), (1, 0, 1), (5, 1, 48), (6, 1, 99))
    for kind, ident in itertools.product(range(5), (-1, 0, 1, 48, 99)):
        code = bytes([0x0B, kind, 0]) + struct.pack('>h', ident) + bytes([9, 4, 0, 0, 0, 0, 0, 12])
        rec('select', code, actors=actors, party=2)
    for code in (bytes([2, 5]), bytes([0xF0]), bytes([0xFF]), bytes([0x13]), bytes([0x0E]),
                 bytes([1, 0, 4, 0x52, 0x52, 0x52, 0x52]), bytes([0x51, 1, 2, 3])):
        rec('flow', code)
    with open(path, 'w') as f:
        json.dump({'generator': 'tools/bsc_oracle.py export-vectors',
                   'binary_sha256': '4c6dec4cec9cb58dddcb85a7dd70e289356d55564902949da2a21844b38ef93e',
                   'program_offset': START, 'padding': '52', 'vectors': vecs}, f, separators=(',', ':'))
    return len(vecs)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('lengths', help='verify every opcode/sub-op length against the ARM code')
    d = sub.add_parser('diff', help='reference VM vs ARM differential suite')
    d.add_argument('--quick', action='store_true')
    e = sub.add_parser('export-vectors', help='write ARM-derived JSON test vectors')
    e.add_argument('out', nargs='?', default=os.path.join(os.path.dirname(HERE), 'tests',
                                                          'fixtures', 'bsc_vm_vectors.json'))
    r = sub.add_parser('run', help='run a raw hex program (placed at offset 16)')
    r.add_argument('hex')
    a = ap.parse_args(argv)
    o = Oracle(a.so)
    if a.cmd == 'lengths':
        res = verify_lengths(o)
        bad = [l for l, ok in res if not ok]
        print(f'{len(res) - len(bad)}/{len(res)} instruction shapes agree with the ARM64 original')
        for l in bad: print('  MISMATCH', l)
        return 1 if bad else 0
    if a.cmd == 'diff':
        ok, total, fails = differential(o, a.quick)
        print(f'{ok}/{total} differential cases agree (reference VM vs ARM64 original)')
        for f in fails[:20]: print('  DIFF', f)
        return 1 if fails else 0
    if a.cmd == 'export-vectors':
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        n = export_vectors(o, a.out)
        print(f'wrote {n} vectors to {a.out}')
        return 0
    if a.cmd == 'run':
        o.reset(b'\0' * START + bytes.fromhex(a.hex), START)
        print(o.run())
        for c in o.calls: print('  call', c[0], [hex(x) for x in c[1][:3]])
    return 0


if __name__ == '__main__':
    sys.exit(main())
