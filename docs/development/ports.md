# Ports — Mobile assets in the Android game, FFSeraph and FFSmith

[Documentation home](../README.md) · [Section index](README.md)

*Added 2026-10-05 (FFOracle 0.14.0; battle effects 0.15.0, weapons 0.15.1, battle UI 0.15.2, party sprites 0.15.3). Code: `ffd/ports/`, CLI `tools/ports.py`, Workbench section **Ports** (Port Builder, Effect / Weapon / UI / Party Ports, Port Output). Formats of the Mobile side: `../formats/mobile_graphics.md`, `../formats/mobile_effects.md`.*

## Design (2026-10-05)

- **One pipeline, three outputs.** Mobile assets are converted once into Android-format files: the raw container the OBB holds, plus the PNG an extracted folder holds. Then:
  - the **Android game** gets a repacked `main.obb`;
  - **FFSeraph** gets a merged `proper_obb`-style folder (no FFSeraph code changes);
  - **FFSmith** bakes the merged set (`ffsmith_bake.bake(src_files=…)`).
- **Pick and choose.** A *port set* (JSON) lists items. Each item has a Mobile source, conversion options ("how") and a target: **replace** an Android id or **add** a new one.
- **Android stays the authority.** Ports never change Android contracts or FFOracle's Android models. They produce mod data from the user's own files. Nothing is committed: port sets are user files, outputs are written where the user points.
- **Pixel art** is only scaled by whole numbers with nearest neighbour. Anything that does not fit is placed, cropped or padded.

## The port set (`ffd/ports/model.py`, format `fforacle-ports` v1)

```json
{"format": "fforacle-ports", "version": 1, "name": "Mobile monsters", "notes": "",
 "sources": {"Chapter 3": "/path/to/assets/Chapter3.sp"},
 "items": [
  {"id": "a1b2c3d4", "enabled": true, "kind": "monster",
   "source": {"slot": "Chapter 3", "pack": "ene.dat", "entry": 12, "palette": 0},
   "target": {"id": 12, "variant": 0, "mode": "replace"},
   "options": {"scale": 2, "filter": 1}, "note": ""}]}
```

| kind | Mobile source | Android target | Converter |
|---|---|---|---|
| `monster` | `ene.dat` entry = model id, palette | `mon{id}_{variant}` (ICP) | picture placement |
| `battle_bg` | `bganm.dat` id over `bg.dat`, palette, `frame` | `btlbg{id}_{variant}` (INP 650 × 398) | the jar's composition (240 × 184), then placement |
| `picture` | any pack entry (`ene`, `bg`, `feimg`, `img_etc`, `chpk`, `bip.dat#0..2`) | any image name `target.stem` | picture placement |
| `character` | `chpk.dat` entry, palette | `fldchr{id}_{variant}` | `ffd.sprites.mobile_to_android` mapping spec (`spec`: `auto` picks the template the Sprite Converter would) |
| `tileset` | cpk id (boot_data), palette | `mc{id}_{variant}` | the saved tileset build when one exists (`custom_palettes.json`), else a plain 2×; empty 32-px cells filled from the Android original |

**Sources** are slot labels:

- the Workbench slots (`Prologue`, `Chapter 3` …);
- other scratchpads in `Mobile/Scratchpads` (`ChapterGladiatorHall` …);
- `Android leftovers` — the Mobile-format `bg` / `bganm` / `bip` / `feimg` packs inside the Android OBB, including the battle backgrounds no dumped chapter has.

`sources` in the file records where each `.sp` was, so the CLI can rebuild without the Workbench.

**Add mode.**

- The id is the smallest one the family does not use (or `target.start` and up). Monster models stay below 512, the party-sheet namespace.
- `monster` items rewire the listed monster records (`target.rewire`, Android monster ids). This patches body[56..58] of boot_data §9 in place.
- Other kinds add the file only. The game will not show it until something references it; the Port Builder says so.

## Battle effects (kind `effect`, `ffd/ports/effects.py`)

Design decision (2026-10-05): the Mobile animations replace the Android *drawing*; Android keeps deciding when an effect plays, on whom, its sound and its damage timing.

```json
{"kind": "effect", "source": {"slot": "Chapter 3", "bank": 4, "entry": 18, "variant": -1},
 "target": {"bank": 4, "entry": 18, "mode": "replace"},
 "options": {"keep": ["events", "actors", "weapons"], "keep_variants": "auto", "smooth": false}}
```

**What a conversion does:**

