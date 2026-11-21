# Contract: the Help screen (and the menu touch layer), for FFSeraph and FFSmith

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → engines hand-off, 2026-10-21 (FFOracle, Unreleased). Audience: FFSeraph (Astra —
its live story route stops on event op 0x76 at Map 301, frame 7977) and FFSmith (its menus).
Goal: the screen op 0x76, the title and the Config screen open — the column list, a column's
text, the privacy-policy column, leaving back to the field / title / Config — and the touch
layer under every menu screen, exactly as the original, **without reopening the Android
binary**.*

Canonical spec: `formats/help.md`; executable model `ffd/menus/help.py`; vectors
`tests/fixtures/menu_help_vectors.json` (`fforacle.menus.help/1`, produced by the original
`libjniproxy.so` under `tools/help_oracle.py`); engine view `tools/help_oracle.py export-engine`
(`fforacle.menus.help.engine/1`, `ffd/menus/help_engine.py`). Labels **ARM** / **DEC** as in the
battle contract. Where this guide and `help.md` disagree, `help.md` wins.

---

## 1. What to implement, in dependency order

| # | piece | original | model | spec | label |
|---|---|---|---|---|---|
| 1 | the help table from `system_message.msd` §3 / §14: trailing empty lines trimmed, a terminator per column | `GameClass::LoadHelp` (+ `LoadMessageData`'s two sections) | `load_help`, `parse_help_text`, `help_columns` | §2.1–2.2 | ARM (file layout DEC) |
| 2 | the getters (page count, line count, title, line) | `GameClass::GetHelp*` | `get_help_*` | §2.3 | ARM |
| 3 | opening: column list or a column's page, the return mode | `MenuClass::SetHelpDialog` (both), `SetHelp` (both), `HelpFuncStart` | `set_help`, `set_help_dialog`, `set_help_default`, `help_func_start` | §4 | ARM |
| 4 | one frame: the column list (OK / tap opens, up / down wrap, Cancel / Back, touch selects; column 14 opens the privacy policy), a page (Cancel / Back / OK on the last page leave) | `HelpFunc`, `HelpFuncColumn`, `HelpFuncPage` | `help_func`, `help_func_column`, `help_func_page` | §5 | ARM |
| 5 | leaving: back to Config with its cursor on Help, or closing with the 5-frame fade | `InitMenuMode(12)` / `InitHelpReturn`, `MenuFunc` | `init_menu_mode`, `init_help_return`, `menu_func` | §6 | ARM |
| 6 | the touch layer: widgets, taps, the scrolling list with inertia, the scroll bar, clamping | `ResetWidget` (help case), `AddWidget`, `GetLayoutDataParam`, `MoveWidget` | `reset_widget`, `add_widget`, `layout_param`, `move_widget` | §7 | ARM |
| 7 | drawing: 8 bordered column rows with the cursor; the title and the scrolled lines, the last column in the small font; the fade | `DrawHelpColumn`, `DrawHelpPage`, `DrawMenu` | `draw_help_column`, `draw_help_page`, `draw_menu` | §8 | ARM (calls); what they draw DEC |

For FFSeraph's route the minimum is 1–5 plus the page's drawing (7): op 0x76 at Map 301 opens
the page or the list, and the script waits (wait kind 0x14, mode 0x30004) until `MenuFunc`
returns 1. The touch layer (6) is what makes the page scroll on Android; a keyboard / pad engine
may scroll by its own rule (§3).

## 2. The data an engine must carry

* From `system_message.msd`: the help strings of the game's language (section 3) and the column
  ranges (section 14); `help_columns` gives each column's title and body lines as the screen
  shows them, the last column flagged small. Keep the per-column entry count (title + body lines
  + terminator) — the page count and the OK-to-leave rule depend on it.
* The screen state of `help.md` §3: state, next state, column, page, return (−1 or a menu mode),
  top-start; the list scroll and the column list's saved scroll.
* `layout.dat` records 0x179 (the list frame: x, y, w, h), 0x17a, 0x17b, 0x17c, 0x17e, 0x17f
  (text / cursor anchors) and 0x186 (Back).

## 3. Decisions an engine has to make (the original leaves them open)

* **Scrolling without touch.** On Android a column's text is one scrolling list; the page index
  that left / right change is never drawn, and op 0x76's page argument has no visible effect. A
  pad engine can (a) scroll by 24-px lines with up / down, (b) page by 17 lines with left / right,
  or (c) reproduce Android exactly (left / right do nothing visible). Keep OK's leave rule
  (OK leaves after pages − page presses, counting the terminator's extra page) for the vectors.
* **The privacy column (14)** opens a web page on Android; an engine without a browser shows
  nothing and stays on the list (the original also stays).
* **Mobile** pages its help by 17 lines (boot §11); an engine that wants the Mobile look pages
  instead of scrolling (the Mobile screen is not modelled).
* The column list shows 8 rows; up / down wrap through every column, a touch only reaches the
  rows on screen.

## 4. Conformance

`menu_help_vectors.json`, per record `case` (the family), `routine` (one of 29), `args`, `state`,
`expect` (`ffd/menus/help_vectors.py`):

* `state` — `menu` (runs of the MenuClass image), `lines` / `ranges` / `columns_n` / `last` /
  `help` (the text, the ranges, the column count, the small-font column, the help table:
  entries are line indices, −1 a terminator, `null` a skipped column), `layout`
  (`{count, records}`), `anims`, `widgets`, `font`, `native_reset` (`false`: `ResetWidget` is a
  call, the cases that go back to Config).
* `args` — the arguments; `inputs`: per frame `{trigger, repeat, touching, touch10, x, y}` (key
  masks; the touch panel; x / y as binary32 bit patterns).
* `expect` — `ret` (a list per frame for `MenuFunc`), `menu` (the changed MenuClass runs),
  `calls` in order (keys asked, `ReserveSE`, `ReserveSoft`, `_sprintf`, `_MALLOC`,
  `GetTouchInfo`, `MtxTouchPanel::GetPosition`, `ResetWidget` when recorded, `SetRemainDialog`,
  `InitMenuItemCtrlSelectParam`, `MenuWidget::ResetSelectState`, the JNI calls, `ConfigFunc`,
  `MtxAnmCtrl::Exec` with the time's bits, and the draw calls with their arguments:
  `DrawMenuBG`, `DrawLayoutData`, `SetColor`, `DrawWidget`, `SetScissor`, `ResetScissor`,
  `DrawBorderWindow`, `SetUserMessage` (the string as a line index), `MtxFont::SetSize`,
  `FillRect` with the colour); `help` for `LoadHelp` / `GameClass::InitHelpInfo`. `MenuFunc`
  vectors run `MenuFunc` then `DrawMenu` per frame, with a `["frame", i]` marker.
* Families: `load` 40, `get` 60, `set` 50, `func` 80, `reset` 50, `return` 30, `touch` 80,
  `draw` 50, `frame` 40 (6–24 frames of `MenuFunc` + `DrawMenu`), plus 269 forced corners
  (`"edge": true`).

`export-engine` writes the same vectors as `{case, routine, args, data, before, after, ret,
calls}` with named fields (menu, help, widgets, touch, list; floats as numbers) — no offsets.

Replay classes for an engine with its own state: **state only** (`get`, `set`, `func`, `return`:
compare the named fields and the sound / key calls); **touch** (`touch`, `frame`: needs the
binary32 rules of `help.md` §7.2); **drawing** (`draw`, the `frame` draw calls: compare the
layout record, the position and the line shown — the positions are what an engine places, the
record's contents are `layout.dat`'s).

## 5. Status in the engines

* **FFSeraph**: stops on op 0x76 (it has the op and the pause mode from the event-VM contract,
  `contract_ffseraph_event_vm.md`); this contract is the missing screen.
* **FFSmith**: no Help screen yet; its menus can take §1 1–5 and 7 with its own input (§3).
