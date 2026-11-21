# Contract: the FFD event VM and field runtime, for FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → FFSeraph implementation hand-off, 2026-09-30; **frozen checkpoint FFOracle 0.13.0
(2026-10-01)**. Audience: Astra (FFSeraph native
field engine). Goal: implement event scheduling, waits, triggers, references and map load /
reload natively **without reopening the Android binary**, then keep porting the actor / map
ops as the story reaches them.*

This is an implementation guide. Every rule it points at is specified in a canonical FFOracle
document, executable in an FFOracle Python module and pinned by portable vectors produced by
running the **original** `libjniproxy.so` (arm64) under emulation. Where this guide and a
canonical document disagree, the canonical document wins; please report it.

| short name | file (under `Python/docs/`) |
|---|---|
| **EV** | `formats/events.md` — "Event scheduler", "Chara, event and map references", "Map load and reload", and the op sections |
| **FC** | `formats/field_constant.md` — `field_constant.dat` (engine-reserved common events, flags, variables) |
| **HO** | `development/contract_battle_handover.md` — op 0x50 → battle → return |
| **BC** | `development/contract_ffseraph_battle_core.md` — the battle itself |
| **CV** | `development/conformance_vectors.md` — vector schemas |

Labels: **ARM** = the original machine code ran and the model agrees on randomised states;
**ARM-sched** = the op's *frame / mode / trigger* effect is ARM (whole-event runs), the rest
of it is the actor side; **DEC** = decompile only; **DATA** = retail census.

---

## A. Architecture and protocol

### A.1 Objects (EV "Event scheduler", subsection "Data")

* **Event list.** Map events 0 .. n−1 then the common events (map 10000). Index order is the
  run order. Each event: 0x40-byte header (id BE word at 0, rect +2..+5, flags +6, type +7
  (0 = has a chara), boot +8, appear block +9..+0x27, layer +0x2e), command list.
* **Record stack per event** (10 slots × 7 words: live, root, common, state, parallel, event,
  line). The bottom slot is the *root record*; calls push on top of it.
* **Wait record per event** (index, kind, value).
* **Trigger queue** (≤ 32 × (type, parameter)), shared.
* **Script frame** (17 words, FieldClass+0xf428): written by the op, read by the scheduler.

### A.2 One field frame (only in main modes 0x2xxxx)

