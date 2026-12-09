# Format: Event Scripts

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10 (rev. 2026-09-21: job/ability/JP opcodes; rev. 2026-12-09: field end, menu owners, the unused ops). Parsers: `ffd/events/{opcodes,android,mobile}.py`. Execution semantics: `Engine/docs/systems/event_vm.md` + `scripting.md`. Sources: `FieldClass::MoveScript` (c:125488/139119), `MoveEventScript` (c:138937), `ScriptIf` (c:134322); Mobile: the jar's dispatcher `i.b([B[I)V` = `class_10.method_482` (2026-10-05; the earlier citation `class_16.method_785` is the battle-script VM — contradictions #56). Mobile opcode table: `ffd/mobile/events.py`, deltas `mobile_runtime.md` §5.*

## Operand layout spec — machine-readable (started 2026-12-08)

`ffd/events/layouts.py` is the byte-exact operand description editors and
runtimes consume; the `fmt` strings in `opcodes.py` stay advisory. A layout
is chosen by opcode, packet length and optional mode-byte conditions, and
every operand byte must belong to a named field (`check_variant`). Roles:
`value`, `mode`, `indirect` (flag making another field a bank-2 variable
index), `block` (jump target inside the event) and `unread` (never read by
`MoveScript`). Evidence per variant: `corpus`, `decompile`, `arm`.
Coverage is tracked by FFArchitect's decode census; tier A (operand-less
commands, 16,309 of 166,863 retail packets) is in. Correction found on the
way: 0x69 WaitEntityAction has no operand (advisory fmt said `B`).

0.43.5 adds repeated items (`Repeat`: a one-byte `count` field in the head,
fixed-size items after it) and tier B: 0x04, 0x07, 0x08, 0x35, 0x36, 0x75,
0x66 and 0x68, every variant including indirect forms. Mask bits a handler
never tests are named `unread` (decompile). Two observations (MEDIUM until an
ARM mutation check): 0x66 byte 1 is 0 or 1 in retail (1.2.0: 2,008 / 7,418)
but neither `MoveScript` nor `MoveEventScript` reads it; 0x68 copies its
command bytes into the actor's 32-entry buffer without a bound (retail
maximum 32), and a count of 0 still calls `SetCharaEventActionStart`.

0.43.6 adds tier C: 0x3f Jump and 0x40 RandomJump (role `block`). Branch
range (decompile, `MoveEventScript`, HIGH): after a jump the line is
compared with the event's block count, so a destination **at or past the
count ends the script** (retail 1.2.0: 128 of 5,728 Jumps target exactly the
count; none go past it or below 0); a negative destination passes that
check and indexes the command table out of bounds on the next step. Every
retail backward Jump loops over at least one waiting, calling, ending or
conditional command (803 of 803), consistent with the scheduler running a
script until it yields.

0.43.7 adds optional bytes (`Optional`: bytes present in the bit order of a
selector byte) and the actor layouts 0x20, 0x5a and 0x7a (decompile +
census, MEDIUM where noted). Findings: 0x20 and 0x5a do not null-check the
actor `GetCharaOfEventID` returns (a missing actor dereferences null; 0x7a
checks and prints `chara_param_change`); 0x20's height operand only reaches
the script work area, because `SetCharaPosition(chara, layer, x, y, facing)`
takes four values and zeroes the height. Corrected advisory formats: 0x20 has
8 operand bytes (was 9), 0x7a is `BBL*` (byte, byte, descriptor u32, optional
bytes).

0.43.8 adds 0x02, 0x2f, 0x27, 0x43 and 0x64. Findings (decompile, HIGH
unless noted): 0x2f does not clip its rectangle (cells past the map edge
write outside the layer; a negative layer indexes out of bounds) and never
reads byte 3, which retail sets to 0 or 1 (1,783 / 834); 0x27's mode indexes
the 7-entry `s_PalatteModes` table, and its last byte is `SetPaletteChange`'s
seventh (bool) parameter (MEDIUM: the decompile shows six arguments); every
retail 0x02 (583 in 1.2.0) has byte 1 = 0, so none sets a map name.

0.43.9 adds fifteen dialog, menu, flow and state commands whose semantics the
ARM families already verified (0x16, 0x26, 0x30, 0x39, 0x3a, 0x5e, 0x6c,
0x6e, 0x70, 0x74, 0x76, 0x77, 0x78, 0xa0, 0xa1). New from the census: retail
0x30 and 0x3a packets are 3 bytes (a trailing byte never read), 0x16's byte
is always 1 and never read, and 0x74's word is read and discarded. The only
indirect 0x5e in retail is common-event code reading bank-2 variables 10–13
(15 packets in 1.2.0).

0.43.10 adds 0x28, 0x2e, 0x61, 0x72 and 0x79 (decompile + census). 0x2e
writes fixed-point steps to tile-animation record FC+0xdba8 + 0x30·n ((s8)
whole << 12 | fraction << 4) without checking n; 0x79 copies a message into
the name of member record n (GameClass+0x1a180 + 0x4c4·n) without checking
n. What remains without a layout: 0x25 AddEffect, 0x01 ScriptSentence, 0x96
SetScreenFilter, 0x2c ScreenShake (four lengths) and 0x4f OpenShop.

0.43.11 adds those five, so every retail opcode FFArchitect did not already
edit with its own schema has a layout (advisory fmt of 0x25 corrected to 16
operand bytes). 0x25 has four variants: a mode byte of 0 makes that side an
actor whose Y word is read and ignored (decompile; `AddEffect`'s side flags
are effects.md §2.2, ARM). 0x2c is 14 bytes plus one actor id per count
(retail counts 0, 1, 3, 22); its byte 12 goes to shake record +8, which no
documented routine reads (MEDIUM). 0.43.12 adds the 37 opcodes FFArchitect already edited, transcribed
from the ARM-verified models (dialog, flow, vmop, prog, op, party, side,
pdata, if, sched, handover). **Every retail event packet of Android 1.2.0
(166,863) now matches a layout that names each of its bytes** (FFArchitect's
retail test `test_every_packet_of_a_described_opcode_matches_its_layout` and
decode census). Evidence per variant is in the layout; bytes marked `unread`
come from the decompile and are listed for an ARM mutation pass. New names
recorded on the way: 0x3d's bytes 2 and 12 only reach the script work area;
0x6d's byte 1 is never read; status, flag and indirect bits a handler never
tests are named `unread`.

**ARM pass (0.43.13, `tools/layout_oracle.py`, HIGH).** `MoveScript` runs under
emulation on random packets of every variant (natively with the routines that
read the packet: `GetBuffTo*`, `ReadScriptVariableParams*`, `ScriptIf`,
`ScriptShop`, `ScriptShake`, `ScriptSentence`, `ScriptEncount`,
`SetEncountEffect`, `GetCharaOfEventID`, ...; other callees are recorded stubs
compared up to their arity). Result on 1.1.9 and 1.2.0: 98/98 variants — no
`unread` byte is ever loaded, changing an `unread`/`ignored` byte or bit changes
nothing, every other named field is loaded in some case, and a control
mutation is observable. Corrections it forced: four bytes are loaded but
ignored rather than unread (new role `ignored`: 0x25's actor-side Y word,
0x4f's discarded word, 0x6d's byte 1, 0x74's word — passed to
`SetEncountEffect(int, int)`, which ignores it). 0x27's last byte reaches
`SetPaletteChange`'s bool parameter (≠ 0 → 1), and `s_PalatteModes` = (−1, 0,
1, 2, 3, 4, 7) on both libraries — Mobile's mode values.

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

