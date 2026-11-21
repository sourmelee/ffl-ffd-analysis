# Deterministic redraw candidates — milestone 5

[Documentation home](../README.md) · [Section index](README.md)

2026-10-21. Implementation: `ffd/tileset_genealogy/fuzzy*.py`; headless command:
`tools/tileset_genealogy.py fuzzy`. Schema version 5. Builds on
[native genealogy](tileset_genealogy.md), [palette evidence](tileset_genealogy_palette.md),
[map context](tileset_genealogy_map_context.md) and
[held-out validation](tileset_genealogy_leave_one_out.md).

## Purpose and preservation boundary

**HIGH — policy:** related artwork can survive as a redraw, while exact pixels
or a bijective palette topology no longer match. This command proposes auditable
review candidates for such unresolved drawings. It does not merge canonical tiles
or families, confirm maps, overwrite human mappings, alter converter output,
increase held-out recovery counts, synthesize palettes or reconstruct chapters.

An original Mobile donor drawing retains genuine Mobile material origin. A fuzzy
revision does not establish exact target recovery, so its reconstruction grade is
`UNKNOWN`. Every Android candidate remains `ANDROID_DERIVED` if used, including
projected pixel matches. The tool never calls an Android redraw recovered Mobile.

## Running the tool

From `Python/`:

```powershell
python tools/tileset_genealogy.py fuzzy --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out reports/tileset_genealogy/fuzzy-1.json --cache-dir reports/tileset_genealogy/cache --review-dir reports/tileset_genealogy/fuzzy-review-1
python tools/tileset_genealogy.py fuzzy --sp-dir ../Mobile/Scratchpads --mobile-only --out reports/tileset_genealogy/fuzzy-mobile-1.json
python tools/tileset_genealogy.py report --input reports/tileset_genealogy/fuzzy-1.json
```

Inputs use the existing inventory/container/resolver APIs; no binary reader is
forked. Any available chapter subset is accepted. Native Mobile image buffers are
required for descriptors; missing buffers remain explicitly unassessed. Android
input is optional, and `--mobile-only` disables loading it. Existing report files
are refused. Source/evidence directories remain protected from report/cache/review
writes. Retail outputs stay local and ignored under `reports/tileset_genealogy/`.

| Option | Default | Meaning |
| --- | ---: | --- |
| `--min-score` | 0.94 | Minimum review similarity, allowed 0.8–1 |
| `--signature-radius` | 7 | Approximate 64-bit signature Hamming radius, allowed 0–7 |
| `--max-bucket` | 256 | Skip broader index postings in full, recording their sizes |
| `--max-candidates` | 8 | Retained artwork groups per source query/platform; omitted groups counted |
| `--review-limit` | 8 | Native-crop contact-sheet pages, six comparisons per page |

An ordinary `analyze` run marks fuzzy analysis `NOT_REQUESTED`. Older map/held-out
reports' deferred fuzzy fields describe their own integration boundary; this
standalone command does not change their graph or donor behavior. `family`/`tile`
queries still target ordinary genealogy reports, not fuzzy review reports.

## Mobile first and position-independent classes

**HIGH — implemented (`fuzzy.py`):** group informative native Mobile cells by their
existing dimension-sensitive exact RGBA fingerprint, retaining every occurrence.
Construct a query for each `(chapter, artwork)` only if no other chapter contains
the exact pixels or the existing exact alpha/colour-equality topology. Stronger
evidence is exhausted first. Flat/transparent cells cannot originate fuzzy queries.
Source chapter numbers and cell positions never select matches.

Finish every cross-chapter Mobile search before creating Android descriptors.
Mobile candidates never include the query's own chapter. Android searches remain
a separate tier even when a Mobile revision candidate exists; no automatic donor
winner is chosen. Android projected exact and topology buckets precede its fuzzy
search. A missing fuzzy proposal is not an `ANDROID_ONLY` or `UNIQUE_MOBILE` claim.

