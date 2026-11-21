# Contract: the FFD battle core, for FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → FFSeraph implementation hand-off, 2026-09-29. Audience: Astra (FFSeraph native
engine). Goal: implement the known battle core **without reopening the Android binary**.*

This is an implementation guide, not a research log. Every rule it points at is specified in a
canonical FFOracle document, executable in an FFOracle Python module and — unless marked
otherwise — pinned by portable vectors produced by running the **original** `libjniproxy.so`
(arm64) under emulation. Where this guide and a canonical document disagree, the canonical
document wins; please report the disagreement.

Canonical documents (all under `Python/docs/`):

| short name | file |
|---|---|
| **BR** | `formats/battle_resolution.md` (battle core; § numbers below refer to it) |
| **BS** | `formats/battle_scripts.md` (the BSC battle-script VM and its ops) |
| **JP** | `formats/job_progression.md` (EXP, levels, AP, job levels, abilities) |
| **SH** | `formats/shops.md` (money, bag — AddMoney / AddItem) |
| **BT** | `formats/battles.md` (formations, rewards, encounter start, results to scripts) |
| **CV** | `development/conformance_vectors.md` (vector schemas and how to consume them) |
| **HO** | `development/contract_battle_handover.md` (the field side around a battle: op 0x50, `LoadFormation`, `ModeBattlePause`, `GetReferenceBattle`) |

Confidence labels: **ARM** = the original machine code was executed and the model agrees
byte-for-byte on randomised states (the strongest level); **ARM-part** = every called routine is
ARM, the composition is read from the decompile; **DEC** = decompile only (MEDIUM); **DATA** =
retail-data census.

---

## A. The battle lifecycle, in execution order

Frame = one call of `BattleClass::BattleScene` by the game loop (game mode 4). Everything
below is one shared `BattleClass` (BC) + the persistent `GameClass` (GC) member / bag state,
and **one shared RNG** (`GameClass::Rand(n)`; every draw site and its order matter).

