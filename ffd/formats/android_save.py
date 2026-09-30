"""The original game's save record (``save.bin`` slots) — writer and reader.

Reference model of the original Android routines (``fx:N`` = line of the decompile;
spec ``docs/formats/saves.md`` "Original game save"):

* ``GameClass::SetGameData(char*)`` fx:148733 — GameClass → one 0x3b5c-byte record;
* ``GameClass::SetMemberData`` fx:148537 — one 0xd1-byte member record (24 of them);
* ``FieldClass::SaveData(char*, int)`` fx:98117 — the event VM's saved flag / variable banks;
* ``GameClass::GetGameData(char*)`` fx:148985 — record → GameClass (returns 0 on a bad version
  byte or checksum and changes nothing);
* ``GameClass::ReadMemberData`` fx:148221 and ``FieldClass::LoadData`` fx:98321.

The model works on a **GameClass image** (``gc``, a bytearray of the whole object; FieldClass
is ``gc[0x350d0:]``) and the record (``buf``).  Every write the original makes is made here, in
the original's order; bytes the original never writes are left alone (the game's
``bytearray::new_byte`` buffer starts zeroed).  The deeper calls are **hooks**, recorded in
``hooks`` and without effect: ``GameClass::SetJobStatus`` / ``InitMemberAbilitySlot`` (the
member's derived stats are recomputed there — the loaded HP / MP are then capped by the max HP
/ MP *as they stand in the image*), ``GameClass::LoadStoryGameData``, the sound volumes,
``SetFixScreen``, the debug prints.  ``time()`` / ``gmtime()`` are an input (``now``).

File container (``GameClass::SaveGameData`` / ``LoadGameData`` / ``SaveSuspendData``):
``save.bin`` is created at a fixed 260 000 bytes; the first 0x40 bytes are the *system save*
(magic ``FJ00``, cached at GameClass+0x17570; byte 0xd = the last slot used, bytes 0x19.. =
purchase flags); slot *n* is at ``0x80 + n·0x3b5c`` (n = 0..14); slot 15 (offset 0x37ae4) is
the suspend record, 0x5a9d bytes = this record + ``FieldClass::SaveResumeData`` (not
modelled).  A retail file checked 2026-09-30 loads and re-saves byte-identically (model and
original).

HIGH (ARM, ``tools/save_oracle.py`` families ``set``, ``get``).
"""

from __future__ import annotations

import struct

SAVE_SIZE = 0x3b5c
FILE_HEADER = 0x80
FILE_SIZE = 260000                # makeSaveFile("save.bin", 260000)
HEADER_MAGIC = b'FJ00'
SUSPEND_SLOT = 15
SUSPEND_SIZE = 0x5a9d
VERSION = 3
CHECKSUM = 0x3b5b

FC = 0x350d0                      # FieldClass inside GameClass
MEMBER_BASE, MEMBER_SIZE, MEMBERS = 0x1a180, 0x4c4, 24
MEMBER_REC = 0xd1                 # bytes per member in the record, from 0x1761
BAG_IDS, BAG_COUNTS, BAG_STRIDE, BAG_SLOTS, BAGS = 0x21734, 0x23534, 0xa00, 640, 3
ABILITY_TABLE = 0x34410           # GameClass: pointer to the ability records (0x30 bytes each)

#: FieldClass::s_SaveFlagTypes / s_SaveVariableTypes (the saved banks, in order; the second one
#: of each list is the unpaged bank) and s_FlagSizes / s_VariableSizes (words per page)
SAVE_FLAG_TYPES = (1, 2, 3, 4)
SAVE_VAR_TYPES = (1, 3, 4)
FLAG_SIZES = (4, 16, 3, 16, 1, 1)
VAR_SIZES = (128, 80, 32, 24, 8, 8)
PAGES = 6
FLAG_BASE = {1: (0xe494, 0x40), 2: (0xe488, 0), 3: (0xe614, 0x40), 4: (0xe794, 4)}
VAR_BASE = {1: (0xea2c, 0x140), 3: (0xf1ac, 0), 4: (0xf20c, 0x20)}
PAGE_REG, PAGE_DEFAULT = 0xe474, 0xe470
FIELD_BLOCK = 0x2c2a
FIELD_BLOCK_SIZE = 1 + 4 + 4 * (sum(FLAG_SIZES[t] * (1 if i == 1 else PAGES)
                                    for i, t in enumerate(SAVE_FLAG_TYPES))
                                + sum(VAR_SIZES[t] * (1 if i == 1 else PAGES)
                                      for i, t in enumerate(SAVE_VAR_TYPES)))

