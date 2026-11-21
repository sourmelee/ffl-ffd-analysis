# Independent map-context assessment — milestone 6

[Documentation home](../README.md) · [Section index](README.md)

2026-10-21. Implementation: `ffd/tileset_genealogy/context_*.py`; command:
`tools/tileset_genealogy.py assess-context`. Schema version 6. Builds on
[map-context proposals](tileset_genealogy_map_context.md) and
[fuzzy review](tileset_genealogy_fuzzy.md), preserving the separate
[held-out donor experiment](tileset_genealogy_leave_one_out.md).

## Purpose and boundary

**HIGH — preservation policy:** a fuzzy proposal can be assessed against map
placements only after the map identity has independent support. A tile match
cannot establish a map pair and then use that same pair to confirm itself.
Automatic layout candidates therefore remain unconfirmed review material.

This command adds a one-way assessment graph. It does not change fuzzy scores,
ranking, ambiguity, manual answers, canonical tiles, families, map identities,
converter output or held-out recovery counts. Supporting one native occurrence
does not select every cell or palette in its artwork class. No writer is included.

## Commands

From `Python/`, reuse a saved fuzzy report made from the same inputs:

```powershell
python tools/tileset_genealogy.py assess-context --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --fuzzy-report reports/tileset_genealogy/fuzzy-1.json --out reports/tileset_genealogy/context-1.json --cache-dir reports/tileset_genealogy/cache --review-dir reports/tileset_genealogy/context-review-1
python tools/tileset_genealogy.py assess-context --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --fuzzy-report reports/tileset_genealogy/fuzzy-1.json --map-pairs independent-map-pairs.json --no-layout-review --out reports/tileset_genealogy/confirmed-context-1.json
python tools/tileset_genealogy.py report --input reports/tileset_genealogy/context-1.json
```

`--map-pairs` is optional. Without independent confirmations, the output reports
that absence and can produce unconfirmed review crops; it invents no confirmations.
`--no-layout-review` disables the existing automatic proposal pass. `--review-limit`
bounds image pages, default eight. The saved fuzzy file is read-only and hashed
in output provenance. The tool does not rerun its expensive similarity search.

Any available source subset works when the fuzzy report was generated from that
same subset. Source paths, artifacts and consumed native metadata must match.
After changing sources/mappings or relocating them, generate a fresh fuzzy report
rather than silently joining stale evidence. Existing output files and source-side
report/cache/review writes remain protected. Generated retail data stays ignored
under `reports/tileset_genealogy/`.

## Saved-graph binding

**HIGH — implemented (`context_binding.py`):** before reading placement evidence,
validate the saved milestone-5 fuzzy graph against the current corpus:

- supported schema 5/6, descriptor version and Android projection;
- exact source/evidence records, including file hashes and actual path identities;
- complete sheet records, source CPK chunk/MC blob hashes and native metadata;
- every reported native tile's fingerprint, geometry and occurrence identity;
- closed, unique query/class/candidate references and correct tier-derived IDs;
- complete Mobile native and Android projected-equal occurrence alternatives;
- original Android crop fingerprints and freshly recomputed 32-to-16 projections;
- literal review-only flags, material provenance, finite scores, confidence and
  ambiguity types/cardinality;
- freshly reassessed manual/build evidence and the retained-conflict action.

Projection checks cache by native content, avoiding repeated work over duplicate
cells and variants. Android folder inputs bind individual consumed MC blobs rather
than pretending the whole directory has one hash. Saved fuzzy scores/ranking are
review metadata, not recomputed or statistically certified by this command.

In-memory synthetic corpora may have no collection artifacts only when both sides
lack them; output explicitly labels `synthetic_native_occurrences_only`. The CLI's
real inventory supplies artifact records. Production evidence cannot drop its
source records and silently obtain synthetic binding.

## Independent confirmation format

**HIGH — new command only:** the older `map-context` manifest remains unchanged.
This assessment requires stronger fields on every confirmed row:

```json
{
  "pairs": [{
    "mobile": "mobile/ChapterA/mpk/0/map/7",
    "android": "android/mpkh/2/pack/0/map/99",
    "confirmed": true,
    "mobile_sha256": "<actual 64-digit map-record hash>",
    "android_sha256": "<actual 64-digit map-record hash>",
    "layers": [[0, 0]],
    "evidence": "Describe independent identity evidence",
    "independent_of_tile_matching": true,
    "identity_basis": "event_or_story_review",
    "review_reference": "Actual research note, source offsets or external reference"
  }]
}
```

This is an illustrative schema, not a claim about retail maps. Supported bases
are `manual_map_review`, `event_or_story_review` and `external_reference`.
Both exact current map hashes, a nonempty evidence description/reference and
`independent_of_tile_matching: true` are mandatory. Unknown identities, stale or
missing hashes, duplicate rows and malformed layer alignment fail explicitly.
Aligned layers must exist, be complete and have equal map dimensions, preserving
their original indices. No general translation/resizing registration is attempted.

