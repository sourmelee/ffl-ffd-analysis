# Leave-one-chapter-out tileset coverage — milestone 3

[Documentation home](../README.md) · [Section index](README.md)

2026-10-20. Implementation: `ffd/tileset_genealogy/leave_one_out.py` and
`leave_one_out_reporting.py`; command: `tools/tileset_genealogy.py leave-one-out`.
This builds on [exact genealogy](tileset_genealogy.md) and
[palette evidence](tileset_genealogy_palette.md). All shared parser/converter
semantics, mappings and oracle expectations remain inputs, unchanged.

## Purpose and limits

**HIGH — implemented:** withhold one surviving Mobile chapter, rebuild every
Mobile donor index without it, and evaluate how much visible tile material survives
elsewhere. Run one selected fold or all available chapters. Native palette-table
survival is evaluated independently. Optional deterministic Android-derived
references distinguish reconstruction candidates from genuine Mobile survival.

**HIGH — experiment only:** the withheld material is ground truth for evaluation
queries, not donor material. It supplies the question "does this tile/table survive?"
No tile image, palette, map, SP or chapter file is reconstructed. Knowing that pixels
survive does not recover missing cell placement, map layout, chapter content or
palette selection. A genuinely missing chapter has no ground-truth target against
which this command can compute coverage; unknown target names fail explicitly.

**NOT STARTED:** general Android redraw/fuzzy matching, cross-platform map
integration into donor discovery, manual reconstruction planning, palette synthesis,
SP writing and other chapter writers. Reported unresolved coverage does not mean impossible.
Separate conservative [map-context correspondence](tileset_genealogy_map_context.md)
is available; it does not influence this held-out experiment.

## Commands

From FFOracle's `Python/` directory:

```powershell
python tools/tileset_genealogy.py leave-one-out --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out reports/tileset_genealogy/heldout-1.json --cache-dir reports/tileset_genealogy/cache
```

Select targets using repeated actual source-filename identities:

```powershell
python tools/tileset_genealogy.py leave-one-out --sp-dir ../Mobile/Scratchpads --chapter Chapter3 --chapter Chapter5 --mobile-only --out reports/tileset_genealogy/mobile-heldout-1.json
python tools/tileset_genealogy.py report --input reports/tileset_genealogy/heldout-1.json
```

`--sp [SLOT=]PATH` still accepts explicitly supplied scratchpads. The target key is
the filename stem, not an inferred story slot. `--mobile-only` disables Android
loading/projection even when an OBB path was supplied. Missing optional chapters
are not required; all readable supplied Mobile chapters can be evaluated.
No GUI is needed. Existing output files and source/evidence paths remain protected.
Retail reports and cache stay ignored/local under `reports/tileset_genealogy/`.

The standalone held-out report does not generate the entire family graph again.
Existing `analyze` output marks leave-one-out as `NOT_REQUESTED`; run this command
to request it. `report` recognizes both report kinds. Family/tile graph queries
continue to target ordinary genealogy reports, not held-out experiment reports.

## Strict donor exclusion

**HIGH — implemented boundary (`build_donor_index`):** determine the excluded
chapter set first, then iterate only the remaining native Mobile sheets before
reading their palette metadata. Populate exact RGBA, informative topology and
native palette-table indexes only from those admitted sheets. The code does not
call `build_report`, family inference, `add_palette_analysis` or `_color_mapping`.

The following do **not** influence donor discovery:

- full-corpus canonical-match labels, exact/palette family graphs or survival counts;
- target mappings or manual family overrides;
- custom palettes and saved builds, including recipes under another chapter key;
- cached target colour mappings or first-seen colour sequences;
- target chapter images as donor pixels;
- source chapter numbering, palette index or cell position as an identity shortcut.

**HIGH — source alias guard:** another filename with the target source SHA-256 or
resolved file path is also excluded. Transitive aliases are excluded to avoid a
renamed copy of withheld data becoming a false other-chapter donor. Paths use the
host's case normalization. Source identity comes from inventory source records;
synthetic/in-memory corpora without those records have chapter-label exclusion
only. This limitation is explicit rather than inferred from a placeholder source
string. Same artwork in independently different source artifacts remains valid
surviving material.

Each fold records `excluded_chapters`, `donor_chapters`, and the complete admitted
`donor_sheets` whitelist. Every matched donor occurrence is retained in a donor
group. Exclusion is tested both by poisoning forbidden evidence and by auditing
all referenced retail donor IDs after evaluation.

## Tile evaluation and provenance

**HIGH — target queries:** group the target's native nontransparent tiles by exact
RGBA hash. Distinct native palette renderings can therefore produce different
target classes. Every target sheet/palette/cell reference is retained. Fully
transparent cells are counted separately and excluded from visible denominators.
No target colour table or pixel buffer is inserted into the donor indexes.

Apply this fixed material preference order:

| Result | Provenance and meaning |
| --- | --- |
| Exact other Mobile RGBA | `GENUINE_OTHER_MOBILE`: actual visible pixels survive in admitted Mobile material |
| Informative Mobile topology/alpha | `MOBILE_GEOMETRY_REPALETTED`: a recolour candidate survives, requiring palette application or reconstruction |
| Exact Android projected pixels | `ANDROID_DERIVED`: transformed Android reference equals the evaluation pixels |
| Informative Android projected topology/alpha | `ANDROID_DERIVED`: transformed drawing is a recolour candidate, still requiring palette work |
| No implemented match | `UNKNOWN`: unresolved by these methods |

