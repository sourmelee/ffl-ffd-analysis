# `field_constant.dat` — the field engine's constant table

[Documentation home](../README.md) · [Section index](README.md)

*Created 2026-09-29. Android build; 306 bytes; identical in `proper_obb`, `proper_obb_new` and
`raw_obb`. Consumers from the decompile (`Decomp/Functions/libjniproxy_c.c`); byte map produced by
scanning every read of the table (script in §4).*

## 1. Where it lives

* `GameClass::LoadBootData` loads it with `MtxFileManager::LoadFile("field_constant.dat")` into
  **GameClass+0x4de88** (size at +0x4de90).
* `FieldClass::Initialize` and `FieldClass::LoadConstant` copy the pointer to
  **FieldClass+0xfbc0**. FieldClass sits at GameClass+0x350d0, so the many reads written as
  `*(GameClass+0x44c90) + k` in the decompile are the same table.
* Nothing writes it after loading. Bytes are unsigned; the "W" fields are big-endian words read
  through `GetBuffToWord`, which **sign-extends**.
* It is **not only timing data**: much of it is the engine's table of *reserved indices*: the
  common-event IDs the engine calls, and the flag / variable numbers it reads or writes. An
  engine that loads the file as data gets all of this for free; one that hard-codes it must use
  the retail indices below.

Confidence: **READ** = the consumer was read and the meaning is from its code (DEC, MEDIUM);
**NAME** = only the consumer's name and the kind of use are known (LOW). **ARM** = additionally
verified under emulation.

## 2. Byte map

### 2.1 Header, player, shadow (0x00–0x0b)

| off | w | consumer | meaning | conf. |
|---|---|---|---|---|
| 0x07, 0x08 | B | `LoadShadow` | resource-image ids of the two character shadows | READ |
| 0x09 | B | `LoadShadow` | shadow parameter | NAME |
| 0x0b | B | `InitPlayer`, `GetEventActiveState`, `GetReferenceEvent`, `MoveScript` | **the player's event id** (retail 125): the event slot the player character occupies | READ |

(0x00–0x06, 0x0a: no reader found.)

### 2.2 Common-event IDs (0x0c–0x21)

The engine calls common events (map 10000, see 0x8d) as **`W@0x0c | byte`** (retail
W@0x0c = 0x100). The bytes 0x0e..0x21 are one slot each; retail they are 0x00..0x13 in order,
so slot *k* at 0x0e + *k* is event 0x100 + *k*.

