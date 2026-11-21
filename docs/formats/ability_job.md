# The Ability, Job and Formation screens (Android FFD; Mobile FFL differences)

[Documentation home](../README.md) · [Section index](README.md)

*2026-10-13, FFOracle 0.21.0. Executable model `ffd/menus/ability.py`; ARM oracle
`tools/ability_oracle.py` (23 families byte-exact against the user's `libjniproxy.so`, 300 random
cases a family plus 28 forced corner scenarios); vectors `tests/fixtures/menu_ability_vectors.json`
(`fforacle.menus.ability/1`, 546 cases; every non-equivalent mutant of the model is caught by
them); engine hand-off
`development/contract_ability_job.md`. Labels: **ARM** = every GameClass byte, the return value
and the recorded calls agree with the original under Unicorn; **DEC** = read from the
decompile only; **DATA** = checked on retail tables.*

Builds on `job_progression.md` (the tables, AP, the passive / command rules — ARM there) and
`equipment.md` (Remove all, Optimal, the equip-ability guard). This document adds the ability
cells, the ability list, `SetJobStatus` / `ChangeJob` on the GameClass image, and the three
screens.

---

## 1. The data (HIGH — ARM + DATA)

**Member** (GameClass+0x1a180 + i·0x4c4; besides the fields `job_progression.md` §2.1 lists)

| off | field |
|---|---|
| +0x32 | side mask (1 Light, 2 Dark) |
| +0x34 | job |
| +0x38 | EXP |
| +0x3c / +0x40, +0x3e / +0x42 | s16 max-HP bonuses, max-MP bonuses (summed) |
| +0x44..+0x4c | s16 STR … MND bonuses |
| +0x4e..+0x56 | the five equipment slots |
| +0xbc | bit 0: the member has job levels (the Job screen and job change need it) |
| +0xc0 | int JP: points to raise a job's level cap |
| +0xc4 + j / +0xd8 + j | s8 level / level cap of job *j* (0..19) |
| +0x114 | level − 1 (`SetJobStatus`) |
| +0x134 | int row: 0 front, 1 back |
| +0x1b8.. / +0x1d4.. | 7 ints: HP, MP, STR, SPD, VIT, INT, MND without / with the job-level bonus |
| +0x2f4 / +0x2f6 | s16 count / 6 × s16: the innate abilities |
| +0x302 / +0x304 | s16 count / 6 × s16: the **ability cells** |

**The cells.** An ability taking *n* cells (ability +0x10; 0 = none counted) holds its id in its
first cell and −1 … −(n−1) in the cells after it; empty cells are 0. The rows of the Ability
screen are the innate abilities, then the cells.

**Job record** (0x98 per job, `*(GC+0x4ddd0)`, count GC+0x4ddc8): +0x10 side mask, +0x1d..+0x23
growth % (HP MP STR SPD VIT INT MND), +0x24 cells at job level 0, +0x25..+0x2a innate
abilities, +0x54 + k / +0x68 + 2k learn kind / s16 id (20 entries), +0x90 menu order, +0x91
bit 0 job levels. **Ability record** (0x30, `*(GC+0x34410)`): +0x10 cells, +0x14 category,
+0x15 priority, +0x16 command, +0x22 & 7 equip ability, +0x24 flags (bit 2 upgrade / hidden from
the list, bit 3 hidden), +0x29 / +0x2a bit 0 sort keys. **Level table** (`*(GC+0x213f8)`,
boot §8): row *L* at 9·L — +2 s8 / +3 HP base, +4 / +5 MP base, +6 stat base; the EXP to reach
level *k + 1* is the BE u32 at 0x10 + 9·k. GameClass+0x21524: 3 bytes, the jobs the party has
(bit = job).

## 2. The cells (ARM — `GameClass::SetMemberSlotAbility` & co.)

* **SetMemberSlotAbility(member, cell, id)** → 1 / 0: refused for a negative cell, an id < 1,
  or cell + cost > count. Cost 0: the id is written as it is. Otherwise every ability whose
  run covers one of the cells cell … cell+cost−1 is removed (the head is found through the
  negative offset a continuation cell holds; its continuation cells after it are cleared up
  to the count), then the run is written.
* **AddMemberSlotAbility(member, id)** (`ReadStartData`): the first cell *k* that is empty and
  has k + cost ≤ count — **only that first cell is tested**: an ability in the cells after it
  is overwritten. Returns 0 when the count is < 1 or no cell qualifies, else 1 (also when the
  id is < 1 — then nothing is written).
