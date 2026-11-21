# Format & behaviour: image effects (MtxEfcCtrl) — archive, field lifecycle, per-tick evaluation

[Documentation home](../README.md) · [Section index](README.md)

*Rewritten 2026-09-28 (FFOracle 0.11.x; §4 rendering added the same day); audit snapshot 2026-11-19. Replaces the 2026-06-10 "viewer-only, largely undecoded"
page. Everything below is **HIGH, ARM** unless labelled otherwise: executed natively under Unicorn
by `tools/effect_oracle.py` and reproduced by the models `ffd/effects/lifecycle.py` and
`ffd/effects/keyframe.py`. Citations: `libjniproxy_c.c` line (c:) and ELF address (Ghidra labels
are ELF + 0x100000). The compact implementation contract for FFSeraph is
`docs/development/contract_opcode_0x25.md`.*

**Update 2026-11-19 — object-pool teardown, MEDIUM (native decompile):**
`BattleClass::ReleaseEffectWork` (c:63412) finalizes active `MtxObjCtrl` slots
with `MtxObjCtrl::Finalize` (c:49721), which releases its owned `MtxAnmCtrl`
at `+0x70` (c:36597), then reinitializes every slot and rebuilds the pool.
`FieldClass::InitEffect` and `FieldClass::ReleaseEffect` call this reset
(c:129367, c:129418). The existing effect oracle does not cover this manager-wide
teardown path.

The same effect engine (MtxEfcCtrl / MtxEfcData / MtxAnmCtrl / MtxObjCtrl, shared with battle
presentation) draws field image effects started by event opcode **0x25**. This page covers what
the field needs: §1 the data, §2 the lifecycle (ownership, clocks, triggers, the wait-15 contract),
§3 what every layer evaluates to per tick and how it is drawn, §4 how the draw calls rasterise (MEDIUM), §5 what is still open.

## 1. Data

### 1.1 `btlefc_sp.dat` (GameClass+0x4dea8) — HIGH

Two-level offset table: `i32 bank_count`, `i32 bank_offset[bank_count]` (from the archive start);
each bank: `i32 entry_count`, `i32 entry_offset[entry_count]` (from the bank start). `EffectPlay`
bounds-checks only `bank < bank_count` and `entry < entry_count` (c:77002, ELF 0x39808c). 8 banks in
the shipped file. An entry is a self-relative record of 24 section offsets:

| § | content | stride | read by |
|---|---|---|---|
| 0 | duration (i32) → MtxEfcCtrl +0x50, layer count (i32) → +0x54 | — | `SetEffectData` c:40262 |
| 1 | layers: type (0 drawable, 1 event), kind, a, b, track count, first track, child flag, pad (8 × i16) | 16 | |
| 2 | tracks: channel id (not read by the engine), key count, first key, loop count, first loop (5 × i16) — a layer's *i*-th track drives channel *i* | 10 | `SetViewParam` c:39148 |
| 3 | keys: frame, interpolation (0 step, 1 linear), value index (3 × i16) | 6 | |
| 4 | loops: start, end, limit (3 × i16) | 6 | |
| 6 / 8 / 9 / 10 / 12 | channel-0 *content* for layer kind 1 image (24 B) / 3 animation (16 B) / 4 nested effect (16 B) / 5 rectangle (20 B) / 7 circle (24 B) | as listed | `SetKeyViewParam` c:38860 |
| 13 | anchors: x source, x alignment, y source, y alignment (4 × u8) | 4 | |
| 14 | positions (vec3 f32) | 12 | |
| 15 | polar offsets: angle (deg), radius x, radius y (f32) | 12 | |
| 16 | rotation (deg, f32) | 4 | |
| 17 | scale (vec3 f32) | 12 | |
| 18 | colour (r, g, b, a f32) | 16 | |
| 19 | blend mode (i32) | 4 | |
| 20 / 22 | event-layer colours / values (only with an MtxEfcEventCtrl — battle) | 8 / 2 | |
| 23 | variant count (i32) + variant environment colours (36 B each) | — | `EffectPlay`, `Draw` |

Layer kinds (section 1 `kind`, census of the shipped file: 5 887 kind 3, 1 252 kind 4, 692 event
layers, 647 kind 0, 143 kind 1, 84 kind 5, 41 kind 7). Kind 2/3 layers take their source from `a`:
0 / 1 = the effect's base / target object (the first such layer *binds* the object, later ones get
a child MtxAnmCtrl), 2 = weapon animation, 5 = monster / character images, anything else =
animation `a/b` of `btlanm_sp.dat` (GameClass+0x4dea0; image bindings: section 0 = u32, i16, i16
count, count × (i16 group, i16 entry), c:36706). Retail keys use interpolation flags 0 and 1 only
(79 713 keys censused); any other flag makes `SetKeyViewInterpolateParam` write uninitialised stack.

### 1.2 Tables inside `libjniproxy.so` (extract, do not recompute)

* **Localisation** (ELF 0x319024, 13 rows × 6 i32): for bank 7, `SetEffect` looks the entry up in
  any column and replaces it by the column of the current language (GameClass+0xc).
  Entry 72 is in no row.
* **Sine** (ELF 0x317480, 721 f32 = sin over 0..90° in 1/8° steps) used by `SinToDeg` /
  `CosToDeg` (polar offsets). 421 of the 721 shipped values differ from `f32(sin)` in the last
  digits, so an exact port must extract the table (`keyframe.SineTable.from_so`).

