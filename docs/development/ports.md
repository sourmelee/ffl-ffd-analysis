# Ports — Mobile assets in the Android game, FFSeraph and FFSmith

*Added 2026-10-05 (FFOracle 0.14.0). Code: `ffd/ports/`, CLI `tools/ports.py`, Workbench section **Ports** (Port Builder, Port Output). Formats of the Mobile side: `../formats/mobile_graphics.md`.*

## Design (decided with Jack, 2026-10-05)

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
 "sources": {"Chapter 3": "D:/…/Mobile/Scratchpads/Chapter3.sp"},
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
| `use_build`, `fill_from_android` | bool | tilesets |

**Defaults per kind:**

- **monster:** scale 2, pow2 canvas, top-left, ICP, filter 1, logical = content. This reproduces the Android logical box exactly for chapter 3 model 0.
- **battle_bg:** scale 3, a 650 × 398 canvas, centred, y −48, `wrap` fill, INP, filter 1.
- **picture:** scale 2, own size, container `auto`.

## Outputs (`ffd/ports/build.py`)

`plan()` converts the enabled items in order; a later item for the same target wins and is reported. One failing item does not sink the batch unless `strict`. The result is a raw overlay (OBB entry names) and a proper overlay (extracted names).

| Target | Writer | Notes |
|---|---|---|
| Android | `write_obb(plan, base_obb, out)` | the user's `main.obb` raw entries + the overlay, packed by `dict_to_obb` (one chunk per file), then **read back** and every ported entry compared. Refuses to overwrite the base |
| FFSeraph | `write_ffseraph(plan, out_dir, base_dir)` | copies the extracted folder (or writes only the changes), then each ported image as **both** `stem.dat` (raw container: logical size and filter bit kept; FFSeraph looks for `.dat` before `.png`) and `stem.png` (for other folder readers) |
| FFSmith | `bake_ffsmith(plan, base_proper, out_dir)` | `bake()` over the base proper files with the overlay on top. FFSmith currently bakes `mon*`, `fldchr*`, `mc*`, `TitleLogo` and `btlbg0_0` only |

Without an extracted folder, `AndroidBase` gives a lazily decoded proper view of the raw OBB entries (`ProperView`), so the whole OBB is never ICP-decoded up front.

## Workbench (section "Ports")

- **Port Builder.**
  - *Left:* asset browser per kind and source. The Android column names the target and marks it `new` when the base lacks it.
  - *Centre:* previews — Mobile source, converted (exactly what the port writes, with container, filter and logical size), and the Android original with its header metadata.
  - *Right:* the options above, Defaults, Add to set, Update item. A note appears for rectangle-read families (`feimg`, `sysimg`, `efcimg`).
  - *Bottom:* the port set (edit, on / off, duplicate, reorder, remove), with Open / Save / Save as.
  - The base is `Android/raw_obb` (or `$FFD_RAW_OBB`), a loaded `.obb`, or one chosen with "Base main.obb…".
- **Port Output.** "Check" converts everything and writes nothing. Then tick Android / FFSeraph / FFSmith with their paths and Build (threaded, with a log).
- The Sprite Converter (character specs, tileset builds) and Android Export moved into this section.

## CLI

```
python tools/ports.py list     --sp-dir ../Mobile/Scratchpads --obb ../Android/main.obb --kind battle_bg
python tools/ports.py template --sp-dir ../Mobile/Scratchpads --kind monster --slot "Chapter 3" -o monsters.json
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

- **Rectangle-read sheets** (`feimg` 3–4, `sysimg`, `efcimg`): whole-image replacement only. A region mapper like the character converter's is the next step.
- **Battle animations:** `btlanm` parses; `btlefc` is undecoded (M7). Converting animations to `btlanm_sp` / `btlefc_sp` is not done.
- **Maps + events, text + game data, MFi audio:** chosen as later batches.
