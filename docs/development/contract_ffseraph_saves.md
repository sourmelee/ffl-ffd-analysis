# Contract: the original save format, for FFSeraph

[Documentation home](../README.md) · [Section index](README.md)

*FFOracle → FFSeraph hand-off note, 2026-09-30. Canonical spec: `formats/saves.md`; models
`ffd/formats/android_save.py` (record, suspend, slot summaries) and `ffd/formats/save_edit.py`
(structured view); vectors `save_record_vectors.json` / `save_suspend_vectors.json` /
`save_slotinfo_vectors.json` (`tools/save_oracle.py`, ARM). Only needed if FFSeraph reads or
writes the original game's `save.bin`.*

## 1. File

* `save.bin`, fixed **260 000 bytes**. Bytes 0x00..0x3f: the system header — magic `FJ00`,
  byte 5 = 3 (summaries valid), byte 0xd = the last slot used, bytes 0x19+k = purchases.
  The rest of the header is not decoded (preserve it).
* Slot *n* (0..14) at 0x80 + n·0x3b5c; slot **15 is the suspend slot** (0x5a9d bytes).
* Empty slot: version byte 0.

## 2. Slot record (0x3b5c bytes, big-endian)

* Byte 0 version **3** (anything else is refused). **Checksum** at 0x3b5b = sum of bytes
  0..0x3b5a mod 256 — the loader refuses a mismatch and changes nothing.
* Header 0x00..0x20 (play time in seconds, gil ×3 bags, story bank → the scenario register,
  flag bank 5 low 16 bits, mini-map options, bag in use), bags (quantities u8, slot lists
  s16), party side + 3 × 8 ids, entry bits, Memory counters, learned magic / ability tables
  per bag, learned jobs, **24 member records** (0xd1 each), map-name id, map id and position
  bytes, **the event-VM block** at 0x2c2a (flag banks 1–4, variable banks 1, 3, 4 — paged
  banks 6 pages each — plus the script timer), `DegeonReset` arguments, config bytes, save
  time (ignored on load).
* **Not saved**: flag bank 0, variable banks 0 and 2 (scratch; `init_load` clears them),
  flag bank 5 beyond 16 bits, the page register (both save and load leave it at the default
  page), any running script (a load is a map load: every stack starts empty).

## 3. Quirks a faithful implementation must keep (all ARM)

* Every member loads **member 0's** permanent HP / MP bonus.
* The map-name id is written at 0x2af9 but read from 0x2afb (always 0 on load).
* Status bit 1 loads as bit 13.
* Play time: the counter is milliseconds, the record seconds (saves.md).
* Member index byte +0x30 compared signed; bag index / side byte signed (a negative one
  reads before the record).

## 4. Suspend record (slot 15)

Game record (with its own checksum) + **resume block** 0x1801 bytes: 64 field charas (50
words each through `s_ResumeSaveInfos` — mostly single bytes, so positions survive as tiles,
words 13 / 14 / 37 sign-extended), 64 command lists (low bytes), FC+0x9d78. Byte 0x5a9c =
sum of bytes 1..0x5a9b (never checked on load). Loading it = `init_continue` (0x10002:
flags bank 0, vars banks 0 and 2 cleared, map load, trigger `resume`).

**Autosave timing:** the game writes this slot by itself on the first field frame after every
map load (incl. a battle return) on which the player can move and menus are enabled — once
per load, not in story bank 0xe (ARM; saves.md "Suspend record", `field_frame_vectors.json`);
also from the menu's Suspend command.

## 5. Slot summaries (the load menu)

`LoadSaveSlotInfo`: returns 1 for a summary or an empty slot, 0 for a bad version; **never
checks the checksum**; chapter = the highest story bank with its flag bit 4 set.

## 6. FFSeraph's own saves

FFOracle 0.44.0 reads the FFSeraph 0.1.328 native save extensions.
Numbered saves with `ENTR` retain the party entry mask through edits.
`BAG3` retains the third wallet and shared ability and magic bits.
Quick saves and recovery with `ACTR` preserve the camera, control member
and actor records byte for byte. The editor opens these resumes read-only
because their actor state is coupled to the saved party and field.
Bounded `SUSP` journals also open read-only. FFSeraph verifies their
runtime endpoints when it replays them.

FFSeraph 0.1.205 saves natively to `*.ffsave` (FFSeraph `docs/NATIVE_SAVES.md`), using the
record above as the reference for what a save holds but not its byte layout or its quirks.
FFOracle reads and edits those files with `ffd/formats/ffseraph_save.py`
(`formats/saves.md`). Exporting a native save as a retail record would be a separate,
optional feature.

## 7. Round trip

Load → save of an unmodified record is byte-identical (verified on the user's retail file,
model and original). Unnamed fields are preserved by copying: record bytes 0x2c0a..0x2c22
(four position / state bytes), the header byte 0x14 (s8 GC+0x19fe4), the chara words of the
resume block without names; the gaps listed in saves.md are never written.