Lives in the map-chunk tail after tile + attribute data. The encounter-area section starts where the tile and attribute data end (`_mobile_true_event_offset`). The NPC section is at the **stored** offset `4 + s32(record[0:4])` — the jar reads it that way (2026-10-05; the earlier "not stored" was wrong, contradictions #58). Per-NPC script tables: `parse_mobile_event_region`; jar-exact: `ffd.mobile.maps.parse_map`.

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
- **`0x1b CameraFollow`** = `SetLookChara(entity)` — pans are camera re-targets. **`0x55 MovePlayer`** = masked 5-word position set. **`0x20 TeleportNPC`** = present-mask + indirection-mask + id/layer/x/y/dir. **`0x21`** = chara visible flag 0x400. **`0x2a SetFade`** = mode, type, RGBA, BE-word duration, block-until-done flag — **mode 0 = fade OUT (to color), mode 1 = fade IN** (HIGH, from script usage: every intro scene opens with mode 1 + duration and ends with mode 0 + wait right before its warp; first implementation had it inverted → permanent black screen, identified during manual validation on 2026-06-11). Fade state must **persist across map changes** (out → warp → in pattern) — engine-side it lives in Host, not the per-map Field.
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

`Equip` / `UnEquip` themselves (what makes them return 0: the slot rules, the bag, a full stack, key items) are `equipment.md` §2–§3 (ARM, 2026-10-13); `ffd.menus.equip.event_equip_result(World.wrap(gc))` plugs them into the model's `equip_result` hook.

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
| 1 | op 0x32 | frames to wait (the scheduler counts it down; "Event scheduler") |
| 2 | op 0x67 | key wait: bank << 24 \| index << 8 \| key mask ("Event scheduler") |
| 3 | op 0x2a | fade |
| 4 | op 0x3b | yes / no |
| 5 | op 0x3c | choice |
| 0xb | op 0x34 | BGM fade frames |
| 0xc | op 0x2b | background colour |
| 0xe | op 0x2c | shake |
| 0x12 | op 0x69 | actor action |
| 0x14 | ops 0x6c / 0xaa | name input, special menu |

Kinds 4, 5, 8, 9, 0x14, 0x16 and 0x17 are verified with the dialog and menu ops below; their next field mode is 0x20101 for yes / no and choice, and 0x300xx for the menus. Kind 0x12 (op 0x69) is read from the decompile only. What ends each kind, and when, is in "Event scheduler" below (ARM).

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
| 0x16 / 0x51 / 0xaa | — | Formation / item bag / World Map: wait kind 0x14 with mode 0x30001 / 0x30005 / 0x30007. 0x30001 opens `MenuInit(7)`: the menu starts on the Formation screen, leaving it shows the main menu and cancelling there closes it (DEC, MEDIUM-HIGH). 0x30007 opens `MenuInit(0x10)`, the World Map ([world_map.md](world_map.md), DEC) |
| 0x6c NameInput | `a s16, b s16, c, d` | `SetMenuNameInput(a, b, c, d)`; wait kind 0x14, mode 0x30003 |
| 0x76 ShowHelpDialog | `flag, a, b` | `MenuClass::SetHelpDialog(a, b, flag ≠ 0)`; wait kind 0x14, mode 0x30004 (`MenuInit(11)`, the Help screen: `help.md` — flag ≠ 0 opens the column list from column 0, flag 0 the page of column *a*; *b*, the page, is stored but never drawn) |
| 0x54 EndField | — | frame words 14..16 = (1, 0x100000, 1): mode 0x100000, **no wait kind**. The field ends in TitleScene ("Field end" under Pause modes). Formerly named "WaitBattle": it starts no battle |
| 0x77 OpenTextBox | `alt` | FC+0xfca8 = 0; wait kind 0x16 (mode 0x20100), or kind 0x17 (mode 0x60000) when *alt* ≠ 0 |
| 0x78 WaitMessage | `alt` | only while `IsMessageActive`: wait kind 8 (mode 0x20100), or 0x17 (mode 0x60001) when *alt* ≠ 0 |
| 0xa0 AddButton | `id, bank, msg s16, x, y, w, h s16, b13, b14` | `AddScriptButton(id, GetMessageData(bank, msg), x, y, w, h, b13 ≠ 0, b14 ≠ 0)` — *select*, *follow* (the buttons: `maps.md` "The field HUD", 0.38.0) |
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

## Event scheduler (ARM 2026-09-30, HIGH)

Model: `ffd/field/scheduler.py` (+ `scheduler_ops.py` for the op dispatch of whole-event runs).
Verified by `tools/event_oracle.py` family `sched`: synthetic maps of map + common events run
for 2–8 field frames with **every** scheduler routine and `MoveScript` native — 800 cached
cases + 217 vectors (`tests/fixtures/field_sched_vectors.json`, `fforacle.field.sched/1`), 0
mismatches; 13 planted model mutants all caught. Retail whole-event runs: "Retail validation"
below. Contract for FFSeraph: `docs/development/contract_ffseraph_event_vm.md`.

### Data

* **Events.** Map events are indices 0 .. n−1 (FC+0xf3d8 = n), the common events (map 10000,
  FC+0xf3f8 of them) follow. Event *i* has its 0x40-byte header copy, its command list and:
* **a record stack** of 10 slots (FC+0xf418 / count +0xf420); a record is 7 words: 0 *live*
  (1 while on the stack, 0 once popped), 1 *root* (the owning event), 2 *common* (event ≥ n),
  3 *state*, 4 *parallel*, 5 *event* (whose commands run — differs from the root inside a
  call), 6 *line* (command index). Push beyond 10 is refused with a print;
* **a wait record** (FC+0xf3d0): index, kind, value — one per root, so a wait inside a called
  event suspends the whole call chain.
* **The trigger queue** FC+0xf2cc: ≤ 32 (type, parameter) pairs, shared by everything.

### One field frame

`SceneMain` → (mode change pending: `UpdateMode`) → the family's routine (pause modes: see
"Pause modes") → in a **main** mode `ModeMain`, which runs **`MoveMainProcess`** first and then
the main sub-mode. `MoveMainProcess`, in this order (ARM, family `frame`):

1. `CheckRangeEvent` — for each **map** event with boot condition 6/7/8 whose header layer
   (+0x2e) is the player's, which appears, and whose rect (+2..+5) holds the player's cell:
   add `range_in_always` (0x1c, id); plus `range_in_trigger` (0x1b) when a player step just
   ended; plus `range_in_select` (0x1d) when the select key (`KeyTrigger(0x100020)`) was
   pressed this frame. "A step just ended" is `IsPlayerMoveEnd` = `CheckTrigger(player_move_end
   0x13, 0)`: the trigger `MoveChara` queued **in the previous frame**;
2. **`MoveEvent()`** — `UpdateEventAppear` (show / hide every chara event's chara by its appear
   block), then `MoveEvent(i, sync)` for every event i in index order, **map events first,
   then commons**, stopping before the next event as soon as a field-mode change of another
   family is pending. `sync` starts true and is passed from event to event;
3. **the trigger queue is emptied** (entries removed from the end: only the count drops, the
   pairs stay in memory); byte FC+0xfc21 = 0;
4. `MoveChara` — the chara producers; it queues `player_move_end` (0x13) when the player's step
   ends, which `MovePlayer` sees this frame and `CheckRangeEvent` / `MoveEvent` the next;
5. the bank-5 countdowns: special 5 (FC+0xe468) −1 and special 7 (FC+0xe46c) −1 every frame;
   while special 7 is still running (it was > 0 and is not 0 now) the frame counter FC+0xfbd0
   is reset to 0;
6. `MoveMessage`, `MoveSentence`; the **map name** (byte FC+0x5b1) closes on the map-name key
   (`KeyTrigger(0xdf0174)`) or, on a frame whose step ended, when variable 0:[field_constant
   0x2f] (the step counter, retail var 16) equals field_constant byte 0x87;
