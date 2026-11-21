# Contract: the battle command menu and target selection, for FFSmith and FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → engines hand-off, 2026-10-19 (FFOracle 0.22.0). Audience: FFSmith and FFSeraph
(Astra) — for later: FFOracle's current focus is decoding, so nothing in either engine changes
now. Goal: the battle menu between "a member's ATB is full" and `SetCommand` — the command list,
the spell / item lists, the target cursor, member switching and the cursor memory — exactly as the
original, **without reopening the Android binary**.*

Canonical spec: `formats/battle_menu.md`; executable model `ffd/battle/menu.py`; vectors
`tests/fixtures/battle_menu_vectors.json` (`fforacle.battle.menu/1`, 918 cases from the original
`libjniproxy.so` under `tools/btlmenu_oracle.py`) and their engine view (`export-engine`, §4).
Labels **ARM** / **DEC** / **DATA** as in the battle contract. Where this guide and
`battle_menu.md` disagree, `battle_menu.md` wins. FFSeraph: the intake brief
`intake_ffseraph_battle_menu.md` pins the evidence (commit, hashes) and sorts the vectors by what
a replay needs.

---

## 1. What to implement, in dependency order

| # | piece | original | model | spec | label |
|---|---|---|---|---|---|
| 1 | the target entries (already in the battle core) | `CreateTargetIDList` | `create_target_id_list` | §2 | ARM |
| 2 | class → opening mode, the remembered target | `StartSelectTarget` | `start_select_target` | §2 | ARM |
| 3 | the list, its buttons | `InitTargetCursor` | `init_target_cursor` | §2 | ARM |
| 4 | confirming an entry; the one / all swap | `SetSelectTarget`, `ChangeTargetOne_or_All` | `set_select_target`, `change_target_one_or_all` | §2–3 | ARM |
| 5 | the cursor frame (touch) | `SelectTargetExec` | `select_target_exec` | §3 | ARM |
| 5k | the cursor frame (keys) — the original's dead keypad code | `MovePlayerTargetCursor`, `MoveEnemyTargetCursor`, `GetCursorMove`, `IsTargetModeEnable`, `IsSeleTargetEnable` | `move_player_target_cursor` … | §4 | ARM |
| 6 | opening / closing the menu, the cursor memory | `StartBattleMenu`, `EndBattleMenu` | `start_battle_menu`, `end_battle_menu` | §5 | ARM |
| 7 | the menu frame and its state machine, the target record | `BattleMenuExec` | `battle_menu_exec` | §5 | ARM |
| 8 | the queue of waiting members, passing the menu on | `AddMenuQueue`, `IsMenuQueueSetting`, `ResetMenuQueue`, `GetMenuQueue` | `add_menu_queue` … | §5 | ARM |
| 9 | the command list | `SetBtlPlayerCommand`, `BattleMenuMain` | `set_btl_player_command`, `battle_menu_main` | §5 | ARM |
| 10 | the spell / item lists, their enabled entries | `StartBattleMenuSkill`, `CheckBattleMenuSkill`, `BattleMenuSkill`, `BattleMenuItem`, `SelectItem` | `start_battle_menu_skill` … | §6 | ARM |
| — | drawing the target hands (presentation) | `SelectTargetDraw`, `DrawTargetCursor` | `select_target_draw`, `draw_target_cursor` | §3 | ARM |

Out of this contract (already specified): `SetBtlPlayerAbility`, `IsAbilityUse`,
`CheckBattleMenuCommand`, `StartSelectCommand`, `MakeListToCommand` (`battle_resolution.md`
§10), `SetCommand` / `SetAtkTargetBuf` (§8.7), `SetAutoModeCommand` (§8.15), the battle
equipment change (`equipment.md` §9 — decompile-level only, not ARM-run yet).

## 2. The data an engine must carry

* BattleClass: the fields of `battle_menu.md` §1 — state, menu actor, command, the two
  cursor-memory bytes, the dead time, the switch option, the command list (ids, count, enabled by
  id), the sub-list (columns, count, ids, enabled), the target cursor (open, class, mode, opening
  mode, entry, actor, settle counter), the menu queue (head, tail, 13 cells).
* Per actor: the menu record (+0x474 … +0x4d3), result bit19, the fields the "can act" test reads
  (status & 0x1ec0 / 0x18c0, state bit1, the Stop timer), screen x / y and the sprite box.
* Per member: the cursor memory (+0x494 … +0x4c3), +0x30 (castable-spell owner), +0x33 (hand).
* GameClass: the cursor-memory option (+0x1a158), the language (+0xc: small font).
* Spells (+0x10, +0x18, +0x19, +0x20, +0x44), items (+0x10, +0x1f, +0x20, +0x22, +0x24), commands
  (+0x1c, +0x1e, +0x20, +0x24).

## 3. Decisions an engine has to make (the original leaves them open)

1. **Keys instead of touch.** The Android routines take their input from list widgets, taps on
   sprites and swipes; a keyboard / pad engine does not have to emulate them. The equivalences
   that keep the original's decisions:
   * the list highlight moving one row = the vertical swipe (clamped, no wrap);
   * confirm = the lift on the highlighted row (`SetSelectTarget(id of the row)`; the command and
     spell / item lists pick the row only when it is enabled);
   * cancel = the Back key 0x400000;
   * left / right on the target list = the side button the list shows (−5 / −3 change side with
     `InitTargetCursor(4 / 0)`, −4 / −2 run `ChangeTargetOne_or_All`) — **not** "switch side
     whenever the class allows the other side": with a class of only "all enemies" in an ally
     cursor the original's button is the one-or-all swap (`battle_menu.md` §7);
   * the member switch = key 0x82 (`BattleMenuExec`) — the original's own key.
   Alternatively drive the target cursor with the dead keypad routines (§4 of the spec) — they
   move between sprites rather than list rows, which is how the feature-phone game played.
   Record the choice; both are faithful to *some* original.
