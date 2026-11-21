# Cross-Chapter Tileset Family / Genealogy Analyzer

[Documentation home](../README.md) · [Section index](README.md)

Milestone 1, 2026-10-20. Implementation: `ffd/tileset_genealogy/`;
entry point: `tools/tileset_genealogy.py`. This document describes an additive
analysis layer, not a changed reverse-engineering contract.

Mapping-policy audit update: 2026-11-04; the live lookup now honors stored
per-palette statistical candidates (see the precedence note below).

**Current implementation:** milestone 2 adds deterministic palette-independent
Mobile evidence; see [palette genealogy](tileset_genealogy_palette.md). Milestone 3
adds [leave-one-chapter-out validation](tileset_genealogy_leave_one_out.md).
Milestone 4 adds separate [map-context correspondence](tileset_genealogy_map_context.md).
Milestone 5 adds [deterministic fuzzy review](tileset_genealogy_fuzzy.md).
Milestone 6 adds [independent map-context assessment](tileset_genealogy_context_assessment.md).
Current commands emit schema version 6. The
milestone 1 design below remains the checkpoint record. `--exact-only` retains
its exact graph behavior.

## Purpose and checkpoint

**HIGH — preservation policy:** CPK-to-MC is not a one-to-one sheet identity.
A conceptual environment may have chapter-local revisions, moved cells, extra
tiles, absent palettes and Android redraws. Every occurrence therefore retains
its source chapter, pack, boot-index entry, native palette and cell coordinates.
The current converter and its resolution priority remain inputs to this tool.

**HIGH — implemented checkpoint:** inventory all supplied scratchpads and Android
sheets, fingerprint native visible pixels, find cross-chapter exact reuse and
reordering, compare distinct artwork for subset/superset relationships, and emit
auditable JSON/Markdown plus optional whole-sheet review images. No GUI changes.
No SP writer or asset conversion is performed.

**HIGH — deliberately deferred:** palette-independent matching, fuzzy matching,
cross-platform map-coordinate correspondence, direct Android per-cell matching,
and leave-one-chapter-out simulation. Their output sections explicitly say
`NOT STARTED` or remain empty. A lack of an exact match is **not** a finding that
a tile is Android-only, historically unique or unreconstructible.

## Running the tool

From `Python/`:

```powershell
python tools/tileset_genealogy.py analyze --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out reports/tileset_genealogy/run-1.json --cache-dir reports/tileset_genealogy/cache --review-dir reports/tileset_genealogy/review-1
```

`--obb` also accepts an existing flat decoded Android folder. Inputs are optional
independently: one scratchpad, any subset of chapters, or Android alone works.
Absent/malformed source files and unavailable entries produce structured warnings;
if no readable sheets remain the CLI fails instead of producing a success report.

```powershell
python tools/tileset_genealogy.py inventory --sp "Prologue=../Mobile/Scratchpads/Chapter1.sp" --out reports/tileset_genealogy/inventory-1.json
python tools/tileset_genealogy.py family --input reports/tileset_genealogy/run-1.json --id "family/mobile/Chapter1/cpk/0/entry/0/palette/0"
python tools/tileset_genealogy.py tile --input reports/tileset_genealogy/run-1.json --id "tile/<SHA-256>"
python tools/tileset_genealogy.py report --input reports/tileset_genealogy/run-1.json
```

The slot example is an **explicit user assignment**, not a built-in historical
alias. By default the source filename stem is the chapter identity and `slot` is
null. Two sources with the same filename identity are rejected rather than merged.
Do not combine `--sp-dir` with `--sp` for the same source.

**HIGH — source safety:** input paths are read only. Existing output files are
refused; use a new run name. CLI reports/cache/review paths cannot point inside
input collections or package, tests, tools, docs, data and Git directories.
An existing disposable cache directory may be reused. Cache and review directories
must be separate. No source-side image, sidecar or converter output is written.
The library's explicit report-writing functions expect the caller to choose a
safe output location; the CLI enforces these path guards.

Generated retail data belongs in `reports/tileset_genealogy/`, whose new local
ignore file excludes all generated contents. No retail blobs or huge generated
datasets are intended for Git. Other output paths are the caller's responsibility.

## Existing readers and evidence

**HIGH — source adapters:** `inventory.py` reuses:

- `ffd.containers.parse_sp`, `load_zip_container` (including the existing OBB
  decoder and decoded folder adapter).
- `MobileTilesetResolver`, `count_cpk_palettes`, resolver `get_palette` and
  `load_android_mc_png` for native image/palette semantics.
- `parse_mpk_index_mobile`, `scan_mobile_mpk_chunks`, `parse_mpkh_index` and
  `parse_android_map_engine` for indexed map-header usage.
- `lookup_mc_for_cpk`, `lookup_cpk_to_mc_override` and `list_custom_palettes`
  for existing evidence resolution.

