# Character Lab (experimental)

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-11-21. Implementation confidence: HIGH (automated palette and
container checks); visual suitability of automatic recolors: heuristic, user-reviewed.

Open **Ports → Character Lab (experimental)** in FFOracle. The workbench uses the
same scratchpad and Android base resolution as Party Ports / Port Output. Load a
different OBB or scratchpad in Files, or choose the base through Port Output, then
use **Reload sources**. No new dependency is introduced.

1. Choose **Field** or **Battle**, then a source chapter, `chpk` entry and native
   palette from the source dropdown. Character names and job labels help identify
   the stored palette slots. These are identifiers, not proof that the original
   campaign permits that character/job combination.
2. Keep the stored colors with **Restore source colors**, or choose a donor and
   press **Suggest from donor**. Related Mobile sheets can share palette indices;
   `index` copies matching used indices and preserves unmatched source colors.
   `luminance` ranks source/donor colors by brightness. Android donors expose a
   deterministic visible RGB bank, not original Mobile semantic indices.
3. Review the source, donor, recolored source and converted layout. Select a palette
   row, choose a donor RGB or type `#RRGGBB`, then press **Apply color**. Index zero
   stays transparent. Hair/skin/clothing roles are not automatically identified.
4. Review the output stem, such as `fldchr13_0`. Existing destinations are offered;
   another `fldchrN_P` can be typed and previewed by pressing Enter. A new file is
   shown as such. Its presence alone does not make gameplay load it. This tool does
   not change job-side permissions, character models, animations or game rules.
5. **Save recipe** writes a one-character port-set JSON with explicit colors and a
   source-sheet fingerprint. **Load recipe** restores it when its source is loaded
   and the matching Field/Battle mode is selected. The donor is not needed to build
   a saved recipe; colors are embedded. A changed source fingerprint is rejected.
6. **Export replacement folder** writes raw Android containers, matching PNG
   previews, and the recipe. For battle sheets, leave the `_1` companion checked to
   export the menu sheet too. Use a separate output folder. For FFSeraph, apply both
   `.dat` and `.png` files to a separate copy of the complete base asset folder;
   FFSeraph tries `.dat` first. The small export folder alone is not a complete game.
7. Alternatively, **Add to port set**, then use **Port Output** to save/build the
   full set into a new OBB or FFSeraph folder. Existing CLI `tools/ports.py` also
   builds the saved JSON recipe. Keep the source OBB unchanged.

**HIGH — format behavior:** recoloring happens before the existing field/battle
mapping, so the main and menu sheets share the same edited palette. Source pixel
indices, alpha and geometry survive recoloring exactly. Conversion uses existing
mapping specs and integer nearest-neighbor placement. Unsupported sheet shapes
require a reviewed mapping through the existing Sprite Converter.

**MEDIUM — runtime readiness:** exports pass container round-trips against the
independent decoder modelling Android / FFSeraph's ICP loading, and the same
writer is used by Port Output. Running the modified art in Android and traversing
all resulting poses in FFSeraph remain manual validation. Existing known mapping
limitations in `ports.md` are unchanged.

Stored cross-side palette examples and the evidence for them are described in
[`../reverse_engineering/mobile_leftovers_2026-11-21.md`](../reverse_engineering/mobile_leftovers_2026-11-21.md).