## 2. Field lifecycle — opcode 0x25 to removal (HIGH, ARM)

### 2.1 Structures

* **13 effect records** at FieldClass+0x64, 0x30 bytes: `[0]` state (0 free, 1 new, 2, 3),
  `[1]` own index *k*, `[2]` flags, `[3]/[4]` source / target field-character ids (−1 in screen
  mode), `[5]/[6]` **borrowed battle-actor slots** *s*/*t*, `[7]` observe id, `[8..11]` source and
  target coordinates. The controller pointer is FieldClass+0x2d8 + 8k.
* **Borrowed actors**: BTLACT *i* = GameClass+0x44f28 + 0x840·i (`+0` present byte, `+0x648`
  MtxObjCtrl*). An effect takes **two**: *s* = first free of 0..11, *t* = first free after *s*.
* **Pools** (`MtxObjectAllocater<T>::Create(n)` pushes elements 0..n−1, so the first allocation
  takes n−1; frees push back on the head): MtxObjCtrl 0x20 × 0x1b8 (GameClass+0x17460), MtxEfcCtrl
  0x100 × 0x168 (+0x17438), MtxAnmCtrl 0x400 × 0xf0 (+0x17410). Each manager = head, tail, free.
* **MtxEfcCtrl**: +0x18 auto-release, +0x19 active, +0x1a playing, +0x1b nested, +0x20 position,
  +0x2c flip, +0x30 colour (RGBA, −1), **+0x34 elapsed (f32), +0x38 speed (f32 1.0)**, +0x50
  duration, +0x54 layers, +0x100 per-layer bindings (0x20: image, MtxAnmCtrl, nested ctrl, object),
  +0x108 per-layer KeyFrameParam (0xb4), +0x110 view (640, 384 — constant), +0x118 variant,
  +0x11c draw order, +0x130/+0x138 base / target object, +0x140/+0x14c their positions at start.

### 2.2 Opcode 0x25 (MoveScript c:126265, ELF 0x3d3660)

Packet `25 bank entry observe draw variant m1 x1:BE16 y1:BE16 m2 x2:BE16 y2:BE16 low`.
`flags = 0x10 << ((m1&7)·4) | 0x20 << ((m2&7)·4) | low`. Mode 0 attaches that side to the field
character whose event id is the coordinate word (not modelled); both modes ≠ 0 place both sides at
`(int)(((W−640)·0.5) + coord)` (W, H = FieldClass+0xc/+0x10, floats; truncation toward zero).
The opening packet `2507480103000201400096020000000005` → bank 7, entry 72, observe 1, draw order
3, variant 0, flags **0x3005**, source (320, 150), target (0, 0).

`AddEffect` (12 parameters, ELF 0x3c7fe4): no free record, or fewer than two free actors
(0..11 then after) → **returns NULL: no wait, the script continues in the same frame**. Otherwise:
`flags & 0xc == 0` → flags = 1 (all other bits dropped); `flags & 2` (auto-release) → observe = 0;
record state 1; flags 0x100 / 0x200 turn tile coordinates into pixels (`c << 5 | 0x10`); without
flags bit 12 / 13 a side goes through `ToScreenX/Y` (layer-0 origin, wrap, camera; `lifecycle.
FieldEffects._to_screen_1`). `SetEffect` (ELF 0x3c867c): two MtxObjCtrls at the coordinates
(size 32 × 48), actors marked present, localisation (bank 7), `EffectPlay`: one MtxEfcCtrl from
the pool appended to the manager list (clock 0, speed 1), base / target objects, variant, draw
order, per-layer bindings and **texture references** (`ReadPackBufferImage(group, entry, 0)` per
image binding of each animation layer, except animation 6/0; kind-1 layers one each). SetEffect
then stores `auto-release = flags bit1`. MoveScript sets **wait 15 with the record index** only
when AddEffect returned a record and `flags & 1`; the event returns "waiting".

### 2.3 Frame order (`FieldClass::MoveMainProcess`, ELF 0x3b43b0)

1. `MoveEvent` — every event; a waiting event runs `MoveWait` (`UpdateWait` first; wait 15 is
   released by a queued trigger **(0x10, k)** — `s_WaitTypeToTriggerTypes[15] = 16`) and, if
   released, **continues executing its next commands in the same call**.
2. **The trigger queue (FieldClass+0xf2cc, 32 entries) is emptied** (inlined loop, ELF
   0x3b4400–0x3b4500; ARM-verified for 0–32 queued triggers).
3. … characters, messages, scroll, fades …
4. `MoveEffect()` (ELF 0x3c7740): `MoveEffects` (each live record's objects placed at
   `(float)(int)(((float)coord − camera) · zoom)`; camera = FieldClass+0xfc14 = (W/2, H/2) in 2D
   mode, zoom = +0xdbb8) → `MtxEfcManager::Exec` (per active controller: `SetViewParam(frame =
   (int)elapsed)`, then `elapsed += speed` while playing; an auto-release controller whose
   `duration ≤ elapsed` is unlinked, finalized and freed) → `MtxObjManager::Exec` → the **record
   scan** below → the draw list FieldClass+0xdc60 is rebuilt from the manager list.

**Record scan** (13 records in index order): `s = GetEffectState(record)` — for each of the two
actors, the first controller whose base or target is that actor's object gives **2 if elapsed <
duration, else 1**; none → 3; combined 1 if either is 1, else 2 if either is 2, else 3. Then *if
the record is in state 1*: `s ≠ 1` → `SetTriggerEffectEnd(k)` (queue (0x10, k); dropped when 32
are queued) and the record takes `s`. Finally `s == 3` → `RemoveEffect`.

### 2.4 What that means (the contract)

* **Wait 15 is released one frame after the effect starts, not when it finishes.** Frame N runs
  0x25 (record 1) and `MoveEffect` ticks the controller to elapsed 1; with duration ≥ 2 the scan
  sees state 2, emits (0x10, k) and stores 2. Frame N+1's `MoveEvent` consumes it and the script
  continues **on frame N+1**.
* The record never leaves state 2 afterwards (only state-1 records are re-evaluated); the
  controller keeps ticking past its duration (layers loop). The effect stays until `RemoveEffect`.
* **Duration ≤ 1 without auto-release: the scan sees state 1 at once, no trigger ever — the waiting
  script hangs.** With auto-release the controller is freed on the tick where `duration ≤ elapsed`,
  the record goes to 3 and is removed (the trigger was already emitted at N if duration ≥ 2).
* **0x26 observe** (`GetEffectInfoOfObserveID`: first live record without auto-release whose
  observe id matches) → `RemoveEffect` immediately (no wait).
* **`RemoveEffect`** (ELF 0x3c7d74): record state 0; for each actor: the object is freed unless a
  layer of the controller is bound to it (then its MtxObjCtrl pool slot remains allocated after
  this per-effect cleanup; it is reclaimed by the later pool-wide `ReleaseEffectWork` reset in
  paths that release effect work), `BTLACT::Init`
  (present 0, +0x648 NULL); the controller gets auto-release 1 and `elapsed = duration + 1` — the
  manager frees it on its next tick (for a 0x26 in `MoveEvent`, later in the same frame). Anim
  controllers and nested controllers go back to their pools in layer order (`MtxEfcCtrl::Finalize`).
* **Textures are not released** by effect teardown (the effect MtxAnmCtrls have +0x1b = 0): the
  references taken in `EffectPlay` stay with the texture manager.
* **Crashes of the original** (the model raises `OriginalNullDeref`): `EffectPlay` fails (unknown
  bank / entry, empty controller pool) → the first scan sees state 3 and `RemoveEffect` reads the
  NULL controller's +0x54; the object pool cannot supply both objects → `SetEffect` calls
  `RemoveEffect` at once (same). Record exhaustion is unreachable (13 actors = 6 effects).
* A record whose auto-release controller was freed still points at it; `RemoveEffect` then reads
  its reset layer count 0 (so both objects are freed).
* A non-serial event that waits also requests field mode 0x20100 (`SetNextMode`); already in
  0x2xxxx this is no scene change (MEDIUM: decompile + ARM in that state only).

### 2.5 The opening (ARM retail trace, `effect_oracle.py retail-trace`)

| frame | MoveEvent | after MoveEffect |
|---|---|---|
| N (659) | event 3 runs 0x25: record 0, actors 0 / 1, objects 31 / 30, controller 255 (duration 2, 4 layers), 3 × texture (3, 38, 0); wait (15, 0) | elapsed 1.0, state 2, **trigger (0x10, 0)** |
| N+1 | wait released, **event 3 resumes** (and here ends) | elapsed 2.0, record stays 2 |
| N+2 … | — | elapsed 3.0, 4.0 …; the logo stays until event 1's `RemoveEffect(1)` |

## 3. Per-tick evaluation and drawing (HIGH, ARM byte-exact)

### 3.1 `MtxEfcData::SetViewParam` (c:39148, ELF 0x36bc64) → KeyFrameParam

Per drawable layer (event layers are skipped in the field — the event controller is NULL), the
0xb4-byte KeyFrameParam is reset every tick: +0x00..+0x3f 0 (content), +0x40 anchor bytes
0x01000100, +0x44 position (0,0,0), +0x50 angle 0, +0x54 radii (0,0), +0x5c rotation 0, +0x60 scale
(1,1,1), +0x6c colour (1,1,1,1), +0x7c blend 1, +0x90 0, +0x98..+0xaf 0, +0xb0 0 (+0x80..+0x8f and
+0x94 keep their previous values). Then for track *i* (= channel *i*):

1. **Loops**: `f = frame`; for each loop in order: stop if `f < start`; if `end ≠ start`,
   `start ≤ end` and (`limit < 1` or `f ≤ limit`): `f = start + (f − start) mod (end − start)`.
2. **Key**: binary search of the track's keys for an exact frame match, else the last key before
   `f`; none (all keys after `f`) → channel keeps its default.
3. **Copy** (`SetKeyViewParam`) the key's value: ch0 content (kinds 1/3/4/5/7), ch1 anchor bytes
   → `CalcAnchorPosition` → +0x98 (x, y, 0) and +0xb0 = 1 (skipped for nested controllers), ch2
   position, ch3 polar (angle, rx, ry), ch4 colour, ch5 scale, ch6 rotation, ch7 blend.
4. **Interpolate** when the key's flag ≠ 0, `key.frame < f` and a next key exists: flag 1 →
   `w = (f − key.frame) / (next.frame − key.frame)`, each component `a + w·(b − a)` as one fused
   multiply-add. The destination `b` is **the next key's value for ch0 (kinds 5 and 7 only) and ch1
   (its anchor)**, but **the next *table entry* (value index + 1) for ch2–ch6** (not the next key's
   value). Kind-7 content's second word is an int (`(int)` of the result).
5. ch0 with a key sets +0x94 = key frame, +0x90 = f (both f32).

Afterwards the final position +0xa4 = position; `rx ≠ 0` → `x += rx · CosToDeg(angle)`, `ry ≠ 0` →
`y −= ry · SinToDeg(angle)` (fused; table sine). **CalcAnchorPosition** per axis: source 0 screen
(`0 + size·(align−1)/2` with size = view), 1/5 base object now (+0x1c/+0x20), 2/6 target object
now, 3/4 base / target *at start* (+0x140/+0x14c, captured **before** MoveEffects converted the
coordinates); object references add `−view/2` and use the object's size (+0x64/+0x68 = 32 × 48);
alignment is a signed byte; a NULL object gives `−view/2`.

**Bound objects** (battle): after the layers are evaluated, a layer whose reference-table entry holds an
`MtxObjCtrl` (the base / target object `EffectPlay` bound to it) writes its position, colour, rotation,
scale and — for animation layers — the animation id, time and facing into that object, on ticks where
its channel 0 found a key. That is how battle effects pose actors: `formats/battle_presentation.md` §5
(ARM-verified, `ffd.battle.presentation.bound_layer_writes`).

### 3.2 `MtxEfcData::Draw` (c:39570, ELF 0x36c590)

Field effects are drawn inside `DrawMapAll` (c:109567), sorted with map layers and characters;
the effect's sort key is `draw_order << 16 | 0xffff` in 2D mode, `draw_order << 16` in 3D mode
(**HIGH, ARM 2026-10-20**: `maps.md` "Draw order", `ffd/field/draw_order.py`). The matrix
stack is the field's centred 2D ortho (x right, **y down**, origin = screen centre;
`Ortho(−W/2, W/2, H/2, −H/2)`), so a world point (x, y) is screen pixel (x + W/2, y + H/2).
Sequence (`keyframe.draw_ops`): push; translate(controller position + (320, 192)) unless nested;
per drawable layer: push; blend; [child layers (flag set, index ≥ 2): the last parent's anchor,
flip, final position, rotation, scale, and its colour multiplied in]; translate(anchor) if set;
flip (unless a child after layer 0); position through `SetTransposeMatrix` (the field passes
FieldClass+0xdbd0, identity in 2D mode); rotate(z, deg · 0.017453292); scale(x, y, z, 1); colour =
controller colour × layer colour; if content visible (+0 == 1) and alpha > 0: kind 1
`DrawImageEx(−w/2, −h/2, w, h, u, v, w, h, flags, rgba, 9)`, kind 3 MtxAnmCtrl with animation id
(+6), **frame = start (+8) + speed (+0xc) · (+0x90 − +0x94)** when +4 == 0, flip (+0xa), rgba, kind
5 rectangle, kind 7 circle; pop. `color4f::ToRGBA` = `(int)(r·255) << 24 | (int)(g·255) << 16 |
(int)(b·255) << 8 | (int)(a·255)` with no clamping.

### 3.3 The opening effect 7/72 (ARM retail trace, identical every tick except the frame)

Layer 0 is an event layer (ignored in the field). Layers 1–3 are kind-3 animation layers of
`btlanm` 7/3 (texture 3/38/0) with one key each at frame 0 and a loop (0, 2): content visible,
animation ids **3, 0, 1**, start frame 0, speed 1.0, flip 0; anchor bytes 01 01 01 01 (base object,
centred) → (−320, −234); position 0; defaults elsewhere. The base object sits at (0, −42) after
MoveEffects (record (320, 150) − camera (320, 192)). Draw: translate(320, 192) · translate(−320,
−234) · translate(0, 0) → world (0, −42) → **screen (320, 150)**; each layer's MtxAnmCtrl gets
frame **0.0 on even ticks, 1.0 on odd ticks** (f loops 0, 1), colour 0xffffffff, blend 1. The
sprite frame shown for animation time 0/1 is `MtxAnmData::CalcFrameIndex` (FFSeraph already has
MtxAnmData, NATIVE_PREVIEW.md).

### 3.4 `MtxEfcCtrl::Draw` down to OpenGL — HIGH (ARM, 2026-10-26)

`MtxEfcCtrl::Draw(gfx, matrix)` is `MtxEfcData::Draw(ctrl + 0x40, gfx, refs +0x100, params
+0x108, position +0x20, matrix, flip +0x2c, colour +0x30, nested byte +0x1b, variant +0x118)` when
the data (+0x48) is set. Model: `keyframe.draw_ops(…, tag_layers=True)` (§3.2) →
`graphics3d.apply_efc_ops` (`ffd/images/graphics3d.py`): push, translate, per drawn layer push,
`SetBlendMode`, the parent's / own translate, flip, `SetTransposeMatrix` (or translate),
`RotateRad(z)`, scale, the content, pop; `SetBlendMode(1)`, pop. Content: kind 1
`DrawImageEx(tex, −w/2, −h/2, w, h, u, v, w, h, orientation, colour, 9)` on the layer's texture
(`EfcRefObj` +0); kind 3 the layer's `MtxAnmCtrl` (+8) with time, position 0, animation, flip and
colour written, then `MtxAnmCtrl::Draw`; kind 5 the colour register then `DrawRect` /
`FillRect`; kind 7 the colour register then `DrawCircle(0, 0, r, n)`, or the coloured
`FillCircle(0, 0, r, centre, rim, n)`. The first packed colour supplies vertex 0;
the second supplies every rim vertex. The channel-0 content's alpha at +0x10
is the centre alpha and +0x14 the rim alpha. The older labels here were reversed;
the executable graphics model already used the native ordering. Rechecked
2026-11-21 on retail 6/51, 6/52 and 6/58 through original controller initialization,
SetViewParam and Draw down to GL (24 profiles, 32 fans). Evidence:
`tools/fieldview_oracle.py` family `efcgl` —
controllers built natively (`MtxEfcCtrl::Initialize` / `SetEffectData` on a synthetic record,
`SetViewParam` at a frame) and drawn down to GL with real `MtxAnmCtrl` objects: 150 / 150, 0
mismatches (2026-10-27); mutation of `graphics3d.apply_efc_ops` with the matrix routines the frame
calls against the fixture: 146 mutants, 138 killed, the 8 survivors equivalent (`maps.md` "The
frame").

Read from the ARM code, **not modelled** (the model raises): the **variant environment colour**
— with variant ≥ 0, nested bit 0 clear and variant below the data's count (+0x80), each drawn
layer first loads the env colour mode and colours (+0x5bc / +0x5c0 / +0x5d0) from the data's
table +0x88 (0x24-byte entries: mode, four env, four add colours) and afterwards calls
`ResetEnvColorMode` — mode 0, env (1, 1, 1, 1), add (0, 0, 0, 1): the defaults, not what was set
before; and **kind 4** (a nested effect, unless nested bit 0): the child controller
(`EfcRefObj` +0x10) gets position 0, time = start (+8) + speed (+0xc) · (+0x90 − +0x94) when +4
= 0, flip = +6, the colour; then its `SetViewParam`, its clock (+0x34 += +0x38 when +0x1a) and
its `MtxEfcData::Draw` without a matrix.

### 3.5 Drawing effect objects — HIGH (ARM, 2026-10-26)

Reference model `ffd/effects/obj_draw.py`. Evidence: `tools/fieldview_oracle.py` family `objdraw`
(`FieldClass::DrawEffect` → `BattleClass::ObjCtrlWorkDraw` → `MtxObjManager::Draw` →
`MtxObjCtrl::Draw` on synthetic object lists, the controllers' draws down to GL, then the
controllers' bytes): 150 / 150, 0 mismatches (2026-10-27); mutation of `obj_draw.py`: 53 mutants,
48 killed, the 5 survivors equivalent (the trail phase's sign conversion — the phase is only
compared with 1..3 — and 0x5858b0 ± 1, which gives the same alpha for every byte).

* `FieldClass::DrawEffect(gfx)` = `BattleClass::ObjCtrlWorkDraw` of the GameClass's battle object
  (GC+0x44d80), which draws the object manager `GetObjManager()` = GC+0x17460: a linked list
  (head at +0, next at object +8); each object with byte +0x19 set is drawn, in list order.
* `MtxObjCtrl::Draw`: the object's `MtxAnmCtrl` is at +0x70. With no afterimages (+0x174 & 3 =
  0) it is drawn as it is. With k = 1..3 afterimages it is drawn k + 1 times at x + 0, 12, 24, 36
  (y, z unchanged): the first copy with alpha (A · 0x5858b0) >> 23 (≈ 0.69 A), copy i ≥ 1 with
  A >> 2 & 0x3f when the object's counter (+0x1b0) mod (k + 1) = i, else A >> 1 & 0x7f; every
  copy takes its rotation from +0x54 (into the controller's +0x74). The position and colour are
  put back afterwards; the rotation keeps +0x54.

## 4. Rendering the draw stream (HIGH for the OpenGL calls — ARM, 2026-10-20)

What `MtxGraphics3D` does with the §3.2 stream, down to the OpenGL ES 1.1 calls: the reference
model is `ffd/images/graphics3d.py`, verified by `tools/gl_oracle.py` (the routines run natively,
every `gl*` import logged with the matrices, colours and vertex arrays it is handed; 6 families,
640 vectors `tests/fixtures/graphics3d_vectors.json` — the `camera` family (`Perspective`,
`LookAt`, fog) and the fans' closing-vertex edges added 2026-10-26; mutation check of 0.27.0:
586 mutants, 498 killed, the 88 survivors equivalent; of the camera routines, 2026-10-27: 26
mutants, 20 killed — see §6). **Every retail animation** of `btlanm_sp` / `field_anm` /
`sysanm` / `feanm` goes through the original `MtxAnmData::Draw` → `MtxGraphics3D` → GL and through
`ffd.effects.anime` → `ffd.images.graphics3d` with the same result: 11 792 frames, 386 058 GL
calls, 0 differences (`python tools/gl_oracle.py retail --file …`, diff only). What GL then
rasterises is the OpenGL ES 1.1 specification, not game code; the Effect Player
(`ffd/effects/render.py`, `ffd/services/effects.py`) stays a float64 preview of that step and
reproduces the title logo (7/72) pixel-aligned.

### 4.1 `btlanm_sp.dat` records (`MtxAnmData::SetData` c:36066 / `Draw` c:36132) — HIGH (ARM, 2026-10-20)

Playback (`CalcLoopFrame`, `CalcFrameIndex`, `Draw`, `MtxAnmCtrl`) is now ARM-verified, including every retail animation (`formats/animations.md` "Playback"; `tools/anm_oracle.py`). `color4b::Mul` rounds down, and `GetAnimeRect` returns x, y, w, h. §4.2 (what `MtxGraphics3D` does with the calls) is ARM-verified too.

Bank/entry archive like `btlefc`; a record is 6 section offsets (from the record start):

| § | content | stride |
|---|---|---|
| 0 | u32 animation count, i16 sprite count, i16 image count, then image count × (i16 group, i16 entry) texture bindings | — |
| 1 | sprites: image index, u, v, w, h (i16) | 10 |
| 2 | animations: key count, first key, loop count, first loop (i32) | 16 |
| 3 | loops: start, end, limit (i16) — `CalcLoopFrame`: stop at the first loop with f < start; apply `f = start + (f − start) mod (end − start)` when end ≠ start, start ≤ end and (limit < 1 or f ≤ limit) | 6 |
| 4 | keys: duration (i16), part count (i16), first part (i32) — `CalcFrameIndex`: subtract durations until negative, else the last key | 8 |
| 5 | parts: sprite (i16), x, y (i16), **two i16 never read (retail 1, 1)**, orientation (i16 @+0xa), colour (4 bytes @+0xc stored **A, B, G, R**), rotation (f32 @+0x10, degrees about +z) | 20 |

`Draw(anime, time, pos, flip, colour)`: push; translate(pos); `Flip(flip)`; per part of the
key: skip sprite < 0 or ≥ sprite count, skip image < 0 or **> image count** (retail tests `<=`), skip a null texture;
colour = part colour × call colour (`color4b::Mul`, skipped for −1); push; translate(x, y);
rotate(rot°); `DrawImageEx(tex[image], 0, 0, w, h, u, v, w, h, orientation, colour, 9)`; pop.
A per-record half-texel flag (`this[0x14]`: u, v + 0.5, w, h − 1) exists; retail effects do not
set it. `MtxAnmCtrl::Draw` for an effect layer: push; translate(ctrl position); `Flip(ctrl
flip)`; rotate; two scales (identity here); `MtxAnmData::Draw(anime id, (int)frame, 0, flip 0,
colour)`; pop.

Texture binding (group, entry) → `efcimg{group}_{entry}_0.dat` (`BattleClass::ReadPackBufferImage`,
format string `efcimg%d_%d_%d.dat`); kind-1 image layers use (a, b, 0). The shipped files come in
three encodings: `ICP` paletted (`ffd.containers.obb.decode_icp`), plain PNG, and `INP\0` + PNG.

### 4.2 `MtxGraphics3D` → OpenGL ES (HIGH, ARM 2026-10-20)

* **Matrices are kept on the CPU** and loaded with `glLoadMatrixf` after every change: two
  current column-major `matrix44` at +0x1c (`GL_MODELVIEW`, index 0) and +0x5c (`GL_PROJECTION`,
  index 1), the index in use at +0x18 (`SetMatrixMode`). Each operation multiplies the current
  matrix on the right with `matrix44::Mul`: `out[4j+i] = fma(A[12+i], B[4j+3], fma(A[8+i],
  B[4j+2], fma(A[4+i], B[4j+1], fma(A[i], B[4j], 0))))`, fused binary32. `Translate` skips
  (0, 0, 0), `Scale` skips (1, 1, 1, 1), `RotateRad` skips angle 0, `Flip` skips 0.
  `PushMatrix` copies **both** matrices into slot `depth` (+0xa0 + 0x80·depth; 8 slots — deeper
  pushes only count) and calls `glPushMatrix`; `PopMatrix` (depth > 0) restores both from slot
  depth − 1 when it is below 8, each reloaded under its own `glMatrixMode`, then puts the mode back
  and calls `glPopMatrix`. `Set2DModeMatrix(w, h)`: projection = `Ortho(0, w, h, 0, 0, 1024)`,
  modelview = identity. `SetTransposeMatrix(x, y, z, M)` multiplies in translate(x, y, z) · M.
* **Flip** (`CalcFlipMatrix` c:35512): n in 1..7 reads four 7-entry f32 tables at ELF 0x317fc4 /
  0x317fe0 / 0x317ffc / 0x318018 into m00 / m01 / m10 / m11 (column-major GL):
  1 (−1,0,0,1) mirror x · 2 (1,0,0,−1) mirror y · 3 (−1,0,0,−1) · 4 (0,1,−1,0) · 5 (0,1,1,0) ·
  6 (0,−1,−1,0) · 7 (0,−1,1,0); any other non-zero n multiplies by the identity (still loaded).
* **RotateRad(axis, a)**: the axis is normalised (`1 / sqrt(x² + y² + z²)`, fused; a zero axis
  gives 0), sine and cosine come from the 721-entry table at ELF 0x317480 (`Sin` / `Cos`, the
  table `SinToDeg` uses): sin at `trunc(8·deg)`, cos at `trunc(8·(90 − deg))` with deg =
  `a · 57.29578` (binary32). `MtxAnmData::Draw` rotates about (0, 0, 1) (ELF 0x318034).
* **DrawImageEx(tex, x, y, w, h, u, v, tw, th, orient, rgba, anchor)** (c:46598): nothing at all
  for a texture without a GL name. Anchor bit 1 → x −= w′/2, bit 2 → x −= w′, bit 4 → y −= h′/2,
  bit 5 → y −= h′ (w′, h′ = `(int)w`, `(int)h`, swapped when orient bit 2 is set; halves truncate
  toward 0; the centre bit wins); anchor 9 = top-left. Orientation gives an origin shift and the
  two edges the texture's u and v axes run along: 0 (and anything outside 1..7): e1 (w,0), e2
  (0,h) · 1: x += w, e1 (−w,0) · 2: y += h, e2 (0,−h) · 3: both · 4: y += w, e1 (0,−w), e2 (h,0)
  · 5: e1 (0,w), e2 (h,0) · 6: x += h, y += w, e1 (0,−w), e2 (−h,0) · 7: x += h, e1 (0,w), e2
  (−h,0). The quad is a 4-vertex `GL_TRIANGLE_STRIP` of 2D vertices (P, P + e1, P + e2,
  P + e1 + e2 with fused multiply-adds, then + the anchor offset); texcoords are
  `(int)u / pw`, `(int)(u + tw) / pw`, `(int)v / ph`, `(int)(v + th) / ph` over the
  **physical** size (texture +0x40 / +0x44). Calls: `glEnable(TEXTURE_2D)`, `BindTexture(tex,
  colour)`, vertex / texcoord pointers and client states (the colour array off), `glDrawArrays`,
  the texcoord array off, `glDisable(TEXTURE_2D)`, the env mode back to `GL_MODULATE`.
  `DrawImage` = `DrawImageEx` with white and the given alpha, anchor 9.
* **BindTexture(tex, colour)**: `glBindTexture`; colour × the texture's colour (+0x18, RGBA). The
  graphics' env colour mode +0x5bc: **1** mixes each channel toward +0x5c0 by +0x5cc
  (`min(1, c·(1 − f) + e·f)`), **2** adds `e·f` and takes **`max(1, …)`** — the original clamps
  upward, so every channel ends ≥ 1; both switch the texture env to `GL_BLEND`, pass that colour
  (alpha 1) as `GL_TEXTURE_ENV_COLOR` and make the vertex colour the texture's additive colour
  (+0x28 plus the graphics' +0x5d0, each `min(1, …)`) with the multiplied alpha. Otherwise the
  env mode is the texture's own (+0x14, `GL_MODULATE` by default) and the vertex colour the
  multiplied one. The env mode is cached at +0x4a0 (`glTexEnvi` only on a change).
* **Shapes** take the colour register +0x4ac (`r / 255.0` …, `glColor4f`) and disable texturing:
  `FillRect` a strip of (x, y)…(x + w, y + h) (integer sums), `DrawRect` a line loop inset by ¼
  px ((x + 0.25, y + 0.25) … (x − 0.25 + w, y − 0.25 + h)), `DrawLine` 2 points (the integer
  form disables the colour array twice), `DrawCircle(x, y, r, n)` a line loop of n points
  360/n° apart, **`FillCircle(x, y, r, n)` and `FillCircle(x, y, r, centre, rim, n)` a
  `GL_TRIANGLE_FAN` of the centre and n rim points 22.5° apart whatever n is**, closed back to
  the first rim point (the coloured form with a float colour array, centre then rim), and
  `FillEllipse` the same fan between two angles (start + i·(end − start) / (n − 1), integer
  division). Every rim point is `centre + r·Cos(angle)` / `… r·Sin(angle)` (table, fused).
  The fan is n + 2 vertices (`_MALLOC`, at least 1 byte): the centre, the rim, and a closing
  vertex at index n + 1 that copies vertex 1. With n = 0 it copies a vertex nobody wrote (0
  under the oracle's zeroing allocator, garbage on a device); **n = −1 overwrites the centre**
  with it and draws a one-vertex fan; **n ≤ −2 writes outside both allocations** — undefined,
  not a vector (under the oracle's heap layout the bytes land in the graphics object's env
  colours +0x5c0..+0x5d0 and colour every later `BindTexture`). Retail counts are 6..36.
  Retail: all 24 `btlefc_sp` records with kind-7 layers fill their circles (`FillCircle` with
  colours); n = 16 in 20 of them (a disc), **n = 32 in 6/48, 7/2, 7/74 and 7/135 (a disc covered
  twice — translucent colours blend twice)**, n = 36 in 4/30 (2¼ turns), **n = 6 in 6/57 (a
  112.5° wedge plus the closing chord triangle, not a hexagon)**.
* **State**: `SetBlendMode` (cached at +0x4a4): 0 blending off · 1 / 3 (SRC_ALPHA,
  ONE_MINUS_SRC_ALPHA) · 2 (SRC_ALPHA, ONE) · 4 (ZERO, SRC_COLOR) · 5 (DST_COLOR, ZERO) · 6
  (DST_COLOR, ONE) · 7 (DST_COLOR, ONE_MINUS_SRC_COLOR) — **7 is visually a no-op** (s·d + d·(1 −
  s) = d); every enabled mode also sets `glAlphaFunc(GREATER, 0.01)`; other values only update
  the cache. `SetAlphaTest` stores its bit at +0x5e0. `SetLineWidth(w)`: the scale +0x5b0 applies
  only when w > 1.
* **Coordinates**: object positions are screen pixels (top-left origin, y down) and the
  projection is plain top-left. The stream's `translate(W/2, H/2)` and `CalcAnchorPosition`'s
  −W/2 / −H/2 cancel: a screen anchor with alignment 0 / 1 / 2 lands on the left edge / centre /
  right edge (top / centre / bottom), an object anchor on the object's min / centre / max edge.
  §3.3's "world (0, −42) → screen (320, 150)" is the same mapping written camera-relative.
* `MtxPrimitive` / `DrawPrimitive` and `UnProject` / `UnProjectRatio` / `Project` are covered
  with the map layers (2026-10-20, `tools/mapdraw_oracle.py`; `maps.md` "Drawing a layer"),
  `UnProjectRatio1` / `SetScissor` / `ResetScissor` with the charas (`tools/charadraw_oracle.py`;
  `maps.md` "Drawing a chara").
* `Perspective` = `matrix44::Perspective(fovy, aspect, near, far)` multiplied in: half the angle
  through degrees (fovy · 0.5 · 0.017453292 · 57.29578), cot = Cos / Sin of the engine's table,
  m[0] = cot / aspect, m[5] = cot, m[10] = −(near + far) / (far − near), m[11] = −1, m[14] =
  −2·far·near / (far − near). `LookAt(eye, centre, up)` = `matrix44::LookAt`: f = normalise(eye
  − centre), s = normalise(up × f), u = normalise(f × s) (each by 1 / `fsqrt` of the fused sum of
  squares, 0 unless > 0), the rotation with rows s, u, f times the translation by −eye written
  out in full (every `+ 0` / `· 0` of the generic product evaluated, fused as the original).
  Fog: `SetFogEnable` (`GL_FOG`), `SetFogLinear` (mode, start, end), `SetFogExp` / `SetFogExp2`
  (mode, density), `SetFogColor` (`glFogfv`). `CalcTransposeMatrix` = the current matrix
  transposed with its translation row and column cleared. (2026-10-26, family `camera`; the
  field's use of them: `maps.md` "The field view".)
* Not covered: `DrawArrays` and the other element primitives, the immediate-mode emulation
  (`Begin` … `End`), fonts and strings, render targets, `RotateHPBRad` (quaternions),
  `Frustum`.

### 4.3 Retail census (Effect Player, all 692 btlefc records)

Every record evaluates; 196 btlanm records parse and draw at every frame. Part orientations in
use: 0 (most), 1, 2, 3, 4, 6; 29 parts rotate; 11 parts carry a non-white colour. Nested effect
layers (kind 4) are skipped by the preview (§5).

## 5. Writing effects; the Mobile originals

* `ffd/effects/archive.py` reads and writes both archives. `Archive` keeps every bank's original
  bytes and appends edited or new records at the end of their bank. An unedited archive writes
  back byte for byte; some entries share another entry's bytes. `EfcRecord` / `AnmRecord`
  are the two record formats as editable structures; every retail record rebuilds
  byte-identically (`tests/test_battle_effects.py`). Sections are padded to four bytes, as in
  the retail files.
* The retail effects were made from the Mobile `btlefc.dat`. Ids, banks, layer kinds and
  texture keys correspond; Android splits some palette variants into ids of their own
  (`mobile_effects.md` §5). `ffd/ports/effects.py` converts Mobile effects into these records
  (`../development/ports.md`).

## 6. Seams and open points

* **Presentation-only, not modelled**: event layers (battle's MtxEfcEventCtrl), nested-effect
  (kind 4) drawing and variant environment colours (both read from the ARM code: §3.4), the
  MtxObjCtrl updates `SetViewParam` makes for layers bound to the base / target object. Drawing
  in the 3D field mode is modelled (`maps.md` "The frame", family `mapfield`).
* **`ffd/images/graphics3d.py` mutation check** (`tools/mutation_check.py run --module
  ffd.images.graphics3d --corpus tests/fixtures/graphics3d_vectors.json --replay
  ffd.images.graphics3d`): 586 mutants, 498 killed. The 88 survivors are equivalent: the fast
  binary32 fused multiply-add's internal shortcuts (each path gives the same correctly rounded
  value), `Graphics3D` / `Tex` constructor defaults, list lengths the slices never reach, ties in
  `MATH_MINF` / `MATH_MAXF`, the matrix-mode writes inside `PopMatrix` (only the final mode is
  observable), `x + 0.0` before an offset add, the n = 0 circle paths, halving 0, and the
  vector plumbing. The camera routines added since (`mat_perspective`, `mat_look_at`, the fog
  state; `--functions`, 2026-10-27): 26 mutants, 20 killed — three survivors equivalent (an
  unused 17th matrix slot twice, a fourth rotation column the translation overwrites) and three
  that differ only on a −0 sum, which no vector produces (`acc + 0.0` turns −0 into +0). The
  routines the field frame adds are checked against `field_view_vectors.json` (`maps.md` "The
  frame"); `Primitive`, `UnProject` and `SetScissor` are exercised by `map_draw_vectors.json` and
  `chara_draw_vectors.json`.
* **Not part of the contract**: non-finite arithmetic (NaN payload / sign), interpolation flags
  other than 0/1 (uninitialised stack), mode-0 (character-attached) effect sides.
* Vectors: `tests/fixtures/effect_lifecycle_vectors.json` (`fforacle.field.effect_lifecycle/1`,
  200) and `tests/fixtures/effect_keyframe_vectors.json` (`fforacle.effect.keyframe/1`, 150; 85
  use polar offsets and need your SinToDeg table) — `docs/development/conformance_vectors.md`.
