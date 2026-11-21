# FFOracle Contradiction & Drift Report

[Documentation home](../README.md) · [Section index](README.md)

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

## 4. Historical local handoff: stale counts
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
**Resolution:** Confirm the root copies are pre-migration artifacts, archive or delete. **Review before archiving** — they may be intentional backups. Also `scratch_tileset_*` smoke dirs at root are session leftovers.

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

## 36. BattleClass +0x7de8 bit1 "back attack" (`battle_resolution.md` §8.5, `ffd/battle/scheduler.py` docstrings, 0.9.8) (found 2026-09-22)
**Evidence:** BattleScadule phase 0 shows system message 0x109 "Preemptive strike!" for bit0, **0x10a "Sneak attack!" for bit1** and 0x10b "Back attack!" for bit2; InitBtlStatus rolls bit1 in 75 % of the "surprise" outcomes (member +0x158 can cancel it) and bit2 in the rest (member +0x15c cancels). SetStartATB only reads bits 0 and 1 (bit1: monsters full, party empty).
**Resolution:** bit1 = sneak attack, bit2 = back attack (formation flip only); §8.5, §8.8 and the scheduler docstring corrected. The gauge behaviour documented in 0.9.8 was right — only the name was wrong.

## 37. "Auto-action kinds 2 / 4 / 5 / 6" at BTLACT +0x490 / +0x434 (`battle_resolution.md` §8.5 / §13, 0.9.8) (found 2026-09-22)
**Evidence:** +0x434 is indexed by the pass counter +0x41c and passed as the first argument of `SetAtkTargetBuf(mode, actor, +0x448[pass], mask)` by `SetAtkTarget`; the same mode switch builds every command's targets. The auto paths always issue command 1 (party) / play action 1 (monsters). ARM: `autoplayer`, `autoenemy`, `tgtbuf`, `schedauto`.
**Resolution:** they are target modes (2 random party member, 4 chosen or first-in-cursor-order monster, 5 all monsters, 6 random monster); §5 and §8.7.

## 38. Target class 10 "random anyone" (`battle_resolution.md` §5, MEDIUM decompile) (found 2026-09-22)
**Evidence:** mode 10 calls `SetRandomTarget(2, mask)`; SetRandomTarget draws from the party only when its side argument is 0, so 2 = the monster side. Mode 8 ("everyone") adds party slots 0–4 regardless of the party size. ARM: `tgtbuf` (1 500/1 500).
**Resolution:** §5 rewritten with every mode ARM-verified.

## 39. BTLACT +0xa4 "airborne flags", act bit13 "ground attack", magic target flag bit3 "may target airborne" (`battle_resolution.md` §2.1/§2.7/§3.2/§3.3/§6.2/§7.2/§7.7, `battles.md`, `ffd/battle/actor.py`) (found 2026-09-22)
**Evidence:** +0xa4 = monster body[27] & 6. Bit2 selects `EneActionBossDead` (action 0x19) in DeadBtlCharacter and in action 0x17; the 92 monsters with bit2 are the story bosses and summons (Watchbeast, Asmodai, Titan, Shiva, Ifrit, Odin, Bahamut, Gehenna …) and the 104 with bit1 the mini-bosses (Captain, Chimera, Behemoth …). The spells that lack target flag bit3 are Mini, Toad, Teleport, Tornado, Bite, Wave Cannon, Achilles Strike, Absorb Magic, Siren Song, Great Gale, Shuriken — the classic "doesn't work on bosses" set, not anti-air; the act-bit13 users are Vacuum Wave, Malediction and Dark Judgment. No flying/ground distinction is visible anywhere.
**Resolution:** renamed **boss class** (bit1 mini-boss, bit2 boss), act bit13 "fails on boss-class targets", target flag bit3 "works on boss-class targets"; the rules themselves (who misses whom) were already modelled correctly — only the meaning changes.

