# FFOracle handoff and update rules

[Documentation home](../README.md) · [Development index](README.md) · [Research workflows](../user_guide/research_workflows.md)

Snapshot: **2026-12-08**. This is the portable continuation entry point for
FFOracle, both a research toolkit and an end-user documentation archive. Update
this file's snapshot and current-state sections as work changes. The rules below
apply to every handoff update; they are not an invitation to repeat old session
transcripts or to copy machine configuration into public documentation.

## Read first

1. [Toolkit README](../../README.md) and [documentation home](../README.md).
2. The specification relevant to the task in the [format index](../formats/README.md).
3. [Project roles](../architecture/repository_relationships.md): FFOracle supplies
   recovered behavior and validation; FFSeraph is the production engine and
   FFSmith the reference/prototype engine. Do not infer either engine's current
   campaign progress from FFOracle's tests.
4. [Testing guide](testing_strategy.md), [conformance vectors](conformance_vectors.md)
   and the current [research evidence](../reverse_engineering/README.md).
5. Inspect `git status` and recent history before editing. A handoff snapshot is
   context, not a substitute for checking the current working tree.

## Include in every update

| Include | Required detail |
| --- | --- |
| Snapshot and scope | Absolute date, affected project, current objective and what was actually inspected. Clearly separate completed, in-progress, blocked and proposed work. |
| Accepted decisions | Preserve decisions already made; record newly resolved choices and still-open questions. Do not ask again for unchanged preferences. |
| Implementation summary | Concrete behavior changes, relevant repository-relative files and links to current guides/specifications. Distinguish a new capability from a refactor. |
| Evidence and confidence | Platform, source/chapter/record/palette identities, source hashes where relevant, native-function or vector citations, corpus limits and confidence. |
| Validation | Exact useful commands, pass/fail/skip totals, missing inputs and runtime/visual coverage. Separate construction smoke checks from functional and full-campaign validation. |
| End-user documentation | Update setup, dependencies, input/configuration instructions, feature controls and troubleshooting when affected. Maintain the README, topic indexes and return navigation. |
| Research archive | Link the current specification and dated evidence; preserve meaningful negative results, limitations and third-party attribution. Keep detailed internals in the reference pages. |
| Performance and QoL | Record measured conditions, cache bounds, cancellation behavior and remaining slow paths. Retain source provenance; image similarity or equal IDs do not prove identity. |
| Outputs and Git hygiene | Distinguish authored recipes/annotations, synthetic fixtures and reviewed reports from caches, game assets, local projects and safety copies. Check staged content and ignore rules. |
| Continuation | A short prioritized next step with required inputs and a completion criterion. Name genuine blockers without inventing environment or approval restrictions. |
| Repository/release state | Observed branch/base or committed checkpoint when useful; unresolved changes and applicable release rules. Do not guess a future commit hash or claim a push occurred without checking. |

## Omit from every public update

- Personal names/usernames used as instructions, profile details, private
  conversation history, home directories, drive-specific workspace paths,
  interpreter paths and other machine-specific defaults. Use relative paths,
  environment variables and clearly marked placeholders. Keep necessary machine
  notes in ignored `local/` or `HANDOFF.local.md` instead.
- Original APK/OBB/SP/JAR files, extracted commercial assets, original saves,
  bundled projects, full decompilation dumps, raw source-embedding logs and
  generated deployment folders. Keep only evidence appropriate for the repository.
- Caches, routine timing reruns, build products, rotating `.bak` / `.corrupt`
  copies, temporary files and unreviewed reports. Reviewed dated measurement
  summaries may be committed after checking their contents.
- Duplicated specifications, obsolete task prompts and historical numbers
  presented as current capabilities. Link dated evidence rather than silently
  overwriting its original corpus or carrying resolved gaps forward.
- Claims of complete test, animation, reconstruction or campaign coverage based
  on a narrower check. A decoder round-trip does not establish runtime readiness;
  skipped tests and unavailable chapters remain explicit limitations.
- Repeated confirmation requests for accepted routine choices, or new approval
  rules inferred from an old session's restrictions. Follow the current user
  instruction and applicable repository rules.

Do **not** remove legitimate research/tool credits or alter pinned conformance
fixtures to satisfy a text cleanup. Personal configuration and third-party
attribution are different kinds of information.

## Current scope and accepted decisions