# ------------------------------------------------------------------ little helpers ----


def _u16(b, o):
    return struct.unpack_from('<H', b, o)[0]


def _u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


def _s32(b, o):
    return struct.unpack_from('<i', b, o)[0]


def _w32(b, o, v):
    struct.pack_into('<I', b, o, v & 0xFFFFFFFF)


def _w16(b, o, v):
    struct.pack_into('<H', b, o, v & 0xFFFF)


def _be16(b, o):
    return b[o] << 8 | b[o + 1]


def _be16s(b, o):
    v = _be16(b, o)
    return v - 0x10000 if v & 0x8000 else v


def _be32(b, o):
    return struct.unpack_from('>I', b, o)[0]


def _wbe16(b, o, v):
    struct.pack_into('>H', b, o, v & 0xFFFF)


def _wbe32(b, o, v):
    struct.pack_into('>I', b, o, v & 0xFFFFFFFF)


def _s8(v):
    return v - 0x100 if v & 0x80 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def checksum(buf) -> int:
    """The record's checksum byte: the sum of bytes 0..0x3b5a, mod 256."""
    return sum(buf[:CHECKSUM]) & 0xFF


def slot_offset(slot: int) -> int:
    """Offset of save slot *slot* (0..15) in ``save.bin``."""
    return FILE_HEADER + slot * SAVE_SIZE


# ---------------------------------------------------------------------- writer ----


def set_member_data(gc, m: int, buf, o: int) -> None:
    """GameClass::SetMemberData(member at gc+m, buf, o) — o = index·0xd1."""
    end = gc.index(0, m)
    name = bytes(gc[m:end])
    buf[o + 0x1761] = len(name) & 0xFF
    buf[o + 0x1762:o + 0x1762 + len(name)] = name
    buf[o + 0x1791] = gc[m + 0x34]
    buf[o + 0x1792] = gc[m + 0x134]
    _wbe32(buf, o + 0x1793, _u32(gc, m + 0x38))
    for d, s in ((0x1797, 0x118), (0x1799, 0x11c), (0x179b, 0x3c), (0x179d, 0x3e)):
        _wbe16(buf, o + d, _u16(gc, m + s))
    st = _u32(gc, m + 0x120)
    buf[o + 0x179f] = ((st >> 12) & 2 | st) & 0xFF
    if _s8(gc[m + 0x30]) < 8:
        buf[o + 0x17e1] = gc[m + 0xc0]
        buf[o + 0x17e2:o + 0x180a] = gc[m + 0xc4:m + 0xec]
        for k in range(20):
            _wbe16(buf, o + 0x180a + 2 * k, _u16(gc, m + 0xec + 2 * k))
    for k in range(5):
        _wbe16(buf, o + 0x17a0 + 2 * k, _u16(gc, m + 0x4e + 2 * k))
    buf[o + 0x17aa] = gc[m + 0x58]
    for k in range(6):
        v = struct.unpack_from('<h', gc, m + 0x304 + 2 * k)[0]
        buf[o + 0x17ab + k] = 0 if v < 0 else v & 0xFF
    buf[o + 0x17b1:o + 0x17d1] = gc[m + 0x5c:m + 0x7c]
    buf[o + 0x17d1:o + 0x17e1] = gc[m + 0x9c:m + 0xac]


def _banks(kinds):
    """(type, paged) in save order: the second bank of each list is unpaged."""
    return [(t, i != 1) for i, t in enumerate(kinds)]