Mobile descriptors use native 16×16 crops. Android uses the fixed existing
`pillow_nearest_2x_32_to_16_v1` projection. Projected artwork classes are explicitly
named separately from native canonical tiles and retain original MC/variant/cell
occurrences. The projection can discard Android detail; equal projected pixels
do not establish equal original drawings or native Mobile origin.

## Explainable descriptor

**HIGH — deterministic representation (`fuzzy_descriptors.py`):** normalize RGBA
using the existing transparent-RGB-zero rule. Preserve partial alpha. Descriptors
contain 256 alpha samples, 256 normalized luminance samples, 480 binary local
colour boundaries, two 64-bit retrieval signatures and raw luminance contrast.

Local boundaries compare adjacent RGBA pixels horizontally and vertically.
They avoid the unstable first-seen colour-label numbering used by exact topology:
a changed first pixel must not renumber an entire fuzzy drawing. First-seen
topology remains authoritative for the earlier exact palette-equivalence test.

Luminance uses integer weights `(77R + 150G + 29B) >> 8`, premultiplied by alpha,
then stretched by the tile's nonzero min/max contrast. Absolute horizontal and
vertical gradients describe local luminance detail. A zero-contrast tile cannot
supply the visual score.

| Component | Definition |
| --- | --- |
| Boundary similarity | Dice overlap of positive local boundaries |
| Alpha similarity | `1 - mean absolute sample difference / 255` |
| Luminance similarity | Same distance over normalized luminance samples |
| Gradient similarity | Same distance over absolute gradient samples |
| Structural score | `0.85 × boundary + 0.15 × alpha`, only when both boundary counts are 8–432 of 480 |
| Visual score | `0.55 × luminance + 0.30 × gradient + 0.15 × alpha`, only with nonzero contrast |
| Review score | Larger eligible structural/visual score, rounded to six decimals |

Alpha similarity must independently be at least 0.98. Almost-empty structure and
almost-all-different boundaries cannot supply a structural score. This prevents
opaque alpha masks or high-colour noise from being sufficient evidence alone.
Scores remain heuristic similarities, **not historical probabilities**. Local
boundaries can agree despite different global colour partitions, and a score of
1 does not turn a fuzzy proposal into exact or bijective recolour evidence.

## Indexing, limits and cache

**HIGH — bounded retrieval:** derive an 8×8 shape signature from any boundary in
each 2×2 block, and an 8×8 luminance signature from block values above the global
mean. Index each available signature in eight 8-bit bands. Retrieve their union,
then filter by the full signature radius before detailed scoring. A Hamming
radius at most seven guarantees an unchanged band when those signatures are
eligible and their postings are not skipped. It does not guarantee that every
visually similar drawing falls within that signature radius.

Postings above `max_bucket` are skipped entirely and their channel/band/size
recorded. No lexicographically first-N bucket slice becomes a false best match.
At the default limit, at most 4,096 distinct posting members can reach the radius
filter per query before duplicate removal. Descriptors are deduplicated by
normalized 16px pixel content; detailed symmetric content-pair scores are reused.
The algorithm does not compare every native occurrence against every other one.

Retrieval is explicitly approximate. An absent candidate can reflect signature
radius, broad-posting overflow, missing descriptors or score gates. Candidate
display limits retain ranked groups with explicit omission counts. Scores within
0.01 remain ambiguous, and omissions make the retained ranks ambiguous. Repeated
cells remain grouped alternatives. A sole retrieved candidate is labelled unique
only within the retrieved set, never historically unique. `search_incomplete`
also exposes overflow/omission on the edge itself.

The separate disposable `fuzzy-descriptors-v1.json` cache stores packed features,
content keys, descriptor version and a checksum. Structural/checksum errors cause
recomputation. Writes use a temporary file and atomic replacement. Existing native
fingerprint-cache semantics remain unchanged. Cache hits and timings never enter
the deterministic evidence JSON; the same inputs and thresholds yield equal JSON.

