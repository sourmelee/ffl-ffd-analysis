# Behaviour: battle action resolution (hit, damage, status, death, counter)

[Documentation home](../README.md) · [Section index](README.md)

*Decoded 2026-09-21; audit snapshot 2026-11-19 (ARM-verified magic-use gate, c:71385). Historical milestones: toolkit 0.9.4; §10 command menu / Memorandom / Recollect 2026-09-22, 0.9.5; §7.7 battle-script attacks 2026-09-22, 0.9.7; §8.5 status lifecycle and the scheduler 2026-09-22, 0.9.8; §8.6 KO / death scripts / revival / battle result, §8.7 Confuse / Berserk automatic actions and §8.8 the frame driver 2026-09-22, **0.10.0**. Executable model: `ffd/battle/` (`actor.py` structs + field catalog, `physical.py`, `magic.py`, `status.py`, `derive.py`, `commands.py`, `script_attack.py`, `scheduler.py`, `death.py`, `auto.py`). ARM oracle: `tools/battle_oracle.py` on the reusable `tools/arm_harness.py` (see `docs/development/arm_oracle.md`). Tests: `tests/test_battle.py` (+ `tests/fixtures/battle_oracle_vectors.json`: 794 routine vectors of 65 routine families, 24 SetMemberEquipStatus vectors and 18 loader vectors — synthetic inputs, outputs of the original ARM code, no game data).*

This is the implementation spec for FFSmith / FFSeraph. It covers the chain

```
command record / BSC ATTACK op ─► act/state flag words ─► target list (class, random pick, cover, reflect)
   ─► per target: hit roll ─► damage formula (physical | magic formula 1-8) ─► element · race · status ·
      side modifiers ─► PENDING deltas (+0xc8 HP, +0xd0 MP, +0xd8 remove, +0xe0 add, +0xe8 timed)
   ─► DamageActionExec: pending → committed, result flags, counter eligibility
   ─► ReflectionDamageOne: HP/MP applied, ClsStatus, AddStatus, SetMagicStatus, barrier, death/revival
   ─► CheckCounter: player counter % (50 % damage) / enemy on-hit BSC scripts
```

**Evidence key.** `fx:N` = line in `Decomp/Functions/libjniproxy_c.c`; VAs are ELF addresses in the verified `libjniproxy.so` (SHA-256 `4c6dec4c…93e`, Ghidra = VA + 0x100000). **ARM** = the original routine was executed under Unicorn and matches the Python model byte-for-byte on the whole actor image, the return value, the number of RNG draws and the sequence of calls into out-of-scope routines — 3 000 random states per routine during development, 40–60 per routine in the test suite, plus the exported vectors. **DATA** = checked on the full retail table (645 monsters, 640 items, 512 spells). Confidence: **HIGH / MEDIUM / LOW**.

**The model is the spec.** Every formula below is a summary; where prose and `ffd/battle/*.py` disagree, the code (which the ARM agrees with) wins. All arithmetic is C `int`: `/` truncates toward zero, `>>` is arithmetic, products wrap at 32 bits. `Rand(n) = (rand() & 0x7fffffff) % n`, and `Rand(0) = 0` **without** consuming a draw.

---

## 1. Resolving the MDEF contradiction (HIGH, ARM + DATA)

The physical hit roll reads BTLACT `+0x5c`. The old `Engine/docs/BTLACT_MAP.md` called `+0x5c` "magic defense" and `+0x60` "evade", and `battles.md` called monster `body[19]` MDEF and `body[20]` evade. **Both were wrong; the names, not the code, were at fault.** The full write → read chain:

| stat | item body | item struct | MEMBER_STATUS | monster body → struct | BTLACT | read by |
|---|---|---|---|---|---|---|
| DEF | armour [32] | +0x38 | +0x214 | [18] → +0x1c | **+0x58** | CalcPhysicAttackDmg (`DEF<<6` subtracted) |
| **EVA** | armour **[33]** (shields 30–45) | +0x3a | +0x218 | **[19]** → +0x1d | **+0x5c** | **IsPhysicAttackHit**, SetNormalPhysicAttack |
| **MDEF** | armour **[34]** (helms 5–15, robes 11–25) | +0x3c | +0x21c | **[20]** → +0x1e | **+0x60** | CalcMagicDmg `×(255−MDEF)/255` |
| MEVA | armour [35] | +0x3e | +0x220 | [21] → +0x1f | +0x64 | IsMagicHit |
| weapon hit % | weapon [33] | +0x3a | +0x228+2h → +0x210 | [17] → +0x1b | +0x54 | IsPhysicAttackHit |

Evidence: the item / magic / monster loaders were run under the ARM oracle with every body byte walked (`battle_oracle.py probe-loaders`); `SetBtlEnemyParam` was run on a patterned monster struct; `SetMemberStatus`, `SetMemberEquipStatus`, `IsPhysicAttackHit`, `CalcMagicDmg`, `IsMagicHit` are ARM-matched. DATA: nonzero monster `body[19]` values are multiples of 5 in 85 % of monsters (like MEVA `body[21]`, 78 %) whereas DEF `body[18]` (40 %) and `body[20]` (49 %) are not — the evasion-type bytes are the "round percent" ones.

The same audit corrected the old stat-slot labels: **+0x40 = VIT, +0x44 = INT, +0x48 = MND, +0x68 = SPD** (old: "SPD-class", "VIT-class", "INT-class", "MND-class"), +0x54 = hit % (old "attack count"), +0x140 = attack factor (old "hit-count"). Consequences fixed in 0.9.4: the FFSmith bake now feeds `body[19]` to the FMN2 *eva* field and `body[20]` to *mdef* (layout unchanged); `decode_monster_body` gained the named combat block. See `contradictions.md`.

---

## 2. State

### 2.1 BTLACT fields used by resolution (0x840 bytes, `BattleClass + 0x1a8 + slot·0x840`, slots 0–4 party, 5–12 enemies)

The machine-readable catalog with per-field confidence and evidence is `ffd.battle.actor.BTLACT_CATALOG`. Summary:

