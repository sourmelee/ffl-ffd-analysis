# Format: Mobile pictures, animations and battle backgrounds

[Documentation home](../README.md) · [Section index](README.md)

*Added 2026-10-05 (FFOracle 0.14.0); §9 the field screen 2026-10-26. Code: `ffd/mobile/images.py`, `ffd/mobile/anim.py`, `ffd/mobile/field_chara.py` (§8), `ffd/mobile/draw_queue.py`, `field_screen.py`, `display.py`, `field_layers.py`, `field_charas.py`, `world_map.py`, `palette_fx.py`, `field_frame.py` (§9). Verified with the JVM oracle (`../development/jvm_oracle.md`, families `images`, `bganm` and `fieldchr`; `tools/mobile_screen_oracle.py` for §9). Porting these assets to Android: `../development/ports.md`.*

Mobile is the authority for nothing here except Mobile itself (preservation). Where Android has a counterpart, the pairing is stated with its evidence.

Audit update 2026-11-21: retained-asset counts, native cross-side job palettes and
bounded reverse-upscale tests are recorded in
[`../reverse_engineering/mobile_leftovers_2026-11-21.md`](../reverse_engineering/mobile_leftovers_2026-11-21.md).

## 1. Picture packs — HIGH (jar-exact)

Every Mobile picture pack has the same shape: `chpk`, `ene`, `bg`, `feimg`, `img_etc`, the three groups of `bip`, and the `cpk` tilesets reached through boot_data.

- **The pack** is a BE u32 offset table: `n` offsets = `n − 1` entries plus the end offset.
- **An entry** is itself an offset table. Sub 0 is the picture; subs 1.. are alternative palettes, `nc × 3` RGB bytes each.
- **An empty entry** (zero length) is an asset the chapter does not ship. Packs are chapter-scoped.

The loader is `class_2.method_45` .. `method_47` (jar `r.a([BIIII)Z` / `r.b([BIIII)Z` / `r.a([BIII)Z`). It accepts four entry kinds:

| Entry starts with | Meaning |
|---|---|
| `ic` | the Mobile tile image (`../formats/sprites.md`), converted to a BMP by `method_52` |
| `GIF` | Chapter1 / Online monsters. The global colour table is the palette; a variant replaces its first `nc` colours (`method_45`, `field_26[slot+640]`) |
| `BM` | a BMP |
| `PK` | a zip whose member `"0"` holds the entry. No shipped pack uses it |

Index 0 is always transparent (`setTransparentIndex(0)`). An **empty** entry is not skipped by the loader: `method_45` checks the sub-table at the entry's offset, which is the next entry's, so the next non-empty entry's picture loads (`ffd.mobile.effects.jar_entry`; jar-exact in family `effects`). The toolkit's old GIF path (`extract_hidden_gifs`) ignored the palette variants; `entry_image` applies them.

`bip.dat` is three such packs back to back: four BE u32 offsets (group 0, 1, 2, end). It is read by `method_558(bip, group, entry, palette, slot)`.

**Verification:** the jar loaded every entry with every palette of every pack in the five bootable chapters, and the stub Graphics drew it. It equals `entry_image` pixel for pixel: **4 756 pictures, 0 mismatches** (`tools/mobile_oracle.py images`).

## 2. The animation format (`class_18`, type 1) — HIGH

One format drives the battle backgrounds (`bganm.dat`) and the battle character animations (`btlanm.dat`). It was read from `class_18.method_832` (parse), `method_840` (clock), `method_841` (draw) and `method_842` (3-D corners).

All offsets are BE s16, relative to the blob:

```
+0 images  -> [u8 n_images, u8 has_ids, has_ids ? n_images x s16 image id]
+2 sprites -> [u8 n_sprites, n_sprites x (sx, sy, w, h[, slot]) u8]   slot only when n_images > 1
+4 anims   -> [u8 n_anims, n_anims x s16 offset (relative to +4's target)]
anim  = [u8 n_frames, u8 loop_from, u8 loop_to, n_frames x s16 offset (relative to the anim)]
frame = [u8 duration, u8 n_parts, parts]
part  = u8 flags; flags & 3 = kind
  kind 0 sprite: u8 sprite, x, y, [u8 attr if 0x20], [u8 alpha if 0x10]
         x: 0x08 -> s8 << 3, 0x80 -> s8, else s16;  y: 0x04 -> s8 << 3, 0x40 -> s8, else s16
  kind 1 fill:   s16 x, s16 y, u8 w, u8 h, u8 r, g, b
```

- **`attr` bits:** 1 mirrors x, 2 mirrors y, 4 transposes. The corner mapping of `method_842` gives the eight transforms:
  - 0 identity;
  - 1 mirror x;
  - 2 mirror y;
  - 3 rotate 180°;
  - 4 rotate 90° counter-clockwise;
  - 5 rotate 90° clockwise;
  - 6 transpose;
  - 7 anti-transpose.

  The 2-D path passes `field_820[attr]` = {0, 1, 2, 3, 4, 6, 7, 5} to DoJa `setFlipMode`. The oracle's stub Graphics implements DoJa modes 4–7 to match.
- **Clock (`method_840`):** each tick first consumes any elapsed frame durations from the counter, then adds the speed (16 by default). A fresh frame with duration 1 and speed 16 stays on frame 0 after the first tick and advances on the second. A valid loop wraps after consuming the frame at `loop_to`. A sequence without a loop holds its final frame. The bytecode compares the frame index with `loop_to` itself. The decompiler incorrectly assigns the difference between the two loop endpoints to the value used for that comparison.
- **Coverage:** every `btlanm.dat` blob of the dumped chapters parses (129–132 animations per chapter). They use all eight transforms, alpha and fills.

### Image ids in battle animations — MEDIUM (jar decompile read, not executed)

`class_16.method_637` / `method_747` decode a battle animation's image id as follows:

- `(id >> 12) & 15` selects the source. 0–2 are the `bip.dat` groups (`method_558`); 3 is `img_etc.dat`.
- `id & 0xfff` is the entry. Bit 0x800 means "no picture".
- Monster-effect animations (type 5) instead name `ene.dat` models (`method_655`).

### `btlefc.dat` — HIGH (jar-exact)

