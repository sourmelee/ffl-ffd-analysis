"""FFL Mobile random numbers — ``java.util.Random`` and ``GameClass.Rand``.

The Mobile game draws every random number through **one** static
``java.util.Random`` (``j.a:Ljava/util/Random;``, decompile
``class_20.field_1035``), created unseeded (``new Random()`` = wall-clock seed
on the phone). The only consumer is (HIGH, JVM-oracle verified)::

    Rand(n) = 0                                        if n == 0
            = abs(((rng.nextInt() & 0x7fffffff) >> 1) % n)   otherwise

(``j.g(I)I`` / ``class_20.method_1055``). Note the ``>> 1``: only 30 random
bits reach the modulo, unlike Android's ``(rand() & 0x7fffffff) % n``
(``GameClass::Rand``). With a seed the Mobile sequence is therefore exactly
reproducible, which Android's is not.
"""

from __future__ import annotations

_MULT = 0x5DEECE66D
_ADD = 0xB
_MASK = (1 << 48) - 1


class JavaRandom:
    """Bit-exact ``java.util.Random`` (the JDK's 48-bit LCG)."""

    def __init__(self, seed: int):
        self.seed = (seed ^ _MULT) & _MASK
        self.draws = 0

    def next_bits(self, bits: int) -> int:
        self.seed = (self.seed * _MULT + _ADD) & _MASK
        v = self.seed >> (48 - bits)
        if v >= 1 << (bits - 1):          # signed 32-bit result
            v -= 1 << bits
        return v

    def next_int(self) -> int:
        """``nextInt()`` — a signed 32-bit int."""
        self.draws += 1
        return self.next_bits(32)


def rand(rng: JavaRandom, n: int) -> int:
    """``GameClass.Rand(n)`` of the Mobile game (``j.g(I)I``).

    Java's ``%`` takes the dividend's sign and the dividend is never negative
    here, so the result is ``x mod |n|`` for any non-zero ``n``.
    """
    if n == 0:
        return 0
    x = (rng.next_int() & 0x7FFFFFFF) >> 1
    return x % abs(n)
