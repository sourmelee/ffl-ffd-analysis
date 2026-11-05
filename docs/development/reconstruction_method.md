# Strengthening Mobile-to-Android reconstruction

Audit snapshot: **2026-11-05**. Follow-up to [cross-map reconstruction](seam_reconstruction.md).
**HIGH** labels denote implemented/tested behavior or native byte/pixel checks;
**MEDIUM** denotes a visual or identity interpretation. No global repair is installed.

## The broader check changed the conclusion

The MC17 draft's earlier result remains valid for its matched-map sample:
112 of 115 distinct flagged boundaries removed, without new flags under the
two-native-baseline test. That is **HIGH** evidence about that sample, not a
global suitability claim.

**HIGH — all affected records:** the additional audit visits 114 Android map
records, 171 uses of changed tiles, and 675 adjacent boundaries. These reduce to
28 distinct graphical boundary patterns. Twelve patterns have exactly the same
tested tile graphics as the matched-map sample; graphic equivalence is not a new
historical confirmation. Clear-word neighbors are included. No comparison
reference is missing in this particular census.

Using an Android-only baseline where a Mobile counterpart is unavailable finds
two new static boundary patterns across four records:

| Record | Plane / boundary origin | Neighbor relationship |
|---|---|---|
| `mpkh6/pack3/map1602` | 0 / `(7,13)`, down | clear word → tile 246 |
| `mpkh6/pack3/map1612` | 0 / `(7,13)`, down | clear word → tile 246 |
| `mpkh8/pack3/map1138` | 0 / `(1,15)`, down | tile 248 → tile 247 |
| `mpkh11/pack5/map2416` | 0 / `(1,14)`, down | tile 248 → tile 247 |

The four cases were also rendered with all four map tile planes composited.
Extra edge contrast remains about 18.8 points in the first two records and 8.9
in the other two. These are **MEDIUM** visual-review flags, not proof of an
in-game defect. The Android-only test is different from the earlier test that
also had a native Mobile baseline; their scores should not be conflated.

**HIGH — assembly coverage:** tile 248 has visible Android artwork but remains
transparent in the port and the two-cell draft. It occurs twice next to the
changed cells in this audit. Filling only the lower neighbor can expose a new
join. The clear-word cases also show that the donor's top edge is brighter than
Android's version. **MEDIUM:** this needs review as a family of related variants,
not just two independent holes. Clearing flags by smoothing them would not
establish a correct Mobile reconstruction.

## Improvements implemented

### Interior checks in the seam checker

**HIGH:** every correspondence now compares native Mobile and port crops on a
16×16 nearest-neighbor grid, retaining alpha. The versioned diagnostic
`rgba16-color-partition-ari-v1` reports visible-pixel equality, alpha difference,
local color-boundary disagreement and spatial color-partition disagreement. The
last uses adjusted Rand agreement over color groups; it needs no new dependency.
A bijective palette recoloring preserves the spatial partition. Hidden RGB under
zero alpha is ignored. Flat and nearly all-unique-color tiles are labeled as
low-information rather than supplying false shape confidence.

**Interior differences only** filters the correspondence table. Details retain
the current contributors and authored color adaptations. The default interior
review triggers at alpha difference >2 points, or an informative color-boundary
difference >10 points / partition disagreement >15 points. A synthetic wrong tile
with identical outer edges escapes the seam score but is caught by the interior
test. These thresholds are review heuristics, not calibrated probabilities.
Intentional palette merging can also trigger them; no repair is automatic.

### Independent evidence stays separate

**HIGH:** pairing rows and exports now show nonempty native event-pattern
agreement, difference or unavailability, independently of tile repetition and
pixel matching. Combined reviews count layout contexts containing event
agreement separately from the total. Such categories can overlap across story
occurrences; they are not independent room counts or probability estimates.

For the 329 current pair reviews, 171 have event-pattern agreement and 158 have
different patterns. Of the eleven contexts supporting `mc17_0 (6,15)`, five have
agreement and six have differences; the corresponding counts for `(7,15)` are
seven and three. **MEDIUM:** agreement strengthens a pairing, while differences
may reflect changed story events in the same room. Neither condition alone
confirms or refutes historical identity. Existing reviewed manifests retain their
separate hash-bound status.

### All-context draft audit and export fidelity

**HIGH:** `ffd/maps/repair_audit.py` checks supplied real-renderer contexts against
before/draft/Android providers. It preserves all map occurrences, collapses only
byte-equivalent rendered boundary graphics, includes clear neighbors and reports
adjacent Android art still missing from the port. It does not invent a Mobile
counterpart. Current artifacts are in workspace `reports/method_review_2026-11-05/`.

The unchanged MC17 draft was also round-tripped through the actual ICP encoder
and decoder using the retail metadata: filter byte 1, logical/canvas size 512×512.
Visible RGBA pixels and alpha are preserved exactly. This excludes an encoding
loss for this draft; it does not validate engine filtering or live animation.

## What should improve next

1. **Confirm room/plane anchors independently.** Use event controls, entrances,
   landmarks and reviewed source-bound alignment. Keep structural candidates
   useful for exploration without treating them as established identity.
2. **Reconstruct related variants as an assembly.** Review MC17 tiles 246–248
   together, preserving top-edge/shadow constraints and complete neighboring art.
   If Android needs newly authored variants derived from Mobile pieces, label
   those separately from recovered native artwork and test every use.
3. **Freeze discovery and validation before donor selection.** Reserve genuinely
   different room/layout families. Do not count chapter copies, near-identical
   room variants or repeated exports as new evidence. The current retrospective
   split is a stress check, not blind validation. A frozen additional check of
   the previously unexamined layer-only candidates found no eligible *new*
   layout contexts for 246/247 or adjacent tile 248 after excluding discovery
   fingerprints; it provides no additional positive confirmation.
4. **Calibrate against known wrong alternatives.** Include wrong interiors with
   matching edges, palette-only recolors, missing alpha and deliberately incorrect
   map pairs. Measure false positives/negatives rather than just fewer flags.
5. **Validate full scenes and runtime behavior.** Tile-plane metrics are not a
   full rendering oracle. Check layered composites, animation phases, palette
   transitions, export round trips and original-game filtering/in-game appearance.

The best next asset step is a source-supported MC17 assembly proposal, with the
four new contexts included as validation cases, rather than globally installing
the existing two-copy draft. Native source uncertainty and authored adaptations
must remain explicit. Existing MC13 forced-Android edits and all saved sidecars
are preserved.

## Artifacts and maintenance

`reports/method_review_2026-11-05/` contains updated pair/combined reports,
`all_affected_maps_audit.json`, `summary.json`, isolated-edge and full-composite
images/checks, the frozen additional validation plan/results, and the ICP
round-trip check. These are outside the Python repo. No asset, recipe, map choice
or genealogy confirmation has been changed.

Implementation: `tile_quality.py`, `repair_audit.py`, plus additive seam/evidence
fields and UI hooks. Tests: `test_tile_quality.py`, `test_repair_audit.py` and the
existing seam/reconstruction/Maps/port suites. Claims cover native static tool
rendering and encoding, not a live game run or screenshot-driven desktop test.

**HIGH — verification:** the relevant suite passed **192 tests, one skipped**.
All six existing local sidecar hashes remained unchanged. Missing interior
references display as unavailable, not as a numerical zero-error measurement.
