# Graphics workbench performance and usability audit

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-11-21. User decisions: preserve existing tabs, add balanced
inspection/editing/export controls, use bounded memory and disk caches. Tab
mergers are proposals only. Changes are under `[Unreleased]`; no version/schema
bump or game-data/engine behavior change is included.

## Coverage and measurements

**HIGH — measured locally:** the profiling tool constructs withdrawn Tk views
against the six surviving SPs and `Android/proper_obb`, and processes initial idle
callbacks. Measurements include catalog/selected-preview work. New thumbnails
continue filling incrementally after the catalog becomes usable; the old views
blocked on all image decoding and thumbnail widgets. These are local usability
latencies, not sustained playback-FPS or universal hardware guarantees. Disk-cache
state and concurrent desktop load affect the numbers.

| Action | Before | After |
|---|---:|---:|
| Characters: initial Mobile catalog | 4.31 s | 0.19 s |
| Characters: switch to Android | 14.17 s | 0.71 s |
| Battle Effects: initial Mobile catalog | 3.00 s | 0.42 s |
| Battle Effects: switch to Android | 7.83 s | 0.56 s |
| Tilesets: initial Mobile catalog | 14.02 s | 0.20 s |
| Monsters: switch to Android | 7.89 s | 0.48 s |
| Backgrounds: switch to Android | 1.44 s | 0.16 s |
| Animation: switch to Mobile | 1.98 s | 0.21 s |

The baseline Animation constructor returned almost empty in 49 ms: it did not
populate data on initial opening. The populated new Android view takes about
0.85 s; comparing those constructor numbers as a speedup would be misleading.
Effect Player startup remains a subsecond catalog operation; its relevant changes
are bounded playback memory, cancellation and avoiding redundant inspector work.

The five old galleries created roughly 121–3,023 Tk widgets each, depending on
source. The shared gallery now uses about 46–47 widgets plus at most 40 thumbnail
images on a page. Catalog entries retain all source/variant identities.

Fourteen views were profiled: Characters, Animation, Battle Effects, Effect Player,
Backgrounds, Tilesets, Monsters, Items, Abilities, Jobs, Text, Cross Reference,
Data Browser and Script Tools. The table-oriented views were generally already
fast, so their parsers/layouts were not rewritten. The existing full-workbench
smoke test constructs every registered view, including Maps, Ports, Sandbox,
Genealogy and Tools; this is a build check, not exhaustive functional testing of
every command in those views.

Raw timing files: `reports/gui_performance_baseline_2026-11-21.json` and
`reports/gui_performance_after_2026-11-21.json`. Reproduce from `Python/`:

```powershell
python tools/gui_performance_audit.py --out reports/gui_performance.json
python tools/gui_performance_audit.py --preview
```

The preview loads local test assets without restoring/saving user projects.

## Implemented changes

**HIGH — galleries (`services/graphics.py`, `gui_core/asset_gallery.py`):**
Characters, Battle Effects, Backgrounds, Tilesets and Monsters retain their
existing navigation entries, backed by one common browser implementation. Parsing
the Mobile image index does not render images. Compressed entries and GIF palette
variants use `mobile.images` rather than the older IC-only gallery path. Android
image loading supports raw ICP/INP/PNG entries and extracted PNGs.

- Search multiple terms, choose a source chapter and page through thumbnails.
  Images and labels occupy separate columns; wheel events are local to the view.
- Select a preview immediately on opening, retain a selection where possible,
  inspect source/pack/entry/palette counts, names and decoded dimensions/colors.
- Known character field identities come from each source's `chara_set`; job
  labels use boot tables and Android English names when available. A character
  name attached to a native job palette slot identifies the member palette index,
  not campaign availability or proof of a distinct character-specific body.
- Mobile-format OBB leftovers appear as their own source. Backgrounds can show
  composed `bganm` frame zero or raw `bg` sheets. Arbitrary animated-background
  timeline playback is not added by this change.
- Pin an image snapshot and compare it with another chapter/platform at native
  size. Equality reports exact RGBA equality at matching dimensions. It is not a
  palette/topology matching algorithm. Pinned copies survive platform switches.
- Export the selected image, a filtered page contact sheet, or a CSV catalog
  without decoding the entire catalog. CSV contains source/index metadata, not
  every image's expensive derived pixel statistics. Contact sheets cover one
  page; full-corpus extraction remains in the existing extraction tools.

**HIGH — correctness:** no gallery merges chapter records merely because IDs,
palette numbers and dimensions coincide. Monster references use canonical
`model_id`/`model_variant` (body 56–58) and each chapter's own boot table. They no
longer mistake the legacy `sprite_id` alias (level/book order) for the art ID or
show compatibility-wrapper zero stats as decoded values. All matching enemy
records are inspectable, including real HP, EXP, gil, AP, drop and steal fields,
plus raw body hex. Parser models themselves remain unchanged.

**HIGH — Animation:** the sheet catalog is lazy and searchable. Known member
field records come from boot section 19; standard 112×48 job sheets use Mobile
`btlanm` bank 0 record 1. Existing renderers preserve transforms, composed parts
and source geometry. Recorded durations and loop bounds are available, and native
key playback honors those loops/terminal keys. Tick rate remains a user control;
this is an inspection player, not a claim of full game-clock/scheduler emulation.
Unknown NPC/special-sheet ownership retains clearly exploratory cell slicing.
Frame PNG and up-to-128-key strip export use source pixels. Sheet viewing uses
integer nearest-neighbor scaling with scrollbars. Existing FFSmith object-override
authoring remains available.

