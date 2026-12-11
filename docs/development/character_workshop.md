# Character Workshop

The [semantic component library](character_components.md) adds a separate
workflow for comparing native poses, labeling component masks, and reviewing
their corroborating appearances. The counts for milestones 1–4 below describe
the connected-region baseline.

The independent `ffd.character_workshop` backend indexes original source occurrences,
compares visible pixels and palette partitions, and proposes visible connected-region
masks for human review. Generate a census with `tools/character_workshop.py` and
open it in **Graphics → Character Workshop**. The census and visual review read
source files and write new JSON reports or decisions. **Ports → Character Lab**
provides graphical recoloring.

## Inspection and scope

Inspected before implementation: `characters/parser.py`, `mobile/images.py`,
`mobile/field_chara.py`, `services/graphics.py` native character ownership,
`ports/sources.py`, `ports/character_recolor.py`, Character Lab, the existing
sprite mappings, tileset genealogy fingerprints/palette comparisons, and unified
graphics review documentation. The repository was clean at intake. The workspace
root is not a Git repository; `Python/` is the FFOracle checkout.

Adapters reuse `parse_sp`, raw `load_obb_as_dict`, `convert_for_proper_mode` and indexed
`entry_image`. No conversion writer or recipe-catalog updater is called.
Palette partition matching follows the existing genealogy principle of a
bijective color partition with exact alpha, implemented here without a dependency
on the tileset domain. Original Mobile indices remain separately fingerprinted:
equal RGB colors must not erase distinctions between native palette slots.

## Running a census

From `Python/`, using your installed Python interpreter:

```sh
python tools/character_workshop.py census --mobile ../Mobile/Scratchpads/Chapter1.sp --android ../Android/proper_obb --out local/workshop.json
python tools/character_workshop.py census --mobile path/to/chapter-extracted-folder --android path/to/version.obb --custom path/to/custom-png-folder --out local/another-workshop.json
```

Repeat `--mobile`, `--android` or `--custom` for distinct available versions.
Mobile accepts scratchpads or flat extracted directories containing `chpk.dat`.
Android accepts OBBs or flat extracted directories containing `fldchrN_P[_K]`
PNG/INP/ICP DAT members. Custom accepts flat PNG directories and always uses the
`custom` namespace. There is no implicit recursive filesystem search, download,
source extraction, chapter completion claim or inferred retail version label.
Directory identity hashes the sorted consumed member names and hashes; container
identity hashes complete container bytes. Absolute source paths are in local
reports. Review those paths before sharing reports.

Outputs must be new files outside supplied inputs and authoritative FFOracle
code/data/docs directories. Create the destination directory first. Prefer
ignored `local/` for reports, which can exceed 100 MB. Missing sources and decode
failures stay visible in `warnings`; a successful command alone does not mean
complete coverage. Inspect `sources`, `counts` and `warnings` together.

## Evidence and frame contracts

`fforacle.character_workshop/1` contains source metadata, per-occurrence provenance,
sheet fingerprints, original indexed palette metadata where available, layouts,
extraction candidates, and separate sheet/component grouping indexes.
Occurrence IDs bind source path, container/member hashes, platform, namespace,
entry and native palette. Sources are retained even when pixels are duplicates.
Moving a source or changing consumed data intentionally requires a new review.

- `exact`: dimensions and RGBA, with RGB beneath fully transparent pixels zeroed.
- `shape`: dimensions and complete alpha values. This only establishes silhouette.
- `palette_partition`: dimensions, complete alpha and first-seen visible color
  equality labels. Equality establishes a bijective recolor pattern, not identity,
  compatibility, history or a usable cross-platform conversion.
- `canonical_palette_rgba`: the palette associated with those first-seen labels.
  Original indexed palette/indices are recorded separately and are never rewritten.

Groups stay within provenance namespaces and are `evidence_only`, even for exact
pixels. Component fingerprints crop a masked region to its bounds for comparison;
its original frame rectangle, bounds and mask runs preserve placement. The report
does not collapse occurrences or create authoritative canonical library entries.

Mobile field uses boot §19 with sheet and palette ownership from `chara_set.dat`
and map NPC headers. Mobile battle uses party bank 0 of `btlanm.dat` with
member, job and status model bindings. Android field uses the record at byte
`0x28` of type-0 map actor headers, with model and palette at `0x2b–0x2d`.
`InitEventDataOfChara` supplies these values and `SetCharaAnimeControl` selects
the field record. Android battle and menu companions use `btlanm_sp.dat` bank 0
with member, job, status model and menu bindings. The Android rects use the
engine UV order from `AnmRecord`, independent of the legacy conversion parser.

