# Format: Battle scripts (`bsc.dat`) and the battle-script VM

[Documentation home](../README.md) · [Section index](README.md)

*Decoded 2026-09-21; audit snapshot 2026-12-10 (monster action census; 0x1D, 0x66 / 0x67, F3 and F7 named 2026-12-09). FFOracle: `ffd/bsc/` (container, opcode table, disassembler,
reference VM), `tools/bsc_disasm.py` (CLI), `tools/bsc_oracle.py` (runs the
original ARM64 routine under Unicorn), `tests/test_bsc.py`. Updated 2026-09-22 (0.10.0): death / confused hooks, END_ACTION, DAMAGE_PHASE / APPLY, target modes — the lifecycle itself is `battle_resolution.md` §8.6–§8.8.*

**Update 2026-11-19 — PLAYER_MODEL (0x38), HIGH:** for a selected slot below 13
whose BTLACT side (`+0x14`) is party, the opcode writes MEMBER_STATUS
`+0xb2=model`, `+0xb0=(model != 0)`, `+0xb4=p3`, `+0xb5=p4`, then calls
`SetBtlPlayerModel` followed by `SetChrWaitAnim`; enemy actors are ignored.
The first write dereferences the member pointer, so a missing member is a native
null-pointer fault, modelled as `OriginalNullDeref`. Evidence: native
`BattleScriptExec` c:75067–75140; the ARM oracle matches model 17's byte writes
and hook order, and its null guard records writes through address `0xb2`.

**Citation key.** `c:N` = line in `Decomp/FFV_FFD_compare/libjniproxy.so_new.c`
(the export the rest of `docs/formats/` cites); `fx:N` = line in
`Decomp/Functions/libjniproxy_c.c` (the export FFSeraph's ledger cites; same
binary, different line numbers). `VA` = ELF virtual address in the verified
`libjniproxy.so` (arm64-v8a, SHA-256 `4c6dec4c…b38ef93e`; Ghidra addresses in
both exports are VA + 0x100000).

**Confidence.** HIGH = read from the decompile **and** confirmed either by the
original machine code (Unicorn oracle) or by every retail record; MEDIUM =
decompile-backed, consumer not fully traced; LOW = shape known, meaning
unconfirmed.

---

## 1. What battle scripts are — HIGH

`bsc.dat` is one OBB file (146,178 bytes, loaded by `BufferControl` at
`g_myApplet+0x4df38`) holding **two banks of bytecode**:

| bank | script id | used by | meaning |
|---|---|---|---|
| 0 | **monster id** 0..644 | every enemy actor | the monster's **AI** — `SetBtlEnemyParam` (c:88427, fx:79679) stores the monster id at `BTLACT+0x18`, and every scheduler call is `StartBattleScript(0, actor, mode, actor+0x18)` |
| 0 | 1000..1004 | `form.bin` battle-script field | **formation battle-event scripts** (13 retail formations: bank 0 fid 150 → 1000 prologue, banks 1/2 fid 0 → 1001, bank 4 fid 0/71–77 → 1002, bank 7 fid 150 → 1003, bank 8 fid 151 → 1004); `BattleClass+0x8bc0` |
| 1 | action id | command abilities, magic | **action choreography** (Jump, Steal, summons, Meteor…): `ChrActionStart` (c:97290, fx:87742) runs `StartBattleScript(1, actor, 4, ability.body[20..21] − 1)`; `ChrActionMagic` (c:98591, fx:88636) runs `StartBattleScript(1, actor, 4, magic.body[28..29])` (debug string `"MgcScriptStart:%d"`). A value < 1 means "no script, play the default action" |

This answers the long-standing "where does enemy AI live?" (`ai.md`): **enemy
AI is data, one bytecode script per monster**; nothing in the monster body
selects it (the body's open bytes are *not* an AI pointer).

## 2. Container — HIGH

```
file      u32-LE  bank_count            (retail 2)
          u32-LE  section_offset[bank_count]      (retail 16, 109875)
          u32-LE  end_offset            (== file size; never read by the engine)
section   u32-BE  record_offset[1025]   relative to the section start;
                                        first value == 4*1025 == table length
record    s16-BE  hook[4]               relative to the hook word ITSELF;
                                        negative = hook absent
          ...     main body at record+8
```

The engine reads the section pointer natively (`*(int*)(buf+4+bank*4)`, LE) but
every other multi-byte value big-endian: `GetBuffToLong` (u32) and
`GetBuffToWord` (**sign-extended** s16 — `ldrsb`+`bfi` at VA 0x382114, verified
by FFSeraph and again here).

**Empty slots** (HIGH): the compiler writes an unused slot as a zero-length
record, `offset[i] == offset[i+1]`. The engine cannot see record extents, so an
empty slot **runs the next non-empty record**. Retail bank 0 empties: 245,
384–387 (*Soldier 1–4*, never placed in any formation → would run Ninja 388's
AI), 645–999 (alias formation script 1000; no such monsters exist). Slots whose
offset is ≥ the section size (bank 0: 1005–1024; bank 1: 849–1024) are "past
end". Retail: bank 0 = 645 distinct records, bank 1 = 195 (829 empty slots —
most abilities/spells have no action script).

**Entry selection** — `StartBattleScript(bank, actor, mode, id)` (c:70852, fx:67978):

```
if stack_top >= 31 or id == -1: fail
mode' = mode
if mode == 4 and (actor.+0xb4 & 0x400): mode' = 2     # Confuse
if mode' in (4, 100): pc = record + 8                  # main body
else:                 pc = record + 2*mode' + hook[mode']; fail if hook[mode'] < 0
if bank == 0 and mode' == 4: actor.turn_count(+0x19c) += 1
push frame {bank, mode(original), priority = ++BattleClass+0x8130,
            owner = selected = attacker = target = actor.slot(+4),
            pc, cur_op 0xFF, preset target -1/-1}; BattleClass+0x81c8 = 0;
actor.+0x174 = -1
```

## 3. When scripts run — HIGH (call sites)

