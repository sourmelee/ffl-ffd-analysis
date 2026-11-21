# Intake brief: the battle menu and target selection, for FFSeraph (Astra)

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → FFSeraph, 2026-10-19 (written in 0.22.2 against evidence commit 0.22.1). **Status:
ready, not requested.** FFSeraph's gameplay stays pinned to FFOracle 0.13.0 / `35d1207…` and its
presentation to 0.19.0 / `c0cc668…` until the user scopes this intake, as they did for 0.1.83.
This brief is guidance, not evidence: freeze the files of §3 from the evidence commit, never from
the working tree. Report classes: **BLOCKER CLOSED** (§2) and **NEW VECTOR COVERAGE** (the rest).*

Canonical spec `formats/battle_menu.md`; hand-off `contract_battle_menu.md` (its §3 has the
keyboard equivalences, §5 the notes on FFSeraph's current port). Where this brief and the spec
disagree, the spec wins.

---

## 1. Scope

**Evidence checkpoint: `b17a6a6af50daa34eaa3e5d0b1f527d9ee625b6b` (FFOracle 0.22.1).** Against
the gameplay pin `35d1207868f7ef3b072d0d529b5b08a56b4bdb96` it adds the battle menu model, its
ARM oracle and 918 vectors, and changes **one function** of a pinned model:
`ffd.battle.auto.record_last_command` (§2). Against the presentation pin
`c0cc6681b255aace4c8695688b418df374d21897` nothing battle-side changed except those files.

In scope: the 32 routines between "a member's ATB is full" and `SetCommand`
(`contract_battle_menu.md` §1 lists them): the command list, the spell / item lists, the target
cursor, the one / all and side buttons, the remembered target and command, the menu queue and
member switching, Auto-battle's hand-off, the keypad routines the Android build no longer calls.

Out of scope (already pinned, or elsewhere):

* `SetBtlPlayerAbility`, `IsAbilityUse`, `CheckBattleMenuCommand`, `StartSelectCommand`,
  `MakeListToCommand`, `SetAutoModeCommand`, `SetCommand` / `SetAtkTargetBuf` — the 0.13.0 battle
  core (`battle_resolution.md` §8.7, §8.15, §10; `command_oracle_vectors.json`). The menu vectors
  record them as hooks with their arguments.
* `StartBattleMenuEquipChange` / `BattleMenuEquipChange` (states 4 / 5) — `equipment.md` §9,
  **decompile-level only**: no ARM vectors yet (the 0.19.0 equipment vectors cover the Equip
  screen and `IsEquip`, not this). The menu vectors stop at the hook; which entries the battle
  equipment list enables *is* ARM here (`skillcheck`, scenario `equip`). In the frozen
  `battle_menu.md` / `contract_battle_menu.md` of `b17a6a6` the reference reads "§8"; §9 is right
  (corrected in 0.22.2).
* Widget internals (scrolling, row geometry, fonts, the scroll bar), the battle HUD windows
  (`DrawPlayerParamWindow` …) — not decoded; the vectors record the widget calls only.
* The Mobile (FFL) differences — `battle_menu.md` §8, preservation only.

## 2. BLOCKER CLOSED: the Memorandom question in `docs/BATTLE_CONTROLS.md`

> Does ARM preserve −1 in member +0x494 for `EndBattleMenu(true)`, `configCommandMemory` 1, actor
> act bit30 set?

**Yes.** With the cursor-memory option exactly 1 (GameClass+0x1a158; 0, 2 and −1 write nothing),
a committed `EndBattleMenu` calls `SetCommand(actor, command)` and then writes the member record's
reset:

| member offset | written | note |
|---|---|---|
| +0x494 (s16 command) | −1 | stays −1 for a Memorandom pick |
| +0x498 … +0x49f (play kind, depth) | 0 | |
| +0x4a0, +0x4ac, +0x4b4 (picks, modes, target slots; 8 bytes each) | −1 | |
| +0x4a8 (hands), +0x4bc (entries) | — | not reset |

Then, **only when act bit30 (BTLACT +0xc0) is clear**: +0x49c = depth, +0x494 = command, +0x498 =
the play kind (+0x4d0) and per depth the pick, hand, mode, entry and (only where there is a
target actor) the target's slot. The original's loop runs to the depth count (+0x478); the
vectors use depths 0–4.

For FFSeraph (`src/battle_command_commit.cpp`, `endBattleMenu`): drop the `Unsupported`, keep the
reset as written, and skip everything from `m.put32(0x49c, …)` on when bit30 is set. The frozen
0.13.0 `record_last_command` (`build/battle-targets-0.13.0/ffd/battle/auto.py`, `fbeedd4c…`) wrote
+0x494 before the bit30 test; 0.22.0 corrected it (`2b88fe76…`). No 0.13.0 fixture covers this
path: every 0.13.0 vector replays unchanged on the corrected model.

Vectors: case `endmenu`, indices 116 and 124 (random) and 906–917 (scenario `endmenu:memo`;
906 and 912 are the bit30-clear controls). The 0.13.0 order fails exactly the twelve bit30 cases.

## 3. Inputs to freeze from `b17a6a6…`

SHA-256 of the committed blobs (`git show b17a6a6:<path>`):

| path | bytes | sha256 |
|---|---|---|
| `docs/formats/battle_menu.md` | 26910 | `2a6efd4706449491fb44bf2bfe3e0d66a7c221fc4bc6eb58d804284bbdb1fe28` |
| `docs/development/contract_battle_menu.md` | 10373 | `4b23db08996bd7518687dd81a015ee5572c7eb9d31e35c89c5318c477b3948e3` |
| `ffd/battle/menu.py` | 93421 | `1c92ff1693373b3f83b83526e5b0eb8a32b3c4e43b5f4afe938feafe84c11685` |
| `ffd/battle/menu_vectors.py` | 15680 | `6366ead8e3bd5a0fea557a27660a3e6b4ace7406a10279a671f982174b5cc604` |
| `ffd/battle/auto.py` | 24453 | `2b88fe7653f248647bbbd6dff3df739c5b68da3b7531cb79d030af2053e785bd` |
| `tools/btlmenu_oracle.py` | 86543 | `5424b7de2c7c2de0bfcae649d25a455d77b4186d80773dd8aeb6310b2ce17b61` |
| `tests/test_battle_menu.py` | 12282 | `8a6365efd28dc30fa94c9e98746c117bf3455d2c14ff17733b4613d3bafa95e5` |
| `tests/fixtures/battle_menu_vectors.json` | 16913382 | `1848492621e95b52e50ba1fc423093e6248784549be4770b95a22c5aaa45e9b8` |

Unchanged authority (identical at `35d1207…` and `b17a6a6…`; the presentation pair also at
`c0cc668…`) — verify, do not re-import:

| path | sha256 |
|---|---|
| `docs/development/contract_ffseraph_battle_core.md` | `212e9d2043644a4080c5ea019b2fe2b1f7e7dd75d37ed3afc9484ff83c1e4d4e` |
| `docs/development/contract_ffseraph_event_vm.md` | `a2ccad6334722142dd99200382bb9a1fe77566a5d28cb51b6bc8c788c858a9b8` |
| `docs/development/contract_battle_handover.md` | `d0f109ec030294b1af1643b312dc3dda8c9f7045099ac43de4e03c5d5b087b54` |
| `ffd/battle/commands.py` | `c224884ec16f1d896edf90b04784e555a2fd4ce4bb6f209aba8773e7d9549471` |
| `ffd/battle/scheduler.py` | `9ed627e9827a481553586d8f0d31c1cb8c0ee86aa018f302e93c23832f652762` |
| `ffd/battle/death.py` | `3f8ee0ecdffd24ceb416d6481bd4c45df5d775f1b31113c0f20ed5cc5068c5ae` |
| `tests/fixtures/battle_oracle_vectors.json` | `110ecec1b9354f9f135f8e462fff848668a112ce884fd52f5de4e87fecb166ae` |
| `tests/fixtures/command_oracle_vectors.json` | `33ad4dfcc65be8cea05f9aee88da4d87cb2e3b5717bbc4606bbe8d355af1bc61` |
| `tests/fixtures/action_oracle_vectors.json` | `f779d8efcdcc5ad55bddc28841d3553f58b4b6d97349f38b190ec223dabd6228` |
| `ffd/battle/presentation.py` (0.19.0 pair) | `d89fa3a99ef126bbcde78ee969398e6de0522aeef17ece8eae73e511fc38bad8` |
| `tests/fixtures/battle_presentation_vectors.json` (0.19.0 pair) | `91c529ca061f469fa199861b876cc35b68c0962fdebbf80be3c82a780e0b5cf5` |

The one intended change to a pinned model: `ffd/battle/auto.py` `fbeedd4c…` → `2b88fe76…`
(`record_last_command` only).

A freeze script in the shape of `tools/freeze_battle_presentation.py` fits unchanged: `COMMIT =
'b17a6a6af50daa34eaa3e5d0b1f527d9ee625b6b'`, `BASELINE` the gameplay pin, `FILES` the first table,
`UNCHANGED` the second, schema check `fforacle.battle.menu/1` and the inventory of §4, transport
`b'FOV1' + encode(package)` through `import_oracle_vectors.encode` (the document has no
non-finite floats and no duplicate keys).

## 4. The fixture

`fforacle.battle.menu/1`; `so_sha256` `4c6dec4cec9cb58dddcb85a7dd70e289356d55564902949da2a21844b38ef93e`
(the same `libjniproxy.so` as every pinned fixture); `seed` 20261014, one stream per family and
per scenario (adding a scenario appends vectors, the others stay byte-identical). Each vector:
`case`, `routine`, `args`, `state` (the world as runs `[offset, hex]` per image, plus `inp`,
`party_count`, `list_adj` and the field-use tables: `magic`, `commands`, `jobs`, `abilities` …),
`expect` (the **changed** runs of each image, `ret`, `hooks`). Replay = apply `state`, run, diff
each image against `state`, compare runs, `ret` and the hook list exactly.

Inventory (918) by how FFSeraph can replay it:

| class | cases (count) | what it needs |
|---|---|---|
| **A — state only** | `tgtlist` 30, `tgtmode` 8, `tgtok` 8, `settgt` 20, `addmq` 8, `mqset` 8, `getmq` 4, `topmq` 3, `resetmq` 8, `actok` 24, `menustop` 28, `resetsel` 2, `updcmd` 3, `startmenu` 14, `selitem` 24; keypad: `moveply` 28, `moveenm` 36, `cursormove` 20 (276) | the `BattleState` image (the vector's `bc` covers BattleClass 0 … 0x8140, FFSeraph's image 0x8bc8: the tail stays untouched), the member / item / magic / command images, the pointer map of §5 |
| **B — list adapter** | `inittgt` 12, `starttgt` 52, `onealll` 22, `skillcheck` 44, `skillstart` 44, `cmdlist` 16, `endmenu` 44, `menuexec` 66 (300) | A plus the six list controls (`lists`: id +0x8, rows +0xa4, columns +0xa8, header +0xb8 / +0xbc, count +0xc0, items +0xc8, remembered single +0xe8, highlight +0xf8) and their item arrays (`itemmem`: 0x18-byte rows — +0 enabled, +4 icon, +8 text pointer, +0x10 id, +0x14 count) mapped onto `BattleControls::rows`; widget hooks compared by name and arguments |
| **C — touch frames** | `tgtexec` 116, `menumain` 68, `menuskill` 60, `menuitem` 60 (304) | a touch-shaped input path (`inp` start / move / hit rectangle, the widgets' busy / event / id / index, touch +0x6 / +0x8 / +0x10 / +0x14); a keyboard-only build skips these and follows `contract_battle_menu.md` §3, item 1 |
| **D — drawing** | `drawcur` 18, `tgtdraw` 20 (38) | the `DrawCursor` / `WidgetDraw` hooks; `tgtdraw` also writes the cursor actor (BC+0x7c60) |

`python tools/btlmenu_oracle.py export-engine --out FILE` (no ARM needed) projects every vector
onto named fields with actor slots instead of addresses (`fforacle.battle.menu.engine/1`,
`contract_battle_menu.md` §4) — the easier route for classes B and C when FFSeraph's rows do not
mirror the list controls.

## 5. The synthetic address space

Pointers in the images are addresses of the oracle's layout (`ffd/battle/menu.py`, top); a
replayer maps them to its own handles and back:

| address | is | FFSeraph |
|---|---|---|
| `0x2000_0000` + offset | GameClass (`gc` runs) | `BattlePersistentState` (below) |
| `0x2005_0000` + 0x1a8 + 0x840·slot | BTLACT *slot* (BC = `0x2005_0000`) | `battleActorHandle(slot)`; pointer fields: BC+0x6e20 menu actor, +0x7c60 cursor actor, +0x7ff0 + 8k queue cells, +0x80c8 + 8k queue scratch, actor +0x4a0 + 8k target actors |
| `0x2000_0000` + 0x1a180 + 0x4c4·chara | MEMBER_STATUS *chara* (actor +0x8) | `members[chara]` (`MemberStatusImage`, 0x4c4) |
| `0x200c_0000` + 0x100·slot | the actor's sprite object (actor +0x648): +0x2c / +0x68 y / h, +0x64 w, +0x8e visible, +0xb0 … +0xc8 the touch box | `BattlePlayerModel` box |
| `0x201f_4000` + 0x120·k | list control *k* (BC+0x6e50 → list 0) | `BattleControls::rows[k]` |
| `0x201f_5000` + 0x50·k | widget *k* (BC+0x6e70 → widget 0): +0x18 busy, +0x40 event, +0x44 id, +0x48 index | the list's result |
| `0x201f_5800` | the touch info | input adapter |
| `0x201f_7000` … | objects created during the call, in order (buttons 0xc0 bytes, move buttons 0xb0, scroll bars 0xc0; filled with 0x5a first, so the original's writes into them are compared); BC+0x6e58 / +0x6e60 the member-switch buttons | `targetButtons`, `actorSwitch`, `headings` |
| `0x203a_0000` + 0x2000·k | list *k*'s item array (u64 count, then 0x18-byte rows) | rows' values |
| `0x7c00_0000` + id, `0x7d00_0000` + id, `0x7e00_0000` + id, `0x4e00_0000` + id | the name of command / spell / item / monster *id*; a member's name is its MEMBER_STATUS address; a system message is its id | the label callback |

GameClass offsets the families read or write: +0xc language (small font for 1 / 2), +0x169d0
list style, +0x17654 / +0x1766c `MakeListToCommand`'s output (count, ids), +0x185c0 the i64 sort
keys (scratch, compared), +0x1a158 cursor memory (`configCommandMemory`), +0x1a180 the members,
+0x25338 → the bag's counts, +0x25380 the items (0x60, `BattleItemImage`); spells (0x58,
`BattleMagicImage`) and commands (0x30, `BattleCommandImage`) come as separate tables.

`inp`: `trigger` / `repeat` keys (Back 0x400000, member switch 0x82, left 0x10010, right 0x40040,
up 0x20004, down 0x80100), the touch answers (`move_len`, `move_x`, `move_y`, `start_x`,
`start_y`, `hit_rect`: −1 none, 10000 the list area, 0 … 12 a sprite), `auto` (what the stubbed
`SetAutoModeCommand` answers) and `sub_ret` (the stubbed `SelectTargetExec` in `menuexec`: bit0
confirmed, bit1 cancelled; `SelectItem` in `menuitem`: bit0 accepted).

## 6. Where FFSeraph's port meets the vectors (read-only survey of `src/`, 0.1.87)

| original | FFSeraph | open there | vectors |
|---|---|---|---|
| `EndBattleMenu` | `endBattleMenu` (`battle_command_commit.cpp`) | the Memorandom `Unsupported` (§2) | `endmenu` 44 |
| `StartBattleMenu` | `startBattleMenu` (`battle_menu.cpp`) | — (matches, incl. +0x638 = 0) | `startmenu` 14 |
| `BattleMenuExec` | `stepBattleCommandMenu` | Auto (`SetAutoModeCommand`), states 2–5, the cancel back to the spell / item list, key 0x82; the disabled-command test also runs for states ≥ 6 with the cursor open (the original skips it there; no retail state ≥ 6) | `menuexec` 66 |
| queue, `IsActActionEnable`, `CheckBattleMenuStop` | `GetMenuQueue` inline, `able()` | `AddMenuQueue`, `IsMenuQueueSetting`, `ResetMenuQueue`, `GetTopMenuQueue` | class A queue cases, `actok`, `menustop` |
| `StartSelectTarget` | `startBattleTargetSelection` (`battle_controls.cpp`) | the remembered target (BC+0x6e2d throws) | `starttgt` 52 (scenarios `order`, `memory`) |
| `CreateTargetIDList`, `InitTargetCursor` | `battleTargetIDs`, `targetCursor` | — (entries, order and buttons match) | `tgtlist` 30, `inittgt` 12 |
| `SetSelectTarget`, `ChangeTargetOne_or_All` | `setTarget`, keyboard rows | the one / all button; side change only for bit2 / bit0 (FFSeraph: `flags & 12` / `flags & 3`) | `settgt` 20, `onealll` 22, `tgtexec` |
| `StartSelectCommand` → `StartBattleMenuSkill` | `selectCommand` | the spell / item sub-list (`+0x1e` bit0 throws) | `skillstart` 44 |
| `CheckBattleMenuSkill`, `BattleMenuSkill`, `BattleMenuItem`, `SelectItem` | — | not ported | `skillcheck` 44, `menuskill` 60, `menuitem` 60, `selitem` 24 |
| `SetBtlPlayerCommand`, `BattleMenuMain` | `prepareBattleCommandList`, `selectBattleCommandRow` | member switching ("requires queued actor switching") | `cmdlist` 16, `menumain` 68 |

## 7. Suggested order, once scoped

1. §2 (`endmenu`) — closes the retained boundary with no new subsystem.
2. The queue and the "can act" tests (class A) — needed by member switching and by every menu
   hand-over.
3. The remembered target and the target list (`starttgt`, `inittgt`, `settgt`, `onealll`,
   `tgtlist`) — reached as soon as the cursor-memory option can be set.
4. The spell / item lists (`skillstart`, `skillcheck`, `selitem`, then `menuexec` states 2 / 3 and
   the Back paths) — reached by the first spell or item command in a story battle.
5. Auto-battle's hand-off (`menuexec` with `inp.auto`), then member switching (`menumain`,
   `menuexec` scenario `switch`).
6. Touch frames (class C) only if FFSeraph adds touch input; otherwise the keyboard equivalences.

Each step stands alone; none changes an expected output of the 0.13.0 or 0.19.0 pins.

## 8. Verification behind the evidence

32 routine families byte-exact against the ARM code, 300 random cases each, plus 48 forced
scenarios; complete instruction coverage except the crash-only null-actor paths, landing pads and
`__stack_chk_fail`; 129 hand-written semantic mutants of the model, all caught but one proven
equivalent (`battle_menu.md` §10). FFOracle's whole test suite (all 30 modules) passes on the
evidence commit and on 0.22.2, the 0.13.0 fixtures included.