- `native` means at least one in-bounds rectangle from a source-local binding.
- `native_template` identifies an Android 256×512 atlas using the existing
  documented field template without a direct owner. Some directly bound battle
  sheets also carry field template rectangles, labeled separately in their evidence.
- `proposed` is a Mobile 16×24 dimension-based grid fallback.
- `unknown` means no usable supported layout. Alternate frame rules, unbound
  palettes, scripted changes and additional monster banks can require other evidence.

The census deduplicates identical rectangles, retains member hashes, record/sprite
indices and ownership labels, and records missing records and excluded out-of-bounds
or non-primary texture-slot rectangles. Native counts represent available
geometry and can include incomplete records. Frames are source texture
rectangles. The review does not assemble layered animations or play their timelines.
For explicit layouts, first obtain occurrence IDs, then pass `--layouts file.json`:

```json
{"occurrence-id-from-report": {"frames": [[0, 0, 16, 24]], "evidence": "describe the native record or human layout review"}}
```

Every rectangle is validated against source bounds. Explicit layouts remain
`supplied_for_review`; arbitrary evidence text is not verification. Unbound layout
IDs create warnings. An explicit layout takes precedence and retains any native
record evidence on the layout.

Each frame is segmented into 4-connected nontransparent regions, with exact alpha
retained for comparison. Masks use frame-local `[y, x, length]` runs; bounds are
exclusive `[left, top, right, bottom]`. Candidates have frame parents and an unknown
semantic role. Connected pixels may combine an entire person; detached hair or
accessories may become separate regions. This cannot expose hidden body pixels,
identify clothing, recover occlusion, or guarantee useful reusable body parts.
No pixels are synthesized and no inferred body layer is stored.

## Human review

**Graphics → Character Workshop** opens `local/character_workshop_census.json`
when present, otherwise the latest dated native census. The Open census button
can switch to another report. Filter sheets by
platform, source, member or layout status. Choose a sheet, frame and mask to see
the original crop, a tinted overlay and isolated source pixels. Supply a reviewer,
decision and rationale, then save to a new JSON path. Reopen the census to refresh
preview data. Current reports check source and member hashes before preview and
save. Older milestone 1 reports use a member hash check because their directory
identity covered fewer members.

```sh
python tools/character_workshop.py review --report local/workshop.json --candidate ID --decision needs_changes --reviewer "Your name" --note "Region includes torso and arms; split manually" --out local/review.json
```

Decisions are `accept`, `reject`, or `needs_changes`, with required reviewer and
rationale. This writes a separate `fforacle.character_workshop.review/1` event,
bound to the entire report and candidate hashes. `validate_review(report, review)`
rejects stale/edited bindings. Human attribution is entered text, not authenticated
identity. Acceptance concerns the proposed region only: it never changes the
report, marks source art verified, or promotes a conversion recipe. All automatic
candidates remain experimental (or custom). Even exact groups need explicit
downstream review and target validation. Existing unified graphics feedback and
recipe catalogs are separate contracts and are untouched.

## Rank Mobile reconstruction candidates

Choose **Mobile targets** or **Android donors** in the Workshop view. The Mobile
queue shows original sheets with candidate masks that lack both an exact Android
sheet match and a reference in the approved catalog. The Android queue shows
original donor masks. The decision filter starts at **Pending**. Select a row to
see the crop, its mask overlay, and the isolated pixels. Enter your reviewer name,
decision, and rationale, then choose **Save and advance**. The queue retains your
reviewer name while you work and reads saved decisions when reopened or reloaded.

The queues prioritize masks with the same binary outline across platforms,
including an Android outline twice the size of its Mobile counterpart.
**Find counterpart** jumps to a candidate in the other queue, preferring a
pending decision. This hint compares pixel locations only. Ranking checks the
accepted pixels and alpha before offering a composite.

Decisions save by default under `local/mask_reviews/`. **Review folder…** can open
another folder. **Reload decisions** refreshes the selected folder after edits
or imports. Conflicting decisions appear in the **Conflicts** filter and stay
out of ranking. Use one current decision per mask in the review folder. Each
record remains bound to its original census.

Choose **Rank reviewed masks…** to run against the saved decisions in the current
folder and write a new result JSON. The CLI uses the same default decision folder.
Use the candidate ID in the ranking to record a separate composite decision
after comparing the listed target and donor masks:

