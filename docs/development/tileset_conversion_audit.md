# Mobile tileset expansion and approved recipe audit

[Documentation home](../README.md) · [Development index](README.md) · [Tileset recipes](tileset_recipes.md)

Snapshot **2026-11-21**. This pass used the 171 tilesets in the unified graphics
review, six Mobile scratchpads and the decoded Android base. The audit parsed
1,679 Android map records and inspected tile references and chip animation frame
runs. Map and texture evidence are specific to these inputs.

| Result | Targets |
| --- | ---: |
| Previously approved recipes replayed | 28 |
| New approved recipes | 54 |
| Approved catalog after this pass | 82 |
| Approved sheets with every occupied cell covered | 56 |
| Disabled candidate recipes available for review | 68 |
| Targets without a sufficiently grounded recipe in this pass | 21 |

The earlier preview, current recipe and any remaining gaps can be compared in
the local copy of the review gallery. The source gallery is kept as the dated
snapshot. The new data files contain source identities, hashes, palette mappings
and tile instructions. Rendering requires the supplied game files.

## Geometry and palettes

- Use native Mobile colors when a suitable native variant exists. For example,
  `mc24_2` uses Chapter 5 CPK24 palette 2 and `mc56_1` uses the Gladiator Hall
  CPK56 palette 1. The native variants are tied to their source sheet hashes.
- Fit RGB palettes only for explicit target variants. The new fits include
  `mc13_2`, `mc37_2`, `mc51_1`, `mc51_2`, `mc52_1` and `mc52_2`.
  The recipe maps visible Mobile RGB values using corresponding Android base and
  variant regions. It retains the Mobile artwork and alpha. Other fitted
  candidates remain disabled pending visual and map review.
- Use the shared forest tall-grass rule for compatible layouts. Android cells
  66 and 83 receive Mobile cells 53 and 54. Every layout declares its donor and
  preserves that donor's palette. The rule runs before explicit cell edits.
  The eight earlier layouts that used this pair and the new compatible
  forest recipes now use the same rule. Unrelated sheets keep their own layout.
  [Geometry rules](../../data/tileset_geometry_rules.json)
- Use full-sheet RGBA identity to reuse a reviewed layout for exact Android
  aliases. For example, `mc35_0` shares the Android image of `mc54_0`, and
  `mc70_0` and `mc70_1` use the reviewed `mc13_3` and `mc13_4` counterparts.
  The donor output is also hash checked. Different existing Mobile recipes for
  the same Android image remain available. For `mc71_0`, the approved
  phase-matched `mc25_3` layout covers all occupied cells and has the same
  34 geometric chip-frame runs.
- `mc38_0` now uses the native Chapter 4 CPK38 source. The older automatic
  candidate chose CPK14 and missed most of the sheet's distinct camp art.
  All 41 cells reached by the inspected `mc38_0` map record are covered.
  The other palette variants have referenced gaps and remain in review.

Confidence is **HIGH** for hash-bound replay, exact Android aliases, encoded
pixel checks and observed reference counts. Confidence is **MEDIUM** for
visually fitted variants and proposed material correspondences. Candidate
layouts can contain identified native material alongside unresolved geometry.

## Discrepancies in previously approved recipes

The baseline had **31 occupied cells across 10 sheets** that relied on Android
backfill. The current catalog defaults to visible Mobile gaps. Backfill is an
explicit hybrid export option.

| Target | Finding and action |
| --- | --- |
| `mc13_3` cell 69 | The old layout cleared the cell. Four indexed Android map records reach it. Removed the clear so the verified Mobile recipe supplies the solid backing cell, as in the companion sunset layout. |
| `mc58_0` cell 69 | The native CPK24 cell is transparent. The paired forest layouts use a solid Mobile backing from Chapter 4 CPK13. Reused that donor. Cell 6 remains open. |
| `mc0_2` cell 220 and `mc1_2` cells 28-29 | Android record `11:1:1` uses all three cells. See the world-map mapping and settlement decisions below. |
| `mc19_0` cell 142 | Android adds a stair cap where the corresponding Mobile maps show a dark landing. See the placement checks below. |
| `mc49_2` lava cycles | Map correspondences at 208, 211, 214 and 217 point to the Mobile donors already used by the recipe. Its seven remaining gaps were outside the observed map and frame references. |
| `mc32_1` cell 70 | Map alignment points to Mobile cell 35. The approved art at 70 has the same visible pixels as that donor. |
| `mc12_1`, `mc12_2`, `mc25_1`, `mc59_0` | The local audit identifies the remaining uncovered ledges, shore and ship cells. No inspected map or geometric chip frame reached those cells. |

The expansion pass left **122 unfilled cells in 26 approved sheets**, including
four reached by the indexed corpus. Most gaps came from extending coverage
to additional sheets.

## Follow-up on empty cells, relocated tiles and map layers

