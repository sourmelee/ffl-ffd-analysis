# FFOracle Roadmap (post-audit, 2026-06-10; updated 2026-10-21 for the Help screen)

[Documentation home](../README.md) · [Section index](README.md)

## Phase change (2026-10-01, 0.13.0): frozen upstream authority

The field runtime is handed off and frozen at **0.13.0** (`contract_ffseraph_event_vm.md`,
pinned vectors in `conformance_vectors.md`). FFOracle knows of no event-system reverse-engineering
blocker on the New Game → ending path. **Astra (FFSeraph) is the primary implementation agent**
and owns character / actor ops, map / camera ops, presentation-side field ops, the live story
corridor and native consumption of the vectors. FFOracle's role from here:

1. **Blocker service (first priority):** a precise ambiguity report from Astra → reproduce on the
   original ARM code → executable model → vectors → canonical contract → the smallest answer.
2. **Adversarial verification:** try to falsify the field contract (scheduler order, the
   synchronous-chain drop, trigger timing, waits, map reload, battle-return reconstruction,
   engine-run commons) with widened random states and mutation testing; expand whole-retail
   runs where it raises confidence (map changes, battle start / return, parallel commons,
   select / hit / range activation, pause modes, unusual wrap / layer metadata).
3. **Contract quality:** keep the FFSeraph contracts sufficient entry points.
4. **Fidelity / preservation** only below all of the above.

FFSeraph's pending-vector backlog is implementation work, not FFOracle research; verified
mechanics are not reopened because they are not yet implemented. Every result is reported as
`BLOCKER CLOSED`, `CONTRACT CORRECTION`, `NEW VECTOR COVERAGE`, `FIDELITY` or `PRESERVATION`.

*FFOracle work is driven by what the engines (FFSmith, FFSeraph) need specified plus its own format-completeness goals (Engine/docs/development/roadmap.md). Versioning: PATCH freely, ask before 0.8.0+.*

## Menus and UI (2026-10-12 survey, `menus_ui_survey.md`)

Report class `NEW VECTOR COVERAGE` / `PRESERVATION`. Taken one area at a time, each all the way
(model, ARM oracle, vectors, contract, FFSmith):

1. ~~Equipment rules, Optimal, the Equip screen~~ **DONE 2026-10-13** (0.19.0; `equipment.md`,
   `contract_equipment.md`; FFSmith 0.7.0).
2. ~~Field item and magic use~~ **DONE 2026-10-13** (0.20.0; `field_use.md`,
   `contract_field_use.md`; FFSmith 0.8.0). Item 9 of the survey (the Memory screen) came with it.
3. ~~Ability / job / formation screens~~ **DONE 2026-10-13** (0.21.0; `ability_job.md`,
   `contract_ability_job.md`; FFSmith 0.9.0, with the event ops 0x6d LearnJob and 0x73 AddJp).
4. ~~Battle target selection and the battle menus~~ **DONE 2026-10-19** (0.22.0;
   `battle_menu.md`, `contract_battle_menu.md`; FFOracle chain only — from 0.22.0 the focus is
   decoding and FFOracle, the engines pick the contracts up later).
