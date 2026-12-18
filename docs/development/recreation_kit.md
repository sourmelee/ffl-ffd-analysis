# Mobile-asset recreation kit — plan

[Development index](README.md) · [Unified graphics review](asset_review.md) · [Character Workshop](character_workshop.md)

Audit snapshot: 2026-12-14. Status: **M0 and M1 implemented** for monsters,
tilesets, pictures and characters ([correlation atlas](correlation.md)); M2
G3 and G4 implemented; M3 has its label page and layer export (roles awaiting
review); M4 has the layer wardrobe, ramps and local retail export; M5's review
loop is implemented; G1, G2 and G5 planned. Decisions below were made on 2026-12-14.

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

## M3 status (2026-12-14)

**Sheets.** 51 bound party sheets: 31 battle job sheets (112×48, chpk
entries 5, 30–49, 123–146; one index map, a palette per member, only the
census-bound members counted: entries 30/32/… for members 0, 1, 2, 4, 7 and
31/33/… for 3, 5, 6) and 20 field sheets (80×144, one drawing and palette per
chara_set member, entries 13–29 plus 1 and 3; status-form sheets with 13–22
palettes are excluded). Bindings come from the Character Workshop census and
are cached in `local/recreation/party_bindings.json`. HIGH.

**Field sheets do not vary by job** (answers the old open question): each
member has one field drawing in one outfit, so field layers separate body,
hair and that outfit only. HIGH.

**Negative results.** Pixel consensus across one member's jobs fails (every
job is drawn in its own poses; only ~300–400 of 5,376 pixels agree). Exact
recurrence of member colours across jobs fails too: 430 of 438 eight-member
colour vectors occur on one sheet only, because skin and hair are retouched
per job by 1–16 levels. HIGH.

**Method.** Layers are index roles, so every layer is a complete region of
the original indexed drawing. `ffd/recreation/layers.py` suggests a role per
sheet and index — `outline` (near-black for every member, HIGH), `skin`
(skin tone for every member, MEDIUM), `hair` (member-varying colour that
recurs on the member's other job sheets within 20 levels, or sits mostly in
the head rows of each battle cell, LOW), `accent` (member-varying, job
specific, MEDIUM), `outfit` (shared by all members, HIGH on battle sheets) —
and field hair when a colour matches that member's recurring battle hair on
at least two sheets (LOW). `eyes` and `prop` are only set by hand. Groups:
body = outline + skin + eyes, identity = hair, outfit = outfit + accent,
prop = prop.

**Review.** Suggestions are a starting point; reviewed labels always win.

```sh
python tools/recreation.py layers-page     # baked/Recreation review/Layer labels.html
python tools/recreation.py layers-export   # local/recreation/layers/ + layer_library.json
```

The page shows each sheet in any member's palette, a role-tinted view and
the selected layer; hovering a row highlights its pixels, clicking a pixel
jumps to its index, keys 1–7 set roles, **Mark sheet reviewed** accepts the
rest. **Save to folder…** writes `layer_labels.json`
(`fforacle.recreation.layer_labels/1`) — point it at `local/recreation/`.
2026-12-14: 752 of 925 indices await review (every non-HIGH suggestion).
The export records the unreviewed indices per sheet so M4 can mark parts
cut from unreviewed roles. Spot checks: hair, skin and body read well on the
monk, white-mage and thief sheets; hooded and hatted jobs put hat or robe
colours into `hair`, and member 0's field shirt was caught by the battle-hair
match before it was limited to recurring colours — both are LOW and queued.

## M4 status (2026-12-15)

