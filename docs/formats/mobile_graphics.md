# Format: Mobile pictures, animations and battle backgrounds

*Added 2026-10-05 (FFOracle 0.14.0). Code: `ffd/mobile/images.py`, `ffd/mobile/anim.py`, `ffd/mobile/field_chara.py` (§8). Verified with the JVM oracle (`../development/jvm_oracle.md`, families `images`, `bganm` and `fieldchr`). Porting these assets to Android: `../development/ports.md`.*

Mobile is the authority for nothing here except Mobile itself (preservation). Where Android has a counterpart, the pairing is stated with its evidence.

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
- **Clock (`method_840`):** each tick adds the speed (16 by default) to a counter. When the counter reaches `duration << 4`, the frame advances. When `loop_from < loop_to`, reaching `loop_to` jumps back to `loop_from`; otherwise the last frame holds.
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

The Android OBB ships four Mobile-format packs that the Android game never reads: `bg.dat`, `bganm.dat`, `bip.dat` and `feimg.dat`. They are the final Mobile build's complete sets.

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
