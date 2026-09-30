"""The map header as the engine loads it: ``FieldClass::LoadMapInfo`` + ``LoadEncountData``.

Reference model (``fx:106315`` / ``fx:106570``; spec ``docs/formats/maps.md`` "Android map
chunk"). ``LoadMap`` calls ``LoadMapInfo(buffer + 4, 0)`` — the buffer's first word is the
event-data offset. The stream is read with ``GameClass::RomRead*`` (big-endian; booleans are
"byte ≠ 0"). The result is the FieldClass state it writes:

====================  ==========================================================
FC byte +0x5b2        show the map name (the header copy ``LoadMap`` restores to +0x5b1)
FC +0x5b4             map-name id (s16)
FC +0xdc18 / +0xdc1c  width / height (s16)
FC +0xdc20            clear chip id (s16)
FC +0xdc24            clear colour: the BE u32 AARRGGBB → ``GetColor`` (0xRRGGBBAA)
FC +0xdc5c, +0xaec    field BGM, battle BGM (header copies of +0xdc58 / +0xae8)
FC +0xad8, +0xae0     battle background, water background
FC +0xadc, +0xae4     two more header bytes (read by GetReferenceMap 0.7 / 0.8)
FC +0xad4             encounter ratio (copy of +0xad0)
FC +0xdc38 / +0xdc40  layer count / layer records (0x28 bytes each, below)
FC +0xdc48..+0xdc54   default spot: layer u8, x s16, y s16, direction u8
FC byte +0xdaf8       far layer present; then two bytes, LoadFar(id, parameter)
FC byte +0xdb48       BG-layer animation; +0xdb4c / +0xdb50 bytes, +0xdb54 / +0xdb58 s16
FC +0xdc2c            overhead threshold
FC bytes +0xdc30 / +0xdc31 / +0xdc32   three header booleans (GetReferenceMap type 1 reads
                      the first two); FC +0xdc28 = 0; bytes +0xdc33..+0xdc36 = 00 00 00 01
FC +0xac0 / +0xac8    encounter areas: count, 6 words each (below)
====================  ==========================================================

**Layer record** (FC+0xdc40 + 0x28·l): byte 0 has tiles, byte 2 has the attribute plane,
byte 1 has a second plane, word +8 and word +0xc two header bytes, **byte 3 wraps x, byte 4
wraps y** (``ToMoveCellX/Y``, ``CheckMovePass``), +0x10 the tile words (w·h·2 bytes, stored
as read), +0x18 the second plane (w·h), +0x20 the attribute plane (w·h; ``SelectedEvent`` and
the floor checks map its bytes through ``s_AttributeEffectToFlags``). The header stores the 7
bytes of every layer first (order: tiles, attribute, second, +8, +0xc, wrap x, wrap y), then
the planes of each layer that has tiles (tiles, second, attribute).

**Encounter area** (7 bytes → 6 words): s16 set id, rate, then x, y, w, h bytes stored as the
**inclusive rectangle** x1 = min(x, W−1), y1 = min(y, H−1), x2 = min(max(x1 + w − 1, 0), W−1),
y2 = min(max(y1 + h − 1, 0), H−1).

The chip images, far layer and BG animation are hooks (``LoadChipImage(slot, s8 id, variant)``,
``LoadFar(id, parameter)``, ``LoadBGLayerAnime(+0xdb4c, +0xdb50)`` — the decompile drops the second
argument; the machine code passes it).  HIGH (ARM, ``tools/event_oracle.py`` family
``mapinfo``; every retail map header replayed by ``event_oracle.py retail-headers``).
"""

from __future__ import annotations

import struct


class Rom:
    def __init__(self, buf, pos=0):
        self.b, self.p = bytes(buf), pos

    def u8(self):
        v = self.b[self.p]; self.p += 1
        return v

    def s8(self):
        v = self.u8()
        return v - 0x100 if v & 0x80 else v

    def flag(self):
        return int(self.u8() != 0)

    def s16(self):
        v = struct.unpack_from('>h', self.b, self.p)[0]; self.p += 2
        return v

    def u32(self):
        v = struct.unpack_from('>I', self.b, self.p)[0]; self.p += 4
        return v

    def raw(self, n):
        v = self.b[self.p:self.p + n]; self.p += n
        return v


