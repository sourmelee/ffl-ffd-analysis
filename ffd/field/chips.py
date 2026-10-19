"""Map chips: the two tile sheets of a map, the chip records of ``capk.dat``, the per-cell flag
plane, chip animation and the lookups everything else uses.

Reference model of the original Android routines (spec ``docs/formats/maps.md`` "Chips";
HIGH: ARM, ``tools/chip_oracle.py``):

* **Two sheets.** ``LoadMapInfo`` reads two (mc id, variant) pairs; ``LoadChipImage(slot, mc,
  variant)`` loads ``mc{mc}_{variant}.dat`` into texture 0x6c + slot (``mc{mc}_0.dat`` when the
  variant file is missing; mc −1 = slot unused; the same pair again with the dirty word clear
  is kept).  A cell's tile word is a **chip id**: high byte = sheet slot (0 / 1), low byte =
  chip on that sheet (``ChipIDToImageID`` = id >> 8, ``ChipIDToInnerChipID`` = the low byte).
  The high byte is *not* a palette variant.
* **Chip records.** ``LoadChipAttribute(capk, slot, mc)`` reads ``capk.dat`` section *mc*
  (LE u32 TOC at 4 + 4·mc; BE u16 count; 7-byte records = BE u32 A + BE u24 B; 2 trailer
  bytes) into the slot's 256 records of eleven words (FieldClass+0xdaf0 → slot → chip):

  ====  ======================  ===================================================
  word  from                    meaning (consumer)
  ====  ======================  ===================================================
  0     slot << 8 | index       the chip's own id (animation base)
  1     A & 0xff                pass bits (CheckMovePass; low nibble = 4 directions)
  2     B & 0x7fffff            **flags** (see ``F_*``) unless the cell's flag plane
                                overrides them
  3     A >> 8 & 1              animated
  4     A >> 9 & 3              animation type: 0 loop, 1 ping-pong, else frame 0
  5     A >> 11 & 15            frames
  6     A >> 15 & 7             speed: index into ``field_constant.dat`` 0x91..
  7     A >> 18 & 63            terrain battle background (event 262, map flag)
  8     A >> 24 & 15            its variant (15 = the map's own)
  9     A >> 28                 minimap colour class (``field_constant`` 0xb8..)
  10    B >> 23 & 1             palette animation (no reader)
  ====  ======================  ===================================================

  The two trailer bytes go to FieldClass+0xdad0 + 0x10·slot (b0; b1 & 31; b1 >> 5 & 3;
  the count) — nothing reads them.
* **Flags.** A cell's flags = ``s_AttributeEffectToFlags[plane byte]`` when its layer has the
  flag plane (layer byte 2, the plane at +0x20) and that value is non-zero, else the chip's
  word 2; outside the map / layer they are 1.
* **Animation.** frame = FieldClass+0xc34 (field frames) / ``field_constant[0x91 + speed]``;
  loop: frame mod n; ping-pong: m − |frame mod 2m − m| with m = n − 1; the drawn chip id =
  word 0 + that.  ``GetUpdateChipIDOfPosition`` answers the animated id for animated chips,
  the cell's id otherwise, and outside the map the clear chip (FieldClass+0xdc20, layer 0
  only; animated too) or 0xfffffffe.
"""

from __future__ import annotations

import struct
from typing import Callable, List

EFFECT_TO_FLAGS = (0, 1, 2, 8, 4, 64, 128, 16, 32, 1280, 256, 512, 0, 0, 1024, 0, 2048, 4096,
                   8192)
"""``FieldClass::s_AttributeEffectToFlags`` (19 entries; a larger plane byte reads the tables
that follow it in the .so — retail value 158 gives 0)."""

#: flag bits (chip word 2 / the plane) by their consumers
F_BLOCK = 0x1          # CheckMovePass: blocked
F_OPEN = 0x2           # CheckMovePass: passable whatever the pass bits; leaving it: any side
F_LAYER0 = 0x4         # GetLayerOfPosition: a chara standing here is on layer 0
F_LAYER1 = 0x8         # … layer 1
F_DAMAGE = 0x10        # IsDamagedFloor
F_COUNTER = 0x20       # SelectedEvent / IsSelectedEvent: talk across (one cell further)
F_HIDE = 0x40          # SortIndexOfChara / DrawChara: the chara is not drawn
F_WADE = 0x100         # DrawChara: a grounded chara's lowest 16 px drawn at half alpha
F_NPC_BLOCK = 0x200    # CheckMovePass: blocked for everyone but the player
F_WATER = 0x400        # event 262: the map's water battle background
F_LAYER2 = 0x800       # GetLayerOfPosition: layer 2

CLEAR_NONE = 0xFFFFFFFE

