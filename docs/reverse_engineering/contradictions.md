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

## 18. BTLACT stat-slot names (`Engine/docs/BTLACT_MAP.md`) — the "hit roll reads MDEF" warning (found 2026-09-21)
**Evidence:** the map labelled `+0x40` SPD-class, `+0x44` VIT-class, `+0x48` INT-class, `+0x54` attack count, `+0x5c` magic defence, `+0x60` evade, `+0x68` MND-class, `+0x140` hit-count, crit = state `0x4000000`. ARM-run write chain (item/monster loaders, SetBtlEnemyParam, SetMemberStatus, SetMemberEquipStatus) and ARM-run readers (IsPhysicAttackHit reads `+0x5c`, CalcMagicDmg `(255 − +0x60)`, IsMagicHit `+0x64`, GetCharacterParam k3/k4/k6/k7 = `+0x44/+0x48/+0x68/+0x40`) give **+0x40 VIT, +0x44 INT, +0x48 MND, +0x54 hit %, +0x5c EVA, +0x60 MDEF, +0x64 MEVA, +0x68 SPD, +0x140 attack factor**; crit = act bit10 (×1.5) + state bit13 (sure hit).
**Resolution:** `BTLACT_MAP.md` rewritten as a pointer + corrected table (Engine CHANGELOG); canonical catalog `ffd.battle.actor.BTLACT_CATALOG`; `formats/battle_resolution.md` §1–§2.

