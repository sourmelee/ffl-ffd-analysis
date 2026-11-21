# Contract: the Ability, Job and Formation screens, for FFSmith and FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → engines hand-off, 2026-10-13 (FFOracle 0.21.0). Audience: FFSmith (implements it
now) and FFSeraph (Astra; reference, nothing changes there). Goal: setting and removing
abilities in the cells, changing job with the before / after preview, raising a job's level
cap, and the formation (rows, order) — exactly as the original, **without reopening the
Android binary**.*

Canonical spec: `formats/ability_job.md`; executable model `ffd/menus/ability.py`; vectors
`tests/fixtures/menu_ability_vectors.json` (`fforacle.menus.ability/1`, produced by the
original `libjniproxy.so` under `tools/ability_oracle.py`). Labels **ARM** / **DEC** / **DATA**
as in the battle contract. Where this guide and `ability_job.md` disagree, `ability_job.md`
wins.

---

## 1. What to implement, in dependency order

| # | piece | original | model | spec | label |
|---|---|---|---|---|---|
| 1 | the cells: set / add / release / fits / move up | `GameClass::SetMemberSlotAbility`, `AddMemberSlotAbility`, `ReleaseMemberSlotAbility`, `IsSetMemberSlotAbility`, `IsSetMemberSlotAbilityToUpper` | `set_member_slot_ability` … | §2 | ARM |
| 2 | the innate list, the ability list, its sort, the set-check bits | `InitMemberAbilitySlot`, `CreateMemberSelectAbilityList`, `SortMemberSelectAbilityList` (exact `QuickSort`), `MakeList_AbilitySetCheck`, `IsAbilitySetCheck` | `init_member_ability_slot` … | §3 | ARM |
| 3 | `SetJobStatus(member, init)` and `ChangeJob` | same names | `set_job_status`, `change_job` | §4 | ARM |
| 4 | the Ability screen (states 0, 1, 0x14–0x17) | `MenuClass::AbilityFunc`, `CreateSelectAbilityList` | `ability_func`, `create_select_ability_list` | §5 | ARM |
| 5 | the job list, the Job screen (states 0, 1, 2, 10) with the preview and the cap raise | `MenuClass::CreateJobList`, `JobFunc`, `keep_jobStatus`, `back_jobStatus`, `GetMemberJobLvMax`, `GameClass::IsJobAllMaster` | `create_job_list`, `job_func` … | §6 | ARM |
| 6 | the Formation screen | `MenuClass::FormationFunc`, `FieldClass::SwapPartyMember` | `formation_func`, `swap_party_member` | §7 | ARM |
| 7 | opening the three screens (the job change happens when the Ability screen opens) | `MenuClass::InitMenuMode(1 / 2 / 7)` | `open_job_screen`, `open_ability_screen`, `open_formation_screen` | §8 | ARM |

`SetMemberEquipStatus` stays your stat code (`contract_field_use.md` §1); `SetJobStatus` is
part of this contract because the Job preview and the job change depend on its exact output.
The passive / potential words come from `SetMemberPassiveAbility` (`job_progression.md` §6.3).

## 2. The data an engine must carry

* Job: side mask, growth % ×7, base cells, innate ×6, the 20 learn entries (kind, id), menu
  order, the job-levels flag. Ability: cells, category, priority, command, equip-ability bits,
  flags, the two sort bytes (+0x29, +0x2a). The level table (EXP thresholds, HP / MP / stat
  bases).
* Member: job, side, EXP, the stat-up bonuses, the five equipment slots, job levels on, JP, the
  20 job levels and caps, the innate list, the cell count and six cells, row. Party: the
  learned-jobs bits, the order of the party positions.

## 3. Decisions an engine has to make (the original leaves them open)

* **Formation on keys.** Android's touch list turns OK on a row into a chosen row (the routine
  reads only the list); Mobile handled OK itself. A keyboard engine maps OK to "choose the
  cursor's row" — pick, then the same row toggles front / back, another row swaps.
* **The sort wait.** After a sort the Ability screen waits for one key or touch (states 0x14 /
  0x15); keep it or skip it (Mobile skips it) — nothing else depends on it.
* **The job preview's models and the job-level view** are presentation.
* Item 0's count rises on every job change (§4 of the spec) — harmless; keep it for the
  vectors, hide it from the bag.
* **Where the cells live.** The original indexes the cells as `+0x304 + 2·cell` and, on paths
  not reachable in play (the list opened with the cursor on an innate row), with a negative
  cell: −1 is the cell count, −2 … −7 the innate list, −8 its count. Keep the innate count,
  the six innate ids, the cell count and the six cells as one array of 14 s16 (FFSmith:
  `JobMember::area`) and the vectors replay as they are.
