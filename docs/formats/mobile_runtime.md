# FFL Mobile runtime — preservation spec and Android deltas

[Documentation home](../README.md) · [Section index](README.md)

*Added 2026-10-05 (FFOracle 0.14.0). Code: `ffd/mobile/` (models), `tools/mobile_oracle.py` + `tools/jvm_oracle/` (verification), `ffd/services/mobile.py` (Workbench). How the oracle works: `../development/jvm_oracle.md`. Pictures, animations and battle backgrounds: `mobile_graphics.md`; porting Mobile assets: `../development/ports.md`.*

**Authority.** The Android build stays the authority for FFSeraph and FFSmith. This document preserves how the original Mobile game (*Final Fantasy Legends: Warriors of Light and Darkness*, NTT DoCoMo i-appli, 2010–11) works and records where it differs from Android. Nothing here changes an Android contract. A Mobile ↔ Android difference is a **platform delta**, not a correction, unless it is labelled CONTRACT CORRECTION.

**Source.** The source is the user's own `Final_Fantasy_Legends.jar` and chapter scratchpads, run under stub DoJa classes (the JVM oracle). Readings come from a decompile of *that* jar. The older research decompile (`Mobile/Decompiled_Java_Classes`) is a different, earlier build: 34 fields and 31 methods carry other obfuscated names, and several rules changed. A jar index (`ffd.mobile.symbols.build_jar_index`) maps research names to jar identities. Decompile names (`class_16.method_711`) are used throughout, with the jar identity next to them (`c.b(Lb;Z)V`).

**Labels.**

- HIGH = jar-verified by the oracle (bit-exact on random and retail inputs).
- MEDIUM = read from the jar decompile but not executed.
- LOW = inferred.

## 1. Verification summary

All counts are runs of the original jar against the Python model. "Mismatches" covers return values, every field of every touched object, RNG draw counts and exception parity.

| Family (`mobile_oracle.py …`) | Routine(s) | Cases | Result |
|---|---|---|---|
| `rand` | `GameClass.Rand` `j.g(I)I` | 300 cases / 1 855 calls | 0 mismatches |
| `tables` | every boot_data record table, 5 bootable chapters | ~143 000 fields | 0 |
| `saves` | slot reader / writer / loader, checksum | 8 retail + 75 synthetic slots | byte-identical round trip |
| `progression` | SetJobStatus → equipment totals (`j.a(Lm;Z)V`) | 600 | 0 |
| `ap` | AddAp (`j.b(II)Z`): job points, job levels, learning | 1 500 | 0 |
| `battle` | 8 routines (§4) | 9 750 | 0 |
| `maps` | map bytes `j.a(I)[B`, loader `i.a([I)Z`, capk | 522 records + 506 loads | 0 (16 maps need non-title state) |
| `fieldvm` | event dispatcher `i.b([B[I)V`, data / flow ops | ~4 400 | 0 |
| `text` | `sysmes.dat`, tag expansion `j.a(I)String` | 2 200 | 0 |
| `fieldchr` | field charas: `i.a(I)I` / `i.b(I)I` / `i.e([I)I`, `i.d([I)V` (`method_262`), `i.d([II)V` + `i.b([I)Z` (`method_244` / `230`), `class_18` draw (`mobile_graphics.md` §8) | 61 989 | 0 |
| `xplat` (no JVM) | Mobile model vs Android model, same inputs | 1 500 per routine | deltas in §4.3 / §5.4 |

Fixtures:

- `tests/fixtures/mobile_rand_vectors.json`
- `mobile_battle_vectors.json` (90 vectors)
- `mobile_fieldvm_vectors.json` (120 vectors)
- `mobile_field_chara_vectors.json` (480 vectors: 160 `ids`, 160 `draw`, 160 `action`; replay `ffd.mobile.vectors.replay`)

They hold synthetic inputs and the jar's outputs only. `tests/test_mobile.py` and `tests/test_mobile_field_chara.py` replay them and have a retail tier and a live tier (`FFL_JVM_TESTS=1`).

## 2. Data

- **boot_data** (HIGH): Mobile §n = Android §(n+1) for n = 1..5.
  - §0 chapter table.
  - §7 level table.
  - §8 monsters.
  - §9 / §12 map / chip pack directories.
  - §11 help pages.
  - §14 location-name pairs.
  - §18 field constants: NPC speed range at 49/51, map-id range at 136/138.

  The labels in `ffd/boot/sections.py` now come from `ffd.mobile.tables.SECTION_LABELS` (CONTRACT CORRECTION: the old Mobile labels mis-named §0, §7, §8, §11 and §14).