def field_save_data(gc, buf, off: int) -> int:
    """FieldClass::SaveData(buf, off); returns the offset after the block.  Saving leaves the
    page register at the *default* page (FC+0xe470), whatever it was."""
    for kinds, bases, sizes in ((SAVE_FLAG_TYPES, FLAG_BASE, FLAG_SIZES),
                                (SAVE_VAR_TYPES, VAR_BASE, VAR_SIZES)):
        for t, paged in _banks(kinds):
            base, stride = bases[t]
            n = sizes[t]
            for p in (range(PAGES) if paged else (None,)):
                if p is not None:
                    _w32(gc, FC + PAGE_REG, p)
                    a = FC + base + stride * p
                else:
                    a = FC + base + stride * _s32(gc, FC + PAGE_REG)
                for i in range(n):
                    _wbe32(buf, off, _u32(gc, a + 4 * i))
                    off += 4
            if paged:
                _w32(gc, FC + PAGE_REG, _u32(gc, FC + PAGE_DEFAULT))
    b = gc[FC]
    buf[off] = (b & 0xf7 | 1) if b & 8 else 0
    _wbe32(buf, off + 1, _u32(gc, FC + 4))
    return off + 5


def set_game_data(gc, buf, now=(0, 0, 1, 0, 0, 0)) -> None:
    """GameClass::SetGameData.  ``now`` = gmtime's (tm_year, tm_mon, tm_mday, tm_hour, tm_min,
    tm_sec) — tm_year counts from 1900, tm_mon from 0."""
    buf[0] = VERSION
    t = struct.unpack_from('<q', gc, 0x1a130)[0]
    _wbe32(buf, 3, _cdiv(t, 1000))
    for d, s in ((7, 0x21488), (0xb, 0x2148c), (0xf, 0x21490)):
        _wbe32(buf, d, _u32(gc, s))
    buf[0x13] = gc[0x19fe0]
    buf[0x14] = gc[0x19fe4]
    for d, s in ((1, 0x1a170), (0x15, 0x1a178), (0x17, 0x1a174)):
        _wbe16(buf, d, _u16(gc, s))
    for k in range(5):
        buf[0x19 + k] = gc[0x1a14c + 4 * k]
    buf[0x1e] = gc[0x42d28]
    buf[0x1f] = gc[0x35bb8]
    buf[0x20] = gc[0x21730]
    for b in range(BAGS):
        for i in range(BAG_SLOTS):
            buf[0x21 + 0x780 * b + i] = gc[BAG_IDS + BAG_STRIDE * b + 4 * i]
    for b in range(BAGS):
        for i in range(BAG_SLOTS):
            _wbe16(buf, 0x2a1 + 0x780 * b + 2 * i, _u16(gc, BAG_COUNTS + BAG_STRIDE * b + 4 * i))
    buf[0x16a1] = gc[0x21424]
    for s in range(3):
        for j in range(8):
            buf[0x16a2 + 8 * s + j] = gc[0x21428 + 0x20 * s + 4 * j]
        buf[0x16c8 + 0x20 * s:0x16e8 + 0x20 * s] = gc[0x21494 + 0x20 * s:0x214b4 + 0x20 * s]
        buf[0x1728 + 0x10 * s:0x1738 + 0x10 * s] = gc[0x214f4 + 0x10 * s:0x21504 + 0x10 * s]
    buf[0x16c0:0x16c3] = gc[0x2172c:0x2172f]
    for k in range(5):
        buf[0x16c3 + k] = gc[0x4deb4 + 4 * k]
    buf[0x1758:0x175b] = gc[0x21524:0x21527]
    for i in range(MEMBERS):
        set_member_data(gc, MEMBER_BASE + i * MEMBER_SIZE, buf, i * MEMBER_REC)
    _wbe16(buf, 0x2af9, _u16(gc, 0x35684))
    _wbe16(buf, 0x2bfa, _u16(gc, 0x42ce0))
    for d, s in ((0x2c0a, 0x35d40), (0x2c12, 0x35d44), (0x2c1a, 0x35d48), (0x2c22, 0x35d50)):
        buf[d] = gc[s]
    field_save_data(gc, buf, FIELD_BLOCK)
    _wbe16(buf, 0x3ad4, _u16(gc, 0x25348))
    for d, s in ((0x3ad6, 0x25354), (0x3ad7, 0x2534c), (0x3ad8, 0x25350), (0x3ad9, 0x35ba0)):
        buf[d] = gc[s]
    buf[0x3ada] = 1
    for d, s in ((0x3adb, 0x1a138), (0x3adc, 0x1a13c), (0x3add, 0x1a140), (0x3ade, 0x1a148),
                 (0x3adf, 0x1a144)):
        buf[d] = gc[s]
    for k, v in enumerate(now):
        buf[0x3ae0 + k] = v & 0xFF
    buf[CHECKSUM] = checksum(buf)


