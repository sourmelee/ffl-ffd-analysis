# Map 200: CPK9 cliff-cell gap review

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: **2026-11-05**. Scope: `android/mpkh/0/pack/0/map/200`,
`mc9_0` tiles 17 and 33. This is a read-only assessment and an isolated draft,
not an installed repair or a genealogy confirmation.

## Findings

**HIGH — native transparency, not conversion loss.** Tiles 17 `(1,1)` and 33
`(1,2)` are fully transparent in all three native CPK9 palettes in ChapterOnline,
Chapter1, Chapter3 and Chapter4. The remaining two loaded dumps do not contain a
CPK entry 9. All three palettes use the same IC raster (`load_mobile_tileset` in
`ffd/tilesets/parser.py`). Native map readers find no CPK9 references to tiles 17
or 33 in those four sources. The reference maps using CPK9 number 14, 14, 6 and 6
respectively; these include repeated layouts across chapter dumps, not 40 unique
historical locations. Android contains opaque rock artwork in both positions.

**HIGH — active conversion.** The effective manual binding is Chapter4 CPK9,
custom palette index 4, to `mc9_0`. Neither cell is affected by a saved build,
remap, palette adaptation or Android backfill. Its native alpha reaches the
replacement unchanged. This differs from the earlier CPK9 speckling bug, which
involved a foreign destination recipe and incompatible palette length.

**HIGH — map usage.** The Android map is 27×21. Tile 17 is used at four positions
and tile 33 at seven positions on layer 0. The saved navigation counterpart is
`mobile/Chapter1/mpk/0/map/200`, a 15×21 graveyard. Comparing their native renders
shows the expanded Android perimeter. This saved link does not establish aligned
coordinates or independently confirm map identity; no pairing was changed.

**MEDIUM — interpretation.** These are additional cliff variations in Android's
layout, absent at the corresponding sheet positions in the available Mobile
dumps. No exact Mobile counterpart was established. This does not prove that the
artwork never existed in an undumped chapter, or rule out a designed composite.

## Isolated donor proposal

A search of all six loaded dumps found 7,147 distinct informative native
palette-0 cells. Candidate retrieval compared normalized luminance and alpha
against reduced Android reference tiles. Palette 0 is appropriate for shape
retrieval here because native palette selection reuses the IC raster. Scores
rank visual candidates; they do not establish historical identity. Horizontal
flip checks within CPK9 did not improve the leading candidates.

| Destination | Candidate donor, same CPK9 | Draft operation |
|---|---|---|
| Tile 17, cell `(1,1)` | Tile 42, cell `(10,2)` | Copy existing Mobile rock cell |
| Tile 33, cell `(1,2)` | Tile 41, cell `(9,2)` | Copy existing Mobile rock cell |

**MEDIUM — suitability.** These are plausible visual substitutes, with different
rock forms from Android. They are not exact recoveries. The draft uses the active
Chapter4 custom palette 4 for both donors, retaining the rest of the sheet.

**HIGH — draft verification.** Rendering through the actual converter changes
only sheet cells 17 and 33. Native Android, current Mobile-port and proposed-port
map panels use identical Android geometry and routing. The eleven blank map
positions become nonblank, without Android fill or automatic recoloring. The
coverage detector consequently reports zero remaining gaps on this map; that
does not mean the proposed artwork is verified.

**HIGH — broader scope.** A census using the actual default renderer's slot
resolution and saved map overrides finds 58 uses of tile 17 and 119 uses of tile
33 in `mc9_0`, across six Android map records. A sheet-level repair therefore
affects 177 positions, not just this map's eleven. Other MC9 variants are excluded
from that count. Temporary per-view overrides can change this scope.

## Preservation and next decision

**HIGH:** No saved mapping, palette, recipe, map, map-pair choice, game asset or
genealogy evidence was changed. SHA-256 hashes of all six existing JSON sidecars
were recorded and checked. The existing Chapter4/CPK9/variant-0 recipe belongs
to `mc79_0`; do not overwrite it with this draft. A future installation needs
separate target-aware storage or another explicitly reviewed persistence route.

The user's chosen default is to leave unavailable artwork visibly flagged.
Accordingly, the live port retains the gaps. The draft is available for a choice
between keeping that default and accepting two explicitly approximate Mobile
donor substitutions. Seam checking and in-game validation are subsequent work.

Evidence and previews are outside the Python repository under workspace
`reports/map200_gap_review_2026-11-05/`:

- `target_cells.png`: Android versus all available CPK9 native sources.
- `donor_candidates.png`, `candidate_search.json`, `flip_candidates.json`: ranked
  candidate evidence, including ambiguity and duplicate source occurrences.
- `mobile_native_map200.png`: native Mobile layout.
- `map200_comparison.png`, `gap_detail_comparison.png`: full-map and close-up
  Android/current/draft comparisons.
- `DRAFT_mc9_cell_map.json`: isolated converter-spec proposal; not merged into
  saved builds. Its `review` metadata labels the approximation; it is not a
  historical confirmation consumed by genealogy.
- `native_map_usage.json`, `potential_scope.json`, `proposal_verification.json`:
  occurrence census, changed-cell checks and source hashes.
- `initial.json`: original traces and unchanged sidecar hashes.

Readers used: `parse_sp`, `MobileTilesetResolver`, `parse_map`, `MapCatalogue`,
`mobile_tileset_provider`, `TileProvenance`, `MapView._render_android`,
`ExtractTab._render_android_map` and `convert_mobile_tileset_to_android`.
