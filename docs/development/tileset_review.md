# Tileset coverage review, sharing and palette adaptation

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: **2026-11-05**. Implementation claims below are **HIGH**, covered by
`tests/test_tileset_review.py`; suspected missing artwork remains **MEDIUM** review
evidence rather than a confirmed historical correspondence.

## Reviewing cells

- **Maps → Android with Mobile tilesets** starts with **Highlight gap candidates**
  enabled. **Review used tiles…** groups findings by layer, destination sheet and
  tile, with counts and coordinates. **Inspect / next occurrence** visits each
  occurrence using the linked tile inspector. Hidden planes and clear tile words
  are excluded. Slot routing and temporary view overrides come from the actual
  displayed renderer, not a second matching calculation.
- **Sprite Converter → Tilesets** starts with **Highlight gaps** enabled in the
  converted preview. **Review tileset cells…** includes unused cells too; choose a
  row and **Locate in preview** to scroll to it.
- Magenta = unavailable Mobile sheet/tile or a transparent replacement where the
  Android reference has visible artwork. Yellow = converter warning or missing
  comparison reference. Cyan = a suspect cell flagged as animated by Android chip
  attributes: a static preview is inconclusive. Orange = explicit Android artwork
  or Android backfill; enable **Mark Android-derived cells** to outline these on
  maps. Android fill is listed separately from recovered Mobile coverage.
- Transparent on both sides is excluded. Opaque black counts as visible artwork.
  Partial alpha/edge differences are not automatically classified as gaps. Numeric
  and borrowed cross-source bindings remain unverified even when pixels exist.
  Missing animation metadata does not establish that a chip is static.
- Highlights are canvas overlays. Saved PNGs and converted game assets retain
  their original pixels and alpha; reviewing does not fill or remap cells.

## Saving a recipe's scope

In Sprite Converter, choose **Sharing / palette settings…**:

1. **This source only** — the default for a new edit, using the loaded SP file's
   stem, not its GUI chapter slot.
2. **Selected sources** — owner plus explicitly selected source stems. This is
   permission to reuse a recipe, not verification that the layouts correspond.
3. **Legacy shared inheritance** — preserves the old highest-numbered eligible
   chapter rule. Existing builds without a sharing field behave this way and are
   not migrated. Loading one through **Manage overrides…** retains that setting.

**Apply to preview** changes the working edit. **Save tileset build** persists it.
Use **Refresh maps / links** in Maps to rebuild an already cached mixed preview.
An eligible explicit owner recipe wins over an explicit share, which wins over
legacy inheritance; chapter ordering breaks ties. Destination MC and indexed
palette-size guards apply in every mode. Variant export planning uses the same
scope. The old store allows one destination per chapter/CPK/variant; the editor
refuses to silently overwrite a recipe bound to a different MC. Inspect the old
recipe in Manage overrides before deliberately removing/replacing it.

## Reversible palette adaptation

**Adapt Mobile colors toward the Android palette** is opt-in and saved per recipe.
Strength 0–100 blends toward the nearest visible Android RGB color. Disable it to
restore the original Mobile colors. Applying these settings selects the `native`
variant strategy; loading a saved recipe does the same to match export behavior.
It runs after Mobile remaps and before
forced Android cells or backfill, so donor cells are adapted consistently and
Android artwork stays byte-identical. Alpha and authored palette arrays are
preserved. This explicit choice supersedes the old whole-sheet variant strategy;
it does not automatically repair tile geometry, seams or missing artwork. A
missing Android reference leaves native colors and is reported by the inspector.

## Storage and continuation notes

**HIGH:** `data/custom_palettes.json` remains backward compatible. Optional build
fields are `sharing: {mode: source|selected|legacy, owner: <SP stem>, chapters: []}`
and `palette_adaptation: {mode: none|nearest_android, strength: 0..100}`. Existing
saved data is unchanged until the user saves. Restricted builds require a source
identity; unknown sharing modes do not inherit. No genealogy confirmation or map
pair choice is promoted by these controls.

For Opus or another maintainer: coverage classification lives in
`ffd/maps/gap_review.py`; complete-sheet review in `ffd/tilesets/review.py`; editor
options in `ffd/tilesets/editor_settings.py`; scope resolution in
`ffd/maps/mc_overrides.py`. All consumers use `produce_build_tile` and
`render_tileset_variant`. Keep palette adaptation before Android copy steps and
keep the existing CPK9 destination/palette guards. `converter_tab.py` contains
historical duplicate method definitions: modify the final active definitions.

**HIGH (local asset snapshot):** 114 producible native sheets were reviewed.
The current manual `mc9_0` binding selects Chapter4 CPK9 custom palette 4 and has
eight transparent replacement cells where Android has visible pixels. Map
`android/mpkh/0/pack/0/map/200` uses tiles 17 and 33 at eleven positions on layer 0.
These are **MEDIUM** missing-art candidates, not automatic mapping corrections.
Detailed findings and source-file hashes are in the workspace report
`reports/tileset_review_2026-11-05/native-review.json` (outside the Python repo).

**Follow-up 2026-11-05:** the [map 200 gap review](map200_gap_review.md) traces
tiles 17 and 33 to blank native Mobile cells, documents the available donor
substitutes and their wider scope, and supplies an isolated visual draft. No
substitution is installed; the existing preference to highlight unavailable
artwork remains in effect.