The exact Android variant supplies the occupancy mask for each replacement
sheet. A cell with zero alpha throughout is cleared after Mobile geometry,
palette handling and optional backfill. An occupied cell can still be missing
Mobile art. A fallback Android palette can supply backfill, while only the exact
target controls which cells are cleared. Internal recipe donors can supply art
from a transparent or unused position in a different destination layout.

| Android target | Conversion decision | Evidence and scope |
| --- | --- | --- |
| `mc0_0` through `mc0_3`, plus exact alias `mc76_1` | Copy native Mobile CPK0 cells 59 and 60 to Android 220 and 221. Retain the distinct Android settlements at 59 and 60. Clear cell 16 and every other empty destination. | Reviewed four native palettes against the original textures. The automatic rule verifies the Android texture and both Mobile tile patterns. No verified Mobile donor was found for the original Android settlements. |
| `mc6_0` cell 60 | Draft a composite of Mobile ground 60 and Mobile overlay 59. Android cell 59 stays transparent. | All ten indexed Android uses pair lower 60 with the empty upper 59. The original Android lower 60 already contains the corner art. |
| `mc6_0` cell 62 | Draft a composite of Mobile ground 62 and Mobile overlay 63. | Nine of ten indexed Android uses have no upper 63. The other use is group 4, pack 3, map 2010 at (7, 9). Repeating Mobile overlay 63 gives the same pixels because its alpha is binary. |

The ice-castle comparison used the decoded map planes and static map crops
from both versions. For example, group 0, pack 1, map 1009 at (13, 9) renders
Android 62 alone and Mobile 62 plus 63. The candidate Mobile Chapter 4 maps
1015 and 1021 use ground 61 under both corresponding corners. Switching that
ground to 60 or 62 changes 18 or 13 visible Mobile pixels, respectively, in
the checked palette. The draft remains disabled pending review of those
differences and its seven gaps, including map-referenced cells 19, 20, 119,
186 and 242. A map-wide texture replacement
cannot switch the ground donor by placement. Android exposes one audited
`mc6_0` variant. The composition uses one selected Mobile palette for all
layers and can be replayed on compatible donor palettes after verification.

For future layering discrepancies, check the full plane stack at several
corresponding positions, including alpha and any animation. A tile reference
can point to an empty cell. Flatten source layers only where the Android
layout needs the result in one cell. Record base differences by placement
before making a sheet-wide rule.

The initial follow-up replayed **84 approved recipes** with zero extra visible
cells and zero encoding failures. It left **116 unfilled cells in 23 sheets**,
of which three were reached by maps or chip frames. The five CPK0 sheets have
two retained Android cells each and are excluded from the 56-sheet strict
export. The hybrid build can include all five. There are **66 disabled
candidates**, including the ice-castle draft. The five world-map outputs
matched exactly after decoding the rebuilt OBB and FFSeraph overlay.

## Reviewed placements and remaining donors

| Target | Evidence and decision |
| --- | --- |
| `mc19_0` cell 142 | At (12, 0), (7, 0) and (4, 0) in Android records `3:3:801`, `3:3:803` and `3:3:806`, the paired Chapter 3 Mobile maps all use CPK19 cell 32. The upper cell is transparent in both versions. Static comparisons show the same landing in the surrounding Mobile art when 32 is placed at Android 142. The approved recipe now uses the opaque dark landing. |
| `mc1_2` cells 28 and 29 | Android record `11:1:1` places both halves of the settlement at (121, 158) and (122, 158). The Android map is 255×250. The available Mobile map 1 records have different extents. Checks across the seven distinct native CPK1 sheets and a visual candidate search across 319 native variants produced no verified Mobile counterpart. The approved recipe keeps the exact Android pair. |
| `mc1_0`, `mc1_1` and `mc1_3` | The disabled drafts retain both halves of the settlement from their own Android palettes. In `mc1_1`, Chapter 3 CPK1 palette 1 preserves all 223 occupied cells of the Chapter 1 source exactly and adds the eleven missing terrain cells at 204–206 and 240–247. |
| `mc19_1` cell 142 | The draft uses the same dark CPK19 landing. Its nine indexed Android records provide no placement of 142 to verify the correspondence in this palette. |
| `mc6_0` cell 119 | Corresponding Mobile candidates for the thirty indexed placements include both empty stacks and an occupied base/overlay pair. Keep this cell open pending a verified donor that fits the Android placements. |

The current audit found **zero uncovered cells reached by indexed maps or
geometric chip frames** across the 84 approved recipes, with zero extra visible
cells and zero encoding failures. The **113 remaining unfilled cells** in 21
approved sheets fall outside those indexed references. Six approved world-map
sheets retain two Android cells each. The strict all-Mobile export now contains
**57 complete sheets**, including `mc19_0`. All 66 disabled drafts replayed.
All 57 replacements matched between the rebuilt Android OBB and FFSeraph
overlay. The other 2,476 OBB entries matched the original bytes.

## November 22 candidate review

The remaining 21 targets included several Android atlas families with
identical decoded RGBA. Ten source-bound layouts and seven exact atlas
aliases now have disabled drafts for tile or palette confirmation.
The preview exposes gaps, and the map excerpts use original Android art in
unresolved cells to show the candidate material in context.

