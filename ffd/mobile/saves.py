"""FFL Mobile saves — scratchpad header, the two 4 450-byte save slots and the
7 651-byte resume (suspend) record.

Transcribed from the jar's own writer and reader (``j`` = decompile
``class_20``: ``method_1090`` writes a slot image, ``method_1091`` /
``method_1089`` read it, ``method_1092`` writes the resume record,
``method_1093`` / ``method_1094`` / ``method_1096`` place them; the field part
comes from ``i`` = ``class_10``: ``method_183`` / ``method_185`` event flags
and variables, ``method_186`` / ``method_187`` the resume charas) and verified
under the JVM oracle (``tools/mobile_oracle.py saves``): every slot in the
dumped scratchpads decodes, re-encodes byte-identically, and matches what the
original reader puts in memory.

Scratchpad map (offsets in the 800 000-byte scratchpad; the ``.sp`` dump adds
a 64-byte header in front):

======  ======  ====================================================
offset  size    content
======  ======  ====================================================
0       23      header (:func:`decode_header`)
128     4 450   save slot 0
4 578   4 450   save slot 1
9 028   7 651   resume record (``method_1092``; slot "2")
16 800  …       downloaded chapter: omni-resource index + files
======  ======  ====================================================

Everything is big-endian. Checksums: a slot's byte 4449 is the 8-bit sum of
bytes 0..4448; the resume record's byte 7650 is the sum of bytes 1..7649.
"""

from __future__ import annotations

from typing import Optional

SLOT_SIZE = 4450
RESUME_SIZE = 7651
SLOT_OFFSETS = (128, 128 + SLOT_SIZE)
RESUME_OFFSET = 128 + 2 * SLOT_SIZE      # 9028
CHAPTER_OFFSET = 16800
FORMAT_MARKER = 13

#: event-VM banks saved in a slot (FieldClass ``field_434`` / ``field_359`` flags,
#: ``field_435`` / ``field_360`` variables): (bank, count of 32-bit words)
FLAG_BANKS = ((1, 16), (2, 3), (3, 16), (4, 1))
VAR_BANKS = ((1, 80), (3, 24), (4, 8))

