# Independent event / entrance review

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-10-21. Implementation: `ffd/tileset_genealogy/event_identity.py`;
CLI: `tools/tileset_map_identity.py`. This supplements the existing
[independent map assessment](tileset_genealogy_context_assessment.md).

## Evidence boundary

**HIGH — implementation:** the event auditor never reads tile fingerprints,
manual CPK/MC correspondences, fuzzy scores or converter recipes. It reuses
`ffd.mobile.maps.parse_map`, the boot pack directory, Android's verified
`ffd.field.map_load.parse_map_events`, and the existing native variable models.
Parsed record/packet spans are checked against their original source bytes.

The dossier compares event IDs, trigger rectangles, type/boot controls and selected
byte-identical control/data packets. It inventories literal adjacent bank-2 writes
followed by `CallEvent(0x104, 0)`, preserving all five raw parameters. It searches
all supplied Android maps, retains duplicate alternatives, and scopes incoming
connections to the actual Mobile chapter / Android group. The convention of the
common routine requires separate review; the auditor is not a VM or a general
control-flow/data-flow analyzer. Even adjacent writes can be bypassed by a branch.

Two distinct outgoing tuples, an incoming witness and matching event controls
can produce a **review candidate**, never an automatic confirmation. Repeated
copies of one generic portal do not count as two distinct destination tuples.
Equal numeric map IDs alone carry no identity claim. The signature's byte
correspondence is not proof of execution equivalence: platform variable banks,
references, localization and presentation commands can differ.

```powershell
python tools/tileset_map_identity.py --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --mobile mobile/Chapter5/mpk/2/map/2001 --android android/mpkh/5/pack/3/map/2001 --out reports/tileset_genealogy/event-review.json
```

Outputs are new JSON/Markdown files and an unconfirmed map-pair draft. The draft
contains no aligned layers or attested independence and has `confirmed: false`.
No `--confirm` option exists. The existing CLI output guards protect source
collections and code/evidence directories; existing outputs are refused. Incomplete
collections and malformed map records produce explicit warnings. The raw
scratchpads/Android collection and consumed Android pack/index members are hashed.
Generated retail records belong under ignored `reports/tileset_genealogy/`.

## Chapter 5 map 2001 independent review — 2026-10-21

**HIGH — analyst-reviewed logical map correspondence, not human mapping override:**
the following review was performed from original event records and connection
parameters. The target was selected from an earlier tile proposal, but tile
content, layout similarity and MC numbers supply none of the identity evidence
below. The generated dossier remains unconfirmed; the written review is the
separate basis for a source-bound assessment manifest. This does not claim that
the user manually confirmed the pair or that an automated score proves identity.

| Source | Record |
| --- | --- |
| Mobile | `Chapter5.sp`, `mpk2.dat`, map 2001, pack offset 139343, size 1396 |
| Android | `main.obb` member `mpk5_3.dat`, group 5 / pack 3 / map 2001, offset 81911, size 1736 |
| Mobile SHA-256 | `32ff1e0130a83740e2a0d0183b78f357c7ff66e106d26c1ec31e4523e6c3925d` |
| Android SHA-256 | `c4e72a92db4c63ed2e92214961182a0f225c04c13d7c5d1adee225758ec0c97f` |

Both contain four events with equal IDs, rectangles and type/boot controls. The
nonvisual selected-packet signature has exactly one occurrence among **686 Mobile
map records from six available chapters and 1,679 Android records**. Numeric 2001
also exists in other Android groups; those records have different events and do
not match. This is uniqueness within the available collection, not a claim about
missing chapters or a statistically calibrated probability.

| Witness, present on both platforms | Source event / trigger | Five literal parameters |
| --- | --- | --- |
| Return from selected room | map 2001, event 2, `(7,19)` extent `1×1`, boot 6 | `[2000,0,5,4,1]` |
| Continue from selected room | map 2001, event 3, `(6,11)` extent `3×1`, boot 6 | `[2002,0,9,18,0]` |
| Enter selected room | map 2000, event 2, `(5,3)` extent `1×1`, boot 6 | `[2001,0,7,16,0]` |

Each outgoing witness event consists of exactly two packets: a complete literal
bank-2 write and a direct `CallEvent(0x104,0)`. The incoming event contains the
same two packets followed by `ScriptEnd`. There is no branch inside these three
events. The nine written variables, not only the destination map, agree across
platforms. Event 1 also contains an identical data-reference packet; its text
presentation differs and was not normalized into invented equality. Mobile's
name `チャレンジ / ダンジョン` is descriptive supporting context, not an identity key.

Packet offsets below are **relative to their map record**; add the pack offset
for the address inside `mpk*.dat`:

| Packet | Mobile offset | Android offset |
| --- | ---: | ---: |
| Selected event 2 literal write / call | 1203 / 1261 | 1540 / 1598 |
| Selected event 3 literal write / call | 1331 / 1389 | 1671 / 1729 |
| Incoming map 2000 event 2 write / call | 912 / 970 | 1082 / 1140 |

Incoming map 2000 begins at Mobile `mpk2.dat` offset 136451 and Android
`mpk5_3.dat` offset 78830. Its matching event connects to the selected room at
the same entry coordinates. Map 2002's full behavior is not inferred from the
outgoing reference; no new map-2002 identity is attested here.

### Common routine and original-JVM check

