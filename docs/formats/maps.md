# Format: Maps

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10; chips 2026-10-19; draw order 2026-10-20; the view, backdrop, screen effects and frame 2026-10-26. Parsers: `ffd/maps/mobile.py`, `ffd/maps/android.py`, `ffd/maps/capk.py`, `ffd/maps/mc_overrides.py`; engine-state models `ffd/field/map_header.py`, `ffd/field/chips.py`, `ffd/field/draw_order.py`, `ffd/field/field_view.py`, `ffd/field/backdrop.py`, `ffd/field/screen_draw.py`, `ffd/field/field_frame.py`. Baked form: FFM4 (see `../architecture/asset_pipeline.md`).*

## Mobile map chunk (BE) — HIGH

From `parse_mobile_map_chunk`: tileset cpk entry ids at bytes 5/6, palette indices at 7/8, w×h at 9/10, BE u32 layer flags at 30..34, Shift-JIS map name, then tile data — 3 bytes/tile when both layers active, 2 bytes/tile single-layer. Maps pack into `mpk*.dat`; per-pack index optional in boot_data (`parse_mpk_index_mobile`), else a forward-walking heuristic scan (`scan_mobile_mpk_chunks`) — MEDIUM for index-less packs. Event scripts live in the chunk tail.

**Jar-exact layout (2026-10-05, HIGH, `ffd/mobile/maps.py`, JVM oracle `maps`).** Byte 0 is `s32` = the NPC section − 4 (stored explicitly). Byte 4: map name shown. Bytes 11..29: BGM s16, flags s32, scroll and entry defaults. A record with no tile-layer flag carries **no tile bytes**; one layer reads u8 or s16 by the number of tilesets present. The attribute layers are `h × (w/2+1)` nibble bytes. The "trigger" records are the **encounter areas** (GetReference target 18). The map directory is boot §9, and the loader accepts ids in §18's range. Full table and Android deltas: `mobile_runtime.md` §5.1. The legacy parsers (`maps/mobile.py`, `events/mobile.py`) now follow the jar and agree on all 522 retail records.

## Android map pack — HIGH

`mpkh*.dat` = index (per-map id/offset/size, `parse_mpkh_index`); `mpk*.dat` = chunks. Map key convention: `g{group}_p{pack}_m{id}` (group = story bank 0–15).

## Android map chunk — engine-accurate streaming parse

**ARM 2026-09-30:** the engine-state model `ffd/field/map_header.py` (`load_map_info`) is verified against the original `LoadMapInfo` / `LoadEncountData` under emulation — `tools/event_oracle.py` family `mapinfo` (the whole FieldClass compared byte for byte; 200 vectors `tests/fixtures/field_mapinfo_vectors.json`; 6 mutants caught) and **all 1 679 retail map headers** (`python tools/event_oracle.py retail-headers`, 0 differences). Corrections to the walk below: the three layer booleans are, in stream order, *has tiles* (record byte 0), *has the attribute plane* (byte 2, stored at +0x20) and *has a second plane* (byte 1, +0x18) — the planes follow the tiles in the order second, attribute; the 4 remaining layer bytes are two numbers (record words +8, +0xc) and **the layer's wrap flags** (bytes 3 = x, 4 = y; retail: 747 layers wrap x, 268 wrap y); the colour is BE AARRGGBB; the far layer passes both its bytes to `LoadFar`; `LoadMapInfo` also sets bytes FC+0xdc33..+0xdc36 = 0, 0, 0, 1 — **byte +0xdc35 (no event starts) is cleared by every map load**; encounter areas are stored as **inclusive clamped rectangles** (x1 = min(x, W−1), x2 = min(max(x1 + w − 1, 0), W−1), same for y) with a **signed** set id. Full table in the module docstring.

`parse_android_map_engine` is a line-by-line port of `FieldClass::LoadMapInfo` (caller skips a 4-byte size prefix; streaming `RomRead*` BE readers). Decoded walk (all HIGH, each field cited to libjniproxy line ranges in the source docstring):

```
u8 discard; u8 bool; i16 (this[0x5b4]); i16 width; i16 height; i16; i32 color
7×u8: field_bgm, battle_bgm, battle_bg, battle_bg_water, battle_bg_variant (+0xadc),
     battle_bg_water_variant (+0xae4), encount_ratio            (variants: "Chips" below)
u8 n_layers
per layer (7B header): has_tile, flag_b, flag_a, +4 bytes
per layer with has_tile: w*h*2 tile words; +w*h if flag_a; +w*h if flag_b
spawn: u8 layer, i16 x, i16 y, u8 dir          (FieldClass+0xdc48..54)
i8 mc_id_slot0, u8 variant_slot0; i8 mc_id_slot1, u8 variant_slot1
has_far u8 + 2 params; has_BG u8 + 2 params + 2×i16   (LoadFar/LoadBGLayerAnime consume 0 stream bytes)
u8 overhead_threshold                          (FieldClass+0xdc2c; layers > threshold sort above weight-1 charas: "Draw order")
3 × u8 bools: +0xdc30 teleport allowed, +0xdc31 terrain battle backgrounds,
     +0xdc32 camera clamped to the map           (decoded 2026-10-19, "Chips" below)
u8 n_encount; n × 7-byte areas: u16BE formation-set id, u8 rate, u8 x, y, w, h
                                               (LoadEncountData c:119075; decoded 2026-06-10)
```

**Tile word semantics (HIGH, ARM 2026-10-19):** a tile word is a **chip id** — high byte = the **sheet slot** (0 / 1), low byte = the chip on that sheet (`ChipIDToImageID` / `ChipIDToInnerChipID`). The high byte is not a palette variant: the variant is per slot, in the header. The old `(hb<<1)|variant` reading was incorrect. Details and census: "Chips" below.

**Sheet selection (HIGH, 2026-10-19 — was MEDIUM "73 % strict").** The engine's choice is fully determined by the header slots and the high byte; no map needs an override. The old 27 % "tail" compared the slot-0 sheet alone against annotations made before the two-slot rule was known. In `mc_overrides.json` the only entries not derived from the engine parse are the 15 tile-less `m10000` records (the global-event packs, both slots −1). Rendering resolution chain, unchanged: engine parse → `by_map` user_confirmed override → `by_group["0x{chunk18}_{chunk5}"]` bucket default → mc0_0 (`mc_overrides.py:lookup_primary_mc`); the later steps only matter for those 15 records.

