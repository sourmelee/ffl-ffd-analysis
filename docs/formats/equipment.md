# Behaviour: equipment rules, the Equip screen and Optimal

[Documentation home](../README.md) · [Section index](README.md)

*Decoded 2026-10-12 (FFOracle 0.19.0). Model: `ffd/menus/equip.py`. ARM oracle:
`tools/menu_oracle.py` — 18 routine families byte-exact at 400 random states each (every
GameClass byte, the return value and the call trace: sound effects, dialogs, debug prints, widget
resets), the Equip screen additionally at 1 200 states with branch tallies. Vectors:
`tests/fixtures/menu_equip_vectors.json` (`fforacle.menus.equip/1`, 248 records, synthetic).
Tests: `tests/test_menus_equip.py`. Engine contract: `development/contract_equipment.md`.*

Labels: **ARM** (the original routine run under Unicorn and compared byte for byte), **DEC**
(decompile-read only), **DATA** (retail `boot_data.dat` census).

---

## 1. The data (HIGH — ARM + DATA)

**Member** (`MEMBER_STATUS`, GameClass+0x1a180 + i·0x4c4, 24 members; Mobile: 20)

| off | field |
|---|---|
| +0x30 | s8 member index (the routines that take a record use it) |
| +0x33 | dominant hand: 1 = slot 1, anything else = slot 0 |
| +0x34 | job (indexes the job table) |
| +0x4e..+0x57 | 5 × s16 equipment: 0 / 1 hands, 2 head, 3 body, 4 accessory; 0 = empty |
| +0x58 | u32 lock mask, bit *k* = slot *k* fixed (event-equipped gear) |
| +0x118 / +0x11c | current HP / MP |
| +0x128 | u32 equip-type mask, bit *t*−1 = item type *t* allowed |
| +0x12c | u32 ability flags: **bit 1 Two-Handed grip**, **bit 2 Dual Wield**, bits 0–2 = the *equip ability* |
| +0x1f0..+0x220 | the 13 displayed stats: max HP, max MP, STR, SPD, VIT, INT, MND, attack, hit, DEF, EVA, MDEF, MEVA |
| +0x302 / +0x304 | set-ability count / ids |

A new game seeds +0x33 and +0x58 from `chara_set.dat` (`GameClass::ReadStartData` fx:151815:
the byte before the five equipment words → +0x33, the byte after them → +0x58; **DATA**): **Nacht
is left-handed**; the guests come with fixed gear — the Dark Knight 15 (both hands, head, body),
Gawain 31 (all five), the first Jinnai 1 (an *empty* locked right hand beside his left-hand
weapon). Event op 0xab rewrites +0x58 later (`events.md`).

+0x128 and +0x12c are rebuilt by every `GameClass::SetMemberEquipStatus`: +0x128 = job +0x18
ORed with each passive ability's +0x1c; +0x12c = the passive abilities' +0x22 ORed (innate, set,
**granted by equipped items** via item +0x19, and magic-linked) — `SetMemberPassiveAbility` /
`AddPassiveAbility` fx:157174 / fx:157295 (**DEC**; the oracle stubs that step with an input,
as the battle oracle does, and verifies the order: the job mask first, then the ORs).
`SetMemberEquipStatus` also leaves the member's base HP..MND (after Recollect) in
**GameClass+0x21400..+0x2141b** — the base its percentage bonuses were taken from (**ARM**, not
previously recorded).

**Item** (GameClass+0x25380 + id·0x60): +0x10 type, +0x26 u16 flags, +0x38/+0x3a/+0x3c/+0x3e
s16 sort stats (weapons: attack, hit, …; armour: DEF, EVA, MDEF, MEVA — body bytes 32..35, so
0..255), +0x5c u32 job mask (bit *class*+1).

| type | goes in | retail (DATA) |
|---|---|---|
| 1–14 | a hand (weapons) | 226 |
| 15 | **nothing** — thrown items (3 shuriken, a stone, the debug shuriken) | 5 |
| 0x10 | a hand (shield) | 23 |
| 0x11–0x13 | head | 61 |
| 0x14–0x16 | body | 68 |
| 0x17 | accessory | 64 |
| 0x19 | never (key items; also never stored in the bag) | 139 |

Item flags: **bit 0 two-handed** (all 33 bows and harps, types 11 / 12), **bit 1 grip-able**
and **bit 2 dual-wieldable** (the other 193 weapons carry both). 29 equipment items have a job
mask. Item +0x19 grants a passive ability (retail: an auto-bowgun and a harp grant 110, plus two
debug items).