def _color(argb):
    return ((argb >> 16 & 0xff) << 24 | (argb >> 8 & 0xff) << 16 | (argb & 0xff) << 8 | argb >> 24) & 0xFFFFFFFF


def load_map_info(buf: bytes, pos: int = 0) -> dict:
    """LoadMapInfo(buf, pos): returns {'words': {fc offset: u32}, 'bytes': {fc offset: u8},
    'layers': [...], 'areas': [[6 ints]...], 'hooks': [...], 'end': stream position}."""
    r = Rom(buf, pos)
    w, b, hooks = {}, {}, []
    r.u8()
    b[0x5b2] = r.flag()
    w[0x5b4] = r.s16()
    w[0xdc18] = W = r.s16()
    w[0xdc1c] = H = r.s16()
    w[0xdc20] = r.s16()
    w[0xdc24] = _color(r.u32())
    for off in (0xdc5c, 0xaec, 0xad8, 0xae0, 0xadc, 0xae4, 0xad4):
        w[off] = r.u8()
    n = r.u8()
    w[0xdc38] = n
    layers = []
    for _ in range(n):
        tiles, attr, second = r.flag(), r.flag(), r.flag()
        a, c = r.u8(), r.u8()
        wx, wy = r.flag(), r.flag()
        layers.append({'tiles': tiles, 'second': second, 'attr': attr, 'w8': a, 'wc': c,
                       'wrap_x': wx, 'wrap_y': wy, 'tile_data': None, 'second_data': None,
                       'attr_data': None})
    for L in layers:
        if L['tiles']:
            L['tile_data'] = r.raw(W * H * 2)
            if L['second']:
                L['second_data'] = r.raw(W * H)
            if L['attr']:
                L['attr_data'] = r.raw(W * H)
    w[0xdc48] = r.u8()
    w[0xdc4c] = r.s16()
    w[0xdc50] = r.s16()
    w[0xdc54] = r.u8()
    for slot in (0, 1):
        mc = r.s8()
        hooks.append(('FieldClass::LoadChipImage', slot, mc, r.u8()))
    b[0xdaf8] = r.flag()
    far, far2 = r.u8(), r.u8()
    if b[0xdaf8]:
        hooks.append(('FieldClass::LoadFar', far, far2))
    b[0xdb48] = r.flag()
    w[0xdb4c] = r.u8()
    w[0xdb50] = r.u8()
    w[0xdb54] = r.s16()
    w[0xdb58] = r.s16()
    if b[0xdb48]:
        hooks.append(('FieldClass::LoadBGLayerAnime', w[0xdb4c], w[0xdb50]))
    w[0xdc2c] = r.u8()
    b[0xdc30] = r.flag()
    b[0xdc31] = r.flag()
    flag32 = r.flag()
    w[0xdc28] = 0
    for k, v in enumerate((0, 0, 0, 1)):
        b[0xdc33 + k] = v
    b[0xdc32] = flag32
    count = r.u8()
    areas = []
    base = r.p
    for k in range(count):
        o = base + 7 * k
        sid = struct.unpack_from('>h', r.b, o)[0]
        rate, x, y, ww, hh = r.b[o + 2:o + 7]
        x1 = min(max(x, 0), W - 1)
        y1 = min(max(y, 0), H - 1)
        x2 = min(max(ww + x1 - 1, 0), W - 1)
        y2 = min(max(hh + y1 - 1, 0), H - 1)
        areas.append([sid, rate, x1, y1, x2, y2])
    w[0xac0] = count
    r.p += 7 * count
    return {'words': w, 'bytes': b, 'layers': layers, 'areas': areas, 'hooks': hooks, 'end': r.p}
