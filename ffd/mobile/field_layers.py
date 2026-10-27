"""FFL Mobile's 2D field: the two tile layers, their scrolling and the ring buffers they are
drawn through (``i.method_342``..``method_364`` and the layer part of ``i.method_180``).

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the
jar under the JVM oracle, ``tools/mobile_screen_oracle.py`` part ``layers``).  ``i`` =
decompile ``class_10``.

**Scrolling** (``field_345``, 24 ints; per layer L = 0, 1): [L] / [2 + L] the camera x / y,
[4 + L] / [6 + L] last frame's, [8 + L] / [10 + L] the auto-scroll speed (4.12 px a frame, op
0x2e), [12 + L] / [14 + L] its accumulator, [16 + L] / [18 + L] last frame's drawn scroll,
[20 + L] / [22 + L] the drawn scroll.  The camera of a layer follows its mode (map header
flags & 0xb0 / 0xc0 → ``field_344``): bit 1 the camera chara (``field_327[field_332]``, its
pixel position [21] / [22], plus [13] / [14] with map flag 0x1000) less (120, 160), bit 4 that
clamped to the map, 0 the map's middle, bit 2 halved (half-speed parallax).  The drawn scroll
= camera − the shake offset (shake target bit 0) + the auto-scroll accumulator >> 12, wrapped
by the map size (in pixels) while auto-scrolling.

**The dirty cells** (``field_349``: 2 × 21 rows × 16 columns, −1 = clean): while the refresh
counter ``field_348`` is > 0 every cell is recomputed, else only the columns / rows the drawn
scroll moved across this frame (rounded out to whole cells), plus every animated cell whose
picture changes this frame (``field_319`` / const[144 + speed]) and — off the map — the outside
chip when it animates or is flagged (record [10]).  A cell's value: the chip id at (col + x / 16,
row + y / 16) (floored; wrapped with map flags 0x1000000 / 0x4000000 << L), its animation
frame when the chip animates (record [3] = 1: [0] + frame, [4] 0 looping / 1 ping-pong over
[5] frames), outside the map the outside chip (layer 0) or −2 (a hole).

**The draw** (``method_364``): each dirty cell is redrawn into its layer's 256 × 336 ring
buffer at ((col·16 + x / 16·16) mod 256, (row·16 + y / 16·16) mod 336): −2 a 16 × 16 fill in
the layer's colour (layer 0 the map background ``field_355``, layer 1 magenta), a chip of a
loaded sheet the fill then the chip (``drawImage`` of sheet image 59 + id >> 8, the
16 × 16 cell (id & 255) % 16, / 16).  Then the buffer's colour key is set to const[3..5] and
four wrap-around regions of it are queued (priority 0 for layer 0, 3 for layer 1; both 0 with
map flag 4), and the refresh counter counts down.
"""

from __future__ import annotations

from typing import List, Optional, Sequence

from ffd.mobile import draw_queue as DQ
from ffd.mobile.field_screen import JavaNull, jdiv, jmod, s32

ROWS, COLS, RING_W, RING_H = 21, 16, 256, 336
MODE_MASK = (0xB0, 0xC0)                      # field_343
MODES = (0, 1, 2, 3, 1, 0, 0, 0, 0, 4, 2, 6, 4)   # field_344
MAGENTA = -65281                              # 0xffff00ff


class LayerWorld:
    """What the layers read: map size, header flags (``field_356``), the two cell planes
    (``field_346``, chip ids), the chip records (``field_339[sheet][chip]``: [0] base, [3]
    animated, [4] mode, [5] frames, [6] speed, [10] flagged), the outside chip
    (``field_354``), the background colour (``field_355``), field_constant, the frame count
    (``field_319``), the loaded sheets (``field_336[s][0] ≠ −1`` and image slot 59 + s)."""

    def __init__(self, w, h, flags, cells, records, outside=0, clear=0, const=b"", frame=0,
                 sheets=(0, 1), slot_exists=lambda slot: True):
        self.slot_exists = slot_exists
        self.w, self.h, self.flags = w, h, flags
        self.cells: List[Optional[Sequence[int]]] = list(cells)
        self.records = records
        self.outside, self.clear, self.const, self.frame = outside, clear, const, frame
        self.sheets = set(sheets)

    def flag(self, bit: int) -> bool:
        return bool(self.flags & bit)


# --------------------------------------------------------------------- cells ---
def in_map(wd: LayerWorld, L, x, y) -> bool:          # method_208
    return 0 <= L < 2 and 0 <= x < wd.w and 0 <= y < wd.h


def chip_at(wd: LayerWorld, L, x, y) -> int:          # method_354
    if not in_map(wd, L, x, y) or not wd.flag(1 << L):
        return 0
    if wd.cells[L] is None:
        raise JavaNull(f"cell plane {L}")
    return wd.cells[L][y * wd.w + x] & 0xFFFF


def record(wd: LayerWorld, chip: int):                # method_267
    return wd.records[chip >> 8][chip & 0xFF]


