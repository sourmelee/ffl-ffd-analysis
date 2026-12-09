# Format: Battle Data

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10; story bank 2026-12-08; battle scripts added 2026-09-21; **battle resolution 2026-09-21**; results / Game Over / rewards gating / boss class 2026-09-22 (0.10.0). Parsers: `ffd/monsters/parser.py`, `ffd/formats/form_bin.py`, boot §8 growth (baked via `ffsmith_bake._bake_menu_data`). **Canonical BTLACT map and the whole hit/damage/status pipeline: `battle_resolution.md`** (ARM-verified; `Engine/docs/BTLACT_MAP.md` now points there).*

## Monster records — HIGH

boot_data: Mobile **§8** (BE pointer; chapter-scoped, 0xff sentinels, 93 active in Ch1/Online), Android **§9** (LE pointer; 645 records). Record = pstr name + **64-byte body** (no desc); body multi-byte fields **BE on both** platforms. Goblin 62/64 bytes identical cross-platform.
Decoded body fields (extended 2026-06-10 via `LoadMonsterData` c:151254 + `SetBtlEnemyParam` c:88427): **level = body[0]**; **HP = BE u32 @ body[2]** (enemy MP = HP/8); **EXP = BE u32 @ body[6]**; **gil = BE u32 @ body[10]**; AP = body[14]; **weapon-attack = body[15]**; body[16] → BTLACT 0x50 power factor (`<<6`), body[17] → 0x54 **hit %**; **DEF = body[18]**; **evade = body[19]**; **MDEF = body[20]**; **magic-evade = body[21]** (**corrected 2026-09-21** — body[19]/[20] were listed the other way round; ARM-verified, contradictions #19); body[22/23] → physical / magic damage-taken % (0x148/0x150); **SPD range = body[24..25]** (base + Rand(max−min+1) → 0x68); body[26] → INT and MND (0x44/0x48); body[27] flags (bit0 → result 0x2000 = no back-row penalty, bits 1-2 → 0xa4 **boss class** — bit1 mini-boss, bit2 boss (boss death action); corrected 0.10.0, was "airborne", see `battle_resolution.md` §8.6.4); body[28] race (0x80/0x84); body[29..32] → weak/half/null/absorb (0x70..0x7c); body[33..34] on-hit status, [35] chance, [36..37] status immunity, [38..41] timed-status immunity, [42..45] auto timed statuses (all HIGH 2026-09-21, `battle_resolution.md` §3.3); body[60..63] = hand item ids (SetBtlEquipParam); **body[46..59] closed 2026-08-07** — see "Drops / steal / model" below. The enemy's attack STAT (BTLACT+0x3c/0x40) is its **LEVEL**. Old `stat_b` was accidentally body[15] (right value); `stat_c` was NOT the real DEF — both replaced in the FMN2 bake.
History: README/older code claimed Mobile monsters in §12 — §12 is the tileset preload pack table; §8 located empirically by Goblin byte-signature search (2026-05-22).

## Drops / steal / battle model — HIGH (decoded 2026-08-07)

`GameClass::LoadMonsterData` (c:151256) unpacks each record into an **0x50-byte in-memory struct**; that mapping closes the body tail. The record ends at exactly body[64], matching the long-standing `body = 64` constant.

| body | size | in-mem | field |
|---|---|---|---|
| 46 | u8 | +0x3c | **item-drop rate, out of 255** (0 = never drops) |
| 47 | u8 | +0x3d | **common-drop weight** |
| 48 | u16BE | +0x40 | **common drop item id** |
| 50 | u8 | +0x3e | **rare-drop weight** |
| 51 | u16BE | +0x42 | **rare drop item id** |
| 53 | u8 | +0x3f | **steal rate %** (0 ⇒ actor flagged "nothing to steal") |
| 54 | u16BE | +0x44 | **steal item id** |
| 56 | u16BE | +0x46 | **battle model id** (`mon{id}_{variant}.png`) |
| 58 | u8 | +0x48 | **model variant** |
| 59 | u8 | +0x49 | model sub-index (`actor+0x1c = value − 1`) |

Mapped since (noted 2026-12-09; `ffd/battle/actor.py`, `derive.enemy_to_btlact`, HIGH): body[33–34]
on-hit status mask → BTLACT +0x8c, [35] its rate → +0x90, [36–37] status immunity → +0x94,
[38–41] timed-status immunity → +0x98, [42–45] timed statuses applied at battle start → +0x9c
(bit0 also sets status 0x2000), [60–61] / [62–63] the hand items `SetBtlEquipParam` reads (its
weapons). Still open: body[1] (struct +0x09); no reader of it was found (MEDIUM).

**Verified on all 645 Android records:** drop_rate = 10 for 454 monsters (≈3.9 %), 0 for 156, 255 for 7, plus a few 5/6/8/50/100. `common+rare` weights are **75/25 or 100/0 and sum to exactly 100** wherever a drop exists. Item ids max at 462/487/462 — inside the ~640-entry item table. body[53] takes only {100, 0, 50, 10, 20, 25} — a clean percentage. 149 of the 160 distinct `model_id` values resolve to an existing `mon<id>_*.png`; the 11 that don't are all ≥ 516 (a second model namespace, consistent with `SetBtlEnemyModel`'s low-range fallbacks 0x42/0x52/0x53).