**HIGH — shared viewer (`gui_core/image_panel.py`):** 1:1/integer fit, adjustable
background, source pixel/RGBA inspection, copy pixel, native PNG export, wheel/pan
and viewport-sized rendering. Zooming a large image no longer allocates its entire
16× raster as a Tk image. Tiny thumbnail/contact-sheet previews use nearest-neighbor
reduction; source-image and character-conversion exports do not resample their art.

**HIGH — lifecycle:** source notifications coalesce into an idle refresh. Managed
hidden views are marked dirty and refreshed on activation. Project load/clear no
longer explicitly trigger synchronous duplicate refreshes. Destroyed views
unsubscribe, including compatibility handling for older nested MapView setup.
Animation/effect playback pauses on hiding; long-running explicit analyses are
not cancelled simply by navigating away.

**HIGH — Effect Player:** layer rows update in place, and only the visible
inspector page is rebuilt. Redundant slider redraws are avoided. Pre-render runs
in one-frame event-loop slices with cancellation when hiding/changing source or
effect. It buffers only a memory-bounded prefix, not the whole duration at any
zoom. Effect texture/frame arrays and decoded images have bounded caches. Source
changes clear obsolete preview/inspector state. Native draw/evaluation models are
unchanged. Contact-sheet export now respects solo-layer selection.

## Cache controls and limits

**HIGH — implemented (`services/cache.py`):** each gallery's decoded images are
capped at 32 MiB / 64 entries; its in-memory thumbnails at 8 MiB / 160 entries;
only 40 page thumbnails own Tk photos at a time. Shared AssetSource image caches
and EffectSession float-texture/rendered-frame caches are each capped at 64 MiB
with count limits. A selected preview or pinned comparison is retained separately;
limits are per cache, not a hard ceiling on the whole Python process.

Disk indexes/thumbnails default to `Python/data/cache/graphics`, ignored by git.
They are capped at 256 MiB / 4,096 owned files, use a dedicated filename namespace,
and are replaceable artifacts. Mobile indexes are keyed by source content;
Android folder thumbnail keys include absolute path, size and nanosecond mtime.
Changing source bytes or file stat identities invalidates the relevant entries.
Corrupt index schemas/images are treated as cache misses. For external edits that
deliberately preserve size and timestamps, use Clear caches.

Each gallery has **Disk cache** and **Clear caches** controls. The checkbox is a
session setting, not a new project-format field. `FFORACLE_GUI_CACHE` can override
the cache directory. Cache-read/write failures do not prevent loading source art.
Clear removes only this cache's namespaced generated files, not arbitrary files
in a shared directory. Source packs and authored palette/build sidecars are not
changed by browsing or clearing caches.

## Redundancies and future consolidation proposals

| Existing overlap | Suggested future direction | Reason to preserve it for now |
|---|---|---|
| Items / Jobs / Abilities and Data Browser | Dedicated presets within Data Browser, retaining discoverable sidebar shortcuts | Familiar layouts and specialized controls differ; verify parity before removal. |
| Boot Data / Job Tables / BSC Checks / Battle Census and Tool Runner | Saved Tool Runner presets with links to reports | One-off forms are convenient; moving them should not hide capabilities. |
| Animation / Sprite Converter / Party Ports / Character Lab | Cross-view jumps and shared sheet selection before considering a merger | Inspection, mapping authoring, bulk job ports and palette experiments are distinct tasks. |
| Battle Effects gallery and Effect Player | Clarify texture-versus-timeline naming and link selections by proven references | One inspects image packs; the other evaluates complete effects. They are complementary. |
| Repeated chapter images | Optional exact-content grouping with all source aliases retained | Matching IDs/dimensions is not identity; grouping must never lose chapter evidence. |

No tabs were removed or merged. No new dependency was introduced.

## Validation and limits

**HIGH — checks completed:** 55 tests pass across `test_graphics_workbench`,
`test_effect_player`, `test_character_recolor`, `test_data_browser` and
`test_mobile_field_chara`; one opt-in live-JVM case is skipped. The Effect Player
suite includes the all-40-view workbench build smoke check and native-effect
evaluation/scrubbing regressions. New GUI interaction checks exercise native
animation PNG export, pause-on-hide, effect-inspector selection, cancelled
pre-render, cross-platform pinned comparison, CSV and page-sheet export. Cache
tests cover byte/count limits, recency, corrupt/changed sources, unrelated-file
preservation and no eager gallery decoding. Compile checks and `git diff --check`
pass. A live Windows visual review covered gallery selection/search; it caught the
thumbnail/label overlap corrected by separate image/text columns.

This does not establish exhaustive testing of every menu operation, every
animation's original in-game speed, or sustained effect-render performance for
every record/zoom. Very expensive software-rasterized frames can still take time;
the changes bound their cache memory and avoid repeated UI work rather than
altering the verified drawing models. Native NPC/special-sheet ownership and
complete effect image-to-record usage navigation remain future work.