* **Party positions.** The routines work on 8 positions; an engine with fewer (FFSmith keeps
  five per side) skips the rest with the cursor and stores the party without gaps.

FFSmith 0.9.0's choices: keys as in `src/host/host_ability.cpp`'s header (Ability: L sorts,
Left / Right change member; Job: the D-pad on the mode row and the grid, L / R change member,
Left / Right toggle the preview's job-level view; Formation: A chooses the cursor's row,
Left / Right the front / back row); the sort wait kept; the cap dialog answers A yes / B no; a
new game knows Jobless, heroes (chara_set 0..7) have the job system on, every cap starts at
3; events 0x6d (LearnJob / ForgetJob) and 0x73 (AddJp) run on the engine's state
(`progression_ops.py` semantics); the stat code takes SetJobStatus's stats (+0x1d4) as the
maxima.

## 4. Conformance

`menu_ability_vectors.json`, per record `case` (19 routines + the three screens + the opener):

* `state` — as the field-use vectors (`contract_field_use.md` §4), plus `levels` (hex of the
  level table) and, for the Formation screen, `form` = `[chosen, row, drag row, drag item,
  marks]` (the touch list).
* `args` — the call's arguments (screens: the frame's input as in the field-use vectors; the
  touch ids are MenuClass words in the image: +0xba8, +0xbac).
* `expect` — `ret`, `gc` (changed bytes; pointer words and the QuickSort scratch excluded),
  `hooks` (`["SE", id]`, `["Dialog", message]`, `["SetRemainDialog", b]`,
  `["DialogSelectSE", 2]`, `["SetUserValue", 0, job]`, `["ReserveSoft", a, b]`, `["MoveSlide"]`,
  `["ResetWidget"]`, `["JobModel", slot]`, `["SetAnimeID", id]`, `["SetParentData"]`,
  `["Release"]`, `["DisposeImage", id]`, `["SetControlMember", pos]`, `["InitMenuItemCtrl"]`,
  `["InitMenuItemCtrlSelectParam", 0]`, `["print", "SetEquipStrong", member]`), `rand_used`,
  and `form` (the row marks) for the Formation screen.

**Engine projection** (`tools/ability_oracle.py export-engine` → FFSmith
`tests/unit/data/menu_ability_vectors.json`, schema `ffsmith.menus.ability/1`; the 546 vectors but one — the one left out ends with eight
cells, which would be the selected-ability list at +0x310 / +0x312). Per record:

* `items` `[id, type, flags, job mask, 4 × sort stat]`; `jobs` `[id, side, equip types, class,
  [growth ×7], cells, [innate ×6], [learn kind ×20], [learn id ×20], order, flags]` — every
  other byte of a 0x98-byte job record is 0 (a job level above 20 makes `SetJobStatus` read
  the learn table past entry 19, i.e. those bytes); `abilities` `[id, cost, category,
  priority, command, +0x22, +0x24, +0x29, +0x2a]`; `spells` `[id, category]` (ids < 256, for
  the linked-spell test of `IsMagicLearn`); `links`; `levels` (hex); `dialog` (GetDialogResult).
* `before` / `after`: `members` `[record, index, hand, job, side, EXP, [4 HP / MP bonuses],
  [5 stat bonuses], [5 equipment], lock, +0x128, +0x12c, job system, JP, [20 levels], [20
  caps], level byte, HP, MP, row, [7 base], [7 stats], [13 words +0x1f0..], magic hex, ability
  hex, [14 s16 +0x2f4..+0x30f]]`, `count`, `bag`, `party`, `bag_magic`, `bag_abil`, `game`
  `[job count, ability count, 3 learned-job bytes, GameClass+0x4deb0]`, `sel` `[count, ids]`,
  `list` (the equipment list: mode, ids, cursors, the 20 bit words — the set-check bits),
  `menu` (`[offset, word]` of the non-zero MenuClass words 0 … 0xc0c), `form` (the touch list).
* `ret`, `hooks`, and **`equip_log`**: every `SetMemberEquipStatus` result in order —
  `[record, HP, MP, +0x128, +0x12c, [7 stats +0x1d4..], [13 words +0x1f0..]]`; an engine
  applies these instead of running its own stat code (Recollect rewrites +0x1dc..).

## 5. FFSeraph notes (read-only)

FFSeraph's ability-slot placement (`ABILITY_SLOTS.md`) follows the same cells; nothing in
FFSeraph changes with this release.
