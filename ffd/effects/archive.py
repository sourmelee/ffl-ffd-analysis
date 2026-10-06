"""Android battle-effect archives — ``btlefc_sp.dat`` / ``btlanm_sp.dat`` — read, edit, write.

Both files are the same bank/entry archive (little-endian):

    i32 bank count, bank count × i32 bank offset (from the file start), i32 file size
    bank: i32 entry count, count × i32 entry offset (from the bank start), i32 bank size, data

Records are not always contiguous or in entry order: a few entries share another entry's
bytes.  :class:`Archive` therefore keeps every bank's original bytes untouched and *appends*
replaced or new records at the end of their bank (4-byte aligned), so an unedited archive writes
back byte for byte and an edited one changes only the offsets it must.

:class:`EfcRecord` and :class:`AnmRecord` are the two record formats as editable structures
(``docs/formats/effects.md`` §1.1 and §4.1).  Sections are written in order, each padded to a
multiple of four bytes, exactly as the retail files are laid out, so ``parse(...).build()`` is
byte-identical for every retail record (``tests/test_effect_archive.py``).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

#: btlefc_sp value tables: section -> entry size (``docs/formats/effects.md`` §1.1)
EFC_STRIDES = {6: 24, 8: 16, 9: 16, 10: 20, 12: 24, 13: 4, 14: 12, 15: 12, 16: 4, 17: 12,
               18: 16, 19: 4, 20: 8, 22: 2}
#: kind -> content section (channel 0)
EFC_CONTENT = {1: 6, 3: 8, 4: 9, 5: 10, 7: 12}
#: channel -> value section (channels 1..7)
EFC_CHANNEL = {1: 13, 2: 14, 3: 15, 4: 18, 5: 17, 6: 16, 7: 19}


def _pad4(b: bytes) -> bytes:
    return b + bytes(-len(b) % 4)


# ---------------------------------------------------------------------- archive
class Archive:
    """A bank/entry archive with copy-on-write records."""

    def __init__(self, raw: bytes):
        self.raw = bytes(raw)
        nb = struct.unpack_from("<i", raw, 0)[0]
        offs = list(struct.unpack_from(f"<{nb}i", raw, 4)) + [struct.unpack_from("<i", raw, 4 + 4 * nb)[0]]
        self.banks: List[dict] = []
        for b in range(nb):
            bo = offs[b]
            n = struct.unpack_from("<i", raw, bo)[0]
            eo = list(struct.unpack_from(f"<{n + 1}i", raw, bo + 4))
            self.banks.append({"start": bo, "end": offs[b + 1], "offsets": eo[:n], "size": eo[n],
                               "new": {}, "added": []})

    @classmethod
    def from_file(cls, path) -> "Archive":
        with open(path, "rb") as f:
            return cls(f.read())

    # -- reading
    def bank_count(self) -> int:
        return len(self.banks)

    def entry_count(self, bank: int) -> int:
        b = self.banks[bank]
        return len(b["offsets"]) + len(b["added"])

    def record_offset(self, bank: int, entry: int) -> int:
        """Absolute offset of an *original* record in :attr:`raw`."""
        b = self.banks[bank]
        return b["start"] + b["offsets"][entry]

    def record(self, bank: int, entry: int) -> Tuple[bytes, int]:
        """``(buffer, offset)`` to read the record from (an edited record is its own buffer)."""
        b = self.banks[bank]
        n0 = len(b["offsets"])
        if entry in b["new"]:
            return b["new"][entry], 0
        if entry >= n0:
            return b["added"][entry - n0], 0
        return self.raw, self.record_offset(bank, entry)

    def is_edited(self, bank: int, entry: int) -> bool:
        b = self.banks[bank]
        return entry in b["new"] or entry >= len(b["offsets"])

    # -- editing
    def replace(self, bank: int, entry: int, data: bytes):
        b = self.banks[bank]
        n0 = len(b["offsets"])
        if entry < n0:
            b["new"][entry] = bytes(data)
        elif entry - n0 < len(b["added"]):
            b["added"][entry - n0] = bytes(data)
        else:
            raise IndexError(f"bank {bank} has no entry {entry}")

    def append(self, bank: int, data: bytes) -> int:
        """Add a record at the end of ``bank``; returns its entry index."""
        b = self.banks[bank]
        b["added"].append(bytes(data))
        return len(b["offsets"]) + len(b["added"]) - 1

    # -- writing
    def to_bytes(self) -> bytes:
        nb = len(self.banks)
        out = bytearray()
        banks_out = []
        for b in self.banks:
            n0 = len(b["offsets"])
            n = n0 + len(b["added"])
            delta = 4 * (n - n0)
            body = bytearray(self.raw[b["start"] + 4 * (n0 + 2):b["end"]])   # original data after the header
            data_off = 4 * (n + 2)                                       # where body starts in the new bank
            offs = []
            for e in range(n0):
                if e in b["new"]:
                    offs.append(None)
                else:
                    offs.append(b["offsets"][e] + delta)
            tail = bytearray()
            pos = data_off + len(body)
            pos += -pos % 4
            body += bytes(-len(body) % 4) if (b["new"] or b["added"]) else b""
            extra = []
            for e in range(n0):
                if e in b["new"]:
                    offs[e] = pos + len(tail)
                    tail += _pad4(b["new"][e])
            for rec in b["added"]:
                extra.append(pos + len(tail))
                tail += _pad4(rec)
            offs += extra
            size = data_off + len(body) + len(tail)
            if not (b["new"] or b["added"]):
                size = b["size"]
            hdr = struct.pack(f"<i{n}ii", n, *offs, size)
            banks_out.append(bytes(hdr) + bytes(body) + bytes(tail))
        head = 4 * (nb + 2)
        pos = head
        boffs = []
        for bb in banks_out:
            boffs.append(pos)
            pos += len(bb)
        out += struct.pack(f"<i{nb}ii", nb, *boffs, pos)
        for bb in banks_out:
            out += bb
        return bytes(out)


# ---------------------------------------------------------------- btlefc record
@dataclass
class EfcRecord:
    """One ``btlefc_sp.dat`` record.  ``values`` maps a value section (6..22) to its raw bytes;
    ``variants`` is section 23 (i32 count + 36 bytes per variant colour transform)."""
    duration: int = 0
    layers: List[list] = field(default_factory=list)   # [type, kind, a, b, ntracks, first, child, pad]
    tracks: List[list] = field(default_factory=list)   # [channel, nkeys, first key, nloops, first loop]
    keys: List[list] = field(default_factory=list)     # [frame, interpolation, value]
    loops: List[list] = field(default_factory=list)    # [start, end, limit]
    values: Dict[int, bytes] = field(default_factory=dict)
    variants: bytes = b"\0\0\0\0"

    @classmethod
    def parse(cls, raw: bytes, off: int = 0) -> "EfcRecord":
        sec = struct.unpack_from("<24i", raw, off)
        dur, nl = struct.unpack_from("<2i", raw, off + sec[0])
        r = cls(duration=dur)
        r.layers = [list(struct.unpack_from("<8h", raw, off + sec[1] + 16 * i)) for i in range(nl)]
        r.tracks = [list(struct.unpack_from("<5h", raw, off + sec[2] + 10 * i)) for i in range((sec[3] - sec[2]) // 10)]
        r.keys = [list(struct.unpack_from("<3h", raw, off + sec[3] + 6 * i)) for i in range((sec[4] - sec[3]) // 6)]
        r.loops = [list(struct.unpack_from("<3h", raw, off + sec[4] + 6 * i)) for i in range((sec[5] - sec[4]) // 6)]
        for s in range(5, 23):
            if sec[s + 1] > sec[s]:
                r.values[s] = bytes(raw[off + sec[s]:off + sec[s + 1]])
        nv = struct.unpack_from("<i", raw, off + sec[23])[0]
        r.variants = bytes(raw[off + sec[23]:off + sec[23] + 4 + 36 * max(nv, 0)])
        return r

    def build(self) -> bytes:
        parts = [struct.pack("<2i", self.duration, len(self.layers)),
                 b"".join(struct.pack("<8h", *L) for L in self.layers),
                 _pad4(b"".join(struct.pack("<5h", *t) for t in self.tracks)),
                 _pad4(b"".join(struct.pack("<3h", *k) for k in self.keys)),
                 _pad4(b"".join(struct.pack("<3h", *lp) for lp in self.loops))]
        for s in range(5, 23):
            parts.append(_pad4(self.values.get(s, b"")))
        parts.append(self.variants)
        offs, pos = [], 96
        for p in parts:
            offs.append(pos)
            pos += len(p)
        return struct.pack("<24i", *offs) + b"".join(parts)

    # -- value tables
    def count(self, sec: int) -> int:
        return len(self.values.get(sec, b"")) // EFC_STRIDES[sec]

    def value(self, sec: int, idx: int) -> bytes:
        n = EFC_STRIDES[sec]
        return self.values[sec][n * idx:n * idx + n]

    def add_value(self, sec: int, data: bytes) -> int:
        """Append one entry to value section ``sec`` (keeping earlier indices valid)."""
        n = EFC_STRIDES[sec]
        assert len(data) == n, (sec, len(data))
        cur = self.values.get(sec, b"")
        cur += bytes(-len(cur) % n)           # the retail padding becomes a dead entry
        self.values[sec] = cur + data
        return len(cur) // n

    def layer_tracks(self, li: int) -> List[list]:
        L = self.layers[li]
        return self.tracks[L[5]:L[5] + L[4]]

    def track_keys(self, t: list) -> List[list]:
        return self.keys[t[2]:t[2] + t[1]]

    def track_loops(self, t: list) -> List[list]:
        return self.loops[t[4]:t[4] + t[3]]

    @property
    def variant_count(self) -> int:
        return struct.unpack_from("<i", self.variants, 0)[0] if len(self.variants) >= 4 else 0


# ---------------------------------------------------------------- btlanm record
@dataclass
class AnmRecord:
    """One ``btlanm_sp.dat`` record (``MtxAnmData``).  Parts are
    ``[sprite, x, y, u6, u8, orientation, colour(A, B, G, R bytes), rotation]``."""
    n_anims: int = 0
    bindings: List[Tuple[int, int]] = field(default_factory=list)
    sprites: List[list] = field(default_factory=list)   # [image, u, v, w, h]
    anims: List[list] = field(default_factory=list)     # [nkeys, first key, nloops, first loop]
    loops: List[list] = field(default_factory=list)     # [start, end, limit]
    keys: List[list] = field(default_factory=list)      # [duration, nparts, first part]
    parts: List[list] = field(default_factory=list)
    tail: bytes = b""                                    # bytes after the last part (retail padding)

    @classmethod
    def parse(cls, raw: bytes, off: int = 0, end: Optional[int] = None) -> "AnmRecord":
        sec = struct.unpack_from("<6i", raw, off)
        na, ns, ni = struct.unpack_from("<Ihh", raw, off + sec[0])
        r = cls(n_anims=na)
        r.bindings = [struct.unpack_from("<hh", raw, off + sec[0] + 8 + 4 * i) for i in range(ni)]
        r.sprites = [list(struct.unpack_from("<5h", raw, off + sec[1] + 10 * i)) for i in range(ns)]
        r.anims = [list(struct.unpack_from("<4i", raw, off + sec[2] + 16 * i)) for i in range((sec[3] - sec[2]) // 16)]
        r.loops = [list(struct.unpack_from("<3h", raw, off + sec[3] + 6 * i)) for i in range((sec[4] - sec[3]) // 6)]
        r.keys = [list(struct.unpack_from("<hhi", raw, off + sec[4] + 8 * i)) for i in range((sec[5] - sec[4]) // 8)]
        stop = end if end is not None else off + sec[5] + 20 * max((k[2] + k[1] for k in r.keys), default=0)
        n = max(0, (stop - off - sec[5]) // 20)
        for i in range(n):
            spr, x, y, u6, u8, orient = struct.unpack_from("<6h", raw, off + sec[5] + 20 * i)
            col = bytes(raw[off + sec[5] + 20 * i + 12:off + sec[5] + 20 * i + 16])
            rot = struct.unpack_from("<f", raw, off + sec[5] + 20 * i + 16)[0]
            r.parts.append([spr, x, y, u6, u8, orient, col, rot])
        if end is not None:
            r.tail = bytes(raw[off + sec[5] + 20 * n:end])
        return r

    def build(self) -> bytes:
        s0 = struct.pack("<Ihh", self.n_anims, len(self.sprites), len(self.bindings)) + \
            b"".join(struct.pack("<hh", g, e) for g, e in self.bindings)
        parts = [_pad4(s0),
                 _pad4(b"".join(struct.pack("<5h", *s) for s in self.sprites)),
                 b"".join(struct.pack("<4i", *a) for a in self.anims),
                 _pad4(b"".join(struct.pack("<3h", *lp) for lp in self.loops)),
                 b"".join(struct.pack("<hhi", *k) for k in self.keys),
                 b"".join(struct.pack("<6h", *p[:6]) + bytes(p[6]) + struct.pack("<f", p[7]) for p in self.parts)
                 + self.tail]
        offs, pos = [], 24
        for p in parts:
            offs.append(pos)
            pos += len(p)
        return struct.pack("<6i", *offs) + b"".join(parts)


def anm_record_end(arc: Archive, bank: int, entry: int) -> Optional[int]:
    """End of an original btlanm record in ``arc.raw`` when the next entry starts after it."""
    b = arc.banks[bank]
    offs = b["offsets"]
    nxt = offs[entry + 1] if entry + 1 < len(offs) else b["size"]
    if nxt <= offs[entry]:
        return None
    return b["start"] + nxt