Independence is a recorded reviewer attestation. Software cannot prove the truth
of its text. A fuzzy match, numeric map ID, common MC binding or equal dimensions
is not independent identity evidence. Generated drafts always contain
`confirmed: false`, `independent_of_tile_matching: false` and empty review text.
Importing a draft does not approve it. Even a strong automatic content candidate
cannot supply independent support through this command.

## Occurrence-specific observations

**HIGH — implemented (`context_assessment.py`):** reuse existing verified map
models and tile-word resolution. At each aligned position, retain actual Mobile
chapter/CPK/palette/cell and Android MC/variant/cell, layer/slot, requested/resolved
variant and map-pair identity. Variant-0 fallback remains visible. Missing native
palettes/references are not substituted into a plausible source.

Static support requires fresh known animation status, explicit CAPK record count
and an in-bounds nonanimated base cell on both sides. Unknown, palette-animated
or animated cells remain unverified observations. The read-only map adapter now
also records the exact `capk.dat` SHA-256 where available; missing attributes
remain unknown. No parser or animation semantics changed.

Observations group **actual occurrence pairs**, not entire fuzzy artwork classes.
They record raw and deduplicated coordinate counts, up to eight samples, a full
coordinate-stream digest, map-pair IDs, raw manual evidence and neighbourhood
counts. Supporting a single native Android variant cannot support other variants
that merely collapse to the same 16px projection.

Deduplication keys include Mobile source-artifact identity, both raw map hashes,
aligned layers and coordinates. Repeated/renamed copies retain their displayed
map IDs but do not inflate independent hashed-map counts for the same occurrence
pair. Neighbourhood witnesses use other exact/projected-palette/manual drawings;
the tested drawing and fuzzy matches are excluded from that count.

An observation can have HIGH confidence in a static placement under an attested
map identity. That confidence describes the parsed placement, not historical tile
identity or permission to override a conflicting manual remap. The candidate's
original confidence, ambiguity, incomplete search, manual evidence and provenance
remain unchanged. All output still requires review.

## Assessment states

| State | Meaning |
| --- | --- |
| `NOT_ASSESSED_MOBILE_TO_MOBILE` | Direct cross-Mobile triangulation is outside this checkpoint |
| `NO_INDEPENDENT_MAP_EVIDENCE` | No attested pair for the query chapter |
| `UNOBSERVED_IN_CONFIRMED_MAPS` | No readable relevant placement in supplied confirmations |
| `UNVERIFIED_BASE_CELL_OBSERVATIONS_ONLY` | Placements exist but static status is unverified/animated |
| `COORDINATE_SUPPORTED_MEMBER_PAIRS` | Specific native members occur at aligned static positions |
| `MIXED_COORDINATE_OBSERVATIONS` | Supporting and alternative placements coexist |
| `OBSERVED_ALTERNATIVE_AT_COORDINATES` | Another destination occurs at the observed positions |

Absence is **unobserved**, not rejection. An alternative is local placement
evidence, not a global disproof of a related drawing elsewhere. Unresolved source
placements are listed separately. None of these states resolves every class
alternative or establishes a reconstruction donor.

## Review artifacts and provenance

The JSON links the hashed saved fuzzy input to bound native occurrences, map
inventory, independent confirmations, unconfirmed proposals, observation groups,
diagnostics and per-candidate assessments. Newly observed alternative cells are
included in native provenance even if absent from the original fuzzy shortlist.

Optional pages show aligned map crops with highlighted coordinates, the actual
Mobile member, a proposed Android preview and the observed Android member. Map
previews explicitly scale Android to 16 pixels per cell; native cell previews use
original colours. Missing references are marked. Draft map confirmations are
ranked for review, with no preselected confirmation/independence claims.

Android material remains `ANDROID_DERIVED` if used. A fuzzy Mobile revision keeps
`UNKNOWN` reconstruction grade. Family, map and independently rebuilt held-out
donor graphs are never mutated or fed this assessment.

## Validation and limitations

```powershell
$env:PYTHONUTF8='1'
python -m unittest tests.test_tileset_genealogy_context tests.test_tileset_genealogy_context_binding tests.test_tileset_genealogy_context_assessment_robustness -v
python -m unittest discover -s tests -q
```

Tests cover stale/tampered source and native identities, hidden projected-equal
alternatives, manual conflict suppression, invalid confirmation attestations,
source hashes, layer alignment, animation uncertainty, actual member support,
variant fallback, local alternatives, alias deduplication, own-drawing exclusion,
unchanged ambiguity/provenance/recovery graphs, deterministic output, CLI safety
and draft review generation. Independent synthetic confirmations test positive
paths without claiming any retail map was confirmed.

**MEDIUM — known limits:** independent review must be supplied; the program cannot
manufacture it. Strict layout proposals miss resized or changed maps. Direct
Mobile-to-Mobile triangulation and global spatial registration are unimplemented.
Animated frames/palette state are not simulated. Android folder provenance hashes
consumed images, map records and attribute blobs rather than every folder file.
No fuzzy score is a historical probability. Shared parser contracts, oracle
vectors, manual JSON, converters, GUI, README/changelog and format documents remain
untouched during concurrent work; links there remain deferred.

Next recommended milestone: **map-context correspondence backed by independent
event/entrance evidence** for the targeted retail review pair. It has not begun.