* **ReleaseMemberSlotAbility(member, cell)** → 1: the run covering the cell is removed.
* **IsSetMemberSlotAbility** — cell + cost ≤ count.
* **IsSetMemberSlotAbilityToUpper(member, cell, id)** → the cell to use instead, −1 none: the
  ability at *cell* is lifted; for u = 0 … cost−1 the start max(0, min(count−1−u, cell−u)) is
  tried — the first whose cost cells are all empty wins; then the lifted ability is put back at
  *cell* if its own run fits there (also after a hit).

## 3. The lists (ARM)

* **InitMemberAbilitySlot(member, reset)**: innate = the job's non-zero bytes +0x25..+0x2a;
  *reset* clears the six cells; each learned ability (< 0x80, below the ability count; the
  bag's bits or the member's) flagged +0x24 bit 2 replaces every innate entry of its category
  with a lower priority.
* **CreateMemberSelectAbilityList(member, commands_only)** — `job_progression.md` §6.2 (the
  list at GameClass+0x2152c, count +0x21528).
* **SortMemberSelectAbilityList(member, mode)**: an i64 key per entry (GameClass+0x185c0), then
  the original `QuickSort`. Key = id + 1; mode > 1 adds (cost + 1) << 28; mode ≠ 0 adds
  (+0x29 + 1) << 16 | (+0x2a bit 0 ? 1 : 2) << 24; modes 0 and ≥ 3 add (k + 21·j + 1) << 16 for
  the first job *j* (0..19) whose learn entry *k* (kind 1) teaches the ability or one of its
  category (none: j = k = 0). The screen cycles modes 0 → 1 → 2.
* **MakeList_AbilitySetCheck(member)** / **IsAbilitySetCheck(id)**: bit id − 1 of 0x50 bytes at
  GameClass+0x1856c for each listed ability the member already has — in the innate list or a
  cell, itself or a stronger one of its category.

## 4. SetJobStatus and ChangeJob (ARM)

**SetJobStatus(member, init)**: level = the thresholds reached (at most 98); cells = job +0x24,
+ 2 for job 1 (Freelancer) once its level is ≥ 20, + 1 for each of the first *job level* learn
entries of kind 3 / id 1 while below 6 (job level = +0xc4 + job when the job has levels, else
0); *init* → `InitMemberAbilitySlot(member, true)`. Stats from the level row: HP =
max(1, ((s8 +2 << 16) | +3 << 8) · growth / 100), MP likewise, each stat max(1, +6 · 256 ·
growth / 100) — all ×256. Base (+0x1b8..) = that + the bonuses ×256; final (+0x1d4..) = that +
job level % of it + the bonuses. Both >> 8, clamped 1 … 9999 / 999 / 255. With *init*, every
learned job with levels and a level > 0 re-teaches its first *level* entries (spells < 256 not
yet known into +0x5c; abilities < 128 not yet known into +0x9c, each followed by
`InitMemberAbilitySlot(member, false)` and `SetJobStatus(member, false)`). Last
`SetMemberEquipStatus`.

**ChangeJob(member, job, unequip = true)** → 1: with *unequip* each equipment slot goes back to
the bag — count + 1 capped 0..99 unless the item's type is 0x19; **an empty slot counts item 0**
(its count rises by up to 5 per change); a count that becomes 0 frees the item's bag slot, one
that was 0 takes the first empty slot — then the slot is 0. Job = *job*;
`SetJobStatus(member, true)` (the cells are cleared).

## 5. The Ability screen (ARM — `MenuClass::AbilityFunc`, one frame; menu mode 2)

MenuClass +0x28 = the row (innate rows first, then cells), +0x2c = the list row (0 = *remove*,
k = list entry k − 1), +0x2d0 = the sort mode, +0x3d0 = the equip ability (+0x12c & 7) when the
list was built.

* **Sort** (K_SORT or touch 0x18a, states 0 and 1): mode + 1 (C remainder 3), the list sorted,
  the set-check bits, scroll and list row 0, state 0x14 (from 0) / 0x15 (from 1),
  `ResetWidget`. States 0x14 / 0x15 wait for any key or a touch, then run as 0 / 1 and return
  to 0 / 1 at the end of that frame (menu mode 2 only).
