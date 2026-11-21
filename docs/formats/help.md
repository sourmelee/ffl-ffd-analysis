# The Help screen and the menu touch layer (Android FFD; Mobile FFL notes)

[Documentation home](../README.md) · [Section index](README.md)

*2026-10-21, FFOracle (Unreleased). Executable model `ffd/menus/help.py`; ARM oracle
`tools/help_oracle.py` (9 routine families byte-exact against the user's `libjniproxy.so`, SHA-256
`4c6dec4c…93e`: 300 random cases a family and 269 forced corner cases, 0 differences); vectors
`tests/fixtures/menu_help_vectors.json` (`fforacle.menus.help/1`, 749 cases); engine hand-off
`development/contract_help.md`. Labels: **ARM** = the MenuClass image, the help table, the return
value and every recorded call (keys, sounds, touch panel, draw calls with their arguments, the
debug print, the allocator, the JNI call) agree with the original under Unicorn; **DEC** = read
from the disassembly only.*

The Help screen is the menu that event op 0x76 opens (`menus_ui_survey.md` #14; FFSeraph's live
story route stops on it at Map 301). It is MenuClass mode 11. It is a list of help *columns*
(topics); choosing one shows its text. The screen runs on the menus' touch layer
(`MenuClass::MoveWidget`, `ResetWidget`, `AddWidget`), so that layer is specified here too:
every other menu screen uses the same code (survey #12).

---

## 1. How the screen is reached (ARM; the call sites DEC)

| from | how | returns to |
|---|---|---|
| **event op 0x76** `ShowHelpDialog(flag, a, b)` | `MenuClass::SetHelpDialog(a, b, flag ≠ 0)`, wait kind 0x14, field mode 0x30004 (`events.md`). The field's `ModeMenuPause` opens `MenuInit(11)` (the table at .so 0x318d04 maps 0x30000…0x30004 to menu modes 0, 7, 13, 15, 11) and polls `MenuFunc` until it returns 1 | the field (return −1) |
| **the title screen** | `SetHelpDialog()` then `MenuInit(11, 1)` (`GameClass::TitleScene`) | the title (return −1) |
| **the Config screen** | `ConfigFunc` sets the requested mode +0x14 = 11; the help starts in state 0, which sets return 8 (every way out of the screen leaves the next state at 0, and a fresh MenuClass is all zero) | Config, cursor on row 2 |

`SetHelp(c, p, r, t)`, `SetHelp()`, `HelpFuncStart`, `HelpFuncPageReturn`, `InitHelpReturn`,
`MenuClass::InitHelpInfo` and `GameClass::InitHelpInfo` have **no caller** (no `bl`, no PLT call,
no pointer to them): `HelpFunc`, `HelpFuncPage` and `InitMenuMode(12)` carry inlined copies.
They are modelled and verified anyway.

## 2. The data

### 2.1 Where the text comes from (ARM for the in-memory form; file layout DEC)

`GameClass::LoadMessageData` reads `system_message.msd` (16 LE u32 section offsets,
`formats/text.md`):

* **section 3 — the help strings**: `LoadMessageData_UTF8(file, toc[3], language, 1, 6)`: a u16-BE
  record count, then per record six languages (ja, en, fr, zh-cn, zh-tw, ko) of one string each:
  u16-BE length, UTF-8 bytes, NUL. The game keeps the strings of its language (GameClass +0xc) as
  a string array at GameClass +0x4de18.
* **section 14 — the columns**: a u16-BE count *n*, then *n* pairs (first line, last line), u16-BE,
  read back as s16. GameClass +0x4de30 = *n*, +0x4de34 = *n* − 1 (the **last column**, drawn in the
  small font — the licence / credits text), +0x4de38 = the pairs.

`ffd.menus.help.parse_help_text(data, lang)` returns both; `help_columns(lines, ranges)` the columns
as the screen shows them. No retail text is reproduced here: the column titles and counts come from
the user's file.

### 2.2 The help table: `GameClass::LoadHelp` (ARM)

Called by `SettingMessageData` once the messages are loaded. GameClass +0x7bfd0: int count
(= *n*), +0x7bfd8 int\* entry counts, +0x7bfe0 char\*\*\* columns. For each column (first, last):

1. From *last* down to *first*, the first string whose first byte is not 0 ends the column (all
   empty: end = first − 1). Empty lines inside a column stay; trailing ones go.
2. The column is the strings *first* … end, then a **terminator**: a fresh one-byte allocation
   (`_MALLOC(1)`). Its entry count is (end − first) + 2: the title, the body lines, the terminator.
3. A range that ends before it starts is taken as it is (no scan): one short (last = first − 1)
   gives a terminator-only column (count 1); **two short skips the column** — its count and
   pointer are left as `_MALLOC` returned them (uninitialised). Three or more short makes the
   original write before its array (a crash or heap damage); the model raises.

`_MALLOC(n)` allocates max(1, n) bytes. The allocations are `4n`, `8n`, then per kept column
`8·count` and 1.

### 2.3 The getters (ARM)

| routine | result |
|---|---|
| `GetHelpColumnCount()` | the count |
| `GetHelpTotalLineCount(c)` | entries − 1 (title + body lines) |
| `GetHelpPageCount(c)` | (entries + 15) / 17 — so a column of 17·k body lines has one more page, holding only the terminator |
| `GetHelpLineCount(c, p)` | entries − 1 − 17·p, clamped to 1…17 |
| `GetHelpMessageColumn(c)` | the title (entry 0) while c < count, else NULL |
| `GetHelpMessageLine(c, p, l)` | entry 17·p + l + 1 while c < count and 17·p + l < entries − 1, else NULL; the last line reachable is the terminator, 17·p + l = −1 gives the title |

None checks c ≥ 0 or that the column was kept (a skipped column is read through its
uninitialised pointer). Seventeen lines per page is Mobile's figure (boot §11, 17 lines per page,
`ffd/mobile/tables.py parse_help`); on Android pages exist only in the keys' bookkeeping (§5.3).

