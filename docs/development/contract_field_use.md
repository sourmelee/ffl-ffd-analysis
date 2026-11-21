# Contract: using items and magic from the field menu, for FFSmith and FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → engines hand-off, 2026-10-13 (FFOracle 0.20.0). Audience: FFSmith (implements it now)
and FFSeraph (Astra; reference, nothing changes there). Goal: the Item and Magic screens of the
field menu — who may be targeted, HP / MP restore and revive, status cures, stat-up items, the
Memory screen, discarding, consumption, the item-event hand-off, the magic command and spell
lists — exactly as the original, **without reopening the Android binary**.*

Canonical spec: `formats/field_use.md`; executable model `ffd/menus/use.py`; vectors
`tests/fixtures/menu_use_vectors.json` (`fforacle.menus.use/1`, produced by the original
`libjniproxy.so` under `tools/use_oracle.py`). Labels **ARM** / **DEC** / **DATA** as in the
battle contract. Where this guide and `field_use.md` disagree, `field_use.md` wins.

---

## 1. What to implement, in dependency order

| # | piece | original | model | spec | label |
|---|---|---|---|---|---|
| 1 | HP / MP by party position; the max-HP / max-MP bonus | `GameClass::AddHitPoint`, `AddMagicPoint`, `AddMaxHitPoint`, `AddMaxMagicPoint` | `add_hit_point` … | §2 | ARM |
| 2 | `Rand(n)` over your RNG: 0 for n = 0 without a draw, else `(r & 0x7fffffff) % n` | `GameClass::Rand` | `UseWorld.rand` | §4 | ARM |
| 3 | `UseMagic(spell, from_menu)` — restore formulas, the all-target split, variance, status set / cure, revive, full restore, the MP cost | `MenuClass::UseMagic` | `use_magic` | §4 | ARM |
| 4 | `ItemEffect` (stat-up items, else the item's spell) and consumption | `MenuClass::ItemEffect` | `item_effect` | §3.4 | ARM |
| 5 | `IsItemSelect`, the list colour rule, `IsItemDelete` | same names, `DrawMenuItem` | `is_item_select`, `item_display`, `is_item_delete` | §3 | ARM |
| 6 | the chosen item's hand-off (event, event-only, target window, Memory screen, equipment) | `MenuClass::UseItem` / `ItemFunc` | `use_item` | §3.3 | ARM |
| 7 | the bag sort (`SortItem` with `g_NormalItemSortOrderTable`), the row count | `GameClass::SortItem`, `MenuClass::CalcItemListSelectCount` | `sort_item`, `calc_item_list_select_count` | §6 | ARM |
| 8 | the Item screen (states 0–6, 10, 12, 13) incl. the Memory screen | `MenuClass::ItemFunc` | `item_func` | §6 | ARM |
| 9 | the field command list (sorted with the exact `QuickSort`) | `GameClass::CreateMemberMenuCommand` | `create_member_menu_command`, `quick_sort` | §5.1 | ARM |
| 10 | the spell list and which spells may be cast | `GameClass::MakeList_Mgc` (+ `MakeListToCommand`) | `make_list_mgc` | §5.2 | ARM |
| 11 | the Magic screen (states 0–3), incl. field-event spells (Teleport) | `MenuClass::MagicFunc`, `SelectMember` | `magic_func`, `select_member` | §7 | ARM |
| 12 | the castable spells (`SetMemberEquipStatus`'s last pass) from the potential words | `GameClass::SetMemberEquipStatus`, `SetMemberPassiveAbility` / `AddPassiveAbility` | `UseWorld.member_equip_status`; `ffd.jobs.progression.collect_passives` | §1 | ARM |

`SetMemberEquipStatus` itself is your stat code (`contract_ffseraph_battle_core.md` row 4); the
use rules call it for the caster at the start of every cast, for a member chosen with L / R, and
for every character after the Memory screen. The vectors give its results (§4).

The potential words (+0x28c, one u16 per magic category 0..19) come from
`SetMemberPassiveAbility`: ability 1, the job's innate list (a learned ability flagged +0x24 bit 2
replaces the innate entry of its category +0x14 with a lower priority +0x15), the set abilities in
the member's ability cells (+0x304, the first +0x302), each equipped item's ability, then every
ability flagged +0x24 bit 0 whose command covers the category of a spell the member knows. Each
added ability ORs its level mask (+0x18) into the word of every category of its command (+0x16);
so does every learned ability 3..0x7f (the bag's or the member's) that is not flagged +0x24 bit 2
and has the same command and +0x10. A spell is castable when its level is 0 or bit (level − 1) of
its category's word is set. A new game's ability cells are the chara_set record's list
(`ReadStartData` → `AddMemberSlotAbility`): a starting party casts Cure only through them.

## 2. The data an engine must carry

* Item: type, use category (+0x18), item event (+0x1a), spell (+0x1c), use flags (+0x20), flags
  (+0x26 bit 3 = cannot be discarded), +0x38 (stat-up amount / Memory points; with +0x3a also the
  sort value).
* Magic: category, level, MP cost, +0x20, +0x22 … +0x2c, +0x34, +0x3c, +0x3e, +0x40, +0x42, +0x44
  (`field_use.md` §1). Commands: +0x1e, +0x20, +0x2a, +0x2b, +0x2c. Abilities: +0x10, +0x14,
  +0x15, +0x16, +0x18, +0x24. The boot §10 spell links (`IsMagicLearn`). Per character: the
  starting learned abilities and spells (chara_set section 2) and ability cells (the record's list).
* Member: level, HP, MP, status, max HP / MP, INT, MND, the two bonuses, side mask, known spells
  (+0x5c), learned abilities (+0x9c), castable spells (+0x2b4), the potential words (+0x28c), the
  innate list and the ability cells. Shared: the bag's learned spells / abilities, the Recollect
  pool.

FFSmith's bundle: **FUSE** (`data/use.bin`, `architecture/asset_pipeline.md`).

## 3. Decisions an engine has to make (the original leaves them open)

* **The Memory screen on keys.** Android adjusts the values only with touch buttons (+0xbb0);
  Mobile used Left / Right on the row (`field_use.md` §8). A keyboard engine should map Left /
  Right to the row's − / + buttons (recommended) — the acceptance rule is the same.
* **Picking an item up to reorder the bag** is a long press on Android, OK twice on Mobile. Either
  is fine; the swap itself is the same.
* Item events (`CallItemEvent`) and the Teleport event are the field VM's common events; an
  engine without them should still consume / close exactly as §3.3 / §7 say.
* `IsSaveEnabled` (save-point items) runs the field VM's engine common (`field_constant` word 0x0c
  | byte 0x1d) and reads bank-2 variable 0; `IsTeleportEnabled` reads the current map's data. An
  engine without them answers false: tents are refused and Teleport is greyed, as off a save point.
* Drawing, widgets and scroll pixels are presentation; keep the state machine and the outcomes.

## 4. Conformance

`menu_use_vectors.json`, per record `case` (15 routines + `itemfunc` / `magicfunc`; random
inputs plus forced corner scenarios — `tools/use_oracle.py` `EDGES`):

* `state.gc` — the GameClass image as byte runs (members, items, the bag in use, the party tables,
  the list area, MenuClass at +0x34460); `state.jobs` / `abilities` / `passive` as in the equipment
  vectors; `state.magic` / `commands` — the two tables as runs (sizes alongside); `cmd_list` /
  `cmd_on` — the field command list and its enabled bytes; `links` (hex); `rand` — the `GetRand`
  values in order (0 after the end); `save` / `teleport` / `dialog` — the answers of
  `IsSaveEnabled` / `IsTeleportEnabled` / `GetDialogResult`; `widget` — the target window's touch
  widget `[active, kind, row, sel]` (states 5 / 2).
* `args` — the call's arguments (screens: the frame's input — `repeat` / `trigger` key masks,
  `touch`, `icon`, `slide`; the tapped buttons are MenuClass words in the image).