| off | retail event | engine caller | role | conf. |
|---|---|---|---|---|
| 0x0f | 257 (0x101) | — (scripts: `CallEvent`) | the **battle launcher** (the game's only op 0x50; `battle_resolution.md` §8.20.1) | ARM + DATA |
| 0x14 | 262 (0x106) | — (boot condition 4) | the random-encounter roll | DATA |
| 0x15 | 263 (0x107) | — (called by 257) | per-battle flag reset | DATA |
| 0x17 | 265 (0x109) | `CallItemEvent` (end) | after an item event: only *pushed*, the next pass runs it | **ARM** |
| 0x18 | 266 (0x10a) | `CallItemEvent` (`MenuClass::UseItem`, item u16 +0x1a − 1) | the item event, run at once | **ARM** |
| 0x1c | 270 (0x10e) | `GetPassFlagsOfControl` | its result masks the player's pass flags (`flags \| (flags & ~r & 0xf) << 4`) | **ARM** |
| 0x1d | 271 (0x10f) | `IsSaveEnabled` | runs the event; saving is enabled iff bank-2 var 0 == 1 afterwards | **ARM** |
| 0x21 | 275 (0x113) | `IsDiseaseDamageEnabled` | same pattern: field poison damage enabled iff bank-2 var 0 == 1 | **ARM** |

(The other slots are called by scripts only, as far as the engine is concerned. How the engine runs these — a synchronous `MoveEvent` inside the call, the answer in bank-2 var 0 — is `events.md` "Commons the engine calls", ARM family `calls`.)

### 2.3 Reserved flag and variable indices (0x22–0x30)

| off | kind | retail | consumer | meaning | conf. |
|---|---|---|---|---|---|
| 0x23 | flag (bank 0) | 3 | `CallItemEvent` | set when an item event starts | **ARM** |
| 0x24 | flag (bank 0) | 5 | `ModeMenuPause` | set when the menu pause triggers its event | **ARM** |
| 0x25 | flag base (bank 0) | 20 | `CallItemEvent` | flag 20 + item parameter is set | **ARM** |
| 0x27 | var (bank 0) | 2 | `ModeInit` | ← the field init sub-mode (FC+0xc18, low 16 bits) | READ |
| 0x28 | var (bank 0) | 8 | `InitMenuPause`, `UpdateMode` | ← the menu-pause sub-mode | **ARM** |
| 0x29–0x2b | var (bank 0) | 10, 11, 12 | `GetReferenceBattle` type 1 | **the player's x, y, layer at battle start** (event 257 ← party references (1, 1..3)); index 0 packs them as a position | **ARM** |
| 0x2c | var (bank 0) | 13 | `GetReferenceBattle` (0, 0, 2) / type 2 | "a lost battle returns to the field" (event 257 ← bank-2 var 7) | **ARM** |
| 0x2d | var (bank 0) | 14 | `GetReferenceBattle` (0, 0, 1) | the formation id of the battle | **ARM** |
| 0x2e | var (bank 0) | 60 | `GetReferenceBattle` (0, 0, 0) | an event reference (257, 0, 5) | **ARM** |
| 0x2f | var (bank 0) | 16 | `IsDamagedPoison`, `MoveMainProcess`, `MoveMapName` | **the field step counter**: poison ticks on it (0x85), the map name closes on it (0x87). The engine never writes it: common event 272 (boot condition 5) adds 1, event 263 (the per-battle reset) sets 0 (DATA) | **ARM** (poison) |
| 0x30 | var (bank 0) | 4 | `DrawMiniMapOfEvent` | selects which events the minimap marks (with the table at 0x128) | READ |

### 2.4 Character movement and animation (0x32–0x5d)

Groups of *(bound, bound / count, default, table…)* for the NPC and player command
parameters. The tables' contents are game data: read them from the file.

| off | consumer | meaning | conf. |
|---|---|---|---|
| 0x32, 0x33 | `CommandToSpeed`, `CalcCharaAnimeSpeed`, `MoveScript` | speed command range: `clamp(speed ± 1, [b32, b33 − 1])` | READ |
| 0x34 | `CalcCharaAnimeSpeed`, `MoveScript` | speed index upper bound (`min(…, b34 − 1)`) | READ |
| 0x35 | `InitChara` | default speed of a character | READ |
| 0x36 | `InitPlayer` | the player's default parameter | NAME |
| 0x37.. | `CalcCharaAnimeSpeed` | walk duration per speed index (ticks per step; `asset_pipeline.md`) | READ |
| 0x3f, 0x40 | `CommandToFrequency`, `MoveCharaAuto`, `IsCharaFrequencyMax`, `GetPassFlagsOfAuto`, `SetNextCharaCommand` | wander-frequency range; frequency == b40 − 1 = "never wanders" | READ |
| 0x41 | `InitChara` | default frequency | READ |
| 0x42.. | `SetCharaAction`, `GetCharaAnimeFrameMax` | wander wait per frequency index (`asset_pipeline.md`) | READ |
| 0x49 | `InitChara` | default of character field +0x2c | NAME |
| 0x4a.. | `SetCharaAction`, `SetCharaAnime`, `SetCharaAnimeControl`, `SetControlMember`, `InitControlMember` | animation table, indexed | NAME |
| 0x51 | `InitChara` | default of the 3D priority index | NAME |
| 0x52.. | `Get3DCharaPriority` | signed priority offsets per index | READ |
| 0x57, 0x58 | `CommandToAlpha`, `DrawChara` | alpha command range / maximum | READ |
| 0x59 | `InitChara` | default alpha step (character +0x6c) | NAME |
| 0x5a | `SetCharaAction` | jump height (not used with parameter 0x32) | READ |
| 0x5b | `GetAfterPositionOfJump` | jump distance upper bound | READ |
| 0x5d | `Get3DCharaPriority` | priority base | NAME |

### 2.5 Screen UI (0x64–0x70)

| off | consumer | meaning | conf. |
|---|---|---|---|
| 0x64–0x66 | `DrawTimer` | timer colour (R, G, B) | READ |
| 0x67 | `DrawTimer` | timer layout parameter | NAME |
| 0x69 | `DrawFade` | fade-flag mask that selects the colour path | READ |
| 0x6b | `DrawMessage`, `DrawMessageIcon` | message-window style switch | NAME |
| 0x6c | `MoveMessage` (also `DrawMessageText`) | frames a waiting message box (mode 3) must have been up before a key or the auto-advance counts (retail 2) | **ARM** (`MoveMessage`) |
| 0x6d | `MoveMessage` (also `DrawMessageText`) | page-turn frames (mode 2; retail 12) | **ARM** (`MoveMessage`) |
| 0x6e | `SetMessage`, `SetMessageYesNo`, `MoveMessage` | the default message style — the **paged** style, shown a page at a time without typing (retail 0; every retail message uses it) | **ARM** (`MoveMessage`) |
| 0x70 | `SetMessage`, `MoveMessage`, `DrawMessageText` | **lines per page** (retail 3); also the line step when drawing | **ARM** (`MoveMessage`) |

### 2.6 Field hazards and map name (0x83–0x87)

| off | consumer | meaning | conf. |
|---|---|---|---|
| 0x83 | `DamagedPoison` | **poison step damage = max(1, max HP / b83)** per poisoned member (status & 0xc1 == 1) | **ARM** |
| 0x84 | `DamagedFloor` | **damage-floor step damage = max(1, HP / b84)** (members without status 0x20c0) | **ARM** |
| 0x85 | `IsDamagedPoison` | **poison interval**: damage when step counter ≥ b85 and a multiple of it, and a member is poisoned | **ARM** |
| 0x87 | `MoveMainProcess`, `MoveMapName` | the map name closes on a key or when the step counter == b87 | READ |

Both damages leave 1 HP (`max(HP − d, !KO)`) and are clamped to max HP.

#### 2.6.1 The hazard routines (**ARM**, `tools/field_oracle.py`, `ffd/field/hazards.py`)

After every finished player step `FieldClass::MovePlayer` runs, in this order:

1. **Damage floor**: when the player chara has flag 0x40, its floor attribute has effect
   0x10, and some party slot 0..7 holds a member with status & 0x20c0 == 0 (not KO, not
   Stone, not bit13) → `DamagedFloor`: for each such member `ReserveSE2(0xc)` and
   d = max(1, **current** HP / b84).
2. **Field poison**: when common event 275 enables it (slot 0x21: bank-2 var 0 == 1 after
   the event) and the step counter (var 16) is ≥ b85 and a multiple of b85 (b85 = 0: only
   at 0), and some slot holds a poisoned member (status & 0xc1 == 1) → `DamagedPoison`: for
   each such member `ReserveSE(0xc)` and d = max(1, **max** HP / b83).

Each firing sets GameClass+0x169c8 = 1. The HP rule (`SetMemberHp`) skips Stone members,
keeps a living member at ≥ 1 HP, clamps to max HP and clears KO when HP > 0 (the following
bit6 test is dead code). A divisor of 0 gives the minimum damage 1. Retail values: poison
every 4 steps for 1/16 of max HP; floors 1/10 of current HP.

Verified: families `poison`, `floor`, `sethp` — 600 / 600 (seed 3); 180 vectors in
`tests/fixtures/field_hazard_vectors.json` (`fforacle.field.hazards/1`, seed 20261007),
`tests/test_handover.py` `TestFieldHazards`; a mutant using max HP for floors is caught.

### 2.7 Map ranges (0x89–0x8d)

| off | w | consumer | meaning | conf. |
|---|---|---|---|---|
| 0x89, 0x8b | W | `LoadMap` | **story-map id range** [W89, W8b] (retail 0..9999): loading one of them first reloads the story data when the scenario changed (FC+0xe464 ≠ GameClass+0x19fe8: GameClass+0x19fe0 = FC+0xe464 — the `form.bin` bank, variable 5:0 — and `LoadStoryGameData`) | READ |
| 0x8d | W | `LoadCommonEvent` | **the common-event map id** (retail 10000) | READ |

### 2.8 Chips, 3D view, fog, zoom (0x91–0xa7)

| off | w | consumer | meaning | conf. |
|---|---|---|---|---|
| 0x91 + speed | B | `GetCurrentChipAnime*`, `GetClearChipID`, `GetUpdateChipIDOfPosition` | field frames per animation step, indexed by the chip's **speed** (record word 6, 0–7; retail chips use 1–3 → 30 / 14 / 6); 0 = frame 0 (`maps.md` "Chips") | **HIGH (ARM 2026-10-19)** |
| 0x98 | B | `MoveFarScroll`, `DrawFar` | far-layer scroll factor | NAME |
| 0x9a, 0x9b | B | `SetOblique` | oblique-view clamp [b9a, b9b] | READ |
| 0x9c | B | `Initialize`, `InitInit`, `Init3DData`, `InitObliqueInfo` | default oblique (FC+64000) | READ |
| 0x9e | B | `Set3DFog`, `GetFogAlpha` | fog angle / density | NAME |
| 0x9f, 0xa1 | W | `SetMapZoom` | zoom range | READ |
| 0xa3 | W | `Initialize`, `InitInit`, `Init3DData`, `InitMapZoomInfo` | default zoom | READ |
| 0xa5–0xa7 | B | `Initialize`, `InitInit`, `Init3DData`, `InitFog` | fog colour (R, G, B) | READ |

### 2.9 Minimap and world map (0xab–0x128)

| off | consumer | meaning | conf. |
|---|---|---|---|
| 0xab, 0xac + 3k, 0xb8 + class | `CreateMiniMapImage` | minimap colour count *n* (retail 4), colour *k* = R, G, B (colour 0 transparent), then the colour of each chip minimap class (record word 9): retail classes 0–5 → colours 1, 0, 1, 0, 3, 2 (`maps.md` "Minimap") | **HIGH (ARM 2026-10-19)** |
| 0xbf.., 0xc0.. | `MenuClass::DrawWorldMap`, `DrawMiniMapOfPoint` | per-point colours | NAME |
| 0x11e.. | `CalcCharaAnimeSpeed`, `MoveScript`, `GameClass::InitGameData` | speed → animation-speed table (16 entries); byte 0x11e is also the player's default walk speed (GameClass+0x169cc when a script resets the player's speed; `InitGameData` reads it at a new game) | READ |
| 0x126, 0x127 | `DrawWorldMap`, `DrawMiniMapOfEvent` | minimap / world-map parameters | NAME |
| 0x128.. | `DrawMiniMapOfEvent` | per-event minimap mark flags | READ |

## 3. What this closes

* The `GetReferenceBattle` descriptor (`battle_resolution.md` §8.20): bytes 0x29..0x2e.
* The common events the engine calls by itself (§2.2), and the fact that event 257 (the only
  op 0x50) is a slot of this table.
* The engine's own flag / variable numbers (§2.3): an engine or save editor must not reuse them.

Open: every NAME row; the unread bytes (0x00–0x06, 0x0a, 0x31, 0x5c, 0x5e–0x63, 0x68, 0x6a,
0x6f, 0x71–0x82, 0x86, 0x88, 0x8f–0x90, 0x99, 0x9d, 0xa8–0xaa and the gaps in 0xb9–0x11d are
not read by any consumer the scan found — they may be table tails).

## 4. Reproducing the scan

Every read has one of three shapes in the decompile: `*(GameClass+0x44c90) + k`, a local
alias of that pointer (or of FieldClass+0xfbc0 / GameClass+0x4de88) plus `k`, or
`GetBuffToWord(FieldClass+0xfbc0, k)`. An alias scan also hits unrelated structs (touch info,
world-map points, script frames); each row above was checked against its line. ARM
verification exists only for the `GetReferenceBattle` bytes (`tools/handover_oracle.py`
family `getref`) — the rest is a decompile map.