* **State 0** (`GameClass+0x4deb0 & 3 == 0`): OK (or touch 10000 + row) on a cell → state 1, on
  an innate row → buzzer; Up / Down (or touch 10000 + row) move the row, skipping continuation
  cells and refusing them; L / R, a swipe, a member icon or the arrows change member — with the
  equip ability unchanged the list is rebuilt for the new member (row = the first cell), else
  `SetEquipStrongForAbility` (bag full: dialog) and on success `SetJobStatus` and the Equip
  screen (+0x14 = 5); Cancel: unchanged equip ability → `SetJobStatus(member, false)` and the
  menu closes (+0x14 = 0), else the same Optimal + Equip screen path.
* **State 0 after a job change** (`+0x4deb0 & 3 ≠ 0`): Cancel removes all equipment
  (`EquipTakeOffAll`; bag full: dialog) and opens the Equip screen with Optimal (+0x14 = 5,
  +0x44 = 3, +0x4deb0 |= 2); no member change.
* **State 1** (the list): OK (or touch 20000 + list row) on an ability — buzzer when the member
  already has it; when it or the cell's ability is an equip ability and *Remove all* could not
  succeed, buzzer + dialog 0x190; when its run does not fit at the cell, the cell from
  `IsSetMemberSlotAbilityToUpper` (and the row follows) or a buzzer; else (with the same guard
  for an equip ability it would overwrite) `SetMemberSlotAbility`. On *remove*: an empty cell
  buzzes, an equip ability needs *Remove all* to be possible. Then `SetMemberEquipStatus`, the
  set-check bits, state 0. Up / Down move the list row (clamped), scrolling by +0xbf4 / +0xbf8;
  Cancel or a touch on a row (10000 + row) → state 0.
* State 0x16 reopens on the member +0x3c (after a dialog); 0x17 closes the menu.

## 6. The Job screen (ARM — `MenuClass::JobFunc`, one frame; menu mode 1)

`CreateJobList(member)`: with job levels on, the jobs 1 … count−1 the party has and the
member's side may take, ordered by +0x90 (a selection sort swapping on a strictly smaller key);
+0x74 = the member's job's index; 14 job models reloaded.

* **State 0** — the mode row (+0x24: 0 change job, 1 raise a level cap; touch 0x45 / 0x46, or
  L / R), `SelectMember` (a new member: its job list, cursor 0), OK → state 1 (no job levels:
  buzzer).
* **State 1** — once every job is mastered (`IsJobAllMaster`) while Freelancer's level is 0:
  it becomes 20, dialog 0x1e2 / 0x1e3, SE 2, `SetJobStatus` (a swipe in that frame only
  switches member). Else Cancel → state 0; member switching (a member without job levels →
  state 0); the cursor: Right / Left ±1 with wrap, Up / Down in rows of four within the first
  twelve, touch 20000 + k. OK on a job, mode 0 → the **preview** (state 2): the stats now
  (+0x308..), the equipment / cells / HP / MP kept (`keep_jobStatus`, the slots emptied), the
  job changed and the stats with it (+0x33c..), changed back, restored (`back_jobStatus`: the
  kept cells set again with `SetMemberSlotAbility`), HP / MP capped to the max. Mode 1 → a
  yes / no dialog (0x6e) when JP > 0, the job has levels and its cap is < 20 (state 10), else
  buzzer.
* **State 2** — L / R or touch 0x188 toggles the job-level view (+0x2c; +0x6c8 = the party's
  highest level of that job, `GetMemberJobLvMax`) for jobs ≥ 2; Cancel → state 1; OK (or 0x189)
  on another job: `EquipTakeOffAll` (bag full: dialog) then the **Ability screen with the job
  change** (+0x14 = 2, +0x44 = 2); on the member's own job a buzzer.
* **State 10** — yes: cap + 1, JP − 1; no / cancel: back to state 1.

The job change itself happens when the Ability screen opens (§8).

## 7. The Formation screen (ARM — `MenuClass::FormationFunc`, one frame; menu mode 7)

