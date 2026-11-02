#!/usr/bin/env python3
"""arm_harness.py — reusable Unicorn harness for isolated FFD ARM64 routines.

The *oracle* technique used across FFOracle (``bsc_oracle.py``,
``job_oracle.py``, ``battle_oracle.py``): execute ONE original routine from the
user's own Android ``libjniproxy.so`` on a synthetic object image, with every
callee either executed natively (pure helpers you whitelist) or replaced by a
recorded stub, then compare the result with FFOracle's reference model.
It has caught real decompiler errors (``CALC`` op > 8 in bsc.dat), so it is the
standard verification step for any isolatable routine.

Nothing from the binary is stored or redistributed: the harness maps the file
at run time; exported test vectors contain only synthetic inputs and outputs.

Recipe
------
1. ``h = ArmHarness(so_path, native=('MATH_', 'GameClass4Rand', ...))`` — every
   defined function whose mangled name contains one of the substrings runs
   natively; everything else (defined or imported) is a stub that returns
   ``h.retval.get(name, 0)`` (a value or ``callable(args) -> value``) and is
   logged in ``h.calls`` as ``(name, [x0..x4])``.
2. Build objects in ``h.heap`` with the typed ``w8/w16/w32/w64`` writers
   (or ``alloc``), point the globals you need at them (``g_myApplet`` is a
   pointer to a *cell* holding the GameClass pointer — see ``set_applet``).
3. ``x0 = h.call(symbol, arg1, arg2, ...)`` runs the routine (``this`` is just
   the first argument) until it returns to a sentinel.
4. Read memory back and compare with the model.

Deterministic RNG: ``h.rand_sequence([...])`` stubs ``GetRand()`` (the libc
``rand()`` wrapper behind ``GameClass::Rand(n) = (GetRand() & 0x7fffffff) % n``)
with successive values and records how many were consumed.

Gotchas learnt the hard way (see docs/development/arm_oracle.md):
``TPIDR_EL0`` must point at readable memory (stack canary); pyelftools'
``Relocation`` has no ``.get``; imported functions resolve through the GOT to
stub slots, *defined* ones are intercepted at their entry address; a routine
that dereferences a global you did not set reads address 0 (mapped, zeroed —
harmless but misleading), so check ``h.calls`` when results look implausible.
"""

from __future__ import annotations

import os
import struct

try:
    from unicorn import (Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ,
                         UC_HOOK_MEM_WRITE, UC_MEM_WRITE)
    from unicorn.arm64_const import (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                     UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5,
                                     UC_ARM64_REG_X6, UC_ARM64_REG_X7, UC_ARM64_REG_X30,
                                     UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_TPIDR_EL0,
                                     UC_ARM64_REG_W0, UC_ARM64_REG_S0, UC_ARM64_REG_S1,
                                     UC_ARM64_REG_S2, UC_ARM64_REG_S3)
    from elftools.elf.elffile import ELFFile
    from elftools.elf.relocation import RelocationSection
    HAVE_DEPS = True
    ARG_REGS = (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3,
                UC_ARM64_REG_X4, UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X7)
except ImportError:                                   # pragma: no cover
    HAVE_DEPS = False
    ARG_REGS = ()                                     # importable without Unicorn (model-only replays)

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SO = os.path.join(os.path.dirname(os.path.dirname(HERE)),
                          'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')

PAGE = 0x1000
STUB_BASE = 0x1000_0000
HEAP = 0x2000_0000
HEAP_SIZE = 0x40_0000
STACK = 0x3000_0000
STACK_SZ = 0x10_0000
RET_SENTINEL = 0x4000_0000
GET_RAND = '_Z7GetRandv'
# The .so is mapped at virtual address 0, so a NULL (or NULL + field offset) access does NOT
# fault under Unicorn — it silently reads / writes the ELF image.  On a device it is a SIGSEGV.
# ``null_guard`` records every data access below this limit (only ELF headers / .dynsym /
# .dynstr live there; no game routine reads them), so an oracle can tell a real result from
# a run that went through a NULL pointer.
NULL_LIMIT = 0x10000