```sh
python tools/character_workshop.py rank --report local/character_workshop_native_census_2026-12-11.json --out local/reconstruction.json
python tools/character_workshop.py review-composite --report local/reconstruction.json --candidate ID --decision needs_changes --reviewer "Your name" --note "Review placement across poses" --out local/composite_decision.json
```

Use `--review-dir` to select another directory or pass individual decisions using
repeatable `--review`. The ranker checks census and mask hashes.
An accepted mask with a conflicting current decision is excluded. It reloads
source sheets to verify the accepted pixels before comparing them. The default
catalog is `data/approved_ports.json`. Catalog coverage checks the source
chapter, entry and palette against enabled character recipes whose named
Android target is present. It measures recipe references, with no conversion
or runtime validation. Exact sheet matching compares native dimensions and
visible RGBA before any layout or scale transforms.

Composite options place at least two nonoverlapping accepted Android masks
into accepted Mobile mask positions. They compare visible RGBA first and
also admit matches with equal alpha and a bijective color partition. An
Android mask can be reduced from 2× only if nearest-neighbor expansion
restores every pixel. The bounded search keeps up to five proposals, ranked
by covered pixels, exact pixels and part count. Coverage uses the union of
placed target coordinates and the original sheet's visible pixel count.
Palette-partition matches do not establish that one palette transform works
across every part. The report retains the part IDs, positions, review hashes,
scales, exact pixel counts and uncovered pixels. Geometry outside the
accepted target masks remains a gap. There are no synthesized pixels,
animation compatibility claims or deployable recipes.

Every composite is pending, including those whose parts cover the complete
visible sheet exactly. Composite review writes a new record bound to the
ranking and proposal. It leaves the original ranking and Ports recipe
catalogs intact.

### Milestone 4 local queue and ranking

The local census populated both queues and rendered source, overlay and
isolated previews for each platform. The Mobile queue has 15,491 masks across
1,158 unmatched occurrences. The Android queue has 7,021 masks. Outline hints
appear on 380 Mobile masks and 562 Android masks. These counts describe the
queue, with no pixel match or human decision implied by the hint.

The rerun read zero saved human decisions from the default review folder. Of
1,954 Mobile occurrences, 343 have active catalog references and zero have
an exact native-size Android whole-sheet match. Among the 1,611 remaining
occurrences, 1,158 await a first accepted mask and 453 have no extracted
mask. With zero accepted Android donors the ranker produced zero composites.
The result is in ignored `local/character_workshop_milestone4_ranking_2026-12-11.json`.
The end-to-end synthetic test saves both target and donor decisions in the
workbench, ranks them, and checks that an exact proposal still awaits review.

### Milestone 3 local coverage

The existing native census contains 1,954 Mobile `chpk` occurrences, including
non-character pictures with unconfirmed roles. Against its 641 Android assets
and the approved catalog, 343 Mobile occurrences had a catalog reference and
zero had an exact native-size Android whole-sheet match. Of the 1,611 remaining
occurrences, 1,158 had extracted masks but no accepted target masks and 453
had no extracted masks. The run had zero accepted Android donors and produced
zero composite proposals. The results are in ignored
`local/character_workshop_reconstruction_2026-12-11.json`.

The two-donor synthetic fixture exercises lossless scaling, full visible
coverage and the separate composite decision. This fixture is independent of
the local asset coverage counts.

## Milestone 2 coverage, 2026-12-11

The census used the same six scratchpads and `Android/proper_obb` as milestone 1.
All 2,595 occurrence member hashes matched the earlier census.

| Platform | Occurrences | Direct native | Native field template only | Proposed grid | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mobile | 1,954 | 1,158 | 0 | 334 | 462 |
| Android | 641 | 568 | 28 | 0 | 45 |

It produced 28,597 frame rectangles and 26,932 mask candidates with zero reported
decode warnings. Of the Android occurrences, 319 had usable direct field
rectangles. The census excluded 4,653 non-primary-slot or out-of-bounds sprite
references across 445 occurrences. Coverage counts describe occurrences with
available geometry. They do not measure complete poses, animation keys or
reviewed masks. Output is in ignored
`local/character_workshop_native_census_2026-12-11.json`.

The 11 Workshop tests and 14 graphics workbench tests passed. A workbench
smoke check loaded the full census and displayed three previews on both a local
Mobile field crop and an Android battle crop. The test for saving a review used
a synthetic fixture. The full FFOracle test suite was not run.

## Milestone 1 baseline, 2026-12-11

Read-only inspection found the following available scratchpads. Counts are stored
entry slots and decoded native palette occurrences, not character identities.

