# Format: Battle text — messages, windows, the damage digits

[Documentation home](../README.md) · [Section index](README.md)

*2026-11-02 (FFOracle 0.35.0). Models: Android `ffd/battle/text.py` (`BattleText`, on the
`ffd.menus` GameClass image plus a `BattleClass` image), replay `ffd/battle/text_vectors.py`,
oracle `tools/btltext_oracle.py` (ARM, families `bmsg`, `bparam`, `bmenu`, `bwin`, `bdamage`);
Mobile `ffd/mobile/battle_text.py` (`class_16`), oracle `tools/mobile_btltext_oracle.py` (JVM).
Built on `text_layout.md` (fonts, string routines) and `menu_text.md` (the GameClass image, the
recorded calls, the touch widgets, the Mobile layout engine).*

Every `BattleClass` routine that draws text, down to the OpenGL ES calls (Android) or the DoJa
calls (Mobile). Windows, icons, sprites, images, animation controllers and effects are **recorded
calls** with their arguments (as in `menu_text.md` §4); the battle's own sprites, poses and effect
playback are `battle_presentation.md` / `effects.md`; the command menu's logic and the target
cursor are `battle_menu.md`. Coordinates are the 640 × 384 screen (Android) and 240 × 320
(Mobile); system message numbers are ids into `system_message.msd` / `sysmes.dat`, not texts.

## 1. The BattleClass image (Android) — HIGH

The vectors map a `BattleClass` at `0x5040_0000` (`BC`, 0x8200 bytes) next to the GameClass of
`menu_text.md` §1. Thirteen `BTLACT`s of 0x840 bytes from +0x1a8 (slots 0..4 the party, 5..12 the
enemies):

