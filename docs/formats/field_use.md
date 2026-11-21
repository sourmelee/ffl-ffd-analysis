# Behaviour: using items and magic from the field menu

[Documentation home](../README.md) · [Section index](README.md)

*Decoded 2026-10-13 (FFOracle 0.20.0). Model: `ffd/menus/use.py`. ARM oracle:
`tools/use_oracle.py` — 17 routine families byte-exact at 300 random states each (every GameClass
byte, the return value, the call trace — sound effects, dialogs, item events, job-status and
model reloads, widget resets — the number of `GetRand` values used and the field command list),
the Item and Magic screens additionally at 1 000 states each. Vectors:
`tests/fixtures/menu_use_vectors.json` (`fforacle.menus.use/1`, synthetic). Tests:
`tests/test_menus_use.py`. Engine contract: `development/contract_field_use.md`.*

Labels: **ARM** (the original routine run under Unicorn and compared byte for byte), **DEC**
(decompile-read only), **DATA** (retail `boot_data.dat` census).

---

## 1. The data (HIGH — ARM + DATA)

**Member** (GameClass+0x1a180 + i·0x4c4; the fields the equipment spec lists, plus)

| off | field |
|---|---|
| +0x3c / +0x3e | s16 max-HP / max-MP bonus (raised by the stat-up items; added by `SetJobStatus`) |
| +0x5c | 32 B: spells the member knows itself (the bag's +0x21494 table is shared) |
| +0x114 | s8 level − 1 |
| +0x118 / +0x11c | HP / MP |
| +0x120 | u32 status: bit 7 KO, bit 6 stone, bit 5 toad, bit 3 silence… (`battle_resolution.md` §2.4) |
| +0x1f0 / +0x1f4 / +0x204 / +0x208 | max HP / max MP / INT / MND (after `SetMemberEquipStatus`) |
| +0x264.. | s16 per spell category: castable spells counted (rebuilt with +0x2b4) |
| +0x28c.. | s16 per spell category: the *potential* level mask — bit *L*−1 = spells of level *L* may be cast (`SetMemberPassiveAbility` ORs in the +0x18 level mask of every command ability the member has, for each category of its command — ARM, `job_progression.md` §6.3) |
| +0x2b4..+0x2f3 | castable spells, one bit per spell id |
| +0x2f4 / +0x2f6 | s16 count / ids: the job's innate abilities |
| +0x302 / +0x304 | s16 count / cells: the set abilities (a new game: the chara_set record's list, `ReadStartData` → `AddMemberSlotAbility`) |

**`SetMemberEquipStatus`'s last pass** (**ARM**, not previously recorded): it clears +0x2b4..+0x2f3
and +0x264..+0x28b, then for every spell below GameClass+0x343e0 that the member knows
(`IsMagicLearn` of the member index +0x30) whose level (+0x11) is 0 or whose bit is set in the
potential word of its category, sets the castable bit and adds one to +0x264 + 2·category (the
category is not range-checked).

**Item** (GameClass+0x25380 + id·0x60)

| off | field |
|---|---|
| +0x10 | type (1–0x17 except 0x0f = equipment for the Item screen) |
| +0x18 | use category: 1 HP, 2 MP, 3 both, 4 **all members**, 5 revive, 6 status, 7 **max HP**, 8 **max MP**, 10 / 11 tent / cottage, 13 / 16 event items, 0x11 **Memory** |
| +0x1a | u16 item event + 1 (`FieldClass::CallItemEvent`) |
| +0x1c | u16 the spell the item casts |
| +0x20 | u16 use flags: bit 0 usable in the field, 1 refused while GameClass+0x42d01, 2 usable in battle, 3 needs a save point, 4 consumed, 5 event only, 9 sorts with the key items |
| +0x26 | flags: bit 3 cannot be discarded |
| +0x38 | s16 the stat-up amount / the Memory points |

**Magic** (`*(GameClass+0x343c0)` + id·0x58)

| off | field |
|---|---|
| +0x10 / +0x11 | category / level |
| +0x19 | MP cost |
| +0x20 | bit 0 castable from the field menu, bit 4 the menu closes after its field event |
| +0x22 | u16 restores 1 HP / 2 MP |
| +0x24 | s16 must be 2 for the restore to run |
| +0x26 | s16 2 = formulas 3–5 read the *target's* HP (else the caster's) |
| +0x28 / +0x2a / +0x2c | s16 formula / power / factor |
| +0x34 | s16 full restore: 1 HP, 2 MP, 3 both; 7 Teleport |
| +0x3c | field event + 1 (Teleport: 4) |
| +0x3e / +0x40 | status mode (1 set, 2 cure) / u16 status mask |
| +0x42 | bit 5 no variance |
| +0x44 | bit 1 single / all may be toggled |

**Command** (`*(GameClass+0x343e8)` + id·0x30): +0x1e bit 2 three columns, +0x20 categories,
+0x2a side mask (vs member +0x32), +0x2b sort key, +0x2c field flags (bit 0 listed in the field
Magic screen, bit 1 when an ability gives its categories, bit 2 when a known spell has one, bit 3
no placeholders for unknown spells). **Ability**: +0x10 cells taken, +0x14 / +0x15 category /
priority, +0x16 command, +0x18 level mask, +0x24 bit 0 added for a known spell of its command,
bits 2–3 hidden (`job_progression.md` §1.2).

### 1.1 Retail (DATA, `proper_obb/boot_data.dat`)

| item | cat | use | spell → effect |
|---|---|---|---|
| Potion / Hi-Potion / X-Potion | 1 | 0x15 | formula 6: 2 / 10 / 40 × 50 = 100 / 500 / 2 000 HP |
| Ether / Dry Ether | 2 | 0x15 | 1 / 3 × 50 = 50 / 150 MP |
| Elixir / **Last Elixir** | 3 / **4** | 0x15 | spell 303, full restore 3 (Last Elixir: all members) |
| Phoenix Down | 5 | 0x15 | status cure 0x80: revive with max HP/16 + Rand(max HP/16) |
| Gold Needle, Maiden's Kiss, Mallet, Echo Herbs, Eye Drops, Antidote, Remedy | 6 | 0x15 | cure 0x140, 0x20, 0x10, 0x08, 0x04, 0x03, 0xdf7f |
| Tent / Cottage | 10 / 11 | 0x838 | events 0 / 1, save points only, consumed, menu closes |
| Memory ×4 | 0x11 | 0x211 | 3 / 5 / 10 / 30 points (the Memory screen) |
| a magazine (441) | 13 | 0x237 | event 2, consumed, menu closes |
| the formation book (417, key item) | 13 | 0x21 | event 4, kept, menu closes |
| the world map (418) | 16 | 0x200 | not selectable (bit 0 clear): reached elsewhere |

Field spells (+0x20 bit 0): Cure / Cura / Curaja / Curaga (formula 2 = MND, power 20 / 58 / 128 /
192, toggle single / all), Poisona, Esuna (0x5f7f), Raise (0x80), Arise (0x80 + full HP),
Mini (set 0x10, toggles), Toad (set 0x20), **Teleport** (field event 3, closes the menu), and the
two Chemist medicines 70 / 230 (formula 3: 30 / 60 % of the **caster's** max HP). Field
commands: 5 F-Ability, 6 White, 7 Black, 9 Summon (side 3), 10–21 the skill commands (bit 3: no
placeholders).

---

## 2. HP and MP (ARM — `GameClass::AddHitPoint` / `AddMagicPoint` / `AddMaxHitPoint` / `AddMaxMagicPoint`)

By **party position** 0..7 (else, or an empty position, nothing). HP = clamp(HP + n, 0, max HP),
MP = clamp(MP + n, 0, max MP). The max versions add to the s16 bonus (+0x3c / +0x3e), clamped to
0..9 999 / 0..999, then run `SetJobStatus(member, false)`, which recomputes max HP / MP.

---

## 3. The Item screen's rules

### 3.1 `IsItemSelect(slot)` (ARM)

An empty slot: no. A save-point item (use bit 3) with MenuClass +0x1d bit 2 and
`FieldClass::IsSaveEnabled`: **yes**. Otherwise use bit 1 while GameClass+0x42d01 ≠ 0: no; use
bit 0: yes; else only equipment (type 1–0x17 except 0x0f, unsigned test: type 0 is not) — which
opens the equipment details.

### 3.2 How the list draws an item (ARM — `MenuClass::DrawMenuItem`)

White or grey, the icon `GameClass::icontbl[type]` + 1 when grey (types 0–24; 25 has none), the
name, the quantity. Save-point items: white with +0x1d bit 2 and IsSaveEnabled. Otherwise
(*refused* = use bit 1 and GameClass+0x42d01): field-usable items of category 0x0e need the field
(GameClass+0x175f8 = 3), `IsTeleportEnabled` and not refused; category 0x0d the field and not
refused; category 0 is grey; other categories white unless refused. Non-usable items: type 0 /
0x0f / ≥ 0x18 grey, equipment white unless refused. **The colour is not the selection rule**: a
grey category-0x0e item can still be chosen.

### 3.3 `UseItem()` / the OK path of `ItemFunc` (ARM)

Equipment → state 4 (the details; any key or touch closes them). Anything else: the item event
(+0x1a ≠ 0 → `CallItemEvent(+0x1a − 1)`; `UseItem` also prints `SetItemEvent:%d`); an
event-only item (use bit 5) is consumed if use bit 4 and **the menu closes** (return 1); use
category < 9 → the target window (state 5) — all-target (+0x2c4) for category 4, the cursor on
the first occupied position; category 0x11 → the Memory screen (state 6); others: nothing more.

### 3.4 `ItemEffect(item, pos, id)` (ARM)

Position 0..8 holding a member, else 0. Category 8: refused for KO / stone members and max MP >
998; SE 2, `AddMaxMagicPoint(pos, +0x38)`, `SetPartyMemberJobStatus`. Category 7: the same for HP
(> 9 998). Others: spell +0x1c (0 → refused) through `UseMagic(spell, from_menu = false)` — which
reads its targets from the **menu** (+0x30, +0x2b4), not from *pos*. Used: one leaves the bag if
use bit 4.

### 3.5 `IsItemDelete(slot, ask)` (ARM)

An item without +0x26 bit 3: with *ask*, SE 1, user value 0xf = the id, dialog (system message
0x30, yes / no); without, one is removed. An empty slot or an undiscardable item: buzzer. Returns
`id > 0` — **true for an undiscardable item too**, so the screen waits in state 3 for a dialog
that was never opened (it ends when `GetDialogResult` gives no / cancel / yes).

---

## 4. `UseMagic(spell, from_menu)` (ARM)

Targets: positions 0..7 when MenuClass +0x2b4 = 1, else position +0x30. The caster is position
+0x38; **`SetMemberEquipStatus(caster)` runs first** (so the castable bits and the HP clamp are
refreshed even when the spell does nothing). KO / stone targets are skipped except by a revive.

1. **Restore** (+0x22 ∈ {1, 2} and +0x24 = 2): formula 6 → amount = factor × power, no variance.
   Otherwise `amount = (max(factor, 1) · power · (((level + 1 + s)·256)/9 + 256)) >> 8` with
   s = 2·adj(MND) (formula 2), 2·adj(INT) (formula 1), else 2; adj(v) = v ≤ 99 ? v : 100 +
   (v − 100)/2 (`CalcParamLimitAdjust`); variance unless +0x42 bit 5. With all-target and more
   than one *wounded* (HP < max) living member: amount·500/1000 (`CalcTargetDivDamage` kind 0).
   Per living target, the source is the caster (or the target when +0x26 = 2): formula 3
   max HP·power/100, 4 HP·power/100, 5 (max HP − HP)·power/100, 7 `Rand(max(power, 0)) +
   factor`, else the amount; variance adds `Rand(max(2, amount·3/100))` (drawn even when the
   target is full). HP (MP) is restored only when not full — SE 2.
2. **Status** (+0x3e). Mode 1, living targets: status = (status ^ (mask & 0x30)) | (mask &
   ~0x30) — bits 4 (mini) and 5 (toad) **toggle**, the rest are set (the mask is sign-extended);
   SE2 0x37 for mask bit 13, SE2 0x2d for a toggle bit. Mode 2, every member: not KO → cured
   unless stone without mask bit 6; KO → only with mask bit 7: `AddHitPoint(max(Rand(max(0, max
   HP/16)) + max HP/16, 1))` then cured. Cure = status & (s16)~mask — with mask bit 15 set the
   status bits 16–31 are cleared too. SE 0x3c (mask bit 7) or 2.
3. **Full restore** (+0x34), living targets: 3 → HP 9 999 and MP 999 if either is below max; 2 →
   MP; 1 → HP (SE 0x3c with mask bit 7). Teleport (7) does nothing here.
4. A status change reloads the party's field models (`ReadPlayerJobModel`).
5. `from_menu` and something happened: the caster loses +0x19 MP.

Returns whether anything happened.

---

## 5. The Magic screen's lists

### 5.1 `CreateMemberMenuCommand(member)` (ARM)

*Set* = the categories of the commands granted by the member's innate (+0x2f4) and set (+0x302,
positive ids) abilities with a command and a level mask (+0x18 ≠ 0); *all* = *set* plus those of
every learned ability (bag bits GameClass+0x214f4 or the member's +0x9c, ids < 128) that is not
hidden (+0x24 & 0xc); *known* = the categories of every spell the member knows. A command is
listed with field flag bit 0, side mask 0 or matching +0x32, and (bit 1 and categories ∩ *all*)
or (bit 2 and categories ∩ *known*); it is **enabled** when its categories meet *set*. The list
(`*(GC+0x34440)`, count GC+0x34430) is sorted by +0x2b with `GameClass::QuickSort` — **not
stable**: equal keys come out in that algorithm's order (ported exactly).

### 5.2 `MakeList_Mgc(member, command)` (ARM)

The list is reset (mode 2, cursor / top 0, +0x17664 = −1, the selectable bits, ids), then
`MakeListToCommand(member, command, false, true)` (`battle/commands.py`: known spells of the
command's categories in table order, unknown ones as 0 unless command +0x2c bit 3, padded to the
columns). With entries: each entry's icon kind (u16 at GameClass+0x1806c) is 0x6a / 0x6c / 0x6e
for command category bit 1 / 2 / 3 (**bit 0 alone: stop here**; none: 0); the mode becomes the
column count (3 with command +0x1e bit 2); entry *k* is **selectable** when the member's castable
bit is set and the spell is field-usable (+0x20 bit 0), costs ≤ MP, the member is not KO / stone /
silenced (status & 0xc8), not a toad (status bit 5) unless the spell sets status with mask bit 5
(Toad itself, which toggles it back), and it is not Teleport unless in the field with
`IsTeleportEnabled`.
The count is rounded up to the columns.

---

## 6. The Item screen (ARM — `MenuClass::ItemFunc`, one frame)

States (MenuClass +0x40): 0 list, 1 an item picked up (touch long press), 2 the mode row, 3 the
discard dialog, 4 equipment details, 5 the target window, 6 the Memory screen, 10 the last one
was used, 12 just sorted, 13 a *use?* dialog. Every frame starts with `ReserveSoft(0, 1)`.

* **List** (two columns; cursor +0x28, rows +0x2c8 = last occupied bag slot + 1, even, ≥ 2): Left
  / Right ±1, Up / Down ±2 (kept inside the rows; the list scrolls by row = cursor/2); OK (or
  tapping the cursor row) in mode 0 → §3.3 after `IsItemSelect` (buzzer if not), in mode 2 →
  `IsItemDelete(ask)` (state 3); the Sort key on equipment → state 4; Cancel / Back leaves the menu.
  Touch: a row tap moves there, a 30-frame press (+0xbb4 ≥ 30 on row +0xba4) picks the item up
  (state 1); dropping it on another row (+0xbb8) swaps the two bag slots. The mode buttons: Use
  (0x93) / Discard (0x95) set +0x2bc; Sort (0x94) sorts the bag (`SortItem`; the shown sort row
  +0x2cc = GameClass+0x21420, which cycles 0..2) → state 12.
* **Mode row** (state 2): Left / Right cycle the mode 0..2; OK: mode 1 sorts, else back to the
  list at the top; Cancel leaves.
* **Discard dialog** (state 3): *yes* (100) removes one (an undiscardable or empty slot: buzzer);
  *no* (0x65) / *cancel* (0x67) → list; anything else waits.
* **Target window** (state 5): Up / Down move between occupied positions (`GetNextMemberPos`; not
  with all-target), OK (or tapping the member — 0x192 with all-target) applies `ItemEffect` to
  +0x30 (all with +0x2c4 → +0x2b4) — buzzer if it did nothing; the last one used → state 10 (6
  frames, then the list). Touch: tap a member twice, or the *all* button. Cancel / Back → list.
* **Memory screen** (state 6): rows 0..5 (Up / Down wrap); the ± buttons (+0xbb0 = 20000 + 2·row +
  1 for plus) add / take the item's points to the row's delta while the new value stays ≥ the
  current one, the items used ≤ the quantity and the value < 255 + points; OK (0x170) with items
  used opens the confirmation (system message 0x15c, `SetRemainDialog`), *yes* runs
  `UpdateMemoryParam` (the items leave the bag, every Recollect value below 255 gets its delta,
  clamped 10..255, `SetMemberEquipStatus` for every character); Cancel closes. **On Android the ±
  buttons are touch-only** — the keys only move the row.

## 7. The Magic screen (ARM — `MenuClass::MagicFunc`, one frame; returns 1 to close the menu)

* **Commands** (state 0): `SelectMember` — OK enters the spell list when there are commands,
  Cancel / Back leaves the menu, L / R / a swipe / a member icon / the arrows change member (SE 1,
  `SetMemberEquipStatus`, the stat panel); Up / Down / a row tap move the cursor (clamped) and
  rebuild the spell list beside it. A member change rebuilds the command list.
* **Spells** (state 1; cursor GameClass+0x17658, columns +0xbfc): Cancel / Back → commands; the
  member keys → that member's commands; Left / Right ±1, Up / Down ± columns; OK (or tapping the
  cursor) on a selectable spell (SE 1 **twice**; not selectable: buzzer): a field-event spell
  (+0x3c, e.g. Teleport) with enough MP runs `CallItemEvent(+0x3c − 1)`, costs its MP and returns
  +0x20 bit 4 (close the menu); otherwise the target window (first occupied position).
* **Target** (state 2): Up / Down (single target; SE 1 even when nothing moves), the all-toggle
  keys (0x250050, or 0xa0104 held while all) or the *all* button switch single / all when the
  spell allows it (+0x44 bit 1); tapping a member row selects it **without checking it is
  occupied**; OK casts `UseMagic(spell, true)` — success → state 3 with the spell list rebuilt (the
  cursor kept), failure → buzzer. Touch: tap a member twice, or the *all* button (first tap
  switches to all, the second casts).
* **After a cast** (state 3): enough MP → target again; else back to the spells.

## 8. Mobile (FFL) — preserved differences (DEC, `class_5`)

The Java port (`method_162` = UseMagic, `method_173` = IsItemDelete, `method_172` = the row count,
`method_98` = CreateMemoryList, the Item screen inside `method_87`) differs:

* **Five party positions**: all-target covers 0..4, the target window 0..5.
* **No `CalcParamLimitAdjust`** in the restore formula (Mobile stats stop at 99).
* **Every successful item use consumes the item** (Android: only with use bit 4); an event-only
  item is always consumed.
* The item target window never sets the all-target flag (field_105 is only the bag-full flag
  there): an all-target item heals position +0x30 alone unless field_105 was left at 1.
* **Keys only**: OK on a row first selects it (state 1), OK again on the same row uses it, OK on
  another row swaps the two (Android: touch drag); Cancel in the list opens the mode row (Android:
  leaves); L / R page by 15 rows.
* **Memory screen by keys**: Left / Right adjust the row (0..4), row 5 is OK; values are capped at
  **99** (Android 255); the confirmation is message 348.
* Dialog results 100 / 101 / 102 (Android 100 / 0x65 / 0x67); sound ids differ (toggle 17,
  Android SE2 0x2d).

## 9. Quirks worth keeping

* An undiscardable item answers *yes* to `IsItemDelete`, leaving the screen in the discard state.
* `UseMagic` re-equips the caster (`SetMemberEquipStatus`) on every call.
* The variance roll happens for every living target, full or not.
* A Remedy-style mask with bit 15 clears status bits 16–31.
* Chemist medicines (formula 3) heal by the **caster's** max HP.
* Touching a member row in the Magic target window accepts an empty position; the Item window
  checks it.
* The Teleport colour rule (grey outside the field) is not the selection rule.

## 10. Open

* The oracle here feeds the potential words (+0x28c) as data; `SetMemberPassiveAbility`, which
  builds them, is ARM-verified separately (`job_progression.md` §6.3, `tools/job_oracle.py`).
* The widgets' drawing (`ResetWidget`, `ReadMenuImage_All`, the stat panel) — presentation.
* Who opens state 13 (a *use?* dialog) — not reached from `ItemFunc` itself.
