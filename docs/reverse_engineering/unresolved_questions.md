# Unresolved Questions

*Audit 2026-06-10; updated 2026-09-21 (battle scripts; job/AP/ability progression; battle resolution); 2026-09-22 (Memorandom / Recollect; shops). The honest list. Grouped by blast radius. (E) = blocks engine milestones, (T) = toolkit/format completeness, (M) = modding.*

## High value

1. ~~(E) `0x50 ScriptEncount` semantics~~ **RESOLVED 2026-06-10** (see discoveries log / formats/battles.md). ~~Residue: `bsc.dat` battle-script VM~~ **RESOLVED 2026-09-21** (`formats/battle_scripts.md`); ~~per-formation loss handling~~ **RESOLVED 2026-09-21** (scripts set result bit 8/9 + `F0`). Still open: the battle-condition flag table values (DAT_00418f94).
1b. (E) **Battle-script residue** (`battle_scripts.md` §9): `0x66`/`0x1d`/`0xe6`/F3–F7 meanings; effect ids ↔ `btlefc_sp.dat`; per-ability bank-1 walkthroughs. ~~`ATTACK_MODS` bytes `+0xac`/`+0xb0`; status-word bit names~~ **RESOLVED 2026-09-21**: +0xac/+0xb0 are the element / race-killer overrides, `BSC_SetAttackStatus` bits are mapped, the status word is named (`battle_resolution.md` §2).
1c. (E) **Battle-resolution residue** (`battle_resolution.md` §13): ~~the per-frame consumers of the timers (ATB speed factor, poison/regen/sap ticks, doom countdown, sleep/paralysis wear-off)~~ **RESOLVED 2026-09-22 (ARM, §8.5)**; names of status bit15, timed bits 14/15, state bits 10/11/20/23/24/28, act bit26, result bit31's writer; `CalcNormalMagicAttackDmg` (BSC ATTACK sub-ops 1/2), `CalcBattleFieldParam` (songs), Fusion, steal; command-record target class ↔ `SetAtkTargetBuf` class.
2. (E) **`SetJobStatus` stat derivation** — ~~base + job + level~~ **RESOLVED 2026-09-21 (ARM-verified)**: fixed-point `max(1, row·256·growth%/100)` + the chara_set flat bonuses ×256 + **+1 % per current-job level**, clamped 9999/999/255 (`progression.job_status_values`). ~~Still open: the equipment / passive-ability additions in `SetMemberEquipStatus` and how member stats become BTLACT A/W/D~~ **RESOLVED 2026-09-21 (ARM)**: `ffd.battle.derive.member_equip_status` / `member_to_btlact` (`battle_resolution.md` §4).
3. (E) **Original RNG + turn scheduler** — Mobile = `java.util.Random`. Android: `GameClass::Rand(n)` (c:162493) = `(GetRand() & 0x7fffffff) % n` (0 for n = 0); `GetRand` = libc `rand()` after a lazy `srand(clock ms)` (HIGH; also in FFSeraph's ledger) — i.e. bionic `random()`; the exact bionic generator is not yet pinned, and the seed is wall-clock, so bit-exact replay is neither possible nor needed. Scheduler: ~~call order documented; ATB gauge formula MEDIUM~~ **RESOLVED 2026-09-22 (ARM)** — `BattleScaduleMain` runs natively in the oracle and is modelled (`ffd/battle/scheduler.py`, `battle_resolution.md` §8.5): gauge `+0x408 += max(0, speed·side%/100 + speed)` with speed = `BTLACT+0x138`, threshold `+0x40c = CalcMyTimer·delay%/100`, enemy charge `time_unit/8`, menu / command rings, hold rule, battle-start gauges; `time_unit` = {60,76,90,100,112,124}[battle-speed setting]. Still open: the setting's default, and the frame rate (the model counts passes). Blocks any trace-level battle/encounter match — now the *last* blocker for exact encounter reproduction, since the roll formula itself is decoded.
4. ~~(T/E) **Random-encounter roll**~~ **RESOLVED 2026-08-07** — it runs in **common event 262 (boot 4)**, not engine C. Base chance `encount_ratio/255` per step, doubling per step past `255/encount_ratio` (cap ×256), 5-step grace, rate-weighted area pick (see `formats/battles.md`). Residue: the exact indirection operands of the `rand` ScriptIf (mask 0x04), what subroutines 2/3 of event 262 do, and whether floor-attr 15 feeds the gate at block 17 (`map(1,0)` = `FieldClass+0xdc31`). FFSmith's `--encounters` approximation is now replaceable.
5. (T) **Android map mc_id 27% tail** — which side is right where engine parse and overrides disagree; meaning of bucket bytes chunk[18]/chunk[5].
6. (T/M) **Remaining body maps** — monster body is now **fully mapped except b[1, 33, 35, 36, 38, 42, 60, 62]** (battles.md). The suspected-drops tail was confirmed 2026-08-07: b[46] drop rate/255, b[47]/b[50] common/rare weights, b[48]/b[51] item ids, b[53] steal rate, b[54] steal item, b[56]/b[58]/b[59] battle model. Still open: b[16/17/22/23/26/28] and element groups b[29..32]. **Resolved 2026-06-13:** magic body (mp/power/type/element/formula — jobs.md) and the job growth multipliers (HP%/MP%/stat% = body[9]/[10]/[11..15]). ~~Still open: the rest of the job 126-byte tail (ability-learn lists, equip/element flags)~~ **RESOLVED 2026-09-21** — every job body byte is mapped (`job_progression.md` §1.1). ~~Item use-effect magnitude~~ **RESOLVED 2026-09-21 (HIGH)**: body[9..10] → magic; formula 6 `factor × power`, no scaling (`battle_resolution.md` §7.6). ~~Physical hit roll reads a stat labelled MDEF~~ **RESOLVED 2026-09-21**: the label was wrong — +0x5c / body[19] is EVA (contradictions #18–#19). Monster body bytes 15–45 and 60–63 are now all named (§3.3); open: b[1] and the drop-table tail's two unused bytes.

2b. (E) **Job/ability progression residue** (`job_progression.md` §12): ability `flags130` bit1 (guest innates 102–107) and job flags bit1 exact meaning; job gfx bytes b1–b4; a writer of member `+0xac` (command-slot disable bits; only zeroed — was mislabelled `+0x22c`); ~~the Memorandom-mode trigger~~ **RESOLVED 2026-09-22** (command flags bit10 = retail command 34; `battle_resolution.md` §10.3; Recollect = Memory stat pool, §10.4); where item 440 (Secret Memory) is obtained; whether all-master (Jobless +2 slots) is reachable in retail — static JP supply (≈110 Light / ≈96 Dark per hero) is below the 204 needed; save offsets of the member job fields against a real `save.bin`. Mobile's learning code (Java) not yet read (data layout already matches).

2d. ~~(E) **BSC ATTACK sub-ops 1/2** (enemy/summon normal-magic path)~~ **RESOLVED 2026-09-22** (`battle_resolution.md` §7.7, ARM end-to-end). Residue: the leave-1-HP sign quirk of `CalcNormalMagicAttackDmg` has no known retail trigger; BSC_GetValue banks 4/6 and params outside the plain-field set are not modelled (retail ATK_FORMULA does not use them).
2c. ~~(E) **Shops / purchase flow**~~ **RESOLVED 2026-09-22** (`formats/shops.md`, ARM-verified). Residue: magic-shop cursor animation loop (UI), how type-0x19 key items are tracked outside the bag, title message ids → strings.

## Medium

7. (E) **Per-map wrap flags** — where in the chunk header; needed for world-map edge wrap (CheckMovePass modulo path is decoded, its trigger flags' storage isn't).
8. (E) **Boot conditions 2/3** exact trigger types; common parallels 0x102/0x105/0x106 behavior; page register (`+0xe474`) full semantics; script timer ticking model; `0x32` exact tick rate (frames assumed). ~~NPC *autonomous* wander (`MoveCharaAuto` + the chara `pattern` field)~~ **RESOLVED 2026-07-11** — decoded + implemented (`formats/events.md` "NPC auto-wander"; FFSmith 0.3.0 `Field::tickWander`, toolkit 0.9.0 FFM6). Still open within it: the face-command duration and the exact CheckMovePass chara-flag gates (`+0x48` bits 0xc40).
9. (E) **Choice-line text source** (option value = msg id works empirically — confirm).
10. (E) **Original save format** (`save.bin`, 15 KB/slot) — entirely undecoded (saves.md).
11. (T) **Map layer attribute planes** (flag_a/flag_b payloads) — skipped, never decoded.
12. (T) **capk word B** (u24 per chip) and floor-attr values 1/8/12/15.
13. (T) **ICP unknown header fields + variant-prefix tail**; what writes/reads unk1/unk2 engine-side.
14. (T) **MFi v5 `trac` event stream** — blocks MFi→MIDI.
15. (E) **Timing model** — is the original frame-locked at a fixed Hz? Movement speed/anim speed never trace-verified.
16. (T) **Mobile collision source** — where Mobile stores chip passability (capk equivalent).

## Low / curiosity

17. Why the Android OBB ships unused Mobile-format assets (`Mobile_Assets_In_Android_Version_unused`).
18. `battle_bg_water` and the two unnamed map-header u8s' runtime use.
19. Android `snd1_*` bank contents/role.
20. Message control codes inventory (color/pause escapes).
21. The 8 undumped Mobile chapters — external (lost media), not an RE question per se, but caps Mobile coverage.

## Standing method note

Every answer should land as: decompilation citation → toolkit parser/bake → engine consumption → self-test — in that order (the symbiosis loop). Questions resolved only in chat/memory rot; resolve them into this tree.
