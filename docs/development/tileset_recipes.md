# Bundled tileset recipes

[Documentation home](../README.md) · [Section index](README.md)

Open **Port Builder → Tileset recipes**, choose a recipe, compare the
three previews, and use **Add to set**. The selection persists in the
port set. Recipe presets leave Android backfill off so missing artwork
remains visible in gap review. Port Output writes the selected recipe
using the normal Android texture encoder.

The November tileset pass expanded the shared catalog to 84 reviewed sheets
and added a disabled draft set. It also applied a shared tall-grass placement
rule to compatible forest variants and exposed cells with missing Mobile
artwork. The strict export selects 56 fully covered sheets. Android fallback
is available through a separate hybrid port set. See the
[conversion audit and build commands](tileset_conversion_audit.md).

Converted sheets preserve fully transparent cells in their original Android
layout. Across the four reviewed CPK0 palettes and the `mc76_1` alias, the
world-map recipe copies Mobile 59 and 60 to Android 220 and 221. The two
original Android settlements stay at 59 and 60. A separate `mc6_0` draft
replays the Mobile ice-castle layers using the Android layout and records
the Mobile maps that use a different ice base.

**Add all approved conversions** reads the shared `data/approved_ports.json`
catalog. Each item specifies the exact Android target and Mobile source
palette or approved recolor. Existing enabled targets retain priority. The
new alternatives enter disabled, and a second click adds no duplicates.

**Maps → Android with Mobile tilesets** uses the catalog's tileset entries
for both Android map slots. The tile inspector identifies the approved
conversion and its source cells. Older bundled recipes and saved builds
awaiting review use the Android sheet in this view. The recipes below
remain selectable by name in Port Builder. Map extraction and **Android
Export → Mass tileset convert** retain their existing conversion settings.

| Earlier review status | Destination | Conversion |
| --- | --- | --- |
| Approved | `mc17_0` | CPK17 stair shadows and joined stair cap |
| Approved | `mc27_0` | CPK25 shoreline, grass from CPK24 and fitted animated shadows, including the join from cycle 48 to 121 |
| Approved | `mc35_0` | CPK35 steps and rails with the original CPK21 pier plate |
| Approved | `mc36_0` | Original CPK36 water frames |
| Approved | `mc54_0` | MC35 ship material with CPK10 fittings and an adapted cannon cap |
| Native source | `mc55_0`, `mc58_0` | Gladiator Hall village and Chapter 3 forest for map `10:1:500` |
| Approved mapping and preset | `mc0_2`, `mc1_2` | Original Mobile water colors. The default bindings and approved presets use Chapter 3 CPK0 palette 2 and Chapter 5 CPK1 selection 5. All placed tiles and their animation frames match native palette 2 on the reviewed world maps. |
| Approved | `mc5_0` | Native CPK5 gate floor tile 62 in place of tile 61, as seen in Mobile map 400 |
| Review | `mc5_2` | Map 450 castle palette fitted per Mobile index against the Android day and sunset sheets, with the native gate floor |
| Approved | `mc13_3` | Sunset terrain fitted on the Mobile grass and tree pixels, also applied to the Chapter 4 saved build with both Mobile remaps |
| Approved | `mc19_0` | Native CPK19 palette 0 for the interiors that fell back to palette 1, including map 508 |
| Approved | `mc32_1`, `mc32_2` | Native CPK32 cave palettes 1 and 2 for the two variants that fell back to palette 0 |
| Approved | `mc44_1`, `mc44_2` | Teal and rose Mobile skies, also applied to the two saved Prologue builds |
| Approved | `mc49_2` | Original CPK49 palette 2 for map 802 and five three-frame lava cycles mapped from Mobile maps 801 and 806 |
| Review | `mc7_0` | Nine native CPK7 cliff and ladder remaps, including the original cave entrance from Mobile map 902. A separate draft also relights tile 18 for the rock at index 176. |
| Scoped | `mc9_0` | Two approved cliff substitutes for `0:0:200`, using Chapter 4 CPK9 custom palette 4 |
| Review | `mc35_0` | Earlier deck and trim stair alternatives |
| Approved | `mc59_0` | Mobile ladder and lip with the yellow left railing base and matching top rail gold on `10:0:200` |
| Approved | `mc74_0`, `mc58_1`, `mc75_1` | Revised sepia palette with restored shade separation |
| Scoped | `mc75_0` | Approved Rift terrain for `12:4:2500` and `15:0:2500` |
| Approved | `mc25_1` | Shoreline cycles and shadows reconstructed in the CPK25 palette |
| Review | `mc14_1` | CPK14 shoreline cycles with shadow across the native bank corner in cycle 51 |

The recipe table stores input and output pixel hashes, tile correspondences,
and authored parameters. Each recipe requires the verified Android image and
all listed Mobile scratchpads. Automatic selection falls back to regular
matching when the inputs differ. An explicitly named recipe reports the
missing or differing input. The game files supply all source artwork.

The earlier [CPK9 conversion and chapter fix](tileset_matching.md#cpk9--mc9-screenshot-follow-up)
is part of the shared converter. Choose the cliff recipe explicitly to apply
the two approximate fills with the saved custom palette. The forest recipes
retain Mobile alpha, including the transparent MC24 backing cell. The Rift
recipe supplies the nineteen cells used by the two reviewed records. The
MC9 and Rift recipes are selected explicitly for their reviewed scopes.

The two Android tan comparison recipes are opt-in references for the earlier
world-map comparison. The approved Mobile water colors come from the default
bindings.