| BTLACT | what |
|---|---|
| +0 / +4 | on; the slot |
| +8 | the member (`MEMBER_STATUS *`, the victory window's `SetUserMember`) |
| +0x10 | the member index (the name at GameClass +0x1a180 + 0x4c4·i) / the monster id |
| +0x2c / +0x30 / +0x38 | max HP, HP, MP |
| +0xb4 | status (& 0xc0: out of every window; bit 7 the red name and message 0x11F) |
| +0xb8 | status 2 (bit 0 the status counter; +0xb9 bit 2 no counter; +0xbb bit 5 the orange name) |
| +0xba bit 0 | a reserve enemy (counted, not named) |
| +0xbc | the damage word: bits 4 / 5 HP / MP numbers pending; **+0xbe (its third byte) the ATB mode** |
| +0xc8 / +0xd0 | the HP / MP change to show |
| +0x138 | speed class (0x10 normal: grey gauge; above red, below cyan) |
| +0x140 / +0x144 / +0x14c, +0x1b0..+0x1e0, +0x220 / +0x224 | the buffs and their remaining turns (the icon row) |
| +0x1f0 | the status counter's value |
| +0x408 / +0x40c, +0x410 / +0x414 | the ATB gauge and the second gauge (value, max) |
| +0x63c / +0x640 | an enemy's position (`CheckEnemyPosition`); +0xa0 its overlap flag |
| +0x648 | the `MtxObjCtrl` (+0x8e shown, +0xb8 / +0xbc + +0xc4 / +0xc8 the screen position, +0xb0 / +0xb4 the size) |

`BattleClass`: +0x6dfc phase (2 menu, 3 victory), +0x6e0c / +0x6e0d menu flags, +0x6e18 the menu
mode, +0x6e20 the choosing member's `BTLACT *`, +0x6e50 / +0x6e68 / +0x6e70 the menu lists and
widgets, +0x7c4c target mode, +0x7c6c.. the top message (on, 0x100 bytes of text, timer, icon),
+0x7d78.. the bottom message (on / finished, the line array, count, first line, blink, wait),
+0x7de4 the battle speed, +0x7de8 bit 2 the sides swapped, +0x6e00 / +0x6e04 the victory
window's state and member, +0x7e04..+0x7e0c its EXP / gil / AP, +0x7e30 / +0x7e58 the result's 10
items and counts, +0x816c the enemy groups (id, count) × 5.

## 2. Messages — HIGH

* **Top** (`StartTopMessage(s, t)`): on, the text (`__strcpy_chk` 0x100: a longer one aborts),
  the timer t, scaled when positive to max(1, speed · t / 16) (the shift rounds toward zero), no
  icon (−1). `StartTopMessageIcon(s, t, icon)` keeps t as given. `TopMessageExec`: −1 forever, −2
  until a tap (`GetTouchInfo()+0x10`; then `ReserveSE(1)` and off), below −2 counts up to −2,
  above 0 counts down and switches off at 0. `TopMessageDraw`: a 640 × 32 window (alpha 0xA0), the
  text centred at (320, 16) (flags 0x12), or with an icon ≥ 1: icon and text centred together (the
  icon at ((0x27E − text − icon) / 2, 16), the text 2 px right of it, flags 0x11).
* **Bottom** (`StartBottomMessage(s)`): the old lines freed, the text split by
  `CalcStrLineCount` / `CreateStrParseMessage` at width −1 (newlines only), the first line 0, a
  10-frame wait, the blink 0. `BottomMsgDraw`: a 640 × 109 window at y 0x113, up to four lines
  from the first at (0x78, 0x11F + 0x16·k) in font size 20 (then back to 16), and the arrow
  (sprite 0x95 at (580, 0x17A, or 0x17C while the blink counter's bit 3 is clear)) when the
  message is not finished (+0x7d79), the wait is over and lines remain (or +0x7da8).

## 3. Windows — HIGH

* **Party** (`DrawPlayerParamWindow`): a window at (0xA8, 0x113, 0x1D8 × 0x6D); per member a
  bordered row 0x69 / count high (the choosing member's highlighted); for an actor that is on: the
  name at 0xB4 (the chooser's in yellow over a black copy 1 px down-right), HP right-aligned at
  0x140 in the status colour, "/" at 0x144, max HP at 0x178, MP at 0x1A2; the gauge frame
  (sprite 0x88 at 422) and the gauge, its offset and height from sprite 0x89's rect: width
  value · w / max (capped; the whole width when the ATB mode has 0x30), coloured by the speed
  class, or blue and yellow when full in an ATB mode with 0x38; a second (green and white) gauge
  for the modes with 0x30; then the buff icons at 0x1DE (`DrawPlayerMagicStatusIcon`: the three
  stat changes +0x140 / +0x144 / +0x14c against 0x20 — icons 0x70..0x75 —, status-2 bit 1 (0x77)
  or the speed class (0x76 / 0x78), status-2 bit 5 (0x79), status-2 bit 7 (0x7A; 0xB4 for
  language 2), +0x220's kind (0x7B + the first bit of +0x224); each hidden while its turns are
  below +0x7de0, unless +0x7dbc bit 0).
* **Target mode** (`DrawPlayerParamWindowTargetMode`): the full-width form (names at 0xC, HP at
  0xAC, max HP 0xE4, MP 0x10E, buffs 0x116), the status icons from 0x176 every 0xE px
  (`DAT_00418740`: (mask, icon) (64, 57), (2, 181), (1, 52), (4, 53), (8, 54), (16, 55), (32, 56))
  and at 0x1F8 the first status message that applies (`DrawPlayerErrorStatus2Msg`: status bit 7
  0x11F, status-2 bit 0 0x127, status bits 12, 11, 9, 14, 10, 8 — 0x124, 0x123, 0x121, 0x126,
  0x122, 0x120 —, status-2 bit 6 0x152).
* **Enemies** (`DrawEnemyParamWindow`): `CalcEnemyGroup` first runs `CheckEnemyPosition` (an
  enemy whose box another enemy further right overlaps vertically gets +0xa0 = 1), then groups
  the enemies that are on and not out by id in order (5 rows of (id, count)); reserve enemies are
  counted into a row of id **0xDF** written at the index after the last used row — with five
  groups that is past the table. The window (0, 0x113, 0xA8 × 0x6D): each row's
  `GetEnemyData(id)` name at (6, 0x118 + 0x15·k) — the 0xDF row too —, the count
  (`DrawValueString`, at 0xA2) when > 1.
* **Skill info** (`DrawSkillInfoWindow`, menu modes 2..5): the chooser's name, system message
  0x15 and MP; the selected entry's name and description (a second window, `DrawStringMultiLine`):
  a spell (mode 2: system message 0x8B / 0x8C by its kind byte, and its cost), an item (mode 3),
  or in modes 4 / 5 the item list (box kind 4) or the member's equipment slot (kind 6); 0x1E7 as
  the description of the item already chosen.
* **Menus** (`BattleMenuDraw`; `DrawBattleMenuMain` / `Skill` / `Item` / `EquipChange`): mode 1
  the widget at +0x6e70 (unless +0x6e30 > 0), modes 2 / 3 a window and the widget at
  +0x50·slot + 0x50, modes 4 / 5 two windows and the widget at +400 — the widgets are
  `menu_text.md` §7. `DrawMenuActCursor`: `DrawBtlIconAnime(1)` on the chooser's object (x
  mirrored to 0x1EA − x with the sides swapped).
* **Status counters** (`StatusDispDraw`): per actor that is on, not out, without +0xb9 bit 2 and
  shown: the status animation (`DrawBtlStatusAnime`: the system data +0xd8, textures +0x2f8) when
  +0x505 / +0x834 / +0x838 say so, and with status-2 bit 0 the value +0x1f0 as two digits from
  texture 2 (`DrawImageEx`, 16 × 16 cells from 15 × 15 at u = digit · 16; the tens only when
  > 0), mirrored with the sides.
* **Victory** (`BattleScaduleWinDraw`, state > 1): system messages 0x74 / 0x56 / 0x67 with gil,
  EXP and AP (AP only when > 0) right-aligned at +0x164; a second window with the headers 0x1E0 /
  0x1DE / 0x1DF and per member (`SetUserMember`) `GetUserMemberString` 0x10 and 0x23 — the member
  of +0x6e04 shows 0x1E1 in yellow instead, in the first column in state 4 and in the second in
  states 0x66..0x68; a member without a `MEMBER_STATUS` ends the drawing. Both windows move right
  by 0x10C with the sides swapped.
* **Result** (`BattleResultDraw`): the title 0x108, ten item rows (ids under 0x280: icon
  0x3A + 2·kind under kind 0x18, the name, the count) and the fade (black at +0x6df8's alpha).

## 4. Damage digits — HIGH

`PlayDamageEfc(actor, hp)` runs when the damage word has bit 4 (HP) or 5 (MP): it plays effect 0
(3 with +0x7db3) on the actor's object (`EffectPlay`, injected in the check), and writes the
number into the effect's parts — for each part k of kind 0, its animation controller gets
texture 2 (`SetImageList(0, …)`: mode +0x20 0 — slot 0 of +0x28 when the count +0xb0 allows, 1 —
the one slot), u = digit · 16 (+0x38), the row (+0x3c: 0 for a value ≤ 0, 0x10 above, +0x20 for
MP), 15 × 15, and the run offset (parts − digits) · 8 − 8 (+0x54). The test is `digits < k`, so
one part past the digits still gets an image (the divisor is 0 by then, and ARM's division by
zero gives 0: a "0"); later parts get none. The y is clamped to [16, 275 − h / 2 − 8] (h the
object's +0x68). `PlayMissEfc` plays effect 1 and writes "Miss" into every kind-0 part (u 8,
56 × 16, v 0xB0 + 0x10 · the row of `DAT_004187b0` by language). The flags are written into the
effect before any NULL test (+0x2c bit 0 cleared for an object with +0x170, set with the sides
swapped), so an `EffectPlay` that returns NULL crashes there.

## 5. Mobile — HIGH

`class_16` (`c`), into off-screen buffer 1 (the party and enemy windows into the graphics given):

* **Top** (`method_592(s, t)`): on, t scaled by the speed (`field_606`) as on Android, a 240 × 24
  window at y 136, the text centred at (120, 142). `method_593(s, icon)`: the timer −1, an icon
  1..26 (8 × 8) and the text centred together by the font's bounding box (else the text alone).
* **Bottom** (`method_595(s)` starts and clears the 240 × 136 window at y 160, `method_597` steps,
  `method_596` ends and redraws the windows `field_608` says): a **typewriter** — one character
  every `field_588` ticks (all of them in one step when 0) at (16 + the width so far, 172 + 16 ·
  line); ';' and newline start a line; `<C n>` the colour `class_20.field_872[n]` (27 colours),
  `<S n>` the speed, `<W n>` waits n ticks, `<K>` waits for the key mask 1048608, `<E>` ends; at
  the end a key finishes it; an unknown or unclosed tag is drawn as '<'; a bad number throws
  (`NumberFormatException`).
* **Windows** (`method_578` plain, `579` with the actor's member name, `580` the party list with
  the layout records 433 / 434), **party** (`method_699`: names and a 48 × 7 strip of picture 1)
  and **enemies** (`method_701`: `method_698`'s overlap flag, the groups — the hidden enemies in a
  row of id **223**, the same 0xDF as Android and written the same way: with five groups it is
  `field_660[5]` of an `int[5][2]`, an `ArrayIndexOutOfBoundsException` —, names and counts).
* **Result** (`method_556`): title 264, ten items (ids 1..639; the icon from the second row when
  the bag already holds 99), then **the items are added to the bag** (`class_20.method_888`:
  kind 25 skipped, capped at 99, the bag list updated) — an id of 640 throws there, after the
  drawing; then the fade (+24 a step to 255) and the end.

**The decompile is not the authority** here either: the decompiled `method_556` reads
`field_625` / `field_626` (`r`, `s`) but the bytecode reads `c.s` and `c.t`; the oracle found it,
`javap` confirmed it.

## 6. Verification

* ARM: `tools/btltext_oracle.py diff` — 150 random cases a family (750) and edge cases (the bottom
  message's arrow, a tap ending a −2 message, `StartTopMessage` at 255 and 256 bytes, the status
  counters on both sides, the skill window without lists and in every mode with a selected entry):
  0 mismatches; fixture `tests/fixtures/battle_text_vectors.json` (195 vectors,
  `fforacle.battle.text/1`). Every program draws its windows again after a font sync
  (`MtxFont::Sync`): a string's glyphs are only queued the first frame it is drawn and drawn as
  quads from the next, so without the second pass only the strings — not their positions or
  colours — would be compared. Model coverage by the generators 97 %. The battle routines read no
  `layout.dat`, so there is no retail run on Android: the strings are synthetic.
* JVM: `tools/mobile_btltext_oracle.py` — 700 synthetic cases and 200 on the jar's own tables
  (`--retail`, diff-only), the display list, the Java exception, `class_16`'s state, the enemy
  groups, the overlap flags and (after `method_556`) the bag compared: 0 mismatches; fixture
  `tests/fixtures/mobile_btltext_vectors.json` (240 vectors, `fforacle.mobile.btltext/1`); model
  coverage 94 %.
* Mutation against the fixtures: `ffd.battle.text` 1 449 / 1 641, `ffd.mobile.battle_text`
  565 / 631. The survivors are equivalent — anchor flags whose bit 0 the centring / right
  alignment overrides (0x12 / 0x14 / 0xC + 1), `StatusDispDraw`'s unused `GetColor`, the float
  helpers' saturation bounds, zero bytes written into zeroed controllers, sentinels compared only
  against −1, the replay's world cache, `Integer.parseInt`'s range guard — or rare in the
  fixtures: the later status-message priorities, boundary overlaps of enemy boxes, the victory
  window's states 0x66..0x68 on the chosen member, the Mobile party window without picture 1,
  `method_888` removing an item at count 0.

## 7. Not covered

The command menu's logic and the target cursor (`battle_menu.md`), the sprites' poses and effect
playback (`battle_presentation.md`, `effects.md`), Mobile's damage numbers (`class_12` effects),
`method_594` (the Mobile top message's timer: no drawing), the mini-map (0.36.0).