# FieldClass offsets
FC_W, FC_H, FC_CLEAR, FC_LAYERS_N, FC_FRAME = 0xdc18, 0xdc1c, 0xdc20, 0xdc38, 0xc34
FC_SLOTS = 0xdab0          # + 0x10·slot: mc, variant, (+8), dirty
FC_TINFO = 0xdad0          # + 0x10·slot: trailer b0, b1 & 31, b1 >> 5 & 3, count
CONST_SPEED, CONST_MINI_N, CONST_MINI_RGB, CONST_MINI_CLASS = 0x91, 0xab, 0xac, 0xb8


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


class Layer:
    """A map layer as the chip routines see it (FieldClass+0xdc40 + 0x28·k)."""

    def __init__(self, tiles=False, plane1=False, plane=False, wrap_x=False, wrap_y=False,
                 tile=None, flags_plane=None):
        self.tiles, self.plane1, self.plane = tiles, plane1, plane
        self.wrap_x, self.wrap_y = wrap_x, wrap_y
        self.tile = tile            # W·H u16 chip ids (None: no data)
        self.flags_plane = flags_plane   # W·H u8 indices into the effect table


class ChipWorld:
    """The map size, layers, the clear chip, the field frame counter, the two sheet slots,
    the chip records (``records[slot][index]`` = 11 ints), the per-sheet trailer info, the
    effect table and ``field_constant.dat``."""

    def __init__(self, w, h, layers: List[Layer], clear=0, frame=0, slots=None,
                 records=None, tinfo=None, effects=EFFECT_TO_FLAGS, const=b''):
        self.w, self.h, self.layers = w, h, layers
        self.clear, self.frame = clear, frame
        self.slots = slots or [[-1, 0, 0, 0], [-1, 0, 0, 0]]
        self.records = records or [[[0] * 11 for _ in range(256)] for _ in range(2)]
        self.tinfo = tinfo or [[0, 0, 0, 0], [0, 0, 0, 0]]
        self.effects = list(effects)
        self.const = bytes(const)
        self.hooks = []

    # ------------------------------------------------------------------ cells ---
    def _in_layer(self, layer):
        return 0 <= layer < len(self.layers)

    def _cell(self, layer, x, y):
        """The tile word, as the inlined copies read it (0 without tile data)."""
        L = self.layers[layer]
        return L.tile[x + self.w * y] if L.tiles else 0

    def _plane(self, layer, x, y):
        L = self.layers[layer]
        return self.effects[L.flags_plane[x + self.w * y]] if L.plane else 0

    def rec(self, chip):
        """The record of chip id *chip* (unsigned split, as the position lookups do)."""
        chip &= 0xFFFF
        return self.records[chip >> 8][chip & 0xff]

    def const_byte(self, off):
        return self.const[off] if off < len(self.const) else 0


# ------------------------------------------------------------- loading ---
def load_chip_attribute(w: ChipWorld, capk: bytes, slot: int, mc: int) -> None:
    """FieldClass::LoadChipAttribute(capk, slot, mc)."""
    off = struct.unpack_from('<i', capk, mc * 4 + 4)[0]
    n = struct.unpack_from('>H', capk, off)[0]
    p = off + 2
    for k in range(n):
        a = struct.unpack_from('>I', capk, p)[0]
        b = int.from_bytes(capk[p + 4:p + 7], 'big')
        w.records[slot][k] = [(slot << 8) + k, a & 0xff, b & 0x7fffff, a >> 8 & 1, a >> 9 & 3,
                              a >> 11 & 15, a >> 15 & 7, a >> 18 & 63, a >> 24 & 15, a >> 28,
                              b >> 23 & 1]
        p += 7
    b0, b1 = capk[p], capk[p + 1]
    w.tinfo[slot] = [b0, b1 & 0x1f, b1 >> 5 & 3, n]


def load_chip_image(w: ChipWorld, slot: int, mc: int, variant: int,
                    exists: Callable[[str], bool]) -> None:
    """FieldClass::LoadChipImage(slot, mc, variant) — which file goes into texture 0x6c+slot."""
    s = w.slots[slot]
    if s[0] == mc and s[1] == variant and s[3] == 0:
        w.hooks.append(('print', f'chipID={slot}/{mc} paletteID={variant} recycle'))
        return
    if _s32(mc) == -1:
        w.hooks.append(('print', f'chipID={slot}/-1 not-use'))
        s[0] = -1
        return
    s[0], s[1], s[3] = mc, variant, 0
    name = f'mc{mc}_{variant}.dat'
    w.hooks.append(('isFileExist', name))
    if not exists(name):
        name = f'mc{mc}_0.dat'
    w.hooks.append(('LoadTextureFromICPFile', 0x6c + slot, name))
    w.hooks.append(('SetInterpolateFilter', 0x2600, 0x2600))
    w.hooks.append(('SetDbgTextureFilter',))


