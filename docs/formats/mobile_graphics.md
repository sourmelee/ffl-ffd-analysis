# Format: Mobile pictures, animations and battle backgrounds

*Added 2026-10-05 (FFOracle 0.14.0). Code: `ffd/mobile/images.py`, `ffd/mobile/anim.py`. Verified with the JVM oracle (`../development/jvm_oracle.md`, families `images` and `bganm`). Porting these assets to Android: `../development/ports.md`.*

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
| `bip.dat` | battle icons, cursors, numbers, effect sprites (3 groups) | redrawn into `sysimg*` / `efcimg*` sheets read by rectangle |
| `chpk.dat` / `cpk*.dat` | characters / tilesets | `fldchr` / `mc`, through the existing mapping specs and tileset builds (`formats/sprites.md`, `formats/tilesets.md`) |

## 6. The Android OBB's Mobile leftovers — HIGH

The Android OBB ships four Mobile-format packs that the Android game never reads: `bg.dat`, `bganm.dat`, `bip.dat` and `feimg.dat`. They are the final Mobile build's complete sets.

- **All 20 battle backgrounds** are there, with every palette. Each dumped chapter carries only 7–11.
- Ids 1, 17 and 19 exist nowhere else among the dumped scratchpads.
- Where a chapter has the same entry, `bganm` is byte-identical. Some `bg.dat` entries differ (later revisions).

FFOracle offers them as the source "Android leftovers" (`ffd.ports.sources`).
