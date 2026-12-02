# Asset Pipeline — Authoritative Baked-Bundle Specification

[Documentation home](../README.md) · [Section index](README.md)

*Audit 2026-06-10 (rev. 2026-10-13, FFOracle 0.21.0: FABJ; rev. 2026-10-21, FFOracle 0.31.0: map format **FFM7**, `data/capk.bin`, every battle background; rev. 2026-12-02: FMN3 AP, FABJ v2 modifiers, FUSE v2 shop prices and optional speaker banks). This supersedes the "Bundle layout (v0 draft)" in `Engine/docs/ASSET_PIPELINE.md` (kept there for its principles/symbiosis rules). Writer: `ffd/android_export/ffsmith_bake.py`. Reader: `Engine/src/data/bundle.cpp`. Incompatible record changes require updating both and bumping the relevant magic.*

All baked integers are **little-endian** unless noted. `pstr16` = u16 length + bytes (UTF-8).

## Bundle layout

```
out_dir/
  manifest.json                 version, source, maps/tilesheets/sprites TOC, counts
  maps/g{G}_p{P}_m{M}.ffmap     FFM7 baked maps
  data/common_events.ffmap      map 10000 (CallEvent pool, 26 routines) as a 1×1 FFM7 shell
  tex/mc{N}_{V}.tex             FTEX tilesheets (only those referenced by baked maps)
  sprites/fldchr{IMG}_{VAR}.tex FTEX character/object sheets (those referenced by events, plus the battle sheets of data/btlchr.bin)
  text/msg{N}.bin               FMS2 dialogue banks (one per map group seen)
  text/names{N}.bin             optional FMS2 speaker-name banks
  text/font.tex + font.meta     FTEX atlas + FMET metrics (DejaVuSansMono, ASCII 32+95)
  ui/title.tex, ui/btlbg.tex    title logo (currently FFL logo) + battle background 0 / 0 (older engines)
  ui/btlbg{BG}_{V}.tex          every battle background (FFOracle 0.31.0+; ScriptEncount p1 / p2, BSC LOAD_BG)
  audio/snd0_{id}.wav           BGM, IMA-ADPCM (ffmpeg transcode of OGG bank 0)
  audio/snd2_{id}.wav           SFX (bank 2)
  data/*.bin                    tables below (data/btlefc.bin: btlefc_sp.dat verbatim; data/equip.bin: FEQP; data/use.bin: FUSE; data/ability.bin: FABJ; data/capk.bin: capk.dat verbatim)
```

## Per-file formats

**FTEX**: `"FTEX" u32 w, u32 h, w*h*4 RGBA`.

