# Format: Animations

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10; party records 2026-10-06; playback and the party-model choice ARM-verified 2026-10-20. Parsers: `ffd/animation/parser.py` (`parse_field_anm`, `parse_btl_anm`, `field_walk_entries`), `ffd/animation/sprite_grid.py`; playback model `ffd/effects/anime.py`; party-model choice `ffd/battle/player_model.py`.*

## `field_anm.dat` (Android field animations) — HIGH

Verified against `MtxAnmCtrl::SetAnimeData` + `MtxAnmData::Draw`. Layout: LE u32 n_entries (63) + absolute offsets; each entry has six sub-section offsets (header, keyframes, parts, …) yielding a flat frame table + decoded sub-animations (static, walk cycles…) with playback metadata.

**Key fact:** every frame stores `tex_id = 0` because the engine binds whichever `fldchr` sheet the active character needs at runtime and plays the *universal* animation against it. Hence the Animation tab's two pickers (sheet, then animation).

Character walk template (entry fldchr1, manually confirmed): 48×48 cells, origin (1,1), pitch 50; **rows = facing** (Down y1, Up y51, Left y101, Right = Left flipped); **cols = frame** (idle x1, walkA x51, walkB x101).

## Object geometry & overrides — HIGH (annotation system)

Objects = field_anm entries with **no walk-cycle sub-animation** (18 of them: chests, doors, crystals…). The baker seeds per-sprite geometry (default static frame rect + part-offset anchor) into `spritegeo.bin`; since 0.7.21 nothing is *auto*-classified as an object (the size/cycle heuristics misclassified static NPCs) — `isObject` is set only via the manual `sprite_grid.json` written by the Animation tab's override panel (live tile-aligned preview, `dst = (tile/2+px, tile+py)`). This is the manual-annotation-over-heuristics rule in action.

**Frame rectangles (2026-10-06).** The 10-byte frame record is `tex, u (x), v (y), w, h` — `MtxAnmData::Draw`, `ffd.effects.archive.AnmRecord` (the effect comparisons and the party ports draw with it). `parse_field_anm` reports `x` and `y` swapped. The walk template above is the engine's view; the field mapping specs and `sprite_grid` were annotated against the swapped rectangles by position, so they are kept as they are. Do not "fix" the field parser without migrating them. `parse_btl_anm` reads engine order since FFOracle 0.15.3.

## `btlanm_sp.dat` (Android battle animations) — HIGH (records and playback)

Banks of `MtxAnmData` records (`ffd.effects.archive`, `../formats/effects.md` §4.1); `parse_btl_anm` returns the same records as field_anm-style entries (`btl_entry` = bank, `btl_sub` = record).

**Bank 0 — the party** (2026-10-06, `ffd/sprites/battle_spec.py`):

- `BattleClass::ReadBtlPlayerModel` (c:79170) and `GameClass::ReadPlayerJobModel` (menus) pick model, palette and record (**ARM since 2026-10-20**, `ffd/battle/player_model.py`, `tools/player_model_oracle.py`, 280 vectors): the job table (boot §6 +0x11 + v model, +0x14 + v record, v = `MEMBER_STATUS` +0x31 = chara_set byte 173), else the member's own (+0xb6 model, +0xba record, +0xb8 palette); flags 0x20 / 0x10 force model 2 record 3 / model 4 record 0. `LoadCharaImage` loads `fldchr{model}_{palette}` (palette 0 when missing); menus with the last argument set load `fldchr{model}_{palette}_1` with record 9.
  ARM details: the choice is keyed `model | palette << 16 | record << 24`, and an unchanged key reloads nothing. A change runs `ResetPaletteEvent` and `DisposeImage` on the slot, then `LoadCharaImage`. When the texture loads, `SetAnimeData` follows: battle binds the record without a bound check and clears controller +0x18; the menus bind it only when record < the bank's count. Both copy the app's scale pair (App+0x188) into controller +0x78 and put the texture in list entry 0. The KO rule is status bit 7 together with the caller's first flag (battle passes 1). The menus' record 9 applies whenever they ask for the menu sheet, except under the 0x20 / 0x10 statuses.
