# FFOracle Capability Report

[Documentation home](../README.md) · [Section index](README.md)

*(Filename kept as `toolkit_status.md` for link compatibility; the project was called the "Toolkit" until 2026-09-22 — historical version stamps below keep that name.)*

*Audit snapshot 2026-06-10, toolkit **0.7.25** — **update 2026-09-21 (0.9.3):** `ffd/bsc` (battle-script VM) and `ffd/jobs/progression.py` (job/AP/ability chain) added, both verified against the original ARM64 code under Unicorn. **Update 2026-09-22 (0.9.4–0.9.8):** `ffd/battle` (battle action resolution, command menu, Memorandom, Recollect, the battle-script ATTACK op, the status lifecycle and the ATB scheduler) and `ffd/shops` (shops, money, bag), all ARM-verified; item / magic / monster bodies fully mapped. **Update 2026-09-22 (0.10.0):** `ffd/battle/death.py` (commit / apply / KO / death scripts / revival / battle result) and `ffd/battle/auto.py` (Confuse / Berserk automatic actions, SetCommand, every target mode) plus the frame driver in `scheduler.py` — the core battle lifecycle is specified end to end and ARM-verified (65 routine families); `tools/mutation_check.py`; `tests/` holds 167 unittest cases (tiers skip when local game files are absent). **Update 2026-09-28:** `ffd/battle/action.py` (the ChrAction / EneAction step machines, Counter / Cover / Reflect / Backup / Runic) and `ffd/battle/escape.py` (Escape / Run, the encounter-initiative roll, the frame gate) — verified by a new **whole-action oracle** (`tools/action_oracle.py`) that runs the original `BattleScadule` frame after frame; `tools/battle_census.py` (what the shipped game uses of those systems); vector schema ids on every fixture; 172 unittest cases. **Released as 0.11.0 (2026-09-28)** with the ARM-harness NULL-dereference guard (contradictions #50); 174 unittest cases. **Update 2026-09-28 (unreleased):** workbench overhaul phases 1–4 — grouped lazy sidebar, `ffd/services/`, the **Effect Player** (`ffd/effects/anime.py`, `render.py`, `tab.py`), the **Data Browser** (`ffd/browser/`, probed byte maps + engine structs + cross-refs) and **Script Tools** (`ffd/scripts_view/`: bsc stepper on the reference VM, event packets with links and a usage index) and the **Battle Sandbox** (`ffd/sandbox/`: every conformance vector stepped on the models with BTLACT diffs, trace, verdict and a damage probe); plan in `docs/development/gui_overhaul.md`. **Update 2026-09-29 (unreleased):** `ffd/battle/bsc_exec.py` — battle scripts with the whole op set (except `JOIN_PARTY`) inside the action layer, ARM-verified by `tools/action_oracle.py --kind ai` (90 vectors, `action_oracle_ai_vectors.json`); retail monster AI runs in the Battle Sandbox (all 1 887 formations; JOIN_PARTY included); **Fusion** decoded and ARM-verified (`ffd/battle/fusion.py`, kind `fusion`); **songs / dances** (`CalcBattleFieldParam`) ARM-verified; Auto-battle, chain explosion and the screen layers / shakes (`ffd/battle/screen.py`: ShakeExec consumes RNG) and the end phases (`ffd/battle/victory.py`: victory rewards, Game Over, script end, Teleport) ARM-verified; `AddExp` / `LevelUp` ARM-verified (`job_oracle`); the item window and `EndBattle` ARM-verified; the Battle Sandbox plays encounters to the return boundary (`ModeChange`); **the battle start** (`ffd/battle/start.py`: `InitBtl` as a whole, kind `initbtl`) and **the field side of the hand-over** (`ffd/field/handover.py` + `tools/handover_oracle.py`: op 0x50 / LoadFormation / GetReferenceBattle / ModeBattlePause) ARM-verified, and a retail census of every battle call (`ffd/field/census.py`); the field hazards (`ffd/field/hazards.py`) and the event VM's variables / flags / references / conditions (`ffd/field/vm_vars.py`) and its party / item / etc / map-position references (`ffd/field/references.py`) the party-state, party-table and side / bag event ops (`ffd/field/party_ops.py`) the VM data ops (`ffd/field/vm_ops.py`) the progression ops (`ffd/field/progression_ops.py`) and the flow / wait / audio ops (`ffd/field/flow_ops.py`) ARM-verified (`tools/field_oracle.py`); **the original `save.bin` record, suspend record and slot summaries** decoded and ARM-verified both ways, a retail file round-tripping byte-identically (`ffd/formats/android_save.py`, `tools/save_oracle.py`), with a **save editor** (`ffd/formats/save_edit.py`, `tools/save_edit.py`, the Workbench "Save Editor"); 319 unittest cases. **Released as 0.12.0 (2026-09-30).** **Update 2026-09-30 (unreleased):** the dialog / menu ops (`ffd/field/dialog_ops.py`) and the party-data ops (`ffd/field/party_data_ops.py`) ARM-verified; **the event scheduler** (`ffd/field/scheduler.py`), chara / event / map references (`ffd/field/event_refs.py`) and map load / reload (`ffd/field/map_load.py`), the map header (`ffd/field/map_header.py`) and event selection (`ffd/field/select.py`) ARM-verified by a whole-event oracle (`tools/event_oracle.py`, incl. retail whole-event runs); FFSeraph contracts `contract_ffseraph_event_vm.md` and `contract_ffseraph_saves.md`; the pause modes (`ffd/field/modes.py`), the engine-called commons and whole field frames (`ffd/field/frame.py`: `MoveMainProcess`, the suspend autosave) ARM-verified (families `scene`, `calls`, `frame`), the hit-trigger producers (`ffd/field/hits.py`, family `hits`) and fade / flash / shake timing, the oblique / zoom tweens and the message choice (`ffd/field/screen.py`, families `screen`, `producers`), the message box and the sentences (`ffd/field/message.py`, `ffd/field/sentence.py`, families `message`, `sentence`); 361 unittest cases. **Released as 0.13.0 (2026-10-01)** — the frozen field-runtime checkpoint for FFSeraph. **0.14.0 (2026-10-05):** the original Mobile game under a JVM oracle (`ffd/mobile/`, `tools/mobile_oracle.py`) — preservation models plus the Mobile ↔ Android delta report; Workbench platform switch. The Mobile picture packs and the `class_18` animation format, jar-exact (`formats/mobile_graphics.md`). **Ports** (`ffd/ports/`, `tools/ports.py`, Workbench section "Ports"): Mobile monsters, battle backgrounds, pictures, characters and tilesets into a repacked `main.obb`, an FFSeraph folder or an FFSmith bundle (`development/ports.md`). The ICP encoder now writes the retail channel-marker pixel. 412 unittest cases. **0.15.0–0.15.3 (2026-10-06), released as 0.16.0:** battle graphics ports — effects, weapon art, battle UI, party job sheets (below); 447 unittest cases.

**Update 2026-09-28 (0.11.1):** `ffd/effects/` (field image-effect lifecycle for event 0x25 / wait 15 / 0x26, per-tick layer evaluation and draw) + `tools/effect_oracle.py`, two new vector files, `tests/test_effects.py` (192 unittest cases). (`ffd/__init__.py`), 65 commits, ~24K LOC in `ffd/` + `tools/`. Confidence labels: HIGH/MEDIUM/LOW; claim statuses per the audit method (Confirmed / Partial / Inferred / Unverified / Incorrect).*

## Shape

**2026-12-11 — Character Workshop custom body editor:** the Workshop loads the
local blank-body pack and edits custom PNG layers on field and battle pose
grids. Editable projects and sheet exports stay in the local custom directory.
See the [body editor workflow](../development/character_body_editor.md).

**2026-12-11 — Character Workshop party pose alignment:** the Workshop compares
source-backed Mobile and Android field and battle keys for unresolved party
looks. The view shows aligned previews and differences, and pose decisions
are separate from mask reviews and Ports recipes.
See [local pose coverage](../development/character_party_poses.md).

**2026-12-11 — Character Workshop 0.43.22:** native pose comparisons support a
local semantic component library with append-only review revisions. An
exploratory ranking reports partial Mobile evidence from the local sources.
The custom composition renderer provides a separate versioned PNG contract.
See [coverage and limitations](../development/character_components.md).

**2026-12-11 — Character Workshop milestone 4:** the workbench has visual queues
for unmatched Mobile target masks and Android donor masks. The queues display
saved decisions and outline hints, and can rank composites from the current
review folder.

**2026-12-11 — Character Workshop milestone 3:** the view opens the local
census by default. The reconstruction command checks exact sheet matches and
enabled recipe references, then ranks placements supported by accepted Mobile
and Android masks. Composite decisions stay in separate review records.

**2026-12-11 — Character Workshop milestone 2:** native atlas rectangles from
Mobile field and battle animation records and Android map, battle and menu
bindings. Graphics → Character Workshop opens a census and displays original
frame crops, mask overlays and isolated pixels for human review.

**2026-12-11 — Character Workshop milestone 1:** headless provenance-aware chpk /
fldchr census, exact/palette-partition/silhouette evidence groups, proposed field
grids and connected-region candidates with separate hash-bound human reviews.
No semantic body-part extraction, reconstruction, recipe promotion or engine
integration is claimed. See [scope, local census and contracts](../development/character_workshop.md).

This report combines dated capability checkpoints. Earlier test counts and gaps
are historical; use the linked format specifications for the current interpretation.

**Update 2026-11-21 — HIGH (implementation / local checks):** graphics gallery
construction is metadata-first, thumbnails are paged, decoded-image caches are
byte-bounded and optional content-keyed disk thumbnails/indexes are disposable.
Managed hidden views defer/coalesce source refreshes and playback stops on hide.
Known Mobile field/job animation ownership now uses existing native parsers;
Monsters uses chapter-local canonical model/palette relationships and real decoded
values. Source-specific rows are retained. See
`../development/graphics_workbench_performance.md` for coverage, measured bounds,
limitations and consolidation candidates. No engine/game-data format is changed.

**Update 2026-11-21 — HIGH (implementation):** Ports → Character Lab
(experimental) adds native field/battle palette selection, editable donor color
transfer, source-bound recipes and main/menu asset export through existing port
writers. See `../development/character_lab.md`. The reproducible OBB/SP audit
(`tools/mobile_leftover_audit.py`) confirms 24 retained image variants absent
from the six SPs and distinguishes stored cross-side palettes from inferred art
(`../reverse_engineering/mobile_leftovers_2026-11-21.md`). Runtime validation of
the new combinations is still pending; existing engine contracts are unchanged.

A Tk workbench with **40 registered views** (2026-11-21) over a headless parser library. Every tab consumes the same parsers a script would; `gui_stub.py` lets `import ffd` work without Tk. Central `FFData` model holds raw bytes from `.sp`/`.obb`/`.apk`/`.jar`/`.jam` sources plus the sidecar JSON caches. CLI entry points: GUI (default), `--bake-ffsmith`, `--android-export`, `--android-encode`, `--compare`.

## Extraction coverage

| Source | Status |
|---|---|
| Mobile `.sp` scratchpads | ✅ HIGH — full directory decode (`containers/sp.py`); 6 of 14 chapters dumped (rest lost media) |
| Android `.obb` | ✅ HIGH — XOR-0x14 container, FAT, INP/mtxs/ICP payloads; **byte-identical repack** with `repack_obb` (layout-preserving, verified on the 1.1.9 and 1.2.0 OBBs 2026-12-08); `dict_to_obb` is payload-exact only (one chunk per file) |
| `.apk`/`.jar`/folders | ✅ HIGH — zip/folder loaders |
| ICP images | ✅ pixel-perfect 2137/2137 decode + a working **encoder** (`android_export/icp.py`); the engine's ICP / INP loaders modelled and ARM-verified (`ffd/images/texture.py`, 0.24.0) — byte 3 is a draw-nearest flag, only 0 / 1 in retail (HIGH) |

## Parsing coverage by domain (status × confidence)

| Domain | Mobile | Android | Notes |
|---|---|---|---|
| Maps | ✅ HIGH | ✅ HIGH — engine-derived two-sheet-slot decoding | `parse_android_map_engine` = LoadMapInfo port; reviewed annotations remain separate evidence (see maps spec) |
| Tilesets | ✅ HIGH (cpk/mpk indexes, palettes) | ✅ HIGH (mc png + lookup table) | + cpk→mc SAD matcher, manual overrides, custom palettes, builds |
| Collision/chip attrs | ◑ capk.dat decoded as the jar loads it (field meanings open) | ✅ HIGH (pass/anim/floor bits) | `maps/capk.py` |
| Sprites/images | ✅ HIGH (ic, containers, GIFs with palettes — jar-exact `ffd/mobile/images.py`) | ✅ HIGH (fldchr PNG, ICP header pinned) | + Mobile→Android converters (chars + tilesets) + `ffd/ports` (monsters, battle backgrounds, pictures) |
| Animations | ✅ HIGH `class_18` format (bganm jar-exact, btlanm parses; `ffd/mobile/anim.py`); btlefc HIGH (`mobile_effects.md`); field charas HIGH, jar-exact (boot §19 records over chpk, §20 motion sets; `ffd/mobile/field_chara.py`, `mobile_graphics.md` §8) | ✅ HIGH (`field_anm`, `btlanm_sp`) | spritegeo + sprite_grid.json overrides |
| Events | ✅ HIGH (jar-exact map parser + 94-op Mobile table, field-VM data layer jar-verified) | ✅ HIGH (packs, 96-opcode table, real branch semantics 0.7.24/25) | shared opcode DB |
| Text | ✅ HIGH (message.dat) | ✅ HIGH (.msd, system_message 6-lang, msg{N} banks) | |
| Items/Jobs/Monsters/Abilities/Characters | ✅ HIGH (BE §4/§5/§8, chara_set) | ✅ HIGH (LE §5/§6/§9, §2/§3/§4) | namedesc shared decoder; bodies partially field-mapped (see formats/) |
| boot_data | ✅ HIGH TOC + labels (~21 sections) | ✅ HIGH all 16 sections enumerated; §1 scenario decoded 0.7.24 | |
| Audio | ✅ HIGH (snd.dat MFi banks → .mld) | ✅ HIGH (OGG banks, bgm_loop, res.bin names) | [Batch MIDI export](../formats/audio.md#export-mld-and-midi) via MLD Player |
| Formations | ✅ HIGH (form.bin) | ✅ HIGH — `form.bin` parser and retail/oracle checks | |
| Saves | n/a | original `save.bin` record is ARM-verified (`formats/saves.md`); FFSmith FSAV is a separate engine format | |
| Battle/AI logic | preservation runtime models and JVM checks (`formats/mobile_runtime.md`) | `bsc.dat` VM decoded (0.9.2) | |
| Job / AP / ability progression | layout shared (data cross-check) | ✅ HIGH — `jobs/progression.py`, ARM-verified (0.9.3) | spec: `formats/job_progression.md` |
| Battle action resolution + command menu + script attacks + status lifecycle / ATB + KO / revival / battle result + automatic actions + frame driver + **action layer, reactions and Escape** | — | ✅ HIGH — `battle/`, ARM-verified (0.9.4/0.9.5/0.9.7/0.9.8/**0.10.0**/**2026-09-28**) | spec: `formats/battle_resolution.md` §8.9–§8.10 |
| Shops / money / bag | — | ✅ HIGH — `shops/`, ARM-verified (0.9.6) | spec: `formats/shops.md` |

## Mobile graphics and ports (2026-10-05, 0.14.0)

- `ffd/mobile/images.py` loads every Mobile picture pack as the jar does: `ic` / GIF / BMP / zip entries, palette variants including the GIFs', and the `bip` groups.
- `ffd/mobile/anim.py` covers the `class_18` animation format: parse, clock, render, the eight transforms. `battle_background` composes `bganm` over `bg`.
- JVM oracle families `images` (4 756 pictures) and `bganm` (83 backgrounds): pixel-exact.
- At this 0.14.0 checkpoint, `btlanm` parsed and `btlefc` was not yet decoded; the next battle-graphics batch below supersedes that gap.
- `ffd/ports/` is the port set (JSON) with five kinds (monster, battle_bg, picture, character, tileset). It has placement / encoding options, replace or add (monster add-mode rewires boot_data §9 records), and three writers:
  - the OBB repack, verified by read-back;
  - the FFSeraph folder (raw + PNG per image);
  - the FFSmith bake over an overlay.
- Workbench "Ports" section: Port Builder (browser, options, 3 previews, the set) and Port Output (check / build). Sprite Converter and Android Export moved there.

## Battle graphics ports (2026-10-06, 0.15.0–0.16.0)

- `ffd/mobile/effects.py`: the Mobile battle-effect engine (`class_12` / `class_4` / `class_18`), jar-exact — 6 176 runs, 128 488 frames, all five chapters (`formats/mobile_effects.md`). `btlefc` is decoded.
- `ffd/effects/archive.py`: `btlefc_sp` / `btlanm_sp` read / write, byte-identical round trips.
- Port kinds `effect`, `weapons`, `battle_ui`; character items write the job sheets' `_1` menu sheets. Views: Effect / Weapon / UI / Party Ports.
- Verification through FFOracle's Android models (MEDIUM, decompile): effects 1 501 / 1 531; swings 54 runs, 0 differing pixels; status overlays 11 × 24 frames, 0; job sheets 110 × 22 keys, two known Android-side differences.
- `ffd/sprites/battle_spec.py` derives the battle mapping specs from both platforms' party animations.
- Not yet run in the game (M10). Notes for the engines: `development/engine_notes_0_16.md`.

## Battle presentation (2026-10-12, 0.17.0)

- `ffd/battle/presentation.py`: `SetChrWaitAnim` / `SetChrStatusDisp` (resting poses, facing, the run-away pose, the status overlay and effect), `MovePos` + `MtxObjCtrl::Exec` (moves, the drawn lag), and `SetViewParam`'s writes into the objects an effect's layers are bound to (how attacks, spells and hit reactions pose actors). ARM-verified by `tools/presentation_oracle.py` (families `wait`, `move`, `objlayer`; 600 vectors, `battle_presentation_vectors.json`; mutation-checked: signed dx, the fused steps, overlay order, masks).
- `presentation_oracle.py trace`: whole curated actions (attack one / two hands / unarmed, enemy attack, KO, Fire, Cure, Potion, Defend, victory, escape, entry) on the user's archives with the presentation layer native — the retail timelines and step lists in `formats/battle_presentation.md` §7 (research; nothing exported).
- The baker writes `data/btlefc.bin` (the archive verbatim) and `data/btlact.bin` (FBAC: item / spell effect ids); FFSmith 0.6.0 plays the actor-bound layers from them (`tests/test_ffsmith_btlefc.py`). 470 unittest cases.

## Command-line tools in the workbench (2026-10-12, 0.18.0)

- `ffd/tools_view/`: **Tools > Tool Runner** runs every CLI tool (12 ARM oracles, the Mobile JVM oracle, `mutation_check`, the analyzers, `--bake-ffsmith`, `--pack-obb`, the OBB extractor) from forms read off each tool's `argparse` parser; requirement checks with a pip install button; background runs with streamed output. **FFSmith Bake**, **OBB Pack / Extract**, and under *Analysis* **Boot Data TOC**, **Job Learn Tables**, **BSC Checks**, **Battle Census** (`development/gui_overhaul.md`).
- `ffd_obb_extractor.py` / `ffd.containers.obb.main` run again (the function had been truncated since a728b60).
- `tests/test_tools_view.py`; 492 unittest cases.


## Menus and the equipment rules (2026-10-13, 0.19.0)

A survey of what remains undecoded in the menus and UI (`development/menus_ui_survey.md`,
13 areas ranked), the `layout.dat` element table decoded (`ffd/ui/layout.py`, HIGH), and the top
item taken all the way: **the equipment rules** — `ffd/menus/equip.py` (IsEquip, Equip /
UnEquip, Remove all, the equipment list and its sort orders, Optimal with the Dual Wield rule,
the stat preview, the whole Equip screen, the battle Equip list, the equip-ability helpers),
ARM-verified by `tools/menu_oracle.py` (18 families byte-exact, 248 vectors
`menu_equip_vectors.json`, `fforacle.menus.equip/1`); spec `formats/equipment.md`, engine contract
`development/contract_equipment.md`; event op 0x09 can run the real rules
(`event_equip_result`). The FFSmith bake writes `data/equip.bin` (FEQP). HIGH.

## Field item and magic use (2026-10-13, 0.20.0)

Survey item 2 (and item 9, the Memory screen) taken all the way: `ffd/menus/use.py` — HP / MP
and the stat-up bonuses, which items may be used or discarded, the item hand-offs (events,
event-only items, the target window, the Memory screen), `ItemEffect`, `UseMagic` (restore
formulas, the all-target split, variance, status set / cure, revive, full restore, the MP cost),
the bag sort, the field command list (exact `QuickSort`), the spell list, and the whole Item and
Magic screens — ARM-verified by `tools/use_oracle.py` (17 families byte-exact, 326 vectors
`menu_use_vectors.json`, `fforacle.menus.use/1`, random plus forced corner scenarios; every
non-equivalent mutant of the model is caught); spec `formats/field_use.md` (incl. the Mobile
differences), engine contract `development/contract_field_use.md`. The FFSmith bake writes
`data/use.bin` (FUSE). HIGH.

## The Ability, Job and Formation screens (2026-10-13, 0.21.0)

Survey item 4 taken all the way: `ffd/menus/ability.py` — the ability cells (set, add, release,
the fit tests, the moved-up start), the innate list, the ability list and its three sort orders
(exact `QuickSort`), the set-check bits, `SetJobStatus` / `ChangeJob` on the GameClass image,
the Ability screen (`AbilityFunc`), the job list and the Job screen (`JobFunc`: the job change
with its before / after preview, the cap raise, the all-master grant), the Formation screen
(`FormationFunc`, `SwapPartyMember`) and the three openers — ARM-verified by
`tools/ability_oracle.py` (23 families byte-exact, 546 vectors `menu_ability_vectors.json`,
`fforacle.menus.ability/1`, random plus forced corner scenarios; every non-equivalent mutant of
the model is caught); spec `formats/ability_job.md` (incl. the Mobile differences), engine
contract `development/contract_ability_job.md`. The FFSmith bake writes `data/ability.bin`
(FABJ). HIGH.

## The battle menu and target selection (2026-10-19, 0.22.0)

Survey item 3 taken through the FFOracle chain (no engine work this time): `ffd/battle/menu.py` —
the target cursor (`StartSelectTarget`, `InitTargetCursor`, `SelectTargetExec`, `SetSelectTarget`,
`ChangeTargetOne_or_All`, the cursor drawing), the keypad cursor and queue helpers nothing calls
any more (a PLT-aware scan of the binary finds no reference), the command menu (`StartBattleMenu`,
`BattleMenuExec`, `BattleMenuMain`, `SetBtlPlayerCommand`, `EndBattleMenu` with the cursor
memory), the menu queue and member switching, the spell / item lists (`StartBattleMenuSkill`,
`CheckBattleMenuSkill`, `BattleMenuSkill`, `BattleMenuItem`, `SelectItem`) — ARM-verified by
`tools/btlmenu_oracle.py` (32 families byte-exact over the BattleClass / GameClass images, the
widget layer and every call with its arguments; 918 vectors `battle_menu_vectors.json`,
`fforacle.battle.menu/1`; complete instruction coverage but crash-only paths; every
non-equivalent mutant caught); spec `formats/battle_menu.md` (incl. the Mobile differences and a
retail target-class census), engine contract `development/contract_battle_menu.md`. HIGH.

## Map chips (2026-10-19, 0.23.0)

The medium-confidence map rows taken through the FFOracle chain (no engine work): `ffd/field/chips.py`
— the two sheet slots (a cell's high byte picks one), `LoadChipImage`, the eleven-word chip
record of `capk.dat`, the attribute-plane flag override and the flag bits' readers, chip
animation, `GetUpdateChipID` wrapping, the clear chip, the minimap image and the lookups
everything else uses — ARM-verified by `tools/chip_oracle.py` (28 routines; 1 220 vectors
`field_chips_vectors.json`, `fforacle.field.chips/1`, replay `ffd/field/chip_vectors.py`; every
retail chip record through the original loader; 43 equivalent mutation survivors); spec
`formats/maps.md` "Chips". It corrects the damage-floor reading behind FFSmith's
`chipfloor.bin` (contradictions #64). HIGH.

## Texture loading (2026-10-19, 0.24.0)

`ffd/images/texture.py` covers how the engine turns ICP / INP files into GL textures:
`LoadTextureFromICPBuffer`, `LoadICPDataBuffer` (the channel-marker permutation, the
`GL_PALETTE8_RGBA8_OES` upload at the header's physical size), `LoadImageBuffer` (RGBA at a
power-of-two stride), `calcUpper2Pow`, `Release`, `CreateTexture`, `SetImage2D`, `ReCreate`
and `CalcImageDrawUV`. The Java decode (`MainActivity.loadTexture`) is the seam. ARM-verified
by `tools/texture_oracle.py`: 9 families, 540 vectors `texture_vectors.json`
(`fforacle.texture/1`), 58 equivalent mutation survivors. Every retail ICP / INP loads through
the model; 1 796 ICPs are pixel-identical to `decode_icp` (the other 2 are its magenta placeholders). Spec: `formats/sprites.md` "ICP container". HIGH.

## Animation playback and party models (2026-10-20, 0.25.0)

`ffd/effects/anime.py` is now the exact model of `MtxAnmData` / `MtxAnmCtrl`: loops, keys,
parts, the colour multiply, half-texel records, the anime rectangle, the single-sprite draws and
the controller (`SetAnimeData`, `Exec`, `Draw`). It emits the `MtxGraphics3D` calls bit for bit;
the effect player's parts view shares the same path. ARM-verified by `tools/anm_oracle.py`
(730 vectors `anm_playback_vectors.json`, `fforacle.anm.playback/1`, 49 equivalent mutation
survivors). `retail` plays every retail animation of `btlanm_sp` / `field_anm` / `sysanm` /
`feanm` with 0 differences. `ffd/battle/player_model.py` covers `ReadBtlPlayerModel` /
`ReadPlayerJobModel` / `LoadCharaImage`, verified by `tools/player_model_oracle.py` (280
vectors). Spec: `formats/animations.md` "Playback". HIGH.

## Field draw order (2026-10-20, 0.26.0)

`ffd/field/draw_order.py` models `SortIndexOfChara` (effects, tiled layers and charas in one
324-slot sort; the cell-flag weights, priority bytes, shake, the 3D unprojected depth with the
fused `vector4::Mul`), `GameClass::IndexSort` (an exchange sort that swaps equal keys) and
`DrawMapAll`'s dispatch. ARM-verified by `tools/draworder_oracle.py` (410 vectors
`draw_order_vectors.json`, `fforacle.field.draw_order/1`, 43 equivalent mutation survivors).
Spec: `formats/maps.md` "Draw order". HIGH.

## OpenGL stream (2026-10-20, 0.27.0)

`ffd/images/graphics3d.py` models what `MtxGraphics3D` hands to OpenGL ES: the CPU matrix stack
(fused `matrix44::Mul`), render state and its caches, `BindTexture` with the env colour modes,
`DrawImageEx` quads and UVs, lines, rectangles, circle fans and ellipses — every GL call with
the bits of its matrices and vertex arrays. ARM-verified by `tools/gl_oracle.py` (540 vectors
`graphics3d_vectors.json`, `fforacle.graphics3d/1`; `retail` draws every retail animation
down to GL with 0 differences). The Effect Player's `render.py` stays a float64 preview of GL's
rasterisation and now fills circles as the original fan. Spec: `formats/effects.md` §4.2. HIGH.

## Map-layer drawing (2026-10-20, 0.28.0)

`ffd/field/map_draw.py` models `FieldClass::DrawMapChips`: the visible rows and columns (through
`UnProject` / `Project`), wrapping, chip runs as 6-vertex quads with half-texel texcoords, one
primitive per sheet slot and the per-frame texture filter (linear in 2D, nearest for flagged
sheets in 3D); `ffd/images/graphics3d.py` gained `MtxPrimitive`, `DrawPrimitive`,
`SetInterpolateFilter` and the projection helpers. ARM-verified by `tools/mapdraw_oracle.py`
(350 vectors `map_draw_vectors.json`, `fforacle.field.map_draw/1`; `retail` draws every tiled layer of all 1 679 retail maps with 0 differences). Spec:
`formats/maps.md` "Drawing a layer". HIGH.

## Chara drawing (2026-10-20, 0.29.0)

`ffd/field/chara_draw.py` models both `FieldClass::DrawChara` routines: the screen point (shared
with the draw order), the wrap-seam retry, the ±screen cull, the hide (0x40) and wading (0x100)
cells, the alpha levels and the 3D depth fade, the shadow, the inverse zoom, the per-frame
texture filter and the wading scissor split; `ffd/images/graphics3d.py` gained
`UnProjectRatio1`, `SetScissor` and `ResetScissor`. ARM-verified by `tools/charadraw_oracle.py`
(420 vectors `chara_draw_vectors.json`, `fforacle.field.chara_draw/1`; `retail` draws every field_anm animation and a chara on every retail map's hidden / wading cells with 0 differences). Spec:
`formats/maps.md` "Drawing a chara". HIGH.

## The Help screen and the menu touch layer (2026-10-21, Unreleased)

Survey item 14 (the screen event op 0x76 opens; FFSeraph's live route stops there) taken through
the FFOracle chain: `ffd/menus/help.py` — the help table `GameClass::LoadHelp` builds from
`system_message.msd` §3 / §14 (trailing empty lines trimmed, a terminator per column) and its
getters, the openers (`SetHelpDialog` both, `SetHelp` both), one frame (`HelpFunc`: the column
list, a column's page, the privacy-policy column 14 through JNI `webTo`, Cancel / Back with the
return mode), leaving (`InitMenuMode(12)`: back to Config with its cursor on Help), the
`MenuFunc` frame and fade, the drawing (`DrawHelpColumn`, `DrawHelpPage`, `DrawMenu`) and the
touch layer every menu screen runs on (`MoveWidget`: hit tests, taps, the scrolling list in
binary32 with inertia, the scroll bar and the clamps; `ResetWidget`'s help case, `AddWidget`,
`GetLayoutDataParam`) — ARM-verified by `tools/help_oracle.py` (9 families byte-exact,
`menu_help_vectors.json`, `fforacle.menus.help/1`, random plus forced corner cases;
mutation-tested; `export-engine` for an engine); spec `formats/help.md`, engine contract
`development/contract_help.md`. Found on the way: the page index is never drawn on Android (op
0x76's page argument has no visible effect); seven of the help routines have no caller. HIGH.

## Backdrop and full-screen effects (2026-10-27, 0.32.0)

Android, down to the OpenGL ES calls: `ffd/field/field_view.py` (the 2D view, `Set3DMode`'s
`Perspective` + `LookAt` camera, `BuildUpVector`, the fog routines), `backdrop.py` (the far
layers and their parallax, `MoveFar*`, the BG layer animation), `screen_draw.py` (fades, wipes,
the screen filter of op 0x96 `SetScreenFilter`, the flash, the encounter state) and
`field_frame.py` (`DrawMapField`, `DrawMapAll`, `DrawEncountEffect`, `SceneDraw`,
`DrawMainProcess`), with the effect controllers and effect objects drawn to GL
(`ffd/effects/obj_draw.py`, `keyframe.draw_ops` → `graphics3d.apply_efc_ops`) — ARM-verified by
`tools/fieldview_oracle.py` (17 families, 1 720 vectors `field_view_vectors.json`,
`fforacle.field.view/1`; 150 / 150 per family; mutation 957 mutants, 871 killed, 81 of the 86 survivors equivalent). Mobile: `ffd/mobile/draw_queue.py`, `display.py`,
`field_layers.py`, `field_charas.py`, `world_map.py`, `field_screen.py`, `palette_fx.py` and
`field_frame.py` model the field screen — the queue, the frame, the far backdrop, tile layers,
charas, the 3D world map, the screen effects, the encounter transition, palette effects, the
view switch and the main loop's mode transitions — JVM-verified as DoJa display lists by
`tools/mobile_screen_oracle.py` (16 parts, 3 974 checks; 1 770 vectors
`mobile_screen_vectors.json`, `fforacle.mobile.screen/1`; mutation 1 713 / 1 590, the survivors classified in `mobile_graphics.md` §9). Specs: `formats/maps.md`
"The field view" … "The field screen (Mobile)", `formats/effects.md` §3.4–§3.5,
`formats/mobile_graphics.md` §9. The text pieces of the frame (timer, map name, sentence, money,
message) are the next section. HIGH.

## Text layout (2026-10-27, 0.33.0)

Android, down to the OpenGL ES calls: `ffd/text/font.py` (`MtxFont`: Java's glyph bitmaps, the
200-glyph LRU cache and its queue, the alpha atlas that reaches GL only in `Sync(true)`,
`DrawString` — nothing drawn until every glyph is uploaded — and `DrawStringR` word wrap; the
UTF-8 helpers), `layout.py` (the `MtxGraphics3D` and `GameClass` string routines) and
`field_text.py` (`SetMessage`; the message, speaker, map name, money, timer and sentence draws)
— ARM-verified by `tools/text_oracle.py` on a synthetic Java font (5 families, 300 / 300 each
and 18 edge cases; 678 vectors `text_vectors.json`, `fforacle.text/1`; mutation 434 / 520, 232 /
253 and 558 / 587). Mobile: `ffd/mobile/text_layout.py` (`class_20`'s string routines, the
game's printf, the window frame) and `field_text.py` (the text pieces of `method_197`,
`method_310`); the draw queue replays texts, multi-line texts and windows — JVM-verified by
`tools/mobile_screen_oracle.py` parts `text`, `fieldtext`, `queue` (18 parts, 5 251 checks, 0
mismatches; families `text` / `fieldtext` in `mobile_screen_vectors.json`; mutation 282 / 296
and 544 / 582). Spec: `formats/text_layout.md`. Not covered: message tags (the sentence setup is 0.37.0;
the movers are the field frame's); menu text (0.34.0) and battle text (0.35.0) build on it.
HIGH.

## Menu text (2026-11-02, 0.34.0)

Android, down to the OpenGL ES calls: `ffd/text/tokens.py` (the tag pipeline), `ffd/menus/mem.py`
(the GameClass image), `draw.py` (`layout.dat`), `screens.py` → … → `screens_save.py` (`DrawMenu`
and every screen: main, status, item, magic, equip, ability, job, config, name input, help, world
map, shop, save / load, title, dialogs) and `widgets.py` (`MenuWidget::Draw`, 12 item classes) —
ARM-verified by `tools/menutext_oracle.py` (9 families; 380 vectors `menu_text_vectors.json`,
`fforacle.menus.text/1`; mutation `widgets` 739 / 869, `tokens` 454 / 526). Mobile: `ffd/mobile/menu_text.py` (`class_5.method_135`,
every screen, and the `class_20` layout engine) — JVM-verified by `tools/mobile_menu_oracle.py`
(3 000 synthetic + 300 retail cases, 0 mismatches; 260 vectors `mobile_menu_vectors.json`,
`fforacle.mobile.menu/1`; mutation 770 / 875 over the layout engine, panels and lists); the decompile drops code here, the bytecode is the
authority. Spec: `formats/menu_text.md`. Not covered: `JobsMenuSlidePad`, `PurchaseScene`,
`PasswordScene`; battle text (0.35.0), the mini-map (0.36.0). HIGH.

## Battle text (2026-11-02, 0.35.0)

Android, down to the OpenGL ES calls: `ffd/battle/text.py` (`BattleText`: the top and bottom
messages, `DrawPlayerParamWindow` and its target-mode form with the status and buff icons,
`DrawEnemyParamWindow` with `CalcEnemyGroup`, `DrawSkillInfoWindow`, `BattleMenuDraw` and the
four menus, `DrawMenuActCursor`, `StatusDispDraw`, `BattleScaduleWinDraw`, `BattleResultDraw`,
`PlayDamageEfc` / `PlayMissEfc`) — ARM-verified by `tools/btltext_oracle.py` (5 families; 195
vectors `battle_text_vectors.json`, `fforacle.battle.text/1`; mutation 1 449 / 1 641). Mobile:
`ffd/mobile/battle_text.py` (`class_16`: the top message, the typewriter, the windows, the party
and enemy windows, the result and the bag) — JVM-verified by `tools/mobile_btltext_oracle.py`
(700 synthetic + 200 retail cases, 0 mismatches; 240 vectors `mobile_btltext_vectors.json`,
`fforacle.mobile.btltext/1`; mutation 565 / 631); the decompile mislinks `method_556`'s arrays,
the bytecode is the authority. Spec: `formats/battle_text.md`. Not covered: Mobile's damage
numbers (`class_12` effects), `method_594`; the mini-map (0.36.0). HIGH.

## Mini-map (2026-11-03, 0.36.0)

Android, down to the OpenGL ES calls: `ffd/field/minimap.py` (`MiniMap`: `MoveMiniMap`, the
distance and range checks, `GetMiniMapFloorPositions` — the view as four rectangles of the
texture across the wrap — and `DrawMiniMap` with its floor, event, player and point parts) —
ARM-verified by `tools/minimap_oracle.py` (5 families; 210 vectors `minimap_vectors.json`,
`fforacle.field.minimap/1`; mutation 410 / 446). Mobile: `ffd/mobile/minimap.py` (the picture
of `method_498`, the view, the draw of `method_197`; `field_frame.draw_frame` draws it) —
JVM-verified by `tools/mobile_screen_oracle.py` part `minimap` (564 cases on the chapter's maps,
0 mismatches; 427 synthetic vectors `mobile_minimap_vectors.json`, `fforacle.mobile.minimap/1`;
mutation 363 / 402). Spec: `formats/maps.md` "Minimap". Neither platform rebuilds the picture
when a script changes cells. HIGH.

## Text boxes (2026-11-03, 0.37.0)

Android: `ffd/field/sentence.py` now holds the setup beside 0.26's `MoveSentence` —
`ScriptSentence` (op 0x01: its bytes into the first free slot, the message wrapped at the slot's
width), `InitSentence` / `InitSentenceInfo`, `ReleaseSentence`, `IsSentenceActive` — ARM-verified
with the `DrawSentence` that follows by `tools/text_oracle.py` family `script` (200 cases + 2
edge cases; 152 vectors `sentence_vectors.json`; mutation 227 / 233). Mobile:
`ffd/mobile/sentence.py` (`method_322`, the boxes' state machine in `method_180`, `method_320`) —
JVM-verified by `tools/mobile_screen_oracle.py` part `sentence` (500 cases, 0 mismatches; 400
synthetic vectors `mobile_sentence_vectors.json`, `fforacle.mobile.sentence/1`; mutation
183 / 191). Spec: `formats/text_layout.md` §5 / §7. HIGH.

## Field HUD (2026-11-09, 0.38.0)

Android: `ffd/menus/touch.py` (the touch panel, `MenuWidget::Update` and the item touches),
`ffd/menus/slide_pad.py` (`JobsMenuSlidePad`: touches, direction, frame, draw) and
`ffd/field/hud.py` (`FieldSceneInit`'s widget, the script buttons, the resets, the touch block of
`MoveMainProcess`, which `ffd/field/frame.py` runs when a frame carries touch input) —
ARM-verified by `tools/hud_oracle.py` (3 families; 303 vectors `hud_vectors.json`,
`fforacle.menus.hud/1`) and `tools/event_oracle.py` family `ftouch` (164 vectors
`field_ftouch_vectors.json`); mutation 267 / 307 / 263 / 300 / 460 / 518. Mobile:
`ffd/mobile/soft_keys.py` (the soft-key labels) — JVM-verified by `tools/mobile_screen_oracle.py`
part `softkeys` (1 300 cases, 0 mismatches; 460 vectors `mobile_softkey_vectors.json`,
`fforacle.mobile.softkeys/1`; mutation 74 / 81). Specs: `formats/menu_text.md` §7,
`formats/maps.md` "The field HUD", `formats/mobile_graphics.md` §9.13. Not covered:
`MoveCharaControl` (the player's steps from the pad). HIGH.

## The FFSmith baker (`android_export/ffsmith_bake.py`)

Bakes the complete engine bundle (FFM4 maps + FTEX sheets/sprites + 14 binary data tables + text + font + ui + audio; since 0.16.1 also `data/btlchr.bin` (FBCH, the party battle animations and sheet rules) and the battle sheets it names — `tests/test_ffsmith_btlchr.py` round-trips it; since 0.17.0 `data/btlefc.bin` + `data/btlact.bin` (FBAC) for the battle presentation — `tests/test_ffsmith_btlefc.py`). Authoritative format spec: `asset_pipeline.md` (this docs tree). 1,655 maps / 141 tilesheets at last full bake. ffmpeg required for audio (skips with warning otherwise). **Module docstring still says FFM1 — stale** (contradictions #1).

## Comparison framework

`comparison/registry.py`: **4 wired** AssetKinds (Items, Character, Monster, Job — with cross-chapter ALL_SOURCES merge and 6-language name splice) + **5 stubs** (Magic, Sprite, Animation, Map, Text). An older local handoff's "8 unwired AssetKinds" count was superseded.

## Cross-reference accuracy

Item/monster/job/character record identity verified cross-platform by byte comparison (Potion name byte-identical, 51/54 body bytes; Goblin 62/64; chara records byte-identical for the core cast). Mobile chapter-scoping (per-chapter §8/§5/chara_set with 0xff sentinels) confirmed.

## Known limitations (current, confirmed against code)

- Android map mc_id at 73% strict; fallback chain engine→by_map→by_group→mc0_0.
- `decode_icp` is a port of Colmines92's logic, not a from-spec decoder; the from-spec engine model is `ffd/images/texture.py` (the "variant-prefix tail" was byte 3: only 0 / 1 occur).
- Automated tests cover only the decoded battle/progression/shop systems (`tests/`); maps, tilesets, sprites, audio and the GUI are still eyeball-verified. (The audit's "no automated tests" was true on 2026-06-10.)
- Only 6/14 chapters available; Mobile coverage is structurally chapter-limited.
- Native MFi `trac` decoding remains open. Batch MIDI export uses MLD Player.
- Item / magic / monster / job bodies are fully mapped (2026-09-21); a few monster bytes and some flag bits remain unnamed (formats/battles.md, battle_resolution.md §3).

## Mobile runtime (2026-10-05, 0.14.0)

`ffd/mobile/` preserves the original Mobile game, verified against the user's own jar by the JVM oracle (`tools/mobile_oracle.py`, `development/jvm_oracle.md`):

- RNG, boot tables, saves;
- progression (SetJobStatus, AddAp);
- 8 battle routines;
- maps, the event opcode table and the field-VM data layer;
- shops, system text and battle scripts.

`ffd/mobile/xplat.py` diffs these models against the Android models. The Data Browser, Script Tools and Battle Sandbox have a Mobile platform switch. Android remains the authority. The Mobile ↔ Android deltas are listed in `formats/mobile_runtime.md`.

