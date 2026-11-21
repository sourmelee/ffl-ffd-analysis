# Format & behaviour: Mobile battle effects (`btlefc.dat`) and their Android counterparts

[Documentation home](../README.md) · [Section index](README.md)

*Added 2026-10-06 (FFOracle 0.15.0; weapon swings §6 0.15.1). Code: `ffd/mobile/effects.py` (the Mobile engine), `ffd/effects/archive.py` (Android archives), `ffd/ports/effects.py` (conversion). Verified with the JVM oracle (`../development/jvm_oracle.md`, family `effects`). Porting: `../development/ports.md` §"Battle effects". Android side: `effects.md`.*

Mobile is the authority for nothing here except Mobile itself. The Android pairing is stated with its evidence.

## 1. The engine — HIGH (jar-exact)

Three classes of the jar make an effect. `class_16` owns the pools and runs them.

| Class (jar) | Role | Methods |
|---|---|---|
| `class_12` (`g`) | an **effect**: one `btlefc.dat` record | `method_533` parse, `method_540` start, `method_543` one frame, `method_544` followers, `method_539` anchor point |
| `class_4` (`p`) | a battle **object** every layer drives | `method_80` place, `method_81` linear move, `method_82` curve (`class_20.method_968`), `method_83` wobble, `method_84` update (orbit, FastMath sine) |
| `class_18` (`a`) | the object's **picture** | kind 0 one image + rectangle, 1 `btlanm.dat` animation (`mobile_graphics.md` §2), 2 filled rectangle, 3 nothing; `method_840` clock and tweens, `method_841` draw |

**One battle frame** (15 fps; `class_16` around c:1697): every effect's `method_543` (`method_631`, which also frees effects that ended the frame before), every object's `method_84` (`method_626`, in allocation order), the followers (`method_632`), then the background flash `field_534` (`method_598`).

**Drawing** (c:1793–1850): the flash fill is queued at priority 0 (`method_599`), then every live object's picture (`method_627` → `class_0.method_24`). `class_0.method_3` draws priority buckets 0..11, in queue order within a bucket. Party actors have priority 2 + index, monsters 1, effect layers the caller's value (7 by default).

`ffd.mobile.effects.Engine` reproduces this loop; `render` draws a frame the way the oracle's stub does (integer alpha: `(c·a + d·(255 − a)) // 255`).

## 2. The record (`class_12.method_533`) — HIGH

`btlefc.dat` is a pack of 8 banks; a bank is an offset table of records (BE, offsets from the bank). All offsets below are BE s16 from the record start.

```
+0  s16 duration (frames)
+2  -> params:   s16 count, count x s16 offset (from the table after the count)
+4  -> motions:  same
+6  -> events:   u8 count | 0x80 wide, count x u8 (or s16 when wide) offset
+8  -> variants: u8 count | 0x80 wide, offsets -> per layer -> per image palette index
+10 u8 layer count, then per layer:
      u8 flags: type = flags & 3 (0 image, 1 object / animation, 2 fill, 3 none);
                bit 7 / bit 6: track 0 / 1 has a loop (u8 start, u8 end)
      s16 id: (kind << 12) | entry
      track 0 (params):  u8 n, n x (u8 frame, u8 param record)
      track 1 (motions): u8 n, n x (u8 frame, u8 motion record)
```

- **Param record:** u8 `a` (bits 0–1 visibility: 0 play, 1 hide, 2 frozen frame; 0x80 / 0x40 / 0x20 flip x / y / transpose; 0x10 tween to the next record), u8 `b` (0x40 alpha byte, 0x20 alpha 255, 0x80 priority byte, 0x10 alignment bits), then by type: image rectangle (4 bytes); animation id (+ speed or frame); fill RGB + w, h; then alpha / priority.
- **Motion record:** u8 mode (bits 0–1 anchor 0 screen / 1 base / 2 target, 2–3 follow flags, 4–5 / 6–7 horizontal / vertical alignment), s16 x, s16 y, u8 flags (1 linear move, 16 curve, 2 / 4 wobble, 8 orbit) and their operands.
- **Event:** u8 frame, u8 flags (8 / 16 / 32 / 64 background flash, 1 sound, 2 burst flash, 4 command: 1 release queued effects, 2 `method_726`).

