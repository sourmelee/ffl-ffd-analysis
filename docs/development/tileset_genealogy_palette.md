# Palette-independent genealogy — milestone 2

[Documentation home](../README.md) · [Section index](README.md)

2026-10-20. This extends the [exact genealogy checkpoint](tileset_genealogy.md)
only inside the genealogy package, CLI, its tests and its focused documentation.
Existing parsers, converter priority, oracle expectations, manual overrides and
palette/build JSON remain read-only inputs. No GUI or reconstruction writer.

Current continuation: [milestone 3 held-out validation](tileset_genealogy_leave_one_out.md)
is implemented as a separate `leave-one-out` command. This milestone 2 document
remains the palette-analysis checkpoint record.

## What this milestone adds

**HIGH — implemented:** deterministic per-tile colour-partition and alpha hashes,
cross-chapter Mobile recolour candidates, whole-sheet colour-mapping checks,
native palette-table survival, palette ordering differences, and native-table
comparisons for authored custom palette records. Recoloured tile review crops
are optional and headless. Pixel-exact identities and their family graph remain
separate from all new candidate evidence.

**NOT STARTED:** fuzzy matching, Mobile-to-Android tile/map correspondence,
Android variant palette equivalence, donor planning and leave-one-chapter-out
simulation. Android inventory and existing correspondence evidence continue to
work unchanged. The absence of a topology match does not establish uniqueness.

## Using it

The default `analyze` command now includes palette evidence:

```powershell
python tools/tileset_genealogy.py analyze --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out reports/tileset_genealogy/palette-1.json --cache-dir reports/tileset_genealogy/cache --review-dir reports/tileset_genealogy/palette-review-1 --review-limit 4
```

`--review-limit` limits each review kind: up to four existing whole-sheet family
images plus four recolour tile-contact images in this example. Nothing renders
unless `--review-dir` is supplied. Each contact image has an entry in `index.json`.

Use `--exact-only` to omit the new palette analysis and preserve the exact family
graph for comparison. `inventory` fingerprints palette patterns and inventories
native tables, but does not generate cross-chapter candidate sheet edges.
Existing output/source path protections remain in force.

## Deterministic fingerprints

**HIGH — algorithm (`fingerprints.fingerprint`):** normalize RGBA as before:
zero hidden RGB at alpha=0, preserving partial alpha. Keep the existing exact
SHA-256 unchanged. Then traverse the native row-major pixels and assign a label
to each distinct RGBA value in order of first occurrence. For example:

```text
red red blue blue red   -> 0 0 1 1 0
tan tan green green tan -> 0 0 1 1 0
```

Hash `BE-u32(width) || BE-u32(height) || exact alpha bytes || BE-u32 labels`.
The independent alpha hash uses the dimensions and alpha bytes alone. All native
pixels contribute: no resizing, quantization, luminance ranking, colour sorting,
rotation or flip normalization. An opaque alpha mask alone never proposes a match.
First-seen RGBA colours are retained in a runtime/cache lookup for audit checks,
not repeated in every serialized tile occurrence.

This fingerprint preserves the equality partition under a **bijective** palette
replacement, including brightness inversion and palette permutation. Different
opaque drawings still have different partitions. It deliberately fails when a
palette merges distinct colours, alpha changes, or drawing geometry changes.

Fingerprint/cache version is `rgba-transparent-zero-topology-v2`. The source
image/cell dimensions and normalized pixels remain in the cache key. Old caches
cannot masquerade as the new version; obsolete, truncated or invalid records are
recalculated. Exact RGBA content hashes retain their milestone 1 values.

## Per-tile evidence and ambiguity

**HIGH — records:** `canonical_geometries` groups Mobile tile occurrences with
the same partition and alpha. It links the existing exact canonical pixel classes
without merging or renaming them. Tile occurrences add `topology`, `alpha` and
`color_count`. Position, chapter, pack, entry and native palette provenance remain.

**MEDIUM — interpretation:** a matching partition proves a per-tile recolour
is possible; it does not prove the two drawings had the same conceptual use.
Correspondence remains a review candidate with `palette_shape` evidence. Exact
Mobile reuse always wins the `mobile_match` classification. Only a tile with no
exact other-chapter occurrence can be classified `PALETTE_MOBILE`; its separate
`mobile_match_confidence` is MEDIUM, not the HIGH confidence of pixel equality.

Transparent/flat tiles remain inventoried but cannot seed a relation. Repeated
grass patterns count as one distinct topology vote, never as fifty votes. Default
support requires four distinct informative topology hashes across different
source chapter identities. No story chapter alias or chronology is invented.

**HIGH — ambiguity preservation:** one-to-many topology alternatives are stored
as complete cell lists. They are not zipped by position, preferred by numeric
cell ID, or silently selected by a matching family name. Contact images label the
preview as a sample whenever multiple alternatives exist. A duplicate's palette
mapping can be known even though its historical cell correspondence remains
ambiguous; those are separate findings.