## 3. The screen state (MenuClass, ARM)

MenuClass = GameClass + 0x34460.

| off | field |
|---|---|
| +0x10 / +0x14 | the current / requested menu mode (11 help, 12 leave help, 8 Config) |
| +0x4 / +0x8 / +0x2 | phase (0 fade in, 1 running, 2 fade out) / frames in the phase / u8 closed |
| +0x18 | frames since the mode started (the menu animations' time) |
| +0x28 | Config's cursor (2 = its Help row) |
| +0x40 / +0x44 | the widget state / a follow-up state applied on the next mode change (−1 none) |
| +0x303 | u8: a dialog is left on screen |
| +0x888 | help state: 0 restart, 1 the column list, 2 a column's page; other values close the screen |
| +0x88c | the next state (taken at the start of the next frame) |
| +0x890 / +0x894 | the column / the page index |
| +0x898 | return: −1 (field, title) or the menu mode to go back to (8, Config) |
| +0x89c | top-start (bit 0): the screen was opened on the column list |
| +0x8a0 | the list's top row: max(column − 6, 0); written only, never read |
| +0x8a4 | the touch widgets: 32 × {id, x, y, w, h, flags} (§7.1) |
| +0xba4 … +0xc0b | the touch state and the scrolling list (§7.1) |

## 4. Opening (ARM)

**`SetHelp(c, p, r, t)`** (`SetHelpDialog(c, p, t)` = r −1): prints `SetHelp column=%d page=%d
return=%d topStart=%d` (`GameClass::_sprintf`), clears +0x888…+0x8a3, return = r. With t bit 0:
state 1, top-start 1, top 0 (column and page stay 0 — **the column argument is dropped**). Without:
state 2, top-start 0, column c, page p, top max(c − 6, 0). Then `ResetWidget(1, 1)` and next =
state.

**`SetHelpDialog()`** / **`SetHelp()`** / **`HelpFuncStart`** / `HelpFunc` state 0: the column list
from column 0, return −1 (the first) or 8 (the others).

## 5. One frame: `HelpFunc` (ARM)

`ReserveSoft(0, 1)`; when next ≠ state: state = next, page = 0, `ResetWidget(1, 1)`. Then state 2
→ the page, 1 → the column list, 0 → `HelpFuncStart` (returns 0), anything else → returns 1
(closes). The return value is 1 when the screen closes.

Keys (`GameClass::KeyTrigger` / `KeyRepeat` masks): OK 0x100020, Cancel 0x400000, up 0x20004,
up / down 0xa0104, left 0x10010, left / right / OK 0x150070. Taps: MenuClass +0xba8 (the widget
released this frame, §7.2), +0xbac (the widget touched down this frame). Every action plays SE 1.

### 5.1 The column list (`HelpFuncColumn`)

In this order:

1. **OK, or a tap on the selected column's row** (+0xba8 = 20000 + column): column **14** calls
   Java `webTo("http://www.jp.square-enix.com/privacy/")` (the privacy policy, in the browser;
   `GetStaticMethodID(activity, "webTo", "(Ljava/lang/String;)V")`, `NewStringUTF`,
   `CallStaticVoidMethod`) and stays; any other column sets next = 2 (its page opens next frame).
   Returns 0.
2. **up / down held** (repeat): column = (count + d + column) mod count (C remainder; a count of
   0 leaves count + d + column). Returns 0.
3. **Cancel, or a tap on Back** (+0xba8 = 0x186): next = 0; with return −1 returns 1 (the screen
   closes); else requests mode 12 (+0x14) and returns 0.
4. Otherwise a row touched down this frame (+0xbac ≥ 20000) selects column +0xbac − 20000 (so a
   touch selects, a tap on the selected row opens).

### 5.2 A page (`HelpFuncPage`)

1. **left / right / OK held**: d = −1 for left, else +1. With OK held and page + d = the page
   count, **leave**. Otherwise, with 2+ pages, page = (pages + d + page) mod pages. Returns 0.
2. **Cancel or Back**: **leave**.

**Leave**: SE 1, next = top-start bit 0; returns 1 (the screen closes) when the page was opened
directly (op 0x76 with flag 0), else 0 (back to the column list next frame, the list's scroll
restored, §7.3).

### 5.3 Quirks

* **The page index is never drawn.** `DrawHelpPage` asks for page 0 and offsets the lines by the
  list's scroll (§8.2); +0x894 is only read by `HelpFuncPage`. On Android a column's text is one
  scrolling list. Consequences: **op 0x76's page argument has no visible effect** (the page view
  opens with scroll 0); left / right do nothing visible; OK leaves after (pages − page) presses,
  wherever the text is scrolled.
