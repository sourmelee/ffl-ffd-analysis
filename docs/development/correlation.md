# Correlation atlas

[Development index](README.md) · [Recreation kit plan](recreation_kit.md) · [Unified graphics review](asset_review.md)

Audit snapshot: 2026-12-14. Implements milestones M0 and M1 of the
[recreation kit](recreation_kit.md) for four families: monsters, tilesets,
pictures (effect, field, UI and standalone textures) and characters. Battle
backgrounds, weapons, battle UI and effect sequences rely on their existing
recipes for now.

## Run

From `Python/`:

```sh
python tools/correlation.py ground-truth
python tools/correlation.py run --family monster --budget 150     # repeat until "0 remaining"
python tools/correlation.py run --family tileset --budget 150
python tools/correlation.py run --family picture --budget 150
python tools/correlation.py run --family character --budget 150
python tools/correlation.py atlas
```

`run` stops after `--budget` seconds and appends to
`local/correlation/cache/<family>.jsonl`; rerunning continues where it
stopped (`--restart` discards the cache). `atlas` writes
`local/correlation/atlas.json` and a readable `atlas.md`. All outputs stay in
ignored `local/`.

Inputs: `Android/raw_obb` and `proper_obb`, every Mobile scratchpad plus the
Android leftovers in Mobile format, and the handset JAR. The character family
also reads the Character Workshop native census
(`local/character_workshop_native_census_2026-12-11.json`; `--census` to
choose another) and streams it with `ijson` when installed. Repacked OBBs such
as `main_mobile.obb` are **not** inputs: they are Ports outputs and would let
earlier conversions confirm themselves.

## Ground truth (M0)

**HIGH — implementation (`ffd/correlation/ground_truth.py`):** every recipe in
the approved catalog, the catalog draft files, portsets under `baked/` and
generated proposals under `local/asset_review/claude_proposals/` becomes one
record per target and recipe. Saved review verdicts from
`local/asset_review/feedback/` (the review pages' folder auto-save) attach to
the matching recipe: *confirm* raises a record to `reviewed`, while *revise*
and *keep Android* keep it out of the strongest-per-target choice. The
2026-12-14 index held 6,516 records for 1,489 targets (1,071 approved).

## Evidence and measured tiers (M1)

Each family ranks Mobile sources per Android target; `tier` names the best
candidate's evidence class. **Measured** = the share of approved recipes where
the tier's top pick equals the approved Mobile source (entry and palette), and
where it at least names the right entry. Local run of 2026-12-14:

| Family | Tier | Evidence | Approved pairs | Top pick | Entry |
| --- | --- | --- | ---: | ---: | ---: |
| Monster | high | same model and palette, silhouette ≥ 0.75 | 138 | 100% | 100% |
| Monster | remap | same model (or Android reskin), palette absent on Mobile | 154 | 40% | 100% |
| Tileset | same id | Mobile CPK = mc id with supported cells | 53 | 74% | 89% |
| Tileset | covered | ≥ 30% of cells from one sheet | 9 | 89% | 100% |
| Tileset | low | weaker cell support | 21 | 14% | 38% |
| Picture | exact | ≥ 95% of visible pixels reproduced | 197 | 100% | 100% |
| Character | high | party job + member, or same id and palette | 348 | 100% | 100% |
| Character | remap | same id, other palette | 15 | 40% | 100% |
| Character | look-alike | pose shape and colour only | 4 | 25% | 25% |

**MEDIUM — interpretation:** a *remap* tier picks the right model but not the
palette. Approved recipes for these targets use palette 0 plus a reviewed
recolour, so these are inputs for the palette-remap generator rather than weak
matches. Tilesets that fail the same-id rule are mostly genealogy recipes
assembled from other CPKs, which per-cell voting cannot infer.

Strong tiers without an approved or reviewed recipe are listed as
*opportunities*: 210 monsters, 61 tilesets, 25 pictures and 112 characters on
2026-12-14, including 101 character sheets with high evidence and no recipe at
all. They feed the M2 generators.

## Method notes

- Monsters: Mobile `ene.dat` art at 2× placed by the approved convention
  (centred, bottom 0–1 px below the Android sprite); best offset within ±4 px
  reported separately. Android reskins are identical silhouettes across models.
- Tilesets: per 32 px cell, nearest chips by 8×8 feature, re-ranked by shape +
  blurred colour and a luminance-structure correlation (score ≥ 0.85, r ≥ 0.6
  to vote).
- Pictures: whole Mobile pictures at scales 1–4, anchored by any matching
  component, so multi-part pictures inside atlases are found.
- Characters: native census frames, content-cropped, Android pooled 2×2,
  bottom-centred; sheet score = mean best pose IoU minus colour distance;
  owner keys from party and map records.

Tests: `tests/test_correlation.py` (synthetic ground truth, verdicts,
calibration, tier rules and the resumable runner).
