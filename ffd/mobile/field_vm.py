"""FFL Mobile field event VM — the data layer (variables, flags, references, conditions)
and the data / flow opcodes, transcribed from the jar (``i`` = decompile ``class_10``).

=====================  ==========================  ======================================
model                  jar                         Android counterpart (``ffd.field``)
=====================  ==========================  ======================================
:meth:`MField.get_var` ``i.method_394``            ``vm_vars.get_variable``
:meth:`MField.set_var` ``i.method_395``            ``vm_vars.set_variable``
:meth:`MField.flag`    ``i.method_396``            ``vm_vars.is_flag_enabled``
:meth:`MField.set_flag` ``i.method_393``           ``vm_vars.set_flag``
:func:`reference_flag` ``i.method_404``            ``vm_vars.set_reference_flag``
:func:`get_reference`  ``i.method_407``            ``vm_vars.get_reference``
:func:`calculate`      ``i.method_405`` (ops)      ``vm_vars.calculate``
:func:`check`          ``i.method_414``            ``vm_vars.check_condition``
:func:`run_op`         ``i.method_482`` cases      ``vm_ops.run_vm_op`` / ``script_if``
=====================  ==========================  ======================================

Memory (all ``int[]`` statics of ``i``; no pages — the Android port multiplies banks 1, 3
and 4 by six chapter pages):

====  ========================  ===================
bank  flags (words)             variables
====  ========================  ===================
0     ``i.v`` (4)               ``i.A`` (128)
1     ``i.x`` (16)              ``i.C`` (80)
2     ``i.w`` (3)               ``i.B`` (32; the indirect-operand bank)
3     ``i.y`` (16)              ``i.D`` (24)
4     ``i.z`` (1)               ``i.E`` (8)
5     ``j.field_990`` (1 word)  0 ``j.field_987``, 1 ``j.field_988`` (both start at the
                                chapter's value ``j.field_931``; 988 is kept in the
                                scratchpad header); other indices read 0
====  ========================  ===================

Mobile vs Android: same arithmetic, conditions, ScriptIf layout and GetReference target
numbering (1 flag, 2 bool, 3 variable, 9/10 immediate, 15 random, 16 packed, 18 encounter
area); Mobile target 0 reads the constant table ``{0..9}`` (Android: an .so table the
FFOracle model leaves open); bank 5 differs completely (Android: story bank, page register,
scenario, language ...).  Out-of-range indices raise ``IndexError`` where Java throws
``ArrayIndexOutOfBoundsException``.
"""

from __future__ import annotations

from typing import List, Optional

from .rng import JavaRandom, rand as _jrand

VAR_SIZES = {0: 128, 1: 80, 2: 32, 3: 24, 4: 8}
FLAG_WORDS = {0: 4, 1: 16, 2: 3, 3: 16, 4: 1}
#: obfuscated statics of ``i`` per bank (variables, flags)
VAR_STATICS = {0: "A:[I", 1: "C:[I", 2: "B:[I", 3: "D:[I", 4: "E:[I"}
FLAG_STATICS = {0: "v:[I", 1: "x:[I", 2: "w:[I", 3: "y:[I", 4: "z:[I"}
CONSTANTS = tuple(range(10))                     # i.field_371


