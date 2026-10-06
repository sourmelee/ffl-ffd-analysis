# Format: Sprites & Images

*Audit 2026-06-10, revised 2026-10-05. Parsers: `ffd/images/ic.py`, `ffd/sprites/container.py`, `ffd/containers/obb.py` (ICP/INP), `ffd/android_export/icp.py` (encoder), converters in `ffd/sprites/`.*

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

## ICP container (Android paletted images) — HIGH (header), output pixel-perfect

The 12-byte header is `"ICP" + filter u8 + logical w s16 + logical h s16 + w u16 + h u16`, followed by an embedded RGBA PNG.

- **The embedded PNG** smuggles `[marker pixel][1 byte][256×RGBA palette][W*H indices]` in its RGB channels as reversed triplets.
- **The logical size** (bytes 4–7) is the drawn size inside the physical texture, for example a 68 × 76 monster in a 128 × 128 texture. Every retail ICP's physical size is a power of two: 1 798 files, census 2026-10-05. FFSeraph reads the field as `logicalSize`.
- **The first embedded pixel is a channel-permutation marker**, (R, G, B) = (2, 1, 0) in all 1 798 retail files. Its B, G, R bytes name which packed-stream byte each channel carries. The Android engine's `loadTexture` and FFSeraph read it; Colmines' decoder skips it.
- **Decoding:** `decode_icp` ports Colmines92's ICP2PNG (2137/2137 files pixel-perfect). `ffd.ports.android.decode_icp_engine` decodes the engine's way, as an independent check.
- **Encoding:** `encode_icp_dat` is the symmetric inverse (modding path). Until 0.14.0 it wrote a zero marker pixel, which FFSeraph rejects and the engine would mis-permute (contradictions #60).
- INP = `"INP" + filter` + PNG; mtxs = 16-byte prefix + OGG (HIGH).

## Mobile→Android sprite conversion — HIGH (toolkit feature)

`convert_mobile_sheet_to_android`: maps Mobile chpk cells (transposed 5×6 grid of 16×24, multi-cell poses) onto the Android 6×5/48×48 layout via JSON specs (`frame_map` + `extra_frames`, per-frame align/scale/offset/flip). Solves the "doubled sprite" artifact (a 2×-upscaled Mobile sheet in the Android slot makes field_anm rects sample wrong). Specs live in `ffd/sprites/mappings/*.json`.

Since 0.15.3 a frame entry may also carry `mobile_rect` `[x, y, w, h]` (a pixel region instead of the cell grid) and `transform` (a Mobile part attribute 0–7 applied before scaling). Battle specs key `frame_map` by the sprite index of `btlanm_sp` bank `btl_entry` record `btl_sub`, in engine coordinates.

**Derived battle specs** (`ffd/sprites/battle_spec.py`): `character_battle.json` (job sheets, record 1) and `character_battle_menu.json` (their `_1` menu sheets, record 9) are generated from the two platforms' party animations, not drawn by hand. Each entry's comment names the pose (Jack's names for the Mobile cells) and the animations it serves; `alternatives` lists the Mobile poses other animations would need where Android changed one; `companions` makes the character port write the menu sheet too. Regenerate with `tools/ports.py party --write-specs` or the Party Ports view (`../development/ports.md`).

## Unknowns

- The ICP header is pinned (above); a tail of variant prefixes is not.
- The Android engine's own palette-animation path (PaletteCtrlClass) — never read; irrelevant to extraction, relevant to FFSmith fades.
- `Mobile_Assets_In_Android_Version_unused/`: the Mobile-format `bg` / `bganm` / `bip` / `feimg` packs shipped unused inside the Android OBB. They are the final Mobile build's complete sets, all 20 battle backgrounds included (HIGH, `mobile_graphics.md` §6). Why they shipped is still unknown (vestigial port material, Inferred). FFOracle uses them as a port source.