7. `MoveShake`, **`MoveTimer`**, `MoveScroll`, `MoveFar`, `MoveBGLayerAnime`, the projection
   (3D mode when FC+0xaf0 = 1), `MoveFade`, `MoveEffect`, `PaletteExec`; in 3D mode also
   `MoveOblique` / `MoveMapZoom` / `MoveMiniMap` (FC+0xf8c4 ← the current layer's word);
   `MenuWidget::Update`, `SyncScriptButton` — their triggers are for the next frame;
8. the soft **system-menu buttons** (menu FC+0xfbe8, save FC+0xfbf0): hidden while a
   synchronous event runs (`CheckSyncEventActive`: some event's bottom record is live and
   synchronous) or a mode change is pending, or while the player cannot move
   (`IsMovePlayerActive`: the player chara has no action running (word 0x11 < word 0x1a), is
   not in state 4, and none of the above). Otherwise the menu button shows once FC+0xfbd0 > 15
   and the countdown FC+0xfc10 has run out (reset to 5 while menus are disabled), and **the
   save button shows when `IsSaveMenuEnabled`** — which **runs the save common event every such
   frame** (not while the map name is up; not at all when bytes FC+0xdc36 and +0xdc31 are both
   set); a shown button fades in by 0x20 per frame up to 200;
9. **the suspend save**: on the first frame the player can move with menus enabled
   (GameClass+0x3447c bit 0) after a map load (`LoadMap` clears byte FC+0xfc23),
   `GameClass::SaveSuspendData` writes the suspend slot — not in story bank 0xe, not in E3
   mode — and the byte is set (`saves.md` "Suspend record");
10. FC+0xfbd0 += 1.

Then `ModeMain`: 0x21000 → next 0x100000 (title); `main_select` (0x20101) runs
`MoveMessageSelect` and returns to `main_main` when the selection ends; **`main_main`
(0x20000) runs `MovePlayer`**; `main_wait` (0x20100) returns to `main_main` once
`IsRootEventWait(mode param)` is false (unless a mode of another family is pending);
FC+0xc34 += 1. `SceneMain` finishes the frame (mini-map switch, counters; "Pause modes").

So a trigger produced after MoveEvent is visible to the next frame's MoveEvent only; one
produced before it (range triggers, the previous frame's `player_move_end`, injected
pause-end / battle-end / resume triggers) is visible in the same frame. **A trigger is never
consumed by a match**: every waiter and every start check of that pass sees it; the whole
queue is dropped after the pass. Model `ffd/field/frame.py`; verified whole frames
(`SceneMain` native through every main and pause mode, drawing / widgets / charas stubbed):
0 mismatches, 12 mutants caught; `tests/fixtures/field_frame_vectors.json`.

### MoveEvent(i, sync)

1. **Start.** Unless byte FC+0xdc35 is set: `CheckStartEvent(i)` — false when the event's bottom
   slot is live; boot 1 / 2 / 3 / 6 / 7 / 8 need the trigger (0x1e / 0x19 / 0x1a / 0x1b / 0x1c /
   0x1d, the event's id) in the queue; boot 4 / 5 need the appear block of the **first event
   with the same id** to hold (so two events sharing an id share one condition); boot 0 never
   starts by itself. A start pushes (root i, state 0, parallel = boot 5, event i, line 0).
2. **Pop** the top record (count − 1, live = 0). No record: return `sync` unchanged.
3. A **synchronous** record (parallel 0) popped while `sync` is false is **dropped** (not pushed
   back) and false is returned. Only one synchronous chain runs per pass: every later
   synchronous event is skipped — and its fresh start or its pending record is lost.
4. Loop on the record's state until it yields (also leaving when a scene change is pending —
   a map change or battle: that record is simply gone, the load rebuilds everything):
   * **0 new** → 1;
   * **1 run** → `MoveEventScript`: one command; its return value is the new state (1 go on,
     2 wait, 4 call, 5 end). So a script runs **any number of commands per frame** until it
     waits, calls, ends or jumps past its end;
   * **2 wait requested** → state 3, push the record back, return `sync && parallel`;
   * **3 waiting** → `MoveWait(wait record)`: still waiting → push back, return
     `sync && parallel`; done → (a selection sets the line) state 1, continue *in the same
     frame*;
   * **4 call** → state 1 on the caller's pushed copy, pop the callee (pushed on top) and run it;
   * **5 end** → no record left on the root: return `sync` (an ended chain does not block the
     events after it); else pop the next (the caller's return copy) and continue.

### MoveEventScript (one command)

The frame FC+0xf428 is cleared (words 0/1 = −1, registry = 3 "fall through"), filled with
(event, root, event id, line) and the command runs through `MoveScript`. Then:

* after ops 0x03 / 0x6b (appear bit 2), 0x04 (bits 0–1), 0x06 (bit 5), 0x08 (bit 3), 0x17 / 0x18
  (bit 4), 0x6f / 0x71 (bits 3–4) — when **FC+0xf494** (the OR of the appear slots any loaded
  event uses) has those bits, `UpdateEventAppear` runs at once;
* line ← registry 0: word 6; 1: word 5; 3: line + 1; 4: the command count; 2: unchanged;
* next field mode: when word 14 = 1 and (word 16 = 1 **or the record is synchronous**) →
  `SetNextMode(word 15, word 11 = 1 ? root : 0)` — a parallel event's wait does not change the
  mode unless the op sets the *extra* flag (menus, MovePlayer, battle);
* call (word 7 = 1): push (the caller, now at its next line) then (callee event = word 8, line
  word 9), both with the caller's root and parallel flag → 4. An unknown callee (index −1) is
  not guarded;
* else wait (word 11 = 1): wait record ← (kind word 12, value word 13) → 2;
* else 5 when the line is past the end, else 1. A jump beyond the end ends the script.

### Waits and the triggers that end them

`MoveWait` first lets `UpdateWait` produce a trigger for the self-timed kinds, then scans the
queue for the kind's trigger type; any match ends the wait (the wait record's kind / value are
cleared). Matching by kind:

| kind | set by | ends on trigger | match rule / producer |
|---|---|---|---|
| 1 | 0x32 | `wait_end` (1) | parameter = the root. UpdateWait counts the value down each frame and adds the trigger when it reaches 0: a wait of *n* ≥ 1 frames resumes **n frames after** the frame that set it; n ≤ 0 resumes the next frame |
| 2 | 0x67 | `key_push` (2) | value = bank << 24 \| index << 8 \| key mask: pressed keys ∧ mask (low 8 bits) is **stored in variable (bank, index)**; the wait ends when it is non-zero. UpdateWait calls `SetTriggerKeyPush` (the key producer) |
| 3 | 0x2a | `fade_end` (4) | any |
| 4 / 5 / 6 | 0x3b / 0x3c / item select | `select_end` (7) | any; the frame's registry ← (1, the word FC+0x3ac + 8·parameter, 0): the chosen answer's line |
| 7 | 0x50 | `battle_end` (8) | any (but see "Map load and reload": the battle return reloads the map first) |
| 8 / 9 | messages | `message_end` (9) / `sentence_end` (10) | any |
| 0xa | 0x61 | `connect_end` (0xb) | any |
| 0xb | 0x34 | `bgm_fade_end` (0xc) | counted down like kind 1, then the trigger |
| 0xc | 0x2b | `flash_end` (0xd) | any |
| 0xd | 0x27 | `palette_end` (0xe) | parameter = value; produced by UpdateWait once `IsPaletteChange(value)` is false |
| 0xe | 0x2c | `shake_end` (0xf) | any |
| 0xf / 0x10 | effects | `effect_end` (0x10) / `over_effect_end` (0x11) | 0xf: parameter = value |
| 0x11 | actor move | `actor_move_end` (0x14) | parameter = value |
| 0x12 | 0x69 | `actor_action_all_end` (0x15) | parameter = value; produced by UpdateWait once no chara with id *value* has an active action (chara flag 0x800, action state 4) |
| 0x13 | 0x43 | `oblique` (0x18) | any |
| 0x14 | menus, 0x55 | `menu_pause_end` (0x20) | any |
| 0x15 | 0x72 | `map_zoom_end` (0x21) | any |
| 0x16 / 0x17 | text boxes | 0x23 (BGM stopped, from UpdateWait) / 0x22 (scene pause end) | any |

(The mapping is the binary's `s_WaitTypeToTriggerTypes`; the names are its own trigger-name
table.)

### Where triggers come from

Every place in the binary that queues a trigger (all `AddTrigger` sites, most inlined), with
when it lands relative to the frame's `MoveEvent` (EV "One field frame"): **before** = same
frame's pass sees it; **wait** = inside `MoveWait` / `UpdateWait` during the pass (the same
record sees it at once); **after** = the next frame's pass. The only readers are waits (table
above), `CheckStartEvent` (boot conditions) and `CheckTrigger(0x13, 0)` (`IsPlayerMoveEnd`,
`IsMovePlayerActiveOfTrigger`: range triggers, poison / floor damage).