| Source | chpk entry slots | Palette occurrences |
| --- | ---: | ---: |
| Chapter1.sp | 127 | 247 |
| Chapter3.sp | 158 | 332 |
| Chapter4.sp | 163 | 317 |
| Chapter5.sp | 166 | 326 |
| ChapterGladiatorHall.sp | 218 | 485 |
| ChapterOnline.sp | 127 | 247 |

The six scratchpads plus `Android/proper_obb` decoded 2,595 occurrences: 1,954
Mobile and 641 Android sheets, with zero decode warnings. There were 820 proposed
field layouts, 1,775 unknown layouts and 14,036 connected-region candidates.
Sheet group counts were 414 exact, 231 palette-partition and 208 silhouette groups.
These are independent overlapping group indexes, not 853 recovered identities.
Full local evidence is in ignored `local/character_workshop_census_v1_2026-12-11.json`.
No candidate has been visually accepted during this milestone.

A separate raw Android extraction census decoded 641 character DAT members with
zero warnings. All 641 normalized visible-pixel fingerprints matched the same
stems in `proper_obb`. This exercises the local INP/ICP decoding path; the direct
OBB adapter itself is covered with a mocked raw loader, not a full retail OBB run.
The raw report is ignored `local/character_workshop_raw_android_2026-12-11.json`.

This run does **not** census every local Android extraction, OBB release, JAR-only
asset, retained Mobile pack, or monster pack. NPCs within `chpk` remain unlabeled;
humanoid monsters cannot be identified safely by silhouette. Additional versions,
`ene`/Android monster adapters and native animation joins are explicit next work.
No claims are made about absent chapters or unavailable releases.

## Approved decision coverage and next contracts

All 20 decisions remain the architectural direction; milestone 1 implements the
evidence foundation, not the full editor.

| Decisions | Implemented foundation / deferred capability |
| --- | --- |
| 1, 18 | Independent backend under FFOracle; FFArchitect embedding deferred. |
| 2, 3 | Explicit multi-source occurrences and provenance; current adapters cover chpk/fldchr, broader categories and version acquisition deferred. |
| 4, 5 | Sheet → frame → region candidates and separate human decisions; anatomical hierarchy and semantic extraction deferred. |
| 6 | Palette-independent groups and native palette metadata; palette editing remains in Character Lab. |
| 7 | Frame coordinates and bounds retained; body compatibility/attachment points deferred. |
| 8, 9 | Native record refs and rectangles now feed review; synchronized animation and shared field/battle identities are future work. |
| 10 | Visual mask review is available; editing layers, pixels, masks and animation is future work. |
| 11, 12 | Review-gated composite ranking and visible-pixel coverage checks; export and multi-pose reconstruction remain future work. |
| 13, 19 | Strict custom namespace and custom/experimental classification; custom drawing and portable packs deferred. |
| 14, 15 | Job reuse, constrained batch/random generation and seeds deferred. |
| 16, 17 | Versioned JSON evidence/reviews; platform validators, composition recipes, rendered exports and packs deferred. |
| 20 | Asset census and extraction candidates first; Mobile reconstruction next. |

FFSeraph, FFArchitect and FFTrainman are unchanged. Future consumers should use
this headless API and versioned provenance, preserve namespace boundaries and
validate review bindings. This report is **not a runtime asset or conversion recipe**.
Before a future composition export, define a distinct versioned contract containing
component masks, layer order, offsets/attachment points, palette transforms,
animation/frame identities, source hashes and explicit target compatibility results.
An adapter to existing Ports/unified graphics review must retain their recipe IDs
and revision-specific feedback and must not interpret a region acceptance as
recipe approval. Runtime-specific writers/validators belong in explicit adapters.

## Validation

Focused synthetic tests cover color partitions and alpha, duplicate indexed colors,
frame bounds/masks, component grouping, custom isolation, source hash metadata,
missing/corrupt sources, raw OBB adapter selection, deterministic reports, separate
review events/stale binding rejection and output overwrite/source-directory guards.
Existing Character Lab tests exercise indexed recoloring and locally available
encoded conversions. No new runtime or visual suitability claim follows from them.

Milestone 1 checks on 2026-12-11: **7 Workshop tests, 9 Character Lab tests and 14
graphics workbench tests passed**, with no skips in these runs. `compileall` for
the new modules and `git diff --check` also passed. The full FFOracle test suite
was not run.

```sh
python -m unittest discover -s tests -p 'test_character_workshop*.py' -v
python -m unittest discover -s tests -p test_character_recolor.py -v
```