The analyzer does not duplicate a binary decoder or call converters. It never
invokes mapping repair/save functions. It hashes and retains the exact JSON
objects from `cpk_to_mc.json`, `cpk_to_mc_overrides.json`, `custom_palettes.json`
and `mc_overrides.json`. Unmatched records, saved build recipes, `cell_map`,
flips and force-Android cells remain available under `existing_evidence`.
Build associations across chapters are listed without selecting a different
converter winner. Custom palette pixels are not ingested as native Mobile tiles.

**HIGH — precedence:** manual palette overrides outrank manual chapter overrides;
the existing lookup decides statistical/aggregate fallback and numeric fallback.
The analyzer records both the selected answer and the no-override automated
answer. A disagreement is reported, never used to replace the human answer.
Explicit slot labels can supply a manual-evidence lookup when the filename has no
manual record; filename identity remains intact.

**HIGH — current lookup policy (2026-11-04):** stored per-palette statistical
records remain exposed verbatim, and `lookup_mc_for_cpk` now selects `by_palette`
before the chapter-level statistical answer. Manual answers retain priority.
This fixes a live converter lookup omission; it does not establish new historical
identity or promote statistical links to human confirmations. The analyzer
continues to report the current live lookup. Saved graphs whose binding metadata
differs must be regenerated before a source-bound context assessment is reused.

## Schema version 1

**HIGH — representation:** plain JSON, Python dataclasses and explicit edges;
no graph service or ML dependencies. NumPy and Pillow are already used by FFOracle.

| Record | Identity and meaning |
| --- | --- |
| Source | Absolute source path, source SHA-256 for files, byte size, role; directories additionally have hashes on consumed image blobs |
| Chapter | Actual filename stem, optional explicit slot, available CPK pack numbers, boot-index entry count |
| Sheet occurrence | Mobile chapter/pack/entry/palette or Android MC/variant; native image and cell dimensions, source chunk offset/length/hash, palette metadata, maps and evidence associations |
| Tile occurrence | Sheet reference, native row/column and linear cell number, exact fingerprint, transparency and informative flags |
| Canonical tile | Dimension-sensitive visible-pixel equivalence class; references **all** equal occurrences, including duplicates |
| Candidate family | Connected group of Mobile sheets seeded by manual MC evidence and strong exact-content sheet edges; Android candidate links and review status |
| Edge | Endpoints, relation, confidence, score where meaningful, evidence types, directional counts, grouped per-cell alternatives |
| Provenance vocabulary | Grades for a future reconstruction operation; no milestone 1 donor plan |

Canonical content equality is a mathematical property of rendered pixels.
It is deliberately distinct from conceptual/historical tile identity. Equal
grass pixels at ten cells do not establish a unique ten-way historical mapping.
The canonical tile's duplicate list and the match's `AMBIGUOUS` occurrence status
retain this uncertainty. Per-match method/confidence/evidence identify exact pixel
equality; they do not resolve duplicate-cell identity.

IDs derive from source keys or content hashes. Collections and keys are sorted;
reports have no timestamps, timings or cache-hit counts. The same sources,
identities, paths, evidence and thresholds yield byte-identical JSON. Relocating
source paths changes provenance and therefore changes the JSON, intentionally.

## Fingerprints and performance

**HIGH — exact method:** convert to RGBA, zero RGB only at alpha=0, retain partial
alpha and RGB, then hash `BE-u32(width) || BE-u32(height) || row-major RGBA` with
SHA-256. This excludes cell position from identity and distinguishes dimensions.
No resampling, rotation, flips or padding occur. A nonintegral cell grid is rejected
with a warning rather than silently cropped.

Mobile cells use the converter's existing 16px constant; Android uses its existing
32px constant. Native Android and upscaled Mobile pixels are not called exact.
Hidden transparent RGB normalization is versioned as `rgba-transparent-zero-v1`.
An entire normalized-sheet hash is recorded separately from per-cell hashes.

**HIGH — indexing:** canonical content buckets find exact matches without pairwise
image comparison. An inverted index of distinct informative hashes proposes
cross-chapter sheet pairs. Only these pairs receive set/count comparisons.
An optional content-addressed per-sheet fingerprint cache includes version,
dimensions, cell dimensions and normalized pixels in its key. Truncated or
structurally invalid entries are recalculated. The cache is derived local data,
not an independent source of historical evidence.

**MEDIUM — heuristic safeguard:** entirely transparent and single-color flat cells
are retained in the inventory/content index but cannot support family inference.
At least four distinct informative shared hashes are required by default
(`--min-shared`). Fifty copies of one grass drawing count as one vote. This
reduces obvious false positives, but cannot establish historical identity for
every common modular environment drawing. Map context remains necessary later.

## Sheet evolution and candidate families

**HIGH — exact content relations:** comparisons cover native palettes separately
and always compare different filename chapter identities. Using sets of distinct
nontransparent artwork:

- Equal sequence **and grid coordinates**: `identical`.
- Equal artwork/multiplicity, different arrangement: `reordered`.
- Equal artwork sets with different repetition counts:
  `same_content_different_multiplicity` (retained for review).
- A proper subset/superset: `subset` / `superset` relative to the named source.
- Other shared content: `partial_overlap` or `weak_relation`, using the configurable
  maximum-direction coverage threshold (default 0.5).

