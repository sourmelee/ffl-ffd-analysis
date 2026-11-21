# Mobile graphics retained in Android: investigation

[Documentation home](../README.md) · [Section index](README.md)

Audit snapshot: 2026-11-21. FFOracle base `a8b7fe7`; FFSeraph inspected at
`465589f`. Input: local `Android/main.obb` and all six `.sp` files in
`Mobile/Scratchpads`. `main_mobile.obb` is not treated as independent retail
evidence because it may contain previously converted assets.

## Findings

**HIGH — direct recovery:** the OBB has 2,533 entries. The known retained Mobile
picture packs contain 509 picture/palette variants. Exact decoded RGBA comparisons
against all six surviving scratchpads find 24 variants absent from that supplied
corpus. This measures absence from our surviving dumps, not previous discovery by
the project or the chapter where the image was used.

| Retained pack | Picture/palette variants | Absent from six SPs |
|---|---:|---:|
| `bg.dat` | 45 | 11 |
| `feimg.dat` | 5 | 0 |
| `bip.dat` group 0 | 182 | 0 |
| `bip.dat` group 1 | 9 | 0 |
| `bip.dat` group 2 | 268 | 13 |
| Total | 509 | 24 |

**HIGH — directly assembled backgrounds:** `bganm.dat` composes the 20 background
IDs into 45 palette variants. IDs 1 (three palettes), 17 (five) and 19 (three)
produce 11 frame-zero backgrounds absent from the supplied SP corpus. These are
rendered from stored Mobile artwork and animation data, not guessed from Android
redraws. Their earlier identification is already recorded in `mobile_graphics.md`;
this run establishes reproducible counts, exact comparisons and exports.

The other 13 picture variants are group-2 entries 96/p0, 98/p0–1, 100/p0,
101/p0–7 and 102/p0. Visual inspection shows a small figure-like graphic,
blue/pale streak-and-star pieces, round/beam pieces, eight vortex-like palettes,
and a two-view ship-like image. These descriptions do not assign a spell,
character, location or story meaning without an independent reference trace.
They are effect components or sheets; recovering them does not recover every
missing Mobile battle-effect animation that may have referenced them.

**HIGH — search boundary:** scanning all decrypted OBB entry payloads for plausible
raw `ic` headers and complete tile references finds 149 candidates, all inside
the already known `bg.dat` (20), `bip.dat` (124) and `feimg.dat` (5). The known
picture-pack parser also decodes compressed entries. There is no top-level
`chpk.dat`, `ene.dat`, `img_etc.dat`, or native `cpk` picture bank in this OBB.
This scan does not prove that no differently encoded or compressed remnant exists.

**HIGH — useful character palettes already survive:** the six SPs contain 464
distinct decoded character-sheet/palette images. In `ChapterGladiatorHall.sp`,
the Dark Knight first-body sheet `chpk` 43 and Paladin first-body sheet 46 each
contain all eight native palettes 0–7. The party palette relationship assigns
slot 0 to Sol and slot 4 to Nacht (`chara_set.dat`, `battle_spec.palette_members`).
Thus a Mobile Dark Knight in Sol's palette or Paladin in Nacht's palette can be
rendered from stored variants, without inventing a color map. The job named
ナイト in Japanese is **Paladin** in the Android `system_message` English Job
table (job 15). This establishes stored artwork, not historical gameplay availability.

Android's job textures are different: palette-suffixed files can contain distinct
character bodies rather than pure recolors (`battle_spec.JobPort`). Do not assume
an Android `fldchr` suffix gives a universal index-to-index Mobile palette. The
new Character Lab keeps suggestions editable and records explicit RGB mappings.

## What FFSeraph knowledge enables

| Asset or operation | Feasibility and confidence |
|---|---|
| Retained background, effect, weapon and scene artwork | HIGH: decode surviving Mobile containers directly; use `bganm` to assemble backgrounds. |
| Surviving SP characters and cross-side palette slots | HIGH: decode native geometry and stored palettes; map into Android field/battle/menu rectangles with existing specifications. |
| New character palette combinations | HIGH for repeatable color transfer; historical authenticity is unproven. Neither palette transfer nor file export unlocks jobs. |
| Android redraw → original Mobile pixels | Not a lossless inversion in the seven sampled protagonist/job atlases. All contain nonuniform 2×2 pixel blocks within animation rectangles. Downsampling creates a new approximation. This is a sample at the original rectangle alignment, not an exhaustive impossibility proof. |
| Missing Mobile tilesets/maps | MEDIUM for documented reconstructions: surviving SP donor tiles, Android map geometry and animation/transform knowledge can constrain assembly. Existing genealogy/map-identity tools must distinguish exact donors from palette/fuzzy candidates. No new complete missing-chapter tileset is established by this audit. |
| Missing poses, chapter-exclusive enemies or effect timelines | LOW unless matching pixels/animation records survive. Native engine behavior supplies placement and interpretation, not absent artwork. |

FFSeraph `src/image_assets.cpp` establishes ICP channel-marker decoding, logical
versus physical image sizes and the `.dat`-before-`.png` search order.
`src/field_assets.cpp`, the FFOracle animation parsers and the existing character
mapping specs provide actual rectangles and transforms. These make converted
assets usable without guessing atlas positions. They cannot recreate original
artist decisions that were replaced by Android redraws.

**Correction to earlier documentation — HIGH:** the old claim that Android
"never reads" all four retained packs was too strong. The native decompile calls
`BufferControl::Set(..., "bganm.dat")` in `GameClass` initialization
(`Decomp/FFV_FFD_compare/libjniproxy.so_new.c:149552`). This proves a registered
buffer reference, not that every retained image is drawn. Full runtime reachability
of every record is outside this image-corpus audit.

## Reproduce and inspect

From `Python/`:

```powershell
python tools/mobile_leftover_audit.py --obb ../Android/main.obb --sp-dir ../Mobile/Scratchpads --out reports/mobile_leftovers_2026-11-21
```

The report records OBB and SP SHA-256 hashes, each image's RGBA hash and exact SP
matches, native job palette coverage, signature candidates, and seven reverse-upscale
probes. Generated outputs under `reports/mobile_leftovers_2026-11-21/`:

- `audit.json`: detailed evidence and coverage, with the command summary.
- `obb_only/`: the 24 directly retained picture variants.
- `backgrounds/`: the 11 composed frame-zero background images.
- `obb_only_pictures.png`, `obb_only_backgrounds.png`: inspected contact sheets.
- `character_examples.png`: illustrative field recolor and two stored job palettes.
- `examples/sol_nacht_colors/`: inferred field color transfer, source geometry intact.
- `examples/native_dark_knight_slot0/`: native Mobile Dark Knight palette 0 in Android layout.
- `examples/native_knight_slot4/`: native Mobile Paladin (Japanese Knight) palette 4 in Android layout;
  Android `fldchr46_4` is a new destination in this corpus. Gameplay must actually
  reference the new model/palette to show it.

Each example folder contains raw replacement containers, PNGs and a port-set recipe.
These are small overlays, not complete playable asset folders. Original inputs
are unchanged. The character examples require the supplied postgame scratchpad.

Use [the Character Lab workflow](../development/character_lab.md) for other
combinations and Port Output to build a separate Android OBB or FFSeraph folder.
Validation covers exact source-index/alpha retention, duplicate-RGB indices,
recipe round-trips and changed-source rejection, main/menu conversion, encoded
container readback and folder writes. Runtime Android/FFSeraph gameplay remains
unverified for these new experimental combinations.
