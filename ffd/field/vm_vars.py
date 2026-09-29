"""The event VM's data machine — variables, flags, references, conditions.

Reference model of the original Android routines (``fx:N`` = line of the decompile; spec
``docs/formats/events.md`` §"Variables, flags and references"):

* ``FieldClass::GetVariable`` / ``SetVariable`` fx:120290 / 120360 — banks 0..5;
* ``IsFlagEnabled`` / ``SetFlag`` fx:120422 / 120195 and ``SetReferenceFlag`` fx:121174
  (control 0 clear, 1 set, 2 toggle) — banks 0..5;
* ``GetReference(target, p2, k, i)`` fx:120996 — targets 1 flag, 2 bool, 3 variable,
  8 battle (``ffd.field.handover``), 9 / 10 immediate, 0xf random, 0x10 packed, 0x12 encounter
  area; the other targets belong to other subsystems (chara, party, event, item, etc, map
  position, map) and are hooks here;
* ``CalculateVariable`` / ``SetReferenceVariable`` fx:121532 / 134863 — ops 0 set, 1 +, 2 −,
  3 ×, 4 /, 5 %, 6 &, 7 |, 8 ^ (C int arithmetic; / and % by 0 → 0 with a debug print);
* ``CheckCondition`` fx:121112 and ``ScriptIf`` fx:120867 (op 0x3d; jumps when the condition
  **fails**, and also on an invalid operator).

**Memory layout** (FieldClass offsets; *page* = the page register FC+0xe474, 6 pages):

| bank | flags | variables |
|---|---|---|
| 0 | +0xe478, 4 words (128) | +0xe7ac, 128 words |
| 1 | +0xe494 + page·0x40 (512 per page) | +0xea2c + page·0x140 (80 per page) |
| 2 | +0xe488, 3 words (96) | +0xe9ac, 32 words (the indirect-operand bank) |
| 3 | +0xe614 + page·0x40 (512 per page) | +0xf1ac, 24 words |
| 4 | +0xe794 + page·4 (32 per page) | +0xf20c + page·0x20 (8 per page) |
| 5 | GameClass+0x1a174 (32; index & 31) | specials: 0 GameClass+0x19fe0 (form.bin / story bank), 2 the page register (set: ≥ 0xff → FC+0xe470), 3 FC+0xe464 (scenario), 4 the language GameClass+0xc (5 reads as 1), 5 FC+0xe468, 6 byte FC+0xdc36 (set: ≠ 0), 7 FC+0xe46c, 8 reads 1 |

Flag *n* is bit n & 31 of word ⌊n / 32⌋ (C division); indices are not bounds-checked.

HIGH (ARM, ``tools/field_oracle.py`` families ``var``, ``flag``, ``ref``, ``calc``, ``if``).
"""

from __future__ import annotations

import struct

PAGE_REG, PAGE_DEFAULT = 0xe474, 0xe470
FLAG_BASE = {0: (0xe478, 0), 1: (0xe494, 0x40), 2: (0xe488, 0), 3: (0xe614, 0x40), 4: (0xe794, 4)}
VAR_BASE = {0: (0xe7ac, 0), 1: (0xea2c, 0x140), 2: (0xe9ac, 0), 3: (0xf1ac, 0), 4: (0xf20c, 0x20)}
GC_FLAG5, GC_BANK, GC_LANG = 0x1a174, 0x19fe0, 0xc
WORK = 0xf46c          # the script work area ScriptIf fills


def _u32(v):
    return v & 0xFFFFFFFF


def _s32(v):
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


class FieldMem:
    """FieldClass bytes (``fc``) and the GameClass words the VM touches (``gc``); ``prints``
    counts the original's debug prints (invalid parameters)."""

    def __init__(self, fc: bytearray = None, gc: dict = None):
        self.fc = fc if fc is not None else bytearray(0x10000)
        self.gc = dict(gc or {})
        self.prints = 0
        self.hooks = []

    def r32(self, off):
        return struct.unpack_from('<I', self.fc, off)[0]

    def w32(self, off, v):
        struct.pack_into('<I', self.fc, off, _u32(v))

    def page(self):
        return _s32(self.r32(PAGE_REG))


def _word(n):
    return _cdiv(n, 32) if n < 0 else n >> 5