+0x24 = the cursor position (0..7), +0x28 = the picked one (−1 none), states 0 / 1. The touch
list (MenuClass +0xc10) marks the picked row (item +0xb9); a chosen row (list +0x40 = 1, +0x48 =
the row) is picked in state 0 (state 1); in state 1 the same row again toggles the member's
row (+0x134 ^ 1), another row swaps the two positions (`FieldClass::SwapPartyMember`: both
emptied, then each takes the other's member; rows follow their members; the model slots
+0x54.. swap; +0x48 = 0, +0x4c = 3·distance for the animation) — two empty positions buzz —
then state 0, nothing picked. Keys: Cancel unpicks / closes; Up / Down move the cursor with
wrap over 8; Right / Left put the member under the cursor in the back / front row (state 0).
On Android the list widget turns OK into a chosen row; the routine itself never reads OK.

## 8. Opening (ARM — `MenuClass::InitMenuMode(mode, first, reset)`)

Common: +0xbe4 / +0xbe8 / +0xc04 / +0xc08 = 0; the state set; `ResetWidget`; *reset* clears
+4 / +8; +0x18 = 0; returns 1. **1 (Job)**: mode row 0, cursor 0, the job list, state 0.
**2 (Ability)**: +0x4deb0 bit 0 cleared; with +0x44 = 2 the job change runs here:
`ChangeJob(member, the chosen job)`, bit 0 set, the member's model reloaded, the job models
released, dialog 0x158, +0x44 = 0; then the list, row = the first cell, state 0. **7
(Formation)**: on *first* the touch list (+0x5f0 = 0, +0x20 = 2); every member's model; cursor =
the first occupied position, nothing picked; state 1 when +0xc = 0xd (the list rebuilt, +0x20 =
4), else 0.

## 9. Mobile (FFL) — preserved differences (DEC, `class_5`)

The Java port has the same routines (`method_89` CreateJobList, `method_95`
CreateSelectAbilityList, `method_96` SetEquipStrongForAbility, `method_92` / `method_93` the
equip-ability snapshot, `method_94` GetFreeSlotTop, the menu frame `method_87` modes 1 / 2,
`method_100` Formation). Differences:

* Job levels on = chara_set flags bit 0 (`field_191`); JP is `field_196`; the level cap limit
  is a global (`class_20.field_985`), not 20.
* **Ability screen, sorting**: the frame continues after a sort and, in the Ability menu, the
  wait state is left at once — no extra key press (Android waits for one). In the list,
  Left / Right page by 10.
* Member switching on the Ability and Job screens: L / R only.
* **Job screen**: the job-level view of state 2 scrolls by keys; the cursor's Up / Down from
  the third row clamp at 7 / 3 (Android clamps the cursor to 11 first: the same for up to
  twelve jobs); the highest job level is taken over 5 positions; dialog results 100 / 101 /
  102.
* **Formation**: 5 positions; OK picks and swaps (no touch list), OK on the picked position
  again **buzzes** (Android toggles the row); the swap waits for its animation (1 frame, then
  3·distance frames) before the members move.

## 10. Quirks worth keeping

* AddMemberSlotAbility checks only the first cell of the run (§2).
* Every job change raises item 0's count once per empty equipment slot (§4).
* The Job preview changes the job twice — the learn pass of `SetJobStatus(true)` runs both
  times, and the member's cells are restored through `SetMemberSlotAbility`.
* IsSetMemberSlotAbilityToUpper puts the lifted ability back even when it then reports a hit;
  `AbilityFunc` overwrites it right after by setting the new ability at the hit cell.
* The list's OK uses cell = row − innate count; with the cursor on an innate row (not reachable
  in play: the rows refuse OK there and a touched cell closes the list) that is negative and the
  original reads and clears `+0x304 + 2·cell` — −1 the cell count, −2 … −7 the innate list, −8
  its count.
* A job level above 20 makes `SetJobStatus` read the learn table past its 20 entries (the id
  bytes as kinds, the menu order / flags as an id) — not in retail, kept by the vectors.

**Verification notes.** Three mutants of the model cannot be caught because they change nothing:
a stable sort for `SortMemberSelectAbilityList` (its keys are unique — the id is in the low
bits), dropping `n < 9` from the cursor's Up rule (it only matters for a negative cursor), and
`SwapPartyMember`'s row argument (always 0: the position was emptied just before it is read).

## 11. Open

* The formation drag gesture (dragging a row sideways changes the member's row) — touch
  presentation, not modelled.
* `set_jobStatusList`, `check_jobMaster` / `check_jobAllMaster` are read by the drawing code
  only (the last two are ARM-checked here as plain routines).