| # | stage | original routine(s) | FFOracle model | spec | conf. |
|---|---|---|---|---|---|
| 1 | **entry** from the field: event op 0x50 `StartBattle` → `ScriptEncount` (signed operands, bank-2 indirection, encounter / start flags, BGM, `LoadFormation`) → field mode 0x40000..0x40004 `ModeBattlePause` (encounter effect, `SetWipe(4, 3, 3)` requests mode 4, return mode 3 in GC+0x17608, return map) | `FieldClass::ScriptEncount`, `BattleClass::LoadFormation`, `FieldClass::ModeBattlePause` | `field/handover.py` | §8.20; HO | ARM (2026-09-29) |
| 2 | **scene init**: return mode BC+0x8bb0 ← GC+0x17608, actors reset | `BattleSceneInit` | — | §8.18 "Battle start" | DEC |
| 3 | **InitBtl**: `BTLACT::Init` ×13, lists / flag words cleared, time unit and message unit from the settings, party (`InitBtlPlayerParam` → `SetBtlPlayerParam`), monsters (`SetBtlEnemyParam` per formation entry), `InitBtlStatus` (initiative roll, escape hold time), ambush debt, the formation battle script run once per actor, `AppearBtlCharacter`, `CheckEnemyPosition`, `SetStartATB`, BGM; phase 0 (forced initiative message) or 1 | `InitBtl` | `start.init_btl` (+ `derive.py`, `escape.init_btl_status`, `scheduler.set_start_atb`, `bsc_exec`) | §4, §8.10.2, §8.5, §8.19 | ARM (kind `initbtl`, 2026-09-29) |
| 4 | **actor derivation**: MEMBER_STATUS → BTLACT (`SetJobStatus` / `SetMemberEquipStatus` / `SetBtlPlayerParam` / `SetBtlEquipParam`), monster bodies → BTLACT | as named | `derive.py`, `jobs/progression.py` | §4, JP §7–§8 | ARM |
| 5 | **fade-in** (BattleScene state 1, 10 frames) | `BattleScene` | presentation | §8.18 | DEC |
| 6 | **per frame, BattleScene state 2 = BattleMain**: `CheckEscape` → `IsBtlWait` → `BattleScadule`; then menus, message timer, the screen tail (`ShakeExec` ×2 — **draws RNG** — screen layers) | `BattleMain` | `escape.battle_frame`, `screen.battle_main_screen` | §8.10.6, §8.16 | ARM (gameplay + screen tail) |
| 7 | **scheduler pass** (phase 2): hold rule, death scripts, `CheckCounter`, `CheckBattleEnd`, status ticks, ATB, command / menu queues, automatic actions | `BattleScaduleMain` | `scheduler.py`, `status.py`, `death.py`, `auto.py` | §8.5–§8.8 | ARM |
| 8 | **frame driver**: one action or script frame per BattleScadule call (sequence arbitration), `CheckActionWait` | `BattleScadule`, `ChrActionExec`, `BattleScriptExec` | `scheduler.battle_scadule` | §8.8 | ARM |
| 9 | **BSC AI**: monster turns, counter / death / init hooks, whole op set against the battle state | `BattleScriptExec` | `bsc_exec.py` (+ `ffd/bsc/vm.py` for the pure VM) | §8.11, BS | ARM |
| 10 | **commands**: menu build, sub-lists, Memorandom, Recollect; player choice (UI) → `SetCommand`; Auto-battle | `SetBtlPlayerAbility`, `SetCommand`, `SetAutoModeCommand` | `commands.py`, `auto.py` | §10, §8.7, §8.15 | ARM |
| 11 | **targeting**: `SetAtkTargetBuf` target modes, `CreateTargetIDList`, random targets, eligibility | as named | `physical.set_target`, `auto.set_atk_target_buf` | §5, §8.7 | ARM |
| 12 | **action stack**: `ChrActionStart` pass loop, nested play actions, `ResetAction` | `ChrAction*`, `EneAction*` | `action.py` | §8.9 | ARM |
| 13 | **physical / magic / item / status resolution**: hit, crit, damage, elements, races, status add / cure, timed statuses | `SetNormalPhysicAttack`, `CalcMagicDmg`, `SetMagicDamage`, … | `physical.py`, `magic.py`, `status.py`, `script_attack.py` | §6, §7 | ARM |
| 14 | **reactions**: Counter, Cover, Reflect, Runic, Backup, counter stance; Fusion; songs | as named | `action.py`, `fusion.py`, `status.calc_battle_field_param` | §8.9.2–§8.9.6, §8.12, §8.13 | ARM |
| 15 | **commit / apply / death / revival**: pending deltas → `DamageActionExec` → `ReflectionDamage`; `DeadBtlCharacter`, death scripts, rewards pools, drops; `ReturnBtlCharacter` | as named | `death.py` | §8.6 | ARM |
| 16 | **decision**: `CheckBattleEnd` (party first) → phase 3 victory / 4 defeat; escape → phase 5; BSC F0 → phase 6; Teleport → phase 7; BSC F1 → end at once | as named | `death.check_battle_end`, `escape.py` | §8.6.3, §8.10 | ARM |
| 17 | **end phase**: victory (rewards, EXP split, AP pool, level-ups, job levels, learned entries, fade), defeat (Game Over rule), script end, Teleport, escape | `BattleScaduleWin/Lose/End/Escape`, `BattleScaduelTelepo` | `victory.py`, `escape.battle_scadule_escape` | §8.17, §8.10.5 | ARM |
| 18 | **progression calls** made by the end phase | `AddMoney`, `AddExp`, `LevelUp`, `AddAp`, `IsMemberAddApEnable`, `SetJobStatus` | `shops/model.py`, `jobs/progression.py` | SH, JP §3–§8.3 | ARM |
| 19 | **item window** (BattleScene state 3, victory with drops only): drops → bag, window, close | `BattleResult` | `victory.battle_result` | §8.18 | ARM |
| 20 | **EndBattle** (state 4): MEMBER_STATUS writeback, victory-only recovery, persistent statuses, teardown, return mode | `EndBattle` | `victory.end_battle` | §8.18 | ARM |
| 21 | **return**: `GameClass::ModeChange(return mode)`: 3 field, 1 title (Game Over). The result bits BC+0x7dec stay readable by the field script (`GetReferenceBattle` type 3). The field resumes in mode 0x40100 and leaves through 0x41000: `SetMapChange(3, same map)` → field mode 0x10003 (reload) + trigger 8 `battle_end` | `ModeChange`, `BattleSceneEnd`, `FieldClass::ModeBattlePause` | `field/handover.py` | §8.18, §8.20; HO | ARM (mode, ModeBattlePause) / DEC (teardown, 0x10003 reload) |

