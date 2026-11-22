# Unified graphics review

Use **baked → Unified graphics review → Review comparisons.html** for
graphics review. Refresh this same page as recipes change. The gallery
includes character and menu sheets, monsters, standalone graphics, tilesets,
battle backgrounds, field textures, weapon pictures, battle UI and effects.

## Give recipe directions

1. Search by asset, source, spell ID, recipe, or description. **All candidates**
   shows approved recipes, drafts, and saved options. Use **Without candidates**
   to inspect assets that lack a proposed conversion.
2. Open a card and pick the candidate to review. Compare the Android original,
   the rendered candidate, and the Mobile source where available. **View**
   opens saved map excerpts, crops, or other detail comparisons.
3. Use **Confirm**, **Request changes**, or **Keep Android** to record a
   decision about that candidate. Keep broader instructions in **Notes**.
4. Add directions with an action, source, target, and description. You can type
   a tile or pose ID. You can also click an image and use **Use point as
   source** or **Use point as target**. Source and target can come from
   different pictures or views. The export records their coordinates,
   image revisions, and applicable tile, pose, or frame labels.
5. Select **Export feedback** to save a JSON file for the next recipe pass.
   **Import feedback** accepts this file and earlier FFOracle review exports.

The page stores feedback in the current browser when local storage is
available. Export before switching browsers or moving the page. Feedback
records a review decision for the exact option. FFOracle's conversion
catalog is updated separately after reviewing that feedback.

## Refresh the same page

From the repository root, supply the local Mobile and Android inputs:

```sh
python tools/asset_review.py --sp-dir path/to/Scratchpads --raw-dir path/to/raw_obb --proper path/to/proper_obb --jar path/to/game.jar
```

The refresh reads the approved catalog, both disabled draft catalogs, saved
port sets, and earlier comparison pages under `baked/`. It renders recipes
through the Ports implementation and includes companion and grouped outputs.
Use `--portset` to add another source-bound recipe file and `--history` to point
at a different archive directory. An unavailable recipe remains listed with
its missing input or render error.

The first refresh preserves the previous unified page under `local/asset_review/`.
The refreshed HTML uses the adjacent `review-images/` directory. The generated
page and its previews stay local. Retain feedback exports and the archived
original page to import their contents after moving to another workspace.

## November 22 review batch

The local refresh indexed 2,155 asset rows, 1,296 distinct recipes, and
4,402 rendered options or saved comparisons. It retained the latest tileset
drafts and added 15 battle-effect drafts drawn from shared spell records.
The six song variants use Mobile bank 1, entry 17, with distinct palettes
for the Android destinations. Nine other entries use shared spell IDs for
their effect pairing. Sampled frame strips show the Mobile, converted, and
Android renderings. Live battle timing and actor interaction remain open.

[Development index](README.md)