## Manual evidence and confidence

**HIGH — precedence (`fuzzy_evidence.py`):** manual MC/variant assignments remain
strongest. Numeric fallback supplies no family context. Same manual family or at
least four distinct informative exact drawings in a cross-chapter sheet pair can
support confidence; statistical MC agreement remains weaker context. Context does
not alter image scores, impose cell equality or restrict discovery to one MC.

Manual family disagreement describes family context, not proof that individual
artwork cannot be reused across those families. It prevents confidence promotion
and is retained alongside the visual candidate. Saved local remap disagreements
also remain visible. All conflicting proposals are LOW confidence with
`retained_manual_answer_review_required`.

Saved builds use exact source chapter/entry and destination variant with the
existing nonnumeric MC binding. Explicit aliases use the existing resolved lookup
label. Records, `flip_h`, force-Android and remote-source fields are preserved.
Flips are not applied; remote recipes are not reinterpreted. Force-Android cells
never become Mobile material or native visual witnesses.

`manual_seed_validation` separately assesses available scoped remaps, even when
the expected pair is outside the fuzzy shortlist or below threshold. Remote and
flipped recipes remain explicitly unassessed; missing/flat descriptors remain
unavailable. A poor score is a matcher limitation, never permission to change a
human answer. Seeds are scoped observations per source palette, not necessarily
distinct raw manual records.

Automatic confidence is at most MEDIUM: score at least 0.98, supporting manual or
shared exact context, no tied/omitted rank, no posting overflow and no manual
conflict. Other proposals remain LOW. Every candidate requires review and sets
historical identity, family grouping, map pairing and held-out integration false.

## Output and review

The report contains source metadata, chapter/sheet/native tile provenance,
analysis artwork classes, unresolved source queries, candidate graph edges,
score components, evidence/context, search diagnostics, manual seed validation
and reconstruction-policy distinctions. Native canonical graphs remain separate.

Optional contact sheets show original Mobile and original destination crops,
score/route, confidence, source count, ambiguity, provenance and manual conflicts.
When alternatives exist the image explicitly shows preview 1 of N; all native
occurrences remain in JSON. The image index references complete candidate IDs.
No neural matcher, generated pixels or heavyweight dependency is used.

## Validation and known limitations

```powershell
$env:PYTHONUTF8='1'
python -m unittest tests.test_tileset_genealogy_fuzzy tests.test_tileset_genealogy_fuzzy_evidence tests.test_tileset_genealogy_fuzzy_robustness -v
python -m unittest discover -s tests -q
```

Synthetic tests cover first-pixel changes, palette permutation plus redraw,
alpha/noise traps, partial alpha, reordered cells, repeated grass, tied and
omitted candidates, same-chapter exclusion, manual precedence, source-image
reuse, Android-derived provenance, complete graph references, cache corruption,
determinism, CLI safety and unchanged exact/palette/held-out results.

**LOW — inference limits:** generic modular art can produce high visual scores.
Substantial Android redraws often fail the conservative gate. No flips, rotations,
translations, frame simulation or general structural registration are attempted.
No chronology or descent is inferred. Reconstructed palettes are not native
palette recovery. Map context is not consumed, and no fuzzy edge automatically
becomes a content witness for map identity or a held-out donor.

Retail inspection reinforces those limits: most candidates are ambiguous and
many signature postings are broad. The manual remap benchmark has many threshold
misses. These are reported explicitly rather than hidden by relaxing thresholds
or treating the shortlist as complete. Generated retail measurements stay local.

Shared parser contracts, oracle vectors, manual JSON, converters, GUI, README,
changelog and format documents remain untouched while the other session is active.
Their integration links can be added in a coordinated documentation update.

Next recommended milestone: **map-context correspondence**, using independently
reviewed map identities to assess redraw proposals without circular confirmation.
