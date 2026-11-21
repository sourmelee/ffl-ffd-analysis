# Reconstruction evidence across matching maps

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: **2026-11-05**. Follow-up to the [seam checker](seam_checker.md).
Implementation: `ffd/maps/reconstruction_review.py`; crop metadata additions in
`seam_analysis.py`. Native game formats, saved mappings and recipes are unchanged.

**Broader validation:** the [method review](reconstruction_method.md) qualifies
the positive matched-sample result below: an all-affected-record audit finds two
new boundary patterns in four records and identifies missing adjacent tile 248.
The two-copy MC17 draft is not yet a globally validated reconstruction.

## Combining evidence

**HIGH — implementation:** **Maps → Seam checker… → Combine exported reviews…**
accepts seam-review JSON files or JSONL collections. It checks loaded map keys,
record hashes, dimensions, layer/layout fingerprints, native/Android/current-port
crop hashes and current converter history/warnings before displaying combined
evidence. Export repeats those checks. A source map staying unchanged does not
allow changed graphics or authored cell operations to pass as the same snapshot.

The table retains every destination, native donor origin, source palette and
coordinate witness. Different native donor pixels and inconsistent port snapshots
remain conflicts. Identical donor pixels may have several chapter/CPK origins;
those origins are retained instead of selecting one by chapter number.
Use the filter to search destinations, donor chapters/CPKs, status or blocking
reasons in a large combined review.

Repeated exports do not create corroboration. Repeated chapter dumps with the
same repetition fingerprint/dimensions count as one layout context. A consistent
gap proposal requires one native pixel content across at least two distinct
layout contexts, a visible Android reference, a visible native donor and a
transparent current port cell. Animation/unknown metadata, per-pair conflicts,
authored remaps, forced Android operations and converter warnings block proposals.
An unavailable whole port tile is left for review rather than called healthy.

**MEDIUM — interpretation:** these are consistent coordinate hypotheses, not
independent historical room confirmations. The combined export always retains
`reviewed: false`, all alternatives, reasons for blocking and map-cell witnesses.
The window never installs remaps or changes a saved recipe.

**HIGH — report compatibility:** new seam exports include `layout_signature`,
`crop_visible`, and `crop_fingerprint: rgba-transparent-rgb-zero-v1`. Hidden RGB
under alpha zero is normalized before hashing. Earlier exports lacking this
fingerprint/layout metadata are counted as skipped; analyze/export those pairs
again to include them. The combined schema is
`fforacle-reconstruction-review-v1`. These are tool reports, not game formats.

## Native findings and isolated draft

**HIGH — local snapshot:** the follow-up reanalyzed all 327 full-map layer
candidates plus two independently reviewed layers: 329 pair reviews, rather than
the earlier one-candidate-per-Android-layer sample. The combined result has two
consistent gap proposals:

| Android destination | Native donor | Distinct layout contexts |
|---|---|---:|
| `mc17_0`, cell `(6,15)` / tile 246 | CPK17 cell `(7,7)` / tile 119, palette 0 | 11 |
| `mc17_0`, cell `(7,15)` / tile 247 | CPK17 cell `(7,7)` / tile 119, palette 0 | 10 |

The donor raster is byte-identical in the available ChapterOnline, Chapter1,
Chapter4 and Chapter5 CPK17 sheets. The active conversion uses Chapter4 CPK17,
palette 0, without a saved build. The isolated draft therefore copies from its
primary Mobile sheet, preserving colors and avoiding a borrowed-source palette.
Only the two previously transparent output cells change. No Android fill or
palette adaptation is enabled. All coordinates are zero-based `(column,row)`.

**HIGH — draft checks:** across the matching-map sample, those copies remove
112 of 115 distinct flagged boundary locations, leaving three and introducing
zero new threshold-crossing flags. Counts are deduplicated by Android map record,
layer, direction and coordinates. Across the 329 pair reviews, the pattern count
falls from 130 to two; those pattern counts include repeated chapter evidence.
The source-supported visual interpretation remains **MEDIUM**.

A global `mc17_0` sheet change would affect 171 tile uses across 114 Android map
records using default saved routing. These include repeated story-bank records,
not 114 independently reviewed locations. Matching-layout evidence covers only
part of that broader scope. The draft is **not installed**; the live Maps view
continues to highlight existing gaps until a repair is deliberately authored.

**HIGH — protected edit:** a third initially interesting transparent cell,
`mc13_0 (3,4)`, already has a saved **Forced Android cell** operation. The Android
reference is also transparent. It is classified as transparent in Android and
the port, and cannot become a reconstruction proposal. The Chapter4 `mc13_0`
recipe, palette and other authored edits remain unchanged.

## Artifacts and handoff

Workspace `reports/seam_reconstruction_2026-11-05/` (outside the Python repo):

- `pair_reports.jsonl`: all 329 current exports; can be selected in **Combine
  exported reviews…** when the corresponding sources are loaded.
- `combined_review.json`: combined donor agreement, conflicts and blockers.
- `DRAFT_mc17_0_cell_map.json`: isolated, source-scoped converter specification;
  not merged into `custom_palettes.json`.
- `map606_detail.png`, `map606_before.png`, `map606_draft.png`: native-coordinate
  before/draft previews of the first useful example.
- `mc17_before.png`, `mc17_draft.png`, `draft_verification.json`: sheet differences,
  full affected-record census, pair checks and unchanged saved-data hashes.

For Opus/continuation: preserve the existing MC13 forced-Android edit. A later
MC17 repair should merge only the two explicit destination cells, retain source
scope and palette behavior, and record that the evidence is layout-based rather
than genealogy confirmation. The current draft does not change other variants.
Tests are in `tests/test_reconstruction_review.py` and the existing seam/Maps
suite; source reload and graphics/edit changes invalidate imported evidence.

**HIGH — verification:** all 329 native exported pair snapshots passed current
source, layout, graphic and authored-operation validation. Thirteen focused
cross-map tests cover duplicate accounting, conflicting donors/snapshots,
protected edits, transparent references, stale graphics and the combined window.
The complete relevant regression run passed **178 tests, one skipped**. All six
existing local sidecar hashes remain unchanged. Draft validation is native
converter/map-renderer verification, not an in-game run.
