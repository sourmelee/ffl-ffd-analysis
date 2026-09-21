"""Item parsers — mobile (BE section 4) and Android (LE section 5).

Both platforms store items in the shared namedesc record layout: a u16
count, then `name(pstr) + desc(pstr) + body[54]` per record (with 0xff
sentinel for deleted slots).

Layout match verified 2026-05-22: Potion (id 420) has byte-identical
name + desc on both platforms, with 51 out of 54 body bytes identical
(see ffd/comparison/registry.py::register_items for the field-level
delta surfaced by ComparisonTab).

History: the prior Mobile parser called ``boot_section_be(boot, 4)``,
which the helper reads as a byte-offset — that's TOC entry 1 (magic),
not §4 (items). It also assumed a 50-byte body; the real size is 54.
Together this produced garbage starting at record 1. Fixed 2026-05-22.

Mobile attribution: section identification builds on GuyPerfect's
``class_20.java`` research; see ``project_collaborators.md`` /
``ffd_boot_data_format.md`` in MEMORY for the credit graph.
"""

from __future__ import annotations

from ..boot.sections import _parse_namedesc_section


_MOBILE_ITEMS_TOC_OFFSET  = 0x10
_ANDROID_ITEMS_TOC_OFFSET = 0x14
_ITEM_BODY_SIZE = 54


def parse_items_mobile(boot: bytes):
    """Parse mobile item records from section 4 (BE TOC).

    Returns a list of {id, name, desc, body: bytes} dicts, with None
    in deleted-slot positions. Body bytes are not field-decoded here.
    """
    return _parse_namedesc_section(
        boot, _MOBILE_ITEMS_TOC_OFFSET, _ITEM_BODY_SIZE, endian="be"
    )


def parse_items_android(boot: bytes):
    """Parse Android item records from section 5 (LE TOC). Body=54 bytes."""
    return _parse_namedesc_section(
        boot, _ANDROID_ITEMS_TOC_OFFSET, _ITEM_BODY_SIZE, endian="le"
    )


# ---------------------------------------------------------------------------
# Body field decode (shared)
# ---------------------------------------------------------------------------