## Rewards: EXP / gil / AP / drops — HIGH (decoded 2026-08-07; AddEnemyDropData **ARM** 0.10.0)

**Per kill** — `BattleClass::AddEnemyDropData` (c:89860, **ARM** `dropdata`/`dropitem`, `ffd.battle.death`), gated on `actor+0x14 == 1`. Called by DeadBtlCharacter **only when the monster was not already KO, did not flee (result bit18 — 23 retail scripts) and did not self-destruct (act bit19)** — fleeing and exploding monsters give nothing; also by death action 0x1a. Totals are capped at 9 999 999 EXP / gil and 999 AP; the drop list holds 10 distinct item ids with counts (`AddDropItem`). The rare-drop re-check after the weight walk can never fail (dead code).

```
exp_pool += (rate_exp% * rec.exp) / 100     cap 9,999,999   rate_exp @ g_myApplet+0x169d4
gil_pool += (rate_gil% * rec.gil) / 100     cap 9,999,999   rate_gil @ g_myApplet+0x169d8
ap_pool  += (rate_ap%  * rec.ap ) / 100     cap       999   rate_ap  @ g_myApplet+0x169dc
```

All three globals are initialised to **100** (c:149527-149528). Standalone setters `AddDropExp`/`AddDropGil`/`AddDropAP` (c:90069/90089/90105) use the same formula — reachable from `bsc.dat` battle scripts.

**Item drop roll** (same function):

```
if rec.drop_rate != 0:
    base      = rec.drop_rate * 0x100
    threshold = base + (drop_bonus% * base)/100
    if Rand(0xff00) <= threshold:                # chance = drop_rate / 255
        total = w_common + w_rare
        if rare_bonus > 0: total += (rare_bonus * w_rare)/100
        r = Rand(total + 1) - w_common
        if r < 1:  drop = common_item
        else:      r -= w_rare
                   if rare_bonus > 0: r += (rare_bonus * w_rare)/100/100
                   drop = rare_item  if r <= 0  else  nothing
```

**Payout at battle end** — `BattleClass::BattleScaduleWin` (c:78620-78665). Every **living, non-KO** member contributes a bonus %, summed:

| actor off | pool | battle member |
|---|---|---|
| +0x160 | **gil** | +0x7e1c |
| +0x164 | EXP | +0x7e18 |
| +0x168 | AP | +0x7e20 |
| +0x16c | item-drop rate | +0x7e24 |
| +0x170 | rare-drop weight | +0x7e28 |

```
gil = pool + (Σ(+0x160) * pool)/100  →  GameClass::AddMoney(gil)
exp = pool + (Σ(+0x164) * pool)/100
ap  = pool + (Σ(+0x168) * pool)/100
```

Pools: `BattleClass +0x7e04` EXP, **`+0x7e08` gil**, `+0x7e0c` AP; zeroed by `InitDropData` (c:90049).

**Distribution (2026-09-21; **ARM 2026-09-29** — whole-action kind `win`, model `ffd/battle/victory.py`, spec `battle_resolution.md` §8.17; the bonus sums count standing *party-side* members, the EXP divisor every standing party slot).** EXP is split: each living member gets `max(1, exp / living)`. AP is **not** split: the AP bonus is applied once and only if at least one living member passes `IsMemberAddApEnable` (else the pool is zeroed), then *every* living AP-enabled member receives the whole pool through `AddAp` (current job only; nothing is banked for members in non-AP jobs or at their cap). The job-level-up / learned-ability message sequence and everything downstream: `job_progression.md` §3–§5.

