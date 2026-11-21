# Map-context tileset correspondence — milestone 4

[Documentation home](../README.md) · [Section index](README.md)

2026-10-21. Additive analysis in `ffd/tileset_genealogy/map_context*.py`;
CLI command: `tools/tileset_genealogy.py map-context`. Builds on
[exact genealogy](tileset_genealogy.md), [palette evidence](tileset_genealogy_palette.md)
and [held-out validation](tileset_genealogy_leave_one_out.md). Schema version 4.

## Purpose and boundary

**HIGH — preservation policy:** a map placement can support correspondence between
Mobile and Android cells even when their sheet positions or artwork differ. It
does not supply the missing Mobile pixels or establish historical descent. This
checkpoint produces an independently reviewable evidence graph. It does not merge
canonical tiles/families, replace manual answers, change converter behavior, feed
the held-out donor experiment, synthesize palettes or write chapters.

**COMPLETE — conservative candidates:** verified source adapters, repetition-layout
indexing, independent static content witnesses, explicit map confirmations, aligned
coordinate/neighbourhood evidence, one-to-many ambiguity and headless review sheets.
**NOT STARTED:** fuzzy image matching, general map alignment across resized or
structurally changed maps, automatic historical identity, and reconstruction use.

## Commands

From FFOracle's `Python/` directory:

```powershell
python tools/tileset_genealogy.py map-context --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out reports/tileset_genealogy/map-context-1.json --cache-dir reports/tileset_genealogy/cache --review-dir reports/tileset_genealogy/map-review-1
python tools/tileset_genealogy.py report --input reports/tileset_genealogy/map-context-1.json
```

`--obb` can also name a flat decoded Android folder. Any available Mobile subset
is accepted; both platforms must supply at least one readable map. Existing output
files are refused. Inputs, evidence and source directories are protected from
report/cache/review writes. Generated retail data remains local and ignored under
`reports/tileset_genealogy/`. Ordinary `analyze` runs do not parse this extra map
model and mark map-context analysis `NOT_REQUESTED`.

Optional thresholds are `--anchor-tiles` (default 4), `--anchor-positions` (16),
`--anchor-coverage` (0.75). Record these with the report when comparing runs.
`--review-limit` bounds image pages, with six cell comparisons per page. Rejected
or tied proposals also receive explicitly unconfirmed review pages when no
accepted edge pages consume the limit. Proposal JSON retains all layout candidates
regardless of this image limit.

## Existing readers remain authoritative

**HIGH — source contracts:** Mobile uses `ffd.mobile.tables.parse_pack_directory`,
`ffd.mobile.maps.map_bytes`, `parse_map` and `parse_capk`. Android uses
`ffd.maps.mobile.parse_mpkh_index`, `ffd.field.map_header.load_map_info(raw, 4)`
and `ffd.field.chips.load_chip_attribute`. Tile-word splitting reuses
`chip_to_image`/`chip_to_inner`. No binary parser is forked or modified.

The adapters preserve original layer numbers, including absent layers, rather
than flattening active layers. Android raw tile planes are represented as
little-endian u16 words, as used by the existing engine model. Header sheet slots
and palette/variant selections are retained. A missing Android sheet variant can
use the existing variant-0 fallback; the requested variant and selected occurrence
both remain visible. A missing native Mobile palette never falls back to another
palette for a content witness.

Indexed bounds, complete layers and section bounds are checked. Failed map reads
produce structured warnings. Failed/missing CAPK attributes leave animation status
unknown. Known animated cells, palette-animated Mobile maps, cells outside the CAPK
record count and unknown animation status cannot anchor automatic map identity.
Coordinates involving their base cells can remain in a confirmed/candidate pair's
graph with an explicit `animated_or_unverified_base_cell` flag.

## Map identity gates

**HIGH — no ID shortcut:** the complete map keys are
`mobile/<chapter>/mpk/<pack>/map/<id>` and
`android/mpkh/<group>/pack/<pack>/map/<id>`. Android reuses map IDs across story
banks. Equal numeric IDs, dimensions, map-name IDs or primary MC bindings never
select a map pair. Existing `mc_overrides.json` annotations describe Android map
sheet choices, not cross-platform map identity. No existing authoritative map-pair
dataset was found during this checkpoint.

**MEDIUM — automatic proposal:** a cheap index hashes each map's equality partition
of tile words. Assign first-seen labels across the active layers and hash their
row-major sequences. The key includes width, height and active layer indices.
This preserves spatial repetition while tolerating a bijective cell/sheet-slot
renumbering. It is a candidate filter, not proof of identity.

For each candidate, aligned static informative positions supply witnesses:

1. An agreeing, properly scoped existing manual `cell_map` record; or
2. exact native Mobile pixels equal to a deterministic 32-to-16 nearest-neighbour
   projection of the Android cell; or
3. equal alpha and colour-equality topology after that projection.

Android projection is only a witness; its pixels retain Android origin. Flat and
transparent fillers cannot anchor a pair. Distinct witnesses count Mobile drawing
topologies rather than repeated positions or recolours of one drawing. Fifty
grass placements therefore provide one drawing vote. The gate requires at least
four distinct drawings, sixteen matching positions, matching/eligible-static
coverage at least 0.75, spread across multiple rows and columns, no unresolved
cell references and no manual family/variant/remap disagreement. A unique
qualifying Android candidate becomes `UNIQUE_STRONG_CONTENT_CANDIDATE` with MEDIUM
identity confidence. Two qualifying candidates stay `AMBIGUOUS_CONTENT_CANDIDATE`;
neither emits coordinate edges. Automatic candidates require review and never
become human-confirmed historical facts.

