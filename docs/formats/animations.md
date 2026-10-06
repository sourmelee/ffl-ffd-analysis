# Format: Animations

*Audit 2026-06-10; party records 2026-10-06. Parsers: `ffd/animation/parser.py` (`parse_field_anm`, `parse_btl_anm`, `field_walk_entries`), `ffd/animation/sprite_grid.py`.*

## `field_anm.dat` (Android field animations) — HIGH

Verified against `MtxAnmCtrl::SetAnimeData` + `MtxAnmData::Draw`. Layout: LE u32 n_entries (63) + absolute offsets; each entry has six sub-section offsets (header, keyframes, parts, …) yielding a flat frame table + decoded sub-animations (static, walk cycles…) with playback metadata.

**Key fact:** every frame stores `tex_id = 0` because the engine binds whichever `fldchr` sheet the active character needs at runtime and plays the *universal* animation against it. Hence the Animation tab's two pickers (sheet, then animation).

Character walk template (entry fldchr1, Jack-confirmed): 48×48 cells, origin (1,1), pitch 50; **rows = facing** (Down y1, Up y51, Left y101, Right = Left flipped); **cols = frame** (idle x1, walkA x51, walkB x101).

## Object geometry & overrides — HIGH (annotation system)

Objects = field_anm entries with **no walk-cycle sub-animation** (18 of them: chests, doors, crystals…). The baker seeds per-sprite geometry (default static frame rect + part-offset anchor) into `spritegeo.bin`; since 0.7.21 nothing is *auto*-classified as an object (the size/cycle heuristics misclassified static NPCs) — `isObject` is set only via the manual `sprite_grid.json` written by the Animation tab's override panel (live tile-aligned preview, `dst = (tile/2+px, tile+py)`). This is the manual-annotation-over-heuristics rule in action.

**Frame rectangles (2026-10-06).** The 10-byte frame record is `tex, u (x), v (y), w, h` — `MtxAnmData::Draw`, `ffd.effects.archive.AnmRecord` (the effect comparisons and the party ports draw with it). `parse_field_anm` reports `x` and `y` swapped. The walk template above is the engine's view; the field mapping specs and `sprite_grid` were annotated against the swapped rectangles by position, so they are kept as they are. Do not "fix" the field parser without migrating them. `parse_btl_anm` reads engine order since FFOracle 0.15.3.

## `btlanm_sp.dat` (Android battle animations) — HIGH (records), MEDIUM (playback)

Banks of `MtxAnmData` records (`ffd.effects.archive`, `../formats/effects.md` §4.1); `parse_btl_anm` returns the same records as field_anm-style entries (`btl_entry` = bank, `btl_sub` = record).

**Bank 0 — the party** (2026-10-06, `ffd/sprites/battle_spec.py`):

- `BattleClass::ReadBtlPlayerModel` (c:79170) and `GameClass::ReadPlayerJobModel` (menus) pick model, palette and record: the job table (boot §6 +0x11 + v model, +0x14 + v record, v = `MEMBER_STATUS` +0x31 = chara_set byte 173), else the member's own (+0xb6 model, +0xba record, +0xb8 palette); flags 0x20 / 0x10 force model 2 record 3 / model 4 record 0. `LoadCharaImage` loads `fldchr{model}_{palette}` (palette 0 when missing); menus with the last argument set load `fldchr{model}_{palette}_1` with record 9.
- Every job: record 1 over `fldchr30`–`49` (512 × 512; 14 cells of 48 × 48 at pitch 50 + a 32 × 24 head rectangle for the Android-only animation 18). Android draws one file per member (`_0` Sol … `_7` Glaive; the women's files are their own bodies).
- Records 0, 2–6: the Freelancer sheets — the members' own sheets (chara_set byte 186: `fldchr13`–`20` for the eight), battle cells in rows 2–5 of the walk grid. Which record each member plays (+0xba = chara_set byte 189): record 0 for the eight members and all guests but Edward's model-2 entry (record 4) (0.16.1, DATA). A knocked-out member always shows the own sheet (`ReadBtlPlayerModel` gating, `development/engine_notes_0_16.md` §3).
- Record 9: the `_1` menu sheets (256 × 64, five 50 × 48 cells; the record's other rectangles lie past the texture).
- Records 7, 8: 158 × 232 / 182 × 208 pictures (binding 162).
- Animation ids are shared with Mobile's bank 0. From the code: 0 wait, 1 and 3 status waits, 9 KO, 13 (`SetChrWaitAnim`); `DrawStatus` plays 0 / 3 / 9. From the poses: 13 walk cycle, 14 victory loop, 15 chant loop.

## Mobile party animations (`btlanm.dat` bank 0 over `chpk.dat`) — HIGH

The same records as Android's bank 0, entries 0–5 (6–8 empty), in the `class_18` format (`mobile_graphics.md` §4). Record 1 draws the 112 × 48 job sheets (7 × 2 cells of 16 × 24); records 0, 2–5 the 80 × 144 field sheets (battle cells in rows 2–5). Every Android key poses what the Mobile frame with the same index poses, except where Android changed a pose (`../development/ports.md` §"Party battle sprites").

The field rows of the 80 × 144 sheets (3 facings × idle / walk A / walk B) have no animation data on Mobile; the engine hardcodes them.

## Open

- Non-48 *character* grids (Sol 32×48, 16×16 NPCs) need the same override path as objects.
- field_anm sub-animation types beyond static/walk (sit, talk, …) parsed but unverified against in-game playback.
- Battle animation event/timing streams (untouched).
- The menus' use of record 9 beyond `DrawStatus` (0 / 3 / 9) and `ReadMenuImage2` (16).
