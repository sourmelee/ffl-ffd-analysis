# Format: Event Scripts

*Audit 2026-06-10 (rev. 2026-09-21: job/ability/JP opcodes). Parsers: `ffd/events/{opcodes,android,mobile}.py`. Execution semantics: `Engine/docs/systems/event_vm.md` + `scripting.md`. Sources: `FieldClass::MoveScript` (c:125488/139119), `MoveEventScript` (c:138937), `ScriptIf` (c:134322); Mobile `class_16.method_785` (l:11586).*

## Shared command encoding — HIGH

Both platforms store each command as a **length-prefixed packet**: `u8 len; script[0]=opcode; script[1..len-1]=operands`. Operands are **big-endian** (`GetBuffToWord/GetBuffToLong`). Opcode space 0x00..0xAB with gaps; **96 opcodes catalogued** in `EVENT_SCRIPT_OPCODES` (name, advisory fmt, desc with `[Mobile]`/`[Android]` tags). The fmt string is for pretty-printing only — `len` is the source of truth.

## Android event pack — HIGH

```
u32-BE EDO (event data offset); [4..EDO+3] palette/scene info
u8 event_count; then events back-to-back:
  0x3f-byte fixed header: id u16-BE @+0 · x/y @+2/+3 · rect w/h @+4/+5
                          type @+0x07 · boot @+0x08
                          appear block @+0x09..0x27 (31 B, CheckEventAppear)
                          img u16-BE @+0x2b · variant @+0x2d
                          NPC movement block (InitEventDataOfChara c:119752):
                            move_type @+0x35 (1 stand · 2 wander-in-rect · 3 wander-free)
                            facing @+0x36 (0..3 = D/U/L/R) · chara_flags @+0x37
                            speed @+0x38 (0..7) · off_x/off_y @+0x39/0x3a
                            freq @+0x3b (0..4)
                          spawn tile = (x+off_x, y+off_y); the trigger rect
                          DOUBLES as the type-2 wander bounds
  u16-BE script_count; script_count length-prefixed scripts
```
Common events live in **map 10000** (named by `field_constant.dat` @0x8d; `FieldClass::LoadCommonEvent` c:96813), byte-identical in all 15 groups, 26 routines: 0x104 move-map, 0x103 spawn, 0x101 **battle launcher** (the game's only op 0x50; `field_constant.dat` slot 0x0f, `formats/field_constant.md`), 0x107 system-flag reset, 0x114–0x116 party management, 0x117 full heal…

## Mobile event region — HIGH

Lives in the map-chunk tail after tile + attribute data; the true offset is **reconstructed** from header `field_356` flags (`_mobile_true_event_offset`) — not stored. Per-NPC script tables (`parse_mobile_event_region`).

## Execution-critical opcode semantics (RE'd 0.7.24–0.7.25, HIGH)

- Block advance registry (`this+0xf438`): 0/1 jump, 3 fall-through, 4 end.
- `0x3d ScriptIf` = **if-NOT-goto** (two GetReference operands, compare op, target block; jumps on FAIL).
- `0x3f`/`0x40` = jump / random-jump to block indices. `0x3c` = choice (value→block pairs; cancel→next block). `0x57` = end.
- `0x41 MapChange` = five BE words **map, layer, x, y, dir** with a per-operand var-indirection mask (all 15 real uses fully indirect). x/y were once mis-slotted — fixed 0.7.25.
- `0x66` = **CallEvent(id, startBlock)** — the old "SetEntityAction action 0x04 = warp" reading was an artifact of id 0x104 being the shared move-map routine (Incorrect → corrected 0.7.25).
- `0x6b BulkSetVars` sub2 writes (key,val) into var bank 2 — the door-warp preamble (var0=map, 2=x, 3=y, 4=dir consumed by 0x104's 0x41).
- `0x03 SetReferenceVariable` — operand order **corrected 2026-08-07** from the engine (`FieldClass::SetReferenceVariable` c:134863): `u8 ref_target · u8 indirection_mask · u16BE var_type · u16BE var_idx · u16BE calc_op · u16BE ref_p2 · u16BE ref_k · u32BE ref_i`, i.e. `var[type][idx] = var[type][idx] OP GetReference(target,p2,k,i)` with ops `0=set 1=+ 2=− 3=× 4=÷ 5=% 6=& 7=| 8=^`. The previous `BBWWWWWL` reading mislabelled every field; the disassembler now prints readable statements. `0x04` set flag with bank semantics; `0x00` SetMessage, `0x01` ScriptSentence (cinematic text).
- **`GetReference` target table** (`FieldClass::GetReference` c:134451): 0 operator, 1 flag, 2 bool, 3 var, 4 chara, 5 party, 6 event, 7 item, 8 battle, 0xb etc, 0xe map-position, 0xf random, 0x11 **map data** (`GetReferenceMap` — 0 encount ratio, 1 area count, 2/3 battle bg, 4/5 bgm, 6 area-rate sum), 0x12 **encounter areas** (`GetReferenceEncount(k,i)` = `area[i + k*6]`). Indirect operands index the script work array at `this + 0xe9ac + n*4` (`GetReferenceIndex` c:134438).
- Boot conditions: 0 auto, 1 talk, 4/5 parallel-while-appear, 6 range-in step, 7 range-in always (fires on load), 8 confirm-in-rect; **2/3 hypothesized step variants, unconfirmed**.
- **Spawn position can select story branches** (HIGH, found via a live bug 2026-06-10): m0 places adjacent 1-tile boot-7 dispatchers — (1,1) = light-side prologue (23 scripts → m101 chain), (2,1) = dark-side/Nacht intro (11 scripts → m1500 chain). Getting the map-default spawn wrong by one tile plays a different chapter's intro. Engines must apply the FFM header spawn *before* any center-fallback (FFSmith `loadInto` had this order swapped; fixed).

## Cutscene direction (decoded 2026-06-11)

- **`0x68 StartEntityAction`** = (entity id [b1, b3-bit2 indirect], mode b2, n=b4, n command bytes). Commands load into the actor's buffer (32 max, +0x7a68 table) and run via `MoveCharaEvent`/`SetCharaCommand`. The **68-entry command table** (`DAT_00418d40`, extracted from the real `libjniproxy.so` at vaddr−0x100000) decodes: 0x00–0x07 walk D/U/L/R+diagonals, 0x08–0x0a walk toward/away/ahead, 0x0b pause, 0x0c/0x0d actor fade out/in, 0x10–0x13 face, 0x14–0x19 turn L/R (per-facing tables: D→(L,R), U→(R,L), L→(U,D), R→(D,U)), 0x1a/0x1b random turn, 0x1c face player / 0x1d face away, 0x20–0x24 alpha, 0x25–0x29 speed, 0x2a–0x2d anim frequency, 0x30/0x32 jump, 0x40–0x44 pose, 0x45 long pause, 0x80–0x8d chara-flag set/clear pairs (flags {0x100,0x40,0x2 anim,0x200,0x400 visible,0x8,0x10}), 0x90 face-current, 0x91 ?. Completion adds trigger type 0x14 "actor_move_end" (+0xf2cc list).
- **`0x69 WaitEntityAction`** suspends the script (ctx mode 0x12) until `IsEventActorActionActive` clears; **`0x32`** = timed wait (ctx mode 1); **waits inside `0x66` callees suspend the whole call stack**.
- **`0x1b CameraFollow`** = `SetLookChara(entity)` — pans are camera re-targets. **`0x55 MovePlayer`** = masked 5-word position set. **`0x20 TeleportNPC`** = present-mask + indirection-mask + id/layer/x/y/dir. **`0x21`** = chara visible flag 0x400. **`0x2a SetFade`** = mode, type, RGBA, BE-word duration, block-until-done flag — **mode 0 = fade OUT (to color), mode 1 = fade IN** (HIGH, from script usage: every intro scene opens with mode 1 + duration and ends with mode 0 + wait right before its warp; first implementation had it inverted → permanent black screen, found by Jack 2026-06-11). Fade state must **persist across map changes** (out → warp → in pattern) — engine-side it lives in Host, not the per-map Field.
- **Warp position is the story sequencer**: intro dispatchers stack on adjacent tiles (m300: (1,1)/(1,2)/(1,3) = beats 1/2/3; m1: (1,1)/(0,1)/(3,1)) and every script warp lands **exactly** on the next beat's boot-7 tile. Negative result: a "walk-in step after warps" was implemented and REVERTED — it overshoots beats. m200's (1,0) spawn one tile above its (1,1) trigger is real: the player walks one step to continue.
- All implemented in FFSmith 2026-06-11 (actor system, resume-stack, camera ease, screen fade; `--cuttest`); intro verified headless through the prologue battle with full cutscene direction.

## NPC auto-wander (decoded 2026-07-11, HIGH)

`FieldClass::MoveCharaAuto` (c:115518): when a move_type-2/3 chara's current
command expires, `GetPassFlags` (c:117339) builds a 4-direction mask — low bit
per direction whose target stays **inside the event rect** (type 2 only; with
per-layer wrap applied), plus a hit bit `0x10<<dir` when `CheckMovePass`
(c:114790) blocks it (OOB / collision / another chara). The NPC picks uniformly
among low-bit candidates (`Rand(popcount)`); a hit-bit pick issues the **face**
command `0x10|dir` (the NPC just turns), otherwise the walk command. No
candidates → wait. After a walk, if freq < max, a wait command follows —
duration `field_constant[0x42+freq]` ({180,90,45,21,0} ticks); walk duration =
`field_constant[0x37+speed]` ({44,30,14,6,4,22,8,6}; `CalcCharaAnimeSpeed`
c:118074). While the NPC's own event runs (`CheckEventActive` c:138435) it
finishes its step, then stands (cmd 0x90); other NPCs keep wandering. Retail
census: **370 wander NPCs, all move_type 2**. FFOracle: parsed fields + FFM6
bake block (0.9.0); FFSmith: `Field::tickWander` (0.3.0). Bonus locate: the
per-LAYER **wrap flags** live at bytes +3/+4 of the 0x28-byte layer records
(FieldClass+0xdc40), applied modulo map w/h in CheckMovePass/GetPassFlags —
the N6 world-map-wrap prerequisite.

## Job / ability / JP opcodes (decoded 2026-09-21, HIGH)

From `FieldClass::MoveScript` (Decomp/Functions/libjniproxy_c.c fx:125768–125840, fx:127006; VA 0x3d2918). Semantics of the effects: `job_progression.md`.

| op | operands (after the opcode byte) | effect |
|---|---|---|
| `0x0b` ChangeJob | 2 BE words via `ReadScriptVariableParamsOfShort` (member < 0x18, job) | `ChangeJob(member, job)` only if `IsLearnJob(job)` — unequips all items, clears equipped abilities |
| `0x0d` LearnForgetAbility | `[1]` member, `[2]` ability id, `[3]` bit1 shared(bag) / bit0 learn(1) or forget(0) | LearnAbility / ForgetAbility / *Global variants |
| `0x0e` LearnForgetMagic | `[1]` member, `[2..3]` BE magic id, `[4]` same flag bits | LearnMagic / ForgetMagic / *Global variants |
| `0x6d` LearnForgetJob | `[1]` unused, `[2]` job, `[3]` bit0 learn/forget | sets/clears the job's bit in `GameClass+0x21524` |
| `0x73` AddJP | `[1]` flags (bit0 all 24 members, bit2 member from script var, bit3 amount from var), `[2]` member, `[3]` amount | `AddJp` = clamp(0,255) on job-system members |
| `0x4f` OpenShop | `[1]` type (0 items, 1 magic), `[2..3]` title message id, `[4..5]` ignored, `[6..7]` / `[8]` stored but unused, `[9]` count, `[10..]` 64 BE 16-bit id slots (138-byte block) | `FieldClass::ScriptShop` → GameClass+0x19ec4.. then the shop menu; ARM-verified, `formats/shops.md` (104 distinct retail shops) |
| `0x7b` SetPartyMemory | `[1]` flags (bit0 all five stats, **bit1 set to value, else add**, bit2 stat from script var, bit3 value from var), `[2]` stat 0–4 (STR, SPD, VIT, INT, MND), `[3..4]` BE value | `FieldClass::SetPartyMemoryParam` → `GameClass::SetMemory` (clamp 10..255) on the party-wide Recollect "Memory" pool `GameClass+0x4deb4`, then SetMemberEquipStatus for members 0–7 (ARM-verified, `battle_resolution.md` §10.4). `GetReferenceParty` type 7 reads the pool back. |

Retail census (all 1,679 map packs, static): 48 × `0x6d` — jobs 2–8 at maps 0/201/2011, then Dragoon 1012/1062/1327, Ranger 1327, Bard 1015, D. Knight 813, Memorist 1125, Dancer 720, Paladin 1500, Ninja 900, Seer 100/1150, Magus 1025, job 19 learned and forgotten at 600; 156 × `0x73` over 41 events (typically +3…+7 to members 0–3 or 4–7; four all-member grants); 9 × `0x0d` (hidden White/Black Magic Lv8 = abilities 108/109 to members 0–3 / 4–7, White Magic Lv8 to member 0); 255 × `0x0e` (magic grants, e.g. the Transfusion list at map 0); 3 × `0x0b`.

**Memory census (2026-09-22, static, all map packs).** `0x7b` occurs 6 times: map 0 event 1 (new-game setup, group 6) sets each stat to 10, and map 501 event 31 (group 11) sets all five to 10 and then **re-issues the Memory items**: it zeroes the stock of items 437–439 and, for each Memory chest whose flag (bank 3, same indices as the chests' var 12) is set, adds that chest's item — in effect a full refund of the points spent so far (MEDIUM: static reading of the script; the intent is inferred). Treasure chests are `0x6b BulkSetVars` (var 8 = item id, var 9 = count, var 11/12 = flag bank / flag) followed by `0x66 CallEvent` of the shared chest event; 53 distinct chest flags hold Memory items — 27 × Small (437, 3 points), 12 × 438 (5), 14 × 439 (10) = **281 points** in chests; Secret Memory (440, 30 points) appears in no chest, event or monster drop found (open).

## Random encounters are script-driven (decoded 2026-08-07, HIGH)

`BattleClass::InitDropData` (c:90049) has exactly **one** caller — `ScriptEncount` (c:120391), the `0x50` handler — and `ScriptEncount` is the only writer of the formation id handed to `LoadFormation`. So **every battle in the Android build is launched from the event script**, random encounters included. The per-step roll lives in **common event 262, boot condition 4**, blocks 0-3 being a 4-way subroutine dispatch. Byte-identical in all 15 chapter packs. Full decoded listing and the resulting formula: `formats/battles.md` § "Random-encounter roll". This also explains why every encounter constant is exposed to the VM through `GetReference` targets `0x11`/`0x12` — the script, not the engine, is the consumer.

## How battles are actually started (census 2026-09-28, HIGH)

A static scan of **every** event pack in the retail OBB (70 packs, 10 217 script blocks) finds
**exactly one `StartBattle` (op 0x50) instruction in the whole game** — in the common event pack
(`mpk11_6.dat`, event id 0x101) — and **all seven of its operands are indirect** (script
variables 0..6: formation, battle bg, bg variant, forced initiative, BGM, BGM-compare, flags).
Every battle therefore runs through that one shared event. ~~11 `CallEvent(0x101)` sites reach it~~ **corrected 2026-09-29 (contradictions #52): 386 call sites** — mostly map events that fill bank-2 variables 0..7 with `0x6b BulkSetVars` and call 0x101 directly (`battle_resolution.md` §8.20.1; `tools/handover_oracle.py census`). Besides those:

* the **random-encounter** path (common event id 0x106) sets `var[2][0] = encount(0,0,0)` (the
  area's formation), `var[2][3] = 0` (no forced initiative) and **`var[2][6] = 1`** — bit0 set,
  i.e. **escaping is allowed in every random encounter**;
* the **story / scripted** path (common event id 0x103) copies a block of script variables
  (50..57) into 0..7 and calls the same event, so a scripted battle's formation, initiative and
  flags are whatever the *calling map event* wrote into those variables.

~~Consequence for censuses … (open)~~ **Done 2026-09-29**: the variable writes before every call
site are evaluated by `ffd/field/census.py` — 364 of 386 story / scripted battles forbid
escaping, 25 allow defeat, 10 force an initiative, 46 keep the BGM (§8.20.1). The engine-side meaning of the three flags is in
`battle_resolution.md` §8.10.3.

## Variables, flags and references (ARM 2026-09-29, HIGH)

`ffd/field/vm_vars.py`; ARM `tools/field_oracle.py` families `var`, `flag`, `ref`, `calc`, `if`
(≈ 1 300 cases, 0 mismatches; three single-point model mutants caught; 250 vectors `tests/fixtures/field_vm_vectors.json`,
`fforacle.field.vm/1`). Every script's data access goes through these routines.

**Banks** (FieldClass offsets). *page* = the **page register** FC+0xe474: banks 1, 3 and 4 hold
**6 pages** (the bank-1 variables end exactly at bank 3, the bank-4 variables exactly at the
trigger queue FC+0xf2cc). `SetVariable(5, 2, v)` selects the page (v ≥ 0xff → the default page
FC+0xe470).

| bank | flags | variables |
|---|---|---|
| 0 | +0xe478: 128 | +0xe7ac: 128 words |
| 1 | +0xe494 + page·0x40: 512 per page | +0xea2c + page·0x140: 80 per page |
| 2 | +0xe488: 96 | +0xe9ac: 32 words — the **indirect-operand bank** (every op's mask bits read operands from here) |
| 3 | +0xe614 + page·0x40: 512 per page | +0xf1ac: 24 words |
| 4 | +0xe794 + page·4: 32 per page | +0xf20c + page·0x20: 8 per page |
| 5 | GameClass+0x1a174: 32 (index & 31, one word) | specials: 0 the story / `form.bin` bank (GameClass+0x19fe0), 2 the page register, 3 the scenario (FC+0xe464), 4 the language (GameClass+0xc; 5 reads as 1), 5 FC+0xe468, 6 byte FC+0xdc36 (set: ≠ 0), 7 FC+0xe46c, 8 reads 1; others read 0 (a debug print) and are not written |

Flag *n* is bit n & 31 of word n / 32 (C division — negative indices round toward 0); no
index is bounds-checked. Invalid banks read 0 with a debug print and are not written.

**References** — `GetReference(target, p2, k, i)`: 1 flag (bank k, index i), 2 bool (i ≠ 0),
3 variable (bank k, index i), 8 battle (`battle_resolution.md` §8.20), 9 / 10 immediate i,
0xf random `Rand((i − k)·10) / 10 + k` (`Rand(0)` = 0 without a draw), 0x10 packed
`k | p2 << 20 | i << 8`, 0x12 encounter area word `areas[p2·6 + k]` (FC+0xac8), 4 / 5 / 6 / 7 /
0xb / 0xe / 0x11 the chara / party / event / item / etc / map-position / map subsystems (party,
item, etc and map position below; chara, event and map not modelled yet), 0 reads a table of the `.so` (never used in retail), others 0 with two prints.

**Subsystem references** (ARM 2026-09-30, `ffd/field/references.py`, family `subref`: 200
vectors `tests/fixtures/field_subref_vectors.json`). Arguments (p2, type, index). A **position**
is packed `x | y << 8 | layer << 20`.

| target | type → value |
|---|---|
| 5 party | 0: p2 (index 0 only) · **1: the player** — index 0 packed position, 1 x (chara +0xc), 2 y (+0x10), 3 layer (+8), 4 chara +0x60, 5 the current map (FC+0xdc10) · 2: `GetPartyMemberID(index)` for 0..4, index 5 = the controlled member's (`GetControlMemberPos`), 6 `GetMemberNum` · 3 `GetMoney` · 4: GameClass+0x25348 word (index < 4) · 5 `IsLearnJob(index)` · 6 `IsLearnMagicGlobal(index)` · 7 `GetMemory(index)` |
| 7 item (p2 = item id; `GetItemData(p2)` is always called) | 0: index 0 → the id itself, 1 → 0 · 1: record byte 0x10 · 2: index 0 byte 0x18, 1 word 0x14, 2 byte 0x31 · **3: the count held** — GameClass+0x25338 array word, 0 when the +0x25340 array word is −1 · 4: byte 0x28 + index (< 4) · 5: s16 at 0x38 + 2·index (0..8) · 6: word 0x5c |
| 0xb etc | 0: the **script timer** FC+4 (op 0x06; index 0 ticks, 1 minutes = /900, 2 seconds = /15 % 60) and the **play time** GameClass+0x1a130 (s64, **15 per second**: index 3 hours = /54 000, 4 minutes, 5 seconds); other indices 0 · 1: 0 · 2: the story bank · 3: a table of the `.so` (not modelled) · 4: index 0..2 key states through the `.so`'s key tables (not modelled), 3 `GetSaveSceneResultCode`, 4 `GetSceneEffectActive`, 5 the menu widget's selection (FC+0xfbd8: +0x40 == 1 and +0x44 bit16 → +0x44 & 0xffff, else −1) |
| 0xe map position (index = packed position) | 0 chip id, 1 the appearing event's id (−1 = none), 2 / 4 / 5 / 6 chip-attribute words +4 / +0x1c / +0x20 / +0x24, 3 floor attribute |

Invalid types / indices return 0 with a debug print (item type 0 index 1 and etc type 0
indices > 5 return 0 silently). Retail reads: party type 1 ≈ 1 200 (mostly the player's x / y /
position), type 2 ≈ 320, item type 0 717 and type 3 91, etc type 4 ≈ 80, map position type 0 56.

**`SetReferenceVariable`** (op 0x03): var[bank][idx] = var OP ref with OP 0 set, 1 +, 2 −, 3 ×,
4 /, 5 %, 6 &, 7 |, 8 ^ on signed 32-bit words (C truncation); **/ or % by 0 and an invalid OP
store 0** (with a debug print). **`ScriptIf`** (op 0x3d): the work area FC+0xf46c.. receives
the decoded operands (mask bits 0..6 = left p2, k, i, right p2, k, i, operator from bank 2);
operators 0 ==, 1 / 8 !=, 2 >, 3 <, 4 >=, 5 <=, 6 & ≠ 0, 7 either ≠ 0 (signed); the op
**jumps to its block when the condition fails — and also on an invalid operator**.

Retail use (distinct scripts): `ScriptIf` operands — immediate 3 151 + 1 325, bool 2 873,
variable 2 850, flag 2 845, event 1 620, party 878, chara 255, item 140, rand 77, etc 74,
map position 69, map 11, battle 9, encounter 5; operators == 6 476, <= 480, >= 414, < 300,
!= 224, > 137, & 60. Op 0x03 calc: set 6 956, + 823, − 464, × 49, / 49, % 33, | 10, & 2, ^ 1.

## Party-state ops (ARM 2026-09-30, HIGH)

`ffd/field/party_ops.py`; ARM `tools/field_oracle.py` family `op` (`MoveScript` itself runs
the op natively; 800 random cases + every one of the 172 distinct retail ops × 3 random
parties, 0 mismatches; 200 vectors `tests/fixtures/field_op_vectors.json`). "Chara" is a
**character id**; the member is the first of the 8 party slots holding it
(`GetMemberPosition`; none → nothing happens).

| op | bytes | semantics |
|---|---|---|
| 0x07 AddMoney | 6: indirect u8, amount s32 | indirect → bank-2 var *amount*; `GameClass::AddMoney` (`formats/shops.md`) |
| 0x08 AddItem | 6: mask, item s16, count s16 | mask bit0 / bit1 → item / count from bank 2 (`ReadScriptVariableParamsOfShort`); the work area FC+0xf46c.. is zeroed and receives them; `GameClass::AddItem(item, count)` |
| 0x10 member HP | 5: flags, chara, value s16 | flags bit0 every slot, bit1 absolute (else relative), bit2 chara from bank 2, bit3 value from bank 2; `SetMemberHp`: not for Stone, HP = min(max(v, 1 unless KO), max HP), KO cleared when HP > 0 (the same rule as field poison) |
| 0x11 member MP | 5: same | `SetMemberMp`: not for Stone **or KO**, MP = min(max(v, 0), max MP) |
| 0x12 member condition | 5: flags, chara, mask s16 | the mask is **sign-extended** (0x8000.. set / clear bits 16–31 too); flags bit0 every slot, bit1 chara from bank 2, bit2 set (else clear), bit3 **repair**: afterwards HP 0 → 1 without Stone / KO, else status &= 0xffffdfc2 and KO → HP 0 |
| 0x13 FullHeal | 2: chara s8 (−1 every slot) | status &= 0xffffdf02 (**bit1 and bits 8–12, 14–31 survive**; poison, bits 2–7 incl. Stone / KO and bit13 go), HP 0 → 1, HP = min(9999, max HP), MP = min(999, max MP) |

Retail: 320 × 0x08, 148 × 0x13 (all `13 ff`), 102 × 0x12 (typically `12 09 20ff`: every
slot, clear the whole persistent mask, repair HP), 38 × 0x10, 25 × 0x07, 13 × 0x11.

## Party-table ops (ARM 2026-09-30, HIGH)

`ffd/field/party_ops.py` (`PartyState`, `run_party_op`); ARM `tools/field_oracle.py` family
`party` — `MoveScript` and **every** party routine run natively on a real GameClass party
table (900 random cases + the 127 distinct retail ops × 3, 0 mismatches; 200 vectors
`tests/fixtures/field_party_vectors.json`).

**Layout** (GameClass): the party of side *s* at +0x21428 + s·0x20 (8 character ids, −1 empty;
the current side at +0x21424), the 24 member records at +0x1a180 + id·0x4c4 (a member's
**party value** — the third argument of `SetPartyMember`, e.g. its row / slot style — at record
+0x134), the entry bits at +0x2172c (3 bytes). `GetControlMemberPos` = the first occupied slot,
**0 when the party is empty**.

`FieldClass::SetPartyMember(slot, chara, value)`: nothing unless slot is 0..7 **and chara is
not already in the party**; the slot takes chara (−1 empties it), a real member's party value
= value, and `SetControlMember(control slot)` (the player sprite) when the slot is at or
before the control slot.

| op | bytes | semantics |
|---|---|---|
| 0x14 entry list | 2 + n: n, n character ids | clears the 24 entry bits, sets one per id (> 23: a debug print) — the members offered by the party-select screen (op 0x16) |
| 0x17 lineup | 11: 5 × (chara s8, value) | empties slots 0..7, then `SetPartyMember(0..4, chara, value)` — a character listed twice only takes the first slot; then `PartyMemberAway` |
| 0x18 join / leave | 7: flags, mask, chara, on, value, slot | mask bits 0..3 take chara / on / value / slot from bank 2 (all four go to the work area FC+0xf46c..); flags bit0 clear → value = the member's own party value; slot: flags bit1 → the given slot, unless occupied and bit2 clear → the first empty slot; bit1 clear → the member's current slot, or the first empty one; on = 0 → the member leaves (its slot is emptied), else `SetPartyMember(slot, chara, value)`; then `PartyMemberAway` |

**`PartyMemberAway`** (after 0x17 / 0x18): if **any** party member is KO or Stone, every party
member loses KO / Stone and a member at 0 HP gets 1 (`SetMemberCondition(m, 0xc0, clear)`
always repairs) — a lineup change revives a downed party.

Retail: 0x18 × 691 (365 with automatic slots, the rest into slots 0–4 or a slot from var 0),
0x17 and 0x14 in the story's party switches.

### Op 0x71: party side / item bag (ARM 2026-09-30, HIGH)

`PO.run_side_op` / `SideState`. Verified by ARM `tools/field_oracle.py` family `side`: `MoveScript`, `SetUsePartyNumber`, `SetUseItemBagNo`, `InitControlMember` and `GetControlMemberPos` run natively. That was 200 random cases plus the 8 distinct retail ops × 20 states, with 0 mismatches and 6 mutants caught. Vectors: 150 in `tests/fixtures/field_side_vectors.json`.

**Bytes:** `[0x71, flags, side, bag]`, all unsigned and unchecked. Flag bits 2–7 are ignored.

- **Flags bit 0 (side):**
  1. The party side GC+0x21424 = *side*.
  2. `InitControlMember` runs: `SetControlMember(GetControlMemberPos())` of the **new** side. That is its first occupied slot, 0 when empty, and it sets the player sprite.
- **Flags bit 1 (bag):**
  1. `SetUseItemBagNo(bag)` sets the item bag in use, GC+0x21730.
  2. It also sets its two table pointers, GC+0x25338 / +0x25340 = GC+0x21734 / +0x23534 + bag·0xa00.

  The bag carries its own gil and its magic / ability learned tables (`saves.md`), so switching the bag switches all of them.

**Retail:** 32 sites. The operands are always sides 0..2 and bags 0..2:

| bytes | uses |
|---|---|
| `71030000` | ×11 |
| `71030101` | ×9 |
| `71010000` | ×3 |
| `71020002` | ×3 |
| `71010100` | ×2 |
| `71020000` | ×2 |
| `71010200` | ×1 |
| `71020001` | ×1 |

A side outside 0..2 would read its table out of the gil words and learned tables that follow. The model refuses it.

## VM data ops (ARM 2026-09-30, HIGH)

Model: `ffd/field/vm_ops.py` `run_vm_op`. Verified by `tools/field_oracle.py` family `vmop`, which runs `MoveScript` natively on the VM state of the variable / flag / reference families:

- 400 random cases, 0 mismatches, 8 mutants caught (2 more are equivalent);
- **every distinct retail op of these codes**, 8 690 in all, each on a random state, 0 mismatches;
- 200 vectors in `tests/fixtures/field_vmop_vectors.json`.

All operands are big-endian. "Indirect" means the value names a bank-2 variable (FC+0xe9ac + 4·value), which is read instead. Every op that reads a parameter block first clears the work area FC+0xf46c..+0xf493 and leaves its decoded operands there.

| op | bytes | semantics |
|---|---|---|
| 0x03 SetReferenceVariable | `target, mask, bank s16, idx s16, calc s16, p2 s16, k s16, i s32` | mask bits 0..5 make the six operands indirect (the s32 too). Then `SetReferenceVariable(bank, idx, calc, target, p2, k, i)`: var = var CALC GetReference(target, p2, k, i) ("Variables, flags and references") |
| 0x04 SetReferenceFlag | `mask, bank s16, flag s16, control s16` | `ReadScriptVariableParamsOfShort` (mask bits 0..2), then `SetReferenceFlag` |
| 0x06 script timer | `mode, shown, down, mask, minutes s16, seconds s16` | See "Script timer" below. No retail script uses it |
| 0x3f Jump | `block s16` | script frame words 4..6 = (1, block, 0) |
| 0x40 RandomJump | `n, n × block s16` | block = entry `GameClass::Rand(n)` (n = 0 → the first entry); frame as 0x3f |
| 0x5e DungeonReset | `mask, a, d, b, c` (s16, mask bits 0..3) | `GameClass::DegeonReset(a, b, c, d)` → GameClass+0x25348 / +0x2534c / +0x25350 / +0x25354 (saved at record 0x3ad4, `saves.md`) |
| 0x6b BulkSetVars | `bank s8, n, n × (idx s16, value s32)` | `SetVariable(bank, idx, value)` per pair for banks 0..5, with bank-5 specials as `SetVariable`. Any other bank does nothing. Retail: 6 545 uses, all bank 2, up to 17 pairs (105 bytes) |
| 0x6e SetFogColor | `rgb u32` | FC+0xf9d0 = 0xRRGGBB, the colour `Set3DFog` uses |
| 0x70 SetAppFlags | `values s16, mask s16` | GameClass+0x3447c bits 0..10: each bit set in *mask* takes the bit of *values* |

### Script timer (op 0x06)

FieldClass byte 0 holds the timer's flags:

| bit | meaning |
|---|---|
| 0 | running |
| 1 | shown |
| 2 | the *down* operand |
| 3 | set when mode 0 starts a stopped timer |

FC+4 holds the timer in ticks (15 per second). FC+8 is its sub-counter.

**Modes:**
- **Mode 2** sets bit 0.
- **Mode 1** clears bit 0.
- **Mode 0** sets the timer:
  - FC+4 = minutes·900 + seconds·15.
  - A stopped timer gets bit 3 and FC+8 = 0. A running one keeps bit 0.
  - Bit 2 is set to *down*.

**The shown flag:**
- *shown* = 0 turns bit 3 into bit 0 and clears bit 1.
- Otherwise bit 1 is set.

The `etc` reference type 0 reads this timer ("Subsystem references"). The save keeps byte 0 only while bit 3 is set (`saves.md`).

## Progression ops (ARM 2026-09-30, HIGH)

Model: `ffd/field/progression_ops.py` `run_prog_op`. Verified by `tools/field_oracle.py` family `prog`, with `MoveScript` and the GameClass learn / job / JP / level routines native on a synthetic GameClass. Five routines are recorded as hooks rather than run: `SetJobStatus`, `InitMemberAbilitySlot`, `ChangeJob`, `MenuClass::Equip` / `UnEquip` and `AddItem`.

- 600 random cases, 0 mismatches, 11 mutants caught;
- every distinct retail op of these codes (409 of them, 818 runs), 0 mismatches;
- 200 vectors in `tests/fixtures/field_prog_vectors.json`.

"Member" is an index into the 24 records at GameClass+0x1a180. "Indirect" means the value is read from a bank-2 variable.

| op | bytes | semantics |
|---|---|---|
| 0x0d LearnForgetAbility | `member, ability, flags` | flags bit 1 selects the **bag's** ability-learned table (GameClass+0x214f4 + bag·0x10); `SetJobStatus` then runs for members 0..count−1 (count = GameClass+0x1a17c). Otherwise it uses **member +0x9c** (128 bits), followed by `InitMemberAbilitySlot` + `SetJobStatus`. Bit 0 = learn / forget. Ability ≥ 128: nothing |
| 0x0e LearnForgetMagic | `member, magic s16, flags` | Same choice for magic: the bag's magic table (GameClass+0x21494 + bag·0x20) or **member +0x5c** (256 bits). Magic ≥ 256: nothing. No `SetJobStatus` |
| 0x6d LearnForgetJob | `_, job, flags` | bit 0: `LearnJob` (jobs 0..19 only) / `ForgetJob` (any byte) on the learned-jobs mask GameClass+0x21524 |
| 0x73 AddJP | `flags, member, amount` | bit 0: every member 0..23, else *member* (bit 2: indirect); bit 3: *amount* indirect. JP (+0xc0) = clamp(JP + amount, 0, 255), only for members with **+0xbc bit 0** set |
| 0x7c SetMemberLevel | `flags, member, level s16` | See "Setting levels" below |
| 0x0b ChangeJob | `mask, member s16, job s16` | member < 24 and job learned (`IsLearnJob`, 0..19) → `GameClass::ChangeJob`; else a debug print |
| 0x09 EquipItem | `force, slot, mask, member s16, item s16` | See "Equipping" below |

### Setting levels (op 0x7c)

- **Flag bits:**
  - bit 3: *level* is indirect;
  - bit 0: act on every occupied slot 0..7 of the current party; otherwise on *member* (bit 2: indirect; ≥ 24: nothing);
  - bit 1: *level* is absolute; otherwise it is relative (level + current).
- **`SetLV(m, lv)`:** if lv − 1 differs from the level byte (+0x114, signed), the level byte becomes max(0, lv − 1). EXP (+0x38) becomes the big-endian 32-bit word at *(GameClass+0x213f8) + 9·level + 7. Then `SetJobStatus` runs, and HP / MP are capped at max HP / MP. A level byte ≥ 0x80 would index before the table; the model refuses it.

### Equipping (op 0x09)

1. A member ≥ 24 gives a debug print and nothing else.
2. Item 0 calls `UnEquip(slot, m)`. If it returns 0 and *force* is set, the equipment word (+0x4e + 2·slot) becomes 0.
3. Any other item calls `Equip(item, slot, m)`. If that returns 0 and *force* is set:
   1. `AddItem(item, −1)`;
   2. the equipment word becomes the item;
   3. the **hands rule** applies to slots 0 and 1: if the new item or the item in the other hand is two-handed (bit 0 of the item's flag word at GameClass+0x253a6 + id·0x60), the other hand is unequipped. If `UnEquip` returns 0 there, the op zeroes that hand's word itself.

**Retail:**

| op | uses |
|---|---|
| 0x0e | 304 |
| 0x73 | 160 |
| 0x09 | 142 |
| 0x6d | 49 |
| 0x7c | 9 |
| 0x0d | 9 |
| 0x0b | 3 |

## Flow, wait and audio ops (ARM 2026-09-30, HIGH)

Model: `ffd/field/flow_ops.py` `run_flow_op`. Verified by `tools/field_oracle.py` family `flow`, with `MoveScript` native. `SetFade`, `ScriptShake`, `EventIDToIndex` and the `SoundCtrlClass` requests are recorded as hooks.

- 400 random cases, 0 mismatches, 9 mutants caught;
- every distinct retail op of these codes (927, 2 states each), 0 mismatches;
- 250 vectors in `tests/fixtures/field_flow_vectors.json`.

**The script frame** is `MoveScript`'s second argument, an int array. Ops never jump or wait themselves: they write a request into the frame, and `MoveEventScript` acts on it. It has three parts:

- **Words 4..6: jump or end.** (1, block, 0) is a jump (ops 0x3f / 0x40, "VM data ops"). (4, 0, 0) ends the script (op 0x57).
- **Words 7..10: call.** (1, event index, script, 0), from op 0x66.
- **Words 11..16: wait.** (1, *kind*, value, 1, next field mode, 0); the next field mode is always 0x20100 here. The kinds:

| kind | set by | value |
|---|---|---|
| 1 | op 0x32 | a trigger |
| 2 | op 0x67 | a value |
| 3 | op 0x2a | fade |
| 4 | op 0x3b | yes / no |
| 5 | op 0x3c | choice |
| 0xb | op 0x34 | BGM fade frames |
| 0xc | op 0x2b | background colour |
| 0xe | op 0x2c | shake |
| 0x12 | op 0x69 | actor action |
| 0x14 | ops 0x6c / 0xaa | name input, special menu |

Kinds 4, 5, 8, 9, 0x14, 0x16 and 0x17 are verified with the dialog and menu ops below; their next field mode is 0x20101 for yes / no and choice, and 0x300xx for the menus. Kind 0x12 (op 0x69) is read from the decompile only.

| op | bytes | semantics |
|---|---|---|
| 0x57 ScriptEnd | — | frame words 4..6 = (4, 0, 0) |
| 0x66 CallEvent | `_, mask, event s16, script s16` | mask bits 0 / 1 make the operands indirect (work area as `ReadScriptVariableParamsOfShort`); frame words 7..10 = (1, `EventIDToIndex(event)`, script, 0). An unknown event gives index −1 |
| 0x67 WaitForEvent | `value s32` | wait kind 2 |
| 0x32 WaitTrigger | `trigger s16` | wait kind 1 |
| 0x2a SetFade | `a, b, r, g, b, a, frames s16, wait` | `FieldClass::SetFade(a, b, 0xRRGGBBAA, frames)`; *wait* ≠ 0 → wait kind 3 |
| 0x2b SetBGColor | `r, g, b, frames s8` | FC+0x38 = 0xRRGGBBff, FC+0x3c = 2·frames; always waits (kind 0xc) |
| 0x2c ScreenShake | shake parameters | `ScriptShake(op)`; waits (kind 0xe) when FC+0xdaa0 = 1 afterwards |
| 0x34 BGMFade | `kind, wait, frames s16` | `BGMFadeSet(kind, frames)`; *wait* → wait kind 0xb with value *frames* |
| 0x35 PlayBGM | `indirect, id s16` | id < 100: `ReserveBGM(id)` and FC+0xdc58 = id (the map's current BGM, `GetMapData(7)`); **ids ≥ 100 do nothing** |
| 0x36 PlaySE / 0x75 PlayJingle | `indirect, id s16` | `ReserveSE(id)` / `ReserveJINGLE(id)` |
| 0x37 StopBGM | — | FC+0xdc58 = 0, `ReserveBGM(0)` |
| 0x38 PlaySEDefault | — | `ReserveSE(0)` |
| 0x39 / 0x3a | `byte` | FC+0xae8 / +0xad0 = byte: map-header fields `GetMapData(8)` / `GetMapData(1)`. `LoadMap` restores both, and the BGM, from their +4 copies |

## Dialog and menu ops (ARM 2026-09-30, HIGH)

Model: `ffd/field/dialog_ops.py` `run_dialog_op`. Verified by `tools/field_oracle.py` family `dialog`, with `MoveScript` native. The message and menu machinery is recorded as hooks with their arguments, including the stack arguments. That machinery is `SetMessage`, `ScriptSentence`, `SetMessageYesNo` / `SetMessageDiverge` / `SetDivergeInfo` / `SetDivergeParam` / `StartMessageSelect`, `DelTrigger`, the menus and the script buttons.

- 400 random cases, 0 mismatches, 9 mutants caught;
- **every distinct retail op of these codes (2 587)**, 0 mismatches;
- 250 vectors in `tests/fixtures/field_dialog_vectors.json`.

Waits use the script frame's words 11..16 ("Flow, wait and audio ops"). Unlike the flow ops, these set word 16 to 1, except `ScriptSentence`'s wait.

| op | bytes | semantics |
|---|---|---|
| 0x00 SetMessage | `msg s16, b3, arg s16, b6, b7` | `SetMessage(~b6>>4 & 1, msg, ~b6>>3 & 1, arg, b3>>1, 1<<(b7/3) \| 0x10<<(b7%3), (b6>>3 & 4) \| (b6 & 3), b3 == 0, b6>>2 & 1)`; b6 bit 6 → wait kind 8 (mode 0x20100) |
| 0x01 ScriptSentence | sentence data | `ScriptSentence(op)`; if it returns a sentence whose byte +0x44 has bit 0 set → wait kind 9 |
| 0x02 ShowMapName | `set, id s16` | *set* ≠ 0 → the **map-name id** FC+0x5b4 = id (saved at record 0x2af9, `saves.md`); FC byte 0x5b1 (show the map name) = 1. Formerly "SetScrollMode" |
| 0x30 SetSkipMode | `on` | FC byte 0x5b0 (message skip mode) = on ≠ 0 |
| 0x31 ResetMessageMode | — | FC bytes 0x5b0 and 0x5b1 = 0; `SetMessageNextMode(0)` |
| 0x3b YesNoDialog | `msg s16, flags, no s16` | `SetMessageYesNo(f & 1, msg, f>>2 & 1)`, `SetDivergeInfo(0, f>>1 & 1, 2, f>>3 & 1)`, `SetDivergeParam` (0, 0, next block), (1, 0, *no*), (2, 0, *no*), `StartMessageSelect`, `DelTrigger(−1)`; wait kind 4, **mode 0x20101** |
| 0x3c MultiChoiceDialog | `flags, n, n × (value s16, block s16)` | `SetMessageDiverge(f & 1)`, `SetDivergeInfo(1, 0, n, f>>1 & 1)`, one `SetDivergeParam(i, value, block)` per choice, then (n, −1, next block) as the cancel entry, `StartMessageSelect`, `DelTrigger(−1)`; wait kind 5, mode 0x20101 |
| 0x16 / 0x51 / 0xaa | — | party menu / item bag / special menu: wait kind 0x14 with mode 0x30001 / 0x30005 / 0x30007 |
| 0x6c NameInput | `a s16, b s16, c, d` | `SetMenuNameInput(a, b, c, d)`; wait kind 0x14, mode 0x30003 |
| 0x76 ShowHelpDialog | `flag, a, b` | `MenuClass::SetHelpDialog(a, b, flag ≠ 0)`; wait kind 0x14, mode 0x30004 |
| 0x54 WaitBattle | — | frame words 14..16 = (1, 0x100000, 1): mode 0x100000, **no wait kind** |
| 0x77 OpenTextBox | `alt` | FC+0xfca8 = 0; wait kind 0x16 (mode 0x20100), or kind 0x17 (mode 0x60000) when *alt* ≠ 0 |
| 0x78 WaitMessage | `alt` | only while `IsMessageActive`: wait kind 8 (mode 0x20100), or 0x17 (mode 0x60001) when *alt* ≠ 0 |
| 0xa0 AddButton | `id, bank, msg s16, x, y, w, h s16, b13, b14` | `AddScriptButton(id, GetMessageData(bank, msg), x, y, w, h, b13 ≠ 0, b14 ≠ 0)` |
| 0xa1 RemoveButton | `id` | `RemoveScriptButton(id)` |

Retail: 0x00 × 7 577 (1 523 distinct), 0x01 × 763, 0x3b × 414, 0x3c × 86, the menus a few times each.

## Party-data ops (ARM 2026-09-30, HIGH)

Model: `ffd/field/party_data_ops.py` `run_pdata_op`. Verified by `tools/field_oracle.py` family `pdata`, with `MoveScript`, `MargePartyData` / `MargeItem` / `SortItem` / `QuickSort` / `MenuClass::CalcSortValue`, `Get/SetMemory` and `SetEncountEffect` all native. `SetMemberEquipStatus(member)` is recorded as a hook. The `.so` tables `g_NormalItemSortOrderTable` and `s_EncountEffect*` are overwritten with synthetic values, so they are inputs.

- 450 random cases, 0 mismatches, 11 mutants caught (1 more is equivalent);
- the 10 distinct retail ops × 6 states, 0 mismatches;
- 120 vectors in `tests/fixtures/field_pdata_vectors.json`.

| op | bytes | semantics |
|---|---|---|
| 0x6f MergePartyData | — | `MargePartyData`, when the parties reunite (see below). Retail: once |
| 0x7b SetPartyMemory | `flags, index, value s16` | Recollect's memory counters GameClass+0x4deb4 + 4·i (saved at record 0x16c3). Bit 3: *value* indirect. Bit 0: counters 0..4; otherwise *index* (bit 2: indirect). Bit 1: absolute; otherwise relative. Memory = clamp(memory + Δ, **10, 255**). Each counter set re-runs `SetMemberEquipStatus` for members 0..7. Retail: 6 uses, all "set to 10" |
| 0xab | `mask, member s16, value s16` | member +0x58 = value (saved at record 0x17aa); no bounds check. No retail use |
| 0x74 SetEncountEffect | `effect, s16` | FieldClass+0xfb8c = effect, +0xfb90 = 0, +0xfb94 = ⌊3·times[effect] / 2⌋ (rounded towards 0), +0xfb98 = fade start, +0xfb9c = flags, +0xfba0 = 0, from the 4-entry `.so` tables. **The s16 operand is read and ignored** (both overloads are the same machine code). Retail: effects 2 and 3 |

### MergePartyData (op 0x6f)

1. **Gil:** bag 0's gil = min(gil₀ + gil₁ + gil₂ as 32-bit, 99 999 999); bags 1 and 2 get 0.
2. **Items:** `MargeItem` makes bag 0 the bag in use, then adds every quantity of bags 1 and 2 into bag 0, clamped to 0..99. Items of type 0x19 are not stored. Bags 1 and 2 are emptied.
3. **Sorting:** all three bags are rebuilt by `SortItem`, described below.
4. **Learned tables:** bag 0's magic-learned and ability-learned tables are OR-ed with bags 1 and 2's; theirs are cleared.

**`SortItem(bag)`** rebuilds the bag's slot list from its quantities alone.

1. Each item with a quantity > 0 and type < 0x19 goes in. Items of any other type get quantity 0.
2. The items are sorted ascending by a signed 64-bit key:
   `(id | type << 52) + class + (row << 60) + CalcSortValue(item, 0, 100) · 0x400`.
   - **row**: the low 4 bits of (4 for types 1..14, 5 for types 0x10..0x17, else 3) − the sort mode GameClass+0x21420, taken mod 3 as C does.
   - **class** (type 0 only): 3, or 1 for flag 8, 0 for flag 1, 2 for flag 0x200, each × 2⁴⁰. Later rules win.
   - **`CalcSortValue`**:
     - types 1..23: s16 +0x38 · 0x100 + s16 +0x3a;
     - other types: `g_NormalItemSortOrderTable[category +0x18] << 8`, or 0xffff when the category is ≥ 18.
3. The rest of the list is zeroed.

`QuickSort` leaves its work stack in GameClass+0x199c0..+0x19ec3 (scratch). The key slots GameClass+0x185c0 + 8·i are left at 0x7fffffff by the last (empty) bag.

## Hypotheses / open

- Choice option *value* = message id of the choice line (works in practice; the real text source unconfirmed).
- Within cutscene ops: pose rendering (0x40-0x44), jump arcs (0x30/0x32 approximated as walks), anim-frequency semantics, chara flags 0x100/0x200/0x8/0x10, command 0x91, exact 0x32 tick rate, `GetReferenceParty/Event` sub-queries (0x101 uses target-5 type-1 and target-6 — stubbed).
- ~~`0x50 ScriptEncount` operand layout~~ **DECODED 2026-06-10** (`FieldClass::ScriptEncount` c:120371): seven (indirect-flag u8, BE u16) pairs at offsets (1,2),(4,5),(7,8),(10,0xb),(0xd,0xe),(0x10,0x11),(0x13,0x14) = formation id, battle-bg id, bg variant, **forced initiative** 1–3 (flag table DAT_00418f94 = {1, 2, 4} → start_flags bit0 preemptive / bit1 sneak attack / bit2 back attack — **decoded 2026-09-28**), battle BGM, BGM-compare (p4==p5 → "keep BGM" flag), behavior flags (bit0 **clear** → start_flags bit4 = **escape forbidden**; bit1 → BC+0x7dd4 bit1 = "defeat allowed", no Game Over — 2026-09-28). Implemented in FFSmith (VM pause → formation battle → script resume; result via GetReference target 8). **ARM-verified 2026-09-29** (`tools/handover_oracle.py` family `encount`, `battle_resolution.md` §8.20): the word is read by `GetBuffToWord`, which **sign-extends** (0x8000..0xffff are negative); an indirect operand is **bank-2 variable** *n* (FieldClass+0xe9ac + 4n, `GetReferenceIndex`); `GetReferenceBattle(0, 0, 2) == 1` additionally sets start flags bit3 and BC+0x7dd4 bit3 (a lost battle returns to the field). Still open within 0x50: nothing in the operands (the `bsc.dat` battle scripts they point at are decoded — `battle_scripts.md`). **Retail census done 2026-09-29** (`tools/handover_oracle.py census`, `battle_resolution.md` §8.20.1): there is **one** op 0x50 in the game — common event 257 script 11, all operands indirect (bank-2 vars 0..6); 386 call sites fill bank-2 vars 0..7 with op 0x6B `BulkSetVars` and `CallEvent(0x101)`: 364 forbid escaping, 25 allow defeat, 10 force an initiative, 46 keep the BGM.
- Page register (`+0xe474`): ~~layout~~ (6 pages of banks 1/3/4, see "Variables, flags and references"); what a page *is* (party side? chapter?) is still open; `0x32` wait timing; fade/palette ops. ~~NPC-move op family parameters~~ **DECODED 2026-07-11** (see "NPC auto-wander" above; scripted moves were already decoded 2026-06-11).
