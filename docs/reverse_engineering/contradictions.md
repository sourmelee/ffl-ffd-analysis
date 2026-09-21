# Toolkit Contradiction & Drift Report

*Audit 2026-06-10. Problem → evidence → resolution. Engine-side report: `Engine/docs/development/contradiction_report.md`.*

## ~~1. `ffsmith_bake.py` module docstring documents FFM1; the code writes FFM4~~ RESOLVED 2026-07-11
**Evidence:** docstring lines 8–12 ("FFM1, format below") vs `FFMAP_MAGIC = b"FFM4"` (line 43) and the FFM4 spawn/rect/appear writers.
**Resolution:** Done with the FFM6 bump (toolkit 0.9.0): the docstring documents FFM6 and points to `docs/architecture/asset_pipeline.md` as the authoritative spec.

## 2. README says "18 tabs"; `FFDApp.TAB_ORDER` has 20
**Evidence:** README "The notebook displays 18 tabs"; `gui_core/app.py:48` lists 20 (the README's tab list omits **Android Export** and **Comparison**, both of which have full implementations and their own CLI).
**Resolution:** Update the README count and add the two missing tab descriptions.

## 3. README Monsters-tab text still teaches the §12 story
**Evidence:** README: "Mobile uses big-endian boot_data section 12 (with section 16 as fallback)". `monsters/parser.py` docstring: §8 is correct; §12 is the tileset preload table; the §12 claim is explicitly called out as the old error. The tab itself calls `parse_enemies_mobile`, which now wraps the corrected §8 parser — so only the README prose is wrong.
**Resolution:** Fix the README sentence.

## 4. HANDOFF_NEXT_CHAT.md stale counts
**Evidence:** "8 unwired AssetKinds in the comparison framework" — registry has 4 wired + **5** stubs (Character/Monster/Job were wired after the note was drafted). Also lists "custom Mobile palettes" as open — shipped (custom_palettes.json, v4 of the converter, per memory + README).
**Resolution:** Refresh HANDOFF when next edited; meanwhile `docs/architecture/toolkit_status.md` is the accurate count.

## 5. `parse_enemies_mobile` legacy aliases fabricate zeros
**Evidence:** `monsters/parser.py:158` fills attack/defense/magic/gil/exp/… with 0 "legacy aliases used by existing tabs". MonsterTab and CrossRef display these as if real.
**Resolution:** Either render "?" for unmapped fields or decode the real offsets (exp/gil ARE known — body[6]/[10] — yet the alias sets them to 0 while `decode_monster_body` is available; wire them).

## 6. Baked stats provenance is weaker than it looks
**Evidence (original):** FITM atk/def regex-scraped from English descriptions; FMON atk/def/level from partially-mapped `stat_b`/`stat_c`/`field14`; FSPL was a hardcoded 11-spell list (`CAST`). All inside `_bake_menu_data`, all commented, none visible from the bundle itself.
**Resolution:** **Largely resolved 2026-06-13** — FITM atk/def now decoded from body[32] (`LoadItemData`); FSPL now the real 251-spell table decoded from the magic body (`LoadMagicData`/`CalcMagicDmg`); FJOB adds real per-job HP%/MP%. Monster stats were decoded earlier (FMN2). Remaining weak spot: consumable use-effect *magnitudes* still come from description text. Longer-term: surface provenance in manifest.json.

## 7. `docs`-vs-code drift inside `mc_overrides.py`
**Evidence:** module docstring: "Until that header field is decoded, we let the user annotate…" — the header field **was** decoded (engine parser, 73%); the override system's role shifted from "stopgap" to "correction layer", and the file also grew custom-palettes + tileset-builds storage its docstring doesn't mention.
**Resolution:** Refresh docstring; content reality is captured in formats/tilesets.md.

## 8. Workspace-root sidecar litter
**Evidence:** `../mc_overrides.json` (+ `.bak`), `../cpk_to_mc.json`, `../cpk_to_mc - Copy.json`, `../cpk_to_mc_v2_backup.json` at the workspace root; the code reads only `Python/data/` (`FFData._data_dir`). Root copies differ in size from the live ones (e.g. root mc_overrides 399 KB vs data/ version).
**Resolution:** Confirm the root copies are pre-migration artifacts, archive or delete. **Do this with Jack** — they may be intentional backups. Also `scratch_tileset_*` smoke dirs at root are session leftovers.

## 9. "Unit-tested headlessly" (0.7.22) vs no tests in repo
**Evidence:** CHANGELOG claims sprite_grid helpers are unit-tested; no test files exist anywhere (`find -name 'test*'` empty). README's limitations section honestly says "No automated tests yet."
**Resolution:** The tests were session-time verifications. Either commit them or rephrase future changelog entries ("verified headlessly" not "unit-tested").

## 10. Commit-message version typo
**Evidence:** commit `065bfc4` "Version 0.2.23 - FFSmith audio support" — should be 0.7.23. Harmless; recorded so future archaeology isn't confused.

## 11. Dead/duplicate code candidates
- `ffd_toolkit_BACKUP.py` (9,715 lines) — the pre-split mega-module, kept at repo root; confusing for newcomers, shadows nothing but doubles grep hits. Move under `attic/` or delete (it's in git history).
- `parse_enemy_names_android` marked DEPRECATED but still exported.
- `ffd_obb_extractor.py` — intentional back-compat alias (keep, it's documented).
- `events/strings.py` `extract_sjis_strings` — utility, only ad-hoc usage.
**Resolution:** sweep during the next MINOR release.

## 12. `Engine/docs/BTLACT_MAP.md` swaps current/max HP and MP, mislabels +0x10/+0x14 (found 2026-09-21)
**Evidence:** `+0x10` is the character/monster id (`SetBtlEnemyParam` writes the monster id; `BSC_SearchCharacter` matches ids there) and `+0x14` the side (0 player, 1 enemy), not "party slot" / "attack type". For HP/MP: the map says `+0x2c` current HP / `+0x30` max HP / `+0x34` current MP. The engine disagrees everywhere it matters: `SetBtlEnemyParam` (c:88427) writes max HP to `+0x2c` and current HP to `+0x30`; `BSC_GetParamValue` key 7 is `+0x2c − +0x30` ("HP lost") and key 9 is `+0x30·100 / +0x2c` (HP %, ARM-verified by FFSeraph); `BSC_SetParamValue` key 5 flags near-death when the new `+0x30` ≤ `+0x2c`/8. So `+0x2c` = **max HP**, `+0x30` = **current HP**, `+0x34` = **max MP**, `+0x38` = **current MP**.
**Resolution:** corrected in `BTLACT_MAP.md` (2026-09-21). FFSmith does not use these offsets directly (it bakes its own stats), so no code change was needed.

## 13. `formats/ai.md` "nothing decoded" + `ai_type` hypothesis (found 2026-09-21)
**Evidence:** AI is bank-0 `bsc.dat` bytecode keyed by monster id; no body byte selects it.
**Resolution:** `ai.md` rewritten; hypothesis moved to the discoveries log's negative results.

## 14. Two decompile exports with different line numbers
**Evidence:** Toolkit docs cite `libjniproxy.so_new.c` (`c:N`); FFSeraph's ledger cites `Decomp/Functions/libjniproxy_c.c`. Same binary (Ghidra addresses VA + 0x100000 in both), different line numbering and occasionally different decompiler output (e.g. `BattleScriptExec` is ~1,800 lines in `libjniproxy_c.c` and ~29,500 in `so_new.c`).
**Resolution:** not a bug — `battle_scripts.md` cites both (`c:` / `fx:`) plus ELF VAs, which are unambiguous. Prefer VAs + function names in new docs.

## 15. chara_set "stat" bytes are flat HP/MP/STR/SPD/VIT/INT/MND bonuses, not STR..MND (found 2026-09-21)
**Evidence:** `ReadStartData` (fx:135140) stores the seven bytes as u16 at member `+0x40..+0x4c`; `SetJobStatus` (fx:135918–135990, ARM-run) adds `(+0x3c + +0x40)·256` to HP, `(+0x3e + +0x42)·256` to MP and `+0x44..+0x4c` ·256 to STR/SPD/VIT/INT/MND. Sol's bytes are 20, 5, 3, 3, 2, 0, 0 (+20 HP, +5 MP…). `ffd/characters/parser.py` labels bytes 0–4 `str/spd/vit/int/mnd`, `jobs.md` called them "initial/display only", and `ffsmith_bake.py` bakes those shifted keys into `chars.bin` (FCHR).
**Resolution:** docs corrected (`jobs.md`, `job_progression.md` §8.1). **Code fix pending** (bake-format change → needs an engine rebuild): rename the parser keys to `hp_bonus, mp_bonus, str..mnd` over all 7 bytes and carry all 7 in FCHR; FFSmith's `memberStat` should add them. Recorded as a Codex-sized task in `development/roadmap.md`.

## 16. Legacy job-body keys `stat_a` / `equip_flags` / `move_type` (found 2026-09-21)
**Evidence:** `LoadJobData` stores b5–8 at `+0x18` (equip-type mask read by `SetMemberEquipStatus`/`IsEquip`), b124 at `+0x90` (job-menu sort key in `CreateJobList`), b125 at `+0x91` (flags; bit0 gates AddAp).
**Resolution:** `decode_job_body` gained the correct keys; the old ones stay as deprecated aliases for ComparisonTab continuity (remove at the next MINOR).

## 17. `ffd/jobs/derive.py` / FFSmith `memberStat` omit two stat terms (found 2026-09-21)
**Evidence:** `SetJobStatus` adds the chara_set flat bonuses (#15) and `+job_level %` of the job-scaled base for the current AP-enabled job (ARM-verified). `derive.py` documents itself as the zero-bonus, zero-job-level case.
**Resolution:** not a bug in the toolkit (documented scope); `progression.job_status_values` is the exact form. Engine work item (N2).
