"""``bsc.dat`` container: banks -> script records -> entry points.

Layout (HIGH — ``BattleClass::StartBattleScript`` / ``IsBattleScriptEnable`` /
``InitBtl``; every access validated against the retail file)::

    file:     u32-LE bank_count  (retail: 2)
              u32-LE section_offset[bank_count]
              u32-LE end_offset  (== file size; not read by the engine)
    section:  u32-BE record_offset[1025]   (relative to the section start;
              the first offset == 4*count == table byte length)
    record:   s16-BE hook[4]      (relative to the hook's OWN address;
                                   negative = hook absent)
              ...main body starts at record+8...

The engine reads the section pointer as a *native* (little-endian) int
(``*(int*)(buf + 4 + bank*4)``) but everything inside a section is big-endian
(``GetBuffToLong`` / ``GetBuffToWord``, the latter sign-extending).

Entry selection (``StartBattleScript(bank, actor, mode, id)``)::

    mode 100 or 4  -> record + 8                  (main body)
    mode 0..3      -> record + 2*mode + hook[mode] (hook absent -> no script)
    mode 4 is rewritten to 2 when BTLACT+0xb4 bit 0x400 is set.

Mode meanings, from the call sites:

    0   "init"    — InitBtl: formation script hook 0 for each actor;
                    BattleScaduleMain: each actor's own script hook 0, once.
    1   "counter" — CheckCounter: actor was hit (BTLACT+0xbc bit 23) by an
                    opposing-side attacker.
    2   "confused"— mode-4 turn while BTLACT+0xb4 bit 0x400 (Confuse) is set.
                    CheckEnemyAutoAction only lets a confused enemy reach its
                    script when hook 2 exists; otherwise it auto-attacks
                    (70 % own side / 30 % party). Bit 0x200 (Berserk) always
                    auto-attacks the party.
    3   "death"   — CheckDeadScript / BattleScaduleMain: BTLACT+0xbc bit 28.
    4   "turn"    — the actor's ATB turn (enemies: BattleScaduleMain ready
                    queue; also CheckPlayerAutoCommand, ChrActionStart,
                    ChrActionMagic with bank 1). Bank 0 mode 4 bumps the
                    actor's turn counter BTLACT+0x19c (= BSC param 0).
    100 "monitor" — BattleScaduleMain: the formation script's main body,
                    started every scheduler pass while no other script runs.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional

#: Names for the four hooks + main body, indexed by StartBattleScript mode.
ENTRY_NAMES = {0: "init", 1: "counter", 2: "confused", 3: "death", 4: "main"}

#: Number of script slots per bank in the retail file.
RETAIL_SLOTS = 1025


@dataclass
class BscRecord:
    bank: int
    script_id: int
    offset: int                 # absolute file offset of the record header
    end: int                    # absolute offset of the next distinct record
    hooks: List[int]            # raw s16 hook values (negative = absent)
    shared_ids: List[int] = field(default_factory=list)  # other ids -> same record

    # NOTE on empty slots: the retail compiler writes an unused slot as a
    # zero-length record, i.e. offset[i] == offset[i+1].  The engine cannot
    # tell the difference and would execute the *following* record, so an
    # empty slot is an alias of the next non-empty record (see
    # BscFile.is_empty_slot).  Retail bank 0 empties: 245, 384-387 (Soldier
    # 1-4; never placed in any formation), 645-999.

    def entry(self, mode: int) -> Optional[int]:
        """Absolute entry PC for ``mode`` (0..4 / 100), or None if absent."""
        if mode in (4, 100):
            return self.offset + 8
        if 0 <= mode <= 3:
            h = self.hooks[mode]
            if h < 0:
                return None
            return self.offset + 2 * mode + h
        raise ValueError(f"unknown mode {mode}")

    def entries(self) -> Dict[str, int]:
        out = {}
        for m in range(4):
            e = self.entry(m)
            if e is not None:
                out[ENTRY_NAMES[m]] = e
        out["main"] = self.offset + 8
        return out

    def is_trivial(self, data: bytes) -> bool:
        """All hooks absent and the main body is a bare END (00/FF)."""
        return all(h < 0 for h in self.hooks) and data[self.offset + 8] in (0x00, 0xFF)


@dataclass
class BscFile:
    data: bytes
    bank_offsets: List[int]
    end_offset: int
    # (bank, id) -> record ; None when the slot points past the section end
    records: Dict[int, List[Optional[BscRecord]]]
    raw_offsets: Dict[int, List[int]] = field(default_factory=dict)

    def record(self, bank: int, script_id: int) -> Optional[BscRecord]:
        recs = self.records.get(bank)
        if recs is None or not (0 <= script_id < len(recs)):
            return None
        return recs[script_id]

    def is_empty_slot(self, bank: int, script_id: int) -> bool:
        """True when the slot is zero-length (aliases the next record)."""
        offs = self.raw_offsets.get(bank, [])
        if not (0 <= script_id < len(offs)):
            return True
        s, e = self.section_bounds(bank)
        if offs[script_id] >= e - s:
            return True
        nxt = offs[script_id + 1] if script_id + 1 < len(offs) else e - s
        return nxt == offs[script_id]

    def section_bounds(self, bank: int):
        start = self.bank_offsets[bank]
        end = (self.bank_offsets[bank + 1]
               if bank + 1 < len(self.bank_offsets) else self.end_offset)
        return start, end

    def distinct_records(self, bank: int) -> List[BscRecord]:
        seen, out = set(), []
        for r in self.records.get(bank, []):
            if r is not None and r.offset not in seen:
                seen.add(r.offset)
                out.append(r)
        return out


def _s16(data: bytes, p: int) -> int:
    return struct.unpack_from(">h", data, p)[0]


def parse_bsc(data: bytes) -> BscFile:
    """Parse the ``bsc.dat`` container (no instruction decoding)."""
    if len(data) < 8:
        raise ValueError("bsc.dat too short")
    n_banks = struct.unpack_from("<I", data, 0)[0]
    if not (1 <= n_banks <= 16):
        raise ValueError(f"implausible bank count {n_banks}")
    offs = [struct.unpack_from("<I", data, 4 + 4 * i)[0] for i in range(n_banks)]
    end = struct.unpack_from("<I", data, 4 + 4 * n_banks)[0]
    if end != len(data):
        # Not engine-checked; kept as a soft invariant of the retail asset.
        end = min(end, len(data)) if end else len(data)
    bounds = offs + [end]
    records: Dict[int, List[Optional[BscRecord]]] = {}
    raw: Dict[int, List[int]] = {}
    for b in range(n_banks):
        s, e = bounds[b], bounds[b + 1]
        first = struct.unpack_from(">I", data, s)[0]
        if first % 4 or first == 0 or s + first > e:
            raise ValueError(f"bank {b}: bad record table (first={first})")
        count = first // 4
        rel = [struct.unpack_from(">I", data, s + 4 * i)[0] for i in range(count)]
        raw[b] = rel
        valid = sorted({o for o in rel if o < e - s})
        next_of = {o: (valid[i + 1] if i + 1 < len(valid) else e - s)
                   for i, o in enumerate(valid)}
        by_off: Dict[int, BscRecord] = {}
        # Owner of an offset = the slot whose successor offset differs (the
        # non-empty one); empty slots before it become its shared_ids.
        for sid, o in enumerate(rel):
            if o >= e - s:
                continue
            nxt = rel[sid + 1] if sid + 1 < count else e - s
            if nxt != o and o not in by_off:
                p = s + o
                hooks = [_s16(data, p + 2 * k) for k in range(4)]
                by_off[o] = BscRecord(b, sid, p, s + next_of[o], hooks)
        lst: List[Optional[BscRecord]] = []
        for sid, o in enumerate(rel):
            rec = by_off.get(o) if o < e - s else None
            if rec is not None and rec.script_id != sid:
                rec.shared_ids.append(sid)
            lst.append(rec)
        records[b] = lst
    return BscFile(data, offs, end, records, raw)
