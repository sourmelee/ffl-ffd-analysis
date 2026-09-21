"""Job class parsers -- mobile (BE section 5) and Android (LE section 6).

Both platforms share the same record layout: u16-BE count, then
`name(pstr SJIS) + desc(pstr SJIS) + body[126]`. The Android port flips
only the outer TOC pointer; multi-byte fields inside the body remain BE
on both, matching Items and Monsters.

Mobile uses section 5 (TOC byte offset 20). The legacy comment said
"section 20" -- that was the byte offset; the section index is 5
(= 20 / 4). Behaviour was correct; only the comment was wrong.
Android uses section 6 (TOC byte offset 0x18) per ANDROID_BOOT_LOADERS.

Counts: Mobile Chapter 1 has 31 records; Android has 33. Mobile is
chapter-scoped (like chara_set / monsters) -- early chapters fill later
id slots with duplicate placeholder names until the real job appears.

Body decode is BE-on-both and now complete (2026-09-21): see the layout
table above `decode_job_body` and ffd/jobs/progression.py (typed
`JobRecord`, learn tables, AP/slot/command model).
"""

from __future__ import annotations

from ..binary import be_u32
from ..boot.sections import _parse_namedesc_section


_MOBILE_JOBS_TOC_OFFSET  = 20      # section 5 in mobile boot_data
_ANDROID_JOBS_TOC_OFFSET = 0x18    # section 6 in android boot_data
_JOB_BODY_SIZE = 126


def parse_jobs_mobile(boot: bytes):
    """Mobile section 5 job table (BE TOC).

    Returns `[{id, name, desc, body: bytes}]` matching the items/monsters
    parsers. Use `decode_job_body(body)` for the per-field decode.
    """
    return _parse_namedesc_section(
        boot, _MOBILE_JOBS_TOC_OFFSET, _JOB_BODY_SIZE, endian="be"
    )


def parse_jobs_android(boot: bytes):
    """Android section 6 job table (LE TOC). Body=126 bytes."""
    return _parse_namedesc_section(
        boot, _ANDROID_JOBS_TOC_OFFSET, _JOB_BODY_SIZE, endian="le"
    )


# ---------------------------------------------------------------------------
# Body decode (BE on both platforms)
# ---------------------------------------------------------------------------
#
# FULL layout — HIGH (2026-09-21), from GameClass::LoadJobData
# (Decomp/Functions/libjniproxy_c.c fx:133867, VA 0x3de4cc) and its consumers;
# the executable model + spec live in ffd/jobs/progression.py and
# docs/formats/job_progression.md:
#
#   b0        side_mask      struct+0x10  1 Light / 2 Dark / 3 both (vs member +0x32;
#                                         CreateJobList, IsJobAllMaster)
#   b1..b4    gfx            +0x11/+0x14/+0x12/+0x15 (legacy names sprite_ow /
#                            sprite_btl / palette_ow / palette_btl kept below; MEDIUM)
#   b5..8     equip_type_mask BE32 +0x18: seeds member +0x128, IsEquip tests
#                            bit (item_type - 1)   [legacy key "stat_a"]
#   b9..15    growth %       +0x1d..+0x23 (HP, MP, STR, SPD, VIT, INT, MND)
#   b16       equip_class    +0x1c: an item's job mask (+0x5c) must have bit b16+1
#   b17       base_slots     +0x24: ability-slot capacity before job-level gains
#   b18..23   innate         +0x25..+0x2a: built-in ability ids (0 = none)
#   b24..123  learn[20]      5 B each: s16 AP threshold (+0x2c+2k), u8 kind
#                            (+0x54+k: 1 ability, 2 magic, 3 special), s16 id (+0x68+2k)
#   b124      menu_order     +0x90: ascending job-menu sort key [legacy "equip_flags" — WRONG]
#   b125      flags          +0x91: bit0 AP/job levels, bit1 listed [legacy "move_type" — WRONG]
#
# Growth multipliers (2026-06-13): GameClass::SetJobStatus scales the shared
# level-table base: maxHP = base_hp[level] * body[9] / 100 (likewise MP / stats),
# PLUS +job_level % of that value for the member's current AP-enabled job
# (2026-09-21, ARM-verified — see progression.job_status_values).
#
# Stat derivation (2026-06-14): the five attribute percents body[11..15] all
# scale the SAME per-level base-stat byte (boot section 8 row +6) -- see
# ffd/jobs/derive.py and Python/docs/formats/jobs.md.


def decode_job_body(body: bytes) -> dict:
    if len(body) < _JOB_BODY_SIZE:
        return {}
    import struct as _struct
    learn = [_struct.unpack_from(">hBh", body, 24 + 5 * k) for k in range(20)]
    return {
        # legacy keys (graphics bytes; names kept for ComparisonTab continuity)
        "sprite_ow":   body[1],
        "sprite_btl":  body[2],
        "palette_ow":  body[3],
        "palette_btl": body[4],
        # growth multipliers (percent of the shared level-table base) -- HIGH
        "hp_pct":      body[9],
        "mp_pct":      body[10],
        "str_pct":     body[11],
        "spd_pct":     body[12],
        "vit_pct":     body[13],
        "int_pct":     body[14],
        "mnd_pct":     body[15],
        # progression / equipment fields -- HIGH (2026-09-21, LoadJobData)
        "side_mask":        body[0],
        "equip_type_mask":  be_u32(body, 5),
        "equip_class":      body[16],
        "base_slots":       body[17],
        "innate_abilities": [a for a in body[18:24] if a],
        "learn_table":      learn,        # [(ap_threshold, kind, id)] x 20
        "ap_to_master":     sum(t for t, _, _ in learn),
        "menu_order":       body[124],
        "job_flags":        body[125],
        "ap_enabled":       bool(body[125] & 1),
        # deprecated aliases of the above (old guesses; values unchanged)
        "stat_a":      be_u32(body, 5),
        "equip_flags": body[124],
        "move_type":   body[125],
        "tail":        bytes(body[16:124]),
    }