**Steal** — `CalcStealGil` (c:94595) `gil = MAX(1, enemy_gil >> 2)` → `AddMoney` immediately; `CalcSteal` (c:94620) takes `rec+0x44`. `SetBtlEnemyParam` (c:88564): `steal_rate == 0` or `steal_item < 1` → actor flag `0xc0 |= 2`; `gil < 1` → `|= 1`.

## Random-encounter roll — HIGH (decoded 2026-08-07) — **it is an event script, not engine code**

This is why earlier passes never found it. `GetMapData` (c:134173) exposes the constants but **nothing in C consumes them**. `BattleClass::InitDropData` has exactly one caller — `FieldClass::ScriptEncount` (c:120391), the handler for event opcode **`0x50`** — and `ScriptEncount` is the only writer of the formation id (`g_myApplet+0x4cb44`) fed to `LoadFormation`. **Every battle in the Android build, random encounters included, is launched by opcode `0x50`.**

The driver is **common event 262, boot condition 4 (auto/parallel)**, with a 4-way entry dispatch in blocks 0-3 (subroutine 0 = per-step check, 1 = "player inside area i?", 2/3 = pre-battle setup). Verified **byte-identical in all 15 extant chapter packs** (`mpk0_6 mpk1_2 mpk2_3 mpk3_5 mpk4_3 mpk5_3 mpk6_4 mpk7_5 mpk8_4 mpk9_4 mpk10_4 mpk11_6 mpk12_4 mpk14_2 mpk15_0`).

Subroutine 0, decoded:

```
if var[2][29] != 1:            end     # field-active gate
if map.encount_ratio == 0:     end     # blk 7  — map has no encounters
if map.area_count   == 0:      end     # blk 9
if player_chara.state == 3:    end     # blk 12 — vehicle / chocobo suppression
steps = ++var[0][15]                   # blk 14 — step counter
if steps <= 5:                 end     # blk 15 — grace period after load/battle

A = 255                                # blk 21
T = map.encount_ratio                  # blk 22
N = A / T                              # blk 23-24  expected steps between battles

if N < steps:                          # blk 25-33  overdue → escalate
    k = steps - N
    for i in range(min(k, 8)):         # cap 8 doublings
        T *= 2

if Rand(0 .. A) >= T:          end     # blk 34 — THE ROLL
                                       #   encounter iff rand(0..255) < T

# blk 36-44: sum the rates of every area containing the player
# blk 45-56: weighted pick — r = Rand(0..sum); walk areas until acc > r
# blk 59-63: var[2][0] = picked area's formation-set id, plus bg/bgm/flags
# blk 64:    CallEvent 257  →  opcode 0x50 StartBattle
```

So the **base per-step chance is `encount_ratio / 255`**, and once the player has walked past the expected `255 / ratio` steps the chance **doubles per extra step, capped at ×256**. `A = 255` is deliberately parked in `var[2][0]` from blk 21 until after the roll — it is the `Rand` bound.

Area data (`FieldClass::LoadEncountData` c:119077) is 7 bytes per record — `u16BE set_id, u8 rate, u8 x, u8 y, u8 w, u8 h` — stored as 6 ints `[set_id, rate, x1, y1, x2, y2]` clamped to map bounds. Script access: `GetReference` **target `0x11`** = `GetReferenceMap` (index 0 ratio, 1 area count, 2/3 battle bg, 4/5 bgm, 6 rate sum), **target `0x12`** = `GetReferenceEncount(k, i)` = `area[i + k*6]`, **target `0x0f`** = `Rand`.

## Level/growth (boot §8 tail) — HIGH

EXP threshold[i] = BE u32 @ `s8[0x10 + 9i]` (45/97/173/261…, 98 thresholds); per-level maxHP = BE u16 @ `s8[L*9+2]`, maxMP @ +4 (143 rows). Verified Sol L3→HP70, Aigis L10→HP199. **Hypothesis:** single global curve; per-job HP%/MP% multipliers exist in the original (`SetJobStatus`) but are undecoded.

## BTLACT / damage formula — superseded 2026-09-21 by `battle_resolution.md` (HIGH, ARM-verified). The sketch below is kept for history; it omits the attack factor, criticals ×1.5, VIT, element/race, revision and back-row terms.