- **App-data versions.** The Prologue and Online dumps are version 6, with a 51-byte magic body (`field_166[0..2]` u8). The other chapters are version 8, with the Android-identical 54-byte body. The oracle upconverts v6 so the v8 jar can boot it.
- **Record bodies.** The v8 item, magic, ability, command, job and monster bodies have the Android body layout. The Android decoders and the engine loaders (`Item/Magic.from_body`) apply unchanged. The Data Browser relies on this.
- **`sysmes.dat`** (jar resource, HIGH):
  - Format: s16 count, then s16-length SJIS strings (5 stale trailing bytes).
  - 439 messages; `<tag n>` substitutions per `ffd.mobile.text.TAGS` (nestable).
  - `dbgmes.dat`: u8-length strings that no code loads.
- **`bsc.dat`** (HIGH): the Android container minus the bank-count word, with a big-endian 12-byte header. See §7.

## 3. RNG (HIGH)

`Rand(n)` is `((nextInt() & 0x7fffffff) >> 1) % n` on `java.util.Random`. `Rand(0)` returns 0 and draws nothing. Feeding the Android model the raw values `(nextInt & 0x7fffffff) >> 1` makes every draw identical. This is how the differential (§4.3) shares one RNG stream.

## 4. Battle

### 4.1 Actor struct (HIGH)

`b` (decompile `class_17`) is the Java original of Android's BTLACT.

- The C++ struct keeps the Java field order up to +0x150.
- Android then inserts the fixed-damage pair (+0x154 / +0x158), so Mobile `field_744`.. sit 8 bytes lower.
- The full mapping is `ffd.mobile.xplat.ACTOR_LAYOUT`.

Member `m` (`class_7`) maps onto MEMBER_STATUS (`MEMBER_LAYOUT`). Android has one extra word at +0x258, between the on-hit status and the status immunity. The Android derivation never writes it (0), and Mobile's two-handed swing sets the on-hit chance to 0, so the two agree.

### 4.2 Routines (HIGH unless noted)

| Model (`ffd.mobile.battle`) | Jar | Decompile | Android counterpart |
|---|---|---|---|
| `stat` | `c.d(Lb;II)I` | method_818 | `magic.get_character_param` |
| `element_point` / `race_point` | `c.a(Lb;I)I` / `c.b(Lb;I)I` | method_704 / 705 | `physical.calc_element_point` / `calc_race_point` |
| `revision` | `c.a(Lb;IZ)I` | method_706 | `calc_revision_dmg` |
| `phys_damage` | `c.a(Lb;Lb;I)I` | method_710 | `calc_physic_attack_dmg` |
| `normal_attack` | `c.b(Lb;Z)V` | method_711 | `set_normal_physic_attack` |
| `spell_attack` | `c.a(Lb;ZZI)V` | method_712 | `set_normal_magic_attack` |
| `magic_hit` | `c.a(Lb;Lb;Z)Z` | method_713 | `is_magic_hit` |
| `magic_power` | `c.a(Lb;Z)I` | method_714 | (inline in CalcMagicDmg) |
| `ability_damage` | `c.a(Lb;Lb;)I` | method_715 | `calc_magic_dmg` |
| `add_status` / `dispel` | `c.a(ILb;Z)Z` / `c.B(Lb;)V` | method_717 / 718 | `calc_add_status` / SetMagicDamage special 4 |
| `magic_damage` | `c.a(Lb;Lb;)V` | method_720 | `set_magic_damage` |
| `magic_attack` | `c.D(Lb;)V` | method_721 | (the per-target loop) |
| `rebuild_side_mods` | `c.N()V` | method_816 | `status.calc_battle_field_param` |
| `build_targets` / `live_targets` / `split_damage` | `c.y` / `c.c()I` / `c.a(III)I` | 695 / 697 / 696 | target list / `count_live_targets` / `calc_target_div_damage` |
| `select_hand` | `c.i(Lb;I)V` | method_749 | `set_use_weapon_param` |
| `add_hp` / `add_mp` / `clamp_hp_delta` | `c.d(Lb;I)V` / `c.e` / `c.z` | 707 / 709 / 708 | `add_damage_hp` / `add_damage_mp` |

