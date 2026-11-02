# Format: Text layout — the font, the string routines and the field's text

*2026-10-27 (FFOracle 0.33.0). Models: Android `ffd/text/font.py` (`MtxFont`),
`ffd/text/layout.py` (`MtxGraphics3D` / `GameClass` string routines),
`ffd/text/field_text.py` (`FieldClass` text pieces); Mobile `ffd/mobile/text_layout.py`
(`class_20` string routines), `ffd/mobile/field_text.py` (`class_10.method_197`'s text pieces).
Oracles: `tools/text_oracle.py` (ARM, families `utf8`, `font`, `gfx`, `game`, `field`) and
`tools/mobile_screen_oracle.py` (JVM, parts `text`, `fieldtext`, `queue`). Menu text (0.34.0)
and battle text (0.35.0) build on this page.*

What a string becomes on the screen: the glyphs, their widths, the line breaks, the alignment and
the position, down to the OpenGL ES calls on Android and to the DoJa calls on Mobile. Neither
platform ships a font of its own — Android asks Java for each glyph, Mobile draws with DoJa's
`Graphics.drawString` — so both oracles stand in a **synthetic font** for the system one, and
its metrics are part of the check's contract (below). Story text and its tags are `text.md`.

## 1. Android: strings — HIGH

Strings are UTF-8 (the msd text). The routines step by the lead byte (`GetUTF8Size`: < 0x80 one
byte, 0xC2..0xDF two, 0xE0..0xEF three, < 0xF8 four, < 0xFC five, < 0xFE six, 0xFE / 0xFF none)
and handle a character as its UTF-8 bytes **packed little-endian into an int** ("あ" E3 81 82 →
0x8281E3) — `GetUTF8Char`, `CharAt_MLS`, the glyph keys and the string handed to Java. The checks
for U+3000 (0x3000) therefore never match. `PointerOfIndex_MLS(p, n)` steps n characters
(NULL on 0xFE / 0xFF), `Length_MLS` counts them (stopping at 0xFE / 0xFF). None of them checks
for the terminator inside a character: a lead byte that claims more bytes than are left steps
past it. A 0xF8..0xFB lead makes `GetUTF8Char` copy five bytes into a four-byte int (undefined;
not modelled).

**Words** (`CalcWordEnd(p, language)`): language types 0, 6, 7 and 8 take one character per
word; 1..5 and every type above 8 (unsigned: negative types too) take
up to the next space, newline or terminator, a hyphen ending the word after it; type 2 (French)
keeps « before and », !, ?, :, ; after a space with the word.

## 2. Android: `MtxFont` — HIGH

**Java does the glyphs.** `Create(size)` asks `getFontHeight(size · scale)` (JNI
`CallStaticIntMethodV`, the float as a double) and sets ratio = pixel size / height and the cell
= ⌈max(px, ratio · px)⌉ (`frintp`); `SetSize(size)` sets the view size ratio · size · scale and
looks the height up in an 8-entry cache. A glyph is created by `drawFont(text, cell, view, 0)`
(`CallStaticObjectMethodV`; text = the packed char's bytes, `NewStringUTF`), which returns
[advance, height, height² ARGB pixels]; the advance and height are cut to the cell, a space at
least half the view size wide. `scale` (+0xe8) is the App's screen ratio: glyphs are physical
pixels, **widths are design units — the sum of ⌈advance / scale⌉** (`fcvtps`).

**The cache and the atlas.** 200 nodes in an LRU list (most recent first; the free list is
chained 199 → 0, so the first glyph takes cell 199), keyed by (char, size). A lookup that
misses **queues** the glyph (≤ 200, no duplicates) and returns NULL; `Sync` or
`CheckStringGlyphEnable` creates the queued glyphs — evicting the oldest — copies each bitmap's
alpha into its cell of one alpha texture (`GL_ALPHA`, nearest, clamp; cells in rows of
⌊power-of-two(15 · cell) / cell⌋) and leaves the font at the queued size. The creation loop
re-reads the queue count, so a glyph queued on the way is created too. **The atlas reaches GL
only in `Sync(true)`** (one `glTexImage2D` of the whole texture), which marks every cached glyph
uploaded.

**`DrawString(s, x, y, colour, draw)`** creates the string's missing glyphs at once, binds the
atlas and adds up the widths; with *draw* it emits two triangles per glyph (none for chars 7, 10
and 32) at (x, y) in the current matrices — a shadow first, offset (1, 1) at 0.2 × the colour's
RGB and 0.8 × its alpha, when +0xec is set — **but only if every glyph of the string is already
uploaded**. New text therefore appears one `Sync` later: the game draws it every frame and syncs
at the end of each.

**`DrawStringR(s, x, y, colour, draw, &w, &h, max_w, &lines, out)`** — word wrap: newlines, then
words (the language's rule) while the line fits *max_w* (design units; ≤ 0: no wrap); with max_w ≥ 0 and a
language type other than 8 the spaces that start a line are skipped; line i at y + scale ·
(int)size · i + 2 · max(0, i − 1); h = n · (int)size + 2 · max(0, n − 1). A word wider than
*max_w* **never ends** (the loop re-emits an empty line), and one right after skipped spaces
copies a negative length (a crash on the device). `GetStringSizeR` is the same without drawing.

`calcUpper2Pow(n)` starts at 2 (so 0 and 1 give 2) and never ends past 2^30.

## 3. Android: `MtxGraphics3D` string routines — HIGH

`DrawString(s, x, y, flags)` (font +0x4b0; nothing without one): binds the atlas, aligns — bit 1
centre on x (width / 2 toward zero), else bit 2 right; bit 4 centre on y (half the font's row
height (int)(view_i / ratio / scale), toward zero), else bit 5 bottom — then turns (x, y) into
viewport pixels exactly as `UnProject` does (the modelview and projection, h + h · x / w with
h = (int)(viewport / 2)), flips y ((int)vh − y), pushes the matrices, sets the projection to
`Ortho(0, (int)vw, (int)vh, 0, 0, 1024)` and the modelview to identity, draws at the truncated
pixel position in the text colour (+0x4ac) and pops. **Text is pixel-aligned whatever the 2D
matrices**, its glyphs physical pixels. `DrawStringR(s, x, y, flags, max_w)` aligns on the
wrapped block (`GetStringSizeR`) and draws with `MtxFont::DrawStringR`. `GetStringWidth` binds
and measures; `GetStringWidthR` / `GetStringHeightR` measure the block without binding;
`GetFontSize` / `GetFontViewSize` are (int)size / (int)view. `DrawNumberString(n, x, y, flags,
digits, zero)` formats "%" + "0" (zero) + digits (≥ 1) + "d".

## 4. Android: `GameClass` string routines — HIGH

| Routine | What it does |
|---|---|
| `setColor(c)` / `SetColor(gfx, c)` | +0x10 = c and the global graphics' text colour |
| `drawString(s, x, y)` | the colour into the graphics, `MtxGraphics3D::DrawString(s, x, y, 9)` — flags 9: no alignment |
| `DrawString([gfx,] s, x, y, flags)` | **ignores *gfx***: aligns with the global graphics (bit 1 centre by width >> 1, rounded down; bit 2 right; bit 4 centre by font size / 2 toward zero; bit 5 bottom), then `drawString` |
| `stringWidth`, `GetStringWidth` (via `App::stringWidth`) | `MtxGraphics3D::GetStringWidth` |
| `DrawStringMultiLine(gfx, s, x, y, flags, max_w)` | the font of *gfx*; `GetStringSizeR` twice (the count, then the lines); vertical alignment on the block (bit 4: h >> 1, rounded down); line i at y + ((int)size + 2) · i with flags (flags & 7) \| 8 |
| `DrawValueString(v, x, y, flags)` | "%d" (`_sprintf` into GameClass+0x7c030), `DrawString` |
| `DrawFrameString(s, x, y, flags, colour, frame)` | the font's shadow off; the 8 one-pixel neighbours in *frame*; the string in *colour*; the shadow on |
| `DrawPlayTime(gfx, t, x, y, force)` | hh:mm right-aligned at x from *t* **in seconds** (≤ 359 999): "%02d" minutes, the colon (system string 4) while the frame counter +0x17540 has bit 2 or 3 set or *force*, "%d" hours |
| `GetColor(r, g, b, a)`, `GetSystemColor(c)` | r << 24 \| g << 16 \| b << 8 \| a; c |
| `IsSmallFontUseLanguage()` | language type 1 or 2 |
| `CalcStrLineCount(font, s, max_w)`, `CreateStrParseMessage(font, s, max_w, out)` | the wrapped line count / lines |
| `MesCut(s, delim)` | *s* without its *delim* characters (one byte skipped per match) |
| `MenuClass::GetNumberString(n, digits, pad)` | the digits as system strings 0xE6 + d, most significant first, *digits* of them (higher digits cut off), leading zeros only with *pad* (bit 0), the last digit always, "-" before a negative number |

## 5. Android: the field's text (`FieldClass`) — HIGH

From `DrawMainProcess`: `DrawTimer`, `DrawMapName`, `DrawSentence`, `DrawMoneyWindow`, then
`DrawMessage` and `DrawMessageSelect`. Windows and icons are images (`GameClass::DrawWindow` /
`DrawIcon`; the choice menu `MenuWidget::Draw`) — recorded calls in the check. Screen units are
the 640 × 384 design space.

| Words | Meaning |
|---|---|
| +0x340 | message state: 0 off, 1 typing, 2 scrolling a page off, 3 waiting for a key |
| +0x34c | bit 3: the choice menu (`DrawMessageSelect`) |
| +0x350 | alignment: bits 1 / 2 centre / right per line (in 0x18C px from x 0x7A), bits 5 / 6 centre / bottom of the block in 0x44 px |
| +0x354, +0x358, +0x36c | page, lines shown on it, lines; lines per page = const[0x70] |
| +0x35c | characters typed on the current line (**+0x35C + 1 bytes** are shown) |
| +0x360 | the state's counter: the page scroll −0x50 · counter / const[0x6d]; the wait icon blinks on const[0x6b] |
| +0x368 | position: 1 the bottom (y 0x124), else the top (y 0) |
| +0x370, +0x378 | the lines, the speaker |
| +0x5b0 | no name window; the money window |
| +0x5b1, +0x5b4 | the map name on; its id (`GetMapName`: ≥ 1 and below the table's count, else "") |
| +0, +4, +8, +0xc34 | the timer: flags (bit 1 on, bit 0 white with a blinking label, bit 3 animated), time in 1/15 s, the animation counter, the blink counter |
| +0x5c0 + 0x48·i, +0xa40 + 8·i | the 16 sentences and their lines; +0xdc10 the map |

* **A new message** (`SetMessage(a, b, pos, auto, style, align, flags, paged, cont)`; the text
  is `GetMessageData(a, b)`, the speaker `GetMessageNameData(a, b)`): `InitMessageInfo` clears
  +0x340..+0x36f (+0x34c = 6); the text is wrapped in the **App's font** at size 20 at 0x18C
  design units — language types 0 and 5 only at newlines (`max_w` −1) —
  by `CalcStrLineCount` + `CreateStrParseMessage`. *cont* keeps the current page above the new
  lines: they are shifted down a page **in place, front to back** (`lines[i + per] = lines[i]`
  for i upward), so a continued message longer than a page shows its first lines again where
  its later ones belong; the kept page is the old page's lines (or "" past the old count);
  state 2 with +0x358 = per. Without *cont*: state 1 (typing), or 3 with min(per, lines) shown
  when the cleared style (0) equals const[0x6e] — retail 0, so **every retail message is
  paged**. Then +0x344 = the state, +0x348 = const[0x6e] (*paged*) or *style*, +0x350 *align*,
  +0x364 *auto*, +0x368 *pos*, +0x34c *flags*, +0x36c the lines; size 16. The state machine that
  types and pages afterwards is `MoveMessage` (`events.md` "The message box",
  `ffd/field/message.py`).
* **Message** (`DrawMessage`): the name window (unless +0x5b0) max(width + 0x30, 0xA0) × 0x24,
  0x24 above the text window (0x5C at the top), the name centred at size 20; the text window
  0x1E0 × 0x5C at (0x50, y), a scissor (0x52, y + 8, 0x1DC, 0x4D), size 20, the page's lines
  0x18 apart from y + 0xC (scrolled in state 2), the typed line's first bytes in state 1; size 16
  after; the wait icon 0x95 at (0x220, y + 0x56, two lower while blinking) in state 3.
* **Map name**: a 640 × 36 window at (0, 8), the name (newlines cut) centred at (0x140, 0x1A),
  size 20.
* **Money**: "%d %s" (the money, system string 0xCB) in a window 9 · 12 + 0x3C wide by the
  message window (0x10C − 12 at the bottom, 0x5C at the top), right-aligned at 9 · 12 + 0x4C
  (`SpriteClass::GetFontH` is 12).
* **Timer**: a 0x52 × 0x12 box at (0x22E, 0x16E) in black at alpha 0x80; animated (bit 3):
  frames 0..4 open from the centre (width 0x52 · a / 5 at y 0xB7), 5..9 flash (text grey
  0x33 · k, box grey sin(k · 128 / 5) · 255 / 256), 10..14 slide to the corner; from frame 5
  "mm" + system string 5 + "ss" — mm = t / 900, ss = (t / 15) % 60, both `GetNumberString(·, 2,
  pad)`.
* **Sentences** (`DrawSentence`, 16 boxes, +0x5c0 + 0x48·i): state (0 off, 1 in, 2 shown, 3
  out), counter, lines, in / out frames, mode (0 fade the box from colour B to A, 1 scroll it up
  through the box, 2 fade line by line), alignment (0 centre, 1 left, 2 right), spacing, the box
  (x, y, w, h: a scissor), colours A / B; lines 0x14 + spacing apart; a line above the box is
  skipped, the first below it ends the box. On one map (0x57D, scene 0xE) language types 1 and 2
  shrink the font to 14.

## 6. Mobile: `class_20`'s string routines — HIGH

The game draws in one DoJa font (`field_1026`: of the four `Font.getFont` types the tallest with
a height ≤ 12). `method_987(g, s, x, y, flags)`: x by the bounding-box width (bit 1 centre,
w >> 1; else bit 2 right), y + ascent, then bit 4 up by height >> 1 (else bit 5 up by the height);
`drawString`. `method_988`: the lines of `method_1045` (split at newlines, then wrapped by
`Font.getLineBreak` at `field_896` — 240; 217 while the system dialog `method_1132` draws), the block n · 12 + 2 · (n − 1)
aligned on y, line i at y + 14 · i with flags (flags & 7) \| 8. An empty string has no lines;
a single line keeps a trailing newline. `method_1046` is Android's `MesCut`; `class_5.method_150`
is Android's `GetNumberString` (the sign "‐", U+2010); `method_1145` (`method_1146` / `1147`)
is the game's own `printf` — `%[-][0][width]` with `d` / `u` / `s` (and `D`, `W`, `w`, `U`,
`S`), **the zero padding before the sign** ("%05d" of −5 is "000-5"), any other letter copied.
`method_989(g, x, y, w, h)` draws the window: eight horizontal bands from (56, 56, 160) to
(16, 16, 88), three border lines (180, 248, 120 grey), the four 4 × 4 corners of `icon_all`
(palette slot 0) at (0..4, 40..44); nothing unless w and h are positive.

The queue (`mobile_graphics.md` §9.1) replays kind 7 as `setColor` + `method_987`, kind 12 as
`setColor` + `method_988`, kind 9 as `method_989`.

**The stand-in font** (`tools/jvm_oracle/src/com/nttdocomo/ui/Font.java`,
`ffd.mobile.text_layout.StandInFont`): height 12, ascent 10, 6 px for ASCII and half-width
katakana, 12 px otherwise; `getLineBreak` breaks before the first character that does not fit
and always moves on by at least one. A real handset's font gives other widths; the code around
it is what the check pins.

## 7. Mobile: the field's text (`method_197`) — HIGH

**A new message** (`method_310`, Android's `SetMessage`, the same steps and the same in-place
shift): the text (`method_303`: the event's string `field_286[b]` or a system string) is cut
at its newlines only — `method_1048` counts them + 1, **but a text that ends with a newline
counts as one line** (the loop runs out before it returns), and `method_1051` then keeps only
its first line; const[109] / [111] play Android's 0x6e / 0x70. (Around the message the Mobile
constant table is Android's moved down a byte: 99..102 ↔ 0x64..0x67, 106 ↔ 0x6b, 108 ↔ 0x6d,
109 ↔ 0x6e, 111 ↔ 0x70.)

All queued (priorities 6 and 8) in 240 × 320 pixels. The play-time box (`field_277` bit 1; 62 ×
14 at (178, 306), the same animation as Android's timer at half size: 0..4 open, 5..9 flash —
`method_1012` sine — 10..14 slide), the map name (`field_291`: a 224 × 28 window at (8, 4), the
name centred at (120, 12)), the message (`field_283`: the window 240 × 56 at y 0 or 264, the
speaker's window 16 + width × 28 above it, a clip (4, y + 4, 232, 48), lines 14 apart from y + 8,
alignment in 224 px from x 8 and in 40 px of the block, the typed line's first `[7]`
**characters**, the wait icon (227, y + 49 − (0 or 2)) of slot 0), the choice box (bit 3 of
`[3]`: yes / no = system strings 1 / 2 or the event's strings; right-aligned, as wide as the
widest + 16; the hand at the cursor), the five text boxes (`field_294`: Android's sentences with
12 + spacing line steps) and the money box (system string 116 and "%d", 124 × 28).

## 8. Android and Mobile side by side

| | Android | Mobile |
|---|---|---|
| font | Java bitmaps per glyph, a 200-glyph atlas, uploaded one frame late | DoJa `drawString` |
| widths | design units, ⌈advance / screen ratio⌉ per glyph | the font's bounding box |
| wrapping | words (the language's rule), max width per call | `getLineBreak` at 240 (217 in one dialog) |
| message lines from the text | wrapped at 0x18C units (newlines only for language types 0, 5) | newlines only (a trailing one makes it one line) |
| message lines | 0x18 apart, size 20, 0x18C px for alignment | 14 apart, 224 px |
| partial line | typed + 1 **bytes** | typed **characters** |
| number strings | `GetNumberString` (system strings 0xE6 + d, "-") | `method_150` (230 + d, "‐") |
| timer | 1/15 s; mm = t / 900, no wrap | the same |
| printf | libc | the game's own (padding before the sign) |

## 9. Undefined and edge behaviour

* A word wider than the wrap width hangs `DrawStringR` (and everything wrapping through it); a
  word right after skipped leading spaces crashes it (a negative `memcpy`).
* `DrawMessageText` copies +0x35C + 1 bytes into a zeroed 0x80-byte buffer and adds no
  terminator: 0x7F typed bytes (0x80 copied) leave it unterminated, so the string runs on into
  the stack (in the oracle run a garbage character, whose glyph then had to be uploaded before
  the line drew); past that `__memcpy_chk` aborts; a typed count cutting a UTF-8 character leaves a lead byte whose tail is
  the buffer's zeros.
* Newline followed by 0xFE / 0xFF dereferences NULL in `DrawStringR`; 0xF8..0xFB leads are
  undefined in `GetUTF8Char`.
* `calcUpper2Pow` past 2^30 loops forever.
* Mobile: a yes / no box with more than two entries throws (`getBBoxWidth(null)`); a scroll
  divisor const[108] of 0 throws.
* The decompile of the jar types two locals as `byte` (the power of ten in `method_150`, the
  choice width); the bytecode keeps ints — the JVM run settles it.

## 10. Not covered here

The message tags (`<name>` substitutions: `StrParseMessage*`, Mobile `ffd/mobile/text.py`) — the
synthetic strings have none; the sentence setup `ScriptSentence` (it parses its script bytes);
the state machines that move the pieces (`MoveSentence`, `MoveTimer`, `MoveMapName`; `MoveMessage`
is `ffd/field/message.py`); menu text (0.34.0), battle text (0.35.0), the mini-map (0.36.0);
Mobile queue kind 11 (icons of the layout table).

## 11. Verification

* ARM: `tools/text_oracle.py diff --n 300` — 300 random cases per family and 18 edge cases
  (`utf8` 1, `font` 4, `game` 3, `field` 10), 0 mismatches; fixture
  `tests/fixtures/text_vectors.json` (678 vectors — 660 random, 18 edge cases —,
  `ffd.text.vectors`). Mutation against the fixture: `ffd.text.font` 520 mutants, 434 killed;
  `ffd.text.layout` 253 / 232; `ffd.text.field_text` 587 / 558 (each run on an earlier cut of
  the fixture, its survivors re-run on the edge cases added since). Every survivor is equivalent
  or out of reach — constructor defaults; numeric paths no font the game creates reaches
  (saturating conversions, NaN, sizes past 2^30, an atlas side already a power of two, a zero
  font height, divisors 0 and 1); reads past the terminator and the undefined 0xF8..0xFB leads;
  the unused arguments of the measuring calls; loop guards the terminator test already ends;
  both ways of hanging; `printf` forms the game never formats; draw-flag bit 0 (unused);
  language types ≥ 9; `InitMessageInfo` clears that `SetMessage` overwrites; the divide-by-5
  reciprocals over 0..4 — but one: the exact 0x18C wrap boundary (a line 0x18D units wide) is
  not generated.
* JVM: `tools/mobile_screen_oracle.py` parts `text`, `fieldtext` and `queue` among all 18 parts
  — 5 251 checks, 0 mismatches (`--export --n 400`: 4 085; the map parts at `--n 100`: 1 166);
  fixture families `text` / `fieldtext` in `tests/fixtures/mobile_screen_vectors.json`. Mutation
  against the fixture: `ffd.mobile.text_layout` 296 mutants, 282 killed (the 14 survivors
  equivalent); `ffd.mobile.field_text` 582 / 544 (38 survivors: 15 constructor defaults and
  table bounds the oracle never varies, 21 equivalent, 2 on paths the screen never reaches).