# ----------------------------------------------------------------- variables ----
def get_variable(m: FieldMem, bank: int, idx: int) -> int:
    """FieldClass::GetVariable → u32."""
    if 0 <= bank <= 4:
        base, stride = VAR_BASE[bank]
        return m.r32(base + stride * m.page() + 4 * idx)
    if bank == 5:
        if idx == 0:
            return _u32(m.gc.get(GC_BANK, 0))
        if idx == 2:
            return m.r32(PAGE_REG)
        if idx == 3:
            return m.r32(0xe464)
        if idx == 4:
            v = _u32(m.gc.get(GC_LANG, 0))
            return 1 if v == 5 else v
        if idx == 5:
            return m.r32(0xe468)
        if idx == 6:
            return m.fc[0xdc36]
        if idx == 7:
            return m.r32(0xe46c)
        if idx == 8:
            return 1
    m.prints += 1
    return 0


def set_variable(m: FieldMem, bank: int, idx: int, val: int) -> None:
    """FieldClass::SetVariable."""
    if 0 <= bank <= 4:
        base, stride = VAR_BASE[bank]
        m.w32(base + stride * m.page() + 4 * idx, val)
        return
    if bank != 5:
        return
    if idx == 0:
        m.gc[GC_BANK] = _u32(val)
    elif idx == 2:
        m.w32(PAGE_REG, val if _s32(val) < 0xff else m.r32(PAGE_DEFAULT))
    elif idx == 3:
        m.w32(0xe464, val)
    elif idx == 5:
        m.w32(0xe468, val)
    elif idx == 6:
        m.fc[0xdc36] = int(_u32(val) != 0)
    elif idx == 7:
        m.w32(0xe46c, val)


# --------------------------------------------------------------------- flags ----
def _flag_word(m: FieldMem, bank: int, n: int):
    """('fc', offset) / ('gc', offset) of flag n's word, or None (invalid bank)."""
    if 0 <= bank <= 4:
        base, stride = FLAG_BASE[bank]
        return 'fc', base + stride * m.page() + 4 * _word(n)
    if bank == 5:
        return 'gc', GC_FLAG5
    return None


def _rw(m, loc, v=None):
    kind, off = loc
    if kind == 'fc':
        if v is None:
            return m.r32(off)
        m.w32(off, v)
    else:
        if v is None:
            return _u32(m.gc.get(off, 0))
        m.gc[off] = _u32(v)


def is_flag_enabled(m: FieldMem, bank: int, n: int) -> int:
    loc = _flag_word(m, bank, n)
    if loc is None:
        m.prints += 1
        return 0
    return _rw(m, loc) >> (n & 31) & 1


def set_flag(m: FieldMem, bank: int, n: int, on: bool) -> None:
    loc = _flag_word(m, bank, n)
    if loc is None:
        return
    w = _rw(m, loc)
    _rw(m, loc, w | 1 << (n & 31) if on else w & ~(1 << (n & 31)))


def set_reference_flag(m: FieldMem, bank: int, n: int, control: int) -> None:
    """FieldClass::SetReferenceFlag: control 0 clear, 1 set, 2 toggle, other: a print."""
    if control not in (0, 1, 2):
        m.prints += 1
        return
    loc = _flag_word(m, bank, n)
    if loc is None:
        if control == 2:
            m.prints += 1
        return
    w = _rw(m, loc)
    bit = 1 << (n & 31)
    if control == 2:
        _rw(m, loc, w ^ bit)
    elif control == 1:
        _rw(m, loc, w | bit)
    else:
        _rw(m, loc, w & ~bit)


# --------------------------------------------------------------- references ----
REF_HOOKS = {4: 'GetReferenceChara', 5: 'GetReferenceParty', 6: 'GetReferenceEvent',
             7: 'GetReferenceItem', 0xb: 'GetReferenceEtc', 0xe: 'GetReferenceMapPosition',
             0x11: 'GetReferenceMap'}


