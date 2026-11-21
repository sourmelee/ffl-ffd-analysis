# Chapter 5 map 2000 independent event review

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-10-21. This follows the
[map 2001 review](tileset_genealogy_event_identity.md) using the existing
`tools/tileset_map_identity.py` auditor and native readers. No matching algorithm,
parser, converter, manual mapping or GUI code changes are required.

## Identity evidence

**HIGH — analyst-reviewed logical room correspondence, not a user-confirmed
tileset mapping:** the two records below have a unique matching nonvisual
event signature among the available **686 Mobile and 1,679 Android event-map
records**. All six available scratchpads were included. The signature uses event
controls and selected data/control packets, as documented in the prior review.
The generated dossier remains `confirmed: false`; this written review is a
separate analyst attestation. Uniqueness is limited to the available collection.

| Source | Record |
| --- | --- |
| Mobile | `Chapter5.sp`, `mpk2.dat`, map 2000; offset 136451, size 2892 |
| Android | `main.obb`, member `mpk5_3.dat`, group 5 / pack 3 / map 2000; offset 78830, size 3081 |
| Mobile record SHA-256 | `e4319fc6788162cb7a2c917db1c271db4e2ba69382455e9c4befc58437f045e3` |
| Android record SHA-256 | `7e8d1fe5220da9385a133c94c13852a6db22bb43dcff650714abb1a40c0f8d53` |

The seven event IDs, trigger rectangles, type/boot controls and per-event command
counts agree. Counts, in event-ID order 0..6, are **19, 4, 3, 9, 0, 3, 90**.
Of 128 corresponding packets, **118 are byte-identical**. This count excludes
event headers, which have different platform layouts. The ten differences are
presentation, timing and operand-width encodings; they are retained as
differences, without claiming general execution equivalence.

**HIGH — directly observed packet identity:** event 6 has 90 byte-identical
packets, including its branches and variable/flag operations. Its concatenated
packet bytes have SHA-256
`8c44ef19a8d900960851a1ac2193553eba93ba81fc154508ea26da64c3df8c11`.
The packet boundaries and lengths were checked separately; the concatenation
hash is an additional locator, not a substitute for those checks. Event 6 spans
Mobile map-relative bytes `[1312,2892)` and Android `[1498,3081)`. Identical
references do not by themselves prove identical external tables or story state.

This establishes identity independently of tile artwork, fuzzy scores, numeric
CPK/MC assignments, sheet positions or manual tileset mappings. The reciprocal
connection to already-reviewed map 2001 is additional support, not the only
reason for selecting map 2000. Equal map numbers and the Mobile name
`チャレンジ / ダンジョン` do not establish identity on their own.

## Connections and conditional execution

**HIGH — observed static parameters:** both platforms write the same nine bank-2
variables before each adjacent direct `CallEvent(0x104,0)`. The first five raw
values and trigger positions are:

| Witness on both platforms | Event / trigger | First five parameters |
| --- | --- | --- |
| Enter map 2001 | map 2000, event 2, `(5,3)` extent `1x1`, boot 6 | `[2001,0,7,16,0]` |
| Conditional exit | map 2000, event 3, `(5,8)` extent `1x1`, boot 6 | `[302,0,8,13,0]` |
| Return to reviewed map 2000 | map 2001, event 2, `(7,19)` extent `1x1`, boot 6 | `[2000,0,5,4,1]` |

| Literal write / direct call, relative to its map record | Mobile offsets | Android offsets |
| --- | ---: | ---: |
| map 2000, event 2 | 912 / 970 | 1082 / 1140 |
| map 2000, event 3 | 1079 / 1137 | 1255 / 1313 |
| map 2001, event 2 | 1203 / 1261 | 1540 / 1598 |

Event 2 consists of literal write, call and `ScriptEnd`. Its
`entry_linear_two_packet_event` flag is correctly false: it has three packets.
The incoming event from map 2001 has exactly two packets. Both observations
retain the auditor's `static_candidate_not_executed` status.

**HIGH — conditional exit in the existing contracts:** event 3 starts with
`3b00310e0008`, a yes/no dialog for message 49, with alternative block 8.
Its nine packets end at block 8 with `ScriptEnd`; the literal write and common
call are blocks 6 and 7. A negative/cancel answer bypasses them. The existing
Mobile opcode table (`ffd/mobile/events.py`, 0x3b) and ARM-verified Android
`ffd.field.dialog_ops.run_dialog_op` give this branch interpretation. The
Android model sets answer targets 1, 8 and 8 for this exact packet.
No new opcode interpretation or full dynamic event execution is introduced.
The auditor's entry-linear flag remains false; a second outgoing tuple supplies
identity evidence without claiming that the exit always executes.

The common 0x104 convention and its platform-specific presentation differences
were reviewed in the prior note. The same source-bound common routines appear
in this dossier. No new identity is attested for map 302, or for any other room
merely named by a destination argument.

**HIGH — original Mobile JVM destination check:** after Chapter5 boot, 40 frames
and slot-0 load, the existing `MobileJVM` calls to `i.a([I)Z` accepted all three
tuples above with appended reload value 0. The observed `i.c:I` map and player
`i.k:[I]` fields 2,3,4,23 were respectively:

- map 2001 / layer 0 / x 7 / y 16 / direction 0;
- map 302 / layer 0 / x 8 / y 13 / direction 0;
- map 2000 / layer 0 / x 5 / y 4 / direction 1.

This validates the literal destination argument order, not reachability through
the dialog, story-state behavior, or cross-platform map-302 correspondence.
The oracle keeps scratchpad writes in memory; source files remain unchanged.

## Limited assessment alignment

**MEDIUM — reviewed ordered-plane alignment:** the unchanged native readers
(`ffd.mobile.maps.parse_map` and `ffd.field.map_header.load_map_info`, offset 4)
expose an **11x12 grid**, with ordered planes 0 and 1 present on both platforms.
The seven event rectangles and reciprocal entry coordinates support the same
x/y registration. As in the prior checkpoint, this review permits only
`[[1,1]]`. This is a limited analyst alignment, not proof from events that every
rendering plane has the same role. No tile values or image similarity were
used to choose the identity, registration or alignment. Other planes,
translation and resizing remain unassessed.

The portable manifest
[`evidence/tileset_genealogy_chapter5_2000_2001.json`](evidence/tileset_genealogy_chapter5_2000_2001.json)
contains the new map-2000 attestation and the unchanged map-2001 review row.
It identifies the analyst and both exact source-record hashes. It does not
claim human confirmation of a tileset family or cell mapping. The earlier
map-2001-only manifest is preserved for reproducible comparison.

**HIGH — preservation boundary:** the existing assessor may record placements
under these attested identities and limited alignments. It cannot promote
historical tile identity, exact recovery, Mobile-native palette provenance,
manual overrides, fuzzy confidence or reconstruction donors. Unobserved
candidates remain unobserved; alternatives are local placement observations.

## Reproduce and inspect

Run from `Python/`, using new output paths each time:

```powershell
python tools/tileset_map_identity.py --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --mobile mobile/Chapter5/mpk/2/map/2000 --android android/mpkh/5/pack/3/map/2000 --out reports/tileset_genealogy/map2000-event-audit.json
python tools/tileset_genealogy.py assess-context --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --fuzzy-report reports/tileset_genealogy/milestone-5-retail-checked.json --map-pairs docs/development/evidence/tileset_genealogy_chapter5_2000_2001.json --no-layout-review --out reports/tileset_genealogy/map2000-context-assessment.json --cache-dir reports/tileset_genealogy/cache --review-dir reports/tileset_genealogy/map2000-context-review
```

The first command creates an unconfirmed dossier and draft. It cannot generate
this separately authored attestation. The second consumes the reviewed manifest
with the exact same sources as the saved fuzzy report. Source-binding checks
remain mandatory. Generated retail reports, caches and images remain ignored.

In **Analysis > Tileset Genealogy > Independent map assessment**, choose the
combined manifest as the map-pairs input. The saved assessment opens in
**Browse report**, with images in **Visual reviews**. The auditor itself remains
available through the existing Tool Runner. No GUI code was changed.

## Assessment result

**HIGH — observed retail result:** the unchanged assessor accepts two reviewed
map pairs with zero warnings. Map 2000 adds **no observations for the current
saved fuzzy shortlist**. Its reviewed Mobile plane uses entry 32, palette 0,
cells 0, 12, 13, 14, 15 and 126; none occurs in a saved query with retained fuzzy
candidates. These native references were examined only after the independent
identity review, to explain assessment coverage.

| Assessment | Map 2001 only | Maps 2000 and 2001 |
| --- | ---: | ---: |
| Independently reviewed map pairs | 1 | 2 |
| Coordinate-supported candidate member pairs | 1 | 1 |
| Candidates with a local observed alternative | 4 | 4 |
| Relevant candidates unobserved | 29 | 29 |
| Original manual-conflict flags retained | 255 | 255 |
| New historical identity or exact-recovery claims | 0 | 0 |

All **3,281 candidate assessment records** and the single occurrence-observation
group compare equal to the prior map-2001-only run, including scores, ambiguity,
manual assessments, provenance and review requirements. The supported pair
remains Chapter5 entry30/palette0/cell240 to Android mc30/variant0/cell240, at
map-2001 coordinate `(7,5)`. Its original LOW confidence and `ANDROID_DERIVED`
grade remain unchanged. The additional room identity does not justify expanding
the layer alignment or inventing tile support.

**HIGH — validation:** 150 relevant event, context-assessment, source-binding
and GUI regression tests passed, with the original-JVM tier enabled. Original
source/mapping/saved-fuzzy hashes are unchanged. The source-bound schema-6
assessment loads in the GUI report model with both reviewed maps. Five optional
review pages were generated; the supported and one alternative page were
visually checked. No implementation code changed, so the previously passing
1,038-test full suite (10 skipped) was not repeated for this evidence-only patch.

The local `reports/tileset_genealogy/map2000-milestone.md` checkpoint and
`map2000-validation.json` contain the detailed audit. The next independent room
review must be justified separately; connections alone do not confirm it.