**Ordering rules that break everything when wrong** (all ARM):

* Per frame: `CheckEscape` before `IsBtlWait` before `BattleScadule`; the screen tail after them.
* One sequence counter arbitrates actions and script frames: the newest runs (§8.8).
* Pending deltas only during an action; commit (`DamageActionExec`) then apply
  (`ReflectionDamage`) — never apply HP directly (§8, §8.6).
* HP ≤ 0 is **not** death: only `DeadBtlCharacter` kills; a monster with a death script stays
  alive at HP ≤ 0 while it runs (§8.6.1).
* `CheckBattleEnd` tests the party first (a mutual wipe-out is a defeat) and only runs on a
  scheduler pass or right after Self-Destruct (§8.6.3).
* The RNG order: hit → spread → on-hit status; magic hit → formula → spread → random status →
  ATB reset (§11 item 4), plus ShakeExec draws every shake period (§8.16).

---

## B. Source-of-truth map

| subsystem | FFOracle module | canonical spec | vectors (fixture / families) | conf. | quirks to preserve |
|---|---|---|---|---|---|
| BTLACT / BattleClass layout | `battle/actor.py` (`BTLACT_CATALOG`, `BCX`, `SCENE`) | §2 | every fixture (state images) | HIGH–ARM per field | keep flag words as raw bit sets |
| Tables (items / magic / monsters) | `Item/Magic/Monster.from_body` | §3 | routine file `loaders` (18) | ARM | magic record tail +0x46.. unnamed but copied |
| Actor derivation | `battle/derive.py`, `jobs/progression.py` | §4, JP §7–§8 | routine `equip` (24), `cparam`, `weapon`; job `SetJobStatus` | ARM | +1 % per current-job level; clamp 9999/999/255 |
| Scheduler / status timeline | `scheduler.py`, `status.py` | §8.5 | `sched` 24, `schedauto` 16, `startatb` 12, `basetimer` 6, `queue` 8, `atbwait` 12, `msint` 24, `csint` 16, `clsdead` 8 | ARM | count passes, not seconds; poison / Regen ticks make the victim counter-eligible |
| Frame driver | `scheduler.battle_scadule` | §8.8 | `scadule` 16, `actwait` 8, `startscript` 8, `startaction` 8 | ARM | one sequence counter; action stack reset by SetStartAction |
| BSC VM | `ffd/bsc/vm.py` | BS §5–§12 | `bsc_vm_vectors.json` 2 137 | ARM | CALC op > 8 keeps the destination; ABS(INT_MIN) wraps |
| BSC in the action layer | `bsc_exec.py` | §8.11, BS | `action_oracle_ai_vectors.json` 120 | ARM | TARGET_SAVE slot 8 aliases hook bytes; TARGET_LOAD does not clear the list; 0xFE reads a start-of-battle list |
| Commands / menu / Memorandom / Recollect | `commands.py` | §10 | `command_oracle_vectors.json` 154 | ARM | command bodies store script id + 1 |
| Targeting | `physical.py`, `auto.py` | §5, §8.7 | `tgtbuf` 16, `tgtlist` 12 | ARM | SetAtkTargetBuf's u64 store clears the Cover count |
| Physical | `physical.py` | §6 | `elem`, `race`, `rev`, `rangeback`, `hit` 12, `crit` 12, `pdmg` 24, `addst`, `addhp`, `addmp`, `div`, `swing` 24, `weapon` | ARM | multi-target physical swings are **not** divided; parry before crit |
| Magic / items / status | `magic.py`, `status.py` | §7 | `mhit` 12, `mdmg` 24, `mhp` 16, `mmp` 16, `setmdmg` 24, `setstat` 16, `addstatus` 16, `clsstatus`, `caddst`, `cmstat`, `timer`, `settime`, `apply` 16 | ARM | MDEF is ×(255−MDEF)/255 (§1) |
| BSC ATTACK | `script_attack.py` | §7.7 | `nmdmg`, `nmswing`, `atkstat` 12, `tnphys` 12, `tnmagic` 12, `tacast` 12, `bscatk` 36 | ARM | leave-1-HP sign quirk (no retail trigger) |
| KO / death / revival / result | `death.py` | §8.6 | `dead` 16, `revive` 12, `btlend` 8, `endtype`, `deadscript`, `reflect` 16, `dmgexec` 12, `endaction`, `clrcmd`, `resetact`, `guard`, `dropdata` 12, `dropitem` | ARM | fled monsters (result bit18) and Self-Destruct give no rewards |
| Automatic actions / Auto-battle | `auto.py` | §8.7, §8.15 | `autoplayer` 12, `autoenemy` 12, `setcmd` 12, `automode` 16 | ARM | Auto-battle writes pass 0's target for every pass |
| Action layer (ChrAction / EneAction) | `action.py` | §8.9 | `action_oracle_vectors.json` 150 (kinds cmd, magic, auto, script, react, solo, backup, stance) | ARM | Cover covers target 0 only; Reflect dedup quirk; chain explosion soft-locks (unreachable in retail) |
| Counter / Cover / Reflect / Runic / Backup | `action.py` | §8.9.2–§8.9.6 | same file, kinds react / backup / stance | ARM | counters cannot counter counters |
| Escape / initiative | `escape.py` | §8.10 | same file, kinds escape / phase5 / init | ARM | no chance roll; hold-to-run counter; escape pays nothing |
| Fusion | `fusion.py`, `action.check_invoke_fusion` | §8.12 | `action_oracle_fusion_vectors.json` 60 | ARM | one Rand(256) per unlearned record |
| Songs | `status.calc_battle_field_param` | §8.13 | in every action vector (`aux.side`) | ARM | the strongest singer sets the first side table; the second table stacks |
| Screen layers / shakes | `screen.py` | §8.16 | `shake` 12, `scrfx` 16, `bgexec` 12; `expect.bcw` in actions | ARM | **ShakeExec consumes RNG** |
| End phases | `victory.py` | §8.17 | `action_oracle_win_vectors.json` 80 | ARM | EXP split ≥ 1, AP unsplit, one level-up message per member |
| Item window / EndBattle / scene | `victory.py` | §8.18 | `result` 16, `endbattle` 12, `scene` 16 | ARM | drops enter the bag at the window; recovery victory-only; Venom → Poison; mask 0x20ff |
| EXP / level / AP / job levels | `jobs/progression.py` | JP §3–§8.3 | `job_oracle_vectors.json` 540 (incl. `AddExp` 30, `LevelUp` 30) | ARM | AddExp accepts slot 8; LevelUp's level byte is signed |
| Money / bag | `shops/model.py` | SH | `shop_oracle_vectors.json` 120 (`money`, `additem`) | ARM | 99 999 999 gil cap; stacks 0..99; type-0x19 items never stored |