`SceneMain` → `[UpdateMode]` → `ModeMain` → `MoveMainProcess`: `CheckRangeEvent` (a step
ended = last frame's `player_move_end` 0x13 is queued) → **`MoveEvent()`** → *empty the
trigger queue* → `MoveChara` (queues 0x13 when the player's step ends) → bank-5 specials 5 / 7
−1 → message / sentence → map-name close → shake → **`MoveTimer`** → scroll / far / BG / fade /
effect / palette (their triggers are for the next frame) → system-menu buttons (**the save
common runs every frame the player can move**) → **suspend autosave once per map load** →
then `ModeMain`: main_main → `MovePlayer`; main_wait → main_main once `IsRootEventWait(param)`
is false; main_select → main_main when the selection ends. EV "One field frame",
`ffd/field/frame.py`, gate `field_frame` (whole frames, every main and pause mode).

Pause modes (menu, battle, connect, scene) and GameClass-level dialogs / menus / saves do not
run the field: no event, wait or timer advances. `SceneMain` drives them (EV "Pause modes",
`ffd/field/modes.py`, gate `field_scene`): menu = 7-frame wait → `MenuInit` / `StartSaveScene`
→ 0x31000 end (flag 0:[const 0x24], trigger 0x20, `SetControlMember`); connect → trigger 0xb
(title unless FC+0xfbb0 = 0xb); scene = message or BGM wait (≤ 150 frames) → trigger 0x22.
**The pause-end trigger stays queued until the first main frame's `MoveEvent` sees it** — that
is how the waiting script (kinds 0x14 / 0xa / 0x17) resumes.

### A.3 MoveEvent() and MoveEvent(i, sync)

`UpdateEventAppear` (chara show / hide from appear blocks), then for i in index order — stop
before i when a field-mode change of another family is pending — `sync = MoveEvent(i, sync)`,
starting with `sync = true`:

1. start check (not while byte FC+0xdc35 is set) → push (i, 0, boot == 5, i, 0);
2. pop; nothing → return sync;
3. **synchronous record while !sync → dropped, return false**;
4. state loop: 0 → 1; 1 → run one command (→ 1 / 2 / 4 / 5); 2 → state 3, push back, return
   `sync && parallel`; 3 → `MoveWait`: waiting → push back, return `sync && parallel`; done →
   1 (same frame); 4 → run the callee; 5 → return sync when the root's stack is empty, else
   resume the caller. The loop also returns when a scene change (map change, battle, end)
   became pending — that record is not pushed back.

Consequences Astra must reproduce: scripts run **unbounded commands per frame** until they
yield; **one synchronous chain per pass** — later synchronous starts that frame are lost and
retried next frame by their boot condition (auto / range) or lost for good (select /
hit triggers); parallel events (boot 5) always run; common events run after all map events.

### A.4 One command (MoveEventScript)

Frame cleared (words 0/1 = −1, registry = 3), filled with (event, root, id, line), op runs.
Then: appear refresh after ops 0x03/0x04/0x06/0x08/0x17/0x18/0x6b/0x6f/0x71 when the loaded
events use the matching appear slots; line from the registry (0 → word 6, 1 → word 5, 3 → +1,
4 → end); `SetNextMode(word 15, word 11 ? root : 0)` when word 14 and (word 16 or synchronous);
call (word 7) → push caller (next line) + callee (word 8 event, word 9 line) with the caller's
root and parallel flag; else wait (word 11) → wait record (word 12, word 13); else end when
past the last line.

### A.5 Waits (EV table "Waits and the triggers that end them")

A wait ends when a trigger of its kind's type is in the queue during `MoveWait` (parameter rules
per kind; kinds 1 and 0xb count frames themselves; 0xd / 0x12 / 0x16 poll palette / actors /
BGM and produce their trigger; 4/5/6 set the line from the selection result). **A wait of n
frames (op 0x32) resumes n frames after it was set**; n ≤ 0 → the next frame. Waits live per
root: a called event's wait suspends the whole chain.

### A.6 Triggers

Produced: range triggers before MoveEvent (same frame); `wait_end` / `bgm_fade_end` /
`palette_end` / `actor_action_all_end` / key push inside MoveWait (same pass); everything
else after MoveEvent (visible next frame) — select (0x1e, id), hits (0x19 / 0x1a, id),
message / sentence / fade / shake / effect / oblique / zoom ends, actor move ends
(0x14, move id), player move end (0x13), pause ends (menu 0x20, connect 0xb, scene 0x22),
`battle_end` (8), `resume` (0x1f). Stored ≤ 32 (overflow: dropped with a print). **Never
consumed by a match**; the whole queue is dropped right after MoveEvent. The complete
producer table (every `AddTrigger` site, parameter, when it lands, ARM / DEC) is EV "Where
triggers come from"; types 3, 0x11, 0x12, 0x16, 0x17 are never produced. Fade / flash / shake
timing (when 4 / 5 / 6 / 0xd / 0xf land; a random shake draws `Rand` twice per frame) is EV
"Fade, flash and shake", `ffd/field/screen.py`, gate `field_screen`; oblique / map-zoom tweens
and the message choice (`select_end` carries the index) EV "Oblique, map zoom and the message
choice", gate `field_producers`; the message box (`message_end` and how keys, pages and
auto-close drive it) EV "The message box", `ffd/field/message.py`, gate `field_message`; sentences (`sentence_end` once every slot is idle)
EV "Sentences", `ffd/field/sentence.py`, gate `field_sentence`. Only `actor_move_end` (the actor
mover) remains DEC.

### A.7 Boot conditions (EV "Boot conditions")