def use_chip_image_count(w: ChipWorld) -> int:
    """FieldClass::GetUseChipImageCount: the slots in use."""
    return int(w.slots[0][0] != -1) + int(w.slots[1][0] != -1)


# ------------------------------------------------------------- lookups ---
def chip_id_of_position(w: ChipWorld, layer: int, x: int, y: int) -> int:
    """FieldClass::GetChipIDOfPosition (u16; 0 outside or without tile data)."""
    if layer < 0 or x < 0 or not w._in_layer(layer) or y < 0 or x >= w.w or y >= w.h:
        return 0
    return w._cell(layer, x, y)


def chip_to_image(chip: int) -> int:
    """FieldClass::ChipIDToImageID."""
    return _s32(chip) >> 8


def chip_to_inner(chip: int) -> int:
    """FieldClass::ChipIDToInnerChipID (a byte)."""
    return chip & 0xff


def _pos_chip(w, layer, x, y):
    if layer >= 0 and x >= 0 and w._in_layer(layer) and y >= 0 and x < w.w and y < w.h:
        return w._cell(layer, x, y)
    return 0


def attr_of_position(w: ChipWorld, layer: int, x: int, y: int):
    """FieldClass::GetChipAttributeInfoOfPosition → (slot, index) of the record."""
    c = _pos_chip(w, layer, x, y)
    return c >> 8, c & 0xff


def attr_of_chip(chip: int):
    """FieldClass::GetChipAttributeInfoOfChipID → (slot, index): signed split."""
    return _s32(chip) >> 8, chip & 0xff


def _flags(w, layer, x, y):
    """The flag override and the chip of a cell, as the inlined copies compute them."""
    if layer < 0:
        return 1, 0
    if x < 0 or not w._in_layer(layer) or y < 0 or x >= w.w or y >= w.h:
        return 1, 0
    return w._plane(layer, x, y), w._cell(layer, x, y)


def floor_attribute_of_position(w: ChipWorld, layer: int, x: int, y: int) -> int:
    """FieldClass::GetFloorAttributeOfPosition: the cell's flags — the plane's value when it is
    non-zero, else the chip's word 2; 1 outside the map or the layers."""
    over, chip = _flags(w, layer, x, y)
    return over if over else w.rec(chip)[2]


def floor_attribute_of_chara(w: ChipWorld, layer: int, x: int, y: int) -> int:
    """FieldClass::GetFloorAttributeOfChara: the same for the chara's layer (+8) and cell (x +0xc,
    y +0x10)."""
    return floor_attribute_of_position(w, layer, x, y)


def field_attribute_of_position(w: ChipWorld, layer: int, x: int, y: int) -> int:
    """FieldClass::GetFieldAttributeOfPosition: the plane's flags only (1 outside, 0 without
    a plane)."""
    if layer < 0 or x < 0 or not w._in_layer(layer) or y < 0 or x >= w.w or y >= w.h:
        return 1
    return w._plane(layer, x, y)


def layer_of_position(w: ChipWorld, layer: int, x: int, y: int) -> int:
    """FieldClass::GetLayerOfPosition: the layer a chara standing on the cell is on."""
    if layer < 0:
        over, chip = 1, 0
        res = layer
    else:
        over, chip = _flags(w, layer, x, y)
        res = layer
    f = w.rec(chip)[2]
    if over:
        f = over
    if f >> 2 & 1:
        return 0
    if f >> 3 & 1:
        return 1
    if f & 0x800:
        return 2
    return res


# ------------------------------------------------------------- animation ---
def current_frame(w: ChipWorld, rec) -> int:
    """FieldClass::GetCurrentChipAnime(record): the animated chip id."""
    n = _s32(rec[5])
    speed = w.const_byte(CONST_SPEED + _s32(rec[6]))
    t = _cdiv(_s32(w.frame), speed) if speed else 0
    if rec[4] == 1:
        m = n - 1
        p = 2 * m
        q = _cdiv(t, p) if p else 0
        r = t - q * p - m
        f = m - abs(r)
    elif rec[4] == 0:
        q = _cdiv(t, n) if n else 0
        f = t - q * n
    else:
        f = 0
    return _s32(rec[0] + f)


def current_anime_of_chip(w: ChipWorld, chip: int) -> int:
    s, i = attr_of_chip(chip)
    return current_frame(w, w.records[s][i])


def current_anime_of_position(w: ChipWorld, layer, x, y) -> int:
    return current_frame(w, w.rec(_pos_chip(w, layer, x, y)))


