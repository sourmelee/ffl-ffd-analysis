# FFOracle workbench overhaul (2026-09-28)

[Documentation home](../README.md) · [Section index](README.md)

**Design decision (2026-09-28):** restructure, keep Tk. Stay on Tkinter + Pillow (plus NumPy for
the new renderers), no new GUI framework. Audience: the RE workbench user — dense views,
inspectors, raw offsets welcome. Priorities, all four: **Effect player, Battle sandbox, Script
tools, Data browsers**.

## Principles

1. **Views never parse.** Every view calls a headless service in `ffd/services/` (or an existing
   model package); the same call works from a script or a test. A view is layout + event wiring.
2. **Show the models, not a second implementation.** Viewers of engine behaviour (effects,
   battle, scripts) drive the executable models that the ARM oracles verify, and expose their
   state (raw bytes, offsets, the exact call streams) next to the rendered result.
3. **Lazy.** A view is built the first time it is opened, then kept alive (startup no longer
   constructs twenty tabs — only the start view is built).
4. **Pixel art is never smoothed**: integer nearest-neighbour zoom only.
5. **Clean-room**: views read the user's own files (loaded `.obb`, or a raw folder such as
   `Android/raw_obb` / `$FFD_RAW_OBB`); nothing retail is written into the repo.

## Phase 1 — shell + Effect Player (DONE, 0.12.0)

* `ffd/gui_core/app.py`: grouped sidebar (Project / World / Graphics / Game data / Text & audio /
  Analysis) replacing the 20-tab notebook; `FFDApp.NAV`, `show_view(cls)`; `TAB_ORDER` kept (flat)
  and `app.tabs` now lists the views built so far. Window title "FFOracle".
* `ffd/services/assets.py`: `AssetSource` (loaded FFData archives and/or a raw folder; the three
  image encodings ICP / PNG / `INP\0`+PNG).
* **Effect Player** (Graphics): `btlefc_sp.dat` browser (692 records with duration + layer
  kinds, filter), transport (step / play / loop / fps / scrub), draggable base / target objects,
  flip, background, per-layer hide / solo, inspector tabs *Layers* (per-frame visibility,
  blend, position, rotation, scale, colour), *KeyFrameParam* (decoded fields + raw 0xb4 bytes),
  *Draw stream* (the exact `keyframe.draw_ops` list, annotated per layer) and *Animation*
  (the btlanm record: animations, keys, loops, parts drawn this frame); PNG / contact-sheet
  export; frame cache + *Pre-render* for smooth playback. Backed by `ffd/effects/anime.py`
  (MtxAnmData), `ffd/effects/render.py` (software MtxGraphics3D) and `ffd/services/effects.py`.
  Known gaps: nested (kind-4) layers skipped, event layers ignored, variant colours, weapon /
  object-bound animation layers drawn as placeholders.

## Phase 2 — Data Browser (DONE, 0.12.0)

`ffd/services/tables.py` + `ffd/browser/tab.py`. One generic record browser over items, magic,
passive abilities, commands, jobs, monsters and shops: English names, chosen columns, filter
language, sort, JSON / CSV export; inspector with decoded fields + probed body-byte map, the
**engine struct** of the ARM-probed loaders, hex view, outgoing / incoming links with back
navigation, AP calculator (`progression.add_ap`).

Findings the byte maps surfaced (Android retail, 2026-09-28):

* `decode_magic_body` leaves body[1, 9–14, 30, 37–53] unsurfaced although `LoadMagicData`
  reads every byte (level, +0x1c / +0x1e, x3c, and the struct tail); the battle model's `Magic`
  struct leaves **+0x46…+0x57 (body[37–53]) unnamed** — nonzero in up to 228 spells. Next RE
  target for the magic record.
* `decode_item_body` leaves body[43–50] unsurfaced; the battle `Item` struct names only the
  first of the six modifier words (+0x4c…+0x56 from body[42–47]) and leaves +0x58…+0x5b
  (body[48–50]) unnamed. Item +0x22 / +0x24 (body[15–18]) are the decoder's `magic_alt3/4`.
* The battle `Monster` struct leaves the drop block (+0x3d…+0x43, body[47–52]) and the hand
  items (+0x4a…+0x4d, body[60–63]) unnamed although `decode_monster_body` names them — naming
  only, no unknowns.

Still to do here: damage preview (`ffd.battle.physical` / `magic` for a chosen attacker /
target), Mobile tables, retiring the old per-table tabs once the browser covers them.

## Phase 3 — Script Tools (DONE for battle scripts; events = browser + usage index)