`BattleClass::SetMemberStatus` (c:83626) / `SetBtlPlayerParam` (c:88079) / `SetBtlEquipParam` (c:83685) populate the BTLACT actor struct; `CalcPhysicAttackDmg` (c:91987) core:
`damage = MAX(0, W·64·H/32 + Rand(max(0x80, W·64/20)) − D·64) × modifiers × MAX(0x40,(3A+L)·4) >> 12`.
Decoded fields and offsets: see BTLACT_MAP.md. **Not decoded:** SetJobStatus derivation of A/W/D values, crit/element/race/status/hit-count/back-attack modifiers' exact math, `CalcMagicDmg` details.

## Formations — DECODED (Android, 2026-06-10, HIGH)

Android `form.bin` (79 KB, in the OBB — `BufferControl::Set(+0x4df58, "form.bin")` c:149554; reader `BattleClass::LoadFormation` c:103535): u32-LE per-story-bank TOC at [4+bank·4] ([0] = bank count 16); per bank a BE u16 record-offset table by formation id (0 = none); record = **auto-battle-off u8** (corrected 2026-09-28: `LoadFormation` reads it as a boolean and, when set, clears `BattleClass+0x6e35` — the **Auto-battle** toggle the battle UI owns — **it is not a no-escape flag**; escaping is forbidden by `start_flags` bit4, which only the field's `StartBattle` op and battle scripts set; 215 of 1,887 formations set it) + battle-script i16BE (bank-0 id into **`bsc.dat`**, decoded 2026-09-21 — see `battle_scripts.md`; retail uses 1000–1004 in 13 formations, 0 elsewhere) + u8 n × **(enemy_id i16, x i16, y i16, flags u8)** (≤8 kept; → `SetBtlEnemyParam(actor, id, x, y)`) + u8 m **party-entry records `(u8 index, u8 chara_id, s16 script_id)`** — `InitBtlPlayerParam` (c:87007) forces that character into the battle party and gives the player actor a bank-0 AI script (`BTLACT+0x18`), i.e. AI-controlled guests (HIGH from the code; **unused in retail**: m = 0 in all 1,887 formations). Verified: 1,887 formations, 5,259 enemy refs all < 645; bank-0 fid 1 = Goblin×2, fid 150 = the prologue boss (enemy 48 "???", bsc 1000). Parser `parse_form_bin_android`; baked as `data/encounters.bin` (FENC).

**Which bank (story bank) — HIGH (decompile), DATA (corpus), 2026-12-08.** `LoadFormation` indexes the TOC with GameClass+0x19fe0, which scripts see as **variable 5:0** (`FieldClass::GetVariable`/`SetVariable` c:133735/133807, bank 5 index 0). Variable **5:3** is FieldClass+0xe464, the *pending scenario*. On every map load `FieldClass::LoadData` (c:109620; the reload path near c:110340 does the same) compares 5:3 with GameClass+0x19fe8 (the loaded story) and, when they differ, logs `MoveScenario=%d`, copies 5:3 into 5:0 and calls `GameClass::LoadStoryGameData`. Writers: `SetVariable` (c:133839 slot 0, c:133849 slot 3), `SetReferenceVariable` (c:134936/134943) and `MoveScript`'s bulk path (c:141013/141024). So **the formation bank is the active scenario, a property of progression, not of the map**: one map can run under several banks. Corpus (1.1.9 and 1.2.0, identical; FFArchitect `story_banks.py`): 400 event writes to 5:0/5:3, all constants (values 0, 2–12, 14, 15). Taking each map's pack group as its bank fits 929 of the 946 maps whose direct references (area set IDs, constant Start-battle / story operands) constrain it; 2 fit a scenario written in the same pack, 9 fit only other banks and 6 fit no single bank (best banks miss one or two formations; mostly pack 0:5). A formation ID absent from the active bank makes `LoadFormation` keep the previous script (`contract_battle_handover.md`). **Dormant areas** (MEDIUM): 43 maps carry encounter areas with header encount ratio 0; common event 262 reads that ratio, so their areas never roll unless a script changes it.

**Random encounters:** per-map areas (set id = formation id, rate, rect) decoded from the LoadMapInfo tail (maps.md) and baked (FFM5). The per-step **roll formula is now decoded** (2026-08-07) — see "Random-encounter roll" above; it lives in an event script, not in engine C.

**Mobile `form.bin`** (legacy heuristic parser): field naming `(x,y,z,enemy_type)` is now **suspect** given the Android record is `(enemy_id, x, y, flags)` — re-verify before trusting (parser docstring flags this).

**Battle results to scripts:** `GetReference` target 8 = `GetReferenceBattle` (c:135841); type 3 → 2 escaped (bit10), else 1 won (bit9 clear), else 0. Types 0–2 (**ARM 2026-09-29**, `battle_resolution.md` §8.20) read **bank-0 variables** (FieldClass+0xe7ac) whose indices are bytes +0x29..+0x2e of the system descriptor `*(GameClass+0x44c90)` (type 0 index 0/1/2 → +0x2e/+0x2d/+0x2c, type 2 → +0x2c, type 1 index 1..3 → +0x29..+0x2b, index 0 → the three packed `v29 | v2a<<8 | v2b<<20`); only scripts write those variables. The descriptor is **`field_constant.dat`** (retail bytes 0x29..0x2e = vars 10, 11, 12, 13, 14, 60: var 13 = "lost battle returns to the field", var 14 = formation id, both set by common event 257 — the only op 0x50 in the game; census in `battle_resolution.md` §8.20.1). The result word is `BattleClass+0x7dec`: bit 8 victory (`CheckBattleEnd`, no living enemies → phase 3), bit 9 defeat (no living party → phase 4), bit 10 escaped. **Game Over** (corrected 0.10.0, ARM-bounded — `battle_resolution.md` §8.6.3): the only path is `CheckBattleEnd` → defeat (bit9, phase 4) → `BattleScaduleLose`, which sets the return mode `+0x8bb0 = 1` **unless the encounter was started with `BattleClass+0x7dd4` bit1** (ScriptEncount's "defeat allowed" parameter — story battles meant to be lost); `EndBattle` then uses mode 3 when `+0x7dd4` bit3 is also set, and `GameClass::ModeChange(+0x8bb0)` — mode 1 is the **title screen** (no separate Game Over scene), 3 the field (full lifecycle: `battle_resolution.md` §8.18, ARM). A battle script that sets the result bits itself (`FLAG 5 0x1008/0x1009`) and leaves through `F0` (phase 6) / `F1` never reaches BattleScaduleLose, so it keeps the return mode taken from GameClass+0x17608 at battle start (prologue script 1000 / monster 48). Every other outcome: victory = phase 3 (rewards, §Rewards), escape = phase 5.

**How an encounter is configured:** the whole retail game contains a **single** `StartBattle`
(event op 0x50) instruction, in the common event pack, with all seven operands taken from script
variables; random encounters set flags = 1 (escape allowed) and no forced initiative, story
battles copy a variable block written by the calling map event (`events.md`, census 2026-09-28).

**Escape** (decoded 2026-09-28, **ARM** — full spec `battle_resolution.md` §8.10): holding the Escape button fills BC+0x7e84 by 1 per frame while the battle is idle and unblocked; at BC+0x7e88 = `time_unit · clamp(256 · avg monster level / avg party level, 64, 512) / 256` frames (90 at equal levels and the default battle speed) the battle enters **phase 5** — the party runs off, the result word gets bit10 and `EndBattle` follows. There is **no chance roll**, no per-attempt penalty and no accumulation across attempts (releasing the button resets the counter to 0; a blocked frame only pauses it). A sneak / back attack sets BC+0x7e80 = the monster count and blocks escaping until that many monster turns have been taken (or the first player command menu opens). **An escape pays nothing**: phase 5 skips `BattleScaduleWin` and `BattleResult`, so EXP / gil / AP / drops earned before it are lost, and `EndBattle`'s after-battle HP/MP recovery (modifiers 15–18) needs the victory bit. The **Flee** command (29 → bank-1 script 829), **Teleport** (magic 12) and **Smoke Bomb** (magic 228) escape at once unless `start_flags` bit4 forbids it. A monster that "flees" is unrelated: its script sets result bit18 and kills it, which only suppresses its own rewards.

## Items-as-equipment (battle-relevant)

`item_type` (body off 0) is the real category; `equip_type` (off 1) is always 0 (verified across 640 names). **Caveat:** the baked FITM atk/def are regex-extracted from the English *descriptions* ("ATK 7"), not read from body bytes (`_bake_menu_data`) — MEDIUM until the item body offsets are pinned. (Monster stats were upgraded to the decoded body fields in 0.7.26/FMN2.) Item *combat effects* (use-effects, casts) undecoded.

## AI — DECODED 2026-09-21

Enemy AI = one `bsc.dat` bank-0 script per monster id (`battle_scripts.md`, `ai.md`). The monster body holds no AI pointer.
