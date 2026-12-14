# Mobile-asset recreation kit — plan

[Development index](README.md) · [Unified graphics review](asset_review.md) · [Character Workshop](character_workshop.md)

Audit snapshot: 2026-12-14. Status: **M0 and M1 implemented** for monsters,
tilesets, pictures and characters ([correlation atlas](correlation.md)); M2
started with G4; G1–G3, G5 and M3–M5 planned. Decisions below were made on 2026-12-14.

## Goal

Recreate as many Mobile-look assets as possible for the conversion recipe kit,
automatically, from every available source, and route every result through
review before it reaches the approved catalog.

## Decisions (2026-12-14)

| Topic | Decision |
| --- | --- |
| Correlation | A tracked FFOracle module and CLI builds one versioned correlation atlas of every Mobile asset against every Android asset. Approved recipes are its ground truth and calibration set. |
| Autonomy | Every result is a disabled draft recipe in a proposals gallery. Only pixel-exact or identity-verified matches are pre-marked *Implement*. Nothing enables itself. |
| Generators | Palette remap of Mobile art; composition from Mobile parts; Android art reduced 2:1 (integer nearest) and quantised to Mobile ramps, as a fallback; pixel-assisted redraw drafts that always need a hand edit. |
| Studio output | Retail parts may be exported locally (`local/`, retail-tagged) for the kit. Custom-only characters keep today's rules. |
| Part extraction | Layer decomposition per pose: body = shared by every member and job; identity = shared by one member across jobs; outfit = shared by one job across members; doubtful pixels go to a review queue. |
| Palettes | Index-based ramps (swap whole skin/hair/outfit ramps); auto-fit ramps to the Android sheet being recreated; borrow any Mobile member/job palette; free custom ramps saved by name. |
| Poses | Field and battle. |
| Order | Highest coverage first: palette remaps, then tiles and cells, then characters, then effects. |

Pixel-art rule throughout: integer nearest-neighbour scaling only.

## Sources

Mobile: the six scratchpads, Android leftovers in Mobile format (`raw_obb`),
`Mobile/Scratchpads/Mobile_Assets_In_Android_Version_unused` (bg, bip, feimg)
and the handset JAR bitmaps. Android: `proper_obb`/`raw_obb`, `main_mobile.obb`
(its character members differ) and the 1.2.0 / 1.0.1 extracts; identical
members are deduplicated by hash and every distinct version is kept with its
provenance.

## Milestones

**M0 — Ground truth** (done, `tools/correlation.py ground-truth`). Index approved recipes, draft recipes, saved
comparisons and exported gallery feedback into one table of known
correspondences, with their review state.

**M1 — Correlation atlas** (done for four families, `tools/correlation.py run` / `atlas`).
Per asset family (monsters, characters, tilesets per cell, effect textures and
sequences, battle backgrounds, field textures, UI and standalone pictures,
weapons): candidates by exact pixels, palette partition, shape at integer
scales, id/palette convention, owner keys (party job + member, map events,
spell ids, monster/formation records) and structure correlation. Each evidence
type gets a measured precision from the approved pairs; confidence tiers come
from those measurements, not from thresholds chosen by eye. Output: versioned
JSON atlas plus a per-family coverage report.

Evidence measured on 2026-12-14 (characters, approved pairs): party job+member
99% identical art; map event 74% (81% same entry); pose shape+colour alone
35% (91% same entry); approved recipes keep entry = Android id 93% and
palette = Android variant 95%.

**M2 — Generators, highest coverage first.** G1 palette remap (index ramps
fitted to the Android variant); G2 tile cell composition (generalising the
2026-12-14 cell-by-cell pass with its structure guard); G3 character
composition from layers (M3); G4 Android 2:1 reduction + Mobile-ramp
quantisation, always labelled as derived from Android; G5 redraw drafts,
always needing a hand edit. Every output is a disabled Ports recipe plus a
gallery card naming its generator and evidence.

**M3 — Layer decomposition.** Field and battle layers per pose from
consensus across members and jobs, indexed palettes preserved, doubtful
pixels queued for review in the Workshop. Replaces the contrast-only masks
behind today's retail wardrobe.

**M4 — Studio.** The Creator gains retail parts from M3 with ramp swapping,
fit-to-Android, borrowed member/job palettes and named custom ramps. Retail
exports go to `local/` with a retail tag; the studio also saves a
composition recipe the kit can replay.

**M5 — Review loop.** Proposals gallery regenerated from the atlas and
generators; exported feedback re-imported to enable approved recipes and
re-queue fixes.

## M2 status (2026-12-14)

**Companion sheets are covered.** The 101 `fldchr{job}_{member}_1` sheets the
first atlas listed as unmatched are battle-menu companions written by the
approved battle recipes (`menu_sheet`, `character_battle_menu.json`). Ground
truth now records them (`tests/test_correlation.py`).

**What is actually missing** (no strong Mobile source, no approved recipe):
105 monsters (48 models), 68 character sheets, 26 tilesets and 449 textures
(423 effect textures). Strong matches waiting for review: 210 monsters, 61
tilesets, 25 pictures, 11 characters.

**G4 — Android 2:1 reduction (implemented).** Recipe source
`{"derive": "android", "stem": ..., "ramp": {...} | absent, "colours": n}`,
rendered by `ffd/recreation/derive.py` through the Ports converter: each 2×2
block's majority colour (opaque when at least two pixels are opaque), hard
alpha, colours snapped to the closest Mobile palette when it fits within
16/255 (fitted on 32 frequency-weighted representative colours), otherwise to
k-means colours seeded so small distinct hues survive, then 2× integer
nearest expansion on the same canvas. Every draft says it is derived from
Android art.

```sh
python tools/recreation.py derive --family monster      # character, tileset, picture
python tools/recreation.py gallery --portset local/recreation/g4_monster.json --portset local/recreation/g4_character.json --portset local/recreation/g4_tileset.json --portset local/recreation/g4_picture.json
```

The gallery (`baked/Recreation review/Review recreation.html`) caches each
rendered draft and continues on rerun. 2026-12-14: 642 drafts (103 monsters,
68 characters, 24 tilesets, 447 textures), all rendered.

**LOW — suitability:** characters, monsters, doors and fire effects read as
Mobile-style pixel art in spot checks; title-text textures (`efcimg3`, e.g.
後編) lose legibility at half resolution and belong to G5 (redraw drafts).

## Open questions

- Whether Mobile field sheets vary by job as battle sheets do; M3 measures
  this before field outfits are promised.
- Effect sequences cannot be judged from sampled stills; they need an
  in-motion comparison before generators touch them.