**HIGH — observed source data:** common event 0x104 lives in Mobile
`mpk3.dat` map 10000 (record offset 30111; event offset 1560) and Android
group-5 `mpk5_3.dat` map 10000 (record offset 116526; event offset 1669).
Both have 36 packets. They save bank-2 arguments 0..4 to bank-0 locals
20,23,21,22,24; the final five assignments restore them to bank-2 0..4, and
the final `0x41` uses mask 31 with variable indices 0,1,2,3,4. This is the
documented shared warp convention (`docs/formats/events.md`, execution-critical
opcodes; `ffd/field/scheduler_ops.py`). Timing/presentation packets differ.
Literal helper calls were inspected separately; this is static review, not a
proof that every possible story state executes every path.

**HIGH — original Mobile jar execution:** through the existing `MobileJVM`
client, boot Chapter5, step 40 frames, load slot 0, then call
`i.a([I)Z` with each five-tuple plus `reload=0`. Reading `i.c:I` and the player
`i.k:[I]` fields 2,3,4,23 yields the corresponding map / layer / x / y / direction:

| Input tuple | Observed map / player result |
| --- | --- |
| `[2001,0,7,16,0]` | map 2001, layer 0, x 7, y 16, facing 0 |
| `[2000,0,5,4,1]` | map 2000, layer 0, x 5, y 4, facing 1 |
| `[2002,0,9,18,0]` | map 2002, layer 0, x 9, y 18, facing 0 |

Calling the literal `0x41` packet for `[2001,0,7,16,0]` stores
`[2001,0,7,16,0,0]` in pending map state `i.g:[I]`. The oracle keeps scratchpad
writes in memory. These checks validate destination interpretation, not a full
playthrough of the room events. Some earlier advisory Mobile operand names differ
from this observed order; this review retains the raw tuples and does not edit
shared parser/specification contracts during concurrent work.

Reproduce this tier with `FFL_JVM_TESTS=1` and
`tests.test_tileset_genealogy_event_identity.TestOriginalMobileDestinationOperands`.
It needs the user's jar, Chapter5 scratchpad and Java. No original oracle vectors
or expected values were changed.

### Assessment alignment and preservation limits

**MEDIUM — explicit targeted alignment:** the verified native headers both expose
a 15×20 coordinate grid with active planes 0 and 1. The matching event rectangles
and entrance coordinates support the same x/y registration. For this checkpoint,
the reviewed manifest aligns only ordered plane 1 with plane 1 (`[[1,1]]`), on
which the previously selected decoration occurs. This attestation does not infer
other plane assignments, a translation, or artwork equivalence. No tile values
were used to establish the map identity or x/y registration.

The source-bound manifest may now supply this written event review to
`assess-context`. A supporting placement can establish an observed native member
pair under the reviewed map/grid relationship. It cannot establish historical
tile identity, eliminate palette/cell alternatives, override manual answers,
increase exact-recovery counts or make Android-derived material genuine Mobile.
All original fuzzy scores, ambiguity, provenance and review requirements remain.

The small, portable reviewed record is preserved at
[`evidence/tileset_genealogy_chapter5_2001.json`](evidence/tileset_genealogy_chapter5_2001.json).
It contains source hashes and occurrence IDs, with no retail artwork or absolute
user paths. It is a separately authored analyst attestation; the audit command
never creates a confirmed record. Reproduce the assessment with the same sources
used for a saved fuzzy report:

```powershell
python tools/tileset_genealogy.py assess-context --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --fuzzy-report reports/tileset_genealogy/milestone-5-retail-checked.json --map-pairs docs/development/evidence/tileset_genealogy_chapter5_2001.json --no-layout-review --out reports/tileset_genealogy/reviewed-event-context.json --cache-dir reports/tileset_genealogy/cache --review-dir reports/tileset_genealogy/reviewed-event-context-images
```

The existing GUI's **Independent map assessment** mode accepts this manifest;
its saved assessment JSON opens in **Browse report**, and its image directory
opens in **Visual reviews**. The event dossier itself is a separate research
format, available through the CLI / automatically discovered Tool Runner entry.

**HIGH — local assessment result:** applying this one reviewed pair to the saved
3,281-candidate fuzzy report produces one coordinate-supported member pair and
four observed alternatives at those coordinates. Another 29 relevant candidates
are unobserved in the confirmed map. The supported native pair is Mobile
`Chapter5 / cpk4 / entry30 / palette0 / cell240` and Android
`mc30 / variant0 / cell240`, observed at `(7,5)` on plane 1. Its original fuzzy
score `0.973473`, LOW confidence and ambiguity remain unchanged. The placement
does not prove that the two drawings are historically identical. The four
alternatives are local placement observations, not global rejection of their
drawings. All 255 manual-conflict flags survive; new historical identity and
exact-recovery claims remain zero.

## Tests and remaining work

Synthetic tests cover reader/span provenance, modified artwork with unchanged
events, numeric-ID collisions, duplicate patterns, repeated generic portals,
chapter/group scoping, branch-prefix uncertainty, indirect/non-warp common calls,
incomplete writes, signed native variables, malformed inputs, deterministic
output and drafts that cannot auto-confirm. The optional JVM tier reproduces
the original destination observations above.

This checkpoint deliberately supports one written retail map confirmation.
General dynamic transition execution, translated/resized maps, event-ID remaps,
story text alignment and automatic map-identity promotion remain outside scope.
