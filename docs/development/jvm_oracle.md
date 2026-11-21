# The JVM oracle — running the original FFL Mobile jar

[Documentation home](../README.md) · [Section index](README.md)

*Added 2026-10-05 (FFOracle 0.14.0); display lists 2026-10-26. Java side: `tools/jvm_oracle/src/` (built into `tools/jvm_oracle/build/`, git-ignored). Python client: `ffd/mobile/jvm.py`. Families: `tools/mobile_oracle.py`, `tools/mobile_screen_oracle.py`. Findings: `../formats/mobile_runtime.md`, `../formats/mobile_graphics.md`.*

This is the Mobile twin of the ARM oracle (`arm_oracle.md`). It executes the user's own `Final_Fantasy_Legends.jar` (DoCoMo i-appli, class-file version 46) in a desktop JVM. The DoJa runtime is replaced by small stub classes. The game's code runs unmodified, apart from the clock and the RNG, and the Python models are compared with it routine by routine.

**Clean room.** The jar and the scratchpads are read from the user's disk at run time. Nothing from them is committed: no class files, decompiles, assets or table dumps. Exported vectors hold synthetic inputs and the observed outputs only.

## Requirements

- A JDK 11+ (`java` + `javac`, or `java -m jdk.compiler`). `ffd.mobile.jvm.find_java` also looks at `$JAVA_HOME`.
- The jar: `<project>/Mobile/Final_Fantasy_Legends.jar`, or pass `--jar`.
- The chapter scratchpads (`*.sp`): `<project>/Mobile/Scratchpads/`, or set `$FFL_MOBILE_SP` for the Workbench.

`ensure_built()` compiles the stubs on first use (`--release 11`, quoted @argfile paths, so spaces in the project path work).

## How it works

1. **Loading.** `GameLoader` is a ClassLoader that reads the game classes from the jar.
   - `Patcher` rewrites each class's constant pool: `System.currentTimeMillis` / `gc` and `Thread.sleep` / `yield` are redirected to `fforacle.jvm.Clock`.
   - Virtual time advances 66 ms per frame (15 fps). `Thread.sleep` advances the clock instead of sleeping.
2. **DoJa stubs** (`com.nttdocomo.ui/io/util`, `graphics3d`, `util3d`, `javax.microedition.io.Connector`):
   - a software `Graphics` with a 240×320 frame buffer (screenshots). Flip modes 4–7 turn the region the way the game's own corner table defines them (`class_18.method_842`: 4 = 90° counter-clockwise, 6 = clockwise, 7 = transpose, 5 = anti-transpose);
   - a 12-px `Font` (ascent 10, 6 px for ASCII and half-width katakana, 12 px otherwise, its `getLineBreak`) — the text checks' contract (`../formats/text_layout.md` §6);
   - GIF/BMP images through ImageIO;
   - `AudioPresenter` with a completion policy per bank (bank 0 never completes, bank 1 after 45 frames, bank 2 after 1);
   - a scratchpad served from the `.sp` body (64-byte dump header stripped);
   - `resource:///` from the jar;
   - **networking always fails** (offline).

   `Host` holds the screen, scratchpad, trace and audio bookkeeping.
