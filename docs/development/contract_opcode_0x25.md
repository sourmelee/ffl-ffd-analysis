# Implementation contract — event opcode 0x25 (field image effects)

[Documentation home](../README.md) · [Section index](README.md)

*2026-09-28, FFOracle (Opus 5.5) for FFSeraph (Astra). Answers the two questions in FFSeraph's
HANDOFF ("effect 7/72 per-tick evaluation" and "lifetime / ownership / wait15 completion").
Full spec with citations: `docs/formats/effects.md`. Executable reference:
`ffd/effects/lifecycle.py`, `ffd/effects/keyframe.py`. Verification: `tools/effect_oracle.py`
(original code under Unicorn, harness NULL guard on). Confidence HIGH (ARM) unless marked.*

## A. Lifecycle — what makes wait 15 finish (Q2)

**Frame order** (`FieldClass::MoveMainProcess`): `MoveEvent` → **empty the trigger queue** → … →
`MoveEffect` = `MoveEffects` (place objects) → `MtxEfcManager::Exec` (each active controller:
evaluate layers at `(int)elapsed`, then `elapsed += 1`; free auto-release controllers once
`duration ≤ elapsed`) → `MtxObjManager::Exec` → **record scan**.

**Record scan**, records 0..12: `s` = 2 if the controller found through either borrowed actor's
object has `elapsed < duration`, 1 if `elapsed ≥ duration`, 3 if none (1 wins over 2, 2 over 3).
If the record is in state 1: `s ≠ 1` → queue trigger **(0x10, k)** and store `s`. Then `s == 3` →
`RemoveEffect`.

**Opening, frame by frame** (retail, `effect_oracle.py retail-trace`):

| tick | what happens |
|---|---|
| N (659) | event 3 executes `25 07 48 01 03 00 02 0140 0096 02 0000 0000 05`: record 0 (state 1, flags 0x3005, observe 1), actors 0 and 1 borrowed, two MtxObjCtrls (at (320,150) and (0,0), size 32×48), one MtxEfcCtrl (duration 2, 4 layers, auto-release 0, draw order 3), three MtxAnmCtrls (anm 7/3), three texture references (3, 38, 0); wait 15 on record 0; the event yields. Same tick, `MoveEffect`: objects → (0, −42) and (−320, −192); controller evaluates frame 0, elapsed → 1.0; scan: state 2 → **trigger (0x10, 0)**, record 0 → 2 |
| N+1 | `MoveEvent`: event 3's wait finds (0x10, 0) → **released; event 3 continues with its next command in this same call** (in the retail script it then runs to its end). Queue emptied. `MoveEffect`: frame 1, elapsed 2.0; record stays 2 |
| N+2 … | frames 2, 3 …; the record is never re-evaluated (only state-1 records are); the logo stays until `RemoveEffect` |
| later | event 1's `26 01` → `RemoveEffect(record 0)`: record 0 → 0, both objects freed, actors released (present 0, +0x648 NULL), controller auto-release 1, `elapsed = duration + 1` → the manager frees it (and its three MtxAnmCtrls, in layer order) at its next tick — the same frame's `MoveEffect`. Textures stay referenced |

**Acceptance for FFSeraph**: execute 0x25 as above; do **not** acknowledge the command from
preparation or from duration 2; the release comes from the trigger emitted by the scan of the
frame in which the effect was created, and the script continues at N+1. Replay
`tests/fixtures/effect_lifecycle_vectors.json` (200 vectors: record states, controller clocks,
triggers, event PC / wait, pool free-list order, borrowed actors, object positions, texture
references, per frame).

**Rules you will hit elsewhere** (all in the vectors):
* No free actor pair (13 actors → at most 6 effects) → no record, **no wait, the script continues
  in the same frame**. `low & 1 == 0` → no wait either.
* Duration ≤ 1 without auto-release → state 1 at once, no trigger: **the waiting script hangs**.
* Auto-release (`low & 2`, observe forced 0): freed on the tick `duration ≤ elapsed`, record removed
  that tick.
* `26 obs` removes the first live non-auto-release record with that observe id, immediately.
* Unknown effect / empty controller pool / object pool exhausted → **the original crashes**
  (`RemoveEffect` reads a NULL controller). An engine may assert.
* A layer bound to the base / target object keeps `RemoveEffect` from freeing that object (leak).
* Trigger queue holds 32; `SetTriggerEffectEnd` drops the trigger when full.

## B. Per-tick layer state for effect 7/72 (Q1)

Evaluate each drawable layer with `keyframe.set_view_param` (§3.1 of the spec): loops → key search
→ copy channel value → optional linear interpolation (fused `a + w·(b−a)`; ch2–6 interpolate towards
the **next table entry**, ch0/ch1 towards the next key) → position + polar offset (table sine from
the .so, ELF 0x317480). Anchor = reference point − view/2 + size·(align − 1)/2 per axis.

For 7/72 (identical every tick except the loop frame):

| layer | kind | animation | anchor → | position | colour / scale / rot / blend | frame |
|---|---|---|---|---|---|---|
| 0 | event layer — ignored in the field | | | | | |
| 1 | 3 | anm 7/3 id **3** | base object, centred → (−320, −234) | (0,0,0) | white / 1 / 0 / 1 | 0,1,0,1… |
| 2 | 3 | anm 7/3 id **0** | same | same | same | same |
| 3 | 3 | anm 7/3 id **1** | same | same | same | same |

Draw (`keyframe.draw_ops`, ARM-verified call sequence): translate(320, 192) · translate(anchor) ·
flip 0 · translate(position) · rotate 0 · scale 1 → world (0, −42) in the centred 2D ortho (y
down) → **screen (320, 150)**; MtxAnmCtrl: id as above, frame 0.0 / 1.0 alternating, flip 0,
colour 0xffffffff, blend 1; drawn in layer order 1, 2, 3. Sprite selection inside the animation
is `MtxAnmData` (already in FFSeraph). The effect is sorted among map layers with key
`3 << 16 | 0xffff` (MEDIUM, decompile). Replay `tests/fixtures/effect_keyframe_vectors.json`
(150 vectors, every channel / kind / loop / interpolation path; each gives all KeyFrameParam bytes
and the draw call sequence per frame).

## C. Presentation-only seams (not needed for the opening)

Event layers (battle only), nested-effect drawing, variant environment colours, MtxObjCtrl updates
for object-bound layers, 3D field mode, mode-0 (character-attached) effect sides. Non-finite
arithmetic and interpolation flags ≠ 0/1 are outside the contract (never in retail data).
