# Behaviour: battle presentation — poses, moves and effect-driven actors

[Documentation home](../README.md) · [Section index](README.md)

*Written 2026-10-12 (FFOracle 0.17.0). What the original Android battle shows for each actor, frame by frame:
which animation an actor plays, where its object stands, which way it faces, and who decides.
Everything marked **ARM** was executed natively under Unicorn by `tools/presentation_oracle.py`
and is reproduced byte for byte by `ffd/battle/presentation.py` (vectors:
`tests/fixtures/battle_presentation_vectors.json`, schema `fforacle.battle.presentation/1`,
`docs/development/conformance_vectors.md`). **DEC** = decompile read (`libjniproxy_c.c` line `c:`),
not executed. **DATA** = the original run on the user's own retail archives (research traces; nothing
derived from them is exported). Shares the effect engine with `formats/effects.md` (§3 there is the
per-tick evaluation this page builds on).*

The short version, for an engine:

1. Every battle actor owns one **MtxObjCtrl** (BTLACT `+0x648`). Its controller (`+0x70`) holds the
   animation id and time; drawing the actor draws that animation at the object's position.
2. **Gameplay** sets only a handful of poses directly: the resting pose (`SetChrWaitAnim`), the walk
   cycle 13 while `MovePos` moves the object, 8 while casting or using an item, 1 for Defend / Cover,
   9 when knocked out, 14 for the victory pose.
3. **Everything else is an effect.** The swing, the cast, the hit reaction and its shake are keys of
   `btlefc_sp.dat` effects whose animation layers are *bound* to the actor's object: while the effect
   runs, `SetViewParam` writes the layer's animation id, time, facing, position, colour, rotation
   and scale straight into the actor's object every frame (§5). An engine that wants the original
   poses plays those effects; there is no separate pose table to look up.

---

## 1. Frame order — `BattleClass::BattleMain` (c:62884; DEC, run natively by `presentation_oracle.py trace`)

Per frame:

1. **`IsBtlWait`** (c:63238, BC+0x7df4 bits): `0x1` message key, `0x2` frame counter BC+0x7df8 (counts down),
   `0x4` objects moving (`IsObjMove` c:77685: any listed object with `+0x19` and `+0x178`), `0x8`
   effects playing (`MtxEfcManager::IsPlaying`: an active controller with `+0x1c == 0` and
   `+0x3c` bit 0 clear — controllers with bit 0 set, such as the damage digits, never hold the
   scheduler), `0x10` / `0x20` screen effects (BC+0x50 / BC+0xa8 & 0x11),
   `0x100` message, `0x200`, `0x400`. While any requested condition holds, the scheduler does not run.
2. **`BattleScadule`** (when not waiting): phase BC+0x6dfc — 1 `SetChrWaitAnim` for every present
   actor, then 2 main (actions), 3 win, 4 lose, 5 escape, 6 end, 7 teleport.