## 19. Monster body[19]/[20] swapped in `battles.md` and the FFSmith bake (found 2026-09-21)
**Evidence:** `battles.md` "MDEF = body[19], evade = body[20]"; `ffsmith_bake.py` baked `mdef = bd[19]`, `eva = bd[20]` into FMN2. LoadMonsterData body[19] → +0x1d → SetBtlEnemyParam → BTLACT +0x5c (EVA), body[20] → +0x1e → +0x60 (MDEF), all ARM-verified; retail distributions agree (#18).
**Resolution:** `battles.md` corrected; the bake now writes body[19] to the FMN2 *eva* field and body[20] to *mdef* (record layout unchanged — FFSmith consumers get correct values after a re-bake, no engine change).

## 20. Element names (`constants.ELEMENTS`, `abilities/parser.py _ELEMENT_NAMES`) (found 2026-09-21)
**Evidence:** retail Dark/ダーク spells carry 0x08, Aero/エアロ and Gale Raid 0x20, Quake 0x40, Water 0x80; the old tables said 8 = Wind, 32 = Poison, and `ELEMENTS` listed Fire, Ice, Lightning, Wind, Earth, Water, Holy, Dark.
**Resolution:** both fixed (Fire, Ice, Thunder, Dark, Holy, Wind, Earth, Water by bit).

## 21. `constants.STATUSES` order (found 2026-09-21)
**Evidence:** the 12-name list (Poison, Blind, Sleep, Paralysis, …) was a Mobile-era guess; the status word is Poison, Venom, Blind, Silence, Mini, Toad, Stone, KO, Petrifying, Berserk, Confuse, Sleep, Paralyze, Float, Curse, (15) — retail cure items and AddStatus/ClsStatus side effects.
**Resolution:** replaced (16 names) and `TIMED_STATUSES` added. GUI bit-list columns change accordingly.

## 22. Item body exploratory labels (found 2026-09-21)
**Evidence:** `_ITEM_FIELDS` had `weight` (body[9..10] — really the use-magic id), `flags` (11..12), `element` (13), `status` (14), `hp_bonus`/`mp_bonus` (34/35 — really MDEF/MEVA), `use_effect` (37..38 — VIT/INT bonuses), `battle_flags` (39..40), `job_mask` (49). The ARM loader probe maps every byte (`battle_resolution.md` §3.1).
**Resolution:** replaced by the probed map (keys change in the Items tab / ComparisonTab).

## 23. Magic body[16] "5..8 = status (SetMagicStatus)" comment (found 2026-09-21)
**Evidence:** body[16] → +0x24 is the effect mode (1 damage, 2 recovery, 3 set, 4 caster-side); 5..8 are read only by ReflectionDamageOne as the barrier type of effect-kind-4 magic. Status effects live in body[22..27] and [32..34].
**Resolution:** comment fixed; `decode_magic_body` gained `effect_kind`, `timed_mask`, `status_mode`, `status_mask`, `flags`, … .

## 24. `BTLACT_MAP.md` physical formula sketch (found 2026-09-21)
**Evidence:** it multiplied by "hit-count" (+0x140), applied "crit(×2)", named `0x48`/`0x68` as INT/MND and `0x5c` as magic defence in the magic sketch; the element/race/revision order was approximate.
**Resolution:** superseded by the ARM-verified models and `battle_resolution.md` §6–§7.

## 25. Member "+0x22c sealed-command bits" (`job_progression.md` §2.1) (found 2026-09-22)
**Evidence:** `SetBtlPlayerAbility` reads `GameClass + idx·0x4c4 + 0x1a22c` = MEMBER_STATUS `+0xac` (0x1a22c − 0x1a180); the only write is the zeroing in `ReadStartData` (same address). ARM oracle (`command_oracle.py btlability`) matches the model that reads `+0xac`.
**Resolution:** job_progression.md table corrected to `+0xac`; writer still unknown (only zeroed).

## 26. "Memorandom drawn once per battle (bit29 caches them)" (`job_progression.md` §6) (found 2026-09-22)
**Evidence:** `StartSelectCommand` clears bit29 whenever Memorandom is chosen, and `ClearCommand` clears bits 29/30 (`act &= 0x81f8071f`) after every action; bit29 only keeps the picks while the same menu is re-opened.
**Resolution:** note rewritten (per use, not per battle); spec in `battle_resolution.md` §10.3.

## 27. Event op 0x7b "Set party memory/inheritance param" (`ffd/events/opcodes.py`) (found 2026-09-22)
**Evidence:** `MoveScript` case 0x7b → `FieldClass::SetPartyMemoryParam` → `GameClass::SetMemory` on the Recollect pool `+0x4deb4`; operand layout `[1]` flags, `[2]` stat, `[3..4]` BE value (the table had `BB*`).
**Resolution:** opcode description and format fixed (`BBW`); events.md row added.

## 28. Item body[7..8] / [13..14] "(open)" and member castable bitmap "32 B" (found 2026-09-22)
**Evidence:** body[7..8] → +0x1a is read by the field item menu as `CallItemEvent(v − 1)`; body[13..14] → +0x20 is the use-flag word read by `MakeListToCommand` / `IsItemSelect`; `MakeListToCommand` indexes the member castable bitmap `+0x2b4` by spell id (up to 512 → 64 B; SetMemberEquipStatus clears 64 B).
**Resolution:** parser fields `field_event`, `use_flags` (+ derived `memory_points`); job_progression.md table says 64 B.

## 29. Event op 0x4f "OpenShop, fmt BB" (`ffd/events/opcodes.py`) (found 2026-09-22)
**Evidence:** `FieldClass::ScriptShop` reads a 10-byte header (type, title word, an ignored word, two unused fields, count) and up to 64 BE 16-bit ids; every retail 0x4f block is 138 bytes.
**Resolution:** format `BWWWBB*` and description fixed; `ffd.shops.parser.parse_shop_block`; `formats/shops.md`.

## 30. "shops (`PurchaseScene`)" (`Engine/docs/development/roadmap.md` N7) (found 2026-09-22)
**Evidence:** `PurchaseScene`, `MtxPurchaseManager`, `PurchaseDelegate` handle bundle ids, product requests and payment callbacks — the real-money store. In-game shops are `MenuClass::Shop*` driven by event op 0x4f.
**Resolution:** Engine roadmap N7 now points at `formats/shops.md` (`Engine/ENGINE_RE_ROADMAP.md` already listed PurchaseScene as IAP); negative result in discoveries.

## 31. BSC ATTACK sub-ops 1/2 "ATK_MAGIC / ATK_MAGIC_ALL (single = sub == 1), s16 magic" (`battle_scripts.md` §6.2, `ffd/bsc/opcodes.py`) (found 2026-09-22)
**Evidence:** `SetTargetNormalMagicAttack(a, bool, bool, int)` passes the first bool to `SetNormalMagicAttack` → `CalcNormalMagicAttackDmg`, which uses it only to pick `GetCharacterParam(a, 4, 3 = INT / 4 = MND)`; both sub-ops loop over every resolved target. The s16 is multiplied by 64 as the damage base (never looked up as a magic id); bytes [10]/[11] are the element / race overrides (+0xac / +0xb0). Machine code: `nmdmg`, `nmswing`, `tnmagic`, `bscatk` oracle cases; retail: Runic Requiem (sub 2, base 128) is MND-based holy damage.
**Resolution:** sub 2 renamed `ATK_MAGIC_MND`, operands `ind2, base, element, race, status`; ATK_PHYSICAL `p7/p8` and ATTACK_MODS `p1/p2` renamed `element/race`; `ind`/`ind2` indirection is `== 1` (was "non-zero" in the disassembler); battle_scripts.md §6.2 and battle_resolution.md §7.7 rewritten.

## 32. "ATTACK_MODS … bits for the next action" / ATK_FORMULA "for every current target" (`battle_scripts.md` §6.1–6.2) (found 2026-09-22)
**Evidence:** ATTACK sub-ops 0–2 end with `+0xb0 = 0; *(u64*)(+0xa8) = 100; BSC_ClearAttackStatus` — the ATTACK_MODS / POWER registers do not survive an ATTACK. ATK_FORMULA and ATK_STEAL iterate `BattleClass+0x7e9c/+0x7ea0` (the list the SetTarget* prologue builds), not the chosen targets `+0x7f08/+0x7f10`. ARM `bscatk` (target lists and stale resolved lists randomised).
**Resolution:** both documented (§6.2 "Reset", "Resolved target list"); retail scripts are consistent with it (Vacuum Wave sets ATTACK_MODS after its zero-power touch).

## 33. Result bits 19–21 "auto-command states", BTLACT +0x238/+0x23c "confuse / berserk AI state", +0x13c "cast-time %? (LOW)", +0x138 "the per-frame ATB consumer is not traced" (`battle_resolution.md` §2.1/§2.8) (found 2026-09-22)
**Evidence:** `BattleScaduleMain` sets result bit19 when a player's gauge fills (menu queue), bit20 when an enemy's fills (charge), bit21 when the charge ends (command queue), and pops only bit21 actors; `InitATBWait` clears 19–21. `InitATBWait` decrements +0x238 / +0x23c once per own turn and clears Confuse / Berserk at 0; it sets the gauge threshold to `CalcMyTimer·(+0x13c)/100` and resets +0x13c to 100. The gauge adds the speed factor +0x138 every pass. ARM: `sched`, `atbwait` (3 000/3 000).
**Resolution:** field and bit descriptions corrected (§2.1, §2.4, §2.8); lifecycle in §8.5.

## 34. "Auto statuses are re-applied at battle start and after every damage application" (`battle_resolution.md` §2.5) (found 2026-09-22)
**Evidence:** `CheckChrStatusInterval` re-applies every +0x9c bit with `SetMagicStatus(k, 10)` on every scheduler pass for every living on-field actor, and `ClsDeadChrStatus` does so at KO. ARM: `csint`, `clsdead`.
**Resolution:** §2.5 extended — auto statuses never expire.

## 35. "ATB gauge … (enemies 0x10) … MEDIUM, formula tail unverified" (`unresolved_questions.md` #3) (found 2026-09-22)
**Evidence:** the gauge step is the actor's own speed factor for both sides (with side modifier k5); enemies additionally charge `time_unit/8` after the gauge fills. ARM: `sched`.
**Resolution:** #3 marked resolved for the scheduler; formula in `battle_resolution.md` §8.5.
