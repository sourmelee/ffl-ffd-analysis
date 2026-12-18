# Approved field effects

The [approved catalog](../../data/approved_ports.json) enables all four reviewed recipes. Use **Ports → Port Builder → Add all approved conversions** with the original Android OBB and Chapter 1 Mobile scratchpad. The catalog uses the filename stem `Chapter1` for the FFSeraph launcher. FFOracle also resolves the workbench label `Chapter 1`.

The [review snapshot](../../data/drafts/field_effects.json) remains disabled for reproducing the four previews independently of other approved recipes. No extracted sheets, remaster folder, Java runtime or existing overlay are needed to render them.

From the FFOracle root, adjust the two input paths as needed.

```powershell
python tools/ports.py preview data/drafts/field_effects.json --include-disabled --sp "Chapter 1=../Mobile/Scratchpads/Chapter1.sp" --obb ../Android/main.obb --out local/recreation/field_effects
```

The preview command renders disabled items in memory only. Each PNG shows the primary Mobile donor, draft sheet and Android original from left to right. The secondary smoke donor contributes to the crystal draft. Output belongs under the ignored `local/` directory. A normal build of this portset has no enabled items.

## Recipe inputs

The versioned layouts live in [field_effects.py](../../ffd/recreation/field_effects.py). Recipes specify the Mobile entries, indexed donor fingerprints, hashes of the Android target and field animation member, and RGBA ramps in hex. Ramp values are adjustments derived from the external visual references. Rendering reads pixels from the supplied archives. A mismatched source requires fresh review before using that edition.

| Targets | Mobile sources | Android layout | Check |
| --- | --- | --- | --- |
| `fldchr198_0`, `fldchr198_1`, `fldchr198_2` | `bip.dat` group 2 entry 21 | Record 28, ICP 128 × 32 with 96 × 32 logical size | Two original solid-color samples followed by three bubbles |
| `fldchr193_0` | `chpk.dat` entry 87 and `bip.dat` group 2 entry 16 | Record 42, INP 512 × 128 | One blank key, blue and silver crystals, three shards, glow and smoke |

The bubble layout keeps the separator at x = 95 and the entire 32 × 32 square at x = 96–127, including the original color and alpha of each variant. Keep the 128-pixel physical width when exporting. Cropping to the 96-pixel logical width removes the square. One native sample starts at x = 129 and relies on FFSeraph's texture clamping. The small bubbles contract the center of the donor and close the rim.

The crystal layout splits the doubled donor into separate columns before placement. Smoke uses three Scale2x passes on two shade bands followed by nearest center sampling.

## FFSeraph validation

Run `python -m unittest discover -s tests -p test_recreation_field_effects.py`. The archive test uses the paths above when present. It compares all four decoded outputs with hashes of the earlier layout trials and independently checks the ICP channel order and logical size.

FFSeraph revision `8475012` imported the approved catalog using its launcher source and this FFOracle checkout. Both an OBB plus Chapter 1 import and a full six-scratchpad import with the Mobile JAR produced the same four overlays. The offscreen field renderer reproduced all 22 visible draws from the approved trials. The remaining key stayed blank. Campaign playback is a separate check.

The game draws the converted PNGs. The packaged launcher bundles a specific FFOracle revision via `launcher/recipe-source.json`. To distribute the new recipes, update that pin to a commit containing both the catalog and converter, rebuild the launcher package and regenerate the artwork from the original inputs.