* A column of 17·k body lines counts an extra page (the terminator), so OK needs one more press.
* `SetHelpDialog(c, p, 1)` ignores c: the list always opens on column 0.
* The column list wraps up / down but a touch can select only the columns its 8 rows show.

## 6. Leaving and the frame around it (ARM)

**`InitMenuMode(12)`** (= `InitHelpReturn`): mode = +0x14 = return (and its own `InitMenuMode`
runs: Config's resets its cursors), +0x18 = 0; a follow-up state (+0x44 ≥ 0) becomes +0x40 with
`ResetWidget(1, 1)`; +0x44 = −1; `SetRemainDialog(false)`; return 8 → Config's cursor +0x28 = 2.
Like every mode, it then sets +0x40 = 0, calls `ResetWidget(1, 1)` and clears +0x18 (and +0x4 /
+0x8 when its third argument is set). Every `InitMenuMode` first clears the list scroll
(+0xbe4, +0xbe8) and the saved scroll (+0xc04) and +0xc08. Return values other than −1 and 8 are
never set; 12 would recurse forever.

**`MenuClass::MenuFunc`** in mode 11: clear +0x2; a requested mode (+0x14 ≠ +0x10) is entered
first (`InitMenuMode(mode, 0, 0)`, the follow-up state, `SetRemainDialog(false)`). Phase 0 (fade
in): after 5 frames → phase 1. Phase 1: `MoveWidget`; a dialog left on screen eats the frame
(until Cancel, a new touch or any key: SE 1, `ResetWidget(1, 1)`); `HelpFunc`; the menu
animations get time +0x18; `HelpFunc` returning 1 starts phase 2. Phase 2: once 5 frames have
passed, +0x2 = 1. Every frame +0x18 and +0x8 count up; the return value is +0x2 (1: the menu has
faded out and the field may continue). `DrawMenu` fades with a black 640 × 384 rectangle of alpha
51 · min(5, frames) (phase 2) or 51 · (5 − frames) (phase 0).

## 7. The touch layer (ARM)

### 7.1 State

**Widgets** (+0x8a4, 32 entries of six ints): id (0 = free), x, y, w, h, flags; flag 8 = a row of
the scrolling list. **Touch**: +0xba4 pressed widget, +0xba8 tap (released this frame), +0xbac
touched down this frame, +0xbb0 pressed on the first frame and again from the 11th held frame,
+0xbb4 frames held, +0xbb8 the widget under the finger, +0xbbc / +0xbc0 the last position
(floats), +0xbc4 / +0xbc8 where the touch started, +0xbcc u8 touching last frame, +0xbd0 a slide
(2…5 lock the layer). **The list**: +0xbe4 scroll (px), +0xbe8 rows, +0xbec its layout record,
+0xbf0 top, +0xbf4 row height, +0xbf8 view height, +0xbfc the id step per row scrolled, +0xc00
flags (0x10000 scroll-bar drag, 0x20000 edge auto-scroll and rows keep a moved finger), +0xc04 the
column list's saved scroll, +0xc08 velocity (float).

### 7.2 `MoveWidget` — every frame before the screen's routine

1. `GetTouchInfo()` (+6 touching); +0xbb0 = +0xba8 = +0xbac = 0. A slide (+0xbd0 − 2 ≤ 3
   unsigned) clears +0xbcc, the velocity, +0xbb4 and +0xba4 and stops.
2. **Touching** (`MtxTouchPanel::GetPosition(0)` → x, y): the widget hit is the first entry, in
   table order up to the first free one, with x ≥ x₀, x < x₀ + w, y ≥ y₀, y < y₀ + h (float
   compares). A list row is moved up by scroll mod row height, is skipped while the finger is
   outside the view (y < top or y ≥ top + view), and its id is advanced by +0xbfc × (scroll / row
   height); it is no longer hit once the finger is more than 4 px above or below where the touch
   started (unless flag 0x20000), nor by a touch that lands while the list still coasts.
   *First frame*: down = pressed = +0xbb0 = the hit, held 1, start = (x, y), velocity 0.
   *Held*: +0xbb8 = the hit, velocity = y − the last y; the press is lost when the finger leaves
   it; held counts up while on it, +0xbb0 = the press from the 11th frame. Then last = (x, y).
3. **Not touching**: velocity × 0.9 (binary32), dropped to 0 inside (−1, 1); if the finger was
   down last frame, tap = the press; held = pressed = 0.
4. With a row height: scroll = trunc(scroll − velocity) (binary32, saturating). While touching with
   flag 0x10000, a touch that **started** in the 48-px strip at the right edge of the layout
   record +0xbec drags like a scroll bar: scroll = trunc((y − y₀ − 24) · rows · row height /
   (h − 48) − view / 2) over the record's (x₀, y₀, w, h) — every step binary32 (h = 48 divides by
   zero: ±∞ saturates, 0 / 0 gives 0). With flag 0x20000 instead the list moves 8 px while the
   last position is above the top or at / below the bottom. Finally scroll is clamped to
   0 … rows · row height − view (each clamp zeroes the velocity).
