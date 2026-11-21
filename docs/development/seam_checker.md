# Map seam checker and tile correspondences

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: **2026-11-05**. Implementation: `ffd/maps/seam_analysis.py`,
`ffd/maps/seam_checker.py`, and Maps toolbar/overlay hooks in `maps/tab.py`.
This is a read-only reconstruction aid, not a new engine-format discovery.

**Method follow-up:** [interior checks and broader validation](reconstruction_method.md)
add **Interior differences only**, event-pattern evidence labels and a static
all-context draft audit. The broader MC17 test finds two new boundary patterns
outside the earlier matched sample, so the global draft remains uninstalled.

**Follow-up:** [Reconstruction evidence across matching maps](seam_reconstruction.md)
adds **Combine exported reviews…**, with duplicate/layout accounting, native
donor agreement, conflict retention and protection of existing authored edits.

## Using the checker

Open **World → Maps → Seam checker…** after loading Mobile and Android assets.

1. **Find matching layouts** indexes equal-sized maps. Choose **Current map** or
   **All matching maps**. Turn off **Include layer-only matches** to retain only
   full-map repetition candidates and independently reviewed layer pairs.
2. Select a pair explicitly. The list retains competing chapter occurrences;
   no candidate is silently selected or promoted to a saved map link.
3. Choose **Analyze selected pair**. The mixed Android view selects that Android
   map to capture its real routing and port snapshot. Enable the selected Android
   layer if it is hidden. Native Mobile comparisons belong to the pair selected
   in this dialog, independently of the Mobile tab's navigation selection.
4. **Suspected seams** lists boundary patterns, excess contrast and occurrence
   counts. Select one to compare adjacent native Mobile, native Android and
   current-port crops. Magenta marks the tested boundary in the crop previews.
5. **Tile correspondences / donor origins** lists the expected Mobile chapter,
   CPK, palette and source cell beside the Android MC, variant and destination
   cell. Details identify the current port's actual contributors, remaps, flips,
   custom palettes, Android fill and color adaptation. Matching source geometry
   does not imply matching colors or verified historical identity.
   Map and sheet coordinates are zero-based `(column, row)`.
6. **Locate / next occurrence** visits each listed map coordinate and highlights
   its boundary. **Inspect port tile** opens the existing tile inspector. Its
   cross-platform markers retain the existing independent-review requirements;
   exploratory layout candidates do not change those requirements.
7. **Copy details** copies selected-row text. **Export report…** writes an
   explicitly requested JSON review with all correspondences, provenance,
   suspected seams, conflicting witnesses and unreviewed remap suggestions.

Source/recipe refresh invalidates results. Temporary routing changes are checked
before locating or exporting a result for the displayed map. Closing the checker
removes its boundary marker. Canvas highlights never alter saved PNGs or assets.

## What matching layout means

**HIGH — implementation policy:** native map readers supply the tile planes.
Maps must have equal dimensions. A repetition match requires the same pattern of
repeated words under consistent renumbering, including zero-word positions.
Full-map candidates preserve active plane indices and consistent labels across
all active planes; unused trailing planes do not create a difference. Layer-only
candidates compare explicitly listed planes. To reject flat filler and all-unique
planes, automatic candidates require at least four nonzero word types, two
repeated types and four repeated positions beyond their first occurrences.

**MEDIUM — interpretation:** this is strong structural evidence for an aligned
comparison, not proof that two rooms are historically identical or that their
tiles depict equivalent material. Identical repetition can occur by coincidence.
Candidates require explicit selection and remain labeled unconfirmed. Numeric map
IDs, equal dimensions alone and existing tileset matches never establish layout
alignment. Independently reviewed alignments require both current map hashes and
the existing confirmed, independent layer manifest. No other layer inherits that
review. Mismatched dimensions and unaligned layers cannot be analyzed.

## Seam score

