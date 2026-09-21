# Toolkit Roadmap (post-audit, 2026-06-10)

*Toolkit work is demand-driven by FFSmith milestones (Engine/docs/development/roadmap.md) plus its own format-completeness goals. Versioning: PATCH freely, ask before 0.8.0+.*

## Engine-driven (near-term)

1. **ScriptEncount decode → bake** formation linkage (pairs with engine N1). Likely new: Android formation table parser + `data/encounters.bin`.
1b. ~~NPC movement block~~ **DONE 2026-07-11** (0.9.0: event header +0x35..+0x3b parsed, FFM6 bake, field_constant.bin; pairs with engine N4).
2. **Body decodes for battle fidelity** (engine N2): magic body 54 B, monster body field map (replace stat_b/stat_c guesses), ~~job tail~~ (**DONE 2026-09-21**, 0.9.3 — plus ability/command bodies and the whole progression chain), item use-effects. Each lands as parser fields + comparison-tab columns + re-bake.
2c. **Battle resolution in the engines** (engine N2/N8, Codex-sized): port `ffd/battle/physical.py`, `magic.py`, `status.py` literally; bake the item/magic/monster fields of `formats/battle_resolution.md` §3 (item `use_magic`, magic formula/power/factor/mode/effect kind/flags/status fields, monster combat block incl. hand items); acceptance = `tests/fixtures/battle_oracle_vectors.json` replays exactly. Removes the description-text item heuristics. Also the command menu / Memorandom / Memory pool (`ffd/battle/commands.py`, `battle_resolution.md` §10; acceptance = `tests/fixtures/command_oracle_vectors.json` via `replay_game`); bake Memory item points (`decode_item_body.memory_points`) and the boot §10 Spellblade links.
2d. **Shops in the engines** (Codex-sized): bake the op-0x4f shop list from local data (`ffd.shops.parser.iter_shops`; never commit the output) or run op 0x4f from the script VM; port `ffd/shops/model.py` (money per side, bag stacks, buy/sell rules); acceptance = `tests/fixtures/shop_oracle_vectors.json`.
2b. **Job progression bake** (engine N7/N2, Codex-sized): bake the job learn tables, ability defs (cost/category/priority/command/rank/flags130/modifiers) and command category masks into the bundle (new `data/progression.bin` or extended FJOB) per `formats/job_progression.md` §1; fix contradictions #15 (chara_set bonus keys, all 7 bytes into FCHR). Acceptance: the engine reproduces `tests/fixtures/job_oracle_vectors.json`.
3. **Wrap flags** — ~~locate in the map header~~ LOCATED 2026-07-11 (per-LAYER bytes +3/+4 of the 0x28-byte records @FieldClass+0xdc40, modulo-w/h in CheckMovePass c:114790); remaining: find them in the map-chunk layer records toolkit-side and bake into FFM (engine N6 prerequisite).
4. **Encounter tables** + floor-attr values 1/8/12/15 (engine N3).

## Toolkit-own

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