---

## C. FFSeraph classification

**Implement now from FFOracle** (fully specified, ARM-pinned, vectors ready):
actor derivation · scheduler / status timeline · frame driver · BSC services in the action
layer · commands / targeting · action stack · physical / magic / status / BSC ATTACK ·
Counter / Cover / Reflect / Runic / Backup · death / revival / result · Escape / initiative ·
automatic actions / Auto-battle · Fusion · songs · screen shakes (RNG!) and layer counters ·
end phases · EXP / level / AP / job progression · money / bag · the item window · EndBattle.

**Presentation seams** (FFOracle records them as call names in `hooks`, never as gameplay; an
engine may implement them freely, but must keep the *frame counts* that gate `IsBtlWait`):
sprites / MovePos / animations (`MtxAnmCtrl`), effect players (`PlayActionEffect`,
`PlayTargetMagicEffect`, … — the field-effect evaluator is in `formats/effects.md`), message
text / windows / `BattleResultDraw` / `BattleScaduleWinDraw`, palettes (`SetStatusPal`,
`PaletteExec`, the 1 000 palette resets in EndBattle), sound (`ReserveSE`, `ReserveBGM`),
touch / key input, the pause screen (BattleScene state 5), resource teardown
(`BattleSceneEnd`).

**Already partially present in FFSeraph** (per `FFSeraph/docs/FFORACLE_RECONCILIATION.md`,
`CONFORMANCE.md`, `BATTLE_CLEANUP.md`):
the BSC VM (2 137 / 2 137 native) · EndBattle's party writeback (`writeBackParty`,
decompile-derived — **FFOracle's ARM results agree with every rule in BATTLE_CLEANUP.md**;
connect it to the §8.18 scene machine and the return mode) · level / job-growth loaders and
the SetJobStatus numeric base path (PLAYER_STATS.md) · passives / ability slots / magic
knowledge probes · an isolated end-fade driver (`end_phase.cpp`). Replace any remaining
FFSmith-era approximation (ATB, partial rewards) by the FFOracle rules.

