"""A sparse little-endian address space for the menu-drawing models.

The menu draw routines read the GameClass image, its tables (jobs, abilities, magic, layout.dat,
the message tables) and strings through raw pointers.  The models read the same bytes at the same
addresses: a vector's world is a set of regions (``base`` → bytes) that the ARM oracle maps at the
same addresses, so a pointer in the image means the same thing on both sides.

``MemoryError`` is a read or write outside every region — on the device a crash (the ARM oracle
reports such a run as ``'crash'``).
"""

from __future__ import annotations

import bisect
import struct
from typing import Dict, Iterable, List, Tuple

#: where the vector worlds live (the ARM oracle maps this window)
WORLD_BASE, WORLD_SIZE = 0x5000_0000, 0x0200_0000
GC_BASE = WORLD_BASE                       # the GameClass image (g_myApplet → it)
GC_SIZE = 0x7c240
TABLE_BASE = WORLD_BASE + 0x0010_0000      # tables, strings and objects the image points at


class Mem:
    """Regions of bytes at fixed addresses."""

    def __init__(self):
        self._bases: List[int] = []
        self._bufs: List[bytearray] = []

    # ------------------------------------------------------------ regions ---
    def map(self, base: int, size_or_data) -> bytearray:
        buf = bytearray(size_or_data) if not isinstance(size_or_data, int) else bytearray(size_or_data)
        k = bisect.bisect_left(self._bases, base)
        if k < len(self._bases) and self._bases[k] == base:
            raise ValueError(f'region {base:#x} mapped twice')
        if k > 0 and self._bases[k - 1] + len(self._bufs[k - 1]) > base:
            raise ValueError(f'region {base:#x} overlaps')
        if k < len(self._bases) and base + len(buf) > self._bases[k]:
            raise ValueError(f'region {base:#x} overlaps')
        self._bases.insert(k, base)
        self._bufs.insert(k, buf)
        return buf

    def regions(self) -> Iterable[Tuple[int, bytearray]]:
        return zip(self._bases, self._bufs)

    def region(self, base: int) -> bytearray:
        return self._bufs[self._bases.index(base)]

    def copy(self) -> 'Mem':
        m = Mem()
        for b, d in self.regions():
            m.map(b, bytes(d))
        return m

    #: reads outside the regions but inside this range see zeros (the oracle maps the whole
    #: world range; only the regions carry data)
    zero_range = (0, 0)

    def _loc(self, a: int, n: int, write: bool = False) -> Tuple[bytearray, int]:
        a &= 0xFFFFFFFFFFFFFFFF
        k = bisect.bisect_right(self._bases, a) - 1
        if k >= 0:
            off = a - self._bases[k]
            buf = self._bufs[k]
            if off + n <= len(buf):
                return buf, off
        lo, hi = self.zero_range
        if not write and lo <= a and a + n <= hi:
            nxt = self._bases[k + 1] if k + 1 < len(self._bases) else hi
            if k < 0 or a >= self._bases[k] + len(self._bufs[k]):
                if a + n <= nxt:
                    return bytearray(max(n, 1)), 0
        raise MemoryError(f'access {a:#x}+{n} outside the world')

    def mapped(self, a: int, n: int = 1) -> bool:
        try:
            self._loc(a, n)
            return True
        except MemoryError:
            return False

    # ------------------------------------------------------------ reads ---
    def read(self, a: int, n: int) -> bytes:
        b, o = self._loc(a, n)
        return bytes(b[o:o + n])

    def u8(self, a: int) -> int:
        b, o = self._loc(a, 1)
        return b[o]

    def s8(self, a: int) -> int:
        v = self.u8(a)
        return v - 0x100 if v & 0x80 else v

    def u16(self, a: int) -> int:
        b, o = self._loc(a, 2)
        return struct.unpack_from('<H', b, o)[0]

    def s16(self, a: int) -> int:
        b, o = self._loc(a, 2)
        return struct.unpack_from('<h', b, o)[0]

    def u32(self, a: int) -> int:
        b, o = self._loc(a, 4)
        return struct.unpack_from('<I', b, o)[0]

    def s32(self, a: int) -> int:
        b, o = self._loc(a, 4)
        return struct.unpack_from('<i', b, o)[0]

    def u64(self, a: int) -> int:
        b, o = self._loc(a, 8)
        return struct.unpack_from('<Q', b, o)[0]

    def f32(self, a: int) -> float:
        b, o = self._loc(a, 4)
        return struct.unpack_from('<f', b, o)[0]

    def cstr(self, a: int, limit: int = 0x10000) -> bytes:
        """The NUL-terminated bytes at *a* (a NULL pointer raises, as on the device)."""
        if a == 0:
            raise MemoryError('NULL string')
        b, o = self._loc(a, 1)
        end = b.find(b'\0', o, o + limit)
        if end < 0:
            raise MemoryError(f'unterminated string at {a:#x}')
        return bytes(b[o:end])

    # ------------------------------------------------------------ writes ---
    def write(self, a: int, data: bytes) -> None:
        b, o = self._loc(a, len(data), True)
        b[o:o + len(data)] = data

    def w8(self, a: int, v: int) -> None:
        b, o = self._loc(a, 1, True)
        b[o] = v & 0xFF

    def w16(self, a: int, v: int) -> None:
        b, o = self._loc(a, 2, True)
        struct.pack_into('<H', b, o, v & 0xFFFF)

    def w32(self, a: int, v: int) -> None:
        b, o = self._loc(a, 4, True)
        struct.pack_into('<I', b, o, v & 0xFFFFFFFF)

    def w64(self, a: int, v: int) -> None:
        b, o = self._loc(a, 8, True)
        struct.pack_into('<Q', b, o, v & 0xFFFFFFFFFFFFFFFF)

    def wf32(self, a: int, v: float) -> None:
        b, o = self._loc(a, 4, True)
        struct.pack_into('<f', b, o, v)