**Job** (`*(GC+0x4ddd0)` + j·0x98): +0x18 equip-type mask (Freelancer 0x7fbfff — everything
but type 15), +0x1c equip class (0..17; guest variants reuse their base job's class).

**Ability** (`*(GC+0x34410)` + id·0x30): +0x10 slot cost, +0x1c equip types granted (none in
retail), +0x22 flags for +0x12c. The *equip-changing* abilities are those with +0x22 & 7: in
retail **69 Two-Handed (2)** and **83 Dual Wield (4)**. Jobs 16 and 31 (Ninja) and 0 (the debug
job) have Dual Wield innate (job body 18..23).

## 2. What may go where — `MenuClass::IsEquip(item, part, member, battle)` (ARM)

1. Item 1..0x27f, part 0..4, member 0..23, else a debug print and *no*.
2. A **locked** slot refuses everything.
3. A **hand** refuses everything while the other hand's item is two-handed, or — for a member
   with Two-Handed (+0x12c bit 1) — grip-able.
4. An item with a **job mask** needs bit (job +0x1c) + 1.
5. By type: weapons 1–14 in a hand only —
   * two-handed: outside battle the other hand must be empty **or hold a shield** (Equip then
     returns the shield to the bag) **or the member has Dual Wield**; in battle it must be empty;
   * without Dual Wield the other hand may not hold a weapon (types 1–15);
   * with Dual Wield, **in battle** a second weapon needs the new item's bit 2;

   shields 0x10 in a hand, not beside another shield; 0x11–0x13 head, 0x14–0x16 body, 0x17
   accessory; every other type *no*.
6. Job mask present → **yes** (the type mask is not consulted); otherwise member +0x128 bit
   (type − 1).

`IsPartEquip(part, member)` = rules 2–3 (the slot can be chosen); `IsBothHand(part, member)` =
the item in hand *part* is two-handed, or grip-able with Two-Handed (`BattleClass::CheckClitical`
uses it).

## 3. Equipping through the bag (ARM)

* **`Equip(item, part, member)`** → 1 when done: `IsEquip`; the bag must hold the item (quantity
  ≠ 0). An item taking both hands (two-handed, or grip-able with Two-Handed) first returns the
  other hand's item (`AddItem(other, 1)`; a full stack → MenuClass+0x2b4 = 1, *nothing changes*,
  0). The item leaves the bag (`AddItem(item, −1)`); the slot's old item returns — if its stack is
  full the new item goes back, +0x2b4 = 1 and 0 (**the other hand stays emptied**).
* **`UnEquip(part, member)`** → 1 when the old item went back (`AddItem` returned 0). An empty
  slot, a stack of 99 or a **type-0x19 item** (AddItem never stores it) → 0: key items cannot be
  taken off.
* **Remove all** — `EquipTakeOffAll(party position)` → 0 done / 1 refused with the buzzer:
  refused when an equipped item's stack is 99, or 98 when the same item is in both hands
  (`IsEquipTakeOffAll(member)` is the same test). Otherwise every **unlocked** slot holding an id
  > 0 returns its item to the bag and `SetMemberEquipStatus` runs.

## 4. The equipment list — `MenuClass::MakeSort(part, member, with_remove, flags)` (ARM)