`btlefc.dat` is a pack of 8 banks of **effect records** (`class_12`), not animations; the effects drive `btlanm.dat` animations, pictures and fills. Decoded and verified frame by frame in `mobile_effects.md`. (Earlier versions of this page said some sub-blobs were `class_18` animations — contradictions #62.)

## 3. Battle backgrounds — HIGH (jar-exact)

`class_16.method_608(bg, palette)` builds the background:

1. It parses `bganm.dat` entry `bg` as a `class_18` animation. Every shipped one has one image, one animation and one frame of 140–180 sprite parts.
2. Each image slot loads its `bg.dat` entry with the same `palette`.
3. `method_609` fills black, clips to **240 × 184**, and draws the frame at (0, 0).

`ffd.mobile.images.battle_background` reproduces this.

**Verification:** **83 backgrounds, every palette of all five bootable chapters**, equal the jar pixel for pixel (`tools/mobile_oracle.py bganm`). The same family also checks the animation parser and renderer.

**Android pairing** (HIGH by content, palette count and id):

- Background `bg` with palette `v` is Android `btlbg{bg}_{v}`. Android has the same ids (0–19) and the same palette counts; the art is an HD repaint of the same scene.
- Android's INP PNGs are 650 × 398 (`btlbg19` is 656 × 400). The Mobile frame is 240 × 184, so it has to be placed rather than resized (2× = 480 × 368, 3× = 720 × 552).

## 4. Monsters — HIGH

- **Model ids** (`class_16.method_655(slot, model, palette)`): `ene.dat` entry = battle model id, palette = model variant. Models ≥ 512 are `chpk.dat` sheets (entry `model − 512`, falling back to entry 2; `method_646`). Android's `SetBtlEnemyModel` has the same split (`formats/battles.md`).
- **Android pairing:** Mobile `ene` entry *e* with palette *v* is Android `mon{e}_{v}`.
  - The 200 base-palette monster pictures of chapters 3 / 4 / 5 / Gladiator Hall were compared with their Android namesakes. At 2× the alpha masks overlap 0.90 (median); 176 of 200 overlap ≥ 0.85, and 12 overlap < 0.7 (wide or multi-part monsters drawn differently). They are the same monsters in the same poses, repainted in HD on Android.
  - The Android ICP's logical size is about twice the Mobile content box. Chapter 3 model 0, at 2× from its own origin, gives exactly the Android `mon0_0` logical 68 × 76.
- **Chapter1 / Online** store their monsters as GIFs with palette variants (52 entries).

## 5. Other pictures — HIGH (decode), MEDIUM (Android pairing)

| Mobile | Contents | Android counterpart |
|---|---|---|
| `feimg.dat` 0–4 | 0 dot, 1–2 small field sprites, 3 sky gradient (3 palettes), 4 clouds (3 palettes). 3 and 4 are world-map textures (`class_10` loads entry `field_437[8]` as a 3-D texture) | `feimg{e}_{v}`: 1 and 2 are exactly 2×; 3 (320 × 120) and 4 (142 × 96) were redrawn at other sizes; 5–6 are Android-only |
| `img_etc.dat` | title logo (entry 1, 216 × 168), chapter title strips, "To be continued…" | entry 1 ↔ `TitleLogo.png` (398 × 274, plain PNG); the strips have no Android file |
| `bip.dat` | group 0 weapon pictures, groups 1–2 effect sprites | `efcimg0_*` (weapons, `mobile_effects.md` §6) / `efcimg1–2_*` |
| jar `icon_all.bmp`, `btl_system.bmp` | the UI: icons, cursors, digits, status overlays, window corners (§7) | redrawn into `sysimg0_0` / `sysimg1_0`, read by rectangle |
| `chpk.dat` / `cpk*.dat` | characters / tilesets | `fldchr` / `mc`, through the mapping specs and tileset builds (`formats/sprites.md`, `formats/tilesets.md`) |
| `chpk.dat` job sheets (112 × 48, `btlanm.dat` bank 0 record 1) | two sheets per job (boot §6 b1 / b3; the women use the second), palette = member | one `fldchr{job}_{member}` file per member, 512 × 512 (`formats/animations.md`; ported through the derived `character_battle.json`) |

## 6. The Android OBB's Mobile leftovers — HIGH

The Android OBB retains four Mobile-format packs: `bg.dat`, `bganm.dat`, `bip.dat`
and `feimg.dat`. The local corpus contains 509 picture/palette variants and 45
assembled background variants. The old assertion that Android "never reads"
these packs was too strong: its initialization registers `bganm.dat` through
`BufferControl::Set` (native decompile line 149552). This does not prove every
image is drawn or that all packs represent the final Mobile revision.

- **All 20 battle backgrounds** are there, with every palette. Each dumped chapter carries only 7–11.
- Ids 1, 17 and 19 exist nowhere else among the dumped scratchpads.
- Where a chapter has the same entry, `bganm` is byte-identical. Some `bg.dat` entries differ (later revisions).

FFOracle offers them as the source "Android leftovers" (`ffd.ports.sources`).

## 7. Battle UI: the jar's bitmaps and Android's UI sheets — HIGH (data), MEDIUM (Android draw code)

*Added 2026-10-06 (FFOracle 0.15.2). Code: `ffd/ports/battle_ui.py`; porting: `../development/ports.md` §"Battle UI".*

**Mobile.** The UI is not in the scratchpads but in the jar: `class_20` loads `icon_all.bmp` (208 × 56) into `field_1033[0]` and `btl_system.bmp` (80 × 72) into `[1]`, paletted, index 0 transparent.

| Bitmap | Contents |
|---|---|
| `icon_all.bmp` | row 0: ailment icons (poison, blind, silence, mini, toad, stone, …), arrow cursors; rows 1–2 item icons; row 3–4 status (buff) icons 7 × 7, HP / MP; (0, 40) the window corner ring (`method_989` draws its 4 × 4 quadrants); (8, 40) the hand, 16 × 16 |
| `btl_system.bmp` | rows 16–47: digits 8 × 8 in white, green, magenta, cyan (`class_16` c:8818 picks `digit << 3` and the row); the status-overlay sprites (`btlanm.dat` bank 6 entry 0 is drawn over it, c:6136); y 56: the act cursor (3 frames); y 64: the gauge frame 48 × 7; ミス!! and スタン |

**Windows** are drawn by code (`class_20.method_989`): eight vertical bands from (56, 56, 160) to (16, 16, 88), three border lines (180, 248 and 120 grey, outermost first; the bottom / right sides end on the dark one), then the four corner quadrants.

**Android** redrew both into `sysimg0_0` (INP) and `sysimg1_0` (ICP), texture slots 1 and 2 (`GameClass` init, c:132425), read by rectangle:

- `sysanm.dat` = i32 count, offsets, four `MtxAnmData` records (bindings `(0, n)` → texture `n + 1`):
  - **record 0**, a sprite atlas of 183 rectangles. `DrawIcon` / `DrawUVData` draw one at natural size (status icons 112–130 and 180, ailments from a table, the gauge frame 136), `DrawCursor` sprite 0 (the hand — also the battle target cursor, `DrawTargetCursor`), `DrawWindowFrame(first)` sprites `first..first+7` (four corners at natural size, top / bottom / left / right edges stretched; `DrawWindow` uses 20, c:136399);
  - **record 1**, the act cursor (animation 1) and the damage popups (also in `btlanm_sp` bank 6 entry 0);
  - **record 2**, the crystal pictures of `sysimg2`;
  - **record 3**, the eleven status overlays (`DrawBtlStatusAnime`) — the same animations as Mobile's bank 6 entry 0, redrawn and re-timed.
- **Fixed rectangles in code:** damage digits `(digit · 16, row, 15, 15)` of `sysimg1` (`PlayDamageEfc`), MISS `(8, 176 + 16 · language, 56, 16)`.
- **Window bodies** are two gradient `FillRect`s (`GameClass::DrawWindow`, c:136353), the gauge fill a `FillRect` (`DrawPlayerParamWindow`): colours in code.

**Sizes.** Android drew digits, status icons and status overlays at exactly Mobile 2× (digit cells 16, icons spaced 14 = 2 × 7). It kept Mobile's pixel size for the act cursor (24 × 14 vs 24 × 8) and the gauge frame (52 × 10 vs 48 × 7), and drew a smaller hand (23 × 22 in a 30 × 30 cell vs 16 × 16 → 32 × 32).

## 8. Field charas (boot_data §19 / §20 over `chpk.dat`) — HIGH (jar-exact)

*Added 2026-10-20 (FFOracle 0.30.0). Code: `ffd/mobile/field_chara.py`; oracle `tools/mobile_oracle.py fieldchr`; vectors `tests/fixtures/mobile_field_chara_vectors.json`.*

A field chara's frames are **data**, not code. Each chara draws one `class_18` animation record (§2) over its `chpk.dat` sheet; which cells make which pose is in the record. (Earlier pages said the engine hardcodes the chpk field grid — contradictions #68.)

**§19 — the records** (`class_20.field_1043`). A TOC of BE s32 offsets into the section, then `class_18` blobs. The first offset / 4 is the number of TOC words; the last word is the end. Record *k* is read with `method_1037(field_1043, k << 2)`: no range or emptiness test, so an empty entry is the next record's blob, and the shift wraps as an int.

| Chapter | TOC words | non-empty records |
|---|---|---|
| Chapter1, Online | 24 | 23 |
| Chapter3 | 32 | 29 |
| Chapter4 | 34 | 25 |
| Chapter5 | 35 | 24 |
| Gladiator Hall | 52 | 44 |

**Who names a record.** Party members use chara_set `field_188`; their sheet is `field_186` (chpk entry) and `field_187` (palette). A map NPC record (60 bytes) gives the record in byte 40, the initial animation in byte 41 (chara word 44), the fixed animation in byte 42 (word 45), the sheet as s16 at 43 and palette byte 45, the speed class in byte 49 (word 11), and the motion set in byte 57 (word 39). Chapter 4's chara_set gives member 16 record 38, which exists only in the Gladiator Hall's §19 (Chapter 4 has 34 TOC words).

**Loading (`class_10.method_262`).** The chara's `class_18` is `field_328[word 20]`. The loader:

1. loads record `word 43` (`method_832`);
2. binds image 0 to slot `27 + word 1` (`method_828`), the sheet slot the map loader filled with the chpk entry + palette;
3. plays animation `word 7` (`method_833`);
4. sets the speed to `field_constant[73 + word 11]` (`method_824`; field_constant = boot §18).

The chara is drawn at its screen position through `method_841`, so the frames, clock, transforms and alpha are §2's.

**Record 1 is the party template**: 25 sprites, 53 animations (52 in Chapter 1 / Online). Its sprites tile an 80 × 144 sheet as **5 columns × 6 rows of 16 × 24** (sprites 10 and 23 are 24 wide). Row 0 faces down, row 1 up, row 2 left; right is left mirrored (attribute 1). Column 0 is the standing pose, columns 1–2 the steps. Every part is anchored at (−8, −24): bottom centre.

**Animation ids** come in fours after id 0. `method_210` gives the direction `d = (id − 1 > 0 ? id − 1 : 0) % 4` (int arithmetic: the minimum int wraps to the maximum); `method_211` gives the pose `id − d`. Directions are 0 up, 1 down, 2 left, 3 right (`field_324`'s steps; the four diagonal steps face up or down by `field_325`). In record 1, ids 1–4 stand, 5–8 walk, 9–12 are action 6's cycle (the walk's sprites), and 13 onwards are the special poses.

**§20 — motion sets** (`class_20.field_1047` = `class_10.field_438`). A 2-byte head (retail `00 02`, the set count; no routine reads it), then 9-byte sets: bytes 0–4 the base animation per action kind, bytes 5–8 the offset per direction. Every retail chapter ships the same 20 bytes:

| Set | Bases (kinds 0–4) | Offsets (up, down, left, right) | Used by |
|---|---|---|---|
| 0 | 0, 1, 5, 9, 13 | 0, 1, 2, 3 | people |
| 1 | 0, 1, 1, 1, 1 | 0, 0, 0, 0 | one-pose objects |

**Picking the animation (`method_244`).** A movement command (`field_322`) starts an action (chara word 30). `field_321` maps actions 0–9 to kinds 0, 1, 2, 1, 1, 4, 3, 2, 2, 5. For an action other than 0, unless flag 512 is set in word 18, the animation becomes base + offset (`method_245`), and the base is kept in word 40:

| Kind | Actions | Base | Offset |
|---|---|---|---|
| 1 | 1, 3, 4 (face / turn, …) | the pose of word 44 (`word44 − method_210(word44)`) | set byte `5 + direction` |
| 2 | 2, 7, 8 (walk, …) | set byte 2 | set byte `5 + direction` |
| 3 | 6 | set byte 3 | set byte `5 + direction` |
| 4 | 5 | set byte 4 | word 32 (the command's argument) |
| 5 | 9 | word 45 | 0 |

Action 0 starts no animation. While an action runs, `method_230` keeps the animation at word 40 + the current direction offset. The table index is `2 + 9 · set + …`; a set past the table, or an action past `field_321`, is the jar's `ArrayIndexOutOfBoundsException` (the model raises `IndexError`).

**Drawing a chara (`method_373`) — MEDIUM (decompile read, not executed).** Charas are culled outside x ∈ [−32, 272] and y + z ∈ [−48, 368]. Alpha is 255 · word 27 / `field_constant[87]`. Cell flag 64 hides the chara; flag 256 (wading) redraws the tiles over its bottom ≤ 8 px at alpha `field_constant[150]`; flag 128 raises its priority to 4. A chara with flag 8 draws a shadow (`field_333`) at half alpha. The 3-D mode is `method_510`–`512`.

**Verification (JVM oracle, every bootable chapter): 61 989 checks, 0 mismatches.**

| Part | What it checks | Checks |
|---|---|---|
| `ids` | `method_210` / `211` / `245` on random ids (incl. the int edges), charas and motion tables (incl. out-of-range sets) | 2 000 |
| `draw` | synthetic records over synthetic paletted sheets, drawn tick by tick; half through `method_262` with a several-record §19 (empty entries included), a sheet slot and a speed byte | 500 |
| `action` | `method_244` on live charas with synthetic motion words and tables: animation and word 40 equal the model's | 1 308 |
| `choose` | every movement command on every live chara of 40 retail maps, then up to six `method_230` frames | 56 238 |
| `retail` | every §19 record × animation through `method_262`, over the sheets the chapter pairs it with | 1 943 |

The fixture holds 160 `ids`, 160 `draw` and 160 `action` vectors (replay: `ffd.mobile.vectors.replay`). Mutation check of the model against it: 75 mutants, 69 killed (92 %). The 6 survivors are 4 range guards (exception parity, not in the vectors), the unreachable kind-0 base, and `d > 0` vs `d ≥ 0` (equivalent).

**Android pairing — HIGH (data).** Mobile record *k* is Android `field_anm.dat` entry *k* (63 entries). Record 1 matches entry 1 sprite for sprite and animation for animation: Android sprite *i* is the same cell at a 50-px pitch, `(1 + 50·col, 1 + 50·row, 48, 48)` (the two 24-wide Mobile sprites, 10 and 23, take columns 4 and 0), anchored at (−24, −48), with every duration doubled. Over Chapter 3's 29 records:

- 21 have the same sprite and animation counts;
- 245 of 262 shared animations use the same sprites in the same order;
- durations are equal in 175 animations, doubled in 68 (record 1's 53 among them) and tripled or mixed in 9; 10 differ in frame count.

So a Mobile chpk sheet and an Android fldchr sheet have the same arrangement, **not a transposed one**.

## 9. The field screen — HIGH (jar-exact, 2026-10-27)

What `i` (decompile `class_10`) draws for the field each frame, and the full-screen effects over
it. Code: `ffd/mobile/draw_queue.py` (§9.1), `field_frame.py` (§9.2, §9.8, §9.10, §9.11),
`display.py` (§9.3), `field_layers.py` (§9.4), `field_charas.py` (§9.5), `world_map.py` (§9.6),
`field_screen.py` (§9.7, §9.8), `palette_fx.py` (§9.9). Oracle: `tools/mobile_screen_oracle.py`
(`../development/jvm_oracle.md`): the jar's own code runs on the reached field of Chapter 3, and
each check compares **what it hands DoJa** — the draw-queue entries and the DoJa calls, recorded
by the stand-in's `GLog` as a display list `[target, call, args…]` with images by name — or the
state it leaves, with the model.

**Verification: 3 974 checks, 0 mismatches** (2026-10-27, `--n 200`):

| Part | What it checks | Checks |
|---|---|---|
| `queue` | `class_0`'s entry points as random programs, replayed into an off-screen target; a third add the text, window and icon entries (the queue alone); full 512-entry queues | 200 |
| `ops` | screen ops 0x2a / 0x2b / 0x2c / 0x2e / 0x74 / 0x43 / 0x72 / 0x6e through the event dispatcher on random state | 200 |
| `update` | the fade, flash and shake of `method_180` (the game's Random seeded, its draws counted) | 200 |
| `draw` | the damage tint, fade and flash fills of `method_197` | 200 |
| `encount` | `method_181` in mode 0x40001: zoom, spin, ellipses, the white-out | 200 |
| `far` | `method_378` with and without a far backdrop, then the far part of `method_180` | 396 |
| `layers` | the scroll and dirty cells of `method_180`, `method_364` on random cells, scrolls and flags | 168 |
| `charas` | `method_371`: order, cull, alpha, shadow, priority, wading | 168 |
| `world` | `method_509` (camera, fog) and `method_365` (the ground) on the 3D maps | 200 |
| `boards` | `method_372`: the billboard charas | 200 |
| `update3d` | the 3D part of `method_180`: tilt / zoom animations, camera height, mini-map window | 200 |
| `palette` | `class_2` call programs on synthetic banks; ops 0x27..0x29 on synthetic selections; a field update and a whole game frame | 442 |
| `frame` | `method_197` whole on 2D, far-backdrop and world maps (text and mini-map off) | 200 |
| `minimap` | the mini-map: `method_498`'s picture on random palettes and classes, the view of `method_180` on the world map, `method_197` whole with the mini-map on | 564 |
| `capture` | mode 0x40000 (the capture, the next mode) and the player's flag-2 redraw | 400 |
| `transition` | one main-loop frame of the mode transitions: state, update gate, overlay | 200 |
| `view` | op 0x42 there and back: the resources each view keeps, then a whole frame in the new view | 400 |

The fixture `tests/fixtures/mobile_screen_vectors.json` (`fforacle.mobile.screen/1`, 1 770
vectors; replay `ffd.mobile.screen_vectors`) holds the parts whose inputs are synthetic — queue,
ops, update, fills, encount, palette, palette_op, transition; the few `field_constant` bytes a
routine reads are written into the jar as synthetic values first. The parts that draw map data
have no fixture.

Mutation check against the fixture (`tools/mutation_check.py run --replay
ffd.mobile.screen_vectors`, 2026-10-27):

* `palette_fx.py` — 705 mutants, 668 killed. 36 of the 37 survivors are equivalent: constructor
  defaults and list sizes, entry 0 (never written), initial zeros that are overwritten, the luma
  cap (y ≤ 255 always), a three-byte slice written into a longer one (the extra slot is still an
  unwritten 0), length checks that agree either way, bit arithmetic modulo 32, and `method_384`'s
  finish branch, which no op reaches. One is not reached: a kind-3 rotation over part of the
  palette, stepped by the blends.
* `field_screen.py` — 821 mutants, 761 killed. 56 of the 60 survivors are equivalent or
  unreachable: constructor defaults and the 32-trigger cap, Java division and the sine fold at
  their zero points, the wave boundaries where both formulas agree, an amplitude of 1 (halved to
  0), the fade after `f[0] = f[1]`, zero-size fills the queue drops anyway, the float-to-int
  saturation and NaN, the dead `s[0] = −1` branch, the recorder's alpha state, the encounter
  defaults that are overwritten. Three are the flag-2 player redraw and one the spin's 4096
  divisor — the redraw draws map data (the `capture` part checks it against the jar).
* `draw_queue.py` — 187 mutants, 161 killed. 13 survivors are equivalent (entry and queue
  defaults, the replay's alpha checks), 4 are the defaults of the fixed-argument variants
  (`method_14` / `16` / `19`; the vectors pass every argument), 9 are the sprite entries (kind
  10: the frame queues them; the `frame` and `capture` parts check them).
* `field_frame.py` — 141 mutants, 26 killed: the fixture holds the transition step only; the
  scene, capture, redraw and view functions draw map data and are checked by the `frame`,
  `capture` and `view` parts.

### 9.1 The draw queue and the display list (`class_0`)

Most field drawing is queued: at most 512 entries a frame (`field_0 + 1 < 512`, `field_0` the
last index), each with a **priority 0..11**; `method_3(g, slots)` replays them priority by
priority, in queue order within one, then the queue is empty (`j.method_1064` flushes and resets
it after each frame). The replay first writes an end marker −1 into the kind column one past the
last entry — for a full queue that is index 512, **entry 0's x**: the first queued entry of a full
frame draws at x = −1. The priority lists are chained through column @5632 with the 12 heads at
@6144. The entries are parallel `int`
columns (`field_1`: kind @0, x @512, y @1024, a @1536, b @2048, priority @2560, c @3072, d @3584,
image @4096, flip @4608, alpha @5120) plus a string and an object column.

| kind | queued by | replayed as |
|---|---|---|
| 0 | `method_15` | `drawImage(buffer 2, x, y)` (priority 1) |
| 1 | `method_17` | a region of off-screen buffer *image* (0..2): flip, `setAlpha` when ≠ 255, `drawImage(img, x, y, a, b, c, d)`, alpha back, flip 0 |
| 2 | `method_18` | a whole palette slot (priority 0), flip / alpha as kind 1 |
| 3 | `method_20` | a region of a palette slot, flip / alpha as kind 1 |
| 5 | `method_21` | `setColor(c)`, `fillRect(x, y, a, b)` |
| 7 | `method_13` (`method_14`: flags 9) | `setColor`, a string (`j.method_987`; `text_layout.md` §6) |
| 12 | `method_12` | `setColor`, a multi-line string (`j.method_988`) |
| 8 | `method_22` | `setClip(x, y, c, d)` |
| 9 | `method_23` | a window frame (`j.method_989`: bands, borders, the four corners of slot 0) |
| 10 | `method_24` | a picture (`class_18.method_841`) at its own priority |
| 11 | `method_25` | an icon (`j.method_957`) |

Kinds 4 and 6 are replayed but nothing queues them. A full queue drops the entry; kind 1 needs an
image 0..2 and a positive size, kinds 3 and 5 a positive size. Before replaying, the target's
origin is the screen offset (`field_4` / `field_5`) when it is the front buffer's Graphics, else
(0, 0).

### 9.2 The frame (`method_197`) and its order

`method_181` dispatches the field modes: 0x20000 (and 0x50000 / 0x60000 / 0x100000) draw
`method_197`; 0x40001 the encounter transition (§9.8). `method_197` (nothing without tile planes,
`field_346`): the far backdrop (§9.3) **directly** on the target; in 2D the tile layers (§9.4)
and the charas (§9.5) into the queue, on the world map the camera, the ground and the
billboards (§9.6) directly on the Graphics3D; the play-time box (`field_277` bit 2); the effect
pictures (`class_16.method_627`: active, not flag 128, in list order, kind 10); the damage tint
(§9.7); the mini-map (map flag 512 with `j.field_978`); the map name (`field_291`); the message
window (`field_283`) and its choice box (`field_283[3]` bit 8); the five scrolling text boxes
(`field_294`); the money box (`field_290`); the fade and the flash (§9.7). The text pieces are
`text_layout.md` §7 (`ffd/mobile/field_text.py`, 2026-10-27); the mini-map is `maps.md`
"Minimap" (`ffd/mobile/minimap.py`, 2026-11-03). The update (`method_180`,
mode 0x20000) does the screen parts of §9.3–§9.9 — the shake, fade and flash, the palette blends,
the far accumulator, the layer scroll and dirty cells, the 3D camera animations — and at its end
the view switch (§9.10).

### 9.3 The far backdrop (`method_378`, the far part of `method_180`)

Map flag 0x100000; `field_340`: up to three pictures (`class_18`), one per animation of the far
template; `field_341`: [0] / [1] the accumulated camera x / y, [2..5] the rect of animation 0, [7..8]
/ [10..11] the layer 1..2 offsets. Without the flag: `setColor` + `fillRect` of the whole screen in
the map's background colour (`field_355`) **directly** on the target, under everything the queue
holds. With it: layer 0 at (0, 0) and each further layer tiled over a 3 × 3 grid at
x = (c + 1)·w − (off_x / k + w) mod w, y = r·h + (off_y / 2k + h) mod h, c, r ∈ {−1, 0, 1}, kept
while x + w ≥ 0, x < 2w, y + h ≥ 0, y < 2h (k = const[151] · layers, halved per layer) — all
direct `class_18.method_841` draws. Each frame, with more than one layer, the accumulator adds the
camera step (`method_346`: the step through the map seam when it is longer than the map less one
cell) and layer *i* keeps acc mod (k·w) / acc mod (2k·h); then every layer picture ticks. In
retail only the world maps have one (the sky).

**A picture** (`class_18.method_841`, `display.picture_calls`) draws at (x + ox, y + oy)
(mirrored to 240 − x with flag 1) unless flag 32 hides it or its alpha is ≤ 0: kind 0 one region
of its first image (aligned by `align_x` / `align_y`: 2 centred, 4 right / bottom), kind 1 the
parts of the current frame (images through `j.method_985`: `setFlipMode`, `setAlpha` when < 255,
`drawImage(img, x, y, sx, sy, w, h)`, alpha back, flip 0; rectangles through `setColor` +
`fillRect`; part alpha = alpha · part alpha / 255), kind 2 a rectangle in its colour — whose
`setColor` goes to the game's current Graphics (`j.field_1032`), not the one drawn on. Parts wholly
off the 240 × 320 screen are skipped; a part attribute above 7 indexes past the flip table.

### 9.4 The tile layers (`method_342`..`method_364`)

**Scrolling** (`field_345`, 24 ints; per layer L): [L] / [2 + L] the camera x / y, [4 + L] /
[6 + L] last frame's, [8 + L] / [10 + L] the auto-scroll speed (4.12 px a frame, op 0x2e),
[12 + L] / [14 + L] its accumulator, [16 + L] / [18 + L] last frame's drawn scroll, [20 + L] /
[22 + L] the drawn scroll. A layer's camera follows its mode (map header flags & 0xb0 / 0xc0): bit
1 the camera chara (`field_327[field_332]`, pixel position [21] / [22], plus [13] / [14] with map
flag 0x1000) less (120, 160), bit 4 that clamped to the map, 0 the map's middle, bit 2 halved
(half-speed parallax). The drawn scroll = camera − the shake offset (shake target bit 0) + the
accumulator >> 12, wrapped by the map size while auto-scrolling.

**Dirty cells** (`field_349`: 2 × 21 rows × 16 columns, −1 = clean): while the refresh counter
`field_348` is > 0 every cell is recomputed, else only the columns / rows the drawn scroll moved
across (rounded out to whole cells), plus every animated cell whose picture changes this frame
(`field_319` / const[144 + speed]) and — off the map — the outside chip when it animates or is
flagged. A cell's value: the chip at (col + x / 16, row + y / 16) (floored; wrapped with map flags
0x1000000 / 0x4000000 << L), its animation frame when the chip animates (record [3] = 1: [0] +
frame, [4] 0 looping / 1 ping-pong over [5] frames), outside the map the outside chip (layer 0) or
−2 (a hole).

**The draw** (`method_364`): each dirty cell is redrawn into its layer's 256 × 336 ring buffer
(`buf0` / `buf1`) at ((col·16 + x / 16·16) mod 256, (row·16 + y / 16·16) mod 336): −2 a 16 × 16
fill in the layer's colour (layer 0 the map background, layer 1 magenta), a chip of a loaded sheet
the fill then the chip (sheet slot 59 + id >> 8, cell (id & 255) % 16, / 16). Then the buffer's
colour key is set to const[3..5] and four wrap-around regions are queued (priority 0 for layer 0,
3 for layer 1; both 0 with map flag 4), and the refresh counter counts down.

### 9.5 The charas (`method_369`..`method_374`)

A chara is an `int[]` of `field_327` (32): [1] picture (−1 none), [2] layer, [3] / [4] cell, [5]
height, [10] kind, [13] / [14] offsets, [18] flags (2048 active, 3072 shown, 8 shadow), [20]
picture / shadow index, [21] / [22] pixel position, [27] alpha level.

* **Screen position**: x = layer scroll-relative (`method_201`: (px + span − scroll) mod span on a
  wrapping layer, else px − scroll) of [21] + [13] + the shake x (every chara with shake target
  bit 1, else the listed charas); y likewise of [22] + 8 + the shake y; the lift h = [14] − [5].
* **Order** (`method_369`): the shown charas keyed by the map y ([22] + 8 + shake, not the screen
  y) + const[81 + kind] (signed), sorted by `j.method_1021` — a selection sort that swaps on ≥, so
  equal keys trade places.
* **Draw** (`method_373`): culled outside x −32..272, y + h −48..368; alpha = 255·[27] / const[87];
  nothing on a cell attribute 64; priority 4 on attribute 128 else 1. With a picture: the shadow
  (flag 8; `field_333[[20]]`) at (x, y) with half the alpha, then the picture (`field_328[[20]]`)
  at (x, y + h), both queued at the priority. On attribute 256 with h > −8 the chara **wades**: the
  lowest ≤ 8 px of its 16 × 8 cell are re-blitted from the layer's ring buffer (layer 1 at priority
  > 1 or map flag 4, else 0) in up to four wrap-around pieces at alpha const[150] (`method_374`).

### 9.6 The 3D world map (`method_365`, `method_370`, `method_372`, `method_505`..`method_519`)

The 3D view (`field_303` = 1, switched on by op 0x42, §9.10 — the world maps, map flag 0x800)
draws through DoJa's Graphics3D. The 3D maths
(`util3d.Transform` / `Vector3D` / `FastMath`) is the oracle stand-in's; the game's own is the
numbers it feeds in and the order of the calls.

* **Camera** (`method_509`): `setPerspectiveView(1, 1000, 45)`; distance d = 160 / tan 22.5° ·
  zoom / 4096 (zoom `field_422[0]`); the eye (0, cos(90 − tilt)·d, −sin(90 − tilt)·d − height)
  looks at (0, 0, −height) (tilt `field_421[0]` degrees, height = the camera chara's word 5); up =
  v × (v × z) of the view direction v ((0, −1, 0) looking straight down); `setTransform(lookAt)`;
  the billboard matrix is its transpose without translation; linear fog from d to d +
  sin(const[157])·160 in `field_419` (const[164..166]; op 0x6e sets it), mode 81.
* **Ground** (`method_365`, per enabled layer): 16 px rows from the camera's far edge to its near
  edge, each bent down a sphere — z = −(sin(80 − y·10/160°)·R − R·sin 80°)·sin(tilt), R = 160 /
  cos 80° — and as wide as the view cone at that depth (`method_514`..`method_519`); one quad per
  cell with a chip (not chip 0 of sheet 0), the texture inset by one texel, the first row clipped to
  the sub-cell scroll; up to six 128-quad primitives, one run per sheet texture, rendered then
  flushed.
* **Charas** (`method_372` / `method_510`..`method_512`): shown when inside the view cone
  (`method_370`, which **reads the camera of the last frame**; its x half-width uses "rel − cy"
  where the 2D code would use the row), sorted as in 2D; each a billboard of its picture's current
  part (`class_18.method_842`) lifted by the ground's bend, pushed back by a depth from the layer
  and kind, faded with distance near the far edge, its shadow first (flag 8) and a half-alpha
  wading copy (attribute 256); then `flushBuffer`.
* **Camera animations** (ops 0x43 tilt [angle, frames, wait], 0x72 zoom [z, frames, wait] → 2048 +
  z·2048/128; clamped to const[153..154] / s16 const[158..161]): each frame the value moves by the
  increments of (target − start)·t / N; at the end triggers (24, 0) / (33, 0). The update also
  copies the camera chara's height and sets the mini-map window `field_424`.

### 9.7 Fades, the flash, the shake, the damage tint (`field_280`, `field_335`)

* **Fade** (`field_280[0..6]`; op 0x2a [dir, type, r, g, b, a, frames, wait] → `method_318`): [0] /
  [1] state now / next (1 start, 2 running, 3 held), [2] direction (0 out, 1 in), [3] type (0
  colour, 1 shutter, 2 white, 3 black), [4] the ARGB colour (type 0), [5] the count, [6] frames;
  the wait flag waits (kind 3). Update: [0] ← [1]; 1 → 2; state 2 counts [5] up (out) to [6] — then
  3 and triggers (5, 0), (4, 0) — or down (in) to 0 — then the record is cleared and triggers (6,
  0), (4, 0). Draw: type 0 fills at priority 7 in (r, g, b, A·[5]/[6]) when that alpha is > 0;
  types 1..3 are `j.method_851(type − 1, [5], [6], dir == 0)`: with p = [5] (out) or [6] − [5]
  (in), the shutter closes bars of height p·320/N − 10·N from the top (priority 11) and the bottom
  (**priority 1**, under the charas) with 5·N two-pixel gradient rows each side; white / black fill
  the screen at priority 11 with alpha p·255/N.
* **Flash** (op 0x2b [r, g, b, count s8]): [7] = 0xff·rgb, [8] = count·2 (wait kind 12, always).
  Update: [8] > 0 counts down; at 0 trigger (13, 0). Draw: when [8] > 0 and [8] & const[104], an
  opaque fill at priority 7 — *count* lit frames.
* **Shake** (`field_335[0..14]`; op 0x2c [env, wave, frames, ax, px, ay, py, wait, targets, n,
  ids…]): [0] envelope (0 ramp in then hold, 1 constant, 2 ramp out; −1 off), [1] wave (0
  triangle, 1 the sine table, 2 parabolic arches, 3 random), [2] targets (bit 1 the tile scroll,
  bit 2 every chara, else the listed charas' bits in [13]), [3] clock, [4] count, [5] frames, [6] /
  [7] the offsets (halved), [8] / [9] amplitudes, [10] / [11] periods, [12] wait. Update: clock + 1;
  amplitude by envelope; phase = clock % period (period 0: `ArithmeticException`); the offset by
  wave, halved; after N frames envelope 0 turns into 1 and the others end with trigger (15, 0).
  The sine table `j.field_871` is floor(256 · sin(k·π/128)), k = 0..64, **except k = 36** (196,
  one below).
* **Damage tint**: a green fill (0x40008000) at priority 5 on a frame the player finished a step
  (trigger 19) while poisoned on the step interval or on a damage floor.

### 9.8 The encounter transition (`field_432`, modes 0x40000..0x41000)

`field_432`: [0] type, [1] frame, [2] frames, [3] fade start, [4] flags; op 0x74 [type, frames]
(`method_425`; defaults type 0, 15 frames, flags 8; per type the flags 8, 15, 15, 15 and fade start
0 — Android's tables).

* **Mode 0x40000** (one update, `field_frame.capture`): frame ← 0; with flag 1 the field is drawn
  into buffer 2 — far + layers + charas, the queue flushed into buffer 2 (`j.method_970` points the
  flush at it, then back at the front buffer), or on the world map camera + ground + billboards on
  buffer 2 — with the player's shown bits cleared first when flag 2 will redraw it; flag 4 copies
  buffer 2 into buffer 1. Then 0x40001 while frame < frames (with a sound, `class_1.method_37(8)`,
  when `method_394(5, 1)` is 0 or 1), else 0x40002.
* **Mode 0x40001** (each frame: the update counts the frame — frame + 1, then 0x40002 once
  frame ≥ frames, `field_screen.encount_tick`; `method_181` draws): flag 4 a zoom
  blur (buffer 1 at alpha 128 into 0, 0 scaled back into 1 by 1 + (s0 + f·(s1 − s0)/N)/4096, s16
  const 120 / 122); type 1 turns and shrinks buffer 2 into buffer 1 (affine, angle f·const[124]/N
  in 1/4096 turns, scale 4096 − f·const[126]/N); type 2 draws two jittered rotating ellipses of
  const[128] points into buffer 1 (`drawLine` / `setPixel`, colour from f / N, `Rand`); flag 1 shows
  buffer 1; **flag 2 redraws the player** — 2D `method_373(player)` with the ring-buffer offsets of
  its layer buffer zeroed (so a wading copy reads the captured screen), 3D camera + `method_510` +
  `flushBuffer`; flag 8 a white fill at alpha (f − fs)·255/(N − fs) (priority 7).
* **0x40002**: `j.method_1013(4, 3, 3)` — the battle mode with no transition; 0x40100 waits for it,
  0x41000 reloads the map (`method_189(3, …)`) and triggers (8, 0).

### 9.9 Palette effects (`class_2`)

Every picture slot k (0..127, `j.field_1033`) loaded from a GIF or a paletted BMP keeps three
palettes of n = `field_26[640 + k]` RGB triples — the **base** (`field_27`), the **current**
(`field_28`) and the **target** (`field_29`) — and its DoJa `Palette` (`j.field_1034`) gets entries
1..n − 1 (entry 0, the transparent index, is never rewritten).

* **Fade** (`field_26[k]` flags 1 running / 4 paused, [128 + k] count, [256 + k] frames, [384 + k]
  legs, [512 + k] direction). `method_55(k, colours, frames, legs)`: a running fade first freezes
  where it is into the current palette (every byte, entry 0 too); the colours become the target (as
  many bytes as both have); frames > 0 starts a fade, else the target is shown at once and becomes
  the current palette — **a fade already running keeps running toward the new target**. Each frame
  (`method_53`, in the main loop `j.method_848` before the mode's draw — every mode) a running,
  unpaused fade counts up and shows current + (target − current)·t / frames, t = count (direction 0)
  or frames − count (direction 1); at count ≥ frames legs 1 ends it (direction 0: the target becomes
  current), otherwise count 0, the direction flips and legs > 1 counts down — **legs 0 ping-pongs
  forever**.
* **Colours** (`method_56`): 0 grey (y = (30r + 59g + 11b)/100), 1 tint (min((c + y)·k/255, 255),
  k the colour's channel), 2 grey tinted (y·k/255), 3 sepia (min(3y/2, 255), y, y/2), 4 negative,
  5 black, 6 white, 7 the colour, else a copy.
* **Ops** (`method_482`): **0x27** [mode (`field_428` = −1, 0, 1, 2, 3, 4, 7), r, g, b, frames, legs,
  kind, mask, wait, from-current] → `method_383`: the slots `method_385(kind, mask)` selects
  (`field_427`, 101 bits = slots 27..127; kind 0: mask 2 the active charas' pictures (slot 27 +
  word 1), mask 1 the tile sheets 59 / 60 that are loaded, mask 4 slots 62..77 and the effect slots
  78..127 in use (reference count > 0); kind 1 the chara with id *mask* — a missing one throws)
  fade from the current palette (flag) or from the base. With a tile sheet selected the tile layers
  redraw in full for (frames + 1)·legs frames (`method_200`: the refresh counter). The wait flag
  (ignored for legs 0) waits (kind 13) until the first selected slot's fade stops. **0x28** [kind,
  mask] pauses running fades and resumes paused ones (resuming with kind 0 and mask bit 1 refreshes
  for the remaining frames, `method_59`); **0x29** [kind, mask] makes the shown colours the new base
  (`method_60`; **a selected slot without a palette throws**). `method_384(2)` (finish) has no
  caller.
* **Blends** (`field_30`, eight words a slot: [0] kind | 256 reversed, [1] colour, [2] strength, [3]
  first entry, [4] entries (≤ 0: to the end), [5] delay, [6] clock, [7] frames; `method_73` /
  `method_74` — the clear keeps the delay). Each field update (`method_75`) a slot with a kind waits
  out its delay, then with s = strength · clock / frames (reversed: strength − that) does kind 1 / 5
  a blend of the base toward the colour (`method_70`), 2 / 6 a monochrome tint (`method_71`, whose
  first entry is read **three times too far**: byte entry·9), 3 rotates the current entries up by
  one (no clock), 4 / 7 a mix of base and target (the same ×9 start, byte by byte); then the current
  palette is shown and the clock counts; past frames kinds ≥ 5 restart reversed, the others end.
  The map loader gives each tile sheet with colour-cycling chips (capk word B bit 23) a kind 3
  rotation — **no tileset of the six scratchpads sets that bit**, so it never runs in retail. The
  battle (`class_16`) uses the same blends on its actors (not checked here).
* Retail scripts (NPC commands, six scratchpads): 0x27 with modes 0, 1, 2, 3, 4, 6 (never 5, the
  negative), kinds 0 (masks 1..7) and 1; 0x28 twice (kind 0, mask 1); 0x29 never.

### 9.10 The 2D / 3D view switch (op 0x42)

Op 0x42 (`method_503`) asks for the other view (`field_304` = 0 when the current view
`field_303` is 3D, else 1); at the end of `method_180`, when they differ, `method_504` switches.
To 3D: the paletted tile sheets (slots 59, 60) and chara sheets (27..58) are freed, each loaded tile
sheet becomes a ground texture (`field_392`, sheet word 3 = 1), each chara sheet a texture
(`field_393`), the shadow a texture (`feimg.dat` entry const[8]), and 6 ground primitives of 128
quads, 32 billboard and 32 shadow primitives are made; to 2D all of that is dropped and the sheets
reload paletted (word 3 = 0). Either way the tile layers redraw once in full. **A map change
resets the view to 2D** (`method_502`), and a map with flag 0x800 loads no paletted tile sheets:
a world map is 3D only because its scripts switch it on — on the oracle the world maps 1 and 2 are
3D within the first updates after the change. Each chapter has one op 0x42, in the common event
library (map 10000, NPC 5), followed by a tilt to 40° and a zoom: the world map's camera setup.

### 9.11 Mode transitions (`j.method_1013`, the main loop, `method_850`)

`j.field_905`..`field_910`; frames per kind `field_878` = 8, 6, 6, 1 (0 shutter, 1 white, 2
black, 3 none). `method_1013(mode, close, open)` with both kinds 3 switches at once
(`method_856(mode, true)`); otherwise it starts: leg 0, phase 0, count 0, the kinds, the next mode,
`field_1027` = 1 (the frame renders into the back buffer, buffer 2). Each main-loop frame, before
the mode's update: `field_1027` ← 0; phase 0 counts and at the kind's frames asks for the mode
(`field_898`; the switch itself is `method_852` at the end of the frame) and goes to phase 1; phase
1 starts leg 1 (count 0, `field_1027` = 1) when leg 0 ends and the opening kind is not 3, else the
transition ends; **while it runs the mode's update is skipped** — the game stands still. The mode
draws only when no transition runs or `field_1027` = 1; then `method_850` resets the queue,
queues buffer 2 at the screen origin and `method_851(kind, count, frames, leg == 0)` — the field
fades' shutter / white / black — and flushes that on the front buffer: **during a transition the
screen is a still of buffer 2** under the overlay. (Phase 1's "leg == 0 after the increment"
branch is dead.)

### 9.12 Android pairing

The pieces match Android's (`maps.md` "The field view" … "The frame"): the far layers and their
parallax, the band / white / black transitions (Android `DrawWipe` kinds 0..2 — opaque bars with
78-px gradient edges — against Mobile `method_851` kinds 0..2 — bars with 5·N two-pixel gradient
rows), the flash blink mask (const[0x69] on Android, const[104] on Mobile), the encounter tables
(times 15, 15, 30, 15; fade start 0; flags 8, 15, 15, 15), the damage tint (Android 0x00800040
RGBA, Mobile 0x40008000 ARGB: the same 25 % green). Mobile has no screen filter (op 0x96) and no
BG layer animation; Android's counterpart of the palette fades (`PaletteCtrlClass`, the variant
env colours of `effects.md` §3.4) is not decoded.

### 9.13 Soft keys (`class_20` `p(l, r)`, the main loop) — HIGH (JVM, 2026-11-09)

`ffd/mobile/soft_keys.py`; `tools/mobile_screen_oracle.py` part `softkeys`. Mobile has no touch
HUD: the handset's two soft keys carry labels — ids into the system string table `j.b[]`.
`p(l, r)` asks for labels (−1: keep the pending one; pending `j.L` / `j.M`); the main loop, after
the frame's update and draw, sets a pending label that differs from the shown one (`j.p[key]`)
with `Frame.setSoftLabel(key, b[id])` — left first — and clears both pending labels. **On the
field** (`method_180`, while `j.O` = 3): (0, 0), except in the field family once `field_u`
(`i.u`) > 0 — on the map (0x20000) right 4 (the menu) when `i.n()` and not `i.g(player)` and not
`i.q()`, left 17 when `i.m()` and `i.d(player)`; in 0x20101 right 1 when `i.g()`; in 0x20102
right 1 — and with left 0 the **sound label** is wanted (`j.d`); family 3 asks for nothing,
family 6 wants the sound label too. The sound label (the main loop, while `j.d`): the left soft
key (mask 0x200000) steps the volume `j.b` (0..3, wrapping; `s.a(c[b])` at once, saved 15
frames later through `j.Q` → `g(7, b)`) and the left label asks for 5 + volume. 106 call sites
ask for labels (jar classes): `j` (`class_20`) 57, `o` (`class_5`, the menus) 43, `c` 5, `i`
(`class_10`, the field) 1; the pairs most asked for are (0, 0) 46 and (0, 1) 32. Verification: 600 + 700 cases (the requests
of every mode family — the families other than 2 at the end of a run, since they leave other
screens' labels asked for — and whole frames), 0 mismatches; fixture
`tests/fixtures/mobile_softkey_vectors.json` (460, label ids only); mutation `ffd.mobile.soft_keys`
74 / 81 — the survivors: the replay's own comparison, an equivalent modulo, the −1 the field never
passes, and two branches Chapter 3's quiet map never reaches (the examine label 17 and the yes /
no choice's right 1).
