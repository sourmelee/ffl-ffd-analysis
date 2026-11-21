# FFOracle Mobile graphics coverage

[Report index](README.md) · [Documentation home](../docs/README.md)

The catalog combines the recent visual approvals with older character, background, weapon-picture, and battle UI conversions that reproduce the existing Mobile output. The comparison uses visible pixels and image dimensions from `Android/proper_obb` and `Android/proper_obb_mobile`. It counts catalog entries separately from the Android files they write.

| Family | In the catalog | Android output |
| --- | ---: | ---: |
| Characters and character pictures | 451 | 552 sheets, including menu companions |
| Monsters | 292 | 292 sheets |
| Map tilesets | 28 | 28 sheets |
| Battle backgrounds | 45 | 45 sheets |
| Weapons | 1 | 193 pictures |
| Battle UI | 1 | Two sheets and the matching UI animation archive |
| **Total** | **818** | **1,113 files** |

The bulk import uses each entry’s recorded Mobile palette or reviewed Android-guided recolor. The built-in weapon item reproduces the installed 193 pictures. Android battle effects and weapon animations stay in use.

## Tilesets to review

The generated `Review comparisons.html` (not distributed) shows 61 comparisons for 27 Android targets, including map examples. Many of these conversions have alternatives. `mc17_0` has the widest reach with 250 map records. The two cliff fills on `mc9_0` were reviewed only for map `0:0:200`. That sheet appears in 63 map records, so a shared export needs broader review. The optional generated `Older tilesets for review.json` set (not distributed) starts disabled and leaves the map-scoped `mc9_0` recipe in the gallery.

Outside the catalog, 92 tilesheets still show Android artwork in the saved Mobile output. Seventy have placed references in the map records checked. Another 51 already differ from Android and have no current catalog entry. Prioritize the following candidates by map use, donor confidence, and the visible gaps in the automatic preview.

| Targets | Map records per target | What needs review |
| --- | ---: | --- |
| `mc23_0`, `mc23_2` | 187, 31 | The automatic match falls back to the mapping for variant 1. In each candidate, 24 occupied Android cells lack Mobile art, including two animation-marked cells. Confirm the layout and palettes before authoring recipes. |
| `mc32_0`, `mc33_0` | 65, 36 | Both rely on numeric-ID matching. The previews leave 15 and 10 occupied cells empty. Three of the latter are animation-marked. Check both sheets together on map `4:1:500`. |
| `mc24_1`, `mc24_2` | 37, 8 | Both have explicit matching Mobile palettes. Each is missing only two occupied cells in the automatic preview. Verify placement, remove art from Android blank cells, and compare the seams in maps `4:1:800` and `5:0:200`. |
| `mc55_1`, `mc56_1` | 29, 25 | The Postgame provides corresponding palette 1 donors. `mc56_1` has matching cell occupancy throughout. `mc55_1` has two missing and two extra occupied cells. Verify the actual tile identities. |
| `mc17_1`, `mc25_2` | 33, 6 | The former falls back to variant 0. The latter has a direct Mobile palette but leaves 27 occupied cells empty, including six animation-marked cells. Use the approved shoreline work as a visual reference when reviewing the cycle. |

## Other graphics

- **Battle backgrounds.** `btlbg10_1` and `btlbg11_2` are the only two originals outside the established background conversions. Both are missing their requested Mobile-format palette. Use the geometry from the corresponding Mobile background and fit the colors to Android in a separate review.
- **Characters.** `fldchr200_0` is the remaining candidate from the earlier direct-donor audit that wasn't already reviewed or explicitly kept on Android. It still needs a layout and pose comparison. The red-orb menu sheet `fldchr179_0_1` still lacks a verified donor. The tent and cottage `fldchr64_0` and `fldchr65_0` remain deferred.
- **Monsters.** All 138 direct donors from the earlier audit and all 154 reviewed recolors are in the catalog. Of the 315 remaining Android targets, the saved output already differs from Android for 114. The other 201 need identity and variant evidence before considering replacements.
- **Field textures and battle effects.** The previous audit records possible Mobile sources for several skies, clouds, and effects. These remain outside this pass.