GameClass+0x1766c (count +0x17654) gets every bag-slot item, in slot order, that `IsEquip(item,
part, member, false)` allows — the quantity is **not** checked — after a 0 "remove" entry when
*with_remove*; bit *k* of GameClass+0x1856c is set per entry (never cleared). Three sort passes
then reorder entries *with_remove*..end; each pass keys an entry by (dense rank of the previous
order, this pass's key, id):

* pass 0: `((flags & 1) ^ not-a-weapon(1..15)) << 8`, plus the type when flags bit 1;
* pass 1: `0xffff − (b + 256·a)` with (a, b) = item (+0x38, +0x3a) — or (+0x3c, +0x3e) when flags
  bit 2; pass 2: the other pair. High stats first.

The final 64-bit keys stay at GameClass+0x185c0 + 8·position (`rank·2³² + (s32)(key << 10) +
id`); +0x17650 = 5, the cursor words +0x17658..+0x17663 = 0, +0x17664 = −1. (A previous key
below 0 shares rank 0 — unreachable with retail stats, which are 0..255.)

Flags come from two `.so` tables. The **Equip screen** (`g_EquipSortValList`, by `mode +
3·part`, mode = MenuClass+0x2d4 cycled by the Sort key):

| part | mode 0 | mode 1 | mode 2 |
|---|---|---|---|
| hands | 0: weapons first, by attack / hit | 1: shields first | 2: weapons first, by type |
| head / body / accessory | 1: by DEF / EVA, then MDEF / MEVA | 5: by MDEF / MEVA first | 2: by type |

**Optimal** (`g_EquipStrongSortValList`): hands 0, armour 1.

## 5. Optimal — `MenuClass::SetEquipStrong(member)` (ARM)

1. Debug print `SetEquipStrong(i)`. Refused (0, nothing changes) when an equipped item's stack
   is 99.
2. Every unlocked slot returns its item to the bag; `SetMemberEquipStatus` (so +0x128 / +0x12c no
   longer count item-granted abilities).
3. Hands, dominant first (+0x33 = 1 → slot 1, else slot 0): an empty hand gets the head of its
   list (`MakeSort(hand, flags 0)`). **The first pass tests lock bit 0 and the second lock bit 1,
   whichever slot each pass fills** (a quirk; only matters for a left-handed member with one locked
   hand).
4. **Dual Wield with exactly one hand filled** (the best weapon was two-handed): both hands are
   emptied and refilled with the first list entry that is not two-handed. If that gives two items
   whose +0x38 sum × 3 / 4 (C division) is at least the single item's +0x38, they stay; otherwise
   both hands are emptied again and the original item(s) re-equipped in their original slots.
   (The ¾ matches the dual-wield attack factor, `battle_resolution.md`.)
5. Head, body, accessory: the head of `MakeSort(part, flags 1)` when unlocked and empty.
6. `SetMemberEquipStatus`; current HP / MP = min(the values before step 2, the new maxima).

`SetEquipStrongForAbility(member)`: `EquipTakeOffAll(MenuClass+0x38)` then Optimal and dialog
0x178 ("equipment changed", then `SetRemainDialog(1)`); refused → buzzer and dialog 0x190.

## 6. The stat preview (ARM)

* `CalcViewAtc(member)` — the attack the menus show: attack (+0x20c) + (level byte + 1) / 4 +
  STR′ + 3, STR′ = STR above 99 counting half.
* `SetAfterEquipStatus(member)` — MenuClass+0x33c.. = the 13 stats with word 7 = CalcViewAtc.
* `CalcAfterEquipStatus(member, part, item)` — puts *item* in *part* (an item taking both hands
  also empties the other hand), `SetMemberEquipStatus`, copies as above, restores the slots and
  runs `SetMemberEquipStatus` again. The bag is untouched; **the first run's HP / MP clamp stays**
  (harmless in retail: equipment cannot lower max HP / MP).

## 7. The Equip screen — `MenuClass::EquipFunc` (ARM)

One call per frame; nothing happens while a dialog is open. MenuClass fields: +0x40 state,
+0x2c part, +0x30 list position, +0x38 party position, +0x2d4 sort mode, +0x14 menu mode (5 =
Equip; 0 = leave), +0x28 view-only, +0x308.. stats *now*, +0x33c.. stats *after*, +0xba8 the
tapped button. Keys: OK 0x100020, Cancel 0x400000, Sort 0x200000, Up 0x20004, Down 0x80100,
previous / next member 0x82 / 0x208.

| state | |
|---|---|
| 0 | enter: part 0, state 1, list rebuilt |
| 1 | **choose a part**. OK or tapping the current part: if not view-only and `IsPartEquip` → state 2 (list rebuilt, preview), else buzzer. Sort: next mode, state 10, list rebuilt. Cancel / Back (tap 0x186): leave. Unless the screen is locked to one member (GameClass+0x4deb0 bit 1): previous / next member, a swipe, the member icons or arrows switch member (`GetNextMemberPos`: from position ± 1, seven tests, the eighth candidate returned untested). Up / Down cycle the five parts; tapping another part (10000 + k) selects it. **Remove all (tap 0xa9) and Optimal (tap 0xa8) exist only as touch buttons**; on failure buzzer and dialog 0x190 (Remove all also sets +0x50); the *now* stats become the result. |
| 2 | **choose from the list** (entry 0 = remove; the cursor starts on entry 1). Sort: next mode, state 11, re-sorted with the preview. Up / Down / a row tap (20000 + k) move the cursor (the list scrolls by +0xbf4 row height within +0xbf8); the preview follows the cursor. OK or tapping the cursor row: entry 0 → `UnEquip` (success: **stays in the list**); an item → `Equip` (success: back to state 1). Failure: buzzer, and dialog 0x190 when the bag was full. Cancel / Back / a part tap → state 1. |
| 10 / 11 | states 1 / 2 just after a re-sort: wait for any key (0x7f03fe) or touch, then act as 1 / 2; back to 1 / 2 once +0x14 is 5 |

Every rebuild: `MakeSort(part, member, true, g_EquipSortValList[mode + 3·part])`.

## 8. Equip abilities and the Ability screen (DEC — `MenuClass::AbilityFunc`, `InitMenuMode`)

* Setting or removing an ability with +0x22 & 7 (Two-Handed, Dual Wield) — or setting one over
  such an ability (`GameClass::CheckRemoveAbilityEquipChange(member, slot, ability)`, **ARM**) — is
  refused with dialog 0x190 unless `IsEquipTakeOffAll` (the equipment must be able to come off).
* The Ability screen snapshots +0x12c & 7 in MenuClass+0x3d0 (`set_equipAbility` /
  `check_equipAbility`, **ARM**). Leaving it, or switching member, with a changed equip ability
  runs `SetEquipStrongForAbility` (§5) and then `SetJobStatus`; the menu then opens the Equip
  screen. `InitMenuMode(3)` — the Equip screen "after an ability change" — locks it to the member
  (GameClass+0x4deb0 bit 1) and applies Optimal on entry.

## 9. The battle *Equip* command (DEC — `BattleClass::StartBattleMenuEquipChange`, `BattleMenuEquipChange`, `CheckBattleMenuSkill`)

Hands only. The hand: the requested one if `IsPartEquip`, else hand 0, else hand 1, else the
requested one; menu mode 4 (hand 0) / 5 (hand 1). The list: bag items with a quantity > 0 that
`IsEquip(…, battle = true)` allows, in bag order; then, when the hand holds an item whose stack
is below 99, a 0 "remove" entry at the next **odd** index (a −1 gap before it if needed); padded
with −1 to at least two rows and an even count (two columns). An entry is enabled when it is 0, or
when its quantity is > 0 and `IsEquip` still allows it. Choosing (state 4): the slot must be
unlocked; 0 → `AddItem(old, 1)` must return 0, then the slot is emptied; an item → `Equip`. On
success: `SetMemberEquipStatus`, `SetMemberStatus`, `SetBtlEquipParam`, `SetBtlPlayerAbility`,
`CheckBattleMenuCommand`, and back to the command's sub-menu. Model: `battle_equip_list`.

## 10. Event op 0x09 EquipItem

`events.md` "Equipping": the op calls `MenuClass::Equip` / `UnEquip` (§3). The field model keeps
them as hooks; `ffd.menus.equip.event_equip_result(World.wrap(gc))` plugs these rules in.

## 10a. FFSmith

FFSmith 0.7.0 ports these rules (`Engine/src/core/equip.*`) and replays the engine-level
projection of the vectors (`tools/menu_oracle.py export-engine` →
`Engine/tests/unit/data/menu_equip_vectors.json`). Its bundle gets the data from **FEQP**
(`data/equip.bin`, `architecture/asset_pipeline.md`).

## 11. Mobile (FFL) — preserved differences (DEC, `class_5`)

The rules are the same Java port (`method_160` IsEquip, `method_156` Equip, `method_157`
UnEquip, `method_158` IsBothHand, `method_159` IsPartEquip, `method_155` MakeSort with the same
two tables `field_88` / `field_90`, `method_153` / `method_154` Remove all). Differences:

* 20 members (IsEquip refuses member ≥ 20).
* **Optimal has no Dual Wield refinement** (`method_161`): every slot simply takes the head of
  its list; step 4 of §5 is Android-only.
* **Remove all and Optimal are menu commands**: state 0 is a three-item row *Equip / Optimal /
  Remove all* (left / right 0x10010 / 0x40040, OK). Android turned the row into the two touch
  buttons of state 1, so a key / pad player on Android cannot reach them from EquipFunc.
* After a successful *remove* from the list, Mobile returns to the part state (Android stays in
  the list); after a failure with a full bag Mobile shows dialog 50 and returns to the part state
  (Android stays).
* The sort toggle skips table entries of −1 (none exist).
* MakeSort's final words: Mobile clears three cursor words and does not write −1.
* The battle Equip menu uses modes 5 / 6 (Android 4 / 5); same rules.

## 12. Quirks worth keeping

* Equipping a shield-wearer's two-hander outside battle silently returns the shield to the bag;
  the same move is refused in battle.
* Optimal's hand passes test lock bits 0 / 1 by pass, not by slot (§5).
* `Equip` failing on the second `AddItem` leaves the other hand emptied (§3).
* Type-15 weapons (shuriken, the stone) can never be equipped — they exist for Throw.
* Key items (type 0x19) cannot be unequipped.
* MakeSort lists items whose quantity is 0 if they still sit in a bag slot (never in a consistent
  bag).

## 13. Open

* The Equip screen's drawing and touch widgets (`ResetWidget`, `MoveSlide`, the stat panel) —
  presentation; `layout.dat` (`development/menus_ui_survey.md`) holds their element records.
* `SetMemberPassiveAbility` / `AddPassiveAbility` are read (DEC) but not ARM-run: the oracle feeds
  their result as an input.
