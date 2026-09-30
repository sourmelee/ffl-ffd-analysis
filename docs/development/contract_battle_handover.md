# Contract: the field ↔ battle hand-over, for FFSeraph

*FFOracle → FFSeraph hand-off, 2026-09-29. Audience: Astra (FFSeraph field corridor). Companion
to `contract_ffseraph_battle_core.md` (the battle itself). Goal: take the field into a battle and
back **without reopening the Android binary**.*

Canonical spec: `formats/battle_resolution.md` **§8.20** (field side) and §8.19 (`InitBtl`);
executable model `ffd/field/handover.py`; vectors `tests/fixtures/field_handover_vectors.json`
(`fforacle.field.handover/1`, 180 records, produced by the original `libjniproxy.so` under
`tools/handover_oracle.py`). Labels as in the battle contract (**ARM**, **DEC**). Where this
guide and §8.20 disagree, §8.20 wins.

---

## 1. The round trip, in execution order

| # | step | where | label |
|---|---|---|---|
| 1 | Event op **0x50** (22 bytes) runs `FieldClass::ScriptEncount`: 7 operands (u8 indirect, BE word, **sign-extended**; indirect = **bank-2 variable**, FieldClass+0xe9ac) → script work area FC+0xf46c | `handover.script_encount` | ARM |
| 2 | BattleClass is prepared: drop data cleared; BC+0x7dd4 / +0x7de8 rebuilt (keep BGM, defeat allowed, escape forbidden, forced initiative, the bank-0 "lost battles return" variable via `GetReferenceBattle(0, 0, 2)`); formation id / background / BGM words | `script_encount` → `apply_encounter` | ARM |
| 3 | `LoadFormation(id)` from `form.bin` bank GameClass+0x19fe0 (variable 5:0): ≤ 8 monsters (id, x, y, flags), battle script, Auto-off byte, optional party table; **an id without a record keeps the previous script / Auto byte** | `handover.load_formation` | ARM (+ retail: 2 893 / 2 893) |
| 4 | The op's caller sets the event frame (`[0xf] = 0x40000` …, decompile) → field mode **0x40000** | event VM (Astra) | DEC |
| 5 | `ModeBattlePause` 0x40000 → 0x40001 → (0x40002 fade while the encounter effect runs) → **0x40004**: `SetWipe(4, 3, 3)` = GameClass requested mode 4 **immediately**, GC+0x17608 = 3 (return mode), FC+0xdc14 = current map → 0x40100 | `handover.mode_battle_pause` | ARM |
| 6 | `ChangeMainFunc` → battle scene: `BattleSceneInit` (return mode ← GC+0x17608) → `InitBtl` … `EndBattle` → `ModeChange(3)` (or 1 = title on Game Over) | battle contract §A rows 2–21 | ARM / DEC |
| 7 | Field resumes in **0x40100** (the field mode survived: `FieldSceneInit/End` only build UI) → game mode ≠ 4 → **0x41000** | `mode_battle_pause` | ARM |
| 8 | 0x41000: `SetMapChange(3, FC+0xdc14, layer −1, 0, 0, 0, reload, no wipe)` → field mode **0x10003** (init_reload); `AddTrigger(8 "battle_end")` (queue ≤ 0x20) | `mode_battle_pause` | ARM |
| 9 | 0x10003: `InitFlagAndVariableOfReload` + `LoadMap` of the same map | field init (Astra) | **DEC — open** |
| 10 | Scripts read the outcome: `GetReference` target 8 = `GetReferenceBattle` type 3 (2 escaped, 1 won, 0 lost, from BC+0x7dec — only the next `InitBtl` clears it); the `battle_end` trigger | `handover.get_reference_battle` | ARM |

## 2. What FFSeraph must store across the battle

* FieldClass: the current mode (0x40100 during the battle), FC+0xdc14 (the map to reload), the
  trigger queue FC+0xf2cc / +0xf2d0, the variable banks (0 at +0xe7ac, 2 at +0xe9ac).
* GameClass: +0x17608 return mode (3), +0x19fe0 form.bin bank.
* BattleClass: BC+0x7dec result bits (read after the battle), BC+0x8bc0 / +0x6e35 (survive an
  id without a formation record).

## 3. Conformance

`field_handover_vectors.json`, per record `family`:

* `getref` — inputs: sparse FieldClass words from +0xe7ac (`words`, index → u32), the system
  descriptor bytes (`desc`, hex; only +0x28..+0x2e matter), `result_word`, `type`, `index`;
  expect `value` (u32) and `printed` (the debug print of an invalid type / index).
* `encount` — inputs: `op` (hex), `form` (a synthetic `form.bin`, hex), `bank`, `party_count`,
  `words`, `desc`, `result_word`, the BattleClass words before (`bc`, hex offset → u32), `auto`,
  `work`; expect the BattleClass words after (`bc`), `auto`, the party table rows or null,
  the work area (10 words), the BufferControl call order.
* `pause` — inputs: the FieldClass / GameClass words, the encounter effect (`efc`, `play` =
  EffectPlay's frame count or null, `alive`, `links` by name: E the effect, P / N neighbours, F
  the free list, mgr0..2 = manager head / tail / free); expect the words after, the links, and
  the calls (`EffectPlay(6, id)`, `ReserveSE2(8)`, `MtxEfcCtrl::*`, `GetEfcManager`,
  `ModeChange(3)`).

Replay: `tools/handover_oracle.py` → `replay(vector)`; tests `tests/test_handover.py`. Presentation
(the encounter effect's drawing, the wipe) is out of scope — only its frame count and the list
bookkeeping are pinned.

## 4. Open (not blocking step 1–8)

* Step 9: what `init_reload` keeps (player position, facing, party sprites) — decompile only;
  shares code with the Map 0 → Map 101 corridor, so FFOracle will not trace it without
  coordinating with Astra.
* ~~The source of the descriptor `*(GameClass+0x44c90)`~~ — `field_constant.dat` (§5).
* BattleScene state 1 (fade-in, 10 frames) and state 5 (pause) — presentation, DEC.

## 5. How retail actually calls it (DATA, §8.20.1)

* There is **one** op 0x50 in the game: common event **257** (map 10000) script 11, every
  operand indirect (bank-2 vars 0..6). A story battle is `BulkSetVars` (op 0x6B) bank 2 vars
  0..7 = (formation, background, variant, initiative, BGM, BGM compare, flags, lost → field)
  followed by `CallEvent(0x101)`; the random encounter (common event 262) fills them from
  `encount` / `map` references.
* Event 257 before op 0x50: flag 0:1 set; vars 10..12 = **the player's x, y, layer** (party references (1, 1..3)); **var 13 = bank-2
  var 7**, **var 14 = the formation**, var 60 = event reference (257, 0, 5), var 7 = bank-2
  var 5; `PlaySE(8)` unless flag 0:13; event 263 clears the per-battle flags.
* `field_constant.dat` (FieldClass+0xfbc0) names those variables for `GetReferenceBattle`:
  retail bytes 0x29..0x2e = 10, 11, 12, 13, 14, 60. An engine that loads `field_constant.dat`
  as data gets this for free; one that hard-codes it should use these indices.
* 386 call sites: 364 forbid escaping, 25 allow defeat, 10 force an initiative, 46 keep the
  BGM; `python tools/handover_oracle.py census` lists every one (the user's files only).