3. **Frames.** The game thread runs its own loop. `Canvas.getKeypadState()` is the frame boundary: the thread parks there until the client steps it. Keys are scripted with `processEvent(0, key)` plus the held mask (DoJa key codes `0-9`, `*` 10, `#` 11, LEFT 16, UP 17, RIGHT 18, DOWN 19, SELECT 20, SOFT1 21, SOFT2 22).
4. **RNG.** `ScriptedRandom` replaces the game's `java.util.Random` field (`j.a:Ljava/util/Random;`). It is seedable, counts draws and can play a scripted sequence. Every family compares draw counts.
5. **Protocol.** JSON lines over stdin/stdout. Operations:
   - lifecycle: `load`, `boot`, `step`, `quit`;
   - access: `get` / `set` (paths like `["j","a:[Lm;",3,"c:[I"]`), `call` (any method by name + descriptor, args from JSON, optional `args_out` to read mutated arrays back), `new` / `fill` / `drop` (game objects as handles `{"h": name}`), `statics`, `snapshot`;
   - inspection: `rng`, `screenshot`, `trace`, `state`, `spdump` / `sp`, `audio`;
   - pictures: `hold` (keep the object at a path as a handle), `image` (write a `createImage` target as an ARGB PNG), `pixels` (an image's RGB bytes, or with `digest` only their MD5);
   - throughput and hygiene: `batch` (several requests in one round trip, results in order), `renew` (replace every element of an object array with a fresh instance — pooled objects keep stale fields), `clear` (null a range of an object array, e.g. image slots);
   - display lists: `glog` (`{"on": bool}`: switch logging; returns and clears the log), `ihash` (identity hashes of the objects at some paths — which picture a queue entry holds).

   The default charset is MS932, so SJIS text decodes as on the handset.
7. **Display lists** (2026-10-26). With `glog` on, `fforacle.jvm.GLog` records every drawing call
   of the stubs — `Graphics` (fills, lines, pixels, images with their region / alpha / flip,
   colours, clips, origin, fonts and strings), `Image.setAlpha` / `setTransparent*`, and
   `Graphics3D` (`setPerspectiveView`, `setTransform`, `setFog` with the `Fog`'s mode / near /
   far / colour, `renderObject3D` with the primitive's type, parameters, count, texture,
   vertex and texture-coordinate arrays, blend mode and transparency, `flushBuffer`) — as
   `[target, call, args…]`: the target is the tag of the Graphics' owner image (`screen` for
   the canvas), images and textures appear by their `tag` (the client names them: `buf0..2`,
   `slot<n>`, `tex<k>`, `chtex<k>`, `shadowtex`, `target`), floats as big-endian hex bits.
   `Primitive` keeps DoJa's per-type vertex counts (1 point … 5 quad strip); `FastMath` runs on
   `StrictMath`. `tools/mobile_screen_oracle.py` compares these lists with the models'
   (`ffd/mobile/draw_queue.py` `Recorder`).
6. **Scratchpad quirks.**
   - The Prologue / Online dumps carry app-data version 6. `offline_patch` sets header byte 6 to 8 and byte 11 to 1 in memory, so the game neither re-downloads nor resyncs.
   - `Host.filterResource` upconverts the v6 magic table (`field_166[0..2]` u8 → s16) so the v8 jar can read it.
   - ChapterOnline cannot boot: its `snd.dat` is a truncated zip from an interrupted download, and the game reports 初期化に失敗しました.

## Symbols

Obfuscated jar identities (`c.b(Lb;Z)V`) differ from the research decompile (an older build). `ffd.mobile.symbols`:

- `build_jar_index` aligns the two by declaration order plus initializer / allocation signatures (difflib);
- `decl_field_map` / `to_obf` / `to_decomp` translate data-class fields;
- `SYMBOLS` names the handful of statics the families use.

For reading the jar's own code, an exact decompile (Vineflower, one class per process — the whole jar exhausts 8 GB) renamed with the research names is the working reference. It stays local and is never committed.

## Families