| mode | hook | name | started by |
|---|---|---|---|
| 0 | hook 0 | **init** | `InitBtl` (c:64067): formation script hook 0 once *per actor* at battle start (only if that hook exists); `BattleScaduleMain` (c:78042): each actor's own script hook 0, once per actor (`BattleClass+0x8b8d[i]`) |
| 100 | main | **monitor** | `BattleScaduleMain`: the formation script's main body, on the first present actor, **every scheduler pass** in which nothing else is running |
| 3 | hook 3 | **death** | `DeadBtlCharacter(actor, true)` (c:69451, fx:66705) **defers the death** when the actor's script has hook 3 (and `+0xc1` bit 1 is clear): it only sets `+0xbc` bit 28; `CheckDeadScript` (c:71683) / `BattleScaduleMain` then run hook 3 (last words, final attacks, transformations), and the closing `FF` of a mode-3 frame calls `DeadBtlCharacter(owner, false)` for the real death. Actors with the no-death byte (`+0x62f`) never die. **ARM** (0.10.0, `battle_resolution.md` §8.6): while the script runs the monster is alive at HP ≤ 0 (no KO bit) and keeps the battle going; a script that ends with `END` (00) instead of `END_ACTION` leaves it alive. Retail: 16 records, all ending with `END_ACTION` (§8.6.4 lists them) |
| 1 | hook 1 | **counter** | `CheckCounter` (c:77103): actor hit (`+0xbc` bit 23) by an **opposing-side** attacker (`+0x4f0`) |
| 4 | main | **turn** | `BattleScaduleMain` ready-queue pop: enemy whose ATB is full (`CheckEnemyAutoAction` first — see below). Players: at every full ATB `CheckPlayerAutoCommand` (c:70594) tries `StartBattleScript(0, player, 4, BTLACT+0x18)` and only opens the command menu if that fails. A player's `+0x18` is −1 (`BTLACT::Init`) unless a **form.bin party-entry record** `(u8 index, u8 chara, s16 script)` forces that character into the party with an AI script (`InitBtlPlayerParam` c:87007, fx:78421) — the mechanism for AI-controlled guests. Retail: all 1,887 formations have zero entries, so no player is script-driven. |
| 2 | hook 2 | **confused turn** | `StartBattleScript(…, 4, …)` of a Confused actor (`+0xb4 & 0x400`) enters hook 2 instead of the body and does not count a turn (**ARM** `startscript`); no hook 2 → the monster auto-attacks (`CheckEnemyAutoAction`). Retail: one record (Big Eye: Death on a random party member) |

`CheckEnemyAutoAction` (c:71631, **ARM** `autoenemy`, 0.10.0): **Berserk** (`+0xb4 & 0x200`) →
auto-attack (play action 1) with target mode 2, a random party member (confused *and*
berserk: `Rand(9999) ≤ 6999` → mode 6, a random fellow monster); **Confuse** alone → if the
monster has hook 2 its script decides, otherwise `Rand(9999) ≤ 6999` → mode 6 (own side,
70 %), else mode 2. The values are **target modes** of `SetAtkTargetBuf`, not action kinds
(`battle_resolution.md` §5, §8.7); the party side (`CheckPlayerAutoCommand`) issues the
Attack command with mode 2/6 (confused) or 4 (berserk: the front monster).

Scheduler order in one `BattleScaduleMain` pass: per-actor init scripts →
formation monitor (mode 100) → `CalcBattleFieldParam` → death scripts →
`CheckCounter` → `CheckBattleEnd` → `CheckChrStatusInterval` → pop one ready
actor (ring buffer `+0x8060`, 13 slots) → enemy turn script / player command.
`BattleScadule` (c:66033, fx:64107) lowers `+0x8130` to the **highest** live sequence
number of the in-flight actions and frames (corrected 0.10.0; `battle_resolution.md` §8.8 —
"priority" was a misnomer: it is the start order, the newest runs), then runs
`ChrActionExec`, then `BattleScriptExec`. The whole pass — hold rule, queues,
ATB arithmetic, status ticks — is ARM-verified and modelled in `battle_resolution.md` §8.5
(`ffd/battle/scheduler.py`, 2026-09-22); a status tick (poison, regen …) makes the actor
counter-eligible, so mode-1 counter hooks also run after ticks (§8.5).

## 4. Frame model and execution — HIGH (ARM-verified)

Stack: `BattleClass+0x81c0` = top index (−1 empty), 32 frames of 0x2c bytes at
`+0x81cc`: `bank, mode, priority, owner, selected, pc, cur_op, attacker,
target, preset_mode(-1), preset_target(-1)`. `InitBattleScript` (c:63193) also
zeroes **128 battle flag bytes** (`+0x874c`) and **128 battle vars** (s32,
`+0x87cc`) — they persist for the whole battle and are shared by *all* scripts
(monsters coordinate through them).

`BattleScriptExec` (c:71734, fx:68793, VA 0x38c4d8) runs **only the top
frame**, only if `frame.priority >= BattleClass+0x8130`; a saved PC of 0 means
"nothing". It loops over instructions until one of:

* **yield** — a wait bit is set in `BattleClass+0x7df4` (or an action/transform
  was queued); PC saved after the instruction; returns 1. `IsBtlWait`
  (c:64850) clears the bits: `0x002` frame timer (`+0x7df8`), `0x004` objects
  still moving, `0x008` effects playing, `0x010`/`0x020` fade layer 0/1,
  `0x100` top message, `0x200` bottom message, `0x400` BG fade, `0x001` input.
* **return** — F0/F1/F2/FD: PC saved, returns 0, frame stays on the stack.
* **end** — 0x00, 0xFE, 0xFF, 0x68 and **every opcode without a handler**:
  frame popped, returns 0. (For modes other than 100, 0xFF re-inits the
  owner's ATB wait when mode ≥ 2 of bank 0, and a mode-3 frame then calls
  `DeadBtlCharacter(owner)`.)

Dispatch: u16 jump table at VA 0x31812c indexed by `opcode−1`; **70 opcodes
have handlers**, the other 185 share the END path.

## 5. Operands, selectors and banks

Encoding: `u8`, `s16` (BE, sign-extended), `s32` (BE), `rel` = s16 relative to
the address of the rel word. Branches (`0x01`, `0x09`) are the only control
flow; there is no call/return inside a script.

**Character search** (`BSC_SearchCharacter`, c:101969): `0` owner, `1` party
member whose character id (`BTLACT+0x10`) == id (slots 0..party−1), `2` enemy
whose monster id == id (slots 5..12), `3` current target list[id]. An
`indirect` byte replaces id by `battle_var[id]`.

**Selector** (0x17, 0xD2, 0xDC/DD, 0xFA–FC; `BSC_SetEventStartParam` c:103484):
`0` selected actor, `1` all party, `2` all enemies (slots 5–12), `3` current
targets, other = all 13 actors.

**Target modes** (0x0A → `BSC_SetTarget` c:102027 → `SetAtkTargetBuf` c:90819;
"party" = slots 0–4 regardless of who acts): 0 one party member (random if
none preset), 1 all party, 2 random party member, 3 all KO'd party, 4 one enemy,
5 all enemies, 6 random enemy, 7 all KO'd enemies, 8 everyone, 9 the preset
actor, 10 random anyone, 11 own side except self, 12 random own side except
self; special: `0xFA` **last attacker** (`BTLACT+0x4f0`), `0xFB` preset list,
`0xFC`/`0xFF` self, `0xFD` previous target (`+0x618`), `0xFE` the **saved list**
BC+0x6d78 count / +0x6d80 becomes both the target and the resolved list, alternates
cleared, the frame's mode/slot (+0x24/+0x28) untouched (ARM, 2026-09-29; the only native
writer of +0x6d78 is `BattleSceneInit` (= 0) and no retail script uses 0xFE, so in practice
it empties the lists). 0xFA/0xFD with a NULL pointer crash the original. With the selected
slot > 12 `BSC_SetTarget` does nothing and returns 0.

**Value banks** (`BSC_GetValue`/`SetValue` c:101706/101785):

