# Contract: the equipment rules, for FFSmith and FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → engines hand-off, 2026-10-12 (FFOracle 0.19.0). Audience: FFSmith (implements it now)
and FFSeraph (Astra; reference, nothing changes there). Goal: equip, unequip, *Remove all*,
*Optimal*, the equipment list and the Equip screen exactly as the original — **without reopening
the Android binary**.*

Canonical spec: `formats/equipment.md`; executable model `ffd/menus/equip.py`; vectors
`tests/fixtures/menu_equip_vectors.json` (`fforacle.menus.equip/1`, produced by the original
`libjniproxy.so` under `tools/menu_oracle.py`). Labels **ARM** / **DEC** / **DATA** as in the
battle contract. Where this guide and `equipment.md` disagree, `equipment.md` wins.

---

## 1. What to implement, in dependency order

| # | piece | original | model | spec | label |
|---|---|---|---|---|---|
| 1 | the bag: `AddItem(id, n)` (99 cap, type 0x19 never stored, first free slot / slot freed at 0) | `GameClass::AddItem` | `World.add_item` | `shops.md` §2 | ARM |
| 2 | `IsEquip(item, part, member, battle)` | `MenuClass::IsEquip` | `is_equip` | §2 | ARM |
| 3 | `IsPartEquip`, `IsBothHand` | same names | `is_part_equip`, `is_both_hand` | §2 | ARM |
| 4 | `Equip`, `UnEquip` (through the bag; the bag-full flag) | same names | `equip`, `unequip` | §3 | ARM |
| 5 | *Remove all* (`EquipTakeOffAll`, `IsEquipTakeOffAll`) | same names | `equip_take_off_all`, `is_equip_take_off_all` | §3 | ARM |
| 6 | the equipment list and its sort orders (`MakeSort`, the two flag tables) | `MenuClass::MakeSort` | `make_sort`, `EQUIP_SORT_FLAGS`, `STRONG_SORT_FLAGS` | §4 | ARM |
| 7 | *Optimal* (`SetEquipStrong`, incl. the Dual Wield refinement) | `MenuClass::SetEquipStrong` | `set_equip_strong` | §5 | ARM |
| 8 | the preview (`CalcViewAtc`, `CalcAfterEquipStatus`) — needs your `SetMemberEquipStatus` | same names | `calc_view_atc`, `calc_after_equip_status` | §6 | ARM |
| 9 | the Equip screen (states 0 / 1 / 2 / 10 / 11) | `MenuClass::EquipFunc` | `equip_func` | §7 | ARM |
| 10 | the equip-ability guard and the Ability-screen hand-off | `AbilityFunc`, `InitMenuMode(3)` | `check_remove_ability_equip_change`, `set_equip_strong_for_ability` | §8 | ARM (helpers) / DEC (flow) |
| 11 | the battle *Equip* command's list and apply step | `BattleClass::StartBattleMenuEquipChange`, `BattleMenuEquipChange` | `battle_equip_list` | §9 | DEC (rules ARM) |
| 12 | event op 0x09 `EquipItem` calling 4 | `FieldClass::MoveScript` | `event_equip_result` | `events.md` | ARM |

`SetMemberEquipStatus` is not part of this contract (it is `contract_ffseraph_battle_core.md` row
4). Items 2–7 only need the two words it rebuilds: **+0x128 = job +0x18 | the passive abilities'
+0x1c**, **+0x12c = the passive abilities' +0x22** (Two-Handed bit 1, Dual Wield bit 2; item-granted
abilities through item +0x19 count).

## 2. The data an engine must carry

* Item: type, flags (bits 0 two-handed, 1 grip-able, 2 dual-wieldable), job mask, the four sort
  stats (+0x38..+0x3e = body bytes 32..35), the granted ability (+0x19).
* Job: equip-type mask (body 5..8), equip class (body 16).
* Member: 5 equipment slots (**not 6**: R hand, L hand, head, body, accessory), lock mask (event op
  0xab writes it), dominant hand (chara_set byte → +0x33), job, the two words above.
* The bag: quantities per item id and the 640-slot order (lists follow slot order, not id order).

## 3. Decisions an engine has to make (the original leaves them open)

* **Optimal and Remove all on keys.** Android offers them only as touch buttons (taps 0xa8 /
  0xa9 in the part state); Mobile had a command row *Equip / Optimal / Remove all* in state 0
  (`equipment.md` §11). A keyboard engine should keep Android's rules and expose the two commands
  like Mobile (recommended) or as hotkeys — the result of each command is fixed by §3 / §5.
* The Equip screen's drawing, scrolling pixels and widget resets are presentation: keep the
  state machine and the outcomes, draw as you like (`layout.dat` holds the original's elements).

## 4. Conformance

`menu_equip_vectors.json`, per record `case` (17 routines + `screen`):

* `state.gc` — the GameClass image as byte runs `[offset, hex]` (members, items, the bag in use,
  the party tables, MenuClass fields at +0x34460, the equipment list area); `state.jobs` /
  `state.abilities` — the two tables as runs (sizes in `jobs_size` / `abilities_size`);
  `state.passive` — member index → what `SetMemberPassiveAbility` gives (`types` ORed into
  +0x128, `f124`, `f12c`, `mods`, `item_f12c`: equipped item id → bits ORed into +0x12c).
* `args` — the call's arguments (`screen`: the frame's input — `repeat` / `trigger` key masks,
  `touch`, `icon`, `slide`, `dialog`; the tapped button is MenuClass+0xba8 in the image).
* `expect.ret` (return value; `u8` routines masked), `expect.gc` (the GameClass bytes that
  changed, as runs of the after-image — pointer words and the QuickSort scratch excluded),
  `expect.hooks` (`["SE", id]`, `["Dialog", message offset]`, `["SetRemainDialog", 1]`,
  `["print", what, value]`, `["ResetWidget"]`, `["ReserveSoft", 0x12, 1]`, `["MoveSlide"]`).

Replay: `ffd.menus.vectors.replay(vector)`; tests `tests/test_menus_equip.py`. An engine that does
not model the whole GameClass can project a record onto its own structures: members' slots, the
bag, the list, the MenuClass state words and the hooks are all readable from `state.gc` /
`expect.gc` at the offsets in `equipment.md` §1 / §7. `tools/menu_oracle.py export-cpp` writes
that projection as a C++ include (what FFSmith's unit test replays).

## 5. FFSeraph notes (read-only)

FFSeraph implements `IsBothHand` inside its battle physical step; the rest of this contract is new
to it. Nothing in FFSeraph changes with this release.