0 call_only · 1 select · 2 active_hit · 3 passive_hit · 4 auto · 5 parallel ·
6 range_in_trigger · 7 range_in_always · 8 range_in_select. Select (boot 1) comes from
`SelectedEvent` (the cell in front of the player, one further over a counter tile; the first
appearing map event there; its chara turns to face the player — EV "Boot conditions", paragraph **Selecting**, family `select`).
Hits (boot 2 / 3) come from `MoveCharaActiveHit` (player control blocked by a chara with flag
0x800 that has an action running and is not in state 1/2/4/7/8 → 0x19, blocker id) and
`MoveCharaPassiveHit` (a command / auto-wander step blocked by the player chara in state 1 →
0x1a, mover id) — `ffd/field/hits.py`, gate `field_hits`; you supply `CheckMovePass`.
Auto / parallel test the appear
block of the *first event with the same id*; range triggers only come from **map** events on
the player's layer. Auto and range_in_always **restart every frame** after ending while their
condition holds — scripts guard themselves with flags.

### A.8 Engine-run common events

0x102, 0x106 (the random-encounter roll), 0x109, 0x10b, 0x112 are auto (synchronous);
0x105, 0x110, 0x118 are parallel (EV "Common events that run by themselves"). The engine also
runs commons synchronously from C++ (EV "Commons the engine calls", gate `field_calls`):
push a fresh record (`CallCommonEvent`), `MoveEvent(i, sync = true)` at once, read bank-2
var 0. A waiting run stays on the stack for the normal pass. Ids = `field_constant.dat` word
0x0c | `field_constant.dat` byte: [0x1d] save enabled (`== 1`; from menu *and draw*
code), [0x21] field poison (`== 1`; `MovePlayer` and draw), [0x1c] pass flags
(`raw | (raw & ~R & 0xf) << 4`), [0x18] run + [0x17] push only (`CallItemEvent(item u16 +0x1a
− 1)`, after setting flags 0:[0x23] and 0:([0x25] + n)). Retail: 0x10e, 0x10f, 0x113, 0x10a /
0x109 (FC §2.2). Implement them as real runs with side effects, not queries.

### A.9 Timing (EV "Timing")

Gameplay: one pass per field frame; frame-counted waits; the script timer (op 0x06, 15 ticks
= 1 s, unused by retail scripts). Wall clock: ≤ 30 logic frames per second (device-dependent,
presentation).

### A.10 Map change, battle return (EV "Map load and reload")

`SetMapChange` → `UpdateMode` (`InitInit`) → `ModeInit`:

* **every load rebuilds the event system**: stacks empty, waits clear, trigger queue empty,
  commons re-attached, bank-5 counters 5/7 zero;
* clears: select (map change) — flags bank 2, vars banks 2 & 3; load / continue — flags bank 0,
  vars banks 0 & 2; **reload (battle return) — vars bank 2 only**;
* every load re-reads the map header (`LoadMapInfo`: sizes, layers with their wrap flags,
  default spot, BGM / background / encounter copies, encounter areas as clamped inclusive
  rects; clears the no-start byte FC+0xdc35) — `ffd/field/map_header.py`, family `mapinfo`,
  every retail header verified;
* reload keeps charas, player, map-name flag, current / battle BGM, encounter ratio;
  a select resets them from the header and places the player (layer −1 = header default);
* variable 0:2 (FC byte 0x27) = 0 select, 1 load, 2 continue, **3 reload**; continue adds
  `resume`.

**So no script survives a battle**: the launcher (common 257) and its caller are wiped, and
`battle_end` is emptied with the queue. Post-battle story flow restarts from boot conditions
(flags set before the battle, var 0:2 = 3, `GetReferenceBattle`). This closes HO step 9.

---

## B. Opcode map

88 opcodes occur in retail scripts (166 863 executions). Status after this phase:

### B.1 Verified (ARM) — implement from the model