### 4.3 Mobile ↔ Android (differential `xplat`, 1 500 random cases per routine)

| Routine | Agreement | Delta |
|---|---|---|
| physical damage, normal attack, normal magic attack, magic hit, magic damage (CalcMagicDmg), field songs | **100 %** | — |
| SetMagicDamage | 99 % | **FIDELITY.** When a timed status (mask `field_159[7]`) is blocked, Mobile always sets the target's result bit1 ("miss"), even after the spell hit (result bit0). Android sets it only when bit0 is clear. Only the result word differs. |

Deltas found by reading the jar (structural, not reachable in the differential):

- **No fixed-damage path** (Android BTLACT +0x154 / +0x158) on Mobile. HIGH (struct layout and code).
- **Party member with 0 max HP and an HP-proportional weapon bonus** (modifiers 26 / 27): Mobile divides by zero and the jar throws. Android guards (`p = 0`). HIGH (code).
- **Critical hit** (inside the attack command `c.method_765`). Mobile: `Rand(99) < 5` when a weapon is in hand 0 (also when dual-wielding), else `< 3` (unarmed or hand 1 only — enemies included). The gate is the same as Android's: no mini/toad, act bit11, result 0x9000000 clear. Android: enemies 5 %, party 5 % one weapon / 8 % two-handed / 3 % unarmed or dual, on `Rand(10000)`. MEDIUM (decompile-read).
- **Element forced mode.** Android's `CalcElementPoint` takes a `phys` flag, but every Android caller FFOracle models passes true. Mobile has no flag and always applies the mode, so the two agree in practice. HIGH.
- **InitBtlStatus** (pre-emptive / ambush roll, escape hold time), **CalcMyTimer** (`c.method_702`), the field-song rebuild and the timed-status loop all equal Android. MEDIUM for the first two (decompile-read), HIGH for the rest.

## 5. Field

### 5.1 Maps (HIGH)

Map `id` → `mpk{n}.dat[offset : offset + size]` (boot §9). The record layout is in `ffd/mobile/maps.py`: header, tile layers, attribute nibbles, encounter areas, NPCs.

- Byte 0 holds the **explicit NPC-section offset** (`4 + s32`). FFOracle's earlier extractor recomputed it; on retail data the two always agree.
- A map with no tile-layer flag carries **no tile bytes**. The old extractor assumed 1 byte per tile and misread one retail map (id 10000). Fixed in `ffd/events/mobile.py` and `ffd/maps/mobile.py`.
- The "trigger zones" are the **encounter areas**: GetReference target 18 reads them, as on Android.
- `capk.dat`: per tileset, s16 count, then per tile an s32 + u24 → the 11 decoded fields (`parse_capk`), then two trailer bytes.
- Id range: the loader returns false outside §18's range (0..9999 in every chapter).

### 5.2 Event VM opcodes (HIGH)

The dispatcher is `i.b([B[I)V` (`class_10.method_482`). It has **94 opcodes**; 31 more are accepted and ignored. Layouts and names are in `ffd.mobile.events.MOBILE_EVENT_OPCODES`. Every retail command of the five bootable chapters (≈ 44 000) has exactly the operand length the table gives (`check_layouts`).

CONTRACT CORRECTION (`ffd/events/opcodes.py`):

- Its Mobile notes cited `class_16.method_785`, which is the battle-script VM.
- 0x05 is a no-op on Mobile (tagged "[Mobile] SetLightingMode").
- 0x07 / 0x08 exist on Mobile too (tagged "[Android]").

Mobile-only opcodes: 0x0c (member ability slots), 0x15 (one entry-list bit), 0x3e (item-select dialog), 0x5c (member flag). Android adds 0x96, 0xa0, 0xa1, 0xaa and 0xab.

Operand-width deltas against the Android fmt strings:

| Op | Mobile | Android (fmt in `ffd.events.opcodes`) | Note |
|---|---|---|---|
| 0x00 SetMessage | arg u8 | arg s16 | Android ARM-verified |
| 0x2a SetFade | frames u8 | frames s16 | Android ARM-verified |
| 0x32 WaitFrames | u8 | s16 | Android ARM-verified |
| 0x34 BGMFade | u8 | s16 | Android ARM-verified |
| 0x35 PlayBGM | ids < 50 | ids < 100 | |
| 0x22 / 0x23, 0x2f, 0x43, 0x50, 0x55, 0x64, 0x69, 0x72, 0x74, 0x79 | see table | Android fmt differs | Android fmt not ARM-verified (LOW) |

