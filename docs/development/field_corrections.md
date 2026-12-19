# Field correction drafts

[Recreation kit](recreation_kit.md#external-character-references) · [Approved field effects](field_effect_drafts.md)

The [main portset](../../data/drafts/field_repairs.json) covers 15 individual requests and 10 donor groups. The [alternate portset](../../data/drafts/field_repairs_alternate.json) supplies a second choice for `fldchr94_0`. Keep them separate because both choices write the same Android target. All 26 items start disabled. These previews leave the approved catalog, original files and saved review decisions alone.

## Approved selections

The [approved catalog](../../data/approved_ports.json) enables these 15 targets. Use **Ports → Port Builder → Add all approved conversions** with the Android OBB and the four Mobile scratchpads listed below. The FFSeraph source launcher selects these entries from the same catalog by scratchpad filename. Packaged launchers use the FFOracle revision pinned when the launcher was built.

| Mobile scratchpad | Approved field IDs |
| --- | --- |
| `Chapter1.sp` | `fldchr64_0`, `fldchr65_0`, `fldchr85_0`, `fldchr92_0`, `fldchr93_0`, `fldchr99_0`, `fldchr99_1`, `fldchr219_0` |
| `Chapter3.sp` | `fldchr94_0`, `fldchr138_0` |
| `Chapter4.sp` | `fldchr151_0` |
| `ChapterGladiatorHall.sp` | `fldchr165_0`, `fldchr166_0`, `fldchr196_0`, `fldchr200_0` |

The review selected Chapter 3 for lightning and accepted both fire records 14 and 41. Eight requested revisions remain in the draft workflow. The review discarded the newer drafts for `fldchr189_0` and `fldchr197_0` in favor of their previous versions.

FFSeraph `c40ad6f` loaded all 15 reviewed previews in an offscreen overlay check. All 221 visible samples across 268 keys in confirmed records matched the reviewed captures. Records 14 and 41 for `fldchr93_0` matched 19 and 21 visible samples respectively. The Chapter 3 lightning matched all 21 visible samples in record 15. The Elgo record was inferred, and the tent and cottage had full-sheet checks only.

## Reproduce the previews

From FFOracle, point both commands at an original Android OBB and the folder containing `Chapter1.sp`, `Chapter3.sp`, `Chapter4.sp` and `ChapterGladiatorHall.sp`. The latter supplies the Postgame recipes. If using another directory layout, pass the corresponding paths. The original reference directory and previously extracted images are unnecessary for rendering.

```powershell
python tools/ports.py preview data/drafts/field_repairs.json --include-disabled --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out local/recreation/remaster/validation/corrections/previews
python tools/ports.py preview data/drafts/field_repairs_alternate.json --include-disabled --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --out local/recreation/remaster/validation/corrections/previews-alternate
```

Open the PNGs at integer zoom. From left to right they show the donor or intermediate source, the corrected sheet and the Android original. Some recipes use just the face, palette or a few poses from the left panel. Check the center against the reference for appearance and against the right panel for placement. Record the target, donor chapter for 94, and any poses that still need work. A separate review of the rendered conversion is required before promotion.

The [renderer](../../ffd/recreation/field_repairs.py) checks the original Android sheet, field animation data, Mobile boot records and each donor against the recipe fingerprints. The ship also checks its map. A different edition needs a new review. The portsets store instructions, palette adjustments and hashes. Keep archives, captures, generated overlays and reference images local.

## Individual requests

The numbers below follow `fldchr<ID>_<variant>`. Unless shown, the variant is 0.

| Target | Draft and checks |
| --- | --- |
| 131 variants 0–3, 166, 167, 168 | Reduce the Android silhouettes to a handset grid and a limited palette. Transfer facial details from Mobile sheets 26, 51 or 162. Review all four colorways and especially 167 in profile. |
| 165 | Reduce four bird poses using a compact palette with accents from Mobile sheet 92. Check wing outlines. |
| 171, 183, 189, 197 | Use Mobile poses from sheets 17, 29, 50 and 79 with palette adjustments. 171 combines the handset body with the Android turban. 189 and 197 separate hair and clothing colors. Check identity, costume and fallen poses. |
| 219 | Assemble the deck from Chapter 1 CPK 10 and map 1500. The crop, removed side posts and shortened prow are inferred. Check stairs and railing alignment. |
| 99_1 | Recolor three recovered star sizes and fit four Android samples individually. Check center and cyan tones. |
| 196 | Use Postgame sheet 1 for the costume and Elgo's sheet 21 for the two raised profiles. Comparison to the local reference found 24 changed pixels, all inside the two 5 × 3 face patches. The animation owner remains uncertain. |

## Donor groups

The 34 grouped reference rows resolve to 10 targets. All ten had Mobile donors. Differences in layouts and pose counts required placement decisions.

| Target | Draft and checks |
| --- | --- |
| 64, 65 | Use one tent and one cottage, each fitted to its Android footprint. Check in a scene when bindings are known. |
| 85 | Fit four light columns and four shorter crops. Keep the Android ground glow. |
| 92 | Fit the fire at both scales and retain the Android logs. |
| 93 | Fit sparks, trails and flame bursts to 15 rectangles. Check repeated and reflected phases in records 14 and 41. |
| 94 | Compare Chapter 1 and Chapter 3 lightning in record 15. Check repeated and mirrored arcs and the fading spark. Choose at most one. |
| 99 | Repeat the largest Mobile star for the additional Android size. |
| 138 | Fit two bow states and one arrow shared by four poses. |
| 151, 200 | Approximate fourth phases by reflecting a bubble and rotating a vortex. |

## Validation snapshot

On 2026-12-18 all 26 rendered from the retail inputs and round-tripped through the Android containers with matching visible RGBA, canvas and logical size. RGB under zero alpha is ignored. The [tests](../../tests/test_recreation_field_repairs.py) also compare occupied frame rectangles and check that disabled drafts produce no build output.

A local offscreen check using FFSeraph revision `8475012` compared original and overlay draws. Counts include repeated animation keys. Some keys have no visible original by design. Exclude the empty record 0 and keep the alternate separate.

| Scope | Keys sampled | Visible original | Earlier preview visible | Corrected visible |
| --- | ---: | ---: | ---: | ---: |
| 22 main targets with known records | 1,178 | 775 | 695 | 775 |
| 94 Chapter 3 alternative | 24 | 21 | 6 | 21 |

No previously blank key gained a visible draw. For 196, a separate record 1 simulation retained 10 visible draws among 91 samples. The tent and cottage had sheet checks only. These results establish visibility in sampled frames. Appearance, timing in motion, scene placement and approval remain open.

## Why accepted references can lack enabled recipes

The external reviewer accepts a specific local image revision. The catalog enables a reproducible conversion after review. A composite can use a donor without reproducing the complete sheet, so its donor alone cannot confirm a reference.

In the same local review, 43 accepted targets lacked an enabled conversion. Of these, 38 had older proposals. Replaying 38 donor proposals and 37 Android reductions yielded zero exact visible matches to the earlier Android-sized reference previews. Six donor results were transparent. The other five targets had no proposal in those sets. One of the five, `fldchr154_1`, separately reproduced the preview with Chapter 4 entry 154 palette 0, seven color adjustments and the sibling's layout. That replay remains outside the approved catalog. These counts describe the local revisions and available proposals at review time.