| ops | semantics (EV section) | model | vectors | notes |
|---|---|---|---|---|
| 0x03 0x04 0x06 0x3f 0x40 0x5e 0x6b 0x6e 0x70 | VM data ops | `field/vm_ops.py` | `field_vmop` | 0x40 draws `Rand(n)`; 0x06 timer 15 ticks/s |
| 0x3d | ScriptIf (jumps when the condition **fails**, also on a bad operator) | `field/vm_vars.py` | `field_vm` (if) | operands are GetReference triples (C) |
| 0x07 0x08 0x10–0x13 | party state | `field/party_ops.py` | `field_op` | |
| 0x14 0x17 0x18 | party tables | `field/party_ops.py` | `field_party` | |
| 0x71 | party side / item bag | `field/party_ops.py` | `field_side` | |
| 0x09 0x0b 0x0d 0x0e 0x6d 0x73 0x7c | progression | `field/progression_ops.py` | `field_prog` | 0x09 two-handed rule clears slot 0 |
| 0x57 0x66 0x67 0x32 0x2a 0x2b 0x2c 0x34–0x3a 0x75 | flow / wait / audio | `field/flow_ops.py` | `field_flow` | 0x32 = frames, 0x67 = key wait (renamed WaitFrames / WaitKey) |
| 0x00 0x01 0x02 0x16 0x30 0x31 0x3b 0x3c 0x51 0x54 0x6c 0x76 0x77 0x78 0xa0 0xa1 0xaa | dialog / menus | `field/dialog_ops.py` | `field_dialog` | 0x3b/0x3c → select waits |
| 0x6f 0x7b 0xab 0x74 | party data | `field/party_data_ops.py` | `field_pdata` | |
| 0x50 | ScriptEncount | `field/handover.py` | `field_handover` | wait kind 7, mode 0x40000, extra |
| 0x25 0x26 | image effects | `effects/lifecycle.py` | `effect_lifecycle` | `contract_opcode_0x25.md` |
| 0x4f | shop | `shops/model.py` | `shop_oracle` | then menu mode |

64 ops, 113 743 retail executions (68.2 %).

### B.2 Scheduler-observable part verified (ARM-sched), rest delegated

| op | verified here | delegated to FFSeraph |
|---|---|---|
| 0x41 MapChange | operands (mask → bank 2), `SetMapChange(0, …)`, mode 0x10000, the event is left mid-script | — (the load itself: A.10) |
| 0x55 MovePlayer | FC+0xdc10 = map, wait kind 0x14 + mode 0x30006 + extra | `SetCharaPosition` (player placement) |
| 0x69 WaitEntityAction | wait kind 0x12 when an action is active; UpdateWait polls chara flag 0x800 / state 4 / id | the actions themselves (0x68) |
| every other retail op | its frame / wait / mode requests as consumed by the scheduler, in 99 000 retail executions (EV "Retail validation") | its actor / map / camera effect |

### B.3 Not verified alone — classification

| class | ops (retail executions) | why |
|---|---|---|
| **delegated: ordinary actor / map implementation** (semantics recoverable from the source; Astra is porting them along the corridor) | 0x68 StartEntityAction (18 586), 0x69 WaitEntityAction (6 366, wait part verified), 0x21 SetNPCVisible (5 964), 0x7a SetCharaFlags (4 688), 0x20 TeleportNPC (4 457), 0x23 / 0x22 NPC offsets (2 467 / 1 800), 0x5a ChangeNPCSprite (2 333), 0x1f SetCharaSpeed (259), 0x24 SetNPCPassable (92), 0x79 SetNPCName (6), 0x2f FillMapRect (2 617), 0x64 SetMapFlags (552), 0x1b CameraFollow (420), 0x55 MovePlayer (11), 0x41 MapChange (15) | actor / collision / map state; FFOracle closes an op on request (a precise ambiguity report) |

| **presentation-only** (their waits are verified in the scheduler) | 0x27 / 0x28 palette change (1 304 / 24), 0x43 oblique (288), 0x2e tile animation (165), 0x72 map zoom (20), 0x42 view mode (15), 0x96 SetScreenFilter (664; formerly mislabelled AnimConfig — `maps.md` "Over the screen") | drawing; gameplay sees only their end triggers |
| **needs FFOracle** | none on the New Game → ending path | 0x61 SetConnect (7, the "connect" pause mode) is preservation-only |