- Keep the existing tabs. Propose any mergers separately, with capability parity
  and discoverability assessed before removal.
- Balance source information, names/IDs/palettes, animation detail, inspection,
  editing, comparison, search and exports.
- Use bounded memory and disk caches; provide user controls to clear derived
  data without touching sources or reviewed sidecars.
- Keep the README and documentation approachable for an end user researching
  the games. Technical depth remains accessible through linked references.
- Keep public handoffs portable. Machine-specific notes remain private/local.
- The graphics performance, documentation and Git cleanup landed together in
  `6b9984b`. Commit each completed, verified development batch with a message
  describing the behavior change. Follow any narrower commit instructions for
  the current task.
- Keep tileset recipes, implementation, tests and documented audit findings in
  Git. Regenerate detailed reports under `local/`.
- Stop tracking the three generated safety copies listed in the
  [Git hygiene assessment](git_hygiene.md), while preserving them locally and in
  existing Git history. Canonical annotation JSONs remain tracked.

## Implementation and evidence snapshot

### Battle launcher, story text and 1.2.0 deltas (0.43.2, 2026-12-08)

Corrections proposed by FFArchitect's retail census and approved by the owner:
op 0x50 is 23 bytes in retail with one unread trailing byte (ARM on both the 1.1.9
and 1.2.0 libraries, `python tools/handover_oracle.py trailing --so <libjniproxy.so>`);
`battle_resolution.md` §8.20.1 gains the branch-aware call reading (374 of 421 per-map
launcher calls resolve to constant formations, DATA); `system_message.msd` §1 is the
system-text table (`SystemText`, GameClass+0x4de00), and its record 579 is the only
1.1.9→1.2.0 difference; `parse_msd` now reads story banks with the correct u16 layout
(`parse_story_msd`). Validation: full suite 1,253 passed, 182 skipped, 3 failed — the
same three failures as the unchanged baseline (`test_battle.py::TestInitBtl::test_vectors`
and two Mobile retail tests that need local files).

0.43.3 adds `repack_obb` (owner-approved layout-preserving repack): no-op repacks of the
1.1.9 and 1.2.0 OBBs are byte-identical and size-changing edits round-trip; the 2026-05
claim that `dict_to_obb` repacks byte-identically is corrected in the discoveries log.

Story bank (docs only, 2026-12-08, from FFArchitect): the `form.bin` bank is variable
5:0, which `FieldClass::LoadData` sets from the pending scenario 5:3 on map load
("MoveScenario"), so it follows progression rather than the map; corpus fit and the
dormant-area rule are in `formats/battles.md` § Formations. No code change.

0.43.20 (2026-12-10): monster action census (`ffd.bsc.census.action_census`, `bsc_disasm.py
--actions`, synthetic test in `tests/test_bsc.py`); open question 8c (0xD2 with no selected actor).
FFSeraph 0.1.315 consumed it (enemy-spell lab target modes, formation sweep).

0.43.19 (2026-12-09): owner Windows run (Python 3.11.9): 1,450 passed, 4 failed, 12 skipped;
ARM `worldmap_oracle diff --n 3000` and `event_oracle diff --family end --n 400` 0 mismatches. The four
failures are fixed (Tools-view UTF-8 child output; FABJ / FUSE v2 test readers; genealogy listener).
`formats/saves.md` lists the 11 retail save-scene sites. pytest's faulthandler prints handled
"Windows fatal exception: access violation" tracebacks from unicorn `mem_map`; they are not failures.

0.43.18 (2026-12-09): World Map arithmetic ARM-verified (`tools/worldmap_oracle.py diff`;
the centring is two fused multiply-adds) and the field end (`event_oracle.py diff --family end`).
Clear save (`SaveSceneExec`) is still decompile-only.

0.43.17 (2026-12-09): magic body[37–53] and monster body[33–45] / [60–63] documented; only
monster body[1] stays open. Docs only.

0.43.16 (2026-12-09): battle-script ops 0x1D, 0x66 / 0x67, F3 and F7 named from their native
consumers; only 0xE6's model +0x160 stays open. Stale unresolved entries closed.

