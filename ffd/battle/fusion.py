"""Fusion (F-Abilities): the boot_data table ``GameClass::LoadFusionData`` reads and the
battle-side record the original keeps (``*(GameClass+0x4ddf8)``, count ``+0x4ddf0``).

File layout (HIGH, decompile of LoadFusionData + retail decode): the section whose LE offset
is at boot_data +0x1c (TOC entry 7) starts with a BE s16 count, then ``count`` records of
9 bytes, big-endian::

    +0 s16 result spell (magic id)     +2 u8 chance (Rand(256) < chance)
    +3 u8 component A type             +4 s16 component A id
    +6 u8 component B type             +7 s16 component B id

Component types: 1 = a command ability (the command id, BTLACT +0x418), 2 = a spell
(magic id, +0x46c).  Retail: 50 records, record 0 a dummy (spell 0, chance 0); results are
the Transfusion-category spells 155..203.  In memory each record is 0xc bytes of s16
(result, chance in the low byte, A type, A id, B type, B id).  The roll itself is
``ffd.battle.action.check_invoke_fusion`` (battle_resolution.md §8.12, ARM-verified)."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import List

RECORD_SIZE = 9
TYPE_NAMES = {1: 'command', 2: 'magic'}


@dataclass
class FusionRecord:
    index: int
    magic: int
    chance: int
    a_type: int
    a_id: int
    b_type: int
    b_id: int

    def as_battle(self) -> tuple:
        """The tuple ``Battle.fusions`` holds."""
        return (self.magic, self.chance, self.a_type, self.a_id, self.b_type, self.b_id)


def decode_fusion_body(b: bytes) -> dict:
    """One 9-byte record → fields (Data Browser)."""
    magic, chance, ta, ia, tb, ib = struct.unpack('>hBBhBh', bytes(b[:RECORD_SIZE]))
    return {'magic': magic, 'chance': chance, 'chance_pct': round(chance * 100 / 256, 2),
            'a_type': TYPE_NAMES.get(ta, ta), 'a_id': ia, 'b_type': TYPE_NAMES.get(tb, tb), 'b_id': ib}


def fusion_bodies(boot: bytes) -> List[bytes]:
    off = struct.unpack_from('<i', boot, 0x1c)[0]
    n = struct.unpack_from('>h', boot, off)[0]
    return [bytes(boot[off + 2 + RECORD_SIZE * i: off + 2 + RECORD_SIZE * (i + 1)]) for i in range(max(0, n))]


def parse_fusions(boot: bytes) -> List[FusionRecord]:
    out = []
    for i, b in enumerate(fusion_bodies(boot)):
        magic, chance, ta, ia, tb, ib = struct.unpack('>hBBhBh', b)
        out.append(FusionRecord(i, magic, chance, ta, ia, tb, ib))
    return out