def s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def jdiv(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return s32(q if (a >= 0) == (b >= 0) else -q)


def jmod(a: int, b: int) -> int:
    return s32(a - jdiv(a, b) * b)


def _idx(arr, i):
    if not 0 <= i < len(arr):
        raise IndexError(f"index {i} (ArrayIndexOutOfBoundsException, length {len(arr)})")
    return i


class MField:
    """The statics the data layer reads and writes."""

    def __init__(self, rng: Optional[JavaRandom] = None):
        self.vars = {b: [0] * n for b, n in VAR_SIZES.items()}
        self.flags = {b: [0] * n for b, n in FLAG_WORDS.items()}
        self.g5_vars = [0, 0]                    # j.field_987, j.field_988
        self.g5_flags = 0                        # j.field_990
        self.members: List[dict] = []            # j.a:[Lm; (class_20.field_993)
        self.areas: List[int] = []               # i.d:[I (field_297): 6 words per encounter area
        self.gil = [0, 0]                        # j.E:[I (field_999) per party side
        self.side = 0                            # j.aB:I (field_1006)
        self.gil_max = 99999999                  # j.ax:I (field_986)
        self.shop = {"type": 0, "title": 0, "count": 0, "ids": [0] * 16}   # j.field_925 .. 928
        self.rng = rng or JavaRandom(0)

    def add_gil(self, v: int):
        """``j.method_893`` -> ``method_892``: gil = clamp(gil + v, 0, max) (Java int sum)."""
        self.gil[self.side] = min(max(s32(self.gil[self.side] + v), 0), self.gil_max)

    def rand(self, n: int) -> int:
        return _jrand(self.rng, n)

    # variables -----------------------------------------------------------
    def get_var(self, bank: int, i: int) -> int:
        if 0 <= bank <= 4:
            a = self.vars[bank]
            return a[_idx(a, i)]
        if bank == 5 and i in (0, 1):
            return self.g5_vars[i]
        return 0

    def set_var(self, bank: int, i: int, v: int):
        if 0 <= bank <= 4:
            a = self.vars[bank]
            a[_idx(a, i)] = s32(v)
        elif bank == 5 and i in (0, 1):
            self.g5_vars[i] = s32(v)

    # flags ---------------------------------------------------------------
    def _word(self, bank: int, n: int) -> int:
        if 0 <= bank <= 4:
            a = self.flags[bank]
            return a[_idx(a, jdiv(n, 32))]
        if bank == 5:
            return self.g5_flags
        return 0

    def flag(self, bank: int, n: int) -> int:
        """``method_396``: bit ``n % 32`` (Java remainder; the shift masks it) of word ``n / 32``."""
        return int(self._word(bank, n) >> (jmod(n, 32) & 31) & 1)

    def set_flag(self, bank: int, n: int, on: bool):
        bit = 1 << (jmod(n, 32) & 31)
        if 0 <= bank <= 4:
            a = self.flags[bank]
            w = _idx(a, jdiv(n, 32))
            a[w] = s32(a[w] | bit) if on else s32(a[w] & ~bit)
        elif bank == 5:
            self.g5_flags = s32(self.g5_flags | bit) if on else s32(self.g5_flags & ~bit)


def reference_flag(f: MField, bank: int, n: int, control: int):
    """``method_404``: control 0 clear, 1 set, 2 toggle; anything else nothing."""
    if control == 0:
        f.set_flag(bank, n, False)
    elif control == 1:
        f.set_flag(bank, n, True)
    elif control == 2:
        f.set_flag(bank, n, f.flag(bank, n) != 1)


#: GetReference target 4 (member) groups -> ``method_401`` codes by sub index
_MEMBER_CODES = {0: (0, 1), 1: (19, 20, 21), 2: tuple(range(2, 19)), 4: (22, 23, 24, 25, 26), 6: (28, 27)}


def member_value(f: MField, member: int, code: int, sub: int = 0) -> int:
    """``method_401``: one member attribute (0 outside members 0..19)."""
    if not 0 <= member < 20:
        return 0
    m = f.members[member]
    t = m["field_212"]
    table = {0: lambda: m["field_172"], 1: lambda: 0, 2: lambda: m["field_200"] + 1, 3: lambda: t[0],
             4: lambda: t[1], 5: lambda: m["field_201"], 6: lambda: m["field_202"], 7: lambda: t[7],
             8: lambda: t[8], 9: lambda: t[9], 10: lambda: t[10], 11: lambda: t[11], 12: lambda: t[12],
             13: lambda: t[2], 14: lambda: t[4], 15: lambda: t[6], 16: lambda: t[5], 17: lambda: t[3],
             18: lambda: m["field_203"], 19: lambda: m["field_197"][m["field_176"]], 20: lambda: m["field_176"],
             21: lambda: m["field_199"][m["field_176"]], 22: lambda: m["field_181"][0],
             23: lambda: m["field_181"][1], 24: lambda: m["field_181"][2], 25: lambda: m["field_181"][3],
             26: lambda: m["field_181"][4], 27: lambda: m["field_208"],
             29: lambda: m["field_232"][sub]}
    fn = table.get(code)
    if code == 28:
        raise NotImplementedError("member code 28 = j.method_991 (party slot) — not modelled")
    return fn() if fn else 0


def get_reference(f: MField, target: int, p2: int, k: int, i: int) -> int:
    """``method_407`` for the targets the model covers (others raise NotImplementedError)."""
    if target == 0:
        return CONSTANTS[_idx(CONSTANTS, i)]
    if target == 1:
        return f.flag(k, i)
    if target == 2:
        return int(i != 0)
    if target == 3:
        return f.get_var(k, i)
    if target == 4:
        if k == 3:
            return member_value(f, p2, 29, i)
        if k == 5:
            raise NotImplementedError("member group 5 = ability learned (j.method_1008)")
        codes = _MEMBER_CODES.get(k)
        if codes is None or not 0 <= i < len(codes):
            return 0
        return member_value(f, p2, codes[i])
    if target in (9, 10):
        return i
    if target == 15:
        return s32(k + jdiv(f.rand(mul(s32(i - k), 10)), 10))
    if target == 16:
        return s32(k | i << 8 | p2 << 20)
    if target == 18:
        a = f.areas
        return a[_idx(a, s32(p2 * 6 + k))]
    if target in (12, 13) or target > 18:
        return 0
    raise NotImplementedError(f"GetReference target {target} not modelled (party / NPC / item / map)")


def mul(a: int, b: int) -> int:
    return s32(a * b)


def calculate(left: int, op: int, right: int) -> int:
    """``method_405``'s arithmetic: 0 set, 1 +, 2 -, 3 *, 4 /, 5 %, 6 &, 7 |, 8 ^ (Java int);
    / and % by 0 and unknown ops give 0."""
    a, b = s32(left), s32(right)
    if op == 0:
        return b
    if op == 1:
        return s32(a + b)
    if op == 2:
        return s32(a - b)
    if op == 3:
        return mul(a, b)
    if op == 4:
        return jdiv(a, b) if b else 0
    if op == 5:
        return jmod(a, b) if b else 0
    if op == 6:
        return s32(a & b)
    if op == 7:
        return s32(a | b)
    if op == 8:
        return s32(a ^ b)
    return 0


def check(left: int, op: int, right: int) -> bool:
    """``method_414``: 0 ==, 1 !=, 2 >, 3 <, 4 >=, 5 <=, 6 & != 0, 7 | != 0, 8 ^ != 0; else false."""
    a, b = s32(left), s32(right)
    return {0: a == b, 1: a != b, 2: a > b, 3: a < b, 4: a >= b, 5: a <= b,
            6: (a & b) != 0, 7: (a | b) != 0, 8: (a ^ b) != 0}.get(op, False)


def _s16(b, p):
    return int.from_bytes(b[p:p + 2], "big", signed=True)


def _s32b(b, p):
    return int.from_bytes(b[p:p + 4], "big", signed=True)


def _ind(f: MField, on: bool, v: int) -> int:
    """``method_406``: a bank-2 variable index when ``on``."""
    return f.get_var(2, v) if on else v


def _mask_values(f: MField, op: bytes, start: int, n: int, width: int) -> List[int]:
    """``method_485``: mask byte at ``start``, then n u8 (width 1) / s16 (width 2) values."""
    mask = op[start]
    p = start + 1
    out = []
    for k in range(n):
        v = op[p] if width == 1 else _s16(op, p)
        p += width
        out.append(_ind(f, bool(mask >> k & 1), v))
    return out


def run_op(f: MField, op: bytes, frame: List[int]):
    """Execute one data / flow command; ``frame`` = the interpreter int[17]
    ([4..6] jump request (kind, target, if-target), [11..13] wait request, [14..16] mode request).

    Covered: 0x03 SetReferenceVariable, 0x04 SetReferenceFlag, 0x07 AddMoney, 0x3d ScriptIf,
    0x4f OpenShop (state + wait / mode request; ``frame`` needs 17 words), 0x3f Jump, 0x40 RandomJump, 0x6b BulkSetVars.
    """
    code = op[0]
    if code == 0x03:
        target, mask = op[1], op[2]
        vals, p = [], 3
        for k in range(6):
            if k == 5:
                v = _s32b(op, p)
                p += 4
            else:
                v = _s16(op, p)
                p += 2
            vals.append(_ind(f, bool(1 << k & mask), v))
        bank, idx, calc, p2, kk, ii = vals
        left = f.get_var(bank, idx)
        right = get_reference(f, target, p2, kk, ii)
        f.set_var(bank, idx, calculate(left, calc, right))
    elif code == 0x04:
        bank, n, control = _mask_values(f, op, 1, 3, 2)
        reference_flag(f, bank, n, control)
    elif code == 0x07:
        f.add_gil(_ind(f, op[1] != 0, _s32b(op, 2)))
    elif code == 0x3d:
        mask = op[1]
        bit = 0
        p = 2
        refs = []
        for _ in range(2):
            kind, target = op[p], op[p + 1]
            p += 2
            vals = []
            for j in range(3):
                on = bool(mask >> bit & 1)
                bit += 1
                if j == 2:
                    v = _s32b(op, p)
                    p += 4
                else:
                    v = _s16(op, p)
                    p += 2
                vals.append(_ind(f, on, v))
            refs.append((kind, target, vals))
        left = get_reference(f, refs[0][1], *refs[0][2])
        right = get_reference(f, refs[1][1], *refs[1][2])
        cmp = _ind(f, bool(mask >> bit & 1), _s16(op, p))
        target = _s16(op, p + 2)
        if not check(left, cmp, right):
            frame[4], frame[5], frame[6] = 0, 0, target
    elif code == 0x3f:
        frame[4], frame[5], frame[6] = 1, _s16(op, 1), 0
    elif code == 0x40:
        r = f.rand(op[1])
        frame[4], frame[5], frame[6] = 1, _s16(op, 2 + (r << 1)), 0
    elif code == 0x4f:
        from .shops import parse_shop
        f.shop = parse_shop(op)
        frame[11], frame[12], frame[13] = 1, 20, 0          # wait kind 20 (menu)
        frame[14], frame[15], frame[16] = 1, 0x30002, 1     # next mode: the shop menu
    elif code == 0x6b:
        bank, n = op[1], op[2]
        p = 3
        for _ in range(n):
            f.set_var(bank, _s16(op, p), _s32b(op, p + 2))
            p += 6
    else:
        raise NotImplementedError(f"op {code:#04x} not covered by the data-layer model")