def _speed(wd: LayerWorld, rec) -> int:
    return wd.const[144 + rec[6]]


def anim_chip(wd: LayerWorld, rec) -> int:            # method_359
    n, sp = rec[5], _speed(wd, rec)
    k = 0
    if rec[4] == 0:
        k = jmod(jdiv(wd.frame, sp), n)
    elif rec[4] == 1:
        m = n - 1
        k = jmod(jdiv(wd.frame, sp), s32(m << 1))
        k = s32(m - abs(k - m))
    return s32(rec[0] + k)


def anim_changes(wd: LayerWorld, rec) -> bool:        # method_363
    sp = _speed(wd, rec)
    return jdiv(max(wd.frame - 1, 0), sp) != jdiv(wd.frame, sp)


def outside_value(wd: LayerWorld) -> int:             # method_351
    if wd.outside == 0:
        return -2
    rec = record(wd, wd.outside)
    return anim_chip(wd, rec) if rec[3] == 1 else wd.outside


def col_of(wd: LayerWorld, L, sx, col) -> int:        # method_352
    v = s32(jdiv(s32(sx - 15) if sx < 0 else sx, 16) + col)
    return jmod(s32(v + wd.w), wd.w) if wd.flag(0x1000000 << L) else v


def row_of(wd: LayerWorld, L, sy, row) -> int:        # method_353
    v = s32(jdiv(s32(sy - 15) if sy < 0 else sy, 16) + row)
    return jmod(s32(v + wd.h), wd.h) if wd.flag(0x4000000 << L) else v


def value(wd: LayerWorld, L, x, y) -> int:            # method_350
    if 0 <= x < wd.w and 0 <= y < wd.h:
        rec = record(wd, chip_at(wd, L, x, y))
        return anim_chip(wd, record(wd, chip_at(wd, L, x, y))) if rec[3] == 1 else chip_at(wd, L, x, y)
    return outside_value(wd) if L == 0 else -2


def cell(wd: LayerWorld, L, col, row, sx, sy) -> int:  # method_349
    return value(wd, L, col_of(wd, L, sx, col), row_of(wd, L, sy, row))


# ------------------------------------------------------------------- scroll ---
def mode(wd: LayerWorld, L) -> int:                   # method_342
    return MODES[(wd.flags & MODE_MASK[L]) >> 4 & 15]


def _follow(m, cur, span, pos, half):                 # method_345
    if m == 0:
        cur = jdiv(span, 2)
    if m & 1:
        cur = s32(pos - half)
    elif m & 4:
        cur = min(max(s32(pos - half), 0), span) if span > 0 else jdiv(span, 2)
    if m & 2:
        cur = jdiv(cur, 2)
    return cur


def camera_x(wd: LayerWorld, sc, L, cam) -> int:      # method_343 (cam = the camera chara)
    off = cam[13] if wd.flag(0x1000) else 0
    return _follow(mode(wd, L), sc[L], s32(s32(wd.w - 15) << 4), s32(cam[21] + off), 120)


def camera_y(wd: LayerWorld, sc, L, cam) -> int:      # method_344
    off = cam[14] if wd.flag(0x1000) else 0
    return _follow(mode(wd, L), sc[L + 2], s32(s32(wd.h - 20) << 4), s32(cam[22] + off), 160)


def update_scroll(wd: LayerWorld, sc: List[int], cam, shake: Sequence[int]) -> None:
    """``method_348``."""
    for L in (0, 1):
        sc[L + 4], sc[L + 6] = sc[L], sc[L + 2]
        sc[L] = camera_x(wd, sc, L, cam)
        sc[L + 2] = camera_y(wd, sc, L, cam)
        auto = sc[L + 8] != 0 or sc[L + 10] != 0
        if auto:
            wx, wy = s32(s32(wd.w << 4) << 12), s32(s32(wd.h << 4) << 12)
            sc[L + 12] = jmod(s32(s32(sc[L + 12] + sc[L + 8]) + wx), wx)
            sc[L + 14] = jmod(s32(s32(sc[L + 14] + sc[L + 10]) + wy), wy)
        sc[L + 16], sc[L + 18] = sc[L + 20], sc[L + 22]
        x = camera_x(wd, sc, L, cam)
        if shake[2] & 1:
            x = s32(x - shake[6])
        sc[L + 20] = jmod(s32(x + (sc[L + 12] >> 12)), s32(wd.w << 4)) if auto else x
        y = camera_y(wd, sc, L, cam)
        if shake[2] & 1:
            y = s32(y - shake[7])
        sc[L + 22] = jmod(s32(y + (sc[L + 14] >> 12)), s32(wd.h << 4)) if auto else y


# ------------------------------------------------------------------- dirty ---
def _sign(v):
    return 0 if v == 0 else (-1 if v < 0 else 1)


