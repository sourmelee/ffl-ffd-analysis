# FFOracle Testing Strategy

*Audit 2026-06-10; updated 2026-09-21, 2026-09-22 (`test_commands.py`: command menu / Memorandom / Recollect, vectors `tests/fixtures/command_oracle_vectors.json`; `test_shops.py`: money / bag / shops, vectors `tests/fixtures/shop_oracle_vectors.json`, retail census tier needs `FFD_OBB`). Automated tests now exist for the decoded battle/progression systems (`python -m unittest discover -s tests` from Python/: `test_bsc.py`, `test_job_progression.py`, `test_battle.py`, `test_commands.py`, `test_shops.py`), each with synthetic / vector / retail / oracle tiers. The **ARM oracle** (`tools/arm_harness.py`, `docs/development/arm_oracle.md`) is the standard verification step for any isolatable FFD routine. Everything else is still eyeball-verified. 0.10.0 adds `tests/test_battle.py` `TestDeathLifecycle` / `TestAutoActions` (hand-worked) and `tools/mutation_check.py` (mutants of a model module replayed against an ARM-generated corpus; survivors are either proven equivalent or drive new boundary-value generators). 2026-09-28 adds the **whole-action tier**: `tests/fixtures/action_oracle_vectors.json` (synthetic battles run frame by frame through the original `BattleScadule` / `CheckEscape`), replayed by `TestActionVectors`, plus a live differential across all 11 scenario kinds in `TestArmOracle`; `tools/mutation_check.py corpus --action-kinds …` builds corpora from those runs. **0.11.0:** the whole-action oracle runs with the harness **null guard** (a NULL dereference in the original no longer passes silently) and `TestOriginalNullDeref` covers the model side; 174 tests. The device-side runner kills a shell after ~3 minutes, so on a slow machine run the suite per test id (every test finishes well inside that; the slowest, `TestArmOracle.test_differential_all_routines`, takes 20–40 s). **2026-09-28 (effects):** `tests/test_effects.py` — synthetic, vector (`effect_lifecycle_vectors.json`, `effect_keyframe_vectors.json`), live-oracle and retail tiers (the opening's 6-frame trace).*

## The testing pyramid

```
original ARM routine  (libjniproxy.so, the user's own copy)
        ↓  tools/*_oracle.py  — level 1: one routine        level 2: whole actions / frames
Python executable specification  (ffd/battle/*.py, ffd/bsc/*, ffd/jobs/*)
        ↓  export-vectors (fixed seed, .so hash, schema id)
portable synthetic vectors  (tests/fixtures/*.json — the cross-engine contract,
        ↓                     docs/development/conformance_vectors.md)
FFSmith / FFSeraph native implementation
        ↓
retail-data corpora + story regression  (corpus-attack, corpus-status, battle_census)
```

Each level is allowed to depend only on the level above it: a model change that the vectors do not notice is a hole in a *generator*, which mutation testing is there to find.

## What implicitly tests FFOracle today

- FFSmith's byte-identical render gate (any compositor/parser drift breaks the engine diff).
- `dict_to_obb` byte-identical repack (a standing self-check for the OBB decoder).
- ComparisonTab cross-platform record diffs (catches parser regressions when a human looks).
- `seed_mc_overrides_from_engine.py` dry-run mode (engine-parser sanity over 1,679 maps).

## Recommended build-out (ordered)

1. **Parser fixtures** (README's own suggestion): commit a handful of *small, non-copyrighted* known chunks — synthetic or truncated-with-permission samples are the clean-room-safe route; where that's impossible, fixture = (hash of input slice taken from the user's local OBB path, expected parsed dict). A `pytest` run that skips cleanly when local game files are absent and verifies fully when present matches the project's no-assets rule.
2. **Bake round-trip** (after refactoring candidate #1): bake a 2-map bundle from local data → re-parse with the Python readers → assert tables/records/pixel hashes. This single test guards the entire engine contract.
3. **Endian/TOC invariants**: boot_data TOC walk, namedesc record-count assertions per section (counts are stable facts: 640 items, 33 jobs, 645 monsters, 512 magic, 113 passive, 50 command, 21 chars).
4. **Sidecar JSON schema checks**: load each data/*.json, validate shape, ensure no `user_confirmed` entry would be overwritten by the seeders' dry-run.
5. **GUI smoke**: headless `import ffd` + construct each parser on empty bytes (must not raise unhandled); full Tk smoke stays manual (Jack/Windows — tkinter can't run in the sandbox).

## Environment notes (from hard experience — see memory `feedback_file_tool_quirks`)

Shell-side file reads can be stale after editor writes (verify with `wc -l`/import); clear `__pycache__` and `touch` sources before re-importing; run long bakes in bounded chunks (`--limit`, `--only-chapters`, `--resume` already exist for this reason).