| type | name | producer | parameter | lands | status |
|---|---|---|---|---|---|
| 1 | wait_end | `UpdateWait` kind 1 countdown | the root | wait | ARM |
| 2 | key_push | `SetTriggerKeyPush` (from `UpdateWait` kind 2) | the key mask | wait | ARM (trigger) |
| 3 | key_trigger | — (`SetTriggerKeyTrigger` has no caller) | | never | DEC |
| 4 / 5 / 6 | fade_end / fade_out_end / fade_in_end | `MoveFade`: a fade finishing adds 5 (out) or 6 (in), **then** 4 | 0 | after | ARM |
| 7 | select_end | `MoveMessageSelect` (`SetTriggerSelectEnd`) | the choice | after | ARM |
| 8 | battle_end | `ModeBattlePause` 0x41000 (then emptied by the reload) | 0 | — | ARM |
| 9 | message_end | `MoveMessage`: the box entering mode 4 (kept) or 0 (closed) | 0 | after | ARM |
| 0xa | sentence_end | `MoveSentence`: every sentence slot idle | 0 | after | ARM |
| 0xb | connect_end | `ModeConnectPause` 0x51000 | 0 | before (first main frame) | ARM |
| 0xc | bgm_fade_end | `UpdateWait` kind 0xb countdown | 0 | wait | ARM |
| 0xd | flash_end | `MoveFade`: the flash countdown FC+0x3c reaching 0 | 0 | after | ARM |
| 0xe | palette_end | `UpdateWait` kind 0xd (`IsPaletteChange` false) | the palette | wait | ARM |
| 0xf | shake_end | `MoveShake` | 0 | after | ARM |
| 0x10 | effect_end | `MoveEffect` / `UpdateEffectsActive` (`SetTriggerEffectEnd`) | the effect record | after | ARM (effects.md) |
| 0x11 | over_effect_end | **no producer** — a kind-0x10 wait could not end. Running all 34 256 distinct retail commands through `MoveScript` (stubs answering 0, then 1) requests kinds 1–5, 7, 8, 0xa–0xd, 0x12–0x14, 0x16, 0x17 and **never 0x10** (kinds whose request depends on state, e.g. 0xe / 0xf, need a running shake / effect, so the scan is not exhaustive) | | never | DEC |
| 0x12 | empty | — | | never | DEC |
| 0x13 | player_move_end | `MoveCharaControl` (the player's step ends; inside `MoveChara`) | 0 | after (and `MovePlayer` same frame) | ARM (timing) |
| 0x14 | actor_move_end | `MoveCharaEvent` (`SetTriggerActorMoveEnd`) | the move id | after | DEC |
| 0x15 | actor_action_all_end | `UpdateWait` kind 0x12 | the chara id | wait | ARM |
| 0x16 / 0x17 | auto_move_end / control_move_end | — | | never | DEC |
| 0x18 | oblique | `MoveOblique` (3D mode only) | 0 | after | ARM |
| 0x19 | active_hit | `MoveCharaActiveHit` (player control) | the blocker's id | after | ARM |
| 0x1a | passive_hit | `MoveCharaPassiveHit` (command / auto-wander steps) | the mover's id | after | ARM |
| 0x1b / 0x1c / 0x1d | range_in_trigger / _always / _select | `CheckRangeEvent` | the event id | before | ARM |
| 0x1e | event_select | `SelectedEvent` (from `MovePlayer`) | the event id | after | ARM |
| 0x1f | resume | `ModeInit` continue (0x10002) | 0 | before | ARM |
| 0x20 | menu_pause_end | `ModeMenuPause` 0x31000 | 0 | before (first main frame) | ARM |
| 0x21 | map_zoom_end | `MoveMapZoom` (3D mode only) | 0 | after | ARM |
| 0x22 | (scene end) | `ModeScenePause` 0x61000 | 0 | before (first main frame) | ARM |
| 0x23 | (BGM stopped) | `UpdateWait` kind 0x16 (`SetTriggerSoundEnd`) | 0 | wait | ARM |

The one DEC producer left is the actor mover (`actor_move_end`): a port queues the trigger when its own implementation of that
routine finishes. The trigger names 0x22 / 0x23 are past the end of the name table (the
overflow print says "empty").

### Fade, flash and shake (ARM 2026-10-01)

How long the screen waits last, frame by frame (`ffd/field/screen.py`; family `screen`: `SetFade`
/ `MoveFade` / `MoveShake` native, 300 vectors `field_screen_vectors.json`, 14 mutants caught).
`MoveShake` and `MoveFade` run after `MoveEvent` (EV "One field frame"), so a trigger they queue
in frame *f* ends the wait in frame *f* + 1.

* **Fade** (op 0x2a → `SetFade(dir, mode, colour, frames)`: FC+0x24 dir, +0x28 mode, +0x2c
  colour only when mode = 0, +0x34 frames, state FC+0x1c = next state +0x20 = 1, counter
  +0x30 = frames for a fade in, else 0). Each frame the state takes the next state; state 1 only
  sets next = 2 — **one frame's delay**; in state 2 a fade **out** counts +0x30 up and at
  *frames* sets next = 3 (held) and queues `fade_out_end` (5) then `fade_end` (4); a fade **in**
  counts down and at 0 clears FC+0x1c..+0x3f (**the flash too**) and queues `fade_in_end` (6)
  then 4. A fade set in frame *f* therefore ends its wait in frame *f* + *frames* + 1. **A fade
  of 0 frames, a negative count or a direction other than 0 / 1 never ends.**
* **Flash** (op 0x2b: FC+0x3c = 2·frames): −1 per frame while positive; reaching 0 queues
  `flash_end` (0xd) — the wait ends 2·frames frames after the op.
* **Shake** (op 0x2c → `ScriptShake`; base FC+0xda70: +0 state −1 off / 0 rising / 1 steady
  / 2 decaying, +4 wave, +0xc phase counter, +0x10 elapsed, +0x14 duration, +0x18 / +0x1c offset
  x / y, +0x20 / +0x24 amplitude, +0x28 / +0x2c period). Each frame the phase counter steps
  (mod 0x7fffffff), the amplitude ramps up over the duration (0), holds (1) or decays (2); the
  wave gives the offset from the phase modulo the period — 0 triangle (quarter period
  `MATH_MAX(1, period / 4)`), 1 `GetSin(phase · 256 / period) · amplitude >> 8`, 2 a parabola
  per half period (`GetParabolaY`, negated in the second half), 3 **random: `GameClass::Rand(2a
  + 1) − a` per axis — two draws from the game's single random stream every frame**, other: the
  old offsets — and the stored offsets are **halved** (toward 0). When *elapsed* reaches a
  non-zero duration a rising shake becomes steady with no end, any other stops (cleared, state
  −1); both queue `shake_end` (0xf). Elapsed counts 0, 1, …, so a shake of duration *d* queues
  its trigger in its (*d* + 1)-th frame. A rising / decaying shake with duration 0 stops at once
  without a trigger; a steady one with duration 0 never ends.

`GetSin` / `GetParabolaY` are presentation tables (synthetic in the vectors, which record their
arguments). The random wave matters beyond the picture: the field, battle and script randomness
(op 0x40, `GetReference` random, the encounter common) share `GetRand`, so a random shake moves
every later roll.

What the screen shows for these — the fade and wipe fills, the flash, the screen filter of op
0x96 (`SetScreenFilter`, a 22-byte block), the encounter transition — is in `maps.md` "Over the
screen (Android)"; the Mobile screen ops (0x2a / 0x2b / 0x2c / 0x2e / 0x74, the palette ops
0x27..0x29 and the 3D ops 0x42 / 0x43 / 0x72 / 0x6e) are in `mobile_graphics.md` §9.

### Oblique, map zoom and the message choice (ARM 2026-10-01)

`ffd/field/screen.py`; family `producers` (`MoveOblique` / `MoveMapZoom` / `MoveMessageSelect`
native, 300 vectors `field_producers_vectors.json`, 7 mutants caught).

