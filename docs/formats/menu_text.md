# Format: Menu text — tags, `layout.dat` and every menu screen

[Documentation home](../README.md) · [Section index](README.md)

*2026-11-02 (FFOracle 0.34.0). Models: Android `ffd/text/tokens.py` (the tag pipeline),
`ffd/menus/mem.py` (the GameClass image), `ffd/menus/draw.py` (the `layout.dat` engine),
`ffd/menus/screens.py` → `screens_items.py` → `screens_jobs.py` → `screens_misc.py` →
`screens_shop.py` → `screens_save.py` (the screens, one class chain), `ffd/menus/widgets.py`
(the touch widgets); replay `ffd/menus/text_vectors.py`. Oracle: `tools/menutext_oracle.py`
(ARM, families `token`, `layout`, `screen`, `items`, `widget`, `jobs`, `misc`, `shop`, `save`).
Built on `text_layout.md` (fonts and string routines). Mobile (§11): `ffd/mobile/menu_text.py`,
oracle `tools/mobile_menu_oracle.py` (JVM).*

What the menus draw, from the tagged system strings down to the OpenGL ES calls. Everything that
draws **text** runs natively in the oracle and is modelled down to GL; windows, frames, buttons,
scroll bars, sprites, images and animation controllers are **recorded calls** with their
arguments (§4) — their pixels are `sprites.md` / `mobile_graphics.md` territory.

## 1. The GameClass image — HIGH

The models work on a byte image of the `GameClass` (and the tables it points at), the same image
the oracle maps into the emulator at `0x5000_0000`, so a pointer means the same on both sides.

| GameClass | what |
|---|---|
| +0xc / +0x10 | language type; the text colour (RGBA) |
| +0x17540 | the frame counter (blinks, bobs) |
| +0x172f8 / +0x173f8 | the graphics object; the texture manager (+0 textures of 0x78, +8 count; `Get(i)` stores the manager in +0x70) |
| +0x17584 | the split width (`GetTokenCount`, `SplitString`; `DialogDraw` sets 617 meanwhile) |
| +0x1a180 + 0x4c4·i | the members (`MEMBER_STATUS`) |
| +0x21424 / +0x21428 | the party side; the party (8 ints per side) |
| +0x21494 + 0x20·side | the learnt-spell bits (`IsLearnMagicGlobal`) |
| +0x25380 + 0x60·i | the items (+0 name, +8 description, +0x10 type, +0x14 price, +0x18 use kind, +0x20 / +0x26 flags, +0x38 memory value, +0x5c job mask) |
| `*(+0x25340)` / `*(+0x25338)` | the bag (item per slot); the item counts |
| +0x17650.. | the GameClass list: +0x17650 kind, +0x17654 count, +0x17658 / +0x1765c cursors, +0x1766c entries, +0x1806c icons, +0x1856c select bits |
| `*(+0x343c0)` / `*(+0x343e8)` / `*(+0x34410)` | spells (0x58), command (0x30), passive (0x30) abilities |
| +0x34460 | the `MenuClass` (inline) |
| `*(+0x4de00)` | the system strings |
| `*(+0x4ddd0)` | the jobs (0x98: +0 name, +8 description, +0x18 value, +0x2c points per level, +0x54 / +0x68 the level abilities, +0x91 flags) |
| `*(+0x4de58)` / `*(+0x4de50)` | the system sprite data; its controller (+0x28 the textures) |
| `*(+0x4de60)` | `layout.dat` (§3) |
| +0x4df80 / +0x4dfc0 / +0x4e040 / +0x4e048 | the user values (16 ints), messages (16 pointers), member, animations (`SetUser*`) |
| +0x7c030 | `_sprintf`'s 0x200-byte buffer (the result is a `_STRDUP_TMP` copy) |

## 2. The tag pipeline — HIGH

`StrParseMessageOneLine` / `StrParseMessage` / `StrParseLine` / `StrParseWords` /
`StrParseRegular` expand `<tag n>` markers (`tmp cha par ite job abc abp mag blv bsv usv usm`;
nested numbers from inner tags) through `StrGetRegularName` and `GetUserMemberString`
(the member fields 0..0x24: name, job, levels, HP / MP, the job level cap 20, "----" for a job
without levels); every step is a `_sprintf("%s%s")` into the 0x200-byte buffer (an overflow
aborts). `GetSystemMessage(i)` is system string *i* expanded. `GetTokenCount` /
`SplitString` cut at the split width. `FieldClass::GetReferenceVariable` and
`BattleClass::BSC_GetValue` (the `tmp` / `bsv` numbers) are injected answers.