class Pool:
    """A bump allocator over one region (the vector generator's strings and tables)."""

    def __init__(self, mem: Mem, base: int, size: int):
        self.mem, self.base, self.end = mem, base, base + size
        self.buf = mem.map(base, size)
        self.top = base

    def alloc(self, n: int, align: int = 8) -> int:
        a = (self.top + align - 1) & ~(align - 1)
        if a + n > self.end:
            raise MemoryError('pool full')
        self.top = a + n
        return a

    def put(self, data: bytes, align: int = 8) -> int:
        a = self.alloc(len(data), align)
        self.mem.write(a, data)
        return a

    def cstr(self, s: bytes) -> int:
        return self.put(bytes(s) + b'\0', 1)


# ------------------------------------------------------------------ encoding ---
def encode(mem: Mem, packed: bool = True) -> List[list]:
    """``[[base, size, data], ...]`` per region: *data* the region's bytes deflated and in
    base64 (``packed``), or the non-zero runs (``[[offset, hex], ...]``)."""
    if packed:
        import base64
        import zlib
        return [[b, len(d), base64.b64encode(zlib.compress(bytes(d), 9)).decode()] for b, d in mem.regions()]
    from ..battle.vectors import runs
    return [[b, len(d), runs(bytes(d))] for b, d in mem.regions()]


def decode(enc: List[list]) -> Mem:
    from ..battle.vectors import unruns
    m = Mem()
    for b, n, r in enc:
        if isinstance(r, str):
            import base64
            import zlib
            data = zlib.decompress(base64.b64decode(r))
            if len(data) != n:
                raise ValueError(f'region {b:#x}: {len(data)} bytes, expected {n}')
            m.map(b, data)
        else:
            m.map(b, unruns(r, n))
    return m


def diff(before: Mem, after: Mem) -> Dict[str, list]:
    """``{hex base: runs of the changed bytes}`` (each run: offset, the new bytes)."""
    from ..battle.vectors import changed
    out = {}
    for (b, d0), (_b, d1) in zip(before.regions(), after.regions()):
        c = changed(bytes(d0), bytes(d1))
        if c:
            out[f'{b:#x}'] = c
    return out


__all__ = ['Mem', 'Pool', 'encode', 'decode', 'diff', 'WORLD_BASE', 'WORLD_SIZE', 'GC_BASE',
           'GC_SIZE', 'TABLE_BASE']