class FRet(tuple):
    """A stub's floating-point answer: ``FRet((x,))`` → s0, ``FRet((x, y))`` → s0, s1 (a
    ``vector2`` return).  x0 is set to 0."""


def _f32bits(v):
    return struct.unpack('<I', struct.pack('<f', v))[0]


def _align(x):
    return (x + PAGE - 1) & ~(PAGE - 1)


class ArmHarness:
    """Load libjniproxy.so into Unicorn and call single routines."""

    heap = HEAP

    def __init__(self, so_path=DEFAULT_SO, native=(), heap_size=HEAP_SIZE, null_guard=False):
        if not HAVE_DEPS:
            raise RuntimeError("the ARM oracle needs `pip install unicorn pyelftools`")
        with open(so_path, 'rb') as fh:
            elf = ELFFile(fh)
            self.syms, self.fstarts, self.sizes = {}, {}, {}
            for s in elf.get_section_by_name('.dynsym').iter_symbols():
                if s['st_value']:
                    self.syms[s.name] = s['st_value']
                    if s['st_info']['type'] == 'STT_FUNC':
                        self.fstarts[s['st_value']] = s.name
                        self.sizes[s.name] = s['st_size']
            uc = self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            loads = [g for g in elf.iter_segments() if g['p_type'] == 'PT_LOAD']
            uc.mem_map(0, max(_align(g['p_vaddr'] + g['p_memsz']) for g in loads))
            for g in loads:
                uc.mem_write(g['p_vaddr'], g.data())
            dynsym = elf.get_section_by_name('.dynsym')
            self.imports = {}
            uc.mem_map(STUB_BASE, 0x100000)
            for sec in elf.iter_sections():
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
        # mov x0,#0 ; ret  (never actually reached: the hook redirects first)
        uc.mem_write(STUB_BASE, bytes.fromhex('000080d2c0035fd6') * max(1, len(self.imports)))
        self.stub_names = {v: k for k, v in self.imports.items()}
        uc.mem_map(HEAP, heap_size)
        uc.mem_map(STACK, STACK_SZ)
        uc.mem_map(RET_SENTINEL, PAGE)
        self.heap_size = heap_size
        self.native = tuple(native)
        self.retval = {}
        self.calls = []
        self.arg_count = 5                  # x0.. recorded per stub call (up to 8)
        self.target = None
        self._brk = HEAP
        self._code_hook = uc.hook_add(UC_HOOK_CODE, self._hook)
        self.null_hits = []
        self._null_hook = None
        if null_guard:
            self.enable_null_guard()

    # ------------------------------------------------------- null guard ----
    def enable_null_guard(self):
        """Record ``(pc, addr, size, is_write)`` for every data access below
        ``NULL_LIMIT`` into ``self.null_hits`` (cleared by the caller)."""
        if self._null_hook is None:
            self._null_hook = self.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self._on_null,
                                               begin=0, end=NULL_LIMIT - 1)

    def _on_null(self, uc, access, addr, size, value, _ud):
        self.null_hits.append((uc.reg_read(UC_ARM64_REG_PC), addr, size, access == UC_MEM_WRITE))

    def use_block_hook(self):
        """Intercept calls per basic block instead of per instruction (a function is always
        entered at a block start): the same stubs, several times faster for long loops."""
        from unicorn import UC_HOOK_BLOCK
        self.uc.hook_del(self._code_hook)
        self._code_hook = self.uc.hook_add(UC_HOOK_BLOCK, self._hook)

    # ------------------------------------------------------------ hooks ----
    def is_native(self, name):
        return any(n in name for n in self.native)

    def _hook(self, uc, addr, size, _):
        if addr in self.fstarts and addr != self.target:
            name = self.fstarts[addr]
            if self.is_native(name):
                return
        elif STUB_BASE <= addr < STUB_BASE + 0x100000:
            name = self.stub_names.get(addr, '?')
        else:
            return
        args = [uc.reg_read(r) for r in ARG_REGS[:self.arg_count]]
        self.calls.append((name, args))
        rv = self.retval.get(name, 0)
        if callable(rv):
            rv = rv(args)
        if isinstance(rv, FRet):
            for reg, v in zip((UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2, UC_ARM64_REG_S3), rv):
                uc.reg_write(reg, _f32bits(v))
            rv = 0
        uc.reg_write(UC_ARM64_REG_X0, rv & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    # ----------------------------------------------------------- memory ----
    def w8(self, a, v): self.uc.mem_write(a, bytes([v & 0xFF]))
    def w16(self, a, v): self.uc.mem_write(a, struct.pack('<H', v & 0xFFFF))
    def w32(self, a, v): self.uc.mem_write(a, struct.pack('<I', v & 0xFFFFFFFF))
    def w64(self, a, v): self.uc.mem_write(a, struct.pack('<Q', v & 0xFFFFFFFFFFFFFFFF))
    def r8(self, a): return self.uc.mem_read(a, 1)[0]
    def r8s(self, a): return struct.unpack('<b', self.uc.mem_read(a, 1))[0]
    def r16(self, a, signed=True):
        return struct.unpack('<h' if signed else '<H', self.uc.mem_read(a, 2))[0]
    def r32(self, a, signed=False):
        return struct.unpack('<i' if signed else '<I', self.uc.mem_read(a, 4))[0]
    def r64(self, a): return struct.unpack('<Q', self.uc.mem_read(a, 8))[0]
    def read(self, a, n): return bytes(self.uc.mem_read(a, n))
    def write(self, a, data): self.uc.mem_write(a, bytes(data))

    def clear_heap(self):
        self.uc.mem_write(HEAP, b'\0' * self.heap_size)
        self._brk = HEAP
        self.calls = []

    def alloc(self, size, align=16):
        """Bump allocator inside the heap (reset by ``clear_heap``)."""
        a = (self._brk + align - 1) & ~(align - 1)
        if a + size > HEAP + self.heap_size:
            raise MemoryError('harness heap exhausted')
        self._brk = a + size
        return a

    def set_applet(self, gameclass_ptr, cell=None):
        """``g_myApplet`` is a pointer to a cell that holds the GameClass pointer."""
        cell = cell or self.alloc(16)
        self.w64(self.syms['g_myApplet'], cell)
        self.w64(cell, gameclass_ptr)
        return cell

    def rand_sequence(self, values):
        """Stub GetRand() with successive values; returns the list of consumed values."""
        it = iter(list(values))
        used = []

        def nxt(_args):
            try:
                v = next(it)
            except StopIteration:
                v = 0
            used.append(v)
            return v
        self.retval[GET_RAND] = nxt
        return used

    # ------------------------------------------------------------- call ----
    def call(self, symbol, *args, max_ins=5_000_000):
        """Run one routine; ``args`` fill x0.. (``this`` first for methods). Returns x0."""
        addr = symbol if isinstance(symbol, int) else self.syms[symbol]
        self.target = addr
        self.calls = []
        uc = self.uc
        uc.reg_write(UC_ARM64_REG_SP, STACK + STACK_SZ - 0x1000)
        for r, v in zip(ARG_REGS, args):
            uc.reg_write(r, v & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_X30, RET_SENTINEL)
        uc.reg_write(UC_ARM64_REG_TPIDR_EL0, STACK)
        uc.emu_start(addr, RET_SENTINEL, count=max_ins)
        return uc.reg_read(UC_ARM64_REG_X0)

    @staticmethod
    def s32(v):
        v &= 0xFFFFFFFF
        return v - 0x100000000 if v & 0x80000000 else v

    def sp(self):
        from unicorn.arm64_const import UC_ARM64_REG_SP as _SP
        return self.uc.reg_read(_SP)

    def fregs(self, n=4):
        """s0..s(n-1) as floats (inside a stub: the float arguments of the call)."""
        regs = (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2, UC_ARM64_REG_S3)[:n]
        return [struct.unpack('<f', struct.pack('<I', self.uc.reg_read(r) & 0xFFFFFFFF))[0] for r in regs]

    def call_names(self):
        return [n for n, _ in self.calls]
