# Working Assumptions

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10. Things the codebase treats as true without proof, or chooses deliberately. If one of these breaks, the listed dependents break with it.*

## Format assumptions

**2026-11-21, heuristic — character palette roles:** equal palette indices on
different Mobile sheets are a suggestion for donor transfer, not proof that the
colors describe the same material. Android donor colors have no assumed Mobile
index identity. Character Lab keeps mappings editable; stored native palettes
remain distinct from inferred recolors (`../development/character_lab.md`).

1. **Tile size from sheet width** (≥512 px ⇒ 32 else 16) — heuristic in renderer/compositor/baker. Holds on all observed sheets. Dependents: every map render, FFM tile math.
2. **High byte of tile words is only 0/1** — observed-data claim, not engine-proved for all 1,679 maps. Dependent: slot dispatch.
3. **`msg{N}` bank = map group `g{N}`** — convention extracted from engine reading; FFSmith hardcodes `bankOf()` accordingly; the `msgBank` script variable could override it (stored, ignored).
4. **boot_data namedesc records are BE-on-both inside bodies** — verified for items/jobs/monsters/chara_set; *assumed* for magic/passive/command bodies (their fields are mostly unread anyway).
5. **`proper_obb/` ≡ in-OBB bytes** — the toolkit treats Colmines92-extracted folders as equivalent to decoding the OBB. Verified historically; new OBB versions would need re-checking (`tools/boot_data_analyze.py` exists for that).
6. **Layer 0 is the collision layer** — pass grid built from layer-0 tiles only; verified visually on town maps, not proved for all maps.
7. **Common-event pack byte-identical across all 15 groups** — verified once at 0.7.25 bake; baked as a single file on that basis.

## Engine-behavior assumptions (FFSmith)

8. **60 Hz frame-locked logic** matches the original's feel — unverified (no golden trace).
9. **Walk speed 2 px/tick @32 px tiles**, anim `speed×8` ticks/frame, damage floor HP/16, ATB threshold 256, EXP-to-all-survivors, rate 100% — all flagged approximations (Engine ffsmith_status.md has the full list).
10. **Appear-condition re-evaluation on flag writes** (dirty-flag rescan) reproduces `UpdateEventAppear` semantics.
11. **Auto-event loop guards** (≤4/event, ≤32/visit) — invented safety rails; the original presumably relies on script discipline + flags.

## Process assumptions

12. **Manual annotation beats heuristics** — sidecar JSONs with `user_confirmed` outrank any parser output; seeding tools must never overwrite confirmed entries (`seed_mc_overrides_from_engine.py` priority rules).
13. **FFOracle output = ground truth for the engine** — engine loaders are validated against Python bytes/pixels, not against the original game (original-game validation is a separate, mostly undone axis — see testing strategy).
14. **Ghidra structure is trustworthy, Ghidra types are not** — trust control flow, verify arithmetic behaviorally (roadmap Part 6).
15. **Pixel art: integer nearest-neighbor only** — hard rule.
16. **Oracle stubs are neutral** (2026-09-21) — `tools/job_oracle.py` runs one routine at a time and replaces its callees (`IsMagicLearn` = "member bit set", `SetJobStatus`/`InitMemberAbilitySlot`/`SetMemberEquipStatus` = recorded no-ops). The routine's own arithmetic and control flow are therefore proven; the composition with the real callees is reasoned from the decompile (and `IsMagicLearn`'s linked-spell rule comes from FFSeraph). Dependents: `job_progression.md` "ARM" labels.
17. **Static event census ≈ reachable grants** (2026-09-21) — JP / job-unlock counts in `events.md` and `job_progression.md` §9 count unique (map, event, script) sites; branches, repeats and mutually exclusive scenes are not simulated.
18. **Battle-oracle stubs are neutral** (2026-09-21) — `tools/battle_oracle.py` runs the resolution routines with their *pure* callees native (MATH_*, Rand, element/race/revision/range/equip-flag/character-param helpers, the damage routines themselves when nested) and stubs everything that touches animation, the command queue, ATB, death/revival (`ClearCommand`, `ClsChrGuard`, `InitATBWait`, `DeadBtlCharacter`, `SetStartAction`, `MtxAnmCtrl::*` …). The models reproduce the *call sequence* into those stubs, so their position is proven; their internals are out of scope. `MenuClass::IsBothHand` is modelled as an input (`Battle.both_hand`). Dependents: every "ARM" label in `battle_resolution.md`.
19. **Synthetic state spaces cover the retail one** (2026-09-21) — the differential fuzz draws flag words bit-by-bit and values beyond retail ranges (negative EVA, 255 stats, random magic records); retail data is then only used for corroboration, not for the equivalence proof.
20. **Whole-action oracle stubs are presentation-only** (2026-09-28) — `tools/action_oracle.py` runs `BattleScadule` (and, in the escape scenarios, `CheckEscape` / `IsBtlWait`) with **every gameplay routine native** (the action step machines, targeting, Cover, Reflect, hit/damage/status, commit, apply, death, the scheduler pass, the counter pass, the BSC frame VM) and stubs only animation, effects, palettes, sound, messages and sprite movement. Two of those stubs are *inputs* the model must be given, because the original branches on them: `MovePos` ("a movement started", `Battle.move_results`) and the UI button bytes (`Battle.escape_held`). Everything else the model reproduces as an ordered call trace. Dependent: every "ARM" label in `battle_resolution.md` §8.9/§8.10.
21. **Frames are not seconds** (2026-09-28) — the escape hold time, the wait flags and every animation length are counted in `BattleMain` frames. The model counts the same frames, but the original's frame rate is still unpinned (unresolved question #15), so an engine reproducing *frames* reproduces the original's behaviour; an engine reproducing *seconds* needs that constant.