**HIGH — implementation:** the checker examines right/down neighbors on the
selected tile plane, without wrapping across map rows. Mobile pixels scale by
integer nearest neighbor to the 32-pixel comparison grid. Edge contrast is the
mean absolute jump in premultiplied RGB plus alpha across the boundary, on a
0–100 scale. Hidden RGB in transparent pixels contributes no color contrast.

`excess = port contrast − max(native Mobile contrast, native Android contrast)`

The default threshold is **8 points**, an absolute difference on that scale.
The comparison suppresses sharp boundaries already present in either native
baseline. Temporary MC overrides affect the port destination, while the Android
baseline retains its pre-override sheet. Missing reference crops are counted as
skipped, not treated as zero contrast. Detected animated chips are excluded by
default; an explicit checkbox allows static inspection of them. Missing animation
metadata stays labeled unknown rather than verified static.

**MEDIUM — interpretation:** a high score is a suspected extra discontinuity,
not a confirmed seam. Palette changes, alpha gaps, wrong donors and Android fill
joins can all contribute. Low scores do not prove that a tile is correct. Interior
art changes, multi-layer composites, filtering and live animation need separate
review/in-game validation. The correspondence table remains useful when no seam
passes the threshold.

## Reconstruction reports and preservation

**HIGH:** schema `fforacle-seam-review-v1` retains map keys/hashes, plane indices,
dimensions, alignment evidence, threshold, temporary overrides, native/source
palette fallbacks, crop hashes, current conversion provenance and all map
occurrences. Report fractions use 0–1; the UI displays points/percentages on 0–100.
Destination cells with competing Mobile source witnesses are marked conflicting;
they supply no remap proposal. Missing/transparent or detected animated native
donors also supply no proposal. Other proposals explicitly have `reviewed: false`
and retain source chapter/CPK/palette/cell coordinates.

The checker never changes `cpk_to_mc*`, `custom_palettes.json`, map choices,
genealogy confirmations, native maps or game assets. Exported proposals are
review evidence, not automatically merged recipes. Recipe target/sharing guards
continue to apply if a reviewer later authors a repair.

## Native checks and continuation notes

**HIGH — local snapshot:** six Mobile dumps and the Android assets produce 564
candidate/reviewed layer pairings: 327 full-map repetition, 235 layer-only and two
independently reviewed. These counts include duplicate chapter occurrences.
Analyzing one available Mobile candidate per Android full-layout map/layer gives
219 samples; 24 have flags at the default threshold, comprising 92 distinct
boundary patterns. Those flags remain **MEDIUM** evidence for visual review.

One useful candidate is Android `mpkh0/pack1/map606` versus Chapter1 `mpk1/map606`.
At map cell `(3,3)`, a blank current `mc17_0` cell `(6,15)` has a coordinate
witness at native Mobile CPK17 cell `(7,7)`, palette 0. Its right-hand neighbor is
part of the same boundary example. The candidate supplies a reconstruction lead;
it has not been installed as a repair or independently confirmed as room identity.
Artifacts: workspace `reports/seam_checker_2026-11-05/`, outside the Python repo.

For Opus/continuation: pure discovery/scoring and JSON construction live in
`seam_analysis.py`; modeless UI, asynchronous workers and export in
`seam_checker.py`. Reuse the actual captured renderer routing and tile traces;
do not infer donor identity from MC/CPK numbers. Keep exploratory candidate
coordinates separate from `CounterpartIndex.aligned_layer` confirmations. Tests:
`tests/test_seam_checker.py`, plus existing Maps/inspector/port checks.

**HIGH — validation:** 22 focused seam-checker tests cover layout renumbering,
repeated/filler rejection, absent planes, source hashes, palette/donor provenance,
conflicting witnesses, native sharp boundaries, alpha, animations, temporary MC
overrides, JSON export, stale routing and Tk window/overlay behavior. The combined
Maps, tileset-matching/review, map-draw and ports run passed 165 tests with one
skip. All six existing local sidecar hashes remained unchanged. Native checks
exercise parsing, production rendering and GUI components; no in-game run or
desktop screenshot review is claimed.
