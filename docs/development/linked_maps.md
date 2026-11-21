# Linked Maps views

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-11-05. Implements the requested three Maps presentations.
No native map format, oracle vectors, asset blobs or tileset mapping files change.

**Follow-up 2026-11-05:** [Seam checker and tile correspondences](seam_checker.md)
adds read-only comparison of equal-sized, structurally matching maps/layers,
with native donor origins and extra edge-contrast review. Exploratory layout
candidates do not become saved navigation choices or confirmed alignments.

## Using the views

Open World → Maps. The notebook contains Android, Mobile, and Android with Mobile
tilesets. Standard notebook keyboard traversal is enabled. Each view retains its
selection, search, zoom, pan, layer visibility and diagnostic options. Hidden
views render a newly linked selection only when opened; switching back to an
already rendered map does not reload it or reset the viewport.

Link map selection is enabled initially. The two Android tabs use the same exact
group/pack/map key. Mobile follows only an independently reviewed pair or your
explicit navigation choice. Turn linking off to browse all three independently.
Search accepts multiple terms over the map's full identity, location name where
available, chapter and dimensions. A search does not discard the displayed map;
following a linked map clears a filter only if needed to reveal the target row.

Match Mobile ↔ Android opens a searchable counterpart picker. Event and repetition
layout candidates include evidence labels and retain all alternatives. Nothing is
selected by default. Browse all maps includes records without automatic evidence.
Link selected map opens the selected counterpart. Uncheck Remember this pair for
a session-only choice; leave it checked to save a source-bound navigation choice.
No file is written just by opening Maps or generating candidates.

The status line distinguishes candidates, reviewed pairs, saved choices and
session choices. Reviewed room identity does not imply full plane/spatial
alignment: the existing Chapter5 map-2000/2001 reviews have limited layer-1
alignment. There is no automatic camera/coordinate synchronization across
platforms. Each native presentation keeps its pixel scale (16px Mobile, 32px
Android); image scaling remains integer nearest-neighbor.

## Identity and candidates

**HIGH — implementation (`ffd/maps/linking.py`):** Mobile indexed keys include
actual source filename stem, MPK pack number and map ID. Android keys include
story-bank group, pack and map ID. Repeated numeric IDs remain distinct. Mobile
collection retains indexed IDs and actual pack numbers; sparse pack filenames
are not assigned an ordinal from a sorted filename list. Unindexed Mobile scans
retain offset identities and are not automatically treated as indexed maps.

The catalogue reuses existing Mobile map readers and the ARM-verified
`ffd.field.map_header.load_map_info` reader. Its Android view adapter converts
native little-endian tile words into the existing renderer's tuples, retaining
absent plane indices. This includes valid small maps the older browser rejected
before reaching its engine-reader path. Native decoder contracts are unchanged;
older extraction collection paths are not rewritten by this UI adapter.

**HIGH — candidate policy:** a background worker reuses genealogy's checked
event capture/signature and map-context readers/layout signature. Nonempty
event-control/packet patterns and nontrivial tile-repetition layouts propose
matches; equal map numbers or dimensions alone never do. Even a unique automatic
candidate requires your explicit choice. Source reloads invalidate pending worker
results; only the current generation can populate the UI. Optional analysis
failure leaves native browsing and manual pairing available.

**MEDIUM — identity evidence:** event-pattern equality is byte/control evidence,
not proof of equivalent execution or historical identity. Repetition layout is
also only a proposal. Neither supplies missing pixels or becomes a tileset mapping.

**HIGH — reviewed links:** the existing portable manifest
`docs/development/evidence/tileset_genealogy_chapter5_2000_2001.json` supplies the
two reviewed room pairs. Both source-record hashes must match the loaded maps
before these links are followed. Several equally preferred choices remain
ambiguous, including reverse links to multiple Mobile chapter occurrences.

## Remembered choices

`Python/data/map_view_pairs.json` is an optional version-1 JSON object:

```json
{
  "version": 1,
  "pairs": [{
    "mobile": "mobile/ChapterA/mpk/0/map/7",
    "android": "android/mpkh/2/pack/0/map/99",
    "mobile_sha256": "<actual record hash>",
    "android_sha256": "<actual record hash>",
    "kind": "navigation_choice"
  }]
}
```

This example is illustrative. A remembered choice belongs to those exact source
records, so changed sources cannot silently reuse it. It is not a `confirmed`
genealogy manifest and no analyzer consumes it. Saving preserves unrelated
choices and unknown document metadata and uses a temporary file + replacement.
Corrupt/unsupported saved files are not overwritten. Session-only choices are
kept separately so saving another pair later does not accidentally persist them.

## Validation and scope

Thirty focused tests in `tests/test_map_linking.py` cover catalogue identity,
original layer indices, stale hashes, ambiguous/unique candidates, explicit
confirmation, persistence/corrupt files, independent views, search, linked and
unlinked selection, viewport retention, the candidate dialog, optional analysis
failure and Mobile layer toggles. Widget checks instantiate real Tk components
and use temporary pair files. Existing tileset, porting and map-draw checks are
also run; no new dependency is needed.

Final relevant-suite result: 30 Maps linking tests, 362 tileset/genealogy tests,
13 map-draw tests and 23 porting tests; **426 passed, two skipped**. The final
syntax and whitespace checks also pass. Existing local navigation-choice data
found during the session is preserved, not regenerated or promoted to reviewed
evidence.

**HIGH — real-asset checks:** all six available Mobile scratchpads produce 686
Mobile and 1,679 Android browser records, with zero catalogue/index warnings.
Before applying remembered navigation choices, there are candidates for 293 Mobile records in this collection, including the
two reviewed pairs; the remaining records can be paired manually. Candidate
availability is not a map-identity success rate. The event/layout index builds
in approximately 2.4 seconds on this machine, separately from catalogue/UI work.

The reviewed Chapter5 map 2001 follows the correct complete key in all three
views and renders at Android 480×640, Mobile 240×320 and substituted 480×640.
All three actual renderer outputs were inspected. Raw maps, source artwork,
tileset mappings and the reviewed manifest remain unchanged. No map-pair file
was automatically created. Local verification artifacts are outside the repo at
`reports/maps_tabs_2026-11-04/` in the workspace root.

Desktop screenshot inspection was attempted through the computer-use skill, but
the app-access approval timed out. The separate preview was not used to modify
the user's running FFOracle session. Automated widget and actual-render checks
provide the interface/renderer verification; this is not an in-game test.

Opus handoff: the main additions are `maps/linking.py` and the three-view
container in `maps/tab.py`. The existing map view remains `MapView`. ExtractTab
retains its existing rendering defaults, with an optional Mobile layer visibility
mask and renderer-context capture. The [linked tile inspector](tile_inspector.md), added 2026-11-05, now
shows cell provenance and safe cross-view highlights. [Coverage review and recipe
settings](tileset_review.md), added 2026-11-05, provide default gap overlays,
explicit sharing and optional palette adaptation. Automatic seam repair remains future work.
