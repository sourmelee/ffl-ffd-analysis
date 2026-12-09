# Format: the World Map screen (op 0xaa)

[Documentation home](../README.md) · [Section index](README.md)

*Audit snapshot 2026-12-09. Sources: `MenuClass::SetWorldMapParam` (c:176009),
`CreateWorldMapPlaceList` (c:195306), `ExecWorldMap` (c:182475), `DrawWorldMap` (c:193701),
`InitWorldMap`, `MoveValue`; `c:` = `Decomp/FFV_FFD_compare/libjniproxy.so_new.c`. Model:
`ffd/menus/world_map.py` (tests `tests/test_world_map.py`). Implemented in FFSeraph 0.1.309
(`src/field_world_map.*`). **ARM (2026-12-09):** `tools/worldmap_oracle.py` runs `ExecWorldMap`
natively for list centring, easing, Back and the tab buttons — 9,600 random cases, 0 mismatches;
two model mutants caught; 240 vectors in `tests/fixtures/worldmap_vectors.json`. Touch pan /
pinch, marker taps and `DrawWorldMap` / `CreateWorldMapPlaceList` remain decompile reads.*

## Entry and exit — HIGH

Op 0xaa waits with kind 0x14 and next mode 0x30007 (ARM `dialog` records). After the menu
pause's 7 frames, that mode calls `MenuInit(0x10)`. `MenuFunc` then runs `ExecWorldMap` each
frame until it returns 1, and the pause ends at mode 0x31000 ([events.md](events.md) "Pause
modes"). The extracted retail events use op 0xaa 30 times.

## Place records — HIGH

`SetWorldMapParam` allocates one 0x20-byte record per local event (FieldClass+0xf3d8 events)
at MenuClass+0xc40. It fills records in order for each event that appears (`CheckEventAppear`)
and whose header byte 0x2f is not 0. The count goes to +0xc4c.

| +off | content |
|---|---|
| 0x00 | 1 (used) |
| 0x04 | kind = header byte 0x2f: 2 town, 3 dungeon (the same byte the mini-map marks use) |
| 0x08 | name = header word 0x30, a story message (`GetMessageData(0, id)`) |
| 0x0c / 0x10 | cell x / y from `GetEventPosition`: header bytes 2 / 3 when byte 7 ≠ 0 (an area event), otherwise the chara's after-position |
| 0x14 / 0x18 | header bytes 4 / 5 for an area event, otherwise 1 / 1 |
| 0x1c | sort word = header word 0x32 & 0xffff |

MenuClass+0xc50 / +0xc54 take the map size in cells (FieldClass+0xdc18 / +0xdc1c). The texture
is `sys_etc_img0_0` (texture 0xb, 512 × 512).

## Layout — HIGH

| widget | rectangle | text |
|---|---|---|
| tab button 1 | (388, 2, 126, 40) | system message 0x1ea "Town" |
| tab button 2 | (514, 2, 126, 40) | system message 0x1eb "Dungeon" |
| window | (388, 44, 252, 292) | — |
| place list | (388, 44, 216, 292) | the place names |
| scroll bar | (608, 52, 24, 276) | — |
| button | (512, 344, 128, 40) | system message 0x1b8 |
| map view | (0, 0, 384, 384), scissored | — |

## The list — HIGH (order), MEDIUM (highlight carry-over)

`CreateWorldMapPlaceList(tab)` keeps the records of kind 2 (tab 0) or 3 (tab 1); any other tab
matches kind −1. For each record *i* it stores the key `i | order << 8` at GameClass+0x185c0
and sorts with `GameClass::QuickSort`. Keys are unique, so the order is plain ascending: by
sort word, then by record. A rebuilt list (a tab change) keeps the previous list's
highlighted item. The model clamps it to the new list; the exact `SetFirstSelectID` rule is not
yet checked.

## Input and the view — HIGH (ARM for steps 1, 2, 5 and 6)

`InitWorldMap` sets view (+0xc58) = (0, 0) and zoom (+0xc60) = (1.0, 1.0). One `ExecWorldMap`
frame:

1. A tab button press rebuilds the list when the tab changes. The frame ends.
2. Back (`KeyTrigger(0x400000)`) plays SE 1 and returns 1 (close).
3. A touch on a widget sets the target (+0xc68) to the view. The frame ends.
4. Touch pan and pinch zoom. A tap on a place mark highlights its list item
   (`SetViewEnableItemID`) and plays SE 1.
5. List event 1 returns 1. List event 2 (an item chosen) sets the target to centre that
   place, and the frame ends:
   `target = clamp((192 − fma(fma(fw, cell, 18), scale, view)) + view, 384 − 384·zoom, 0)` with
   `fw = (texture − 36) / map size` and `scale = 384 / texture · zoom`. Both multiply-adds are
   fused (ARM64 `fmadd`, one rounding each); separate roundings differ in about 1 case in 10.
6. Zoom is clamped to 1.0..3.5 and the target to [384 − 384·zoom, 0]. When target ≠ view, the
   view moves by `MoveValue(view, target, clamp(|Δ|·0.25, 8, 32) · zoom)`. **The vertical Δ
   is measured from the horizontal target** (+0xc68 − +0xc5c), a quirk the model keeps. The
   view is clamped again.

`MoveValue(a, b, s)` steps |s| toward *b* and lands on *b* when |s| > |b − a|.

The original has no key handling for the list, tabs or zoom. FFSeraph's desktop mapping is
not part of this spec.

## Drawing — HIGH

* The map image is drawn at the view, scaled by `384 / texture · zoom`.
* Each place of the tab's kind is a `2·zoom` square at
  `view + scale·(fw·cell + 18)`, coloured by field constants `0xbf + kind·3` (RGB).
* The highlighted place is skipped there. Instead, while `(frame / 8) % 4 < 3` it is drawn 2 px
  larger on each side, and animated icon 1 is drawn on it.
* Vehicles: for *i* = 1 and 2 only, when constant byte `0x128 + i` is set, flag
  0:[`0x126 + i`] is on and the chara of event `0x127 + i` is shown, icon
  `{−1, 167, 166, −1, −1}[i]` (DAT 0x41a0a0) is drawn while `(frame / 6) % 4 < 2`.
* The player chara (GameClass+0x3eb38) gets icon 0xa5 while `(frame / 6) % 4 < 3`.
* Then the window, the tab buttons and the list.

The frame counter is GameClass+0x17540.