def get_reference(m: FieldMem, target: int, p2: int, k: int, i: int, rand=None,
                  battle=None, areas=None) -> int:
    """FieldClass::GetReference → u32.  ``rand(n)`` = GameClass::Rand; ``battle(p2, k, i)`` =
    GetReferenceBattle; ``areas`` = the encounter-area words (FC+0xac8: 6 per area)."""
    if target == 1:
        return is_flag_enabled(m, k, i)
    if target == 2:
        return int(i != 0)
    if target == 3:
        return get_variable(m, k, i)
    if target == 8:
        return _u32(battle(p2, k, i))
    if target in (9, 10):
        return _u32(i)
    if target == 0xf:
        return _u32(_cdiv(rand((i - k) * 10), 10) + k)
    if target == 0x10:
        return _u32(k | p2 << 20 | i << 8)
    if target == 0x12:
        return _u32(areas[k + p2 * 6])
    if target in REF_HOOKS:
        m.hooks.append((REF_HOOKS[target], p2, k, i))
        return 0
    if target == 0:
        raise NotImplementedError('GetReference target 0 reads a table of the .so (s_Operators)')
    m.prints += 2
    return 0


def calculate(m: FieldMem, left: int, op: int, right: int) -> int:
    """CalculateVariable's arithmetic on u32 words (C semantics)."""
    a, b = _s32(left), _s32(right)
    if op == 0:
        return _u32(right)
    if op == 1:
        return _u32(a + b)
    if op == 2:
        return _u32(a - b)
    if op == 3:
        return _u32(a * b)
    if op in (4, 5) and b != 0:
        q = _cdiv(a, b) if not (a == -0x8000_0000 and b == -1) else a
        return _u32(q if op == 4 else a - q * b)
    if op == 6:
        return _u32(a & b)
    if op == 7:
        return _u32(a | b)
    if op == 8:
        return _u32(a ^ b)
    m.prints += 1
    return 0


def set_reference_variable(m: FieldMem, bank: int, idx: int, op: int, target: int, p2: int,
                           k: int, i: int, **refs) -> None:
    """FieldClass::SetReferenceVariable: var[bank][idx] = var OP GetReference(…)."""
    left = get_variable(m, bank, idx)
    right = get_reference(m, target, p2, k, i, **refs)
    set_variable(m, bank, idx, calculate(m, left, op, right))


def check_condition(m: FieldMem, left: int, op: int, right: int) -> bool:
    """FieldClass::CheckCondition (signed compares)."""
    a, b = _s32(left), _s32(right)
    if op in (0, 1, 8):
        r = a == b
        return r if op == 0 else not r
    if op == 2:
        return b < a
    if op == 3:
        return a < b
    if op == 4:
        return b <= a
    if op == 5:
        return a <= b
    if op == 6:
        return (a & b) != 0
    if op == 7:
        return not (a == 0 and b == 0)
    m.prints += 1
    return False


def _bw(s, o):
    return struct.unpack_from('>h', s, o)[0]


def _bl(s, o):
    return struct.unpack_from('>i', s, o)[0]


def script_if(m: FieldMem, op: bytes, **refs):
    """FieldClass::ScriptIf (op 0x3d, 26 bytes).  Fills the work area FC+0xf46c.. (mask,
    left target, p2, k, i, right mask byte, right target, p2, k, i) and returns the block to
    jump to, or None when the condition holds (execution goes on)."""
    mask = op[1]

    def ind(bit, v):
        return _s32(m.r32(VAR_BASE[2][0] + 4 * v)) if mask >> bit & 1 else v
    m.w32(WORK, op[2])
    m.w32(WORK + 4, op[3])
    lp2, lk, li = ind(0, _bw(op, 4)), ind(1, _bw(op, 6)), ind(2, _bl(op, 8))
    m.w32(WORK + 8, lp2); m.w32(WORK + 12, lk); m.w32(WORK + 16, li)
    m.w32(WORK + 20, op[0xc])
    m.w32(WORK + 24, op[0xd])
    rp2, rk, ri = ind(3, _bw(op, 0xe)), ind(4, _bw(op, 0x10)), ind(5, _bl(op, 0x12))
    m.w32(WORK + 28, rp2); m.w32(WORK + 32, rk); m.w32(WORK + 36, ri)
    left = get_reference(m, op[3], lp2, lk, li, **refs)
    right = get_reference(m, op[0xd], rp2, rk, ri, **refs)
    cmp = ind(6, _bw(op, 0x16))
    target = _bw(op, 0x18)
    if 0 <= cmp <= 8:
        if check_condition(m, left, cmp, right):
            return None
    else:
        m.prints += 1
    return target