# ---------------------------------------------------------------------- reader ----


def _insert_ability(gc, m: int, k: int, aid: int, size: int) -> None:
    """ReadMemberData's re-insertion of the saved ability *aid* into cell *k* (an ability
    takes ``size`` cells: its id, then −1, −2, …; whatever it overlaps is cleared whole)."""
    cells = m + 0x304

    def count():            # re-read every time: a clear at cell −1 hits the count itself
        return struct.unpack_from('<h', gc, m + 0x302)[0]

    def get(j):
        return struct.unpack_from('<h', gc, cells + 2 * j)[0]

    def put(j, v):
        struct.pack_into('<h', gc, cells + 2 * j, v)

    if k + size > count():
        return
    for u in range(size):
        v = get(k + u)
        if v:
            j = (v if v < 0 else 0) + k + u
            put(j, 0)
            j += 1
            while j < count() and get(j) < 0:
                put(j, 0)
                j += 1
    put(k, aid)
    for u in range(1, size):
        put(k + u, -u)


def read_member_data(gc, m: int, buf, o: int, ability_size, hooks: list) -> None:
    """GameClass::ReadMemberData(member at gc+m, buf, o).  ``ability_size(id)`` = byte +0x10 of
    ability record *id* (the table GameClass+0x34410 points to)."""
    n = buf[o + 0x1761]
    hooks.append(('_MALLOC', n + 1))
    name = bytes(buf[o + 0x1762:o + 0x1762 + n]).split(b'\0')[0]
    gc[m:m + len(name) + 1] = name + b'\0'
    job = buf[o + 0x1791]
    gc[m + 0x34] = job
    _w32(gc, m + 0x134, buf[o + 0x1792])
    _w32(gc, m + 0x38, _be32(buf, o + 0x1793))
    hp = _be16s(buf, o + 0x1797)
    mp = _be16s(buf, o + 0x1799)
    _w32(gc, m + 0x118, hp)
    _w32(gc, m + 0x11c, mp)
    # the original reads the two permanent bonuses WITHOUT the member offset: every member
    # gets member 0's saved values
    _w16(gc, m + 0x3c, _be16(buf, 0x179b))
    _w16(gc, m + 0x3e, _be16(buf, 0x179d))
    b = buf[o + 0x179f]
    _w32(gc, m + 0x120, (b & 0xfd | 0x2000) if b & 2 else b)
    if _s8(gc[m + 0x30]) < 8:
        _w32(gc, m + 0xc0, buf[o + 0x17e1])
        gc[m + 0xc4:m + 0xec] = buf[o + 0x17e2:o + 0x180a]
        for k in range(20):
            _w16(gc, m + 0xec + 2 * k, _be16(buf, o + 0x180a + 2 * k))
    gc[m + 0x34] = job
    hooks.append(('GameClass::SetJobStatus', 1))
    for k in range(5):
        _w16(gc, m + 0x4e + 2 * k, _be16(buf, o + 0x17a0 + 2 * k))
    _w32(gc, m + 0x58, buf[o + 0x17aa])
    for k in range(6):
        aid = buf[o + 0x17ab + k]
        if aid:
            _insert_ability(gc, m, k, aid, ability_size(aid))
    gc[m + 0x5c:m + 0x7c] = buf[o + 0x17b1:o + 0x17d1]
    gc[m + 0x9c:m + 0xac] = buf[o + 0x17d1:o + 0x17e1]
    hooks.append(('GameClass::InitMemberAbilitySlot', 0))
    hooks.append(('GameClass::SetJobStatus', 0))
    _w32(gc, m + 0x118, min(hp, _s32(gc, m + 0x1f0)))
    _w32(gc, m + 0x11c, min(mp, _s32(gc, m + 0x1f4)))