def update_dirty(wd: LayerWorld, sc: Sequence[int], dirty: List[int], refresh: int) -> None:
    """The 2D layer part of ``method_180`` (after ``update_scroll``)."""
    for L in (0, 1):
        if not wd.flag(1 << L):
            continue
        nx, ny, px, py = sc[L + 20], sc[L + 22], sc[L + 16], sc[L + 18]
        base = L * 336
        if refresh > 0:
            for r in range(ROWS):
                for c in range(COLS):
                    dirty[base + (r << 4) + c] = cell(wd, L, c, r, nx, ny)
        else:
            for k in range(336):
                dirty[base + k] = -1
            dx, dy = s32(px - nx), s32(py - ny)
            sx, sy = _sign(dx), _sign(dy)
            cx = 0 if sx == 0 else s32(jdiv(dx, 16) + sx)
            cy = 0 if sy == 0 else s32(jdiv(dy, 16) + sy)
            c0 = cx + 16 if cx <= 0 and cx + 16 > 0 else 0
            r0 = cy + 21 if cy <= 0 and cy + 21 > 0 else 0
            c1 = min(c0 + abs(cx), 16)
            r1 = min(r0 + abs(cy), 21)
            for r in range(ROWS):
                for c in range(c0, c1):
                    dirty[base + (r << 4) + c] = cell(wd, L, c, r, nx, ny)
            for c in range(COLS):
                for r in range(r0, r1):
                    dirty[base + (r << 4) + c] = cell(wd, L, c, r, nx, ny)
        out = outside_value(wd)
        orec = record(wd, wd.outside)
        o_anim, o_flag, o_tick = orec[3] == 1, orec[10] == 1, anim_changes(wd, orec)
        for r in range(ROWS):
            for c in range(COLS):
                x, y = col_of(wd, L, nx, c), row_of(wd, L, ny, r)
                k = base + (r << 4) + c
                if not in_map(wd, L, x, y):
                    if o_anim and o_tick or o_flag:
                        dirty[k] = out
                else:
                    rec = record(wd, chip_at(wd, L, x, y))
                    if rec[3] == 1:
                        if anim_changes(wd, rec):
                            dirty[k] = anim_chip(wd, rec)
                    elif rec[10] == 1:
                        dirty[k] = chip_at(wd, L, x, y)


# -------------------------------------------------------------------- draw ---
def draw_layers(wd: LayerWorld, sc: Sequence[int], dirty: Sequence[int], refresh: int,
                rec: DQ.Recorder, q: DQ.DrawQueue) -> int:
    """``method_364``: the dirty cells into the ring buffers (``buf0`` / ``buf1``), the colour
    key, the four wrap-around regions queued; returns the refresh counter after."""
    for L in (0, 1):
        if not wd.flag(1 << L):
            continue
        x, y = sc[L + 20], sc[L + 22]
        ox = jdiv(jmod(s32(x + 256), 256), 16) << 4
        oy = jdiv(jmod(s32(y + 336), 336), 16) << 4
        buf = f"buf{L}"
        colour = wd.clear if L == 0 else MAGENTA
        for r in range(ROWS):
            for c in range(COLS):
                v = dirty[L * 336 + (r << 4) + c]
                if v == -1:
                    continue
                bx = jmod(s32((c << 4) + ox), 256)
                by = jmod(s32((r << 4) + oy), 336)
                if v == -2:
                    rec.add(buf, "setColor", DQ.set_color_of(colour))
                    rec.add(buf, "fillRect", bx, by, 16, 16)
                    continue
                sheet = v >> 8
                if not 0 <= sheet < 2:
                    raise IndexError(f"sheet {sheet} (field_336 has 2)")
                if sheet not in wd.sheets or not wd.slot_exists(sheet + 59):
                    continue
                v &= 0xFF
                rec.add(buf, "setColor", DQ.set_color_of(colour))
                rec.add(buf, "fillRect", bx, by, 16, 16)
                rec.draw_image(buf, f"slot{sheet + 59}", bx, by, v % 16 << 4, v // 16 << 4, 16, 16)
        sx, sy = jmod(s32(x + 256), 256), jmod(s32(y + 336), 336)
        key = DQ.argb(wd.const[3], wd.const[4], wd.const[5], 255)
        rec.add(buf, "setTransparentColor", DQ.set_color_of(key))
        rec.add(buf, "setTransparentEnabled", True)
        prio = 0 if wd.flag(4) else L * 3
        regions = ((0, 0, sx, sy, 256 - sx, 336 - sy), (0, 336 - sy, sx, 0, 256 - sx, sy),
                   (256 - sx, 336 - sy, 0, 0, sx, sy), (256 - sx, 0, 0, sy, sx, 336 - sy))
        for on, rg in zip((True, sy > 0, sy > 0 and sx > 0, sx > 0), regions):
            if on:
                q.buffer_region(L, *rg, prio)
    return refresh - 1 if refresh > 0 else refresh


__all__ = ["LayerWorld", "cell", "update_scroll", "update_dirty", "draw_layers", "camera_x",
           "camera_y", "mode", "value", "outside_value", "anim_chip", "anim_changes"]