| bank | read | write |
|---|---|---|
| 0 | immediate (the key) | ignored |
| 1 | actor var: selected `BTLACT+0x270+4k` | same |
| 2 | actor **param** k (`BSC_GetParamValue` c:103219, table below) | `BSC_SetParamValue` (clamps negatives to 0 for k < 100) |
| 3 | **battle var** `+0x87cc+4k` | same |
| 4 | item: `k>>16` = item id (0x1000 = the actor's current item `+0x470`); `k&0xffff` 0 = inventory count, 1 = item data +0x38 | 0: set count (`AddItem(id,0)`) |
| 5 | **random** `Rand(hi−lo+1)+lo`, `lo = k>>16`, `hi = k&0xffff` (`lo` if hi < lo) | — |
| 6 | other: 0 gil, 1/2/3 EXP/gil/AP pools, 4 stolen item, 5 stolen gil, 0x32 `+0x7de0`, 0x33 tick counter `+0x7dc0`, 0x34 their quotient, 100 `+0x8bc4`, 0x65 target count, 0x66/0x67 average level of living party/enemies, 0x68 party joins, 0x69 enemies spawned | 0 gil, 1–5 pools, 0x33, 100 |

**Actor params** (key → `BTLACT` offset; jump table VA 0x3186cc, all 113
entries machine-verified by FFSeraph `tools/audit_binary.py`): 0 turn count
`+0x19c`, 1 `+0x1a0`, 2 level `+0x28`, 3 max HP `+0x2c`, 4 max MP `+0x34`,
5 HP `+0x30`, 6 MP `+0x38`, 7 HP lost, 8 MP lost, 9 **HP %** (`HP*100/maxHP`,
32-bit wrap, sdiv), 10 MP %, 11 `+0x4c` weapon attack, 12 `+0x54`, 13 `+0x58`,
14 `+0x5c`, 15 `+0x60`, 16 `+0x64`, 17 `+0x3c`, 18 `+0x40`, 19 `+0x48`,
20 `+0x44`, 21 `+0x68`, 22 `+0x148`, 23 `+0x150`, 24 `+0x138`, 25 `+0x140`,
26 `+0x144`, 27 `+0x14c`, 50 row `+0xa0` (write re-places the actor),
51 is_enemy `+0x14`, 52 player job byte (`MEMBER+0x31`) / monster **body[1]**,
53 `+0x174`, 54 `+0xa4`, 55 slot, 56 character id / monster id, 100 pending HP
damage `+0xc8`, 101 pending MP damage `+0xd0`, 102 `+0xcc`, 103 `+0xd4`, 110
steal item, 111 steal rate, 112 monster gil, 200–243 `+0x1b0+4(k−200)`,
250–281 players only `MEMBER_STATUS+0x138+4(k−250)`; anything else 0.

**Flag banks** (`BSC_GetFlag`/`SetFlag` c:101472/101581):

| bank | storage |
|---|---|
| 0 | actor flag bytes `BTLACT+0x260+k` |
| 1 | actor bits: `0x1000|b` → `+0xb8` bit b, `0x2000|b` → `+0xbc`, `0x3000|b` → `+0xc0`; `0x8000` → byte `+0x62f` **no-death** (`DeadBtlCharacter` returns immediately — story battles set it in init hooks; HIGH), `0x8001` → `+0x630` (1 after `BTLACT::Init` / `ChrActionStart` / `EndCommandAction`; LOW), `0x8002` → `+0x631` **leave 1 HP** (`CalcMagicDmg` returns `1 − target HP`; MEDIUM), `0x8003` → `+0x15c` (read-only) |
| 2 | **battle flags** `+0x874c+k` (128 bytes) |
| 3 / 4 | **field flags** banks 2 / 4 (`FieldClass::IsFlagEnabled`/`SetFlag`) — story flags are readable and writable from battle |
| 5 | battle control: `0x0000|b` → `+0x7de8` bit b, `0x1000|b` → **`+0x7dec` bit b** (result bits: 8 victory, 9 defeat, 10 escaped, 14 roster changed), `0x8000|n` → byte `+0x6e0c`/`+0x6e7b`/`+0x6e7c`/`+0x6e7d` |

**Status fields** (0x09/2 and 0x37; `BSC_GetStatus`/`SetStatus`
c:101911/101945): 0 `+0xb4`, 1 `+0xb8`, 2–5 `+0x70/+0x74/+0x78/+0x7c` (from
monster body[29..32]), 6 `+0x84` (body[28]), 7 **hits taken since the last
counter check** `+0x1a4`, 8 `+0x1a8`, 9 `+0x94` (body[36..37]). Field 7 bits
(HIGH, writers `SetNormalPhysicAttack` c:92229, `SetNormalMagicAttack`,
`SetMagicDamage`, `ChrActionMagicUse`, `ReflectionDamageOne`): `0x001` physical
hit, `0x002` magic hit, `0x004` magic with effect_cat 3, `0x010` an item used on
me, `0x040` attacker `+0xb8` bit 10, `0x080` by a player, `0x100` by an enemy,
`0x200` reflected. `CheckCounter` clears it.

## 6. Opcode reference

Lengths: **HIGH for every row** (ARM oracle, 270/270 shapes; retail corpus).
Semantics confidence in the last column.

| op | name | operands | effect | conf |
|---|---|---|---|---|
| 00 | END | — | pop frame | HIGH |
| 01 | JMP | rel | jump | HIGH |
| 02 | WAIT | u8 n | `wait = max(wait, n)`, bit 0x002, yield | HIGH |
| 03 | BGM | u8 id | `ReserveBGM(id)` | HIGH |
| 04 | BGM_0 | — | `ReserveBGM(0)` | MEDIUM |
| 05 | SE | u8 id | `ReserveSE2(id)` | HIGH |
| 06 | SE_0 | — | `ReserveSE2(0)` | MEDIUM |
| 07 | FLAG | u8 bank, s16 key, u8 mode | 0 set, 1 clear, 2 toggle, other rewrite | HIGH |
| 08 | CALC | u8 dbank, s32 dkey, u8 op, u8 sbank, s32 skey | `d = d op s`: 0 `=`, 1 `+`, 2 `−`, 3 `×`, 4 `/`, 5 `%`, 6 min, 7 max, 8 `abs(s)`; `/0`,`%0` → 0; **op > 8 writes d back unchanged**; 32-bit wrap | HIGH |
| 09 | IF | u8 sub … rel | see §6.1 | HIGH |
| 0A | TARGET | u8 mode | build the target list (§5) | HIGH |
| 0B | SELECT | u8 kind, u8 ind, s16 id | selected = search(kind,id) or −1 | HIGH |
| 0C | MSG | s16 msg, u8 hold | top message = **`system_message.msd` §4** record msg (`BattleClass+8` = `GameClass+0x44d88`, filled by `LoadMessageData`); hold=0 timed `max(1, speed·40/16)` | HIGH |
| 0D | MSG_CLOSE | — | hide top message | HIGH |
| 0E | MSG_WAIT | — | bit 0x100 (open-ended → default duration), yield | HIGH |
| 0F | BOTTOM_MSG | s16 msg | `StartBottomMessage` (same §4 table; story dialogue in formation scripts) | HIGH |
| 10 | BOTTOM_MSG_END | — | free bottom-message list | MEDIUM |
| 11 | BOTTOM_MSG_WAIT | — | bit 0x200, yield | HIGH |
| 15 | ANIM | u8 anim, u8 hold | selected actor anim (0xFF = wait anim) | HIGH |
| 16 | PAL_FX | u8 who, u8 kind, u8 color | palette fade (0) / rotate (1), who 0 selected / 1 targets | MEDIUM |
| 17 | PAL_RESET | u8 selector | `BSC_SetPaletteNormal` | MEDIUM |
| 18 | FADE | u8 layer, u8 color, u8 ×4 | fade layer 0 (`+0x50`), 1 screen (`+0xa8`), 2 BG | MEDIUM |
| 19 | FADE_CLEAR | u8 layer | | MEDIUM |
| 1A | FADE_WAIT | u8 layer | bit 0x10/0x20/0x400, yield | HIGH |
| 1B | EFFECT | u8 spread, u8 hit_only, u8 kind, s16 effect, u8, u8 | `EffectPlay(kind+1, effect)` attacker→target(s) | MEDIUM |
| 1C | EFFECT_WAIT | — | bit 0x008, yield | HIGH |
| 1D | WAIT_EFFECT | u8 bank−1, s16 entry, u8 variant | selected actor's waiting effect: `BTLACT+0x190/+0x194/+0x198`; `SetChrWaitMotion` / `SetChrWaitAnim` (c:96288 / 69545) play it into `+0x188`, `ClsWaitEffect` (c:89275) stops and clears it. No retail use (was ACTOR_EVENT) | MEDIUM |
| 1E | SET_ROLE | u8 which, u8 kind, u8 ind, s16 id | frame attacker (0) / target (≠0) = search() | HIGH |
| 32 | SHAKE | u8 ×3 | screen shake | MEDIUM |
| 33 | SHAKE_STOP | — | | MEDIUM |
| 34 | LOAD_BG | u8 bg, u8 variant | load `btlbg{bg}_{variant}.dat` (`__vsprintf_chk` → `ReadResourceImageForICP`); **resets the battlefield element** BC+0x154/+0x158/+0x15c | HIGH (ARM `ai`) |
| 35 | ENEMY_MODEL | s16 model, u8 variant, u8 flag | enemy transform (`SetBtlEnemyModel` + action 0x15), yields when applied | HIGH |
| 36 | BG_EFFECT | u8 mode, u8 slot, u8 kind, s16, u8 | mode 0: `SetBtlBgEffect(slot, kindtab[kind], s16, u8)`; else stop and recycle the `MtxEfcCtrl` at BC+0x28+8·slot (nothing when empty) | MEDIUM (ARM `ai` for mode 0 / empty slot) |
| 37 | STATUS_BITS | u8 field, s32 mask, u8 mode | field `|= mask` (0) / `&= ~mask` (1) | HIGH |
| 38 | PLAYER_MODEL | s16 model, u8 p3, u8 p4 | for selected party actor: write MEMBER_STATUS `+0xb2=model`, `+0xb0=(model != 0)`, `+0xb4=p3`, `+0xb5=p4`; call `SetBtlPlayerModel`, then `SetChrWaitAnim`; missing member faults at first write | HIGH (ARM c:75067–75140) |
| 3C | PLAY_ACTION_1D | — | `SetStartAction(0x1d)`, yield | MEDIUM |
| 3D | JOIN_PARTY | u8 chara | mid-battle join into the first absent slot of the active party (none if that character is already present): `SetBtlPlayerParam` on the live actor, BC+0x7dfc += 1, placed and walked in (`battle_resolution.md` §8.11) | HIGH (ARM `ai`) |
| 47 / 48 | TARGET_SAVE / LOAD | u8 slot | 9 saved lists: slot k = BC+0x89cc+0x34·k (slots as ints, −1 = NULL), count BC+0x8b6c+4·k; slot ≥ 9 ignored. LOAD stores the count and rewrites only that many resolved entries (**no clear** — older entries survive past the count). **Slot 8 aliases** `hooks_off`/`hook0_done` (its count word is BC+0x8b8c); retail uses slots 0–5 | HIGH (ARM `ai`) |
| 50 | MOVE | u8 mode, s16 x, s16 y, u8 speed | relative / base / action / absolute move | MEDIUM |
| 51 | NOP3 | u8 ×3 | nothing | HIGH |
| 52 | MOVE_WAIT | — | bit 0x004, yield | HIGH |
| 53 | SET_POS | u8 mode, s16 x, s16 y | base position | MEDIUM |
| 64 | ACTION | u8 type, s16 id | `BSC_SetAction`: 0 command ability, 1 **magic**, 2 item, 3 none; yields iff queued | HIGH |
| 65 | ACTION_RANDOM | u8 n, n×(u8 weight, u8 type, s16 id) | weighted pick (bias below) then as 64 | HIGH |
| 66 / 67 | ATTACK_EFFECT / CLEAR | u8 bank−1, s16 entry, u8 variant / — | attack-effect override `BattleClass+0x81a8..0x81b4`: while set, `PlayAttackEffect` (c:96442) plays it instead of bank 4 / weapon `item+0x58 − 1` / `item+0x5a` ([battle_presentation.md](battle_presentation.md)); CLEAR returns to the weapon's effect. Retail: 27 / 30 sites, 23 / 26 in bank 1 (was EVENT_PARAM) | HIGH |
| 68 | COMMAND | u8 cmd | flush actions, `SetCommand`, **end frame** | HIGH |
| 69 | CLEAR_COMMAND | — | clear command/guard, re-init ATB wait | MEDIUM |
| 6E | ATTACK | u8 sub, u8 flag, u8 p3, u8 ind, s16 power … | §6.2 | **HIGH (ARM end-to-end, 2026-09-22)** |
| 6F / 70 | POWER / RESET | u8 ind, s16 % / — | action power % `BTLACT+0xa8` (default 100; `var[%]` iff ind == 1); ATTACK sub-ops 0–3 reset it to 100 | HIGH |
| 71 / 72 | ATTACK_MODS / CLEAR | u8 element, u8 race, s16 status / — | `+0xac` element override, `+0xb0` race-killer override, `BSC_SetAttackStatus` bits, `BattleClass+0x81c8 = status` (re-applied by the next `ACTION`); CLEAR zeroes `+0xac`/`+0xb0`, runs `BSC_ClearAttackStatus`, `+0x81c8 = 0`. **ATTACK sub-ops 0–2 do the same clear afterwards** (§6.2) | HIGH |
| D2 | PAL_FADE | u8 sel, u8 color, u8, u8, u8 | `BSC_SetPaletteFade` | MEDIUM |
| DC / DD | SHOW / HIDE | u8 selector | draw flag on / off | HIGH |
| E6 | ACTOR_ORDER | u8 | obj+0x160 | LOW |
| F0 | BATTLE_END | — | phase 6 (`BattleScaduleEnd`: fade, EndBattle); return | HIGH |
| F1 | SCENE_4 | — | EndBattle immediately; return | MEDIUM |
| F2 | BATTLE_PHASE_5 | — | phase 5; return | MEDIUM |
| F3 | AUTO_OFF | — | **F3 = Auto-battle off** (ARM `ai`: exactly this byte, via a synthetic UI chain) (clears the Auto toggle byte of the battle UI, `*(*(*(BC+0x6e40)+0xb0)+8)+0x12`, which `BattleMain` copies into BC+0x6e35 every frame — retail: one debug monster) / F7 = BC+0x7db2 = 1 (cleared by DamageActionExec) | F3 MEDIUM-HIGH, F7 LOW |
| F7 | RESERVE_DAMAGE | — | `ReservDamageAction` (c:94790): BC+0x7db2 = 1. `IsChrAction` reports an action running until `DamageActionExec` clears it; `StartReservDamageAction` (c:94801), which would consume it, has no caller in the binary. No retail use | MEDIUM |
| F5 | DAMAGE_PHASE | — | request the commit step: resolved list rebuilt from the target list, BC+0x7db1 = BC+0x6e7d, BC+0x7db0 = 1 → DamageActionExec next frame; yield (was RESTORE_TARGETS) | HIGH |
| F6 | APPLY | — | request the apply step: BC+0x7db4 = 1 unless BC+0x6e7c → ReflectionDamage next frame (deaths happen here); yield | HIGH |
| FA / FB / FC | EVENT_START_ON / _REVIVE / _OFF | u8 selector | `+0xc0` bit 24 on/off; FB also revives KO'd players to 1 HP | MEDIUM |
| FD | OPEN_MENU | — | `AddMenuQueue(owner)`; return | MEDIUM |
| FE | END_TURN | — | owner turn count = 0, then as FF | HIGH |
| FF | END_ACTION | — | end frame: bank-0 modes ≥ 2 restart the owner's ATB (not while off-field or BC+0x7df0 bit9); mode 3 → `DeadBtlCharacter(owner, false)`, act bit9 off; pop (**ARM** `endaction`) | HIGH |

**Whole-action verification (2026-09-29).** Every row now also runs inside the
action layer (`ffd/battle/bsc_exec.py`) and is ARM-verified there by
`tools/action_oracle.py --kind ai`: random scripts over the whole op set, executed by the
original `BattleScadule` frame after frame, compared on every BTLACT byte, the lists, the
battle vars / flags / TARGET_SAVE memory, the screen scalars and the order of every stubbed
presentation call (`battle_resolution.md` §8.11; vectors
`tests/fixtures/action_oracle_ai_vectors.json`). Row semantics marked MEDIUM / LOW above are
thereby confirmed for their **state effects**; the naming of presentation parameters stays
as rated. Retail census: TARGET modes used are 1–3, 5–9, 11, 12, 0xFA–0xFC, 0xFF (never
0xFE); CALC ops 0–5 only.

### 6.1 IF (0x09) — condition TRUE → fall through past the rel word; FALSE → jump

| sub | operands (after sub) | condition | len |
|---|---|---|---|
| 0 IF_FLAG | u8 bank, s16 key, u8 invert, u8 clear, rel | `flag ^ invert`; clear → flag := 0 after reading | 9 |
| 1 IF_CMP | u8 abank, s32 akey, u8 cmp, u8 bbank, s32 bkey, rel | signed `a cmp b`: 0 `==` 1 `!=` 2 `<` 3 `<=` 4 `>` 5 `>=`, other false | 15 |
| 2 IF_STATUS | u8 field, s32 mask, u8 mode, u8 clear, rel | 0 all bits set, 1 any, 2 none, other false; clear → `field &= ~mask` | 11 |
| 3 IF_HIT_BY | u8 kind, s16 id, rel | last action that hit the selected actor: 0 command id (`+0x4f8`), 1 effect/magic id (`+0x4fc`), 2 command 2 (Item) and effect id | 7 |
| 4 IF_EXISTS | u8 kind, u8 ind, s16 id, rel | search() found and its active byte ≠ 0 | 8 |
| 5 IF_LEARNED | u8 kind, s16 id, rel | selected **player** has learned ability (0) / magic (1) | 7 |
| other | rel | always FALSE (jumps) | 4 |

`IF_HIT_BY` data: every action writes, for each target, `+0x4f0` attacker,
`+0x4f8` attacker's command id, `+0x4fc` its magic/effect id
(`SetTargetNormalPhysicAttack` c:92510 et al.). Items resolve to their effect
magic id, so *Magic Pot* (409) tests `effect == 303 / 301 / 299` = Elixir /
Ether / Hi-Potion.

### 6.2 ATTACK (0x6E) — HIGH (ARM end-to-end, 2026-09-22)

Header `6E sub flag p3 ind power(s16)`; `power = var[power]` iff `ind == 1`.
The op acts for the frame's **selected** actor `a` (`BattleClass+0x81dc`);
when that is not a battle actor (slot ≥ 13) the operands are consumed and
nothing happens (sub-op 4 still runs its per-target loop, without the skip
test). Reference model: `ffd/battle/script_attack.py` (`bsc_attack`),
verified against the original `BattleScriptExec` (`tools/battle_oracle.py`
case `bscatk`, 1 500/1 500 random states) and on **every distinct retail
ATTACK instruction** (`battle_oracle.py corpus-attack`, 204 byte patterns ×
30 states, all match). Damage maths: `battle_resolution.md` §7.7.

| sub | operands after the header | native path | len |
|---|---|---|---|
| 0 ATK_PHYSICAL | u8 element, u8 race, s16 status | `SetUseWeaponParam(a, a+0x174)`; `a+0xb0 = race`, `+0xa8 = power`, `+0xac = element`; `BSC_SetAttackStatus(a, status)`; `SetTargetNormalPhysicAttack(a, heal = flag ≠ 0)`; reset | 11 |
| 1 ATK_MAGIC | u8 ind2, s16 base, u8 element, u8 race, s16 status | `base = var[base]` iff ind2 == 1; overrides and status as sub 0; `SetTargetNormalMagicAttack(a, use_int = true, heal = flag ≠ 0, base)`; reset | 14 |
| 2 ATK_MAGIC_MND | as 1 | as 1 with `use_int = false` (**MND**) | 14 |
| 3 ATK_CAST | s16 magic | if magic > 0: `a+0x46c = magic`, `+0xa8 = power`, `SetActionMagicAttack(a)`, `+0xa8 = 100` | 9 |
| 4 ATK_FORMULA | u8 stat, s8 lo, s8 hi, u8 sbank, s32 skey | per **resolved** target: skip test, value × power, spread, pending HP/MP (below) | 15 |
| 5 ATK_STEAL | s16 what | if a battle actor is selected and what > 0, per **resolved** target: 1 gil, 2 item (below) | 9 |
| other | — | nothing | 7 |

**Reset after sub-ops 0–2** (one 8-byte store and two masks): `+0xb0 = 0`,
`+0xa8 = 100`, `+0xac = 0`, `state &= 0xffff1fff`, `act &= 0xfffb071f` —
exactly `ATTACK_MODS_CLEAR` + `POWER_RESET`. Anything set earlier by
`POWER`/`ATTACK_MODS` is consumed by the attack and gone afterwards (retail
scripts set `ATTACK_MODS` *after* a zero-power touch when the mods are meant for
the following `ATK_FORMULA`, e.g. Vacuum Wave). Sub-op 3 only restores `+0xa8`.

**Resolved target list.** Sub-ops 0–3 first rebuild `BattleClass+0x7e9c`
(count) / `+0x7ea0` from the chosen targets `+0x7f08`/`+0x7f10`, substituting
the alternate `+0x7f80[i]` for a target whose result bit2 is set, and — unless
`BattleClass+0x7df0` bit9 — stamp every resolved target with the attacker
(`+0x4f0`), its command id `+0x418` → `+0x4f8` and magic id `+0x46c` → `+0x4fc`
(what `IF_HIT_BY` tests, §6.1). Sub-ops 4 and 5 do **not** rebuild it: they act
on whatever list the last ATTACK 0–3 (or op 0xF5) left. Sub-op 3 builds the
list but damages the **original** targets (no reflect substitution).

**Sub-op 4** (for each resolved target x): if a battle actor is selected and
(`a.act` bit13 *ground attack* and `x+0xa4 ≠ 0`) or x is off-field (state bits
10/11) or Stone/KO (status bits 6/7) → `x.result |= 2`, next. Otherwise
`v = BSC_GetValue(sbank, skey)` — read with the frame's selected actor
temporarily set to x when `p3 ≠ 0` — `v = v·power/100`,
`v += v·(Rand((hi−lo)·100) + lo·100)/10000` (C division; `Rand` is drawn even for
an unknown stat); stat 0: `x+0xc8 ∓= v` (`+` when flag ≠ 0), `result |= 0x19`,
magnitude capped at 9 999 — with break-limit (`+0x7df0` bit16) values ≥ 10 000
become `9999 + (|v| − 9999)/2`, capped at 99 999; stat 1: `x+0xd0`, `result |=
0x29`, clamped to ±999.

**Sub-op 5**: monster record of `x+0x10`; what 2 → `BattleClass+0x7e14 =
steal item (+0x44)`, `GameClass::AddItem(item, 1)`; what 1 → `+0x7e10 =
max(1, gil(+0x14)/4)`, `GameClass::AddMoney`. No success roll or "already
stolen" check — the calling script does that (§8 Steal).

**Retail census** (`tools/bsc_disasm.py --census 0x6e`; `ffd/bsc/census.py`;
reachable code only):

| sub | sites | bank 0 records (monster AI + formation scripts) | bank 1 records (actions) | who |
|---|---|---|---|---|
| 0 | 50 | 10 | 31 | Vata / Death Claw / Hellclaw / Chaos Claw … (150–200 %, sure hit ± no row penalty); Jump 823, Boost Jump, Throw's touch, monk/samurai/dancer arts (Final Heaven 300 % element 0x40, Doubleshot …) |
| 1 | 8 | 0 | 8 | **Chocobo** summon (base 32, 100 %) — the only damaging one; 7 zero-power touches (below) |
| 2 | 1 | 0 | 1 | **Runic Requiem** (base 128, MND, status 3 = sure hit + ignore defence), only against undead targets |
| 3 | 288 | 34 (2 are formation scripts 1003/1004) | 120 | monster spell casts, blue magic, the status blades, Aim, Lotus Strike's Sleep/Stunner/Slow/Death … |
| 4 | 91 | 22 | 37 | fixed/HP-% damage: Throw, 1000/10000 Needles, Lancet, Gravity, Vacuum Wave, Self-Destruct … |
| 5 | 6 | 0 | 5 | Steal / Mug (item), Pickpocket / Nab Gil (gil); two in the unreferenced record 1 |

Every monster whose AI uses ATTACK is placed in at least one `form.bin`
formation; no monster AI uses sub-ops 1, 2 or 5. **Zero-power `ATK_MAGIC`
"touch"** (7 of the 9 normal-magic sites: Lotus Strike ×2, Vacuum Wave, Runic
Requiem's non-undead branch, Steal Hearts, Battle Orders, Misty Charge): with
power 0 the damage is 0, but the op still resolves the targets, stamps
`+0x4f0/+0x4f8/+0x4fc`, marks them hit (`+0x1a4 |= 2|0x80/0x100`,
`result |= 0x11 | 0x20000000`) and clears the attack registers; the scripts
then either flip the result to a *Miss* (`actor_bit 0x2000 off, 0x2004 off,
0x2001 on`), change rows (Battle Orders / Misty Charge), or follow with
`ATK_FORMULA` on the resolved list (Vacuum Wave: `HP × 50 %` as a ground attack).

### 6.3 Weighted choice (0x65) — HIGH (ARM-verified, every r)

`r = Rand(Σw)` where `GameClass::Rand(n) = (rand() & 0x7fffffff) % n` (0 for
n = 0). Walk the entries subtracting each weight; the first entry where the
remainder is **< 1** wins, i.e. entry k wins for `r ≤ cumsum[k]`. The first
entry gets one extra slot and the last one fewer: (90,10) → 91/9; (1,1,1) →
the last option can never be chosen; a zero-weight *first* entry still wins at
r = 0. No retail script hits the degenerate cases (398 random-action sites,
weights ≥ 2 on the last entry), but a faithful engine must use this rule.

## 7. Worked examples (retail, read with `tools/bsc_disasm.py`)

* **Goblin (1)** — `TARGET random_party; ACTION_RANDOM {90: ability 1 Attack,
  10: magic 336 Goblin Punch}`.
* **Prologue (formation 1000 + monster 48 "???")** — the formation monitor ends
  the battle when either side drops below 30 % HP: it sets `btl_ctrl[0x1008]`
  (victory bit) or `[0x1009]` (defeat bit) and executes `F0`. (It also tests
  "hero's turn count ≥ 4", but a player's turn counter only advances when a
  bank-0 turn script is started for them, which retail never does — that
  branch is inert; MEDIUM.) Monster 48's own turn/counter hooks do the same. **This is
  how scripted battles end without Game Over**: `CheckBattleEnd` only sends a
  wiped party to phase 4 (lose); a script sets the result bit itself and leaves
  through phase 6, and the field reads it with `GetReferenceBattle` type 3
  (1 = not defeated, 0 = defeated, 2 = escaped; c:135841).
* **Magic Pot (409–411)** — init draws a request count (1–3) into
  `battle_var[32]`; each turn it shows one of three requests (msg 80/81/82 →
  `var[34]` 0/1/2); the counter hook checks the item effect that hit it
  (Elixir/Ether/Hi-Potion), decrements the count, and on 0 shows msg 83, sets
  the victory bit and zeroes its HP. It also has a growing flee chance
  (`var[36] += rand(35..45)` per turn).

## 8. Bank 1 — action choreography and ability formulas — HIGH

Every bank-1 record except two (ids 1, 183) is referenced by **exactly one**
spell or command ability (magic body[28..29], ability body[20..21] − 1) —
195 records, an independent check of both link fields. The only references to
empty slots come from the unused abilities *Dummy 1/2* (40/41 → 840/841, which
would run Boost Jump's record 845). The same VM runs them
with the acting character as owner/selected and the chosen targets preset
(`TARGET preset` = `0xFB`). Many ability *mechanics* are therefore bytecode,
not engine C — the battle-fidelity work must read them:

* **Steal (ability 30 → 830):** fails with "Doesn't have anything." if the
  target was already robbed (`actor_bit 0x3001` = `+0xc0` bit 1), has steal
  rate 0 or no steal item; otherwise
  `rate = target.steal_rate × (thief.param[275] > 0 ? param[275]/100 : 1)`,
  `chance = (thief.level + 50 − target.level) × rate / 100`, success iff
  `chance > rand(0..99)` → `ATK_STEAL 2`, mark the target, "Stole X!".
  (`param[275]` = `MEMBER_STATUS+0x19c` = modifier slot 25 of the block +0x138: filled by
  `SetMemberEquipStatus` from an equipped item's modifier (item +0x4a type / +0x4c value) and by
  `AddPassiveAbility` from a passive's two modifiers (ability +0x25/+0x27, +0x26/+0x28; types
  0x1a/0x1b take the max, others add). **Retail: only item 638 "Debug Sword" (+200 → ×2) sets
  slot 25; no passive does — so in the shipped game the modifier is always 1.** HIGH (decompile
  + retail census). `ATK_STEAL` itself = `CalcSteal` / `CalcStealGil` (ARM, §6.2).)
* **Mug (31 → 831):** `ACTION ability 1` (a normal Attack) and, only if it
  landed physically (`hits_taken & 1`), the Steal formula without the
  modifier.
* **Jump (22 → 822 → 23 → 823):** 822 plays the take-off, sets the airborne
  bit (`+0xb8` bit 10) and queues command 23 (`COMMAND 23` ends the frame);
  823 lands with `ATK_PHYSICAL power=200%` (attack-status bits 1|4) and
  clears airborne.
* **Throw (37 → 837):** needs one of the current item; damage
  `= item.f38 × 2 × max(1,level) × max(1,atk) × target.param[22](+0x148) / 100 / 255`
  with a ±5 % spread (`ATK_FORMULA`, signed spread bytes), then consumes one.
* Summons, Meteor/Ultima, blue magic (1000 Needles 782 B, Bad Breath, Pandora's
  Box …) and every job's special attacks (Holy Blade arts, Dance, Aim, Dragon
  Arts…) have scripts too — see `tools/bsc_disasm.py --bank 1 --all`.

**Reaction and escape scripts** (census `tools/battle_census.py`, mechanics
`battle_resolution.md` §8.9/§8.10) — these are the only retail writers of the
stance bits, so an engine that implements the bits gets the abilities for free:

| script | referenced by | what it does |
|---|---|---|
| 829 | command 29 **Flee** (ability 12) | `IF btl_ctrl[0x0004]` ("escape forbidden") → msg 46 and stop; else battle menu off, msg 47, effect, `result.escaped` + `btl_ctrl[0x100b]` (fade done) + `btl_ctrl[0x0006]` (no escape SE), `F2` → phase 5. **Always succeeds** |
| 12 / 75 | magic 12 **Teleport** (special 7) / magic 228 **Smoke Bomb** (the item's effect) | the same sequence with their own effect and fade |
| 833 | command 33 **Riposte** | `actor_bit[0x3008]` (act bit8 = counter stance), `param[227]` (+0x21c) = 50 %, `param[241]`/`[242]`/`[243]` = 52/100/100 |
| 836 | command 36 **Backup** | `actor_bit[0x1017]` (state bit23) — the only retail source of the Backup stance |
| 839 | command 39 **Attune Blade** (Runic) | `actor_bit[0x101c]` (state bit28) — magic 466 *Absorb Magic* (script 466) does the same |
| 99 | command 44 **Draw Attacks** | `actor_bit[0x1019]` (state bit25, decoy); magic 171 *Taunt* sets it, 1000/10000 Needles clear it |
| 170 | magic 169 **Bonecrusher** | the monster-side counter stance (act bit8) |
| bank-0 hook 1 | 285 distinct monster records | the **counter hook**: 250 test `hits_taken` (+0x1a4) or `IF_HIT_BY` first, 35 react to any reaction bit — including poison / Regen ticks (`battle_resolution.md` §8.9.4) |
| bank-0, `FLAG 1 0x2012` | 23 monster scripts | **fled**: result bit18 + self-kill, no rewards |

## 9. Side discoveries (persist elsewhere too)

* **Magic body BE16 [28..29]** = bank-1 action script id (0 = none) — HIGH
  (`LoadMagicData` loop index 10 → in-mem `+0x36`; 174 spells, none pointing at
  an empty slot).
* **Command-ability body BE16 [20..21]** = bank-1 script id + 1; body[19] = the
  default play-action id; body[10] = target class — HIGH (`LoadCommandAbility`
  → `+0x28`/`+0x26`/`+0x1c`; Jump 823 → 822, Steal 831 → 830).
* **Item body BE16 [9..10]** = the item's **use-effect magic id** (Potion 420 →
  298 … Phoenix Down 426 → 304, Megalixir 504 → 303 with a different target
  byte). The heal amount then comes from the magic record: formula 6 (fixed)
  `= power (body[19]) × factor (body[20])` — Potion 2×50 = 100, Hi-Potion
  10×50 = 500, X-Potion 40×50 = 2000, Ether 1×50 = 50, Dry Ether 3×50 = 150, all
  equal to the in-game descriptions. MEDIUM: `CalcMagicDmg` case 6
  (c:93076, fx:83967) confirms `power × factor`; the element / `×0x40 … >>6`
  scaling tail after the switch is not yet traced.

* **Monster action census (2026-12-10)** — HIGH (retail `bsc.dat`, `ffd.bsc.census.action_census`,
  `tools/bsc_disasm.py --actions`). 621 bank-0 scripts can choose 2,863 actions: 2,086 spell
  choices (ACTION type 1, or an ACTION_RANDOM choice) and 777 command abilities; **no monster AI
  selects an item** (type 2). Monster AI can cast **267 distinct spells**: 75 have their *own*
  bank-1 action script (magic body[28..29] = the spell's own id), 5 use another spell's script,
  and 187 have none (their effect is the record's data alone). Target modes preceding the
  actions: 2 (1,783), 1 (697), **250 = 0xFA last attacker (266, counter hooks)**, 252 = 0xFC
  self (42), 255 = self (24), 5, 6, 7, 8 and 8 actions with no TARGET (the data's target class).
  Mode 250 outside a counter has a NULL attacker, which crashes the original (above), so a
  harness that forces an action must not use it.

## 10. Open questions

* ~~Exact meanings of `EVENT_PARAM` (0x66), `ACTOR_EVENT` (0x1d), F7~~ **resolved
  2026-12-09** (decompile; state effects were already ARM-verified): 0x66 / 0x67 the
  attack-effect override, 0x1d the actor's waiting effect, F7 `ReservDamageAction`.
  Still open: what the model object's +0x160 does (`ACTOR_ORDER`, 0xe6; 4 retail sites).
  ~~F3~~ resolved 2026-09-28: Auto-battle off. ~~F5/F6~~ resolved 0.10.0 (DAMAGE_PHASE / APPLY). ~~`ATTACK_MODS` bytes `+0xac`/`+0xb0`~~ resolved
  2026-09-21: element / race-killer overrides.
* ~~Status-word bit names~~ **resolved 2026-09-21** (HIGH): 0x1 Poison, 0x2 Venom,
  0x4 Blind, 0x8 Silence, 0x10 Mini, 0x20 Toad, **0x40 Stone, 0x80 KO**, 0x100
  Petrifying, 0x200 Berserk, 0x400 Confuse, 0x800 Sleep, 0x1000 Paralyze,
  0x2000 Float, 0x4000 Curse — `battle_resolution.md` §2.4 (state/act/result
  words in §2.6–2.8).
* ~~Effect ids (0x1B) ↔ `btlefc_sp.dat` entries~~ **resolved** (noted 2026-12-09): `EffectPlay(kind + 1, effect)` indexes `btlefc_sp.dat` directly — bank `kind + 1`, entry `effect` ([effects.md](effects.md) §1.1).
* Player auto-scripts: what `BTLACT+0x18` holds for players
  (`CheckPlayerAutoCommand`).
* ~~`BSC_SetAttackStatus` bit meanings~~ **resolved 2026-09-21**: bit0 sure hit,
  1 ignore defence, 2 no row penalty, 3 MP damage, 4 heal, 5 drain, 6 may crit,
  7 weapon on-hit status, 8 fails on boss-class targets (`+0xa4`; was "ground attack"), 9 misses Float, 10 weapon specials,
  11 override element only, 12 no crit — so Jump's `status=5` = sure hit + no
  row penalty (`battle_resolution.md` §2.7). Item `+0x38` = body[32] (Throw
  power = the weapon's ATK). ~~`param[275]` (steal modifier) provenance~~ resolved 2026-09-29 (§8).

## 12. Implementing the VM in an engine (FFSmith / FFSeraph) — spec for coders

The reference implementation is `ffd/bsc/vm.py` (≈270 lines); port it, do not
re-derive it from the decompile. Contract:

1. **Load** `bsc.dat` through the container rules of §2 (keep the raw offset
   table — empty slots must alias the next record, exactly as the engine does).
2. **State per battle**: 32-frame stack + `min_priority` counter; 128 flag bytes
   and 128 s32 vars (zeroed at battle start, shared by every script); the
   result word (victory / defeat / escaped bits); per actor the fields listed
   in §5 (params 0–27, 50–56, 100–103, 200–243), flag bytes `+0x260..+0x26f`,
   s32 vars `+0x270+4k`, the four special bytes (no-death, leave-1-HP …), the
   status words of §5, `hits_taken`, the last-hit record (`attacker`,
   `command id`, `effect id`), and the script id (`+0x18`).
3. **Start points** (§3): battle start → formation hook 0 per actor; each
   scheduler pass → per-actor hook 0 once, then formation main (mode 100), then
   death hooks, counters, battle-end check, then one ready actor's turn (mode 4,
   or 2 when confused; players only if they have a script id). Enemy death goes
   through hook 3 when present. Action execution → bank-1 script when the
   ability/spell has one, else the default play action.
4. **Run loop** = `BscVM.exec()`: only the top frame; stop on yield (a wait
   condition the engine must later clear: timer, move, effect, fade, message),
   on "return" ops, or on END (pop). An `ACTION` that the engine accepts
   (`set_action → True`) yields; the action system runs; the script resumes
   afterwards.
5. **Quirks that must be reproduced** (all ARM-verified): unknown opcode = END;
   unknown IF sub-op = jump; unknown compare = false; CALC op > 8 = no change;
   `/0` and `%0` = 0; 32-bit wrap; signed s16 branches (backward jumps exist);
   branch to the byte after a record = END; weighted choice bias (§6.3);
   IF_FLAG clears after reading; IF_STATUS clear uses `field & ~mask`.
6. **ATTACK (0x6E)** is the one opcode whose effect is battle maths rather than
   VM state: implement it by porting `ffd/battle/script_attack.py`
   (`bsc_attack` + the target-copy prologue, §6.2) on top of the resolution
   routines of `battle_resolution.md`; accept it with the `bscatk` / `tnphys` /
   `tnmagic` / `tacast` / `atkstat` vectors in
   `tests/fixtures/battle_oracle_vectors.json` (`ffd.battle.vectors.replay`), then
   run `tools/battle_oracle.py corpus-attack` against the retail file.
7. **Tests**: replay `tests/fixtures/bsc_vm_vectors.json` (2,137 ARM-derived
   vectors over synthetic programs — no game data, safe to vendor into the
   engine repos) and assert the same `(ret, top, pc, selected, vars, flags,
   status, actions)`. Regenerate with `tools/bsc_oracle.py export-vectors`.
   For behaviour against real data, `tools/bsc_disasm.py --json` gives every
   script as structured instructions.

Current engine status (2026-09-21): FFSmith runs no battle scripts (random
enemy attack placeholder, `Host::doEnemyAttack`); FFSeraph 0.1.18 implements
opcodes 00/01/02/07/08/09(1,4)/0B/51/52/F0/FF for script 1000 and throws
`Unsupported` elsewhere (its CALC/compare "unknown operator" throws are safe
but should become the engine behaviour above).

## 11. How to verify

```
python tools/bsc_disasm.py --validate            # corpus invariants
python tools/bsc_disasm.py --census 0x6e --form form.bin   # who uses ATTACK (any opcode works)
python tools/bsc_disasm.py --actions > actions.json       # every monster/formation action choice (ids only)
python tools/battle_oracle.py corpus-attack --bsc bsc.dat --boot boot_data.dat  # every retail ATTACK vs ARM
python tools/bsc_oracle.py lengths               # needs unicorn + pyelftools + your .so
python tools/bsc_oracle.py diff                  # reference VM vs original ARM64
python tools/bsc_oracle.py export-vectors       # regenerate tests/fixtures/bsc_vm_vectors.json
python -m unittest discover -s tests -v          # all tiers that have their inputs
```

## Mobile (preservation, 2026-10-05)

The Mobile `bsc.dat` is this container minus the bank-count word, with a big-endian 12-byte header (`ffd/mobile/bsc.py`). The Mobile VM (`c.method_785`, the jar) reads the same operands for every opcode, IF sub-op, 0x65 and ATTACK sub-op, with two exceptions:

- **EFFECT 0x1b takes 6 operand bytes** (no `p7`);
- **0xf3 has no handler** (it ends the script).

This table stays the Android authority. Details: `mobile_runtime.md` §7.