## 3. `layout.dat` — HIGH

A big-endian u16 count, then 14-byte records: kind u8, parameter s16, x s16, y s16, u u8, v u8,
w s16, h s16, flags u8 (bits 0..2 x anchor: 2 centre, 4 right; bits 3..5 y anchor: 0x10 middle,
0x20 bottom; 0x40 multi-line at w; 0x80 the play time's colon steady). `GetLayoutDataParam`
sign-extends the 16-bit fields and gives −1 past the count. `DrawLayoutData(rec, ox, oy)` kinds:
1 system string, 2 a texture rectangle, 3 a window, 4 a user message, 5 a member field, 6 a user
animation, 7 the play time, 8 a user value, 9 a cursor (`DrawLayoutCursor`), 10 status icons,
11 an item (icon + name; past item 0x27F `GetItemData` fails and the run reads NULL), 12 a
counter, 13 a fixed rectangle of texture 1.

## 4. The contract: recorded calls and injected answers

Recorded (`gl`): `DrawWindow`, `DrawBorderWindow`, `DrawWindowFrame`, `DrawScrollBar`,
`DrawUVData` (icons, cursors), `DrawUVDataEx`, `DrawImage`, `MtxAnmCtrl::Draw`,
`MtxAnmData::Draw`, `MtxEfcCtrl::Draw`, `SpriteClass::ImgUVSet`. Injected (`calls`):
`GetReferenceVariable`, `BSC_GetValue`, `IsSaveEnabled`, `IsTeleportEnabled`,
`MtxAnmData::GetUVDataSize` (a sprite's size: `GetIconSize`, the title's logo),
`FieldClass::IsFlagEnabled` / `GetCharaOfEventID` / `IsCharaShow` (the world map's event
characters), `ReadSaveSceneSlotImage` (a save slot's sprites). The vectors replace two things
of the .so with synthetic ones: the sine table (ELF 0x317480; `FillEllipse`) and the title's
load-error message (0x71b26) — so no shipped bytes are in a vector.

## 5. Shared pieces — HIGH

`DrawLR` (the arrows, one member unless forced), `DrawEdge`, `DrawFlatButton`,
`DrawScrollCursor`, `Draw_MenuAnimation`, `DrawPlayerIconList` (the member strip:
`g_ActivePartyCount`), `MenuClass::DrawWidget` (the 32 touch areas at +0x8a4: the pressed one as
a gradient, buttons as frames, labels from their record's string, the list's scroll bar),
`DrawMemberInfo` / `Sub` / `Sub2` (records 1..0x23: HP red at 0, yellow at an eighth, the face,
six status icons; mode 1 the job records, a master's in yellow), `DrawAbilityData` /
`DrawAbilityWindow` (the set abilities, returning the selected row's middle), `check_jobMaster`.

## 6. The screens — HIGH

`DrawMenu` draws the screen of mode +0x10 (0 / 7 / 9 the main menu with the member widget, 1 job,
2 ability, 3 item, 4 magic, 5 equip, 6 status, 8 config, 10 background, 11 help, 13 shop, 15
name input, 16 world map) and then the fade (phase +4: 0 in, 2 out; five steps of +8 at
0x33 alpha each). Per screen:

* **Main menu** (`DrawMainMenu`): ten commands (grey unless enabled; Save also needs the field's
  permission and not the E3 demo), money, map name (centred when too wide), play time, hand.
* **Status** (`DrawStatus`): page 0 the stats (job level and points, changes in colour), page 1
  the equipment (locked / held in grey) and abilities.
* **Item** (`DrawItem`, `DrawMenuItem`, `DrawItemData`, `DrawItemDetail`, `DrawUseSelectChar`):
  the bag in two columns (states 0..4, 12, 13; `s_ListRowCountAdj` more rows), the item rule
  (a key item usable with MenuClass +0x1d bit 2 and the save permission; teleport items by
  mode 3 and the field; battle-only items not in battle), the Memory screen (state 6: the five
  Recollect deltas), the detail window (the learnt jobs that may equip it, three a row), the
  target window (+0xc18, §7). DrawItem sets MenuClass +0x6cc..0x6d4 (its help pages) to 80 /
  85 / 83.
* **Magic** (`DrawMagic`, `DrawMagicHelp`): the spell grid (2 or 3 columns), the field commands
  with their usable mark, the spell's class line / fusion parts / cost / description, the target
  window from state 2, the caption "command  member".
* **Equip** (`DrawEquip`): five slots (`g_EquipSortMessageList`: 15 help lines), the stat changes
  (arrows 0x83..0x85, green / red), the candidates with counts.
* **Ability** (`DrawAbility`): the set abilities, the learnt list (+0x2152c; set ones grey), the
  help line with the class digit (system string 0xE6 + class % 10 through a 0x40-byte strcat).
* **Job** (`DrawJob`): the member's job and level, the job grid (rows of 4 / 4 / 5 from
  `g_JobPos`), state 2 the change preview (seven stats) or the job's level list (1..20, scrolled).
* **Config** (`DrawConfig`): the option widget (+0xc20); `g_ConfigItemTable` (12 × {first, last,
  help, button}) lights the touched row's button (clearing 0x1a7..0x1b2) and shows its help.
* **Name input** (`DrawNameInput`), **help** (`DrawHelpColumn` / `DrawHelpPage`: 17 lines a
  page, the licence column in 12 px), **world map** (`DrawWorldMap`: texture 11 scaled into
  384 × 384 with fused multiply-adds, the places coloured from the map table, two event
  characters, the player, the chosen place blinking, the place widgets).
* **Shop** (`DrawShop` and twelve pieces): Buy / Sell tabs, the stock (items, or spells greyed
  once learnt), counts, confirmation, the sell grid (+0xbfc columns), the sell price (half; 1 with
  +0x26 bit 4), how many the party wears; the party's marks bob by `(frame % 8) / 2` — a
  negative frame indexes three words before the table (−1, 0, 0).
* **Save / load** (`SaveSceneDraw`, `DrawSaveSlotList`, `DrawSaveSlot`, `DrawSaveSlotInfo`,
  `DrawSaveIcon`): fifteen slots of 0x58 (only those on screen), each with its party's sprites
  (loading one slot's images a frame), the leader's details, the map name (split and joined),
  the play time; the confirmation screen; the seven-step fade. **Title** (`TitleSceneDraw`),
  **dialogs** (`DialogDraw`, `InputDialogDraw`), `DrawCursorSpr` (four forms).

## 7. Touch widgets — HIGH

A `MenuWidget` keeps a list (+0x20: `{next, _, item}` nodes); an item has its vtable at +0, id
+8, visible +0xd, enabled +0x14, frame +0x28 (x, y, w, h floats). `MenuWidget::Draw` draws each
visible item under a scissor of its frame, translated to it, through `Draw` (vtable +0x60).
Classes: `MenuItem` (nothing), `MenuPanel` (its own list, scrolled by +0x50), `MenuButton`
(a fill and a centred label), and the Jobs-menu set — `JobsMenuButton` (13 faces by +0xa4; an
icon whose width is the sprite's size; the label in one or several lines, aligned, blinking,
in its own font size), `JobsMenuListControl` (a grid of cells with a header, the selection, the
move hand, arrows; fused multiply-adds for the cell origins), `JobsMenuItemListControl` (rows
clipped to its frame), `JobsMenuMemberInfoItem` (a member panel), `JobsMenuEquipList`,
`JobsMenuScrollBar`, `JobsMenuMoveButton`, `JobsMenuHolizontalBar` (a slider), and
`PurchaseItemCell`. In a vector the vtable slot holds a **class tag**; the oracle writes the real
vtable before the run and the tag back afterwards. The target window (`InitMenuItemCtrl(1)`) is
a `JobsMenuItemListControl` of eight member rows plus the *all* button.

**Touch (0.38.0, `ffd/menus/touch.py`; ARM family `touch` of `tools/hud_oracle.py`).** The touch
panel (`GetTouchInfo()`): +4 a new touch, +6 held, +7 a second finger, +0x10 released, +0x14 a
tap the field consumes; touch *k* at (raw +0x20 + 8·k − offset +0x67c) · scale +0x674. An item's
touch bytes: +0xc shown, +0xe touching, **+0xf active**, +0x10 inside, +0x11 dragging (18 units
from the touch-down point), +0x12 / +0x13 a toggle, +0x14 enabled, +0x15 remembered; +0x38 /
+0x3c touch margins, +0x48 / +0x4c the content size, +0x50 / +0x54 the scroll (dragging moves
it, clamped to [size − content, 0] in whole units), +0x58 / +0x60 / +0x68 the touch-down,
previous and current points, +0x8c / +0x90 the frame counts, +0xa0 catch touches anywhere; the
widget: +0 active, +8 last remembered, +0x10 last released, +0x18 touched, +0x20 / +0x28 head /
tail (nodes {next, prev, item}), +0x30 count, +0x40..+0x48 the result. **`MenuWidget::Update`**
walks the items **from the last added**: a new touch (with nothing active) goes to the first item
it lands on within its margins (or that catches anywhere) — every other item's +0xf cleared,
`Enter`, +0xf, remembered when +0x15 — and stops the walk; a release gives the active item
`TouchUp` (then every active item `Leave`s) and the others `TouchLeave`; held, the active item
`TouchMove`s and the rest `TouchEnter` / `TouchLeave` as the point crosses their frames; no
touch, an active or touched item `TouchLeave`s (and `Leave`s); then every shown item's `Update`
(the touch frame count). `JobsMenuButton::TouchUp` (not dragged): its sound (+0xac,
`ReserveSE`), its toggle flipped, the result (1, id, 0) — for kind 2 only when the previous release
was on it too (it checks before `MenuItem::TouchUp` records this one). `SetActiveItem`, `ResetActiveItem`, `ResetSelectState` (also the result).

**The slide pad** (`JobsMenuSlidePad`, `ffd/menus/slide_pad.py`; families `touch`, `paddraw`):
+0xa2 shown, +0xa3 held, +0xa4 steered (a release is then no tap), +0xa8 frames held, +0xac /
+0xb0 the centre, +0xb4 the idle time (+30 / GameClass +0x20 a frame), +0xb8 the screen ratio.
Its picture is the system sprite data's second record (*(GameClass +0x4de58) + 0x90:
`GetAnimeRect` → *w*, *h*; animation 0 the base, frames 1..4 lit up / down / left / right,
animation 1 the knob). The pad type (GameClass +0x1a140, the option): **0** appears where the
thumb lands (kept when within max(w, h)/2 of a pad still shown) and fades out over the last
third of `s_SlidePadEraceTime` (45 frames) without a touch; **1** no pad drawn, the touch alone
steers; **2** fixed at (min(w, h)/2 − 4, 384 − that), always shown; **3** like 0 but stays.
Types 0 / 3 keep an idle pad within [w/2 − 18, 658 − w/2] × [h/2 − 18, 402 − h/2]; a move under
min(w, h)/16 from the touch-down point takes no direction. **`CalcDir`** (active and held): the
offset from the centre, at least min(w, h)/16 ÷ ratio (type 2: and under min(w, h)), its angle
`Atan2ToDeg(dx, dy)` (degrees clockwise from straight down) **rounded up**: 315..44 down (2),
45..134 right (8), 135..224 up (1), 225..314 left (4); the length out is |offset| ÷ (min(w, h) ÷
ratio). `CalcSubDir` 20..70 / 110..160 / 200..250 / 290..340 → 10 / 9 / 5 / 6 (the diagonals),
`CalcAngle` the same whole degrees (active or not). **`Draw`**: hidden, or type 1 idle, nothing;
the base in white at alpha 0xa0 (active) or 0x6a (idle; type 0 fading); idle (or a second
finger down) the knob centred (type 0 grey 0xc8c8c8 at the alpha, types 2 / 3 0xc8c8c8a0); else
the lit frame of the direction and the knob toward the touch, at most min(w, h)/2 − 18 out (type
2: nothing when the touch is min(w, h) or more away). The sprites are recorded
`MtxAnmData::Draw` (`MtxTexture&` overload) calls of `GetTexture(3)` under the pad's translation.

## 8. Undefined and edge behaviour

* A string ending in a **truncated UTF-8 sequence** makes `GetUTF8Char` read past its NUL; what
  follows depends on the memory layout (the two sides differ). The generators cut their strings
  at character boundaries.
* `GetItemData` past 0x27F prints its error into `_sprintf`'s buffer and returns NULL — the
  caller then reads NULL (a crash: compared as `hang`). So do garbage pointers (a slot read past
  a table), `StrParseWords` without a `>` (a negative `_MALLOC`), `__strcat_chk` /
  `__vsprintf_chk` overflows.
* `DrawStringR` with a word wider than its line never ends (compared as `hang`).

## 9. Not covered here

`PurchaseScene::Draw`
and `PasswordScene::Draw` (the in-app store and the transfer password: JNI point balances and
HTTP state), the battle text (0.35.0), the mini-map (0.36.0).

## 10. Verification

`tests/fixtures/menu_text_vectors.json` (schema `fforacle.menus.text/1`; worlds deflated and in
base64; 380 vectors — 370 random, 10 edge cases: `token` 71, `layout` 57, `screen` 37, `items`
38, `widget` 37, `jobs` 37, `misc` 29, `shop` 37, `save` 37 — cut from a run of 820, every one of
which agreed): synthetic worlds, fonts and graphics states and what the original routines did —
return values, the world bytes they change, the user strings, GL calls, JNI calls, the font —
replayed by `tests/test_menu_text.py`. Per family a random part and edge cases that force the
branches (masters at job level 19 / 20, every item rule, every widget face, every shop and title
state, every `DrawMenu` mode). `tools/menutext_oracle.py diff` re-runs the generators against the
ARM code; `diff --retail-layout <layout.dat>` puts the game's own `layout.dat` (467 records) in
place of each case's synthetic table — a diff-only check, never exported: 183 / 183 cases agreed
over the families `layout`, `screen`, `items`, `jobs`, `misc`, `shop`, `save`. Mutation against
the fixture: `ffd.menus.widgets` 869 mutants, 739 killed; `ffd.text.tokens` 526 / 454. The
survivors are equivalent or out of the generators' reach: the float helpers' zero divisors,
`get_item` misses, constructor-like defaults, buffer-overflow guards the 0x200-byte strings never
reach, `<` / `>` edge forms of malformed tags. The screen modules were not mutation-run (their
families replay at ≈ 0.15 s a vector; the oracle diff is their check).

**Touch (0.38.0)**: `tools/hud_oracle.py diff --n 150` — `touch` 151 / 151 (with one edge case:
the direction at every 5 degrees and on both sides of each boundary in pad types 0, 2 and 3),
`paddraw` 150 / 150; fixture `tests/fixtures/hud_vectors.json` (`fforacle.menus.hud/1`: `touch`
121, `paddraw` 80, `field` 102), replayed by `tests/test_hud.py`. Mutation against it:
`ffd.menus.touch` 267 / 307 mutants killed, `ffd.menus.slide_pad` 263 / 300. The survivors are equivalent or unobservable
— offsets of 0 (`w + 0` against `w − 0`), clears the next step repeats, the saturating
conversions and zero-divisor helpers no pad state reaches — or exact boundaries the generators
do not hit (a touch exactly on an item's edge, a pad centre exactly on its clamp).

## 11. Mobile — HIGH

Model `ffd/mobile/menu_text.py` (`MenuModel`), oracle `tools/mobile_menu_oracle.py` (JVM,
`o.a(Graphics)` = `class_5.method_135` on the user's jar), vectors
`tests/fixtures/mobile_menu_vectors.json` (schema `fforacle.mobile.menu/1`). The Mobile menus are
the Android ones' ancestor and draw through the same kind of layout table.

**The layout table** (`j.field_1041`; 530-odd records): a BE s16 count, then 12-byte records —
kind u8, v5 s16, x **u8**, y s16, v6 u8, v7 u8, v8 u8, v9 s16, flags u8 (`& 63` the string
anchor of `text_layout.md` §6, `& 64` multi-line, `& 128` the clock's colon blinking).
`method_960(i, k)` reads field k (−1 past the count or for k > 8); `method_958(i, dx, dy)` draws one
record on the current graphics (`field_1032`, set by `method_970`), `method_959(a, b, dx, dy)` a
range. Kinds: 0 nothing, 1 system string v5, 2 image slot v5 (source v6, v7, size v8 × v9),
3 window v8 × v9, 4 user string `field_1077[v5]` (null: nothing), 5 a member field (`field_1078`,
35 selectors: name, job, level, HP, MP, stats, job level / experience, "--" / "----" for a job
without levels, system string 105 at level ≥ 20 — but not while `j.a:Z` is set, see below),
6 user sprite `field_1079[v5]` drawn at (x, y), 7 the clock (`field_1076[v5]` seconds: hours
right-aligned, colon (string 4) steady unless flag 128 and frame & 15 ≤ 3, minutes padded),
8 user int, 9 the hand / blinking arrows / triangles of `icon_all`, 10 status icons (22-bit mask,
8 px apart), 11 an item (`field_1076[v5]`: icon by `field_873[kind]`, name at x + 10), 12
`class_5.field_120` / `121` (v5 < 13 / ≥ 13, mod 13), 13 one of four fixed icons. The user
registers are Android's `SetUser*`: `method_952` ints, `953` strings, `954` the member,
`955` sprites; `method_950` expands a system string's tags (`text.md`).

**The screens** (`class_5.field_93`): 0 main menu (with cursor), 9 main menu, 7 order (the two
swapping sprites, `field_102 / 103` the slide), 1 jobs (the job grid, the master check: job 1
locked while any job of the member's mask is unmastered; the job's abilities 8 at a time), 2
abilities (`method_138`'s windows, the learnt list `j.field_1004`), 3 items (30 per page, the
"cannot use here" rule: field-only items, the 2048 map flag, kinds 13 / 14 by game mode 3 and
`i.method_415`, sort / use-on-whom / stats boost (sub-state 6)), 4 magic (the spell grid
`j.field_919` 2 or 3 columns, the command list, `method_142`'s spell box), 5 equip (slots, the
two-hand rule `method_158 / 159`, the candidates `method_877`, the stat changes), 6 status (two
pages), 8 config, 11 help (17 lines a page), 13 shop (buy / sell / magic, the party column with
equip arrows, `method_141`'s who-can-use overlay), 14 party select / member status, 15 name
entry (the 10 × 10 grid, the five-character name with "＿" placeholders). Every screen draws its
still parts into off-screen buffer 1 once (`field_136`; `class_0.field_7[1]`), then copies the
buffer (`setFlipMode(0)`, `drawImage`) and draws the moving parts. A member panel
(`j.method_1084` main, `1085` sub-screens) poses its sprite by HP (`method_833`: 9 at 0 HP or
status 128, 3 at an eighth, else 0).

**The decompile is not the authority.** The Vineflower decompile drops code the bytecode has, and
the jar disagreed with a port of the decompile in two places (found by the oracle, confirmed in
`javap`): `method_146` poses each of its sprites and sets `j.a:Z` around the selected member's
records 459..473 (so a mastered job shows its level, not string 105) — none of which the
decompile shows; and screen 14's list cursor moves 6 px down on an empty row
(`j.d[field_147[4]] == -1`). The model follows the bytecode.

**Verification.** A *world* — system strings, the layout table, jobs, items, magic, abilities,
commands, 16-kind spells, members, the experience table, shop names — is generated from a seed
(`synth_world`, at the jar's array sizes; vectors pin it by SHA-256), written into the jar, and
cases (the menu statics, registers, lists, synthetic `class_18` sprites: still or a small
animation) are drawn by the jar and the model; every DoJa call must agree, Java exceptions
included (the call list up to the throw). 3 000 random cases agreed over every screen; a
`--retail` run (the jar's own tables, strings and layout; diff-only, never exported) agreed on
300 more. The fixture: 260 vectors, ≈ 15 per screen. Mutation (the first 150 vectors) over the
layout engine, the member fields, the panels and the three lists: 875 mutants, 770 killed; the
survivors are equivalent (an alpha of 256 behaves as 255; `method_960` fields 1, 4, 5 and 8 that
no menu reads) or rare in 150 vectors (the lists' scroll arrows, the job-experience selectors 13 /
14, a record index exactly at the count, the clock's colon at frame & 15 = 3).