**Studio = Character Creator + layer wardrobe.** `tools/character_retail_wardrobe.py`
now builds the retail wardrobe from M3 roles: per battle job sheet a body,
hair, outfit (and prop) item, each one indexed drawing with palette variants —
the eight member schemes, outfits fitted to Android, named custom ramps. See
[Retail reference wardrobe](character_creator.md#retail-reference-wardrobe).

**Finding (HIGH):** every Mobile battle job sheet carries all eight member
palettes, including the members of the other body cut (Sarah, Alba and Diana's
colours on the men's Warrior sheet are complete, deliberate schemes), so
cross-member swaps on one drawing are retail-authentic colour sets.

**G3 — layer recolour compositions (implemented, `ffd/recreation/compose.py`).**
A composition keeps one Mobile drawing and gives each layer group a ramp
source: `palette` (same sheet), `member` (same sheet on battle sheets, else
borrowed from the member's battle sheets by role and luminance rank), `sheet` +
`member` (another job's colours), `android` (snap to an Android sheet's 32 most
common colours), `ramp` (named custom ramp) or `colours` (inline), each with an
optional `base` palette. A Ports character source with
`"compose": {"groups": {...}}` renders through the normal character conversion,
so approved frame mappings apply unchanged.

```sh
python tools/recreation.py ramp Ember outfit "#200808" "#7a1e10" "#d0502a" "#f8b070"
python tools/character_retail_wardrobe.py                     # offer the ramp as variants
# Creator: equip retail items, Export PNG… into Python/local/ (writes .retail.json)
python tools/recreation.py compose --from local/<name>.retail.json --target-id 30 --variant 0
python tools/recreation.py gallery --portset local/recreation/g3_compositions.json
```

**Validation:** synthetic tests (`tests/test_recreation_compose.py`, retail
layered tests); a Creator export's recipe re-rendered pixel-identical; the
Ports conversion of a composed Warrior recipe kept the approved silhouette
(alpha identical, 7,760 recoloured pixels) and rendered in the gallery with no
errors. The 68 missing character sheets are NPC sheets (fldchr60, 110–234),
not party jobs, so G3 does not fill them; it serves custom and alternate party
colourings.

## M5 status (2026-12-15)

**Review loop (implemented, `ffd/recreation/review_loop.py`).** Verdicts saved
with **Save to folder…** into `local/asset_review/feedback/` are matched by
recipe id against the draft portsets (`local/recreation/g*_*.json`, generated
proposals, any `--portset`):

| Verdict | Result |
|---|---|
| Implement / Confirm | copy in `local/recreation/accepted.json`, protected replacements disabled, verdict appended to its note |
| Needs fix / Request changes | disabled copy with instructions and directions in `local/recreation/fix_queue.json` |
| Keep Android | target listed as rejected; `derive` skips it from then on |
| two confirmed recipes for one target, confirm + keep Android, unknown recipe | reported as conflict or unmatched, never guessed |

```sh
python tools/recreation.py review              # writes accepted.json, fix_queue.json, review_state.json
python tools/recreation.py review --promote    # also appends accepted recipes to data/approved_ports.json
```

`--promote` checks the current catalog again and refuses the batch if a
protected output lacks separate review. For a deliberate replacement, review
the old and new recipe definitions, then copy the printed JSON array into a
local file. For each approved pair add `"decision": "replace"`, a nonempty
`reviewer` and a `reason`. Pass `--promote --overrides local/overrides.json`.
Both recipe IDs and hashes of their definitions must still match. Notes and
enabled flags are excluded from the hashes. Review referenced external files
separately. Check the diff before committing. Accepted compositions are frozen to palette-index
overrides (`"compose": {"indices": {...}}`), which render from the scratchpads
alone — no local layer labels or census needed — and were checked
pixel-identical to the role-based render.

**Status 2026-12-15:** the feedback folder is still empty, so the loop has
nothing to apply yet. A dry run with a throwaway verdict file sorted one
accept, one fix (with directions), one keep-Android and one unmatched verdict
correctly and was then cleared.

**Remaining coverage (atlas 2026-12-14).** No party character sheet lacks a
source. Without any recipe: 105 monsters, 4 tilesets, 444 textures; the 642 G4
drafts cover these and the weak-tier targets that have no approved recipe. Drafts and proposals waiting
for verdicts: 208 monsters, 83 tilesets, 30 pictures, 79 characters. G1
(palette remap) has only 2 open monster targets because approved recipes
already carry `palette_map`s; G2 targets the 22 low-tier tileset drafts.

## External character references

Run `python tools/recreation.py remaster --view` from FFOracle. The default
inputs are the sibling workspace's `other_projects/FFD-pixel-remaster/assets/imode_extract/sprites/characters`,
`Mobile/Scratchpads/*.sp` and `Android/proper_obb`. The two declaration files
are required. Embedded PNG declarations are cross-checked when present.
The command refreshes only `local/recreation/remaster/characters.json`.
Reopen it from Creator → Source references → External sheets. All reports,
reviews and links stay under ignored `local/recreation/remaster/`.

The declared queue starts at `fldchr190_0`. Use **All** for unlisted files,
**Unlocked donors** for unprotected Android targets with whole-sheet hits,
and **Missing slot** for possible native gaps. IDs inferred from filenames
are only hints. Exact comparison ignores RGB under fully transparent pixels.
Palette consistency requires identical dimensions and alpha and one output
colour per source index. Donors identify the scratchpad, chpk entry and palette.
Whole-sheet misses with matching width and bounded height also receive a
same-position check against Mobile field record 1. Only in-bounds, nonempty
rectangles count. Regions can overlap and have different donors or colour
mappings. They cannot establish a target binding or a working recipe.

**Prior conversions** shows existing decisions from the approved Ports
catalog, including field sheets stored as picture recipes, and saved review
feedback for draft recipes. An **approved match**
or **previously confirmed** row has the exact visible pixels of the recipe's
Mobile source, including its palette. **Conversion covered** means an approved
recipe already covers the Android target. The external sheet may use other
artwork. These statuses are calculated when opening the queue, and any
saved decision for that sheet takes precedence.

**Approved source** links an exact visible-pixel match to an enabled recipe
whose Mobile entry matches the filename but whose Android target differs.
The queue lists the actual donor slot, palette, destination and recipe ID.
This identifies previously used source artwork and does not approve any
additional Android conversion or Mobile field binding.

Use **Recovered targets** to review exact recovered Mobile donors once per
uncovered Android target. The target decision covers the listed copies.
When alternatives have distinct visible pixels, choose a preview from the
sheet selector. Target decisions are stored separately and tied to the
member evidence revisions. Accepting a target records review feedback only.

### Review the local fldchr154_1 draft

Search for `fldchr154_1` in **Declared**, select `Postgame/154_01.png`, and
choose **Review palette and pose order**. The window uses the existing
Mobile donor, accepted reference, and Android variant 1 images. The three
rows show proposed pose pairs from the approved variant 0 mapping. Select
a zoom to inspect them at integer scale. The swatches show the visible
Mobile source palette indices and their colors in the accepted reference.

Choose a decision for each of **Palette** and **Pose order** and save with
your name. The local review is tied to the draft hash and stored beside it
in `local/recreation/remaster/drafts/`. Variant 1 lacks a direct Android
field owner in the checked records. The review records your visual judgment.
FFSeraph validation requires a separate approval.

Use **Needs changes** for saved revision requests and their rationale.
**Needs review** highlights pending declared sheets, plausible missing
field bindings and nonidentical sheets with an Android target, excluding
protected conversions. **Pending** also includes unreviewed copies of
recovered Mobile sheets.

Enter reviewer and reason to accept a reference, request changes or reject.
Each evidence revision accepts one decision. Changed evidence requires new
review. Acceptance cannot produce a Ports recipe or change the approved catalog.
**Link to FFTrainman** requires an accepted, unlocked reference and a single
compatible missing field binding. Independently confirm the member or NPC
before linking. An explicit link writes a local path and checksums only.
Use FFTrainman 0.0.7 with `--field-references <absolute path to local/recreation/remaster/trainman>`.
Remove the link to withdraw it. Existing links are independent of later catalog
changes. FFSeraph continues to consume ordinary approved builds only.

For the 15 individual correction requests and 10 grouped donors, see
[Field correction drafts](field_corrections.md). The guide covers retail
preview commands, placement choices, validation limits and the distinction
between accepting a reference and enabling a conversion.

### Local assessment on 2026-12-18

Six scratchpads yielded 1,954 sheet/palette occurrences. The 1,785 external
files covered 637 distinct numeric targets. 1,678 matched visible pixels,
20 met the palette test and 87 differed in silhouette. All 92 declared files
had matching embedded provenance. Of these, 18 were protected, 64 had G4
and proposal drafts, four had proposal drafts alone and six had neither.
Draft presence does not establish that a draft can be replayed.

Tobikage had four silhouette-only hits and nine different regions in 13
visible record-1 regions. No missing field owner was found for that ID.
The declared sheets had nine palette-consistent whole-sheet candidates,
seven protected. The other two were `fldchr99_1` and `fldchr154_1`.
Of 19 declared sheets checked regionally, only `fldchr183_0` had palette
hits (3/25). Its Gladiator Hall member 19 binding is a hypothesis.
No generation scripts were available to verify the external author's process.

## Open questions
- Effect sequences cannot be judged from sampled stills; they need an
  in-motion comparison before generators touch them.
