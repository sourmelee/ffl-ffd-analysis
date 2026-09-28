# FFOracle workbench overhaul (2026-09-28)

**Decision (Jack, 2026-09-28):** restructure, keep Tk. Stay on Tkinter + Pillow (plus NumPy for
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

## Phase 1 — shell + Effect Player (DONE, [Unreleased])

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

## Phase 2 — Data browsers

One generic *record browser* view (table + filter + inspector with every decoded field, raw
offset, hex, cross-references) instantiated per table: items, magic, abilities, commands,
monsters (drop / steal / AI script link), jobs (learn tables), shops. Replaces the per-table
tabs' ad-hoc layouts. Calculators: AP → job level, job-level → abilities, damage preview
(`ffd.battle.physical` / `magic`) for a chosen attacker / target.

## Phase 3 — Script tools

* Event-script viewer with semantic decoding (opcode names + operands resolved to maps, items,
  messages, effects — 0x25 links into the Effect Player) and a stepper driving
  `ffd.effects.lifecycle.Script` / the field VM models where they exist.
* `bsc.dat` viewer/stepper on `ffd.bsc` (disassembly, branch graph, census links).

## Phase 4 — Battle sandbox

Pick a formation + party, run `ffd.battle` frame by frame (scheduler, actions, reactions,
escape), inspect BTLACT / MEMBER_STATUS bytes, RNG draws, the resolved target lists, and replay
`fforacle.battle.action/1` vectors visually.

## Phase 5 — Hygiene

Split the monolith tabs (Sprite Converter, Maps, Animation) into view + service; delete
`ffd_toolkit_BACKUP.py`; move remaining parsing out of tab modules; one shared inspector widget
(hex + decoded fields) for every view.
