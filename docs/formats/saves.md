# Format: Saves

[Documentation home](../README.md) · [Section index](README.md)

*Audit snapshot 2026-12-09 (scripted save scenes, clear save); earlier 2026-12-02; member job fields 2026-09-21; original record fully decoded, ARM-verified 2026-09-30. FFSmith's private FSAV table refreshed through v10.*

## Original game save (`save.bin`): HIGH (ARM, 2026-09-30)

Writer `GameClass::SetGameData` (fx:148733) with `SetMemberData` (fx:148537) and `FieldClass::SaveData` (fx:98117); reader `GameClass::GetGameData` (fx:148985) with `ReadMemberData` (fx:148221) and `FieldClass::LoadData` (fx:98321). Reference model: `ffd/formats/android_save.py`. Every write of both directions was checked against the original under emulation (`tools/save_oracle.py` families `set` / `get`, 800 random cases with whole-object comparison, 12 planted mutants all caught). Vectors: `tests/fixtures/save_record_vectors.json` (`fforacle.save.record/1`, synthetic).

**Retail check (2026-09-30):** a `save.bin` from an older (Chinese-language) build has 2 valid slots: slot 0 and the suspend slot 15, whose record part is identical to slot 0. Both **load and re-save byte-identically**, through the model and through the original under emulation (`python tools/save_oracle.py retail PATH --arm`; the whole suspend record too, see below; `tests/test_saves.py` `TestRetailFile` runs when the file is at `../Android/save.bin` or `$FFD_SAVE_BIN`). No byte outside the fields below is nonzero. The member records are consistent with `ReadStartData` (e.g. Aigis carries two equipped abilities, all job-level caps are 3). The sample has empty bags, an all-zero event-VM block and zero save-time bytes. It confirms the header fields, party tables and member records, but does **not** exercise the bags or the VM block. The file itself is the user's and is never committed.

### File container

