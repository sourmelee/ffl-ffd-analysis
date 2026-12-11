# Character Workshop semantic component library

[Character Workshop](character_workshop.md) · [Development index](README.md)

The library uses authored battle sprite records and runtime member/job
bindings to compare appearances. It proposes separate identity and outfit
details within the same body cut, native sprite index, source and platform.
The Workshop displays each proposed mask on the original frame and keeps
semantic decisions separately from Ports recipes.

## Extract and review

From `Python/`, generate or use a recent native Workshop census, then run:

```sh
python tools/character_components.py audit --census local/character_workshop_native_census_2026-12-11.json --out local/source_audit.json
python tools/character_components.py extract --census local/character_workshop_native_census_2026-12-11.json --out local/character_component_library.json
python tools/character_components.py search --library local/character_component_library.json --role identity --status pending
```

In **Graphics → Character Workshop → Component library**, select a proposed
component and a source occurrence. The window shows an original frame, mask
overlay, and isolated pixels. Search by label, platform, member or job ID,
sprite index, or component ID. Reviewers can enter a name, correct the role
and subtype, and record a reason for accepting, rejecting, or requesting a
change. **Decision history** shows previous decisions. To revise one, select
**Supersede current decisions**. A new `pending` decision reverses a previous
decision without removing its record. Reopen the library after outside edits
to the review folder. The workbench keeps generated data under `local/`.

The backend compares the same member in different jobs and the same job on
different members. It reads the stored palette variant for each member and
holds the native pose, cut, and frame dimensions constant. At a proposed
identity pixel, at least two other jobs agree and at least two other members
in the job visibly differ. At a proposed outfit pixel, the comparison
members agree and at least two other jobs visibly differ. Identical whole
frames count once. The identity pass splits masks by the particular jobs
that corroborate them. Exact RGBA comparisons preserve partial alpha, and
the contrast ignores pixels where a comparison is transparent. The masks
contain visible source pixels. The evidence supports a proposed role and
does not identify hidden anatomy or establish a precise material.

`fforacle.character_workshop.components/1` stores source-scoped families,
pose-level stable component IDs, positions, color fingerprints, and unique
source-frame references with member, job, cut and evidence hashes. Component
grouping requires the same source, role, owner, cut, pose, placement and exact
visible pixels. An alpha silhouette or color partition alone cannot merge
components. Review files are content-addressed and cite the component
revision and the decision IDs they supersede. An unrelated component
addition leaves that binding valid. A changed reference or mask invalidates
it. Parallel unsuperseded decisions appear as a conflict. The acceptance
path verifies the original source again. Component acceptance records
human judgment about the mask and classification. Recipe approval remains
a separate action.

## Exploratory reconstruction evidence

```sh
python tools/character_workshop.py rank --explore --report local/character_workshop_native_census_2026-12-11.json --out local/exploration.json
```

Exploration checks equal native and 2× binary outlines to shortlist
existing masks, then reopens source pixels and verifies alpha, exact
colors or equality partitions. A 2× Android reduction still requires a
lossless round trip. Decisions for rejected, conflicting or
needs-changes masks exclude those regions. Exploration can report single
regions and composites. It records uncovered pixels and explicit
donor/target RGBA pairs for palette-partition matches. The review-gated
mode remains the default. `--reassess` includes existing references
without changing their status. `--limit` sets the number of placements
retained at each search step and caps final proposals per target
(1–25, default 5). Whole-sheet exact results now require both current
source sheets to pass a pixel check.

The exploratory report records evidence for human review. It does not
render replicated game sheets. The original-pixel and future Android-style
workflows require separate compatibility and validation contracts.

## Custom PNG composition

`fforacle.character_workshop.custom_composition/1` supports new
user-authored graphics. The required `target` is `custom_rgba`.
Provide the canvas `size`, a `sources` object keyed by local IDs, and
`layers` in back-to-front order. A source specifies `namespace: "custom"`,
a `file` relative to the recipe folder, and its SHA-256 `sha256`. A layer
specifies the `source`, an exclusive `crop` rectangle, and an `offset`
on the output. Optional `mask_runs` select `[y, x, length]` in the crop.
Optional integer `scale` uses nearest-neighbor sampling. For indexed PNGs,
`index_rgb` maps original index strings to RGB byte triples while preserving
alpha and distinct duplicate-color indices. Sources, masks, and placement
bounds are validated before output. Render into a new PNG under `local/`:

```sh
python tools/character_components.py render-custom --recipe local/custom/example.json --out local/example.png
```

This contract covers deterministic custom layers and palette changes. Ports
adapters, platform layouts, pose timelines, attachment editing and inferred
pixel layers require additional validation before any runtime integration.

## Local results, 2026-12-11