**MEDIUM — recolour interpretation:** the milestone 2 deterministic colour
partition plus exact alpha identifies possible bijective recolours. A matching
pattern is not proof of conceptual identity or historical use. Flat/blank topology
cannot support a geometry-only match. Exact surviving pixels always outrank
recolour evidence, regardless of duplicate counts or available Android projections.

Duplicate source placements stay `AMBIGUOUS`; no numeric/position tie-break chooses
one. This does not prevent a material-survival finding: all those pixels can be
equal even though the original placement is unknown. A target class shared across
several target cells has one unique-class result and a separate weighted occurrence
count. No `GENUINE_TARGET_CHAPTER` donor can appear in a held-out result.

No manual recipe becomes an automatic fallback. Manual intervention is explicitly
`NOT_ASSESSED`. `MOBILE_GEOMETRY_REPALETTED` is a conservative reconstruction-grade
candidate even if a native palette table happens to survive separately; the tool
has not established its index mapping or performed the repalette operation.

## Android-derived reference tier

**HIGH — restricted transform (`build_android_index`):** for each original Android
32×32 MC cell, use Pillow nearest-neighbour reduction to 16×16, then the existing
RGBA/topology fingerprints. Transform ID: `pillow_nearest_2x_32_to_16_v1`.
This index is built solely from `platform=android` images and remains separate
from all Mobile indexes. Native 32px hashes are not reclassified as Mobile hashes.

Every hit, including pixel-identical projected output, retains `ANDROID_DERIVED`.
No shader, resampling search, fuzzy metric, MC fallback or target manual mapping
is used. A redrawn Android cell may remain unresolved even when a human could
recognize its lineage. Geometry-only projected hits also require palette work.
This is an explicitly transformed playable-reconstruction reference, not recovered
Mobile artwork or a general Android correspondence implementation.

Android source images are retained only when this CLI mode needs projection.
Unavailable/unsupported images produce `PARTIAL_PROJECTED_REFERENCE` and an
explicit sheet list. `--mobile-only` reports `NOT_ASSESSED`; an absent Android
collection reports `NO_ANDROID_INPUT`. Zero hits never silently means all Android
redraws were exhaustively ruled out.

## Palette-table evaluation

**HIGH — separate index:** recompute ordered and colour-multiset hashes from full
observed native RGB tables in admitted Mobile sheets. Do not trust precomputed
survival annotations, palette indices or cached table-hash fields. Query using a
withheld table's hash only for validation. Distinguish:

- `GENUINE_OTHER_MOBILE_TABLE`: an equal full ordered native table survives;
- `GENUINE_COLORS_ORDER_REQUIRES_RECONSTRUCTION`: all colours/duplicates survive
  in a different order, requiring index/order reconstruction;
- `NO_SURVIVING_NATIVE_TABLE`: no complete native table survives by either test;
- unknown metadata: no valid native table was available to evaluate.

The first result does not establish donor-geometry index compatibility. The third
does not prove every colour needs synthesis: incomplete colour fragments or manual
evidence could help later. The command neither synthesizes palettes nor upgrades
authored custom palettes to native material.

## Output and auditability

**HIGH — schema version 3, mode `leave-one-out`:** source paths/hashes and sanitized
sheet inventory provide provenance. Raw manual evidence and full-corpus genealogy
conclusions are deliberately absent. Fingerprint/cache version stays v2; no exact
or topology hash definition changes in this milestone.

Each fold contains unique/weighted coverage counts, target-to-donor-group queries,
complete donor alternatives, native palette-table results, exclusion and Android
assessment status. Donor groups preserve native occurrence IDs and explicit
Android transform IDs. The Markdown table reports unique visible RGBA classes and
native ordered-table survival per target. Cross-fold totals count each experiment
independently and must not be called globally unique tile totals.

Output is sorted and deterministic for identical sources and options. Exact and
topology buckets avoid expensive pairwise image matching. A single Android index
serves all folds, while Mobile indexes are independently rebuilt for each fold.
No original image, palette, source file, manual answer or converter output is edited.

## Tests and review

```powershell
$env:PYTHONUTF8='1'
python -m unittest tests.test_tileset_genealogy_leave_one_out tests.test_tileset_genealogy_leave_one_out_isolation -v
python -m unittest discover -s tests -q
```

Synthetic tests cover target-only drawings/palettes, poisoned manual/build data,
source hash/path/transitive aliases, exact-over-recolour precedence, duplicates,
flat/alpha false positives, native palette order, no corpus mutation, input-order
determinism, Android-derived provenance on exact projection equality, Android/Mobile
index isolation, missing projections, disabling Android, target selection, blank
denominators, unknown targets and CLI output protection. A separate review agent
authored the adversarial isolation file and audited provenance boundaries.

Known limits: experiment queries know withheld content; no true missing layout is
inferred. Geometry support remains reviewable. Android reduction is a narrow
reference tier. Native palette table existence does not recover index mappings.
Source aliases can only be excluded when supplied inventory identity is available.
No fuzzy, map-context, manual donor planning or chapter-writing work is included.

Next recommended milestone: **map-context correspondence**, with explicit map
identity evidence before aligned cells can disambiguate generic artwork.