- Every job: record 1 over `fldchr30`–`49` (512 × 512; 14 cells of 48 × 48 at pitch 50 + a 32 × 24 head rectangle for the Android-only animation 18). Android draws one file per member (`_0` Sol … `_7` Glaive; the women's files are their own bodies).
- Records 0, 2–6: the Freelancer sheets — the members' own sheets (chara_set byte 186: `fldchr13`–`20` for the eight), battle cells in rows 2–5 of the walk grid. Which record each member plays (+0xba = chara_set byte 189): record 0 for the eight members and all guests but Edward's model-2 entry (record 4) (0.16.1, DATA). A knocked-out member always shows the own sheet (`ReadBtlPlayerModel` gating, `development/engine_notes_0_16.md` §3).
- Record 9: the `_1` menu sheets (256 × 64, five 50 × 48 cells; the record's other rectangles lie past the texture).
- Records 7, 8: 158 × 232 / 182 × 208 pictures (binding 162).
- Animation ids are shared with Mobile's bank 0. From the code: 0 wait, 1 and 3 status waits, 9 KO, 13 (`SetChrWaitAnim`); `DrawStatus` plays 0 / 3 / 9. From the poses: 13 walk cycle, 14 victory loop, 15 chant loop.

## Playback — HIGH (ARM, 2026-10-20)

`MtxAnmData` (one record) and its controller `MtxAnmCtrl`, the same code for `btlanm_sp`, `field_anm`, `sysanm` and `feanm`. Model: `ffd/effects/anime.py`; oracle `tools/anm_oracle.py`, 730 vectors `anm_playback_vectors.json`. `anm_oracle.py retail` ran every retail animation over its whole timeline: btlanm_sp (196 records, 563 animations), field_anm (63, 455), sysanm (4, 20) and feanm (5, 9). That is 11 690 frames and 13 728 sprite draws, with 0 differences. Records in `field_anm`, `sysanm` and `feanm` sit in a flat table (count + absolute offsets); `btlanm_sp` has banks.

- **Time.** `SetAnimeID` sets the animation and time 0. `Exec` adds the step (+0x94, f32; 1.0 after `SetAnimeData`) while the controller runs (+0x1a). Nothing stops at the end: the time keeps growing.
- **Loops** (`CalcLoopFrame`). For each of the animation's loops in order, stop at the first whose start is past the frame. A loop with end > start whose limit is < 1, or not yet passed by the frame, wraps the frame to `start + (frame − start) mod (end − start)`. A limited loop therefore lets go once the frame passes its limit.
- **Key** (`CalcFrameIndex`). Durations are subtracted in order; the first key that makes the frame negative is the one shown, else the last. An animation never ends: it holds its last key.
- **Parts** of the key. The sprite must be in [0, sprite count) and its image in [0, image count]. That is one past the bindings: the controller's texture list has exactly *count* entries, so image = count reads past the list. The texture must also be non-null. Each part draws `push · Translate(x, y) · RotateRad(rotation · 0.017453292) · DrawImageEx(0, 0, w, h, u, v, w, h, orientation, colour, 9) · pop`. The colour is the part's stored A, B, G, R times the draw colour (per channel a·b / 255, rounded down), unless the draw colour is 0xffffffff. A half-texel record (MtxAnmData +0x14) samples u, v + 0.5 and w, h − 1.
- **`MtxAnmCtrl::Draw`**, when visible (+0x1e): push; translate(position + offset); `Flip`; rotate(+0x74°); `Scale(+0x78…)`; `Scale(+0x68…)`. Then either the record (mode 0, a record set) plays animation +0x8c (or +0x84 when that is negative) at `(int)time`, or (mode 1) the first texture of the list is drawn at its own size, centred, with the UV rectangle at +0x38. Then pop.
- `GetAnimeRect(anim)` returns **x, y, w, h**: the box over every key's drawable parts, ignoring textures. An empty animation gives (3.40282e38, same, −inf, −inf). `GetUVDataSize`, `DrawUVData` and `DrawUVDataEx` draw a single sprite; they check the sprite index but not its image index.
- `SetAnimeData(base, offset)` resets the controller (scales 1, colour −1, override −1, step 1, time 0) and allocates a texture list of *image count* entries. `SetImageList(i, tex)` stores only while i < that count, so a record without bindings keeps no texture. In mode 1 the call allocates a one-entry list first.

## Mobile party animations (`btlanm.dat` bank 0 over `chpk.dat`) — HIGH

The same records as Android's bank 0, entries 0–5 (6–8 empty), in the `class_18` format (`mobile_graphics.md` §2). Record 1 draws the 112 × 48 job sheets (7 × 2 cells of 16 × 24); records 0, 2–5 the 80 × 144 field sheets (battle cells in rows 2–5). Every Android key poses what the Mobile frame with the same index poses, except where Android changed a pose (`../development/ports.md` §"Party battle sprites").

The field rows of the 80 × 144 sheets (rows 0–2: facing down, up, left × stand / step / step) are drawn by boot_data §19 record 1, the same template as Android `field_anm.dat` entry 1 (`mobile_graphics.md` §8, HIGH, jar-exact). Earlier versions of this page said the engine hardcodes them (contradictions #68).

## Open

- Non-48 *character* grids (Sol 32×48, 16×16 NPCs) need the same override path as objects.
- field_anm sub-animation types beyond static/walk (sit, talk, …) parsed but unverified against in-game playback.
- ~~Battle animation event/timing streams~~ — **closed 2026-10-20:** the records hold no event stream; timing is the key durations and loops above, and the step comes from the caller.
- The menus' use of record 9 beyond `DrawStatus` (0 / 3 / 9) and `ReadMenuImage2` (16).