**Spawn x/y in the §1 scenario table are vestigial** — never read by the engine; `SetMapChange` layer = −1 consumes the map-header default instead (HIGH, RE'd 0.7.25).

## Chips (Android) — HIGH (ARM, 2026-10-19)

Reference model `ffd/field/chips.py`; vector replay `ffd/field/chip_vectors.py`. Evidence:
`tools/chip_oracle.py` runs the original routines under emulation on synthetic FieldClass
states — `LoadChipAttribute`, `LoadChipImage`, `CreateMiniMapImage` and 25 lookups
(`GetChipIDOfPosition`, `GetChipAttributeInfo*`, `GetFloorAttributeOfPosition` / `OfChara`,
`GetFieldAttributeOfPosition`, `GetLayerOfPosition`, `GetCurrentChipAnime*`,
`IsCurrentChip(Palette)Anime*`, `GetClearChipID`, `GetUpdateChipIDOfPosition`,
`GetUpdateChipID`, …). 1 220 vectors in `tests/fixtures/field_chips_vectors.json`, including
every position routine with exactly one of layer / x / y just outside. Every retail `capk.dat`
record also goes through the original loader (`python tools/chip_oracle.py retail --capk …`:
80 sections, 20 480 records, 0 differences). Mutation check
(`tools/mutation_check.py run --module ffd.field.chips --corpus … --replay
ffd.field.chip_vectors`): 346 mutants, 303 killed. All 43 survivors are equivalent: 23 are
`ChipWorld` constructor defaults that replay never uses; the other 20 are a quotient used
only when its divisor is 0, the sign of 0, the chip read when the override is already 1, the
W/H ≥ 0 guards (maps are ≥ 1 × 1), a palette class ≥ the colour count (the original reads past
its palette) and the B slice.

### Two sheets per map

The header's two (s8 mc id, u8 variant) pairs go to `LoadChipImage(slot, mc, variant)`:
texture 0x6c + slot from `mc{mc}_{variant}.dat`, or `mc{mc}_0.dat` when that file is missing,
then the interpolation filter 0x2600 / 0x2600 (GL_NEAREST). mc −1 marks an unused slot (it
prints `chipID=%d/-1 not-use`). A pair equal to the slot's current one, with the slot's dirty
word +0xc clear, is kept (`… recycle`). Slot words: FieldClass+0xdab0 + 0x10·slot = mc,
variant, +8 unused here, dirty.

Retail census (1 679 maps): 1 039 load two sheets, 625 one, 15 none (the `m10000` packs).
3 845 172 tile cells: 3 497 352 on slot 0, 347 820 on slot 1, no other high byte. All 998 maps
with slot-1 cells load a slot-1 sheet. The 2 703 loads use 77 sheets / 141 (mc, variant)
pairs, and every one finds its variant file, so the `_0` fallback never fires in retail.

### Chip records (`capk.dat`)

LE u32 at 0 = the section count (80; the loader never reads it); the section of mc *n* is at
LE u32 `4 + 4n` (the entry after the last = the file size); BE u16 count (retail: 256 in
every section); 7-byte records = BE u32 **A** + BE u24 **B**; then 2 trailer bytes.
`LoadChipAttribute(capk, slot, mc)` writes record *k* of the section into the slot's chip *k*
(FieldClass+0xdaf0 → 2 slot tables → 256 pointers → eleven s32 words, 0x2c bytes); chips past
the count keep their old contents:

| word | from | meaning (reader) | retail |
|---|---|---|---|
| 0 | slot << 8 \| k | the chip's own id, the animation base | — |
| 1 | A & 0xff | pass bits (`CheckMovePass`; low nibble = the 4 directions) | only the low nibble is ever set |
| 2 | B & 0x7fffff | **flags** (table below), unless the cell's attribute plane overrides them | bits 0x1 (6 362 chips), 0x20 (55), 0x100 (1 199), 0x400 (246) |
| 3 | A >> 8 & 1 | animated | 1 136 |
| 4 | A >> 9 & 3 | animation type: 0 loop, 1 ping-pong, 2–3 frame 0 | 88 ping-pong |
| 5 | A >> 11 & 15 | frame count | 3 on every animated chip (and 2 others) |
| 6 | A >> 15 & 7 | speed: index into `field_constant.dat` 0x91.. (frames per step) | 1–3 |
| 7 | A >> 18 & 63 | **terrain battle background** (event 262, below) | 1 (22), 8 (36), 12 (39), 15 (203), 18 (47, all mc63) |
| 8 | A >> 24 & 15 | its variant; 15 = the map's own (+0xadc) | 15 on every chip with a terrain, and on 241 others |
| 9 | A >> 28 (unsigned) | minimap colour class (`field_constant` 0xb8 + class) | 0–5 |
| 10 | B >> 23 | palette animation (`IsCurrentChipPaletteAnime*`; no caller found; on Mobile the map loader gives a sheet with such a chip a palette rotation, `mobile_graphics.md` §9.9) | never set (Android and all six Mobile scratchpads) |

Trailer bytes (b0, b1) → FieldClass+0xdad0 + 0x10·slot = b0, b1 & 31, b1 >> 5 & 3, count;
nothing reads them (retail: (0, 64) 77×, (0, 32) 3×).

### Cell flags

A cell's flags are `s_AttributeEffectToFlags[plane byte]` when its layer has the attribute
plane (layer byte 2; the plane at +0x20) and that value is non-zero; otherwise the chip's
word 2. Outside the map or the layers they are 1. The table (19 entries) is
0, 1, 2, 8, 4, 0x40, 0x80, 0x10, 0x20, 0x500, 0x100, 0x200, 0, 0, 0x400, 0, 0x800, 0x1000,
0x2000. A larger plane byte reads past the table: retail value 158 (175 cells) gives 0.

| bit | reader | meaning |
|---|---|---|
| 0x1 | `CheckMovePass` | blocked |
| 0x2 | `CheckMovePass` | passable whatever the pass bits; leaving it is allowed on any side |
| 0x4 / 0x8 / 0x800 | `GetLayerOfPosition` (each move) | a chara standing here moves to layer 0 / 1 / 2 |
| 0x10 | `IsDamagedFloor` | damage floor (`ffd/field/hazards.py`) |
| 0x20 | `SelectedEvent` / `IsSelectedEvent` | counter: talk to the event one cell further |
| 0x40 | `SortIndexOfChara` / `DrawChara` | the chara is not drawn |
| 0x80 | `SortIndexOfChara` | draw weight 4: above overhead layer 1 ("Draw order") |
| 0x1000 | `SortIndexOfChara` | draw weight 7: above overhead layer 2 (wins over 0x80) |
| 0x2000 | `SortIndexOfChara` | draw weight 1 (overrides the per-layer weight of layout mode 1) |
| 0x100 | `DrawChara` | wading: a grounded chara's lowest 16 px drawn at half alpha |
| 0x200 | `CheckMovePass` | blocked for everyone but the player |
| 0x400 | event 262 | water: the map's water battle background |

Retail planes (784 maps have one; none has the second plane): value 1 → 0x1 (25 213 cells),
2 → 0x2 (3 103), 3 → 0x8 (713), 4 → 0x4 (723), 5 → 0x40 (360), 6 → 0x80 (26 938),
**7 → 0x10 (64 cells: 32 each on layer 0 of g6 m1504 and g6 m1514 — the game's only damage
floors; no chip record sets 0x10)**, 8 → 0x20 (139), 9 → 0x500 (548), 11 → 0x200 (754),
12 → 0 (6), 16 → 0x800 (4), 17 → 0x1000 (476), 158 → 0 (175). Retail scripts read the flags
through `GetReferenceMapPosition` type 3 (event 262: & 0x400; event 270: & 0x800).

### Animation and the drawn chip

t = field frame counter (FieldClass+0xc34) / `field_constant[0x91 + speed]` (C division;
speed byte 0 → t = 0); loop: t mod n; ping-pong: m − |t mod 2m − m| with m = n − 1; the drawn
id = word 0 + that. `GetUpdateChipIDOfPosition(layer, x, y)`: inside the map, the cell's chip
(its animated id when word 3 = 1; 0 for a layer index ≥ the count); outside, the clear chip
(FieldClass+0xdc20, also animated; 0 → 0xfffffffe) on layer 0, else 0xfffffffe.
`GetUpdateChipID(layer, x, y, px, py)` adds the pixel offsets as floor(p / 32) cells and wraps
each axis whose layer flag (record byte 3 / 4) is set: c = W + c − ((W + c) / W)·W.

### Minimap

`CreateMiniMapImage` returns texture 0x6e: rebuilt at the map's size, wrap mode 0x2901 (repeat)
on each axis layer 0 wraps, else 0x812f (clamp); pixels for max(map, texture) size, cell (x mod
W, y mod H) of layer 0 (chip 0 without tiles) → colour `field_constant[0xb8 + word 9]` of the
palette `field_constant` 0xab (count), 0xac + 3k (RGB); colour 0 has alpha 0, the others 255.
`LoadMiniMap` keeps its id at FC+0xfa9c; its only callers are the map load (`SceneMain`) and
the view switch (`UpdateViewMode`), so cells a script changes in between keep their old colour
(Mobile too: §"Mobile" below).

**The drawing — HIGH (ARM, 2026-11-03; `ffd/field/minimap.py`, `tools/minimap_oracle.py`).**
`DrawMiniMap` (in `DrawMainProcess`, after the timer) draws when the map has FC+0xdc33 and the
config GameClass +0x1a15c is on. A 60-cell view, 2 px a cell, at (6, 6) — or (514, 0x34) when
`g_FiledMiniMapPosition` is set — plus half of what the map lacks of 60 on each axis:

* **The view** (`MoveMiniMap`, FC+0xfa2c..+0xfa38 = x0, y0, x1, y1): 30 cells each side of the
  chara the camera looks at (FC+0x9d78), or 0..W on an axis under 60 cells that does not loop
  (`IsLayerLoopXEnable(0)` / `Y`: layer 0's record bytes 3 / 4). `GetMiniMapDistanceX` / `Y`
  give a cell's place in it — across the wrap on a looping axis — and `IsValidMiniMapRange(x,
  y, w, h)` whether a w × h block shows.
* **The floor** (`DrawMiniMapOfFloor`): a black 120 × 120 backing at 0.7 of the opacity (FC+0xfa28,
  percent; `InitMiniMap` 62; the float product truncated), then the texture as four rectangles
  (`GetMiniMapFloorPositions`, FC+0xfa3c, 6 ints each: x, y, w, h, u, v): (0, 0, w1, h1, u1, v1),
  (w1, 0, w2, h1, 0, v1), (0, h1, w1, h2, u1, 0), (w1, h1, w2, h2, 0, 0) — w1 the columns before
  the wrap (−x0 for a view starting left of 0; x1 − x0 − x1 mod W past the right edge), w2 the
  rest, u1 = x0 (+ W when negative); the parts past a non-looping edge get no size
  (`SetMiniMapFloorPositionOutRangeFaceLB` / `RB` for the lower two). Each is a `DrawImage` at
  2 px a cell in the opacity. The function `_MALLOC`s its array of four pointers every frame and
  nothing frees it.
* **The marks** (`DrawMiniMapOfPoint(colour, x, y, w, h)`): a fill from one cell before (x, y) to
  (x + w, y + h), clamped to the view, in `field_constant` colour 0xbf + 3·colour (RGB) at the
  opacity — so a 1 × 1 mark is 4 × 4 px. `DrawMiniMapOfEvent`: every appearing event
  (`CheckEventAppear`) with a colour (record +0x2f) at its cell (`GetEventPosition`; its +4 × +5
  cells when +7 is set); then, three frames in four of eight (FC+0xc24 >> 3, mod 4 < 3), the five
  marks of `field_constant` +0x128..+0x12c (flag 0x126 + k on, the event chara 0x127 + k shown
  and in view while the player has flag 0x800, colour 0x12d + k) — not the one the variable
  +0x30 names while flag +0x125 is on. Last the player (colour 1) when its chara has flag 0x800.

Verification: 5 families (`range`, `floor`, `point`, `event`, `draw`) on synthetic FieldClass
worlds — map sizes 0..255, the loop flags, 64 charas, events, `field_constant` — 300 cases a
family, 0 mismatches; `tests/fixtures/minimap_vectors.json` (210 vectors,
`fforacle.field.minimap/1`). `CheckEventAppear`, `GetEventPosition`, `IsFlagEnabled`,
`GetReferenceVariable`, `GetCharaOfEventID` and `GetTexture` are injected; the fills go through
`GameClass::FillRect` natively, the image is a recorded `DrawImage`. Mutation against the
fixture: 410 / 446 (the survivors: the float helpers' saturation, `max(·, 0)` → `max(·, 1)` under
a `>> 1`, layer records past layer 0, the blink's rounding of negative frames).

**Mobile — HIGH (JVM, 2026-11-03; `ffd/mobile/minimap.py`).** The ancestor, at 1 px a cell in an
80-cell view at (152, 232) (plus half of what the map lacks of 80), drawn by `method_197` when the
map has flag 512 and `j.field_978` is on: a black 80 × 80 fill at the full opacity (`field_423`,
percent = `field_constant[168]` · 100 / 255), the picture as the same four rectangles
(`field_425`, rewritten every frame; map flags 16777216 / 67108864 the X / Y wrap), the events'
marks (`method_446` appearance, colour byte 47, `method_452` place, the size bytes 4 / 5 with
byte 7) and the player's (`field_330` flag 2048) — `method_527`: the same one-cell-before block,
colours from `field_constant` 184 + 3·colour. No blinking marks. The view `field_424` moves only
in the 3D branch of `method_180` (the world map); on a 2D map it keeps what it had. The picture
(`method_498`, palette slot 61) is an 8-bit BMP built at the map load: palette `field_constant`
[170] entries from 171 (written as blue, green, red), cell (x, y) of layer 0 → index
`field_constant[177 + class]`, index 0 transparent. Verified on the jar (`tools/mobile_screen_oracle.py`
part `minimap`): the picture on random palettes and classes, the view on the world map, and
`method_197` whole with the mini-map on (random views, opacities, wrap flags, event colours and
sizes) on 2D, far-backdrop and world maps — 564 cases, 0 mismatches; synthetic vectors
`tests/fixtures/mobile_minimap_vectors.json` (427, `fforacle.mobile.minimap/1`: pictures, draws,
views); mutation 363 / 402.

### Terrain battle backgrounds and the header bytes

Common event 262 (map 10000, the encounter event) picks the battle background into bank-2
variables 1 / 2 (background id / variant: `battle_resolution.md` §8.20): the map's own
(`GetReferenceMap` 0.2 / 0.7 = +0xad8 / +0xadc); the water pair (0.3 / 0.8 = +0xae0 / +0xae4)
when the floor flags under the player have 0x400; and on maps with **+0xdc31**
(`GetReferenceMap` 1.0) the layer-0 chip under the player decides: word 7 / word 8
(`GetReferenceMapPosition` types 4 / 5), variant 15 → the map's +0xadc. Retail: 57 maps set
+0xdc31 (37 of them load sheets 0 + 1); on their layer 0, 234 201 cells have terrain 0, then
15 (218 577), 8 (13 601), 18 (8 165), 12 (4 499), 1 (493).

The other header booleans: **+0xdc30** gates `IsTeleportEnabled` (848 maps); **+0xdc31**
also hides the Save menu entry while the VM byte +0xdc36 is set (`IsSaveMenuEnabled` /
`IsSaveMenuVisible`; every map load sets +0xdc36 = 1, scripts write it as a variable);
**+0xdc32** makes `GetScrollPos*` clamp the camera to the map, centred when the map is
narrower than the screen (2 maps). `GetMapData` and `MoveScript` also read all three.

## Draw order (Android) — HIGH (ARM, 2026-10-20)

Reference model `ffd/field/draw_order.py`. Evidence: `tools/draworder_oracle.py` runs the
original `FieldClass::SortIndexOfChara` (with `GameClass::IndexSort`, `IsShakeTargetOfChara`,
`MtxGraphics3D::UnProjectRatio`, `vector4::Mul`) and `DrawMapAll` under emulation on synthetic
FieldClass states in both view modes: 410 vectors in `tests/fixtures/draw_order_vectors.json`
(families `indexsort`, `unproject`, `sort2d`, `sort3d`, `drawall`; edges: all 324 slots used, an
empty field, all keys equal, draw orders past the empty key, 0 / 0 ratios, a 0-wide map, shake
indices at the mask-word boundaries). Mutation check (`--module ffd.field.draw_order --replay
ffd.field.draw_order`): 223 mutants, 180 killed; the 43 survivors are equivalent — 35 `Scene` /
`Chara` constructor defaults replay never uses, the replay comparison, a quotient whose divisor
is 0 (multiplied by that 0), the sign tests of a remainder whose divisor is always ≥ 32 or whose
dividend is 0, `DrawMapAll`'s layer guard (the sort only lists layers that pass it) and two
infinite operands (non-finite matrix values are outside the contract).

`DrawMapAll` (each field frame) asks `SortIndexOfChara` for a list of up to **324 entries**
(0x144 = 256 effects + 4 layers + 64 charas), sorts it by key and draws in that order.

| entry | index word | key (signed 32-bit, ascending) |
|---|---|---|
| field effect *i* (`MtxEfcCtrl` at FieldClass+0xdc60 + 8·i, *i* < +0xe460) | `0x4000000 \| i` | `draw_order << 16`, `\| 0xffff` unless 3D view mode (+0xaf0 = 1); draw order = the controller's +0x11c (`effects.md` §3.1) |
| layer *l* of *n* with tiles (layer byte 0) | `0x2000000 \| l` | `l − n`, plus `l · 0x30000` when *l* > the overhead threshold (+0xdc2c, header byte) |
| chara *c* (FC+0xc68 + 200·c), shown (+0x48 has 0x400 and 0x800), cell flags without 0x40 | `0x1000000 \| c` | depth + weight · 0x10000 |
| unused | −1 | 0x0fffffff |

**Chara depth.** 2D (view mode 0): pixel y (+0x58) + 16, plus the shake's y offset (+0xda8c)
when the chara shakes, plus `field_constant[0x52 + prio]` (signed byte; prio = +0x28, the table
`Get3DCharaPriority` also reads). 3D (view mode 1): the screen point is unprojected — x = +0x34 +
pixel x (+0x54) (+ shake x +0xda88), minus the layer's scroll x (`*(FC+0xdba8) + 0x30·layer`,
read even for layer −1) and `(int)` camera x (+0xfc14); on a layer that wraps in x (byte 3) it is
instead `((x − scroll) + W·32) % (W·32) − camera` (C remainder; a 0-wide map leaves the value
unwrapped). y likewise from +0x58 + 16 (shake +0xda8c, byte 4, H·32, +0xfc18), then + +0x38. The
pair (as floats) times the zoom (+0xdbb8, two floats) and z = −height (+0x14) go through
`MtxGraphics3D::UnProjectRatio`: (x, y, z, 1) times the matrices at MtxGraphics3D+0x1c and +0x5c
(`vector4::Mul`: `out[k] = fma(M[12+k], w, fma(M[8+k], z, fma(M[k], x, M[4+k]·y)))`, fused
binary32). r = out.z / out.w; **a chara with r < 0 or r > 1 is not drawn** (NaN, from 0 / 0,
is — as depth 0). Depth = `field_constant[0x52 + prio]` + `(int)((1 − r)·4096)` + layer.

**Shaking**: FieldClass+0xda78 bit 1 (shake everything), or the chara's bit in the shake mask
(`IsShakeTargetOfChara`: word FC+0xdaa4 + 4·(index / 32), C division; bit index & 31; index =
+0x50; a negative index reads the words before the mask).

**Weight** from the chara's cell flags (`GetFloorAttributeOfChara`; 1 outside the map):
0x1000 → 7, else 0x80 → 4, else 0x2000 → 1, else `3·layer + 1` when GameClass+8 = 1 (the mode
battle calls the wide layout), else 1. What this means for depths in 0..0xffff: layers at or
below the threshold (negative keys) are under every chara; overhead layer *l* (key
`l · 0x30001 − n`) is under a chara of weight *w* exactly when *w* ≥ 3·l — weight 1 stays under
every overhead layer from 1 up, 4 is above overhead layer 1, 7 above layer 2, and in layout mode 1
a chara is above the overhead layer it stands on but under the next. An effect of draw order *k*
is, in 2D (key `k · 0x10000 + 0xffff`), above the charas of weight ≤ *k* and under weight *k* + 1;
in 3D (key `k · 0x10000`) under the weight-*k* charas with a positive depth. A negative depth
(a low pixel y plus a negative priority byte) can move a chara under the layer or effect its
weight would put it above.

**Sort** (`GameClass::IndexSort(keys, 324, indices, ascending)`): an exchange sort over all 324
slots — for i < j it swaps when `keys[i] >= keys[j]` (descending: `keys[i] < keys[j]`), so **equal
keys swap and the order among ties is not the fill order** (e.g. keys 5, 5, 3 → entries 3, 2, 1).

**Dispatch** (`DrawMapAll`): `SetDepthTest(false)`, then the entry: effect →
`MtxEfcCtrl::Draw(ctrl, g3d, FieldClass+0xdbd0)`; layer → `DrawMapChips(l, scroll +0x28,
scroll +0x2c)` when *l* < the layer count and it has tiles; chara → `DrawChara(chara, matrix)`;
stop at the first −1; one more `SetDepthTest(false)` at the end. **Keys above 0x0fffffff sort
behind the empty slots and are never drawn** (an effect with draw order ≥ 0x1000; in 2D, order
0x0fff ties with the empty key and may or may not be reached).

## Drawing a layer (Android) — HIGH (ARM, 2026-10-20)

Reference model `ffd/field/map_draw.py` (`draw_map_chips`), on top of `ffd/images/graphics3d.py`
(`Primitive`, `draw_primitive`, `unproject`, `unproject_ratio`, `project`,
`set_interpolate_filter`). Evidence: `tools/mapdraw_oracle.py` runs the original
`FieldClass::DrawMapChips` with `GetUpdateChipIDOfPosition` (and the chip routines it calls),
`MtxGraphics3D::UnProject` / `UnProjectRatio` / `Project`, `vector4::Mul`,
`GetDestinationHeight`, `BindTexture`, `MtxTexture::SetInterpolateFilter`, the `MtxPrimitive`
routines and `DrawPrimitive` natively, every `gl*` import logged (`tools/gl_oracle.py`'s
recorders): 350 vectors in `tests/fixtures/map_draw_vectors.json` (families `prim`, `proj`,
`chips2d`, `chips3d`; edges: 1×1 and 2×2 maps, wrapping layers, a mirrored zoom, a 64-px window,
a row of exactly 256 cells, textures without a GL name, primitives filled past their capacity).
Every retail map (`retail --obb`, diff only): all 1 679 maps, each tiled layer at the
top-left, the centre and the bottom-right in 2D with two frame counters and once through a 3D
camera — 23 408 layer draws, 3 715 728 quads, 0 differences. Mutation check (`--module
ffd.field.map_draw --replay ffd.field.map_draw`): 188 mutants, 171 killed; the 17 survivors are equivalent — constructor defaults, the replay
comparison, the sign tests of a C remainder whose divisor is 0 or whose dividend is 0, the
row-range test that `used[0]` already implies, the clear-chip id (its sheet is negative either
way) and op slices past the end of the op. The new `graphics3d` routines: 81 mutants, 81 killed.

`DrawMapAll` calls `DrawMapChips(gfx, layer, sx, sy)` for each tiled layer in the draw order,
with the layer's scroll words +0x28 / +0x2c as (sx, sy) ("Draw order"). A layer is drawn whole:
**there is no ground / overhead split per chip** — a layer's place among the charas and effects
is its draw-order key.

1. **Two primitives per layer**, one per sheet slot: `*(FieldClass+0xdbb0) + 0xc0·layer` (slot
   0) and `+ 0x60` (slot 1), set up by `FieldSceneInit` as `GL_TRIANGLES` with texcoords and room
   for 3 276 vertices. The counts are reset and the textures 0x6c / 0x6d attached; 1 / width and
   1 / height of each texture's **physical** size are kept. A texture with a GL name is bound and
   its filter set (both min and mag): `GL_NEAREST` when its draw-nearest flag (+0x64,
   `sprites.md`) is set **and** the field is in 3D view mode (+0xaf0 = 1), else `GL_LINEAR`.
2. **Rows.** py = camera y (+0xfc18) + sy; rows r from `trunc((py − (H/2 + 96)) / 32)` up to (not
   including) `trunc((py + H/2 + 32) / 32)`, H = FieldClass+0x10 (binary32 throughout). Per row,
   y0 = 32·r − py and y1 = y0 + 32 go through `UnProject` (below) to window coordinates; the row is
   skipped when the window y of (0, y0, 0) is below 0 or that of (0, y1, 0) is above
   `GetDestinationHeight` (the view height, `*(gfx+8) + 4`). In 2D at zoom 1 that keeps the rows
   with −H/2 − 32 ≤ y0 ≤ H/2: **one row of margin on each side**.
3. **Columns.** The window points (0, y) and (W, y) of the row's top (W = FieldClass+0xc) are
   taken back to map space with `Project` through the three inverses `DrawMapField` stores
   (FieldClass+0xf8cc viewport, +0xf90c projection, +0xf94c modelview) and the clip-space
   `UnProjectRatio(0, y0, 0)`; with px = camera x (+0xfc14) + sx, columns run from
   c0 = `trunc((px + left − 32) / 32)` to c1 = `trunc((px + right + 32) / 32)` inclusive (none
   when c0 > c1). A row wider than 256 cells overflows the routine's stack arrays (the model
   refuses it; in 2D a 640-px window gets there below a zoom of about 1/12.6).
4. **Cells**: `GetUpdateChipIDOfPosition(layer, x, y)` ("Chips"), x = c0 … c1; on a layer that
   wraps (record bytes 3 / 4), x = (c0 + W + k) mod W and y = (H + r) mod H (C remainder; W, H in
   cells). 0 and the clear-chip answer 0xfffffffe draw nothing; else sheet = id >> 8 (negative:
   nothing), sheet column = id & 15, sheet row = id >> 4 & 15.
5. **Runs.** Neighbouring cells on the same sheet and sheet row whose columns count up by one make
   one quad: two triangles, 6 vertices (xL, y0) (xR, y0) (xL, y1) (xR, y0) (xR, y1) (xL, y1), z 0,
   xL = 32·c − px, xR = xL + 32·n (fused). Texcoords **half a texel inside** the run:
   u = (32·col + 0.5) / pw … (32·(col + n) − 0.5) / pw, v = (32·row + 0.5) / ph …
   (32·row + 31.5) / ph.
6. `DrawPrimitive` for slot 0 (when a row range existed and it got a quad), then slot 1 (when it
   got a quad).

**Filtering.** Every retail map sheet carries the draw-nearest flag, so in 2D (view mode 0) the
map is drawn **`GL_LINEAR`** — the `GL_NEAREST` that `LoadChipImage` sets is replaced on the first
frame — and in 3D `GL_NEAREST`. Because of the half-texel inset a run of n cells spans texels
0.5 … 32n − 0.5 (32n − 1 texels over 32n map pixels; the inset sits at the run's two ends, not
between merged cells): at 1:1 `GL_NEAREST` still gives pixel x texel x exactly, while
`GL_LINEAR` mixes each pixel with its neighbour (about 50 % next to the run's ends, nothing at
its middle — 48 % / under 2 % for a single cell) and never samples outside the run.

**On the screen** (machine code read, not run). `MainScene::Paint` sets the viewport with
`MainScene::SetViewPort`: s = `MATH_MINF`(destination width / 640, destination height / 384) —
binary32, **not rounded to an integer** —, viewport (trunc((W<sub>d</sub> − 640·s) / 2),
trunc((H<sub>d</sub> − 384·s) / 2), trunc(640·s), trunc(384·s)), then `Set2DModeMatrix(640, 384)`
and the scene drawn straight into it (the only render-target path, `SetDestination(MtxTexture)`,
has no caller); then the full-screen viewport for the four border images, `Flush`, `SwapBuffer`.
So one map pixel is s device pixels — 2.8125 on a 1920 × 1080 screen, 1.875 on 1280 × 720 — and
only a screen whose s is an integer (1920 × 1152, say) scales evenly. Even then, with
`GL_NEAREST` (3D mode, or a nearest-filter patch) the inset makes a single cell's texels uneven:
at 2× the edge texels are 1 px wide, texels 8 and 23 3 px, the rest 2; at 3× the edges 2 px,
texels 10 and 21 4 px, the rest 3; at 4× the edges 2 px, texels 4, 12, 19 and 27 5 px, the rest
4 (rows likewise; a longer run spreads the same two missing half-texels over 32n − 1 texels).

**`DrawPrimitive`** (`MtxPrimitive`, 0x60 bytes: texture +0, GL mode +8, flags +0x10 — bit 0
texcoords, 1 colours, 2 normals —, counts +0x14 vertices / +0x18 texcoords / +0x1c colours /
+0x20 normals, arrays +0x28 / +0x38 / +0x40 / +0x30, capacity +0x48, colour +0x4c; `Vertex3f`,
`TexCoord2f`, `Color4d` (bytes) and `Normal3f` past the capacity are dropped; `InitPrimitiveCount`
zeroes the counts): with a texture, `glEnable(GL_TEXTURE_2D)` and `BindTexture(texture, colour)`
(`effects.md` §4.2); the vertex array (3 floats); per flag the colour (4 unsigned bytes),
texcoord (2 floats) and normal arrays, each disabled when its flag is clear;
`glDrawArrays(mode, 0, the smallest count in use)`; then the colour, texcoord and normal arrays
disabled, `glDisable(GL_TEXTURE_2D)` and the env mode back to `GL_MODULATE`.

**Projection helpers** (fused binary32; `vector4::Mul` as in "Draw order"):
`UnProject(v)` = (x, y, z, 1) × modelview (MtxGraphics3D+0x1c) × projection (+0x5c) = (a, b, c, d),
then (h<sub>x</sub> + h<sub>x</sub>·a/d, h<sub>y</sub> + h<sub>y</sub>·b/d, c/d) with
h = `(int)(viewport / 2)` per axis (the two floats at +0x4c8); `UnProjectRatio(v)` = (a, b, c, d);
`Project(p, v4, m1, m2, m3)` = ((p.x, p.y, 0, 1) × m1)·v4.w for x and y, then (x, y, v4.z, v4.w)
× m2 × m3 (the MtxGraphics3D argument is unused).

## Drawing a chara (Android) — HIGH (ARM, 2026-10-20)

Reference model `ffd/field/chara_draw.py` (`draw_chara`), on top of `ffd/field/draw_order.py`
(the screen point), `ffd/effects/anime.py` (`MtxAnmCtrl::Draw`) and `ffd/images/graphics3d.py`
(`unproject_ratio1`, `set_scissor`, `reset_scissor`). Evidence: `tools/charadraw_oracle.py` runs
both original `FieldClass::DrawChara` routines with `MtxAnmData::GetAnimeRect`,
`IsShakeTargetOfChara`, `MtxAnmCtrl::Draw` → `MtxAnmData::Draw`, every `MtxGraphics3D` routine they
reach, `MtxTexture::SetInterpolateFilter` and the vector copies natively, every `gl*` import logged:
420 vectors in `tests/fixtures/chara_draw_vectors.json` (families `unproj1`, `scissor`, `chara2d`,
`chara3d`; edges: charas exactly on the four cull boundaries, across the wrap seam — partly and
fully off the screen, exactly at the seam test's limit, shaking —, wading with the water line
above the window, texture lists longer and shorter than their count, zoom vectors with x ≠ y).
Retail (`retail --obb`, diff only): every animation of `field_anm.dat` (63 records, 455
animations; 2D at three points and three times, with and without shadow and wading, on a
640 × 384 and a letterboxed 1920 × 1080 screen, and once in 3D: 4 550 draws), and a chara on up to
24 hidden or wading cells and 4 random cells of each of the 1 679 maps (15 934 draws) —
0 differences. Mutation check (`--module ffd.field.chara_draw --replay ffd.field.chara_draw`): 189
mutants, 176 killed; the 13 survivors are equivalent — constructor and lookup defaults, the
replay comparison, an unreachable return, the half-alpha rounding at 0, and the seam test's
left-side clause (the retry never moves a box right, so a box off the left side stays culled).
The three new `graphics3d` routines: 14 mutants, 14 killed.

`DrawMapAll` and `DrawEncountEffect` call `DrawChara(gfx, chara, matrix)`; it computes the screen
point and calls the inner `DrawChara(gfx, chara, x, y, ·, alpha, wading, matrix)` (its fifth
argument is never set or read). Chara fields: +4 (−1 = not drawn), +8 layer, +0xc / +0x10 cell,
+0x14 height, +0x34 / +0x38 offsets, +0x48 flags, +0x50 index, +0x54 / +0x58 pixel position,
+0x6c alpha level. Its controller is the `MtxAnmCtrl` at FieldClass+0x3e68 + 0xf0·index, its
shadow's at +0x9d80 + 0xf0·index.

1. **Size**: `GetAnimeRect` of the controller's record for its animation (+0x84, not the
   override +0x8c); only w and h are used. An animation with no drawable part (w = −∞) is always
   culled.
2. **Screen point** as in "Draw order": x = +0x34 + +0x54 (+ shake x), y = +0x58 + 16 (+ shake y),
   each minus the layer's scroll and `(int)` camera, or wrapped by the map size on a layer that
   wraps in that axis.
3. **Wrap seam** (a layer wrapping in x): when the box is off the screen (x + w/2 < −W or
   x − w/2 > W, W = FieldClass+0xc) the routine also tries `wrap(x₀ + w) − camera − w`
   (x₀ the unwrapped +0x34 + +0x54 + shake, with the scroll) and keeps it unless that is still
   past the right side — so a box reaching across the seam on the right is drawn one map width
   further left.
4. **Cull**: not drawn when x + w/2 < −W, x − w/2 > W, y + h/2 < −H or y − h/2 > H (H =
   FieldClass+0x10; binary32), y = +0x38 + screen y − height in 2D, +0x38 + screen y in 3D.
   The window is ±W / ±H around the centre, so at zoom 1 the margin is half a screen on each
   side.
5. **Cell flags** (`GetFloorAttributeOfPosition` of the chara's layer and cell; 1 outside):
   **0x40 hides the chara**; **0x100 with height < 16 is wading**.
6. **Alpha** = level · 255 / `field_constant[0x58]` (C division; 0 when the byte is 0; retail
   0x58 = 10 levels). In 3D view mode (+0xaf0 = 1) it fades with depth: with a = +0xf9d4,
   b = +0xf8bc, c = +0xf8ac, m = a + (b − a)·½, s = c + (m − c)·½, range = m − s and w the fourth
   component of `UnProjectRatio1(x, y, 0)`, alpha · (range − clamp(w − s, 0, range)) / range
   (truncated); z = −height. `Get3DAnimeAlphaOfPosition` is called and its result discarded.
7. **Shadow** (chara flag 0x8): push; `Translate(x, y − +0x38, 0)`; the inverse zoom; the shadow
   controller's position zeroed, its colour `0xffffff00 | alpha / 2` (a 32-bit shift after
   rounding toward zero); `MtxAnmCtrl::Draw`; pop.
8. **Body**: push; `SetTransposeMatrix(x, y, z, matrix)` (`Translate(x, y, z)` without one); unless
   chara flag 0x20, `Scale(1 / zoom)` with the zoom vector at FieldClass+0xdbc4 (three floats);
   the controller's position zeroed; for each of the first +0x30 entries of its texture list
   (+0x28) with a GL name: `BindTexture` and the filter (`GL_NEAREST` only for a flagged texture
   in 3D view mode, else `GL_LINEAR`, as the map layers); the colour `0xffffff00 | alpha`;
   `MtxAnmCtrl::Draw`; pop.
9. **Wading**: `UnProject` of the local point (0, −16) gives the water line's window y; with
   cut = max(0, (viewport height − y) · screen ratio y) (640 × 384 units from the top) the body is
   drawn twice: `SetScissor(0, cut, 640, 384 − cut)` at half alpha (the part under the water
   line), then — when cut > 0 — `SetScissor(0, 0, 640, cut + 1)` at full alpha; `ResetScissor`
   after each. With the water line above the window only the half-alpha pass draws.

**`SetScissor(x, y, w, h)`** (no render target, MtxGraphics3D+0x10 null — the field never sets
one): the rectangle is stored as floats at +0x4e8 + 16·[+0x4e4], then `glEnable(GL_SCISSOR_TEST)`
and `glScissor(trunc(x / rx + ox), trunc(oy + ((int)vh − (y + h) / ry)), trunc(w / rx),
trunc(h / ry))` with the screen ratio (rx, ry) at +0x5b4, the viewport origin (ox, oy) at +0x4c0 and
height vh at +0x4cc; byte +0x4e0 = 1. `ResetScissor`: `glDisable(GL_SCISSOR_TEST)`, +0x4e0 = 0.
**`UnProjectRatio1(v)`** = (a/d, b/d, c/d, d) of (x, y, z, 1) × modelview × projection.
`DrawCharaShadow` (the shadow alone at a given point) has no caller.

## The field view (Android) — HIGH (ARM, 2026-10-27)

Reference model `ffd/field/field_view.py`. Evidence: `tools/fieldview_oracle.py` runs the original
`FieldClass::Set3DMode` / `Set3DFog` / `InitFog` / `GetFogAlpha` / `GetFogLength` /
`IsFogPositive`, `camera3D::BuildUpVector` and `matrix44::Invert` / `ViewPort` under emulation
with every `gl*` import logged, on synthetic FieldClass words, `field_constant` bytes and
graphics states (families `mat44`, `upvec`, `view3d`, `fogs`; 150 / 150 each, 0 mismatches,
2026-10-27; mutation of `field_view.py` against the fixture: 93 mutants, 86 killed, the 7 survivors
equivalent — the up vector's translation terms, 0 for the rotation `BuildUpVector` turns by, a
fourth zoom float (FC+0xdbc4, which `DrawMapField` overwrites next), the `FieldWords` default
size and a compare at the exact 0.001 threshold; `matrix44::Invert` / `ViewPort` in
`graphics3d.py`: below, "The frame"). Vectors:
`tests/fixtures/field_view_vectors.json` (schema `fforacle.field.view/1`, 1 720 vectors over all
17 families of this tool). Offsets are FieldClass (FC) bytes.

* **2D** (view mode FC+0xaf0 ≠ 1; the prologue of every `DrawMapField`): the zoom vector
  FC+0xdbb8..0xdbc0 ← FC+0x14; projection = `Ortho(−w/2, w/2, h/2, −h/2, 0, 1024)` (w, h = the
  field size FC+0xc / +0x10), modelview = identity; FC+0xfc1c = 0, the camera FC+0xfc14 /
  +0xfc18 = (w/2, h/2); FC+0xdbd0 = `CalcTransposeMatrix()` of the modelview.
* **3D** (`Set3DMode`): the zoom vector ← FC+0x18 times 4096 / FC+0xfa14 (the map zoom); the
  camera looks at (0, 0, −height) — height = word +0x14 of the chara `GetCharaOfLook` returns
  (index FC+0x9d78 into the chara table FC+0xc68, 200 bytes each) — from distance
  d = (w/2 / tanf(22.5°)) / (w / h) (FC+0xf8ac) at the angle 90 − 0.75 · FC+0xfa00 (the
  oblique): eye (0, d·cos, −(sin·d + height)) through the engine's sine table; the up vector is
  `BuildUpVector(180)` of (0, 0, −1). Projection = `Perspective(45, w / h, 1, 1024)`, modelview
  = `LookAt`. The far plane is then moved to the w of `UnProjectRatio1(0, zoom.y · −(h/2 + 64),
  0)` — the screen's lower edge plus 64 — and that point is unprojected again into FC+0xf8b0
  (x/w, y/w, z/w, w). FC+0xdbd0 = `CalcTransposeMatrix()` · `CalcFlipMatrix(2)`.
* **`camera3D::BuildUpVector(angle)`**: v = normalise(target − eye); the reference axis is
  (0, 0, 1) unless |v.x| + ||v.y| − 1| + |v.z| < 0.001 (looking along y), then (0, 1, 0);
  up = normalise(v × normalise(reference × v)) in the original's fused order, then turned by
  *angle* degrees about v (`RotateRad`) when the angle is not 0.
* **Fog** (`Set3DFog`, 3D only): end = d + ((int)(h / 2) · `Micro3DApp_sin(const[0x9e])` >> 12)
  (FC+0xf9d4); `SetFogEnable(1)` (its bool argument is unused), `SetFogLinear(d, end)`, colour
  FC+0xf9d0 as 0x??RRGGBB / 255 with alpha min(FC+0xfa00 · 254 / const[0x9e], 254) / 255
  (`GetFogAlpha`; ÷0 = 0). `InitFog`: FC+0xf9d0 = `GetColor(const[0xa5], const[0xa6],
  const[0xa7], 255)`, FC+0xf9d4..0xf9ff cleared. `GetFogLength` = (int)(FC+0xf9fc − FC+0xf9f0);
  `IsFogPositive` = that > 0.
* **`matrix44::Invert`**: Gauss–Jordan over the 16 floats as four groups of four, pivoting on
  the largest |m[4i + p]| (p ≥ i, first on ties) — but the step **gives up, leaving the
  identity, when the transposed element m[4p + i] is 0**, not the pivot (`docs/reverse_engineering/contradictions.md`).
  Indices i and p swap in every group of both matrices, index i is divided by m[4i + i], every
  other index r loses m[4i + r] times index i (fused multiply-subtract). `ViewPort(x, y, w, h)`
  = diag(w/2, −h/2, 1, 1) with the translation (w/2 + x, h/2 + y).

## The backdrop (Android) — HIGH (ARM, 2026-10-27)

Reference model `ffd/field/backdrop.py`. Evidence: `tools/fieldview_oracle.py` families `far`
(`DrawFar` with `DrawFarOfFore` and the controllers' `MtxAnmCtrl::Draw` down to GL, the clear
fill without a far, `DrawFarOfBack`), `farmove` (`MoveFar` / `MoveFarScroll` / `MoveFarAnime`)
and `bganim` (`DrawBGLayerAnime` in 2D and in the 3D camera of `Set3DMode`, `MoveBGLayerAnime`):
150 / 150 each, 0 mismatches (2026-10-27). Mutation of `backdrop.py` against the fixture: 183
mutants, 162 killed; 20 of the 21 survivors are equivalent or unreachable — the halving of a
divisor that is never negative, constructor defaults, a far controller without its record
(`LoadFar` loads both), grid bounds no column or row reaches, the w / h = 0 guard (the 3 × 3 grid
keeps nothing then anyway), |d| at 0, an empty row range either way, the half-texel flag as a
boolean — and one is not reached (a far picture exactly one pixel high or wide).

**Far** (byte FC+0xdaf8 from the map header; controllers FC+0xdb00 + 8·k, k < 3, loaded by
`LoadFar`; the layer count *n* is the animation count of controller 0's record — one animation
per layer; FC+0xdb20..0xdb2c = `GetAnimeRect` of animation 0 as ints x, y, w, h):

* `DrawFar`: layer 0 once at (−cam.x, −cam.y) (cam = FC+0xfc14 / +0xfc18, half the screen in
  2D); layer *k* ≥ 1 by `DrawFarOfFore(ctrl, FC+0xdb30 + 4k, FC+0xdb3c + 4k, n · const[0x98] /
  2^k)` (halved with C truncation per layer). **Without a far** the screen is filled with the
  clear colour FC+0xdc24: `FillRect((int)−cam.x, (int)−cam.y, 640, 384)`.
* `DrawFarOfFore(ctrl, sx, sy, div)` (nothing when w or h is 0): a = sx / div, b = sy / (2·div)
  (`sdiv`: ÷0 = 0); ox = (a + w) rem w, oy = (b + h) rem h (C remainders); the picture tiles a
  3 × 3 grid — columns x ∈ {−ox, w − ox, 2w − ox} kept while x + w ≥ 0 and x < 2w, rows
  y ∈ {oy − h, oy, oy + h} kept while y + h ≥ 0 and y < 2h — drawn row by row at (x − cam.x,
  y − cam.y). `DrawFarOfBack(ctrl)` (no caller) draws a controller at (−cam.x, −cam.y).
* `MoveFarScroll` (n ≥ 2): the camera's step since the last frame (scroll record
  `*(int **)(FC+0xdba8)`: [0] / [1] now, [8] / [9] last frame), unwrapped across the map edge
  when |step| > 32·cells − 32 (cells = FC+0xdc18 / +0xdc1c), accumulated in FC+0xdb18 /
  +0xdb1c; layer k's offsets FC+0xdb30 + 4k / +0xdb3c + 4k = the sums rem (w · d_k) /
  (2h · d_k), d_k = n · const[0x98] / 2^k. `MoveFar` = `MoveFarScroll` + `Exec` of every
  layer's controller; `MoveFarAnime` = the `Exec` loop alone.

**BG layer animation** (byte FC+0xdb48; controller FC+0xdb60 with a record; FC+0xdb70..0xdb7c =
the rect of its animation; offsets FC+0xdb80 / +0xdb84; per-frame speed FC+0xdb54 / +0xdb58):

* `MoveBGLayerAnime`: offset = (offset + 32·cells − speed) rem 32·cells per axis; `Exec`.
* `DrawBGLayerAnime`: depth test off; rows r from (Y − (h_screen/2 + h)) / h to (Y +
  (h_screen/2 + h)) / h (exclusive), Y = cam.y + offset.y; a row's top y_r = (r·h − Y) · zoom.y
  and bottom y_r + zoom.y·h are unprojected (`UnProject`), and the row is skipped when the top
  is above 0 or the bottom below the destination height; its left / right ends come back
  through `Project` of (0, top) and (screen w, top) with the row's `UnProjectRatio` and the
  inverse matrices FC+0xf8cc / +0xf90c / +0xf94c; columns c from (X + left − w) / w to
  (X + right + w) / w inclusive, X = cam.x + offset.x; each copy: push, translate((c·w − X) ·
  zoom.x, y_r, 0), scale(zoom.x · (w + 1) / w, zoom.y · (h + 1) / h, 0, 1), the controller drawn
  with its record's half-texel flag set (+0xb4), pop — one pixel of overlap per copy.

## Over the screen (Android) — HIGH (ARM, 2026-10-27)

Reference model `ffd/field/screen_draw.py`. Evidence: `tools/fieldview_oracle.py` families `fade`
(`DrawFade` on fade records: plain fades, wipes, the flash blink), `wipe` (`GameClass::DrawWipe`,
kinds −1..3, both directions, ÷0 edges), `filter` (`DrawScreenFilter`, kinds 0..3, strengths
around 0..2), `fills` (`DrawFlash`, `DrawMapChipBgColor`) and `encstate` (the encounter state
routines): 150 / 150 each, 0 mismatches (2026-10-27); mutation of `screen_draw.py`: 214 mutants,
204 killed, the 10 survivors equivalent (a constructor default, `b > 0` vs `≥ 0` where the second
pass then needs an alpha ≥ 1, two stores overwritten at once, the clear loop's range, the
rounding of a negative encounter time no table gives). Event op 0x96 against `tools/field_oracle.py` (`flow` family). Every
fill covers the 640 × 384 design screen.

* **Fade record** (9 words; the live one at FC+0x1c, the copy `DrawMainProcess` keeps at FC+0x40
  for the next scene): [0] active, [2] direction (0 out), [3] mode, [4] colour RGBA, [5]
  counter, [6] frames, [7] flash colour, [8] flash counter. `DrawFade`: when active, mode 0
  fills with the colour at alpha (A · counter) / frames (`sdiv`) if that is ≥ 1; any other mode
  is `DrawWipe(mode − 1, counter, frames, direction == 0)`. Then, while the flash counter is ≥ 1
  **and has a bit in common with `const[0x69]`** (a blink mask), a fill in the flash colour.
  Both fills go through the GameClass colour (`SetColor` → GC+0x10 and the graphics' colour
  register) and `GameClass::FillRect`.
* **`DrawWipe(kind, count, frames, forward)`** (t = count, or frames − count when not forward):
  kind 2 black at alpha t·255 / frames; kind 1 white at that alpha; kind 0 a **band wipe**:
  f = t · 268.8 / frames, i = (int)(f − 76.79999), j = (int)(460.8 − f); opaque black above
  (y −1, height i + 2) when i ≥ 1 — a signed compare, no wrap — and below (y j − 1 to the
  bottom) when j < 384, with 78-pixel black gradients (opaque → transparent) inside each edge
  (`FillRect` with four corner colours); other kinds draw nothing.
* **`DrawScreenFilter`** (FC+0xdb88 kind, +0xdb8c colour RGBA, +0xdb90 strength s — set by event
  op 0x96, **SetScreenFilter** — not the "AnimConfig" with an 11-byte format it carried before):
  a = min(s, 1), b = min(1, max(0, s − 1)); kind 2 a radial vignette — `FillCircle(320, 192,
  381.1809, rgb, rgb | (int)(a · A), 16)` (transparent centre) and, when (int)(b · A) ≥ 1, a
  second one at that alpha; kind 1 side curtains — two `(int)(a · 320) + 2`-wide gradients
  from the left and right edges (x −1 and 639 − (int)(a · 320), y −1, height 386), doubled the
  same way. Op 0x96 [1] kind, [2..5] colour, [6..9] float strength, [10] / [11] two bytes,
  s16 at 12, u32 at 14, float at 18: the last five land in FC+0xdb94..0xdba3 and are never
  read (`MoveScreenFilter` is empty). Mobile has no op 0x96.
* `DrawFlash(alpha)` (no caller): white at *alpha*. `DrawMapChipBgColor(x, y, colour)` (no
  caller): a 32 × 32 fill.
* **Encounter state**: `SetEncountEffect(k)`: FC+0xfb8c = k, counter +0xfb90 = 0, duration
  +0xfb94 = times[k] · 3 / 2, +0xfb98 = fade_starts[k], flags +0xfb9c = flags[k], +0xfba0 = 0 —
  tables at ELF 0x318b2c / 0x318b0c / 0x318b1c (retail times 15, 15, 30, 15; fade starts 0;
  flags 8, 15, 15, 15; names "White", "Rotate", "Thunder", "Blur", else "empty");
  `MoveEncountEffect` counts +0xfb90 up, `IsEncountEffectActive` = counter < duration;
  `InitEncountEffectInfo`: +0xfb8c..0xfba3 = 0, duration 15, flags 8. The Mobile jar carries the
  same tables (`mobile_graphics.md` §9).

## The frame (Android) — HIGH (ARM, 2026-10-27)

Reference model `ffd/field/field_frame.py`, composing the models above with `draw_order`,
`map_draw`, `chara_draw`, the effect draw (`ffd/effects/keyframe.py` `draw_ops` →
`ffd/images/graphics3d.py` `apply_efc_ops`) and `ffd/effects/obj_draw.py`. Evidence:
`tools/fieldview_oracle.py` families `mapfield` (`DrawMapField` whole: the 3D view and fog, the
far backdrop, the BG layer animation, `DrawMapAll` — layers, charas with shadows and wading,
effect controllers in their draw order —, the effect objects, the screen filter, on synthetic
maps, charas and effects in both view modes), `encount` (`DrawEncountEffect` both overloads,
`CreateEncountEffectScreen`) and `scene` (`SceneDraw` in every scene state, `DrawMainProcess`,
`DrawModeBattlePause`; the routines modelled elsewhere recorded as calls): 150 / 150 each, 0
mismatches (2026-10-27). Mutation of `field_frame.py` against the fixture: 242 mutants, 213 killed;
28 of the 29 survivors are equivalent — 13 scene words the modelled routines take from the scene
object instead of reading them back, 9 reads of one more float or word than the consumer uses,
2 constructor defaults, 2 on a loop guard that is always true, the dim's second black fill
(unreachable: the main process never sets FC+0xc38) and its v ≥ 7 on multiples of 255 — and one
is not reached (the encounter's hide mask put back on a player that was not shown). The
matrix routines the frame calls (`graphics3d.py` `mat_invert`, `mat_viewport`,
`CalcTransposeMatrix`, `apply_efc_ops`, `ClearView`) against the same fixture: 146 mutants, 138
killed, the 8 survivors equivalent (the last pivot search, which has no candidates; the effect
ops' initial layer tag; the transpose's cleared elements, already 0 for every view the field
builds — no translation and an eye on x = 0 — and one extra element).

**`DrawMapField(gfx, zoom)`** (nothing without a chip world, FC+0xdc40): push; the 2D view; depth
test off; `DrawFar`; in view mode 1 `Set3DMode` + `Set3DFog`, else fog off; depth test off; the
zoom vector FC+0xdbb8 moves to FC+0xdbc4 and is replaced by (1, 1, 1), `Scale(dbc4, 1)`,
`Scale(zoom, zoom, zoom, 1)`; FC+0xf8cc = `Invert(ViewPort(0, 0, w, h))`, FC+0xf90c =
`Invert(projection)`, FC+0xf94c = `Invert(modelview)`; `DrawBGLayerAnime`; `DrawMapAll(gfx,
FC+0xdbd0)`; fog off; depth test off; `DrawEffect` (the effect objects, `effects.md` "Drawing
effect objects"); FC+0xdbb8 ← FC+0xdbc4; pop; `DrawScreenFilter`.

**`DrawMapAll(gfx, m)`** (at GL level): the order of `SortIndexOfChara` ("Draw order"), until −1;
before each entry depth test off; effect *i* → `MtxEfcCtrl::Draw(FC+0xdc60 + 8i, gfx, m)`;
layer *l* (below the layer count, tiled) → `DrawMapChips(l, scroll[l].+0x28, +0x2c)`; chara *c*
→ `DrawChara(gfx, chara c, m)`; one more depth test off at the end.

**`DrawEncountEffect(gfx, _, t, T, flags, fade_start)`** (`SceneDraw` passes FC+0xfb90 / +0xfb94 /
+0xfb9c / +0xfb98): depth test off; when bit 1 of **FC+0xfb9c** is set the player chara's
(`*(FC+0x9a68)`) flag bits 0xc00 are cleared for the zoomed redraw — `DrawMapField` at zoom
fma(|SinToDeg(t · 360 / T)|, 0.8, fma(t / T, 0.6, 1)) — and put back; with bit 1 of *flags* and
both bits set the player is then drawn unzoomed on top (push, the view again, the zoom vector
moved as above, `DrawChara(gfx, player, FC+0xdbd0)`, pop); `DrawFade`; the transition's effect
controller FC+0xfba8 (`MtxEfcCtrl::Draw(…, NULL)`); with bit 3 of *flags* and t − fade_start ≥ 1
white at alpha (t − fs) · 255 / (T − fs); depth test on. `DrawEncountEffect(gfx)` (no caller)
forwards the four words; `CreateEncountEffectScreen(gfx)` (no caller): with bit 0 of FC+0xfb9c
the same hide / `DrawMapField(1)` / restore, then `Flush`, `ClearView`, `Flush`.

**`SceneDraw(gfx)`** (`FieldSceneDraw`, from `GameClass::MainDraw`): FC+0x14 / +0x18 = 1.0 /
1.125 (the 2D / 3D scale), the zoom vector (1, 1, 1); the field size FC+0xc / +0x10 =
trunc(640 · sx / r) × trunc(384 · sy / r) with the App's (`g_myApplet`) floats +0x178 / +0x17c
(screen width / 640, height / 384) and +0x184 (their minimum, `App::setScreenRatio`) — **wider
than 640 on a wide screen**. Then by scene family ((FC+0xc18 − 0x10000) >> 16): 0 `DrawFade` of
the kept record FC+0x40; 1, 5, 0xf the main process; 2 the dim — FC+0xc38 = 1 black, else the
main process darkened (kind 0) or brightened (kind 2) by FC+0xc3c / 7; 3 battle pause — modes
0x40000 / 0x40001 the main process, 0x40002 the stored encounter transition; 4 the main process
and, in mode 0x50001, `DrawConnectCertify`. Last, the blackout FC+0xc40: alpha
max(0, FC+0xc48 − FC+0xc44) · 255 / FC+0xc48 when ≥ 1.

**`DrawMainProcess(gfx)`** (`DrawModeMain` and `DrawModeBattlePause` have no caller):
`DrawMapField(1)`, `DrawTimer`, `DrawMiniMap`, `DrawMapName`, `DrawSentence`, `DrawMoneyWindow`;
the **damage tint** — a fill in 0x00800040 (RGBA) when `IsMovePlayerActiveOfTrigger` and
((`IsDiseaseDamageEnabled` and `IsDamagedPoison`) or `IsDamagedFloor`); the menu
(`MenuWidget::Draw(*(FC+0xfbd8))`) unless `CheckSyncEventActive`, scene family 3, a scene change
pending (FC+0xc20 ≠ FC+0xc18 in the high half) or the menu lock FC+0xe46c > 0; `DrawFade` of the
live record; `DrawMessage`; `DrawMessageSelect`; the live fade record copied to FC+0x40; depth
test on. The text pieces (timer, map name, sentence, money, message) are `text_layout.md` §5
(`ffd/text/field_text.py`, 2026-10-27); the mini-map is "Minimap" above (`ffd/field/minimap.py`, 2026-11-03);
the menu widget is "The field HUD" below.

### The field HUD (Android) — HIGH (ARM, 2026-11-09)

`ffd/field/hud.py`; the widgets' touch input `menu_text.md` §7 (`ffd/menus/touch.py`,
`ffd/menus/slide_pad.py`); checked by `tools/hud_oracle.py` family `field` and
`tools/event_oracle.py` family `ftouch`.

**The widget** (`FieldSceneInit`, FC+0xfbd8): first the **slide pad** (FC+0xfbe0: frame
(0, 0, 640, 384), id 1, +0xa0 set — it catches a touch anywhere), then the **save** button
(FC+0xfbf0: `JobsMenuButton` face 3, id 3, system string 0x20; x 0x204 − the label's width and
width + 16 for a label 0x55 or wider, else (0x1b4, 0x60); y 6, height 0x28) and the **menu**
button (FC+0xfbe8: face 3, id 2, system string 0x1bb, (0x21c, 6, 0x60, 0x28)), both added hidden
(+0xc = 0) at alpha 200; FC+0xfc10 = 5 (the menu button's delay), byte FC+0xfbf8 = 1, an empty
second widget at FC+0xfc00, eight `MtxPrimitive (4, 1, 0xccc)` at FC+0xdbb0, FC+0x40..0x5f,
FC+0x60 and FC+0xfbd0 cleared. A button is touched from the last added: a script button over the
menu button, any button over the pad.

**Script buttons** (op 0xa0 `AddScriptButton(id, text, x, y, w, h, select, follow)`; the ninth
argument on the stack): eight slots — FC+0xfc30 + 8·k the button, FC+0xfc70 + 4·k its id (−1
free), FC+0xfc90 + k *select* (the confirm key presses it; `IsScriptButtonSelectPushEnable`:
any such button up), FC+0xfc98 + k *follow*. An id already in use is relabelled and moved (its
content size kept); a new one takes the **first slot with no button and a negative id**
(none: nothing happens) — a `JobsMenuButton` face 3, id 0x10000 | *id*, hidden at alpha 200,
font size 14 when its label is wider than *w* − 16, added to the field widget.
`InitScriptButton` (from `FieldClass::Initialize`, the field's boot) empties the slots without
freeing (ids −1, flags clear); a slot left at id 0 never takes a new button.
`RemoveScriptButton(id)` (`ResetSelectState` first when it is the active item) and
`ReleaseScriptButton` take buttons out of their widget — `MenuWidget::RemoveItem` frees the
label (and the item, the widget owning it) but **does not lower the item count**: once a widget
has emptied, its next `AddItem` writes through a NULL tail. `SyncScriptButton`, every frame:
buttons shown and drawn only while no event waits in its root frame, no mode change is pending,
the player can move and menus are enabled (GameClass +0x3447c bit 0); a *follow* button takes the
menu button's shown, alpha and colour. `GetPushScriptButtonID` (and `GetReferenceEtc` 5): the
id of the script button released on this frame (the widget's result (1, id | 0x10000)), else −1.

**Resets**: `ResetSystemMenuState` — the widget's `ResetActiveItem` and `ResetSelectState`, the
pad hidden and not steered, the touch's tap (`GetTouchInfo()` +0x14) consumed;
`ResetSystemMenuButtonState(n, tap)` — `ResetSelectState` when the menu button is active, both
buttons hidden at alpha 0 in white at alpha 0, FC+0xfc10 = *n* + 5, with *tap* the tap consumed.

**The touch block of `MoveMainProcess`** (after `MenuWidget::Update` and `SyncScriptButton`; the
keys go into App +0x2c (held) and App +0x30 (pressed), which the frame's key checks then read):

* *busy* (an event runs, a mode change is pending or special 7 counts): a released tap is the
  confirm key (App +0x30 |= 0x100020, the tap consumed); with no active item and the pad shown,
  a touch `GetPadSize` or more from its centre resets it (`ResetActiveItem`,
  `ResetSelectState`, hidden, not steered, the tap consumed); byte FC+0xfbf8 = 0;
* *quiet*, from the 16th frame (FC+0xfbd0): the widget's result (1, id) — a *select* script
  button the confirm key, save (3) 0x200000, menu (2) 0x400000, the pad (1, a release that
  took no direction) the confirm key in both words when no *select* script button is up and the touch
  tapped; with no result, the pad's direction (`CalcDir`, its length past **0.05** of the pad —
  **0.005** on an iPad or with pad type 1): up / down / left / right 0x20000 / 0x80000 /
  0x10000 / 0x40000, and `CalcSubDir`'s diagonal without the main bit adds its second key (table
  0x179860); held always, pressed unless GameClass +0x17544 / +0x17548 mask the key, it is
  already held (`KeyState`) or the touch did not tap;
* at the end, when byte FC+0xfbf8 is clear and nothing is active, a held touch within
  `GetPadSize` of a shown pad makes the pad active (`SetActiveItem`), else
  `ResetSystemMenuState`; then FC+0xfbf8 = 1.

`MoveCharaControl` (the player's steps from the pad's direction and the confirm press, its
+0xb8 ratio from App +0x184) is the player's movement and not modelled here.

**Verification**: `tools/hud_oracle.py diff --family field --n 120` — 120 / 120 and 2 edge cases
(all eight slots and a ninth, every result kind before `GetPushScriptButtonID`) (`FieldSceneInit`,
script buttons added / moved / removed / released / synced, the resets, touches and draws of the
field widget, compared as pointer-free dumps); `tools/event_oracle.py diff --family ftouch --n 400`
— 359 cases compared (41 runaways skipped), 358 agree, the other one the scheduler model's
3000-command guard stopping an event loop the ARM run finishes (the same with the touch block
removed); fixtures `hud_vectors.json` (`field`, 102) and `field_ftouch_vectors.json` (164).
Mutation: `ffd.field.hud` 460 / 518 mutants killed (the touch block's survivors re-run on the frames).

## The field screen (Mobile) — HIGH (JVM, 2026-10-27)

FFL Mobile draws the same pieces through a priority queue and DoJa calls: the far backdrop, the
tile layers, the charas, the 3D world map, fades, the flash, the shake, the damage tint, the
encounter transition, palette fades and cycling, the 2D / 3D view switch and the main loop's
mode transitions — `mobile_graphics.md` §9, models in `ffd/mobile/`, oracle
`tools/mobile_screen_oracle.py`.

## Unknowns

- ~~Per-map wrap flags~~ — **pinned 2026-09-30 (ARM)**: bytes 6 / 7 of each layer's 7-byte header (record +3 / +4).
- ~~The per-step random-encounter **roll formula**~~ **DECODED 2026-08-07** — it is not engine code at all but common event 262 (boot 4). Base chance = `encount_ratio/255` per step, doubling per step once past `255/encount_ratio` steps (cap ×256), 5-step grace period; area pick is rate-weighted among areas containing the player. Full listing in `formats/battles.md`. FFSmith's `--encounters` approximation can now be replaced.
- ~~The 27% mc_id tail~~ — **closed 2026-10-19**: the selection is engine-defined ("Sheet selection" above). `chunk[18]`/`chunk[5]` bucket bytes' real meaning stays open; only the 15 tile-less records reach the buckets.
- ~~Layer attribute planes flag_a/flag_b content~~ — **decoded 2026-10-19**: the attribute plane is the per-cell flag override ("Cell flags"); no retail map has the second plane and no reader was found.
- ~~capk word B, floor values 1/8/12/15~~ — **decoded 2026-10-19**: B = flags + palette-animation bit; A >> 18 = terrain battle background (the values 1/8/12/15/18 are background ids, not floor attributes).
- ~~Flag bits 0x80 / 0x1000 / 0x2000: no reader found~~ — **decoded 2026-10-20 (ARM)**: they are the chara draw weights of `SortIndexOfChara` ("Draw order"); plane value 6 → 0x80 (26 938 retail cells) lifts a chara above overhead layer 1, value 17 → 0x1000 (476) above layer 2.
- ~~`DrawMapChips` itself (projection, the ground / overhead split per chip) not under the oracle~~ — **decoded 2026-10-20 (ARM)**: a layer is drawn whole, with no per-chip split ("Drawing a layer"); in 2D the flagged sheets are drawn `GL_LINEAR` with half-texel insets.
- ~~Mobile capk equivalent~~ — **located 2026-10-05**: each chapter's `capk.dat` (per tileset: s16 count, s32 + u24 per chip → 11 fields, 2 trailer bytes; `ffd.mobile.maps.parse_capk`, oracle-verified against the loader). It builds **the same eleven words** as Android `LoadChipAttribute` (2026-10-19 comparison). Mobile differs only in the TOC base (`tileset << 2`), a signed count, and an arithmetic word 9 (−8..7). Which jar code reads the fields is still unread, so the Android meanings carry over by analogy only.