**FFM7** (`load_ffmap` accepts FFM0–FFM7; features gate on the version digit):
```
"FFM7"; w u16; h u16; n_layers u16   (n_layers = the layers with tiles, in engine order)
mc_slot0 i16; var_slot0 u16; mc_slot1 i16; var_slot1 u16
reserved u32: byte0 = overhead threshold (FieldClass+0xdc2c)
              byte1 = field_bgm (255=none)   byte2 = battle_bgm   byte3 unused
[FFM4] spawn_x u8, spawn_y u8, spawn_dir u8   (255 = none; FieldClass+0xdc48..54)
[FFM5] n_enc u8; n × { set_id u16 (formation id, story-bank section), rate u8,
       x u8, y u8, w u8, h u8 }   random-encounter areas (LoadEncountData c:119075)
per layer: w*h × u16 tile word (low=tile, high=slot 0/1)
event_len u32 + raw event-region bytes        (legacy; superseded by events block)
[FFM1+] has_pass u8; if set: w*h × u8 pass nibble (0 = solid; from capk word A & 0xF, layer-0 tiles)
[FFM2+] n_events u16; per event:
    [FFM4] id u16
    x u8, y u8
    [FFM4] rect w u8, h u8 (0→1)
    type u8, boot u8, img i16, var u8
    [FFM3+] appear[31]                          (CheckEventAppear block, header bytes 9..0x27)
    [FFM6] move_type u8, facing u8, chara_flags u8, speed u8, off_x u8, off_y u8, freq u8
                                                (NPC movement block, header bytes +0x35..+0x3b;
                                                 InitEventDataOfChara c:119752 — spawn tile =
                                                 rect origin + off; move_type 2 wanders confined
                                                 to the event rect, GetPassFlags c:117339)
    n_scripts u16; per script: len u16 + bytecode (BE operands — see formats/events.md)
[FFM7] chip block (after the events; `_chip_block`, from `ffd.field.map_header.load_map_info`,
       ARM-verified):
    clear_chip i16                (FieldClass+0xdc20: drawn outside a non-wrapping map, layer 0)
    spawn_layer u8                (+0xdc48)
    teleport u8, terrain_bg u8, camera_clamp u8      (+0xdc30, +0xdc31, +0xdc32; formats/maps.md "Chips")
    battle_bg u8, battle_bg_variant u8, water_bg u8, water_bg_variant u8   (+0xad8, +0xadc, +0xae0, +0xae4)
    encount_ratio u8              (+0xad4: common event 262's per-step chance, ratio / 255)
    n_engine_layers u8            (every engine layer, with or without tiles; 0 = the header did
                                   not parse — the engine then treats the FFM layers as its own)
    per engine layer: flags u8    bit0 tiles, bit1 attribute plane, bit2 second plane,
                                  bit3 wraps x, bit4 wraps y   (layer record bytes 0, 2, 1, 3, 4)
    per engine layer with tiles and the attribute plane: w*h × u8 plane bytes
                                  (indices into s_AttributeEffectToFlags; the second plane has no
                                   retail user and no reader, so it is not baked)
```
The per-layer **wrap flags** (layer record bytes 3 / 4, `CheckMovePass` / `GetPassFlags`) are baked since FFM7; the three header booleans +0xdc30..32 are named (formats/maps.md "Chips"). Reader: FFSmith `load_ffmap` + `src/data/map_chips.cpp` (the chip world of `src/core/chips.h`).

**capk.bin** (FFM7 bakes): `capk.dat` baked **verbatim** — the chip records `FieldClass::LoadChipAttribute` reads for each map's two sheet slots (eleven words per chip: pass bits, **flags**, animation, terrain battle background + variant, minimap class; formats/maps.md "Chips"). FFSmith runs the ported `LoadChipAttribute` on it. **chipfloor.bin** (FCFL) is still written for older engines but is word 7, the terrain battle background — not a damage floor (contradictions #64); FFSmith no longer reads it. **chipanim.bin** (FCAN) stays as the older engines' animation table.

**FITM** items: `"FITM" u32 n`; per: id u32, name pstr16, desc pstr16, atk u16, def u16, item_type u8 (0 consumable/key, 1–15 weapon classes, 16 shield, 17–19 head, 20–22 body, 23 hands/acc). atk/def are the **decoded body[32] primary stat** (weapon ATK or armor DEF by item_type), 0.7.27 — replaced the old "ATK n"/"DEF n" description regex (`LoadItemData` @149955; 206/209 + 164/167 desc agreement).
**FCHR** chars: `"FCHR" u32 n`; per: id u32, name pstr16, equip 6×u16, job u8, level u8, str/spd/vit/int/mnd 5×u16, hp u16, mp u16, chpk u16 (field-sprite id).
**FMN3** monsters (0.10.0; loader also accepts FMN2 and old FMON): same FMN2 record plus trailing `AP u8` from monster body[14]. AP comes from `BattleClass::AddEnemyDropData` and contributes to the capped battle AP pool; citations and confidence: `formats/battles.md` "Rewards", HIGH / ARM.
**field_constant.bin** (0.9.0): `field_constant.dat` baked **verbatim** (306 B). It is also the engine's table of **reserved variable / flag indices** (FieldClass+0xfbc0 = GameClass+0x44c90): bytes 0x29..0x2e name the bank-0 variables `GetReferenceBattle` reads (retail 10, 11, 12, 13, 14, 60 — `battle_resolution.md` §8.20). Full byte map: `formats/field_constant.md`. NPC movement timing: walk-duration table @0x37 (8 × u8 ticks/step, speed clamped to [cfg[0x32], cfg[0x34]-1] per `CalcCharaAnimeSpeed` c:118074); wander-wait table @0x42 (u8 ticks, freq clamped to [cfg[0x3f], cfg[0x40]-1] per the `SetCharaAction` c:117759 wait-command branch). Retail values: walk {44,30,14,6,4,22,8,6}, wait {180,90,45,21,0}. The engine compiles in these decoded defaults, so pre-FFM6 bundles still run.