def field_load_data(gc, buf, off: int, hooks: list) -> int:
    """FieldClass::LoadData(buf, off).  First the story bank: if the saved scenario
    (FC+0xe464, just loaded from byte 0x13) differs from GameClass+0x19fe8, it becomes the
    story bank GameClass+0x19fe0 and ``LoadStoryGameData`` runs; then GameClass+0x19fe4 =
    max(+0x19fe4, +0x19fe0, +0x19fe8)."""
    if _u32(gc, FC + 0xe464) != _u32(gc, 0x19fe8):
        hooks.append(('GameClass::_sprintf',))
        _w32(gc, 0x19fe0, _u32(gc, FC + 0xe464))
        hooks.append(('GameClass::LoadStoryGameData',))
    _w32(gc, 0x19fe4, max(_s32(gc, 0x19fe4), _s32(gc, 0x19fe0), _s32(gc, 0x19fe8)))
    for kinds, bases, sizes in ((SAVE_FLAG_TYPES, FLAG_BASE, FLAG_SIZES),
                                (SAVE_VAR_TYPES, VAR_BASE, VAR_SIZES)):
        for t, paged in _banks(kinds):
            base, stride = bases[t]
            for p in (range(PAGES) if paged else (None,)):
                if p is not None:
                    _w32(gc, FC + PAGE_REG, p)
                    a = FC + base + stride * p
                else:
                    a = FC + base + stride * _s32(gc, FC + PAGE_REG)
                for i in range(sizes[t]):
                    _w32(gc, a + 4 * i, _be32(buf, off))
                    off += 4
            if paged:
                _w32(gc, FC + PAGE_REG, _u32(gc, FC + PAGE_DEFAULT))
    gc[FC] = buf[off]
    _w32(gc, FC + 4, _be32(buf, off + 1))
    return off + 5


def get_game_data(gc, buf, gc_addr: int = 0, ability_size=lambda aid: 0, hooks=None) -> int:
    """GameClass::GetGameData → 1 (loaded) / 0 (version byte ≠ 3 or bad checksum: nothing
    changes).  ``gc_addr`` = the GameClass's address (two bag pointers are stored absolute)."""
    hooks = hooks if hooks is not None else []
    if buf[0] != VERSION or buf[CHECKSUM] != checksum(buf):
        return 0
    struct.pack_into('<q', gc, 0x1a130, struct.unpack_from('>i', buf, 3)[0] * 1000)
    for s, d in ((7, 0x21488), (0xb, 0x2148c), (0xf, 0x21490)):
        _w32(gc, d, _be32(buf, s))
    _w32(gc, FC + 0xe464, _s8(buf[0x13]))       # the saved story bank → the scenario register
    _w32(gc, 0x19fe4, _s8(buf[0x14]))
    for s, d in ((1, 0x1a170), (0x15, 0x1a178), (0x17, 0x1a174)):
        _w32(gc, d, _be16s(buf, s))
    for k in range(5):
        _w32(gc, 0x1a14c + 4 * k, _s8(buf[0x19 + k]))
    _w32(gc, 0x42d28, _s8(buf[0x1e]))
    _w32(gc, 0x35bb8, _s8(buf[0x1f]))
    bag = _s8(buf[0x20])
    _w32(gc, 0x21730, bag)
    struct.pack_into('<Q', gc, 0x25338, (gc_addr + BAG_IDS + bag * BAG_STRIDE) & 0xFFFFFFFFFFFFFFFF)
    struct.pack_into('<Q', gc, 0x25340, (gc_addr + BAG_COUNTS + bag * BAG_STRIDE) & 0xFFFFFFFFFFFFFFFF)
    for b in range(BAGS):
        for i in range(BAG_SLOTS):
            _w32(gc, BAG_IDS + BAG_STRIDE * b + 4 * i, buf[0x21 + 0x780 * b + i])
    for b in range(BAGS):
        for i in range(BAG_SLOTS):
            _w32(gc, BAG_COUNTS + BAG_STRIDE * b + 4 * i, _be16s(buf, 0x2a1 + 0x780 * b + 2 * i))
    _w32(gc, 0x21424, _s8(buf[0x16a1]))
    for s in range(3):
        for j in range(8):
            _w32(gc, 0x21428 + 0x20 * s + 4 * j, _s8(buf[0x16a2 + 8 * s + j]))
        gc[0x21494 + 0x20 * s:0x214b4 + 0x20 * s] = buf[0x16c8 + 0x20 * s:0x16e8 + 0x20 * s]
        gc[0x214f4 + 0x10 * s:0x21504 + 0x10 * s] = buf[0x1728 + 0x10 * s:0x1738 + 0x10 * s]
    gc[0x2172c:0x2172f] = buf[0x16c0:0x16c3]
    for k in range(5):
        _w32(gc, 0x4deb4 + 4 * k, buf[0x16c3 + k])
    gc[0x21524:0x21527] = buf[0x1758:0x175b]
    for i in range(MEMBERS):
        read_member_data(gc, MEMBER_BASE + i * MEMBER_SIZE, buf, i * MEMBER_REC, ability_size,
                         hooks)
    # the map id is written at 0x2af9 but read back from 0x2afb
    _w32(gc, 0x35684, _be16s(buf, 0x2afb))
    _w32(gc, 0x42ce0, _be16s(buf, 0x2bfa))
    for s, d in ((0x2c0a, 0x35d40), (0x2c12, 0x35d44), (0x2c1a, 0x35d48), (0x2c22, 0x35d50)):
        _w32(gc, d, buf[s])
    field_load_data(gc, buf, FIELD_BLOCK, hooks)
    _w32(gc, 0x25348, _be16s(buf, 0x3ad4))
    for s, d in ((0x3ad6, 0x25354), (0x3ad7, 0x2534c), (0x3ad8, 0x25350), (0x3ad9, 0x35ba0)):
        _w32(gc, d, buf[s])
    if buf[0x3ada] == 1:
        for s, d in ((0x3adb, 0x1a138), (0x3adc, 0x1a13c), (0x3add, 0x1a140), (0x3ade, 0x1a148),
                     (0x3adf, 0x1a144)):
            _w32(gc, d, buf[s])
        hooks.append(('SoundCtrlClass::SetBGMVolume', buf[0x3adb]))
        hooks.append(('SoundCtrlClass::SetSEVolume', buf[0x3adc]))
        hooks.append(('SetFixScreen', int(buf[0x3ade] != 0)))
    hooks.extend([('GameClass::_sprintf',)] * 4)
    return 1