* `expect` — `ret`, `gc` (changed bytes; pointer words and the QuickSort scratch excluded),
  `hooks` (`["SE", id]`, `["SE2", id]`, `["Dialog", message]`, `["SetUserValue", 15, id]`,
  `["CallItemEvent", n]`, `["SetJobStatus", member, 0]`, `["JobModel", slot]`, `["ResetWidget"]`,
  `["ReserveSoft", a, b]`, `["MoveSlide"]`, `["ReadMenuImage_All"]`, `["SetRemainDialog", b]`,
  `["DialogSelectSE", 2]`, `["DisposeImage", id]`, `["print", "SetItemEvent", n]`, `["Icon", n]`,
  `["Color", rgba]`, `["Text"]`, `["Value", n]`), `rand_used`, and `cmd_list` / `cmd_on` /
  `widget` when they changed.

**Engine projection** (`tools/use_oracle.py export-engine` → FFSmith
`tests/unit/data/menu_use_vectors.json`, schema `ffsmith.menus.use/1`): per record the item /
magic / command / ability records, the links, the answers, the RNG values, `before` / `after`
engine states (members, bag, party, the list, the command list, the MenuClass words of the two
screens, the game words), `ret`, `hooks`, `rand_used`, and **`equip_log`**: every
`SetMemberEquipStatus` call in order with its result `[member, HP, MP, max HP, max MP, INT, MND,
castable bits, potential words]` — an engine's test applies these instead of running its own stat
code. Records whose spell list holds ids ≥ 512 (item ids in a magic list: their castable bit lies
outside the 64-byte table) are left out.

## 5. FFSeraph notes (read-only)

FFSeraph's field menu is its own; nothing in FFSeraph changes with this release. The battle-side
`UseMagic` (`BattleClass::ChrActionMagic…`) is a different routine with the battle formulas
(`battle_resolution.md`).