| Family | Checks |
|---|---|
| `boot` | runs a chapter N frames (key script, screenshot, trace) |
| `rand` | `GameClass.Rand` |
| `tables` | every boot_data record vs `ffd.mobile.tables` |
| `saves` | slot reader / writer / loader, checksum rejection |
| `progression` | SetJobStatus → equipment totals |
| `ap` | AddAp |
| `battle` | 8 routines (`--kind phys,normal,spell,mhit,ability,mdamage,magic,sidemods`) on random actors installed as handles; the battle statics (side tables, flags, target lists, the 13 actor slots) set per case |
| `maps` | every map record, `--load N` maps through the loader (16 maps need in-game state — reported, not counted) |
| `fieldvm` | the event dispatcher on random VM state + ops |
| `text` | sysmes + tags |
| `images` | every entry × palette of every picture pack (`ene`, `bg`, `feimg`, `img_etc`, `chpk`, the 3 `bip` groups): `class_2.method_46` into an image slot, drawn by the stub Graphics, vs `ffd.mobile.images.entry_image` — 4 756 pictures, 0 mismatches |
| `bganm` | every battle background × palette: `class_16.method_608` + `method_609` vs `ffd.mobile.images.battle_background` — 83 backgrounds, 0 mismatches |
| `effects` | battle effects frame by frame: fresh pools (`renew`), cleared image slots, a party member and a monster set up as the battle does, then `class_16.method_637` and the frame loop / draw (`method_631`, `626`, `632`, `598`, `599`, `627`, `class_0.method_3`) vs `ffd.mobile.effects` — every record of every chapter plus `--random N` runs with random caller parameters; each frame compared by MD5 (`--save DIR` writes mismatching frames). 2026-10-06: 6 176 runs, 128 488 frames, 0 mismatches, 56 jar crashes reproduced |
| `fieldchr` | field charas (`../formats/mobile_graphics.md` §8): `--part ids` (`class_10.method_210` / `211` / `245` on random ids, charas and motion tables, AIOOBE recorded), `draw` (synthetic `class_18` records over synthetic paletted sheets, drawn tick by tick; half through `method_262` with a synthetic several-record §19, sheet slot and speed byte), `action` (`method_244` on live charas with synthetic motion words / tables), `choose` (every movement command on every live chara of `--maps N` maps, then up to six `method_230` frames), `retail` (every §19 record × animation through `method_262` over the sheets the chapter pairs it with); `--export` writes `tests/fixtures/mobile_field_chara_vectors.json`. 2026-10-20: 61 989 checks, 0 mismatches |
| `xplat` | Mobile vs Android models, no JVM |
| **field screen** (`tools/mobile_screen_oracle.py --part …`) | the field screen (`../formats/mobile_graphics.md` §9) on the reached field of Chapter 3, as display lists and state: `queue` (`class_0`), `ops` (0x2a / 0x2b / 0x2c / 0x2e / 0x74 / 0x43 / 0x72 / 0x6e), `update` (fade, flash, shake), `draw` (the tint, fade and flash fills), `encount` (mode 0x40001), `far`, `layers`, `charas`, `world` (3D camera, fog, ground), `boards` (billboards), `update3d`, `palette` (`class_2` programs, ops 0x27..0x29, a field update and a whole game frame), `frame` (`method_197` whole), `capture` (mode 0x40000, the flag-2 redraw), `transition` (the main loop's mode transitions, one `step`), `view` (op 0x42 there and back), `text` (`class_20`'s string routines, `class_5.method_150`, the printf `method_1145` on synthetic system strings), `fieldtext` (`method_310`, then the text entries of `method_197` after the scene's — no effects, tint, mini-map, fade or flash); `--export` writes `tests/fixtures/mobile_screen_vectors.json` (the synthetic parts). 3 974 checks, 0 mismatches (2026-10-27, `--n 200`); since 0.33.0 18 parts, 5 251 checks, 0 mismatches (`--export --n 400`, the map parts `--n 100`); 2 170 vectors |
| **menu** (`tools/mobile_menu_oracle.py`) | the menu screens (`../formats/menu_text.md` §11): seeded synthetic worlds (system strings, the layout table, jobs, items, magic, abilities, commands, members) and cases (the menu statics, registers, lists, synthetic `class_18` sprites) written into the jar, `class_5.method_135` vs `ffd.mobile.menu_text` as display lists, Java exceptions included; `--retail` keeps the jar's own tables (diff-only) — 3 000 + 300 retail cases, 0 mismatches |
| **btltext** (`tools/mobile_btltext_oracle.py`) | the battle text (`../formats/battle_text.md` §5): seeded synthetic menu worlds, monster names, `class_16` statics and 13 `class_17` actors written into the jar, `method_592` / `593` / `595`..`597` / `578`..`580` / `699` / `701` / `556` vs `ffd.mobile.battle_text` as display lists, Java exceptions, the final state and the bag; `--retail` keeps the jar's own tables (diff-only) — 700 + 200 retail cases, 0 mismatches |
| **minimap** (`tools/mobile_screen_oracle.py --part minimap`) | the mini-map (`../formats/maps.md` "Minimap"): `method_498`'s picture on random palettes and classes (drawn over a marker colour, read back), the view of `method_180` on the world map, `method_197` whole with the mini-map on (random views, opacities, wrap flags, event colours / sizes / places) on the chapter's maps — 288 cases, 0 mismatches; `--minimap-export` writes synthetic pictures, draws and views (`mobile_minimap_vectors.json`, 427) |
| **sentence** (`tools/mobile_screen_oracle.py --part sentence`) | the text boxes (`../formats/text_layout.md` §7): `method_322` on synthetic op 0x01 records, messages written into `field_286` and random boxes; one `method_180` on random boxes, `field_293` and keys (the trigger queue emptied first) on Chapter 3's map 100 — 500 cases, 0 mismatches; `--sentence-export` writes `mobile_sentence_vectors.json` (400) |
| **softkeys** (`tools/mobile_screen_oracle.py --part softkeys`) | the soft keys (`../formats/mobile_graphics.md` §9.13): `method_180`'s request called directly in every mode family, with `field_u` and `j.O`; whole frames on Chapter 3's map 100 with random shown / pending labels, volume, save delay and the left soft key (the stub `Frame.setSoftLabel` recorded, request `softlabels`) — 1 300 cases, 0 mismatches; `--softkeys-export` writes `mobile_softkey_vectors.json` (460, ids only) |
| `export-vectors` / `--export` | fixtures |

Running the families against the jar is the acceptance test for any change to `ffd/mobile/`. The quick form is the live test tier: `FFL_JVM_TESTS=1 python -m unittest tests.test_mobile`.

## Recipe for a new routine

1. Find the routine in the jar decompile and its jar identity (`sym.S`-style lookup through the jar index).
2. List what it reads: object fields, statics, callees. Callees with side effects outside the contract (animation objects `b.field_816`, sound, messages) either throw on the harness's null objects — compare exception parity — or need the state set up.
3. Transcribe the model with Java int semantics (`s32`, `jdiv`, `>>` on s32). Dicts keyed by decompile field names keep the model readable and the install trivial (`to_obf`).
4. Fuzz: random inputs that hit every branch (bias generators toward rare records). Compare the return value, every field of every touched object, every touched static, RNG draws and exception parity. Then count which branches the fuzz actually reached: two models here once passed hundreds of cases while missing a loop no case entered (the innate-slot upgrade).
5. Run `xplat` against the Android model if one exists. A difference there is a platform delta, to be recorded in `mobile_runtime.md`.

## Gotchas

- Calls on an instance pass `self_obj={"h": name}`. `MobileJVM.request` takes its operation name positionally, so a `self` key reaches the oracle.

- `jvm.set` on a final array field fills it in place. Setting an array element to a handle uses `{"h": name}`.
- `get` depth: actors need depth 2, members 3. Deeper object references render as `<cycle …>` / `<b>` and are compared by presence only.
- Several routines read the global member array `j.a[]` by actor id (not the actor's own member pointer). Install party actors with ids that match their member.
- The event dispatcher's interpreter state is an `int[17]` (words 14..16 are the mode request). Pass a 17-word frame.
- Loading maps in sequence can leave stale party NPC state, so a failed load restarts the JVM session.
- Effect runs: renew the `class_4` / `class_12` pools and clear the image slots before every run, or stale tween fields and leftover pictures show up. Point `class_20.field_1032` at the drawing target (`method_970`): fills set their colour there. Hand actor objects `field_53 = true`, or the effect's end frees them.
- Field screen runs: reach the field through the title flow (`reach_field`), change maps with `method_189(1, map, −1, x, y, facing, false, false)` plus three `method_180` frames, and keep the map quiet (timer off, every chara but the player inactive — the event counts must stay: the player's event lookups index them). Chapter 3's maps 3, 10 and 301 start an event on their first update (mode 0x20100); the update checks use 1, 2 and 100..106. `get` returns DoJa objects as `"<Palette>"`: read their fields by path (`[…, k, "entries:[I"]`); `set` builds a `Palette` from `{"entries:[I": …}` through the stub's no-arg constructor. `jvm.step` runs one main-loop iteration (update, `class_2.method_53`, draw, flush) and the game loop **swallows exceptions**: compare a step only when the model does not throw. The 3D view test `method_370` reads the camera of the last `method_509`: call it first.
