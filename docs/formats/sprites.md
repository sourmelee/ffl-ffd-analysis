# Format: Sprites & Images

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10, revised 2026-10-05; ICP / INP loading ARM-verified 2026-10-19. Parsers: `ffd/images/ic.py`, `ffd/sprites/container.py`, `ffd/containers/obb.py` (ICP/INP), `ffd/android_export/icp.py` (encoder), `ffd/images/texture.py` (the engine's loaders), converters in `ffd/sprites/`.*

## `ic` image (Mobile; also embedded in Android leftovers) — HIGH

```
"ic" magic(2) | width BE u16 | height BE u16 | nc u8 (palette colours)
palette: nc × BGR triplets | flag u8 (0xFF = sequential, no tile table)
[tile table: 1–2 B/cell by image size] | tile data: 8×8 tiles, 4bpp if nc≤16 else 8bpp
```
`parse_ic` keeps tile data addressable (lazy); `render_ic` → Pillow; `find_ic_offsets` scans blobs. Foundation: PowerPanda's YYCHR research.

## Sprite containers (Mobile `chpk`/`ene`/`bg`/`feimg`/`img_etc`/`cpk`) — HIGH

*Jar-exact model since 0.14.0: `ffd.mobile.images` (every entry and palette of every pack, including the GIF entries' palette variants, equals the jar — `mobile_graphics.md` §1). The older parser below stays for the existing tabs.*

Front-of-file offset table → entries → per-entry palette-variant sub-tables → ic images (`parse_sprite_container` yields (entry, variant, ICImage, raw)). `parse_bip` reads icon containers; `extract_hidden_gifs` rescues embedded GIF89a payloads (Chapter1/Online monster sprites are stored as GIFs!). Gotcha class documented in memory `ffd_animation_format`: entry/variant indexing quirks — chpk entry idx maps **directly** to Android fldchr idx.

## Android character sheets (`fldchr{N}_{V}.png`) — HIGH

Plain PNGs in the OBB. Party characters use the universal 48×48 grid (cells origin (1,1), pitch 50; rows = facing Down/Up/Left with Right = flipped Left; cols = idle/walkA/walkB) defined by `field_anm` entry geometry, NOT by the PNG. Objects (doors/chests/crystals — the cycle-less entries) have per-sprite frame rects + anchors (see animations.md). Non-48 character grids exist (Sol 32×48, tiny NPCs 16×16) — generalization still open.

## ICP container (Android paletted images) — HIGH (ARM, 2026-10-19)

The 12-byte header is `"ICP" + flag u8 + logical w s16 + logical h s16 + physical w s16 + physical h s16` (LE), followed by an embedded RGBA PNG. INP is `"IN?" + flag u8` + a PNG.

**How the engine loads them** (`MtxTexture::LoadTextureFromICPBuffer`; model `ffd/images/texture.py`; ARM oracle `tools/texture_oracle.py`, 540 vectors `texture_vectors.json`):

- **The Java seam.** The native code passes the bytes after the header to `MainActivity.loadTexture([B)[I`: `BitmapFactory.decodeByteArray` (not scaled), then `getPixels` → `int[]` = w, h, then w·h ARGB pixels, not premultiplied. Everything after that is native and ARM-verified.
- **ICP** (`LoadICPDataBuffer`): pixel 0 is the **channel marker**. Its bytes B, G, R, A, in the memory order of the ARGB int, name the pixel byte that carries packed byte 0, 1, 2 and 3. A marker byte ≥ 0x80 is skipped, except B, which then gives packed byte 0 to slot 3. Later bytes override earlier ones. Every pixel, the marker included, gives 3 packed bytes: `out[3k + j] = pixel_k[slot[j]]`. The texture is uploaded with `glCompressedTexImage2D(GL_PALETTE8_RGBA8_OES = 0x8b96)` at the header's **physical** size, `W·H + 0x400` bytes from `out + 4`: the marker, one pad byte, 256 RGBA palette entries, then one index per texel. Texture +0x38 / +0x3c = the logical size, +0x40 / +0x44 = the physical size (both read as **s16**), +0x10 = 2 (paletted).
- **INP** (`LoadImageBuffer`): RGBA rows into a buffer of the next powers of two (`calcUpper2Pow`: the smallest power of two ≥ n, at least 2), at the power-of-two stride. The padding is never written (`malloc` contents). `glTexImage2D` RGBA; +0x38 / +0x3c = the picture's size, +0x40 / +0x44 = the powers of two, +0x10 = 0. The magic test checks only `'I'`, `'N'`: byte 2 is not read.
- **The logical size** is the drawn size inside the physical texture (a 68 × 76 monster in 128 × 128). Pixel rectangles become UVs over the **physical** size (`CalcImageDrawUV`: (int)x / W, (int)(x + w) / W, same for y). `SetImage2D` clamps writes to the logical size. FFSeraph reads it as `logicalSize`.
- **Byte 3 (the flag).** Only bit 0 is read; it goes to texture +0x64. Every loader uploads with `GL_LINEAR` and stores that at +0x68 / +0x6c. At draw time, `DrawMapChips`, `DrawChara` and `FieldClass::SetTextureFileter` switch a flagged texture to `GL_NEAREST`, but only while the field view mode (FieldClass+0xaf0) is 1; in the other mode everything is linear. `LoadCharaImage` sets `GL_NEAREST` on a flagged chara sheet right after loading it, and map sheets get `GL_NEAREST` from `LoadChipImage` (`maps.md` "Chips").
- **Encoding:** `encode_icp_dat` is the symmetric inverse (modding path); `tests/test_texture.py` reads an encoded file back through the engine model. Until 0.14.0 it wrote a zero marker pixel, which FFSeraph rejects and the engine would mis-permute (contradictions #60).
- **Decoding in the toolkit:** `decode_icp` ports Colmines92's ICP2PNG (2137/2137 files pixel-perfect). `ffd.ports.android.decode_icp_engine` follows the engine's permutation, and `ffd.images.texture` is the full engine model.
- **Quirks:** `calcUpper2Pow` never returns for n > 2^30. If the allocation fails, the int array is not released. If `glGenTextures` fails, the ICP buffer leaks. The JNI byte array is never deleted. `SetImage2D` checks no lower bound, and its row copy crashes when x ≥ the drawn width. `ReCreate` (after a lost GL context) re-uploads with the stored filters but resets wrapping to clamp, so a repeat-wrapped texture such as the minimap loses its wrap.
- INP = `"INP" + flag` + PNG; mtxs = 16-byte prefix + OGG (HIGH).

**Retail census** (`raw_obb`, 2026-10-19):

| | |
|---|---|
| ICP files | 1 798 |
| byte 3 | 0 in 1 539 files, 1 in 259 (every mc sheet, 88 fldchr, the treasure sheet) — no other value |
| embedded PNG | RGBA, alpha 255 everywhere, so the Java decode is lossless |
| marker | (R, G, B, A) = (2, 1, 0, 255) everywhere |
| pad byte | 3 everywhere |
| stream length | the packed stream covers `4 + 1024 + W·H` in every file, with a 12–3 068-byte tail |
| physical size | a power of two in every file |
| logical size | equal to the physical size in 376 files, smaller in 1 422 |
| INP files | 103; byte 3 = 0 in 80, 1 in 23 (fldchr); 82 are not power-of-two sized |
| through the model | every ICP loads as a paletted texture whose pixels equal `decode_icp`'s (1 796 files; the other 2 are solid magenta, which `decode_icp` turns into a transparent placeholder and the engine shows as is); every INP loads with rows equal to the PNG |

## Mobile→Android sprite conversion — HIGH (toolkit feature)

`convert_mobile_sheet_to_android`: maps Mobile chpk cells (a 5-column × 6-row grid of 16×24, multi-cell poses) onto the Android 48×48 cells at a 50-px pitch via JSON specs (`frame_map` + `extra_frames`, per-frame align/scale/offset/flip). The two layouts have the same arrangement: Mobile boot §19 record 1 and Android `field_anm` entry 1 use the same cell for every sprite (`mobile_graphics.md` §8). Earlier text called the Mobile grid "transposed" against an Android "6×5" layout; that came from `parse_field_anm`'s y, x reading (contradictions #63, #68). Solves the "doubled sprite" artifact (a 2×-upscaled Mobile sheet in the Android slot makes field_anm rects sample wrong). Specs live in `ffd/sprites/mappings/*.json`.

Since 0.15.3 a frame entry may also carry `mobile_rect` `[x, y, w, h]` (a pixel region instead of the cell grid) and `transform` (a Mobile part attribute 0–7 applied before scaling). Battle specs key `frame_map` by the sprite index of `btlanm_sp` bank `btl_entry` record `btl_sub`, in engine coordinates.

**Derived battle specs** (`ffd/sprites/battle_spec.py`): `character_battle.json` (job sheets, record 1) and `character_battle_menu.json` (their `_1` menu sheets, record 9) are generated from the two platforms' party animations, not drawn by hand. Each entry's comment names the pose (reviewed names for the Mobile cells) and the animations it serves; `alternatives` lists the Mobile poses other animations would need where Android changed one; `companions` makes the character port write the menu sheet too. Regenerate with `tools/ports.py party --write-specs` or the Party Ports view (`../development/ports.md`).

## Unknowns

- ~~The ICP header is pinned (above); a tail of variant prefixes is not.~~ **Closed 2026-10-19:** there is no tail. Byte 3 is 0 or 1 in every retail file, and the engine reads only bit 0 (above).
- The Android engine's own palette-animation path (PaletteCtrlClass) — never read; irrelevant to extraction, relevant to FFSmith fades.
- `Mobile_Assets_In_Android_Version_unused/`: the Mobile-format `bg` / `bganm` / `bip` / `feimg` packs shipped unused inside the Android OBB. They are the final Mobile build's complete sets, all 20 battle backgrounds included (HIGH, `mobile_graphics.md` §6). Why they shipped is still unknown (vestigial port material, Inferred). FFOracle uses them as a port source.
