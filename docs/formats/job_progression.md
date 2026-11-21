# Format & behaviour: Job / AP / ability progression

[Documentation home](../README.md) · [Section index](README.md)

*Decoded 2026-09-21 (toolkit 0.9.3). Executable model: `ffd/jobs/progression.py`. ARM oracle: `tools/job_oracle.py`. Data CLI: `tools/job_progression.py`. Tests: `tests/test_job_progression.py` (+ `tests/fixtures/job_oracle_vectors.json`, 480 ARM-derived cases on synthetic tables — no game data).*

This is the implementation spec for FFSmith / FFSeraph. It covers the whole chain

```
kill enemy ─► AP pool (+bonus %) ─► AddAp(member) ─► job AP / job level / cap
   ─► learn entry k: ability bit | magic bit | +1 slot ─► SetJobStatus (capacity, stats)
   ─► equip list ─► equipped cells ─► passive selection list ─► battle command list
                                                  └─► command level words ─► castable spells
```

**Evidence key.** `fx:N` = line in `Decomp/Functions/libjniproxy_c.c` (the FFSeraph export; the older toolkit docs' `c:N` refer to `libjniproxy.so_new.c`). VAs are ELF virtual addresses in the verified `libjniproxy.so` (SHA-256 `4c6dec4c…93e`; Ghidra = VA + 0x100000). **ARM** = the original routine was executed under Unicorn and agrees with the model on every vector *and* in a retail-table differential (150 random states per routine plus 170 full level-0→20 walks, one per AP job × 10). **DATA** = checked across the full retail table. Confidence: HIGH / MEDIUM / LOW.

---

## 1. Tables

### 1.1 Job record — boot §6, 126-byte body (BE), 33 records — HIGH

`GameClass::LoadJobData` fx:133867 (VA 0x3de4cc) → 0x98-byte struct at `GameClass+0x4ddd0` (count `+0x4ddc8`). Name/desc pstrs precede the body and are not stored in the struct.

| body | struct | field | meaning | conf. / evidence |
|---|---|---|---|---|
| 0 | +0x10 | `side_mask` | 1 Light, 2 Dark, 3 both; ANDed with member `+0x32` by the job menu and the all-master check | HIGH — CreateJobList fx:154675, IsJobAllMaster fx:138427; DATA: Dragoon/Bard/Memorist/Paladin/Seer = 1, Ranger/D.Knight/Dancer/Ninja/Magus = 2 |
| 1–4 | +0x11,+0x14,+0x12,+0x15 | `gfx` | model / palette ids (legacy `sprite_ow…palette_btl`) | MEDIUM (loader order only) |
| 5–8 | +0x18 | `equip_type_mask` (BE32) | seeds member `+0x128`; `MenuClass::IsEquip` allows item type *t* iff bit *t−1* | HIGH — SetMemberEquipStatus fx:138789, IsEquip fx:168599 |
| 9–15 | +0x1d–+0x23 | growth % | HP, MP, STR, SPD, VIT, INT, MND | HIGH (2026-06-13) |
| 16 | +0x1c | `equip_class` | job class for item job-masks: item `+0x5c` bit (class+1) permits; guest variants reuse their base job's class | HIGH — IsEquip |
| 17 | +0x24 | `base_slots` | ability-slot capacity at job level 0 | HIGH / ARM |
| 18–23 | +0x25–+0x2a | `innate[6]` | built-in ability ids (ability table), 0 = none | HIGH / ARM (InitMemberAbilitySlot) |
| 24–123 | +0x2c+2k, +0x54+k, +0x68+2k | `learn[20]` | 5 bytes each: **s16 AP threshold**, **u8 kind**, **s16 id** | HIGH / ARM / DATA |
| 124 | +0x90 | `menu_order` | ascending sort key of the job-change menu | HIGH — CreateJobList (legacy "equip_flags" was wrong) |
| 125 | +0x91 | `flags` | bit0 = has job levels / earns AP / counted for mastery; bit1 = listed in the item "who can equip" grid | HIGH (bit0, ARM) / MEDIUM (bit1, DrawItemDetail fx:164936) (legacy "move_type" was wrong) |

Learn-entry `kind`: **0** nothing, **1** ability (id into the 113-entry ability table), **2** magic (id into the 512-entry magic table), **3** special (id **1** = "One ability slot gained!", sysmsg 0x151). DATA: kinds ⊆ {0,1,2,3}; every special is id 1; ability ids 1..112; magic ids 1..255; every AP-job threshold > 0; non-AP jobs have all-zero tables; no ability is taught by two jobs.

The threshold is the AP cost **of that level** (AP is decremented), not a cumulative total.

### 1.2 Ability record — boot §3, 24-byte body, 113 records — HIGH for the fields used here

`LoadPassiveAbility` fx:134213 (VA 0x3deb78) → 0x30-byte struct at `GameClass+0x34410` (count `+0x34408`). Despite the code's "passive" naming this is **the** ability table: every command-granting ability (Battle Arts, Steal, White Magic Lv3…) and every support ability (Counter, STR+20%…) lives here. Learned bits and equip slots hold these ids.

| body | struct | field | use |
|---|---|---|---|
| 0 | +0x10 | `cost` | slot cells occupied when equipped (1–3); also the rank-union key (§6.3) |
| 1–3 | +0x11–+0x13 | stat mask / flat / % | numeric bonuses (FFSeraph PASSIVES.md) |
| 4 | +0x14 | `category` | upgrade family (6 = White Magic LvN, 7 = Black, 8 = Red, 9 = Summon…); 0 = none |
| 5 | +0x15 | `priority` | rank inside the family (the Lv number) |
| 6 | +0x16 | `command` | command-table id this ability puts in the battle menu (0 = pure support) |
| 7–8 | +0x18 | `rank` (s16) | command level bits: Lv1 = 1, Lv2 = 3 … Lv8 = 0xff; job skill commands use 1 |
| 9–12 | +0x1c | equip types (u32) | OR into member `+0x128` |
| 13–14 / 15–16 | +0x20 / +0x22 | s16 flag words | OR into member `+0x124` / `+0x12c` (bit2 dual wield — IsEquip; bit3 Recollect — SetMemberEquipStatus) |
| 17 | +0x24 | `flags130` | OR into `+0x130`; **bit0** magic-derived candidate, **bit2** innate-upgrade + excluded from rank union, **bit2\|bit3** hidden from the equip list |
| 18,19 / 20,21 | +0x25,+0x27 / +0x26,+0x28 | modifier (type,value) ×2 | member modifier block `+0x138 + 4·type`; types 26/27 max, others add. Type 10 gil %, 11 EXP %, 12 **AP %**, 13 drop %, 14 rare % |
| 22 / 23 | +0x29 / +0x2a | sort group / flags | equip-menu sort (SortMemberSelectAbilityList) |

Retail notes (DATA): ids 86–101 are debug-only (incl. 98 "Increase AP gain" = modifier 12 +50); 102–107 are guest-only innates (`flags130` = 2, bit meaning unknown); **108/109 are hidden duplicates of White/Black Magic Lv8** (`flags130` = 0x0c) granted by story events (event op 0x0d, Light members 0–3 at map 809 / Dark members 4–7 at map 1025) — their bit2 upgrades a White/Black Mage's innate Lv7 to Lv8 without ever appearing in the equip list. Summon Lv8 (46) and Red Magic Lv5–8 (53–56) are taught by no job.

### 1.3 Command record — boot §4, 25-byte body, 50 records — HIGH for the listed fields

`LoadCommandAbility` fx:134112 (VA 0x3de974) → 0x30-byte struct at `GameClass+0x343e8`.

| body | struct | field | use |
|---|---|---|---|
| 6–7 | +0x18 | status block mask | command unusable while `BTLACT+0xb4 & mask` (IsAbilityUse) — MEDIUM (status bit names open) |
| 8–9 | +0x1a | weapon types | nonzero ⇒ a hand item whose type bit is set is required — MEDIUM |
| 10 | +0x1c | target class | `BSC_SetAction` (battle_scripts.md) |
| 13–16 | +0x20 | `category_mask` (BE32) | magic categories this command lists (bit *c* = category *c*); also routes ability ranks into the member's level words — HIGH / ARM |
| 17–18 | +0x24 | flags | bit 11: blocked at ≥ 3 Focus charges (IsAbilityUse) — MEDIUM |
| 19 | +0x26 | default action | play-action id |
| 20–21 | +0x28 | bank-1 script + 1 | `bsc.dat` bank-1 choreography (battle_scripts.md §8) |
| 22 / 23 / 24 | +0x2a / +0x2b / +0x2c | side mask / sort key / field-menu flags | field "Abilities" menu (CreateMemberMenuCommand fx:139553): bit0 listed, bit1 via ability, bit2 via learned magic |

### 1.4 Magic fields used by progression — HIGH

Magic body[0] (`+0x10`) = **category**, body[1] (`+0x11`) = **level** (0 = always castable). Category names = sysmsg 0x13e + category: 1 White, 2 Black, 3 Summon, 4 Ninjutsu, 5 Battle Arts, 6 Holy Blade, 7 Dark Blade, 8 Dragon Arts, 9 Martial Arts, 10 Bardsong, 11 Dance, 12 Magic Blade, 13 Aim, 14 Resist Elements, 15 Boost Elements, 16 Transfusion (F-Ability), 17 Blue Magic (BattleScaduleWin fx:72045). *Job skills are magic records*: e.g. Warrior's Bash/Enrage/War Cry are category-5 level-1 spells cast through the Battle Arts command. (The old `school` label for body[0] is the special case 1/2.)

### 1.5 Retail job summary (DATA; `tools/job_progression.py`)

| id | job | side | menu | base→master slots | Lv1 AP | AP to master | learns (ability / magic) | innate |
|---|---|---|---|---|---|---|---|---|
| 1 | Jobless | 3 | 1 | 4 (6 after all-master) | — | — | — | — |
| 2 | Warrior | 3 | 2 | 2→4 | 10 | 4,790 | 3 / 5 | Battle Arts, Counter |
| 3 | Monk | 3 | 3 | 2→4 | 15 | 4,790 | 4 / 7 | Martial Arts, Focus |
| 4 | Thief | 3 | 4 | 2→4 | 30 | 4,480 | 8 / 0 | Steal, Item Finder, Vigilance |
| 5 | White Mage | 3 | 6 | 2→4 | 20 | 4,350 | 9 / 0 | White Magic Lv7 |
| 6 | Black Mage | 3 | 7 | 2→4 | 20 | 4,350 | 9 / 0 | Black Magic Lv7 |
| 7 | Summoner | 3 | 8 | 2→4 | 30 | 4,930 | 9 / 0 | Summon Lv7 |
| 8 | Red Mage | 3 | 5 | 2→4 | 35 | 5,540 | 8 / 0 | Red Magic Lv4 |
| 9 | Dragoon | 1 | 9 | 2→4 | 30 | 5,450 | 2 / 7 | Dragon Arts, Jump |
| 10 | Ranger | 2 | 10 | 2→4 | 20 | 5,450 | 4 / 6 | Aim, Recover |
| 11 | Bard | 1 | 11 | 2→4 | 20 | 5,335 | 1 / 8 | Bardsong |
| 12 | D. Knight | 2 | 12 | 2→4 | 30 | 5,535 | 4 / 5 | Dark Blade, Draw Attacks |
| 13 | Memorist | 1 | 13 | **0→0** | 35 | 5,550 | 2 / 0 | Memorandom, Recollect |
| 14 | Dancer | 2 | 14 | 2→4 | 20 | 5,335 | 1 / 7 | Dance |
| 15 | Paladin | 1 | 15 | 2→4 | 30 | 5,535 | 4 / 5 | Holy Blade, Cover |
| 16 | Ninja | 2 | 16 | 2→4 | 35 | 5,550 | 3 / 10 | Ninjutsu, Dual Wield |
| 17 | Seer | 1 | 17 | 2→4 | 20 | 5,780 | 3 / 9 | White Magic Lv8, Benediction |
| 18 | Magus | 2 | 18 | 2→4 | 20 | 5,780 | 3 / 9 | Black Magic Lv8, Clarity |

AP jobs are exactly ids 2..18. Slot gains sit at job levels 10 and 19 on every AP job except Memorist (none). Job 0 = Debugger; 19–32 are guest-only variants (flags 0, empty tables; e.g. 25 "Android", 27 Paladin with White Magic Lv3 innate). Each mage job's innate is the highest level it can teach, so the job itself casts its whole school from level 0; the learned LvN abilities exist to be *equipped on other jobs*.

---

## 2. State

### 2.1 Per member (`MEMBER_STATUS`, 0x4c4 bytes at `GameClass+0x1a180 + id·0x4c4`) — HIGH

| off | type | field | writers / readers |
|---|---|---|---|
| +0x30 | s8 | own character index | AddAp writes learned bits into `members[+0x30]` |
| +0x32 | u8 | side mask (chara_set f174: heroes 0–3 = 1, 4–7 = 2) | job menu, mastery |
| +0x34 | u8 | current job | ChangeJob |
| +0x5c | 32 B | learned magic bits (ids < 256) | AddAp type 2, LearnMagic, chara_set §2 |
| +0x9c | 16 B | learned ability bits (ids < 128) | AddAp type 1, LearnAbility, chara_set §2 |
| +0xac | u32 | command-slot disable bits (slot *i* → bit *i* & 31) | read by SetBtlPlayerAbility; only ever zeroed (ReadStartData) — corrected 2026-09-22, was listed as "+0x22c" (contradictions #25) |
| +0xbc | u32 | bit0 = job system (JP, job menu, mastery); heroes 1, guests 2 | chara_set last byte |
| +0xc0 | int | **JP** 0..255 | AddJp (event 0x73), JobFunc (−1 per cap raise) |
| +0xc4 | s8[20] | **job levels** 0..20 | AddAp |
| +0xd8 | s8[20] | **job level caps** | InitGameData (scenario byte), JobFunc (+1) |
| +0xec | s16[20] | **job AP** (per job, kept when switching) | AddAp |
| +0x128 / +0x12c / +0x130 | u32 | equip-type mask / special flags / flags | SetMemberEquipStatus + AddPassiveAbility |
| +0x138 | int[32] | modifier block (EXP/gil/AP/drop % at 11/10/12/13…) | AddPassiveAbility |
| +0x1b8.. / +0x1d4.. | int[7] | stats without / with the job-level bonus | SetJobStatus |
| +0x28c | u16[20] | command level words per magic category | AddPassiveAbility |
| +0x2b4 | 64 B | castable-spell bits (spell ids < 512) | SetMemberMgcLearnParam; read by MakeListToCommand / IsUseMagic (skipped under Memorandom) |
| +0x2f4 / +0x2f6 | s16 / s16[6] | innate list count / ids | InitMemberAbilitySlot |
| +0x302 / +0x304 | s16 / s16[6] | slot capacity / equipped cells (head id, then −1,−2… continuation) | SetJobStatus / SetMemberSlotAbility |
| +0x310 / +0x312 | s16 / s16[≤128] | selected ability list | SetMemberPassiveAbility |
| +0x412 / +0x414 | s16 / s16[] | battle command list | SetMemberCommandAbility |

### 2.2 Global (`GameClass`) — HIGH

* `+0x21524`: learned-jobs bitmask, jobs 0..19 (LearnJob/ForgetJob/IsLearnJob fx:135800/138618). New game sets bit 1 (Jobless) in ReadStartData.
* `+0x214f4 + bag·0x10`: **shared** learned abilities (LearnAbilityGlobal fx:143712); `+0x21494 + bag·0x20`: shared magic. `bag = GameClass+0x21730` (`SetUseItemBagNo` fx:136582; scenario tail byte 3: Light chapters 0, Dark 1). `MargeLearnAbility`/`MargeLearnMagic` OR the three bags into bag 0 when the parties merge. *Every "is learned" test in this document means shared(bag) OR member bit.*
* Result list of the last AddAp: count `+0x17654`, kinds s16 `+0x1806c`, ids s32 `+0x1766c`.
* Reward scale globals `+0x169d4/d8/dc` (EXP/gil/AP) = 100, set once in LoadBootData; nothing else writes them.

### 2.3 New game / save — HIGH

* `InitGameData` fx:135008: every member's 20 caps = scenario byte **tail[5+10]** of the active boot §1 record (`GameClass+0x1a0c8`) — **3 in all 16 retail records**; levels/AP/JP = 0.
* `ReadStartData` fx:135140 (chara_set): heroes 0–7 start as **Jobless** with 1 equipped ability each (Sol Counter, Aigis Red Magic Lv1 + Cover, Dusk White Magic Lv2, Nacht Flee, Alba Black Magic Lv2, Diana White Magic Lv1, Glaive Focus; Sarah none) and matching learned bits; guests 8–20 get fixed guest jobs 20–32 and job-system bit0 clear. chara_set §2 (offset = header u32 @+8): u8 N, then per character `u8 n, n × BE16 ability ids (<128)`, `u8 m, m × BE16 magic ids (<256)`.
* Save (`ReadMemberData` fx:148219, members with index < 8 only), relative to the member's save base: +0x17e1 JP (u8), +0x17e2 levels[20], +0x17f6 caps[20], +0x180a AP BE16[20]; +0x17ab equipped cells (u8 ids, re-inserted with slot semantics); member records 0xd1 bytes apart; learned-jobs mask = 3 bytes at save +0x1758. HIGH (ARM, `tools/save_oracle.py` 2026-09-30; full layout in `saves.md`). The member index byte +0x30 is compared **signed**, and on load every member takes member 0's permanent HP/MP bonus (`saves.md`).

---

## 3. Battle → AP pool — HIGH (see `battles.md` § Rewards)

1. Per enemy killed (`AddEnemyDropData` fx:80807): `ap_pool = min(999, ap_pool + 100·monster.body[14] / 100)`. `AddDropAP(n)` and battle-script `SET_VALUE`/`OTHER_VALUE` can add/set it too.
2. At victory (`BattleScaduleWin` fx:71583): bonus % `Σ member+0x168` over **living** party members (present, player side, `BTLACT+0xb4 & 0xc0 == 0`). If **at least one living member passes IsMemberAddApEnable**, `ap = ap_pool + ap_pool·bonus/100` (applied once); otherwise the pool is zeroed.
3. EXP is split (`max(1, exp/alive)`), **AP is not**: every living member for whom `IsMemberAddApEnable` holds receives `AddAp(slot, ap)` with the whole pool, one after another (states 0x65 → 0x66 job name + "stats increased!" → 0x67 learned list → 0x68 next member).
4. AP goes only to the member's **current** job. A member in a non-AP job (Jobless, guests) or at cap/master gets nothing — nothing is banked.

Model: `progression.battle_rewards()` (summary); the ARM-verified reference is the whole victory
state machine `ffd.battle.victory` (`battle_resolution.md` §8.17: the bonus sums count standing
*party-side* members, the EXP divisor every standing party slot of the first `g_ActivePartyCount`).

## 4. AddAp — HIGH, ARM (fx:140927, VA 0x3e6a60)

```
AddAp(slot, ap):
  if slot >= 9 or party[side][slot] == -1: return false
  m = member; J = jobs[m.job]; lv = m.lv[m.job]
  if not (J.flags & 1) or s16_at(J+0x2c + 2*lv) <= 0: return false     # gate (see quirk A)
  result_count = 0
  m.ap[job] = s16(m.ap[job] + ap)
  if lv >= 20:                         m.ap[job] = 0; return false
  if lv >= m.cap[job]:                 m.ap[job] = 0; return false     # quirk B
  progressed = false
  loop:
      thr = J.learn[lv].threshold
      if m.ap[job] < thr: return progressed                           # AP carried over
      grant(J.learn[lv])                                              # §5
      lv += 1; m.lv[job] = lv; m.ap[job] -= thr; SetJobStatus(m, false)
      if lv > 19: break                                               # MASTER
      progressed = true
      if lv >= m.cap[job]: break                                      # reached the cap
  m.ap[job] = 0                                                       # leftover discarded
  return true
```

`IsMemberAddApEnable` (fx:140907, ARM): `J.flags&1 && lv < 20 && lv < cap && J.learn[lv].threshold > 0`.

Quirks (all ARM-confirmed):
* **A.** For a mastered job the gate reads `+0x2c + 40` = the first two *kind* bytes as an s16 (the struct is little-endian in memory). Irrelevant in retail because callers check IsMemberAddApEnable first.
* **B.** If called when already at the cap, AddAp *zeroes* the stored AP and returns false.
* Several levels can be gained from one award; each level calls SetJobStatus (capacity and stats refresh immediately).
* Thresholds ≤ 0 after the first level would grant levels for free (no retail job has one).
* Return value = "at least one level gained" → drives message 0x105 "<name>'s job level up!".

## 5. Learn entries — HIGH, ARM

For the entry of the level just completed:

| kind | effect | message (sysmsg) |
|---|---|---|
| 1 ability | if id < 128 and already learned (shared or member): **silent, nothing recorded**. Otherwise push (1,id); if id < 128: set member `+0x9c` bit, `InitMemberAbilitySlot(m,false)`, `SetJobStatus(m,false)` | 0x13d "Ability" + name + 0x107 "acquired!" |
| 2 magic | if `IsMagicLearn` (shared, member, or linked-spell table — FFSeraph MAGIC_KNOWLEDGE.md): silent. Otherwise push (2,id); if id < 256 set member `+0x5c` bit | category name (0x13e+cat) + name + 0x106 "learned!" |
| 3 special | push (3,id); id 1 → "One ability slot gained!" (0x151); the slot itself comes from the capacity formula (§7) | — |
| 0 | nothing | — |

Levels with kind 0 still cost AP and still raise job-level stat bonuses (§8.1). `SetJobStatus(m, true)` (called on job change and save load) **re-grants** every entry below the current level of every *learned* AP job (fx:135999) — so learned state is recomputable from job levels; the member bits are a cache that events can extend.

## 6. From learned abilities to the battle menu

### 6.1 Innate list — HIGH, ARM (`InitMemberAbilitySlot` fx:138521)

`innate = [a for a in J.innate if a]` (order kept). Then for every learned id *u* < 128 in ascending order with `flags130` bit2: each innate entry with the same category and lower priority becomes *u*. (`InitMemberAbilitySlot(m, true)` also clears the six equipped cells.)

### 6.2 Equip list and slots — HIGH, ARM (`CreateMemberSelectAbilityList` fx:139277)

Candidates: ids 3..min(count,128)−1 that are learned and have `flags130 & 0x0c == 0`. For a nonzero category, an already-listed ability of the same category with lower priority is **replaced in place** (so only the best White Magic LvN shows). With `commands_only`, only abilities with a command are appended (the Memorandom pool). Capacity = §7. Placement/overlap rules of the six s16 cells (cost-wide spans, −1/−2 continuation cells, replacement clearing): FFSeraph `ABILITY_SLOTS.md` (SetMemberSlotAbility fx:~136050, AddMemberSlotAbility fx:140258) — HIGH. Slot contents are *not* re-validated against learned bits.

### 6.3 Selected list, command levels — HIGH, ARM (`SetMemberPassiveAbility` fx:140395 + `AddPassiveAbility` fx:140516)

Candidate order: **1 (Attack)** → innate list → equipped cells `[0, capacity)` (non-positive cells ignored) → the ability byte of each of the 5 equipped items (item struct `+0x19`; item body[6] per FFSeraph PASSIVES.md) → every ability with `flags130` bit0 and a command whose `category_mask` contains the category of some known spell (e.g. F-Ability appears once a Transfusion spell is known).

`add(u)`: ignore u < 1. If `u.command == 0`: append (max 128). Else scan the list: exact duplicate → stop (no effects); same command → replace only if the new `rank` is higher, stop scanning, **no append**; same category with lower priority → replace (keep scanning); if nothing matched, append. Then (unless stopped by a duplicate) apply effects (FFSeraph PASSIVES.md) and, for a command ability, OR `u.rank` into `levels[c]` for each category bit *c* of the command's mask, **and** OR the rank of every other learned ability (3..127) with the same command and the same `cost` and without `flags130` bit2. So equipping any White Magic LvN yields every learned White Magic level.

### 6.4 Battle commands and spells — HIGH, ARM

* `SetMemberCommandAbility` fx:140694 (also inlined in SetMemberEquipStatus): `[u.command for u in selected if u.command] + [2 Item, 3 Defend, 4 Change]` → `+0x412/+0x414`.
* Castable spells (`SetMemberMgcLearnParam` fx:139223): known spell *s* is castable iff `level(s) == 0` or bit `level−1` of `levels[category(s)]`. A command lists the castable spells of its `category_mask` (Red Magic = White|Black; Doublecast = White|Black|Summon|Magic Blade).
* Battle (`SetBtlPlayerAbility` fx:68276): copy commands `0 < c < 0x40` to `BTLACT+0x2b4` (−1 terminated), `enabled[c] = !(member+0xac >> slot & 1)`; `IsAbilityUse` fx:68418 then gates by status mask / weapon type / Focus charges. In **Memorandom** mode (`BTLACT+0xc0` bit30, set by choosing command 34) the list is instead up to 4 distinct random command abilities from the `commands_only` equip list + Defend + Change (no Item), rolled each time Memorandom is chosen and kept (bit29) only until the action ends. HIGH (ARM, `tools/command_oracle.py`); full spec `battle_resolution.md` §10.
* Execution of the chosen command: bank-1 script = command body[20..21] − 1, spell script = magic body[28..29] (battle_scripts.md §8). Not expanded here.

## 7. Slot capacity — HIGH, ARM (SetJobStatus fx:135866)

```
jl  = m.lv[m.job] if J.flags & 1 else 0
cap = J.base_slots
if m.job == 1 and m.lv[1] >= 20: cap += 2          # Jobless after all-master
for k in range(jl):
    if J.learn[k] == (kind 3, id 1) and cap < 6: cap += 1
```

Retail: 2 → 3 at job level 10 → 4 at 19 for every AP job but Memorist (0 slots); Jobless 4 (6 after all-master).

## 8. Character state

### 8.1 Job-level stat bonus — HIGH, ARM (SetJobStatus fx:135918–135990)

Fixed point ×256: `base = max(1, (row·256)·growth%/100)` per stat; `final = bonus·256 + base + base·jl/100`, `plain = bonus·256 + base`; `>> 8`, clamp 1..9999 HP / 1..999 MP / 1..255 stats. `final` → `+0x1d4..` (used), `plain` → `+0x1b8..`. **Each job level adds 1 % of the job-scaled base** (+20 % at MASTER), current job only. `bonus` = character attribute words (`+0x3c+0x40` HP, `+0x3e+0x42` MP, `+0x44..+0x4c` stats). `ffd/jobs/derive.py` is the jl = 0, bonus = 0 special case.

### 8.2 Other effects — HIGH (decompile), MEDIUM (bit names)

Equip permission `+0x128` = job `equip_type_mask` | ability equip bits; dual wield / Recollect / Doublehand-type flags in `+0x12c`; modifier block feeds rewards (§3), drop rates, counters, etc.

### 8.3 EXP and character level — HIGH, ARM (`AddExp` fx:140874, `LevelUp` fx:140835, `GetLevel` fx:140810)

The level table is boot §8 (`*(GameClass+0x213f8)`: a BE u16 count, then 9-byte rows — BE s16
HP, BE s16 MP, u8 stat, **BE s32 EXP threshold**; `derive.level_thresholds`). The level index
of an EXP total is the number of rows k = 1..98, in order, whose threshold is ≤ EXP before the
first that is not (`progression.level_of_exp`; `SetJobStatus` uses the same scan and stores it
in member **+0x114** — the displayed level is +0x114 + 1; its base values are row +0x114).

* `AddExp(slot, n)`: party slot → member index through `GameClass+0x21428 + side·0x20 +
  slot·4` (empty = −1 → nothing); EXP +0x38 = clamp(EXP + n, 0, row 98's threshold) (32-bit
  wrap before the clamp). **Slot 8 is accepted** (the check is `< 9`) and reads the next side's
  slot 0. `progression.add_exp`.
* `LevelUp(slot)`: always clears the learned-entry count GameClass+0x17654 first; slots ≥ 8
  and empty slots → 0; member indices ≥ 0x18 count as level 0. When the EXP level exceeds the
  **signed** byte +0x114 → `SetJobStatus(member, false)` (which rewrites +0x114 and the stats)
  and 1 — once per call, however many levels were gained. A level byte ≥ 0x80 reads negative
  and always "levels up". `progression.level_up`.

Verified: `tools/job_oracle.py` cases `AddExp` / `LevelUp` (synthetic tables incl. non-monotonic
and negative thresholds, the level-99 cap, slot 8, member indices ≥ 0x18); 60 vectors appended
to `job_oracle_vectors.json` (seed 20261003).

## 9. Caps, JP, jobs, mastery

* **Raise cap** (`MenuClass::JobFunc` fx:157350/157474): needs `JP > 0`, `J.flags&1`, `cap < 20`; cap += 1, JP −= 1 (dialog 0x6e "Increases max JLV by 1. Consumes 1 JP."). HIGH (ARM 2026-10-13: the whole `JobFunc`, `ability_job.md` §6).
* **JP** (`AddJp` fx:141111, event **0x73**: `[1] flags` bit0 all 24 members, bit2/bit3 member/amount from script var, `[2]` member, `[3]` amount): `JP = clamp(0, 255, JP + n)` for job-system members only. Retail (DATA, static count over 41 unique event sites): ≤ 96 JP per Light hero and ≤ 82 per Dark hero, plus 14 via four all-member grants — **far less than the 204 needed to lift all 12 side jobs from 3 to 20**; JP is a scarce choice resource. MEDIUM (branches not simulated).
* **Unlock jobs** (event **0x6d** `[2] job [3] bit0 learn/forget`, LearnJob): base jobs 2–8 at maps 0/201/2011; 9 Dragoon 1012/1062/1327; 10 Ranger 1327; 11 Bard 1015; 12 D.Knight 813; 13 Memorist 1125; 14 Dancer 720; 15 Paladin 1500; 16 Ninja 900; 17 Seer 100/1150; 18 Magus 1025; 19 learned-then-forgotten at 600. DATA.
* **Job menu** (`CreateJobList` fx:154675): ids 1..19 with the learned bit and `side_mask & member.side`, exchange-sorted by `menu_order` (Light: Jobless, Warrior, Monk, Thief, Red, White, Black, Summoner, Dragoon, Bard, Memorist, Paladin, Seer). HIGH (ARM 2026-10-13).
* **Change job** (`ChangeJob(m, j, true)` fx:138361; event **0x0b** `(member, job)` requires IsLearnJob): all 5 equipment items return to the inventory (count capped at 99 — the menu refuses the change up front when `EquipTakeOffAll` fails; items of type 0x19 are not returned), job set, `SetJobStatus(m, true)` → **all equipped ability cells cleared**, innate rebuilt, learned entries re-granted. Per-job levels and AP persist. HIGH (ARM 2026-10-13: `ChangeJob` and `SetJobStatus` on the GameClass image, `ability_job.md` §4 — every empty equipment slot also raises item 0's count).
* **All-master** (`IsJobAllMaster` fx:138427): job-system member and every AP job sharing a side bit with the member at level 20 — learned or not. The job menu then (once, while `lv[1] == 0`) sets **Jobless's level to 20** → +2 Jobless slots (0x1e2/0x1e3). HIGH (ARM 2026-10-13: `JobFunc` state 1, `ability_job.md` §6).
* **Other learning events**: 0x0d ability `[1] member [2] id [3] bit1 shared / bit0 learn`, 0x0e magic `[1] member [2..3] BE id [4] same flags` (both HIGH, MoveScript fx:125790).

## 10. Implementation checklist (FFSmith / FFSeraph)

1. Load job/ability/command/magic tables per §1 (or bake them; all fields above are needed, nothing else).
2. Member state per §2.1 (levels/caps/AP/JP arrays for jobs 0..19; learned bit sets; shared bags).
3. New game: caps = scenario byte; chara_set §2 learned lists; Jobless + starting slot.
4. Battle end: §3 → §4 → §5, with the message sequence; call your SetJobStatus equivalent after every level.
5. SetJobStatus equivalent = capacity (§7) + stats (§8.1) + innate (§6.1, on job change) + passive selection (§6.3) + command list (§6.4) + castable spells.
6. Menus: equip list (§6.2) + slot placement (FFSeraph), job menu / change / cap raise (§9).
7. Verify against `tests/fixtures/job_oracle_vectors.json` — every case is `{fn, inputs…, ARM outputs}`; the Python checker `tools/job_oracle.py:check_case` shows how each is interpreted.

## 11. Supporting evidence

* **Mobile (FFL) boot §5** job records share the exact 126-byte layout: learn tables are identical to Android from chapter 4 on (chapter 1/online differ in two entries: Warrior Lv20 magic 88 vs 91, Summoner Lv17/18 swapped), `menu_order`/`flags` identical, growth % rebalanced for a few jobs, gfx byte 3 renumbered. MEDIUM-HIGH corroboration of layout and data; the Mobile Java learning code was not read.
* **FFV** has the same ABP/job-level idea but a different engine layout — not used.

## 12. Open

* `flags130` bit1 (guest innates 102–107); job flags bit1 exact semantics; gfx bytes b1–b4.
* ~~Memorandom trigger~~ — resolved 2026-09-22: choosing a command with flags bit10 (retail: command 34 Memorandom); `battle_resolution.md` §10.3. Still open: a writer of member `+0xac` (command-slot disable bits; only zeroed).
* IsAbilityUse status / weapon masks' bit names (belongs to battle polish).
* Whether any runtime path besides events grants JP (none found: AddJp's only caller is MoveScript); whether all-master is reachable in retail given the JP supply.
* ~~The save offsets (§2.3) against a real `save.bin`~~: ARM-verified and checked against a retail file (2026-09-30, round-trips byte-identically; `saves.md`).

## Mobile (preservation, 2026-10-05)

Mobile AddAp (`j.b(II)Z`) is verified against the jar on 1 500 cases (`ffd.mobile.progression.add_ap`). It follows the same thresholds, grants and caps as Android:

- the job points are an s16;
- at the cap they reset to 0;
- an ability grant rebuilds the innate slots and the job status.

SetJobStatus caps the attributes at 99 (Android 255). Details: `mobile_runtime.md` §6.