# Verified offsets (HIGH) traced from GameClass::LoadItemData / consumers in
# libjniproxy.so_new.c (2026-06-13, item-struct deserializer @149955):
#   body[0]       item_type   (struct-0x28)  category discriminator
#   body[1..4]    price        BE u32 (struct-0x24); body[1] is the always-0 high
#                              byte the old parser mislabelled `equip_type`.
#   body[5]       use_category (struct-0x20)  consumables: 1=HP 2=MP 3=full 5=revive
#   body[32]      primary_stat (struct+0)     weapon ATK *or* armor DEF, keyed by
#                              item_type. Verified against the "ATK n"/"DEF n"
#                              descriptions: 206/209 weapons + 164/167 armor match
#                              exactly (the few mismatches are stale desc text —
#                              the body field is the value the game actually uses).
#   body[33]      accuracy     (struct+2)     weapon hit-rate.
#
# 2026-09-21: the whole 54-byte body is now mapped by running the ORIGINAL
# GameClass::LoadItemData under the ARM oracle (tools/battle_oracle.py
# probe-loaders) and traced into its consumers (SetMemberEquipStatus,
# ChrActionMagic, the battle formulas) — docs/formats/battle_resolution.md §3.1.
# The old exploratory labels (weight/flags/element/status/hp_bonus/mp_bonus/
# use_effect/battle_flags, job_mask@49) were wrong and are replaced.
_ITEM_FIELDS = [
    # (field_name, offset, size_bytes, kind)
    ("item_type",      0,  1, "u8"),    # +0x10
    ("price",          1,  4, "u32"),   # +0x14
    ("use_category",   5,  1, "u8"),    # +0x18  menu/AI class (1 HP, 2 MP, 3 both, 5 revive, 6 cure)
    ("ability",        6,  1, "u8"),    # +0x19
    ("field_event",    7,  2, "u16"),   # +0x1a  field use: CallItemEvent(value - 1) (0 = none)
    ("use_magic",      9,  2, "u16"),   # +0x1c  magic id executed when used (ChrActionMagic)
    ("item_power",    11,  1, "u8"),    # +0x1e  stat for formula-1/2 magic cast from the item
    ("target_class",  12,  1, "u8"),    # +0x1f  menu target class when used (SelectItem → StartSelectTarget;
                                        #        5 single ally-type consumables, 2 Last Elixir)
    ("use_flags",     13,  2, "u16"),   # +0x20  bit2 battle Item/W-Item list (non-equipment only),
                                        #        bit6 Throw list, bit7/bit8 debug-command filters,
                                        #        bit4 consumed on field use, bit5 field event item,
                                        #        bit9 special field use (Memory, map, …) —
                                        #        MakeListToCommand / ItemFunc (battle_resolution.md §10.2)
    ("magic_alt3",    15,  2, "u16"),   # +0x22  magic id for action type 3
    ("magic_alt4",    17,  2, "u16"),   # +0x24  magic id for action type 4
    ("item_flags",    19,  2, "u16"),   # +0x26  bit1 two-handable, bit2 dual-wieldable, bit3 cannot be sold,
                                        #        bit4 sells for 1 gil (shops.md), bit5 ranged,
                                        #        bit6 (item use) BattleClass+0x7df0|=2, bit11 heal-on-hit,
                                        #        bit12 drain-on-hit, bit13 no row penalty (worn),
                                        #        bit14 draws random targets (worn), bit15 break damage limit
    ("element",       21,  1, "u8"),    # +0x28 weapon element  AND +0x29 armour weakness (same byte)
    ("elem_half",     22,  1, "u8"),    # +0x2a
    ("elem_null",     23,  1, "u8"),    # +0x2b
    ("elem_absorb",   24,  1, "u8"),    # +0x2c
    ("status_mask",   25,  2, "u16"),   # +0x2e weapon on-hit status / armour status immunity
    ("add_status_rate", 27, 1, "u8"),   # +0x30 weapon on-hit chance (Rand(99) < rate)
    ("race",          28,  1, "u8"),    # +0x31 weapon race-killer / armour race-resist
    ("auto_status",   29,  3, "u24"),   # +0x34 timed statuses always on (b29..30 BE | b31<<16)
    ("primary_stat",  32,  1, "u8"),    # +0x38 weapon ATK / armour DEF / Memory points (use_category 17)
    ("accuracy",      33,  1, "u8"),    # +0x3a weapon hit% / armour EVASION
    ("mdef",          34,  1, "u8"),    # +0x3c armour magic defence
    ("mevade",        35,  1, "u8"),    # +0x3e armour magic evasion
    ("str_bonus",     36,  1, "s8"),    # +0x40..+0x48 stat bonuses (signed)
    ("spd_bonus",     37,  1, "s8"),
    ("vit_bonus",     38,  1, "s8"),
    ("int_bonus",     39,  1, "s8"),
    ("mnd_bonus",     40,  1, "s8"),
    ("mod_type",      41,  1, "u8"),    # +0x4a member modifier block index
    ("mod_value",     42,  1, "u8"),    # +0x4c
    ("job_mask",      51,  3, "u24"),   # +0x5c b51..52 BE | b53<<16
]

# item_type → equip category
_WEAPON_TYPES = range(1, 16)      # 1..15 weapon classes
_ARMOR_TYPES  = range(16, 24)     # 16 shield, 17..19 head, 20..22 body, 23 accessory


def _read_int(body, off, size):
    raw = body[off:off + size]
    if len(raw) < size:
        return 0
    return int.from_bytes(raw, "big", signed=False)


def decode_item_body(body, endian=None):
    """Decode the 54-byte item body to a flat field dict.

    The `endian` kwarg is retained for back-compat with callers that pass
    'be' or 'le', but is IGNORED -- multi-byte fields inside the item
    body are big-endian on both platforms. (Verified 2026-05-22 by
    checking item bodies across all 640 records; re-confirmed 2026-06-13
    against the engine's own little-/big-endian reads in LoadItemData.)

    `attack`/`defense` are the same on-disk field (``primary_stat`` = body[32]),
    surfaced under the item's equip category so callers (ComparisonTab, the
    FFSmith bake) can read whichever they expect.
    """
    out = {}
    for name, off, size, kind in _ITEM_FIELDS:
        if kind == "u8":
            out[name] = body[off] if off < len(body) else 0
        elif kind == "s8":
            v = body[off] if off < len(body) else 0
            out[name] = v - 256 if v & 0x80 else v
        elif kind == "u24":
            out[name] = _read_int(body, off, 2) | ((body[off + 2] if off + 2 < len(body) else 0) << 16)
        else:
            out[name] = _read_int(body, off, size)
    t = out.get("item_type", 0)
    ps = out.get("primary_stat", 0)
    out["attack"]  = ps if t in _WEAPON_TYPES else 0
    out["defense"] = ps if t in _ARMOR_TYPES  else 0
    # Memory items (use_category 17): points one item moves into a Recollect stat
    # on the Memory screen (MenuClass::GetItemMemoryParam reads struct +0x38).
    out["memory_points"] = ps if out.get("use_category") == 17 else 0
    return out