* **Oblique** (op 0x43; FC+0xfa00 value, +0xfa04 from, +0xfa08 to, +0xfa0c count, +0xfa10
  frames) and **map zoom** (op 0x72; FC+0xfa14..+0xfa24, same layout) are linear tweens, run
  only in 3D mode (FC+0xaf0 = 1, "One field frame"): while count < frames, count + 1 and the
  value moves by (to − from)·(k + 1) / frames − (to − from)·k / frames (k = the old count
  clamped to 0..frames − 1, truncating division); the step that brings count to frames queues
  `oblique` (0x18) / `map_zoom_end` (0x21). A tween of 0 frames never ends.
* **The message choice** (`main_select` 0x20101, from ops 0x3b / 0x3c): every frame
  `ModeMain` runs `MoveMessageSelect`; once the choice widget (FC+0xfc00) reports state 1 and
  confirmed **and the choice count FC+0x39c is above 1**, FC+0x398 = the chosen index,
  `select_end` (7, index) is queued, `SetMessageNextMode(0)`, `ResetSystemMenuState`, and the
  field returns to `main_main`. With fewer than two entries the choice never confirms.

### The message box (ARM 2026-10-01)

`FieldClass::MoveMessage`, once per frame after `MoveEvent` (`ffd/field/message.py`; family
`message`: native with key / touch answered per frame and `strlen` over the line strings, 300
vectors `field_message_vectors.json`, 14 mutants caught). FieldClass words: +0x340 mode,
+0x344 next mode, +0x348 style, +0x34c flags, +0x354 page, +0x358 lines, +0x35c characters,
+0x360 frames in the mode, +0x364 auto-close count, +0x36c line count, +0x370 the lines.

Modes: **0 closed · 1 typing · 2 turning the page · 3 waiting · 4 finished but kept · 5 auto-close
countdown**. A change of mode takes effect at the start of the next call (leaving mode 2 also
advances the page; in the paged style it shows the next page's lines at once) and resets the
frame count; **entering 4 or 0 queues `message_end` (9)** — entering 0 also clears flag 8. Then,
by mode:

* **3 (waiting)** — with flag 8, a box on its last page goes straight to 4. Otherwise it advances
  when its frame count has reached field_constant 0x6c (retail 2) **and** the confirm keys
  (`KeyTrigger(0x1f03fe)`) or a tap were pressed — or without any key when **flag 4 is clear**;
  with flag 1 a page that is not the last turns even before that. Advancing: more pages → 2;
  last page with an auto-close count (+0x364, op 0x00's argument) → 5; else **flag 2 → 0
  (close), no flag 2 → 4 (keep)**. It also sets the applet's key-injection bit 0x800000 and
  clears the tap.
* **2 (page turn)** — after field_constant 0x6d frames (retail 12): back to 3 in the paged style,
  else to 1.
* **5** — the count runs down; at 0: flag 2 → 0, else 4.
* **1 (typing)** — styles 1 (a line at once), 2 (two characters per frame), 3 (one), 4 (one
  every other frame), the confirm key or a press finishing the line; only reached for styles
  other than the default (field_constant 0x6e). As implemented it re-types the page's last line
  and reaches 3 only on a last or short page.

**Retail uses only the paged default style** (all 7 577 `SetMessage` ops have b3 = 0), so a
retail box goes 3 → (2 → 3 per further page) → 0 / 4, typing never runs, and the flags are
almost always 6 (2 | 4: close at the end, wait for a key). Timing: a message set by an op in
frame *f* accepts a key from frame *f* + 1 (retail); a key in frame *k* closes it at the start of
frame *k* + 1, which queues `message_end`; a script waiting on it (kind 8) runs again in frame
*k* + 2. Each further page adds 12 frames of page turn plus its own key press.

### Sentences (ARM 2026-10-01)

Op 0x01 (`ScriptSentence`) shows a caption in one of 16 **sentence slots**; `MoveSentence` runs
them once per frame after `MoveEvent` (`ffd/field/sentence.py`; family `sentence`: native, key /
press per frame, `_FREE` recorded; 300 vectors `field_sentence_vectors.json`, 8 mutants
caught). Byte FC+0x5b8 = sentences active; slot *k* at FC+0x5bc + 0x48·*k*: +0 its index, +4
state, +8 next state, +0xc frames in the state, +0x10 string count, +0x14 fade-in frames,
+0x18 shown frames, +0x1c fade-out frames, +0x44 flags (bit 0 the script waits — op 0x01 then
requests wait kind 9; bit 1 wait for a key; bit 2 fade out); FC+0xa40 + 8·index = its strings.

For every slot with a state: a new state takes effect (entering **0 frees the slot's strings**)
and restarts the frame count; the count steps; **1** (fading in) → 2 after the fade-in frames;
**2** (shown) → after the shown frames, or with flag bit 1 on the confirm keys / a press, to 3
when flag bit 2 is set, else straight to 0; **3** (fading out) → 0 after the fade-out frames.
A slot that enters 0 still counts as busy in that frame, so the
first frame in which **every** slot is idle (while the system is active) is the one after the last
slot closed; then everything is reset (slots cleared,
indices restored, FC+0x5b8 = 0) and **`sentence_end` (0xa)** is queued — one trigger for all
slots, so a script waiting on a sentence resumes only when the last caption has gone. A slot
with a fade or shown count of 0 never leaves that state. Retail: op 0x01 × 763.

The setup — `ScriptSentence`'s bytes, the slot's other words (mode, alignment, spacing, the box,
the colours), the wrapped lines, the inits and releases and `IsSentenceActive` — is
`text_layout.md` §5 "A new sentence" (ARM, `tools/text_oracle.py` family `script`, 0.37.0); a slot
stores its lines under its number but is freed under its index word +0. Mobile's five text boxes
(`class_10.method_322` and the same state machine inline in `method_180`) are §7 there.

### Boot conditions (the binary's names)

| boot | name | starts when | retail events (first group) |
|---|---|---|---|
| 0 | call_only | never (CallEvent / engine calls) | 1 708 |
| 1 | select | `event_select` (0x1e, id): the player confirms facing it (`SelectedEvent`) | 1 842 |
| 2 | **active_hit** | `active_hit` (0x19, id): the **player** walks into this event's chara (`MoveCharaActiveHit`, from `MoveCharaControl`: `CheckMovePass` answers 2 = blocked by a chara; the first chara with flag 0x800 on the target cell, not in state +0x78 = 1/2/4/7/8, **with an action running** (+0x44 < +0x68, `IsCharaActionActive`)) | **0** |
| 3 | **passive_hit** | `passive_hit` (0x1a, id of the *mover*): this event's chara, moving by a script command (`SetNextCharaCommand`) or auto-wander (`MoveCharaAuto`), is blocked by the **player** (`MoveCharaPassiveHit`: blocked by a chara, the first chara with flag 0x800 on the target cell is the player chara (FC+0x9a68) and its state +0x78 = 1) | 20 (all chara events) |
| 4 | auto | its appear block holds (checked every frame; restarts after it ends while it still holds) | 704 |
| 5 | parallel | same, and runs as a parallel record | 187 |
| 6 | range_in_trigger | `range_in_trigger` (0x1b): a step ends inside its rect | 2 268 |
| 7 | range_in_always | `range_in_always` (0x1c): **every frame** the player stands inside (fires on load) | 318 |
| 8 | range_in_select | `range_in_select` (0x1d): select pressed inside | 23 |

**Selecting (boot 1, ARM 2026-09-30, `ffd/field/select.py`, family `select`: 300 vectors
`field_select_vectors.json`, 9 mutants caught).** `SelectedEvent(player)` takes the cell in front
of the player (facing = chara word 0x17); if that cell's flags have bit 5 (a counter — the
attribute plane's effect flags when the layer has one, else the chip's `capk` flags; flags 1
outside the map) it reaches one cell further (wrapping by the layer's flags). The **first map
event** whose area holds that cell on the player's layer and whose appear block holds gets
`event_select` (a chara event occupies the 1×1 cell its chara is moving to, `GetAfterPosition`;
others their header rect). Its chara then turns to face the player when chara flag bit 0 is set
and bit 8 is not (+0x64 ← +0x60 ← toward the player: vertical when dx = 0 or |dx| ≤ |dy|).

Boot 2 / 3 are engine capability; retail uses only 3. The trigger *consumption* is ARM (family
`sched`, injected triggers) and so are **the two producers** (`ffd/field/hits.py`, family
`hits`: `MoveCharaActiveHit` / `MoveCharaPassiveHit` native, `CheckMovePass` — the collision
answer — stubbed; 300 vectors `field_hits_vectors.json`, 10 mutants caught). Deciding *when*
they are called (player control, command and auto-wander movement) and what `CheckMovePass`
answers is the actor / collision side.

### Common events that run by themselves

In retail map 10000, **0x102** (boot 4, needs flag 0:7 set), **0x106** (boot 4, needs flag
0:2 clear — the random-encounter roll), 0x109 (boot 4, flag 0:3), 0x10b (boot 4, flag 0:4
clear), 0x112 (boot 4, flag 0:6) are **auto** (synchronous) commons; **0x105** (boot 5, flag
0:0 clear), **0x110** and **0x118** (boot 5, always) are **parallel**. They are ordinary
events with indices after the map's: created by the map load (their tables are shared, never
reloaded), started by the same rules every frame, run *after* every map event in the pass (so
a waiting synchronous map event blocks — and drops — the auto commons that frame), and wiped
with everything else by a map load or reload. A parallel common keeps running beside a waiting
synchronous event; its waits never change the field mode unless the op sets *extra*.

### Commons the engine calls

Besides the per-frame pass, engine code runs commons **synchronously, from inside its own
call**: `CallCommonEvent(id)` pushes a fresh record on that common's stack (on top of whatever
it already runs — no active check; parallel iff boot 5), then `MoveEvent(i, sync = true)`
runs it at once (its own start check first, so an auto / parallel common whose conditions hold
is pushed a second time). The event runs until it waits or ends; **a waiting record stays on
its stack** and the normal pass resumes it later. The caller then reads **bank-2 variable 0**
(FC+0xe9ac) as the result. Ids are `field_constant.dat` word 0x0c (0x100 in retail, read
through FC+0xfbc0) OR a byte of `field_constant.dat` (read through GameClass+0x44c90 — the same
buffer; `field_constant.md` §2.2):

| engine call | common | caller (ARM) | result used as |
|---|---|---|---|
| `IsSaveEnabled` | [0x1d] | `IsSaveMenuEnabled` / `IsSaveMenuVisible` (disabled outright when bytes FC+0xdc36 and +0xdc31 are both set), `MenuClass::DrawMainMenu`, `DrawMenuItem`, `IsSelect`, `IsItemSelect`, `MenuSelectFunc` | `== 1` → the save entry is enabled |
| `IsDiseaseDamageEnabled` | [0x21] | `MovePlayer` (after a step: poison damage), `MovePlayerOfTrigger`, `DrawMainProcess`, `DrawMoveTriggerDamage` (the red flash) | `== 1` → poison hurts on the field |
| `GetPassFlagsOfControl(chara, dir)` | [0x1c] | player movement | `raw | (raw & ~R & 0xf) << 4`, `raw` = `GetPassFlags(chara, layer, x, y, dir)`; `dir` 0 = the first held of keys 0x20004 → 1, 0x80100 → 2, 0x10010 → 4, 0x40040 → 8 |
| `CallItemEvent(n)` | [0x18] run, then [0x17] **pushed only** | `MenuClass::UseItem`: `n` = item data u16 +0x1a − 1 (when non-zero) | flag 0:[0x23] and flag 0:([0x25] + n) are set first |
| `GetResultCommonEvent(id)` / `CheckResultCommonEvent(id)` (`== 1`) / `ExecuteCommonEvent(id)` | any | only `GetPassFlagsOfControl`; the other two have no caller in the binary | |

A port must keep these as **real event runs with side effects**, not as pure queries: the save
and poison checks run from draw and menu code (so several times per frame), each run pushes a
record, runs commands and may leave the common waiting. Verified: `tools/event_oracle.py`
family `calls` (every engine call above before a frame's pass; the two pointers get separate
synthetic buffers so each read is pinned to the pointer it goes through) — 0 mismatches, 12 / 12 mutants caught; `tests/fixtures/field_calls_vectors.json`.

### Timing

One pass per field frame, only while the field is in a **main** mode (0x2xxxx): the pause
modes (menu 0x3, battle 0x4, connect 0x5, scene 0x6) and GameClass dialogs / menus / saves
run instead of the field and nothing of the above advances. Deterministic rules:

* kind-1 / kind-0xb waits count **frames** (above);
* **the script timer** (op 0x06, FC+4, flags FC byte 0) moves one tick per frame while bit 1
  (shown) and bit 0 (running) are set: +1 when bit 2 is set, else −1, clamped to
  [0, `field_constant.dat` long 0x5f]; reaching 0 or the maximum clears bit 0. Bit 3 (set when
  op 0x06 starts a stopped timer) holds the start for 15 frames (sub-counter FC+8), then sets
  bit 0. Op 0x06, the appear timer slot (a 15-tick window) and `GetReferenceEtc` count **15
  ticks per second**;
* the game loop runs at most one logic frame per 33.3 ms (`MainScene::Run`, a 30 Hz cap) with
  one `MainFunc` per display frame — so on a device the 15-per-second constants run about
  twice as fast as wall-clock seconds unless the device renders slower. That is presentation
  timing, not event semantics; retail scripts never use op 0x06 or the timer appear slot.
* play time (GameClass+0x1a130) accumulates **milliseconds** in `GameClass::run`, but
  `GetReferenceEtc(0, 3..5)` divides it as 15 per second (no retail use; DEC).

### Retail validation (whole events)

`python tools/event_oracle.py retail --maps 0 --follow 12 --after-battle`: the retail events of a
map plus the commons run natively for N frames; each command's effect is captured (FieldClass
and GameClass before / after `MoveScript`) and the model runs the scheduler, replaying the
captured effect of commands it has no op model for and running the op models for the rest
(checking them against the capture). The environment answers each wait with its trigger one
frame later, returns pause modes at once, and loads the next map's events at a map change
(variables carried, select clears applied). Results 2026-09-30:

* the story corridor **Map 0 → 101 → 100 → 101 → 200 → 1 → 300 → 1 → 300**, the prologue
  battle, the battle return (`init_reload`, "Map load and reload") and 127 frames after it:
  **~6 200 commands, 0 scheduler differences**;
* 48 randomly sampled maps (fresh state, 40–60 frames each): **93 006 commands** in 2 448
  frames, 74 113 of them through the op models, **0 scheduler differences**, 0 op mismatches.

**Whole frames** (`--whole`, 2026-10-01): each field frame runs `ModeMain` → `MoveMainProcess`
natively (the save common, the suspend autosave, the map name, the countdowns — "One field
frame"), with the user's own `field_constant.dat` read in memory (`--const`, never copied) and
menus enabled; the model runs `ffd/field/frame.py`. Results: 60 randomly sampled maps (two seeds,
50 frames each) — **145 171 commands** in 2 861 frames, 113 069 through the op models, the
save common (retail 0x10f) running on 32 of them, **one suspend autosave per map on the 49 where
the player gets control**, and the story corridor Map 0 → … → Map 300 with the prologue battle
and its return (7 297 commands): **0 differences**.

Opcode coverage (64 of 88 retail ops verified alone), execution-frequency coverage (68.2 % of
retail op executions) and **whole-event behaviour** (the scheduler and its order, verified on
~99 000 retail command executions; whole frames on ~152 000 more) are tracked separately.

## Chara, event and map references (ARM 2026-09-30, HIGH)

Model: `ffd/field/event_refs.py`; `tools/event_oracle.py` family `evref` (`GetReference` native
with targets 4 / 6 / 0x11): 1 300 cached cases + 300 vectors
(`tests/fixtures/field_evref_vectors.json`), 0 mismatches, 16 mutants caught. Arguments
(p2, type, index); invalid combinations return 0 with one print.

**Target 4 "chara" = a party member record** (GameClass+0x1a180 + 0x4c4·p2, p2 < 24; else a
print):

| type | index → value |
|---|---|
| 0 | 0: s8 +0x30 (the member's id / presence byte) · 1: 0 |
| 1 | 0: s8 +0xc4 + job · 1: job byte +0x34 · 2: s16 +0xec + 2·job |
| 2 | 0: **level** = s8 +0x114 + 1 · 1 +0x1f0 · 2 +0x1f4 · 3 +0x118 · 4 +0x11c · 5 +0x20c · 6 +0x210 · 7 +0x214 · 8 +0x218 · 9 +0x21c · 10 +0x220 · 11 +0x1f8 · 12 +0x200 · 13 +0x208 · 14 +0x204 · 15 +0x1fc · 16 +0x120 (u32 words) |
| 3 | s16 +0x304 + 2·index (index not checked) |
| 4 | 0..4: equipment s16 +0x4e + 2·index |
| 5 | `IsAbilityLearn(member, index)`: the bag-in-use ability table or the member's +0x9c bits (no member check) |
| 6 | 0: `GetMemberNo` — the member's slot 0..7 in the active party side, −1 · 1: u32 +0x134 |
| 7 | 0..4: bit *index* of +0x58 (the word op 0xab sets) |

**Target 6 "event"** (p2 = an event id; the player's id — `field_constant.dat` byte 0x0b,
retail 125 — reads the player chara; an unknown id is not guarded: the original reads the
table at index −1):

| type | index → value |
|---|---|
| 0 | 0 the id · 1 / 2 header +4 / +5 (rect w / h) · **3 the current line** · **5 / 6 the caller's event id / line** · **7 / 8 the root's event id / line** · **4 the event state**: 0 not appearing, 1 idle, 2 moving (chara +0x44 < +0x68), 3 a move just ended (`actor_move_end` with its move id, or `player_move_end` for the player, queued), 4 a live record runs it · 9 chara flags (+0x48; a non-chara event: (header +6 & 3) << 6) · 10 boot condition · 11 header +0x2f (the player: 1). Player: only 0, 4, 9, 11 (else a print) |
| 1 | position of the chara (chara events, the player) or of the header (+2, +3, layer +0x2e, facing 0): 0 packed `x \| y << 8 \| layer << 20` · 1 x · 2 y · 3 layer · 4 facing (+0x60) · 5–8 the packed cell left / up / right / down (±1) · 9–0xc the packed cell one step in direction 0..3 · 0xd–0x10 its x · 0x11–0x14 its y · 0x15 layer = 0 · 0x16 facing ^ 1 (the opposite direction). Moves wrap by the map width / height on layers whose wrap flags (layer record bytes 3 / 4) are set (`ToMoveCellX/Y`) |
| 2 | header +7 (0 = chara event); the player: 0 |
| 3 | the chara's image: 0 chara +0xac · 1 / 2 the image-info words (FC+0x9a78 + 12·image) · 3 chara +0x1c |
| 4 | pass flags: `GetPassFlags(chara, layer, x, y, 0xf)` (the actor side) for index 1 / 2 (layer 0 / 1), 3..10 (one step in direction (i−3) & 3, layer (i−3) >> 2) or else the chara's layer; the value returned is `v & ~(v >> 4) & 0xf` (C shift of v + 15 when negative) |

The info lines (types 0.3/5/6/7/8) know the running command: when the queried event is the
one whose command is executing (frame word 0), they read the running root's stack with the
popped record included (current = the running line, caller = the record below, root = slot 0).

**Target 0x11 "map"** (p2 unused): type 0 — 0 encounter ratio (FC+0xad0), 1 area count
(+0xac0), 2 / 3 battle backgrounds (+0xad8 / +0xae0), 4 the current BGM (+0xdc58), 5 the battle
BGM (+0xae8), **6 the sum of the areas' rate words** (area word 1, 6 words per area at +0xac8),
7 / 8 +0xadc / +0xae4, **9 / 10 / 11 the header copies** of 0 / 4 / 5 (+0xad4 / +0xdc5c /
+0xaec — what `LoadMap` restores); type 1 — 0 byte +0xdc31, 1 byte +0xdc30.

Retail use (op 0x03 / 0x3d operands): event references 2 536 — mostly the player's position
(type 1 index 1 / 2 / 4) and event states (type 0 index 4); chara references ≈ 530 (member id,
job, level, equipment, `GetMemberNo`); map references ≈ 395 (encounter ratio, area sums, BGM).

## Map load and reload (ARM 2026-09-30, HIGH)

Model: `ffd/field/map_load.py`; `tools/event_oracle.py` family `reload` (`UpdateMode` →
`InitInit` and `ModeInit` → `LoadMap` native, the resource work stubbed and recorded): 160
cached cases + 140 vectors (`tests/fixtures/field_reload_vectors.json`), every FieldClass word
outside the chara animation controllers compared, 0 mismatches, 11 of 12 mutants caught (the
12th needs a chara flag the generator now sets). Plus the retail battle return above.

**Entering an init mode.** `SetMapChange(kind, map, layer, x, y, dir, reload, wipe)` stores
the five words at FC+0xc50..+0xc60 and *reload* at +0xc64 and requests mode 0x10000 + kind.
The next `UpdateMode` (family change into 0x1) runs **`InitInit`**: every image slot freed
(image-info words −1, each chara's image index −1, chara flag 0x8000 cleared), the fog colour
(`field_constant.dat` 0xa5..0xa7), oblique (0x9c), zoom (W 0xa3) defaults, select / sentence /
effect / shake / far / BG-animation / screen-filter state, FC+0x340..+0x37f, skip mode.
Charas' ids, positions and states are **not** touched.

**ModeInit** by mode:

| mode | name | clears (all 6 pages) | then |
|---|---|---|---|
| 0x10000 | init_select (a map change) | flags bank 2, variables banks 3 and 2 | LoadMap |
| 0x10001 | init_load (a save) | flags bank 0, variables banks 0 and 2 | LoadMap |
| 0x10002 | init_continue (the suspend save) | flags bank 0, variables banks 0 and 2 | LoadMap, then trigger `resume` (0x1f) |
| 0x10003 | **init_reload** (the battle return) | **variables bank 2 only** | LoadMap |

then byte FC+0xfc22 = 0, **variable 0:[`field_constant` 0x27] (retail var 2) = the mode's low
16 bits** (0 select, 1 load, 2 continue, **3 reload** — how scripts know they came back from a
battle), fade state cleared, `BGMFadeInit`, FC+0xdc14 = −1, next mode main_main (0x20000).

**LoadMap(map, layer, x, y, dir, reload)** — only maps inside `field_constant` [W 0x89, W 0x8b]
(retail 0..9999) load; outside, nothing at all happens (also no event reset). A story-bank
change (FC+0xe464 ≠ GameClass+0x19fe8) reloads the story data first. Then:

| | reload (+0xc64 = 1) | otherwise |
|---|---|---|
| map-name flag, current BGM, battle BGM, encounter ratio (FC+0x5b1, +0xdc58, +0xae8, +0xad0) | **kept** (script overrides survive) | reset from the header copies (+0x5b2, +0xdc5c, +0xaec, +0xad4) |
| charas | **kept** (positions, facing, flags, states); each chara event only reloads its image (`LoadCharaImage`) | `InitChara`; each chara event rebuilt from its header (`InitEventDataOfChara`) |
| player | **kept** where it stood | `InitPlayer(layer, x, y, dir)` — layer −1 = the header's default spot (+0xdc48..+0xdc54) |
| scroll, chip attributes, animations, palette change | rebuilt | rebuilt |
| **event system** | **rebuilt**: new event list (map events re-parsed, commons re-attached), every record stack empty, every wait clear, **the trigger queue emptied** | same |
| FC+0xf494 appear-slot mask | OR-ed with the new events' slots (never cleared) | same |
| byte FC+0xdc35 (no event starts), byte +0xdc36 | 0, 1 (`LoadMapInfo`) | same |
| bank-5 counters 5 / 7, FC+0xfbd0, byte +0xfc23 | 0 | 0 |

So **a battle ends every running script**: `ModeBattlePause` 0x41000 requests
`SetMapChange(3, current map, −1, …, reload)` and adds `battle_end` — and the reload empties
the queue and the stacks. The event that started the battle (common 257 and its caller) does
not resume; the story continues through events whose boot conditions hold afterwards (flags
and variables set before the battle, variable 0:2 = 3, `GetReferenceBattle`). Flags bank 2 and
variables bank 3 (the map-local state) survive a battle, not a map change.

## Pause modes (ARM 2026-09-30, HIGH)

`FieldClass::SceneMain` runs one field frame: a pending mode → `UpdateMode`; `UpdateSoftkey`;
the current family's routine (main 0x2xxxx → `ModeMain`, menu 0x3xxxx, connect 0x5xxxx,
scene 0x6xxxx; init / battle / end elsewhere); the mini-map switch (+0xaf0 ← +0xaf4:
0 → `ReleaseMiniMap`, 1 → `LoadMiniMap`); counters +0xc24, +0xc30, +0xc3c += 1; while byte
+0xc40 is set, +0xc44 counts down and clears it on reaching 0 (or when already ≤ 0).
`UpdateMode` on a family change clears +0xc38 / +0xc3c; entering the **menu** family sets
variable 0:[const 0x28] (retail var 8) = the menu sub-mode (mode & 0xffff); entering
**battle** clears +0xfba8 / +0xfbac.

* **Menu pause** (+0xc38 sub-state, +0xc3c frames since the family change): wait **7
  frames**, then open what the mode names — 0x30000..4 `MenuInit(table[mode & 0xffff])` (a
  `.so` table; an oracle input), 0x30005 / 0x30006 `StartSaveScene(0 / 5)`, 0x30007
  `MenuInit(0x10)` — and go to 0x31000 (0x30100 instead polls `MenuFunc` until it reports
  done). The GameClass menu / save scene runs instead of the field until it closes. **0x31000
  ends it**: flag 0:[const 0x24] (retail flag 5) set, trigger **`menu_pause_end` (0x20)**,
  `SetControlMember(control position)`, +0xc4c = 0, byte +0xc40 = 1, +0xc44 = 0, +0xc48 = 7,
  next mode main_main.
* **Connect pause**: 0x50000 → 0x50001 (`MoveConnect` until it reports done) → 0x51000:
  trigger **`connect_end` (0xb)**; next main_main when FC+0xfbb0 = 0xb, else 0x100000 (title).
* **Scene pause**: 0x60000 / 0x60001 → 0x60100. After 0x60001 it runs `MoveMessage` until the
  message closes; after 0x60000 it waits while the BGM plays, **at most 150 frames** (+0xfca8
  counts); then 0x61000: trigger **0x22**, next main_main.

* **Field end** (**ARM 2026-12-09**, `event_oracle.py --family end`: SceneMain with `ModeEnd`
  native, 550 cases, 0 mismatches; vectors `tests/fixtures/field_end_vectors.json`;
  model `ffd.field.modes.mode_end`): modes 0x100000, 0x100002 and 0x100003 print the change
  and move to 0x101000 with next-param 0. That mode calls `SetWipe(scene[prev & 0xffff], 0, 0)` with the table {1, 1, 1, 2}
  (DAT 0x6f3c8), so every retail path (op 0x54, a connect that ends without 0xb) wipes to main
  function 1, TitleScene. Op 0x55's clear save (`StartSaveScene(5)`, [saves.md](saves.md)
  "Clear save") runs before the op 0x54 that follows it in retail scripts.

A pause-end trigger is queued while the field is paused and nothing empties the queue before
the next main frame, so **that frame's `MoveEvent` sees it** — this is how a script waiting on
wait kind 0x14 (menu), 0xa (connect) or 0x17 (scene) resumes. Model `ffd/field/modes.py`; oracle
family `scene` (SceneMain with the pause routines native, menus / sound / message / connect
stubbed with per-frame answers): 0 mismatches, 8 / 8 mutants caught;
`tests/fixtures/field_scene_vectors.json`.

## The MoveScript ops no retail script uses (DEC 2026-12-09)

| op | behaviour | confidence |
|---|---|---|
| 0x06 ScriptTimer | "Script timer" under VM data ops (ARM) | HIGH |
| 0x1a SetCharaAppearance | mask byte 1 (indirect bits); words at 2 / 4 / 6 = member, *a*, *b* → member byte +0xb9 = *a*, s16 +0xb6 = *b*'s low byte sign-extended; then `InitControlMember` when `GetMemberNo(member)` is the member in control | MEDIUM-HIGH |
| 0x29 StopPaletteChange | `UpdatePaletteChange(1, kind, selection)`: selects the slots; the restore it would do, `ChangeOriginalPalette`, is an empty function on Android | HIGH |
| 0x52 ReadString | byte 1 = *n*; *n* bytes are skipped; nothing else | HIGH |
| 0x53 SetConnectCertify | `SetConnect(1, −1)`: the connect pause with type 1 and scenario −1 (mode 0x50000). Not a network certificate check; offline it ends like any connect pause | HIGH for the request |
| 0xab SetMemberField58 | member +0x58 = s16 (pdata, ARM) | HIGH |

Formerly "Online network cert check" (0x53) and "Read string from script buffer" (0x52)
in the opcode table: see the discoveries log, Negative results.

## Hypotheses / open

- Choice option *value* = message id of the choice line (works in practice; the real text source unconfirmed).
- Within cutscene ops: pose rendering (0x40-0x44), jump arcs (0x30/0x32 approximated as walks), anim-frequency semantics, chara flags 0x100/0x200/0x8/0x10, command 0x91, exact 0x32 tick rate, `GetReferenceParty/Event` sub-queries (0x101 uses target-5 type-1 and target-6 — stubbed).
- ~~`0x50 ScriptEncount` operand layout~~ **DECODED 2026-06-10** (`FieldClass::ScriptEncount` c:120371): seven (indirect-flag u8, BE u16) pairs at offsets (1,2),(4,5),(7,8),(10,0xb),(0xd,0xe),(0x10,0x11),(0x13,0x14) = formation id, battle-bg id, bg variant, **forced initiative** 1–3 (flag table DAT_00418f94 = {1, 2, 4} → start_flags bit0 preemptive / bit1 sneak attack / bit2 back attack — **decoded 2026-09-28**), battle BGM, BGM-compare (p4==p5 → "keep BGM" flag), behavior flags (bit0 **clear** → start_flags bit4 = **escape forbidden**; bit1 → BC+0x7dd4 bit1 = "defeat allowed", no Game Over — 2026-09-28). Implemented in FFSmith (VM pause → formation battle → script resume; result via GetReference target 8). **ARM-verified 2026-09-29** (`tools/handover_oracle.py` family `encount`, `battle_resolution.md` §8.20): the word is read by `GetBuffToWord`, which **sign-extends** (0x8000..0xffff are negative); an indirect operand is **bank-2 variable** *n* (FieldClass+0xe9ac + 4n, `GetReferenceIndex`); `GetReferenceBattle(0, 0, 2) == 1` additionally sets start flags bit3 and BC+0x7dd4 bit3 (a lost battle returns to the field). Still open within 0x50: nothing in the operands (the `bsc.dat` battle scripts they point at are decoded — `battle_scripts.md`). **Retail census done 2026-09-29** (`tools/handover_oracle.py census`, `battle_resolution.md` §8.20.1): there is **one** op 0x50 in the game — common event 257 script 11, all operands indirect (bank-2 vars 0..6); 386 call sites fill bank-2 vars 0..7 with op 0x6B `BulkSetVars` and `CallEvent(0x101)`: 364 forbid escaping, 25 allow defeat, 10 force an initiative, 46 keep the BGM. **Packet size (2026-12-08):** every retail op 0x50 packet is **23 bytes** — the seven operand pairs occupy bytes 1..21 and one trailing byte follows that `ScriptEncount` never reads (decompile; ARM on the 1.1.9 and 1.2.0 libraries: `python tools/handover_oracle.py trailing`, identical native state for four trailing-byte values, negative control on the flags byte observable). HIGH.
- Page register (`+0xe474`): ~~layout~~ (6 pages of banks 1/3/4, see "Variables, flags and references"); what a page *is* (party side? chapter?) is still open; `0x32` wait timing; fade/palette ops. ~~NPC-move op family parameters~~ **DECODED 2026-07-11** (see "NPC auto-wander" above; scripted moves were already decoded 2026-06-11).