#: resume record chara params (FieldClass ``field_436``): (size, flag) for each of
#: the 50 ints of a field chara (``field_327[c][k]``, 32 charas). size 0 = byte,
#: 1 = s16, 2 = s32. For a byte the flag selects zero- (1) or sign-extension (0);
#: for s16 / s32 a set flag means the value is written but not read back.
CHARA_PARAM_TYPES = [
    (1, 0), (0, 1), (0, 1), (0, 1), (0, 1), (1, 0), (0, 1), (0, 1), (1, 0), (0, 1),
    (0, 1), (0, 1), (0, 1), (0, 0), (0, 0), (0, 1), (0, 1), (0, 1), (2, 0), (0, 1),
    (0, 1), (1, 0), (1, 0), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (1, 0), (0, 1),
    (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (1, 0), (1, 0), (0, 0), (2, 0), (0, 1),
    (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1),
]


def _u8(b, p): return b[p]
def _s8(b, p): return b[p] - 256 if b[p] & 0x80 else b[p]
def _s16(b, p): return int.from_bytes(b[p:p + 2], "big", signed=True)
def _s32(b, p): return int.from_bytes(b[p:p + 4], "big", signed=True)


def _p16(b, p, v): b[p:p + 2] = (v & 0xFFFF).to_bytes(2, "big")
def _p32(b, p, v): b[p:p + 4] = (v & 0xFFFFFFFF).to_bytes(4, "big")


def _pstr_get(b, p) -> str:
    n = b[p]
    return bytes(b[p + 1:p + 1 + n]).decode("cp932", errors="replace")


def _pstr_put(b, p, s: str, limit: int = 255):
    raw = s.encode("cp932", errors="replace")[:limit]
    b[p] = len(raw) & 0xFF
    b[p + 1:p + 1 + len(raw)] = raw


def checksum(data: bytes, start: int, end: int) -> int:
    """8-bit wrapping sum of ``data[start:end]`` (Java ``byte +=``)."""
    return sum(data[start:end]) & 0xFF


def member_offset(m: int) -> int:
    """``method_1088``: the 8 heroes get 150-byte records, the 12 others 85."""
    return m * 150 if m < 8 else 1200 + (m - 8) * 85


MEMBER_BASE = 1432


# ---------------------------------------------------------------- header ---
def decode_header(h: bytes) -> dict:
    """The 23 header bytes at scratchpad offset 0 (``method_1017`` / ``method_1019``).

    Byte meanings come from the boot / network code (``method_848``,
    ``method_1100``): 0..3 magic ``FJ00`` (written when missing), 5 = 13 once the
    save area is initialised (``method_1098``), 6 = app-data version (must equal
    the jam's ``AppParam``), 7 = volume (0..3 → 0/33/66/100 %), 8 = current chapter
    id, 9 = chapter to resume / last chosen, 10 = 255 when the chapter download is
    complete (else the next part number), 11 = 1 after the server sync, 13 = last
    save slot, 15..16 = server message id, 17..18 = server catalogue version,
    20 = resume pending, 21 = resume slot + 1, 22 = chapter of the resume record.
    """
    return {
        "magic": bytes(h[0:4]).decode("latin-1"),
        "save_init": h[5],
        "data_version": h[6],
        "volume": h[7],
        "chapter": h[8],
        "chapter_selected": h[9],
        "download_part": h[10],
        "server_synced": h[11],
        "last_slot": h[13],
        "net_flag": h[14],
        "message_id": h[15] << 8 | h[16],
        "catalogue": h[17] << 8 | h[18],
        "resume_pending": h[20],
        "resume_slot": h[21] - 1,
        "resume_chapter": h[22],
        "raw": bytes(h[:23]).hex(),
    }


# ----------------------------------------------------------------- slots ---
def _decode_member(b: bytes, m: int) -> dict:
    o = MEMBER_BASE + member_offset(m)
    jb = b[o + 11]
    hpmp = (b[o + 16] << 16) | (b[o + 17] << 8) | b[o + 18]
    x = (b[o + 19] << 16) | (b[o + 20] << 8) | b[o + 21]
    hi = int.from_bytes(b[o + 28:o + 30], "big")
    mem = {
        "name": _pstr_get(b, o),
        "job": jb & 0x7F,
        "back_row": jb >> 7,
        "exp": _s32(b, o + 12),
        "hp": hpmp & 0x3FFF,
        "mp": (hpmp >> 14) & 0x3FF,
        "f178": x & 0x3FFF,
        "f179": (x >> 14) & 0x3FF,
        "status": b[o + 22],
        "equip": [b[o + 23 + k] | ((hi >> (2 * k)) & 3) << 8 for k in range(5)],
        "equip_hi_raw": hi,
        "f182": b[o + 30],
        "ability_slots": [b[o + 31 + k] for k in range(6)],
        "f183": bytes(b[o + 37:o + 69]).hex(),
        "f184": bytes(b[o + 69:o + 85]).hex(),
    }
    if m < 8:
        def unpack(base):
            out = []
            for k in range(6):
                w = int.from_bytes(b[base + 2 * k:base + 2 * k + 2], "big")
                out += [(w >> 10) & 31, (w >> 5) & 31, w & 31]
            return out[:18]
        mem["f196"] = b[o + 85]
        mem["job_levels"] = unpack(o + 86)          # field_197[2..19]
        mem["f198"] = unpack(o + 98)                # field_198[2..19] - chapter base (field_948)
        mem["job_points"] = [_s16(b, o + 110 + 2 * k) for k in range(20)]   # field_199
    return mem


def _encode_member(b: bytearray, m: int, mem: dict):
    o = MEMBER_BASE + member_offset(m)
    _pstr_put(b, o, mem["name"], 10)
    b[o + 11] = (mem["job"] & 0x7F) | (mem["back_row"] & 1) << 7
    _p32(b, o + 12, mem["exp"])
    v = (mem["mp"] & 0x3FF) << 14 | (mem["hp"] & 0x3FFF)
    b[o + 16:o + 19] = v.to_bytes(3, "big")
    v = (mem["f179"] & 0x3FF) << 14 | (mem["f178"] & 0x3FFF)
    b[o + 19:o + 22] = v.to_bytes(3, "big")
    b[o + 22] = mem["status"] & 0xFF
    for k in range(5):
        b[o + 23 + k] = mem["equip"][k] & 0xFF
    _p16(b, o + 28, mem["equip_hi_raw"])
    b[o + 30] = mem["f182"] & 0xFF
    for k in range(6):
        b[o + 31 + k] = mem["ability_slots"][k] & 0xFF
    b[o + 37:o + 69] = bytes.fromhex(mem["f183"])
    b[o + 69:o + 85] = bytes.fromhex(mem["f184"])
    if m < 8:
        b[o + 85] = mem["f196"] & 0xFF

        def pack(base, vals):
            vals = list(vals) + [0, 0]
            for k in range(6):
                a, c, d = vals[3 * k:3 * k + 3]
                _p16(b, base + 2 * k, (a & 31) << 10 | (c & 31) << 5 | (d & 31))
        pack(o + 86, mem["job_levels"])
        pack(o + 98, mem["f198"])
        for k in range(20):
            _p16(b, o + 110 + 2 * k, mem["job_points"][k])


def decode_slot(data: bytes) -> Optional[dict]:
    """Decode a 4 450-byte save slot; None when the marker or checksum is wrong
    (``method_1091`` rejects it the same way)."""
    b = bytes(data[:SLOT_SIZE])
    if len(b) < SLOT_SIZE or b[0] != FORMAT_MARKER:
        return None
    if checksum(b, 0, 4449) != b[4449]:
        return None
    out = {
        "flags": int.from_bytes(b[1:3], "big"),
        "play_time_s": _s32(b, 3),
        "gil": [_s32(b, 7), _s32(b, 11)],                 # per party side (Light / Dark)
        "chapter": _s8(b, 15),
        "chapter2": _s8(b, 16),
        "chapters_played": int.from_bytes(b[17:19], "big"),
        "chapters_cleared": int.from_bytes(b[19:21], "big"),
        "level_cap": _s8(b, 21),
        "f985": _s8(b, 22),
        "f974_978": [_s8(b, 23 + k) for k in range(5)],
        "field_357": _s8(b, 28),
        "field_301": _s8(b, 29),
        "side": _s8(b, 30),
        "bag": [list(b[31:671]), list(b[671:1311])],     # item counts by id, per side
        "f997": _s8(b, 1311),
        "party": [[_s8(b, 1312 + s * 5 + k) for k in range(5)] for s in range(2)],
        "f1005": [_s8(b, 1322 + k) for k in range(3)],
        "f1049": [_s8(b, 1325 + k) for k in range(5)],
        "bits256": [bytes(b[1330 + s * 32:1362 + s * 32]).hex() for s in range(2)],
        "bits128": [bytes(b[1394 + s * 16:1410 + s * 16]).hex() for s in range(2)],
        "jobs_unlocked": int.from_bytes(b[1426:1429], "little"),   # j.field_1002 bits (method_993)
        "pad1429": bytes(b[1429:1432]).hex(),
        "members": [_decode_member(b, m) for m in range(20)],
        "map_name": _pstr_get(b, 3652),
        "pad_after_name": bytes(b[3652 + 1 + b[3652]:3684]).hex(),
        "map_id": _s16(b, 3684),
        "player": [b[3686], b[3687], b[3688], b[3689]],
    }
    p = 3690
    flags = {}
    for bank, n in FLAG_BANKS:
        flags[bank] = [_s32(b, p + 4 * i) for i in range(n)]
        p += 4 * n
    vars_ = {}
    for bank, n in VAR_BANKS:
        vars_[bank] = [_s32(b, p + 4 * i) for i in range(n)]
        p += 4 * n
    out["event_flags"] = flags
    out["event_vars"] = vars_
    out["field_277"] = _s8(b, p)
    out["field_278"] = _s32(b, p + 1)
    out["pad_events"] = bytes(b[p + 5:4414]).hex()
    out["f1011"] = [_s16(b, 4414), b[4417], b[4418], b[4416]]
    out["field_298"] = b[4419]
    out["tail"] = bytes(b[4420:4449]).hex()
    return out


def encode_slot(s: dict) -> bytes:
    """Inverse of :func:`decode_slot` (fills the checksum)."""
    b = bytearray(SLOT_SIZE)
    b[0] = FORMAT_MARKER
    _p16(b, 1, s["flags"])
    _p32(b, 3, s["play_time_s"])
    _p32(b, 7, s["gil"][0])
    _p32(b, 11, s["gil"][1])
    b[15] = s["chapter"] & 0xFF
    b[16] = s["chapter2"] & 0xFF
    _p16(b, 17, s["chapters_played"])
    _p16(b, 19, s["chapters_cleared"])
    b[21] = s["level_cap"] & 0xFF
    b[22] = s["f985"] & 0xFF
    for k in range(5):
        b[23 + k] = s["f974_978"][k] & 0xFF
    b[28] = s["field_357"] & 0xFF
    b[29] = s["field_301"] & 0xFF
    b[30] = s["side"] & 0xFF
    b[31:671] = bytes(v & 0xFF for v in s["bag"][0])
    b[671:1311] = bytes(v & 0xFF for v in s["bag"][1])
    b[1311] = s["f997"] & 0xFF
    for side in range(2):
        for k in range(5):
            b[1312 + side * 5 + k] = s["party"][side][k] & 0xFF
        b[1330 + side * 32:1362 + side * 32] = bytes.fromhex(s["bits256"][side])
        b[1394 + side * 16:1410 + side * 16] = bytes.fromhex(s["bits128"][side])
    for k in range(3):
        b[1322 + k] = s["f1005"][k] & 0xFF
    for k in range(5):
        b[1325 + k] = s["f1049"][k] & 0xFF
    b[1426:1429] = s["jobs_unlocked"].to_bytes(3, "little")
    b[1429:1432] = bytes.fromhex(s["pad1429"])
    for m in range(20):
        _encode_member(b, m, s["members"][m])
    _pstr_put(b, 3652, s["map_name"], 31)
    n = b[3652]
    pad = bytes.fromhex(s.get("pad_after_name", ""))
    room = 3684 - (3653 + n)
    b[3653 + n:3684] = (pad + bytes(room))[:room]
    _p16(b, 3684, s["map_id"])
    for k in range(4):
        b[3686 + k] = s["player"][k] & 0xFF
    p = 3690
    for bank, n in FLAG_BANKS:
        for i in range(n):
            _p32(b, p + 4 * i, s["event_flags"][bank][i])
        p += 4 * n
    for bank, n in VAR_BANKS:
        for i in range(n):
            _p32(b, p + 4 * i, s["event_vars"][bank][i])
        p += 4 * n
    b[p] = s["field_277"] & 0xFF
    _p32(b, p + 1, s["field_278"])
    b[p + 5:4414] = bytes.fromhex(s["pad_events"])
    _p16(b, 4414, s["f1011"][0])
    b[4417] = s["f1011"][1] & 0xFF
    b[4418] = s["f1011"][2] & 0xFF
    b[4416] = s["f1011"][3] & 0xFF
    b[4419] = s["field_298"] & 0xFF
    b[4420:4449] = bytes.fromhex(s["tail"])
    b[4449] = checksum(b, 0, 4449)
    return bytes(b)


# ----------------------------------------------------------------- resume ---
def decode_resume(data: bytes) -> Optional[dict]:
    """The 7 651-byte resume record (``method_1092``): a full slot image in
    bytes 0..4449 (its own checksum included), then the 32 field charas
    (``i.method_186``), then the record checksum (sum of bytes 1..7649)."""
    b = bytes(data[:RESUME_SIZE])
    if len(b) < RESUME_SIZE or b[0] != FORMAT_MARKER:
        return None
    if checksum(b, 1, 7650) != b[7650]:
        return None
    out = {"slot_image_valid": decode_slot(b[:SLOT_SIZE]) is not None}
    p = 4450
    charas = []
    for c in range(32):
        vals = []
        for size, flag in CHARA_PARAM_TYPES:
            if size == 0:
                vals.append(b[p] if flag else _s8(b, p)); p += 1
            elif size == 1:
                vals.append(_s16(b, p)); p += 2
            else:
                vals.append(_s32(b, p)); p += 4
        charas.append(vals)
    out["charas"] = charas
    out["chara_bytes"] = [bytes(b[p + 32 * c:p + 32 * c + 32]).hex() for c in range(32)]
    p += 32 * 32
    out["chara_count"] = b[p]
    out["after"] = bytes(b[p + 1:7650]).hex()
    return out


def scratchpad_saves(sp_body: bytes) -> dict:
    """Header + both slots + resume record from a scratchpad body (no 64-byte dump header)."""
    return {
        "header": decode_header(sp_body[:23]),
        "slots": [decode_slot(sp_body[o:o + SLOT_SIZE]) for o in SLOT_OFFSETS],
        "resume": decode_resume(sp_body[RESUME_OFFSET:RESUME_OFFSET + RESUME_SIZE]),
    }


def read_sp(path) -> dict:
    with open(path, "rb") as f:
        raw = f.read()
    return scratchpad_saves(raw[64:])
