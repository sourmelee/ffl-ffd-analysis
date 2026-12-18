# Field effect draft review

[`data/drafts/field_effects.json`](../../data/drafts/field_effects.json) is a separate FFOracle portset. All four items are disabled. They require the original Android OBB and the Chapter 1 Mobile scratchpad. No extracted sheets, remaster folder, Java runtime or existing overlay are needed to render them.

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

The bubble layout keeps the original Android columns starting at x = 95. One native sample starts beyond the physical image at x = 129 and relies on FFSeraph's texture clamping. The small bubbles contract the center of the donor and close the rim. The crystal layout splits the doubled donor into separate columns before placement. Smoke uses three Scale2x passes on two shade bands followed by nearest center sampling. These are reconstruction choices for human review.

## Validation and promotion

Run `python -m unittest discover -s tests -p test_recreation_field_effects.py`. The archive test uses the paths above when present. It compares all four decoded outputs with hashes of the earlier layout trials and independently checks the ICP channel order and logical size.

For the initial review, FFSeraph revision `8475012` selected isolated PNG overlays decoded from the encoded drafts. Its offscreen field renderer drew records 28 and 42 against the corresponding Android originals. All 22 visible draws matched the earlier trial captures. The remaining key stayed blank. Campaign playback is a separate check.

Review the shades, transitions and separation of the shards and smoke before deciding on each target. Keep the portset outside the approved catalog pending explicit approval. Previewing a draft records no approval.