The full source audit indexed four Android OBBs, six Mobile scratchpads,
the handset JAR and Android APK, and listed 18 extracted or derived folders.
Each OBB has 641 named character members and 607 named monster members.
Three OBBs have identical character member bytes by name and the fourth
(`main_mobile.obb`) differs. These are archive member counts, with no
humanoid classification implied. The SPs have 1,954 stored `chpk` palette
occurrences and 1,006 stored `ene` palette occurrences. The latter were
enumerated rather than decoded and did not enter semantic extraction.
The JAR has four embedded bitmaps and neither archive exposed a named
`fldchr` member. The local 7z is recorded as unsupported. Additional
chapter dumps were unavailable. Asset sources listed in the audit are
distinguished from the source set used for semantic extraction.

The decoded baseline regenerated from six scratchpads and
`Android/proper_obb` has 2,595 occurrences, 28,597 frame rectangles, and
26,932 connected-region candidates. There are 1,726 native layouts, 28
Android template layouts, 334 Mobile proposals and 507 unknown layouts.
The audit reran the original 4,653 rectangle exclusions. All 4,653 were out
of sheet bounds for the resolved source occurrence: 1,444 Android and
3,209 Mobile. No secondary slot or nonpositive dimensions contributed to
that measured group. No referenced native record went missing in that
specific rerun. Geometry for sprites outside the sheet remains unresolved.

| Semantic measure | Count |
| --- | ---: |
| Native member/job/pose samples | 8,683 |
| Corroborated component occurrences | 30,376 |
| Identity detail proposals | 722 |
| Outfit detail proposals | 7,676 |
| Accepted / rejected / pending | 0 / 0 / 8,398 |

The decoded census is 329 MB. Indexing repeated source-frame references and
using compact serialization reduced the equivalent semantic library from
the hundreds of MB observed during development to 47 MB. The measured
library extraction took 24.7 seconds including census parsing and writing.
The metadata audit and exclusion replay took 22.2 seconds. In separate
processes, loading the census took 2.9 seconds at 942 MiB peak working set.
Opening the component library to the first real preview took 1.6 seconds
at 200 MiB peak working set. These are local measurements for a single run
of each operation.

The reviewed ranking found zero complete matches and zero composite
proposals. No human mask decisions were available. Exploration produced
290 pending partial proposals across 58 occurrences, including 275 with
multiple regions and 125 with palette transformations. All 290 left visible
pixels uncovered. The 290 alternatives used only 27 distinct selected
donor masks, so raw proposal count overstates donor diversity. Three
candidate occurrences have direct party member or job bindings. For example,
`ChapterOnline.sp` `chpk` entry 22 palette 0 (member 9) has one proposal
with two exact pixels of 6,650 visible. This coverage is insufficient for
restoration. No exact or approximate game sheet was rendered or exported.

Local artifacts include `character_source_audit_2026-12-11.json`,
`character_component_library.json`, and
`character_reconstruction_exploratory_2026-12-11.json`.

## Status against the approved design

| Decisions | Implemented foundation and remaining boundary |
| --- | --- |
| 1, 18 | Independent Workshop backend and FFOracle UI. FFArchitect wiring awaits a validated consumer interface. |
| 2, 3 | Local source and archive inventory. Current decoded scope covers field/battle character and NPC occurrences from selected sources. Monster identity and overlays need adapters. |
| 4, 5 | Comparison-based identity/outfit masks, source-scoped families and reviewable role/subtype taxonomy. Full anatomical hierarchy and mask correction tools remain open. |
| 6, 7 | Indexed evidence and custom indexed palette replay. Canonical palette families and cross-body attachment or compatibility editing remain open. |
| 8, 9 | Matching native battle sprite indices and member/job associations. Synchronized animation sets and field/battle identity joins remain open. |
| 10 | Source crop, overlay, isolated mask and editable semantic labels with decision history. Integrated pixel and layer editing remain open. |
| 11, 12 | Review-gated and exploratory ranking with exact-region, recolor and uncovered-pixel counts. Full restoration, inferred-pixel editing and promotion remain open. |
| 13, 14, 15 | Custom PNG recipe replay. Character creation, reusable job templates, portable packs and seeded generation remain open. |
| 16, 17 | Versioned local evidence, decisions and custom RGBA composition. Android, Mobile and FFSeraph runtime exporters remain open. |
| 19, 20 | Local provenance separation, experimental classification and append-only reviews; semantic extraction now feeds the next reconstruction investigation. |

The next implementation milestone is to establish reviewed pose
correspondence for a small set of unresolved party assets and measure
coverage by pose before extending reconstruction search. Component consumers
should start from stable component and source references and make runtime
validation explicit. FFSeraph, FFArchitect and FFTrainman need no changes
for this analysis.

The [party pose alignment workbench](character_party_poses.md) now measures
that coverage and provides the visual review path.