**HIGH — explicit confirmation:** supply a separate file using `--map-pairs`:

```json
{
  "pairs": [{
    "mobile": "mobile/ChapterA/mpk/0/map/7",
    "android": "android/mpkh/2/pack/0/map/99",
    "confirmed": true,
    "evidence": "Describe the actual independent human verification here",
    "layers": [[0, 0]],
    "mobile_sha256": "<actual map-record hash>",
    "android_sha256": "<actual map-record hash>"
  }]
}
```

This is an illustrative schema, not a claim about any retail map. Explicit pairs
need equal tile dimensions, present complete layers and one-to-one layer
alignment. `layers` defaults to matching active Mobile indices. Hashes are optional
but checked when supplied. Stale hashes, missing evidence, unknown identities,
duplicate pair records or malformed layer alignments fail explicitly. A
`confirmed: false` row blocks automatic promotion of that specific pair.

Generated `map-pair-review-proposals.json` contains hashes and layer alignment,
with `confirmed: false` and empty evidence. Review it against independent source
evidence before changing confirmation fields. Loading a proposal is not approval.
Explicit confirmation may support redrawn artwork without content witnesses; it
does not override contradictory existing cell/family mappings.

## Evidence graph and manual precedence

**HIGH — source provenance:** `map_inventory` retains full identities, source pack
file/offset/length/SHA-256, dimensions, active layers, name metadata, header slots,
CAPK coverage, known animated base cells and reader names. Source collection and
mapping file identities/hashes are inherited from native tileset inventory.
Tile endpoints retain native chapter/CPK/palette/cell or Android MC/variant/cell.
No equality between Mobile cell N and Android cell N is assumed.

`map_pair_candidates` records every indexed candidate and its gate metrics.
`map_pairs` contains explicit confirmations and unique strong content candidates.
`map_context_evidence` groups endpoint pairs across accepted maps and records:

- coordinate count, up to eight `(map pair, layer, x, y, sheet slot)` samples and
  a SHA-256 of the complete deterministic coordinate stream;
- pair IDs and header-requested Android variants;
- independent drawing witnesses, excluding the endpoint's own drawing;
- positions with at least two adjacent content witnesses in the same layer;
- native cell movement, visual/manual witness method, animation uncertainty;
- confidence, one-to-many cell ambiguity and raw manual evidence/disagreement.

An automatic coordinate edge has MEDIUM confidence only with enough independent
other drawings; otherwise LOW. A confirmed map pair gives HIGH coordinate
confidence unless existing manual evidence conflicts. Confidence describes the
placement observation, not historical/pixel identity. Multiple possible cells
stay flagged ambiguous even on a confirmed map. Every edge requires review;
`historical_identity_established` and `used_for_family_or_cell_map_mutation` are
always false.

**HIGH — manual precedence:** human-confirmed CPK/MC/variant assignments block
contradictory automatic promotion. Saved builds are scoped by exact source chapter,
entry and destination variant plus a nonnumeric existing MC binding. An explicit
source slot alias is used only through its already-resolved mapping label.
`cell_map` records and `flip_h` are retained verbatim, never applied or rewritten.
Remote `src_chapter`/`src_cpk`/`src_palette` recipes are marked
`remote_source_not_reinterpreted`. Force-Android cells cannot serve as Mobile
content anchors. Explicitly confirmed map placement disagreements are emitted as
LOW-confidence review edges with the original manual answer intact. Statistical
MC guesses and numeric fallback cannot establish map identity.

Review contact sheets use original native Mobile and Android crops, with cell IDs,
confidence, placement counts and independent witness counts. The JSON index links
every crop pair to its graph endpoints. No AI imagery is generated.

## Validation and limits

```powershell
$env:PYTHONUTF8='1'
python -m unittest tests.test_tileset_genealogy_map_context tests.test_tileset_genealogy_map_sources -v
python -m unittest discover -s tests -q
```

Synthetic tests cover reordered cells, redraw correspondence supported by other
drawings, circular-witness exclusion, repeated generic tiles, ID collisions,
layer offsets, malformed confirmations, source hash changes, duplicate ambiguity,
manual precedence/remaps/flips/force-Android inputs, animation, missing references,
unchanged inputs, deterministic ordering, verified reader endianness/layer planes,
truncation and headless CLI/review artifacts. Existing held-out donor-isolation
tests continue to apply: this map graph is not an input to that experiment.

**MEDIUM — known limitations:** strict full-layout equality misses maps with added
or removed cells/layers, changed repetition, translations, resized dimensions or
one-to-many tile redesigns. Explicit confirmed alignment covers equal-size maps
with changed layer indices; general spatial registration is deferred. Static
base-cell analysis does not simulate animated frame/palette state. Shape matches
remain susceptible to generic modular art. Event scripts, triggers, map names and
story chronology are not used as identity anchors. A unique candidate within an
incomplete collection can become ambiguous when more source maps are supplied.

The original parser contracts, oracle vectors, manual JSON files, GUI, README,
changelog and `docs/formats/tilesets.md` remain untouched for concurrency. A shared
documentation link can be added later in coordination with the other session.

Next recommended milestone: **fuzzy tile matching**, restricted to unresolved
review candidates with explainable scores and the existing provenance boundary.