1. **Trace.** The jar-exact model (`../formats/mobile_effects.md`) plays the Mobile effect with a party member (Mobile front row, x 200) acting on a monster (x 70). It records every layer per Mobile frame: picture, animation frame, flips, rectangle, colour, alpha, priority, position. Curves, wobbles, orbits, tweens, loops and the animation clocks are resolved here.
2. **Layers.** Each drawn Mobile layer becomes an Android drawable layer, ordered by Mobile priority:

   | Mobile layer | Android layer |
   |---|---|
   | animation | kind 3 over a new `btlanm_sp` record in bank 4 |
   | image | kind 1 |
   | fill | kind 5 rectangle |

   Channels:
   - **0, content:** a key whenever the shown frame, picture or visibility changes. Animations use fixed frames, so the Mobile clock is exact.
   - **1, anchor:** a key per Mobile motion key. Screen, or the base / target object with the Mobile alignment (Mobile mode 0 / 1 / 2 → Android 1 / 0 / 2). Positions held at key time map to the objects' at-start positions (sources 3 / 4); followers map to their current positions (1 / 2). The anchor is linear while the layer moves to the next key.
   - **2, offset:** from the anchor, per Mobile frame, 2×.
   - **4, colour / alpha.**

   Every Mobile frame lasts two Android ticks. *smooth* interpolates offsets between them.
3. **Animations.**
   - Sprite rectangles, offsets and durations are doubled.
   - Part attributes become `DrawImageEx` orientations: Mobile attribute 0–7 → 0, 1, 2, 3, 4, 7, 5, 6.
   - Fill parts become white sprites tinted by their colour.
   - The jar's layer flips are baked into the parts, one block of animations per flip used (the jar's flips are not rigid).
   - Identical records are shared between effects.
4. **Pictures** become new textures `efcimg2_{1000+}_0`: 2× nearest neighbour on a power-of-two canvas, ICP, GL_NEAREST.
   - Empty Mobile entries resolve the way the jar resolves them.
   - Retail textures, animations and the records other effects use are never overwritten.
5. **What the Android record keeps** (`keep`):
   - its event layers (sound, hits, flashes);
   - the first layer bound to the base / target object (character movement and poses);
   - its weapon layers — unless the weapon port is in the set: then the Mobile weapon layers are converted instead (next section);
   - its variant colours — `keep_variants: auto` keeps them unless a Mobile palette is baked in.

   The duration is the longer of the two.