5. ~~The Help screen~~ **DONE 2026-10-21** (survey #14 — FFSeraph's live story route stops on
   event op 0x76 at Map 301; `help.md`, `contract_help.md`, with the menu touch layer
   `MoveWidget`). Next (decoding): **the battle HUD** (#17); presentation (`layout.dat` screen map, text
   pipeline, primitives); the main menu (#15), Status (#16), title / save / config; world-map
   menu; name entry; Mobile menus alongside each. Outside the menus: the battle *Equip* command
   (`equipment.md` §9 is decompile-level only; the battle-menu oracle carries it), and the audio
   runtime (`SoundCtrlClass` 28 routines, `MtxSound*` 56 — BGM change / fade / loop, SE
   reservation; only the requests are modelled so far). Engine-side, when the engines resume: AP from
   battles into FFSmith (`job_progression.md` §3–§5) and the battle menu contract — for FFSeraph
   through `intake_ffseraph_battle_menu.md` (pinned evidence, replay classes, the closed
   Memorandom question).

## Engine-driven (near-term)

1. **ScriptEncount decode → bake** formation linkage (pairs with engine N1). Likely new: Android formation table parser + `data/encounters.bin`.
1b. ~~NPC movement block~~ **DONE 2026-07-11** (0.9.0: event header +0x35..+0x3b parsed, FFM6 bake, field_constant.bin; pairs with engine N4).
2. **Body decodes for battle fidelity** (engine N2): magic body 54 B, monster body field map (replace stat_b/stat_c guesses), ~~job tail~~ (**DONE 2026-09-21**, 0.9.3 — plus ability/command bodies and the whole progression chain), item use-effects. Each lands as parser fields + comparison-tab columns + re-bake.
2c. **Battle resolution in the engines** (engine N2/N8, Codex-sized): port `ffd/battle/physical.py`, `magic.py`, `status.py` literally; bake the item/magic/monster fields of `formats/battle_resolution.md` §3 (item `use_magic`, magic formula/power/factor/mode/effect kind/flags/status fields, monster combat block incl. hand items); acceptance = `tests/fixtures/battle_oracle_vectors.json` replays exactly. Removes the description-text item heuristics. Also the command menu / Memorandom / Memory pool (`ffd/battle/commands.py`, `battle_resolution.md` §10; acceptance = `tests/fixtures/command_oracle_vectors.json` via `replay_game`); bake Memory item points (`decode_item_body.memory_points`) and the boot §10 Spellblade links.
2f. **Action layer, reactions and Escape in the engines** (2026-09-28, Codex-sized): port `ffd/battle/action.py` and `ffd/battle/escape.py` per `formats/battle_resolution.md` §8.9–§8.10 (`docs/development/migration_notes.md` says what to discard); acceptance = `tests/fixtures/action_oracle_vectors.json` replayed through the engine's own scheduler (schema `fforacle.battle.action/1`, `docs/development/conformance_vectors.md`).
2e. **Battle lifecycle in the engines** (0.10.0, Codex-sized): port `ffd/battle/death.py` (commit / apply / DeadBtlCharacter with death-hook deferral / ReturnBtlCharacter / CheckBattleEnd / END_ACTION), `ffd/battle/auto.py` (CheckPlayerAutoCommand, CheckEnemyAutoAction, SetCommand, SetAtkTargetBuf target modes, CreateTargetIDList cursor order) and the frame driver in `scheduler.py` (BattleScadule, CheckActionWait sequence numbers, StartBattleScript, SetStartAction) per `formats/battle_resolution.md` §5 and §8.6–§8.8; replace "HP ≤ 0 = dead" and fixed-target auto actions; acceptance = the `dead` … `schedauto` records of `tests/fixtures/battle_oracle_vectors.json`.
2d. **Shops in the engines** (Codex-sized): bake the op-0x4f shop list from local data (`ffd.shops.parser.iter_shops`; never commit the output) or run op 0x4f from the script VM; port `ffd/shops/model.py` (money per side, bag stacks, buy/sell rules); acceptance = `tests/fixtures/shop_oracle_vectors.json`.
2b. **Job progression bake** (engine N7/N2, Codex-sized): bake the job learn tables, ability defs (cost/category/priority/command/rank/flags130/modifiers) and command category masks into the bundle (new `data/progression.bin` or extended FJOB) per `formats/job_progression.md` §1; fix contradictions #15 (chara_set bonus keys, all 7 bytes into FCHR). Acceptance: the engine reproduces `tests/fixtures/job_oracle_vectors.json`.
3. **Wrap flags** — ~~locate in the map header~~ LOCATED 2026-07-11 (per-LAYER bytes +3/+4 of the 0x28-byte records @FieldClass+0xdc40, modulo-w/h in CheckMovePass c:114790); remaining: find them in the map-chunk layer records toolkit-side and bake into FFM (engine N6 prerequisite).
4. **Encounter tables** + floor-attr values 1/8/12/15 (engine N3).

## Workbench overhaul (2026-09-28: restructure, keep Tk)

Phases 1–4 (shell, Effect Player, Data Browser, Script Tools, Battle Sandbox incl. retail
encounters) done; ~~BSC ops in the whole-action executor~~ **done 2026-09-29** (`ffd/battle/bsc_exec.py`,
ARM kind `ai`; every op incl. `JOIN_PARTY`; all 640 retail monster scripts and 1 887 formations run);
next: monolith-tab splits (phase 5) — `docs/development/gui_overhaul.md`. RE leads the Data
Browser's byte maps surfaced: magic struct +0x46…+0x57 (body[37–53]) unnamed; item +0x58…+0x5b.

## Fresh gap analysis after the action / reaction / escape phase (2026-09-28)

The **normal FFD combat execution path is closed**: command or script action → setup → targeting
→ Cover / Reflect / Runic → primitive → commit → apply → Counter → nested continuation →
completion, plus Run/Escape, are ARM-verified and vector-covered (`battle_resolution.md`
§8.5–§8.10, `tests/fixtures/action_oracle_vectors.json`). What is left, reclassified from the
evidence rather than from the old task list:

### Story-playability blockers (needed for New Game → ending)

| item | state |
|---|---|
| *(none in battle)* — every retail encounter can now be specified end to end | — |
| ~~**Field-event long tail**~~ | **done** (ARM, 0.13.0: scheduler, boot 2 / 3, commons, timer, whole frames, producers); the page register (+0xe474) is still unnamed |
| **World-map behaviour**: ~~per-map wrap flags~~ (ARM, layer header bytes 6 / 7), vehicle / chocobo states as the encounter script reads them (`player_chara.state == 3`) | actor side (Astra) |

### Major gameplay fidelity

| item | state |
|---|---|
| ~~**Fusion**~~ (`CheckInvokeFusion`, ChrActionStart steps 500–502, the boot §7 table) | **done 2026-09-29** — ARM kind `fusion`, `battle_resolution.md` §8.12 |
| ~~**Songs / dances / battlefield parameters**~~ (`CalcBattleFieldParam`, the side tables BC+0x11c/+0x160, state bit21) | **done 2026-09-29** (ARM, `battle_resolution.md` §8.13). Old note: partly decoded (BSC side + CalcActivateParam); the per-song tables are open |
| **Job-command formulas still in bytecode-only form**: ~~Steal's `param[275]` source~~ (2026-09-29: item modifier 25, retail only the Debug Sword), Throw, Jump's off-field phase, Charge/Focus, Aim, Dragon arts — **2026-09-29: all retail commands now run end to end against the original (kind `retail`, `battle_resolution.md` §8.14)** | scripts readable (`battle_scripts.md` §8); the *engine-side* helpers (`CalcSteal`) are not ARM-verified |
| **Enemy AI selection** at the script level (weighted `ACTION_RANDOM`, conditions) — verified as a VM, not yet censused per monster | VM HIGH; behaviour census open |
| ~~**Auto-battle**~~ (BC+0x6e35, `SetAutoModeCommand`, the `form.bin` reset byte, BSC `F3`) | **done 2026-09-29** (§8.15; routine family `automode`) |

### Minor fidelity

* ~~`BattleScaduleWin` / `Lose` / `End` internals~~ — **done 2026-09-29** (§8.17, ARM kind `win`;
  Telepo too; `AddExp` / `LevelUp` ARM in `job_oracle`; the item window and `EndBattle` §8.18).
  Open: which story battles set "defeat allowed" (the StartBattle call sites' variables).
* Display timing: damage-number hold, death animation lengths, message timers (all specified as
  *frames* in §8.9.9 — an engine that ignores them is visibly different but mechanically right).
* Battle-speed default and the frame rate (the models count passes / frames).
* Screen-effect layer progression (`BtlBgExec`) that releases `IsBtlWait` bits 4/5.
* `+0x254` (Riposte writes 52), the unnamed status/state/act bits listed in §13.

### Preservation / compatibility

* Exact RNG (bionic `random()` seeded from the clock) — bit-exact replay is impossible and
  unnecessary; only draw *counts* and *order* matter.
* ~~Original `save.bin` (15 KB/slot) — entirely undecoded.~~ The slot record has been decoded and ARM-verified both ways (2026-09-30, `formats/saves.md`). A retail file round-trips byte-identically. The suspend record (slot 15, `SaveResumeData`) is decoded too. Still open: the rest of the system header and a retail save with items / event flags.
* Mobile-format assets shipped unused in the Android OBB and a native MFi v5 `trac` specification.
* Chain explosion (magic special 11), magic specials 5/12/13, `form.bin` AI-guest records:
  engine capabilities with **no retail user** (censused 2026-09-28) — implement only for modding.

### Tooling / modding (FFOracle's own SDK role)

* The comparison-tab stubs, non-48 character grids, parser fixtures (testing_strategy.md).
* A writable path for the decoded tables (bsc.dat assembler, form.bin writer) — the census tools
  already read everything an editor would need to write.
* `mc_id` 27 % tail, capk word B, floor-attr values 1/8/12/15.

### Recommended next Opus target

**Done 2026-09-28 (after 0.11.0):** opcode 0x25 is specified and ARM-verified
(`formats/effects.md`, `development/contract_opcode_0x25.md`, `ffd/effects/`, two vector files) —
FFSeraph can move the real opening past frame 659. ~~Fusion~~ (done 2026-09-29, with the whole
BSC op set in the action layer), ~~songs~~ (done 2026-09-29, §8.13), ~~Steal/Mug residue~~ (param[275] traced; retail commands
diffed end to end, §8.14), ~~Auto-battle~~ (§8.15). Fresh gap analysis (2026-09-29):
~~chain explosion~~ (§8.9.8, soft-lock), ~~the presentation-gated waits `BtlBgExec` releases~~
(§8.16 — shakes consume RNG), ~~BattleScaduleWin / Lose / End / Telepo~~ (§8.17), ~~the item
window and EndBattle~~ (§8.18). **The battle core is closed as a contract**:
`development/contract_ffseraph_battle_core.md` is the FFSeraph implementation hand-off (with the
fresh battle gap analysis, §F). The Battle Sandbox plays a retail encounter to the return
boundary on the verified models. **Done 2026-09-29:** the battle start (`InitBtl`, §8.19) and
the field side of the hand-over (op 0x50 / LoadFormation / GetReferenceBattle /
ModeBattlePause, §8.20; `development/contract_battle_handover.md`). **Done 2026-09-30:** the event
scheduler, triggers, boot conditions, commons, timer, references 4 / 6 / 0x11 and map load / reload
(`init_reload`), retail whole-event validation — handed off as `development/contract_ffseraph_event_vm.md`
(save note: `development/contract_ffseraph_saves.md`). Actor / map ops are Astra's; FFOracle takes one
on a precise blocker. *Earlier candidate list (now done):* candidates: the event VM's remaining references — `GetReferenceEvent` (2 536 retail
reads, mostly event positions), `GetReferenceChara`, `GetReferenceMap` (they read the live event
table / chara structs and the map-wrap moves: coordinate with Astra's field work first; party /
item / etc / map position are ARM since 2026-09-30), field mode 0x10003 `init_reload` (what the map reload keeps
and resets — shares code with Astra's Map 0 → Map 101 corridor, so coordinate first), the
NAME-level rows of `formats/field_constant.md` (the file is mapped; the reserved indices, common
events, hazards and map ranges are read, the UI / animation tables only named), BattleScene states 1 / 5, or the
presentation-side gaps of the hand-off §F.

*Previous note (kept for history):* **Superseded 2026-09-28 (0.11.0 release, after FFSeraph's pre-reset handoff):** the only precisely
identified RE unknown that blocks FFSeraph's *real* opening is event opcode **0x25** (image effect
7/72, frame 659, event 3 block 3 payload +922): its per-tick evaluation (type-3 properties, anchor
transforms, layer state) and its lifetime (allocation / ownership / `MoveEffect` order /
`GetEffectState` / wait15 completion / `RemoveEffect`, and the tick on which the script resumes).
That is the next target; the effect *assets* are already identified (effect 7/72, animation 7/3,
atlas 3/38/0) and are not to be re-derived. After it, the list below applies unchanged.

*Previous recommendation (kept for history):* **Fusion + the remaining in-action job mechanics** (Fusion, songs/battlefield tables, Steal's
modifier source, Throw, Jump's off-field phase). Leverage: they are the only gameplay paths left
*inside* the machinery that is now fully instrumented — the whole-action oracle can drive them
with a scenario kind each, so the marginal cost per mechanic is small, and Fusion is currently a
hard `NotImplementedError` in the model (the one place where FFOracle cannot answer a question an
engine will ask). Second choice, if the engines need field work first: **the field-event long
tail + world-map wrap/vehicle states**, which is what remains between here and a scripted
New Game → ending run.

## FFOracle-own (asset-toolkit layer)

5. **Wire the 5 comparison stubs** (Magic, Sprite, Animation, Map, Text) — the framework + per-side source pickers already exist.
6. **Generalize non-48 character grids** (Sol 32×48, 16×16 NPCs) through the sprite_grid override path; Animation-tab eyeball pass on Windows (open per HANDOFF).
7. **Test scaffolding** — see testing_strategy.md; start with parser fixtures (README already names this as highest-value).
8. **MonsterTab/CrossRef honesty fix** — stop displaying fabricated zeros (contradictions #5); wire exp/gil which are already decoded.
9. **Docstring refresh sweep** — ffsmith_bake header, mc_overrides, README tab count/§12 (contradictions #1–#3, #7).
10. **Native MFi `trac` decoder**. MIDI export is available through [MLD Player](../formats/audio.md#export-mld-and-midi).
11. **Mobile collision source** hunt (capk equivalent) — enables Mobile map collision rendering.

## Hygiene

12. Move `ffd_toolkit_BACKUP.py` to `attic/`; review root-level sidecar copies before archiving them (contradictions #8, #11).
13. ~~Promote `[Unreleased]` CHANGELOG entries with the next release~~ done with 0.11.0 (2026-09-28); keep doing it with matching changelog and documentation updates.
