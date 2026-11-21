# Format: Items

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10; body fields re-verified 2026-06-13 from `LoadItemData`; use-effect link added 2026-09-21; **full body map and use-effect magnitudes HIGH 2026-09-21**; use flags / field event / Memory items 2026-09-22 — canonical table: `battle_resolution.md` §3.1, §7.6. Parser: `ffd/items/parser.py`. (Not in the original requested doc list — added because items are their own decoded table.)*

## Records — HIGH

boot_data Mobile **§4** (BE pointer), Android **§5** (LE pointer). Shared namedesc layout: u16 count; per record 0xff sentinel (deleted slot) OR pstr name + pstr desc + **54-byte body**. 640 records. Potion (id 420): byte-identical name+desc cross-platform; 51/54 body bytes identical (delta surfaced by ComparisonTab `register_items`).

History (Incorrect→fixed 2026-05-22): the legacy Mobile parser passed a *section index* where the helper wanted a *byte offset* (read §1 magic instead of §4 items) and assumed a 50-byte body — garbage from record 1 on.

## Body fields

*Offsets re-verified 2026-06-13 from the engine's own deserializer
`GameClass::LoadItemData` (libjniproxy.so_new.c @149955) + combat consumers.*

- off 0 `item_type` — HIGH: 0 consumable/key, 1–15 weapon classes, 16 shield, 17–19 head, 20–22 body, 23 hands/accessory (verified against 640 names).
- off 1–4 `price` — **HIGH**: BE u32 over body[1..4] (`LoadItemData` reads `CONCAT13(body[1],body[2],body[3],body[4])`). body[1] is the always-0 high byte the old parser mislabelled `equip_type`; the prior `price@2` decode was off by a byte. Confirmed by known shop prices (Potion 30 G, Hi-Potion 150 G, X-Potion 3000 G, Elixir 50000 G).
- off 5 `use_category` — HIGH (consumables): 1 = HP, 2 = MP, 3 = full, 5 = revive; **17 = Memory item** (field use opens the Memory screen, `MenuClass::ItemFunc`; 2026-09-22).
- off 7–8 `field_event` — HIGH (2026-09-22): field use calls `FieldClass::CallItemEvent(value − 1)` (0 = none); retail: Tent 1, Cottage 2, two books 3 / 5, World Map 6.
- off 13–14 `use_flags` (struct +0x20) — MEDIUM-HIGH (2026-09-22; `MakeListToCommand` ARM-verified, bit names from the retail distribution): **bit2** listed by the battle Item / W-Item commands (non-equipment only: 17 retail consumables), **bit6** listed by Throw (103 weapons), bit7/bit8 debug-command filters (two debug items), bit0 field-menu usable consumables, bit3 Tent/Cottage, bit4 consumed on field use, bit5 field event item, bit9 special field use (world map, Memory items, the book), bit11 Tent/Cottage. See `battle_resolution.md` §10.2.
- off 32 `primary_stat` — **HIGH**: the equip stat the game actually uses — **weapon ATK** for item_type 1–15, **armor DEF** for 16–23 (struct+0 in `LoadItemData`; the weapon path reads it in `CalcMagicDmg`'s `case 8` weapon branch). Verified against the localized "ATK n"/"DEF n" descriptions: **206/209 weapons + 164/167 armor match exactly**; the ~6 mismatches are stale flavour text, i.e. the body field is *more* accurate than the description. The FFSmith bake now uses this instead of the old desc-regex. FF5-PC corroborates the offset independently: FF5's `LoadItemData` (`FUN_0046b380`) reads on-disk body[32] into the in-memory item slot at `+0x18` (same byte, same meaning).
- off 33 `accuracy` — HIGH (weapons): hit-rate (struct+2).
- off 32 on **Memory items** (use_category 17) = the points one item adds on the Memory screen (`MenuClass::GetItemMemoryParam` reads struct +0x38): 437 ちいさなメモリー 3, 438 すてきなメモリー 5, 439 だいじなメモリー 10, 440 ひみつのメモリー 30. Parser field `memory_points`. They feed the Recollect stat pool — `battle_resolution.md` §10.4.
- **Every other byte is now mapped** (2026-09-21, ARM loader probe + consumers) — see `battle_resolution.md` §3.1: 6 ability, 9–10 use magic, 11 item power, **12 menu target class** (the old note's "target byte body[11]" was off by one), 15–18 alternate magic ids, 19–20 flags (two-hand / dual / ranged / heal-drain on hit / no row penalty / decoy / break limit), **21 weapon element = armour weakness (stored twice)**, 22–24 half/null/absorb, 25–26 on-hit status or status immunity, 27 on-hit chance, 28 race-killer / race-resist, 29–31 auto statuses, 33 hit % or **EVA**, 34 MDEF, 35 MEVA, 36–40 signed stat bonuses, 41–42 modifier, 51–53 job mask. The old exploratory labels (`weight`, `flags`, `element@13`, `status@14`, `hp_bonus`, `mp_bonus`, `use_effect`, `battle_flags`, `job_mask@49`) were wrong and are gone from `decode_item_body`.
- off 9–10 **`use_magic`** — **HIGH (2026-09-21)**: BE u16 = the magic record that implements the item's use effect (Potion 420 → 298, Hi-Potion → 299, X-Potion → 300, Ether → 301, Dry Ether → 302, Elixir → 303, Phoenix Down → 304; Megalixir 504 → 303 with target class body[12] = 2 instead of 5). Cross-checked from the battle side: an item that hits a monster is seen by its script as that magic id (`IF_HIT_BY effect == 303` = Elixir in Magic Pot's AI; `battle_scripts.md`).
- **Shop rules** (2026-09-22, ARM — `formats/shops.md`): buy price = `price` (body[1..4]); sell price = `price / 2`, or **1 gil when flags (body[19..20]) bit4** is set (Elixir, shuriken, price-0 accessories); **flags bit3 = cannot be sold** (price-0 legendary weapons, key items). Items of type 0x19 never enter the bag.
- Use-effect **amount** — **HIGH (2026-09-21, ARM)**: comes from the linked magic record, not the item: formula 6 in `CalcMagicDmg` computes `factor (magic body[20]) × power (magic body[19])`; the consumable spells carry flags 0x134 (sure hit, ignore magic defence, no random spread, no multi-target split) and element 0, so the post-formula scaling is exactly ×1 — Potion 100, Hi-Potion 500, X-Potion 2000, Ether 50 MP, Dry Ether 150 MP; Elixir = special 3 (full HP/MP); cures = status-removal masks. Verified by running the retail records through the ARM-matched model (`tests/test_battle.py` retail tier). (Earlier note, kept for history: "Potion's 100 appears nowhere in its body" — true, because it lives in magic 298.)

## Multi-language

Names/descs ×6 languages from `system_message.msd` §7 (text.md).