| Draft targets | Mobile source and review focus | Mobile cells per atlas |
| --- | --- | ---: |
| `mc25_2` | Chapter 5 CPK25 palette 2. Check the native night shoreline and leave unsupported banks and water frames open. | 74/123 |
| `mc76_0` | Chapter 3 CPK0 palette 1 with fitted stone and water colors. Check the relocated terrain runs and lighting. Settlements and less certain runs remain open. | 90/231 |
| `mc61_0` through `mc61_3`, `mc77_0` through `mc77_3` | Chapter 3 CPK9 cave and sky blocks, with Chapter 1 CPK9 palette 1 for the warm sky and forest in `mc61_0` and its alias. Check stone colors and the relocated sky. `mc77_2` has a separate skyless layout. | 89–117/182–230 |
| `mc39_0` through `mc39_2`, `mc50_0` through `mc50_2`, `mc72_0` | Chapter 5 CPK14 palette 0. Android positions in the lower riverbank strip use Mobile positions ten rows earlier. Review the transferred strip and its day, night and sunset colors. The upper desert remains open. | 42/240 |

Exact aliases are `mc39_0`/`mc50_0`, `mc39_1`/`mc50_1`,
`mc39_2`/`mc50_2`/`mc72_0`, `mc61_0`/`mc77_0`,
`mc61_1`/`mc77_1`, and `mc61_3`/`mc77_3`. Shared layouts verify both the
Android reference and the rendered Mobile donor. A run with a missing or
inconsistent frame correspondence stays open as a group. The review covers
atlas geometry and static map placement. Live animation timing and seams
still need review.

The 17 drafts passed texture round-trips and the empty-cell check. The draft
catalog now has **83 disabled entries**. The 84 approved recipes and the
57-sheet strict export remain at their prior counts. Four targets still have
no draft: the transparent atlases `mc34_0` and `mc60_0`, the railcar art
`mc53_0`, and the illustrated map `mc62_0`.

## Preview and build

Use **Ports → Port Builder → Add all approved conversions** for the shared
catalog. The draft port set can be opened separately, with all items disabled.
Load the appropriate scratchpads and original Android base before enabling an
entry. Mixed Maps retains the Android sheet for a pending candidate when the
loaded reference matches the audited target. [Disabled review port set](../../data/tileset_review_candidates.json)

Use the [visual tileset review queue](tileset_review_queue.md) to compare pending
recipes on indexed Android maps, step through chip animations, highlight
Android fallback and export individual review decisions.

Generate an audit and a tileset-only port set from the repository root. The
detailed JSON, previews and generated port sets belong under the ignored
`local/` directory. Replace the example input paths with the files for the
review. This command audits the catalog at the checked-out revision.

```sh
python tools/tileset_conversion_audit.py --sp path/to/Chapter1.sp path/to/Chapter3.sp path/to/Chapter4.sp path/to/Chapter5.sp path/to/ChapterGladiatorHall.sp path/to/ChapterOnline.sp --proper path/to/proper_obb --raw path/to/raw_obb --map-coverage --verify-encoding --compare-stacks mc1_2 28 29 --compare-stacks mc19_0 142 --compare-stacks mc6_0 59 60 62 63 119 --out local/tileset_audit.json --portset-out local/complete_tilesets.json
python tools/ports.py build local/complete_tilesets.json --obb path/to/main.obb --proper path/to/proper_obb --android exports/mobile_tilesets.obb --ffseraph exports/mobile_tileset_overlay
```

Use the actual scratchpad filenames, or the source identities listed in the
catalog. The audit writes local source and layout paths into the generated
port set. The normal port writer uses these references for both primary and
secondary donors. With `--hybrid-portset`, the generated port set can include
partial approved sheets and fill their missing cells from the Android base.
The `--compare-stacks` option lists Android map positions, Mobile candidates
with matching IDs and dimensions, and each plane's tile identity, alpha range
and animation flag. Verify map geometry before accepting a candidate pairing.

`--ffseraph` alone writes an overlay with the raw and PNG files. Use
`--ffseraph-base` to write a separate complete asset folder, or apply the overlay
to a copy of an existing FFSeraph asset folder. The Android build writes a new
OBB with the selected replacements over the supplied base.

## Validation scope

All 82 approved recipes replayed with Android backfill off and passed the
visible-RGBA and texture metadata round-trip checks. All 68 disabled candidates
replayed with their recorded source and destination hashes. Five focused test
suites recorded 106 passes and one skip. These checks exercise the asset
conversion and two texture decoders. Android and FFSeraph gameplay, unindexed
uses of sheets and every animated seam remain outside this validation.

The complete port set was built through both standard writers. The Android OBB
read-back verified all 56 replacements and the other 2,477 entries against the
original archive. The FFSeraph writer produced 112 overlay files. The 56 raw
textures match the replacement OBB entries byte for byte and decode to the
same visible pixels as their PNG counterparts.