### 5.3 Data layer (HIGH)

`ffd.mobile.field_vm` covers variables, flags, GetReference targets 0–4/9/10/15/16/18, CalculateVariable, CheckCondition, ScriptIf, Jump, RandomJump, BulkSetVars, AddMoney and OpenShop. All are jar-verified.

### 5.4 Mobile ↔ Android data layer (differential, 3 000 cases)

Identical:

- arithmetic (Java and C agree on truncation, wrap, `/0 → 0`);
- conditions;
- the ScriptIf layout and "jump when the condition fails";
- the reference target numbers;
- RandomJump;
- the bulk set.

Deltas:

- **Out-of-range indices** throw `ArrayIndexOutOfBoundsException` on Mobile. Android reads or writes neighbouring memory (FIDELITY).
- **Pages.** Android multiplies banks 1, 3 and 4 by six chapter pages. Mobile has one chapter per app, so no pages.
- **Bank 5.** Mobile has 2 variables (`j.field_987` / `field_988`) and one flag word. Android has the story bank, page register, scenario and language specials.
- **GetReference target 0** reads the constant table {0..9} on Mobile. Android's table is in the .so and not yet modelled (`vm_vars.get_reference` raises).

### 5.5 Shops (HIGH op, MEDIUM menu)

Op 0x4f takes **16** id slots (Android 64). The s16 after the type is the shop's title string. Buy and sell rules equal Android:

- price / 2;
- flags bit4 sells for 1;
- bit3 cannot be sold;
- 99 cap;
- magic is learned by the side.

Retail: 31 distinct shops (23 item, 8 magic) in the five bootable chapters.

## 6. Progression (HIGH)

- **SetJobStatus / equipment totals** (`ffd.mobile.progression`): the same algorithm as Android.
  - Attributes cap at 99 (Android 255).
  - Per-item bonuses clamp to 1..99 (Android 1..255).
- **Innate ability slots** (`j.b(Lm;Z)V`, new in the jar build): the job's innate abilities, each upgraded to a learned ability of the same group with a higher rank (ability flag bit2).
  - The first transcription of SetJobStatus missed the upgrade loop. The random cases never reached it; AddAp's learning path did, and it is fixed.
- **AddAp** (`j.b(II)Z`):
  - Points are an s16.
  - The job level rises while the points reach `field_251[level]`.
  - Each level grants (1 ability, 2 magic, 3 reported bonus).
  - At the cap (20 / chapter cap `j.field_985` / member cap) the points reset to 0.
  - Party slot 5 throws: the lineup has 5 entries.
- **Saves**: `ffd.mobile.saves`. Slot bytes 1426..1428 are the **unlocked-jobs bits** (`j.field_1002`), renamed from `members_joined`.

## 7. Battle scripts (HIGH lengths, semantics as Android)

The VM is `c.method_785`. It reads the same operands as Android for every opcode, IF sub-op, ACTION_RANDOM and ATTACK sub-op, with two exceptions:

- **EFFECT 0x1b has 6 operand bytes** (no `p7`). Run on Mobile data, the Android disassembler drifts in 14–21 scripts per chapter; the Mobile decoder (`ffd.mobile.bsc`) stays on boundaries in all of them.
- **0xf3 has no handler**: it ends the script, like every unhandled byte.

## 8. Workbench

The Data Browser, Script Tools and Battle Sandbox have a **platform switch** (Android | Mobile + chapter scratchpad):

- **Data Browser**: Mobile tables with the Android decoders, plus Mobile shops and AP calculator.
- **Script Tools**: Mobile maps / NPC commands with the Mobile opcode table and usage index, plus Mobile battle-script listings. There is no stepper, because the reference VM is Android's.
- **Battle Sandbox**: the "Mobile ↔ Android" page runs the differential.

## 9. Open

See `../reverse_engineering/unresolved_questions.md` §Mobile:

- ATB / scheduler, escape and rewards execution under the oracle;
- critical-hit execution (MEDIUM above);
- semantics of the four Mobile-only event ops;
- MFi → MIDI;
- the 16 maps whose loader needs in-game state;
- the Online chapter, whose `snd.dat` is a truncated zip, so it cannot boot.