`save.bin` is created at a fixed **260 000 bytes** (`makeSaveFile`). Bytes 0x00..0x3f are the **system save** (`InitSystemSaveBuffer` caches them at GC+0x17570; `GameClass::Save(i, v)` sets byte *i*, writing through to the file directly when i ≥ 0x40): magic **`FJ00`** (checked at boot; rewritten if wrong), byte 5 = 3 (then the boot reads every slot's summary with `LoadSaveSlotInfo`), byte 0xd = the last slot saved / loaded, bytes 0x19 + *k* = purchase *k* owned (`PurchaseScene`). Then **slot n at 0x80 + n·0x3b5c** for n = 0..14. Slot 15 (offset 0x37ae4) is the suspend record: 0x5a9d bytes, made of this record followed by `FieldClass::SaveResumeData` (see *Suspend record* below). The companion file `ffl.bin` is the device UUID (`CreateUUIDFile`: 36 characters + NUL). Before writing, `SaveGameData` clears bit 0 of GameClass+0x1a170 and sets bit *story bank* in GameClass+0x1a178. The record buffer starts zeroed (`bytearray::new_byte`); bytes the writer never touches stay 0.

### Record (0x3b5c bytes; multi-byte values big-endian)

"s8" / "s16" = the reader sign-extends. "u8" = it zero-extends. GC = GameClass offset, FC = FieldClass = GC+0x350d0.

| Offset | Size | Field (GC offset) |
|---|---|---|
| 0x0000 | 1 | version = **3** (the reader refuses anything else) |
| 0x0001 | 2 | s16 GC+0x1a170 |
| 0x0003 | 4 | play time GC+0x1a130 **/ 1000**, truncated; the reader multiplies by 1000 (sign-extended). GC+0x1a130 counts **milliseconds** (`GameClass::run` adds the wall-clock delta of each frame below 1 s, capped at 999 h 59 min; corrected 2026-09-30, DEC — it was read as 15 ticks per second), so the record holds seconds and a load loses under 1 s |
| 0x0007 / 0x000b / 0x000f | 4 each | **gil of item bags 0 / 1 / 2** (GC+0x21488 + 4·bag; `GetMoney` / `SetMoney` / `AddMoney` use the bag in use) |
| 0x0013 | 1 | story bank GC+0x19fe0 (low byte). **Read into FC+0xe464** (the scenario register), not into GC+0x19fe0: see LoadData below |
| 0x0014 | 1 | s8 GC+0x19fe4 |
| 0x0015 / 0x0017 | 2 each | s16 GC+0x1a178, s16 GC+0x1a174 (flag bank 5: only its low 16 flags survive a save) |
| 0x0019..0x001d | 5 × 1 | s8 GC+0x1a14c, +0x1a150, +0x1a154, +0x1a158, +0x1a15c (the mini-map option: `FieldClass::IsMiniMapVisible`). `InitGameData` sets them to 0, 2, 2, 0, 1 |
| 0x001e / 0x001f / 0x0020 | 1 each | s8 GC+0x42d28, s8 GC+0x35bb8, s8 **item bag in use** GC+0x21730 (`SetUseItemBagNo`, called by event op 0x71 bit 1 independently of the party side, bit 0; the new game starts on boot bag GC+0x1a0e0 and side GC+0x1a0dc; `MargeItem` merges the bags into bag 0). The reader also points GC+0x25338 / +0x25340 at bag *n*'s two tables, as `SetUseItemBagNo` does |
| 0x0021 + 0x780·b | 640 | bag *b* (0..2) **quantity per item id**, u8 (GC+0x21734 + b·0xa00, an int each; `shops.md` "Bag") |
| 0x02a1 + 0x780·b | 640 × 2 | bag *b* **item id per bag slot** (the list order; 0 = empty), s16 (GC+0x23534 + b·0xa00; −1 survives) |
| 0x16a1 | 1 | s8 party side GC+0x21424 |
| 0x16a2 + 8·s | 8 | s8 party *s* (0..2) member ids (GC+0x21428 + s·0x20; −1 = empty) |
| 0x16c0 | 3 | party entry bits GC+0x2172c..e (raw bytes) |
| 0x16c3 | 5 | u8 Recollect's five memory counters GC+0x4deb4 + 4k (kept in 10..255 by `SetMemory`; event op 0x7b) |
| 0x16c8 + 0x20·b | 32 | bag *b*'s **magic-learned table** (256 bits; GC+0x21494 + b·0x20, `GetGlobalMagicLearnTable` / `IsMagicLearn` use the bag in use) |
| 0x1728 + 0x10·b | 16 | bag *b*'s **ability-learned table** (128 bits; GC+0x214f4 + b·0x10, `IsAbilityLearn`) |
| 0x1758 | 3 | learned-jobs mask GC+0x21524..6 (raw) |
| 0x1761 + 0xd1·i | 0xd1 | member *i* (0..23), table below |
| 0x2af9 | 2 | GC+0x35684 = FC+0x5b4, the **map-name id** (event op 0x02; the id the load prints as "MapName"). **The reader takes it from 0x2afb**, which nothing writes, so it always loads 0 |
| 0x2bfa | 2 | s16 map id GC+0x42ce0 (= FC+0xdc10) |
| 0x2c0a / 0x2c12 / 0x2c1a / 0x2c22 | 1 each | u8 GC+0x35d40 / +0x35d44 / +0x35d48 / +0x35d50 |
| 0x2c2a | 0xbc9 | the event VM block (below) |
| 0x3ad4 | 2 | s16 GC+0x25348: first argument of `GameClass::DegeonReset(a, b, c, d)` (−1 = none; `InitGameData` / `InitFieldGameData` reset it) |
| 0x3ad6 / 0x3ad7 / 0x3ad8 / 0x3ad9 | 1 each | u8 `DegeonReset` d / b / c (GC+0x25354 / +0x2534c / +0x25350), u8 GC+0x35ba0 |
| 0x3ada | 1 | = 1: the config bytes follow (only then does the reader apply them) |
| 0x3adb..0x3adf | 5 | u8 BGM volume GC+0x1a138, SE volume +0x1a13c, +0x1a140, fixed-screen +0x1a148, +0x1a144. The reader calls `SetBGMVolume`, `SetSEVolume` and `SetFixScreen(≠0)` |
| 0x3ae0..0x3ae5 | 6 | save time, `gmtime(time())`: tm_year (from 1900; low byte), tm_mon (0-based), tm_mday, tm_hour, tm_min, tm_sec. The reader ignores it |
| 0x3b5b | 1 | **checksum** = sum of bytes 0x0000..0x3b5a, mod 256. The reader refuses a mismatch and then changes nothing |

Gaps (0x2afb..0x2bf9, 0x2bfc..0x2c09, between the 0x2c0a.. bytes, 0x37f3..0x3ad3, 0x3ae6..0x3b5a) are never written.

**Member record** (base *o* = 0x1761 + 0xd1·i; M = MEMBER_STATUS at GC+0x1a180 + i·0x4c4):

| +o | Field |
|---|---|
| 0x1761 / 0x1762 | name length (`strlen`), then the name without NUL (M+0, max 0x2f). The reader `strcpy`s it back, stopping at an embedded NUL |
| 0x1791 | job M+0x34 |
| 0x1792 | u8 M+0x134 (party value) |
| 0x1793 | BE32 EXP M+0x38 |
| 0x1797 / 0x1799 | s16 current HP / MP (M+0x118 / +0x11c). After `SetJobStatus` the reader caps them at max HP / MP (M+0x1f0 / +0x1f4) |
| 0x179b / 0x179d | BE16 permanent HP / MP bonus M+0x3c / +0x3e. **The reader reads these two at the fixed offsets 0x179b / 0x179d**, without the member base, so on load **every member gets member 0's bonuses** (ARM-confirmed; the mutant "with member offset" is caught) |
| 0x179f | status: low byte of M+0x120 with bit 13 OR-ed into bit 1. The reader turns bit 1 into bit 13 (0x2000). So bits 8–31 other than 13 are lost, and a **Venom (bit 1) loads as bit 13** |
| 0x17a0..0x17a9 | 5 × BE16 equipment M+0x4e..+0x56 |
| 0x17aa | u8 M+0x58 |
| 0x17ab..0x17b0 | 6 equipped-ability cells M+0x304 (s16; saved as a byte, negative continuation cells as 0). The reader re-inserts each id *a* ≠ 0 at cell k when k + size(a) ≤ the cell count M+0x302 (size = byte +0x10 of ability record *a*, table *(GC+0x34410)). Any ability it overlaps is cleared whole (a cell −n points back n cells to its head), then the cells become *a*, −1, −2, …. The count is re-read at every step: clearing "cell −1" hits the count itself |
| 0x17b1 | 32 bytes: the member's **magic-learned** bits M+0x5c (256; `LearnMagic`, event op 0x0e) |
| 0x17d1 | 16 bytes: the member's **ability-learned** bits M+0x9c (128; `LearnAbility`, event op 0x0d) |
| 0x17e1 | *only if the member index byte M+0x30 (signed) < 8*: u8 JP M+0xc0 |
| 0x17e2 | … 40 raw bytes M+0xc4..+0xeb (20 job levels, 20 level caps) |
| 0x180a | … 20 × BE16 job AP M+0xec..+0x113 |

The reader calls `SetJobStatus(M, true)` before the equipment, then `InitMemberAbilitySlot(M, false)` and `SetJobStatus(M, false)` (derived stats) after the raw blocks.

**Event VM block** (`FieldClass::SaveData` / `LoadData` at 0x2c2a; big-endian words). The save banks are `s_SaveFlagTypes` = flag banks 1, 2, 3, 4 and `s_SaveVariableTypes` = variable banks 1, 3, 4. Paged banks are written for pages 0..5 in order, and the second bank of each list unpaged:

| Order | Words |
|---|---|
| flags bank 1, pages 0..5 | 6 × 16 |
| flags bank 2 | 3 |
| flags bank 3, pages 0..5 | 6 × 16 |
| flags bank 4, pages 0..5 | 6 × 1 |
| vars bank 1, pages 0..5 | 6 × 80 |
| vars bank 3 | 24 |
| vars bank 4, pages 0..5 | 6 × 8 |
| FC byte 0 (the script timer's flags, op 0x06) | 1 byte: 0 unless its bit 3 is set, else (b & 0xf7) \| 1 (running). So only a timer whose bit 3 is still set survives a save (`events.md` op 0x06) |
| FC+4 (the script timer, op 0x06) | 1 word |

That is 201 + 552 words + 5 bytes = 0xbc9. Banks 0 and 2 of the variables and flag bank 0 are **not saved** (scratch). Flag bank 5 goes in the header (0x17). Saving *and* loading leave the page register FC+0xe474 at the **default page** FC+0xe470, whatever it was.

Before the banks, `LoadData` handles the story bank. If FC+0xe464 (just loaded from byte 0x13) ≠ GC+0x19fe8, it becomes the story bank GC+0x19fe0 and `LoadStoryGameData` runs. Then GC+0x19fe4 = max(GC+0x19fe4, GC+0x19fe0, GC+0x19fe8) (signed).

### Editing (`ffd/formats/save_edit.py`, `tools/save_edit.py`, Workbench "Save Editor")

`save_edit.decode_record` / `encode_record` give a structured, JSON-able view of a slot record, and `decode_resume` / `encode_resume` do the same for slot 15's resume block. `SaveFile` handles the whole file: header, slot states and summaries, copy, mark empty.

**How encoding works:**
- It starts from the original record and writes only the named fields, so undescribed bytes survive.
- It recomputes the record checksum, and the suspend checksum for slot 15.
- It validates every value (range, list length, name ≤ 47 UTF-8 bytes).

**Checks** (`tools/save_edit.py selftest [--arm]`):
- `encode(decode(r), r) == r` for any bytes.
- `encode(decode(r), zeros) == r` for writer output, so every byte the game writes is covered.
- Random field edits, loaded through `GetGameData` under emulation, land in the GameClass field the game uses (80 cases, 0 failures).
- The retail file re-encodes byte-identically.

**CLI:**
- `info` and `dump --slot N` read the file.
- `apply --slot N patch.json` and `set --slot N path=value …` edit it.
- `copy-slot --src --dst` copies a record; slot 15 is refused as a target, because it has no resume block to copy.
- `clear-slot --slot N` sets the version byte to 0.
- Output goes to `-o`. `--in-place` keeps a `.bak` first.

In **Project → Save Editor**, **Save details** shows named sections with a search field
and selectors for party, character and bag. Double-click an **Editable** row or select
it and press Enter. **Fields** and **JSON** offer advanced editing and import/export.
Android saves also support copying or emptying slots. **Save as** lets you continue in
a copy. **Revert unsaved edits** restores the last opened or saved version in the editor.
**Save with backup** keeps the previous bytes in `.bak`, `.bak.2`, and so on. If a game
or another editor changes the file while it is open, save to a different file or reopen it.

For ordinary FFSeraph saves, choose **Party → Move member** to move an
existing character to another party. The destination can hold five members,
and the active party must keep a leader. In **Jobs**, double-click an
unlocked job and enter how many cap levels to buy. The editor uses the
loaded game data to check eligibility and spends one of the character's
JP per level, up to cap 20. Job level, AP, equipment and learned abilities
retain their saved values. These operations apply to ordinary game files.

### Slot summaries (the load / save menu): HIGH (ARM, 2026-09-30)

At boot (system-header byte 5 = 3) and after each save, `GameClass::LoadSaveSlotInfo(slot, record)` (fx:149356) summarises a slot. Model: `android_save.load_save_slot_info`. It is verified by `tools/save_oracle.py` family `slotinfo` (300 cases, 7 mutants caught). Vectors: `tests/fixtures/save_slotinfo_vectors.json` (`fforacle.save.slotinfo/1`).

**Return value and checks:**
- It returns 1 for a summary, and also for an **empty slot** (version byte 0; `valid` stays 0).
- It returns 0 for any other version byte, or when there is no buffer.
- **It never checks the checksum.**
- It first zeroes summary words +0, +0x14, +0x1c and +0x24 only.

Summary at GC+0x4e104 + slot·0x28:

| +off | Content |
|---|---|
| 0x00 | valid |
| 0x04 | play time / 1000 (record 0x03) |
| 0x08 | gil of the saved item bag: record word 7 + 4·(record 0x20) |
| 0x10 | s16 record 0x2af9. This reader uses the offset the writer uses; `GetGameData` does not |
| 0x14 | chapter: the highest story bank *i* ≤ min(max(record 0x13, record 0x14), bank count GC+0x19fdc − 1) whose flag word *(GC+0x1a108)[i] has bit 4 set. If none has it, the capped value |
| 0x18 | u8 record 0x14 |
| 0x1c / 0x20 / 0x24 | s16 record 0x01 / 0x15 / 0x17 |

**Party of the saved side** (record 0x16a1):
- Its 8 ids go to GC+0x4e384 + slot·0x20.
- 8 MEMBER_STATUS copies go to GC+0x4e584 + slot·0x2620 + j·0x4c4. Byte +0x30 of each copy = the id byte.
- For each id ≠ −1:
  1. The copy takes the live member's +0x40..+0x4d and +0xbc.
  2. `ReadMemberData` fills it from the record's member *id*.

Both the bag index and the side byte are signed. A negative one reads before the record.

### Clear save (`StartSaveScene(5)`): MEDIUM-HIGH (decompile, 2026-12-09)

Op 0x55 MovePlayer stores the next map (FC+0xdc10) and places the player
(`SetCharaPosition`: z = 0, no clamp). It then waits with kind 0x14 and mode 0x30006, which
the menu pause turns into `StartSaveScene(5)`. `SaveSceneExec` then runs:

| state | shows | Yes | No / Back |
|---|---|---|---|
| 0x32 | system message 0x1a3 ("Cleared … save?"), `<usm0>` = system message 0x219 + story bank | the slot list (state 1) | state 0x34 |
| 1 | the slot list | a save shows "Save complete." and ends the scene: the field resumes at mode 0x31000 | state 0x34 |
| 0x34 | system message 0x1a4 ("Return to the title screen without saving?") | wipe to TitleScene (GameClass+0x17630 = 1) | state 0x32 |

Each Yes / No plays SE 1. The record saved here already holds MovePlayer's location. In retail
scripts the op after 0x55 is 0x54 (EndField), which ends the field in TitleScene
([events.md](events.md) "Pause modes"). FFSeraph 0.1.309 implements this flow; no ARM vector yet.

### Scripted save scenes (op `0x51`, `StartSaveScene(0)`): HIGH (retail census + FFSeraph replay, 2026-12-09)

Retail 1.2.0 opens the numbered save page from event scripts at 11 sites
(story bank / layer / map, event):

| Sites | Script shape | Resume on load |
| --- | --- | --- |
| 2/2/1201, 3/4/1401, 4/3/1201, 6/2/1301, 7/4/805, 8/3/1501, 10/3/1050 (event 0) | the chapter-end event: yes/no, full heal, set flag 2:1, `0x51`, then clear 2:1 and change chapter | its first branch tests flag 2:1 and jumps past the prompt (block 16; block 17 in bank 4) |
| 11/5/2760, 12/4/9999 (event 1) | set flag 2:1, `0x51`, then the chapter change | a branch on flag 2:1 skips the prompt |
| 14/1/1401 (event 1) | `0x51`, then op `0x54` (back to the title) | no flag skip |
| 14/2/1490 (event 1) | `0x51` right after a flag 1:0 test | no flag skip |

The seven chapter-end sites are one script apart from message ids, chapter
variables and the party bag. HIGH: FFSeraph 0.1.311's `native_save_contracts`
drives each with retail data from map entry through save, cold load and the
next story bank, on Linux and Windows. MEDIUM (script reading only): the
2760 / 9999 resumes; the bank-14 sites are unexplained. Census: the
FFArchitect event decoder over every effective map event.

### Suspend record (slot 15, 0x5a9d bytes): HIGH (ARM, 2026-09-30)

`GameClass::SaveSuspendData` (fx:149251) / `LoadSuspendData` (fx:147101), with `FieldClass::SaveResumeData` (fx:98539) / `LoadResumeData` (fx:98673). Model: `android_save.set_suspend_data` / `get_suspend_data`. Verification: `tools/save_oracle.py` families `resume` and `suspend`. They run the whole suspend path natively, file I/O included, over 500 cases. Vectors are in `tests/fixtures/save_suspend_vectors.json` (`fforacle.save.suspend/1`). The retail suspend record re-saves **byte-identically in all 0x5a9d bytes**.

**Saving:**

1. The game marks GameClass as saved, exactly as `SaveGameData` does.
2. It writes the game record (0x0000..0x3b5b, with its own checksum).
3. It writes the resume block at 0x3b5c.
4. Byte **0x5a9c** gets a second checksum: the sum of bytes **1..0x5a9b** (byte 0 excluded), mod 256. `LoadSuspendData` never checks it.

**Loading:** `LoadSuspendData` runs `GetGameData`. Only when that accepts the record does it run `LoadResumeData`. Bytes 0x535d..0x5a9b are never written.

**When the game writes it** (ARM, `events.md` "One field frame", family `frame`): automatically, from `FieldClass::MoveMainProcess`, on the **first field frame after every map load** (`LoadMap` clears byte FC+0xfc23, so also after a battle return) on which the player can move (no synchronous event, no pending mode change, no player action, player state ≠ 4) and menus are enabled (GameClass+0x3447c bit 0) — unless the story bank is 0xe or the build is in E3 mode; the byte is then set, so once per load. The only other writer is the menu's Suspend command (`MenuClass::SuspendFunc`).

**Resume block** (0x1801 bytes):

| Offset (from 0x3b5c) | Size | Content |
|---|---|---|
| 0x0000 + 64·c | 64 | field chara *c* (0..63), i.e. FC+0xc68 + c·200. Its first 50 words are coded by `s_ResumeSaveInfos` (below) |
| 0x1000 + 32·c | 32 | chara *c*'s command list: the low bytes of the 32 ints at FC+0x7a68 + *n*·0x80, where *n* = chara word 20 (+0x50, `GetCharaCommands`). On load *n* is read from the chara just loaded |
| 0x1800 | 1 | u8 FC+0x9d78 |

`s_ResumeSaveInfos` gives one (size, flag) pair per chara word; words are saved in order:

- **BE16 words** (restored sign-extended): 0, 5, 8, 21, 22, 28, 35, 36.
- **BE32 words:** 18, 38.
- **Everything else is one byte.** It is zero-extended on load, except words **13, 14 and 37**, which are sign-extended.

The table's flag for words and longs is 0 everywhere, meaning "restore". Known words:

| Word | Offset | Meaning |
|---|---|---|
| 2 | +8 | layer |
| 3 | +0xc | x |
| 4 | +0x10 | y |
| 20 | +0x50 | command-list index |
| 24 | +0x60 | chara +0x60, which script reference party(1, 4) reads |

All 50 words of the 200-byte chara are saved, most as a single byte, so larger values are truncated. Positions survive as whole tiles only. Of each command int only the low byte survives.

## FFSeraph native save (`*.ffsave`, `FFSV` format 1) — HIGH (engine-defined)

FFSeraph 0.1.205 writes its own saves alongside the replay checkpoints (`*.ffs`). The
format, its state-ownership inventory and the load path (the original init_load, ModeInit
0x10001) are specified in FFSeraph `docs/NATIVE_SAVES.md`. It is **not** a `save.bin`
record and never claims to be one: it keeps what the retail record loses (every member's
own permanent bonuses, the whole status word, all 32 bits of flag bank 5, the event page,
the RNG state).

Reader / writer: `ffd/formats/ffseraph_save.py` (`decode`, `encode(d, base)`,
`NativeSaveFile` for the Workbench, `dump_lines`, `persistent_fingerprint`). CLI:
`tools/ffsave_edit.py`. Checks: `tests/test_ffseraph_save.py` (synthetic files; with
`FFSERAPH_SAVE_DIR` it also round-trips engine-written files and compares `dump_lines`
with FFSeraph `tools/ffsave_dump` output — 6 files, 0 differences on 2026-11-09).

The reader recognizes the optional display map-name ID (`MPNM`) and current field
recovery transition (`MOVE`). A recovery save carries a source position and a pending
map entry. **Map position** shows both. **Story progression** and the position fields are
locked for recovery saves because that transition depends on its original context.
Suspended sessions (`SUSP`) from FFSeraph 0.1.263, including those with field dash
input, open read-only and can be copied byte for byte. **Save details** shows the
stored anchor. FFSeraph reconstructs the session endpoint from that anchor.

**Save details** uses names from the Android game data for jobs, abilities, spells,
items, equipment and maps. It offers edits for party formation, character names and
vitals, battle row, job unlocks and JP, items and gil, saved map position, indexed
event flags and variables, reward rates and game settings. Equipped items, selected
job, assigned abilities and spell knowledge are displayed for inspection. Those
changes require the engine's character recalculation.

In **Party**, select the active party and use **Restore party HP / MP** to refill
vitals and clear KO for members who are revived. The action preserves other statuses
and only changes the draft until you save it. For FFSeraph's game data mismatch,
open the save and use **Check game data folder…**. Select the extracted data folder
that the launcher passes to the game, rather than the OBB archive. This checks the
save's game data fingerprint. A suspended session also needs a compatible runtime
and text layout. The check leaves the save's fingerprints intact.

```text
python tools/ffsave_edit.py check-data slot.ffsave PATH_TO_EXTRACTED_DATA
python tools/ffsave_edit.py restore-party slot.ffsave -o restored.ffsave
```

**Editing rules.** `encode(d, base)` compares every change with the file it came from.
Allowed: gil wallets; the quantity (1..99) of an item already held; a member's current HP
/ MP (0..its max) and name (image and name table together); party groups (ids −1..23, no
repeats); flag and variable words; map and position (the engine re-checks the map against
the data on load). Refused: level / EXP / job / equipment / abilities and every other
image byte (the engine derives stats from them), the RNG, behaviour profiles, Config,
learned tables, bag order, fingerprints, timestamps and play time.

## FFSmith `save.dat` (`FSAV`) — HIGH (engine-defined, fully specified)

Writer/reader: `Engine/src/main.cpp` (writeSave/readSave). Little-endian.

| Ver | Added | Date |
|---|---|---|
| 1 | map key (pstr16), x u16, y u16, facing u8, sprite img i32 | M7 |
| 2 | party count u8 × {charIdx, hp, mp as i32}; inventory u16 × {id, count i32}; gil i32 | 2026-06-08 |
| 3 | +equip i32×6 per member (225 B total round-trip verified) | 2026-06-08 |
| 4 | +level, exp i32×2 per member | 2026-06-08 |
| 5 | +script-state blob: u32 len + SST payload | 2026-06-10 |
| 6 | +active side and both Light/Dark party rosters | 2026-06-14 |
| 7 | +member status, stat-up bonuses, learned spells/abilities and cells; bag learned tables and Recollect pool | 2026-10-13 |
| 8 | +member job, job-system flag, JP, job levels/caps, row and learned-job mask | 2026-10-13 |
| 9 | +20 signed 16-bit per-job AP values per member | 2026-12-02 |
| 10 | +gil and 32-byte shared-magic bitsets for both sides | 2026-12-02 |

**HIGH —** `readSave` retains version-gated readers for v1–v10; the writer emits v10. The v10 trailer supplements the legacy active-side gil and magic fields. **MEDIUM —** a testbed v10 write/load smoke passed, but nonzero bilateral values and migration from a retail-generated save have not been independently round-trip tested.

## SST blob (script state) — HIGH

`"SST" + 0x01`, then fixed-order LE u32 dump: f0[4], f2[3], f5, f1[8][16], f3[8][16], f4[8], v0[128], v2[512], v3[24], v4[8][8], page, msgBank, storyState, sys5, sys7, sys6, timer → **4,032 bytes**. Deserializer requires exact size+magic. Verified by `--vmtest` round-trip and an independent Python parser (session-side, not committed).

## Notes

- Older docs mention FSAV v2/v3 as current — see the resolved history in Engine contradiction report #4.
- FSAV stores `charIdx` (index into chars.bin), so saves are **bundle-dependent**: rebaking with a different character table silently corrupts party identity (no hash check — LOW-priority hardening idea: store the manifest source hash).

## Mobile saves (preservation)

`ffd/mobile/saves.py` (oracle-verified):

- 4 450-byte slots at scratchpad +128 / +4578;
- the resume record at +9028;
- the event banks without Android's chapter pages.

Slot bytes 1426..1428 are the unlocked-jobs bits (2026-10-05; previously labelled "members joined").
