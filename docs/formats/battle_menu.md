# The battle command menu and target selection (Android FFD; Mobile FFL differences)

[Documentation home](../README.md) · [Section index](README.md)

*2026-10-19, FFOracle 0.22.0. Executable model `ffd/battle/menu.py`; ARM oracle
`tools/btlmenu_oracle.py` (32 routine families byte-exact against the user's `libjniproxy.so`:
300 random cases a family, plus 48 forced corner scenarios); vectors
`tests/fixtures/battle_menu_vectors.json` (`fforacle.battle.menu/1`, 918 cases); engine hand-off
`development/contract_battle_menu.md`. Labels: **ARM** = every byte of the BattleClass image (13
actors included), the GameClass image, the list controls, their items, the widgets, the touch
info and the objects created agree with the original under Unicorn, and so do the return value
and the recorded calls; **DEC** = read from the decompile only; **DATA** = checked on retail
tables.*

Builds on `battle_resolution.md` §10 (the command list a member has: `SetBtlPlayerAbility`,
`IsAbilityUse`, `CheckBattleMenuCommand`, `StartSelectCommand`, `MakeListToCommand`), §8.7
(`CreateTargetIDList`, `SetCommand`, `SetAtkTargetBuf`'s target modes) and §8.15 (Auto-battle).
This document covers what happens between "a member's ATB is full" and `SetCommand`: the menu,
its sub-lists, the target cursor, member switching and the cursor memory. Instruction coverage
of the 32 routines is complete except for crash-only paths (see §9).

---

## 1. The data

**BattleClass** (`BC`; the menu fields)

| off | field |
|---|---|
| +0x6dfc | phase: 2 = the battle runs (the menu only works then) |
| +0x6e0d | u8: a command menu is open |
| +0x6e10 / +0x6e14 | frames the menu has been open / the picked command's +0x1e (StartBattleMenuSkill) |
| +0x6e18 | menu state: 0 opening, 1 command list, 2 spell list, 3 item list, 4 / 5 equipment change (right / left hand) |
| +0x6e20 | BTLACT\* whose menu is open |
| +0x6e28 | the picked command |
| +0x6e2c / +0x6e2d | u8: the member's last command is in the list (cursor memory) / restore the remembered picks for this command |
| +0x6e30 | input dead frames |
| +0x6e34 / +0x6e35 | u8: the menu may pass between waiting members / Auto-battle |
| +0x6e50 / +0x6e70 | the six list controls (0x120 each) / six menu widgets (0x50 each): index 0 the command list, depth + 1 the spell / item list, depth + 3 the target list, 5 also the equipment change |
| +0x6e58 / +0x6e60 | the two member-switch arrows (`JobsMenuMoveButton`) |
| +0x6e78 / +0x6e79 / +0x6e7a | u8: touch pressed / dragged / lifted this frame |
| +0x6e80 / +0x6e84 / +0x6f84 | command count / command ids / u8 enabled **by command id** |
| +0x6fc4 / +0x6fc8 / +0x6fcc / +0x79cc | sub-list columns / count / ids (0x280) / u8 enabled |
| +0x7c4c | u8: the target cursor is open |
| +0x7c50 / +0x7c54 / +0x7c58 | the target class / the current target mode / the mode the cursor opened in |
| +0x7c5c / +0x7c60 / +0x7c68 | the confirmed entry id / the cursor actor / frames until the target list is drawn |
| +0x7dbc / +0x7de8 / +0x7dec | battle-scene frame counter / start flags (bit2 back attack: the layout is mirrored) / control bits (16–19 cleared by the menu) |
| +0x7fe8 / +0x7fec / +0x7ff0 | the menu queue: head / tail / 13 BTLACT\* cells (a ring of the members waiting for a command); +0x80c8: 13 scratch cells |

**BTLACT** (+0x1a8 + 0x840·slot): +0x0 present, +0x4 slot, +0x8 MEMBER_STATUS\*, +0x10 member /
monster id, +0x14 side (0 party, 1 monsters), +0x38 MP, +0xb4 status, +0xb8 state, +0xbc result
(bit19 "menu open"), +0xc0 act (bit30 = a Memorandom pick), +0x1b0 Stop timer, +0x2b4 / +0x3b4 the
command list and its enabled bytes, +0x63c / +0x640 screen x / y, +0x648 the sprite object
(`MtxObjCtrl`: +0x1c / +0x20 a fixed point, +0x2c y, +0x64 / +0x68 w / h, +0x8e drawn, +0xb0 /
+0xb4 / +0xb8 / +0xbc / +0xc4 / +0xc8 the drawn box).

**The menu record** (BTLACT +0x474 … +0x4d3, cleared when the menu opens and when a command is
picked): +0x478 depth (picks so far), per depth *k*: +0x47c + 4k the spell / item picked, +0x48c +
k a "from a hand" byte, +0x490 + 4k the target mode, +0x4a0 + 8k the target actor, +0x4c0 + 4k the
confirmed entry id; +0x4d0 the play kind (1 spell, 2 item, 3 / 4 an item that casts the spell in
its +0x22 / +0x24).

**The cursor memory** (MEMBER_STATUS, written by `EndBattleMenu` when GameClass+0x1a158 == 1):
+0x494 s16 command, +0x498 play kind, +0x49c depth, per depth +0x4a0 + 2k pick, +0x4a8 + k hand
byte, +0x4ac + 2k target mode, +0x4b4 + 2k target slot, +0x4bc + 2k entry id. Auto-battle replays
the same record (`battle_resolution.md` §8.15).

**Records read.** Command (0x30): +0 name, +0x1c target class (used instead of the spell's when
+0x24 bit3), +0x1e mode (bit1 an item list with an "Equip" header row, bit2 three columns, bit8 /
10–12 the item kinds `IsItemSelectForCommand` takes), +0x20 categories (bit0 = lists items), +0x24
flags (bit3 own target class, bit4 pick twice, bit5 record the target twice, bit8 / bit9 the item
casts its +0x22 / +0x24 spell). Spell (0x58): +0 name, +0x10 category, +0x18 / +0x19 cost type /
MP, +0x20 bits 5 / 6 (Silence / Toad rules), +0x44 target class. Item (0x60): +0 name, +0x10 type,
+0x1f target class, +0x22 / +0x24 spells.

**The widget layer.** A `JobsMenuListControl` has an id (+8: 3 commands, 4 sub-list, 5 targets),
rows / columns (+0xa4 / +0xa8), a header row (+0xb8, its id +0xbc), the item count (+0xc0) and
array (+0xc8: 0x18 per item — +0 enabled, +4 icon, +8 text, +0x10 id, +0x14 count), the
highlight (+0xf8) and a remembered entry (+0xe8). A `MenuWidget` reports one event a frame
(+0x40 == 1; +0x44 the item's id, +0x48 the list index); +0x18 = busy. The models treat these as
an interface (see the module docstring); positions, scrolling and the drawing are presentation.

## 2. Target classes and modes (ARM)

The **target class** is a bit set: 0 one ally, 1 all allies, 2 one enemy, 3 all enemies, 4
allies except the actor, 5 the actor, 6 everyone, 7 open on the enemies. The **mode** is
`SetAtkTargetBuf`'s: 0 one party member, 1 all party, 4 one monster, 5 all monsters, 8 everyone,
9 the actor, 11 the party but the actor.

**StartSelectTarget(class)** opens the cursor: BC+0x7c60 = 0, class → +0x7c50, +0x7c4c = 1, and
the mode by the first bit that matches:

| bit | mode |
|---|---|
| 5 | 9 (the cursor actor is the menu actor) |
| 6 | 8 |
| 7 | 4 if bit2, else 5 if bit3, else 0 |
| 0 / 1 / 2 / 3 | 0 / 1 / 4 / 5 |
| 4 | 11 |
| none | 0 |

With the cursor memory on for this command (BC+0x6e2d) and this depth's pick equal to the
remembered one, the remembered mode and entry are restored instead (the first entry with the
remembered id, else entry 0). BC+0x7c68 = 1 (the list is drawn a frame later).

**The entries** (`CreateTargetIDList`, ARM — also `battle_resolution.md` §8.7): modes 0 / 1 —
the listed party slots in order with bit0, then −2 "All" with bit1; modes 4 / 5 — the listed
monsters with bit2, **right-most first** (by the sprite's left edge x − w/2, then its bottom y +
h/2), then −4 "All" with bit3; 8 → [−6 "Everyone"]; 9 → [the actor]; 11 → [−2]. *Listed* =
present, has a sprite, and not KO / Stone (a monster) or gone / in the air (a party member: state
& 0x20400). The sort keys are written to GameClass+0x185c0 (eight words first set to 0x7fffffff).

**InitTargetCursor(mode)** builds the list of the current depth: the names (a member's, a
monster's), "All" (0x1c6) or "Everyone" (0x70); one column of max(1, n) rows; row height 216 /
(`s_ListRowCountAdj` + 5). Buttons: for an "All" entry whose class also allows the single target
of that side (bit0 for −2, bit2 for −4) a **one-or-all** button with the entry's id; then a
**side** button — in an ally mode (0 / 1) −5 "to the enemies" when the class has bit2, else −4
when it has bit3; in an enemy mode (4 / 5) −3 "to the allies" when bit0, else −2 when bit1;
then Back (id 2). Mirrored layouts move the buttons (0x4c → 0x15e, 4 → 0x1a6).

**SetSelectTarget(id)** confirms an entry: +0x7c5c = id; −6 → mode 8, −4 → 5, −2 → 11 when the
cursor opened in mode 11, else 1; an actor → +0x7c60 = it, mode 0 (party side) or 4 (any other
side); −1 / −3 / −5 / ≥ 13 leave the mode.

## 3. The target cursor, frame by frame (ARM — `SelectTargetExec`)

Returns 1 when a target is confirmed (`BattleMenuExec` then records it, §5).

1. The list is rebuilt (`InitTargetCursor` of the current mode, +0x7c68 = 1) when the number of
   targets changed — **only the count is compared**, so a death and a revival in the same frame
   leave a stale list.
2. Back (key 0x400000): SE 1, the cursor closes.
3. Widget events: 2 Back; 5 a list row tapped → `SetSelectTarget` of that row, confirmed; −5 /
   −3 → `InitTargetCursor(4 / 0)` (the side changes); −4 / −2 → `ChangeTargetOne_or_All`.
4. A drag (no press / lift this frame) longer than 24 px: mostly horizontal (|dx| > 20 and wider
   than tall) → `ChangeTargetOne_or_All`; mostly vertical (|dy| > 20) → the highlight moves one
   row, clamped, when the touch is pending (touch +0x14) or a flick (+6) of ≥ 11 frames (+8) on a
   multiple of 5 frames.
5. A press / lift: the touchable sprites are registered (sorted by slot + (y + h/2)·100, keys at
   GameClass+0x185c0) and the touch panel reports a rectangle. The key is one fused
   multiply-add (`fmadd`, a single f32 rounding) truncated to an integer: (y + h/2) = 163.83f in
   slot 5 gives 16387, where rounding the product first gives 16388 (ARM-confirmed):
   * the list area (10000), or none with touch +0x10: a lift confirms the highlighted row (rows
     0 … count — the one past the end is read);
   * a sprite while an "All" row is highlighted that covers it (−6 any party / monster, −4 a
     monster, −2 a party member): a lift confirms that "All" row, the sprite becomes +0x7c60;
   * a sprite that is a row: a lift on the highlighted row confirms it (mode by its side), a
     press on another row highlights it;
   * a sprite of the other side switches the list to that side when the class allows a single
     target there (a party member in an enemy mode needs bit0 → mode 0; a monster in an ally mode
     needs bit2 → mode 4) and highlights it.

**ChangeTargetOne_or_All** (only while the touch is pending; the highlight in 0 … count): on an
"All" row the highlight returns to the remembered single row (+0xe8, 0 when none); on a single row
it is remembered and the highlight moves to the first "All" row; SE 1, the pending touch is
cleared.

**Drawing** (`SelectTargetDraw`, `DrawTargetCursor`; presentation, ARM): once the list has
settled, the highlighted row's cursors: −2 every party member (but the actor in mode 11), −4 the
monster slots, −6 all thirteen, each with a 3-phase shimmer (alpha 0 / 127 / 255 by (slot +
frame) mod 3); a single row at alpha 255 — **the draw pass also makes it the cursor actor
(+0x7c60)**. The hand sits beside the sprite: x = max(6, cx − max(48, w)/2) + ((slot + frame) / 4)
mod 4 (a bob), monsters + 8 (a monster with state bit10 uses the object's fixed point), y − 12;
mirrored: 488 − x, else x − 14.

## 4. The keypad cursor nobody calls (ARM, dead code)

Twelve routines have no caller and no pointer to them anywhere in the binary (a PLT-aware scan of
every `bl` / `b` and every relocation): `MovePlayerTargetCursor`, `MoveEnemyTargetCursor`,
`GetCursorMove`, `IsSeleTargetEnable`, `IsTargetModeEnable` and the queue helpers
(`GetMenuQueue`, `GetTopMenuQueue`, `ResetMenuQueue`, `IsActActionEnable`, `CheckBattleMenuStop`,
`ResetMenuSelectParam`, `UpdateMenuCommandScript`; several are inlined where they are used).
They are the feature-phone cursor (§8 — Mobile runs the same logic inline), kept for any engine
that drives the battle with keys:

* **MovePlayerTargetCursor(dir)** — dir 1 up / 2 down: the nearest other listed party member
  strictly above / below (by y), the first found winning ties, closer than **0x180**; none →
  wrap (up: the last listed member from the end, down: the first). Returns 0 when nothing
  qualifies.
* **MoveEnemyTargetCursor(dir)** — 1 up, 2 down, 4 left, 8 right: among the other listed
  monsters strictly on that side, the smallest dx² + dy² (int32), **the across-axis distance
  doubled** (dx·2 for up / down, dy·2 for left / right), under **0x88000**; no wrap.
* **GetCursorMove** — left (0x10010) −1, right (0x40040) +1, up (0x20004) −columns, down
  (0x80100) +columns, on trigger or repeat; SE 1 for a step.
* **IsTargetModeEnable(mode)** — modes 0 / 1 / 4 / 5 → class bit 0 / 1 / 2 / 3; others 1.
* **IsSeleTargetEnable(actor)** — present, has a sprite, listed.

## 5. The command menu (ARM)

**StartBattleMenu(actor)** opens it: BC+0x7e80 = 0, frame counters 0, menu on, the actor, 4
dead frames, state 0, result bit19, the list buffers reset (ids −1, enabled 0), the menu record
cleared. A singing actor stops (state bit21: +0x638 = +0x500 = 0, `ClsWaitEffect`); state bits
23 / 24 / 28 and act bits 8 / 20 are cleared; unless state & 0x3120000 the wait pose is reset
(+0x638 = 0 — **missing from the decompile**) and `SetChrWaitAnim`. SE 9; the six lists are
reset.

**BattleMenuExec**, one frame: frames + 1; `ReserveSoft(0, state > 1)`; the list-settle counter
counts down; nothing more while the dead time runs (it is decremented first and the frame acts
when it reaches 0: opened with 4, the fourth frame acts). The menu closes (SE 1, `EndBattleMenu(0)`) outside phase 2 or when the actor
can no longer act — status & 0x1ec0 (Stone, KO, bits 9–12), state bit1, Stop, or the result bit19
gone. Auto-battle (`SetAutoModeCommand`) takes the frame. With member switching on and someone
waiting, key 0x82 **passes the menu on**: `EndBattleMenu(0)`, the head of the queue gets the menu
when it can act and still has bit19, the current member returns to its wait pose (state bit25:
+0x638 = 1, `SetChrWaitAnim`) and back into the queue. A command that became disabled (+0x6f84
+ id) drops back to the command list (state 1, the cursor closed). Then by state:

* **0** — 2 dead frames, state 1, `SetBtlPlayerAbility`, `CheckBattleMenuCommand`,
  `SetBtlPlayerCommand`; with the cursor memory on (GameClass+0x1a158 == 1) the member's last
  command (+0x494 > 0) is highlighted, BC+0x6e2c set when it is still in the list (entry 0
  otherwise).
* **1** `BattleMenuMain`, **2** `BattleMenuSkill`, **3** `BattleMenuItem`, **4 / 5** the
  equipment change (`equipment.md` §9 — decompile-level, not yet ARM-run).
* **The target cursor open** — `SelectTargetExec`. Cancelled back to a spell / item list →
  `StartBattleMenuSkill(0, 0)` (the list reopens without rebuilding). Confirmed → the depth's
  record: mode (the opening mode when it is 9 or 11, else the current one), the cursor actor,
  the entry id, depth + 1 — **written twice for a command with +0x24 bit5**; a command with
  +0x24 bit4 picks again after its first pick (`StartSelectCommand(0)`), else
  `EndBattleMenu(1)`.

**BattleMenuMain** (the command list): with switching on and someone waiting, the two arrows
show when the head of the queue can act. A row tap (event 3) or a lift on the list picks the
command when it is enabled (dead time 2 either way): the menu record is cleared, BC+0x6e28 = the
command, BC+0x6e2d = (the menu opened on the member's last command and this is it), then
`StartSelectCommand(0)` (`battle_resolution.md` §10.1); the lift also plays SE 1. **The lift
picks the highlighted row whatever rectangle the touch reports** — the list control highlights
on the press. The member button (event 7), a horizontal swipe, or a tap inside a waiting
member's sprite box (centre (int)(+0xb8 + +0xc4), width (int)(+0xb0 + 40), height (int)+0xb4,
top (int)(+0xbc + +0xc8) − h/2; checked from the last member down) passes the menu on; a tap on a
member that is not waiting does nothing. A vertical swipe moves the highlight.

**EndBattleMenu(commit)** (only while open in phase 2): the cursor closes, the menu closes,
BC+0x6e14 = 0; with *commit*: `SetCommand(actor, command)` and, with the cursor-memory option
exactly 1 (GameClass+0x1a158; 0, 2 or −1 write nothing), the member record of §1 — +0x494 = −1,
+0x498…+0x49f = 0, picks / modes / slots (+0x4a0 / +0x4ac / +0x4b4, 8 bytes each) = −1 first;
the hands (+0x4a8) and entries (+0x4bc) are not reset. Then, unless the pick was a Memorandom one
(act bit30 — the record stays at that reset, so +0x494 stays −1), the command, the play kind, the
depth and per depth the pick, hand, mode, entry and the target actor's slot (only where there is
a target actor).
Then no actor, command −1, BC+0x7dec bits 16–19 cleared, the six lists released.

**The queue** (`AddMenuQueue`, `IsMenuQueueSetting`, `ResetMenuQueue`): a party member joins
the ring unless a cell already holds an actor with its slot (all 13 cells are checked, not just
head … tail); `ResetMenuQueue` pops up to 13 cells — stopping at the tail **or at an empty cell,
which is popped too** — and appends back the ones with another slot, so the order is kept.

## 6. The spell and item lists (ARM)

**StartBattleMenuSkill(build, keep)**: 3 columns when the command's +0x1e bit2, else 2. With
*build*: the buffers reset, BC+0x6e14 = +0x1e, `MakeListToCommand(member, command, 0, act
bit30)` and its entries copied **without the all-empty rows** — a row start whose entry and the
next two entries are 0 (the next two even with 2 columns), unless it is the last row. The count is
rounded as **((n mod c) + n / c) · c** (n ≥ c): 5 entries of 3 columns → 9, 8 → 12, 7 → 9,
5 of 2 → 6. The list (widget / list depth + 1) gets one more row when the command lists items
with +0x1e bit1 (the "Equip" header row, id −2), a scroll bar and Back. An item command (+0x20
bit0) goes to state 3, else 2. Then `CheckBattleMenuSkill`; with *build*, the cursor memory on
and not *keep*: the remembered pick is highlighted — or, for an item command whose pick came
from a hand (+0x4a8 + depth), that hand's equipment change opens (`StartBattleMenuEquipChange`:
hand 0 when it is the +0x4e item, 1 when +0x50, else 0).

**CheckBattleMenuSkill** — enabled entries: items (state 3) in the bag; equipment (4 / 5) in the
bag and `IsEquip` (part 0 for state 4, 1 for 5, battle rules), or the empty entry 0 ("Remove",
0x71); spells castable by the member (`IsUseMagic` — skipped for a Memorandom pick), passing
Silence / Toad (category > 16 and not Toad, or (not Silence or no +0x20 bit5) and (not Toad or
+0x20 bit6)), and affordable: cost types 1 / 2 need `GetMagicUseLostValue` ≤ MP, type 0 is free,
any other type never. Rows: name, id, count; icons 0x3a + 2·type (items, types < 0x18) and 0x68
+ 2·category (spells, categories 1–3), + 1 when disabled; the item list's header row reads
"Equip" (0x1b).

**BattleMenuSkill / BattleMenuItem**: Back (the key or event 2) → the command list (state 1,
`CheckBattleMenuCommand`, BC+0x7dec bits 16–19 cleared; **the item list also clears the play
kind +0x4d0 — missing from the decompile**); the inlined `ResetMenuSelectParam` then does nothing
(§9). A row tap (event 4) or a lift on the list (touch +0x10) on an enabled entry: a spell is
recorded (+0x47c, play kind 1, dead time 2) and `StartSelectTarget(the spell's +0x44, or the
command's +0x1c with +0x24 bit3)`; an item goes to `SelectItem`; the header row opens the
equipment change of the member's hand (+0x33). A drag moves the highlight in the grid; in the
item list a move into the header row snaps to entry 0.

**SelectItem(item, keep)**: refused for id < 1 or when `IsItemSelectForCommand` says no; play
kind 3 (+0x24 bit8: the item's +0x22 spell gives the class), 4 (bit9: +0x24) or 2 (the item's
own +0x1f); the pick recorded; the command's +0x1c with +0x24 bit3; a class 0 ends the menu
(`EndBattleMenu(1)`) unless *keep* (then class 5); else `StartSelectTarget(class)`.

**SetBtlPlayerCommand** — the command list: a row per command (its name), the member-name button
(id 7) and the two hidden switch arrows. Small-font languages (GameClass+0xc in 1 / 2) use row
font 0xe.

## 7. Retail target classes (DATA)

Spell +0x44 over the 512 retail records: 0x00 ×36, 0x01 ×47, 0x02 ×76, 0x05 ×89, 0x07 ×1, 0x08
×10, 0x0a ×7, 0x0f ×14, 0x10 ×1, 0x20 ×12, 0x40 ×17, 0x81 ×3, 0x82 ×10, 0x83 ×1, 0x84 ×51, 0x85
×62, 0x88 ×51, 0x8a ×3, 0x8c ×2, 0x8f ×18, 0x9f ×1 (the debug ability test). Two classes cannot
reach their second side on Android: **0x0a** (all allies or all enemies — opens on all allies;
the side button is −4, which only runs the one-or-all swap of the ally list, and a monster tap
needs bit2) and **0x8a** (the same, opening on the enemies). Mobile's keypad has no transition
for them either (§8). Whether a party member can cast these ten records was not checked.

## 8. Mobile (FFL) — preserved differences (DEC, `class_16`)

The menu is `class_16.method_582` (one frame), the cursor start `method_587`, the mode switch
`method_589`, the target test `method_588`.

* **The keypad cursor is live** and inline in `method_582`: the same nearest-in-direction rules
  as Android's dead `Move*TargetCursor`, with **320** (not 0x180) and **160000** (not 0x88000)
  as the starting distances. Keys: up 0x20004, down 0x80100, left 0x10010 / right 0x40040
  (swapped when mirrored), 0x200000 (= "both"), confirm 0x100020, cancel 0x400000. Side changes
  follow the class: from mode 0, left → mode 4 (bit2), right / 0x200000 → mode 1 (bit1); mode 1
  → 0 (bit0); mode 4 with nobody further that way: right → 0 (bit0), left / 0x200000 → 5 (bit3);
  mode 5 → 4 (bit2). No list widget, no "All" rows: the mode itself is the selection.
* **Opening a mode** (`method_589`): mode 0 keeps a party cursor, else the actor, else the first
  valid member; mode 4 keeps a monster cursor, else the monster with the right-most **right**
  edge (x + w/2), ties → the higher top (y − h/2) — Android starts on the right-most **left**
  edge, ties → the lower bottom.
* **Valid targets** (`method_588`): a KO / Stone monster or one whose object has flag 0x20 is
  still valid while it is not marked gone (`field_800`) and the flag is clear — Android drops KO
  / Stone monsters from the cursor.
* **Timing**: the dead-time test runs before the frame's work (`if (delay > 0) delay--; else …`
  — one frame later than Android); `ReserveSoft` uses state > 2 (Android > 1); the opening state
  sets 1 dead frame (Android 2).
* **Cursor memory** keeps the whole path (21 ints: command row, sub-menu, per depth the row /
  top / scroll) and restores it when the remembered command is at the remembered row; the target
  memory checks that the remembered mode is allowed by the class (Android only compares the
  pick).
* The record is the same (mode + target per depth, twice with +0x24 bit5, a second pick with
  bit4 while the depth is below 2); Mobile has no entry id (+0x4c0 is Android's, for the list).
* The command list has a two-entry sub-menu (state 2) and wraps around at both ends.

## 9. Quirks worth keeping

* **`ResetMenuSelectParam`'s null test is inverted**: with a menu actor it returns, without one
  it writes through a null pointer (a crash). The spell / item lists' Back paths inline it, so
  backing out never clears the actor's menu record.
* The "one past the end" reads: `ChangeTargetOne_or_All`, the list-area confirm and the lifts on
  the command / spell / item lists accept the highlight == count.
* The count rounding of §6 (8 entries of 3 columns get 12 rows) and the row compaction reading the
  next row's entries with 2 columns.
* Rebuilding the target list compares counts, not identities (§3.1).
* The draw pass writes the cursor actor (§3, drawing).
* An "All enemies"-only side button in an ally cursor runs the ally one-or-all swap (§7).
* `IsMenuQueueSetting` / `AddMenuQueue` look at all 13 cells, live or not; `ResetMenuQueue` stops
  at an empty cell.
* `StartSelectTarget`'s memory restore trusts the remembered mode without checking the class.

## 10. Verification

`python tools/btlmenu_oracle.py diff --n 300` — 32 families, 300/300 each; `--cases edges` — 48
scenarios (all eight monsters listed, odd sides, mode 9 without an actor, the wrap, side
switches, flicks, "All" sprite taps, row taps, drags at the 24-pixel gate, every widget event id,
taps on and just past the touch rectangles, odd ids for `SetSelectTarget`, the one-or-all swap
back and forth, the keypad's nearest sprite and its ties, axis-only moves, the doubled
across-axis distance, the opening order and the remembered target, the bit-10 hand, the other
members' hands, castable / sealed / costly spells and the equipment checks, one blocking status
or state at a time, the cursor-memory option values, confirm / cancel / opening / switching /
every state of `BattleMenuExec`, swipes, sprite taps on and just past the (mirrored) boxes, the
member button, lifts with and without the touch panel's own lift flag and `SelectItem` refusing,
the header row, grid steps in every direction (exactly 20 pixels, the last row, into the header
row), a row count the widget reports one short, sort keys where the fused multiply-add shows,
"everyone" rows over a sprite of a third side, a tapped member who is not waiting, the empty-row
compaction and the count rounding, the remembered hand, every item play kind, a committed
Memorandom pick with the cursor memory on). `export-vectors` draws each family and each scenario
from its own seeded stream, so editing one generator leaves the other vectors as they were. The
objects the stubbed constructors return are filled with 0x5a, so a field the original writes into
a new button or scroll bar is compared too. Instruction coverage: every instruction of the 32
routines except the null-actor crash paths (`ResetMenuSelectParam` and its inlined copies),
landing pads and `__stack_chk_fail`, and two `SetSelectTarget` cases `SelectTargetExec` inlines
for ids a touch rectangle never reports. Mutation check: 129 hand-written semantic mutants of the
model (a mask bit, a threshold, a clamp, a skipped call, an operand order …) replayed against the
vectors — all caught but one equivalent: dropping the class bit from `SelectTargetExec`'s side
switch (bit2 / bit0) changes nothing observable, because without that bit `CreateTargetIDList`
gives the other side no single entries and the tapped sprite never matches. The widget calls are
compared with their arguments; their internals (scrolling, drawing, touch geometry) are not part
of the model.

## 11. Open

* The equipment change in battle (states 4 / 5) is `equipment.md` §9, read from the decompile
  only (`StartBattleMenuEquipChange`, `BattleMenuEquipChange`: next on this oracle);
  `SetAutoModeCommand` is `battle_resolution.md` §8.15; `StartSelectCommand` /
  `CheckBattleMenuCommand` §10.
* The touch rectangles' geometry and the list controls' scrolling are presentation, not modelled.
* Whether the class-0x0a / 0x8a records are ever cast from a party menu.