`ffd/services/scripts.py` + `ffd/scripts_view/tab.py`. Battle scripts: named disassembly and a
stepper on the reference VM (`ffd.bsc.vm`) with editable host state. Field events: per-map
packet listing with semantic links, corpus usage index, jumps into the Data Browser and the
Effect Player. **No event stepper**: there is no general field-VM model yet (only the 0x25
effect lifecycle's `Script`); a stepper follows when the field VM is modelled.

## Phase 4 — Battle Sandbox (DONE: vector library + retail encounters)

`ffd/services/battle.py` + `ffd/sandbox/tab.py`. Every shipped conformance vector (150 whole
actions frame by frame, 850 routine calls) steps on the models with per-step BTLACT snapshots,
diffs against the previous step, unnamed changed bytes, call trace, RNG draws, a verdict
against the original's recorded outputs (all 1 000 match when stepped) and a hit / damage probe.

`ffd/services/encounter.py` + `ffd/sandbox/encounter_panel.py`: retail encounters — any
`form.bin` formation against a party built from boot data, run to victory / defeat on the
models (automatic or manual party input; monster AI = real script or the sandbox auto-attack
stand-in).

~~**Finding (2026-09-29): retail monster AI does not run in the models yet.**~~ **Resolved the
same day**: the whole-action BSC executor models every op (`ffd/battle/bsc_exec.py`, ARM kind
`ai`), so every retail monster script runs and all 1 887 formations play without a stop. Since
then the sandbox also runs BattleMain's screen tail (shakes draw RNG) and **the end phase**:
rewards, level-ups, job levels and learned entries through the ARM-verified progression models
(`Battle.overrides`), result windows tapped automatically; the status line shows "item window"
/ "battle over" / "GAME OVER". **Since 2026-09-29 (later)** a retail encounter runs through
BattleScene state 3 (the item window: drops into the session bag) and state 4 (`EndBattle`:
writeback, victory-only recovery, return mode) to `ModeChange` (`Encounter.returned`: 3 field,
1 title); gil and items are committed to `Encounter.economy` (ARM-verified shop models);
SetJobStatus is composed from its ARM-verified parts; job caps default to the new-game 3.

**Done (2026-09-29).** `ffd/battle/bsc_exec.py` models every op, verified by
`tools/action_oracle.py --kind ai` (random scripts from `tools/ai_gen.py`; ≈ 15 000 cases,
120 exported vectors) — `formats/battle_resolution.md` §8.11 lists what the oracle corrected.
Census with script AI (now the sandbox default), level-1 and level-50 parties, 6 000 frames:
**all 1 887** formations run through (victory, defeat, escape phase or still fighting). The
three monster scripts with `JOIN_PARTY` (80, 220, 577) find no free slot in the sandbox's full
party; a joining character would get a sandbox member (job 1, the party's mean level).

## Save Editor (DONE 2026-09-30)

`ffd/saves_view/tab.py`, in the Project group. It opens the original game's `save.bin` and lists the 16 slots with their summaries. The field tree is built lazily and edited by double-click; every change is validated and re-encoded through `ffd/formats/save_edit.py`. It also has a JSON view with apply, import and export, plus copy slot / mark empty and Save as / Save (with `.bak`). The codec is shared with `tools/save_edit.py`. The tab needs no game data.

## Tools group and the analyzer views (DONE 2026-10-12, 0.18.0)

`ffd/tools_view/`. Every command-line tool now runs from the window. **Tool Runner** (*Tools*): a
catalog (`catalog.py`; any new `tools/*.py` with a `__main__` block is discovered under *Other
tools*) whose forms are built from each tool's own `argparse` parser, read in a child process
with Unicorn / pyelftools stood in (`introspect.py`), so a new option needs no GUI change; values
become the argv in `forms.py`, runs stream through `runner.py`, requirements and the pip command
are in `deps.py`, the user's paths in `settings.py` (toolkit config). **FFSmith Bake** and
**OBB Pack / Extract** wrap `--bake-ffsmith`, `--pack-obb` and the extractor and read the result
back (manifest summary; pack compared file by file). Under *Analysis*: **Boot Data TOC**,
**Job Learn Tables**, **BSC Checks** and **Battle Census** — the tables call the tools' own
functions (`checks.tool_module`), the census reports run the tool. Principle 1 holds: the
views lay out what the tools and `ffd.*` compute. Left out: the two `mc_overrides` /
`cpk_to_mc` one-shots, and `ports.py` / `save_edit.py`, which have views already.

## Phase 5 — Hygiene

Split the monolith tabs (Sprite Converter, Maps, Animation) into view + service; delete
`ffd_toolkit_BACKUP.py`; move remaining parsing out of tab modules; one shared inspector widget
(hex + decoded fields) for every view.
