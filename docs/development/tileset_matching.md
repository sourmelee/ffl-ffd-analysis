# Tileset matching and palette rendering

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-11-05. Implements item 1 of the transplantation assessment:
shared matching/palette resolution. No mapping-file schema or native parser
changes. This is converter policy, not a recovered Mobile/Android conversion table.

## Resolution

**HIGH — implementation (`ffd/tilesets/matching.py`):** source identity is
chapter + CPK entry + native/custom palette; target identity is MC + variant.
`TilesetBinding` retains that identity, method, optional statistical SAD and the
evidence chapter for an aggregate fallback. Manual priority is explicit and does
not depend on a synthetic zero SAD tying with a real zero score.

Direct resolution: manual palette, manual chapter, statistical palette,
statistical chapter. The forward compatibility API then retains its aggregate
statistical and numeric-identity fallbacks, tagged as such. It never borrows a
different chapter's manual decision as an aggregate statistic.

Reverse enumeration resolves each palette independently. A manual chapter answer
suppresses that source's statistical links; a manual palette answer replaces only
that palette. Other explicit palettes survive. Legacy chapter-only records have
unknown native palette and retain palette-0 rendering. Inputs are not modified.

**HIGH — source availability (`tilesets/substitution.py`):** available loaded
sources are filtered before exact-target / variant-0 / any-variant ranking.
Within a tier, manual answers win, followed by statistical and aggregate
candidates. Numeric fallback remains a last, unverified preview option and cannot
resurrect a source manually assigned to another MC. Loaded filename stems and
GUI slot aliases resolve to the same source. Secondary-cell providers also accept
filename aliases. The callback exposes selected records as `.resolutions`.

**MEDIUM — correspondence:** all statistical and aggregate answers remain
candidates. A deterministic selected donor is not proof of correct artwork,
palette adaptation, map identity or historical recovery. No genealogy confidence
or reconstruction grade is raised by this change.

## Rendering and consumers

**HIGH — implementation (`sprites/mobile_tile_to_android.py`):**
`produce_build_tile` accepts the selected source palette explicitly. It uses the
same `render_tileset_variant` as Sprite Converter, retaining authored inline
palettes, cell maps, forced Android cells and fill policy. Registered custom
palette indices are resolved as custom colors rather than silently using native
palette 0. Missing sources return None; conversion failures propagate instead
of returning an unconverted 16px sheet as a successful Android result.

The renderer copies its input spec. Integer 2x nearest-neighbor scaling remains
unchanged. An authored/custom palette bypasses automatic variant copying or
recoloring. Strategies remain explicit: `native` keeps the selected Mobile colors,
`verbatim` copies a nonzero Android variant, `swap` uses the existing Android LUT,
and `nearest` uses the existing nearest-color projection. The same strategy and
recipe must be selected when comparing outputs.

- Maps and extracted maps share `mobile_tileset_provider` with native palette
  rendering and the existing saved-build fill flags.
- Mass conversion uses the same provider, with its chosen fill/variant strategy.
  Base output names retain the resolved variant, including nonzero variants;
  enabling additional variants includes palette-specific targets and available
  Android variants. Explicit saved-build variants are still included. Duplicate
  target sheets are resolved once rather than overwritten by iteration order.
- Port Builder retains its matched destination variant and uses the same renderer
  for the explicitly selected source. Its existing fill default remains intact;
  turning filling off preserves original target dimensions and explicit forced
  Android edits. Explicit port items do not silently change their saved targets.
- Sprite Converter reverse selection includes the matched Mobile palette and
  loaded-file identity. Palette/variant switches follow the linked selection;
  disabling Link auto-match retains independent selection. Preview now also
  supplies the secondary-source provider to the shared renderer.

**HIGH — preservation:** mapping JSONs and existing authored edits are not
regenerated or migrated. `resolve_tileset_build` retains its legacy
highest-numbered-chapter sharing policy for untouched records. Subsequent work
adds [linked Maps tabs](linked_maps.md), the [tile inspector](tile_inspector.md),
and [coverage review, explicit sharing and opt-in palette adaptation](tileset_review.md).
Automatic seam repair remains future work. Existing blank cells are not automatically filled or reconstructed
by this matching correction. Existing explicit fill settings still apply.