2. **The widget layer.** The original's list controls own the highlight (+0xf8) and the remembered
   single entry (+0xe8); the vectors carry them. Scrolling, row geometry, fonts and the scroll
   bar are presentation (the vectors record the calls with their arguments).
3. **The stale-list rule** (only the target count is compared, §3.1 of the spec) and the
   one-past-the-end reads (§9) are observable; keep them if you replay the vectors.
4. **Float keys.** The touch rectangles are registered in the order of the key
   slot + (y + h/2)·100, computed as **one** fused multiply-add (C/C++: `(int64_t)std::fmaf(c,
   100.0f, (float)slot)`), not a product rounded first — the two differ for some sprite heights
   (spec §3) and the vectors include such keys. The enemy cursor keys of `CreateTargetIDList`
   are in the battle core already.
5. **Memory safety.** `ResetMenuSelectParam` crashes without a menu actor; the Back paths never
   reach that case. Do not "fix" the inverted test into clearing the record — the record survives
   Back in the original.

## 4. Conformance

* Replay `tests/fixtures/battle_menu_vectors.json` with `ffd.battle.menu_vectors.replay` (the
  model) — or project it for an engine: `python tools/btlmenu_oracle.py export-engine --out
  FILE` writes `fforacle.battle.menu.engine/1`: per vector `{case, routine, args, before, after,
  ret, hooks}`. `before` / `after` (`ffd.battle.menu_vectors.project_state`):
  * `bc`: the named BattleClass fields (`state`, `actor` as a slot, `cmd`, `mem_on`, `mem_cmd`,
    `delay`, `switch`, `touch` [press, drag, lift], `cmd_n`, `cmds`, `cmd_on` (enabled ids),
    `cols`, `list_n`, `list`, `list_on`, `tgt` {on, class, mode, mode0, id, actor, settle},
    `frame`, `start`, `control`, `mq` {head, tail, cells, tmp} …);
  * `actors` (13): present, slot, side, id, member, mp, status, state, result, act, stop, x, y,
    obj, `record` {depth, kind, pick, hand, mode, target, entry, raw}, wait, song;
  * `members` (8): chara, hand, equip, `last` {cmd, kind, n, pick, hand, mode, slot, entry};
  * `lists` (6): id, count, items [enabled, icon, text, id, count] (text as `['msg', id]`,
    `['member', i]`, `['enemy', id]`, `['command', id]`, `['magic', id]`, `['item', id]`), sel,
    alt, head, head_id, cols, rows;
  * `widgets` (6): busy, event, event_id, event_index; `touch`; `objs` (13 sprite boxes); `gc`
    {cursor_memory, mklist, language}; `inp` (the frame's keys and touch answers).
  * `hooks`: the model's call names with their arguments — `SE`, `StartSelectTarget(class)`,
    `EndBattleMenu(commit)`, `SetCommand(slot, command)`, `StartBattleMenu(slot)`,
    `SetChrWaitAnim(slot)`, `MakeListToCommand(member, command, 0, memorandom)`, the widget calls
    (`ListCreate(list, n)`, `Button([new, k], kind, id, p3, text, x, y, w, h)`, `AddItem` …);
    created objects are numbered in creation order.
* An engine that implements the touch routines replays them all; a keyboard engine replays at
  least `tgtlist`, `settgt`, `starttgt`, `inittgt` (entries and buttons), `onealll`, `moveply`,
  `moveenm`, `cursormove`, `skillcheck`, `skillstart`, `selitem`, `startmenu`, `endmenu`,
  `menuexec`, `addmq`, `mqset`, `resetmq`, and compares the BattleClass / actor / member fields.

## 5. FFSeraph notes (read-only; `src/battle_controls.cpp`, `src/battle_menu.cpp`)

FFSeraph ported part of the menu from the decompile. Against the ARM-verified behaviour:

* Matches: `battleTargetIDs` (entries and order; its sort breaks no ties because the low byte is
  unique), the class → mode table, the button ids and positions, `setTarget`, the dead-time test,
  the "can act" mask, the confirm record (twice with bit5, re-pick with bit4), the state-0 cursor
  memory, `startBattleMenu` (including the +0x638 = 0 the decompile hides).
* Differences / gaps it can now close from this contract: the remembered target
  (`StartSelectTarget` with BC+0x6e2d throws), the cancel back to the spell / item list, the
  sub-menu states 2–5, Auto-battle, member switching (the queue pass and the sprite tap), and
  the item list's Back clearing the play kind (+0x4d0).
* **The open Memorandom question** (`docs/BATTLE_CONTROLS.md`, `endBattleMenu` throws on it):
  yes — `EndBattleMenu(true)` with the cursor memory 1 and act bit30 set leaves member +0x494 at
  −1. Only the reset is written (+0x494 = −1, +0x498…+0x49f = 0, +0x4a0 / +0x4ac / +0x4b4 = −1);
  +0x4a8 / +0x4bc keep their bytes; `SetCommand` still runs. FFSeraph's copy loop only needs to
  be skipped for bit30. Vectors: scenario `endmenu:memo` (0.22.1) plus two random `endmenu`
  cases; the 0.13.0 `record_last_command` order fails 12 of them.
* The keyboard adapter switches side on left / right whenever the class has *either* enemy bit
  (`flags & 12`) / ally bit (`flags & 3`); the original's side button changes side only for bit2
  / bit0 and otherwise runs the one-or-all swap (§3.1 above).
* The "disabled command" test uses `tgt_on || 1 < state < 6`; the original skips it for states ≥ 6
  even with the cursor open (no retail state ≥ 6, so harmless).