**SetMapFlags camera owner (2026-11-20, ARM).** The packet is opcode `0x64`,
then **two big-endian u16 words** at offsets 1 and 3: selectors and values.
Selector bit *i* chooses value bit
`{4,0x10,0x40,0x20,0x800,0x100,0x200,0x80,0x1000,0x2000}[i]`.
MoveScript sets/clears that bit of FC+0xdc28. In particular selector **5**
(`selectors & 0x20`) selects flag **0x100**, then writes
`IsMapFlags(0x100)` to byte **FC+0xdc30**, the map-edge camera-clamp owner
read by GetScrollPosX/Y. Unselected mirrors remain unchanged even when their
header values disagree with the raw flag word. Higher selector bits are ignored.
The instruction does not itself move the camera or create a scheduler wait.

FFSeraph's `tools/export_map_camera_arm.py` and
`tests/fixtures/map_camera_arm_254.txt` contain 256 original MoveScript
profiles for this owner combined with overhead/save/minimap/camera options.
FFOracle owns the matching frozen `tests/fixtures/field_map_camera_arm.txt`
and executable `ffd.field.map_flags.set_map_camera_flags` projection.
They verify the field write footprint, with no intercepted callees or RNG.
Binary SHA-256:
`4c6dec4cec9cb58dddcb85a7dd70e289356d55564902949da2a21844b38ef93e`.
This closes the camera-clamp integration contract; it does not claim that
all remaining layer selectors or every presentation owner is integrated.

---

## C. Reference map (GetReference(target, p2, k = type, i = index))

| target | meaning | model | vectors |
|---|---|---|---|
| 0 | a `.so` operator table (never used in retail) | refused | — |
| 1 / 2 / 3 | flag (bank k, i) / bool (i ≠ 0) / variable (bank k, i) | `vm_vars.get_reference` | `field_vm` |
| 4 | **party member record** p2: id byte, job, level (+1), HP/MP/stats, equipment, abilities, party slot, op-0xab bits | `event_refs.get_reference_chara` | `field_evref` |
| 5 | party / player (position, ids, money, learning, Memory) | `references.py` | `field_subref` |
| 6 | **event** p2 (or the player, id 125): scheduler lines / ids / state, position and neighbour cells (with map wrap), type, chara image, pass flags | `event_refs.get_reference_event` | `field_evref` |
| 7 | item | `references.py` | `field_subref` |
| 8 | battle result / descriptor variables | `handover.get_reference_battle` | `field_handover` |
| 9 / 10 | immediate i | `vm_vars` | `field_vm` |
| 0xb | etc: script timer, play time, story bank, keys, save / scene / menu state | `references.py` | `field_subref` |
| 0xe | map position (chip, event, floor, attributes) | `references.py` | `field_subref` |
| 0xf | random `Rand((i−k)·10)/10 + k` | `vm_vars` | `field_vm` |
| 0x10 | packed position `k \| p2<<20 \| i<<8` | `vm_vars` | `field_vm` |
| 0x11 | **map header**: encounter ratio, area count / rate sum, battle backgrounds, BGMs, header copies, bytes dc30 / dc31 | `event_refs.get_reference_map` | `field_evref` |
| 0x12 | encounter area word `areas[p2·6 + k]` | `vm_vars` | `field_vm` |

Signedness: p2 / k / i are ints (GetBuffToWord sign-extends); indirect operands come from
bank-2 variables. Invalid: 0 plus one debug print. Event state (type 0 index 4): 0 hidden,
1 idle, 2 moving, 3 move just ended, 4 running. No aliasing beyond "first event with the id".

---

## D. Conformance map