**Not converted (listed in each item's notes):** Mobile weapon layers when the weapon port is not in the set (the equipped weapon is drawn by the kept Android layer), after-images of the acting characters, and Mobile background flashes and sounds (the Android event layers do theirs).

**Pairing.** Most Android records are the same id as their Mobile source. For the Android records split off a Mobile record + palette, `effect_pairs` pairs them through the spells both games share (`mobile_source_for`; 22 records in Gladiator Hall). *Add this bank* / *Add all shared ids* and `tools/ports.py template --kind effect` use it.

**Effect Ports view** (Workbench → Ports):
- **Browser:** the Mobile records per source, with the Android id they replace.
- **Playback:** 15 fps with a frame scrubber. Three rows: Mobile (2×), the converted record, the Android original (both through FFOracle's Android effect model). Outlines mark where the base and target stand.
- **Options:** target, palette, what to keep, smoothing.
- **Bulk add:** one effect, a bank, or every shared id.

Port Output writes effects with everything else: the two archives as whole files, plus the new textures (raw `.dat` + PNG for FFSeraph). FFSmith's baker does not bake effects yet.

**Verification** (`tests/test_battle_effects.py`, `/tmp`-free tooling in the module):
- `compare` renders the converted record with FFOracle's Android effect model and the Mobile model at 2× inside the Mobile battle area.
- Effects whose layers are all converted match: 2026-10-06, 1 501 of the 1 531 effects of the five chapters within 3 % differing pixels, most exactly.
- The other 30 are weapon / after-image layers (29) and the one Prologue frame the jar cannot draw.
- The comparison moves the base and target objects with the traced Mobile actors, so layers that follow a moving actor are judged at the same spot (in the game they follow the actor the kept Android layer moves).
- Five Chapter 4 effects (bank 1) read animation data past its end. The handset throws on them too; they are reported as unavailable — port them from another chapter.
- The Android effect model itself is MEDIUM (decompile; the title logo and retail renders reproduce). The converted records have not run in the game yet (M10).

## Weapon art (kind `weapons`, `ffd/ports/weapons.py`)

Design decision (2026-10-06): one global port replaces every weapon at once — the pictures, the swing animations and (option `swings`) the effects that swing them.

```json
{"kind": "weapons", "source": {"slot": "Gladiator Hall"}, "target": {"mode": "replace"}, "options": {"swings": true}}
```

**How a swing is drawn** (both platforms, `../formats/mobile_effects.md` §6): an effect layer names a swing animation (`btlanm` / `btlanm_sp` bank 2, nine records) and borrows the equipped item's picture when boot_data §13 lists the picture for that animation. Android reads `efcimg0_{item+0x4e}_{item+0x50}` (`ReadWeaponImage`). Nothing else reads `efcimg0_*` or bank 2, so replacing them all at once is safe.

**What the port writes:**

1. **Pictures.** Every `efcimg0_{e}_{v}` of the Android base becomes Mobile `bip.dat` group 0 picture *e*, palette *v*: 2× nearest neighbour on a power-of-two canvas, ICP, GL_NEAREST (193 files).
   - Android drew eleven pictures of its own for fourteen items (`v` past the Mobile palettes: Excalibur `2_12`, Ragnarok `2_13`, Ultima Weapon `2_14`, …). They get the picture the **same item** shows on Mobile, read from both item tables (Mobile `field_275[11]` / `[12]`, Android +0x4e / +0x50). A picture no item explains takes the Mobile palette nearest in colour.
2. **Swing animations.** The nine bank-2 records become the Mobile ones at 2×. Each record holds:
   - first, one static pose per Android animation (the Mobile animation + flip whose first frame matches best), so an Android effect that is not converted still finds its animation ids;
   - then the Mobile animations once per layer flip (8 blocks), the flip baked into the parts — the jar's flips are not rigid (`flip_part`).
   The binding stays a placeholder: `ReadWeaponImage` binds the item's picture.
3. **Swing effects** (`swings: true`). Every Android effect with a weapon layer (36 in retail: bank 1 weapon skills, bank 2 swings, bank 4 #128) is converted from its Mobile counterpart, keeping the Android event and actor layers. The Mobile weapon layers become Android weapon layers (kind 3, source 2) over the new animations, with fixed frames like every other converted animation. Targets an effect item already writes are left to that item.

With the weapon port in the set, effect items convert their Mobile weapon layers too (the `weapons` keep option then has nothing to keep).

**Source:** Gladiator Hall by default. Its item table is the one the Android items follow (in the story chapters some items show other pictures, e.g. God Hand). Chapters 4, 5 and Gladiator Hall carry identical weapon pictures; so does the `bip.dat` the Android OBB still ships.

**Not converted:** effects whose Mobile counterpart is missing or unplayable in the source (1:72 in Gladiator Hall). They stay Android and swing the Mobile pictures in the compat poses.

**Weapon Ports view** (Workbench → Ports): the source and options, Add / Update / Remove; *Pictures* — every ported picture under its Android original (a gold line marks Android-only items); *Swing* — any swing effect, frame by frame (Mobile / converted / Android), the character holding a chosen item. The Effect Ports previews use the weapon port when it is in the set.

**Verification** (`tests/test_weapon_port.py`): the 36 swing effects of Gladiator Hall, each with an ordinary item and, where one exists, an Android-only one (54 runs), drawn by FFOracle's Android effect model with the item's Android picture equal the Mobile model holding the same item: **0 differing pixels in every frame** (2026-10-06). In-game runs are pending (M10).

## Battle UI (kind `battle_ui`, `ffd/ports/battle_ui.py`)

Design decision (2026-10-06): damage / heal numbers, cursors and the target hand, status icons, windows and gauges, as one item.

```json
{"kind": "battle_ui", "source": {"slot": "Gladiator Hall"}, "target": {"mode": "replace"},
 "options": {"groups": ["numbers", "cursors", "status", "windows"]}}
```

**Sources.** The Mobile UI lives in the jar (`icon_all.bmp`, `btl_system.bmp`; `../formats/mobile_graphics.md` §7). The workbench reads them from the jar it opened, else `$FFL_MOBILE_JAR` or `Mobile/Final_Fantasy_Legends.jar` (`tools/ports.py --jar`). Only those two files are read. The slot gives the status-overlay animations (`btlanm.dat` bank 6 entry 0).

**What it writes:** `sysimg0_0`, `sysimg1_0` (in their own containers, header filter and logical size kept; ICP falls back to INP past 256 colours) and `sysanm.dat`. Android's layout and code stay; the Mobile art is painted into the rectangles Android reads.

| Group | Android | Mobile | Scale |
|---|---|---|---|
| numbers | the four digit rows of `sysimg1` (`PlayDamageEfc` rectangles) | `btl_system` digits | 2× |
| cursors | the hand, record-0 sprite 0 (menus and the battle target cursor) | `icon_all` hand 16 × 16 | 2×; the sprite grows from 30 × 30 to 32 × 32 over free sheet space |
| | the act cursor, record-1 sprites 4–6 | `btl_system` y 56 | 1× (Android kept Mobile's size) |
| status | status icons, record-0 sprites 112–130; ailment icons 52–57 | `icon_all` rows 3–4, row 0 | 2× (Android spaces them 14 = 2 × 7) |
| | the eleven status overlays, record 3 | `btlanm.dat` bank 6 entry 0 over `btl_system` | **rebuilt**: Mobile sprites at 2× packed where Android's were, parts and offsets 2×, durations 2× (30 Hz), loops kept |
| windows | the window frame, record-0 sprites 20–27 (`DrawWindow`) | `method_989`: the corner ring quadrants, three border lines | 2×; the corners in place, the edges on strips of their own (free 8 × 8 blocks at (160..184, 64)): the Mobile corners do not tile the way Android's edges overlap them |
| | the gauge frame, record-0 sprite 136 | `btl_system` (0, 64) | 1× |

**Not ported:** window bodies and the gauge fill (colours in code), the MISS / STUN popups (one picture per language; Mobile has only Japanese).

**UI Ports view** (Workbench → Ports): the source chapter, whether the jar was found, the groups; *Sheets* (original | ported), *Status overlays* (Mobile above converted, frame by frame, 15 fps), *Windows* (Android original, ported frame with Android's body, Mobile).

**Verification** (`tests/test_battle_ui.py`): the eleven rebuilt status overlays drawn by FFOracle's Android animation model equal the jar's drawing at 2× in every frame (24 ticks each, 0 differing pixels, 2026-10-06); the digit cells equal the Mobile digits at 2×; `sysanm.dat` round-trips byte for byte and only the edited sprites / record 3 change. In-game runs are pending (M10).

## Party battle sprites (kind `character`, `ffd/sprites/battle_spec.py`)

Design decision (2026-10-06): derive the battle spec from Mobile's own battle poses.

**What draws a party member in battle.** Both platforms play one record of animation bank 0 over the member's sheet (`../formats/animations.md`):

- the job table (boot §6 b1/b2, b3/b4) gives every job **record 1**; the second pair applies to members whose chara_set byte 173 (`MEMBER_STATUS` +0x31) is 1 — Sarah, Alba, Diana;
- **Mobile** keeps two sheets per job (`chpk` 30 and 31 for the Warrior… the women's sheet second), 112 × 48, 16 × 24 cells, one palette per member (chara_set byte 190);
- **Android** keeps one sheet id per job (`fldchr30`–`49`) and draws each member into **their own file** `fldchr{job}_{palette}` (512 × 512; `_3` is Sarah's body, not a recolour).

So a job port pairs `fldchr{job}_{p}` with the Mobile sheet of the member with palette *p* (`job_ports`): `fldchr30_3` ← `chpk 31` palette 3, `fldchr39_5` ← `chpk 5` palette 5. Light-only and Dark-only jobs have files for their side only.

**The spec.** `derive(mobile record, Android record)` pairs Android animation *a* key *k* part *p* with Mobile animation *a* frame *k* part *p*, draws both parts as coordinate maps (Mobile at 2×, Android with the part's orientation) and reads which Mobile region each Android rectangle must hold, where, and turned how. `spec_from` writes it as a `mobile_to_android` spec keyed by the record's sprite index (`btl_entry` 0 = bank, `btl_sub` = record):

- `character_battle.json` — Mobile record 1 → Android record 1, the 14 Mobile cells into 14 rectangles (each 32 × 48 pose centred at the bottom of its 48 × 48 cell);
- `character_battle_menu.json` — the `_1` **menu** sheets (256 × 64; party edit, status, memory list draw record 9 over them): Mobile record 1 → Android record 9. Its KO cell holds the turned Mobile pose (Android draws KO members standing there).

The character kind writes the companion `fldchr{job}_{p}_1` too when the spec names it (`companions`) and the item's `menu_sheet` option is on (default).

**Where Android changed a pose** one rectangle cannot serve both platforms. The region the most slots need wins, ties go to the lowest animation, and the others stay in the spec as `alternatives` (swap them in the Sprite Converter if you prefer):

| Rectangle | Wins | Loses (differs from Mobile) |
|---|---|---|
| (51, 51) | animation 2 → Mobile (48, 0) | the first walk frame (13.0) on sheets where the two Mobile cells differ (16 of Gladiator Hall's 31; the difference is a few pixels) |
| (101, 51) | the walk frames 13.1 / 13.3 | the KO pose (9.0): Mobile turns the same cell elsewhere, so the KO pose sits 2 px right and 4 px up |
| menu (200, 0) | victory (8.0, 14.0) | animation 5 (Mobile (64, 0)) |

**Party Ports view** (Workbench → Ports): the chapter; the job sheets (job → member, Android file ← Mobile sheet and palette, ✓ when in the set); Add selected / Add every job / Remove; *Poses* — every animation key: Mobile (jar drawing 2×), converted and Android original (FFOracle's Android animation model), keys that differ from Mobile outlined; *Sheets* — converted and original battle and menu sheets; *Spec* — the derivation, and *Write specs* to regenerate both JSON files from the loaded data.

**Verification** (`tests/test_party_spec.py`): the coordinate maps agree with the Android renderer for all eight orientations; the committed specs are what `default_specs` derives; every Mobile job sheet of Gladiator Hall (31 sheets × 22 keys) converted and drawn by the Android record poses exactly like Mobile except 9.0 and, on 16 sheets, 13.0; all six dumped chapters give the same (110 sheets, 2 420 keys; 2026-10-06). In-game runs are pending (M10).

**Not changed:** the Android records themselves, and the Freelancer sheets (the members' field sheets, `character_main.json`, records 0 and 2–6). `tools/ports.py party --freelancer` reports which keys those specs pose unlike Mobile, per record; they are reviewed manual annotations and stay as they are.

## Options ("how", `ffd/ports/convert.py`)

| Option | Values | Meaning |
|---|---|---|
| `scale` | 1–6 | whole-number nearest neighbour |
| `crop` | `none`, `content` | keep the Mobile picture as stored (its own origin), or trim transparent margins first |
| `canvas` | `own`, `pow2`, `android`, `custom` | scaled size; next power of two (ICP textures always are); the replaced Android file's size; `canvas_size` |
| `h_align` / `v_align` / `offset` | left/center/right, top/center/bottom, [x, y] | position on the canvas; overflow is clipped |
| `fill` | `none`, `color`, `edge`, `wrap`, `mirror` | the uncovered canvas: transparent, `fill_color`, repeated border pixels, tiled copies, alternating mirrored copies (whole pixels only) |
| `frame` | n | battle backgrounds: animation frame (all shipped ones have one) |
| `container` | `auto`, `ICP`, `INP`, `PNG` | `auto` keeps the replaced file's container (family default otherwise). ICP needs ≤ 256 colours; more falls back to INP with a note |
| `filter` | `auto`, 0, 1 | ICP / INP byte 3 (1 = GL_NEAREST). Converted pixel art defaults to 1 |
| `logical` | `content`, `canvas`, `original`, [w, h] | the ICP's drawn size (header bytes 4–7). `content` = origin to the right / bottom edge of the opaque pixels |
| `spec` | `auto`, a mapping JSON | characters |
| `menu_sheet` | bool (default on) | characters: also write the spec's companion files (the job sheets' `_1` menu sheet) |
| `use_build`, `fill_from_android` | bool | tilesets |

**Defaults per kind:**

- **monster:** scale 2, pow2 canvas, top-left, ICP, filter 1, logical = content. This reproduces the Android logical box exactly for chapter 3 model 0.
- **battle_bg:** scale 3, a 650 × 398 canvas, centred, y −48, `wrap` fill, INP, filter 1.
- **picture:** scale 2, own size, container `auto`.

## Outputs (`ffd/ports/build.py`)

`plan()` converts the enabled items in order; a later item for the same target wins and is reported. One failing item does not sink the batch unless `strict`. The result is a raw overlay (OBB entry names) and a proper overlay (extracted names).

| Target | Writer | Notes |
|---|---|---|
| Android | `write_obb(plan, base_obb, out)` | the user's `main.obb` raw entries + the overlay, packed by `dict_to_obb` (one chunk per file; `repack_obb` preserves the original layout instead), then **read back** and every ported entry compared. Refuses to overwrite the base |
| FFSeraph | `write_ffseraph(plan, out_dir, base_dir)` | copies the extracted folder (or writes only the changes), then each ported image as **both** `stem.dat` (raw container: logical size and filter bit kept; FFSeraph looks for `.dat` before `.png`) and `stem.png` (for other folder readers) |
| FFSmith | `bake_ffsmith(plan, base_proper, out_dir)` | `bake()` over the base proper files with the overlay on top. FFSmith currently bakes `mon*`, `fldchr*`, `mc*`, `TitleLogo` and `btlbg0_0` only |

Without an extracted folder, `AndroidBase` gives a lazily decoded proper view of the raw OBB entries (`ProperView`), so the whole OBB is never ICP-decoded up front.

## Workbench (section "Ports")

- **Port Builder.**
  - *Left:* asset browser per kind and source. The Android column names the target and marks it `new` when the base lacks it.
  - Use Ctrl-click or Shift-click to select multiple rows, or **Select all assets** (Ctrl+A) for the default palette of each asset in the current filters. Select palette rows individually to include alternate palettes.
  - **Add approved conversions** adds the current approved tileset palettes and recipes from the recipe registry, independent of the asset filters. It uses the named presets with Android backfill off. It reports unavailable inputs and adds map-scoped recipes and target conflicts disabled.
  - *Centre:* previews — Mobile source, converted (exactly what the port writes, with container, filter and logical size), and the Android original with its header metadata.
  - *Right:* the options above, Defaults, Add to set, Update item. With multiple assets selected, **Add selected** uses each asset's default target and options. It skips sources already added for the same target and adds target conflicts disabled. A note appears for rectangle-read families (`feimg`, `sysimg`, `efcimg`).
  - *Bottom:* the port set (edit, on / off, duplicate, reorder, remove), with Open / Save / Save as.
  - The base is `Android/raw_obb` (or `$FFD_RAW_OBB`), a loaded `.obb`, or one chosen with "Base main.obb…".
- **Port Output.** "Check" converts everything and writes nothing. Then tick Android / FFSeraph / FFSmith with their paths and Build (threaded, with a log).
- The Sprite Converter (character specs, tileset builds) and Android Export moved into this section.

## CLI

```
python tools/ports.py list     --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --kind battle_bg
python tools/ports.py template --sp-dir ../Mobile/Scratchpads --kind monster --slot "Chapter 3" -o monsters.json
python tools/ports.py template --sp-dir ../Mobile/Scratchpads --kind weapons -o weapons.json   # one item
python tools/ports.py template --sp-dir ../Mobile/Scratchpads --jar ../Mobile/Final_Fantasy_Legends.jar --kind battle_ui -o ui.json
python tools/ports.py template --sp-dir ../Mobile/Scratchpads --raw-dir ../Android/raw_obb --kind character --jobs -o party.json
python tools/ports.py party    --sp-dir ../Mobile/Scratchpads --raw-dir ../Android/raw_obb --check --strips strips/ [--write-specs]
python tools/ports.py preview  monsters.json --sp-dir … --obb … --out previews/
python tools/ports.py build    monsters.json --sp-dir … --obb ../Android/main.obb \
       --android out/main.obb --ffseraph out/ffseraph --ffseraph-base ../Android/proper_obb --ffsmith out/bundle
```

## Verification

- **Encoder.** The ICP encoder writes the channel-marker pixel every retail ICP has (contradictions #60). `tests/test_ports.py` decodes every encoded ICP two ways and checks them against each other: the Colmines-style decoder, and an independent engine / FFSeraph-style decoder (`android.decode_icp_engine`).
- **Writers.** The OBB writer re-reads its output. The FFSeraph writer checks file sizes.
- **Mobile side.** Jar-exact (`../formats/mobile_graphics.md`).
- **Not verified:** how each converted asset looks *in the running Android game*. Placement defaults are eyeball choices; the previews are there to judge them. Whether the Android engine honours the ICP / INP filter bit for monster and background textures is open (MEDIUM). It is known for map chips (`LoadMapChipImage`).

## Not in this batch (roadmap)

- **Rectangle-read sheets** (`feimg` 3–4, `sysimg`, `efcimg`): whole-image replacement only, except the battle-UI regions above and the weapon pictures. Menu icons and the other `sysimg` regions are not mapped yet.
- **Freelancer battle poses:** the field sheets' battle cells follow `character_main.json` (reviewed manual annotations). `party --freelancer` lists where they pose unlike Mobile; deriving them per record is open (M11; the eight members all play record 0).
- **Maps + events, text + game data, MFi audio:** chosen as later batches.
