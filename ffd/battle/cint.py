"""C 32-bit integer semantics used by the FFD battle code (ARM64, ``int``).

Every helper returns a Python int in the signed 32-bit range, so a model can be
compared byte-for-byte with the original machine code (tools/battle_oracle.py).
"""

from __future__ import annotations

M32 = 0xFFFFFFFF


def s32(v: int) -> int:
    """Wrap to signed 32-bit."""
    v &= M32
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def u32(v: int) -> int:
    return v & M32


def cdiv(a: int, b: int) -> int:
    """C ``int / int`` (truncates toward zero)."""
    q = abs(a) // abs(b)
    return s32(q if (a >= 0) == (b >= 0) else -q)


def asr(a: int, n: int) -> int:
    """Arithmetic shift right of a signed 32-bit value (floors)."""
    return s32(a) >> n


def lsr(a: int, n: int) -> int:
    """Logical shift right of the 32-bit pattern."""
    return (a & M32) >> n


def bit(v: int, n: int) -> int:
    return (v >> n) & 1


def half_over(v: int, cap: int) -> int:
    """``(v - cap) >> 1 + cap`` as the game computes it (unsigned shift)."""
    return s32(lsr(v - cap, 1) + cap)


def param_limit_adjust(v: int) -> int:
    """GameClass::CalcParamLimitAdjust fx:~: stats above 99 count half."""
    return half_over(v, 100) if v > 99 else v