0.43.15 (2026-12-09): the last event-VM menu owners, documented with FFSeraph 0.1.309.
`ffd/menus/world_map.py` models op 0xaa's World Map from the decompile (records, list order,
centring, easing); `formats/world_map.md`. Ops renamed: 0x16 OpenFormation, 0x54 EndField
(field end → TitleScene), 0xaa OpenWorldMap. `formats/saves.md` "Clear save" (op 0x55's
`StartSaveScene(5)`); `formats/events.md` field end and the six unused ops. Next: an ARM run of
`ExecWorldMap` (unresolved 8b).

0.43.14 (2026-12-08): advisory fmts agree with the layouts (test).

0.43.13 (2026-12-08): `tools/layout_oracle.py` — ARM check of every layout variant (98/98 on 1.1.9
and 1.2.0): `python tools/layout_oracle.py --all --so <libjniproxy.so> --n 30`. Role `ignored` added.

0.43.12 (2026-12-08): layouts for every remaining retail opcode — all 166,863 retail packets of
1.2.0 match a layout.

0.43.11 (2026-12-08): layouts for 0x25, 0x01, 0x96, 0x2c, 0x4f — every retail opcode FFArchitect
did not already edit has a layout. Next (FFArchitect step E): layouts for the opcodes
FFArchitect edits with its own schemas (0x00, 0x03, 0x3d, 0x68 commands, ...).

