# Format: Items

*Audit 2026-06-10; body fields re-verified 2026-06-13 from `LoadItemData`; use-effect link added 2026-09-21. Parser: `ffd/items/parser.py`. (Not in the original requested doc list — added because items are their own decoded table.)*

## Records — HIGH

boot_data Mobile **§4** (BE pointer), Android **§5** (LE pointer). Shared namedesc layout: u16 count; per record 0xff sentinel (deleted slot) OR pstr name + pstr desc + **54-byte body**. 640 records. Potion (id 420): byte-identical name+desc cross-platform; 51/54 body bytes identical (delta surfaced by ComparisonTab `register_items`).

History (Incorrect→fixed 2026-05-22): the legacy Mobile parser passed a *section index* where the helper wanted a *byte offset* (read §1 magic instead of §4 items) and assumed a 50-byte body — garbage from record 1 on.

## Body fields

*Offsets re-verified 2026-06-13 from the engine's own deserializer
`GameClass::LoadItemData` (libjniproxy.so_new.c @149955) + combat consumers.*

- off 0 `item_type` — HIGH: 0 consumable/key, 1–15 weapon classes, 16 shield, 17–19 head, 20–22 body, 23 hands/accessory (verified against 640 names).
- off 1–4 `price` — **HIGH**: BE u32 over body[1..4] (`LoadItemData` reads `CONCAT13(body[1],body[2],body[3],body[4])`). body[1] is the always-0 high byte the old parser mislabelled `equip_type`; the prior `price@2` decode was off by a byte. Confirmed by known shop prices (Potion 30 G, Hi-Potion 150 G, X-Potion 3000 G, Elixir 50000 G).
- off 5 `use_category` — HIGH (consumables): 1 = HP, 2 = MP, 3 = full, 5 = revive.
- off 32 `primary_stat` — **HIGH**: the equip stat the game actually uses — **weapon ATK** for item_type 1–15, **armor DEF** for 16–23 (struct+0 in `LoadItemData`; the weapon path reads it in `CalcMagicDmg`'s `case 8` weapon branch). Verified against the localized "ATK n"/"DEF n" descriptions: **206/209 weapons + 164/167 armor match exactly**; the ~6 mismatches are stale flavour text, i.e. the body field is *more* accurate than the description. The FFSmith bake now uses this instead of the old desc-regex. FF5-PC corroborates the offset independently: FF5's `LoadItemData` (`FUN_0046b380`) reads on-disk body[32] into the in-memory item slot at `+0x18` (same byte, same meaning).
- off 33 `accuracy` — HIGH (weapons): hit-rate (struct+2).
- Other fields (`weight`, `flags`, `element`, `status`, `hp_bonus`, …) remain MEDIUM/exploratory and are not used by the bake.
- off 9–10 **`use_magic`** — **HIGH (2026-09-21)**: BE u16 = the magic record that implements the item's use effect (Potion 420 → 298, Hi-Potion → 299, X-Potion → 300, Ether → 301, Dry Ether → 302, Elixir → 303, Phoenix Down → 304; Megalixir 504 → 303 with target byte body[11] = 2 instead of 5). Cross-checked from the battle side: an item that hits a monster is seen by its script as that magic id (`IF_HIT_BY effect == 303` = Elixir in Magic Pot's AI; `battle_scripts.md`).
- Use-effect **amount** — **MEDIUM (2026-09-21)**: comes from the linked magic record, not the item: formula 6 (fixed) in `CalcMagicDmg` (c:93076) computes `power (magic body[19]) × factor (magic body[20])` — Potion 2×50 = 100, Hi-Potion 10×50 = 500, X-Potion 40×50 = 2000, Ether 1×50 = 50, Dry Ether 3×50 = 150, all equal to the descriptions. Still to trace: the element-point / fixed-point scaling applied after the formula switch. (Earlier note, kept for history: "Potion's 100 appears nowhere in its body" — true, because it lives in magic 298.)

## Multi-language

Names/descs ×6 languages from `system_message.msd` §7 (text.md).
