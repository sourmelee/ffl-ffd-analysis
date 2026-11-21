# Menus and UI: what is decoded, what is not (survey 2026-10-12, rev. 2026-10-21)

[Documentation home](../README.md) · [Section index](README.md)

What remains undecoded in the menus and the user interface of Android FFD, ranked by what the
engines need, with the Mobile (FFL) counterparts to preserve. Method: every `MenuClass`,
`JobsMenu*`, UI-side `GameClass` / `BattleClass` / `FieldClass` routine in
`Decomp/FFV_FFD_compare/libjniproxy.so_new.c` (function sizes are decompile lines), the data files
of `main.obb`, FFOracle's docs and models, and a search of FFSmith and FFSeraph for each routine.

## Already decoded (no work needed)

| area | where |
|---|---|
| Shops: buy / sell screens, money, bag, every `MenuClass::Shop*` routine | ARM, `ffd/shops`, `formats/shops.md` |
| Item sort (`MakeSort` / `CalcSortValue` / `SortItem`) | ARM (field family `pdata`) |
| Job-level cap raise with JP (`MenuClass::JobFunc` part), job list (`CreateJobList`) | `formats/job_progression.md` (HIGH, decompile) |
| Memory items and the Memory screen's point source (`GetItemMemoryParam`) | `formats/items.md`, `battle_resolution.md` §10 (press rules still open) |
| Field message box, sentences, choices, dialogs, help-dialog op 0x76 (the op and its pause mode; the Help screen itself is #14) | ARM, `ffd/field/message.py`, `sentence.py`, `dialog_ops.py`, `modes.py` |
| Battle command menu contents (`SetBtlPlayerAbility`, `IsAbilityUse`, `CheckBattleMenuCommand`, `StartSelectCommand`, …) | ARM, `ffd/battle/commands.py` |
| Equipment stats once equipped (`GameClass::SetMemberEquipStatus`) | ARM (battle family `equip`) |
| **Equipment rules, Optimal, the equipment list, the Equip screen** (was #1 below; 2026-10-13) | ARM, `ffd/menus/equip.py`, `formats/equipment.md`, `contract_equipment.md` |
| Battle UI pictures (digits, cursors, icons, overlays, window frames) by rectangle | `development/ports.md` (battle UI) |
| The save record, suspend record, slot summaries | ARM, `formats/saves.md` |
| **The Help screen** (was #14; 2026-10-21): the help table from `system_message.msd`, the column list, a column's text, the privacy-policy column, leaving to the field / title / Config, the fade; **the menu touch layer** under it (`MoveWidget`: taps, the scrolling list, inertia, the scroll bar; `ResetWidget`'s help case, `AddWidget`, `GetLayoutDataParam`) | ARM, `ffd/menus/help.py`, `formats/help.md`, `contract_help.md` |

## Not decoded, ranked

Value = how much an engine's gameplay or look depends on it; effort = decompile size and how much
existing oracle infrastructure carries over.

| # | area | original routines (lines) | data | engine need | effort |
|---|---|---|---|---|---|
| 1 | ~~**Equipment rules**~~ — **done 2026-10-13** (`formats/equipment.md`): what may be equipped where, two-handed / shield / dual-wield, slot locks, unequip into the bag, *Remove all*, *Optimal*, the stat preview, equipment change in battle | `MenuClass::IsEquip` 151, `IsPartEquip` 31, `IsBothHand` 24, `Equip` 66, `UnEquip` 31, `EquipTakeOffAll` 75, `IsEquipTakeOffAll` 46, `SetEquipStrong` 279, `SetEquipStrongForAbility` 35, `CalcAfterEquipStatus` 74, `SetAfterEquipStatus` 26, `EquipFunc` 640; `BattleClass::BattleMenuEquipChange` 397, `CheckEquipFlag` 49, `SetBtlEquipParam` 85; `GameClass::CheckRemoveAbilityEquipChange` 30, `IsEquipChangeAbility` 13 | item struct +0x10 / +0x26 / +0x5c, member +0x4e…+0x5a | **both** — the Equip screen, battle *Equip* command, and event op 0x09 `EquipItem` (FFOracle's field model stubs `MenuClass::Equip`'s result) | small–medium; the member / item / bag images and `SetMemberEquipStatus` are already in the oracles |
| 2 | ~~**Item and magic use in the field**~~ — **done 2026-10-13** (`formats/field_use.md`): who can be targeted, HP / MP restore and revive outside battle, stat-up items (max HP / MP), consumption, the item-event hand-off | `MenuClass::ItemFunc` 913, `UseItem` 151, `ItemEffect` 64, `IsItemSelect`, `IsItemDelete`, `MagicFunc` 607, `UseMagic` 323, `IsPotencialMagic` | item use fields, magic bodies | both (FFSmith's Item menu uses its own rules) | medium |
| 3 | ~~**Battle target selection and the battle menus**~~ — **done 2026-10-19** (`formats/battle_menu.md`): initial cursor, cursor order, which targets are selectable, single / all toggle, the Item / Skill / Equip sub-menus, member switching, the cursor memory, the keypad cursor nothing calls | `BattleClass::InitTargetCursor` 496, `SelectTargetExec` 487, `MoveEnemyTargetCursor` 77, `MovePlayerTargetCursor` 122, `BattleMenuMain` 560, `BattleMenuSkill` 316, `BattleMenuItem` 359, `BattleMenuExec` 292 | — | both (FFSeraph ported part of it natively in 0.1.80 from the decompile; model + contract now, `contract_battle_menu.md` §5 lists FFSeraph's gaps) | medium–large |
| 4 | ~~**Ability, job and formation screens**~~ — **done 2026-10-13** (`formats/ability_job.md`): set / remove abilities and their slot rules, job change (the before / after preview), front / back row and party order | `MenuClass::AbilityFunc` 497, `IsAbilityChangeEnable`, `set_equipAbility`, `check_equipAbility`, `CreateSelectAbilityList`, `JobFunc` 513 (job change part), `keep_jobStatus`, `back_jobStatus`, `set_jobStatusList`, `FormationFunc` 385 | member +0x134 | both | medium |
| 5 | **Screen layouts** (`layout.dat`): the position, size and content of every element of the field menus, the save / load slots and the member panels | `GameClass::DrawLayoutData`, `GetLayoutParam`, `GetLayoutDataParam`; read by 30+ `MenuClass` draw routines and `DrawSaveSlot*`, `DrawMemberInfo*` | `layout.dat` (7 814 B) | both (presentation) | small — **the format is decoded below** |
| 6 | **Text pipeline**: message tokens and control codes, name substitution, string width, alignment, multi-line wrapping | `GameClass::StrParseMessage` 74, `StrParseMessageOneLine` 59, `GetUserMemberString` 173, `StrGetRegularName` 109, `GetTokenChangeString`, `GetTokenRemoveString`, `DrawString` 83, `DrawStringMultiLine` 112, `GetStringWidth`, `SplitString`, `MesCut` | msd files | both (unresolved question 20) | small–medium |
| 7 | **Title, save / load and config scenes**: title menu flow, slot list, play time, config items (BGM / SE volume, the paid chiptune-BGM option) | `GameClass::TitleScene` 906, `TitleSceneDraw` 375, `TitleSceneInit` 156, `SaveSceneDraw`, `DrawSaveSlot*`, `MenuClass::ConfigFunc` 260, `DrawConfig` 161, `SuspendFunc` | `layout.dat` | both (FFSeraph gate B2) | medium |
| 8 | **World-map menu**: the place list and map view | `MenuClass::InitWorldMap`, `ExecWorldMap` 413, `CreateWorldMapPlaceList` 343, `SetWorldMapParam` 251, `DrawWorldMap` 182 | `field_constant.dat` 0xbf.. colours | both | medium |
| 9 | ~~**Memorist's Memory screen** press rules~~ — **done 2026-10-13** with #2 (`field_use.md` §6) | `MenuClass::CreateMemoryList`, `InitMemoryEditInfo`, `UpdateMemoryParam`, `SetMemoryEditDialogConfirm`, inside `ItemFunc` | — | both | small |
| 10 | **Name entry** | `MenuClass::NameInputFunc`, `Set_NameInputData`, `SetNameInputSelectStr`, `DrawNameInput` | — | FFSmith (FFSeraph has its own `FIELD_NAME_ENTRY`) | small |
| 11 | **Primitives**: window frames, cursor blink, wipes, scroll bars | `GameClass::DrawWindow` 69, `DrawWindowFrame` 125, `DrawCursor*`, `SetWipe`, `DrawWipe`, `DrawScrollBar` | `sysimg0` | both (presentation) | small |
| 12 | **Touch widgets** (lists, slide pad, buttons, scroll bars) — the shared layer (`MenuClass::MoveWidget`, `AddWidget`, `GetLayoutDataParam`) is **done** with #14 (`formats/help.md` §7); the `JobsMenu*` classes and the other screens' `ResetWidget` cases are not | `JobsMenu*` (10 classes, ~4 000 lines), `MenuClass::InitMenuItemCtrl` 1 129, `ResetWidget` 1 021 | `layout.dat` | low for keyboard / pad engines | large |
| 13 | **Mobile menus** (preservation): the FFL menu tree and its differences | jar `class_5` (89 methods, the menu class) | `message.dat` | preservation | medium |
| 14 | ~~**The Help screen**~~ — **done 2026-10-21** (`formats/help.md`, `contract_help.md`; op 0x76's page argument turned out to have no visible effect on Android) (`menu_pause_help`, mode 0x30004 — where event op 0x76 `ShowHelpDialog` goes; the field side, the op and the pause mode are ARM, the screen is not): column / page navigation, the return to the column list, drawing | `MenuClass::SetHelpDialog(int, int, bool)` 51, `SetHelpDialog()` 48, `SetHelp` 50 + 47, `InitHelpInfo` 15, `InitHelpReturn` 39, `HelpFunc` 62, `HelpFuncStart` 48, `HelpFuncColumn` 79, `HelpFuncPage` 47, `HelpFuncPageReturn` 12, `DrawHelp` 25, `DrawHelpColumn` 113, `DrawHelpPage` 117; `GameClass::LoadHelp` 84, `GetHelp*` 76 | the help lines of the loaded message table (GameClass+0x4de18, per-column ranges +0x4de38) | **FFSeraph now** — its live story route stops on op 0x76 at Map 301 (frame 7977) | small–medium |
| 15 | **The field main menu** itself: opening, the command column, moving between screens, closing | `MenuClass::MenuInit` 147, `MenuFunc` 379, `DrawMenu` 102, `DrawMainMenu` 449 | `layout.dat` | both (FFSeraph gate B2) | medium |
| 16 | **The Status screen** | `MenuClass::StatusFunc` 50, `DrawStatus` 473 | `layout.dat` | both (presentation-heavy) | small–medium |
| 17 | **The battle HUD**: the party window (names, HP / MP, ATB gauges, the target-mode variant), status icons, the skill info window, the top / bottom message boxes as drawn, the enemy window | `BattleClass::DrawPlayerParamWindow` 259, `DrawPlayerParamWindowTargetMode` 210, `DrawPlayerMagicStatusIcon` 172, `DrawSkillInfoWindow` 163, `TopMessageDraw` 100, `TopMessageExec` 38, `StatusDispDraw` 77, `DrawPlayerErrorStatus2Msg` 72, `DrawEnemyParamWindow` 52, `DrawMenuActCursor` 25, `StartBottomMessage` 69, `EndBottomMessage` 35 | `sysimg` rectangles (`development/ports.md`) | FFSeraph (its `BattleSceneDraw` boundary) | medium |

Also found: `layout.dat` holds 91 records after its declared count (never drawn); `dbgmes.msd`
(debug messages) and `ver_debug.txt` ship in the OBB; the config screen gates a purchasable
chiptune BGM option (`GameClass::IsNoPaymentUseChipTuneBGM`, `IsPaymentItemEnable`).

## `layout.dat` (decoded 2026-10-12, HIGH: `GameClass::DrawLayoutData`, `GetLayoutParam`)

Big-endian. `u16 count`, then `count` records of 14 bytes (the file carries 558; records past
`count` are refused by every reader). Record *i* starts at `2 + 14·i`:

| off | type | field |
|---|---|---|
| 0 | u8 | kind 1–13 (other values draw nothing) |
| 1 | u16 | parameter (string / texture / slot index, by kind) |
| 3 | u16 | x |
| 5 | s16 | y |
| 7 | u8 | u (kind 2: texture u) |
| 8 | u8 | v (kind 2: texture v) |
| 9 | u16 | w |
| 11 | u16 | h |
| 13 | u8 | flags: bits 0–2 horizontal anchor (2 = centre: x + w/2, 4 = right: x + w), bits 3–5 vertical anchor (0x10 = middle: y + h/2, 0x20 = bottom: y + h), bit 6 multi-line text, bit 7 (kind 7) clear = the flag argument of `DrawPlayTime` (not traced further); bits 0–5 are also the text alignment |

The caller adds its own offset to x and y. Kinds:

| kind | draws |
|---|---|
| 1 | string *parameter* of the loaded message table (GameClass +0x4de00) |
| 2 | texture *parameter* at (u, v, w, h) |
| 3 | a window (`DrawWindow` x, y, w, h, alpha 255) |
| 4 | the runtime string slot *parameter* (GameClass +0x4dfc0) |
| 5 | `GetUserMemberString(parameter)` (names and member values) |
| 6 | the animation controller slot *parameter* (GameClass +0x4e048), placed at x, y |
| 7 | play time from the int slot *parameter* (GameClass +0x4df80), right-aligned, capped at 359 999 s |
| 8 | the int slot *parameter* as a decimal number |
| 9 | the layout cursor *parameter* (`DrawLayoutCursor`) |
| 10 | status icons: one 16-px icon per set bit 0–21 of the int slot (UV ids 0x3c, 0x3e, … 0x66), advancing x by 16 per drawn icon |
| 11 | an item from the int slot: its icon (`icontbl[type]`, none for type 0x19) and name |
| 12 | a number from the system counters (+0x34768, or +0x3479c from index 13; index mod 13) |
| 13 | a fixed picture of texture 1 from the rectangle table at ELF 0x419bfc (u, v, w, h per entry) |

Parser: `ffd/ui/layout.py` (tests `tests/test_ui_layout.py`). `GameClass::GetLayoutDataParam(rec, k)` (k = 0 kind … 8
flags; ARM, `formats/help.md` §7.3) sign-extends every 16-bit field, x included, and answers −1 past the count. Open: which record range each screen uses (the record indices are
constants in the callers).

## Recommended order

1. ~~**Equipment rules** (#1)~~ — done 2026-10-13 (FFOracle 0.19.0, FFSmith 0.7.0).
2. ~~**Field item and magic use (#2)**~~ — done 2026-10-13 (FFOracle 0.20.0, FFSmith 0.8.0), with
   the Memory screen (#9). Next: the ability / job / formation screens (#4), the rest of the menu
   gameplay.
3. ~~Battle target selection (#3)~~ — done 2026-10-19 (FFOracle 0.22.0; FFOracle chain only, the engines take it later).
4. **For FFSeraph's live route:** ~~the Help screen (#14)~~ — done 2026-10-21 (FFOracle chain;
   `contract_help.md`) — then the battle HUD (#17).
5. Presentation: the layout screen map (#5), the text pipeline (#6), primitives (#11).
6. The main menu (#15), the Status screen (#16), title / save / config (#7), world-map menu
   (#8), name entry (#10).
7. Mobile menus (#13) for preservation, alongside each Android area.
