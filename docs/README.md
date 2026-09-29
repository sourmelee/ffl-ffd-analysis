# FFOracle docs index

*Living documentation from the 2026-06-10 repository audit. Engine counterpart: `../../Engine/docs/`.*

- **Start here:** `architecture/repository_relationships.md` — what FFOracle, FFSmith and FFSeraph are each authoritative for; then `architecture/toolkit_status.md` (filename kept for link compatibility) — FFOracle capability report (extraction/parsing coverage, confidence).
- `architecture/asset_pipeline.md` — **authoritative baked-bundle format spec** (FFM4, FTEX, all data/*.bin, FSAV/SST).
- `architecture/repository_relationships.md` — the three projects, authority rules, information flow, inputs, sidecars, outputs, doc map.
- `formats/` — per-format specs with confidence ratings: maps, tilesets, sprites, animations, events, text, audio, saves, battles, **battle_scripts** (`bsc.dat` VM), ai, jobs, **job_progression** (AP → job level → abilities → slots → commands; implementation spec), **battle_resolution** (targeting, hit, damage, status, apply, the scheduler, KO / result, **the action layer with Counter / Cover / Reflect**, **Escape**, command menu / Memorandom / Recollect; implementation spec), items, **shops** (op 0x4f shops, buy/sell rules, money, bag; implementation spec), effects.
- `reverse_engineering/` — discoveries log (incl. negative results), unresolved_questions, assumptions, confidence_matrix, contradictions.
- `development/` — roadmap (incl. the current gap analysis), technical_debt, refactoring_candidates, testing_strategy, **arm_oracle** (how to run original routines under Unicorn, level 1 and level 2), **conformance_vectors** (the cross-engine acceptance contract and its schemas), **migration_notes** (PORT / KEEP / REIMPLEMENT / DISCARD classifications for the engines), **gui_overhaul** (the workbench restructure plan and its phases), **contract_ffseraph_battle_core** (the FFSeraph battle-core implementation hand-off: lifecycle order, source-of-truth map, classification, implementation order, conformance map, gap analysis), **contract_battle_handover** (the field side around a battle: op 0x50, LoadFormation, ModeBattlePause, GetReferenceBattle), **contract_opcode_0x25**.

Maintenance: keep these in sync with code changes (same spirit as the CHANGELOG rules in `../../CLAUDE.md`); every claim should carry a confidence label and, where possible, a source citation (file/function/decompilation line).
