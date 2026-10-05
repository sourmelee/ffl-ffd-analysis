"""FFL Mobile battle scripts (``bsc.dat`` in each chapter scratchpad).

Container: the Android layout (``ffd.bsc.container``) minus the bank-count word and with a
big-endian header — ``u32-BE section_offset[2]``, ``u32-BE end``; each section is the same
``u32-BE record_offset[1025]`` table and the records are byte-for-byte the Android record
format.  :func:`parse` rewrites the 12-byte header into the 16-byte Android one and reuses
the Android parser.

VM: ``c.method_785`` (decompile ``class_16``; the dispatcher the FFOracle event-op notes used
to cite).  Its operand reads, compared op by op with ``ffd.bsc.opcodes`` (jar decompile,
``tools/mobile_oracle.py`` does not run battle scripts):

* every opcode, IF sub-op (0x09), ACTION_RANDOM (0x65) and ATTACK sub-op (0x6e) reads the
  same operands as on Android, **except EFFECT 0x1b: 6 operand bytes on Mobile**
  (``spread, hit_only, kind, effect s16, p6``) — Android's 7th byte (``p7``) does not
  exist; the Android disassembler run on Mobile data swallows the next opcode;
* 0xf3 has no handler on Mobile: like every unhandled byte it ends the script (Android:
  clears a menu-state byte and continues);
* the Mobile VM has no op 0x00 handler either — it ends the script through the same
  default path (= Android END).

Confidence: HIGH for lengths (jar decompile + every retail script of the five bootable
chapters decodes to boundaries with the Mobile table); semantics as Android unless noted.
"""

from __future__ import annotations

import struct
from typing import Dict, Iterable, Optional

from ..bsc import disasm as A
from ..bsc.container import BscFile, parse_bsc
from ..bsc.opcodes import OPCODES, OpSpec

#: the Mobile opcode table: Android's with EFFECT shortened and 0xf3 removed
MOBILE_OPCODES: Dict[int, OpSpec] = dict(OPCODES)
_e = OPCODES[0x1b]
MOBILE_OPCODES[0x1b] = OpSpec(_e.op, _e.name, tuple(f for f in _e.operands if f[0] != "p7"), _e.flow,
                              _e.doc + "  [Mobile: no p7 byte — 6 operand bytes]", _e.confidence)
del MOBILE_OPCODES[0xf3]


def to_android_layout(raw: bytes) -> bytes:
    """Mobile header (3 x u32-BE) -> Android header (u32-LE count, offsets, end)."""
    o0, o1, end = struct.unpack(">3I", raw[:12])
    return struct.pack("<4I", 2, o0 + 4, o1 + 4, end + 4) + bytes(raw[12:])


def is_mobile_layout(raw: bytes) -> bool:
    """True for the Mobile header (first BE word = 12, the header size)."""
    return len(raw) >= 12 and struct.unpack(">I", raw[:4])[0] == 12


def parse(raw: bytes) -> BscFile:
    return parse_bsc(to_android_layout(raw) if is_mobile_layout(raw) else raw)


def decode_instruction(buf: bytes, pc: int) -> A.Instruction:
    """One instruction as ``c.method_785`` consumes it."""
    op = buf[pc]
    if op in (0x09, 0x65, 0x6E):
        return A.decode_instruction(buf, pc)
    spec = MOBILE_OPCODES.get(op)
    if spec is None:
        return A.Instruction(pc, op, f"END_{op:02X}", 1, {}, "end", None, buf[pc:pc + 1])
    args, end, rel_pos = A._decode_fields(buf, pc + 1, spec.operands)
    target = rel_pos + args["rel"] if rel_pos is not None else None
    return A.Instruction(pc, op, spec.name, end - pc, args, spec.flow, target, buf[pc:end])


def iter_reachable(buf: bytes, entries: Iterable[int], lo: int = 0,
                   hi: Optional[int] = None) -> Dict[int, A.Instruction]:
    """``ffd.bsc.disasm.iter_reachable`` with the Mobile decoder."""
    hi = len(buf) if hi is None else hi
    out: Dict[int, A.Instruction] = {}
    work = list(entries)
    while work:
        pc = work.pop()
        while lo <= pc < hi and pc not in out:
            ins = decode_instruction(buf, pc)
            out[pc] = ins
            if ins.target is not None:
                work.append(ins.target)
            if ins.flow in ("end", "jump"):
                break
            pc = ins.next_pc
    return out


def disassemble_script(bsc: BscFile, bank: int, script_id: int):
    """(record, entries{name: pc}, instructions{pc: Instruction}) — Mobile decoding."""
    rec = bsc.record(bank, script_id)
    if rec is None:
        return None, {}, {}
    entries = rec.entries()
    return rec, entries, iter_reachable(bsc.data, entries.values(), rec.offset + 8, rec.end)


def check_boundaries(bsc: BscFile) -> list:
    """Problems: reachable instructions overlapping each other (a decode that drifts)."""
    bad = []
    for bank in sorted(bsc.records):
        for sid in range(len(bsc.records[bank])):
            if bsc.is_empty_slot(bank, sid):
                continue
            _r, _e, ins = disassemble_script(bsc, bank, sid)
            starts = set(ins)
            for pc, i in ins.items():
                for q in range(pc + 1, pc + i.length):
                    if q in starts:
                        bad.append((bank, sid, pc, q))
                        break
    return bad
