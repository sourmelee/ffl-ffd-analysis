"""FFL Mobile field maps exactly as the jar loads them (``i.a([I)Z``, decompile
``class_10.method_190``), plus the tileset attribute table ``capk.dat``.

Where the data lives
--------------------
* Map ``id`` -> (pack n, offset, size) from boot_data §9 (``j.method_1117``,
  :func:`ffd.mobile.tables.parse_pack_directory`); the bytes are
  ``mpk{n}.dat[offset:offset+size]`` (``j.a(I)[B``, ``class_20.method_1120``).
* Tileset ``k`` attributes: ``capk.dat`` record at ``s32(capk, 4k)``.

Map record (big-endian)
-----------------------
====== ======== ==============================================================
offset type     meaning (decompile field of ``class_10``)
====== ======== ==============================================================
0      s32      offset of the NPC section minus 4 (``4 + s32`` = NPC count byte)
4      u8       ``field_291`` (map name shown on entry)
5 / 6  s8 x2    tileset ids, layer 0 / 1 (-1 none) -> ``capk.dat`` / ``cpk``
7 / 8  u8 x2    tileset palettes
9 / 10 u8 x2    width / height (tiles)
11     s16      ``field_354`` (default BGM)
13     s32      ``field_355`` (map flags A)
17     u8       ``field_358``
18     u8       ``field_302``
19..22 u8 x4    ``field_300[layer][0/1]`` (layer scroll parameters)
23     u8       ``field_299``
24..27 u8 x4    default entry (x, y, direction, mode) when the caller passes -1
28 / 29 u8 x2   the far backdrop: template (``field_306`` index) and palette
                (flag 0x100000; key ``far``, formerly ``pal_anim``)
30     s32      ``field_356`` layer flags: bit0/1 tile layer 0/1, bit11 a 3D map
                (no paletted tile sheets loaded; its scripts switch the 3D view on,
                op 0x42), bit16/17 attribute layer 0/1, bit20 the far backdrop
                (``method_378``; ``docs/formats/mobile_graphics.md`` §9.3)
34     pstr     map name (SJIS)
..     tiles    per tile, row-major: both layers -> u24 (layer0 = v & 0xfff,
                layer1 = v >> 12 & 0xfff); one layer -> u8 or s16 by the
                number of tilesets present
..     attrs    per attribute layer: h x (w/2 + 1) bytes, two 4-bit codes each
..     triggers u8 count, then (s16 id, u8 type, u8 x, u8 y, u8 w, u8 h)
4+s32  NPCs     u8 count, then per NPC: 60-byte record, s16 command count,
                commands (u8 length + bytes; byte 0 = opcode, see
                :mod:`ffd.mobile.events`)
====== ======== ==============================================================

The NPC section is located by the explicit offset at byte 0 — the earlier
FFOracle extractor (``ffd.events.mobile``) recomputed it from the tile and
trigger sizes instead.
"""

from __future__ import annotations

from typing import Dict, Optional

from .tables import parse_pack_directory, section


def _s16(b, p):
    return int.from_bytes(b[p:p + 2], "big", signed=True)


def _s32(b, p):
    return int.from_bytes(b[p:p + 4], "big", signed=True)


def _s8(v):
    return v - 256 if v & 0x80 else v


def map_id_range(boot: bytes) -> tuple:
    """Ids ``i.a([I)Z`` accepts: s16 at 136 / 138 of boot_data §18 (the field constants,
    ``j.field_1046`` = ``i.field_437``); outside it the loader returns false."""
    c = section(boot, 18)
    return _s16(c, 136), _s16(c, 138)


def map_bytes(files: Dict[str, bytes], map_id: int, directory=None) -> Optional[bytes]:
    """``j.a(I)[B``: the raw record of map ``map_id`` (None when not in §9)."""
    d = directory if directory is not None else parse_pack_directory(files["boot_data.dat"])
    if map_id not in d:
        return None
    pack, off, size = d[map_id]
    data = files.get(f"mpk{pack}.dat")
    if data is None:
        return None
    return bytes(data[off:off + size])


def _pstr(b, p):
    n = b[p]
    return bytes(b[p + 1:p + 1 + n]).decode("cp932", errors="replace") if n else ""