3. **Wait-pose refresh:** if BC+0x7db6 is set and none of those *unchecked* controllers is playing
   (`MtxEfcManager::IsNotCheckPlaying` c:40817: an active controller with `+0x1c == 0` and `+0x3c`
   bit 0 set), `SetChrWaitAnim` for every present actor with `+0x504 == 0`; BC+0x7db6 = 0.
   (`DamageActionExec` sets 0x7db6 when it starts a hit reaction; while the damage digits play, the
   action's own steps restore the poses first — §7.1.)
4. Status display, the BC+0x28 / +0x30 effect lists.
5. **`MtxAnmManager::Exec`**, **`MtxObjManager::Exec`** (every listed object: §2.2),
   **`MtxEfcManager::Exec`** (every effect: `SetViewParam` for frame `(int)elapsed`, which writes bound
   objects (§5), then `elapsed += speed`).
6. Particles, shake, background, palette — then the draw pass (`BattleDraw`).

Consequence: a pose set by gameplay in step 2 is drawn at animation time **1** (the object's exec in
step 5 already advanced it); a pose written by an effect in step 5 is drawn at exactly the key's time.

## 2. The actor object — `MtxObjCtrl` (0x1b8 bytes) (ARM)

| Offset | Field |
|---|---|
| `+0x19` / `+0x1a` | listed (manager draws / execs it) / exec enabled |
| `+0x1c`, `+0x20` | the object's reference ("home") point — what effect anchors read (§5) |
| `+0x28`, `+0x2c`, `+0x30` | position x, y, z (f32) |
| `+0x34` | offset (vec3, added when drawn) |
| `+0x40` | facing: the `MtxGraphics3D::Flip` value (§2.3) |
| `+0x44` | colour (4 f32) · `+0x54` rotation (deg) · `+0x58` scale (vec3) · `+0x64` size (32 × 48) |
| `+0x70` | **MtxAnmCtrl**: `+0x1a` exec, `+0x1e` draw (= object `+0x8e`), `+0x1f` status-effect flag (`+0x8f`), `+0x84` animation id (`+0xf4`), `+0x88` time f32 (`+0xf8`), `+0x8c` override id (−1 none), `+0x94` time step (1.0) |
| `+0xb8`..`+0xe8` | the drawn copy (`UpdateParam`): position + offset, facing (`+0xd0`), RGBA (`+0xd4`), rotation, scale |
| `+0x170` | mirrored side (set by `SetChrWaitAnim`; an effect's key facing is XOR-ed with it) |
| `+0x174` | afterimages (`& 3` extra copies at +12 / +24 / +36 px) |
| `+0x178`..`+0x19c` | the move: moving flag, step, steps, start (vec3), target (vec3), end animation |
| `+0x1b0` | exec counter |

### 2.1 Animation controller

`SetAnimeID(id)`: id, time 0. `MtxAnmCtrl::Exec`: `time += step` when exec is on. `Draw` draws the
override id if ≥ 0, else the id, at frame `(int)time`, translated to the drawn position, after
`Flip(+0xd0)`, rotation and scale (c:37075).

### 2.2 `MtxObjCtrl::Exec` (c:49230) — ARM

1. The drawn copy is taken from the **current** position (so the drawn position lags the logical one
   by one frame while moving).
2. If moving: `step < steps` → `step += 1`, `t = step / steps`, position = `start + (target − start)·t`
   per axis as **one fused multiply-add** (ARM-confirmed: separate rounding fails 4 / 150 vectors);
   otherwise stop and, if the end animation is ≥ 0, `SetAnimeID(end)` and end = −1.
3. `MtxAnmCtrl::Exec`. 4. `+0x1b0 += 1` (always).

### 2.3 Facing

`Flip(n)` mirrors only for n = 1..7 (1 = mirror x, 2 = mirror y, 3 both, 4–7 quarter turns); every
other value — **8, 9**, … — is the identity (`formats/effects.md` §4.2). Gameplay writes 0 / 1;
effect keys write their own values (the retail sword swing keys 8). `SetChrWaitAnim` only toggles
bit 0, so an actor left at 8 by an effect and then mirrored gets 9: **still unmirrored** until
something writes 0 / 1 again (DATA: the attacker keeps facing 8 from the swing until it walks back).

## 3. Moves — `BattleClass::MovePos(actor, x, y, frames, end)` (c:72751) — ARM

1. `dx = (int)(pos.x − (float)x)` — a **signed** truncation (ARM: an unsigned conversion fails
   60 / 150 vectors); nothing happens (returns 0) when `dx == 0` and `(int)pos.y == y`, or when
   BTLACT `+0xb9` bit 2 is set.
2. `frames == −1` → `|dx| / 12` (12 px per frame; `MATH_ABS` of INT_MIN stays negative → a jump).
3. `frames < 1` → **jump**: position (x, y, 0); if `end ≥ 0`, `SetAnimeID(end)`; return 1.
4. Otherwise `SetMove(x, y, 0, frames, end)`; for the party, or an animated monster (`+0x628`), facing
   = the sign bit of `dx` (walking right → 1); **`SetAnimeID(13)`** (the walk cycle). Returns 1.

The end animation is applied by the exec on the frame *after* the last step (§2.2), so a 2-frame
step is: frame 1 x − 12, frame 2 x − 24 (still 13), frame 3 the end pose.

The callers (DEC, traced DATA). `MoveActionPos` and `MoveBasePos` also set the object's reference
point `+0x1c / +0x20` to the target first — effects anchored to "the base object now" follow the step.

| Caller | Target | Frames | Animation | Facing |
|---|---|---|---|---|
| action step `MoveActionPos` (c:86877) | party `376 + 12·slot` (`400 + 12·slot` with `+0xbd` bit 7); a monster its home (no step) | `\|dx\|/12` (2 from the front row) | 13, end −1: **stays 13** after arriving, until an effect or a pose replaces it | sign of dx (0) |
| back home `MoveBasePos` (c:72605) | home (`+0x63c`, `+0x640`); a Confused party member (status bit 10) `376 + 12·slot`, which sets `+0xbc` bit 15 | `\|dx\|/12` | 13 → 0 | then **overwritten**: 1 with `+0xbd` bit 7 (or a Confused enemy), else 0 — walking back faces left |
| **entry** `AppearBtlCharacter` (c:78756) | home; the object starts at **home x + 272** | **12** (fixed) | 13 → 0 | sign of dx (0) |
| **victory** `BattleScaduleWin` step 0 (c:71583) | home, a Confused member `376 + 12·slot` | `\|dx\|/12`, end 0 | 13 → 0 | sign of dx (walking right: 1) |
| **escape** `BattleScaduleEscape` step 0 (c:72137) | x = **680**, y = the object's reference y | `\|dx\|/12`, < 12 px jumps | 13 (end −1: keeps running) | sign of dx (1) |

Party home x in layout 0: `400 + 12·slot` (front row) or `412 + 12·slot` (back row); the wide layout
(GameClass+8 == 1) uses `440 / 460 + 8·slot`. Entry skips the run-in for KO / Stone members, and for
preemptive / back attacks (BC+0x7de8 & 7: placed at home; bits 1–2 → facing 1). Monsters are placed
at their formation position at once; a back attack (bit 0) faces static monsters with 1.

## 4. The resting pose — `SetChrWaitAnim` (c:66786) — ARM

Inputs: status `+0xb4`, state `+0xb8`, `+0xbd` (bit 7 = `+0xbc` bit 15, set for a Confused party
member), `+0xc1` bit 0, `+0xc3` bit 0, the action byte `+0x504`, the lock `+0x629`, the override
`+0x638`, BC+0x7dec (the battle's control flags).

1. `anim = +0x638`; if `+0xb8 & 0x20000`: `anim = (+0xb4 & 0x30) ? 0 : 10`.
2. **`+0x629` set → return** (nothing else changes).
3. **Mirrored** = `+0xbd` bit 7, or (enemy and status bit 10): facing bit 0 = mirrored (other bits
   kept), `+0x83c` = mirrored, object `+0x170` = mirrored.
4. If `+0x504 == 0` (not acting): `+0x62b = 0`; **KO** (status bit 7) → 9; else **weak**
   (`+0xb4 & 0x594f` or `+0xb8 & 0x20000001` — `+0xb8` bit 29 is "HP ≤ max/8", bit 0 Doom) → 3; else
   `+0xb8 & 0x13900000` (bit 20 = defending, set by Defend) or `+0xc1` bit 0 → 1; else keep. Then the **run-away pose**: a party member
   with `+0xb8 & 0x20002 == 0`, not (status & 0x1ec0 or `+0xb8` bit 1), not mirrored, and BC+0x7dec
   bit 0 set → **13**, `+0x62b = 1`, facing |= 1, and skip step 5.
5. `+0xb8` bit 1 → the status effect is released (§4.2) and the controller flag `+0x8f` = 1.
6. `SetAnimeID(anim)`; `+0x8f`.
7. If `+0xc3` bit 0: `SetChrStatusNoDisp`. Else, when not acting: `SetChrStatusDisp`, and — unless
   KO / `+0xb8` bit 1 / the 1-pose / running, or a status effect already plays — when `+0x190 > 0`,
   **`EffectPlay(+0x190, +0x194, object, NULL, variant +0x198, 7, +0x17c)`**: the looping status
   effect (sleep bubbles etc.), kept in `+0x188`, not auto-released, flagged mirrored when `+0x83c`.

### 4.1 `SetChrStatusDisp` (c:80300) — the status overlay

Returns for an absent actor. `+0x62a == 0` → `SetStatusPal` (palette tint). Enemies without an
animated model stop there. Unless KO or `+0xb8` bit 0: the **first** status bit of
12 → overlay 4, 11 → 2, 9 → 10, 3 → 1, 14 → 6, 2 → 0, 1 → 9, 0 → 8, then `+0xb8` bit 29 → 7,
status bit 8 → 5, status bit 10 → 3. With an overlay and `+0x62b == 0`: `+0x838 = overlay`,
`+0x834 = 1`; otherwise `+0x834 = 0`. Always `+0x505 = 1`. (Overlays are `sysanm` record 3,
`formats/mobile_graphics.md`.)

### 4.2 Releasing the status effect (`SetChrStatusNoDisp`, the `+0xb8` bit-1 branch)

Controller `+0x1c = 0`, `+0x18 = 1`, unlinked from the manager's active list, `Finalize`,
`Initialize`, pushed on the free list; `+0x188 = 0`. NoDisp also clears `+0x834` and `+0x505`.

**FFSeraph check:** `EnemyWaitAppearance` (FFSeraph 0.1.16, `src/battle_presentation.cpp`) matches
steps 1–5 for every case it covers (lock, the 0x20000 override, the 9 / 3 / 1 chain including
`+0xc0 & 0x100` = `+0xc1` bit 0, enemy facing, the `+0x1f` flag). What it leaves out is party-only
(the run-away pose) or side effects (overlay, status effect), as its document says.

## 5. Effect-driven poses — bound layers (ARM)

**Binding** (`EffectPlay`, c:77002, DEC; `formats/effects.md` §1.1): for each drawable layer of kind
2 / 3 whose source `a` is 0 (base) or 1 (target), the *first* such layer per side binds that side's
object (`MtxEfcCtrl::SetObjCtrl`: the reference table `+0x100`, entry `+0x20·layer + 0x18`); later
ones get a child animation controller. So an effect "plays on" the actor itself.

**Writes** (`MtxEfcData::SetViewParam` c:39148, after the layer's channels were evaluated as in
`formats/effects.md` §3.1). For each drawable layer with a bound object, **only on ticks where the
layer's channel 0 found a key**:

```
pos      = final position (+0xa4..)            # position + polar offset
if not nested:  pos += anchor (+0x98..)
if layer is a child (flag ≠ 0):  pos += last parent's anchor;  pos += last parent's final position
obj.x, obj.y = pos.x + (int)view_w/2, pos.y + (int)view_h/2      # view = controller +0x110; C division
obj.z = 0
obj.colour = layer colour (+0x6c);  obj.rotation = +0x5c;  obj.scale = +0x60
if kind == 3:
    obj.draw   = (content +0 == 1)
    obj.anim   = content h@6
    obj.time   = content h@8, + speed (f@0xc) · (f − key frame) when mode (h@4) == 0   # one fused multiply-add
    obj.facing = obj.facing_copy = content h@0xa, XOR 1 when obj +0x170 (mirrored)
    if visible:  UpdateParam (the drawn copy follows at once — no one-frame lag)
```

"Last parent" = the most recent non-child drawable layer (its anchor and final position), zero before
the first. The position is screen-absolute (the anchors carry the object's reference point, §3.1 of
`formats/effects.md`), so a reaction effect that keys x −4, 0, −2, 0, −1 around the victim's anchor
*is* the shake. When the effect ends nothing restores the object: the next gameplay pose
(`SetChrWaitAnim`, a move) takes over.

## 6. Which effects an action plays (DEC; entries checked against the DATA traces)

| Call | Bank / entry | Base → target | Notes |
|---|---|---|---|
| `PlayAttackMotion` (c:86908) | **2** / `hand + 2 + 2·item+0x56` (no item in that hand: `hand + 2`; status bit 4 → 1; bit 5 → 0) | attacker → first target | variant `item+0x5a`; draw order `slot + 2` (enemies 1); only animated actors (`+0x628`) |
| `PlayAttackEffect` (c:86983) | **4** / `item+0x58 − 1` (weapon id `+0x17c`; none or status & 0x30 → 0) | attacker → each hit target | `item+0x58 < 1` → none; a script can override bank / entry / variant (BC+0x81a8..) |
| `SetChrWaitMotion` / `SetChrWaitAnim` (DEC, `libjniproxy.so_new.c`:96288 / 69545) | `BTLACT+0x190` / `+0x194` | actor → none | the waiting effect: played into `+0x188` while that is empty and the bank > 0, variant `+0x198`; set by `ChrActionMagic` from magic +0x4c / +0x51 (a spell's caster effect; [battle_resolution.md](battle_resolution.md) §3.2) and by BSC 0x1D WAIT_EFFECT (no retail use); `ClsWaitEffect` stops and clears it (added 2026-12-09) |
| `DamageActionExec` (c:70812) | **1** / `side ≠ 0` (party 0, monsters 1) | victim → attacker | the hit reaction; sets BC+0x7db6 |
| `PlayDamageEfc` / `PlayMissEfc` / `PlayStanEfc` | **0** / 0 (3 with BC+0x7db3) / 1 / 2 | victim | digits, "Miss", stun |
| `PlayMagicStartEffect` (c:87277) | **3** / `magic+0x10 − 1` (< 16) | caster | with `+0x62c` and `+0x628` only; waits (0x7df4 bit 3) |
| `PlayTargetMagicEffect` (c:87326) | **4** / `magic+0x46 − 1` per target (groups: `+0x48` / `+0x4a`) | caster → target | variant `magic+0x4e`; draw 7 (0 with `+0x56` bit 1); mirrored on a party target unless `+0x56` bit 2 |
| `ChrActionStart` / `SetMagicTarget` | 1 / 6, 1 / 0x19 | | command-start flashes |

Direct gameplay poses: **0** after an attack / spell (`ChrActionMagic`, the attack step), **1** Defend
and Cover (`ChrActionProtection` c:89515), **8** casting and using an item (with `+0x62c`; an item
also sets the frame counter to ≥ 10), **9** KO (`DeadBtlCharacter`, the monster deaths), **13** every
move, **14** victory (`BattleScaduleWin` step 1, facing 0, every standing member).

## 7. Retail timelines (DATA — `presentation_oracle.py trace`, the user's own archives)

Frame 0 = the first frame the action's step runs. Party member 0 at home (400, 80), monster at
(140, 116); attacker sword = item 1 (motion 1, hit effect 5), unarmed = item 0.

| Action | Timeline |
|---|---|
| **Attack (sword)** | f0–1 step forward (13; x 388, 376), f2 arrived (still 13) · f5 **2/4** (swing) + **4/4** (hit flash) start: attacker 4 (facing 8) · f9 10 · f14 0 · f16 **0/0** digits + **1/1** reaction on the monster: 7, x 136 → 140 → 138 → 140 → 139 → 140 over 11 frames · f33 monster back to its wait pose, HP applied · f44 walk back (13, 2 frames, facing 0) · f46 0 |
| **Attack (unarmed)** | as the sword with 2/2 + 4/0; the 10-pose is keyed 2 px further (x 374) and the walk back starts there |
| **Attack (two hands)** | the sword sequence twice from the same spot (second swing at f49) before one walk back |
| **Enemy attack** | f8 **4/0** (no step, no pose: a static monster) · f21 **1/0** on the party victim: 7, x 417 → 412 → 415 → 414.4 → … → 412 (interpolated) · f34 0 — or **9** when the hit knocks it out |
| **Fire (black)** | step forward · f5 **3/1** (cast start), caster **8** for 35 frames · f40 0 · f48 **4/29** on the target · f78 **1/1** reaction, HP · f94 walk back |
| **Cure (white)** | step forward · f5 **3/0**, 8 · f40 0 · f48 **4/33** on the ally · f79 HP · f84 walk back |
| **Potion** | step forward · f5 **8** for 11 frames (no start effect) · f16 0 · f19 **4/33** · f50 HP · f55 walk back |
| **Defend** | f2 **1** (no step) |
| **Victory** | step 0: standing members walk home (`\|dx\|/12`, a Confused member to 376 + 12·slot) · ≥ 10-frame wait · all standing members **14**, facing 0 |
| **Escape** | every standing member runs to x 680 at 12 px/frame, 13, facing 1 (from 400: 23 frames), stays 13 |
| **Entry** | every standing member runs in from home + 272 over 12 frames (22.67 px/frame), 13 → 0; then phase 1's `SetChrWaitAnim` (a Confused member turns to face right) |

### 7.1 The steps behind those timelines (DATA, `presentation_oracle.py trace` with the wait bits logged)

The scheduler runs one step of the current action on every frame `IsBtlWait` leaves free (§1), so a
timeline is a list of steps plus waits: object moves (bit 4), checked effects (bit 8) and the frame
counter (bit 2: set to at least *n*; each later frame decrements it and holds that frame). Per action,
in order (`n ×` = that many steps with no visible change — the action state machine advancing):

| Action | Steps (each on a free frame) |
|---|---|
| Attack (one hand) | `MoveActionPos` → 2 × → swing (`PlayAttackMotion` 2/x + `PlayAttackEffect` 4/x) → 1 × → hit (digits 0/0 + reaction 1/side on the victim, counter 15) → 1 × → resting poses (`SetChrWaitAnim`, attacker and victim, counter 10) → `MoveBasePos` → next actor |
| Black magic with damage | `MoveActionPos` → 2 × → cast (3/x) → caster 0 → 2 × → target effect (4/x) → 5 × → reaction (1/side; HP lands) → resting poses → 3 × → `MoveBasePos` → next |
| White magic / item, no damage | `MoveActionPos` → 2 × → cast (3/x), or for an item pose 8 + counter 10 → caster 0 → 2 × → target effect (4/x) → 6 × → HP lands → 4 × → `MoveBasePos` → next |
| Defend | 2 × → pose 1 (counter 2) → 1 × → resting poses (1 while defending, counter 10) → next |
| Enemy attack (static monster) | 1 × → flash (counter 6) → attack effect (4/0) → 1 × → reaction (1/0 on the party victim) → 3 × → resting poses (counter 10; **9** for a knocked-out victim) → next |
| Victory | walk home (counter 10) → pose 14 |
| Entry | `AppearBtlCharacter` (counter 5, the run-in) → phase 1: resting poses for everyone |

These lists are what the traced actions did with the user's data; the state machine behind them
(`ChrActionExec` and its action routines) is FFOracle's `ffd/battle/action.py`, ARM-verified as
gameplay (`fforacle.battle.action/1`). An engine that runs that machine gets the steps for free; one
that does not (FFSmith) can replay the lists.

## 8. Engines

* **FFSeraph** (Astra): §1 (frame order, wait bits) and §4 are what appearance / ATB / action
  presentation need next; §4's selector is confirmed against FFSeraph's `EnemyWaitAppearance`; §5 is
  the missing piece for actor poses during effects (FFSeraph's effect player already evaluates the
  layers — it needs the bound-object writes and EffectPlay's binding).
* **FFSmith** (0.6.0, with a bake from FFOracle 0.17.0): ports §2–§5 (`Engine/src/data/btl_present.*`,
  `btl_effect.*` — a C++ unit test replays FFOracle-model frames bit for bit, a retail test checks the
  sword swing and the reaction shake against §7), plays the §6 effects' actor-bound layers from the
  baked `btlefc_sp.dat` and replays the §7.1 step lists (Engine `docs/systems/rendering.md`).