## 40. Result bit16 "dies this phase" / result bit20 "enemy charging" / result bit31 "writer open" (`battle_resolution.md` §2.8) (found 2026-09-22)
**Evidence:** bit16 is set only by BSC flag 0x2010 in Odin, Iai, Zantetsusen and Nil's script and selects the Zantetsuken death (action 0x1b) — ReflectionDamageOne kills such a target regardless of HP. Bit20 is also set by `SetCommand` for party members (charging an Attack / a spell). Bit31 has no native writer (disassembly scan for 0x80000000 stores to +0xbc: none); only BSC flag 0x201F could set it and no retail script does. Bits 17 (Sap drained) and 18 (fled) were unnamed. ARM: `dead`, `reflect`, `setcmd`.
**Resolution:** §2.8 rewritten (bit11 no number, 16 cut down, 17 drained, 18 fled, 20 charging, 26 spawned dead, 28 death script pending, 31 full revival — engine-only).

## 41. `BattleScadule` "lowers +0x8130 to the minimum live frame priority" (`battle_scripts.md` §3) (found 2026-09-22)
**Evidence:** the loop keeps the **maximum** of the in-flight actions' record +0x50c and the frames' +8 and stores it into +0x8130 when lower; those numbers are handed out by SetStartAction / SetPlayAction / StartBattleScript as `++BC+0x8130`. ARM: `actwait`, `scadule`, `startaction`, `startscript`.
**Resolution:** "sequence number" — the newest action / frame runs; `battle_resolution.md` §8.8.

## 42. BSC ops F5 "RESTORE_TARGETS (LOW)" / F6 "LOW housekeeping" (`ffd/bsc/opcodes.py`, `battle_scripts.md` §6) (found 2026-09-22)
**Evidence:** F5 rebuilds the resolved list from the target list (reflect alternates) and sets BC+0x7db0 = 1 (the DamageActionExec request) with BC+0x7db1 = BC+0x6e7d; F6 sets BC+0x7db4 = 1 (the ReflectionDamage request) unless BC+0x6e7c. The retail death scripts kill monsters with `param[hp] = 0`, actor bits 0x2000/0x200a/0x200b, F5, F6.
**Resolution:** renamed DAMAGE_PHASE and APPLY (HIGH).