# ------------------------------------------------------------- the suspend record ----
#: FieldClass::s_ResumeSaveInfos: per chara word (50 words = the first 200 bytes of a field
#: chara), (size, flag): size 2 = BE32, 1 = BE16, 0 = one byte.  On load a word / long is
#: restored only if flag == 0 (every retail entry), a byte zero-extended if flag == 1 and
#: sign-extended if flag == 0; BE16 always sign-extends (``GetBuffToWord``).
RESUME_INFOS = ((1, 0), (0, 1), (0, 1), (0, 1), (0, 1), (1, 0), (0, 1), (0, 1), (1, 0), (0, 1),
                (0, 1), (0, 1), (0, 1), (0, 0), (0, 0), (0, 1), (0, 1), (0, 1), (2, 0), (0, 1),
                (0, 1), (1, 0), (1, 0), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (1, 0), (0, 1),
                (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (1, 0), (1, 0), (0, 0), (2, 0), (0, 1),
                (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1))
CHARAS, CHARA_BASE, CHARA_SIZE = 64, 0xc68, 200      # FieldClass chara table
CHARA_CMD_WORD = 20                                  # chara +0x50: its command-list index
CMD_BASE, CMD_SIZE, CMD_SAVED = 0x7a68, 0x80, 32     # FieldClass command lists (32 ints saved)
RESUME_TAIL_BYTE = 0x9d78
RESUME_CHARA_BYTES = sum({0: 1, 1: 2, 2: 4}[s] for s, _ in RESUME_INFOS)
RESUME_CMD_BYTE = sum({0: 1, 1: 2, 2: 4}[s] for s, _ in RESUME_INFOS[:CHARA_CMD_WORD])  # 29
RESUME_SIZE = CHARAS * RESUME_CHARA_BYTES + CHARAS * CMD_SAVED + 1
SUSPEND_CHECKSUM = SUSPEND_SIZE - 1


def save_resume_data(gc, buf, off: int = SAVE_SIZE) -> int:
    """FieldClass::SaveResumeData(buf, off): the 64 field charas, their command lists, one
    byte.  Returns the offset after the block (off + 0x1801)."""
    for i in range(CHARAS):
        a = FC + CHARA_BASE + CHARA_SIZE * i
        for k, (size, _) in enumerate(RESUME_INFOS):
            v = _u32(gc, a + 4 * k)
            if size == 2:
                _wbe32(buf, off, v)
                off += 4
            elif size == 1:
                _wbe16(buf, off, v)
                off += 2
            else:
                buf[off] = v & 0xFF
                off += 1
    for i in range(CHARAS):
        cmd = FC + CMD_BASE + CMD_SIZE * _s32(gc, FC + CHARA_BASE + CHARA_SIZE * i + 4 * CHARA_CMD_WORD)
        for k in range(CMD_SAVED):
            buf[off + k] = gc[cmd + 4 * k]
        off += CMD_SAVED
    buf[off] = gc[FC + RESUME_TAIL_BYTE]
    return off + 1


def load_resume_data(gc, buf, off: int = SAVE_SIZE) -> int:
    """FieldClass::LoadResumeData(buf, off)."""
    for i in range(CHARAS):
        a = FC + CHARA_BASE + CHARA_SIZE * i
        for k, (size, flag) in enumerate(RESUME_INFOS):
            if size == 2:
                if flag == 0:
                    _w32(gc, a + 4 * k, _be32(buf, off))
                off += 4
            elif size == 1:
                if flag == 0:
                    _w32(gc, a + 4 * k, _be16s(buf, off))
                off += 2
            else:
                _w32(gc, a + 4 * k, buf[off] if flag else _s8(buf[off]))
                off += 1
    for i in range(CHARAS):
        cmd = FC + CMD_BASE + CMD_SIZE * _s32(gc, FC + CHARA_BASE + CHARA_SIZE * i + 4 * CHARA_CMD_WORD)
        for k in range(CMD_SAVED):
            _w32(gc, cmd + 4 * k, buf[off + k])
        off += CMD_SAVED
    _w32(gc, FC + RESUME_TAIL_BYTE, buf[off])
    return off + 1


def suspend_checksum(buf) -> int:
    """The suspend record's last byte: the sum of bytes 1..0x5a9b (byte 0 excluded), mod 256.
    ``LoadSuspendData`` never checks it (only the game-record checksum at 0x3b5b)."""
    return sum(buf[1:SUSPEND_CHECKSUM]) & 0xFF


def mark_saved(gc) -> None:
    """What SaveGameData / SaveSuspendData do to GameClass before writing: clear bit 0 of
    +0x1a170, set bit (story bank & 31) of +0x1a178."""
    _w32(gc, 0x1a170, _u32(gc, 0x1a170) & 0xfffffffe)
    _w32(gc, 0x1a178, _u32(gc, 0x1a178) | 1 << (_u32(gc, 0x19fe0) & 0x1f))


def set_suspend_data(gc, buf, now=(0, 0, 1, 0, 0, 0)) -> None:
    """GameClass::SaveSuspendData minus the file write: mark_saved, SetGameData,
    SaveResumeData at 0x3b5c, the suspend checksum at 0x5a9c (buf = 0x5a9d zeroed bytes)."""
    mark_saved(gc)
    set_game_data(gc, buf, now)
    save_resume_data(gc, buf, SAVE_SIZE)
    buf[SUSPEND_CHECKSUM] = suspend_checksum(buf)


def get_suspend_data(gc, buf, gc_addr: int = 0, ability_size=lambda aid: 0, hooks=None) -> int:
    """GameClass::LoadSuspendData minus the file read: GetGameData, then (if it accepted the
    record) LoadResumeData at 0x3b5c."""
    if not get_game_data(gc, buf, gc_addr, ability_size, hooks):
        return 0
    load_resume_data(gc, buf, SAVE_SIZE)
    return 1


# ------------------------------------------------------------------ slot summaries ----
#: GameClass::LoadSaveSlotInfo(slot, record) fills, per slot (0..15), a 0x28-byte summary at
#: GameClass+0x4e104 + slot·0x28, the active party's 8 ids at +0x4e384 + slot·0x20 and 8
#: MEMBER_STATUS copies at +0x4e584 + slot·0x2620 (what the load / save menu shows).
SLOT_INFO, SLOT_INFO_SIZE = 0x4e104, 0x28
SLOT_PARTY_IDS, SLOT_MEMBERS, SLOT_MEMBERS_SIZE = 0x4e384, 0x4e584, 0x2620
STORY_BANK_COUNT, STORY_BANK_FLAGS = 0x19fdc, 0x1a108     # count; pointer to u32 flags each
SLOT_INFO_FIELDS = {0x00: 'valid', 0x04: 'play time / 1000', 0x08: 'gil of the active party',
                    0x10: 'map-name id (record 0x2af9)', 0x14: 'chapter (story bank shown)',
                    0x18: 'highest story bank (record 0x14)', 0x1c: 'GameClass+0x1a170',
                    0x20: 'GameClass+0x1a178', 0x24: 'flag bank 5 (GameClass+0x1a174)'}


def load_save_slot_info(gc, slot: int, buf, story_flags=lambda i: 0, ability_size=lambda a: 0,
                        hooks=None) -> int:
    """GameClass::LoadSaveSlotInfo(slot, buf) (fx:149356) → 1 (a summary, or an empty slot:
    version byte 0) / 0 (no buffer, or a version byte other than 0 / 3).  The record checksum is
    **not** checked.  ``story_flags(i)`` = word *i* of the table GameClass+0x1a108 points to.

    The three gil words at 0x07 / 0x0b / 0x0f and the three bags belong to the three party
    sides: the summary shows word ``7 + 4·(record 0x20)``, the gil of the saved side's bag.
    The chapter is the highest story bank ≤ max(record 0x13, record 0x14) — capped at the bank
    count − 1 — whose flag bit 4 is set (else that capped value).  The member copies get the
    saved side's 8 ids; for each id ≠ −1 the copy first takes the live member's +0x40 (8 bytes),
    +0x48 / +0x4a / +0x4c and +0xbc, then ``ReadMemberData`` of the record's member *id*."""
    hooks = hooks if hooks is not None else []
    base = SLOT_INFO + SLOT_INFO_SIZE * slot
    for k in (0, 0x14, 0x1c, 0x24):
        _w32(gc, base + k, 0)
    if buf is None:
        return 0
    if buf[0] == 0:
        return 1
    if buf[0] != VERSION:
        return 0
    bag = _s8(buf[0x20])
    side = _s8(buf[0x16a1])
    _w32(gc, base, 1)
    b13, b14 = buf[0x13], buf[0x14]
    _w32(gc, base + 0x14, b13)
    _w32(gc, base + 0x18, b14)
    n = _s32(gc, STORY_BANK_COUNT)
    v = min(max(b13, b14), n - 1)
    for i in range(n - 1, -1, -1):
        if i <= v and story_flags(i) >> 4 & 1:
            v = i
            break
    _w32(gc, base + 0x14, v)
    _w32(gc, base + 0x1c, _be16s(buf, 1))
    _w32(gc, base + 0x20, _be16s(buf, 0x15))
    _w32(gc, base + 0x24, _be16s(buf, 0x17))
    _w32(gc, base + 4, _be32(buf, 3))
    _w32(gc, base + 8, _be32(buf, 7 + 4 * bag))
    _w32(gc, base + 0x10, _be16s(buf, 0x2af9))
    for j in range(8):
        b = buf[0x16a2 + 8 * side + j]
        mid = _s8(b)
        _w32(gc, SLOT_PARTY_IDS + 0x20 * slot + 4 * j, mid)
        copy = SLOT_MEMBERS + SLOT_MEMBERS_SIZE * slot + MEMBER_SIZE * j
        gc[copy + 0x30] = b
        if mid != -1:
            src = MEMBER_BASE + MEMBER_SIZE * mid
            gc[copy + 0xbc:copy + 0xc0] = gc[src + 0xbc:src + 0xc0]
            gc[copy + 0x40:copy + 0x4e] = gc[src + 0x40:src + 0x4e]
            read_member_data(gc, copy, buf, mid * MEMBER_REC, ability_size, hooks)
    return 1