| file | schema / family | records | scope | status |
|---|---|---|---|---|
| `field_vm_vectors.json` | `fforacle.field.vm/1` var/flag/ref/calc/if | 250 | VM data machine | **0.12.0** |
| `field_subref_vectors.json` | `…vm/1` subref | 200 | targets 5 / 7 / 0xb / 0xe | 0.12.0 |
| `field_op_vectors.json`, `field_party_vectors.json`, `field_side_vectors.json` | `…vm/1` op / party / side | 200 / 200 / 150 | party ops | 0.12.0 |
| `field_vmop_vectors.json`, `field_prog_vectors.json`, `field_flow_vectors.json` | `…vm/1` vmop / prog / flow | 200 / 200 / 250 | op families | 0.12.0 |
| `field_hazard_vectors.json`, `field_handover_vectors.json` | hazards / handover | 180 / 180 | hazards, op 0x50 & pause | 0.12.0 |
| `field_dialog_vectors.json`, `field_pdata_vectors.json` | `…vm/1` dialog / pdata | 250 / 120 | dialog, party data | **0.13.0** |
| **`field_sched_vectors.json`** | `fforacle.field.sched/1` sched | 217 | **whole-event runs**: per frame record stacks (trimmed after the last non-zero slot), counts, waits, trigger queue after MoveEvent, FieldClass words (timer, modes, map change, variables … work area), GameClass words, ordered hooks, prints, draws | **0.13.0** |
| **`field_evref_vectors.json`** | `…sched/1` evref | 300 | targets 4 / 6 / 0x11 | **0.13.0** |
| **`field_reload_vectors.json`** | `…sched/1` reload | 140 | UpdateMode → ModeInit → LoadMap, 4 init modes: FieldClass words (outside chara animation), rebuilt tables, triggers, story words, hooks | **0.13.0** |
| **`field_mapinfo_vectors.json`** | `…sched/1` mapinfo | 200 | LoadMapInfo on a map header: every FieldClass byte it writes, layer records and planes, encounter areas, chip / far / BG hooks | **0.13.0** |
| **`field_select_vectors.json`** | `…sched/1` select | 300 | SelectedEvent: the `event_select` trigger and the facing turn | **0.13.0** |
| **`field_scene_vectors.json`** | `…sched/1` scene | 200 | SceneMain through the menu / connect / scene pauses: mode words, counters, flags / vars bank 0, trigger queue, hooks | **0.13.0** |
| **`field_frame_vectors.json`** | `…sched/1` frame | 231 | **whole field frames** (`SceneMain` → `ModeMain` → `MoveMainProcess` natively, every main and pause mode): the `sched` snapshot plus frame words (countdowns, frame counter, menu wait, projection), bytes (map name, suspend-saved, queue-cleared), the two system-menu buttons | **0.13.0** |
| **`field_screen_vectors.json`** | `…sched/1` screen | 300 | `SetFade` + per-frame `MoveShake` / `MoveFade`: fade and shake words, new triggers per frame, `GetSin` / `GetParabolaY` arguments, `Rand` draws | **0.13.0** |
| **`field_sentence_vectors.json`** | `…sched/1` sentence | 300 | `MoveSentence` per frame: the active byte, the 16 slots' words, which string tables remain, new triggers, the strings freed | **0.13.0** |
| **`field_message_vectors.json`** | `…sched/1` message | 300 | `MoveMessage` per frame: the box's words, new triggers, the tap byte and the key-injection word | **0.13.0** |
| **`field_producers_vectors.json`** | `…sched/1` producers | 300 | `MoveOblique` / `MoveMapZoom` / `MoveMessageSelect` per frame: tween words, the choice, new triggers, return values, hooks | **0.13.0** |
| **`field_hits_vectors.json`** | `…sched/1` hits | 300 | `MoveCharaActiveHit` / `MoveCharaPassiveHit` on a chara table: the trigger queue, `CheckMovePass` calls (layer, x, y, dx, dy) | **0.13.0** |
| **`field_calls_vectors.json`** | `…sched/1` calls | 237 | engine-called commons (result / check / execute / call / save / poison / item / pass flags) before whole-event frames; `rets` per call | **0.13.0** |
| `effect_lifecycle_vectors.json` | effect_lifecycle | 200 | 0x25 / 0x26 in event scripts | 0.11.1 |
| retail-only | `tools/event_oracle.py retail` (`--whole`: whole frames, the save common and the autosave), `handover_oracle.py census` | — | whole retail events on the user's files (~99 000 + ~152 000 whole-frame commands, 0 differences); nothing exported | tool |

Replay: `tools/event_oracle.py` → `model` / `model_ref` / `model_reload` / `model_mapinfo` /
`model_select` / `model_scene` / `model_calls` / `model_frame` / `model_hits` / `model_screen` / `model_producers` / `model_message` / `model_sentence`; tests
`tests/test_event_vm.py`. States are synthetic; `field_constant.dat` and
`s_MoveDirToMoves` are synthetic in the vectors.