0.43.10 (2026-12-08): layouts for 0x28, 0x2e, 0x61, 0x72, 0x79. Left without a layout: 0x25, 0x01,
0x96, 0x2c, 0x4f (plus FFArchitect's existing schemas, step E).

0.43.9 (2026-12-08): fifteen dialog/menu/flow/state layouts from existing ARM models.

0.43.8 (2026-12-08): layouts for 0x02, 0x2f, 0x27, 0x43, 0x64. Open: ARM checks that 0x2f byte 3
is unread and that 0x27's last byte reaches SetPaletteChange.

0.43.7 (2026-12-08): `Optional` operand bytes and tier D actor layouts (0x20, 0x5a, 0x7a).

0.43.6 (2026-12-08): tier C layouts (0x3f Jump, 0x40 RandomJump) and the branch-range
semantics FFArchitect validates against.

0.43.5 (2026-12-08): layouts gain repeated items and tier B (0x04, 0x07, 0x08, 0x35,
0x36, 0x75, 0x66, 0x68 with indirect forms). Open: ARM mutation check that 0x66 byte 1
and the unread mask bits are never read.

0.43.4 (2026-12-08): `ffd/events/layouts.py`, the byte-exact event operand layout spec
(owner decision: FFOracle hosts it; FFArchitect consumes it). Tier A of FFArchitect's
event-coverage plan (operand-less commands) is in; later tiers add variants with mode/indirect/
block/unread roles. Validation: `tests/test_event_layouts.py`; full suite failure set unchanged
versus the previous commit under xvfb (26 environment-dependent GUI/tool failures in this
container).

### FFSmith opening and message banks (2026-12-02)

The current objective is to replace FFSmith approximations per system with
FFOracle's decoded Android behavior, preserving useful prototype modes. The
user authorized relevant tests, compatible bundle changes and local commits.
Opening changes in FFSmith `1ba6aad` remove the fabricated New Game intro,
reset script state, route basic script audio and honor control-actor visibility.
The current batch preserves message tokens in **FMS2** banks, resolves simple
character names from baked defaults and pauses explicit sentence waits. FFSmith
still accepts legacy FMSG banks; rebuild it before baking FMS2. See the
[asset pipeline](../architecture/asset_pipeline.md) and FFSmith's
`docs/systems/dialogue.md`.

**HIGH:** FMS2 retains the original tokens. **MEDIUM:** default-name resolution
covers only part of the original behavior. FFSmith now decodes sentence packets
and uses independently timed fade-in, hold and fade-out slots, rendering their
rectangles, alignment and colors; it defaults to the Android 30 Hz frame cap.
Font metrics, wrapping, scheduler ordering, `sentence_end` trigger dispatch and
the fixed-timestep catch-up remain approximations. The invented blue narration
backdrop and prompt have been removed; palette effects and the original font
remain incomplete. The opening and maps have not been compared visually with
Android. New Game now clears FFSmith's inventory and wallets; field opcodes
`0x07` / `0x08` apply money and item changes with signed wrapping via the shop
rules. **MEDIUM:** party initialization, independent three-bag selection,
other event operations, scheduling, image effects and field rendering remain
incomplete (`ffd/field/party_ops.py`, `ffd/shops/model.py`). Message wait flag
`0x40` and ordinary opcode `0x78` now pause and resume nested events after
dismissal; **MEDIUM:** kept-open state, scene-pause variant and trigger
scheduling remain incomplete (`ffd/field/dialog_ops.py`). FFSmith now defaults
to instant, three-line dialogue pages and a 12-tick page turn; its bitmap-font
wrapping and other message flags/styles still approximate the original
(`ffd/field/message.py`, `docs/formats/events.md`).
**MEDIUM:** FFSmith now honors the FFM7 camera-clamp flag, exposing wrapped or
clear chips outside unclamped maps; its easing, movement wrapping and 3D
world-map rendering remain incomplete (`docs/formats/maps.md`, FFSmith
`docs/systems/camera.md`).
**HIGH:** FFSmith's screen-fade state replays 212 Android vectors from
`tests/fixtures/field_screen_vectors.json`. **MEDIUM:** opcode `0x2a` uses its
decoded direction, style, color and duration; field scheduling, band-wipe
rendering and warp recovery remain approximate (`ffd/field/screen.py`,
`docs/formats/maps.md`, FFSmith `docs/systems/rendering.md`).
**HIGH:** optional `text/names{N}.bin` FMS2 banks preserve English speaker
slots and tokens. **MEDIUM:** FFSmith draws resolved speaker names in a
separate window; font metrics, name-window flags and dynamic names remain
incomplete (`ffd/text/field_text.py`, FFSmith `docs/systems/dialogue.md`).
Older bundles continue without names; truncated banks are rejected.

Focused validation: `python -B -m unittest tests.test_ffsmith_use_bake` (3 tests);
FFSmith `ffsmith_unit` (75 unit groups / 980 checks and 26 integration
groups / 363 checks), and the retail `opening` filter
(two groups / 16 checks against a separately supplied bundle); the earlier
`baked_message_character_names` filter passed four checks, and
`story_message` passed five. Local opening-frame
captures, a named dialogue and a map-edge camera capture were inspected but not compared against the original. These checks do
not establish campaign or visual fidelity. The local playable build uses the rebuilt engine and FMS2 banks;
generated assets and saves stay local. Other existing FFOracle edits outside
this batch must be preserved.

Next, reconcile scenario party and independent bag initialization with the
event mutations that follow, then implement the original field scheduler and
palette effects. Compare opening timing and presentation against the original
before declaring it faithful.

The earlier character/palette work was committed at `238575e`; the subsequent
acknowledgement edit at `9caf262` is preserved in the
[credits](../reference/credits.md). The present batch adds:

- Shared metadata-first graphics galleries, paged thumbnails, bounded decoded
  image/frame/disk caches, pixel inspection, pinned comparisons and exports.
- Deferred/coalesced hidden-view refreshes and stopped hidden playback;
  native known Mobile field/job animation sequences and bounded strip exports.
- Chapter-local monster model/palette provenance and decoded fields; retained
  Mobile-format OBB sources remain distinct from scratchpad sources.
- Task-based documentation, grouped indexes, setup/path/sharing guides,
  personal-reference cleanup and portable boot-data analysis inputs.
- This handoff policy, a reviewed ignore assessment and local-output exclusions.

See the [graphics audit](graphics_workbench_performance.md) for timings, controls,
cache limits and consolidation proposals. See [Character Lab](character_lab.md)
for recolor/conversion behavior, and the
[Mobile leftover investigation](../reverse_engineering/mobile_leftovers_2026-11-21.md)
for retained-art versus reconstruction evidence. No new engine/game-data schema
or release-version bump is part of this batch.

## Validation snapshot and remaining limits

- Graphics validation: 14 views profiled, all 40 registered views constructed;
  five targeted suites recorded **55 passes and one live-JVM skip**. This is the
  recorded batch, not a fresh claim that the entire repository suite passed.
- Documentation/tool integration: **22 Tool Runner tests passed**; local links,
  heading targets and workstation paths were audited with `tools/docs_audit.py`.
  The final audit output is the source for its document/file count.
- Focused checks exercised the documentation auditor's positive/negative cases
  and boot-data input/default precedence, plus compile and whitespace checks.
- Runtime recolor suitability, special NPC animation ownership, exhaustive UI
  interaction and sustained expensive-effect rendering remain limited or manual.
  Six surviving Mobile scratchpads do not establish recovery of missing chapters.
- Frozen research fixtures are unchanged. Detailed evidence and test commands
  remain in the linked audit/testing documents.

## Save Editor maintenance

FFOracle 0.43.21 adds party transfers and JP-paid job cap increases for
ordinary FFSeraph saves. The cap operation calls the existing progression
model and checks the job's learned bit and side. The Windows UI smoke
exercised both dialogs. A copied campaign file transferred one member
and raised cap 3 to 4 at the cost of 1 JP, then reloaded and rendered in
FFSeraph 0.1.323. The original source file matched byte for byte.

FFOracle 0.42.0 adds a read-only game data check, party HP/MP restoration and
draft revert. In-place writes keep numbered backups. `SUSP` accepts field dash
input and its anchor stays read-only. See the [save format and editor guide](../formats/saves.md).

FFSeraph 0.1.263 (`64ec8ef158bf60cd05893087a7d3b22f19776ee6`) is the reference
for the input mask and `storyReplayDataFingerprint`. The comparison covered 22
copied native files and one engine-written dash session. All matched the C++ dump
and round-tripped byte for byte. The engine restored a healed copy and the dash
session headlessly and drew both restored fields. The save test modules passed
37 tests with the native corpus, alongside a Tk workflow smoke test. Retail
Android `save.bin` keeps its own separate codec.

## Current continuation: Graphics review

Refresh **Unified graphics review → Review comparisons.html** for all
graphics review batches. The December pass adds seven native monster palette
drafts searchable by `dec02-mon`. Compare silhouettes with the sheet opacity
slider and check the lower edge of each monster before recording a decision.

The gallery opens on candidates by default. Use
candidate-scoped decisions, source and target pins, and JSON feedback for
the next recipe pass. The November 22 refresh includes 15 new disabled
battle-effect recipes. On November 28 the same page gained 197 exact effect
textures and 114 review candidates. Only exact full-canvas visible RGB and
alpha matches may activate automatically. Review the 90 monster and 24 effect
texture proposals through the filtered queue and export the candidate-specific
decisions. FFSeraph consumes the same pinned recipe files. Generated images,
feedback and detailed audit output remain local.
[Gallery and feedback workflow](asset_review.md)

### Mobile tilesets

The unified-review pass covered 171 Android targets. The approved catalog now
has 84 recipes, with 83 additional disabled candidates. Preserve native palettes
where present, fit explicit target variants where needed and keep missing Mobile
art visible. Use the shared tall-grass rule for declared compatible layouts.
Preserve zero-alpha destination cells from the exact Android variant. In
`mc0_0` through `mc0_3` and `mc76_1`, copy Mobile 59 and 60 to 220 and 221
and retain the two distinct Android settlements. Preserve the Android
settlement at 28 and 29 for `mc1_2` and the three other CPK1 drafts. For
`mc19_0`, three paired maps confirm Mobile CPK19 cell 32 at Android cell 142.
The `mc6_0` layered draft leaves Android 59 empty and composites 60+59 and
62+63 in their occupied destinations. Check the alternate ground at maps 1015
and 1021 and resolve the divergent placements of cell 119 before adopting
that draft.
[Conversion audit and source evidence](tileset_conversion_audit.md)

The strict all-Mobile selection has 57 sheets. All 84 approved recipes passed
texture round-trips. The indexed map census covered 1,679 Android records.
None of the 113 unfilled cells in approved recipes is reached by those maps
or geometric frame runs. The November 22 batch adds 17 partial drafts across
shoreline, world, cave, and riverbank atlas families. Seven reuse exact Android
aliases. Use the new review gallery to confirm regions and palettes before
promoting layouts. Live Android and FFSeraph gameplay checks remain open.

## Before completing a handoff update

1. Inspect changes and refresh current guides/specifications; add a changelog
   entry for logical code changes. A release-version change requires matching
   changelog and README versions; follow applicable version-approval rules.
2. Run the checks appropriate to the change. For documentation:
   `python tools/docs_audit.py`; for whitespace: `git diff --check`.
3. Review `git status`, `git diff` and staged content. Confirm private/generated
   output is ignored while authored research remains visible. Ignore rules do
   not untrack an existing file by themselves.
4. Record genuine failures and skips, then commit the verified development
   batch within the task's scope. Record a push separately when requested and
   completed.
