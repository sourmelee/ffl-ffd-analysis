# FFOracle

[![version](https://img.shields.io/badge/version-0.40.1-blue.svg)](CHANGELOG.md)

**FFOracle** is the authoritative reverse-engineering, executable-specification, validation, import/conversion and (eventually) modding layer for **Final Fantasy Legends** (DoCoMo FOMA feature-phone, 2010 — Japan-only mobile release) and its 2013 Android remaster **Final Fantasy Dimensions**. It decodes the original asset and data formats, documents recovered engine behaviour, executes reference models of that behaviour (`ffd/battle`, `ffd/bsc`, `ffd/jobs`, `ffd/shops`, `ffd/menus`, …), runs the original Android ARM64 routines under Unicorn as an oracle and differentially verifies the models against them, exports redistribution-safe conformance vectors, validates the retail corpus, imports / converts / bakes game data, and supplies the specifications that the **FFSmith** and **FFSeraph** engines implement. Which project is authoritative for what: [`docs/architecture/repository_relationships.md`](docs/architecture/repository_relationships.md).

*Formerly the "FFL / FFD Toolkit" (renamed 2026-09-22, after 0.10.0; older CHANGELOG entries keep the old name). The rename is project identity only: the Python package is still `ffd`, the launcher is still `ffd_toolkit.py`, and every import, CLI flag, file format (`.ffdproj`, baked bundles) and path is unchanged.*

The two builds share roughly 80% of their asset format DNA — the Android port re-encoded the mobile data files almost field-for-field, mostly flipping big-endian to little-endian and stuffing the obfuscated payloads inside an XOR-wrapped OBB. This codebase parses both.

FFOracle's asset-toolkit layer is a single Tk GUI plus a parser library, structured so that every viewer tab uses the same parsers a headless script would. Run the GUI, click around, and inspect map chunks, sprite atlases, event scripts, tile palettes, monster stats, etc. — or import `ffd.*` from your own scripts to do batch analysis without launching Tk.

---

## Getting started

**Requirements**: Python 3.7+, [Pillow](https://pillow.readthedocs.io/). Tk and `PIL.ImageTk` are needed for the GUI but optional for headless parser use. The Effect Player (and `ffd.effects.render`) also needs [NumPy](https://numpy.org/).

```bash
pip install pillow
python ffd_toolkit.py
```

The GUI opens to the **Files** view (sidebar: *Project*). Use the *File* menu (or the buttons inside the Files tab) to load:

- One or more **`.sp` scratchpads** — DoCoMo FOMA mobile chapters (Prologue + Chapters 1-10 + Finale Part 1/2 + Postgame, 14 slots total).
- The Android **`.obb`** archive, the **`.apk`**, and/or a `.jar` + `.jam` pair for the mobile build.
- Folders can also be loaded as if they were `.obb`/`.apk`/`.jar` contents (useful for the pre-extracted `proper_obb/` directory).

Once anything is loaded, every other tab pulls from the central `FFData` store; selecting an entry renders it lazily.

**Ports → Character Lab (experimental)** converts Mobile field and battle sheets,
including battle menu companions. Choose a native source palette, optionally transfer
colors from a Mobile or Android donor, and edit each source index's RGB assignment.
Preview, save the recipe, export a replacement folder, or add it to Port Output for
a new OBB / FFSeraph asset folder. New artwork files do not unlock jobs. See the
[Character Lab guide](docs/development/character_lab.md) and the
[Mobile leftover investigation](docs/reverse_engineering/mobile_leftovers_2026-11-21.md).

**Analysis → Tileset Genealogy** runs the cross-chapter inventory, family/palette analysis,
leave-one-chapter-out simulation, fuzzy tile review, map correspondence and independent
map assessment. Use loaded project paths or choose source files, then browse the saved
results and optional review images in the same view. See the [genealogy GUI guide](docs/development/tileset_genealogy_gui.md).

Independent event/entrance evidence can be audited with `tools/tileset_map_identity.py`;
see the [map-identity review guide](docs/development/tileset_genealogy_event_identity.md).
Its generated drafts require a separate written review before map-context assessment.
The [Chapter 5 map 2000 review](docs/development/tileset_genealogy_map2000_review.md)
provides a combined, source-bound map-2000/2001 manifest for the same GUI assessment mode.

---

## Project layout

```
Python/
├── ffd_toolkit.py            # Launcher + back-compat re-export shim
├── ffd_obb_extractor.py      # Back-compat alias for ffd.containers.obb; also the OBB extractor CLI
├── ffd/                      # The package — split by domain
│   ├── binary.py             # BE/LE int readers + Shift-JIS pstr decoder
│   ├── constants.py          # SP_SLOTS, KNOWN_DAT_FILES, CHARA_TABLE, …
│   ├── gui_stub.py           # Lazy Tk/PIL.ImageTk import guard
│   ├── data/                 # Central FFData model (archive holder + listeners)
│   ├── containers/           # .sp, .obb, .apk/.jar, .jam loaders
│   ├── images/               # ic-format image parser/renderer
│   ├── sprites/              # Sprite-container .dat parsers
│   ├── maps/                 # Map chunk parsers + mc_overrides annotation system
│   ├── boot/                 # boot_data.dat section TOC + endian detect
│   ├── tilesets/             # Mobile mpk/cpk indexes + Android tileset lookup
│   ├── monsters/             # Enemy parsers + bem.dat name table
│   ├── items/                # Item parsers (mobile + Android)
│   ├── jobs/                 # Job class parsers (mobile + Android) + progression.py (AP → job level → abilities → commands model)
│   ├── abilities/            # Magic / passive / command ability parsers (Android)
│   ├── characters/           # chara_set.dat parser
│   ├── text/                 # message.dat / .msd parsers; the text layout (ARM-verified): the font, glyph cache and atlas (font.py), the string routines (layout.py), the field's text (field_text.py), fixture replay (vectors.py), the tag pipeline (tokens.py)
│   ├── music/                # snd.dat (MFi/MLD) + res.bin audio-name parsers
│   ├── animation/            # field_anm.dat parser
│   ├── formats/              # form.bin (enemy formations); android_save.py / save_edit.py (save.bin record, suspend record, slot summaries — ARM-verified)
│   ├── field/                # the field runtime (ARM-verified): event VM data / ops (vm_vars, *_ops), the event scheduler (scheduler.py), references (event_refs.py), map load / reload (map_load.py, map_header.py), selection and hit triggers (select.py, hits.py), pause modes (modes.py), whole frames (frame.py), engine-called commons, fade / shake / tweens / choice (screen.py), message box (message.py), sentences (sentence.py: MoveSentence, and since 0.37.0 the setup ScriptSentence, the inits and releases), the battle hand-over (handover.py), hazards; what the field draws down to OpenGL ES — the view and fog (field_view.py), the far backdrop and BG layer animation (backdrop.py), fades / wipes / screen filter / flash (screen_draw.py), the whole frame (field_frame.py); the mini-map (0.36.0: minimap.py — the view, the wrap, the image, the marks; fixture replay minimap_vectors.py); the HUD (0.38.0: hud.py — the pad and buttons FieldSceneInit builds, the script buttons, the touch block of MoveMainProcess)
│   ├── bsc/                  # bsc.dat battle-script VM: container, opcodes, disassembler, reference VM
│   ├── battle/               # battle models: resolution, targeting, actor setup, command menu, scheduler, KO lifecycle, action layer + reactions, escape; menu.py — the battle menu and the target cursor (ARM-verified); the battle text (0.35.0: text.py — the top and bottom messages, the party / enemy / skill / victory / result windows, the menus, the status counters, the damage digits; fixture replay text_vectors.py)
│   ├── shops/                # op 0x4f shops, money, bag, buy/sell rules (ARM-verified models)
│   ├── menus/                # menu gameplay rules: equipment (IsEquip, Equip / UnEquip, Remove all, the equipment list, Optimal, the preview, the Equip screen, the battle Equip list) field item / magic use (the Item and Magic screens, UseMagic, the Memory screen) the Ability, Job and Formation screens (the ability cells, SetJobStatus / ChangeJob, the job change and cap raise) and the Help screen with the menu touch layer (help.py: LoadHelp, HelpFunc, MoveWidget, the drawing); ARM-verified; the menu text (0.34.0: the GameClass image mem.py, the layout.dat engine draw.py, every screen screens*.py, the touch widgets widgets.py, fixture replay text_vectors.py); touch input (0.38.0: touch.py — MenuWidget::Update and the item touches, slide_pad.py — the field's touch pad; fixture replay hud_vectors.py)
│   ├── ui/                   # the original UI's data: layout.dat (the menus' element table)
│   ├── effects/              # image effects: field lifecycle (0x25 / wait 15 / 0x26) + per-tick layer evaluation and draw (ARM-verified); anime.py (MtxAnmData), render.py (software MtxGraphics3D), archive.py (btlefc_sp / btlanm_sp read + write), tab.py (Effect Player)
│   ├── services/             # headless services behind the GUI views (assets.py: file sources + image decoding; effects.py: effect player; tables.py: data browser tables, byte maps, engine structs, AP calc; scripts.py: bsc stepper + event links / usage index; battle.py: vector library + step-by-step sessions + probe; encounter.py: retail encounter builder)
│   ├── browser/              # Data Browser view
│   ├── sandbox/              # Battle Sandbox view
│   ├── scripts_view/         # Script Tools view
│   ├── events/               # Event-script opcodes + per-platform extractors
│   ├── mobile/               # FFL Mobile preservation models, verified against the user's jar (JVM oracle)
│   ├── ports/                # Mobile assets -> Android OBB / FFSeraph folder / FFSmith bundle (port sets, converters, writers, Ports views)
│   ├── cross_ref/            # Cross-reference tab (enemy ↔ sprite ↔ formation)
│   ├── files_io/             # Files + Extract tabs
│   ├── tools_view/           # Tools views (Tool Runner, FFSmith Bake, OBB Pack / Extract) + the analyzer views; tool catalog, argparse introspection, runner
│   └── gui_core/             # FFDApp window, TabBase, shared widgets
├── tools/
│   ├── boot_data_analyze.py
│   ├── seed_mc_overrides_from_engine.py
│   ├── regenerate_cpk_to_mc.py
│   ├── arm_harness.py        # reusable Unicorn ARM64 harness for running original routines (optional deps)
│   ├── battle_oracle.py      # runs the original ARM64 battle-resolution routines + loader probes (optional deps)
│   ├── action_oracle.py      # runs WHOLE actions / escapes through the original BattleScadule, frame by frame (optional deps)
│   ├── ai_gen.py             # random battle scripts over the whole BSC op set (action_oracle --kind ai)
│   ├── battle_census.py      # what retail actually uses of the reaction / escape engine (needs your boot_data + bsc.dat)
│   ├── effect_oracle.py      # runs the original field-effect lifecycle and layer evaluation / draw, frame by frame (optional deps)
│   ├── bsc_disasm.py         # battle-script disassembler / corpus validator
│   ├── command_oracle.py     # runs the original command-menu / Memorandom / Memory routines (optional deps)
│   ├── mutation_check.py     # mutation-tests the battle models against an ARM-generated vector corpus
│   ├── bsc_oracle.py         # runs the original ARM64 BattleScriptExec (optional deps)
│   ├── job_progression.py    # job learn tables / ability sources / --validate
│   ├── shop_oracle.py        # runs the original money / bag / shop routines (optional deps)
│   ├── menu_oracle.py        # runs the original equipment routines and the Equip screen (optional deps); export-engine projects the vectors for an engine
│   ├── use_oracle.py         # runs the original field item / magic use routines and the Item / Magic screens (optional deps); export-engine for an engine
│   ├── ability_oracle.py     # runs the original ability-cell / job routines and the Ability / Job / Formation screens (optional deps); export-engine for an engine
│   ├── btlmenu_oracle.py     # runs the original battle menu, spell / item lists, target cursor and menu queue (optional deps); export-engine for an engine
│   ├── help_oracle.py        # runs the original Help screen, MoveWidget / ResetWidget and their drawing, MenuFunc frame by frame (optional deps); export-engine for an engine
│   ├── field_oracle.py       # runs the original event-VM ops / references / hazards through MoveScript (optional deps)
│   ├── event_oracle.py       # runs WHOLE field frames: scheduler, references, map load, pause modes, producers; `retail` / `retail --whole` on your own maps (optional deps)
│   ├── handover_oracle.py    # runs the original op 0x50 / ModeBattlePause battle hand-over (optional deps)
│   ├── save_oracle.py        # runs the original save / suspend writers and readers (optional deps)
│   ├── job_oracle.py         # runs the original ARM64 AddAp/SetJobStatus/ability routines (optional deps)
│   ├── mobile_oracle.py      # runs the user's Mobile jar under the JVM oracle (tools/jvm_oracle/)
│   ├── mobile_screen_oracle.py  # the Mobile field screen under the JVM oracle, compared as DoJa display lists; --export
│   ├── fieldview_oracle.py   # runs the original field view, backdrop, screen effects and frame down to the gl* calls (optional deps)
│   ├── hud_oracle.py         # runs the original touch dispatch, the slide pad (down to the gl* calls) and the field HUD on synthetic widgets and touch states (optional deps)
│   ├── text_oracle.py        # runs the original font, string routines and field text (and the sentence setup, 0.37.0) down to the gl* and JNI calls, a synthetic Java font (optional deps)
│   └── ports.py              # port Mobile assets: list / template / preview / build (Android OBB, FFSeraph, FFSmith)
├── tests/                    # unittest suite (skips tiers whose local inputs are absent)
└── data/                     # Sidecar JSONs (cpk_to_mc, mc_overrides,
                              # cpk_to_mc_overrides). Tracked in git.
```

The legacy mega-module pattern is preserved: `from ffd_toolkit import parse_ic` (and every other name the old `ffd_toolkit.py` exported) still works, courtesy of explicit re-exports in `ffd_toolkit.py`.

---

## GUI views

The window is a **grouped sidebar** — *Project* (Files, Extract, Save Editor), *Ports* (Port Builder, Effect Ports, Weapon Ports, UI Ports, Party Ports, Port Output, Sprite Converter, Android Export), *World* (Maps, Map Annotations, Script Tools, Event Scripts, Tilesets, Backgrounds), *Graphics* (Characters, Animation, Battle Effects, Effect Player), *Game data* (Data Browser, Items, Abilities, Jobs, Monsters), *Battle* (Battle Sandbox), *Text & audio* (Text, Music), *Analysis* (Cross-Ref, Comparison, Boot Data TOC, Job Learn Tables, BSC Checks, Battle Census), *Tools* (Tool Runner, FFSmith Bake, OBB Pack / Extract). Each view is a `TabBase` subclass with a `LABEL`, built the first time it is opened (`FFDApp.show_view`). The overhaul plan (data browsers, script tools, battle sandbox) is in `docs/development/gui_overhaul.md`. (Two views not detailed below: **Android Export** — batch Mobile→Android asset export + ICP re-encode, see `ffd/android_export/`; **Comparison** — side-by-side Mobile/Android record diffing, see `ffd/comparison/` and `--compare`.)

**Tools (Tool Runner, FFSmith Bake, OBB Pack / Extract).** Every command-line tool of FFOracle, run from the window (`ffd/tools_view/`).

- *Tool Runner.* The tools grouped as *Bake & packaging*, *Analyzers*, *Oracles (ARM)*, *Oracle (Mobile JVM)* and *Verification*; any other `tools/*.py` with a `__main__` block appears under *Other tools*. A tool's options are read from the tool itself (its `argparse` parser, in a child process, with Unicorn / pyelftools stood in when missing), so the form — subcommand, fields, defaults, help — follows the tool without changes here. The command line is shown as you type (Copy), Run starts it in the background on the workbench's Python and streams its output, Stop ends it, and the last values are remembered per tool. Each tool lists what it needs: Python packages (Unicorn, pyelftools, NumPy) get an *Install …* button (`python -m pip install …`, after confirmation); your own files and programs (`libjniproxy.so`, the proper OBB folder, `main.obb`, the Mobile jar, a JDK) are set once under *Your files* (saved in `.ffd_toolkit_config.json`, never committed; empty fields fall back to `FFD_LIBJNIPROXY` / `FFD_PROPER_OBB` / `FFD_JAVA` and the usual `../Android` / `../Mobile` places). Runs get `FFD_LIBJNIPROXY`, `FFD_PROPER_OBB`, `FFD_BOOT`, `FFD_BSC`, `FFD_FORM`, `FFD_MSD` and `FFD_JAVA` from those paths. Analyzer fields are pre-filled from the proper OBB folder; an oracle's optional data inputs (`--boot`, `--efc`, …) are not, since they switch it from synthetic to retail runs.
- *FFSmith Bake.* `--bake-ffsmith` from the proper OBB folder or `main.obb`, with the bundle's `manifest.json` summarised afterwards.
- *OBB Pack / Extract.* Extract `main.obb` (raw or proper; *Use as the proper OBB folder* sets it for every view) and pack a folder into an `.obb`, read back and compared file by file.

**Analysis views for the command-line analyzers.** *Boot Data TOC*: the section table of a `boot_data.dat` (a file, the loaded OBB or a loaded scratchpad; endian detected) with the verified labels of `ffd.boot.sections`, a hex view per section and a CSV export. *Job Learn Tables* (`tools/job_progression.py`): the jobs, each one's 20-level learn table with AP and running totals, who teaches each ability, the 15 structural checks and the `--json` export. *BSC Checks* (`tools/bsc_disasm.py`): the corpus checks and the per-opcode census with owners. *Battle Census* (`tools/battle_census.py`) with a section picker. The tables use the tools' own functions; an empty path falls back to the loaded OBB.

**Ports (Port Builder, Effect Ports, Weapon Ports, UI Ports, Party Ports, Port Output).** Bring Mobile assets into the Android game, FFSeraph or FFSmith, choosing which ones and how (`ffd/ports/`, `docs/development/ports.md`).

- *Port Builder.* Browse the Mobile assets per kind (monsters, battle backgrounds, characters, tilesets, any picture) and per source: the chapter scratchpads, plus "Android leftovers", the Mobile packs inside the OBB with all 20 battle backgrounds. Set the target (replace an Android id, or add one; added monsters can be wired to chosen monster records) and the conversion: whole-number scale, canvas, alignment / offset, fill, container (ICP / INP / PNG), GL filter and logical size. Three previews show the Mobile source, exactly what will be written, and the Android original with its header. Collect items into a port set (JSON).
- *Effect Ports.* Battle effects with the Mobile look and Android's timing. Browse the Mobile effects of a source next to the Android record each one replaces (the same id, or the id Android split off for a palette, paired through the spells). Play Mobile, converted and the Android original side by side at 15 fps with a frame scrubber. Choose the palette and what the Android record keeps (event layers, character movement, weapon swings, variant colours). Add one effect, a whole bank or every shared id to the port set.
- *Weapon Ports.* Every weapon at once: the Mobile weapon pictures (all palettes; the pictures Android drew for its own items take what the same item shows on Mobile), the Mobile swing animations and, optionally, every effect that swings a weapon. See every picture under its Android original, and play any swing (Mobile / converted / Android) with the character holding a chosen item.
- *UI Ports.* The Mobile battle UI from the jar's own bitmaps: damage / heal digits, the hand and act cursor, status icons, the status overlays (rebuilt from Mobile's animations), window and gauge frames — painted into Android's UI sheets, Android's layout kept. Compare both sheets, play each overlay Mobile vs converted, and see a window drawn both ways.
- *Party Ports.* The party's job sheets with Mobile's battle poses: every Android job file (one per party member) paired with the Mobile sheet that draws the same member in that job, converted through a spec derived from both platforms' battle animations, with the menu sheets. Compare every animation key Mobile | converted | Android, and add one sheet, a job or every job.
- *Port Output.* Check the set, then write a repacked `main.obb` (verified by reading it back), an FFSeraph data folder, and/or an FFSmith bundle.
- Pixel art is only ever scaled by whole numbers.

**Platform switch (Data Browser, Script Tools, Battle Sandbox).** A *platform* box (Android | Mobile) plus a chapter scratchpad picker shows the original Mobile game instead (`ffd/services/mobile.py`; scratchpads from `<project>/Mobile/Scratchpads` or `$FFL_MOBILE_SP`). Android remains the authority; Mobile is preserved alongside.

- Data Browser: Mobile tables, read by the jar-verified readers and decoded by the same Android field decoders (the bodies share the layout), Japanese boot names, Mobile shops and AP calculator.
- Script Tools: Mobile maps and NPC commands under the Mobile opcode table, plus Mobile battle-script listings. There is no stepper: its VM is Android's.
- Battle Sandbox: a *Mobile ↔ Android* page runs the model differential and lists the platform deltas.

**Data Browser** — every decoded Android table (items, magic, passive abilities, commands, jobs, monsters, fusions, op-0x4f shops) in one view with English names, chosen columns, a filter language (`level>60 element=4 name~dragon`), sorting and JSON / CSV export. The inspector shows each decoded field with the body bytes it reads (probed from the decoder), the in-memory **engine struct** from the ARM-probed loaders (`ffd.battle.actor` `from_body`; unnamed struct bytes in red), a hex view flagging bytes no toolkit field reads, outgoing / incoming cross-references with back navigation, and an AP calculator (`progression.add_ap`).

**Script Tools** — *Battle scripts*: `bsc.dat` banks 0 (monster AI) / 1 (spell and command scripts), named disassembly, and a stepper on the reference VM `ffd.bsc.vm` (one *Exec* = one `BattleScriptExec`, executed lines highlighted, editable flags / values / status / hit-by / learned / actors, seeded or forced RNG, frame stack and effect log). *Field events*: every Android map's event pack with per-packet links (items, magic, abilities, shops, formations, 0x25 effects → Effect Player) and a corpus-wide *Find usage* index.

**Battle Sandbox** — the 1 000 battle conformance vectors (150 whole actions frame by frame, 850 routine calls) replayed on `ffd.battle` step by step: actor table with per-step byte changes, every BTLACT field with previous value / confidence / evidence and spelled-out status bits, changed bytes the catalog does not name, the step's call trace and RNG draws, the verdict against the original's recorded outputs, and a hit / damage probe between any two actors. Its *Retail encounter* page runs any `form.bin` formation against a party built from boot data (job, level, hand items) frame by frame on the models to victory or defeat, through the end phase, the item window and `EndBattle` to the return boundary (rewards, level-ups, job levels, drops into the bag, HP/MP writeback — all on verified models), with automatic, manual or Auto-battle party commands and monster AI either the real battle script (default; the whole op set runs on the ARM-verified executor `ffd.battle.bsc_exec` — all 1 887 formations run through) or a plain auto-attack stand-in.

**Effect Player** — plays any `btlefc_sp.dat` effect through the executable models: `keyframe.set_view_param` per frame → the exact `keyframe.draw_ops` stream → a software rasteriser of `MtxGraphics3D` (`ffd/effects/render.py`: flip matrices, `DrawImageEx` orientations/anchors, blend modes, alpha test; nearest-neighbour, integer zoom). Record browser with filter, step / play / scrub, draggable base / target objects, per-layer hide / solo, and inspectors for the layers, the decoded KeyFrameParam (+ raw bytes), the draw stream and the btlanm animation. Reads `btlefc_sp.dat`, `btlanm_sp.dat` and `efcimg*.dat` from the loaded `.obb` or a raw folder (*Raw folder…*, default `../Android/raw_obb` or `$FFD_RAW_OBB`); the exact sine table comes from your `libjniproxy.so` (`$FFD_LIBJNIPROXY`), else an approximation is used and flagged. Nested (kind-4) layers are not drawn yet.

**Files** — load `.sp` scratchpads into chapter slots and pick the Android container (`.obb` / `.apk` / `.jar` / `.jam`). Empty slots are flagged across every other viewer.

**Extract** — bulk export. Each row in `EXTRACT_OPTIONS` is a checkbox: sprite sheets per chapter (mobile chpk and Android cpk/mpk), map renders, raw `.dat`s, text dumps (items / magic / jobs / monsters in CSV/TSV), formation tables, collision data, etc. The Android boot-data-derived text dumps (items §5, magic §2, passive §3, command §4, jobs §6, bestiary §9) are TSV.

**Maps** — three separate tabs: **Android**, **Mobile**, and **Android with Mobile tilesets**. Switch between the two Android presentations of the same map; Mobile follows a reviewed or explicitly chosen counterpart. Each tab keeps its own zoom, pan and layers. Search by map ID, chapter, name or dimensions. **Match Mobile ↔ Android…** shows event/layout candidates without choosing an unverified answer; **Browse all maps** allows manual pairing. Check **Remember this pair** to retain a source-bound navigation choice in `data/map_view_pairs.json` (created only when requested). These choices are distinct from genealogy confirmations. Turn **Link map selection** off for independent browsing. Rendering remains lazy and shared with ExtractTab; Android diagnostics/tileset overrides are in an optional panel. See the [linked Maps guide](docs/development/linked_maps.md).

Tileset auto-matching now retains the selected Mobile palette and honors manual overrides in both directions. Maps, extracted maps and mass tileset export use the same source-selection service; Port Builder keeps the matched Android variant, and Sprite Converter links native palettes to variants. Missing cells remain transparent unless Android filling is enabled by the selected conversion/build policy. Statistical and numeric fallbacks are still candidates, not verified artwork identities. Existing saved builds retain their chapter-sharing rule. See [tileset matching and rendering](docs/development/tileset_matching.md).

In **Port Builder → Tileset recipes**, choose a reviewed Mobile reconstruction to preview and add to a port set. Approved recipes also apply in the mixed Maps view and batch tileset export when the loaded assets match. See [bundled tileset recipes](docs/development/tileset_recipes.md).

Saved builds are eligible only for their recorded Android destination and a compatible palette size. This prevents a Chapter 4 cpk9 → mc79 recipe from corrupting Prologue cpk9 → mc9. Old editor-generated destination notes are recognized; new saves record the destination explicitly.

Click a map cell, or open **Tile inspector…**, to compare its Android original, Mobile contributor and rendered replacement. Choose a layer to see source chapter/CPK/palette/cell coordinates and the reason for the match, including remaps, forced Android pixels, backfill and unverified fallbacks. Checkerboards show transparency; a shared highlight follows exact Android coordinates and reviewed Mobile layer alignments. Remembering a map pair alone does not establish cell alignment. The inspector follows actual rendering operations and does not edit mappings. See the [tile inspector guide](docs/development/tile_inspector.md).

**Coverage review** — gap candidates are highlighted by default in the mixed Maps tab and the Sprite Converter's converted tileset preview. **Review used tiles…** visits map occurrences; **Review tileset cells…** also covers unused cells. Transparent-on-both cells are excluded; animation candidates, warnings, unverified bindings and Android fill remain distinguishable. Overlays do not alter exports. **Sharing / palette settings…** selects source-only, selected-source or legacy sharing for each saved recipe, plus optional nearest-Android palette blending at 0–100% strength. New edits default to source-only; untouched recipes keep legacy inheritance. Palette blending preserves alpha and Android fill and leaves authored palette colors intact. Apply to preview, then **Save tileset build** to persist. See the [tileset review guide](docs/development/tileset_review.md).


**Seam checker…** in Maps finds equal-sized full-map/layer repetition candidates and compares native Mobile, native Android and current-port tile edges. Explicitly choose a pair to inspect extra edge contrast, trace Mobile chapter/CPK/palette/cell origins to Android destinations, visit map occurrences, and export unreviewed reconstruction suggestions. Existing sharp native boundaries are used as baselines; animation and conflicting source witnesses remain distinguishable. The checker changes no mappings or recipes. See the [seam checker guide](docs/development/seam_checker.md). **Combine exported reviews…** compares donor evidence across maps, avoids counting repeated dumps as distinct layouts, and preserves conflicts and authored cell edits. It validates map, graphics and current-port snapshots before combining or exporting. See the [cross-map reconstruction review](docs/development/seam_reconstruction.md). **Interior differences only** exposes alpha and palette-tolerant color-pattern differences that smooth tile edges can miss. Map pairs also label independent event-pattern agreement/differences. See the [method and broader-validation review](docs/development/reconstruction_method.md).

**Map Annotations** — walks every Android map and lets you manually assign its primary `mc_id` + variant. Persisted to `Python/data/mc_overrides.json` (ships with the toolkit so annotations track in git). The tree is keyed by `(chunk[18], chunk[5])` buckets so similar maps cluster together. See **The `mc_overrides` annotation workflow** below.

**Event Scripts** — disassembles per-map event scripts on both platforms using the opcode table in `ffd/events/opcodes.py`. Each opcode has a mnemonic, an operand-format string, and a description; platform-specific opcodes are tagged `[Mobile]` or `[Android]` in the description.

**Text** — viewer for `message.dat` (Mobile, multi-section length-prefixed Shift-JIS) and `.msd` (Android UTF-8). Sections are labelled: Common UI, Common Shared, Ch1-7 Light/Dark, Cutscenes, Challenge Dungeon, etc.

**Characters** — renders `chara_set.dat`: each playable character's sprite indices (chpk entry + palette), equipment list, and the `CHARA_TABLE` mapping to canonical names.

**Animation** — sprite animation playback.
- *Android*: `field_anm.dat` has 63 generic field animations (idle, walk N/S/E/W, sit, talk, …). Every frame stores `tex_id=0` because the engine binds whichever `fldchr*_*.png` sheet the active character needs at runtime, then plays the universal animation against it. So the tab has **two** pickers: sheet first, then animation.
- *Mobile*: `chpk.dat` is an ic-container of character atlases. The engine hardcodes cell layout (typically 16×16, with rows per facing × walk frames per row). Tab slices using a user-adjustable cell size and plays the chosen sequence (full sheet / single row / ping-pong / etc.).
- *Object override (Android)*: mark a sprite as an **object** (door / chest / crystal) so FFSmith draws its real frame rect at a tile-relative anchor instead of the 48×48 character grid. The panel exposes `isObject` + frame `x/y/w/h` + anchor `px/py` with a live tile-aligned preview (`dst = tile/2+px, tile+py`), and Save/Remove write the `sprite_grid.json` the FFSmith baker merges (`--bake-ffsmith`). Use *Seed from field_anm* for the decoded default or *Use selected frame* to grab the frame shown in the player above.

**Tilesets** — browser for the mobile `mpk*.dat`/`cpk*.dat` pack contents and the Android tileset lookup table.

**Sprite Converter** — interactive Mobile → Android sprite/tileset converter with two source types selected via the top-bar *Source type* dropdown:
- *Characters*: maps Mobile `chpk` cells onto Android `fldchr` sheets via a JSON spec (`frame_map` + `extra_frames`). Right-side inspector exposes per-frame `h_align`, `v_align`, `scale`, `x_offset`, `y_offset`, `flip_h`.
- *Tilesets*: 2× nearest-neighbor upscale of Mobile `cpk` tile sheets into Android `mc{id}_{variant}.png` layout. Action bar exposes a *Mobile palette* dropdown (populated from `count_cpk_palettes`), the Android variant index, *Fill missing tiles from Android* checkbox, and a *Variant strategy* dropdown (`verbatim` / `swap`). Click a Mobile cell then an Android cell (or drag) to write a `cell_map` remap; right-click an Android cell for a source-override menu (Use Mobile / Use Android original / Clear remap). The **Save override** button persists the current (cpk, palette) → (mc_id, variant) pick to `cpk_to_mc_overrides.json`. For Android variants the Mobile build never shipped a palette for (an `mc` with more colour variants than the `cpk` has palettes, or the RGBA-only `mc34`/`mc60` sheets that break `swap`), the **Build custom palette...** button opens an editor where you hand-craft a Mobile palette by sampling colours straight off the Android pane (or picking arbitrary RGB). Saved palettes live in `data/custom_palettes.json` and extend the Mobile-palette dropdown as additional indices, so the regular 2× nearest-neighbour + fill-from-Android conversion can author the missing variant from Mobile pixels. A **Link auto-match** checkbox (default on) controls whether picking a cpk auto-selects its mc (and vice-versa); untick it to choose cpk and mc independently. Inside the custom-palette editor, **Pick: Mobile→Android** lets you click a Mobile-pane colour to select the index to replace, then click the Android pane for its replacement. **Save tileset build** records the current palette + cell remaps + force-Android cells as a *build* bound to `(cpk, variant)` (stored under a `builds` key in `data/custom_palettes.json`); untouched builds retain chapter-agnostic inheritance (highest-numbered eligible chapter wins), while newly saved builds use the source-sharing policy selected in **Sharing / palette settings…**, and are honoured by the Maps "Android, mobile tilesets" view and by both the *Extract maps (mobile tilesets)* and *Mass convert tilesets* export paths.

The four panes (Mobile | Android | Preview | Inspector) sit inside a `ttk.PanedWindow` with draggable sashes. Auto-match between the Mobile and Android pickers uses `cpk_to_mc_overrides.json` first, then `cpk_to_mc.json`, falling back to closest-numeric-ID.

**Backgrounds** — `bg.dat` viewer (mobile sprite-container subset).

**Battle Effects** — animated battle-effect sprite viewer.

**Monsters** — bestiary. Mobile uses big-endian boot_data section 8 (the old §12 claim was wrong — §12 is the tileset preload pack table; see `ffd/monsters/parser.py`); Android uses LE section 9 via the shared name+desc+body record layout. Android records show the full **drop / steal / battle-model** breakdown decoded from `GameClass::LoadMonsterData` — drop rate out of 255, common/rare item ids and weights, steal rate + item + gil, and the `mon{id}_{variant}.png` model.

**Music** — `snd.dat` and `res.bin`. `snd.dat` is an uncompressed 3-bank container of raw MFi (`melo…`) melodies exported as `.mld` (banks 0/1 = BGM, bank 2 = SFX); the Music tab pulls them from every loaded Mobile chapter and the Android `.obb` (single save or **Export all**). The audio-name list comes from `res.bin`. MFi v5 → `.mid` conversion is deferred.

**Abilities** — magic / passive / command, all from the Android boot_data section TOC (sections 2 / 3 / 4 in the namedesc TOC).

**Items** — item list. Mobile §4 (BE), Android §5 (LE).

**Jobs** — class records. Mobile §20 (BE), Android §6 (LE).

**Cross-Ref** — filterable browser tying enemy or character records to their sprite, stats, and the formations they appear in. Useful for spotting unused sprites or formation gaps.

---

## The `ffd/` package, module by module

### `binary.py`
Endian-aware integer readers (`be_u8`, `be_s8`, `be_u16`, `be_u32`, `le_u16`, `le_u32`), `read_pstr_sjis` for length-prefixed Shift-JIS strings, `safe_decode_ascii` for displaying ambiguous text.

### `constants.py`
- `SP_BASE = 64`, `DIR_POS = 16804` — header offsets inside `.sp` files.
- `SP_SLOTS` — the 14 canonical scratchpad labels (Prologue → Postgame).
- `KNOWN_DAT_FILES` — every `.dat`/`.bin` filename that may appear inside a scratchpad.
- `CPK_NAMES`, `MPK_NAMES` — `cpk0..9.dat` / `mpk0..9.dat`.
- `CHARA_TABLE` — `(chara_set_index, japanese_name, romaji_name, chpk_entry, palette_index)` for every playable character.
- `ELEMENTS`, `STATUSES`, `TIMED_STATUSES` — element / status-word / timed-status bit labels (corrected 2026-09-21 from retail data + the battle code: bit 3 of the element byte is Dark and bit 5 Wind; the status word is Poison, Venom, Blind, Silence, Mini, Toad, Stone, KO, …).

### `gui_stub.py`
Imports `tkinter` and `PIL.ImageTk` defensively, exposing `HAS_GUI` / `HAS_TK` / `HAS_IMAGETK` booleans and re-exporting Tk modules. Means `import ffd` works on a headless box; only `FFDApp().mainloop()` actually requires Tk.

### `data/ffdata.py`
The central `FFData` model. Holds raw bytes from every loaded source (`.sp` slots, `.obb`, `.apk`, `.jar`, `.jam`), exposes lookup helpers used by every viewer tab, owns the sidecar JSON caches, and notifies registered change-listeners so tabs refresh automatically on load/clear. Sidecar paths (`mc_overrides_path()`, `cpk_to_mc_path()`, `cpk_to_mc_overrides_path()`) all resolve to fixed locations in `Python/data/` — see `_data_dir()`. The folder is auto-created so first-time saves on a fresh checkout succeed.

### `containers/`
- **`sp.py`** — `parse_sp(path)` decodes a DoCoMo `.sp` scratchpad: skip the 64-byte header, read the directory at `DIR_POS = 0x41A4` (length-prefixed, optionally zipped), and yield each contained `.dat`. Returns `OrderedDict[filename, bytes]`.
- **`archive.py`** — `load_zip_container(path)` handles `.apk`/`.jar`/`.obb`; `load_folder_as_archive(path, kind)` mimics archive load semantics over a real folder.
- **`jam.py`** — `load_jam_manifest(path)` parses the DoCoMo `.jam` manifest sitting next to the mobile `.jar`.
- **`obb.py`** — Android `.obb` decoder. The file is **not** a real ZIP — it's a XOR-obfuscated custom container. The decoder:
  - Detects payload types by magic: `\x89PNG` → `.png`, `OggS` → `.ogg`, `INP\x??` → strip 4 bytes → `.png`, `mtxs\x00\x00\x00\x00…` → strip 16 bytes → `.ogg`.
  - `ICP\x??` is a custom Square Enix tile/pixel container; `decode_icp` ports Colmines92's ICP2PNG logic to emit a palettised PNG (PLTE + tRNS + IDAT). Falls back to `.dat` if Pillow is missing.
  - Message files (`bem`, `dbgmes`, `msg0..15`, `sysmes`, `system_message`) are renamed `.msd` (bytes unchanged).
  - Output is intended to match Colmines92's `FFDimensionsTool` `proper_obb/` byte-for-byte.

### `images/ic.py`
The `ic` image format used everywhere on mobile (and embedded in many Android files too):
```
"ic" magic (2B)
width  (BE u16)
height (BE u16)
nc     (u8 — palette colour count)
palette: nc × BGR triplets
flag   (u8) — 0xFF = sequential / no tile table
[tile_table]   1 or 2 bytes per cell (depending on image size)
tile_data      8×8 tiles, 4bpp if nc ≤ 16 else 8bpp
```
`parse_ic(data, offset=0)` returns an `ICImage` (which holds the source buffer + offsets so tile data isn't eagerly decoded). `render_ic(ic, palette_index=0)` returns a Pillow `Image`. `find_ic_offsets(blob)` scans for embedded `ic` magic across an arbitrary buffer.

### `sprites/container.py`
`parse_sprite_container(data)` walks the front-of-file offset table and yields `(entry_index, variant_index, ICImage_or_None, raw_subset)` for sprite-containers like `chpk` / `ene` / `bg` / `feimg` / `img_etc` / `cpk`. `iter_dat_entries` is a thin iterator wrapper. `parse_bip(data)` reads the bip-format icon container. `extract_hidden_gifs(data)` rescues stashed GIF89a payloads.

### `maps/`
- **`mobile.py`** — `parse_mobile_map_chunk(chunk)` decodes a single mobile map: tileset cpk entry IDs at byte 5/6, palette indices at 7/8, w×h at 9/10, BE u32 layer flags at 30..34, Shift-JIS map name, then tile data (3 bytes/tile if both layers active, 2 bytes/tile single-layer). `parse_mobile_mpk(...)`, `scan_mobile_mpk_chunks(...)`, `parse_mpkh_index(...)` walk multi-chunk packs.
- **`android.py`** — Port of `FieldClass::LoadMapInfo` from `libjniproxy.so`. Uses a streaming `_RomReader` (mirrors `SetRomRead + RomReadByte/UByte/ShortBig/IntBig`) because `mc_id` isn't at a fixed offset — it appears after a variable-length per-layer descriptor + tile/attribute payload. **73% strict (mc_id + variant) match against 168 manually annotated maps** as of 2026-05-13. Of the remaining 27%, ~15 cases are "engine says slot 0 = -1" (no tileset) and the rest are low-confidence override defaults the engine disagrees with.
- **`mc_overrides.py`** — Per-byte tile words in Android maps have a high byte that is only ever 0x00 or 0x01. The original `(hb<<1)|variant` interpretation made `mc_type` always 0, which forced every tile to render against `mc0_0.png` (wrong for most maps). Real encoding: **`high_byte == variant`** (0 or 1) and the *primary tileset* (mc_id) is implicit at the map level. Annotation lookup is two-tiered: explicit `by_map["g{group}p{pack}m{map_id}"]` overrides, then `by_group["0xXX_Y"]` defaults for the `(chunk[18], chunk[5])` bucket. See `seed_mc_overrides_from_engine.py` for the auto-fill flow.

### `boot/sections.py`
The `boot_data.dat` section TOC walker. Mobile is big-endian, Android re-encoded as little-endian; `detect_boot_endian(boot)` picks. `parse_boot_toc(boot, endian)` returns `[(start, end), …]`. `boot_section_be` / `boot_section_le` return the slice for a section starting at a given byte-offset pointer.

Section labels for both platforms:
- `MOBILE_BOOT_SECTION_LABELS` — derived from `class_20.java`.
- `ANDROID_BOOT_SECTION_LABELS` — discovered through 2026-05-13 decoding pass.
- `ANDROID_BOOT_LOADERS` — the loader function dispatch table.

`_parse_android_namedesc_section(boot, toc_off, body_size)` is the shared decoder for items, magic, passive abilities, command abilities, jobs, monsters — every one of those is the same `name + desc + fixed-size body` layout, only `toc_off` and `body_size` differ.

### `tilesets/parser.py`
`parse_mpk_index_mobile` / `parse_cpk_index_mobile` walk the variable-width pack indexes embedded in mobile `boot_data.dat`. `parse_android_tileset_lookup` reads the selector→mc_id map from the Android boot data. `flat_pack_index` flattens nested pack tables. `load_mobile_tileset` and `MobileTilesetResolver` provide a high-level "give me the right tile sheet for cpk entry X" API.

### `monsters/parser.py`
`parse_enemies_mobile(boot)` — BE section 12 primary, falls back to section 16. `parse_monsters_android(boot)` — LE section 9 via the namedesc decoder. `parse_enemy_names_android` reads the bestiary name list. `decode_monster_body` now names the whole combat block (DEF body[18], **evade body[19], MDEF body[20]**, MEVA, taken %, SPD range, INT/MND, race, elements, status/timed immunities, auto statuses, hand items). `parse_bem(data)` reads `bem.dat` (mobile), a flat array of length-prefixed Shift-JIS strings used for ability/monster name lookups.

### `items/parser.py`
`parse_items_mobile` — BE section 4: name + desc + item_type + equip_type + price (BE u32) + atk/df/mag/… + element/status bitmasks. `parse_items_android` — LE section 5 via namedesc. `decode_item_body` exposes the full ARM-probed body map (2026-09-21): `use_magic` (the spell an item casts), `item_power`, `target_class`, flags, element/weakness, resist words, status mask, race, auto statuses, ATK/DEF, hit/EVA, MDEF, MEVA, stat bonuses, modifier, job mask — the old exploratory keys (`weight`, `hp_bonus`, `use_effect`, …) were wrong and are gone.

### `jobs/parser.py`
`parse_jobs_mobile` — BE section 5 (TOC byte 20); `parse_jobs_android` — LE section 6. `decode_job_body` flattens the whole 126-byte body (side mask, equip-type mask, growth %, equip class, base slots, innate abilities, the 20-entry AP learn table, menu order, flags).

### `jobs/progression.py`
Executable reference of the Android job/AP/ability chain (spec: `docs/formats/job_progression.md`): typed `JobRecord` / `AbilityDef` / `CommandDef` decoders, `MemberProgress` state, `add_ap` (AddAp), `is_member_add_ap_enable`, `slot_capacity`, `job_status_values` (fixed-point stats incl. the +1 %/job-level bonus), `job_menu`, `raise_job_cap` / `add_jp`, `is_job_all_master`, `innate_abilities`, `selectable_abilities`, `add_passive` / `collect_passives`, `battle_commands`, `castable_spells`, `battle_rewards`. The functions marked ARM-verified are pinned by `tests/fixtures/job_oracle_vectors.json`.

### `abilities/parser.py`
All three are Android-only and use the same namedesc decoder, differing only in TOC offset + body size:
- `parse_magic_android` — toc 0x08, body 54 (same layout as items).
- `parse_passive_abilities_android` — toc 0x0c, body 24.
- `parse_command_abilities_android` — toc 0x10, body 25.

`decode_magic_body` also returns the battle fields (`hit`, `effect_kind`, `timed_mask`, `timed_time`, `special`, `status_mode`, `status_mask`, `flags`, …); element names corrected (8 = Dark, 32 = Wind).

### `battle/`
Executable reference of FFD battle resolution (spec: `docs/formats/battle_resolution.md`). `actor.py` — byte-image structs `Btlact` / `Member` / `Item` / `Magic` / `Monster` with named fields, `Item/Magic/Monster.from_body` (loader-probed), the `BTLACT_CATALOG` field table with per-field confidence, bit-name tables, the `Battle` context and `Rng`. `physical.py` — element/race/revision, hit, critical, damage, back row, on-hit status, swing application, damage clamps, targeting (`set_target`, `set_random_target`). `magic.py` — GetCharacterParam, IsMagicHit, SetUseWeaponParam, CalcMagicDmg (formulas 1–8), HP/MP application, CalcAddStatus/CalcMagicStatus, SetMagicDamage. `status.py` — SetMagicStatus (18 timed statuses), AddStatus, ClsStatus, CalcMyTimer, AddSlowlyStone, ReflectionDamageOne. `derive.py` — SetMemberEquipStatus (battle part), SetMemberStatus, SetBtlEquipParam, SetBtlEnemyParam, BTLACT::Init defaults, SetBtlPlayerParam. `commands.py` — the battle command menu (SetBtlPlayerAbility incl. **Memorandom**, IsAbilityUse, CheckBattleMenuCommand, StartSelectCommand), command sub-lists (MakeListToCommand), IsMagicLearn / IsAbilityLearn with the boot §10 Spellblade links (`parse_magic_links`), and the Recollect **Memory** stat pool (SetMemory/GetMemory/CheckMemory, the Memory screen's UpdateMemoryParam, event 0x7b's SetPartyMemoryParam); `GameState` / `MenuState` / `Ability` / `Command` byte images. `scheduler.py` — the battle scheduler pass (`battle_scadule_main`: hold rule, command/menu queues, ATB step, battle-start gauges) with the periodic statuses in `status.py` (poison, regen, sap, Doom, sleep/paralysis recovery, Confuse/Berserk turns, timed expiry). `death.py` — the KO lifecycle: commit (DamageActionExec), apply (ReflectionDamage), DeadBtlCharacter (death-hook deferral, no-death byte, rewards gating, death actions), revival (ReturnBtlCharacter), CheckBattleEnd, END_ACTION, ClearCommand / ResetAction, drops. `auto.py` — Confuse / Berserk / AI-guest automatic actions (CheckPlayerAutoCommand, CheckEnemyAutoAction), SetCommand, every SetAtkTargetBuf target mode and the target cursor's order. `scheduler.py` also holds the frame driver (BattleScadule, CheckActionWait, StartBattleScript, SetStartAction). `script_attack.py` — the battle-script `ATTACK` op (physical, INT/MND normal magic, cast, formula, steal), BSC_Set/ClearAttackStatus and the SetTarget* target-copy glue (`bsc_attack`). `action.py` — the action layer: `ChrActionExec`'s dispatch of the 22 action ids over the per-actor action stack, `ChrActionStart` (a party command, pass by pass), `ChrActionAttack` (swings, **Cover**, the **counter stance**), `ChrActionMagic` → `ChrActionMagicUse` → `ChrActionPlayMagicEffect` (casts, items, **Reflect**, **Runic**), `EneActionStart` → `ChrActionEnd` (monster turns), the transform / revival / death / swap / self-destruct actions, **Backup**, `CheckCounter`, `CheckProtect`, `CheckRefrec`, `CheckEnemyPosition` and the BSC action glue. `victory.py` — the end phases: BattleScaduleWin (rewards, EXP split, AP pool, level-up / job-level messages), BattleScaduleLose (Game Over rule), BattleScaduleEnd, BattleScaduelTelepo. `screen.py` — the screen layers and shakes of BattleMain's tail (ShakeExec draws RNG, ScreenEffectExec, BtlBgExec, the message timer). `bsc_exec.py` — `BattleScriptExec` with the whole op set (incl. `JOIN_PARTY`) against the BattleClass state: value / flag / status banks, TARGET / SELECT / SET_ROLE, TARGET_SAVE memory (retail layout incl. the slot-8 aliasing), messages and waits, flash / shake / fade scalars, moves, EFFECT, ENEMY_MODEL, COMMAND, EVENT_START, the phase ops. `fusion.py` — the Fusion table (boot §7) and its records; `action.check_invoke_fusion` rolls it. `escape.py` — Escape / Run (`CheckEscape`, `IsEscapeOK`, `IsChrAction`, `IsBtlWait`, `BattleScaduleEscape`, the battle-frame gate) and the encounter-initiative roll (`InitBtlStatus`). `vectors.py` — vector encoding/replay (`replay`, `replay_equip`, `replay_game`, `replay_action`). Every routine is ARM-verified byte-for-byte.

### `characters/parser.py`
`parse_chara_set(data)` decodes `chara_set.dat`: per-character record with `chpk` sprite entry, palette indices, and an embedded equipment list. Pairs with `constants.CHARA_TABLE` for canonical romaji names.

### `text/parser.py`
`parse_message(data)` decodes mobile `message.dat` (multi-section length-prefixed Shift-JIS). `parse_msd(data)` decodes Android `.msd` (same shape but UTF-8); falls back to a flat string scan for files like `bem.msd`. `MESSAGE_SECTION_LABELS` names the 16+ sections (Common UI, Ch1-7 Light/Dark, Cutscenes, Challenge Dungeon, etc.).

### `music/parser.py`
`parse_snd(data)` parses the `snd.dat` container — three big-endian sound banks, each a `u16` count + `u32` offset table — into a list of `SndEntry` (bank, role, slot index, format, raw bytes), one per non-empty melody (every one an MFi `melo…` `.mld`). `parse_resbin(data)` and `parse_audio_names_resbin(data)` decode the Android `res.bin` audio-name table.

### `animation/parser.py`
`parse_field_anm(data)` decodes Android `field_anm.dat`. Verified against `MtxAnmCtrl::SetAnimeData` and `MtxAnmData::Draw` in `libjniproxy.so`. File layout: LE u32 `n_entries` (63), then `n_entries` × LE u32 absolute offsets. Each entry has six sub-section offsets (header, keyframes, parts, …) producing a flat frame table plus decoded sub-animations (static / walk / etc.) with playback metadata so callers don't have to re-walk the raw structures.

### `formats/form_bin.py`
`parse_form_bin(data)` decodes `form.bin` enemy formations: BE u16 offset table, then per-formation `inner_id`, enemy count, per-enemy `(x, y, z, enemy_type)` BE u16/u8 records, plus drops.

### `bsc/`
The Android battle-script VM (`bsc.dat`), decoded 2026-09-21 — full spec in `docs/formats/battle_scripts.md`.
- **`container.py`** — `parse_bsc(data)` → `BscFile`: 2 banks × 1025 slots (bank 0 = per-monster AI keyed by **monster id** + formation event scripts 1000–1004; bank 1 = ability/magic action scripts); `BscRecord.entry(mode)` resolves the init/counter/confused/death hooks and the main body; `is_empty_slot` (empty slots alias the next record, as in the engine).
- **`opcodes.py`** — all 70 handled opcodes plus the IF (0x09) and ATTACK (0x6E) sub-ops with operand layouts, flow class and confidence; selector / target-mode / value-bank / flag-bank / actor-param tables.
- **`disasm.py`** — `decode_instruction`, `iter_reachable`, `disassemble_script`, `format_script` (readable listing; optional name callback).
- **`vm.py`** — `BscVM`/`BscHost`: an executable reference of `BattleScriptExec`'s frame loop (flow, flags, values, CALC, compares, weighted random choice); differential-tested against the original ARM64 code.

### `events/`
- **`opcodes.py`** — `EVENT_SCRIPT_OPCODES` covers 96 opcodes in the range 0x00..0xAB (with gaps), each entry containing `name`, `fmt`, and `desc` (platform info is embedded in the desc as `[Mobile]` / `[Android]` tags). Sources:
  - Android: `FieldClass::MoveScript` switch (line 125488 of `libjniproxy_c.c`); `GetBuffToWord/GetBuffToLong` = big-endian.
  - Mobile: the jar's dispatcher `i.b([B[I)V` = `class_10.method_482` (not `class_16.method_785`, which is the battle-script VM) over the same per-NPC length-prefixed blocks; the jar-exact Mobile table is `ffd/mobile/events.py`.
  - Both platforms store each command as a length-prefixed packet, so operand length is exactly `(block_len - 1)`. `fmt` is advisory (for pretty-printing), not the source of truth for length.
  - `_decode_event_operands(fmt, operands)` parses one packet; `disassemble_script_block` formats a single block.
- **`mobile.py`** — `map_event_script_region(parsed, raw)` returns the byte slice after tile data ends. `_mobile_true_event_offset` reconstructs the true event offset from the chunk header's `field_356` flags (not stored explicitly). `parse_mobile_event_region`, `disassemble_event_region` build per-NPC script tables.
- **`android.py`** — `parse_android_event_pack(data)` reads `[EDO][palette/scene-info][event_count][event_records…]`. Each event record has a 0x3f-byte fixed header (id u16-BE at +0, type at +0x07, boot condition at +0x08, chara image id u16-BE at +0x2b, variant at +0x2d), then `script_count` u16-BE, then `script_count` length-prefixed scripts. `disassemble_android_event_pack` formats. `scan_android_event_packs` bulk-scans every `.dat` for event packs. Engine references: `FieldClass::LoadCommonEvent` (line 96813), `FieldClass::LoadEventData` (line 106753).
- **`strings.py`** — `extract_sjis_strings(data, min_len)` for ad-hoc string mining.

### `mobile/`
The original Mobile game (FFL i-appli), transcribed from the user's own jar and verified against it under the JVM oracle (`tools/mobile_oracle.py`, `docs/development/jvm_oracle.md`). Spec and the Mobile ↔ Android deltas: `docs/formats/mobile_runtime.md`. Android remains the authority for FFSeraph / FFSmith.

- **`jvm.py`** — the oracle client (`MobileJVM`: boot, step, get / set / call / new / fill, RNG control, screenshots).
- **`symbols.py`** — jar identities ↔ decompile names (`build_jar_index`, `decl_field_map`).
- **`rng.py`** — `java.util.Random` + `Rand`.
- **`tables.py`** — boot_data tables as the jar reads them.
- **`saves.py`** — the scratchpad header, slots and resume record.
- **`progression.py`** — SetJobStatus, equipment totals, innate slots, AddAp.
- **`battle.py`** — physical / normal / magic attacks, magic hit / damage, SetMagicDamage, field songs, target lists.
- **`maps.py`** — map records, the loader's fields, `capk.dat`.
- **`events.py`** — the Mobile event opcode table (94 ops, retail-length-verified).
- **`field_vm.py`** — the event VM's variables, flags, references, conditions and data / flow ops.
- **`shops.py`**, **`text.py`** — op 0x4f / shop rules, `sysmes.dat` + tags.
- **`bsc.py`** — Mobile `bsc.dat` (BE header; EFFECT has 6 operand bytes).
- **`xplat.py`** — Mobile ↔ Android struct mapping and the model differential.
- **`fuzz.py`** / **`vectors.py`** — input generators and fixture replay.
- **`effects.py`** — the Mobile battle-effect engine (`class_12` effects, `class_4` objects, `class_18` pictures, `class_16`'s frame loop and draw list), jar-exact frame by frame. Spec: `docs/formats/mobile_effects.md`.
- **`images.py`** — every Mobile picture pack as the jar loads it (ic / GIF / BMP / zip entries, palette variants, `bip` groups) and the battle-background composition; `anim.py` — the `class_18` animation format (parse, clock, render, the eight transforms). Spec: `docs/formats/mobile_graphics.md`.
- **`field_chara.py`** — field charas: boot_data §19 animation records and §20 motion sets, the animation ids the field picks (`method_210` / `211` / `244` / `245`), a chara's picture (`method_262`) and its frames, the Android `field_anm` pairing; jar-exact. Spec: `docs/formats/mobile_graphics.md` §8.
- **The field screen** — `draw_queue.py` (`class_0`'s priority queue and its replay as a display list), `field_frame.py` (`method_197`, the encounter capture, the 2D / 3D view switch, the main loop's mode transitions), `display.py` (effect pictures, the far backdrop), `field_layers.py`, `field_charas.py`, `world_map.py` (the 3D view), `field_screen.py` (screen ops, fade, flash, shake, damage tint, the encounter transition), `palette_fx.py` (`class_2` palette fades and blends, ops 0x27..0x29), `screen_vectors.py` (fixture replay); jar-exact as DoJa calls (`tools/mobile_screen_oracle.py`). Spec: `docs/formats/mobile_graphics.md` §9.
- **Menus** — `menu_text.py` (`class_5.method_135`: every menu screen, the `class_20` layout engine, the member panels and lists); jar-exact as DoJa calls. Spec: `docs/formats/menu_text.md` §11.
- **Mini-map** — `minimap.py` (`class_10`: the picture of `method_498`, the view, the draw of `method_197` — the backing, the four rectangles across the wrap, the marks); jar-exact as draw-queue entries. Spec: `docs/formats/maps.md` "Minimap".
- **Text boxes** — `sentence.py` (`class_10`: op 0x01's setup `method_322` and the boxes' state machine in `method_180`, its all-clear and trigger); jar-exact. Spec: `docs/formats/text_layout.md` §7.
- **Soft keys** — `soft_keys.py` (`class_20`'s label requests and latch, the field's labels, the sound label and its volume key); jar-exact. Spec: `docs/formats/mobile_graphics.md` §9.13.
- **Battle text** — `battle_text.py` (`class_16`: the top message, the bottom message's typewriter, the battle windows, the party and enemy windows, the result window and the bag); jar-exact as DoJa calls. Spec: `docs/formats/battle_text.md` §5.
- **Text** — `text_layout.py` (`class_20`'s string routines, the game's printf, the window frame) and `field_text.py` (the field's text pieces, `method_310`); jar-exact as DoJa calls on the oracle's stand-in font. Spec: `docs/formats/text_layout.md` §6–§7.

### `ports/`
Mobile assets into the Android data set, then into FFSeraph and FFSmith (`docs/development/ports.md`).

- **`model.py`** — the port set (`fforacle-ports` JSON v1): items with a Mobile source, options and a replace / add target.
- **`sources.py`** — chapter scratchpads + the OBB's Mobile leftovers.
- **`android.py`** — the Android base (raw OBB entries, extracted names), image metadata, free ids, monster-record rewiring, an engine-rule ICP decoder.
- **`convert.py`** — placement and container encoding.
- **`build.py`** — plan + the OBB / FFSeraph / FFSmith writers.
- **`effects.py`** — Mobile battle effects -> Android `btlefc_sp` / `btlanm_sp` records + `efcimg` textures (trace, conversion, the spell pairing, previews, the Android-model comparison).
- **`session.py`** / **`tab.py`** / **`effect_tab.py`** — the Workbench views.

### `cross_ref/tab.py`
Cross-reference browser. Subject = enemies or characters, filtered live, with sprite render, stat dump, and "appears in formations" list pulled from `form.bin`.

### `files_io/`
- **`files_tab.py`** — the `Files` tab UI (load `.sp`/`.obb`/`.apk`/`.jar`/`.jam`, status per slot).
- **`extract_tab.py`** — the `Extract` tab UI + `EXTRACT_OPTIONS` table that drives the checkboxes (name, label, default-on flag, mobile-applicable, android-applicable, output-subfolder).

### `gui_core/`
- **`app.py`** — `FFDApp(tk.Tk)`. Builds the menu (File → Load .sp / .obb / .apk / .jar / .jam / folder; Help → About), the grouped sidebar (`NAV`; `TAB_ORDER` is its flat order), the lazily built views (`show_view`; `app.tabs` = views built so far) and the status bar. A view whose construction fails gets a loud `[FFOracle] FAILED to build XxxTab` banner and a red placeholder so regressions are obvious.
- **`base.py`** — `TabBase(ttk.Frame)`. Accepts either an `FFData` or an app instance (for tabs that need cross-notebook refreshes, e.g. `MapAnnotationTab`).
- **`helpers.py`** — `pil_to_photo`, `_scaled`, `open_in_default_app`, `format_element_bits`, `format_status_bits`, `hex_dump`, `_hex_dump`.
- **`image_panel.py`** — shared zoomable image panel.
- **`thumb_list.py`** — thumbnail-grid widget used by several tabs.

---

## Standalone tools

Every tool below also runs from **Tools > Tool Runner**, except `ports.py` and `save_edit.py` (the Ports views and the Save Editor cover them) and the two `mc_overrides` / `cpk_to_mc` one-shots. `ffd_obb_extractor.py main.obb [--mode raw|proper] [--out DIR]` extracts an OBB (its `main` was cut off in an earlier cleanup and is back).

### `tools/bsc_disasm.py`
Battle-script disassembler. `--id N` (bank 0 = monster id), `--bank 1 --id N`, `--monster "Magic Pot"`, `--all`, `--json`, `--validate` (corpus invariants: no unhandled opcode reachable, every branch on an instruction boundary, all action ids inside their tables), and `--census OP [--boot boot_data.dat] [--form form.bin]` (every reachable use of an opcode, per sub-op, attributed to monsters — with formation placement —, formation scripts, spells and command abilities; `ffd.bsc.census`). Reads `../Android/raw_obb/bsc.dat` and, for names, `../Android/proper_obb/system_message.msd` by default.

### `tools/bsc_oracle.py`
Independent verification: loads **your own** `libjniproxy.so` into a Unicorn ARM64 emulator and runs the original `BattleClass::BattleScriptExec`. `lengths` checks every opcode/sub-op length (270 shapes); `diff` runs the reference VM against the machine code (4,008 cases). Needs `pip install unicorn pyelftools`; nothing from the binary is stored.

### `tools/arm_harness.py`
The reusable Unicorn harness behind all five oracles: maps the `.so`, applies relocations, runs one routine with chosen callees native and the rest as logged stubs, deterministic `GetRand`. How-to and gotchas: `docs/development/arm_oracle.md`.

### `tools/mutation_check.py`
Mutation testing of a battle model module (`run --module ffd.battle.death --corpus c.json`) against a corpus generated from the original routines (`corpus --cases dead,revive,… --n 300 --out c.json`); lists the surviving mutants. Needs the oracle's dependencies for `corpus` only.

### `tools/battle_oracle.py`
Runs the original battle routines against `ffd.battle`: `probe-loaders` (every item/magic/monster body byte → struct offset), `diff [--n N] [--cases …]` (65 routine families incl. SetMemberEquipStatus, SetBtlEnemyParam, every target mode, the battle-script ATTACK op run inside the original `BattleScriptExec`, the whole scheduler pass `BattleScaduleMain` (also with the automatic actions native), the frame driver `BattleScadule`, and the KO / revival / battle-result chain; byte-exact comparison of actors, return value, RNG draws and out-of-scope call order), `export-vectors` (regenerates `tests/fixtures/battle_oracle_vectors.json`, synthetic data only), `corpus-attack --bsc bsc.dat [--boot boot_data.dat]` (every distinct retail ATTACK instruction, original vs model), `corpus-status --boot boot_data.dat` (status ticks and the scheduler pass on every retail monster). Needs `pip install unicorn pyelftools`.

### `tools/action_oracle.py`
The level-2 oracle: builds a synthetic battle with an action, a script action, a reaction or an escape pending and runs the **original `BattleScadule` frame after frame** (every gameplay routine native — the `ChrAction`/`EneAction` step machines, targeting, Cover, Reflect, hit/damage/status, commit, apply, death, the scheduler pass, `CheckCounter`, the BSC frame VM — only presentation stubbed), then compares the whole outcome with `ffd.battle.action` / `ffd.battle.escape`: every BTLACT byte, MEMBER_STATUS, the target / resolved / alternate lists, BSC frames, the pending table, RNG draws and the **order of every stubbed call across all frames**. Scenario kinds: `cmd`, `magic`, `auto`, `script`, `react`, `solo`, `backup`, `stance`, `escape`, `phase5`, `init`, and `--kind ai` (random battle scripts over the whole BSC op set from `tools/ai_gen.py`, with battle vars / flags / TARGET_SAVE memory installed and read back; `tests/fixtures/action_oracle_ai_vectors.json`); the escape kinds drive `CheckEscape → IsBtlWait → BattleScadule` per frame with a scripted Escape-button pattern. `diff [--n N] [--kind K]`, `export-vectors` (regenerates `tests/fixtures/action_oracle_vectors.json`). Every case runs with the harness **null guard** (0.11.0): because the `.so` is mapped at address 0, a NULL dereference would otherwise "succeed" under Unicorn — a case where the original goes through NULL only passes if the model raises `OriginalNullDeref` at the same point, and it is never exported. Needs `pip install unicorn pyelftools`.

### `tools/effect_oracle.py`
The field image-effect oracle. `diff` / `export-vectors`: synthetic event scripts (0x25 / 0x26 / 0x32 / 0x57) on a synthetic FieldClass + GameClass, run through the **original** `MoveEvent` → trigger-queue clear → `MoveEffect` frame after frame and compared with `ffd.effects.lifecycle` (records, borrowed actors, pools, controller clocks, triggers, event PC / wait, object positions, texture references). `keyframe` / `draw` / `export-keyframe-vectors`: random effect records through the original `MtxEfcData::SetViewParam` (every KeyFrameParam byte) and `MtxEfcData::Draw` (every graphics call with its float arguments) vs `ffd.effects.keyframe`. `retail` / `retail-trace`: the real opening packet on your `btlefc_sp.dat` / `btlanm_sp.dat`. `trigger-clear`: `MoveMainProcess`'s inlined queue clear. Needs `pip install unicorn pyelftools`.

### `tools/presentation_oracle.py`
The battle-presentation oracle (`docs/formats/battle_presentation.md`). `diff` / `export-vectors`: synthetic actors, objects and effect records through the **original** `SetChrWaitAnim` (+ `SetChrStatusDisp` / `NoDisp`; family `wait`), `MovePos` + `MtxObjCtrl::Exec` (family `move`) and `MtxEfcData::SetViewParam` with objects bound to layers (family `objlayer`), compared byte for byte with `ffd.battle.presentation`; `tests/fixtures/battle_presentation_vectors.json`. `trace --kind attack|attack_unarmed|attack_dual|enemy_attack|ko|magic|cure|item|defend|victory|escape|entry --efc btlefc_sp.dat --anm btlanm_sp.dat` (with `FFD_RAW_OBB`): a curated action run frame by frame through `BattleScadule` with the presentation layer native — each actor's animation, time, position and facing and the effects playing (research; nothing exported). Needs `pip install unicorn pyelftools`.

### `tools/ports.py`
Command-line twin of the Ports views. `list` shows what can be ported, `template` writes a starter port set, `preview` writes Mobile | converted | Android PNGs (contact sheets of frames for effects and swings, a picture sheet for weapons, the UI sheets original | ported), and `build` writes `--android out.obb` (needs `--obb` base), `--ffseraph DIR` (`--ffseraph-base` to copy an extracted folder underneath) and `--ffsmith DIR`. Sources come from `--sp-dir` / `--sp LABEL=path` or the paths recorded in the port set; `--jar` names the Mobile jar for the battle UI. `template --kind character --jobs` lists every job sheet of the party; `party` shows the job-sheet derivation, pose-checks every job sheet (`--check`, `--strips DIR`, `--freelancer`) and regenerates the two battle specs (`--write-specs`).

### `tools/mobile_oracle.py`
Runs the user's own Mobile jar under the JVM oracle (`tools/jvm_oracle/`: stub DoJa runtime, virtual clock, scripted keys, seedable RNG, offline) and compares it with `ffd/mobile`. Families:

- `boot`, `rand`, `tables`, `saves`, `symbols`;
- `progression`, `ap`, `battle`, `maps`, `fieldvm`, `text`;
- `images`, `bganm` — every Mobile picture and battle background, pixel-exact;
- `effects` — every battle effect frame by frame (plus random caller sweeps), pixel-exact;
- `fieldchr` — field charas: animation ids, motion sets, `method_244` on every movement command, every §19 record drawn tick by tick;
- `xplat` — Mobile vs Android models, no Java needed;
- `export-vectors`.

Needs a JDK 11+ and the jar + scratchpads. Nothing from them is stored: the fixtures hold synthetic inputs and observed outputs. See `docs/development/jvm_oracle.md`.

### `tools/mobile_screen_oracle.py`
The Mobile field screen (`ffd/mobile/draw_queue.py` … `palette_fx.py`) against the jar on the reached field of Chapter 3: `--part queue,ops,update,draw,encount,far,layers,charas,world,boards,update3d,palette,frame,capture,transition,view --n N`. The stand-in DoJa `Graphics` records every call as a display list (`[target, call, args…]`, images by name), so each check compares what the jar hands DoJa — or the state it leaves — with the model. `--export FILE` writes the synthetic parts as `tests/fixtures/mobile_screen_vectors.json`. Same requirements as `mobile_oracle.py`.

### `tools/battle_census.py`
Reads your own `boot_data.dat` / `bsc.dat` (+ optional `form.bin`, `system_message.msd`) and prints what the shipped game uses of the systems in `battle_resolution.md` §8.9/§8.10: monster counter hooks (and whether each validates a real hit), abilities and equipment that grant Counter / Cover / ambush prevention / after-battle recovery, the scripts that set the Backup / Runic / counter-stance / decoy bits, reflectable and Runic-absorbable magic, magic specials, battle item flags, and the escape scripts. Prints counts, ids and names only — nothing is written.

### `tools/command_oracle.py`
Runs the original command-menu / Memorandom / Memory routines against `ffd.battle.commands` (`diff [--n N] [--cases …]`, 10 routine families; `export-vectors` regenerates `tests/fixtures/command_oracle_vectors.json`, synthetic data only). Built on `battle_oracle.BattleOracle`. Needs `pip install unicorn pyelftools`.

### `shops/`
Shops, money and the bag (spec: `docs/formats/shops.md`). `parser.py` — `parse_shop_block` (event op 0x4f: type, title message id, up to 64 ids) and `iter_shops(files)` (census over your OBB's event packs; `python -m ffd.shops.parser --obb DIR [--boot boot_data.dat]` lists every shop with names and prices; nothing is stored). `model.py` — `Economy` / `ShopMenu`, money per side (99,999,999 cap), `add_item` (stacks of 99, type-0x19 items never stored), `sell_price` / `sellable`, the sell list, `script_shop`, `shop_item_num`, and the buy / sell screen steps. `vectors.py` — vector replay. ARM-verified byte-for-byte.

### `tools/menu_oracle.py`
Runs the original equipment routines — IsEquip, Equip / UnEquip, Remove all, MakeSort, Optimal (SetEquipStrong), the stat preview, the equip-ability helpers and the whole Equip screen (EquipFunc) — against `ffd.menus.equip` (`diff`, 18 families; `export-vectors` writes `tests/fixtures/menu_equip_vectors.json`, synthetic data only; `export-engine --out FILE` projects it onto engine-level fields for FFSmith / FFSeraph, no Unicorn needed). Spec `docs/formats/equipment.md`, engine contract `docs/development/contract_equipment.md`. Needs `pip install unicorn pyelftools`.

### `tools/shop_oracle.py`
Runs the original money / bag / shop routines against `ffd.shops.model` (`diff`, 12 routine families; `export-vectors` writes `tests/fixtures/shop_oracle_vectors.json`, synthetic data only). Needs `pip install unicorn pyelftools`.

### `tools/job_progression.py`
Dumps job learn tables with localized names (`--boot boot_data.dat [--msd system_message.msd] [--job N]`), `--abilities` (who teaches / has each ability and the command it grants), `--json`, and `--validate` (15 corpus invariants: AP jobs = 2..18, thresholds > 0, kinds ⊆ {0,1,2,3}, ids inside their tables, slot gains at Lv10/19, no ability taught twice…).

### `tools/job_oracle.py`
Like `bsc_oracle.py`, for the progression routines: runs the original `AddAp`, `IsMemberAddApEnable`, `SetJobStatus`, `InitMemberAbilitySlot`, `CreateMemberSelectAbilityList`, `SetMemberPassiveAbility`/`AddPassiveAbility`, `SetMemberCommandAbility`, `SetMemberMgcLearnParam`, `GetPassiveAbilityLearnJobLvFromDivision` and `IsJobAllMaster` against a synthetic GameClass and compares them with `ffd.jobs.progression`. `diff` (synthetic), `retail --boot boot_data.dat` (real tables incl. a level-0→20 walk of every AP job) and `export-vectors` (regenerates the clean-room test fixture). Needs `pip install unicorn pyelftools`.

### `tools/boot_data_analyze.py`
Command-line decoder for `boot_data.dat`. Prints the section TOC with both endian interpretations side-by-side and Mobile/Android section identity labels. Mobile section identities are derived from `class_20.java` in the decompiled mobile sources; Android section identities come from the 2026-05-13 decoding pass and are listed in `MEMORY.md` (`ffd_boot_data_format.md`). Useful when investigating a new `.sp` or a different `.obb` version.

### `tools/seed_mc_overrides_from_engine.py`
One-shot helper that runs `parse_android_map_engine()` over every parsable Android map (1,679 maps as of last count) and pre-seeds `mc_overrides.json` with the engine's `(mc_id_slot0, variant_slot0)` answer, marking each as `auto_from="engine_parser"` + `auto_confidence=1.0`.

Priority rules:

1. Existing entry with `user_confirmed=True` → preserved untouched (manual annotation is ground truth).
2. Engine returns slot0 `-1` (no tileset) → skip; renderer falls back to `by_group` / default.
3. Existing entry matches engine answer → bump metadata to engine-derived but leave values.
4. Otherwise → overwrite low-confidence guess with engine answer.

Idempotent. Saves a timestamped backup of the original `mc_overrides.json` before any write.

```bash
python3 tools/seed_mc_overrides_from_engine.py            # dry-run preview
python3 tools/seed_mc_overrides_from_engine.py --apply    # actually write
python3 tools/seed_mc_overrides_from_engine.py --apply --proper-obb PATH
```

### `tools/regenerate_cpk_to_mc.py`

Palette-aware SAD matcher that regenerates `cpk_to_mc.json` from scratch. For every (chapter, cpk_entry, palette_idx) combination it computes alpha+luminance sum-of-absolute-differences against every Android (mc_id, variant) sheet, masked to pixels where Mobile alpha > 0. Output records the BEST overall match at the top level (back-compat with v2 callers) plus a `by_palette` sub-dict giving the best (mc_id, variant) per Mobile palette index.

Loads `mc*.png` from `Android/proper_obb/` by default (~0.6s) instead of re-decrypting the OBB archive on every run (~41s). Pass `--obb` to fall back to OBB loading when the extracted folder isn't available.

Supports `--resume` (skip chapters already in the output file) and `--only-chapters X,Y` for chunked runs that fit inside short CI budgets; per-chapter incremental saves mean a partial run survives a timeout.

Requires NumPy in addition to Pillow.

```bash
python3 tools/regenerate_cpk_to_mc.py \
    --sp-dir ../Mobile/Scratchpads \
    --mc-dir ../Android/proper_obb \
    --out ../cpk_to_mc.json
# chunked run:
python3 tools/regenerate_cpk_to_mc.py --resume --only-chapters Chapter1,Chapter3 ...
```

---

## FFSmith engine bundles (`--bake-ffsmith`)

The companion clean-room C++ engine **FFSmith** (`../Engine`) consumes assets
baked by the toolkit rather than re-parsing raw formats. Bake a bundle from
the Android data:

```bash
# from the pre-extracted proper_obb/ folder (fast):
python ffd_toolkit.py --bake-ffsmith out_bundle --proper ../Android/proper_obb --limit 30
# or straight from the encrypted OBB:
python ffd_toolkit.py --bake-ffsmith out_bundle --obb ../Android/main.obb --only g0_p0_m501
```

Output: `manifest.json`, `maps/*.ffmap` (flat little-endian maps, **FFM4** —
header carries the map's default spawn, events carry their id, trigger rect and
31-byte `CheckEventAppear` condition block), `tex/mc*_*.tex` (raw-RGBA `FTEX`
tilesheets), `data/common_events.ffmap` (the shared CallEvent pool, map 10000),
`data/start.bin` (`FSTR` — the New Game start table from boot_data scenario
section 1; record 0 = the retail opening map), and (0.16.1) `data/btlchr.bin`
(`FBCH` — the party battle animations of `btlanm_sp.dat` bank 0 with the job /
member sheet rules) plus the battle sheets it names, which FFSmith 0.5.0 uses to
draw the party and the party-style monsters in battle, and (0.17.0)
`data/btlefc.bin` (`btlefc_sp.dat` verbatim) with `data/btlact.bin` (`FBAC` — the
item / spell effect ids), from which FFSmith 0.6.0 poses and moves the actors like
the original (`docs/formats/battle_presentation.md`).
The engine's map renderer mirrors `ExtractTab._render_android_map` and is
verified byte-identical to the toolkit render. Format spec:
`docs/architecture/asset_pipeline.md` (supersedes `../Engine/docs/ASSET_PIPELINE.md`).

---

## Key file format findings

A compressed cheat sheet of the formats this toolkit parses. The full per-byte detail lives in each module's docstring; this is the bird's-eye view.

| Format | Where | Endian | Used by | Notes |
|---|---|---|---|---|
| `.sp` scratchpad | Mobile | BE | `containers/sp.py` | 64-byte header, directory at 0x41A4, optional zip wrapper |
| `.obb` (FFD) | Android | — | `containers/obb.py` | XOR-obfuscated custom container; INP/mtxs/ICP magics for embedded payloads |
| `ic` image | Both | BE dims | `images/ic.py` | "ic" magic, BGR palette, optional tile table, 8×8 4/8bpp tiles |
| sprite container | Both | BE | `sprites/container.py` | Front-of-file offset table → ic entries with palette variants |
| Mobile map chunk | Mobile | BE | `maps/mobile.py` | Tileset IDs at byte 5/6, layer flags at 30..34, then tile data |
| Android map chunk | Android | BE u32 size + streaming | `maps/android.py` | Variable-length per-layer descriptor; mc_id not at fixed offset |
| `boot_data.dat` TOC | Mobile / Android | BE / LE | `boot/sections.py` | Packed u32 array; last entry = filesize terminator |
| Android namedesc | Android | LE | `boot/sections.py` | Shared layout: name + desc + fixed-size body. Items §5, magic §2, jobs §6, monsters §9 |
| `field_anm.dat` | Android | LE | `animation/parser.py` | 63 entries; tex_id=0 because engine binds sheet at runtime |
| `chpk.dat` | Mobile | BE | `sprites/container.py` | Character atlases; engine hardcodes cell layout (typically 16×16) |
| `message.dat` | Mobile | BE | `text/parser.py` | Multi-section length-prefixed Shift-JIS |
| `.msd` | Android | LE | `text/parser.py` | Same shape as message.dat but UTF-8 |
| `snd.dat` | Mobile + Android | BE | `music/parser.py` | 3-bank container of raw MFi (`melo…`) `.mld` melodies |
| `form.bin` | Mobile | BE | `formats/form_bin.py` | u16 offset table → per-formation enemy+drop records |
| `bsc.dat` | Android | LE bank TOC, BE inside | `bsc/` | 2 banks × 1025 battle scripts (monster AI, formation events, action choreography); 70-opcode VM |
| event scripts | Both | BE operands | `events/opcodes.py` | Per-command length-prefixed packets; 96 opcodes catalogued (range 0x00..0xAB with gaps) |
| `cpk_to_mc.json` | Both (sidecar) | — | `maps/mc_overrides.py`, `sprites/mobile_tile_to_android.py` | SAD-matcher output: `{chapter: {cpk_entry: {mc_id, variant, best_sad, by_palette: {N: {…}}}}}`. Regenerate via `tools/regenerate_cpk_to_mc.py` |
| `cpk_to_mc_overrides.json` | Both (sidecar) | — | `maps/mc_overrides.py` | Manual user overrides. `{entries: {ChapterDense: {cpk: {mc_id, variant, by_palette?: {N: {mc_id, variant}}}}}}`. Takes precedence over `cpk_to_mc.json`. Written by the Sprite Converter's *Save override* button |

---

## The `mc_overrides` annotation workflow

Android map rendering depends on knowing each map's primary tileset (`mc_id`). The engine doesn't store this at a fixed offset — it's computed during a streaming chunk walk. Until the chunk walker hits 100% on every map, we keep a sidecar JSON of manual + engine-derived annotations.

The lookup pipeline when rendering an Android map:

1. **Engine parser** (`maps/android.py::parse_android_map_engine`) attempts to derive `(mc_id, variant)` from the chunk bytes.
2. If `mc_overrides.json` has an explicit `by_map["g{group}p{pack}m{map_id}"]` entry with `user_confirmed=True`, it wins regardless.
3. Otherwise the engine result is used (and recorded in `by_map` with `auto_confidence=1.0`).
4. If the engine returns slot 0 = -1 (no tileset), fall back to the `by_group["0x{chunk18}_{chunk5}"]` bucket default.
5. Last resort: `mc0_0`.

To bulk-populate annotations from the engine parser, run `tools/seed_mc_overrides_from_engine.py --apply`. To hand-correct stragglers, use the **Map Annotations** tab.

---

## Living documentation (`docs/`)

**Implementers start here.** The FFSeraph hand-off contracts are the entry points:
[`docs/development/contract_ffseraph_event_vm.md`](docs/development/contract_ffseraph_event_vm.md)
(field runtime: event VM, scheduler, triggers / waits, references, map load / reload, pause
modes, whole frames, producers), [`contract_ffseraph_battle_core.md`](docs/development/contract_ffseraph_battle_core.md)
(battle), [`contract_battle_handover.md`](docs/development/contract_battle_handover.md) (field ↔
battle) and [`contract_ffseraph_saves.md`](docs/development/contract_ffseraph_saves.md) (save
format). Vector schemas and the pinned SHA-256 checkpoint: [`conformance_vectors.md`](docs/development/conformance_vectors.md).

A 2026-06-10 repository audit produced an authoritative documentation tree under `Python/docs/` — toolkit status, the **baked-bundle format specification** (`docs/architecture/asset_pipeline.md`, supersedes the draft in `Engine/docs/ASSET_PIPELINE.md`), per-format specs with confidence ratings (`docs/formats/`), the reverse-engineering knowledge base (discoveries, unresolved questions, assumptions, confidence matrix, contradiction report — `docs/reverse_engineering/`), and development docs (`docs/development/`). The FFSmith engine has a matching tree in `Engine/docs/`. Start at `docs/architecture/toolkit_status.md`.

---

## Notes & known limitations

- **Android map sheets are engine-exact (0.23.0).** A cell's high byte picks one of the header's two sheet slots; every retail cell is accounted for (`docs/formats/maps.md` "Chips"). The old "73 % strict match" compared one sheet against hand annotations.
- **ICP / INP loading is ARM-verified (0.24.0).** `ffd/images/texture.py` models the engine's loaders; byte 3 is a "draw nearest" flag and only 0 / 1 occur in retail (`docs/formats/sprites.md`). `decode_icp` still ports Colmines92's logic and matches the engine on every retail file.
- **Only 6 of the 14 mobile chapters have been scratchpad-dumped** so far (Ch1, Ch3, Ch4, Ch5, GladiatorHall, Online). The rest are considered lost media until a dump appears.
- **Automated tests cover the decoded battle / progression / field / save systems.** `python -m unittest discover -s tests` (from `Python/`) runs the `bsc`, job-progression, battle-resolution (incl. the whole-action / escape vectors), command-menu, shop, field event-VM (VM ops, scheduler, whole frames, producers), effect, save, Mobile, ports and battle-effect suites: synthetic fixtures and ARM-derived vectors always, retail invariants when `../Android/raw_obb/{bsc,boot_data}.dat` exist, and live ARM64-oracle checks when `unicorn`/`pyelftools` and your `libjniproxy.so` are present (override paths with `FFD_BSC`, `FFD_BOOT`, `FFD_FORM`, `FFD_LIBJNIPROXY`). The Mobile suite (`tests/test_mobile.py`) replays its jar-recorded vectors always, checks the retail chapter scratchpads when `../Mobile/Scratchpads/*.sp` exist (or `FFL_MOBILE_SP`), and runs the JVM oracle against `../Mobile/Final_Fantasy_Legends.jar` with `FFL_JVM_TESTS=1`. Everything else is still eyeball-verified.

---

## Related tools and credits

### Tools used in the project

- **[Colmines92's `FFDimensionsTool`](https://github.com/Colmines92)** — Windows GUI extractor for the Android `.obb`. Output of `FFDimensionsTool` in "proper" mode is the byte-for-byte reference target for `ffd.containers.obb`. The `proper_obb/` folder in the project tree was produced by this tool.
- **YYCHR** — a free tile/graphics editor (originally built for NES ROM hacking). YYCHR was the stepping stone used to manually figure out the mobile sprite layout before it could be parsed programmatically: drop in a raw `.dat` blob, scrub through bit-depths and tile widths, and the structure becomes visible by eye. PowerPanda's sprite research (see Source material below) was carried out by hand in YYCHR before being formalised into the parsers in `ffd/sprites/` and `ffd/images/ic.py`.

### Source material

- **Mobile `.sp` scratchpad extraction & Java research** — **GuyPerfect** was the first to successfully extract the original `.dat` files from the Mobile version's `.sp` scratchpads, cracking the DoCoMo FOMA container format that had previously kept those assets sealed. From there, GuyPerfect did the extensive research on the decompiled Java classes (`class_16.java::method_785`, `class_20.java::method_940`, etc., all in `Mobile/Decompiled_Java_Classes/`) that identified what each `.dat` actually contained — boot data sections, item/job/monster records, message tables, map chunks, the whole layout. Every mobile-side parser in this toolkit builds on that foundation.
- **Mobile spritesheet structure & rendering** — **PowerPanda** did the original graphical research on how mobile spritesheets are laid out in `chpk.dat` / `cpk*.dat` / `mpk*.dat` and how the engine renders them. This was painstaking manual work done in **YYCHR** — scrubbing through bit-depths, tile sizes, and palette offsets in the raw `.dat` blobs by eye until the structure resolved. The sprite-container parser (`ffd/sprites/container.py`) and the `ic` image format decoder + renderer (`ffd/images/ic.py`) trace directly to that work.
- Together, GuyPerfect's `.sp` extraction breakthrough plus the Java analysis, combined with PowerPanda's sprite-layout research, are what **made asset extraction from the Mobile version a reality**. Before this work, the mobile build was effectively a black box; afterwards, every `.dat` file inside it can be parsed, sliced, and rendered.
- **`libjniproxy.so` decompilation** — the Android engine port. Most map / animation / event findings cite line numbers in `Decomp/Functions/libjniproxy_c.c`.

### Acknowledgements

The toolkit itself was developed largely through AI-assisted means. Claude, Codex, GitHub Copilot and Gemini were used at varying degrees throughout its development, coupled with manual work, cleanup, assessment, testing and research. Engine references in docstrings cite the decompiled sources directly so future debuggers can chase any claim back to its primary source.