---

## E. Implementation order (dependency-aware)

1. **VM data machine** — banks, pages, flags, GetReference 1–3/9/10/0xf/0x10/0x12, calc,
   ScriptIf (`field_vm`). *Probably done in FFSeraph; re-run the vectors.*
2. **Event list + record stacks + frame protocol + MoveEventScript** (A.1, A.4) with ops
   0x3f/0x40/0x57/0x66/0x03/0x04/0x6b.
3. **Scheduler pass** (A.3) and the **frame order** (A.2), incl. the sync permission, the
   drop rule and the mode-change stop. Gate: `field_sched` vectors without waits; the whole
   frame (A.2, suspend autosave, map name, countdowns) gate `field_frame`.
4. **Triggers + waits** (A.5, A.6): queue, producers you already have, MoveWait / UpdateWait
   kinds 1/2/3/0xb/0xc/0xe first. Gate: all `field_sched` vectors.
5. **Boot conditions + appear blocks + UpdateEventAppear** (A.7): auto / parallel / range /
   select (`SelectedEvent`; gate `field_select`); then hits when actor collision exists.
   The map header side (`LoadMapInfo`, gate `field_mapinfo`) is needed for layers / wrap /
   encounter areas.
6. **Commons**: load map 10000 once, append after map events (A.8); engine-called commons
   (gate `field_calls`); pause modes and their end triggers (A.2, gate `field_scene`).
7. **References 4 / 6 / 0x11** (C). Gate: `field_evref`.
8. **Map load / reload** (A.10): clears per mode, reload keeps, event-system rebuild,
   var 0:2. Gate: `field_reload`; then the battle return (HO steps 8–10).
9. Keep porting actor / map ops (B.3) as the corridor reaches them; their waits already work.

---

## F. Remaining unknowns (fresh gap analysis, 2026-09-30)

1. **Blocks New Game → ending:** none known in the event system. The actor / map ops of B.3
   are implementation work (Astra), not research; FFOracle takes any one on request.
2. **Fidelity:** chara movement internals feeding triggers (when the movers call the hit
   producers and what `CheckMovePass` answers — the producers themselves are ARM, A.7); `GetAfterPosition` (actor side); the 15-per-second
   constants vs the 30 Hz frame cap; `GetPassFlags` (collision). (~~The bank-5 counters'
   decrement~~: ARM 2026-09-30, A.2.)
3. **Presentation:** palette / oblique / zoom / tile animation / screen filter (0x96) drawing; message
   rendering and control codes; encounter-effect and wipe drawing; chara animation speeds set
   by LoadMap.
4. **Preservation-only:** the script timer and its appear slot (no retail use); play time read
   as 15/s by `GetReferenceEtc` (no retail use); boot 2 active_hit (no retail event); 0x61
   connect; `GetReference` target 0.
5. **Format / tooling:** ~~map header fields~~ (ARM 2026-09-30); what the second layer plane and
   the layer words +8 / +0xc mean; the attribute-effect flag bits beyond 0x20; mc_id tail; capk
   word B.

---

## G. Coordination and pinning

* FFOracle does not modify FFSeraph. Pin FFOracle **0.13.0** (tag `v0.13.0`) and the fixture
  SHA-256s in `conformance_vectors.md` "Pinned checkpoint"; vectors are regenerated only by the
  tools, and a regenerated file is a new release, never a silent change.
* **Ambiguity reports** (the way to get FFOracle work): the op / routine, the vector file and
  index or the retail map / frame where it shows, what FFSeraph does, what is unclear in this
  contract. FFOracle reproduces it on the original code, extends the model and vectors, corrects
  the contract and answers with the smallest rule that resolves it. Results are labelled
  `BLOCKER CLOSED`, `CONTRACT CORRECTION`, `NEW VECTOR COVERAGE`, `FIDELITY` or `PRESERVATION`.
* Report disagreements as: file / vector index / field / expected / observed.
* Save format hand-off: `contract_ffseraph_saves.md`.
