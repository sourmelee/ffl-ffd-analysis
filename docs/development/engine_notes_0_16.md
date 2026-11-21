# Notes for FFSeraph and FFSmith from the battle-graphics batch (FFOracle 0.15.0–0.16.0)

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → engines, 2026-10-06. Audience: Astra (FFSeraph) and FFSmith. What the Mobile battle-graphics work (effects, weapon art, battle UI, party sprites) found about the **Android** game that an engine needs. Labels as FFOracle results are labelled. Confidence: **DATA** = retail census, **DEC** = decompile read (`Decomp/Functions/libjniproxy_c.c`, line numbers `c:`), **ARM** = run under the ARM oracle. Nothing below is ARM-verified or covered by vectors yet; the contracts stay authoritative where they speak.*

---

## 1. `btlefc_sp.dat` section 23 is 36-byte variant records — CONTRACT CORRECTION (FFSeraph)

- **Layout:** i32 count, then count × 36 bytes. `MtxEfcData::SetData` (c:38549) keeps the count at `+0x80` and the records at `+0x88`; `MtxEfcData::Draw` (c:39699) reads record `variant` at `+0x88 + variant * 0x24` and copies its nine words to `MtxGraphics3D` `+0x5bc..+0x5dc` (the environment colour). **DEC + DATA:** all 18 retail records with variants have section length exactly 4 + 36 n (n = 1, 6, 7); FFOracle's `EfcRecord` round-trips all 692 records byte for byte.
- **FFSeraph today:** `src/field_effect.cpp:83-85` reads n × 4-byte entries and bounds n by (size − 4) / 4. Latent — variant colours still throw `Unsupported` (`effect_keyframe.cpp:111`) — but the parse and the bound must use 36 when variants are implemented.
- Textures are always loaded with variant 0 (FFSeraph already does this): the effect variant is this colour record, not a texture palette.

## 2. Effect layers that bind actor / weapon / special images — FIDELITY (FFSeraph, FFSmith)

FFSeraph's `prepareFieldEffect` throws for animation layers with bank < 3, bank 5 and (6, 0). In battle these resolve as (`BattleClass::EffectPlay`, c:77002–77240, **DEC**):