## 43. "Scripted battles end without Game Over because a battle script sets bit 8 or 9 itself" (`battles.md`) (found 2026-09-22)
**Evidence:** Game Over is chosen only in `BattleScaduleLose` (return mode 1 unless `BC+0x7dd4` bit1, ScriptEncount's defeat-allowed flag); a script that leaves through F0/F1 never reaches it and keeps the return mode read at battle start. The result bits alone do not decide it.
**Resolution:** battles.md paragraph rewritten; `battle_resolution.md` §8.6.3.

## 44. `form.bin` record byte 0 = "no_escape" (`battles.md`, `ffd/formats/form_bin.py`, FENC bake, since 2026-06-10) (found 2026-09-28)
**Evidence:** `LoadFormation` (fx:93160) reads it with `RomReadBoolean` and, when true, does `BattleClass+0x6e35 = 0` — nothing else. BC+0x6e35 is the **Auto-battle** toggle: `BattleSceneInit` copies it into the UI button's pressed byte, `BattleMain` copies the button back into it every frame, and `SetAutoModeCommand` reads it. Escaping is forbidden by `start_flags` (BC+0x7de8) bit4, which is set only by the field's `StartBattle` op (flags word bit0 clear) and by `FLAG bank 5 0x0004` in a battle script. 215 of 1,887 retail formations set the byte.
**Resolution:** documented as "start with Auto-battle off" in `battles.md` and in the parser docstring; the dict key `no_escape` and the FENC field are **kept as compatibility artifacts** (FFSmith reads them) — flagged in both places. Engines must not use it to block escaping.

## 45. Event op 0x50 `StartBattle` p3 "encounter transition effect (1..3)" and p6 bit1 "escape flag" (`ffd/events/opcodes.py`, since 2026-06-10) (found 2026-09-28)
**Evidence:** `FieldClass::ScriptEncount` (fx:107769) maps `p3 − 1 < 3` through the table at 0x418f94 = {1, 2, 4} into `start_flags` — i.e. **forced preemptive / sneak attack / back attack**; `p6` bit0 **clear** sets start_flags bit4 (escape forbidden) and `p6` bit1 sets BC+0x7dd4 bit1, which `BattleScaduleLose` reads as "defeat allowed" (no Game Over, §8.6.3); `p4 == p5` sets +0x7dd4 bit2 (keep the field BGM).
**Resolution:** opcode description corrected; the operand is named `initiative`.

## 46. Roadmap: "Escape — the Flee command (bank-1 script 830)" (`docs/development/roadmap.md`, 0.10.0) (found 2026-09-28)
**Evidence:** command body[20..21] is the bank-1 script id **+ 1**: Flee (command 29) carries 830 → script **829**; 830 is Steal (command 30 carries 831).
**Resolution:** corrected in the roadmap and `battle_scripts.md` §8; the Flee script is 829 and it escapes unconditionally (no chance roll) unless start_flags bit4 forbids it.

## 47. "Escape chance formula" assumed to exist (FFSmith's 50 % coin flip; every FF convention) (found 2026-09-28)
**Evidence:** `CheckEscape` (fx:63903) has **no RNG draw at all**. Escaping is a hold-to-run counter (BC+0x7e84) against a per-battle frame budget (BC+0x7e88) computed once in `InitBtlStatus` from the level ratio. Failure only happens when nobody can run or the battle forbids it; repeated attempts do not change the odds, and there are no odds.
**Resolution:** `battle_resolution.md` §8.10; FFSmith's run behaviour is listed as a **DISCARD APPROXIMATION** in `docs/development/migration_notes.md`.

## 48. BSC op F3 "menu byte (LOW)" (`battle_scripts.md` §6, `ffd/bsc/opcodes.py`) (found 2026-09-28)
**Evidence:** F3 writes 0 to `*(*(*(BC+0x6e40)+0xb0)+8)+0x12` — the **second** UI button (the Auto-battle toggle), not the Escape button at +0x18 that `CheckEscape` polls.
**Resolution:** renamed "Auto-battle off" (MEDIUM-HIGH); only one retail (debug) monster uses it.

## 49. Model bug found by the widened whole-action generator: the Cover count survived a re-target (found 2026-09-28)
**Evidence:** `SetAtkTargetBuf` (fx:81740) and `BSC_SetTarget` (fx:91680) store a **u64** zero at BC+0x7f74, which also zeroes **BC+0x7f78** — the Cover count set by `CheckProtect`. A grep for "0x7f78" does not show these sites, so the first model kept a stale count across a later target build; a counter-stance case with a reflecting target exposed it once the generator started producing status-removal spells and Reflect targets together.
**Resolution:** `ffd/battle/auto.set_atk_target_buf` clears `cover_count`; documented in `battle_resolution.md` §8.9.5. Lesson for the harness: a field can be written by a *wider* store at a lower address — search the surrounding stores, not just the offset.

## 50. The whole-action oracle could not see a NULL dereference (found 2026-09-28, 0.11.0 stabilisation)
**Evidence:** a widened sweep (≈17 000 cases, seeds 11/12/13/9001) crashed the *model* once (`AttributeError` in `stamp_hit_by`) on a case the ARM run had "completed". The `.so` is mapped at address 0 under Unicorn, so the original's `str x20, [x14, #0x4f0]` (ChrActionAttack+0x5ec) through a NULL resolved-list entry silently wrote into the ELF image instead of faulting. Cause, in both original and model: a physical swing whose target still carries result bit2 (reflected) from an earlier spell after `SetAtkTargetBuf` cleared the alternates BC+0x7f80 → the "SetTargetBuf" idiom puts NULL in the resolved list. Result bit2 is normally cleared by the apply step (`ReflectionDamage`, result &= 0x5ffcf000) before the next action; the generator reached it only with the damage-phase **script hold** latched (no BSC running to `APPLY`), which retail does not produce (MEDIUM — the hold is set by the BSC damage ops and released by `APPLY`).
**Resolution:** `tools/arm_harness.py` gained `null_guard` (records data accesses below `NULL_LIMIT` = 0x10000; only ELF headers / `.dynsym` / `.dynstr` live there). `tools/action_oracle.py` enables it on every case: a write or an unlisted read = the original went through NULL, and the case passes only if the model raises the new `ffd.battle.actor.OriginalNullDeref` at the same point; such cases are never exported as vectors. Two known *harness seams* read through NULL harmlessly and are whitelisted: the battle message table BattleClass+8 is not installed (ChrActionAttack+0x130/+0x84c, the counter-stance message; the same table is read by `BattleScriptExec`+0x934/+0xda8 in the BSC oracle), and `SetBtlEnemyParam`'s stubbed `new` returns NULL for the presentation object (routine-level `enemy` cases). The 150 existing vectors are unaffected (re-export is byte-identical, no case touches NULL). Lesson: "the ARM ran" is not "the ARM ran correctly" — keep the guard on for any new oracle.

## 51. Who sets the battle's return mode (found 2026-09-29)
**Evidence:** `battle_resolution.md` §8.6.3 and `battles.md` said `EndBattle` sets the return mode BC+0x8bb0 from GameClass+0x17608. The ARM routine family `endbattle` (200 cases) and the decompile show `EndBattle` only *reads* it (and overwrites it with 3 after an allowed defeat with BC+0x7dd4 bit3); the copy from GameClass+0x17608 is in `BattleSceneInit` (fx:61378), at battle start. Also: mode 1 is the **title** screen (`GameClass::MainFunc` mode switch: 0 boot, 1 title, 3 field, 4 battle, 6 error) — there is no separate Game Over scene.
**Resolution:** §8.6.3 / §8.18 corrected; `ffd.battle.victory.end_battle`. FFSeraph's decompile-derived `writeBackParty` (docs/BATTLE_CLEANUP.md) agrees with the ARM results on every writeback rule.

## 52. "11 `CallEvent(0x101)` sites" and the story path through event 0x103 (`events.md` "How battles are actually started", 2026-09-28) (found 2026-09-29)
**Evidence:** the 2026-09-28 census reported 11 call sites of the battle launcher (common event 0x101) and described scripted battles as reaching it only through event 0x103 (variables 50..57 copied into 0..7). A scan of every script of every event pack for `CallEvent` with id 0x101 (`ffd/field/census.py`) finds **386** distinct (map, event, script) call sites; almost all are map events that write bank-2 variables 0..7 with op 0x6b `BulkSetVars` and call 0x101 directly. Event 0x103 (259) is one of them (script 38). The events.md line "0x101 chapter change → prologue battle" was also wrong: 0x101 is the battle launcher.
**Resolution:** `events.md` corrected; census in `battle_resolution.md` §8.20.1 (`python tools/handover_oracle.py census`); `formats/field_constant.md` §2.2 names the slot.

## 53. Operand formats of event ops 0x08, 0x10, 0x11, 0x12 (`ffd/events/opcodes.py`) (found 2026-09-30)
**Evidence:** the op table gave 0x08 AddItem as `BWB` (count a byte), 0x10 / 0x11 as `BBWB` and 0x12 as `BBLB` (a 32-bit mask). The handlers in `FieldClass::MoveScript` (ARM, `tools/field_oracle.py` family `op`) and the retail packet lengths (0x08 always 6 bytes, 0x10–0x12 always 5) show 0x08 = mask + item s16 + **count s16**, 0x10 / 0x11 = flags + chara + value s16, 0x12 = flags + chara + **mask s16 (sign-extended)**.
**Resolution:** `opcodes.py` formats and descriptions corrected; spec in `events.md` "Party-state ops".

## 54. "The original save is undecoded" and the permanent-bonus offsets (`saves.md`, `job_progression.md` §2.3) (found 2026-09-30)
**Evidence:** `saves.md` called `save.bin` "UNDECODED". It listed the member fields as MEDIUM and flagged that the decompile reads the permanent HP/MP bonus (+0x179b/+0x179d) without the member offset. The whole writer and reader now run under emulation (`tools/save_oracle.py`, 800 cases, whole-object comparison). They confirm the fixed offsets: on load, **every member takes member 0's saved bonuses** (a mutant that adds the member offset is caught). Two more writer/reader mismatches exist in the original. The id at GC+0x35684 is written at 0x2af9 but read from 0x2afb (never written), so it always loads 0. The story bank (byte 0x13) is read into the scenario register FC+0xe464, and `LoadData` then moves it into the story bank only if it differs from GC+0x19fe8. The loader also sign-extends most bytes and 16-bit fields (e.g. flag bank 5, bag table B, party ids).
**Resolution:** `saves.md` rewritten (HIGH), `ffd/formats/android_save.py`, vectors `tests/fixtures/save_record_vectors.json`; `job_progression.md` §2.3 upgraded to HIGH.

## 55. Op 0x32 "WaitTrigger", op 0x67 "WaitForEvent", the play-time unit and "battle_end resumes the script" (found 2026-09-30)
**Evidence:** the whole-event oracle (`tools/event_oracle.py`, scheduler native): wait kind 1 (op 0x32) is counted down by `UpdateWait` and ends with its own `wait_end` trigger — a frame wait, not a wait for a trigger id; kind 2 (op 0x67) ends on `key_push` and stores the pressed keys ∧ mask in the variable the value names. `contract_battle_handover.md` step 10 listed the `battle_end` trigger as something scripts read after a battle; the reload family shows `LoadMap` empties the queue and every record stack first. `saves.md` read play time (GameClass+0x1a130) as 15 ticks per second; `GameClass::run` adds wall-clock milliseconds (DEC).
**Resolution:** ops renamed `WaitFrames` / `WaitKey` (`opcodes.py`), `events.md` wait table corrected, `contract_battle_handover.md` steps 4 / 9 / 10 rewritten (step 9 closed, ARM), `saves.md` play-time row corrected.

## 56. Mobile event-VM citation and op tags in `ffd/events/opcodes.py` (found 2026-10-05)
**Evidence:** the docstring cited `class_16.method_785` as the Mobile event dispatcher. In the jar that is the battle-script VM (`c.method_785`); the field event dispatcher is `i.b([B[I)V` (`class_10.method_482`). Under it, op 0x05 (tagged "[Mobile] SetLightingMode") is ignored, and ops 0x07 / 0x08 (tagged "[Android]") are implemented.
**Resolution:** docstring corrected and pointed to the jar-exact Mobile table `ffd.mobile.events.MOBILE_EVENT_OPCODES` (every retail command length verified). The Android entries are unchanged (Android stays the authority).

## 57. Mobile boot_data labels in `ffd/boot/sections.py` (found 2026-10-05)
**Evidence:** the labels called §0 a "string-pair table", §7/§8 "field_994 constants", §11 "int[][] tables" and §14 a "singleton int". The jar loads §0 as the chapter table, §7 as the level table, §8 as monsters, §11 as help pages and §14 as location-name pairs (`tools/mobile_oracle.py tables`, 0 mismatches).
**Resolution:** `MOBILE_BOOT_SECTION_LABELS` now comes from `ffd.mobile.tables.SECTION_LABELS`.

## 58. Mobile map event region: offset and tile bytes (found 2026-10-05)
**Evidence:** `ffd/events/mobile.py` said the event offset "is not stored explicitly" and assumed 1 byte per tile when no layer flag is set. The jar's loader reads the NPC section at `4 + s32(record[0:4])` and reads no tile bytes without a layer flag. Map 10000 (1×1, no layers) was misparsed.
**Resolution:** both legacy parsers follow the jar. They agree with `ffd.mobile.maps.parse_map` on all 522 retail map records.

## 59. Mobile `SetJobStatus` model missed the innate-slot upgrade (found 2026-10-05)
**Evidence:** the first transcription reset the innate abilities but skipped the "learned higher-rank ability of the same group" upgrade loop. 600 random oracle cases never entered it; AddAp's learning path did.
**Resolution:** `ffd.mobile.progression.innate_slots` (`j.b(Lm;Z)V`); `progression` and `ap` families 0 mismatches. Lesson recorded in `development/jvm_oracle.md` (check branch reach, not only case counts).

## 60. The ICP encoder's marker pixel (`ffd/android_export/icp.py`) (found 2026-10-05)
**Evidence:** `_build_defiltered_stream` left the first embedded pixel at (0, 0, 0) ("bytes 0..2 are unread by the decoder"). That holds for Colmines' decoder only. The Android engine and FFSeraph read that pixel as the channel permutation: all 1 798 retail ICPs have (2, 1, 0). An encoded ICP was therefore rejected by FFSeraph ("incomplete ICP channel permutation"), and the engine would have read the wrong channels. The docstring also called header bytes 4–7 "unknown"; they are the logical width / height.
**Resolution:** the encoder writes (2, 1, 0) (`ICP_MARKER_RGB`) and the docstring names the fields. `tests/test_ports.py` decodes every encoded ICP with both decoders (`ffd.ports.android.decode_icp_engine` follows the engine's permutation rule). PNG → `.dat` files encoded by earlier versions should be re-encoded.

## 61. Mobile GIF palettes and the "unused" Mobile assets in the OBB (`sprites.md`) (found 2026-10-05)
**Evidence:** `sprites.md` and the exporter treated the Chapter1 / Online monster GIFs as single images, but the jar applies palette variants to them (`class_2.method_45`). The unknowns list called the OBB's Mobile-format packs vestigial material of unknown purpose; they are the complete final Mobile sets.
**Resolution:** `ffd.mobile.images.entry_image` (jar-exact, family `images`); `sprites.md` unknowns updated; the packs are the "Android leftovers" port source.

## 62. "Only some `btlefc.dat` sub-blobs are `class_18` animations" (`mobile_graphics.md` §2) (found 2026-10-06)
**Evidence:** none of them are. `class_16.method_637` parses every record with `class_12.method_533` as an effect record (duration, param / motion / event / variant tables, layers with key tracks). Effects drive `btlanm.dat` animations. The resemblance came from the shared offset-table framing.
**Resolution:** `mobile_graphics.md` §2 now points to `formats/mobile_effects.md`; M7 is closed.

## 63. Frame rectangles of `field_anm.dat` / `btlanm_sp.dat` as "src_y, src_x" (`animations.md`, memory `ffd_btl_anm_format`) (found 2026-10-06)
**Evidence:** the 10-byte frame record is `tex, u, v, w, h` with u = x: `MtxAnmData::Draw`, the effect comparisons (1 501 effects drawn through `AnmRecord` match Mobile), the side-by-side 158 × 232 / 182 × 208 pictures of `btlanm_sp` 0:8, the field walk template itself (frames 0–2 are the Down row x 1 / 51 / 101), and FFSeraph's sprite reader (`src/assets.cpp`: `DrawImageEx` receives +2 as source X, ARM64-verified). `parse_field_anm` and `parse_btl_anm` read it as y, x. Battle specs keyed by frame index painted transposed cells.
**Resolution:** `parse_btl_anm` reads engine order (0.15.3; it had no frame-index user that worked). `parse_field_anm` stays as it is, documented: the field specs and `sprite_grid` were annotated by position against its rectangles.

## 64. The chip "floor attribute" `(A >> 18) & 0x3f` with bit 0x10 = damage floor (`ffd/maps/capk.py`, `maps.md`, FFSmith `chipfloor.bin`) (found 2026-10-19)
**Evidence:** `GetFloorAttributeOfChara` (the input of `IsDamagedFloor`) returns the cell's flags: the attribute plane through `s_AttributeEffectToFlags`, else chip word 2 = `B & 0x7fffff`. This is ARM-verified by the chip oracle's `lookup` family; a mutant that reads another record word is killed. Word 7 = `(A >> 18) & 0x3f` has one reader, `GetReferenceMapPosition` type 4, used by common event 262 to choose the terrain battle background on maps with header byte +0xdc31. No retail chip record sets flag 0x10. The game's 64 damage cells are attribute-plane value 7 on layer 0 of g6 m1504 and g6 m1514. The 47 mc63 chips with value 18 (0x12) select battle background 18. FFSmith (`Engine/README.md`, roadmap 2026-06-08) bakes `chipfloor.bin` from word 7 and drains HP on mc63 chips; the original never does.
**Resolution:** `maps.md` "Chips" and the `capk.py` docstrings are corrected. The model is `ffd/field/chips.py`. `chipfloor.bin` is written unchanged because it is FFSmith's bundle contract. For the FFSmith pass: take damage from the cell flags (plane + word 2) and use word 7 / word 8 for battle backgrounds. No engine code was changed. *FFSmith follow-up (FFSmith 0.10.0):* damage floors from the cell flags through its port of `ffd/field/chips.py` (needs an FFM7 bake + `data/capk.bin`); words 7 / 8 answer `GetReferenceMapPosition` (FFSmith does not run event 262 yet).

## 65. ICP byte 3 as "GL_LINEAR / GL_NEAREST at upload" and "a long tail of variant prefixes" (`ffd/containers/obb.py`, `icp.py`, README, `toolkit_status.md`, `sprites.md`) (found 2026-10-19)
**Evidence:** `LoadTextureFromICPBuffer` always uploads with `GL_LINEAR` and stores `byte3 & 1` at texture +0x64 (ARM, `tools/texture_oracle.py`). `DrawMapChips`, `DrawChara` and `SetTextureFileter` turn that into `GL_NEAREST` only while the field view mode is 1; `LoadCharaImage` does it after loading a sheet. The obb.py comment named a nonexistent `LoadMapChipImage`. All 1 798 retail ICPs have byte 3 = 0 or 1 (and the 103 INPs too), so there is no tail of prefixes to pin.
**Resolution:** the comments, the README note, `toolkit_status.md` and `sprites.md` are corrected; the engine model is `ffd/images/texture.py`.

## 66. "Cell flags 0x80 / 0x1000 / 0x2000: no reader" and "no per-chip overhead bit; layers above the threshold draw above the charas" (`maps.md`, `discoveries.md` 2026-06-08) (found 2026-10-20)
**Evidence:** `FieldClass::SortIndexOfChara` reads the cell flags of every shown chara (`GetFloorAttributeOfChara`: the attribute plane, else chip word 2) and turns 0x1000 / 0x80 / 0x2000 into the chara's draw weight 7 / 4 / 1; an overhead layer *l* sorts under charas of weight ≥ 3·l. So charas on a 0x80 cell (plane value 6: 26 938 retail cells) draw above overhead layer 1, on 0x1000 (value 17: 476 cells) above layer 2. In layout mode 1 (GameClass+8 = 1) the default weight is 3·layer + 1. ARM-verified (`tools/draworder_oracle.py`, 410 vectors; a mutant that drops or swaps a weight is killed).
**Resolution:** `maps.md` "Cell flags" and "Draw order" are corrected, the discoveries entry is annotated; the model is `ffd/field/draw_order.py`. The tiles themselves still have no priority bit: the per-layer threshold sort stands. For the FFSmith / FFSeraph pass: order charas, layers and effects by these keys (weights included). No engine code was changed. *FFSmith follow-up (FFSmith 0.10.0):* its field frame draws layers and charas by these keys (port of `ffd/field/draw_order.py`, 410 / 410 vectors); FFSmith draws no field effects.

## 67. "Texcoords (u, v)…(u + tw, v + th) / texture size; GL_MODULATE by the vertex colour" and circles "drawn as filled local-space shapes" (`effects.md` §4.2, `ffd/effects/render.py`) (found 2026-10-20)
**Evidence:** under the GL-trace oracle (`tools/gl_oracle.py`), `DrawImageEx` truncates u, v, u + tw and v + th to integers and divides by the **physical** size (+0x40 / +0x44); the texture env is the texture's own mode unless the graphics' env colour mode (+0x5bc) is 1 or 2, which switch to `GL_BLEND` with the vertex colour taken from the additive colour (mode 2 clamps with `max(1, …)`). `FillCircle` places its rim points 22.5° apart for every point count, so the retail kind-7 circles with n = 6, 32 and 36 are a wedge, a doubly covered disc and 2¼ turns; the Effect Player drew full discs for all of them.
**Resolution:** `effects.md` §4.2 rewritten from the oracle; the exact GL model is `ffd/images/graphics3d.py`; the Effect Player now fills circles as the original fan (it remains a float64 preview of GL's rasterisation).

## 68. "The Mobile chpk field grid is engine-hardcoded" and "Mobile sheets are a transposed 5×6 grid against Android's 6×5" (`animations.md`, `sprites.md`, `toolkit_status.md`, the confidence matrix, `ffd/sprites/mobile_to_android.py`, `ffd/comparison/registry.py`, memory `ffd_mobile_to_android_sprite_converter`) (found 2026-10-20)
**Evidence:** `class_10.method_262` loads a field chara's picture from boot_data §19 (`class_20.field_1043`) record `word 43` — chara_set `field_188` for party members, NPC record byte 40 — and plays the chara's animation id through `class_18`. Under the JVM oracle the model of these records, ids and motion sets matches the jar in 61 989 checks over every bootable chapter (`mobile_graphics.md` §8). Record 1 is the party template. Its 25 sprites are the cells of a 5-column × 6-row grid of 16 × 24. Android `field_anm` entry 1 uses the **same cell** for every sprite (u = 1 + 50·col, v = 1 + 50·row, reading u = x as in #63) and the same sprites in every one of its 53 animations. Silhouette overlap of the Chapter 3 chpk / fldchr pairs 13, 14, 15, 16 and 20 is 0.71–0.78 untransposed vs 0.56–0.61 transposed. The "6×5" Android layout is `parse_field_anm`'s y, x reading (#63).
**Resolution:** the pages, the matrix row, the converter's docstring and the comparison note are corrected. The model is `ffd/mobile/field_chara.py`. The converter's specs (`ffd/sprites/mappings/*.json`) are keyed by Android frame index and Mobile cell, so they are unaffected and were not touched. The memory files that repeat the old claims are left for the user.

## 69. Event op 0x96 "AnimConfig" with an 11-byte format (`ffd/events/opcodes.py`, `development/contract_ffseraph_event_vm.md`) (found 2026-10-26)
**Evidence:** `FieldClass::MoveScript`'s case 0x96 reads a **22-byte** block: [1] kind into FC+0xdb88, [2..5] the colour (0xRRGGBBAA) into +0xdb8c, [6..9] a float strength into +0xdb90, then b10 / b11 (≠ 0) into +0xdb94 / +0xdb95, s16 12 into +0xdb98, u32 14 into +0xdb9c and float 18 into +0xdba0, and steps the script by 22. `DrawScreenFilter` draws from the first three (kind 1 side curtains, kind 2 a vignette circle, a second pass for strength > 1); nothing reads the last five (`MoveScreenFilter` is empty). Under the ARM oracle (`tools/field_oracle.py`, `flow` family) the model of the op matches; all 664 retail uses are 22-byte blocks (retail tail always 0, 0, 30, 255, 0.5). Read as 11 bytes, the second half of each block would decode as further ops.
**Resolution:** `ffd/events/opcodes.py` names the op **SetScreenFilter** with the 22-byte format; the op's model is `ffd/field/flow_ops.py`, the drawing `ffd/field/screen_draw.py` (`maps.md` "Over the screen"); the FFSeraph contract's table is corrected. For the FFSeraph pass: its VM must step 0x96 by 22 bytes. No FFSmith / FFSeraph code was changed.

## 70. Mobile map bytes 28 / 29 and flag bit 20 as "palette animation", bit 11 as "no graphics" (`ffd/mobile/maps.py`) (found 2026-10-26)
**Evidence:** under the JVM oracle (`tools/mobile_screen_oracle.py`, parts `far` and `frame`), `class_10.method_378` draws the far backdrop from template `field_306` = byte 28 with palette byte 29 whenever flag bit 20 is set; the palette rotation the old label meant comes from capk word B bit 23, which no tileset of the six scratchpads sets. Flag 0x800 does not hide the map: it makes the loader skip the paletted tile sheets (`method_209(2048)`), and the map's own scripts switch the 3D view on (op 0x42) — the world maps.
**Resolution:** `ffd/mobile/maps.py` documents bytes 28 / 29 as the far backdrop (key `far`; `pal_anim` kept as an alias) and bit 11 as a 3D map; `mobile_graphics.md` §9.3 / §9.10 describe both.