**Still genuinely unresolved** (does not block implementing the rest; see §F):
`InitBtl` verified as one composed routine (its parts are ARM) · the exact bionic `rand()`
generator (the seed is wall-clock anyway — vectors inject the stream) · which story battles set
"defeat allowed" / forced initiative (the StartBattle call sites' variables) · a few unnamed
bits (status bit15, state bits 10/11/20/23/24/28, act bit26, member +0xb0) whose *behaviour*
is pinned even though the name is not.

**Sandbox-only — must NOT enter production** (`ffd/services/encounter.py`):
party members built from boot data (the game uses the save's MEMBER_STATUS) · job caps from
`MemberSpec.job_cap` · `MovePos` = "arrived at once" · effect / object managers idle · the
automatic tap on every result window (`Battle.touch`) and on −2 messages · the Attack-only /
manual / auto player policies · the `ai='attack'` stand-in AI · a seeded Python RNG in place of
`rand()` · a character joining via BSC JOIN_PARTY gets a synthetic member · AddAp's
`InitMemberAbilitySlot` side effect (innate list) is not applied in the sandbox · the
`Battle.overrides` seam itself.

---

## D. Recommended native implementation order

Dependencies run downward; each step can be closed against its vectors before the next.

1. **State and RNG.** BTLACT (0x840) / BattleClass / MEMBER_STATUS images with the FFOracle
   offsets; the injected RNG stream exactly as vectors carry it (`state.rand`, `rand_used`).
   *Close*: the routine file's state round-trip (every family decodes).
2. **Tables + actor derivation.** Item / magic / monster decoders, `SetJobStatus`,
   `SetMemberEquipStatus`, `SetBtlPlayerParam`, `SetBtlEnemyParam`, `SetBtlEquipParam`.
   *Close*: `loaders`, `equip`, job `SetJobStatus` / `Passives`, `cparam`, `weapon`.
3. **Leaf formulas.** Element / race / revision, hit, crit, physical damage, magic damage,
   HP / MP application, add / cure status, timed status. *Close*: the physical and magic
   families of §B.
4. **Targeting** (`SetTarget`, random targets, `SetAtkTargetBuf`, `CreateTargetIDList`).
   *Close*: `tgtbuf`, `tgtlist`.
5. **Commit / apply / death.** `DamageActionExec`, `ReflectionDamage(One)`,
   `DeadBtlCharacter`, `ReturnBtlCharacter`, `CheckBattleEnd`, drops.
   *Close*: the §8.6 families.
6. **Scheduler + frame driver.** `BattleScaduleMain`, status ticks, ATB, queues,
   `BattleScadule`, `CheckActionWait`, `StartBattleScript`, `SetStartAction`.
   *Close*: `sched`, `schedauto`, `scadule`, `actwait`, `startscript`, `startaction`.
7. **BSC services.** Connect the native VM (already passing) to the battle: value / flag /
   status banks, TARGET / SELECT / SET_ROLE, TARGET_SAVE memory, ATTACK, ACTION, waits.
   *Close*: `bscatk`, then `action_oracle_ai_vectors.json`.
8. **Commands and automatic actions.** Menu build, `SetCommand`, Confuse / Berserk,
   Auto-battle. *Close*: command file, `autoplayer`, `autoenemy`, `setcmd`, `automode`.
9. **The action layer.** `ChrActionExec` dispatch, `ChrActionStart`, attack / magic / item
   step machines, monster actions, Counter / Cover / Reflect / Runic / Backup, Fusion, songs.
   *Close*: `action_oracle_vectors.json` (150), then the fusion file.
10. **Escape and the frame gate.** `CheckEscape`, `IsBtlWait`, `InitBtlStatus`,
    `BattleScaduleEscape`. *Close*: kinds escape / phase5 / init.
11. **BattleMain's tail.** `ShakeExec` (RNG), screen layers, message timer.
    *Close*: `shake`, `scrfx`, `bgexec`, `expect.bcw` in the action files.
12. **End of battle.** End phases, progression calls (`AddExp`, `LevelUp`, `AddAp`,
    `IsMemberAddApEnable`, `AddMoney`, `AddItem`), the item window, `EndBattle`, the return
    mode. *Close*: `action_oracle_win_vectors.json`, job `AddExp` / `LevelUp`, `result`,
    `endbattle`, `scene`, shop `money` / `additem`.
13. **Integration.** `InitBtl` composition (§A row 3), the BattleScene state machine, the
    field hand-over at both ends (Astra's corridor). The Battle Sandbox's retail census
    (§E) is the reference behaviour for a whole encounter.

---

## E. Conformance map

All fixtures live in `Python/tests/fixtures/`; schemas and consumption rules in **CV**.
Replay references: `ffd.battle.vectors.replay` (routines), `replay_action` (whole actions),
`replay_equip`, `replay_game` (commands), `ffd.shops.vectors`, `tools/job_oracle.check_case`,
`ffd.bsc` (VM).

| fixture | schema | records | FFSeraph status (2026-09-29, from its CONFORMANCE.md) |
|---|---|---|---|
| `bsc_vm_vectors.json` | `fforacle.bsc.vm/1` | 2 137 | **consumed — 2 137 / 0 pass** |
| `battle_oracle_vectors.json` — routines | `fforacle.battle.routines/1` | **894** cases in 72 families + 24 equip + 18 loaders | inventoried (850 at intake), pending. **+44 new** since: `result` 16, `endbattle` 12, `scene` 16 (they carry the additive keys `expect.scene`, `expect.hook_args`) |
| `job_oracle_vectors.json` | `fforacle.jobs.progression/1` | **540** (incl. `AddExp` 30, `LevelUp` 30 appended 2026-09-29) | inventoried (540), pending |
| `command_oracle_vectors.json` | `fforacle.battle.command_menu/1` | 154 | inventoried, pending |
| `shop_oracle_vectors.json` | `fforacle.shops/1` | 120 | inventoried, pending |
| `action_oracle_vectors.json` | `fforacle.battle.action/1` | 150 (cmd 18, magic 18, auto 6, script 8, react 11, solo 10, backup 8, stance 9, escape 33, phase5 20, init 9) | inventoried, pending. **Re-exported 2026-09-29** (now also compares `expect.bcw`; end phases native) — re-hash on intake |
| `action_oracle_ai_vectors.json` | `fforacle.battle.action/1` | 120 (kind ai) | available, not imported; needs `_color_tbl` from the user's `.so` |
| `action_oracle_fusion_vectors.json` | `fforacle.battle.action/1` | 60 (kind fusion) | available, not imported |
| `action_oracle_win_vectors.json` | `fforacle.battle.action/1` | 80 (kind win, driver `frames`) | available, not imported |
| `action_oracle_initbtl_vectors.json` | `fforacle.battle.action/1` | 70 (kind initbtl, driver `initbtl`; `aux.start`, `hook_args`) | **new 2026-09-29**, not imported |
| `field_handover_vectors.json` | `fforacle.field.handover/1` | 180 (getref 60, encount 60, pause 60) | **new 2026-09-29**, not imported — field side, see HO |
| `effect_*_vectors.json` | effect schemas | 350 | consumed by FFSeraph's effect suite (field, not battle) |

**Not intended for production intake**: the `retail` action kind (diff-only against the
user's own game data, never exported); the Battle Sandbox and its census (reference
behaviour, sandbox assumptions of §C).

**Retail reference census** (Battle Sandbox, script AI, 4 × job 1 level 30, all 1 887
formations, 8 000-frame cap, 2026-09-29): **0 stops** (no unsupported mechanic); 1 861 reach the
return boundary — 415 victories → field (24 of them through the item window), 1 422 defeats →
title (Game Over), 24 script ends (phase 6) → field; 26 undecided at the cap: 16 are the
per-bank dummy formation 0 (eight ~100 000 000-HP monsters) and 10 are real formations the
Attack-only policy cannot win at that level (a sandbox player-policy limit, not an engine
gap).

---

## F. Fresh battle gap analysis (after §8.18)

Nothing below is listed merely because FFSeraph has not implemented it.

**Story-playability blockers (battle side): none.** Every retail formation runs from
`InitBtl` (ARM as a whole since 2026-09-29, §8.19) to the return boundary on ARM-verified
models. **Update 2026-09-29:** the field side of both hand-overs is ARM-verified too (§8.20,
HO): op 0x50 / `LoadFormation`, `ModeBattlePause` (entry and return) and `GetReferenceBattle`
(all types). What remains of the slice is the field's **map reload** (mode 0x10003,
`InitFlagAndVariableOfReload` + `LoadMap`: how the player's position comes back) — decompile
only, and it sits on Astra's corridor code.

**Remaining major gameplay fidelity**
* ~~`InitBtl` as one verified routine~~ — done (§8.19, kind `initbtl`).
* ~~The story-battle parameters of `StartBattle`~~ — resolved 2026-09-29 (BR §8.20.1, HO §5):
  one op 0x50 (common event 257) fed through bank-2 vars 0..7 by 386 call sites.
* Which MEMBER_STATUS a scripted `JOIN_PARTY` uses in retail (the sandbox builds one).

**Minor fidelity**
* Unnamed bits with pinned behaviour: status bit15, state bits 10/11/20/23/24/28, act bit26,
  member +0xb0 (EndBattle clears it), BC+0x3c..0x3e (result-window bytes).
* Battle-speed default / menu mapping (GameClass+0x1a150), message speed (+0x1a154).
* A live BG effect stopped by BSC `BG_EFFECT` (the model refuses: not modelled).
* The text of system message 0x153 (Fusion).

**Preservation-only**
* The exact bionic `rand()` generator and its wall-clock seed (bit-exact replay of a real
  session is impossible anyway; the contracts inject the stream).
* Unreachable original bugs kept by the models for faithfulness: chain explosion soft-lock
  (magic special 11, unused), the leave-1-HP sign quirk, AddExp's slot 8, LevelUp's signed
  level byte.

**Presentation**
* Result / victory window drawing, level-up animations, effect-player internals in battle,
  palette events, sprite motion timing (only the frame counts that `IsBtlWait` reads matter).

---

## G. Coordination

* Astra owns the field corridor (Map 0 → Map 101, current boundary frame 832 before
  `InitInit`). FFOracle does not modify FFSeraph code.
* Intake: re-hash the six battle fixtures (the routine and action files changed on
  2026-09-29); the new keys are additive (`expect.scene`, `expect.hook_args`, `expect.bcw`,
  `aux.win`) — an importer must ignore keys it does not know (CV).
* ~~The battle ↔ field hand-over and `InitBtl`~~ — done 2026-09-29: §8.19 / §8.20 and the
  hand-over contract **HO** = `docs/development/contract_battle_handover.md` (the field-side
  steps FFSeraph needs around a battle, for Astra's corridor). Next frontier: to be selected in the roadmap.
