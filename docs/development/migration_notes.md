# Migration notes — what to port, keep, reimplement or discard

[Documentation home](../README.md) · [Section index](README.md)

*Added 2026-09-28 (FFOracle). Input for the coming migration audit (FFSmith → FFSeraph), written
from FFOracle's side only: what the original does, which existing implementation matches it, and
which existing behaviour is now **known** to be an approximation. It classifies; it does not
implement (FFOracle's role — `architecture/repository_relationships.md`). Updated 2026-09-28
for release 0.11.0.*

## Decoded is not the same as implemented

Read every row below with two separate questions: *does FFOracle know what the original does?*
and *does an engine do it yet?* As of 0.11.0 the answers for the battle action layer differ:

| system | FFOracle (knowledge) | FFSeraph (implementation) |
|---|---|---|
| ChrAction / EneAction orchestration (action stack, 22 actions, pass loop, swings, magic chain) | **decoded, ARM-verified, vector-covered** (§8.9, 150 × `fforacle.battle.action/1`) | not implemented; vectors to be imported as *pending* |
| Counter, Cover, Reflect, Runic, Backup, counter stance | **decoded, ARM-verified, vector-covered** (§8.9.3–§8.9.6) | not implemented |
| Escape / Run, encounter initiative | **decoded, ARM-verified, vector-covered** (§8.10) | not implemented |
| Fusion, chain explosion | **not decoded** — the model raises | — |

A document that says "action orchestration remains partly undecoded" describes the state before
0.11.0; the correct statement now is "decoded upstream, not yet implemented in the engine". Do not
reopen `libjniproxy.so` to implement the rows marked decoded — implement from spec + vectors.


Classification vocabulary (GPT-5.6 Sol's):

| tag | meaning |
|---|---|
| **PORT FROM FFSMITH** | FFSmith has a working implementation whose behaviour matches the original (or is presentation FFOracle does not specify) — move it across |
| **KEEP FROM FFSERAPH** | FFSeraph's native architecture already owns this and it is not contradicted by FFOracle |
| **REIMPLEMENT FROM FFORACLE SPEC** | the original behaviour is specified and verified; write it from the spec + vectors, ignore both engines' current code |
| **MERGE / REFACTOR** | both sides hold something valuable; combine deliberately |
| **DISCARD APPROXIMATION** | an existing behaviour is now known to be wrong — delete it rather than tune it |
| **STILL NEEDS RE** | FFOracle has not closed it yet; do not guess |

## Battle — the path a turn takes

| subsystem | spec | classification |
|---|---|---|
| Actor construction (member → BTLACT, equipment derivation) | §4, `ffd.battle.derive`, equip vectors | **REIMPLEMENT FROM FFORACLE SPEC** — FFSmith's stat pipeline predates `SetMemberEquipStatus` |
| Target selection (modes, eligibility, random weights) | §5, `tgtbuf` / `tgtlist` vectors | **REIMPLEMENT FROM FFORACLE SPEC** |
| Physical / magic resolution (hit, crit, damage, element, race, status) | §6, §7 | **REIMPLEMENT FROM FFORACLE SPEC** — FFSmith implements the core formulas only; every modifier chain is now ARM-verified |
| Battle-script VM (`bsc.dat`) | `battle_scripts.md`, 2 137 vectors | **REIMPLEMENT FROM FFORACLE SPEC**; FFSmith's random-attack placeholder and FFSeraph's partial subset are **DISCARD APPROXIMATION** |
| ATB scheduler + status lifecycle | §8.5 | **REIMPLEMENT FROM FFORACLE SPEC**; FFSmith's fixed-SPD placeholder is **DISCARD APPROXIMATION** |
| Commit / apply / KO / death scripts / revival / result | §8.6 | **REIMPLEMENT FROM FFORACLE SPEC**; FFSmith's "HP ≤ 0 = dead" is **DISCARD APPROXIMATION** (a monster with a death script stays alive at HP ≤ 0) |
| Automatic actions (Confuse / Berserk / AI guests) | §8.7 | **REIMPLEMENT FROM FFORACLE SPEC** |
| Frame driver + sequence numbers | §8.8 | **REIMPLEMENT FROM FFORACLE SPEC** — the "newest action runs" rule is what makes counters and nested actions resume correctly; neither engine has it |
| **Action layer** (ChrAction / EneAction step machines) | §8.9, `fforacle.battle.action/1` | **REIMPLEMENT FROM FFORACLE SPEC**; FFSmith's approximated action flow is **DISCARD APPROXIMATION** |
| **Counter / Cover / Reflect / Backup / Runic / counter stance** | §8.9.3–§8.9.6 | **REIMPLEMENT FROM FFORACLE SPEC** — all four stances are *data* (ability modifiers + bank-1 scripts), so implementing the bits gets the abilities for free |
| **Escape / Run** | §8.10 | **REIMPLEMENT FROM FFORACLE SPEC**; FFSmith's 50 % coin flip is **DISCARD APPROXIMATION** (there is no roll at all) |
| Encounter initiative (preemptive / sneak / back attack) | §8.10.2 | **REIMPLEMENT FROM FFORACLE SPEC** |
| Rewards (EXP / gil / AP / drops) | `battles.md` §Rewards, §8.6 | **MERGE / REFACTOR** — FFSmith's reward pipeline is close; the drop roll, the fled / self-destruct exclusions and the caps come from the spec |
| Command menu / Memorandom / Recollect | §10 | **REIMPLEMENT FROM FFORACLE SPEC** |
| Enemy AI selection | `ai.md`, bank-0 scripts | **REIMPLEMENT FROM FFORACLE SPEC**; FFSmith's LOW placeholder is **DISCARD APPROXIMATION** |
| Battle presentation (sprites, effects, messages, timing) | §8.9.9 lists what is presentation | **PORT FROM FFSMITH** / **KEEP FROM FFSERAPH** — FFOracle does not specify it beyond the call order and the frame counts |
| Fusion, chain explosion, Auto-battle | §13, `unresolved_questions.md` 1e | **STILL NEEDS RE** |

## Field / world / assets (unchanged by this phase, listed for the audit)

| subsystem | classification |
|---|---|
| Map chunks, tilesets, collision, z-order, rendering | **PORT FROM FFSMITH** (byte-identical render gate) / **KEEP FROM FFSERAPH** where the native architecture is better |
| Event VM, flags/vars, appear conditions, cutscene ops, NPC wander | **PORT FROM FFSMITH** |
| Random-encounter roll (common event 262) | **REIMPLEMENT FROM FFORACLE SPEC** — FFSmith's `--encounters` approximation is **DISCARD APPROXIMATION** |
| Shops / money / bag | **REIMPLEMENT FROM FFORACLE SPEC** (vectors exist) |
| Job / AP / ability progression | **REIMPLEMENT FROM FFORACLE SPEC** (vectors exist); FFSeraph's partial PASSIVES/ABILITY_SLOTS work is **MERGE / REFACTOR** |
| Save format (FSAV/SST) | **KEEP FROM FFSERAPH** / **PORT FROM FFSMITH** — the original `save.bin` is **STILL NEEDS RE** and is a preservation goal, not an engine one |
| Audio banks, BGM loops | **PORT FROM FFSMITH** |
| **Field image effects (0x25 / 0x26 / wait 15)** | **REIMPLEMENT FROM FFORACLE SPEC** — `formats/effects.md`, `development/contract_opcode_0x25.md`, two vector files; FFSeraph's resource preparation is **KEEP FROM FFSERAPH**; any engine rule "the effect completes when its duration elapses" is **DISCARD APPROXIMATION** (the wait is released one frame after the start; the effect lives until RemoveEffect) |

## Obsolete FFSmith behaviours (explicit list)

These are the ones an auditor should delete rather than tune, because FFOracle now knows the
original answer and it is *structurally* different:

1. **Run = 50 % coin flip.** The original is a hold-to-run frame counter with a per-battle
   budget from the level ratio, blocked by the ambush debt and by anything in flight, with no
   randomness and no per-attempt memory (§8.10).
2. **"Escaping gives partial rewards" / rewards at kill time.** Phase 5 pays nothing at all;
   even the after-battle HP/MP recovery abilities need the victory bit (§8.10.5).
3. **HP ≤ 0 means dead.** Death is a lifecycle: pending KO → commit → apply → `DeadBtlCharacter`
   → (death script) → death action (§8.6).
4. **Fixed SPD / simplified ATB.** The gauge, the threshold, the per-status timers and the
   wait rules are exact and observable (§8.5).
5. **Random enemy attack instead of the script VM.** Every monster's behaviour is bytecode; the
   VM is fully specified and vector-covered.
6. **"Counter = the target hits back for full damage".** It is a scheduler-pass reaction gated
   by the reaction bit, a 50 % ability roll (or a script hook), at 50 % damage, and it cannot
   chain (§8.9.4).
7. **Cover as a target swap.** Cover changes the damage recipient only; the command, the ATB and
   the target list stay with the covered member (§8.9.5).
8. **Reflect as "bounce back at the caster".** The destination is a random actor on the side
   opposite the reflecting target, chosen per target, never re-reflected (§8.9.6).
9. **`form.bin` byte 0 as a no-escape flag.** It is the Auto-battle toggle reset
   (contradictions #44) — a battle forbids escaping through `start_flags` bit4 only.
10. **Item-use amounts scraped from description text.** They come from the item's use-magic
    record (formula 6 = power × factor).

## Behaviour an engine must *not* invent

`ffd.battle.actor.OriginalNullDeref` marks states in which the original dereferences NULL (a
crash on a device). The first known one: a physical swing at a target whose result bit2
(reflected) survived because the apply step never ran — `battle_resolution.md` §8.9.6 "stale
bit2", contradictions #50. Retail does not reach it (the apply step clears bit2 before the next
action); an engine may assert there. There are no vectors for such states, by design.

## How to verify a port

Run the vectors (`conformance_vectors.md`) before the story regression: they localise a failure
to one routine or one frame, while a playthrough only tells you that something is wrong. The
whole-action file is the useful one for the action layer — it fails on *ordering* errors, which
is exactly what an engine written from prose tends to get wrong.