5. +0xbcc = touching.

### 7.3 `ResetWidget(a, b)` in the help mode, `AddWidget(id, flags)`

Clears the 32 widgets; with *b*: the touch state (+0xba4…+0xbb7, +0xbcc, +0xbec…+0xc03, +0xc08 —
not the scroll, the rows or the saved scroll); `ResetSelectState` on each list widget that exists
and `InitMenuItemCtrlSelectParam(0 / 1 / 2)`. Modes 9, 10, 12, 14 and above 15 add nothing (no
Back). Mode 11:

* **column list** (state 1): 8 rows, id 20000 + k, x = x₀ + 2, y = y₀ + 2 + 44k, 588 × 44, flags 8
  (x₀, y₀ from layout record 0x179); the list = record 0x179, top y₀ + 2, view h − 4, row height 44,
  id step 1, flags 0x10000, rows = the column count, scroll = the saved scroll.
* **page** (state 2): the list = record 0x179, top y₀ + 2, view h − 4, row height 24, id step 1,
  flags 0x10000, rows = the column's total line count, saved scroll = scroll, scroll = 0.
* then (any state) `AddWidget(0x186, 3)` — **Back**.

`AddWidget(id, flags)` puts layout record *id*'s x, y, w, h (four `GetLayoutDataParam` calls,
always made) into the first free entry; none free: nothing.