## Genealogy and saved reports

**HIGH:** genealogy's current-lookup evidence now reflects corrected per-palette
selection; raw stored records remain unchanged. Earlier source-bound graphs can
have different effective binding metadata and must be regenerated when binding
validation rejects them. This implementation does not rewrite saved reports or
promote fuzzy/layout suggestions to production mappings.

## Handoff / validation

Focused regressions in `tests/test_tileset_matching.py` cover manual scope,
palette retention, deterministic ordering, missing donors, filename aliases,
custom palettes, saved builds, conversion errors, actual batch filenames and
pixel agreement between consumers with matching policies. The existing genealogy
test that intentionally recorded the former per-palette omission now checks the
corrected lookup while retaining the original statistical evidence.

Validation completed on 2026-11-04: 356 tileset/genealogy tests (one skipped),
23 existing porting tests (one skipped), and 13 map-draw tests. In total,
390 passed and two skipped; `git diff --check` passed. All 319 stored statistical
palette records were checked against live forward resolution. The original
Chapter1 entry-0/palette-1 regression was reproduced against native assets and
verified fixed using integer nearest-neighbor reference pixels. Across all 171
decoded Android sheet variants, Maps/extraction/batch agreed on source
availability and produced identical pixels for all 114 resolved sheets under
the same native/fill policy; 57 remained unavailable. This checks consistency,
not correctness of every statistical match or final game screenshots. No GUI
layout or in-game validation was performed in this step.

Potential Opus overlap: the small consumer integration edits are in Maps,
Extract, Converter, Android Export and Ports; the main new services are additive
under `ffd/tilesets/`. Recheck working-tree changes before continuing. No native
parser, oracle vector, Android/Mobile source artwork, map-pair manifest, or mapping
sidecar was edited. Detailed local assessment remains in the workspace's
`reports/FFORACLE_TILESET_MAP_ASSESSMENT_2026-11-04.md`.

## cpk9 / mc9 screenshot follow-up

**HIGH — reproduced 2026-11-04:** Prologue cpk9 palette 0 was inheriting the
Chapter4 entry-9/variant-0 recipe whose saved note is `build for mc79_0`.
That recipe includes a 136-entry palette, one secondary-source cell remap and
29 forced Android cells. Prologue's native sheet uses 127 palette entries.
The old conversion applied both the wrong palette-index interpretation and
foreign cell edits. The native/custom-palette comparison introduces zero
transparent pixels, but turns 2,535 originally light source pixels dark
(mean RGB >120 becoming <60). Visual output reproduces the screenshot's
speckling. Chapter1 and ChapterOnline cpk9 palette-0 pixels compare equal.

**HIGH — correction:** `resolve_build_for_source` filters build candidates by
destination MC and native palette count before applying the complete recipe.
Old editor-generated target notes are recognized exactly, and new saved builds
record an optional `mc_id` explicitly. Loading a build in the editor restores
that destination before consulting current auto-matches. Batch variant planning
does not attach a foreign recipe's variants to another MC. Highest-chapter
precedence remains among eligible builds; unknown free-form legacy notes retain
their old meaning. No sidecar is rewritten automatically.

**HIGH — verification:** corrected Prologue mc9_0 equals native conversion with
the same Android-fill policy, byte for byte. Incompatible Chapter4 palettes are
also excluded for Prologue mc9 variants 1/2. The Chapter4 recipes remain eligible
for their intended mc79_0, mc9_1 and mc9_2 destinations. Exact before/after PNGs
and metrics are saved outside the repository under
`reports/cpk9_mc9_2026-11-04/` in the workspace root. Both PNGs were visually
inspected. This is converter-output verification, not an in-game run.

Six new regression cases cover destination scope, palette-count mismatch,
explicit/legacy destination metadata, eligible-build precedence, batch variant
scope and Port Builder's reported recipe. The follow-up run completed 362
tileset/genealogy tests and 23 porting tests: 383 passed, two skipped.
Palette length alone does not establish general cross-chapter index compatibility;
the later [sharing controls](tileset_review.md) bind explicit permissions to
loaded source stems, while layout equivalence remains a review decision.
