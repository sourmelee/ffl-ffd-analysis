# Linked map tile inspector

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-11-05. Implementation: `ffd/maps/tile_inspector.py`,
`maps/cell_inspection.py`, `tilesets/provenance.py`, plus optional hooks in the
existing renderer. This describes conversion material and display policy,
not a new historical identity or recovered game-format contract.

The [seam checker](seam_checker.md) now supplies a separate layout-conditioned
review of adjacent tiles and native donor coordinates. Its unconfirmed candidate
comparisons do not broaden this inspector's independently reviewed marker links.

## Using it

Open World → Maps and select a map. Click a cell in any presentation to open
one reusable modeless inspector, or open Tile inspector… first and then click.
Choose a layer to inspect overlapping planes independently. The default is the
highest visible non-clear plane; the Android clear word draws no tile. Hidden
or absent planes are identified without renumbering their neighbors.

The previews show the Android original, a Mobile contributor, and the replacement
for that layer. Checkerboards distinguish transparency from opaque dark colors.
All zooming is integer nearest-neighbor. For a native Mobile click, the middle
preview is the clicked native tile; Android panes require a reviewed alignment.
These are individual layer tiles, not screenshots of the composited map.

The contributor dropdown retains multiple Mobile sources when an alpha-masked
remap leaves underlying material visible. Details show chapter, CPK, palette,
source sheet coordinates, flips, match method, variant fallback, recipe chapter
and ordered operations. Earlier history entries can be superseded. Forced
Android cells and backfill are Android material, not recovered Mobile pixels.

Copy details copies text on request. Tileset override tools… retains the old
Android diagnostic dialog. Ordinary inspection does not save or confirm any
mapping. Closing the inspector removes its highlight overlays.

## Captured provenance

**HIGH — implementation:** optional `TileProvenance` hooks observe the existing
converter, rather than reconstructing an approximate recipe after the fact:

1. The selected native image, or geometry recolored with an authored palette,
   supplies the primary image and source coordinates.
2. Valid remaps record the actual donor and flip. Missing secondary donors or
   invalid coordinates disclose the renderer's actual fallback.
3. Opaque remaps replace contributors. Partial-alpha remaps retain underlying
   sources; a transparent remap leaves the previous cell unchanged.
4. Forced Android copies and transparent-cell backfill supersede earlier sources,
   retaining the actual Android variant used, including variant-0 fallback.
5. Final crops come from the exact output. Transparent source tiles are not
   automatically classified as missing artwork.

`mobile_tileset_provider(..., with_provenance=True)` exposes traces alongside
selected bindings. Maps and the inspector share one recipe snapshot, preventing
later live-cache edits from replacing provenance for an already displayed image.
Reload overrides or Refresh maps / links discards stale traces and inspected-cell
state. Export callers need not enable tracing; pixel production is unchanged.

**HIGH — renderer state:** Android inspection uses the displayed plane indices,
slot resolver, confirmed map annotations and temporary view overrides. The
renderer exposes its existing resolution callback through an optional
`render_context`; slot fallback logic is not reimplemented in the inspector.
Clear words, missing sheets/variants, hidden/absent layers and stale contexts are
explicit. Existing rendering API defaults remain valid.

**MEDIUM — matching evidence:** tracing identifies material actually used, not
whether a match is visually correct or historically related. Statistical,
aggregate, numeric and variant fallbacks remain visibly unverified. A saved
recipe's chapter may differ from its geometry source under existing eligible
build sharing; the inspector retains both identities.

## Coordinate linking

**HIGH — exact Android identity:** the two Android presentations share the full
group/pack/map key. Markers follow the same cell/layer when that map is selected.
Different view overrides can still change tile material; inspection follows the
active view's captured resolution.

**HIGH — conservative Mobile alignment:** `CounterpartIndex.aligned_layer` requires
both map-record hashes, literal confirmation and independent review, explicit
layer alignment and equal dimensions. Current reviews cover ordered plane 1 of
Chapter5 maps 2000 and 2001 only. Navigation choices, automatic candidates and
equal numeric IDs do not establish cell alignment. An Android tile's Mobile
sheet donor can be shown without claiming a corresponding Mobile map location.

Switching to an unrelated/unverified map leaves the inspector on its last clicked
cell with an explanation. It never silently transfers coordinates. Stale contexts
are rejected. Highlights redraw with zoom and are removed on source reload;
inspection itself does not change map zoom or pan.

## Verification and handoff

- 24 focused tests in `tests/test_tile_inspector.py` cover identity, remote/remapped
  sources, flips, alpha mixtures, missing donors, invalid remaps, forced Android,
  backfill, transparency, clear words, verbatim/variant fallback, alignment,
  hidden layers, recipe snapshots, reusable widgets, zoom, switching and reload.
- Relevant suite: 54 inspector/Maps tests, 362 tileset/genealogy tests,
  13 map-draw tests and 23 porting tests: **450 passed, two skipped**.
- Real tracing compared every pixel across 114 resolved sheets and all 29,184
  cell crops. Traced/untraced outputs were byte-identical. Actions observed:
  27,426 identity cells, 1,577 Android backfills, 133 Mobile remaps,
  three alpha-masked remaps and 45 forced Android cells.
- A real widget check followed Chapter5 map 2001 cell (1, 2), plane 1, through
  all three views and withheld Mobile highlighting on an unreviewed plane.
  Its actual Chapter4 CPK32 numeric fallback was correctly labeled unverified,
  independently of the reviewed room identity.
- Saved source/mapping/map-choice bytes were compared before/after the probes
  and stayed unchanged. No asset or map-pair file is written by inspection.
  Local artifacts: workspace `reports/tile_inspector_2026-11-05/`, outside the
  repository. Verification covers rendering and components, not an in-game run
  or desktop screenshot review.

Opus handoff: new inspection/provenance modules are additive. Renderer edits are
optional trace/context hooks. Maps shares its recipe snapshot, preserves hidden
plane indices and draws its own markers. Native parsers, oracle fixtures,
existing mappings and reviewed manifests are unchanged. [Coverage review and
recipe settings](tileset_review.md) now add gap status, sharing scope and palette
adaptation details. Automatic seam repair remains future work.