def is_anime_of_position(w: ChipWorld, layer, x, y) -> int:
    return int(w.rec(_pos_chip(w, layer, x, y))[3] == 1)


def is_anime_of_chip(w: ChipWorld, chip) -> int:
    s, i = attr_of_chip(chip)
    return int(w.records[s][i][3] == 1)


def is_palette_anime_of_position(w: ChipWorld, layer, x, y) -> int:
    return int(w.rec(_pos_chip(w, layer, x, y))[10] == 1)


def is_palette_anime_of_chip(w: ChipWorld, chip) -> int:
    s, i = attr_of_chip(chip)
    return int(w.records[s][i][10] == 1)


def clear_chip_id(w: ChipWorld) -> int:
    """FieldClass::GetClearChipID: the chip drawn outside a non-wrapping map."""
    c = w.clear & 0xFFFFFFFF
    if c == 0:
        return CLEAR_NONE
    s, i = attr_of_chip(c)
    rec = w.records[s][i]
    if rec[3] == 1:
        return current_frame(w, rec) & 0xFFFFFFFF
    return c


def update_chip_id_of_position(w: ChipWorld, layer: int, x: int, y: int) -> int:
    """FieldClass::GetUpdateChipIDOfPosition: the chip id to draw at a cell."""
    if x < 0 or y < 0 or x >= w.w or y >= w.h:
        return clear_chip_id(w) if layer == 0 else CLEAR_NONE
    c = w._cell(layer, x, y) if w._in_layer(layer) else 0
    if w.rec(c)[3] != 1:
        return c if w._in_layer(layer) else 0
    return current_anime_of_position(w, layer, x, y) & 0xFFFFFFFF


def _cell_of_pixel(v):
    """Pixels → cells: the compiled code biases negatives by 31 and back, a floor division."""
    return v >> 5


def update_chip_id(w: ChipWorld, layer: int, x: int, y: int, px: int, py: int) -> int:
    """FieldClass::GetUpdateChipID(layer, x, y, pixel x, pixel y): the cell (x + px/32,
    y + py/32), wrapped by the layer's wrap flags."""
    cx = x + _cell_of_pixel(px)
    cy = y + _cell_of_pixel(py)
    if w._in_layer(layer):
        L = w.layers[layer]
        if L.wrap_x:
            W = w.w
            q = _cdiv(W + cx, W) if W else 0
            cx = W + cx - q * W
        if L.wrap_y:
            H = w.h
            q = _cdiv(H + cy, H) if H else 0
            cy = H + cy - q * H
    return update_chip_id_of_position(w, layer, cx, cy)


# ------------------------------------------------------------- minimap ---
def minimap_pixels(w: ChipWorld, tw: int, th: int) -> bytes:
    """FieldClass::CreateMiniMapImage: RGBA per cell of layer 0 (repeated over the texture's
    size ≥ the map's), colour = ``field_constant`` 0xac + 3·k for class k = 0xb8[chip word 9];
    colour 0 has alpha 0, the others 255."""
    n = w.const_byte(CONST_MINI_N)
    pal = [(w.const_byte(CONST_MINI_RGB + 3 * k), w.const_byte(CONST_MINI_RGB + 3 * k + 1),
            w.const_byte(CONST_MINI_RGB + 3 * k + 2), 0 if k == 0 else 255) for k in range(n)]
    W, H = max(w.w, tw), max(w.h, th)
    out = bytearray()
    for yy in range(H):
        for xx in range(W):
            chip = 0
            if w.layers and w.w >= 0 and w.h >= 0 and w.layers[0].tiles:
                y0 = yy - _cdiv(yy, w.h) * w.h if w.h else yy
                x0 = xx - _cdiv(xx, w.w) * w.w if w.w else xx
                chip = w.layers[0].tile[x0 + y0 * w.w]
            cls = w.const_byte(CONST_MINI_CLASS + w.rec(chip)[9])
            out += bytes(pal[cls]) if cls < len(pal) else bytes(4)
    return bytes(out)


def minimap_hooks(w: ChipWorld, tw: int, th: int):
    """The texture calls of CreateMiniMapImage (texture 0x6e): rebuilt at the map's size, wrap
    mode 0x2901 (repeat) on the axes layer 0 wraps, 0x812f (clamp) otherwise, then the image of
    max(map, texture) size."""
    wx = wy = 0x812f
    if w.layers:
        wx = 0x2901 if w.layers[0].wrap_x else 0x812f
        wy = 0x2901 if w.layers[0].wrap_y else 0x812f
    W, H = max(w.w, tw), max(w.h, th)
    return [('Release',), ('Initialize',), ('CreateTexture', w.w, w.h), ('SetWrapMode', wx, wy),
            ('SetImage2D', 0, 0, W, H, 0, 0)]