**Layer sources** (`method_637`): image layers name a `bip.dat` group (kind 0–2) or `img_etc.dat` (kind 3) picture; animation layers name `btlanm.dat` bank *kind*. Kind 0 / 1 bind the **base / target object itself** (first such layer) or an **after-image** of it; kind 2 is the **weapon** (the item's picture when boot_data §13 lists it for the swing, `weapon_lookup`); kind 5 shows **monster** models. Palette variants come from the variant table (`method_536`).

**Effect ids in battle:** magic slots 0–2 play bank 4 (`field_166[k] − 1`, palette `field_167[k]`), slot 3 bank 1; weapon swings bank 2 (`(item 275[15] << 1) + actor + 2`), hits bank 4 (`275[16] − 1`, palette `275[17]`), battle scripts banks 1–6 (`method_800`), `method_638` / `method_639` banks 0 / 1. A hit on the party mirrors the effect (`method_534(10)`).

## 3. Quirks the model reproduces — HIGH (jar-exact)

- **An empty pack entry loads the next one.** `class_2.method_45` checks the sub-table at the entry's offset; for an empty entry that is the next entry's, so its picture appears. `chpk` sheets fall back to entry 2 instead (`method_646`). `img_etc` entries with nothing after them make `method_747` return −1, and `method_637` then crashes (`EffectUnavailable`).
- **Layer flips are not rigid.** `method_841` moves each part and *toggles* its attribute bits; once flips combine, a part ends up in an orientation no single transform of the whole animation gives. Converted animations therefore carry the jar's result per flip (`ffd.ports.effects.flip_part`).
- **Target after-images use the base's alpha flags** (`method_535(…, 2816)` for both kinds).
- **Pooled objects keep their tween state** (`class_18` fields 834–843 / 846–849 and `class_4` 62–65 survive `method_821` / `method_76`). The model is a fresh pool; the oracle family renews the jar's pools before each run.
- **Fill colours go to the screen graphics** (`method_975` sets `class_20.field_1032`'s colour, not the passed one); the oracle points `field_1032` at its image, as the battle does.
- **A sprite attribute above 7 crashes the draw** (`field_820[attr]`). Prologue (Chapter1) `btlanm` 4/43 frame 4 has attribute 233; effect 4:116 crashes there on the handset. Strict drawing raises `JarCrash`; lenient drawing uses the low three bits.
- **FastMath:** the stub (and the model) use float32 `sin` / `cos` in degrees. Real handsets used a vendor table, so wobbles and orbits may differ by a pixel on hardware (MEDIUM).

## 4. Verification

`tools/mobile_oracle.py effects`: every record of every bootable chapter starts in the jar and in the model with a party member and a monster in place. Both run frame by frame, and each 240 × 184 frame is compared by MD5. Every record runs once plainly, plus random runs with other caller parameters (palette variant, mirroring and flip flags, screen margins, weapon, priority, the other side of the battle, actor positions).

**Result (2026-10-06, `--random 3`): 6 176 runs, 128 488 frames, 0 mismatches.** The 56 runs where the jar throws (missing `img_etc` pictures, the attribute-233 frame) throw in the model at the same frame.

## 5. The Android counterpart — HIGH (data), MEDIUM (runtime)

The Android battle effects were made from these:

- **Same banks, same ids.** Mobile banks `[3, 101, 24, 16, 245, 20, 37, 71]` (Gladiator Hall) vs Android `[4, 107, 24, 17, 300, 21, 61, 158]`: Android extends every bank.
  - 484 of 512 spells play the same effect ids on both platforms.
  - Durations are usually exactly twice the Mobile ones (Android ticks at 30 Hz).
- **The 28 other spells** play Android ids split off from one Mobile record + palette (e.g. Mobile 4:99 palettes 0–7 → Android 247–254). `ffd.ports.effects.effect_pairs` reads the pairing from both magic tables.
- **Layers map one to one.** An Android kind-3 layer `(a, b)` is a Mobile animation layer `(kind, entry)`; `a` = 0 / 1 / 2 / 5 has the same special meaning (base, target, weapon, monster: `BattleClass::EffectPlay`, c:77002). An Android kind-1 layer is a Mobile image layer.
- **`btlanm_sp` banks** mirror `btlanm.dat`: Android `[10, 1, 9, 5, 150, 13, 3, 5]` vs Mobile `[9, 1, 9, 5, 103, 13, 1, 2]`.
- **Textures.** `efcimg{g}_{e}_{v}` is the HD redraw of Mobile `bip.dat` group *g* entry *e* palette *v*; group 3 = `img_etc.dat`. The texture key `(g + 1) << 24 | v << 16 | e` is the Mobile image-slot key.
- **Variants differ.** `EffectPlay` loads every texture with variant 0 and turns the effect variant into a colour transform (§23, 36 bytes, applied in `MtxEfcData::Draw`). Mobile swaps palettes. Weapon pictures are the exception: `ReadWeaponImage` uses the item's palette.
- **Party battle sprites** are `fldchr` sheets under `btlanm_sp` bank 0 (`BattleClass::ReadBtlPlayerModel`, `GameClass::ReadPlayerJobModel` in menus), like Mobile's `chpk` + `btlanm` bank 0 (`animations.md`).

## 6. Weapon swings — HIGH (data, Mobile), MEDIUM (Android runtime)

*Added 2026-10-06 (FFOracle 0.15.1). Code: `ffd/ports/weapons.py`. Porting: `../development/ports.md` §"Weapon art".*

**Mobile.** `method_637` case 2 loads `btlanm.dat` bank 2 entry *e* and binds `bip.dat` group 0 picture `item.field_275[11]`, palette `[12]`, when boot_data §13 lists that picture for *e* (`weapon_lookup`). Without a weapon (item ≤ 0) it checks picture 0, palette 0 — so the knife / rod swing (entry 0, pictures 0, 6, 16) shows picture 0 unarmed.

**Android.** `BattleClass::EffectPlay` case 2 (c:77163–77212):
- loads `btlanm_sp` bank 2 entry *b* (`MtxAnmCtrl::SetAnimeData`);
- without a weapon (`param_7 < 1`) binds nothing: unarmed swings draw no picture;
- else `IsWeaponAnimeSetOK(b, item+0x4e)` reads the same §13 table (byte-identical to Mobile in every chapter) and `ReadWeaponImage(item+0x4e, item+0x50)` loads `efcimg0_{image}_{palette}` (texture key `0x1000000 | palette << 16 | image`) into **every** image slot of the animation.

The default case skips image binding for bank 6 entry 0 (c:77240; the status-effect sheet the caller binds), and `LoadBtlEffectImageData` is never called. So `efcimg0_*` and `btlanm_sp` bank 2 have no other reader.

**The nine swing animations** (Gladiator Hall), by §13 row:

| Entry | Pictures (§13) | Mobile animations | Android animations |
|---|---|---|---|
| 0 | 0, 6, 16 | 2 (held, attr 7 / attr 0) | 1 |
| 1 | 1, 2, 3, 7, 14, 15 | 2 | 1 |
| 2 | 4 | 1 | 1 |
| 3 | 5, 13 | 3 (+ a 4-frame spin) | 1 |
| 4 | 8 | 4 (bow, drawn bow, two arrows) | 3 |
| 5 | 9 | 3 (harp, two note bursts) | 3 |
| 6 | 10 | 2 (coiled, lashed) | 2 |
| 7 | 11 | 1 (2-frame loop) | 1 |
| 8 | 12 | 2 | 1 |

Android poses fewer animations and flips them with the layer. Mobile poses the flipped variants through the jar's non-rigid layer flips.

**Pictures.** Mobile has 1 palette for pictures 0 and 12 and 12 for the rest. Android keeps the same palette numbering (index *k* ↔ palette *k*; several Android variants reuse one drawing) and adds eleven drawings as palettes 12–14 of pictures 2, 3, 4, 8, 9, 15 and 16, for fourteen items: Ultima Weapon, Excalibur, Ragnarok, both Grams, Apocalypse, Mutsunokami, Abel's Lance, Longinus, God Hand, Artemis Bow, Loki's Harp, Galatine and item 470. On Mobile these items use ordinary palettes (e.g. Excalibur `2/5`, Ragnarok `2/2`); the other 216 items with a weapon picture have the same picture and palette on both platforms.

## 7. Open

- Mobile's after-images and background flashes have Android equivalents (child animation controllers, event layers), but they are not converted yet (`../development/ports.md`). Weapon layers are converted when the weapon port is in the set (§6).
- How the Android battle treats a record whose layer count, textures and animations all changed is verified only through FFOracle's Android effect model (MEDIUM). In-game runs are pending (M10).
- Five Chapter 4 bank-1 effects (1:57, 1:58, 1:72, 1:73, 1:79) animate past the end of their `btlanm` data; the jar throws on them (`method_840`). The other chapters' copies play.