def parse_map(b: bytes) -> dict:
    """The fields ``class_10.method_190`` fills from a map record (see module docstring)."""
    w, h = b[9], b[10]
    flags = _s32(b, 30)
    ts = [_s8(b[5]), _s8(b[6])]
    m = {
        "npc_offset": 4 + _s32(b, 0), "show_name": b[4] != 0, "tilesets": ts, "palettes": [b[7], b[8]],
        "w": w, "h": h, "bgm": _s16(b, 11), "flags_a": _s32(b, 13), "field_358": b[17], "field_302": b[18],
        "scroll": [[b[19], b[21]], [b[20], b[22]]], "field_299": b[23], "entry": [b[24], b[25], b[26], b[27]],
        "far": [b[28], b[29]], "pal_anim": [b[28], b[29]], "flags": flags, "name": _pstr(b, 34),
    }
    p = 35 + b[34]
    n_ts = sum(1 for t in ts if t != -1)          # method_266 (tilesets loaded)
    layers = [[0] * (w * h) if flags & (1 << k) else None for k in range(2)]
    for i in range(w * h):
        if flags & 1 and flags & 2:
            v = int.from_bytes(b[p:p + 3], "big")
            p += 3
            layers[0][i] = v & 4095
            layers[1][i] = v >> 12 & 4095
        elif flags & 3:
            k = 0 if flags & 1 else 1
            if n_ts == 1:
                layers[k][i] = b[p]
            elif n_ts == 2:
                layers[k][i] = _s16(b, p)
            p += n_ts
    m["layers"] = layers
    attrs = [None, None]
    for k in range(2):
        if flags & (65536 << k):
            n = h * (w // 2 + 1)
            attrs[k] = list(b[p:p + n])
            p += n
    m["attrs"] = attrs
    n = b[p]
    p += 1
    trig = []
    cl = lambda v, hi: min(max(v, 0), hi)        # noqa: E731
    for _ in range(n):
        tid, kind = _s16(b, p), b[p + 2]
        x, y, tw, th = b[p + 3], b[p + 4], b[p + 5], b[p + 6]
        p += 7
        x0, y0 = cl(x, w - 1), cl(y, h - 1)
        trig.append({"id": tid, "type": kind, "x0": x0, "y0": y0,
                     "x1": cl(x0 + tw - 1, w - 1), "y1": cl(y0 + th - 1, h - 1)})
    m["triggers"] = trig
    m["tile_end"] = p
    q = m["npc_offset"]
    npcs = []
    count = b[q]
    q += 1
    for _ in range(count):
        rec = bytes(b[q:q + 60])
        q += 60
        nc = _s16(b, q)
        q += 2
        cmds = []
        for _ in range(nc):
            ln = b[q]
            q += 1
            cmds.append(bytes(b[q:q + ln]))
            q += ln
        npcs.append({"record": rec, "commands": cmds})
    m["npcs"] = npcs
    m["end"] = q
    return m


def tile_attribute(m: dict, layer: int, x: int, y: int) -> int:
    """4-bit attribute code at (x, y) (``method_270``'s nibble read)."""
    a = m["attrs"][layer]
    if a is None:
        return 0
    v = a[y * (m["w"] // 2 + 1) + x // 2]
    return v >> ((x & 1) << 2) & 15


#: capk.dat per-tile record fields (decompile ``field_339[set][tile][k]``)
CAPK_FIELDS = ("id", "f1_low8", "f2_bits0_22", "f3_bit8", "f4_bits9_10", "f5_bits11_14", "f6_bits15_17",
               "f7_bits18_23", "f8_bits24_27", "f9_bits28_31", "f10_bit23")


def parse_capk(capk: bytes, tileset: int, slot: int = 0) -> dict:
    """``capk.dat`` record of ``tileset`` as ``method_190`` decodes it into ``field_339[slot]``.

    Per tile: s32 A + u24 B -> [id(=tile + slot<<8), A&0xff, B&0x7fffff,
    (A>>8)&1, (A>>9)&3, (A>>11)&15, (A>>15)&7, (A>>18)&63, (A>>24)&15,
    (A>>28) (arithmetic), B>>23]; then two trailer bytes -> ``field_338[slot]``
    = [byte0, byte1 & 31, (byte1 & 0x70) >> 5, count].
    """
    p = _s32(capk, tileset << 2)
    n = _s16(capk, p)
    p += 2
    tiles = []
    for i in range(n):
        a = _s32(capk, p)
        p += 4
        bb = int.from_bytes(capk[p:p + 3], "big")
        p += 3
        mid = (a & 261888) >> 8
        hi = (a & 268173312) >> 18
        tiles.append([i + (slot << 8), a & 0xFF, bb & 8388607, mid & 1, (mid & 6) >> 1, (mid & 120) >> 3,
                      (mid & 896) >> 7, hi & 63, (hi & 960) >> 6, (a & -268435456) >> 28, (bb & 8388608) >> 23])
    t0 = capk[p]
    t1 = capk[p + 1]
    return {"tiles": tiles, "trailer": [t0, t1 & 31, (t1 & 112) >> 5, n]}


def all_maps(files: Dict[str, bytes]) -> Dict[int, dict]:
    """Every map of a chapter scratchpad, parsed."""
    d = parse_pack_directory(files["boot_data.dat"])
    out = {}
    for mid in sorted(d):
        b = map_bytes(files, mid, d)
        if b:
            out[mid] = parse_map(b)
    return out
