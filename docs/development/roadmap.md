# FFOracle Roadmap (post-audit, 2026-06-10)

*FFOracle work is driven by what the engines (FFSmith, FFSeraph) need specified plus its own format-completeness goals (Engine/docs/development/roadmap.md). Versioning: PATCH freely, ask before 0.8.0+.*

## Engine-driven (near-term)

1. **ScriptEncount decode → bake** formation linkage (pairs with engine N1). Likely new: Android formation table parser + `data/encounters.bin`.
1b. ~~NPC movement block~~ **DONE 2026-07-11** (0.9.0: event header +0x35..+0x3b parsed, FFM6 bake, field_constant.bin; pairs with engine N4).
2. **Body decodes for battle fidelity** (engine N2): magic body 54 B, monster body field map (replace stat_b/stat_c guesses), ~~job tail~~ (**DONE 2026-09-21**, 0.9.3 — plus ability/command bodies and the whole progression chain), item use-effects. Each lands as parser fields + comparison-tab columns + re-bake.
2c. **Battle resolution in the engines** (engine N2/N8, Codex-sized): port `ffd/battle/physical.py`, `magic.py`, `status.py` literally; bake the item/magic/monster fields of `formats/battle_resolution.md` §3 (item `use_magic`, magic formula/power/factor/mode/effect kind/flags/status fields, monster combat block incl. hand items); acceptance = `tests/fixtures/battle_oracle_vectors.json` replays exactly. Removes the description-text item heuristics. Also the command menu / Memorandom / Memory pool (`ffd/battle/commands.py`, `battle_resolution.md` §10; acceptance = `tests/fixtures/command_oracle_vectors.json` via `replay_game`); bake Memory item points (`decode_item_body.memory_points`) and the boot §10 Spellblade links.
2e. **Battle lifecycle in the engines** (0.10.0, Codex-sized): port `ffd/battle/death.py` (commit / apply / DeadBtlCharacter with death-hook deferral / ReturnBtlCharacter / CheckBattleEnd / END_ACTION), `ffd/battle/auto.py` (CheckPlayerAutoCommand, CheckEnemyAutoAction, SetCommand, SetAtkTargetBuf target modes, CreateTargetIDList cursor order) and the frame driver in `scheduler.py` (BattleScadule, CheckActionWait sequence numbers, StartBattleScript, SetStartAction) per `formats/battle_resolution.md` §5 and §8.6–§8.8; replace "HP ≤ 0 = dead" and fixed-target auto actions; acceptance = the `dead` … `schedauto` records of `tests/fixtures/battle_oracle_vectors.json`.
2d. **Shops in the engines** (Codex-sized): bake the op-0x4f shop list from local data (`ffd.shops.parser.iter_shops`; never commit the output) or run op 0x4f from the script VM; port `ffd/shops/model.py` (money per side, bag stacks, buy/sell rules); acceptance = `tests/fixtures/shop_oracle_vectors.json`.
2b. **Job progression bake** (engine N7/N2, Codex-sized): bake the job learn tables, ability defs (cost/category/priority/command/rank/flags130/modifiers) and command category masks into the bundle (new `data/progression.bin` or extended FJOB) per `formats/job_progression.md` §1; fix contradictions #15 (chara_set bonus keys, all 7 bytes into FCHR). Acceptance: the engine reproduces `tests/fixtures/job_oracle_vectors.json`.
3. **Wrap flags** — ~~locate in the map header~~ LOCATED 2026-07-11 (per-LAYER bytes +3/+4 of the 0x28-byte records @FieldClass+0xdc40, modulo-w/h in CheckMovePass c:114790); remaining: find them in the map-chunk layer records toolkit-side and bake into FFM (engine N6 prerequisite).
4. **Encounter tables** + floor-attr values 1/8/12/15 (engine N3).

## Battle gap analysis after 0.10.0 (2026-09-22)

The core lifecycle (scheduler, statuses, scripts, resolution, KO / revival, automatic actions, result) is ARM-specified. What is left in combat, by impact:

| item | class | state |
|---|---|---|
| **Action execution layer** — ChrActionStart / ChrActionAttack / ChrActionMagic / ChrActionMagicUse / item use / EneActionStart step machines (which routine runs in which step, multi-hit and multi-pass order, when the damage phase is requested) | **major fidelity** (every turn goes through it; engines currently improvise the order) | MEDIUM: decompile-read; every routine they call is ARM-verified |
| **Reactions** — CheckCounter (party counter %, enemy counter hooks), CheckProtect (cover), CheckRefrec (reflect) | **major fidelity** (285 monster counter hooks; bosses) | MEDIUM: decompile-read, one ARM probe |
| **Escape** — the Flee command (bank-1 script 830), escape chance, `no_escape` formations, BattleScaduleEscape | **major fidelity** (blocks nothing — every battle can be won — but changes play) | not decoded |
| Job mechanics outside the ATTACK op — CalcBattleFieldParam (songs / dances), Fusion (CheckInvokeFusion), CalcSteal, Throw, Jump's off-field phase | major fidelity for those jobs | partly decoded (BSC side), formulas open |
| Battle start roll (preemptive / sneak / back attack) and back-attack formation flip | minor fidelity | decompile-read (InitBtlStatus) |
| Result screens — BattleScaduleWin / Lose / Escape internals beyond rewards, return mode names, which story battles set "defeat allowed" | minor fidelity | rewards HIGH; the rest decompile |
| Display timing (numbers on screen, death animations, message timer) | minor fidelity | UI; the state effects are ARM-verified |
| Battle-speed default / frame rate | minor fidelity | open |
| Exact RNG (bionic `random()` seeded from the clock), status bit15 / timed 14–15 names, result bit31, form.bin AI guests (unused in retail) | preservation only | open / engine-only |

**Next target (recommended): the action execution layer together with the reactions** — ChrActionStart … EneActionStart, CheckCounter, CheckProtect, CheckRefrec, with an oracle that runs whole action step machines (animation calls stubbed as in `schedauto`). It is the last piece every battle turn passes through that is not machine-verified, and counters/cover change boss fights. Escape comes right after (small, self-contained). Nothing in the list blocks story playability once an engine implements §8.5–§8.8.

## FFOracle-own (asset-toolkit layer)

5. **Wire the 5 comparison stubs** (Magic, Sprite, Animation, Map, Text) — the framework + per-side source pickers already exist.
6. **Generalize non-48 character grids** (Sol 32×48, 16×16 NPCs) through the sprite_grid override path; Animation-tab eyeball pass on Windows (open per HANDOFF).
7. **Test scaffolding** — see testing_strategy.md; start with parser fixtures (README already names this as highest-value).
8. **MonsterTab/CrossRef honesty fix** — stop displaying fabricated zeros (contradictions #5); wire exp/gil which are already decoded.
9. **Docstring refresh sweep** — ffsmith_bake header, mc_overrides, README tab count/§12 (contradictions #1–#3, #7).
10. **MFi trac decode → MIDI** (deferred; nice-to-have for preservation).
11. **Mobile collision source** hunt (capk equivalent) — enables Mobile map collision rendering.

## Hygiene

12. Move `ffd_toolkit_BACKUP.py` to `attic/`; clean root-level sidecar litter with Jack (contradictions #8, #11).
13. Promote `[Unreleased]` CHANGELOG entries with the next release per the maintenance rules in `../CLAUDE.md`.
