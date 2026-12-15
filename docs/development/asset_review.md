# Unified graphics review

Use **baked → Unified graphics review → Review comparisons.html** for
graphics review. Refresh this same page as recipes change. The gallery
includes character and menu sheets, monsters, standalone graphics, tilesets,
battle backgrounds, field textures, weapon pictures, battle UI and effects.

## Give recipe directions

1. Search by asset, source, spell ID, recipe, or description. **All candidates**
   shows approved recipes, drafts, and saved options. Use **Without candidates**
   to inspect assets that lack a proposed conversion. **Awaiting decision**
   finds drafts and saved options with no decision, plus changed previews
   that need a fresh decision. Search `palette_shape_candidates` for the
   November 28 drafts.
2. Open a card and pick the candidate to review. Compare the Android original,
   the rendered candidate, and the Mobile source where available. **View**
   opens saved map excerpts, crops, or other detail comparisons.
3. Use **Confirm**, **Request changes**, or **Keep Android** to record a
   decision about that candidate. With focus outside a text field or picker,
   press **C**, **R**, or **K** for those decisions. Press **N** or select
   **Next unresolved** to move through the candidates in the current filters.
   Notes alone keep a candidate in the queue.
4. Add directions with an action, source, target, and description. You can type
   a tile or pose ID. You can also click an image and use **Use point as
   source** or **Use point as target**. Source and target can come from
   different pictures or views. The export records their coordinates,
   image revisions, and applicable tile, pose, or frame labels. **Reuse a
   saved direction** copies the action, text and typed labels into an editable
   draft. Select new pins on the current images, then choose **Add direction**.
5. Select **Export feedback** to save a JSON file for the next recipe pass.
   **Import feedback** accepts this file and earlier FFOracle review exports.
6. **Save to folder…** (Chrome or Edge) saves every decision automatically.
   Choose `Python/local/asset_review/feedback/` once; the page then rewrites
   one JSON file there after each change, named after the page
   (`fforacle-unified-review-v2.json`, or the proposals page's own name). The
   header shows the file and the last save time. The page remembers the folder;
   after a browser restart, select **Resume auto-save** once to grant access
   again. Connecting a folder that already holds the file merges its decisions
   first, so you can switch browsers. Other browsers keep **Export feedback**,
   which now names the download after the page and the date.

The page stores feedback in the current browser when local storage is
available. Export before switching browsers or moving the page. Feedback
records a review decision for the exact option. FFOracle's conversion
catalog is updated separately after reviewing that feedback: for recreation
drafts and generated proposals, `python tools/recreation.py review` sorts the
saved verdicts into accepted recipes, a fix queue and Keep-Android
rejections, and `--promote` adds the accepted ones to the catalog
([review loop](recreation_kit.md#m5-status-2026-12-15)).

## Refresh the same page

To update only the page controls after a template change, keep the data and
run `python tools/asset_review.py --retemplate "baked/Unified graphics review/Review comparisons.html"`.

From the repository root, supply the local Mobile and Android inputs:

```sh
python tools/asset_review.py --sp-dir path/to/Scratchpads --raw-dir path/to/raw_obb --proper path/to/proper_obb --jar path/to/game.jar
```

The refresh reads the approved catalog, the disabled draft catalogs, saved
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

## November 28 palette and shape review

The 197 enabled effect-texture recipes reproduce the complete Android alpha
channel and every visible RGB value. Each encoded output was checked against
the local OBB references, including the 1.2.0 release. These matches document
Mobile artwork already present in Android. Exact-match recipes check the pixels
again at conversion time. An incompatible reference stays on Android artwork.

The 114 optional recipes cover 24 effect textures and 90 monsters. For the
monsters, a previously mapped Android sheet has identical alpha at every pixel
and a consistent color substitution at each visible position. Each recipe
names that reference. Eighty-eight use a native Mobile palette and two infer
a recolor. Review shading and placement on the rendered monster. For effect
textures, check the individual cells of the atlas and their edges in motion.

The refreshed gallery lists 1,721 assets with candidates and 434 without.
The largest remaining groups are 229 battle-effect textures, 111 monsters
and 74 character sheets. Search by recipe ID or catalog filename to narrow
the review queue to a particular batch.

## December monster placement review

Search `dec02-mon` to see seven new drafts for models 13, 43, 60 and 64.
Each uses a native Mobile palette at 2× scale, centered horizontally and
aligned to the lower edge of the visible Android sprite. Their silhouette
overlap ranges from 88.5% to 94.0%. The chapter monster tables did not
provide a matching named record for these targets. Review placement and
shading before confirming a recipe.

Open **Overlay Android and candidate sheets** on any same-size pair and move
**Candidate opacity** between 0% (Android) and 100% (candidate). The arrow keys
adjust the focused slider. Use the individual panels to pin a source or target
pixel for a proposed fix.

[Development index](README.md)
