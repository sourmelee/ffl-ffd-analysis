# Visual tileset review queue

The queue previews the disabled recipes in [the tileset review catalog](../../data/tileset_review_candidates.json). Each entry compares the Android sheet with the candidate. Where the indexed Android maps refer to that sheet, it also compares the two versions in the same scene.

## Generate the local gallery

From the FFOracle root, point the command at your decoded Android assets, corresponding raw extraction if available, and your Mobile scratchpads.

```powershell
$scratchpads = (Get-ChildItem ../Mobile/Scratchpads -File -Filter '*.sp').FullName
python tools/tileset_review_queue.py --proper ../Android/proper_obb --raw ../Android/raw_obb --sp $scratchpads
```

Open `local/tileset_review_queue/index.html` in a browser. Keep the `atlases` directory beside it. Both contain local previews made from supplied files. Use `--out` for a different local destination. The gallery lists unavailable previews with their input error.

## Review a candidate

1. Select the target and a scene. The queue chooses up to three representative crops for map placements, Android art and animated chips. It reports how many indexed maps use the sheet. Sheets without indexed placements have full-sheet previews.
2. Select **Play** to watch the original and the draft in sync. Pause, step a field tick or scrub to inspect individual seams. The viewer reads loop and ping-pong sequences and their tick divisors from the Android chip records and field constants. It uses a 30-tick-per-second viewing rate. These excerpts show tile planes and geometric chip animation. Field actors, events, palette effects and camera behavior are outside the preview.
3. Use **Preview with Android fallback** to fill missing Mobile cells with their Android counterparts for comparison. Orange outlines identify that fill. Switch it off to see the gaps in magenta. Gold identifies Android cells retained by the recipe itself. Cyan identifies animated cells on the target sheet. The outlines follow the displayed animation frame. The sheet pane lists the affected cell IDs, including those outside the selected crops.
4. Choose **Approve for promotion**, **Needs changes** or **Keep Android**, then save the decision. Include the map, cell or animation tick in your notes if a change is needed. Export the decisions as JSON to share them or keep a portable copy. Use **Import decisions** to load that file in another browser. A decision from a changed preview appears as **Preview changed** and requires a fresh review.

The queue only records explicit verdicts. Its approval receipt identifies the recipe and rendered evidence, and records the selected Android fallback preview mode. Enabling a conversion in the approved catalog is a separate step after reviewing the receipt. The queue leaves both recipe catalogs and the source files untouched.

## Local coverage snapshot

The local run loaded all 83 candidate recipes and indexed 1,679 Android maps with no reader warnings. It produced 137 crops for 73 recipes. Twenty-nine recipes had native animated placements. Ten recipes had no indexed map bindings and use full-sheet previews. The gallery highlighted possible Android fill on 72 sheets and explicitly retained Android cells on three sheets. The crop selection is for visual review. It does not cover every map placement or replace an in-game check.