**FENC** encounters (0.7.26; from `form.bin` via `parse_form_bin_android`): `"FENC" u8 n_banks`; per bank: bank u8, n_recs u16; per record: formation_id u16, no_escape u8, battle_script i16 (bsc.dat id — unimplemented engine-side), n_enemies u8 × { enemy_id u16, x i16, y i16, flags u8 }, n_entries u8 × { slot u8, value u8, param i16 }.
**FSPL** spells (0.7.27 — gained an `element` byte): `"FSPL" u32 n`; per: id u16, type u8 (0 dmg / 1 heal), mp u16, power u16, **element u8**, name pstr16. Decoded from the magic body (`decode_magic_body`): mp = body[7], power = body[19], type from effect_cat body[16], element = body[31]. 251 real damage/heal spells (was an 11-entry hardcoded `CAST` list); status spells (effect_cat 5–8) are skipped pending an engine status system.
**FJOB** jobs (0.7.27, new): `"FJOB" u32 n`; per: job_id u16, hp_pct u8, mp_pct u8, str/spd/vit/int/mnd 5×u8. Per-job growth multipliers (percent of the FLVL base) from `decode_job_body` (body[9]/[10]/[11..15]); the engine scales `memberMaxHp`/`memberMaxMp` and level-up deltas by these (`SetJobStatus` @152572).
**FEQP** equipment rules (0.19.0, new; `_bake_equip_rules`; reader `Engine/src/data/bundle.cpp` `load_equip`, FFSmith 0.7.0): what the equipment rules read (`formats/equipment.md` §1). An absent file is fine (older engines ignore it; FFSmith then falls back to FITM's type and primary stat).
```
"FEQP"; version u32 (= 1)
u16 n_items;  per: id u16, type u8, flags u16 (item +0x26), job_mask u32 (+0x5c), stat 4×u8 (body 32..35 = +0x38..+0x3e), ability u8 (+0x19)
              -- items of type 1..0x17 and 0x19
u16 n_jobs;   per: id u16, equip_type_mask u32 (body 5..8), equip_class u8 (body 16), innate 6×u16 (body 18..23)
u16 n_chars;  per: id u16 (chara_set record), hand u8 (+0x33), lock u8 (+0x58)
u16 n_abil;   per: id u16, cost u8 (+0x10), equip_types u32 (+0x1c), flags12c u16 (+0x22)
```
Retail: 586 items, 33 jobs, 21 characters, 113 abilities (9.5 KB).

**FUSE** field item / magic use (`_bake_use_rules`; reader `Engine/src/data/bundle.cpp` `load_use`): what the Item and Magic screens read (`formats/field_use.md` §1, `development/contract_field_use.md` §2). FUSE v1 is the 0.20.0 schema; **FUSE v2** appends item and spell prices needed by in-game shops. Readers keep v1 compatibility. An absent file is fine (FFSmith then lists the bag with nothing usable and no magic).
```
"FUSE"; version u32 (= 1 or 2)
u16 n_items;  per: id u16, type u8 (+0x10), category u8 (+0x18), event u16 (+0x1a), spell u16 (+0x1c),
              use u16 (+0x20), flags u16 (+0x26), param i16 (+0x38), param2 i16 (+0x3a)   -- every item with a body
              v2 appends price u32 (+0x14)
u16 table_size (GameClass+0x343e0); u16 n_magic;
              per: id u16, category u8 (+0x10), level u8 (+0x11), cost u8 (+0x19), use u8 (+0x20), kind u16 (+0x22),
                   mode, src, formula, power, factor, special i16 (+0x24/+0x26/+0x28/+0x2a/+0x2c/+0x34),
                   event u8 (+0x3c), status_mode u8 (+0x3e), status_mask u16 (+0x40), flags u16 (+0x42), target u8 (+0x44),
                   v1: name u8 len + UTF-8 (English, system_message)
                   v2: price u32 (+0x14), then name u8 len + UTF-8
u16 n_cmds;   per: id u16, mode u16 (+0x1e), categories u32 (+0x20), side u8 (+0x2a), sort u8 (+0x2b), field u8 (+0x2c),
                   name u8 len + UTF-8
u16 n_abil;   per: id u16, cost u8 (+0x10), command u8 (+0x16), level_mask u16 (+0x18), flags u8 (+0x24),
                   category u8 (+0x14), priority u8 (+0x15)
u16 n_links;  per: spell u16, learned_if u16       (boot §10, IsMagicLearn)
u16 n_chars;  per (chara_set id order): u8 n + n×u16 learned abilities, u8 m + m×u16 spells (section 2),
                   u8 k + k×u16 ability cells (the record's list, non-zero)
```
Retail: 640 items, a 512-spell table, 50 commands, 113 abilities, 10 links, 21 characters (v2 adds 4 bytes per item/spell record).

**FABJ** abilities and jobs (0.21.0; `_bake_ability_rules`; reader `Engine/src/data/bundle.cpp` `load_ability`, FFSmith 0.10.0): what the Ability, Job and Formation screens and AP progression read (`formats/ability_job.md` §1, `job_progression.md`, `development/contract_ability_job.md` §2). An absent file is fine (FFSmith then builds the screens from FEQP / FUSE / FJOB with no learn tables and keeps its older stat code).
```
"FABJ"; version u32 (= 2; readers retain v1 compatibility)
u16 n; n bytes  the boot §8 level table as the game copies it (*(GameClass+0x213f8): HP / MP / stat
                bases at 9·L + 2 / + 4 / + 6, the EXP for level k + 1 as the BE u32 at 0x10 + 9·k)
u16 n_jobs;  per: id u16, side u8 (+0x10), equip_types u32 (+0x18), class u8 (+0x1c), growth 7×u8 (+0x1d..),
                  cells u8 (+0x24), innate 6×u8 (+0x25..),
                  20 × (AP threshold i16 (+0x2c), kind u8 (+0x54), id i16 (+0x68)),
                  menu_order u8 (+0x90), flags u8 (+0x91), name u8 len + UTF-8 (English, system_message)
u16 n_abil;  per: id u16, cost u8 (+0x10), category i8 (+0x14), priority u8 (+0x15), command u8 (+0x16),
                  equip_types u32 (+0x1c), flags12c u16 (+0x22), flags130 u8 (+0x24), sort u8 (+0x29),
                  sort_flags u8 (+0x2a), modifier1 type/value u8×2 (+0x25/+0x27),
                  modifier2 type/value u8×2 (+0x26/+0x28), name u8 len + UTF-8
```
Retail: a 1 289-byte level table, 33 jobs, 113 abilities (8.7 KB).
**FBCH** battle characters (0.16.1, new; `_bake_battle_chars`; reader `Engine/src/data/battle_chr.cpp`, FFSmith 0.5.0): what draws a party member or a party-style monster in battle (`docs/development/engine_notes_0_16.md` §3).
```
"FBCH"; version u16 (= 1); n_records u16                 btlanm_sp.dat bank 0, by entry
  per record: n_sprites u16 × (u u16, v u16, w u16, h u16)  rectangles on the bound fldchr sheet
              n_anims u16; per animation:
                n_loops u8 × (start i16, end i16, limit i16)       MtxAnmData loop table
                n_keys u16 × (duration i16, n_parts u8 × (sprite i16, x i16, y i16, orientation u8))
n_jobs u16 × (job_id u16, model0 u8, record0 u8, model1 u8, record1 u8)
                                                          boot §6 body[1..4] = struct +0x11 / +0x14 / +0x12 / +0x15
n_chars u16 × (chara_set id u16, own model u16, own palette u8, own record u8, job palette u8, variant u8)
                                                          chara_set bytes 186 / 187 / 189 / 190 / 173
n_monsters u16 × (monster id u16, sub u8)                  models >= 512 only; record = sub - 1 (body[59])
```
Not carried: each part's two unread shorts, colour and rotation, and the record's image bindings (retail bank 0: every part opaque white at 0°, one image bound) — an engine draws each record over the one sheet the rules choose. Battle sheets baked alongside, each only when its PNG exists (`LoadCharaImage` and FFSmith's `spriteTex` fall back to palette 0): every palette file of every job model, each member's own sheet (else palette 0), the Toad / Mini models 2 / 4 in each member's job palette (else palette 0), and `fldchr{model − 512}_{variant}` of every party-style monster (else palette 0). `manifest.json` counts them as `battle_sheets`. Additive: an older FFSmith ignores the file.
**btlefc.bin** battle effects (0.17.0, new; `_bake_battle_effects`; reader `Engine/src/data/btl_effect.cpp`, FFSmith 0.6.0): `btlefc_sp.dat` **byte for byte** (layout `docs/formats/effects.md` §1.1). FFSmith plays the layers of the action effects that are bound to actors (`docs/formats/battle_presentation.md` §5–§6); it does not draw the effects' own images yet.
**FBAC** battle action ids (0.17.0, new; `_bake_battle_effects`; reader `load_btlact`, FFSmith 0.6.0): which effects an action plays (`docs/formats/battle_presentation.md` §6), from the `LoadItemData` / `LoadMagicData` structs (`ffd/battle/actor.py` `Item.from_body` / `Magic.from_body`).
```
"FBAC"; version u16 (= 1); n_items u16
  n_items × (item id u16, motion i16 (+0x56), hit effect i16 (+0x58), variant i16 (+0x5a))
n_magic u16
  n_magic × (magic id u16, start effect u8 (+0x10), target effect i16 (+0x46), variant u8 (+0x4e), flags u16 (+0x56))
```
Every item / magic record with a body is listed (retail: 640 / 512). The engine uses `bank 2 / hand + 2 + 2·motion` (swing), `bank 4 / hit − 1` (hit flash; `hit < 1` none), `bank 3 / start − 1` (cast, when < 16) and `bank 4 / target − 1` (the spell on its target). `manifest.json` records both as `battle_effects` (`effects` = bytes, `items`, `magic`). Additive: an older FFSmith ignores both files; FFSmith keeps its 0.5.0 battle view without them.
**FLVL** levels: `"FLVL" u16 n_thr` + n×u32 cumulative EXP thresholds (boot §8 `[0x10+9i]` BE), `u16 n_rows` + n×(maxHP u16, maxMP u16) (§8 rows `[L*9+2]`/`+4`), then (0.7.28) `u16 n_stat` + n×u16 per-level **base-stat** (§8 row `[L*9+6]`). 98 thresholds + 143 rows. The base-stat block is a back-tolerant trailer (older loaders stop after HP/MP). The five attributes (STR/SPD/VIT/INT/MND) all derive from this single base via `SetJobStatus` per-job stat% (FJOB body[11..15]); see `formats/jobs.md`.
**FSG2** sprite geometry (was `FSGE`): `"FSG2" u16 n`; per sprite: img u16, mode u8 (0 char / 1 static / 2 grid / 3 multifile / 4 special / 5 battlechar / 6 directional), isObject u8 (0 not-object / 1 object-frame-0 / 2 object-loops), anchor px i16, py i16, nframes u16, then nframes × (x i16, y i16, w u16, h u16). Keyed by **sprite img id** (fldchrN) from `data/sheet_anim.json` (per-sheet classification), NOT by field_anm entry index. `static`/`grid` frames crop the bound `fldchr{img}_0` sheet; `multifile` frames are sibling `fldchr{img}_{k}` textures. Manual `sprite_grid.json` overrides still merge on top. Loader keeps `FSGE` back-compat. _Bundle-format bump: requires an FFSmith rebuild before re-baking._
**FCAN** chip animation: `"FCAN" u32 n_tilesets`; per tileset: mc u16, cnt u16; per chip: inner u16, type u8 (loop/ping-pong), frames u8, speed u8.
**FCFL** chip floor attrs: `"FCFL" u32 n`; per tileset: mc u16, cnt u16; per chip: inner u16, floor u8 (bit 0x10 = damage).
**FMS2** messages: `"FMS2" u32 n`; per: id u32, len u32, UTF-8 bytes (English slot of `msg{N}.msd`, with original text tokens preserved). FFSmith also reads legacy **FMSG** banks, which replaced simple character-name tokens with a generic placeholder. **HIGH:** text is no longer rewritten by the baker. **MEDIUM:** FFSmith resolves simple `<chaN>` tokens from baked default names; custom names and other token providers remain unimplemented. Rebuild FFSmith before re-baking; older engines cannot read FMS2.
**FMS2** speakers: optional `text/names{N}.bin` uses the same records keyed by message id, containing nonempty English speaker slots (`message * 12 + 3`) with tokens preserved. **HIGH:** slot selection follows `GetMessageData` and `ffd/text/field_text.py`; malformed or truncated input is rejected. Missing files mean no names, so older bundles still load, and older engines ignore these additive files; no record-format magic change is needed.
**FMET** font meta: `"FMET" cw u16, ch u16, cols u16, first u16`.
**FAUD** audio: `"FAUD" u16 count` + count loop-flag bytes (from `bgm_loop.dat`; flag 1 = loop whole track).
**FSTR** start table: `"FSTR" u16 n`; per: map u16, x u8, y u8, story u8 (boot §1 scenario records; record 0 = retail New Game. x/y are **vestigial** — the engine uses the map-default spawn).
**FINT** intro: `"FINT"` + pstr16 prologue text + pstr16 chapter label (extracted by content from msg0.msd).

## Engine-side persistent formats (written by FFSmith, documented here for completeness)

**FSAV v9** (`Engine/src/main.cpp`): `"FSAV" ver u8(9); map_key pstr16; x u16; y u16; facing u8; img i32; party_count u8 × {charIdx,hp,mp i32×3; equip i32×6; level,exp i32×2}; inv_count u16 × {id,count i32×2}; gil i32; blob_len u32 + SST blob`. Versions: v1 position only; v2 +party/inv/gil; v3 +equip; v4 +level/exp; v5 +script state. v6: `side u8` + both parties (`count u8` × the member record above); v7: per member of both parties `status u32, hp_bonus i16, mp_bonus i16, magic 32 B, abilities 16 B, cells 7 × i16`, then the bag's magic 32 B, abilities 16 B and the Recollect pool 5 × i32; v8: per member of both parties `job i32, jp i32, job_system u8, levels 20 × i8, caps 20 × i8, row i32`, then learned jobs (3 B); **v9**: per member of both parties, job AP (20 × i16), preserving it between job changes. Readers retain older versions; older saves start with zero AP.
**SST v1** (`script_state.cpp`): `"SST"+0x01` + fixed-order LE u32 dump of all flag/var banks + system specials + timer = 4,032 bytes total.

## Bake pipeline order (`bake()`)

capk → chipanim/chipfloor/capk.bin → per-map (parse chunk + engine header + pass grid + events + areas + chip block → FFM7; collect needed tilesheets/sprites) → tilesheets (variant-fallback, tolerates truncated mc34/mc60 sources) → battle characters (FBCH + the battle sheets it names) → battle effects (btlefc.bin + FBAC) → sprites → messages (groups seen) → font → ui → menu data tables (incl. FEQP) → intro → start → encounters (FENC) → common events → sprite geo → audio → field_constant → manifest. `--proper DIR` (fast, extracted folder) or `--obb FILE`; `--limit N`, `--only KEY`.

## Invariants

1. Engine never parses raw formats; toolkit defines correctness (byte/pixel-match gate).
2. FFM version bumps: **rebuild the engine before rebaking** (loader is backward- but not forward-compatible).
3. Pixel art is only ever integer nearest-neighbor scaled.
4. No original assets committed; bundles are user-baked.

**FMN2 (0.7.30):** monster record gained a trailing `sprite_id u16 + nframes u8`; **FMN3 (0.10.0)** appends AP u8 after those fields. Both retain backwards-compatible readers; monster sprites bake to `tex/mon{sprite_id}.tex` (horizontal idle-frame strip, frame_w = texW/nframes).