Multiplicity, unmatched unique artwork, new unique artwork, unique coverage,
shared informative support and duplicate groups are reported independently.
Blank cells never establish a subset. An exact subset does not mean a physically
smaller sheet: it means fewer distinct visible tile drawings.

**MEDIUM — family inference:** qualifying identical/reordered/subset/superset edges
and manual MC seeds group candidate families. Partial/weak edges never merge
families. Same-content/different-multiplicity edges also stay review candidates.
Numeric and statistical MC links do not seed family union. Different authoritative
manual MC assignments prevent automatic union and produce a disagreement.

A component is only a review group, not a historical assertion; modular shared
subsets can bridge different environments. Multiple nonnumeric MC candidates or
ambiguous duplicate groups mark a family `review_required`. All records say
`historical_descent: not_established`. No source filename ordering implies a
timeline, and Online/Gladiator filenames are not assigned chronology.

## Map context and visual review

**HIGH — milestone 1 map scope:** indexed map identity, source pack, offset,
dimensions, layer structure, sheet slot and palette/variant header references
are inventoried. Android identity is `(mpkh group, pack, map_id)`, never map ID
alone. Unindexed Mobile packs are warned about; heuristic scanning is deferred.
`not_observed_in_parsed_headers` is not proof that a shipped variant is unused.

**NOT STARTED:** Mobile-to-Android map pairing, aligned tile positions,
neighbourhood comparison, tile usage disambiguation and map-based tile edges.
Map IDs, similar dimensions or matching MC IDs alone do not authorize a pairing;
`cross_platform_identity` remains null. Existing Android map annotations are
retained as evidence but are not silently substituted into parsed header facts.

Optional contact sheets prioritize ambiguous candidate groups and show one
Mobile sheet per chapter alongside existing Android candidates, with source IDs,
confidence and mapping evidence. They are whole-sheet review aids; no arrows or
labels assert unimplemented per-cell matches. `index.json` links images to graph
IDs. Cell-level contact sheets are deferred.

## Reconstruction provenance and leave-one-out validation

**HIGH — preservation policy:** historical recovery and playable reconstruction
must remain distinguishable. `reconstruction_grade` defines:

| Grade | Meaning for a target chapter |
| --- | --- |
| GENUINE_TARGET_CHAPTER | Exact native Mobile artwork/palette from that target |
| GENUINE_OTHER_MOBILE | Exact artwork/palette survives in a different Mobile chapter |
| MOBILE_GEOMETRY_REPALETTED | Genuine Mobile geometry with reconstructed palette |
| ANDROID_DERIVED | Pixels originate from Android |
| MANUAL_RECONSTRUCTION | Human-authored approximation |
| UNKNOWN | Insufficient evidence |

An original Android inventory asset is labeled `ORIGINAL_ANDROID`; it becomes
`ANDROID_DERIVED` only as reconstruction material. Custom palette records are
not recovered native palettes. `GENUINE_MOBILE` marks an inventory origin, not
a target-dependent reconstruction promise.

**NOT STARTED:** leave-one-chapter-out donor filtering/simulation. Future work must
remove the excluded target from **every** donor index, palette lookup, family
evidence path and manual recipe before donor scoring. Retaining target pixels for
evaluation only must not expose them to donor discovery. Tests must demonstrate
that a target-only drawing stays unresolved without Android/manual donors, while
a tile in another chapter grades `GENUINE_OTHER_MOBILE`. No such recovery counts
are claimed at this checkpoint.

## Validation and limitations

Run `python -m unittest tests.test_tileset_genealogy -v`. The synthetic suite covers
reordered cells and grid widths, subsets/supersets, additions/removals, duplicate
ambiguity, blank/generic repetition, true palette swaps and small redraws remaining
non-exact, missing palettes/packs, existing CPK/container readers, native palette
metadata, map-header variants without invented cross-platform pairing, cache
recovery, byte determinism, provenance grading, output/source protection, manual
precedence and conflicting manual family seeds. No retail data is required.

On Windows, the existing full suite's subprocess-output test requires UTF-8 child
output: set `$env:PYTHONUTF8='1'` before `python -m unittest discover -s tests -q`.
This is a process setting; no shared test or runner is modified.

**HIGH — known limits:** absence of an exact match does not imply uniqueness;
flat artwork remains inventoried but cannot found a family; raw declared native
palette counts follow current parser fallbacks; custom remaps are retained rather
than evaluated as graph seeds; map references describe headers rather than per-cell
usage; exact Mobile/Android native sizes differ; graph components can overgroup
reused modules; and reports expand with real occurrence provenance (retail JSON
can be large). Directory provenance hashes consumed images, not the entire folder.
Retail runs are read only and their generated reports remain local.

The focused design and CLI usage live here to avoid editing the active session's
shared README, changelog, GUI and `docs/formats/tilesets.md`. A short link and
release-maintenance notes can be added in a later coordinated integration.

Next recommended milestone: **palette-independent genealogy**, keeping native
palette survival separate from reconstructed palette recipes.