| off | name | meaning | conf |
|---|---|---|---|
| +0x000 | present | actor exists | HIGH |
| +0x004 | party_slot | slot index (IsBothHand key; identity in lists) | HIGH |
| +0x008 | member* | → MEMBER_STATUS (party) | HIGH |
| +0x010 / +0x014 / +0x018 | member_id / side / script id | side 0 party, 1 enemy | HIGH |
| +0x028 | level | member +0x114 + 1; monster body[0] | HIGH |
| +0x02c / +0x030 / +0x034 / +0x038 | max HP / HP / max MP / MP | enemy MP = HP/8 | HIGH |
| +0x03c / +0x040 / +0x044 / +0x048 / +0x068 | STR / VIT / INT / MND / SPD | party: member totals through CalcParamLimitAdjust (>99 counts half); enemy STR = VIT = level, INT = MND = body[26], SPD = body[24] + Rand(body[25]−body[24]+1) | HIGH |
| +0x04c | weapon_atk (W) | party member +0x20c; enemy body[15] | HIGH |
| +0x050 | enemy_power | enemy body[16]; physical power = `v<<6` | HIGH |
| +0x054 / +0x058 / +0x05c / +0x060 / +0x064 | hit % / DEF / EVA / MDEF / MEVA | §1 | HIGH |
| +0x06c | attack element | weapon element (member +0x244) | HIGH |
| +0x070 / +0x074 / +0x078 / +0x07c | element weak / half / null / absorb | | HIGH |
| +0x080 / +0x084 / +0x088 | race-killer (attacker) / race (target; bit7 = undead) / race-resist | | HIGH |
| +0x08c / +0x090 | on-hit status mask / chance | weapon body[25..26] / [27]; enemy body[33..35] | HIGH |
| +0x094 / +0x098 / +0x09c | status immunity / timed immunity / auto timed statuses | party timed immunity always 0 | HIGH |
| +0x0a0 | row | 1 = back row | HIGH (member +0x134) |
| +0x0a4 | **boss class** (was "airborne flags" — contradictions.md) | enemy body[27] & 6: bit1 mini-boss (104 monsters), bit2 boss (92: boss death action 0x19); either bit: act-bit13 attacks and spells without target flag bit3 miss | HIGH (write, DATA + 3 consumers) |
| +0x0a8 | dmg_rate | % applied to every damage this actor deals (100; counterattacks 50) | HIGH |
| +0x0ac / +0x0b0 | element / race override | set by BSC ATTACK (0x6E) and cleared after | HIGH |
| +0x0b4 | **status word** | §2.4 | HIGH |
| +0x0b8 | **state word** (timed statuses, transient) | §2.6 | HIGH/MED per bit |
| +0x0bc | **result word** | §2.8 | MED |
| +0x0c0 | **act word** (this action's flags) | §2.7 | HIGH/MED per bit |
| +0x0c4 | statuses this actor inflicted this action | | HIGH |
| +0x0c8 / +0x0cc | pending / committed HP delta (**negative = damage**) | | HIGH |
| +0x0d0 / +0x0d4 | pending / committed MP delta | | HIGH |
| +0x0d8 / +0x0dc | pending / committed status removal | | HIGH |
| +0x0e0 / +0x0e4 | pending / committed status addition | | HIGH |
| +0x0e8, +0x0ec + 4k | pending timed-status mask, time for bit k (k < 18) | | HIGH |
| +0x134 | barrier magic id (effect kind 4) | | HIGH |
| +0x138 | speed factor: 16, Haste 24, Slow 8 | ATB gauge step per scheduler pass (with side modifier k5); also the step of the poison / sleep / paralysis / petrify / Doom countdowns (§8.5) | HIGH (**ARM**) |
| +0x13c | next-turn delay %: 100, × magic +0x1e / 100 per spell; InitATBWait sets the gauge threshold to CalcMyTimer·this/100 and resets it to 100 | | HIGH (**ARM**) |
| +0x140 | attack factor: 32, up 40, down 24 (`dmg·f>>5`) | | HIGH |
| +0x144 | physical taken factor: 32, Protect 24, down 40 | | HIGH |
| +0x148 / +0x150 | physical / magic taken % (enemy body[22] / [23]; party 100) | | HIGH |
| +0x14c | magic taken factor: 32, Shell 24, down 40 (`·f/32`) | | HIGH |
| +0x154 / +0x158 | fixed-damage flag / value | returned by both damage routines | HIGH (read), LOW (writer) |
| +0x15c | both hands hold weapons | SetBtlEquipParam | HIGH |
| +0x160 / +0x164 / +0x168 / +0x16c / +0x170 | hand mode / hand item ids / hand item types | SetBtlEquipParam | HIGH |
| +0x174 / +0x178 / +0x17c | hand in use (−1 both) / hand index / weapon id in use | SetUseWeaponParam | HIGH |
| +0x1a4 / +0x1a8 / +0x1ac | display hit flags / element shown / times damaged | | MED |
| +0x19c | turns taken (BSC param 0; +1 when a player's queued command starts) | | HIGH (**ARM**) |
| +0x1b0 + 4·i | timers (i: 0 stop, 1 speed, 2 atk, 3 def, 4 mdef, 5 paralysis, 6/7 regen, 8/9 sap, 10 poison tick, 11 image, 12 reflect, 13/14 timed14/15, 15/16 doom, 17 petrify tick, 18 petrify count); consumers §8.5 | | HIGH (**ARM**) |
| +0x200 | charge damage % (state bit19) | | MED |
| +0x204 / +0x208 | boost A pair (act bit2): % on STR/VIT/INT/MND/SPD | | HIGH (use), MED (name) |
| +0x20c / +0x210, +0x214 / +0x218 | INT boost (act bit3), MND boost (act bit4) | | HIGH (use) |
| +0x21c | parry chance % (target act bit8) | | HIGH (use) |
| +0x220 / +0x224 / +0x228 | barrier mode (1 weak 2 half 3 null 4 absorb) / element mask / hits left | | HIGH |
| +0x22c / +0x230 / +0x234 | paralysis recovery accumulator / sleep check timer / sleep recovery accumulator (start −25 600) | AddStatus, CheckChrStatusInterval | HIGH (**ARM**) |
| +0x238 / +0x23c | Confuse / Berserk **turns left** (counted by InitATBWait) | AddStatus | HIGH (**ARM**) |
| +0x240 / +0x244 / +0x248 / +0x24c / +0x250 | boost B % for STR / VIT / INT / MND / SPD (state bit26) | | HIGH (use) |
| +0x258 / +0x25c | out / in damage % (act bit28) | | HIGH (use) |
| +0x408 / +0x40c | ATB gauge / threshold (`max(1, CalcMyTimer·+0x13c/100)`) | InitATBWait, BattleScaduleMain | HIGH (**ARM**) |
| +0x410 / +0x414 | enemy charge gauge / length (`time_unit/8`) | BattleScaduleMain | HIGH (**ARM**) |
| +0x46c / +0x468 / +0x470 | magic id in use / action type (2 item) / item id in use | | HIGH |
| +0x4f0 / +0x4f8 / +0x4fc | last attacker* / its command / its magic id (BSC IF_HIT_BY) | | HIGH |
| +0x630 / +0x631 / +0x632 / +0x634 | suppress end-of-hit flag / "leave 1 HP" / set-HP pending / value | | HIGH (use) |
| +0x174 (BSC) | set to −1 when a battle script starts for the actor (StartBattleScript) | | HIGH (**ARM**) |
| +0x2b4 | int[] the actor's command list (−1-terminated; CheckPlayerAutoCommand looks for the first command with default action 1) | | HIGH (**ARM**) |
| +0x418 / +0x41c / +0x420 | current command / pass index / pass count | | HIGH (**ARM**) |
| +0x434 + 4·pass | **target mode** per pass (SetAtkTargetBuf mode, §5; 2/4/5/6 from Confuse/Berserk) — not an "auto-action kind" | CheckEnemyAutoAction, turn start | HIGH (**ARM**) |
| +0x448 + 8·pass | chosen target* per pass | | HIGH (**ARM**) |
| +0x474 / +0x478 / +0x47c + 4·i / +0x490 / +0x4a0 | queued command / pass count / spell ids / target modes / chosen targets* (copied to +0x418.. when the turn starts) | SetCommand, CheckPlayerAutoCommand | HIGH (**ARM**) |
| +0x504 / +0x506 | acting (an action record is live) / counted in the wait counter BC+0x6ce8 | SetStartAction, ResetAction | HIGH (**ARM**) |
| +0x508 + 0x20·d | action stack record d: +0 action id, +4 sequence number, +8 step … | SetStartAction / SetPlayAction | HIGH (**ARM**) |
| +0x608 | action stack depth (−1 none) | | HIGH (**ARM**) |
| +0x628 | animated model (party always; monsters with model_sub > 0): death = clip 9 / action 0x18 | SetBtlEnemyParam / SetBtlPlayerModel | HIGH |
| +0x629 | "hurt" pose byte: 1 when a damage number starts, 0 at the apply step | DamageActionExec, ReflectionDamage | HIGH (**ARM**) |
| +0x62f | **no-death byte** (BSC flag 0x8000): DeadBtlCharacter does nothing, Sap leaves HP 0 alive | | HIGH (**ARM**) |
| +0x63c / +0x640 | screen position x / y (target-cursor order, §8.7) | | HIGH (**ARM**) |

Defaults after `BTLACT::Init` (ARM-extracted, `derive.INIT_DEFAULTS`): dmg_rate 100, +0x13c 100, attack/physical-taken/magic-taken factors 32, taken % 100/100, ids −1. SetBtlPlayerParam / SetBtlEnemyParam then set speed factor 16.

### 2.2 BattleClass fields

| off | meaning | conf |
|---|---|---|
| +0x11c + (side·6 + k)·4 | side modifiers %: k0 level, k1 / k2 HP / MP regen, k3 strength / weapon attack, k4 INT/MND, k5 speed — rebuilt by CalcBattleFieldParam from the singing actors (§8.13) | HIGH (ARM) |
| +0x160 … | second side table (songs with magic +0x42 bit11, e.g. Heroic Hymn), summed into the first (§8.13) | HIGH (ARM) |
| +0x154 / +0x158 / +0x15c | battlefield element / % / duration (CalcActivateParam from effect kind 5: element, power, factor·time_unit·16) | HIGH |
| +0x7de0 | time unit (timed-status durations are `t · time_unit`) | HIGH (use) |
| +0x7df0 | bit0 counter running, bit1 (effect kind 5 / item flag6), bit9 counter or script action (**no last-attacker stamp**: the target-copy prologue of §7.7 skips `+0x4f0/+0x4f8/+0x4fc`, ARM), **bit16 break damage limit** (+0x7df2 bit0) | HIGH (bit9 effect, bit16), MED |
| +0x7e8c | ATB base used by CalcMyTimer | HIGH (use) |
| +0x7e10 / +0x7e14 | gil / item taken by the last BSC `ATK_STEAL` (§7.7) | HIGH |
| +0x7e9c / +0x7ea0 | **resolved target list** (count / 13 pointers): the chosen targets with each reflected one (result bit2) replaced by its alternate; rebuilt by every SetTarget*/SetActionMagicAttack/SetTargetMagicDamage and BSC op 0xF5, iterated by BSC `ATK_FORMULA`/`ATK_STEAL` (§7.7) | HIGH (ARM) |
| +0x7f08 / +0x7f10 / +0x7f80 | target count / targets / alternates (cover, reflect) | HIGH |

### 2.3 Elements (HIGH, DATA + CalcElementPoint)

Bit 0 Fire, 1 Ice, 2 Thunder, **3 Dark, 4 Holy, 5 Wind**, 6 Earth, 7 Water. Evidence: every retail Fire/Blizzard/Thunder/Holy/Quake/Dark/Aero/Water-family spell and the three elemental shields (Flame/Ice/Thunder Shield absorb 1/2/4). The old toolkit labels (8 = Wind, 32 = Poison; `constants.ELEMENTS` order) were wrong and are fixed. Weapon element **bit 8 (0x100) = drain** (SetNormalPhysicAttack).

### 2.4 Status word `+0xb4` (HIGH — retail add/cure data + AddStatus/ClsStatus side effects)

| bit | status | evidence / behaviour |
|---|---|---|
| 0 | Poison | Poison spell; Antidote/Poisona 0x3; tick timer +0x1d8 = CalcMyTimer·5/4 |
| 1 | Venom | "猛毒" ability; setting it clears bit0 |
| 2 | Blind | Eye Drops; attacker hit chance halved; blind target's EVA/MEVA halved |
| 3 | Silence | Echo Herbs; blocks magic commands (command block masks); magic damage dealt halved; stops a song (state bit21) and Runic (act bit20) |
| 4 | Mini | Mallet; **toggles** (casting again cures); physical: target always hit, DEF 0, attack ×2 base; attacker deals 0 physical |
| 5 | Toad | Maiden's Kiss; toggles; as Mini, plus attacker's physical damage = 1 and magic damage 0; stops songs / Runic like Silence |
| 6 | Stone | Break; party: stays (ClsDeadChrStatus); enemy: HP 0 |
| 7 | KO | Death / Phoenix Down |
| 8 | Petrifying | beak / petrifying gaze; each application adds 5 to +0x1f8, stone above 19 (4 hits); Gold Needle removes 0x140 |
| 9 | Berserk | physical damage ×1.5; lasts 8 of its own turns (9 when self-inflicted), +0x23c; acts by itself (§8.5) |
| 10 | Confuse | lasts 8/9 + Rand(3) − 1 of its own turns (+0x238); physical damage ends it; acts by itself (§8.5) |
| 11 | Sleep | checked every ¼ turn (+0x230), MND-based wake roll (§8.5); physical damage wakes it |
| 12 | Paralyze | checked every ¼ turn (+0x1c4), VIT-based recovery roll (§8.5); damage does not end it |
| 13 | Float | set by timed bit0 (Feather Boots auto-status); attacks with act bit14 miss; not curable by Esuna/Remedy |
| 14 | Curse | Cross; physical and magic damage dealt halved; the cursed target's DEF is halved |
| 15 | (unnamed) | removed by Remedy (0xdf7f) but not Esuna (0x5f7f); AddStatus never sets it — LOW |

Note the sign-extension quirk: status masks are read as `s16`, so Remedy's 0xdf7f removes `0xffffdf7f` (bits 16–31 too).

### 2.5 Timed statuses (magic body[22..25] bit k, SetMagicStatus case k) — HIGH (DATA + ARM)

| k | status | SetMagicStatus effect (t = duration units; `T = t·time_unit`) |
|---|---|---|
| 0 | Float | status bit13 (never on actors with immunity bit13; never on enemies from spells) |
| 1 / 2 | Haste / Slow | speed factor 24 / 8, timer +0x1b4 = T (a longer timer only if already hasted/slowed) |
| 3 | Stop | state bit1, timer +0x1b0 = max(old, T), clears command/guard, parry stance |
| 4 | Regen | state bit7, +0x1c8 = time_unit, +0x1cc = t |
| 5 | Sap (Bio/slip) | state bit6, +0x1d0 = time_unit·16/6, +0x1d4 = t |
| 6 / 7 | Attack up / down | attack factor 40 / 24, timer +0x1b8 |
| 8 / 9 | Protect / defence down | physical taken 24 / 40, timer +0x1bc |
| 10 / 11 | Shell / magic-defence down | magic taken 24 / 40, timer +0x1c0 |
| 12 | Image | state bit2, count +0x1dc = min(2, t); each physical hit consumes one |
| 13 | Reflect | state bit5, timer +0x1e0 |
| 14 | (timed14) | state bit3: physical attacks auto-miss; timer +0x1e4 — name LOW |
| 15 | (timed15) | state bit4: magic misses unless magic flags bit7; timer +0x1e8 — name LOW |
| 16 | ATB reset | lands iff Rand(100) ≤ t; clears command/guard/boost states, InitATBWait |
| 17 | Doom | state bit0, counter +0x1f0 = min(99, t), tick +0x1ec = time_unit·32/5; an existing lower counter is kept |

Queueing (SetMagicDamage/CalcMagicStatus): skipped if `timed_immune` bit k; the time is **halved (toward 0) when the spell has ≥ 2 live targets**, except Doom. Accessories confirm the bits: Feather Boots 0x1, Hermes Sandals 0x2, Protect Ring 0x100, Shell Ring 0x400, Reflect Ring 0x2000, Regen Ring 0x10. Auto statuses (+0x9c) are re-applied with t = 10 at battle start (SetBtlEnemyParam), **after every damage application** (ReflectionDamageOne), **on every scheduler pass** (CheckChrStatusInterval) and at KO (ClsDeadChrStatus) — so they never run out. How each timer runs down and ends: §8.5.

### 2.6 State word `+0xb8`

bit0 Doom · 1 Stop · 2 Image · 3 timed14 (physical auto-miss) · 4 timed15 (magic miss) · 5 Reflect · 6 Sap · 7 Regen · 10/11 off-field (not targetable; excluded from multi-target counts; IsMagicHit miss) · 13 **sure hit** (critical / BSC) · 14 **ignore defence** (physical DEF/VIT/taken; magic MDEF/Shell/INT+MND) · 15 no row penalty · 16 status lock (no status can be added; enemy spawn flag bit1) · 19 **charge**: damage × +0x200 % once (consumed → act bit31) and own DEF halved · 20 damage halved (physical and magic) · 21 **singing** (effect-kind-3 song active, song id in +0x500; Silence/Toad stop it) · 22 element barrier active · 23 cleared by Stop · 24 immune to HP damage · 25 **decoy** (always picked by random targeting) · 26 boost B block · 28 cleared with the song by Silence/Toad · 29 **HP ≤ max/8** (enables Cover). Named bits HIGH where the table in §2.5 names them, the rest MEDIUM (usage only).

### 2.7 Act word `+0xc0` (per action)

bit0/1 enemy has no gil / nothing to steal · 2 boost A · 3 INT boost · 4 MND boost · **5 MP damage** · **6 heal** · **7 drain** · 8 parry stance · **9 running its death script** (§8.6) · **10 critical ×1.5** · **11 may critical** · **12 weapon on-hit status** · **13 fails on boss-class targets** (`+0xa4` ≠ 0; retail: Vacuum Wave, Malediction, Dark Judgment — the old "ground attack / airborne" reading is withdrawn) · **14 misses Float** · **15 weapon specials** (heal/drain weapons, HP absorb) · 16/17 weapon drain / heal (from item flags 12/11) · **18 use the override element only** · **19 self-destructed: no rewards** (ActionMyExprosion; DeadBtlCharacter skips AddEnemyDropData) · 20 Runic stance (absorbs spells with magic flags bit9; name MEDIUM — the Runic command 39 exists) · 25 no random spread · 26 (Attack command flag 6, use open) · 27 fusion invoked · 28 damage-% modifiers (+0x258 out / +0x25c in) · 29/30 Memorandom · 31 charge consumed. HIGH for the bold bits (consumers ARM-verified), MEDIUM otherwise.

**Who sets them.** Command record flags (+0x24, body[17..18]) in `ChrActionStart` (fx:87742): bit12 → act 11, bit13 → act 12, bit14 → act 15, bit15 → act 18, bit6 → act 26. The Attack command (id 1) carries 0x7041 → may crit, weapon on-hit status, weapon specials. BSC ATTACK ops call `BSC_SetAttackStatus(flags)`: bit0 → state 13, bit1 → state 14, bit2 → state 15, bit3 → act 5, bit4 → act 6, bit5 → act 7, bit6 → act 11, bit7 → act 12, bit8 → act 13, bit9 → act 14, bit10 → act 15, bit11 → act 18, bit12 clears act 11 (**ARM**, case `atkstat`). `BSC_ClearAttackStatus`: state &= 0xffff1fff, act &= 0xfffb071f; ATTACK sub-ops 0–2 run it after the attack together with dmg_rate 100 and overrides 0 (§7.7). Magic flags (+0x42): bit4 → state 14, bit5 → act 25, bit10 → state 15 (CalcMagicDmg).

### 2.8 Result word `+0xbc` (MEDIUM unless noted)

bit0 hit / bit1 miss / bit2 reflected (HIGH) · bit3 HP down, bit4 HP change, bit5 MP change (0x19 / 0x11 / 0x29 / 0x21 patterns, HIGH) · bit6 status removed · bit7 status added · bit8 timed status · bit10 part of this damage phase (apply) · **bit11 no number shown** (DamageActionExec skips the actor's display; death scripts set it for silent kills) · bit12 barrier used · bit13 no back-row penalty (enemy flag) · bit14 model change (mini/toad; also "roster changed" for SetEnemyTransformStatus) · **bit16 cut down** (BSC flag 0x2010 — Odin, Iai, Zantetsusen, Nil: ReflectionDamageOne kills whatever the HP, death action 0x1b) · **bit17 drained** (Sap took the last HP: death action 0x17, message 0x10e) · **bit18 fled** (BSC flag 0x2012, 23 retail scripts: no rewards, plain death action) · **ATB state (ARM, §8.5): bit19 in the menu queue (player waiting for a command), bit20 charging (monsters after their gauge; anyone after SetCommand), bit21 ready (in the command queue)**, cleared by InitATBWait · bit25 turn started · **bit23 counter-eligible** · **bit24 is a counterattack** (no crits) · **bit26 spawned dead** (reserve monster of the formation, SetBtlEnemyParam param 5 bit0: KO + hidden until magic special 12 / EneActionSwap bring it in) · bit27 forced/scripted action (no cover, no crit, no HP absorb) · **bit28 death script pending** (§8.6) · bit29 end-of-hit marker · bit30 ATB reset landed · **bit31 revival to full HP** (ClsStatus; no native writer — only BSC flag 0x201F, which no retail script uses).

---

## 3. Tables (full body maps, ARM loader probe — HIGH)

### 3.1 Item body (54 B) → struct (0x60 B at `GameClass + 0x25380 + id·0x60`)

| body | struct | meaning |
|---|---|---|
| 0 | +0x10 | type: 1–15 weapons, 0x10 shield, 0x11–0x17 armour, 0/0x18/0x19 no stats |
| 1–4 BE | +0x14 | price |
| 5 | +0x18 | use category (menu/AI: 1 HP, 2 MP, 3 both, 4 all, 5 revive, 6 cure) |
| 6 | +0x19 | ability id |
| 9–10 BE | +0x1c | **use magic id** (item use executes this spell) |
| 11 | +0x1e | item power (stat for formula 1/2 spells cast from an item) |
| 12 | +0x1f | menu target class when used (`SelectItem` → `StartSelectTarget`; 5 single, 2 Last Elixir) — MEDIUM (menu class numbering) |
| 15–16 / 17–18 BE | +0x22 / +0x24 | magic id for action types 3 / 4 |
| 19–20 BE | +0x26 | flags: bit1 two-handable, bit2 dual-wieldable, bit5 ranged (no back-row penalty for the swing), bit6 (item use) BC+0x7df0 bit1, bit11 heal on hit, bit12 drain on hit, bit13 wearer has no back-row penalty, bit14 wearer draws random targets (50 %), bit15 wearer breaks the damage limit |
| **21** | **+0x28 and +0x29** | weapon element **and** armour weakness — the loader writes the same byte twice (ARM-confirmed; not a decompiler artifact) |
| 22 / 23 / 24 | +0x2a / +0x2b / +0x2c | armour half / null / absorb |
| 25–26 BE | +0x2e | weapon on-hit status mask / armour status immunity |
| 27 | +0x30 | weapon on-hit chance |
| 28 | +0x31 | weapon race-killer / armour race-resist |
| 29–31 | +0x34 | auto timed statuses (BE b29..30 · b31<<16) |
| 32 / 33 / 34 / 35 | +0x38 / +0x3a / +0x3c / +0x3e | ATK or DEF / hit % or EVA / MDEF / MEVA |
| 36–40 (s8) | +0x40..+0x48 | STR, SPD, VIT, INT, MND bonus |
| 41 / 42 | +0x4a / +0x4c | member modifier type / value (types 26/27 take max, others add) |
| 48–49 BE, 50 (s8) | +0x58, +0x5a | (open) |
| 51–53 | +0x5c | job mask |

### 3.2 Magic body (54 B) → MGC_DATA (0x58 B at `*(GameClass+0x343c0) + id·0x58`)

| body | struct | meaning |
|---|---|---|
| 0 / 1 | +0x10 / +0x11 | category (1 white, 2 black, 3 summon, 0 item, 17 enemy…) / level |
| 7 / 8 | +0x19 / +0x1a | MP cost / hit % |
| 13 | +0x20 | target flags (bit3: works on boss-class targets, +0xa4 ≠ 0; 11 retail spells lack it: Mini, Toad, Teleport, Tornado, …) |
| 14 | +0x44 | menu target class (as item body[12]) |
| 15 | +0x22 | effect kind: 1 HP, 2 MP, 3 field parameter, 4 element barrier, 5 battlefield element |
| 16 | +0x24 | mode: 1 damage, 2 recovery, 3 set to value, 4 caster-side; 5–8 barrier type |
| 17 | +0x26 | 2 = formulas 3–5 use the target's HP |
| 18 / 19 / 20 | +0x28 / +0x2a / +0x2c | formula / power / factor |
| 21 | +0x2e | field-parameter mask |
| 22–25 BE | +0x38 | timed-status mask (§2.5) |
| 26 / 27 | +0x32 / +0x34 | timed duration / special (1 HP full, 2 MP full, 3 both, 4 dispel, 5 forced status) |
| 28–29 BE | +0x36 | bank-1 BSC script |
| 31 | +0x3d | element |
| 32 / 33–34 BE | +0x3e / +0x40 | status mode (1 add, 2 remove, 3 add one at random) / mask |
| 35–36 BE | +0x42 | flags: bit0 reflectable, bit1 drain, bit2 sure hit, bit3 misses Float, bit4 ignore magic defence, bit5 no spread, bit6 break damage limit, bit7 hits off-field, bit8 no multi-target split, bit9 absorbable by Runic, bit10 no row penalty (formula 8) |
| 37–38 BE / 39 | +0x46 / +0x4e | target effect: bank 4 entry `+0x46 − 1` (0 = none), variant (`PlayTargetMagicEffect`) |
| 40–41 BE / 42, 43–44 BE / 45 | +0x48 / +0x4f, +0x4a / +0x50 | the target effect's further entry / variant pairs (the "groups" of `PlayTargetMagicEffect`) |
| 46 / 47 | +0x4c / +0x51 | caster waiting effect: when `+0x4c > 0`, `ChrActionMagic` sets the caster's BTLACT +0x190 = 1, +0x194 = `+0x4c − 1`, +0x198 = `+0x51`, which `SetChrWaitMotion` plays (`libjniproxy.so_new.c`:98745) |
| 48 | +0x52 | ≠ 0: after the effect, `SetStatusPal` on every hit target (`ChrActionPlayMagicEffect`, `libjniproxy.so_new.c`:99438) |
| 49 / 50 / 51 | +0x53 / +0x54 / +0x55 | coloured flash: `_color_tbl[+0x53 − 1]`, shown when +0x53 and +0x54 ≠ 0, +0x55 frames (§8, "Screen-flash and shake scalars") |
| 52–53 BE | +0x56 | presentation flags: bit0 dark flash at the start, bit1 target effect draw order 0, bit2 no mirroring on a party target, bit9 screen shake, bit10 `SetMagicDamage` sets the target's +0xbc bit 0x200 |

(Fields +0x22..+0x34 are stored as u16.) Retail: Potion 298 = formula 6, power 2, factor 50, mode 2, flags 0x134.

### 3.3 Monster body (64 B) → struct (0x50 B)

body[0] level · [2..5] HP · [15] W · [16] power · [17] hit % · [18] DEF · **[19] EVA** · **[20] MDEF** · [21] MEVA · [22]/[23] physical/magic taken % · [24]/[25] SPD range · [26] INT = MND · [27] flags (bit0 no back-row penalty, bit1 mini-boss, bit2 boss — §8.6.4) · [28] race · [29..32] weak/half/null/absorb · [33..34] on-hit status · [35] chance · [36..37] status immunity · [38..41] timed immunity · [42..45] auto timed statuses · [46..59] drops/steal/model (battles.md) · **[60..61]/[62..63] hand item ids** (SetBtlEquipParam; previously "undecoded tail").

---

## 4. Building the actors

* **Member totals** — `derive.member_equip_status` = the battle half of `SetMemberEquipStatus` (fx:138746, **ARM**, 24 vectors): base stats → selected-ability flat/% bonuses → per equipment slot (armour DEF/EVA/MDEF/MEVA, element words, race-resist, status immunity; weapons per hand ATK/hit/element/race-killer/on-hit; all items stat bonuses clamped 1..255, auto statuses, modifiers) → per hand: `ATK += (adj(STR)+Lv)/8 + 2`, `hit += (adj(SPD)+Lv)/16`, two-hand grip ×3/2 (ability flag bit1, empty other hand, item flag bit1), dual wield ×3/4 (ability bit2, both items flag bit2); unarmed dominant hand `ATK = (adj(STR)+Lv)/8 + 2`, `hit = (adj(SPD)+Lv)/16 + 80`; attack = sum, hit = average over active hands.
* **Party actor** — `SetBtlPlayerParam` (fx:79351): Init, SetJobStatus, `SetMemberStatus` (**ARM**), HP/MP/status/row from the member, factors 32/32/32, speed 16, state bit29, `SetBtlEquipParam` (**ARM**). `derive.player_to_btlact` (MEDIUM-HIGH).
* **Enemy actor** — `SetBtlEnemyParam` (fx:79679, **ARM**): one Rand for SPD, fixed factors, then auto statuses via SetMagicStatus(k, 10). `derive.enemy_to_btlact`.

---

## 5. Target selection

* **Modes** (`SetAtkTargetBuf(mode, actor, chosen, mask)`, fx:81740 — **ARM** `tgtbuf`, `ffd.battle.auto.set_atk_target_buf`): 0 the chosen party member (else, unless mask bit0, a random one), 1 all party (slots 0..party_count−1), 2 random party member, 3 all KO'd party, 4 the chosen monster (else, unless mask bit0: a party attacker takes the **first monster in cursor order** — `CreateTargetIDList`, **ARM** `tgtlist`, §8.7 — and a monster attacker or an empty list a random monster), 5 all monsters, 6 random monster, 7 all KO'd monsters, 8 everyone (party slots 0–4 regardless of the party size, then the monsters), 9 the chosen actor, **10 random monster** (not "random anyone": `SetRandomTarget(2)` draws from the monster side — corrected), 11 the attacker's side except itself, 12 a random ally except itself; other values build nothing. The result replaces the target list BC+0x7f08/+0x7f10 (alternates BC+0x7f80 cleared), the resolved list is emptied, the mask is kept in BC+0x7e98. mask: bit0 no fallback, bit1 allow stone, bit2 allow KO, bit3 exclude caster. The chosen target is BTLACT +0x448 of the current pass; the modes of the current action are +0x434[pass] (set from the command queue, a BSC ACTION, or CheckEnemyAutoAction).
* **Eligibility** (`SetTarget`, **ARM**): present, not already listed, state bits 10/17 clear, stone only with mask bit1, KO only with mask bit2, party members with state bit11 excluded.
* **Random pick** (`SetRandomTarget`, **ARM**, 2 000 cases): dead enemies never; a decoy (state bit25, able to act) is taken immediately; then each candidate wearing an item with flag bit14 is taken with `Rand(100) < 50` in list order; else `r = Rand(Σw)` with **front row w = 3, back row w = 2**, walking `r −= w`, first entry with `r < 1` wins (so the first candidate gets one extra slot and the last one fewer — the same shape as the BSC weighted choice).
* **Cover** (`CheckProtect`, fx:85323 — MEDIUM): only enemy → party, target has state bit29 (HP ≤ 1/8) and can act; every other able party member rolls `Rand(100) < member modifier 2 (+0x140)`; the highest-HP taker becomes the alternate target (+0x7f80) and the swing lands on it.
* **Reflect** (`CheckRefrec`, fx:83824 — MEDIUM): reflectable spell (flags bit0), target has Reflect, caster not state bit12 → `SetRandomTarget(opposite side of the target)`; the target gets result bit2 and the new victim becomes its alternate; the reflected hit is re-rolled with `IsMagicHit(…, reflected = true)`.

---

## 6. Physical resolution

### 6.1 The attack command (`ChrActionAttack`, fx:88273 — sequence MEDIUM, every called routine ARM)

Per swing (swing 0, then swing 1 when both hands are armed): targets via class (first swing) → `SetUseWeaponParam(actor, swing)` loads that hand's W / hit / element / race-killer / on-hit status (and act bits 16/17 from item flags 12/11 when act bit15) → `CheckProtect` (cover) → **parry**: single target with act bit8, not Toad, opposite side, no counter running → target act bit28 set, `Rand(100) ≤ target +0x21c` ends the swing and the target counterattacks → `CheckClitical` (below) → each target gets IF_HIT_BY data → `SetNormalPhysicAttack(actor, target)` per target → act bit10 cleared. **Physical attacks on several targets are not divided** (CalcTargetDivDamage exists, ARM-verified, but the swing does not call it).

### 6.2 Hit (`IsPhysicAttackHit` / inside `SetNormalPhysicAttack`, **ARM**)

```
miss  if target state & 0x808 (timed14 / off-field)        [swing only]
image if target state bit2: image count −1 (bit cleared at 0) → miss
miss  if (act bit13 and target boss-class +0xa4) or (act bit14 and target Float)
hit   if attacker state bit13 (critical / sure hit) or target Mini/Toad/status bit25
EVA'  = target EVA, halved (toward 0) if the target is Blind
hit  iff Rand(10000) ≤ ((HIT − EVA')·10000 + 1 480 000) / 255  [>> 1 if the attacker is Blind]
```
i.e. ≈ `(HIT − EVA + 148) / 255`. HIT 100 vs EVA 10 → 9333/10000.

### 6.3 Critical (`CheckClitical`, **ARM**)

Needs act bit11, attacker not Mini/Toad, result bits 24/27 clear. Rate: enemies 5 %; party with one weapon 5 %, **two-handed grip (MenuClass::IsBothHand for either hand) 8 %, unarmed or dual-wielding 3 %**. A critical sets state bit13 (sure hit) and act bit10 (×1.5). **Decompiler error:** Ghidra shows `h1 || (h0 && !dual)`; the machine code is `(h1 | h0) && !dual` (VA 0x39e4b4), which is what makes dual wielding 3 %.

### 6.4 Damage (`CalcPhysicAttackDmg(atk, tgt, pct)`, **ARM**)

```
atk +0x631 → return tgt.HP − 1          atk +0x154 → return atk +0x158
PARTY attacker:
  L'   = max(0, L + side_mod[0][0]·L/100)
  A    = STR with boosts (act bit2 +0x208 %, state bit26 +0x240 %; two boosts: sum − 100)
  A'   = max(0, A + side_mod[side][3]·A/100)
  W    = weapon_atk (+ member +0x1a0 %·HP%, + member +0x1a4 %·missing-HP%)
  power= max(64, (3·A' + L')·4)
ENEMY attacker:  W = max(0, W + side_mod[side][3]·W/100);  power = enemy_power << 6
pct > 0 → power = power·pct/100                     (BSC/formula-8 scaling)
element = override, else weapon element (only the override when act bit18);  race mask likewise
e    = CalcElementPoint(tgt, element)                (16 neutral, 24 weak, 8 half, 0 null, <0 absorb)
base = W<<6  (W<<7 vs Mini/Toad);  d = base·atk_factor/32
d   += Rand(max(128, (W<<6)/20))  unless act bit25    (act bit28 first: d = d·+0x258/100)
unless attacker state bit14 (ignore defence):
  d  = max(0, d − (DEF<<6 >> Curse(tgt) >> charge(tgt)))·phys_taken/32     (DEF 0 vs Mini/Toad)
  d  = d·phys_taken_pct/100        (skipped when absorbing and pct ≤ 100)
  party target: d = d·(256 − VIT')/256   (VIT' with boosts; +0x244 %)
  target act bit28: d = d·+0x25c/100
critical (act bit10): d = d·150/100
d = d·|e|/16;  d = d·race/16   (race 24 if tgt race & mask, halved by race-resist)
d = CalcRevisionDmg(atk, d, physical)   (Berserk ×1.5, Curse /2, Mini/Toad 0, member +0x184 %,
                                         charge ×+0x200 %, ×dmg_rate %)
back row (IsAtkRangeBack): d >>= (attacker back row) ; d >>= (target back row)
v = (d >> damage-halved(tgt)) · power >> 12;  Toad attacker → 1;  v = max(0, v);  absorb → −v
```
Worked example (tested by hand): L10, STR 20, W 30 vs enemy DEF 5, spread 0 → power 280, d = 1920 − 320 = 1600 → **109**; critical 164; Protect 82; weak 164; absorb −109; Berserk 164; Toad target 262.

`IsAtkRangeBack` (**ARM**): no penalty with a ranged weapon in the swinging hand (item flag bit5) — or in both hands when dual wielding —, member ability flag +0x12c bit4, attacker state bits 10/15, result bit13, or any worn item with flag bit13.

### 6.5 Applying a swing (`SetNormalPhysicAttack`, **ARM**)

Heal swing (argument or act 0x20040) negates unless the target is undead (race bit7). Drain (act 0x10080 or weapon element 0x100): the attacker gains what the target loses; **undead reverse the drain**; drain is capped at the victim's HP (MP for act bit5). State bit24 on the receiver zeroes the damage. Pending HP `+0xc8 −= dmg` with the |·| ≤ 9 999 clamp (**99 999, 9 999 + half the excess, while BattleClass+0x7df0 bit16 is set**). Party attacker with act bit15 and member +0x144 > 0: HP absorb `min(target HP, dmg·%)`; party target with member +0x148 > 0: MP `+ max(1, dmg·%)`. Physical damage wakes Sleep and cures Confuse (`+0xd8 |= 0xc00` when result bit4 and status 0x0c00). On-hit status: act bit12, target alive afterwards, not stone/KO, no state 10/11, not boss-class (+0xa4), not immune (`+0x94`), not already afflicted (ignoring bit8), chance > 0 → `Rand(99) < chance` (and party targets without result 0x300000) → pending add (Float removed for enemies).

Quirk: `AddDamageMP` and the MP routines clamp the **HP** pending delta (+0xc8), not the MP one (±9 999 / ±999). Reproduced.

---

## 7. Magic, abilities and items

### 7.1 Dispatch

`ChrActionMagic` (fx:88636): action type `+0x468` 2 = **item: magic id = item +0x1c (body[9..10])**, 3/4 = item +0x22/+0x24; `+0x13c ×= magic +0x1e / 100`; then `SetMagicHit` (IsMagicHit + reflect) and `SetTargetMagicDamage` → `SetMagicDamage` for every target with result bit0. Battle scripts reach the same routines through the `ATTACK` op instead — §7.7.

**Magic-use gate (`IsMagicUse`, ARM; HIGH).** Category values above 16 (script-wrapper records such as retail magic 418, category 17) bypass Silence only when Toad is absent. With Toad active, normal target-flag checks apply: bit 6 is required, and Silence still blocks when target-flags bit 5 is set. Magic 418 has target flags `0x2a`, so it is admitted under Silence alone but blocked under Toad; with target flag bit 6 set it passes Toad alone, but not simultaneous Silence. Native source: `libjniproxy.so_new.c:71385`; model: `ffd/battle/action.py::magic_blocked`; regression: `TestMagic.test_category_17_wrapper_silence_toad_gate`.

### 7.2 Hit (`IsMagicHit`, **ARM**)

Miss: ground/Float act bits as physical; target state 0x0c10 unless flags bit7; KO or stone targets unless the spell removes that status; boss-class targets (+0xa4) unless target flags bit3; Float with flags bit3. Sure hit: special 5, flags bit2, attacker state bit13, **same side**, or an un-reflected reflectable spell against Reflect. Otherwise `h = hit% − (MEVA >> Blind)`, `stat` = INT (formula 1), MND (formula 2), else level' ; **hit iff `Rand(9999) ≤ h·100 + h·stat/2`**.

### 7.3 Damage (`CalcMagicDmg`, **ARM**; returns the target's HP delta, negative = damage)

```
flags: bit10 → state15, bit4 → state14, bit5 → act25
base by formula:  1,2: max(1,factor)·power     3: maxHP·power/100   4: HP·power/100
                  5: (maxHP−HP)·power/100 (target's when hp_basis 2)   6: factor·power
                  7: Rand(max(power,0)) + factor   8: |CalcPhysicAttackDmg(pct = power)|·factor/100
                  other: 0
d = base<<6
mult: formula 1/2 — item: max(1, item power)<<4;  enemy: max(1,stat)<<4;
                    party: ((L' + 2·stat)·64)/9 + 64   (stat = INT / MND with boosts, side_mod k4)
      others — 64
spread: d += Rand(max(128, d/20)) for every formula except 8 (unless flags bit5 / act bit25)
d = (d·|e|/16)·mult >> 6
opposite side, not ignore-defence, formula ≠ 6/8, mode ≠ 3:
     d = d·(255 − min(255, MDEF))/255  (MDEF 0 vs Toad);  d = d·mag_taken/32 (skipped when absorbing and ≤ 100)
     party target: d = d·max(0, 512 − INT' − MND')/512
category ≠ 0, formula 1/2, not an item: CalcRevisionDmg(magic): Silence /2, Curse /2, Toad 0,
     member +0x188 %, charge, dmg_rate;  categories 1/2 also × member +0x198 %
d >>= damage-halved(target)   (all formulas but 8, opposite side)
v = d >> 6;  unless flags bit8: live targets n ≥ 2 → v = v·(500 if target is party, else 700/n + 300)/1000
v = max(0,v)·mag_taken_pct/100;  return −v (or +v when absorbing)
```
**Decompiler error:** Ghidra drops the path by which formulas 3–7 (and out-of-range values) reach the spread block with multiplier 64 and the damage-halved shift; the ARM code (VA 0x3a05b0–0x3a05fc) does both. Worked example (by hand): formula 1, power 14, L10 INT 30 → mult 561, d = 896 → **122** damage; MDEF 51 → 98.

### 7.4 Applying HP/MP (`CalcMagicHpDamage` / `CalcMagicMpDamage`, **ARM**)

Mode 1 subtracts, mode 2 adds (undead reversed), mode 3 sets HP to `max(1,|v|)` when lower (set-HP flag +0x632/+0x634), mode 4 applies to the caster side. Flags bit1 = drain (capped at the victim's committed + current value; undead swap roles). HP results clamp as §6.5; MP results clamp the HP delta to ±999 (quirk).

### 7.5 Everything else a spell does (`SetMagicDamage`, **ARM**)

Order: flags bit6 → break damage limit for the action · **Runic** (action type 1 = a cast spell, flags bit9, target in Runic stance act bit20 → the target's pending MP delta = the spell's MP cost, animation 8, nothing else happens — name MEDIUM, mechanics HIGH) · display flags · special 1/2/3 (pending HP 9 999 / MP 999) or 4 (dispel: timers, factors to neutral, Berserk and state bits 2–5,7 cleared) · effect kind (1 HP, 2 MP, 3 field parameter → CalcBattleFieldParam, 4 barrier id → target +0x134, 5 battlefield element) · status mode (1 add via CalcAddStatus rules — Float masked for enemies, `+0x94` immunity, state bit16 lock; special 5 forces it; 2 remove; 3 add one set bit chosen by `Rand(popcount)`) · timed statuses (§2.5).

### 7.6 Item use (HIGH — DATA + ARM)

Item body[9..10] → magic id → the spell above. Retail through the verified model: Potion 298 +100 HP, Hi-Potion 299 +500, X-Potion 300 +2 000, Ether 301 +50 MP, Dry Ether 302 +150 MP (formula 6 = factor 50 × power 2/10/40/1/3, mode 2, flags 0x134 = sure hit, ignore MDEF, no spread, no split — **no stat or level scaling**), Elixir/Last Elixir 303 special 3 (full HP/MP), Phoenix Down 304 removes KO (revival HP `Rand(max/16) + max/16`, min 1), Gold Needle 0x140, Maiden's Kiss 0x20, Mallet 0x10, Echo Herbs 0x8, Eye Drops 0x4, Antidote 0x3, Cross 0x4000, Remedy 0xdf7f.

### 7.7 Battle-script attacks — BSC `ATTACK` (0x6E) (**ARM**, end-to-end)

Monster AI (bank 0) and action scripts (bank 1: summons, blue magic, job arts) deal damage with the `ATTACK` op rather than through `ChrActionAttack`/`ChrActionMagic`. Encoding, operand order and the retail census: `battle_scripts.md` §6.2. Model: `ffd/battle/script_attack.py`. Evidence: every routine below run natively (cases `atkstat`, `tnphys`, `tnmagic`, `tacast`, `nmdmg`, `nmswing`) and the op itself run inside the original `BattleScriptExec` (case `bscatk`: random instruction bytes, selected actor, variables, target lists and actors — 1 500/1 500 byte-exact), plus every distinct retail ATTACK instruction (`battle_oracle.py corpus-attack`: 204 byte patterns × 30 states, with the real spell records for `ATK_CAST`).

**The op** (selected actor `a`; nothing when slot ≥ 13):

| sub | what the machine code does |
|---|---|
| 0 physical | `SetUseWeaponParam(a, a.hand_in_use)`; `a.race_override = race`, `a.dmg_rate = power`, `a.elem_override = element`; `BSC_SetAttackStatus(a, status)`; `SetTargetNormalPhysicAttack(a, heal = flag≠0)`; reset |
| 1 / 2 normal magic | overrides and status as 0; `SetTargetNormalMagicAttack(a, use_int = (sub == 1), heal = flag≠0, base)`; reset |
| 3 cast | `magic > 0`: `a.magic (+0x46c) = magic`, `a.dmg_rate = power`, `SetActionMagicAttack(a)`, `a.dmg_rate = 100` |
| 4 formula / 5 steal | operate on the resolved list left by the previous 0–3 (`battle_scripts.md` §6.2) |

*Reset* = `race_override = 0`, `dmg_rate = 100`, `elem_override = 0`, `BSC_ClearAttackStatus` — it also wipes whatever `POWER` / `ATTACK_MODS` set before the op.

**Target glue** (`SetTargetNormalPhysicAttack` fx:83415, `SetTargetNormalMagicAttack` fx:83758, `SetActionMagicAttack` fx:85248; the same prologue as `SetTargetMagicDamage`):

1. zero `BC+0x7e9c..+0x7f07`; resolved[i] = chosen[i] (`+0x7f10`), or its alternate `+0x7f80[i]` when chosen[i]'s result bit2 is set; count → `+0x7e9c`;
2. unless `BC+0x7df0` bit9: every resolved target gets `+0x4f0 = a`, `+0x4f8 = a+0x418` (command id), `+0x4fc = a+0x46c` (magic id) — the record `IF_HIT_BY` tests;
3. physical: `SetNormalPhysicAttack(a, t, heal)` on each resolved target — the **same swing as the Attack command** (§6.2–6.5: hit roll unless status bit0, crits only with status bit6 (act 11), CalcPhysicAttackDmg with `pct` 100 and `dmg_rate` = power; element = the override when non-zero, else the attacker's own (`+0x6c`) — for a party attacker with status bit11 the override only; race mask = the override when non-zero, else `+0x80`; on-hit status only with status bit7);
   normal magic: `SetNormalMagicAttack(a, t, use_int, heal, base)` on each resolved target (below);
   cast: for each **original** chosen target t: `IsMagicHit(a, t, reflected = false)` → `result |= 1` and `SetMagicDamage(a, t)` (§7.2–7.5), else `result |= 2`. Unlike `ChrActionMagic`, nothing is bounced: a reflected target keeps the spell while the resolved list and its `+0x4f0` stamp point at the alternate, and a reflectable spell against a Reflect target is a sure hit (§7.2). No MP cost, no item factor (`+0x13c`), no `SetMagicHit`.

**Normal-magic damage** (`CalcNormalMagicAttackDmg` fx:83494, **ARM**; returns the HP delta for t, negative = damage):

```
a+0x631 (leave 1 HP): return t.HP − 1          ← positive, i.e. a HEAL (sign copied from the physical routine;
                                                  CalcMagicDmg returns 1 − HP).  Quirk, no retail co-occurrence known.
a+0x154: return a+0x158 (fixed value)
stat = GetCharacterParam(a, k4, INT if use_int else MND)            (boosts + side modifier, as §7.3)
mult = party: ((L' + 2·stat)·64)/9 + 64;   enemy: max(stat, 1) << 4   (enemies: INT = MND = body[26])
e = CalcElementPoint(t, a.elem_override, magic)
d = base·64;  unless act bit25: d += Rand(max(128, d/20))
d = d·|e|/16;   d = d·(24 if t.race & a.race_override else 16, >>1 if t.race_resist & a.race_override)/16
v = d·mult >> 6
opposite side and not ignore-defence (state bit14):
    v = v·(255 − min(255, MDEF; 0 for a Toad))/255
    if e ≥ 0 or t.mag_taken > 100:  v = v·mag_taken/32
    party target: v = v·max(0, 512 − INT' − MND')/512
v = CalcRevisionDmg(a, v, magic)             (Silence/Curse/Toad, member %, charge, dmg_rate = power %)
r = v >> 6 if v > 63 else 0;   r = r·mag_taken_pct/100
return −r   (+r when absorbed, e < 0)
```

Against `CalcMagicDmg` (§7.3): the power is the operand (`base`, not a spell record), the race factor is applied, there is **no damage-halved shift** (state bit20), **no multi-target split**, `CalcRevisionDmg` always applies, and values ≤ 63 before the final `>> 6` give 0. Hand-worked (tests): **Chocobo** (sub 1, base 32, 100 %), L10 INT 30 caster, plain enemy → 2048·561 >> 6 = 17 952 → **280**; **Runic Requiem** (sub 2, base 128, status 3), MND 30 → 71 808 → **1 122** through any MDEF (status bit1 = ignore defence), 242 against MDEF 200 without it.

**Applying it** (`SetNormalMagicAttack` fx:83631, **ARM**): miss (`result |= 2`, nothing else) when act bit13 and t boss-class (+0xa4), act bit14 and t Floating, or t off-field (state 10/11) — no hit roll, no Stone/KO test. Otherwise `hit_flags |= 2` (`|0x80` by a player, `|0x100` by an enemy); `dv = v`, negated when `heal` or act bit6 unless t is undead (race bit7); element bit8 (`+0xac & 0x100`) = **drain**: the drainer (a, or t when t is undead) gets `hp_delta −= dv`, `result |= 0x19` (dv ≥ 1) / `0x11`; the victim `hp_delta += dv`, `result |= 0x19` (dv < 0) / `0x11`; pending HP clamps as §6.5; both get `result |= 0x20000000` unless `a+0x630`.

**Zero-power touches.** With `power = 0` sub-ops 0–2 deal 0 but still resolve and stamp the targets, mark them hit (the physical one still rolls to hit unless status bit0 = sure hit, which 11 of its 12 retail uses set) and reset the attack registers; retail uses this in 7 of the 9 normal-magic sites and 12 of the 50 physical ones (a Miss display, a row swap, or to prepare the list for `ATK_FORMULA` — `battle_scripts.md` §6.2).

---

## 8. Commit, apply, death, counter

1. **DamageActionExec** (fx:70736, **ARM** `dmgexec` — display calls stubbed; §8.6): for every actor with result bit0|bit1: committed += pending, pending = 0, result = (result & 0x9ffff000) | 0x400, and **bit23 (counter-eligible) unless the action is itself a counter/script** (BC+0x7df0 & 3). Consumed charge (act bit31) resets +0x1fc and state bit19.
2. **ReflectionDamageOne** (fx:85934, **ARM**) per actor with result bit10: result bit16 (cut down) → death; HP += committed delta (set-HP overrides; damage bumps +0x1ac, clamps at 0; healing clamps at max); MP likewise; **ClsStatus** (removal; KO removal = revival HP, full when result bit31 or an enemy); **AddStatus** (per-status side effects, §2.4; enemy stone/KO → HP 0); a previously KO'd actor with HP > 0 → ReturnBtlCharacter; a stone that was cured → ATB restart; then queued timed statuses via SetMagicStatus with their queued time and the actor's auto statuses with t = 10; barrier bookkeeping (a used barrier counts down +0x228; effect-kind-4 magic installs mode `mode − 4`, element, `power` hits); state bit29 = HP ≤ max/8; HP < 1 → DeadBtlCharacter.
3. **CheckCounter** (fx:70590 — MEDIUM): counterattack dmg_rate is reset to 100 first; for each counter-eligible actor able to act (not stone/KO/confused/asleep/paralysed, not berserk or stopped unless state bit16) whose last attacker is on the other side: enemies run their on-hit BSC script (`StartBattleScript(0, actor, 1, script id)` — script-driven, see battle_scripts.md); party members **physically hit** (hit flag bit0) roll `Rand(100) < member modifier 1 (+0x13c)` and counter with the Fight command at **dmg_rate 50** against the attacker (result bit24 → no crits, no counter chains).

### 8.5 Status lifecycle and the battle timeline (**ARM**, 2026-09-22)

Models: `ffd/battle/status.py` (`check_chr_status_interval`, `check_magic_status_interval`, `init_atb_wait`, `cls_dead_chr_status`) and `ffd/battle/scheduler.py` (`battle_scadule_main`, `set_start_atb`, `init_base_timer`, the two queues). Oracle cases `msint`, `csint`, `atbwait`, `clsdead`, `sched` (the whole `BattleScaduleMain` run natively with scripts and counters stubbed; since 0.10.0 half the cases also run `CheckBattleEnd`, and `schedauto` runs the automatic actions, SetCommand and SetStartAction natively too), `startatb`, `basetimer`, `queue` — 3 000/3 000 each, 100 % model coverage, mutation-tested — plus `battle_oracle.py corpus-status` (every retail monster built by the enemy derivation with its real stats, auto statuses and immunities: 1 935 + 1 935 passes, all match).

**Where time comes from.** `BattleScadule` runs once per battle frame: `DamageActionExec` (when BC+0x7db0) → `ReflectionDamage` (when BC+0x7db4) → if an action or a script frame is pending, `ChrActionExec` / `BattleScriptExec` and nothing else → otherwise the phase handler; in phase 2 that is one **scheduler pass**:

```
BattleScaduleMain (one pass)
 ├ hold?  wait mode (BC+0x6e0d) and config GameClass+0x1a14c == 0 and (BC+0x7c4c or menu depth BC+0x6e18 > 1);
 │        with battle-control bit0 (BC+0x7dec): held outright when BC+0x7de8 bit4, no party, or every able
 │        party member is off-field (state 10/17); otherwise the wait-mode rule
 ├ bank-0 hook 0 once per actor · formation script (mode 100, not while held)
 ├ CalcBattleFieldParam · death scripts (result bit28 → hook 3)
 ├ CheckCounter · CheckBattleEnd                      ─┐ scripts / counters / battle end take over
 ├ held → stop                                          │
 ├ CheckChrStatusInterval ── anything to show → stop    │ (a status tick costs the pass: no ATB step)
 ├ tick counter BC+0x7dc0 += 1
 ├ command queue non-empty → pop one actor; if it can act (not Stone/KO/Sleep/Paralysis, not Stopped,
 │   stop timer out, result bit21 — note: `present` is NOT tested): enemy → CheckEnemyAutoAction or
 │   its AI script (mode 4); player → the queued command, turns +1; result |= bit25 → stop
 └ ATB step for every able actor without bit21:
     speed' = max(0, speed_factor·side_mod[side][5]/100 + speed_factor)
     bit20 clear, bit19 clear: gauge +0x408 += speed'; at threshold +0x40c:
         player → (a song stops) CheckPlayerAutoCommand, else AddMenuQueue, bit19
         enemy  → charge +0x410 = 0, length +0x414 = time_unit/8, bit20
     bit20 set: +0x410 += speed'; at +0x414 → bit20 off, AddCommandQueue, bit21
```

The two queues are 13-slot rings (menu: BC+0x7ff0, tail +0x7fec; command: BC+0x8060, head +0x8058, tail +0x805c) that ignore an actor whose slot is already queued; the menu queue takes players only.

**Time base.** `time_unit` (BC+0x7de0) = {60, 76, 90, 100, 112, 124}[battle-speed setting GameClass+0x1a150] (table in the binary at VA 0x318780); `atb_base` (BC+0x7e8c) = the average SPD of the present party (InitBaseTimer / SetStartATB); `CalcMyTimer(a) = max(1, (time_unit·atb_base / SPD')·16)`. A turn therefore takes `CalcMyTimer·delay%/100 / speed'` passes — **`time_unit` passes for an actor of average speed at normal speed** (enemies then charge `time_unit/8` more gauge units — one or two passes). SetMagicStatus's duration unit (`t · time_unit` passes) is one such average turn, and every duration below scales with the battle-speed setting.

**Battle start** (SetStartATB): InitATBWait for every present actor, then for the living: normal start gauge = `threshold·Rand(8)/24` (0 … 7/24 full); preemptive (BC+0x7de8 bit0, message 0x109) party full, enemies' threshold doubled; **sneak attack** (bit1, message 0x10a — this was mislabelled "back attack" in 0.9.8) enemies full, party empty; back attack (bit2, message 0x10b) does not touch the gauges (it flips the formation).

**What each status does over time** (per pass unless noted; `T` = one average turn = `time_unit` passes; "own turn" = the actor's own ATB turn length):

| status | counter | runs down | effect | ends | retail durations |
|---|---|---|---|---|---|
| Haste / Slow | +0x1b4 | 1 per pass | speed factor 24 / 8 | after t·T → factor 16 | Haste 15 (Hastega 8), Slow 2–6 |
| Stop | +0x1b0 | 1 per pass | no ATB; poison / sleep / paralysis / petrify / Doom frozen | after t·T | 1–5 |
| Atk±, Protect / Def−, Shell / MDef− | +0x1b8 / +0x1bc / +0x1c0 | 1 per pass | factor 40 / 24 | after t·T → 32 | 5–15 |
| Reflect, timed14 / 15 | +0x1e0 / +0x1e4 / +0x1e8 | 1 per pass | | after t·T | Reflect 15 |
| Regen | +0x1c8 (+0x1cc ticks left) | 2 per pass, tick when it was < 2, reload time_unit | pending HP **= +maxHP/64** (≥ 1) via the damage phase | after t ticks (one per ⌊time_unit/2⌋+1 passes ≈ ½ T) | Regen 32 → +50 % HP over ≈16 T |
| Sap | +0x1d0 (+0x1d4 ticks left) | 16 per pass, reload ⌊16·time_unit/6⌋ | HP **−maxHP/128** (≥ 1) directly — no number, can kill (death script if any) | after t ticks (≈ T/6 each) | Bio 16 → −12.5 % over ≈2.7 T |
| Doom | +0x1ec (+0x1f0 shown) | speed factor per pass, reload ⌊32·time_unit/5⌋ (0.4 T at normal speed; Haste 1.5× faster) | count − 1 | death after count + 1 periods | 10 → 4.4 T |
| Float | — | — | | never expires (removal only); 88 monsters have it as an auto status | |
| Image | +0x1dc | per physical hit | | 2 hits | Blink 2 |
| Poison / Venom | +0x1d8 | speed factor per pass, reload CalcMyTimer·5/4 (1¼ own turns) | pending HP **= −max(1, maxHP/16 − VIT'·maxHP/3200)** (Venom maxHP/8 − …) via the damage phase | cure only | |
| Sleep | +0x230, acc +0x234 | speed factor, reload CalcMyTimer/4 (¼ own turn) | wake iff acc ≥ 80 000 or acc/32 > Rand(10000), else acc += (max(0,MND)·100 + 51 200)/16; acc starts at −25 600 | wake, physical damage, cure | MND 30: no chance for the first 8 checks (2 own turns), certain at the 33rd (8¼) |
| Paralysis | +0x1c4, acc +0x22c | as Sleep | as Sleep with **VIT'** (boosted, no side modifier) | recovery or cure (damage does not end it) | |
| Petrifying | +0x1f4, count +0x1f8 | speed factor, reload CalcMyTimer·5/4 | count + 1 (a petrifying hit adds 5) | Stone at count > 19 | |
| Confuse / Berserk | +0x238 / +0x23c | 1 per own turn (InitATBWait) | the actor attacks by itself (§8.7: party — Attack with target mode 2 / 6 (70 / 30) when confused, the front monster when berserk; monsters — auto-attack, mode 6 / 2 (70 / 30) or 2, unless a confused hook exists) | Confuse 7–9 turns (8–10 self-inflicted), Berserk 8 (9); Confuse also by physical damage | |
| Boost A / INT / MND | +0x204 / +0x20c / +0x214 | 1 per own turn | | when the count runs out | |
| side HP / MP ± (song-type battlefield parameters, side modifier k1 / k2) | BC+0x14c / +0x150 | 16 per pass, reload 4·time_unit (¼ T) | HP / MP ± max·k/255 (≥ 1) directly; HP can kill | while the modifier lasts | |
| battlefield element | BC+0x15c | 16 per pass | | on expiry: palette fade, wait 8, and that pass ends | |

Auto statuses (+0x9c) are re-applied with t = 10 on every pass (before the timers run), so they never expire.

**Order inside CheckChrStatusInterval** (per living, on-field actor, slot 0 → 12): side HP tick (updates the HP ≤ max/8 flag) → side MP tick → auto statuses → the 18 timed statuses (k 0 → 17) → unless Stopped: petrification → paralysis → sleep → poison. Consequences: regen and poison both **set** the pending HP (not add), so when both tick in one pass only the poison damage remains; a pass that ticks regen or poison, or kills, returns 1 and the ATB does not move on that pass.

**How a tick is applied.** Poison and regen write the pending HP (+0xc8, result |= 0x11), rebuild the resolved target list, and request the damage phase (BC+0x7db0 = 1; BC+0x7db4 = 1 unless a script owns the apply step, BC+0x6e7c; regen also selects the regen number style BC+0x7db3). On the next frame DamageActionExec shows the number and commits it — **and marks the actor counter-eligible (result bit23) unless BC+0x7df0 bits 0/1** (ARM probe) — then ReflectionDamage applies it (death, revival, auto statuses). CheckCounter only checks bit23 and that the last attacker (+0x4f0) is on the other side (ARM probe: a poisoned enemy last hit by the party gets `StartBattleScript(…, mode 1 = counter hook)`), so **a poison or regen tick runs an enemy's counter script** against its last attacker. 203 of the 285 retail counter hooks start by testing the hits-taken word (+0x1a4 — cleared by every CheckCounter, never set by a tick); the other 82 (the stale last-hit element or IF_HIT_BY record, HP %, random, flags …) can react — MEDIUM, each script's path not traced. Party counters need a physical hit and never trigger on ticks. Sap, Doom and the side ticks change HP directly and show nothing.

**KO and Stone** (`ClsDeadChrStatus`, ARM `clsdead`, called by DeadBtlCharacter and party petrification): ATB gauge 0; boosts off; speed / attack / defence / magic factors neutral; status &= 0xffff80f0 — Poison, Venom, Blind, Silence, Petrifying, Berserk, Confuse, Sleep, Paralysis, Float, Curse cleared, **Mini / Toad kept on party members** (enemies also lose them: & 0xffff80c0); every timer +0x1b0..+0x25c zeroed, dmg_rate 100, overrides 0; state &= 0x430000 (Doom, Stop, Image, Reflect, Regen, Sap, off-field … gone); result &= 0x4008000; auto statuses re-applied. DeadBtlCharacter and the rest of the KO lifecycle: §8.6 (now **ARM**).

### 8.6 KO, death scripts, revival and the battle result (**ARM**, 2026-09-22, toolkit 0.10.0)

Models: `ffd/battle/death.py` (`damage_action_exec`, `reflection_damage`, `dead_btl_character`, `return_btl_character`, `check_battle_end`, `get_btl_end_type`, `check_dead_script`, `end_action`, `clear_command`, `reset_action`, `cls_chr_guard`, `add_enemy_drop_data`, `add_drop_item`) and `ffd/battle/scheduler.py` (`battle_scadule`, `check_action_wait`, `start_battle_script`, `battle_scadule_main` now running CheckBattleEnd). Oracle cases `dmgexec`, `reflect`, `dead`, `revive`, `btlend`, `endtype`, `deadscript`, `endaction`, `clrcmd`, `resetact`, `guard`, `dropdata`, `dropitem`, `actwait`, `scadule`, `startscript`, `startaction`, `sched`, `schedauto` — 1 500/1 500 each, run with every callee in the chain executed natively (the model runs its own model of each callee, `ffd.battle.actor.call`); model coverage 99 % of `death.py` (the one unexecuted line is unreachable: the rare-drop re-check that can never fail); mutation-tested (`tools/mutation_check.py`, §12).

#### 8.6.1 The state machine

```
 action / BSC ATTACK / status tick
   └─ pending deltas: HP +0xc8, MP +0xd0, status remove +0xd8, add +0xe0, timed +0xe8/+0xec..;
      result bit0 hit | bit1 miss, bit3/4/5 number flags; BC+0x7db0 = 1 (damage phase),
      BC+0x7db4 = 1 (apply request) unless a script owns the apply step (BC+0x6e7c)
 frame N   BattleScadule ─► DamageActionExec                                   [COMMIT]
      for every present actor with result bit0|bit1: committed += pending (HP/MP added,
      masks OR-ed), pending = 0, result = (result & 0x9ffff000) | bit10 (apply)
      | bit23 (counter-eligible) unless BC+0x7df0 & 3; act bit31 (charge used) → charge off
      returns 1 while numbers are on screen (UI) → frame ends
 frame N+k BattleScadule ─► ReflectionDamage (BC+0x7db4)                        [APPLY]
      per present actor with bit10 → ReflectionDamageOne:
        result bit16 ("cut down" — Odin / Iai / Zantetsusen) → DeadBtlCharacter(a, True), done
        HP += committed (set-HP spells override; damage clamps at 0, heal at max); MP likewise
        ClsStatus(removal)   — removing KO does not clear the KO bit: it only adds revival HP
        AddStatus(additions) — KO added = HP 0; Stone on a monster = HP 0; Stone on a party
                               member = ClsDeadChrStatus + ClearCommand, stays alive-but-out
        was KO and HP > 0    → ReturnBtlCharacter (revival) → return 1
        was Stone and cured  → ATB restart (InitATBWait), wait pose, crit flag → return 1
        queued timed statuses; auto statuses re-applied (t = 10); barrier; HP ≤ max/8 flag
        HP < 1               → DeadBtlCharacter(a, True) → return 1
      then EVERY slot: pending + committed words (+0xc4..+0xeb) zeroed, barrier id +0x134 = 0,
      result &= 0x5ffcf000, and (compiler-index quirk) +0xec + 4·slot of actor `slot` zeroed
      returns 1 when a death / revival / stone animation was started → frame ends
 DeadBtlCharacter(a, check_hook)                                              [DEATH]
      no-death byte +0x62f (BSC flag 0x8000) → nothing (the actor stays at HP ≤ 0, alive)
      check_hook, script id +0x18 ≠ −1, bank-0 hook 3 ≥ 0 and act bit9 clear
          → result bit28 only: the monster stays ALIVE (HP ≤ 0, no KO bit) until its death script ran
      monster: rewards (AddEnemyDropData) unless result bit18 (fled), act bit19 (self-destructed)
               or already KO;
               model not drawn (obj+0x8e == 0) → ResetAction, KO bit, stays hidden (animated
               models: clip 9); drawn → death action: 0x1b cut down (result bit16), 0x17 drained
               (bit17, message 0x10e "Your life is slowly being drained." then 0x18/0x19),
               0x19 boss disintegration (+0xa4 bit2, not when fled), else 0x18;
               animated models (+0x628) always 0x18;
               living-enemy count BC+0x7e00 − 1, BC+0x7dec bit14 (roster changed)
      everyone: HP = 0, ClsDeadChrStatus, KO bit, (party: model swap), ClearCommand, InitATBWait
 next scheduler pass  BattleScaduleMain                                        [DEATH SCRIPT]
      every present actor with result bit28: bit28 off, StartBattleScript(0, a, 3, id)
      → act bit9 (in its death script) and BattleScriptExec at once (the pass stops if the
        script does not finish in this frame)
      the script's END_ACTION (0xFF / 0xFE) of a mode-3 frame → DeadBtlCharacter(owner, False)
      (no hook test: it dies now) and act bit9 off; a death script ending with END (0x00) or
      that set the no-death byte leaves the monster alive
 every scheduler pass  CheckCounter → CheckBattleEnd                          [RESULT]
```

**Who decides death.** Only `ReflectionDamageOne` (HP < 1 after the apply, or result bit16), the status ticks that change HP directly (Sap, the side HP tick, Doom: `CheckChrStatusInterval` / `CheckMagicStatusInterval` call DeadBtlCharacter themselves — a monster drained to 0 by Sap first gets result bit17, which selects the "life drained" death action), `AddSlowlyStone` (petrification complete on a monster) and `END_ACTION` of a death script — each through DeadBtlCharacter, which may still defer (death script) or refuse (no-death byte). There is no "HP ≤ 0 ⇒ dead" check anywhere else: a monster with the no-death byte or a pending death script keeps acting and targeting with HP ≤ 0 (`SetTarget` tests only the KO/Stone bits) — the scripts in retail use exactly this to stage death throes.

**What a death script may do before the real death** (all retail examples are bank 0 hook 3, §8.6.4): attack (the "death throes" of Avenger, Behemoth, King Behemoth, Skull Knight …), kill other monsters by `param[hp] = 0` + actor bits 0x2000 / 0x200a / 0x200b (hit, apply, no number) + `DAMAGE_PHASE` (F5) + `APPLY` (F6), change the reward pools (`other[exp_pool]`, `ap_pool`), revive dead monsters (Elder: `ATK_CAST` magic 388 on `all_dead_enemies`), swap models, play dialogue, set the no-death byte and end with `END` to stay alive, or end with `BATTLE_END` (F0) / `SCENE_4` (F1) to leave the battle. Because the actor is still alive while the script runs, `CheckBattleEnd` cannot declare victory before the death script finished.

**Cleanup on death** (party and monsters). `ClsDeadChrStatus` (§8.5): statuses except Mini/Toad (party) / Stone / KO / bit15+ cleared, every status timer zeroed, factors neutral, state &= 0x430000, result &= 0x4008000, auto statuses re-applied. `ClearCommand`: the queued command and the chosen targets forgotten (+0x418.. zeroed, magic / item ids −1, overrides 0, dmg_rate 100), **state bit10 cleared (a Jump in the air ends)**, result bits 19–21 (ATB states) cleared, and the actor is taken out of both the menu queue and the command queue (the rest are re-queued in order). `InitATBWait`: gauge 0, a fresh threshold. `ResetAction` (only for hidden monsters here; drawn ones go through their death action) pops the actor's in-flight action (pending table BC+0x8138, action stack +0x508+0x20·depth, acting byte +0x504 when the stack empties) — **quirk: called with no action at all (depth −1) it zeroes the 32 bytes below the stack, +0x4e8..+0x507, including the last-attacker pointer +0x4f0**. The `present` byte stays set: a dead actor is still "there" — targetable with KO-allowing masks (Raise, `all_dead_*`), counted by `BSC TARGET all_dead_party`, never taken by random targeting (dead monsters are skipped outright; KO party members fail SetTarget without mask bit2).

**Pending actions of the dead.** The queues are cleaned by ClearCommand. The death action (0x17/0x18/0x19/0x1b; revival 0x16/0x10) is started with `SetStartAction` (**ARM** `startaction`), which **resets the actor's whole action stack to depth 0** — whatever it was doing (a nested counter, a multi-hit action) is dropped — registers it in the pending table and gives it the next sequence number (§8.8); a hidden monster instead gets ResetAction. An actor cannot be popped from a queue it is no longer in. **Counters vs death:** CheckCounter needs an actor that can act, so a KO'd one never counters; a monster whose death is deferred has its death script started *before* CheckCounter in the same pass, and the pass stops while the script runs, so in practice it does not counter either.

**Reflected / pending damage.** Reflect only redirects the target list (§5); the damage is pending on the new victim like any other. A death during the apply step does not cancel the other actors' pending results of the same phase — ReflectionDamage applies every flagged actor and then zeroes every pending/committed word, so nothing carries over to the next phase. **Quirk:** ReflectionDamage saves the sequence counter BC+0x8130 and restores it afterwards, so the death / revival actions started during the apply step keep numbers above the restored counter and the next action started anywhere reuses the same number (harmless: CheckActionWait only compares, §8.8).

#### 8.6.2 Revival

| path | what happens | HP |
|---|---|---|
| KO-removing spell or item (status mode 2, mask bit7: Raise 9, Araise 24, Phoenix Down 304, and the three "restore all" records 332 Regenerate / 333 / 388, mask 0xffff) | IsMagicHit lets a KO'd target be hit only by such a spell (Stone likewise needs a Stone-removing one); SetMagicDamage queues the removal (+0xd8 \|= mask, result \|= 0x41); at the apply step **ClsStatus does not clear the KO bit** — it adds the revival HP; ReflectionDamageOne then sees "was KO, HP > 0" and calls **ReturnBtlCharacter** | party: `HP += max(Rand(maxHP/16) + maxHP/16, 1)` (1/16 … 2/16 of max; clamp max) · **monsters: full HP** · result bit31: full HP (only a BSC flag 0x201F can set it — no retail script does) · Araise / 332 / 333 / 388 also carry magic special 1 or 3 = pending HP 9999 → full |
| `ReturnBtlCharacter` (**ARM** `revive`) | KO bit off; monster: living count + 1, roster flag, action 0x16 (return animation); party: wait pose +0x638 = 0, action 0x10 (walk back); **ClsDeadChrStatus again** (so nothing survives except Mini/Toad on party members; auto statuses re-applied), HP ≤ max/8 flag, party model, **ClearCommand**, **InitATBWait** (gauge 0 — the revived actor waits a full turn) | as set above |
| Magic special 12 (no retail spell) / `RecallHideEnemy` (no caller) | every monster that is KO **and** result bit26 ("spawned dead": the reserve slots of a formation, SetBtlEnemyParam with param 5 bit0) gets HP = max and ReturnBtlCharacter | full |
| `EneActionSwap` (action 0x1d) | for every monster whose bit26 differs from the swapper's: the living half is removed (count − 1, HP 0, ClsDeadChrStatus, KO + hidden) and the dead half enters (count + 1, HP = max, ClsDeadChrStatus, visible), ResetAction, ClearCommand, InitATBWait | full |
| BSC `EVENT_START_REVIVE` (FB) | scripted: party members lose KO/Stone with HP 1 (battle_scripts.md) | 1 |

**What revival restores.** Nothing of the pre-KO state: statuses, timers, boosts, the queued command, the ATB gauge are gone (ClsDeadChrStatus ran at death *and* at revival); only Mini/Toad (party), auto statuses (re-applied), max HP/MP, the row, equipment-derived fields and BSC flags survive. The revived actor gets a fresh ATB threshold with gauge 0. A revived monster re-enters the living count and the roster flag makes the scheduler re-scan formations (BC+0x7dec bit14 is cleared by the next BattleScadule).

**Undead.** No special case: Raise / Phoenix Down on a living undead target does nothing (the KO removal needs the KO bit; the heal part is the spell's HP effect, which for these records is none). HP-heal spells on undead are reversed in CalcMagicHpDamage (§7.4).

#### 8.6.3 The battle result

`CheckBattleEnd` (fx:66115, **ARM** `btlend`) — "living" = present byte set and neither KO nor Stone:

1. no living party member → **defeat**: BC+0x7dec bit9, phase 4 (BattleScaduleLose);
2. else no living monster → **victory**: bit8, phase 3 (BattleScaduleWin), SetChrStatusNoDisp for every party slot;
3. both: menu flag BC+0x7c4c = 0, EndBattleMenu, battle menu off (+0x6e0c), phase timers 0; returns 1. The party is tested first, so a simultaneous wipe-out is a defeat.

Asleep, paralysed, stopped, confused, berserk, off-field (Jump) and Mini/Toad actors keep their side alive; a hidden (HIDE, obj+0x8e = 0) monster that is not KO keeps the battle going; a monster with the no-death byte or a pending death script (HP ≤ 0, not KO) keeps it going. Stone counts as dead for both sides (a petrified party is a defeat).

**When it is checked.** On every scheduler pass (after the death scripts and CheckCounter, before the status ticks; also while the ATB is held), and — outside the pass — right after an action or script frame that set BC+0x7df0 bit17 (magic special 10, Self-Destruct: the exploding monster is gone the moment its action ends). Deaths inside an action are not checked until the action and every script frame in flight have finished (`CheckActionWait`, §8.8): a multi-hit action finishes all hits, a counter started by the last blow runs, a death script runs, then the pass decides. A decided battle ends the pass before the status ticks and the queue pop, so no further turn starts.

**Scripted results.** A BSC frame can set the result bits directly (flag bank 5: 0x1008 victory, 0x1009 defeat, 0x100A escaped; battle_scripts.md) and change the phase: `BATTLE_END` F0 → phase 6 (fade out, EndBattle), `SCENE_4` F1 → BC+0x6dec = 4 (EndBattle at once), `BATTLE_PHASE_5` F2 → phase 5 (escape). `GetBtlEndType` (**ARM** `endtype`; no caller in the binary) returns 0x200 (no living party), 0x100 (no living monster) or the escaped bit.

**Defeat vs Game Over** (the phases themselves: §8.17, EndBattle §8.18). `BattleSceneInit` sets the return mode BC+0x8bb0 from GameClass+0x17608 (corrected 2026-09-29: not `EndBattle`); **BattleScaduleLose** sets it to 1 (Game Over) **unless the encounter was started with BC+0x7dd4 bit1** (ScriptEncount "defeat allowed" — story battles you are meant to lose), and `EndBattle` to 3 when +0x7dd4 bit3 (from GetReferenceBattle(0,0,2) == 1) is also set with the defeat bit. `GameClass::ModeChange(+0x8bb0)` then leaves the battle: mode 1 is the title screen (there is no separate Game Over scene), 3 the field. The event script reads the outcome with GetReferenceBattle type 3: 2 escaped, 1 not defeated, 0 defeated.

#### 8.6.4 Retail census (bsc.dat + boot_data.dat; `ffd.bsc.census`)

* **Death hooks (bank-0 hook 3): 16 of the 645 distinct monster records**, all ending with `END_ACTION` (so all die afterwards): death-throes attacks — Avenger (Quake on all), Skull Warrior / Skull Knight (60 %: Cursed Gaze on a random member), Behemoth (Comet), Lufenian Soul (30 %: Brain Crush on the last attacker), Grand Mummy (50 %: Curse on the last attacker), King Behemoth (Meteor unless no party target); linked kills — the four Tobikage (one dies → the others are killed via `param[hp] = 0` + result bits 0/10 and the closing `APPLY`, reward pools set to 48 000 EXP / 30 AP, then a parting blow), Hell Minion ("B-Butch…": kills itself and makes Butch flee with result bit18); transformations / events — Asmodai (model swap), Elder (Esuna on the party, then **revives every dead monster with magic 388** and turns into another model, then hides), Gehenna and Priest (dialogue). No retail death script ends with `END` (0x00) — "the engine supports surviving a death hook, the shipped game never does".
* **Other hooks:** counter hook 1 in 285 records, init hook 0 in 92, confused hook 2 in **one** (Big Eye: casts Death on a random party member while confused).
* **No-death byte** (flag 0x8000): 86 sites (54 set, 32 clear) in boss scripts (Watchbeast, Baugauven, Asmodai, Skull Eater, Styx, Hecatoncheir, …) — invulnerable phases.
* **Result bit16 "cut down"** (flag 0x2010): Odin (magic 56), Iai (185), Zantetsusen (442) and Nil's script — the Zantetsuken death (action 0x1b).
* **Result bit18 "fled"** (flag 0x2012): 23 monster scripts — Sprinter, Cactuar / Cactuar King / Super Cactuar, Gilbird, Magic Pot, Cid, Mover, Ostrich, Snake, Vata, Cocytus, Niiyama … Fleeing is a KO without rewards.
* **Boss class +0xa4** (monster flags byte, body[27] & 6): bit1 on 104 monsters (mini-bosses: Captain, Chimera, Behemoth …), bit2 on 92 (story bosses and summons: Watchbeast, Asmodai, Titan, Shiva, Odin, Bahamut …), both on Antlion / Earth Eater. Bit2 selects the boss disintegration (0x19). Either bit makes act-bit13 attacks (Vacuum Wave, Malediction, Dark Judgment) miss and every spell without target flag bit3 miss (retail: Mini, Toad, Teleport, Tornado, Bite, Wave Cannon, Achilles Strike, Absorb Magic, Siren Song, Great Gale, Shuriken).
* **Revival data:** Raise (9), Araise (24, special 1), Phoenix Down (304), Regenerate (332) / 333 / 388 (mask 0xffff, special 3 = HP 9999 + MP 999: "restore everything"); 388 is cast by 20 monster-script sites (Hell Minion, Skull Eater, Bikke, Zombie Cap'n, Tobikage, Kobayashi, Tetsuya, Elgo, Nil, Soul Eater, Elder).
* **Self-destruct:** magic special 10 appears once (323 Self-Destruct): no rewards (act bit19), immediate battle-end check.


#### 8.6.5 Status lifecycle in one place (what an implementation must reproduce)

| step | status word (+0xb4: Poison … Curse) | timed statuses (k 0–17) |
|---|---|---|
| **land** | queued by `CalcAddStatus` (§7.5, **ARM**): nothing while the target has state bit16 (status lock); monsters never get Float (bit13 masked); minus the immunity mask +0x94; spells land when **IsMagicHit** hits (no second roll; status mode 3 picks one random bit), weapon / monster on-hit status needs `Rand(99) < chance` and a living, non-boss-class target (§6.5); result 0x81 on success, 2 on failure | queued by SetMagicDamage / `CalcMagicStatus` (**ARM**): skipped if timed immunity +0x98 bit k; time **halved with ≥ 2 live targets** except Doom; ATB reset lands iff `Rand(100) ≤ t`; Float never on monsters or status-immune-bit13 actors |
| **apply** | at the apply step, `AddStatus` (**ARM**): Stone on a monster = HP 0 (death), on a party member = ClsDeadChrStatus + ClearCommand + Stone bit (stays present, targetable only with Stone-allowing masks, counts as dead for CheckBattleEnd); KO = HP 0; Petrifying adds 5 to the count (Stone above 19); Mini / Toad **toggle**; Venom clears Poison; Poison / Venom (re)start the tick timer; Sleep / Paralysis (re)start timer and accumulator and ClearCommand; **Confuse / Berserk (re)set their turn counters** (8 ± 1 / 8, +1 when self-inflicted), ClsChrGuard, ClearCommand and — if the actor was queued — an immediate auto command (§8.7); Silence / Toad stop a song and Runic | `SetMagicStatus` with the queued time (**ARM**, §2.5): factor statuses overwrite the factor and replace the timer (a weaker re-cast does not shorten a stronger one — §2.5 table); Stop keeps `max(old, T)`; Doom keeps a lower running count; Image count = min(2, t) |
| **run** | §8.5 per pass (poison, sleep / paralysis rolls, petrification) and per own turn (Confuse, Berserk) | §8.5 per pass |
| **end** | `ClsStatus` (**ARM**) with the removal mask: Stone removal also clears Petrifying; Sleep / Paralysis removal clears their timers and ClearCommand; Confuse / Berserk removal ClearCommand; Mini / Toad removal flags the model change; **KO removal = revival** (§8.6.2); physical HP damage removes Confuse and Sleep | expiry (§8.5) or removal by a dispel-type spell (magic special 4: timers and factors reset, state & 0xffffff43, Berserk cleared) |
| **KO** | ClsDeadChrStatus: all cleared except Mini / Toad on party members, Stone, KO, bit15+ | all cleared (state & 0x430000) |
| **revival** | nothing restored (ClsDeadChrStatus runs again) | only the auto statuses (+0x9c, re-applied with t = 10 — also every pass, after every apply step and at KO) |

**Party vs monster** (all **ARM**): Float never lands on monsters; Stone kills a monster but only disables a party member; KO keeps Mini / Toad only on the party; revival HP (monsters full); Sap on a monster marks result bit17 (drained death action); a confused monster with a confused hook runs that script instead of the auto-attack; monsters never reach the command menu, so `CheckPlayerAutoCommand` only re-plans them when a status lands while they are queued. **Untargetable actors** (off-field: state bits 10/17, a Jump in the air) are skipped by SetTarget and by the status ticks' "living, on-field" test, but still count for CheckBattleEnd.

### 8.7 Automatic actions: Confuse, Berserk, AI-controlled guests (**ARM**, 2026-09-22, toolkit 0.10.0)

Models: `ffd/battle/auto.py` (`check_player_auto_command`, `check_enemy_auto_action`, `set_command`, `set_atk_target_buf`, `create_target_id_list`, `enemy_cursor_key`, `set_random_target`) and `scheduler.start_battle_script` / `set_start_action`. Oracle cases `autoplayer`, `autoenemy`, `setcmd`, `tgtbuf`, `tgtlist`, `startscript`, `startaction` and `schedauto` (a whole scheduler pass with CheckPlayerAutoCommand, CheckEnemyAutoAction, SetCommand, SetStartAction, CheckBattleEnd and the status ticks all executed natively) — 1 500/1 500 each; model coverage 99 % of `auto.py` (unexecuted: float saturation in the cursor key); mutation-tested with boundary-value generators (§12).

**The "unknown auto-action codes" are target modes.** The values written to +0x490 (queued command) / +0x434 (current action) — 2, 4, 5, 6 — are not action kinds: +0x434 is an int[4] of *target modes per pass* (indexed by the pass counter +0x41c), consumed by `SetAtkTarget(a) = SetAtkTargetBuf(+0x434[pass], a, +0x448[pass], mask 0)`. The action itself is always the ordinary attack: command 1 (Attack) for party members, play action 1 (attack) for monsters. The old reading "kind" (0.9.8 §8.5 / §13) is withdrawn (contradictions.md).

#### 8.7.1 Party members — `CheckPlayerAutoCommand` (fx:67767)

Called when a member's ATB fills (BattleScaduleMain, instead of opening the menu) and by AddStatus when Confuse/Berserk lands on an actor that was already waiting (result bits 19–21):

```
neither Berserk (status bit9) nor Confuse (bit10)
    → return StartBattleScript(0, a, 4, a.script_id)       the member's own AI (guests); −1 → 0 → menu
menu open for this member (BC+0x6e20 == a) → EndBattleMenu
queued target +0x4a0 = self
Confuse:           Rand(9999) ≤ 6999 → mode 2  (70 %: a random PARTY member — itself included)
                   else           → mode 6  (30 %: a random monster)
Berserk only:      mode 4, queued target +0x4a0 = null  (no draw)
Berserk + Confuse: as Confuse; if the roll gave 6, the first command in the member's list
                   (+0x2b4, −1-terminated) whose default action (+0x26) is 1 is looked up and,
                   if its target class (+0x1c) has bit3, mode 5 (every monster)
+0x490 = mode, +0x478 = 1 (one pass), SetCommand(a, 1)                        → return 1
```

`SetCommand` (fx:67827, **ARM** `setcmd`) is the same routine the menu uses: result bit19 off; KO/Stone → stop; +0x474 = command; charge = base·command+0x10/100 where base = the actor's turn (CalcMyTimer) — or `time_unit·16` (command flags +0x12 bit1) or the cast time of the queued spells (bit2: the largest `turn·magic+0x1c/100`, at least 125 % of their mean with several spells); **while Berserk or Confused the charge is at least base/4** — so the auto-attack, which the menu Attack does at once (Attack's +0x10 is 0 %), waits a quarter turn on the charge bar; party members × (100 − MEMBER_STATUS+0x14c) % (clamped); +0x414 = charge, +0x410 = 0, +0x13c = command+0x14 (the next ATB delay %), result bit20 (charging); stances end (state bits 24/25, bit20 unless the new command is Defend (3), song bit21 with +0x638/+0x500 and ClsWaitEffect, bit23, act bit8 parry, state bit28, act bit20); command+0x16 ≠ 0 → wait pose; an able actor with no charge joins the command queue at once (bit20 → bit21). When the member's turn is popped, BattleScaduleMain copies +0x490.. → +0x434.. and starts action 10 (the command) — from there it is a normal Attack (ChrActionStart / ChrActionAttack, §6): **weapon, both hands, row, Mini/Toad, Berserk ×1.5, criticals, on-hit status are all the manual Attack's**; the only differences are the target mode and the extra charge. Retail: Attack (1) has target class 0x85; command 49 "Attack" 0x88 (bit3) and 43 "Debug Attack" 0x8f are the variants that turn a berserk-and-confused member's monster roll into an all-monster attack.

**Targets.** Mode 2 draws from party slots 0..party_count−1 with `SetRandomTarget(0, 0)` — the confused member **can hit itself**; mode 6 draws from the living monsters (front row weight 3, back row 2, decoys first, §5). Mode 4 without a chosen monster: for a party attacker the **first monster in cursor order** — the drawn, living monsters of slots 5–12 sorted by `CreateTargetIDList`'s key descending (left edge `x − w/2` in bits 20+, bottom `y + h/2` in bits 8+, `8 − (slot−5)` in the low byte; x, y = BTLACT +0x63c/+0x640, w, h = the model's size floats) — i.e. the right-most monster on screen, ties to the lower one, then to the lower slot; **a Berserk member always attacks the same monster** (the one the target cursor starts on) and only falls back to a random monster when no monster is drawn. The cursor pick bypasses SetTarget's checks (off-field / Stone rules) — only KO/Stone monsters are excluded by the list itself.

**What ends it.** Confuse: its own-turn counter +0x238 (8 ± 1, or 9 ± 1 when self-inflicted, set by AddStatus; −1 per InitATBWait, i.e. per own turn), which on expiry starts action 0x10 (walk back) if the actor is idle and alive; a physical hit that shows HP damage (SetNormalPhysicAttack: result bit4 and Confuse or Sleep → remove 0xc00); KO/Stone (ClsDeadChrStatus); a status-removal spell or item with mask bit10 (retail: Basuna, Esuna, Esunaga, Unicorn, Chakra, Heal Waltz, Full Cure, Remedy, Regenerate, 333, 388). Berserk: +0x23c (8, 9 self-inflicted) per own turn — no walk-back; KO/Stone; removal with mask bit9 (the same list **plus Dispel**, which also clears bit9 through magic special 4); physical hits do **not** end Berserk. Both: AddStatus applying Confuse/Berserk calls ClsChrGuard and ClearCommand (the queued command is lost) and re-plans at once (CheckPlayerAutoCommand) when the actor was waiting in a queue.

**Haste/Slow/ATB.** Nothing special: the gauge runs at the actor's speed factor; the counters run per own turn, so a hasted confused member recovers sooner in real time. **Command sealing** does not apply: the auto path never consults the menu's enabled table — it always issues command 1; the only gate left is ChrActionStart's block mask (command +0x18: for Attack 0x18c0 = Stone, KO, Sleep, Paralysis), so Silence, Toad or a sealed Attack slot never stop an automatic attack (MEDIUM: ChrActionStart is decompile-read). Mini/Toad members still attack (their physical damage rules apply).

#### 8.7.2 Monsters — `CheckEnemyAutoAction` (fx:68705)

Called when a monster's turn is popped from the command queue:

```
Berserk (bit9):  play action BC+0x81c4 = 1; mode 2 (random party member), except
                 Berserk + Confuse with Rand(9999) ≤ 6999 → mode 6 (a random fellow monster)
Confuse only:    a bank-0 hook 2 ("confused" hook) exists → return 0
                 else play action 1; Rand(9999) ≤ 6999 → mode 6 (70 %: a fellow monster), else 2
neither:         return 0
+0x434 = mode, chosen +0x448 = null, pass +0x41c = 0, passes +0x420 = 1        → return 1
```

1 → BattleScaduleMain starts action 0x12 (EneActionStart → SetPlayAction(a, BC+0x81c4 = 1) → the physical attack with the monster's own stats); 0 → `StartBattleScript(0, a, 4, id)`, which for a **Confused** actor enters **hook 2 instead of the turn body** (and then does not count a turn in +0x19c). Retail: exactly one monster has a confused hook (Big Eye: `TARGET random_party; ACTION magic 44 Death`); every other confused monster uses the 70/30 auto-attack. Both sides are "mostly self-destructive": a confused party member attacks its own side 70 % of the time, and so does a confused monster (mode 6 = monsters); Berserk + Confuse keeps the 70/30 split on both sides; a berserk monster attacks a *random* party member, while a berserk party member always attacks the *front* monster.

AddStatus also runs CheckPlayerAutoCommand on a monster that was waiting in a queue when Confuse/Berserk landed: it gets a player-style `SetCommand(a, 1)` (a quarter-turn charge, target mode in +0x490 that monsters never read) and is re-queued; its turn then goes through CheckEnemyAutoAction as above.

#### 8.7.3 Retail census

* Confuse sources (magic status mode 1, mask bit10): Confuse (11), Headbutt, Whack, Entice, Bite, Temptation, Slap, Brain Crush; monster on-hit Confuse: Evil Bat, Skull Eater ×2, Gilbird, Soul Eater ×2. Berserk sources: Berserk (16), Brain Crush (479). No monster inflicts Berserk on hit.
* Immunities (monster +0x30): 330 of 645 monsters immune to Confuse, 284 to Berserk.
* Cures listed above; Dispel is the only Berserk-only cure.

### 8.8 The frame driver: actions and scripts in flight (**ARM**)

`BattleScadule` (fx:64106, **ARM** `scadule`) once per frame:

1. `DamageActionExec` returns 1 (numbers on screen) → stop.
2. apply request BC+0x7db4 → `ReflectionDamage`; 1 (a death / revival / stone action started) → stop.
3. anything in flight (inlined `CheckActionWait`, **ARM** `actwait`) → `ChrActionExec`, else `BattleScriptExec`; then BC+0x7df0 bit16 off and, if bit17 (Self-Destruct, magic special 10), bits 16/17 off and `CheckBattleEnd`. Stop.
4. otherwise BC+0x7dec bit14 (roster changed) off and the phase runs: 0 the start message (Preemptive strike! 0x109 / Sneak attack! 0x10a / Back attack! 0x10b), BC+0x7df4 |= 0x100, the message timer BC+0x7d70 = max(1, msg_unit·40/16) if unset → phase 1; 1 SetChrWaitAnim for every present actor → phase 2; 2 `BattleScaduleMain` (§8.5); 3 Win; 4 Lose; 5 Escape; 6 End; 7 Teleport.

**Sequence numbers** (BC+0x8130). `SetStartAction` (**ARM**) and `SetPlayAction` (nested action) give every action record (+0x508+0x20·depth: id, **+0x50c sequence**, step +0x510 …) and `StartBattleScript` (**ARM**) every frame (BC+0x81cc+0x2c·i: bank, requested mode, **+8 sequence**, owner / selected / attacker slots, pc, 0xff, −1, −1) the value `++BC+0x8130`. "In flight" = any pending actor's top record or any frame (0..BC+0x81c0) with a sequence ≥ 0; CheckActionWait then lowers BC+0x8130 to the highest live number. `BattleScriptExec` steps its top frame only while `BC+0x8130 ≤` that frame's number — so the newest thing started always runs first and an interrupted action or script resumes when the newer one ends (a counter started during an action, a script started by a hit, a death script). This is the whole arbitration; there is no separate "action queue" besides the ready queue of §8.5.

**StartBattleScript(bank, a, mode, id)**: refused (0) when 31 frames are open or id = −1; modes 4 (the turn) and 100 (formation monitor) enter at the record body (+8) — **a Confused actor's mode 4 enters hook 2 instead** — and bank 0 mode 4 counts a turn (+0x19c); other modes enter at record + 2·mode + hook[mode] and fail when that hook is negative; the frame stores the *requested* mode, BC+0x81c8 = 0, actor +0x174 = −1.

**SetStartAction(a, id, quiet)**: BC+0x7df4 bit3; the actor enters the pending table (its old entry, else the first free one; nothing when all 13 are taken); action 10 with equipment flag 0x8000 → break-damage-limit bit; **the action stack is reset to depth 0**; acting byte 1; SetChrStatusNoDisp unless `quiet`. Action ids (ChrActionExec): 1 attack, 2 magic, 10 command, 0xb magic use, 0xc magic effect, 0xd protect, 0xe Libra, 0x10 walk back, 0x11 end, 0x12 monster action, 0x15 transform, 0x16 monster return, 0x17 drained, 0x18 death, 0x19 boss death, 0x1a rewards + hide, 0x1b cut down, 0x1d swap, 0x20 self-destruct, 0x21 chain explosion.

### 8.9 The action layer: ChrAction / EneAction (**ARM**, whole-action oracle, 2026-09-28)

Everything between "an action was started" (§8.8) and the resolution primitives of
§§5–7. Model: `ffd/battle/action.py`; verification: `tools/action_oracle.py` runs the
original `BattleScadule` **frame after frame** with every gameplay routine native and
only presentation stubbed, and compares the whole outcome (§12).

#### 8.9.1 The action stack, the dispatcher and the wait rules

Each actor carries a **stack of action records** at `BTLACT+0x508 + 0x20·depth`
(depth `+0x608`, −1 = empty): `{+0 id, +4 sequence number, +8 step, +0xc..+0x1c scratch}`.

* `SetStartAction(a, id, quiet)` (§8.8) **resets the stack to depth 0** and puts the actor
  in the pending table (BC+0x8138[13], count +0x8134).
* `SetPlayAction(a, id)` (fx:80193) **nests**: an actor already in the pending table gets
  depth + 1, a zeroed record, the id and the next sequence number — so the nested action
  runs first (higher sequence, §8.8) and `ResetAction` pops back to the caller's step.
* `ResetAction` pops one level (depth − 1); at depth 0 it clears the acting byte +0x504
  and removes the actor from the pending table.

`ChrActionExec` (fx:71071, called once per frame from `BattleScadule`) walks the pending
table **in table order** and runs, for each entry, the *top* record whose sequence number
is ≥ BC+0x8130:

| gate | rule |
|---|---|
| actor absent | `ResetAction` (drop it) |
| BC+0x6ce8 ≥ 1 (`SetWaitAct` counter) | only actors with the wait byte `+0x506` run |
| `+0x610` = another actor | wait while that actor's acting byte is set |

It returns 1 if any action ran; `BattleScadule` then skips the script VM this frame.

**Action ids** (`ChrActionExec`'s dispatch table; the id is what `SetStartAction` /
`SetPlayAction` stored):

| id | routine | what it is |
|---|---|---|
| 0 | — | idle: `ResetAction`, `InitATBWait`, wait pose |
| 1 | `ChrActionAttack` | one physical command (one or two swings per pass) |
| 2 | `ChrActionMagic` | a cast / an item use (play action 2) |
| 3 | — | Defend: guard pose, state bit20 (damage halved) |
| 4 | — | Change (row): row ^= 1 unless status 0x4c0 or state 0x20c00 |
| 10 | `ChrActionStart` | **a party member's command** (the orchestrator) |
| 0xb | `ChrActionMagicUse` | the spell / item *effect* |
| 0xc | `ChrActionPlayMagicEffect` | the spell's visual effect (presentation) |
| 0xd | `ChrActionProtection` | **Cover** (the covering ally's walk) |
| 0xe | `ChrActionRibra` | Libra readout |
| 0xf | — | "No effect." message |
| 0x10 | `ChrActionMoveBasePos` | walk home |
| 0x11 | `ChrActionEnd` | the tail of a monster action |
| 0x12 | `EneActionStart` | **a monster's action** |
| 0x15 / 0x16 | `EneActionTransform` / `EneActionReturn` | model swap / revival fade |
| 0x17 | — | "drained" message, then 0x18 / 0x19 |
| 0x18 / 0x19 / 0x1b | `EneActionDead` / `BossDead` / `ZanntetuDead` | the three death animations (§8.6) |
| 0x1a | — | rewards + hide |
| 0x1d | `EneActionSwap` | monster-set swap |
| 0x20 / 0x21 | `ActionMyExprosion` / `ActionChainExprosion` | Self-Destruct / chain explosion |

**Unknown ids stall for ever** (the dispatcher returns "ran" without touching the record);
no retail path creates one.

#### 8.9.2 A party command, end to end (`ChrActionStart`, fx:87744)

Steps (record `+8`), with the pass loop that makes multi-hit commands work:

| step | what happens |
|---|---|
| 0 | hands in use cleared; equipment flag 0x8000 → break-damage-limit; `CheckEnemyPosition` (monster rows). Only in phase 2 and while BC+0x7dec bit10 is clear: a status in the command's block mask (command +0x18) **ends the command here**; a party member without status 0x1ef0 may trigger a **Fusion** (§8.9.6) |
| 1 | walk forward (commands with flags bit0, actors with +0x62c) |
| 2 | the command name as a top message (flags bit1, unless flags bit2 with a spell id); a blocked command → 0xca |
| 3 | act bits from the command flags (12→0x800, 13→0x1000, 14→0x8000, 15→0x40000, 6→0x4000000); then either the command's **bank-1 script** (`StartBattleScript(1, a, 4, script − 1)` — command body[20..21] is the script id **+ 1**) or its **default play action** (`SetPlayAction(a, command +0x26)`) → 100 |
| 100 | next pass: `pass + 1 < passes` (+0x420) → the queued command (+0x474..) becomes the current one (+0x468 = +0x4d0) → 300 → 0x12d: if the actor can still act and both sides still have a living member → back to **step 0**; else → 200 |
| 200 | **Backup** (§8.9.3) → 0xc9 → 0xca |
| 0xca | Focus charges reset unless flags bit7; backup allies walk home; a Confused actor with ≤ 1 turn left recovers; walk home → 0xcb |
| 0xcb | `end_command`: transient state bits off (state &= 0x3fff0bff), +0x630 = 1, act &= 0x81f8071f, damage rate 100, overrides 0, the action record +0x418..+0x467 cleared (magic / item −1), `ResetAction`, and the **ATB restarts** when +0x62e is set |

The physical branch (`ChrActionAttack`, fx:88275) does **one swing per pass** over steps
0/1 → 2..4 → 5, with the record counting swings (+0xc), the status-message index (+0x10)
and the ally to wait for (+0x14):

1. first swing only: `SetAtkTargetBuf` with the pass's mode/target;
2. `SetUseWeaponParam(hand = swing number)`;
3. **Cover** — `CheckProtect` on the first target (never for a backup swing, §8.9.5);
4. **counter stance** — a *single* target with act bit8 blocks when `Rand(100) ≤ its +0x21c`
   → step 500 (the blocker counterattacks, the swing is cancelled);
5. `CheckClitical` (sure hit + ×1.5 and a screen flash), resolved list built from the target
   list with reflect alternates, `stamp_hit_by`, then `SetNormalPhysicAttack` per target;
6. steps 2–4 show the status messages of +0xc4 (Petrify / KO end the attack) and wait for a
   covering ally; step 5 requests the damage phase, lets a two-handed fighter (+0x15c) swing
   again, and ends the attack. **No target at all → the attack ends without a damage phase.**

The magic / item branch (`ChrActionMagic`, fx:88638 → `ChrActionMagicUse`, fx:88949 →
`ChrActionPlayMagicEffect`, fx:89271) is in §7 for the numbers; the orchestration is:

* **step 0** flash; a spell with special 5 cast from a script resolves immediately;
* **step 1** spell: name message, Silence/Toad test outside a script frame, MP payment for a
  party member ("Insufficient MP." → 400), charge-time factor, multi-cast counter;
  item: the item id in +0x470, the effect id from the item (+0x1c / +0x22 / +0x24 by action
  type), the bag check (or the item equipped in a hand), consumption for use-flag bit4 items
  (`GameClass::AddItem(id, −1)`), and **item flag +0x26 bit6 disables counters for this
  action** (BC+0x7df0 bit1);
* **step 2** the spell's own bank-1 script (`StartBattleScript(1, a, 4, magic +0x36)`) or
  `SetPlayAction(0xb)`;
* `ChrActionMagicUse` then runs the effect: specials first (10 Self-Destruct → action 0x20,
  11 → 0x21, 12 revives every KO'd reserve monster, 13 marks every target hit without
  damage), `SetMagicTarget` (**Runic**), `SetMagicHit` (hit rolls + **Reflect**),
  `SetTargetMagicDamage`, `CalcActivateParam` (battlefield element), the visual effect
  (action 0xc), then the **reflected** targets get their own effect pass, the resolved list
  and hit-by stamps are rebuilt, Libra (special 6) opens action 0xe, and step 200 requests
  the damage phase and the apply step.

#### 8.9.3 Backup (`ChrActionStart` step 200) — HIGH

After an attack command whose flags have **bit6** (retail: Attack, Debug Attack, Attack␣ —
commands 1/43/49) and that is not itself a counter/backup (act bit26 set, bit28 clear),
every other able ally with **state bit23** (slots 12 → 0) joins in: it copies the attacker's
target mode and target, its first menu command whose default play action is 1 decides the
mode (4, or 5 = all monsters when that command's target class has bit3), it gets command 1
at **50 % damage**, result bit27 (a backup swing: no Cover check, no status messages) and
`SetPlayAction(ally, Attack's play action)`. The sequence counter is rolled back to the
first ally's number so **all backup swings run in the same frames**, and the message
"Backup" (0x13b) is shown. State bit23 is set by the **Backup command (36)**, bank-1 script
836 — the only site in retail.

#### 8.9.4 Counter (`CheckCounter`, fx:70592) — HIGH

`CheckCounter` runs **once per scheduler pass, before `CheckBattleEnd`** (§8.5), i.e. after
the damage of an action has been committed and applied, never inside the attack itself.

1. Finished counters are reset first: result bit24 → damage rate back to 100.
2. Then, slot 0 → 12, every present actor with **result bit23** (set by `DamageActionExec`
   for every actor with result bit0/bit1 in the commit step, **unless BC+0x7df0 & 3**) loses
   bit23 and, if no counter has started this pass and it can act (no Stone/KO/Sleep/Paralysis
   0x1cc0, not Berserk without status lock, not Stopped without lock) and its **last attacker
   +0x4f0 is on the other side**:
   * its **bank-0 counter hook (hook 1)** starts and runs at once (result bit24,
     BC+0x7df0 |= 0x201); if the script yields (an `ACTION`), the pass ends there;
   * otherwise a **party member** that was hit physically this phase (+0x1a4 bit0) rolls
     `Rand(100) < member+0x13c` (the Counter ability, 50 %); the attacker must still be alive
     → command 1 (Attack), one pass, **50 % damage**, result bit24, BC+0x7df0 |= 0x201,
     message "Counter" (0x13a). The pass ends.
3. Every visited actor's +0x1a4 hit flags are cleared; slots after the one that countered are
   visited on the next pass. At the end BC+0x7df0 bits 0/9 are cleared.

Consequences, all confirmed by the whole-action oracle:

* **Counters cannot counter counters**: while a counter runs, BC+0x7df0 bit0 (and bit9) are
  set, and `DamageActionExec` then does *not* set bit23 on its victims. The same bit9 also
  suppresses the last-attacker stamps, so a counter never becomes anybody's "last attacker".
* **Item flag bit6** (9 retail items: Phoenix Down, Golden Needle, Maiden's Kiss, Mallet,
  Echo Grass, Eye Drops, Antidote, Sacred Candle, Remedy) sets BC+0x7df0 bit1 for the action,
  which has the same effect: using them never provokes a counter.
* **A miss counts.** bit23 is set for result bit1 (missed) as well as bit0, so a whiffed
  swing still makes the target counter-eligible — but the party's `member+0x13c` roll
  additionally needs +0x1a4 bit0 (a physical *hit*), so only script hooks react to a miss.
* **Periodic status ticks provoke counters.** A poison/venom tick and a **Regen** tick set
  result bits 0/4 and request the damage phase (§8.5), so the ticking actor gets bit23 and
  counters **whoever last hit it** — a stale +0x4f0. Sap does not (it writes HP directly).
  35 of the 285 retail counter hooks do not validate the incoming hit (§8.9.10), so this is
  reachable in the shipped game; the other 250 test `hits_taken` (+0x1a4) first and fall
  through on a tick.
* **Death suppresses a counter** (KO/Stone in the status test), and the party's roll also
  requires a living attacker; a monster whose *script* counters does not check the attacker.
* **Where it sits in the stack**: the counter is an ordinary action started with the next
  sequence number, so it runs **before** the interrupted action's remaining steps and the
  interrupted action resumes untouched when the counter's record pops (§8.8). Counter
  actions are started from the scheduler pass, so an action that is still in flight
  (`ChrActionExec` returned 1) delays the pass — and with it every counter — until it ends.
* The **counter stance** (act bit8, `+0x21c` %) is a different mechanism (§8.9.2 step 4): it
  is tested *inside* `ChrActionAttack`, cancels the incoming swing, and is set by the
  **Riposte command (33)**, bank-1 script 833 (`+0x21c = 50`, +0x254 = 52, +0x258/+0x25c =
  100) and by the monster skill *Bonecrusher* (magic 169, script 170).

#### 8.9.5 Cover (`CheckProtect` fx:85325 + `ChrActionProtection` fx:89434) — HIGH

* **Only** a monster's physical swing in `ChrActionAttack` (never a backup swing, never a
  spell, never a counter's swing — a counter is an Attack command, so it *is* covered) at a
  **party member in critical HP** (state bit29, HP ≤ maxHP/8) that is not KO/Stone/off-field.
* Candidates are the other **party** slots 0..party−1 **in slot order**: present, not the
  attacker or the target, no status 0x1ef0, no state 0xc02, each rolling
  `Rand(100) < member+0x140` (the Cover ability = 100 %). An ally already in the target list
  is skipped **after** its roll (the RNG draw still happens). The first success is kept;
  later successes replace it **only if they have more HP**.
* The coverer is stored as the **alternate** BC+0x7f80[0] (the alternates list is cleared
  first) and counted in BC+0x7f78. Because the resolved list is built from the target list
  with `result bit2` → alternate substitution, Cover replaces **the damage recipient only**:
  the target list, `+0x4f0` last-attacker stamps and every later reaction see the *coverer*
  as the hit actor, while the covered member keeps its command and its ATB.
* `ChrActionProtection` (action 0xd, nested on the coverer) walks the coverer in front and
  gives it the covered member's row (its own row is saved in the record); the attacker waits
  (+0x506 / step 2, else 15 frames); step 1 walks back, restores the row and clears
  +0x4e0/+0x4e8.
* **A new target build cancels a pending Cover**: `SetAtkTargetBuf` (and `BSC_SetTarget`) clear
  the alternates *and* the Cover count through the u64 store at BC+0x7f74 — so the coverer only
  survives to the damage step of the swing it was rolled for.
* **One coverer per swing** — `CheckProtect` clears the list and keeps a single alternate, so
  Cover cannot nest or chain; a multi-target swing only ever covers **the first target**
  (`CheckProtect` is called with target 0). Cover and Reflect use the same alternates array,
  so they never apply to the same target (a physical swing is not reflectable).

#### 8.9.6 Reflect (`CheckRefrec` fx:83826, inside `SetMagicHit` fx:84604) — HIGH

* Reflectable = **magic flags bit0** and a caster without state bit12 and a target with
  Reflect (state bit5) that is not KO/Stone. Retail: 226 of 679 magic records are
  reflectable; every item effect (category 0), every summon, every job skill and 215 of the
  monster skills are not (§8.9.10).
* The bounce destination is drawn by `SetRandomTarget` from the side **opposite the
  reflecting target** with the last `SetAtkTargetBuf` mask (status-removal spells add their
  Stone/KO bits): a party Cure reflected off an ally lands on a **random monster**. No
  candidate → no bounce.
* It happens **per target inside `SetMagicHit`**, after `IsMagicHit`: the destination rolls
  its own `IsMagicHit(reflected = True)` (the sure-hit rules minus the Reflect exemption) and
  gets result bit0/bit1; the reflecting target gets **result bit2** and keeps the destination
  in BC+0x7f80[i] of *its own* index. The destination is **never** tested for Reflect again,
  so a spell bounces **at most once**.
* Multi-target spells bounce **per target**: each reflecting target draws its own destination,
  and the spread/halving of §7 was already decided by the original target count.
* Bookkeeping: the **target list keeps the original targets**; the **resolved list**
  (= what takes damage and receives the hit-by stamps) substitutes the alternates. Both are
  visible to scripts — this is the inconsistency GPT-5.6 Sol asked to preserve: a BSC cast
  reads the original target from the frame (+0x28) while the damage went to the reflected
  actor.
* **Stale bit2 (a NULL dereference in the original).** Result bit2 survives until the apply
  step (`ReflectionDamage`: result &= 0x5ffcf000). `SetAtkTargetBuf` clears the alternates, so
  if a *physical* swing targets an actor whose bit2 was never cleared, the substitution puts
  **NULL** in the resolved list and `ChrActionAttack` writes through it (+0x5ec, the hit-by
  stamp) — a crash on a device. Retail clears bit2 before the next action; the state needs a
  damage-phase script hold with no script to `APPLY` it (MEDIUM, contradictions #50). The model
  raises `OriginalNullDeref` there; an engine may assert. No vector covers it.
* Ordering: **Runic** (`SetMagicTarget`, magic flags bit9 + state bit28) steals the spell
  *before* targeting; then Cover (physical only), then Reflect (magic only), then damage /
  status, then the commit, then Counter. `ChrActionMagicUse` step 2 replays the visual effect
  for the bounce destinations, deduplicated by slot — with the quirk that the check compares
  a *target* slot against kept *destinations*, so two targets bouncing to the same actor both
  play their effect (§8.9.11).

#### 8.9.7 Monster actions (`EneActionStart` fx:89854, `ChrActionEnd` fx:89717)

A monster never runs `ChrActionStart`. Its turn comes from the ready queue (§8.5) as a
bank-0 script (mode 4) or, with `CheckEnemyAutoAction`, as action 0x12 directly (§8.7):

1. `BSC_SetAction` (the script's `ACTION` op) or the auto-action path sets the target
   (`BSC_SetTarget` / the actor's own +0x434 mode), stores the chosen target in +0x618,
   clears state bits 13–15 and act bits, re-applies the pending ATTACK_MODS status, and
   starts **action 0x12** with the play action in BC+0x81c4 (1 attack, 2 magic/item…);
2. `EneActionStart` step 0 nests that play action (`SetPlayAction`) — so the same
   `ChrActionAttack` / `ChrActionMagic` machinery as a party member runs;
3. when it pops, step 1 turns the record into **action 0x11** (`ChrActionEnd`) at step 0:
   resolved list + damage phase → apply request → poses and walk home → `end_command`.
   A monster's ATB restarts at its script's `END_ACTION`, not here (+0x62e is normally 0).

So the *difference* between player and monster actions is the entry (command record +
`ChrActionStart` vs script/auto + `EneActionStart`) and the exit (`end_command` at step
0xcb vs `ChrActionEnd`); the middle — targeting, Cover, Reflect, damage, status, commit,
apply, counters — is shared code.

#### 8.9.8 Special action paths

| path | notes |
|---|---|
| **Fusion** (`CheckInvokeFusion` fx:85515, `ChrActionStart` steps 500–502) | rolled at step 0 for a party member — **§8.12 (ARM)** |
| **Self-Destruct** (magic 323, special 10) | action 0x20 targets the caster itself, stamps hit-by, queues its own KO (+0xe0 bit7) and act bit19 → **no rewards** (§8.6) |
| **chain explosion** (action 0x21, special 11; `ActionChainExprosion` fx:90659) | **no retail spell uses special 11**. Step 0 plays the Self-Destruct (0x20) on the caster; step 1 picks the first other present, living actor of the caster's side without a pending KO — and **starts action 0x21 on a by-value stack copy of it**, so only the BattleClass side effects survive (a pending-table entry + sequence number for that slot, BC+0x6ce8 += 1 when the copy was acting) while the real actor stays idle. The chain never propagates and the stale pending entry keeps `IsChrAction` busy: **the battle soft-locks** (the oracle's runs hit the 600-frame cap). **ARM** (`solo` kind, 400/400) |
| **Transform** (0x15) / **Return** (0x16) | Mini/Toad model swap (`SetEnemyTransformStatus`) and the revival fade; presentation + the record counters |
| **Swap** (0x1d) | exchanges the monster sets (result bit26), killing the living ones quietly and bringing the dead ones in at full HP; sets the roster-changed bit BC+0x7dec bit14 |
| **Libra** (0xe) | HP/max readout (`???/???` for boss-class targets) + one weakness message per frame |
| **Steal / Mug / Pickpocket** | commands 30 / 31 / 28 → bank-1 scripts 830 / 831 / 828, ordinary `ChrActionStart` commands whose script does `ATK_STEAL` (§8 of battle_scripts.md); Mug first runs `ACTION ability 1` (a real Attack) and only steals when +0x1a4 shows a hit |
| **Draw Attacks** (44) | script 99 sets state bit25 (decoy: always picked by random targeting) |
| **Attune Blade / Runic** (39) | script 839 sets state bit28 (the Runic stance `SetMagicTarget` looks for) |
| **Jump / Throw / songs** | ordinary commands whose bank-1 scripts drive them; not opened in this phase (§13) |

#### 8.9.9 Logic vs presentation

**Gameplay** (must be reproduced): the action stack and its sequence numbers, every step
transition, target/resolved/alternate lists, the hit-by stamps, act/state/result bits, the
damage-phase and apply requests, RNG draw order, Cover / Reflect / Runic / counter decisions,
`end_command`, the ATB restart rule.

**Presentation** (free to reimplement): `MovePos` walks (its *return* is an input to the
model: "a movement started"), `SetChrWaitAnim` / `SetChrStatusNoDisp` / `PlayAttackMotion` /
`PlayAttackEffect` / `PlayTargetMagicEffect` / `SetStatusPal` / `PlayMissEfc` / sound,
screen-effect layers (BC+0x50 / +0xa8 — but their *mode words* gate `IsBtlWait`, §8.10.2),
the message strings and their timers, the frame counts inside the transform / death /
boss-death animations, the sprite flash of a critical hit, and `+0x83d`.

The oracle stubs every presentation call and compares the **call order**, so the model
records them as hooks; an engine may drop them entirely as long as the gameplay state and
the number of *frames* an action occupies do not have to match the original.

#### 8.9.10 Retail census (`tools/battle_census.py`)

* **counter hooks**: 285 distinct bank-0 records have hook 1 — **250 validate the incoming
  hit** (`IF_STATUS field 7 = +0x1a4`, or `IF_HIT_BY`) before acting, **35 do not** (Watchbeast,
  ???, Sacred Dragon, Asmodai, Green Keeper, Blood Sucker, Ice Beast, Shiva, Sahagin, Styx,
  Bikke, Electrofish, Baugauven ×2, Grenade, Ifrit, Djinn, Purobolos, Tobikage ×6, Elder,
  Emperor, Satellite, Dark Flow…) — these react to *any* bit23, including poison / Regen
  ticks (§8.9.4).
* **abilities**: Counter % (member modifier 1) = the **Counter** ability (+50 %; a debug
  ability gives +100 %); Cover % (modifier 2) = **Cover** (+100 %); modifiers 8/9
  (ambush prevention) = **Vigilance** (+100 % both); modifiers 17/18 (after-battle party
  HP/MP %) = **Recover** (+1 %); modifier 15 from equipment = **Faerie Bangle** (+3 %).
* **commands**: flags bit6 (Backup trigger) on 1 Attack / 43 Debug Attack / 49 Attack␣ only;
  bits 12/13/14 on the same three; bit15 unused; bit11 (blocked at 3 Focus charges) on Focus.
* **stance bits**: state bit23 ← command 36 Backup (script 836); state bit28 ← command 39
  Attune Blade (839) and magic 466 Absorb Magic (466); act bit8 ← command 33 Riposte (833)
  and magic 169 Bonecrusher (170); state bit25 (decoy) ← command 44 Draw Attacks (99) and
  magic 171 Taunt (172), cleared by 1000/10000 Needles (293/294).
* **reflect**: 226 of 679 magic records are reflectable; the unreflectable ones include every
  item effect, every summon, every song/dance/skill category, Teleport, Dispel, Holy, Osmose,
  Comet, Meteor, Ultima. 61 spells are Runic-absorbable (flags bit9).
* **magic specials**: 1 (Araise, Full Cure), 3 (Elixir, Megalixir, Regenerate, Reraise,
  388), 4 (Dispel, Dispelga), 6 (Libra), 7 (**Teleport** — the escape spell, §8.10.4),
  10 (Self-Destruct). **Specials 5, 11, 12 and 13 are unused by retail data.**
* **items**: 25 items are consumed on use in battle (use_flags bit4); 9 carry flag +0x26
  bit6 (no counters, §8.9.4); 103 weapons are throwable (bit6 of use_flags).

#### 8.9.11 Quirks worth preserving

* **Reflect effect dedup** compares a *target*'s slot against the kept *destinations*, so two
  targets that bounce to the same actor both play the bounce effect (`_dedup_reflect`).
* **Cover rolls before the "already a target" test**, so an ally who is in the target list
  still consumes an RNG draw.
* An action id the dispatcher does not know **never ends** — the actor stays in flight for
  ever. (Nothing in retail produces one; a modded script could.)
* `ChrActionAttack` calls `CheckProtect` **once per pass with the first target**, so a
  multi-target physical swing can only ever cover target 0.
* A **counterattack does not stamp last-attacker fields** (BC+0x7df0 bit9), so the counter's
  victim keeps its previous +0x4f0 — the next tick-triggered counter aims at that older
  attacker.
* `ChrActionStart` step 0 re-runs `CheckEnemyPosition` on every pass, so monster rows can
  change **between the swings of one command**.
* **Chain explosion soft-locks the battle** (§8.9.8): the next exploder is a stack copy, so
  the real actor never acts but its pending-table entry stays. Unreachable with retail data
  (no spell has special 11); a mod that uses it must fix the copy, not copy the bug.
* A **critical hit** starts the area flash on screen layer A (`StartBtlAreaFlash(−1, 3, 2)`
  inlined in `ChrActionAttack`: BC+0x6c = −1, +0x70 = +0x74 = 3, +0x78 = 2, BC+0x50 |= 0x30);
  a spell with magic +0x56 bit9 starts **both** shakes (background BC+0xe4 amplitude y 8,
  period 3; actors BC+0x100 amplitude y 4, period 2) and stops them at step 100 (§8.16).

### 8.10 Escape / Run (**ARM**, 2026-09-28)

Model: `ffd/battle/escape.py`; oracle: the `escape` / `phase5` / `init` scenario kinds of
`tools/action_oracle.py` (driver: `CheckEscape` → `IsBtlWait` → `BattleScadule` per frame,
exactly as `BattleMain` fx:63020 does).

#### 8.10.1 Holding the button (`CheckEscape`, fx:63903) — HIGH

Escape in FFD is **not a roll**: it is a party-wide, hold-to-run **timer**, evaluated once
per frame *before* the scheduler, only in battle phase 2.

| state | behaviour |
|---|---|
| button released (UI byte `*(*(*(BC+0x6e40)+0xb0)+0x18)+0x12` = 0) **or a bottom message is up** (BC+0x7d78) | if BC+0x7dec bit0 is set: clear bits 0/1 (and the "Can't escape!" message if bit1), clear the button byte, put every present, non-acting, non-KO/Stone party member back in its wait pose, **return 1** — that frame's `IsBtlWait`/`BattleScadule` are skipped |
| button pressed, bit0 clear (the first frame) | counter BC+0x7e84 = 0, bit0 on, run poses, return 0 |
| button held | see below |

While held, nothing happens at all if `IsChrAction` says something is in flight (the commit
step BC+0x7db0, the script display byte +0x7db2, a live sequence number BC+0x8130, or a
pending actor with its acting byte set). Otherwise, with at least one **runnable** party
member (present, none of Stone/KO/Berserk/Confuse/Sleep/Paralyze — status & 0x1ec0 — not
Stopped, and at least one of them on the field, i.e. not state 0x20400):

1. **blocked, counter frozen** (return 0, counter unchanged) while
   * BC+0x7e80 > 0 — the ambush debt (§8.10.3),
   * BC+0x7df0 bit2 — the formation monitor script is running,
   * in wait mode (config GameClass+0x1a14c = 0): BC+0x7c4c (target-select mode) or the
     battle menu open with depth > 1;
2. otherwise `IsEscapeOK` (start_flags bit4 clear and a runnable member) → **BC+0x7e84 + 1**;
   when it reaches **BC+0x7e88** the battle goes to **phase 5** (`0x6e04`/`0x6e08` zeroed);
3. no runnable member, or escaping is forbidden → **"Can't escape!"** (system message 0xff,
   BC+0x7dec bit1, no timer: BC+0x7d70/+0x7d74 = −1), shown once per hold.

Notes: the counter is **never reset by a failure** — only by releasing and pressing again;
a blocked frame (enemy turns, menus, an action in flight) **pauses** it instead of resetting
it; the `start_flags bit4` test in `CheckEscape` is redundant (`IsEscapeOK` tests it too).

#### 8.10.2 The hold time and the encounter roll (`InitBtlStatus`, fx:78545) — HIGH

At battle start, with `avg_e` = mean level of the present monsters and `avg_p` = mean level
of the present party slots (both floored at 1, C integer division, KO'd members counted):

```
BC+0x7e88 = time_unit · clamp((avg_e << 8) / avg_p, 64, 512) / 256      (toward zero)
```

`time_unit` = BC+0x7de0 = {60, 76, 90, 100, 112, 124}[battle-speed config] (default 90), so a
party fighting monsters of its own level must hold the button for **90 frames**; at a quarter
of the monsters' level it is 4× longer (360), at four times their level 22 frames (the
64/512 clamps).

The same routine rolls the **encounter initiative**, but only when no present monster has a
non-zero `+0xa4` (mini-boss / boss classes) and no initiative bit is set yet:

```
thr = max(0xe1, (avg_p − avg_e)/4 + 0xef)          # toward zero
r = Rand(256)
r <  thr : preemptive (start_flags bit0) iff r ≥ 0xe0, else a normal encounter
r >= thr : Rand(256) < 0xbf → sneak attack (bit1) else back attack (bit2);
           then each present party member with modifier +0x158 (sneak) / +0x15c (back) > 0
           rolls Rand(100) < that value — the first success cancels the ambush
```

At equal levels that is 15/256 preemptive, 17/256 ambush (≈ 6.6 %, of which 3/4 sneak and
1/4 back attack); every 4 levels of party advantage move one 256th from ambush to preemptive
(floor 0xe1 → at most 31/256 ambush, at most 32/256 preemptive). **Vigilance** (modifier 8/9
= 100 %) cancels both ambush types outright.

#### 8.10.3 What blocks escaping

| source | mechanism |
|---|---|
| **no-escape encounters** | `start_flags` bit4, set by the field's `StartBattle` (event op 0x50) when its flags word has **bit0 clear**; `IsEscapeOK` then always fails and the Flee command / escape spells print "Can't escape!" |
| **ambush debt** | a sneak / back attack sets BC+0x7e80 = the monster count; each monster turn popped from the ready queue decrements it, and `StartBattleMenu` (the first player command menu) zeroes it. Until then the counter cannot advance — you cannot run before the ambushers have had their turns |
| **actions in flight** | `IsChrAction` (see above) — the counter pauses, it does not reset |
| **the formation monitor** | BC+0x7df0 bit2 while the formation script (mode 100) runs |
| **menus, in wait mode** | BC+0x7c4c or menu depth > 1 |
| **no runnable party member** | everyone KO/Stone/asleep/paralysed/berserk/confused/stopped, or every runnable member off-field (Jump) |
| **a bottom (story) message** | treated as "button released" |
| scripts | `FLAG bank 5 0x0004` sets/clears bit4 at run time (retail: only monster 435 Tobikage *clears* it) |

#### 8.10.4 Escaping without the button

* **Flee** (command 29, ability 12, bank-1 script **829**): `IF btl_ctrl[0x0004]` → message 46
  ("Can't escape!") and the command ends; otherwise it disables the battle menu
  (`btl_ctrl[0x8000] = off`), shows message 47, plays the run-off effect, **sets the escaped
  result bit (0x100A)**, sets bit11 ("the fade already happened") and start bit6 ("no escape
  sound"), and executes `F2` → phase 5. **It always works** — there is no chance roll.
* **Teleport** (magic 12, special 7, bank-1 script 12) and **Smoke Bomb** (magic 228 =
  the item's effect, script 75) do exactly the same from a spell / item.
* Any battle script can do it: `F2` = `BATTLE_PHASE_5`.
* **Monsters "fleeing"** is a different thing: 23 retail scripts set their own
  `result bit18` (flag 0x2012) and kill themselves — `DeadBtlCharacter` then skips
  `AddEnemyDropData`, so a fled monster gives **no EXP / gil / AP / drops** (§8.6), and
  `EneActionDead` plays sound 0xb instead of 0xd. The battle itself continues.

#### 8.10.5 Phase 5 (`BattleScaduleEscape`, fx:72139) and the result

| step | what |
|---|---|
| 0 | target-select mode off, **BC+0x7dec bit10 = escaped**, `EndBattleMenu`; every present party member that is not KO/Stone: `SetChrStatusNoDisp` and the run-off (sprite x → 680: a snap when the distance is under 12, else a move of distance/12 frames with run animation 0xd; skipped for off-field members, state bit10); wait for the sprites (BC+0x7df4 |= 4); the escape sound unless start_flags bit6 |
| 1 | fade to black (screen effect B, 15 frames) unless BC+0x7dec bit11 (a script already faded); wait bit5 |
| 2 | top message off, **BC+0x6dec = 4** → `EndBattle` on the next `BattleMain` frame |

**No rewards.** Phase 5 never runs `BattleScaduleWin`, so the EXP/gil/AP pools accumulated by
monsters killed before the escape are dropped, `BattleResult` (the item-drop `AddItem` loop)
never runs, and `EndBattle`'s after-battle recovery — HP/MP + `maxHP · (own modifier 15/16 +
Σ party modifiers 17/18) / 100` — is skipped because it requires the **victory** bit
(BC+0x7dec bit8). HP/MP and the persistent status mask are still written back to the member
records, exactly as after a win.

**To the field**: `FieldClass::GetBattleResult` reads BC+0x7dec — bit10 → **2 (escaped)**,
else bit9 → 0 (defeated), else 1 (won); `GetReferenceBattle` type 3 exposes the same value to
event scripts. `GetBtlEndType` returns 0x200 / 0x100 / the escaped bit (no caller in the
binary).

#### 8.10.6 The frame gate (`IsBtlWait`)

`BattleMain` runs `CheckEscape`, then — unless it returned 1 — `IsBtlWait`, then — unless it
returned 1 — `BattleScadule`. `IsBtlWait` clears each BC+0x7df4 bit as soon as its condition
is over and returns 1 while any of them holds: bit0 result window (BC+0x38, touch/key with
the BC+0x40 counter), bit1 the wait timer (BC+0x7df8, counted down here), bit2 sprites moving,
bit3 effects playing, bit4/bit5 the screen-effect layers BC+0x50 / BC+0xa8 (mode & 0x11),
bit8 a top message with a timer (BC+0x7c6c and BC+0x7d70 ≠ −1), bit9 a bottom message,
bit10 BC+0x20. **This is the only thing that makes waits and message timings affect
gameplay**: while a wait flag holds, the whole scheduler — ATB, status ticks, actions — is
frozen.


---

### 8.11 Battle scripts inside the action layer (**ARM**, whole-action oracle kind `ai`, 2026-09-29)

`BattleScriptExec` now runs with its **whole op set** inside the action model
(`ffd/battle/bsc_exec.py`; `action.battle_script_exec` delegates): monster turns, counter /
death / init hooks, formation monitors and bank-1 scripts drive the same BattleClass state
as the rest of §8. Verified by `tools/action_oracle.py` kind `ai`: random scripts
(`tools/ai_gen.py`, every op, forward-only branches) run as a monster's
frame by the original `BattleScadule` until the battle is quiet, with random battle vars
(BC+0x87cc), battle flags (BC+0x874c), TARGET_SAVE memory (BC+0x89cc), the saved list
(BC+0x6d78/+0x6d80), the screen scalars below, actor vars (+0x270) and flags (+0x260), a
zeroed message table at BC+8, a battle-UI pointer chain at BC+0x6e40, MEMBER_STATUS records
for four characters outside the party, GameClass+8 and a one-object `GetObjManager` pool.
Every BTLACT byte, MEMBER_STATUS, the lists, frames, RNG draws, the stubbed call order and
those arrays match (≈ 15 000 cases over 20 seeds; the final model re-checked on 7 000 fresh
cases, 0 mismatches; 120 exported as `tests/fixtures/action_oracle_ai_vectors.json`). Retail
check: with script AI **all 1 887** formations run to the end (or 6 000 frames) in the Battle
Sandbox against a level-1 and a level-50 party; all 640 monster scripts use modelled ops only.

What the oracle added to the model (all HIGH):

* **Screen-flash and shake scalars** are gameplay-visible state, written by more than the
  script ops: BC+0x54/+0x58 flash colours (`GameClass::_color_tbl`), +0x5c/+0x60 levels,
  +0x64/+0x68 fade frames; BC+0xe4..+0xfc shake (on, amplitude +0xf0, mode +0xfc).
  `ChrActionPlayMagicEffect` step 0 sets the dark flash (0, 0, 0, 0x80, 5, 5) and the coloured
  flash (`colour = _color_tbl[magic+0x53 − 1]`, levels 0x68/0xc0 when magic+0x10 == 3 else
  0/0x80, frames = magic+0x55); step 1 with magic+0x56 bit9 starts a shake (1, amp 8, mode 3);
  step 100 fades a looping flash out (`+0x5c = max(+0x5c, +0x60)`, `+0x60 = 0`,
  `+0x64 = +0x68`) and stops the shake. `ChrActionStart` step 500 (Fusion) sets
  (0xff, 0xff, 0, 0xb0, 1, 1); `EneActionBossDead` shakes (1, 4, 2) at step 1 and stops at
  step 3.
* **Berserk / Confuse with a queued command** calls `CheckPlayerAutoCommand` **natively**
  (it was recorded as an external hook): the forced attack replaces the queued command at
  once.
* **NULL entries in target lists** (TARGET 0xFE copies them, TARGET_LOAD can load −1) are
  dereferenced by `SetTargetBuf` (`ChrActionEnd` step 0), `CopyTarget`, the resolved-list
  rebuild after a status tick, `SetTargetMagicDamage`, `DAMAGE_PHASE` (0xF5), `ATK_STEAL`
  and `ATK_FORMULA` (with a selected actor, or for
  stats 0/1): the original crashes; the model raises `OriginalNullDeref`.
* **`GetEnemyData` is unchecked** (`*(GC+0x34398) + id·0x50`): a missing record reads zeros
  inside the table and garbage outside it (`Battle.enemy_data`, `MONSTER_IDS`).
* **TARGET_LOAD shrinks without clearing** — only the saved count and that many entries are
  written, so resolved-list entries past the count survive (`Battle.cur_stale`; the vectors
  mark it `'stale'`). Every other writer rebuilds the whole list.
* **TARGET_SAVE slot 8 overlaps other state**: slot k's list is BC+0x89cc + 0x34·k and its
  count BC+0x8b6c + 4·k, so slot 8's count *is* `hooks_off` + `hook0_done[0..2]`
  (BC+0x8b8c) and its list overlays the counts 0..8 and `hook0_done`. `TARGET_SAVE 8` can
  therefore re-enable the per-actor init hooks; `TARGET_LOAD 8` with those bytes as a count
  overruns the list (not modelled). Retail scripts use slots 0..7 only (the model reproduces
  the aliasing: `bsc_exec.tsave_get/set`).
* `CALC` with an op byte > 8 writes the **destination back unchanged** (the jump table's
  default) — `battle_scripts.md` §6 had it right, the first model did not.
* `LOAD_BG` (0x34) resets the battlefield element (BC+0x154/+0x158/+0x15c = 0).
* Role indices in the frame (a1 +0x1c, a2 +0x20; `EFFECT` 0x1B) are used unchecked
  (`BC + i·0x840 + 0x1a8`); outside 0..12 the model refuses.
* **Battle-variable indices are unchecked too**: var k is BC+0x87cc + 4k, so k = 128..244 (a
  CALC / IF / POWER / ATTACK `ind` operand) reads and writes the TARGET_SAVE memory
  (`bsc_exec.var`); retail uses 0..127.
* **`JOIN_PARTY` (0x3D)**: nothing when a present member of the active party
  (`g_ActivePartyCount` slots) already has that character id; else the first absent slot:
  `FieldClass::SetPartyMember`, **`SetBtlPlayerParam` on the live actor**, BC+0x7dfc += 1,
  `ResetChrAction`, +0x638 = 0, wait anim / status display / `SetPlayerBasePos`, the object at
  (x, y) = (+0x63c, +0x640) with its move target x + 272, `MoveBasePos(12)`, `InitATBWait`.
  `SetBtlPlayerParam` (`derive.set_btl_player_param`): pops a `MtxObjCtrl` off the object
  manager's free list **unchecked** (empty pool → crash), actor id / side 0 / present, base y
  by GameClass+8 (1: slot·50 + 108; 0: (210 / party count)·slot + 80), `SetJobStatus(member,
  false)`, `SetMemberStatus` (**+8 now points at the joining character's MEMBER_STATUS**),
  HP / MP / status / row from the member, the ×32 factors, crit bit, the command menu / model /
  palette, the poison timer, `SetBtlEquipParam`. No retail formation leaves a free slot in the
  sandbox's full party, so the three story scripts that use it are no-ops there.
* `SetBtlEquipParam` with a hand item id > 0x27f crashes (`GetItemData` returns NULL); the
  model raises `OriginalNullDeref`.

Not modelled: stopping a running BG effect (0x36 mode ≠ 0 with a live `MtxEfcCtrl`), flash
colours when the user's `libjniproxy.so` is absent (`Battle.color` reads 0 and sets
`color_missing`).

### 8.12 Fusion (F-Abilities) (**ARM**, whole-action oracle kind `fusion`, 2026-09-29)

**Table** (`ffd/battle/fusion.py`; `GameClass::LoadFusionData`): the boot_data section at TOC
entry 7 starts with a BE s16 count and 9-byte BE records — result spell (s16), chance (u8),
component A type (u8) + id (s16), component B type (u8) + id (s16); type 1 = a command
(BTLACT +0x418), 2 = a spell (+0x46c). In memory: 0xc bytes of s16 at `*(GC+0x4ddf8)`, count
GC+0x4ddf0. Retail: **50 records**, record 0 a dummy (spell 0, chance 0, Attack + Item); the
results are the Transfusion spells 155–203 (e.g. Magic Missile = Poisona + Poison 32/256,
Nab Gil = Bash + the Pickpocket command 64/256, Boost Jump = Enrage + Jump 64/256, Gigaflare
= Flare + Bahamut 16/256). The Data Browser shows it as *Fusions*.

**The roll** (`CheckInvokeFusion(a, type, id)`, fx:85515 → `action.check_invoke_fusion`):
at `ChrActionStart` step 0, only in phase 2 with BC+0x7dec bit10 clear, for a party member
whose status has none of 0x1ef0 and whose command is not blocked by it — first with
(1, command), then, if nothing fused, the pass names a spell (+0x46c > 0, taken from the
pass list when +0x420 > 0) and the command's +0x20 bit0 is clear, with (2, spell). Nothing
for a monster, a member without MEMBER_STATUS or with member +0xbc bit1, or an empty table.
For every record **in table order** whose result the character (member +0x30) has **not
learned** (`IsMagicLearn`: member +0x5c bit, the shared bag bits, boot §10 links):
**one `Rand(256)` draw** — even when the record has nothing to do with the action, so a
check costs one draw per unlearned record — and `draw < chance`; then if either component
equals (type, id), the *other* must be usable right now: a spell in the member's castable
bitmap (+0x2b4) that Silence / Toad do not seal, or a command enabled in the actor's menu
(+0x3b4 + id, SetBtlPlayerAbility) that `IsAbilityUse` allows; and the result must not be
sealed either. The first such record wins.

**When it fires**: act bit27 (fusion), `GameClass::LearnMagic(chara, spell)` (member +0x5c
bit — **a Fusion fires at most once per character**; afterwards the spell is cast from the
F-Ability command), `SetMemberEquipStatus` + `SetBtlPlayerAbility` rebuild the menus, the pass
becomes **command 5** casting the result (+0x424 / +0x47c) with a target mode from magic +0x44
(bit6 → 8 everyone, bit3 → 5 all monsters, bit2 → 4 one monster, bit1 → 1 all party,
bits 4 & ¬0 → 11, else 0 one party member) in +0x434 / +0x490, top message 0x153 (untimed),
step 500. Step 500: a white flash (BC+0x54/+0x58 0xff, levels 0 / 0xb0, 1-frame fades;
screen effect mode 3, wait bit 0x10), then (same frame) `EffectPlay(1, 6, a, target)`, wait
bit 0x08 → 502; 502: flash mode off → step 1, and the command continues as a normal cast —
**without an MP cost** (ChrActionMagic skips the payment for act bit27).

Verified by kind `fusion` (a `cmd` / `magic` scenario plus a random table that often names
what the actor uses, castable / uncastable partners, learned results, chances 0–255, bag bits
and links): ≈ 8 400 cases, ≈ 450 fired Fusions, 0 mismatches (60 vectors in
`tests/fixtures/action_oracle_fusion_vectors.json`, half of them fired). The Battle Sandbox
loads the retail table.

### 8.13 Songs and dances — the battlefield side tables (**ARM**, 2026-09-29)

`CalcBattleFieldParam` (fx:72302 → `status.calc_battle_field_param`) **rebuilds both side
tables from scratch** every scheduler pass, after every apply step and when a song starts
(magic effect kind 3: +0x500 = the spell, state bit21 "singing", result bit11). Table layout
`[side][k]`, int percent, k = **0 level · 1 HP regen · 2 MP regen · 3 strength / weapon
attack · 4 INT / MND · 5 speed** (the consumers are §6, §7, §8.5). For every present actor
singing, its song (magic +0x500) contributes to each k in its mask (magic +0x2e): side = the
**other** side when magic +0x26 == 2, else its own; table = BC+0x160 (`side_mod2`) when magic
+0x42 bit11, else BC+0x11c (`side_mod`); value = magic +0x2c for k 1/2 when > 0, else +0x2a,
negated when magic +0x24 == 1; **stored only when larger in magnitude than the entry — songs
of the same table do not add up, the strongest wins**. Then `side_mod += side_mod2` entry by
entry (the second table *stacks* on the first); when no side has HP regen the HP tick timer
BC+0x14c restarts at 4·time_unit, likewise MP (+0x150). A song ends with the singer's state
bit21 (Silence / Toad, a new command, KO — §8.5 / §8.7).

Retail songs (effect kind 3):

| spell | k | value | side | table |
|---|---|---|---|---|
| Aiding Anthem (118) | 1 HP regen | 4 | own | 1 |
| Angelic Aria (124) | 1, 2 HP + MP regen | 2 | own | 1 |
| Brave Ballad (120) | 3 strength | 35 % | own | 1 |
| Magic Madrigal (119) | 4 INT / MND | 35 % | own | 1 |
| Swift Shanty (123) | 5 speed | 30 % | own | 1 |
| Heroic Hymn (126) | 3, 4, 5 | 25 % | own | **2 (stacks: Brave Ballad + Heroic Hymn = 60 %)** |
| Frailty Polka (130) | 3 strength | −25 % | **enemies** | 1 |
| Slow Minuet (132) | 5 speed | −30 % | **enemies** | 1 |

No retail song touches k 0 (level). Verified: `CalcBattleFieldParam` now runs natively in the
whole-action oracle (every kind; scenarios decorate actors as singing with random song
records), and every vector reads both tables back (`aux.side`): 1 000+ cases, 0 mismatches.

### 8.14 Retail job commands end to end (**ARM**, kind `retail`, diff only, 2026-09-29)

`tools/action_oracle.py --kind retail` re-dresses the `cmd` scenario with the **user's own
tables** (items, magic, commands, monsters, fusions from boot_data; the whole bsc.dat): a
party member uses a retail command — Steal, Mug, Jump, Throw, Pickpocket, Attack or any
command with a bank-1 script — against monsters with retail ids (steal items, gil), monsters
sometimes running their retail AI, pass spells from the retail magic table. Both sides execute
the real bytecode (Steal's chance formula, Mug's hit test, Throw's formula, Jump's take-off,
summons, dances …) on the same state: **3 166 cases, 0 mismatches**, 47 successful steals.
The vectors contain game data, so the kind is diff-only (`export-vectors` refuses it).

### 8.15 Auto-battle (**ARM** `automode` for SetAutoModeCommand, 2026-09-29)

The toggle BC+0x6e35 is the battle UI's Auto button (`*(*(*(BC+0x6e40)+0xb0)+8)+0x12`),
copied into BattleClass every frame by BattleMain and back at battle end; `form.bin` byte 0 and
BSC op F3 switch it off. When a party member's menu turn comes, `BattleMenuExec` (UI) calls
**`SetAutoModeCommand`** (fx:68050 → `auto.set_auto_mode_command`) — only when the actor can
act (phase 2, status without 0x1ec0, state bit1 clear, +0x1b0 < 1, result bit19):

* the member's **recorded last command** — MEMBER_STATUS +0x494 command, +0x498 play-action
  type, +0x49c passes, per pass +0x4a0 spell / item, +0x4a8 "from a hand", +0x4ac target
  mode, +0x4b4 target slot, +0x4bc (→ +0x4c0) — is replayed when the command is still in the
  actor's menu (+0x2b0 / +0x2b4) and `IsAbilityUse` allows it, and, for a spell command
  (command +0x1e bit0, +0x20 bit0 clear), every pass's spell is still castable (act bit30, or
  the character's bitmap +0x2b4), not sealed by Silence / Toad, and affordable (cost types
  1/2: MP ≥ `GetMagicUseLostValue`; other nonzero cost types fail); for an item command
  (+0x20 bit0) every item is still selectable for the command (`IsItemSelectForCommand`) and
  in the bag (or in a hand when the byte says so). Commands without +0x1e bit0 are replayed
  without checks. Each pass's target: the recorded slot if it is still in
  `CreateTargetIDList(mode, 5)`, else the list's first entry — **written to pass 0's target
  whatever the pass** (quirk); an empty list leaves the address of "slot −1";
* otherwise **Attack** (command 1, not the menu entry's id!) against the first monster of the
  cursor order, when the menu has a command with default play action 1 (mode 5 = all
  monsters, pointer = the list's "all" pseudo entry −4, when that command's +0x1c bit3);
* otherwise **Defend** (command 3, self, mode 9);
* then `SetCommand`. With the toggle off it does nothing (the menu opens).

The record is written by `EndBattleMenu` when a command is confirmed and the "remember"
setting GameClass+0x1a158 == 1 (decompile, MEDIUM — UI): command, +0x4d0, passes and per pass
spell / hand byte / mode / target slot / +0x4c0; nothing per pass for a Memorandom pick (act
bit30). `StartBattleMenu`, `ResetSelectCommand` and the sub-menus clear it. The Battle Sandbox
has a player policy `auto` that runs the verified routine (manual choices are recorded the way
EndBattleMenu does). Verified: routine family `automode` (600 cases, replays / spell and item
checks / Attack / Defend / pseudo targets; 16 vectors in `battle_oracle_vectors.json`).

### 8.16 Screen layers and shakes — BattleMain's tail (**ARM** `shake` / `scrfx` / `bgexec`, 2026-09-29)

Every frame, after the gameplay gate (§8.10.6) and the menu, `BattleMain` (fx:62884) runs
the presentation tail: message timer, status display, the effect / animation / object /
particle managers, **`ShakeExec(BC+0x100)`** (actor shake; the offsets go to each actor's
draw object when its byte +0x9e5 is set), **`BtlBgExec`** (`ShakeExec(BC+0xe4)` then layer A),
layers C and B inlined, `PaletteExec`, BC+0 frame counter + 1. Model: `ffd/battle/screen.py`
(`battle_main_screen`, used by the Battle Sandbox every frame).

| block | words | meaning |
|---|---|---|
| layer A | BC+0x50 … +0x78 | battlefield flash / fade (`screen_fx1`; BSC FADE layer 0, spell flashes, the critical area flash) |
| layer C | BC+0x7c … +0xa4 | a third layer (no writer in the action layer or the BSC ops) |
| layer B | BC+0xa8 … +0xd0 | screen layer (`screen_fx2`; BSC FADE layer 1) |
| shake BG | BC+0xe4 … +0xfc | flags, x, y, amplitude x, amplitude y, counter, period |
| shake actors | BC+0x100 … +0x118 | same layout |

A layer is 11 words: **mode**, colours / levels (+0x4…+0x10, +0x1c — only read by the draw
code), **+0x14 fade counter / +0x18 reload**, **+0x20 flash counter / +0x24 reload / +0x28
repeats**. `ScreenEffectExec` (fx:64890; identical code inlined for layers A, C and B):

* **flash** (mode bit5): counter > 0 → count down; at 0 with repeats ≠ 0 → repeats − 1 and
  reload; a positive count that is still ≠ 0 keeps flashing, otherwise bit4 (repeating) is
  cleared and — when the count reached 0 — bit5 too. A *negative* repeat count keeps bit5
  and counts further down (flashes for ever). Repeats = 0 ends at once (bits 4/5 cleared).
* **fade** (mode bit1): counter > 0 → count down; at 0 a one-shot fade (bit2 clear) clears
  bit0 (layer off); a looping fade toggles bit3 (direction) — clearing bit0 when bit3 was
  set — and reloads the counter.

`ShakeExec` (fx:64793): while flags bit0, the counter + 1 is compared with the period; when
reached each axis with a **positive amplitude draws `GameClass::Rand(amplitude)`** (+1 when
the axis offset was 0), signed by flags bit1, the counter restarts at 0 and bit1 toggles.
**This is the only gameplay-visible part of the tail: a running shake consumes the shared
RNG** (x before y; the actor shake BC+0x100 before the background shake inside
BtlBgExec), so a byte-exact reimplementation must run it every frame
or its later hit / damage rolls drift.

What gameplay reads back: `IsBtlWait` waits while wait bit4 / bit5 are set and layer A / B
mode & 0x11 (on or repeating) — so the flash and fade lengths set how many frames a spell's
presentation holds the scheduler (ATB does not advance meanwhile; the Escape hold counter
does, §8.10.1). Writers in the action layer: `ChrActionPlayMagicEffect` (flash setup, shake
on/off), `ChrActionAttack` (critical area flash), `ChrActionStart` step 500 (Fusion flash),
`EneActionBossDead`, BSC FADE / FADE_CLEAR / SHAKE / SHAKE_STOP (battle_scripts.md). The whole-action
vectors compare all BC+0x50…+0x118 words (`expect.bcw`).

Verification: routine families `shake` (ShakeExec on either block), `scrfx` (ScreenEffectExec
on layers A / C / B) and `bgexec` (BtlBgExec with ShakeExec native) — 300 / 300 each at
seed 1, 40 vectors appended to `battle_oracle_vectors.json` (seed 20261001). The inline layer
C / B code in `BattleMain` was compared with `ScreenEffectExec` line by line (decompile,
HIGH: same branches, same fields); BattleMain itself is not run by the oracle. The message
timer (BC+0x7c6c / +0x7d70: −1 stays, −2 waits for a touch, < −2 counts up, > 0 counts down
and hides the message at 0) is `screen.message_timer_exec` (decompile, MEDIUM).

### 8.17 The end phases — victory, defeat, script end, Teleport (**ARM** kind `win`, 2026-09-29)

`BattleScadule` dispatches phase 3 → `BattleScaduleWin`, 4 → `BattleScaduleLose`, 6 →
`BattleScaduleEnd`, 7 → `BattleScaduelTelepo` (sic), one call per frame (the `IsBtlWait`
gate in front holds them while a window, a fade or a wait timer runs). Model:
`ffd/battle/victory.py`. Verified by the whole-action oracle kind `win` (phases 3/4/6/7 from
any sub-state, 1–60 BattleScadule frames per case; `tests/fixtures/action_oracle_win_vectors.json`,
80 vectors, and 400+ diffed cases): every BTLACT byte, the BattleClass scalars, the layer
words, the messages, and **the GameClass reward calls with their arguments** (`aux.win.gc_calls`).

**Victory (`BattleScaduleWin`, fx:71585)** — sub-state BC+0x6e00, member index BC+0x6e04,
learned-entry index BC+0x6e08:

| state | what happens |
|---|---|
| 0 | only when BSC flag byte BC+0x6e7b is set (else → 1 at once): victory BGM 0x25 unless BC+0x7dd4 bit2 (ScriptEncount "keep BGM") or start bit8; every standing party member (present, not KO / Stone, byte +0xb9 & 0xc clear) walks home (`MovePos` to its base x — a Confused member to slot·12 + 376, result bit15 — and +0x640); wait bits 2 and 4, wait ≥ 10 frames |
| 1 | (BC+0x6e7b) victory animation 0xe; **rewards** (below) |
| 2 | EXP > 0 → 3 with member index 0; else state 100 (AP > 0 waits a frame there) or the result window (→ 200) |
| 3, 5, 0x68 | member *i* (5 / 0x68 first advance the index; past `g_ActivePartyCount` → result window, 200): standing → `AddExp(i, EXP)`, `LevelUp(i)` = 1 → battle var 0 = member id, message **0x103** (level up), window → 4; else the AP step. Not standing → 5 |
| 4, 100 | AP > 0 → 0x65 (same frame), else → 5 |
| 0x65 | member standing and `IsMemberAddApEnable` and `AddAp(i, AP)` = 1 (job level up) → battle var 0 = member id, message **0x105**, window, learned index 0 → 0x66; else → 5 |
| 0x66 | the job-name message (`GetJobData(member +0x34)` + the format string at *(GC+0x4de00)+0xa80); → 0x67 when AddAp left learned entries (GC+0x17654), else 0x68 |
| 0x67 | one message per learned entry (GC+0x1806c kind / +0x1766c id): kind 3 id 1 "ability slot gained" (0x151; other ids an empty message), kind 2 spell (category message 0x13e + magic +0x10, then 0x106), kind 1 ability (0x13d, 0x107); other kinds are skipped → 0x68 after the last |
| 200 | after the result window: fade layer B to black over 16 frames (to half over 8 when items dropped — the message is cleared then); not with control bit11 → 0xc9 |
| 0xc9, 300 | message off; **BattleMain state 3** (the item window) when BC+0x7e2c (distinct drops) ≥ 1, else **4** (EndBattle) |

**Rewards (state 1).** Bonus percents are summed over the standing **party-side** actors of
the first `g_ActivePartyCount` slots into BC+0x7e18.. (member +0x164 EXP, +0x160 gil, +0x168
AP, +0x16c drop, +0x170 rare — the same words `DeadBtlCharacter` fills for the drop rolls, §8.6):

* **gil** ≤ 0 → 0; else gil += gil·bonus/100 (C division, 32-bit wrap) → `AddMoney(gil)`;
* **EXP** ≤ 0 → 0; else EXP += EXP·bonus/100, then **divided by the number of standing
  party slots** (any side), **at least 1** — every standing member gets that share, KO'd
  and petrified members get nothing;
* **AP** is **not divided**: the first standing member for which `IsMemberAddApEnable` holds
  gets AP += AP·bonus/100 applied to the pool (once), and later each standing, enabled member
  receives the **whole pool** via `AddAp`; with no such member (or AP ≤ 0) the pool is 0;
* nothing left to give (gil and EXP ≤ 0 and no AP) → the fade, state 300: no result window.
  Quirk: a negative AP bonus that drives the pool to ≤ 0 also ends here, the pool keeping
  that value.

Quirks: when EXP ≤ 0 but AP > 0, state 2 goes to 100 *without* resetting the member index
(normally 0 from the phase change), and every later member passes through the EXP step with
`AddExp(i, 0)` + `LevelUp(i)`. `LevelUp` reports one level-up per call (the message is shown
once per member, however many levels were gained — `SetJobStatus` recomputes the level from the
EXP table). The level / job-level GameClass routines are outside this contract (`AddAp`,
`IsMemberAddApEnable`, `AddExp`, `LevelUp`: `ffd.jobs.progression`, all ARM `job_oracle` —
`job_progression.md` §4, §8.3). The Battle Sandbox runs the end phase with those models plugged
in (`Battle.overrides`), so a retail encounter ends with EXP, levels, job levels and learned
abilities applied.

**Defeat (`BattleScaduleLose`, fx:72099):** 0 message **0xfd**, window (timer 10) → 1 fade to
black over 30 frames (not with control bit11) → 2 **return mode BC+0x8bb0 = 1 (Game Over)
unless BC+0x7dd4 bit1** ("defeat allowed"), BattleMain state 4. **Script end (phase 6,
`BattleScaduleEnd` fx:72223, BSC F0):** 0 fade over 15 frames → 1 state 4 — no rewards.
**Teleport (phase 7, fx:72248):** SE 0x2b and a white flash on layer A (20 frames) → layer B
fade (30 frames, no wait bit) → two black bars close 4 px per frame (BC+0x6e04 until > 0x77)
→ black screen, SE 0, state 4 — no rewards, like an escape.

### 8.18 After the end phase — the item window, EndBattle, the return (**ARM** `result` / `endbattle` / `scene`, 2026-09-29)

**The scene machine.** The game mode 4 (battle) runs `BattleScene` (fx:62634) once per frame.
BC+0x6de8 is the state it runs, BC+0x6dec the state requested; when they differ the scene
switches and zeroes BC+0x6df0 / +0x6df4 / +0x6df8. It counts frames in BC+0x7dbc (not while
paused) and calls `GameClass::ReserveSoft`. States: **0** `InitBtl` (below) → **1** fade-in
(10 frames, actor tint) → **2** `BattleMain` (the battle; the back key pauses: state 5, a tap
resumes) → **3** the item window → **4** `EndBattle`. State 3 is requested by the victory's
state 0xc9 / 300 when BC+0x7e2c (distinct drops) ≥ 1, state 4 by every other ending (victory
without drops, `BattleScaduleLose`, `BattleScaduleEscape`, `BattleScaduleEnd`, Teleport, BSC F1).

**State 3 — the item window** (`BattleScene` inlines `BattleResult` fx:63387 behind `IsBtlWait`;
BattleMain — scheduler, screen tail, message timer — does **not** run in state 3):

| step BC+0x6df4 | what happens |
|---|---|
| 0 (entry) | **the drops go into the bag now**: `AddItem(id, n)` for each of the ten drop slots (BC+0x7e30 ids, +0x7e58 counts) with id > 0 and n > 0, in slot order (the bag caps a stack at 99 and ignores type-0x19 items — `ffd.shops.add_item`, ARM); the result window: BC+0x38 = 1, bytes 0x3c..0x3f = 20 00 10 01, BC+0x40 = 6, wait bit0 → 2 |
| 2 | waits while `IsBtlWait` holds (the window: a tap after its 6-frame counter has run out closes it — SE 1, BC+0x38 = 0, wait bit0 off); then BC+0x6df8 += 0x18 per frame until the old value > 0xe7 (11 frames) → 100, BC+0x6df8 = 0xff |
| 100 | request state 4 |

Nothing is mutated except the bag and those scalars; the item list shown is the drop arrays
(`BattleResultDraw`, presentation). The level-up / job-level / learned-entry messages are all
shown **before** this, inside BattleScaduleWin (§8.17), one window per message.

**State 4 — `EndBattle`** (fx:63427; `ffd.battle.victory.end_battle`), one frame:

1. start flags BC+0x7de8 = 0; bottom message off (+0x7d78 = 0, +0x7d79 = 1); its line table
   (+0x7d80 / +0x7d88 / +0x7d8c) freed and zeroed;
2. **after-battle recovery pool**: Σ member +0x17c (HP %) and Σ member +0x180 (MP %) over the
   standing (present, not KO / Stone) party slots;
3. per **present** party slot, the **writeback** to MEMBER_STATUS: +0x118 HP and +0x11c MP =
   the actor's; **only on a victory** (BC+0x7dec bit8) and only for standing members, HP +=
   max(1, actor max HP · (own +0x174 + ΣHP) / 100) when that percentage is > 0, MP likewise
   (+0x178 + ΣMP, actor max MP); both then clamped **from above only** to the member's max
   (+0x1f0 / +0x1f4 — a member whose max dropped keeps no excess); **Venom becomes Poison**
   (status bit1 → bit0, written back to the actor too); member +0xb0 = 0; member +0x120 =
   status & **0x20ff** (poison, venom→poison, blind, silence, mini, toad, stone, KO and bit13
   persist; every other battle status is dropped). Absent slots are not touched;
4. teardown: MtxAnmCtrl::Release ×2 per present actor, battle palettes 12..511 reset /
   disposed (presentation seams);
5. BattleScene state and requested state = 0; **return mode** BC+0x8bb0 — set at
   `BattleSceneInit` from GameClass+0x17608 (the field stores 3) and to 1 by
   `BattleScaduleLose` on a Game Over — becomes **3** when BC+0x7dd4 bit3 and bit1 are set and
   the battle was lost (bit9); the battle BGM is stopped (`ReserveBGM(0)`) unless BC+0x7dd4
   bit2 ("keep BGM"; the start-flag half of the test is dead — step 1 cleared it);
6. `GameClass::ModeChange(return mode)`: **1 = the title screen (Game Over)**, **3 = the
   field**. The next frame `GameClass::ChangeMainFunc` ends the battle scene
   (`BattleSceneEnd`: frees the effect work / buffers / menus, and copies the UI's Auto
   toggle back into BC+0x6e35) and initialises the requested mode. BC+0x7dec (the result
   bits 8 won / 9 lost / 10 escaped) is **not** cleared: the field reads the outcome from it
   (`GetReferenceBattle` type 3) — the next `InitBtl` clears it.

EXP, gil, AP, levels, job levels and learned abilities were already committed by the end phase
(§8.17), the drops by state 3. An escape, a Teleport, a script end and a defeat reach
`EndBattle` without the victory bit: the writeback still happens, the recovery does not.

**Battle start**: §8.19 (`InitBtl`, ARM); the field side (how a battle is requested and how
the field comes back): §8.20.

Verified: routine families `result` (BattleResult), `endbattle` (EndBattle) and `scene`
(BattleScene states 3 / 4 with IsBtlWait native, with and without a tap) — 200 / 200 each,
the member bytes, the scene scalars (`expect.scene`) and the arguments of `AddItem` /
`ModeChange` / `ReserveBGM` (`expect.hook_args`) compared; 44 vectors appended to
`battle_oracle_vectors.json` (seed 20261004); a single-point mutation of the persistent-status
mask is caught. The Battle Sandbox runs retail encounters through states 3 and 4 to
`ModeChange` (§8.14; `Encounter.returned`).

### 8.19 Battle start — `InitBtl` (**ARM** whole-action kind `initbtl`, 2026-09-29)

`ffd/battle/start.py`. BattleScene state 0 runs `InitBtl` (fx:62786) once; the whole routine
runs natively in the whole-action oracle (driver `initbtl`: `BTLACT::Init`,
`InitBtlPlayerParam`, `SetBtlPlayerParam`, `SetBtlEnemyParam`, `InitBtlStatus`,
`AppearBtlCharacter`, `CheckEnemyPosition`, `SetStartATB`, the formation script's
`StartBattleScript` / `BattleScriptExec` all native; resource loading, palettes, models,
`__vsprintf_chk` stubbed). In order:

1. frame counters BC+0x7dbc / +0x7dc0 = 0; **`BTLACT::Init` ×13**;
2. target list, alternate list, the ambush debt BC+0x7e80, escape counter / hold time, the
   wait / control (**BC+0x7dec — the last battle's result bits are cleared only here**) /
   BC+0x7df0 flag words = 0;
3. **time unit** BC+0x7de0 = `(60, 76, 90, 100, 112, 124)[GameClass+0x1a150]`, **message
   unit** BC+0x7de4 = `(16, 24, 32, 40, 48, 56)[GameClass+0x1a154]` (tables DAT_00418780 /
   DAT_00418798; an index outside 0..5 reads neighbouring rodata — the model refuses);
4. `InitBtlPlayerParam` (fx:78391): party slots 0..g_ActivePartyCount−1 get `BTLACT::Init`,
   then `SetBtlPlayerParam(slot, GameClass::GetPartyMemberID(slot))` for every non-empty
   slot (BC+0x7dfc counts them). With a formation **party-placement table** (BC+0x8bb8,
   §8.20; no retail formation has one) each wanted character is placed in the slot the
   party table already has it (actor +0x18 = the table's script word, start flags bit3), and
   one that is not in the party takes the first absent slot through
   `FieldClass::SetPartyMember(slot, chara)` + `SetBtlPlayerParam`;
5. BC+0x7e00 = 0; **`SetBtlEnemyParam(actor 5+i, id, x, y, flags)`** (fx:79682) per
   formation entry (≤ 8): `BTLACT::Init`, a fresh object, id / side 1 / script = id, the
   monster's numbers (`enemy_to_btlact`, one speed draw); flags **bit1** → model 0x42 and
   state bit16; +0x1c = body[0x49] − 1 (+0x628 = 1 when body[0x49] > 0); the model is loaded
   and sized (presentation) and the **position = the formation's (x, y) + half the model's
   box** — the model centre, which `CheckEnemyPosition` reads; flags **bit0 = a reserve
   monster**: HP 0, result bit26, KO (hidden, or the death pose for an animated model) and not
   counted in BC+0x7e00; otherwise BC+0x7e00 += 1; `SetBtlEquipParam`; `SetMagicStatus(k, 10)`
   for each start-status bit k of +0x9c;
6. `InitBtlStatus` (§8.10.2: the initiative roll, the escape hold time); a sneak or back
   attack (start flags & 6) sets the ambush debt BC+0x7e80 = the monster count;
7. the background (presentation); the field element BC+0x154..+0x15c = 0;
8. the **formation battle script** (BC+0x8bc0 > 0, record hook 0 ≥ 0): for every present
   actor in slot order `StartBattleScript(bank 0, actor, mode 0, script)` and at once
   `BattleScriptExec` — the script's first frame runs inside `InitBtl`;
9. **`AppearBtlCharacter`** (fx:78758): a **back attack flips every present party member's
   row** (+0xa0 ^= 1); the action stack is popped; home x by GameClass+8 (mode 1: 0x1b8 front
   / 0x1cc back + slot·8; mode 0: 400 / 0x19c + slot·12); a standing member walks in from
   x + 0x110 unless an initiative bit or start flags bit7 is set (a Confused one aims at
   slot·12 + 376 and gets result bit15); **every present actor then gets its start statuses
   `SetMagicStatus(k, 10)` again** — monsters twice in total; wait ≥ 5, wait bits |= 6;
10. `CheckEnemyPosition`, `SetStartATB` (§8.5), `ReserveBGM(BC+0x7dd0, false)`;
11. BattleScene state 1 (fade-in), phase = 0 when start flags & 7 (the initiative message),
    else 1.

**`BTLACT::Init` is a partial reset** (ARM-extracted: an actor filled with 0xAA / 0x55, then
Init): it writes only `derive.INIT_RANGES` — +0x1..+0x17 (slot, member pointer, member id,
side), +0xc4, +0x15d..+0x15f, +0x174, +0x2b0, +0x444, +0x48c, +0x4c0..+0x4cf, +0x4d4,
+0x4e0..+0x4e7, +0x500, **+0x507**, +0x60c, **+0x633**, the two MtxAnmCtrl blocks
+0x650..+0x833 and +0x835..+0x837 / +0x83e are kept; inside the ranges the values are 0 except
`INIT_DEFAULTS` (the 32-bit defaults at +0x504 and +0x630 do **not** reach +0x507 / +0x633).

Verified: kind `initbtl` — 250 / 250 (seed 11), 200 / 200 (seed 31), 80 / 80 (seed 52)
including the NULL-dereference cases (an exhausted object pool) and the arguments of
`ReserveBGM` / `SetPartyMember` (`expect.hook_args`); 70 vectors in
`tests/fixtures/action_oracle_initbtl_vectors.json` (seed 20261005: formation scripts,
reserve and model-0x42 monsters, back attacks, party-placement tables, every speed index).
The Battle Sandbox builds its monsters with `SetBtlEnemyParam`; the rest of its start is
composed by hand (§8.14 notes).

### 8.20 The field side — entering and leaving a battle (**ARM** `tools/handover_oracle.py`, 2026-09-29)

`ffd/field/handover.py`; contract `docs/development/contract_battle_handover.md`.

**Entry: event op 0x50 → `FieldClass::ScriptEncount`** (fx:107773). Seven operands, each
(u8 indirect, BE word); the word goes through `GetBuffToWord`, which **sign-extends** (the
high byte is a signed char: 0x8000..0xffff are negative); an indirect operand is **bank-2
variable** *n* (FieldClass+0xe9ac + 4n, `GetReferenceIndex`). They land in the script work
area (`GetScriptWorkParams`: FieldClass+0xf46c, 10 words zeroed first) as p0..p6:

| effect | |
|---|---|
| `InitDropData` | BC+0x7e04..+0x7e0f, +0x7e2c..+0x7e7f = 0 |
| BC+0x7dd4 = BC+0x7de8 = 0 | then the bits below |
| BC+0x7dc4 = p0 | formation id (also BC+0x8bc4 by LoadFormation) |
| BC+0x7dc8 / +0x7dcc = p1 / p2 | background id / variant |
| BC+0x7dd0 = p4 | battle BGM; **p4 == p5 → BC+0x7dd4 bit2** (keep the BGM afterwards) |
| p6 bit0 clear → BC+0x7de8 bit4 | escape forbidden |
| p6 bit1 → BC+0x7dd4 bit1 | defeat allowed (no Game Over) |
| `GetReferenceBattle(0, 0, 2) == 1` → BC+0x7de8 bit3 and BC+0x7dd4 bit3 | a lost battle returns to the field (§8.18 step 5) |
| BC+0x7dd8 = BC+0x7ddc = 0 | |
| p3 − 1 < 3 (unsigned) → BC+0x7de8 \|= (1, 2, 4)[p3 − 1] | forced preemptive / sneak / back attack |
| `InitAppearEnemy`, `LoadFormation(p0)` | |

**`BattleClass::LoadFormation(id)`** (fx:93160): BC+0x6cec = 0 and the 8 entries at
+0x6cf0 = −1; BC+0x8bc4 = id; `form.bin` section of bank **GameClass+0x19fe0** (= variable
5:0) at LE u32 [4 + 4·bank]; record offset `GetBuffToWord(section, 2·id)`; **offset 0 → the
formation list stays empty and BC+0x8bc0 (script) / +0x6e35 (Auto) keep their old values**;
else record byte 0 ≠ 0 → Auto toggle BC+0x6e35 = 0; BC+0x8bc0 = s16 script; n × (s16 id,
s16 x, s16 y, u8 flags), the first 8 kept; a party-table count m > 0 → BC+0x8bb8 =
`createArray2D(4, party count, 2)` with column 0 = −1 per slot (column 1 **uninitialised**)
and m × (u8 slot, u8 chara, s16 word) stored into row *slot* (a slot ≥ the party count writes
through a wild pointer). Retail: `handover_oracle.py retail` runs it on every (bank, id) of
the user's `form.bin` — 2 893 lookups, 1 887 records, all equal to the model.

**Script references to battles — `GetReferenceBattle`** (reference target 8, fx:122393).
Types 0–2 read **bank-0 variables** (FieldClass+0xe7ac) whose indices are bytes of
**`field_constant.dat`** (loaded at boot into GameClass+0x4de88, copied by
`FieldClass::LoadConstant` / `Initialize` to FieldClass+0xfbc0 = GameClass+0x44c90, since
FieldClass sits at GameClass+0x350d0): type 0 index 0/1/2 → byte +0x2e / +0x2d / +0x2c; type 2
(any index) → +0x2c; type 1 index 1/2/3 → +0x29 / +0x2a / +0x2b, index 0 → `v29 | v2a << 8 |
v2b << 20`; type 3 = the outcome from BC+0x7dec: **2 escaped** (bit10), else **1 won** (bit9
clear), else 0; anything else 0 with a debug print. The engine never writes those variables
(only scripts do). **Retail** `field_constant.dat` bytes 0x29..0x2e = 10, 11, 12, 13, 14, 60:
type 0 index 2 / type 2 → **var 13** ("a lost battle returns to the field"), index 1 → **var
14** (the formation id), index 0 → **var 60** (an event reference), type 1 → vars 10 / 11 / 12
(**the player's x, y and layer** at the start of the battle — index 0 packs them as a position `x | y << 8 | layer << 20`) — all four are written by common event 257
right before the battle (§8.20.1). The whole file is mapped in `formats/field_constant.md`.

**`FieldClass::ModeBattlePause`** (fx:100056), the field modes around a battle (FC+0xc18
current, +0xc20 next, +0xc2c next param = 0 on every change):

| mode | one frame |
|---|---|
| 0x40000 init | effect frame FC+0xfb90 = 0; next 0x40001; GameClass+0x169c8 = 1; when 0 < FC+0xfb94 and the effect type FC+0xfb8c is 2 / 3: `EffectPlay(6, 0x2c / 0x2d)` → the effect (+0x19 = 0) in FC+0xfba8, FC+0xfb94 = its frame count (+0x50) |
| 0x40001 init2 | frame < frames → `ReserveSE2(8)` (`GetVariable(5, 1)` < 2 always holds) and next 0x40002 (fade); else next 0x40004 |
| 0x40002 fade | frame += 1; the effect runs (`MtxEfcCtrl::Exec`); frame ≥ frames → next 0x40004 |
| 0x40004 to_battle | the effect goes back to the manager's free list (unlinked from the live list when alive); FC+0xfba8 = 0; **`SetWipe(4, 3, 3)` = GameClass+0x17600 = 4, +0x17604 = 1** (the battle is requested at once, no wipe); **GameClass+0x17608 = 3** (BattleSceneInit's return mode); FC+0xdc14 = FC+0xdc10 (the map to come back to); next 0x40100 |
| 0x40100 main | while GameClass mode (+0x175f8) is 4: nothing; otherwise next 0x41000 |
| 0x41000 end | `SetMapChange(3, FC+0xdc14, −1, 0, 0, 0, reload = true, wipe = false)`: FC+0xc50.. = (map, −1, 0, 0, 0, 1), `ModeChange(3)` if the game mode is not 3, next **0x10003 = init_reload**; `AddTrigger(8 "battle_end")` (FC+0xf2cc < 0x20, else a debug print) |
| 0x40003, others | nothing |

The field mode survives the battle: `FieldSceneInit` / `FieldSceneEnd` only create and destroy
UI widgets; after `EndBattle`'s `ModeChange(3)` the field resumes in 0x40100, leaves through
0x41000 and **reloads the same map** (0x10003: `InitFlagAndVariableOfReload` + `LoadMap`,
decompile; the change carries x = y = dir = 0 and layer −1 — how init_reload restores the
player's position is not yet traced). Scripts see the result through `GetReferenceBattle(type 3)` and the `battle_end`
trigger.

#### 8.20.1 How retail starts battles (DATA, `python tools/handover_oracle.py census`)

`ffd/field/census.py`. The whole Android build has **one** op 0x50: script 11 of **common
event 257** (map 10000, all 15 group copies), with all seven operands indirect — bank-2
variables 0..6. Every battle is a `CallEvent(0x101)` after the caller filled **bank-2
variables 0..7** (op 0x6B `BulkSetVars` bank 2, or op 0x03): formation, background,
variant, initiative, BGM, BGM compare, flags, and var 7 = "a lost battle returns to the
field". Event 257 then: sets bank-0 flag 1; vars 10..12 ← the player's x, y, layer (party references (1, 1..3), `events.md` "Subsystem references"); **var
13 ← bank-2 var 7**; **var 14 ← bank-2 var 0** (formation); var 60 ← event reference (257, 0,
5); var 7 ← bank-2 var 5; `PlaySE(8)` unless bank-0 flag 13; `CallEvent(0x107)` (event 263:
clears bank-0 flags 0, 2, 4, 8, 10–14, 26, 27 and vars 15, 16); op 0x50.

386 call sites (straight-line reading of the scripts before each call; branches ignored):

| parameter | retail |
|---|---|
| all eight constant | 337 |
| flags bit0 clear = **escape forbidden** | 364 (escape allowed: 21 — incl. the random encounter, common event 262; 1 symbolic) |
| flags bit1 = **defeat allowed** (no Game Over) | 25 |
| forced initiative | back attack 7, sneak attack 2, preemptive 1 |
| keep BGM (BGM == compare) | 46 |
| var 7 = 1 (lost → field) | 257 — **232 of them without "defeat allowed"**: the bit it sets (BC+0x7dd4 / +0x7de8 bit3) has no native reader besides EndBattle's return-mode clause, which also needs bit1, and no retail battle script reads start-flag bit3 (BSC flag bank 5 keys read: 2, 4, 6, 8) — so for those battles it has no effect |

Not constant: the random encounter (event 262: `encount` / `map` references), event 259
(re-issues a battle saved in bank-0 vars 50..57), and a few scripts that pick the formation
from a variable or add 1 to the BGM on one branch.

**Branch-aware reading (2026-12-08, DATA).** The 386 sites above deduplicate the identical
common-event copies of the 15 groups; counted per map instance there are 421 calls to event
257 (same total on the 1.1.9 and 1.2.0 assets). A forward data-flow over each event's local
control flow (jumps, `ScriptIf` edges, choices; blocks unreachable from block 0 treated as
possible `CallEvent` entries; other calls assumed to clobber bank-2) resolves the formation
operand of 374 of the 421 calls to constants. Weighted random battles are one shape: a random
roll (`GetReference` target 0x0f), a chain of `ScriptIf` range tests each followed by
`BulkSetVars` and a `Jump` to a shared `CallEvent(0x101)` — 14 sites, 5- or 6-way. Their last
range test can fall through without a write (an infeasible out-of-range roll), so a static
reading flags them as partially unresolved. Most of the 47 unresolved calls are in the
common-event maps (the random encounter). Implementation: FFArchitect
`ffarchitect/battle_calls.py` (not ARM; the per-path candidate sets are an
over-approximation). Op 0x50 itself is 23 bytes in retail; the last byte is unread (`events.md`).

Verified (`python tools/handover_oracle.py diff --n 450`): families `getref`, `encount`,
`pause` — 450 / 450; 180 vectors in `tests/fixtures/field_handover_vectors.json`
(`fforacle.field.handover/1`, seed 20261006), `tests/test_handover.py`.

## 9. Decompiler errors and quirks found (all ARM-confirmed)

* CheckClitical guard grouping (§6.3).
* CalcMagicDmg formulas 3–7 spread/halving path (§7.3).
* LoadItemData body[21] double store is **real** (weapon element = armour weakness byte).
* CalcPhysicAttackDmg's `| 0x1f` rounding is a compiler strength reduction valid because the low 6 bits are zero — it is ordinary truncating `/32`.
* AddDamageMP / CalcMagicMpDamage clamp the HP delta, not MP.
* Status masks are sign-extended (Remedy 0xdf7f → 0xffffdf7f).
* Mini/Toad are toggles; a Mini attacker deals 0 physical damage; a Toad attacker deals exactly 1.
* Timed status time is halved (toward 0) with ≥ 2 targets.
* Regen and poison ticks *set* the pending HP (poison wins in a shared pass); a status tick consumes the scheduler pass; the command-queue pop does not test `present` (§8.5).
* `CalcNormalMagicAttackDmg` returns `+(HP − 1)` (a heal) for a leave-1-HP attacker; `SetActionMagicAttack` damages the original target of a reflected pair (§7.7).
* KO removal does not clear the KO bit — ClsStatus adds the revival HP and ReturnBtlCharacter clears the bit; **monsters always revive at full HP**, party members at 1/16…2/16 (§8.6.2).
* A monster with a death hook or the no-death byte lives on at HP ≤ 0 (no KO bit) and keeps the battle going (§8.6).
* ReflectionDamage restores the sequence counter BC+0x8130 it saved, so death/revival actions started during the apply step share numbers with the next action (§8.6.1).
* ResetAction with no action (depth −1) wipes +0x4e8..+0x507, including the last-attacker pointer (§8.6.1).
* ReflectionDamage zeroes `+0xec + 4·slot` of actor `slot` (the queued time of timed status *slot*): an index mix-up in the original (§8.6.1).
* Target mode 10 "random" draws monsters only; mode 8 takes party slots 0–4 regardless of the party size (§5).
* A confused party member can pick itself; a Berserk party member always attacks the front monster in cursor order; Confuse/Berserk force at least a quarter-turn charge on the Attack command (§8.7).
* The rare-drop re-check in AddEnemyDropData can never fail (its subtraction mirrors the weight it added) — dead code in the original.
* `CheckBattleEnd` tests the party first: a simultaneous wipe-out is a defeat (§8.6.3).

---

## 10. Command menu, Memorandom, Recollect (HIGH — ARM, `tools/command_oracle.py`)

*The menu around these routines — StartBattleMenu, BattleMenuExec, the command / spell / item lists, the target cursor, member switching, EndBattleMenu and the cursor memory — is `battle_menu.md` (ARM since 0.22.0, `ffd/battle/menu.py`).*

*Decoded 2026-09-22 (toolkit 0.9.5). Model: `ffd/battle/commands.py`. Oracle: `tools/command_oracle.py` — 10 routine families byte-exact at 1 500 random states each (actor, BattleClass menu block, members, select-list pool, sub-list, Memory pool, RNG draws, call trace). Vectors: `tests/fixtures/command_oracle_vectors.json` (154, synthetic). Tests: `tests/test_commands.py`.*

### 10.1 Data flow

```
member +0x412/+0x414 command list (SetMemberCommandAbility: equipped abilities' commands + Item, Defend, Change)
   │                                   ┌── act bit30 (Memorandom) ── CreateMemberSelectAbilityList(member, commands_only)
   ▼                                   ▼                             → GameClass+0x21528 count / +0x2152c pool
SetBtlPlayerAbility(actor) ─► BTLACT +0x2b0 count · +0x2b4 int[64] command ids (-1 terminated) · +0x3b4 u8[64] enabled
   ─► CheckBattleMenuCommand ─► BattleClass +0x6e80 count · +0x6e84 ids · +0x6f84 u8[64] selectable (IsAbilityUse)
   ─► player picks command c (BattleClass +0x6e28) ─► StartSelectCommand:
        c.flags bit10 → act = act & ~0x60000000 | 0x40000000; StartBattleMenu (menu rebuilt → Memorandom roll)
        c.menu_mode bit0 → StartBattleMenuSkill → MakeListToCommand(member, c, false, act bit30) → sub-list
        c.target_class ≠ 0 → StartSelectTarget(class)       else → EndBattleMenu
   ─► action (ChrActionStart …, §5–§8) ─► ClearCommand: act &= 0x81f8071f (bits 29/30 cleared — ARM `clrcmd`)
```

### 10.2 Command menu (**ARM**)

* **SetBtlPlayerAbility** (fx:68278) runs whenever the command menu opens (BattleMenuExec state 0 after StartBattleMenu, SetAutoModeCommand, BattleMenuEquipChange, Fusion learning). It fills +0x2b4..+0x3b3 with −1 and zeroes +0x3b4..+0x3f3, then (normal mode) appends every member command `v` with `v ≠ 0 and v < 64` (signed; retail ids are 1–49) and sets `enabled[v] = !(member +0xac bit (slot & 31))`. Member +0xac is only ever zeroed (ReadStartData); no other writer was found, so every command is enabled in retail (MEDIUM for the absence of a writer).
* **CheckBattleMenuCommand** (fx:72922): copies the −1-terminated list; `selectable[c] = IsAbilityUse(actor, c)` when `enabled[c]` or state bit17; Defend (3) and Change (4) are always selectable. (Its widget half only redraws.)
* **IsAbilityUse** (fx:68418): usable iff `status & (s16)cmd.status_block == 0`, not (`cmd.flags` bit11 and state bit19 and +0x1fc ≥ 3 Focus charges), and — when `cmd.weapon_types ≠ 0` — a hand item (+0x164 / +0x168, id ≥ 1) has `1 << (type & 31)` in that mask (GetItemData returns NULL, and logs, for ids > 0x27f).
* **StartSelectCommand** (fx:74036, VA 0x393dd8): clears byte `+0x48c + [+0x478]`, then dispatches as in §10.1.
* **MakeListToCommand(member, c, include_unknown, memorandom)** (fx:136993) — the sub-list at GameClass+0x1766c, count +0x17654, returned. For each set bit *k* of `c.category_mask` (0..19): *k* = 0 lists bag items (`*(GC+0x25340)`, 640 slots) whose quantity (`*(GC+0x25338)[id]`) is > 0 and that pass the item filter below; *k* ≥ 1 walks the magic table in id order: a spell of category *k* that is known (IsMagicLearn for the member named by member +0x30) or `include_unknown` is listed **only if `memorandom`, or `c.menu_mode` bit13 is clear, or its bit in the member's castable bitmap +0x2b4 is set**; an unknown spell becomes a 0 placeholder unless `c.menu_flags` bit3. After each spell category, placeholders after the last real entry are dropped and the list is padded with 0 to a multiple of the columns (3 if `menu_mode` bit2, else 2). (The item branch does not advance that "last real entry" mark, so a command mixing category 0 with spell categories would lose its items; no retail command does.)
  * **Item filter** (menu_mode vs item `use_flags` = struct +0x20 = body[13..14]): `u = bit8 and use_flags bit2 and the item is not equipment (type 0 or ≥ 0x18)`; `u |= use_flags bit6` if bit10; `u |= bit7` if bit11; include if `u`, or with bit12 if `u or use_flags bit8`. Retail: Item / W-Item (menu_mode 0x103) list the 17 non-equipment items with use_flags bit2; Throw (0x401) lists the 103 weapons with bit6; bits 7/8 occur only on two debug items.
* **IsMagicLearn(member, spell)** (fx:138679): spell < 256 and (shared bag bit `GC+0x21494 + side·0x20` or member +0x5c bit), else — for spells of category 1..13 — any **boot_data §10** pair `(spell, other)` with `other` known (recursive). Retail §10 has ten pairs: the Spellblade techniques 137–146 (category 12) are known as soon as Fire, Blizzard, Thunder, Poison, Silence, Sleep, Drain, Osmose, Cure, Break (25, 26, 27, 28, 5, 29, 34, 37, 1, 35) are. `ffd.battle.commands.parse_magic_links`.

### 10.3 Memorandom — what triggers it (**ARM** + DATA)

* **Trigger: choosing a command whose record has flags bit10** (body[17..18] BE → +0x24, bit 10 = byte +0x25 bit2). In retail only **command 34 メモランダム (Memorandom)** has it; it comes from **ability 64** (cost 3), innate for the Memorist (job 13) and learned by it at its first learn entry (so other jobs can equip it), and innate for guest job 25. Nothing random, status-based or script-driven triggers it.
* **Effect:** StartSelectCommand sets act bit30, clears bit29 and re-opens the same actor's command menu — no target, no action consumed. SetBtlPlayerAbility then (act bit30, bit29 clear):
  1. `pool = CreateMemberSelectAbilityList(member, commands_only=True)` — learned abilities (member named by +0x30, or the current side's shared bag bits), ids 3..127, not hidden (`flags130 & 0xc`), one per category (higher `priority` replaces in place), with a command (ARM-verified here and in `job_oracle.py`).
  2. `n = min(pool size, 4)`; for each pick: `i = Rand(pool size)` **repeated while `pool[i]` was already taken** (taken slots are overwritten with −1 in the GameClass pool), so the four picks are distinct abilities and the number of draws is ≥ n. Picks go to +0x3f8 (count +0x3f4).
  3. menu = the picks' commands (all enabled) **+ Defend + Change — no Item**; `+0x2b0 = n` (Defend/Change are past the count but before the −1 terminator, so the menu shows them; SetAutoModeCommand only scans the first +0x2b0 entries). Act bit29 is set.
  4. With bit29 set (menu re-opened, e.g. after backing out of a sub-list) the same picks are rebuilt without drawing.
* **While act bit30 is set**, a picked spell command lists and allows **every known spell of its categories, ignoring the castable bitmap** (the ability-rank level words): `MakeListToCommand(…, memorandom=True)` (ARM), `CheckBattleMenuSkill` and `SetAutoModeCommand` skip `IsUseMagic` (decompile, fx:73237 / fx:68149). Silence, MP and `IsMagicUse` still apply. E.g. a rolled "White Magic" offers all learned white spells even without any White Magic LvN ability equipped.
* **Consequences (retail data):** the pool holds every learned command ability — with everything learned it has 40 entries with 40 distinct commands (incl. debug-only ones never learnable in retail). Once ability 64 is learned **Memorandom can roll itself**; choosing it re-rolls (bit29 cleared) at no cost, with no limit. A Memorist who has learned nothing else rolls only Memorandom; before ability 64 itself is learned (its first learn-table entry, 235 AP; until then the Memorist has it only as an innate) the pool can be empty and the menu is just Defend and Change. Bits 29/30 end with the action (ClearCommand).

### 10.4 Recollect and the Memory pool (**ARM** + DATA)

* **Recollect = ability 65 メモリーズ** (Memorist innate and learned, cost 3): `flags12c` bit3 → member +0x12c bit3. Its only reader is **SetMemberEquipStatus** (ARM, `battle_oracle.py` equip vectors): base STR, SPD, VIT, INT, MND (+0x1dc..+0x1ec) are replaced by `min(255, Memory[k])` before ability and equipment bonuses. It does **not** touch command generation or execution. (The field ability menu, `MenuClass::AbilityFunc`, calls SetJobStatus, which recomputes the base stats, so the overwrite should not outlive unequipping — MEDIUM, decompile.)
* **Memory pool** — `GameClass+0x4deb4` int[5] (STR, SPD, VIT, INT, MND), one for the whole party; 10 each on a new game (InitGameData fx:135039, also event 0x7b at map 0); saved as u8 at game-data +0x16c3..+0x16c7 (`SetGameData` fx:148898 / `GetGameData` fx:149183 — MEDIUM, offsets not checked against a real save). `SetMemory(k, d) = clamp(value + d, 10, 255)`, `CheckMemory(k) = value < 255`, `GetMemory(k)` (also event reference `GetReferenceParty` type 7).
* **Growing it** — Memory items (use category 17, `use_flags` bit9; struct +0x38 = body[32] = points): **437 Small +3, 438 +5, 439 +10, 440 Secret +30**. Using one from the field Item menu opens the Memory screen (MenuClass::ItemFunc state 6): each +/− press on a stat moves one item's points in or out; a press is refused if the stat would fall below its current value, if more items would be used than owned, or if the total would exceed 255 by `points` or more (so the last item may overshoot; decompile, MEDIUM — `commands.memory_edit_step`). Confirming (dialog sysmsg 0x15c) runs **UpdateMemoryParam** (ARM): `AddItem(item, −used)`, `SetMemory(k, pending[k])` for every stat still below 255 (points pushed into a capped stat are lost), then SetMemberEquipStatus for every member.
* **Events** — op `0x7b` (events.md): add or set one or all five stats via `FieldClass::SetPartyMemoryParam` (ARM). Retail: new-game reset to 10, and one event (map 501, chapter group 11) that resets all five to 10 and re-issues the Memory items for every Memory chest already opened. **Supply:** 53 chests hold 27 × 437, 12 × 438, 14 × 439 = **281 points**; item 440 was found in no chest, event script or monster drop (open).

### 10.5 Fields added to the BTLACT catalog

`+0x1fc` Focus charges · `+0x2b0` menu count · `+0x2b4` int[64] menu commands · `+0x3b4` u8[64] enabled by command id · `+0x3f4` / `+0x3f8` int[4] Memorandom picks · `+0x478` menu depth (byte `+0x48c + depth` cleared by StartSelectCommand) · act bit29 "picked", bit30 "Memorandom".

## 11. Implementation checklist (FFSmith / FFSeraph)

1. Decode items / magic / monsters per §3 (`Item/Magic/Monster.from_body` are the reference; the toolkit parsers now expose the same fields).
2. Build actors per §4; keep all flag words as raw bit sets — every named bit above is read somewhere.
3. Target selection per §5 (random pick and eligibility are exact; class switch MEDIUM).
4. Physical per §6, magic/item per §7, in the stated order, with **one shared RNG** and the exact draw order (hit → spread → on-hit status; magic hit → formula 7 → spread → random status → ATB reset).
5. Write only pending deltas during an action; commit and apply per §8.
6. The scheduler pass and every periodic status per §8.5 (`ffd/battle/scheduler.py`, `status.py`; vectors `sched`, `startatb`, `basetimer`, `queue`, `csint`, `msint`, `atbwait`, `clsdead`). Count time in passes, not frames or seconds; derive `time_unit` from the battle-speed table.
7. Battle-script `ATTACK` per §7.7 (`ffd/battle/script_attack.py`; vectors `atkstat`, `tnphys`, `tnmagic`, `tacast`, `nmdmg`, `nmswing`, `bscatk`) — the VM side is `battle_scripts.md` §12.
8. Command menu / Memorandom / Recollect per §10 (`ffd/battle/commands.py`; vectors in `tests/fixtures/command_oracle_vectors.json`, replayed by `ffd.battle.vectors.replay_game`).
9. KO, death scripts, revival and the battle result per §8.6 (`ffd/battle/death.py`; vectors `dmgexec`, `reflect`, `dead`, `revive`, `btlend`, `endtype`, `deadscript`, `endaction`, `clrcmd`, `resetact`, `guard`, `dropdata`, `dropitem`): keep the monster alive at HP ≤ 0 while its death script runs; never treat HP ≤ 0 as dead outside DeadBtlCharacter; revival goes through ClsStatus + ReturnBtlCharacter; the result is decided only by CheckBattleEnd on a scheduler pass (or right after Self-Destruct).
10. Automatic actions per §8.7 (`ffd/battle/auto.py`; vectors `autoplayer`, `autoenemy`, `setcmd`, `tgtbuf`, `tgtlist`, `schedauto`): implement +0x434/+0x490 as target modes feeding SetAtkTargetBuf; the auto action is the ordinary Attack / monster attack.
11. The frame driver per §8.8 (`scheduler.battle_scadule`, `check_action_wait`, `start_battle_script`, `set_start_action`; vectors `scadule`, `actwait`, `startscript`, `startaction`): one sequence counter arbitrates actions and script frames — the newest runs.
12. The action layer per §8.9 (`ffd/battle/action.py`; whole-action vectors `tests/fixtures/action_oracle_vectors.json`, replayed by `ffd.battle.vectors.replay_action`): the action stack with its sequence numbers, `ChrActionStart`'s pass loop, `ChrActionAttack`'s swing loop with Cover / counter stance, the magic chain (`ChrActionMagic` → `MagicUse` → `PlayMagicEffect`), `EneActionStart` → `ChrActionEnd`, `CheckCounter` on the scheduler pass, `CheckProtect` / `CheckRefrec` inside the action, and `end_command`.
13. Escape per §8.10 (`ffd/battle/escape.py`; the `escape` / `phase5` / `init` vectors): `CheckEscape` before `IsBtlWait` before `BattleScadule` every frame, the hold counter BC+0x7e84 against BC+0x7e88 = `time_unit · clamp(256·avg_e/avg_p, 64, 512) / 256`, the ambush debt BC+0x7e80, phase 5 and the escaped result bit — **no rewards, no after-battle recovery**. `InitBtlStatus` also rolls preemptive / sneak / back attack at battle start.
14. Battle scripts per §8.11 (`ffd/battle/bsc_exec.py`; `tests/fixtures/action_oracle_ai_vectors.json`, which need `GameClass::_color_tbl` from the user's `libjniproxy.so`): the whole op set against the BattleClass state, including the TARGET_SAVE aliasing and the stale-list rule.
15. Fusion per §8.12 (`check_invoke_fusion`, `_start_fusion`, steps 500–502; `ffd/battle/fusion.py`; `tests/fixtures/action_oracle_fusion_vectors.json`).
16. Songs per §8.13 (`status.calc_battle_field_param`, native in every whole-action vector; `aux.side`).
17. Auto-battle per §8.15 (`auto.set_auto_mode_command`, `record_last_command`; family `automode`).
18. The end phases per §8.17 (`ffd/battle/victory.py`; kind `win`): the EXP split with its minimum of 1, the unsplit AP pool, the bonus sums, Game Over unless BC+0x7dd4 bit1.
19. The item window and `EndBattle` per §8.18 (`victory.battle_result`, `end_battle`, `battle_scene`): drops into the bag at the window, the writeback with victory-only recovery and the 0x20ff persistent mask, the return mode → `ModeChange`.
20. Screen layers and shakes per §8.16 (`ffd/battle/screen.py`; families `shake`, `scrfx`, `bgexec`): run `ShakeExec` every frame — it draws from the shared RNG.
21. The battle start per §8.19 (`ffd/battle/start.py`; kind `initbtl`): `BTLACT::Init` is a partial reset, the speed tables, reserve monsters KO'd at spawn, the position = formation + half the model box, the back-attack row flip, start statuses applied twice to monsters.
22. The field side per §8.20 (`ffd/field/handover.py`; `tests/fixtures/field_handover_vectors.json`): op 0x50's signed operands and bank-2 indirection, the encounter bits, LoadFormation's keep-old-script case, ModeBattlePause's states, the reload of the same map with trigger 8.
23. Port the functions of `ffd/battle/physical.py`, `magic.py`, `status.py`, `script_attack.py`, `scheduler.py`, `death.py`, `auto.py`, `action.py`, `escape.py`, `bsc_exec.py`, `fusion.py`, `screen.py`, `victory.py`, `start.py` (and `ffd/field/handover.py`) literally; replay `tests/fixtures/battle_oracle_vectors.json` (`ffd.battle.vectors.replay` shows how each record is interpreted: `state` = inputs, `args` = call, `expect` = return value, RNG draws used, BattleClass fields, out-of-scope call sequence ("hooks") and the **changed** bytes of every actor).

## 12. Verification

`python tools/command_oracle.py diff --n 1500` (§10: 10 routine families, byte-exact; mutation-tested; model coverage 90 % — the unexecuted lines are the retail `from_def` constructors and the decompile-only `memory_edit_step`) · `python tools/battle_oracle.py diff --n 3000` (65 routine families incl. the end-to-end `bscatk`, the whole scheduler pass `sched` / `schedauto`, the frame driver `scadule` and the KO / revival / automatic-action chains, all byte-exact — 3 000 cases each for the 0.9.x families, 1 500 for the 0.10.0 ones; coverage of the models ≥ 99 % of statements — the only unexecuted lines are unreachable: float saturation in the cursor key, the rare-drop re-check) · `python tools/mutation_check.py` (0.10.0): `death.py` 632 single-point mutants, `auto.py` 454, the new `scheduler.py` functions 164 — after the generators were given boundary values (RNG draws at 6999/7000 and at the drop threshold, equal cursor keys, hook value 0, the reward caps, a full pending table, 32 script frames) every surviving mutant was inspected and is equivalent (clear-a-bit-if-set written with `|`, loops over slot 13 that does not exist, mask bit0 that SetTarget ignores, side 1 ≡ 2, the unreachable rare-drop branch) except three RNG / arithmetic boundaries that the random corpus rarely hits (SetCommand charge = 1, the rare/common split at r = 1, the drop threshold's /100) · `python tools/action_oracle.py diff --n 500` (§8.9/§8.10: whole actions and whole escape sequences run frame by frame through the original `BattleScadule` — every BTLACT byte, MEMBER_STATUS, target / resolved / alternate lists, BSC frames, the pending table, RNG draw count and the order of every stubbed presentation call across all frames; 11 scenario kinds: `cmd`, `magic`, `auto`, `script`, `react`, `solo`, `backup`, `stance`, `escape`, `phase5`, `init`, plus `--kind ai` (§8.11: random battle scripts over the whole op set; a wild-pointer crash of the original counts as a match only when the model refuses too); model coverage ≈ 90 % of `action.py` and 89 % of `escape.py`, the rest unreachable or defensive) · `python tools/mutation_check.py corpus --action-kinds … && … run --module ffd.battle.<x>`: **escape.py** 364 mutants, 87.4 % killed (survivors equivalent or unreachable: `start_initiative` has no oracle of its own, `IsEscapeOK`'s bit4 / party-count guards are redundant inside `CheckEscape`, `IsChrAction`'s pending-table loop is dominated by the sequence-number test, `live`/`off` counters only ever compared with each other, and a few RNG boundaries); **action.py** 2 781 mutants, 79.8 % killed over the whole module and **83.0 %** over the reaction functions (`CheckCounter`, `CheckProtect`, `CheckRefrec`, `SetMagicHit`, `SetMagicTarget`, Backup, the target-copy glue) after the generators were widened with status-removal spells, KO / Stone actors and non-zero pass indices — that widening also **found a real model bug**: `SetAtkTargetBuf`'s u64 store at BC+0x7f74 clears the Cover count, which the first model kept (contradictions #49). The remaining survivors are loop bounds over a slot 13 that does not exist, guard conditions that a later test repeats, and the presentation-heavy step machines (`ChrActionPlayMagicEffect`, `ChrActionRibra`, the transform / swap / boss-death animations), whose frame counters and sprite writes the vectors only partly observe · `corpus-attack --bsc bsc.dat --boot boot_data.dat` (every retail ATTACK instruction) · `corpus-status --boot boot_data.dat` (status ticks and the scheduler on every retail monster) · `probe-loaders` · `export-vectors`. The Python models were then used on retail data only for corroboration (§1, §2.3–2.5, §7.6; `tests/test_battle.py` retail tier).

## 13. Open

* ~~Exact ATB/scheduler, poison/regen/sap ticks, doom countdown, sleep/paralysis wear-off~~ — resolved in §8.5 (ARM). Residue: the battle-speed setting's default / menu mapping (GameClass+0x1a150); the frame rate (passes are counted, not seconds). ~~The auto-action kinds (+0x434 / +0x490 = 2, 4, 5, 6)~~ — target modes, §8.7 (ARM). ~~DamageActionExec, DeadBtlCharacter~~ — §8.6 (ARM; DamageActionExec's number/effect display is UI and was run with the effect players stubbed).
* ~~The action bodies after the start~~ — §8.9 (**ARM**, whole-action oracle: the step machines, Cover / Reflect / Counter, the monster path and the death / transform / swap / explosion actions all run natively frame by frame). Residue: ~~Fusion~~ (§8.12, ARM), ~~chain explosion~~ (§8.9.8, ARM: soft-locks the battle).
* ~~The encounter-start roll for preemptive / sneak / back attack~~ — §8.10.2 (**ARM**, `init` vectors).
* ~~Screen-effect progression (`BtlBgExec` and the two inline layer updates in `BattleMain`)~~ — §8.16 (ARM; ShakeExec consumes RNG).
* ~~`BattleScaduleWin` / `Lose` / `End` / `Telepo`~~ — §8.17 (ARM kind `win`; `AddExp` / `LevelUp` ARM in `job_oracle`). ~~The item window (BattleMain state 3), `EndBattle`~~ — §8.18 (ARM). ~~`InitBtl` as a whole~~ — §8.19 (ARM kind `initbtl`). ~~The field side of the hand-over~~ — §8.20 (ARM). Residue: the pause state 5, `BattleResultDraw` (presentation), the fade-in state 1, ~~the origin of the descriptor read by `GetReferenceBattle`~~ (`field_constant.dat`, §8.20), how field mode 0x10003 restores the player's position.
* ~~**Auto-battle**~~ — §8.15 (SetAutoModeCommand ARM; the UI side — BattleMenuExec's gate, EndBattleMenu's record — decompile).
* Status bit15, timed bits 14/15, state bits 10/11/20/23/24/28 names; act bit26. ~~result bit31 writer~~ — none natively; BSC flag 0x201F only (unused in retail).
* ~~`CalcNormalMagicAttackDmg` (BSC ATTACK sub-ops 1/2)~~ — resolved in §7.7. ~~`CalcBattleFieldParam`~~ (§8.13, ARM), ~~Fusion~~ (§8.12), steal (`CalcSteal`). ~~`DeadBtlCharacter` / `ReturnBtlCharacter` internals~~ — §8.6 (ARM).
* The target class numbers used by the command record (+0x1c) vs `SetAtkTargetBuf` classes (the menu maps them).
* ~~Memorandom trigger~~ — resolved in §10.3 (command flags bit10, retail command 34).
* §10 residue: a writer of member +0xac (command-slot disable mask; only zeroed); ~~the exact Memory-screen press rules~~ (ARM 2026-10-13, `field_use.md` §6); ~~ClearCommand's act mask~~ (ARM `clrcmd`: act &= 0x81f8071f, §8.6.1); where item 440 (Secret Memory) is obtained; what the bytes at BTLACT +0x48c.. are.

## Mobile (preservation, 2026-10-05)

`ffd/mobile/battle.py` transcribes the jar's versions of the routines in this spec; eight families are bit-exact against the jar under the JVM oracle. A differential against these Android models agrees on every routine except three, all FIDELITY:

- SetMagicDamage's miss bit on a blocked timed status (Mobile sets it even after a hit);
- the missing fixed-damage path;
- the critical-hit rate (decompile-read).

Full list: `mobile_runtime.md` §4.3.