## A sheet is more than locally matching tiles

**HIGH — consistency check (`palette._color_mapping`):** equal partition labels
align first-seen source and destination colours. Across shared topologies, enforce
both source-to-destination and destination-to-source consistency. This detects:

- one source colour requiring two destination colours;
- two source colours requiring one destination colour;
- ambiguous within-sheet colour alternatives that cannot safely be selected;
- missing cached/runtime colour sequences.

Repeated cells with the same source/destination colour sequence can validate the
palette mapping without resolving the cells' identities. Distinct colour sequences
inside a duplicate topology group stay unresolved. Conflicts include bounded
examples of source/destination cells, RGBA values and prior assignments.

An entire `palette_only_revision_candidate` requires equal visible topology sets,
equal multiplicities, enough informative support, recoloured content, and a
consistent mapping across **all** shared topology groups. It remains MEDIUM
confidence and does not assert historical descent. Proper subsets/supersets with
consistent shared mappings are `palette_subset_candidate` and
`palette_superset_candidate`. Other overlaps remain review candidates. Conflicting
or unresolved mappings lower confidence and prevent the palette-only claim.

**HIGH — family safety:** no new palette edge merges families. Each carries source
and destination exact-family IDs plus `used_for_family_grouping: false`. Conflicting
manual MC assignments create explicit `palette_shape_vs_manual_families`
disagreements; human answers remain untouched. Matching manual assignments may
be supporting evidence but never resolve duplicate cells automatically. This
leaves the milestone 1 exact graph independently auditable through `--exact-only`.

## Palette survival is a separate preservation finding

**HIGH — native palette groups:** hash the full ordered native RGB table supplied
by the existing resolver. Record every sheet, native palette index, chapter and
table length. Identical tables surviving across different source chapters are
marked as surviving elsewhere. A second multiset hash finds identical colours
with different order, retaining duplicates and table length. Reordered tables are
not declared index-interchangeable.

Equality of a palette table does not prove an absent chapter shipped that palette,
nor that a palette can be applied to another sheet without validated index/geometry
mapping. The report therefore keeps `target_chapter_shipping_implied: false`.

**HIGH — authored palettes:** compare existing `custom_palettes.json` entry records
to the native table index. Even when a native equivalent exists, the authored
record retains `origin: MANUAL_RECONSTRUCTION` and `origin_reclassified: false`.
The report points to actual native occurrences separately. Inline saved-build
palettes and recipes remain preserved input evidence; they are not evaluated or
rendered into the native donor corpus by this milestone.

No reconstructed palette is called recovered Mobile material. No palette is
synthesized, and no reconstruction provenance grade or donor plan is silently
upgraded by a topology match.

## Schema and performance

**HIGH — schema version 2:** preserves existing source, occurrence, exact tile,
family, map, manual-evidence and disagreement records. New top-level sections:

- `canonical_geometries`;
- `palette_relationships` (candidate sheet edges and grouped tile alternatives);
- `native_palette_groups`;
- `native_palette_reorderings`;
- `custom_palette_native_comparisons`.

Summary counts distinguish native exact pixel classes supported only by recolours,
their occurrence counts, candidate sheet pairs, validated palette-only candidates,
colour-mapping conflicts, manual-family conflicts and native table survival.
These are evidence counts, not recovered missing-chapter percentages.

An inverted topology index proposes sheet pairs after exact evidence is available.
No expensive all-cell image comparisons or neural descriptors are introduced.
Full colour mappings and provenance make JSON larger; retail artifacts stay local
and ignored. The fingerprint cache can be reused for subsequent validation runs.
Serialization remains sorted and deterministic for identical sources and options.

## Validation

```powershell
$env:PYTHONUTF8='1'
python -m unittest tests.test_tileset_genealogy tests.test_tileset_genealogy_palette -v
python -m unittest discover -s tests -q
```

Synthetic cases cover true recolours, brightness inversion, native dimensions,
alpha-only false positives, colour collisions, partial alpha, redraws, flips,
reordered sheets, subsets/supersets, exact precedence, ambiguous duplicates,
conflicting whole-sheet mappings, palette-table order, authored palette provenance,
same-chapter donor exclusion, manual-family conflicts, exact-only graph stability,
cache consistency, input-order determinism and headless review images.

**Known limits (HIGH):** topology requires bijective colour equality and exact
alpha; it cannot recognize palette collisions or redraws. Common patterns can
still coincide, so conceptual identity remains reviewable. Palette-table equality
does not prove target shipping. New evidence does not resolve map pairing or
Android redraws. Native palette parsing still follows existing reader fallbacks.

Next recommended milestone: **leave-one-chapter-out reconstruction analysis**,
starting with explicit donor exclusion and honest exact/recolour/unresolved grades.