| Layer `a` / bank | Image |
|---|---|
| 0 / 1 | the base / target actor (its own model) |
| 2 | **weapon swing**: `btlanm_sp` bank 2 entry `b`; if the actor holds an item (`param_7 ≥ 1`) and `IsWeaponAnimeSetOK(b, item+0x4e)` (boot_data §13, byte-identical to Mobile's table), `ReadWeaponImage(item+0x4e, item+0x50)` loads `efcimg0_{image}_{palette}` (texture key `0x1000000 | palette << 16 | image`) into **every** image slot of the animation. Unarmed binds nothing — the swing draws no picture |
| 5 | the monster's model |
| bank 6 entry 0 | binding skipped (c:77240): the caller binds the status sheet |

`LoadBtlEffectImageData` is never called; nothing else reads `efcimg0_*` or bank 2. Details: `formats/mobile_effects.md` §5–6.

## 3. Party battle sprites — FIDELITY (FFSeraph next; FFSmith since 0.5.0)

`BattleClass::ReadBtlPlayerModel` (c:79170), `GameClass::LoadCharaImage` (c:150468) — **ARM since FFOracle 0.25.0** (`ffd/battle/player_model.py`, `tools/player_model_oracle.py`; was DEC) — retail job / chara tables (**DATA**):

- **Job sheets.** Job table (boot §6, 0x98-byte struct): model = `+0x11 + v`, record = `+0x14 + v`, with v = `MEMBER_STATUS +0x31` (chara_set byte 173). Every job uses **bank-0 record 1**; Android's table repeats the first model for v = 1 (Mobile has separate sheets there).
- **Palette = member** (`MEMBER_STATUS +0xbb`, chara_set byte 190: 0 Sol, 1 Aigis, 2 Dusk, 3 Sarah, 4 Nacht, 5 Alba, 6 Diana, 7 Glaive). `fldchr{job}_{palette}` is a **separate drawing per member** (`fldchr30_3` is Sarah's own body), not a recolour. Light-only / Dark-only jobs ship their side's files plus `_0`; `LoadCharaImage` falls back to palette 0 when the file is missing.
- **No job model** (Freelancer): the member's own `+0xb6` model, `+0xb8` palette, `+0xba` record (`+0xb2 / +0xb4 / +0xb5` when `+0xb0` is set). These are the field sheets; records 0, 2–6. `+0xba` is chara_set byte 189: **record 0** for the eight members and every guest except Edward's model-2 entry (record 4) (**DATA**, 0.16.1). Flag bits force model 2 / record 3 (0x20) and model 4 / record 0 (0x10).
- **Gating (c:79186–79215, DEC, 0.16.1):** the battle passes `param_6 = param_7 = 1` and the member's status as `param_8`. Toad (0x20) wins over Mini (0x10); otherwise the job model is used when it is non-zero **unless the member is knocked out** (status bit 7 with `param_6` set) — a KO'd member drops to the own sheet, whose KO animation (record 0 anim 9) is a lying drawing on the field sheet, not a turned cell. `LoadJobData` (c:133867) writes only `+0x11 / +0x12` (models) and `+0x14 / +0x15` (records), so a variant `v ≥ 2` (two guests) reads an unwritten `+0x13`: FFSmith takes that as "no job model".
- **Menus** (`GameClass::ReadPlayerJobModel` with its last argument set: `ReadMenuImage2`, `ReadPartyEditImage`, `CreateMemoryList`) load `fldchr{model}_{palette}_1` (256 × 64, no palette fallback) with **record 9**. `DrawStatus` (c:167040) plays 9 when HP is 0 or the status sign bit is set, else 0 or 3; `ReadMenuImage2` plays 16.
- **Record 1 geometry:** 48 × 48 cells at pitch 50 from (1, 1) on a 512 × 512 sheet, parts at (−24, −24) from the actor anchor; sprite 14 (9, 3, 32 × 24) is a head crop used only by animation 18. Animation ids from the code: 0 wait, 1 and 3 status waits, 9 KO, 13 (`SetChrWaitAnim`, c:66786); by their poses 13 is the walk cycle, 14 the victory loop, 15 the chant loop.
- **Monsters with model ≥ 512** are drawn the same way: `fldchr{model − 512}_{variant}` with bank-0 record `sub − 1` (`SetBtlEnemyModel`; FFSeraph `NATIVE_PREVIEW.md`). **DATA:** 19 of 645 Android monster records (models 516, 532, 534, 535, 538, 540, 541, 563, 569, 578, 695 …).

**FFSmith (0.5.0, with FFOracle 0.16.1):** the baker exports the records and both rule tables as `data/btlchr.bin` ("FBCH", `architecture/asset_pipeline.md`) plus every battle sheet they can name; FFSmith draws the party, and the 19 model ≥ 512 monsters (which have no `mon` file), from them in the original 640 × 384 battle coordinates. Which animation plays when was FFSmith's labelled approximation until 0.6.0; since then it follows the original (§8).

## 4. Android data quirks to keep — PRESERVATION

Android changed a few party poses against Mobile. They are Android's data, so engines draw them as they are:

- Record 1, sprite 3 (51, 51): animation 2 and the first walk frame (13.0) both show it, where Mobile shows two different cells (nearly identical drawings on most sheets).
- Record 1, sprite 12 (101, 51): the KO pose (animation 9, turned by the part's orientation 4) and two walk frames share it, so the KO pose lies 2 px right / 4 px up of where Mobile puts it.
- Record 9 (menus): the KO animation shows a standing drawing on the sheets checked.
- `_1` menu sheets exist for every sheet a menu can show: the job sheets (one per member file) and the members' and guests' own sheets (`fldchr1`–`3`, `13`–`29`, `141`, `179`, `183`).

## 5. Battle UI — FIDELITY (when an engine draws it)

`sysanm.dat` = i32 count + offsets + four `MtxAnmData` records over `sysimg0_0` (INP) / `sysimg1_0` (ICP) (**DATA + DEC**, `formats/mobile_graphics.md` §7):

- record 0 — a 183-sprite atlas: icons (`DrawIcon` / `DrawUVData`, natural size), the hand cursor (`DrawCursor` = sprite 0), window frames (`DrawWindowFrame(first)`: sprites first..first+7, corners at natural size, edges stretched with nearest sampling; `DrawWindow` uses first = 20, c:136399);
- `DrawWindow`'s body is drawn by code, not a sprite: a two-part vertical gradient, `#3f4586` → `#2a2b66` → `#4b4e7a`, 1 px inside the frame;
- record 1 — the act cursor and popups; record 2 — the crystals (`sysimg2`); record 3 — the eleven status overlays (`DrawBtlStatusAnime`), Mobile's `btlanm` bank 6 entry 0 redrawn;
- damage digits: `PlayDamageEfc` rectangles (16 d, row, 15, 15) on `sysimg1`; MISS at (8, 176 + 16 × language, 56, 16).

## 6. Files a port set writes — compatibility notes (both engines)

- Every ported image is written as the raw container **and** a PNG; FFSeraph reads `.dat` first (`image_assets.cpp`). ICPs carry the retail channel-marker pixel, which FFSeraph's permutation table accepts.
- Converted pixel art sets the filter bit (byte 3 = 1 → nearest); FFSeraph honours it (`nearest = b[3] & 1`). Retail UI sheets keep their own bit.
- Ported `btlanm_sp` records always give every animation ≥ 1 key (FFSeraph rejects zero-key animations; 17 ported records checked). Weapon records have up to 35 animations; converted effects append bank-4 records and textures from `efcimg2_1000_*` upward — no engine should cap those counts or ids.
- Ported effects / weapons / UI change `btlefc_sp.dat`, `btlanm_sp.dat`, `sysanm.dat`, `efcimg*`, `sysimg*`. **FFSmith's bake reads none of these except `btlanm_sp.dat` bank 0** (since 0.16.1, for the party records) **and `btlefc_sp.dat`** (since 0.17.0, verbatim, for the actor-bound layers — §8; it also bakes `mon*`, `fldchr*`, `mc*`, `TitleLogo`, `btlbg0_0`), so monster, background, tileset, character and party-sprite ports reach FFSmith, and so do ported effects' actor poses; the effects' images, weapons and the battle UI do not.

## 7. FFOracle parser note — CONTRACT CORRECTION (FFOracle side)

`parse_btl_anm` reported frame rectangles transposed (fixed in 0.15.3); `parse_field_anm` still does, by design (contradictions #63). FFSeraph reads the engine order already. FFSmith's bake is unaffected: `sheet_anim` uses frame sizes and part offsets only. The Animation tab's *Seed from field_anm* seeded one static entry (57) transposed; fixed in 0.16.1 (it swaps the pair back). No `sprite_grid.json` override had been written from it.

## 8. Battle presentation: which pose plays when — FIDELITY (both engines; FFOracle 0.17.0)

Full write-up: **`formats/battle_presentation.md`** (ARM-verified models `ffd/battle/presentation.py`, vectors `battle_presentation_vectors.json`). What matters for an engine:

- **Most action poses are effect keys, not gameplay calls.** The swing (4 → 10 → 0, facing 8), the cast (8), the hit reaction (7) and its shake are written into the actor's object by the layers of `btlefc_sp.dat` effects bound to it (`SetViewParam`'s object block: position from the layer's anchors, animation id, time = start + speed · (frame − key), facing XOR the mirrored side, colour, rotation, scale). Gameplay itself sets only 0, 1 (Defend), 8 (item), 9 (KO), 13 (every move) and 14 (victory). **ARM.**
- **The resting pose** (`SetChrWaitAnim`): KO 9 → weak 3 (`+0xb4 & 0x594f`, `+0xb8 & 0x20000001`) → 1 (`+0xb8 & 0x13900000`, `+0xc1` bit 0) → the `+0x638` override; 10 / 0 when `+0xb8` bit 17; the party's run-away pose 13 while Escape is held. FFSeraph's `EnemyWaitAppearance` matches it for every case it covers. **ARM.**
- **Moves:** 12 px per frame (`|dx| / 12` frames, signed truncation), the walk cycle 13, the end pose one frame after the last step, the drawn position one frame behind; the step forward is `376 + 12·slot` and **stays 13** until the swing / cast replaces it; walking back faces left; entry runs in from home + 272 in 12 frames; escape runs to x 680. **ARM** (MovePos / Exec), **DEC + DATA** (the callers).
- **Pacing:** one action step per frame `IsBtlWait` leaves free (moves, checked effects, the frame counter); §7.1 lists the steps of each traced action. **DATA.**
- **Facing values 8 / 9 draw unmirrored** (`Flip` acts on 1..7 only): an attacker keeps facing 8 from the swing until it walks back. **DEC.**

**FFSmith 0.6.0** ports §2–§5 and replays §7.1 (bake from FFOracle 0.17.0: `data/btlefc.bin`, `data/btlact.bin`). **FFSeraph:** §1 (frame order and wait bits) and §5 (the bound-object writes; its effect player already evaluates the layers) are the next pieces for appearance, ATB and action presentation.

