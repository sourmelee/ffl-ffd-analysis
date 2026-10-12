# Confidence Matrix

*Audit 2026-06-10; battle-script, job-progression and battle-resolution rows 2026-09-21; command-menu / Memorandom / Recollect and shops rows 2026-09-22; KO lifecycle / automatic actions / frame driver rows 2026-09-22 (0.10.0); action layer / reactions / escape rows 2026-09-28; equipment / layout rows 2026-10-13. One row per format/subsystem. Confidence: HIGH (engine-cited and/or byte-verified), MEDIUM (works, partially verified or approximated), LOW (guess/placeholder), — (not attempted). "Verified how" is the strongest single piece of evidence.*

| Area | Decode | FFOracle impl | Engine impl | Verified how |
|---|---|---|---|---|
| .sp container | HIGH | HIGH | n/a | full directory extraction (GuyPerfect lineage) |
| OBB container | HIGH | HIGH | n/a | **byte-identical repack** |
| ICP images | MEDIUM (unk fields) | HIGH | n/a | 2137/2137 pixel-perfect + symmetric encoder |
| ic images / sprite containers | HIGH | HIGH | n/a | renders match originals (eyeball) |
| Mobile map chunks | HIGH | HIGH | — | renders + event-region reconstruction; **jar loader byte/field-exact 2026-10-05** (`ffd/mobile/maps.py`, JVM oracle `maps`) |
| Android map chunk structure | HIGH | HIGH | HIGH (baked) | LoadMapInfo port; byte-identical engine render |
| Android mc_id selection | MEDIUM | MEDIUM | n/a | 73% strict vs 168 annotations + override system |
| capk pass/anim/floor bits | HIGH | HIGH | HIGH | collision overlays; 22,307 water cells; mc63 hazards |
| capk word B / floor values 1/8/12/15 | — | — | — | open |
| Z-order layer threshold | HIGH | HIGH | HIGH | per-map splits verified (m500/cave/m2601) |
| boot_data TOC + section maps | HIGH | HIGH | n/a | loader dispatch + empirical sections |
| Items / Jobs / Monsters / Chara records | HIGH (structure) | HIGH | HIGH (baked) | cross-platform byte identity |
| Monster body combat fields | HIGH (2026-06-10) | HIGH (FMN2) | HIGH | LoadMonsterData/SetBtlEnemyParam map; Goblin verified |
| Monster drops / steal / model (body[46..59]) | HIGH (2026-08-07) | HIGH (parser + Monsters tab) | — | LoadMonsterData 0x50 struct map; weights sum to 100 across all 645 records |
| Battle rewards pipeline (EXP/gil/AP + drop roll) | HIGH (2026-08-07; AddEnemyDropData/AddDropItem **ARM** 2026-09-22) | HIGH (`ffd/battle/death.py`) | partial (FFSmith rewards) | **ARM oracle** `dropdata`, `dropitem`; BattleScaduleWin decompile + `progression.battle_rewards` |
| Random-encounter roll | HIGH (2026-08-07) | HIGH (readable disassembly) | approximated | common event 262 decoded; byte-identical in all 15 chapter packs |
| Item/job/magic **body fields** | job: HIGH (all 126 B, 2026-09-21); magic + item + monster: HIGH (every byte, ARM loader probe 2026-09-21; a few fields unnamed) | job: HIGH (`decode_job_body`, `JobRecord`) | heuristic consumers | job: LoadJobData + consumers + retail validate 15/15; others only where listed in formats/ |
| Ability ("passive", 113) + command (50) bodies | HIGH (fields in `job_progression.md` §1.2–1.3), MEDIUM (status/weapon mask bit names) | HIGH (`AbilityDef`, `CommandDef`) | FFSeraph partial (PASSIVES/ABILITY_SLOTS) | loaders + ARM-run consumers |
| AP reward → AddAp → job levels / learn table / caps / JP | HIGH (2026-09-21) | HIGH (`ffd/jobs/progression.py`) | — | **ARM oracle**: AddAp + IsMemberAddApEnable 480-vector suite, 150 retail-table cases, 170 level-0→20 walks |
| Slot capacity, job-level stat bonus (SetJobStatus core) | HIGH (2026-09-21) | HIGH | — (FFSmith derive = zero job level) | **ARM oracle** (SetJobStatus native, callees stubbed) |
| Innate / equip list / passive selection / battle command list / castable spells | HIGH (2026-09-21) | HIGH | FFSeraph partial | **ARM oracle** (InitMemberAbilitySlot, CreateMemberSelectAbilityList, SetMemberPassiveAbility+AddPassiveAbility, SetMemberCommandAbility, SetMemberMgcLearnParam) incl. retail tables |
| Job menu, cap raise, all-master, job change, job/ability/JP event opcodes | HIGH (decompile) | HIGH (model) | — | CreateJobList / JobFunc / ChangeJob / MoveScript reading + 1,679-map event census (not ARM-run) |
| §8 EXP thresholds + growth | HIGH | HIGH | HIGH | Sol/Aigis curves |
| §1 scenario/start | HIGH | HIGH | HIGH | New Game boots real m0 |
| Event packs + opcode table | HIGH | HIGH | n/a | disassembly vs MoveScript switch |
| Field image effects: 0x25 lifecycle, wait 15, 0x26, record scan, pools (2026-09-28) | HIGH | HIGH (`ffd/effects/lifecycle.py`) | FFSeraph: resources prepared, playback pending | **ARM oracle** frame by frame (MoveEvent → trigger clear → MoveEffect native), 1 400+ cases + retail opening trace; draw sort key MEDIUM (decompile) |
| Effect layer evaluation + draw (SetViewParam / Draw, 2026-09-28) | HIGH | HIGH (`ffd/effects/keyframe.py`) | — | **ARM oracle**: every KeyFrameParam byte and every graphics call (float args) over 900+ random records + the retail 7/72 trace; event layers / nested draw / variant colours not modelled |
| Script exec model (registry, 0x3d/3f/40/3c/41/57/66/6b) | HIGH | HIGH (disasm) | HIGH | `--vmtest` + retail intro chain plays |
| Flag/var banks + appear blocks | HIGH | HIGH (baked) | HIGH | m501 doors, Barbara gate |
| Boot/trigger conditions | HIGH (0/1/4–8), LOW (2/3) | HIGH | HIGH | CheckRangeEvent + walk traces |
| ScriptEncount 0x50 + formations | HIGH (2026-06-10) | HIGH (FENC) | HIGH (pause→battle→resume) | `--enctest` PASS on real bank-0 data |
| Random-encounter areas | HIGH | HIGH (FFM5) | MEDIUM (approx roll, `--encounters`) | 8,154 areas parse; roll formula open |
| Cutscene ops (0x68/69/1b/20/21/2a/32/55) + command table | HIGH (2026-06-11) | HIGH (disasm) | HIGH (actor system; `--cuttest`) | DAT_00418d40 extracted; intro plays with direction |
| MoveCharaAuto (NPC wander) / poses / jump arcs | — / partial | — | static NPCs / approx | open |
| message.dat / msd / system_message / msg banks | HIGH | HIGH | HIGH (baked EN) | record-count cross-checks; on-screen text |
| field_anm | HIGH | HIGH | HIGH (geo baked) | MtxAnmCtrl cite + in-engine sprites |
| btlanm_sp | MEDIUM | MEDIUM | — | structure parses; playback unverified |
| Mobile chpk animation layout | MEDIUM (engine-hardcoded) | MEDIUM | n/a | user-adjusted grid |
| snd.dat MFi | HIGH (container), — (trac) | HIGH | n/a | valid .mld exports |
| Android OGG/bgm_loop/map BGM | HIGH | HIGH | HIGH | audible per-map BGM |
| form.bin formations | HIGH | HIGH | — | offset-table walk |
| BTLACT struct map | HIGH (2026-09-21; stat/EVA/MDEF slots corrected) | HIGH (`ffd.battle.actor.BTLACT_CATALOG`) | partial consumer | **ARM** write chain (loaders, SetMemberStatus, SetMemberEquipStatus, SetBtlEnemyParam) + readers |
| Physical resolution (hit, crit, damage, element, race, revision, back row, swing apply, on-hit status) | HIGH (2026-09-21) | HIGH (`ffd/battle/physical.py`) | core only (FFSmith) | **ARM oracle**, 3 000 cases per routine, byte-exact incl. RNG draws |
| Magic / ability / item resolution (hit, formulas 1–8, HP/MP modes, drain, status modes, timed statuses, Runic) | HIGH (2026-09-21) | HIGH (`ffd/battle/magic.py`) | — | **ARM oracle** as above |
| Status system (status word, 18 timed statuses, AddStatus/ClsStatus/SetMagicStatus, commit/apply) | HIGH mechanics; MEDIUM names for status bit15, timed 14/15, some state bits | HIGH (`ffd/battle/status.py`) | — | **ARM oracle** + retail add/cure data |
| Target selection (eligibility, random pick weights) / class switch / **Cover** / **Reflect** | HIGH / MEDIUM / **HIGH (2026-09-28)** / **HIGH (2026-09-28)** | HIGH (`ffd/battle/action.py`) | — | ARM SetRandomTarget+SetTarget; CheckProtect / CheckRefrec run natively inside whole actions (`tools/action_oracle.py`) |
| Death / revival / **counter** flow | HIGH (2026-09-28) | HIGH (`ffd/battle/action.py`, `death.py`) | — | CheckCounter + DamageActionExec + the counter hook run natively in the whole-action oracle; retail hook census |
| Member / enemy battle-parameter derivation (SetMemberEquipStatus battle part, SetMemberStatus, SetBtlEquipParam, SetBtlEnemyParam, BTLACT::Init) | HIGH (2026-09-21) | HIGH (`ffd/battle/derive.py`) | — | **ARM oracle** (24 exported vectors for SetMemberEquipStatus) |
| `bsc.dat` container + battle-script VM (lengths, flow, flags/values, compares, CALC, random choice) | HIGH (2026-09-21) | HIGH (`ffd/bsc`, disasm + reference VM) | — (FFSmith random attack placeholder; FFSeraph partial subset) | **ARM oracle**: original `BattleScriptExec` under Unicorn, 270/270 shapes + 4,008 differential cases; 840 retail records |
| BSC `ATTACK` op (physical / normal magic INT·MND / cast / formula / steal; target-copy glue) | HIGH (2026-09-22) | HIGH (`ffd/battle/script_attack.py`, `ffd/bsc/census.py`) | — (FFSmith placeholder; FFSeraph unsupported) | **ARM oracle**: 7 routine cases + the op inside the original `BattleScriptExec` (1 500/1 500), mutation-tested; every distinct retail ATTACK instruction (204 × 30 states). Only the BSC_GetValue banks the retail formulas use are modelled (0/1/2 plain params/3/5) |
| Enemy AI selection | HIGH (2026-09-21) | HIGH (disasm) | LOW placeholder | script id = monster id (`SetBtlEnemyParam`); Goblin / Magic Pot / prologue behave as known |
| ATB scheduler + status lifecycle (BattleScaduleMain pass, queues, gauges, battle start; poison/venom, regen, sap, doom, stop, sleep/paralysis recovery, petrification, confuse/berserk turns, timed expiry, KO wipe) | HIGH (2026-09-22) | HIGH (`ffd/battle/scheduler.py`, `status.py`) | LOW placeholder (fixed SPD) | **ARM oracle**: 8 routine cases incl. the whole `BattleScaduleMain` (3 000/3 000 each, 100 % model coverage, mutation-tested) + every retail monster (`corpus-status`); DamageActionExec/CheckCounter tick interaction ARM-probed. 0.10.0: CheckBattleEnd and the automatic actions run natively inside the pass (`sched`, `schedauto`). MEDIUM: battle-speed default |
| KO / death scripts / revival / battle result (DamageActionExec commit, ReflectionDamage apply, DeadBtlCharacter, ReturnBtlCharacter, ClearCommand, ResetAction, CheckBattleEnd, END_ACTION, drops) | HIGH (2026-09-22) | HIGH (`ffd/battle/death.py`) | — (FFSmith: HP ≤ 0 = dead placeholder) | **ARM oracle**: 13 routine cases with the callee chains native (1 500/1 500), mutation-tested; retail census of hooks / flags / revival spells. the death / revival action bodies are ARM-verified 2026-09-28 (§8.9.8); MEDIUM: BattleScaduleWin/Lose/End internals |
| Automatic actions (Confuse, Berserk, AI guests) + target modes | HIGH (2026-09-22) | HIGH (`ffd/battle/auto.py`) | — | **ARM oracle**: `autoplayer`, `autoenemy`, `setcmd`, `tgtbuf`, `tgtlist`, `schedauto` (1 500/1 500), mutation-tested with boundary generators. ChrActionStart / ChrActionAttack sequencing ARM-verified 2026-09-28 (§8.9) |
| **Action layer** (ChrActionExec dispatch, ChrActionStart pass loop, ChrActionAttack swings, ChrActionMagic → MagicUse → PlayMagicEffect, EneActionStart → ChrActionEnd, the death / transform / swap / explosion actions, Backup, counter stance, Cover, Reflect, Runic) | HIGH (2026-09-28) | HIGH (`ffd/battle/action.py`, ≈ 90 % covered) | — (FFSmith: approximated action flow) | **whole-action ARM oracle**: synthetic battles run frame by frame through the original `BattleScadule` with every gameplay routine native and only presentation stubbed — actor bytes, member records, target / resolved / alternate lists, BSC frames, pending table, RNG draws and presentation call order all byte-exact (500+ cases, 11 scenario kinds); mutation-tested. MEDIUM: Fusion (not modelled), chain explosion (unused) |
| **Escape / Run + encounter initiative** (CheckEscape, IsEscapeOK, IsChrAction, IsBtlWait, BattleScaduleEscape, InitBtlStatus) | HIGH (2026-09-28) | HIGH (`ffd/battle/escape.py`, 89 % covered) | LOW placeholder (FFSmith: 50 % coin flip) | **ARM oracle**: the `escape` / `phase5` / `init` scenario kinds drive `CheckEscape → IsBtlWait → BattleScadule` frame by frame with a scripted button pattern; mutation-tested (87 % killed, survivors equivalent/unreachable); retail census of the escape scripts and no-escape sources |
| Frame driver (BattleScadule, CheckActionWait, StartBattleScript, SetStartAction; sequence numbers) | HIGH (2026-09-22) | HIGH (`ffd/battle/scheduler.py`) | — | **ARM oracle**: `scadule`, `actwait`, `startscript`, `startaction` (1 500/1 500). ChrActionExec / BattleScriptExec stubbed in `scadule`; both run natively in the whole-action oracle since 2026-09-28 |
| Item use-effect link + heal amount | HIGH / HIGH (2026-09-21) | HIGH (`decode_item_body.use_magic` + `ffd.battle`) | approximated (desc text) | ARM CalcMagicDmg/CalcMagicHpDamage + retail: Potion 100 … Dry Ether 150 |
| Battle command menu, Memorandom, command sub-lists, Recollect Memory pool | HIGH (2026-09-22) | HIGH (`ffd/battle/commands.py`) | — | **ARM oracle** `tools/command_oracle.py`: 10 routine families byte-exact at 1 500 states each, mutation-tested; retail command/ability/job/item tables; static Memory census. MEDIUM: Memory-screen press rules, ClearCommand mask, member +0xac writer (none found) |
| Equipment rules, Optimal, equipment list, Equip screen (`MenuClass::IsEquip` … `EquipFunc`) | HIGH (2026-10-13) | HIGH (`ffd/menus/equip.py`) | HIGH (FFSmith 0.7.0 `src/core/equip.*`, vectors replayed) | **ARM oracle** `tools/menu_oracle.py`: 18 families byte-exact at 400 states; the battle Equip list and the Ability-screen hand-off DEC |
| `layout.dat` (menu element table) | HIGH (2026-10-13) | HIGH (`ffd/ui/layout.py`) | — | `DrawLayoutData` / `GetLayoutParam` decompile + retail parse (467 / 558 records); per-screen record ranges open |
| Shops, money, bag (buy / sell rules, op 0x4f) | HIGH (2026-09-22) | HIGH (`ffd/shops/`) | — | **ARM oracle** `tools/shop_oracle.py`: 12 routine families byte-exact at 1 500 states, mutation-tested; static census of 190 op-0x4f blocks (104 shops); retail item/magic prices. MEDIUM: item flags bit3/bit4 names (code + distribution) |
| Original save.bin | — | — | n/a | open |
| FSAV/SST (engine-own) | n/a | n/a | HIGH | round-trips + independent parser |
| cpk→mc mapping | empirical | HIGH (tooling) | n/a | SAD + human overrides |
| Mobile→Android converters | n/a (tooling) | HIGH | n/a | eyeball-verified output |
| Mobile runtime (JVM oracle, 2026-10-05) | HIGH | HIGH | n/a | **JVM oracle** on the user's jar: Rand, boot tables, saves, SetJobStatus, AddAp, 8 battle routines, map loader, event dispatcher data/flow ops, sysmes — bit-exact (`formats/mobile_runtime.md`) |
| Mobile event opcode table | HIGH | HIGH | n/a | jar dispatcher read op by op + every retail command length (`ffd/mobile/events.py`) |
| Mobile battle scripts (bsc.dat) | HIGH (lengths) | HIGH | n/a | jar VM operand reads; all retail scripts decode on boundaries (`ffd/mobile/bsc.py`) |
| Mobile ↔ Android battle / field-VM deltas | HIGH | HIGH | n/a | differential of jar-verified vs ARM-verified models, shared RNG (`ffd/mobile/xplat.py`) |
| Mobile critical hit / ATB / InitBtlStatus | MEDIUM | — | n/a | jar decompile read; not executed |
| Mobile picture packs (ic / GIF / BMP, palettes, bip groups) | HIGH | HIGH | n/a | **JVM oracle `images`: 4 756 pictures pixel-exact** (`formats/mobile_graphics.md`) |
| Mobile animation format `class_18` / battle backgrounds | HIGH | HIGH | n/a | parse/clock/draw read from the jar; **`bganm` 83 backgrounds pixel-exact**; btlanm parses (not rendered against the jar) |
| Mobile `btlefc.dat` / battle-effect engine | HIGH | HIGH | n/a | **JVM oracle `effects`: 6 176 runs, 128 488 frames pixel-exact** (`formats/mobile_effects.md`) |
| Android `btlefc_sp` / `btlanm_sp` writing | HIGH (bytes) | HIGH | n/a | every retail record rebuilds byte-identically (`ffd/effects/archive.py`) |
| Mobile → Android effect conversion | MEDIUM | MEDIUM | n/a | Android effect model vs Mobile model at 2×: 1 501 / 1 531 effects of all five chapters match (rest: weapon / after-image layers, one frame the jar cannot draw); not yet run in the game (M10) |
| Mobile → Android weapon art (pictures, swing animations, swing effects) | MEDIUM | MEDIUM | n/a | Android effect model with the item's Android picture vs Mobile model holding the item: 54 runs over the 35 convertible swing effects of Gladiator Hall, 0 differing pixels (`tests/test_weapon_port.py`); not yet run in the game (M10) |
| Mobile → Android battle UI (digits, cursors, status icons / overlays, window / gauge frames) | MEDIUM | MEDIUM | n/a | status overlays: Android animation model vs the jar's drawing at 2×, 11 × 24 frames, 0 differing pixels; pieces painted into the rectangles the decompile reads (MEDIUM); not yet run in the game (M10) |
| Party battle animations (`btlanm` / `btlanm_sp` bank 0, job-sheet pairing) | HIGH (data) | HIGH | n/a | records pair key for key; job / member / sheet pairing from both job tables and chara_set; `ReadBtlPlayerModel` / `LoadCharaImage` read from the decompile (MEDIUM) |
| Mobile → Android job sheets (derived `character_battle(_menu).json`) | MEDIUM | MEDIUM | n/a | Android animation model over converted sheets vs the jar's drawing at 2×: 110 sheets × 22 keys of all six chapters, only the KO pose and (on half the sheets) the first walk frame differ; not yet run in the game (M10) |
| ICP header (logical size, marker pixel) | HIGH | HIGH | n/a | census of 1 798 retail ICPs + FFSeraph's engine reading; encoder fixed (contradictions #60) |
| Mobile → Android ports (`ffd/ports`) | n/a (tooling) | HIGH (files) | n/a | containers verified by two decoders and OBB read-back; in-game placement eyeball-verified (M8) |