`GameClass::GetLayoutDataParam(rec, k)` reads `layout.dat` (`menus_ui_survey.md`): k = 0 kind, 1
parameter, 2 x, 3 y, 4 u, 5 v, 6 w, 7 h, 8 flags; the 16-bit fields are **sign-extended** (x too);
−1 for rec < 0, rec ≥ the file's count (BE s16) or k > 8.

## 8. Drawing (ARM for the calls; what they draw DEC)

`DrawMenu` / `DrawHelp`: state 0 or 1 → the column list, 2 → the page, else nothing.

### 8.1 `DrawHelpColumn`

`DrawMenuBG`, layout 0x179 (the frame), `SetColor(−1)`, `DrawWidget` (Back), layout 0x17a, scissor
(0, top, 640, view). Then 8 rows, k = 0…7: column = k + scroll / row height; a bordered window
(`DrawBorderWindow` on GameClass's graphics object, x₀ + 2, y₀ + 2 + 44k − scroll mod row height,
588 × 44, alpha 255); the column's title (`SetUserMessage(0, title)`, NULL past the count;
`SetColor(−1)`, layout 0x17b at (0x20, 44k − r + 8)); the selected column's cursor (layout 0x17c at
(0, 44k − r)). Rows are drawn whether or not a column exists. Scissor reset.

### 8.2 `DrawHelpPage`

The frame as above (without 0x17a), the column's title (layout 0x17e); for the last column
(+0x4de34) the font goes to 12 px (16 after). Scissor (0, top, 640, view); when view / row height ≥
−1, rows i = 0 … view / row height + 1: while i < rows, line i + scroll / row height of page 0
(`GetHelpMessageLine`) through layout 0x17f at (0x20, 4 + 24i − scroll mod row height). Scissor
reset, font back.

## 9. Mobile (FFL)

The Mobile help is boot §11 (`method_1134`): groups of strings, element 0 the title, then lines,
17 per page (`ffd/mobile/tables.py parse_help`); op 0x76 is `class_5.method_103` (mode 0x30004).
The Mobile screen itself (keypad paging; the page index is what it draws) is not modelled.

## 10. Verification and what is open

* `tools/help_oracle.py diff`: families `load`, `get`, `set`, `func`, `reset`, `return`, `touch`,
  `draw`, `frame` (`MenuFunc` + `DrawMenu` for 2–24 frames: the field / title variant with
  `ResetWidget` native, the Config variant with it recorded) and `edges` (269 forced corners: the
  17-line boundary, skipped columns, the privacy column, OK on the last page, Cancel / Back with
  each return, the 4-px threshold, a touch on a coasting list, the view and row edges, a free entry
  ending the scan, landing exactly on a clamp, a velocity decaying to exactly ±1, saturation,
  ±∞ and 0 / 0 in the scroll-bar formula, the fade steps, every `GetLayoutDataParam` field).
  300 cases a family: 0 differences.
* Mutation check (`tools/mutation_check.py run --module ffd.menus.help --corpus
  tests/fixtures/menu_help_vectors.json --replay ffd.menus.help_vectors`): 742 mutants, 634
  killed. Of the 108 survivors, 42 are in the retail-text helpers (`parse_help_text`,
  `help_columns`; covered by `tests/test_menus_help.py`, not by ARM vectors) and 66 are
  equivalent: arguments the routines ignore (`ResetWidget`'s first, `InitMenuMode`'s second),
  zero runs that a later store overwrites, defaults, the `GetColor` shifts on black, the
  out-of-scope guards (modes 15 / 16 are other screens), `sdiv`'s sign test at 0, the
  saturation at exactly −2³¹, and the scan starting one line early (an empty column either
  way).
* Not modelled: what `DrawLayoutData`, `DrawBorderWindow`, `DrawWidget`, `DrawMenuBG` and
  `SetUserMessage` put on screen (layout.dat drawing, survey #5 / #11), the other modes of
  `ResetWidget` / `InitMenuMode` / `MenuFunc`, `MenuInit`'s widget objects, the Mobile screen.
* Open: the retail column list (titles, counts, which column is 14) — read it from the user's
  `system_message.msd` with `parse_help_text`; whether any retail range is short.
