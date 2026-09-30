"""Talking to an event: ``FieldClass::SelectedEvent`` (fx:104204) and its lookups.

When the player confirms, ``SelectedEvent(player chara)`` picks the cell in front of it:

1. **target cell** = player cell + ``s_MoveDirToMoves[facing]`` (facing = chara word 0x17,
   +0x5c), on the player's layer;
2. **counter tiles**: the cell's flags are the attribute plane's effect flags
   (``s_AttributeEffectToFlags[attribute byte]``) when the layer has that plane, else the chip's
   flags (``capk`` record word at +8 for chip id = the layer's tile word: set = high byte,
   chip = low byte); outside the map / layer, flags = 1. When **flag bit 5** (0x20, a counter)
   is set the cell one step further is used, wrapped by the layer's wrap flags;
3. ``GetAppearEventDataOfPosition(layer, x, y)``: the **first map event** (index order) whose
   area holds the cell on that layer and whose appear block holds — a chara event occupies the
   1×1 cell its chara is moving to (``GetAfterPosition``, packed x | y << 8 | layer << 20),
   any other event its header rect (+2..+5, layer +0x2e);
4. found → trigger ``event_select`` (0x1e, the event's id) — the start signal of boot 1;
5. then, when that event's chara has flag bit 0 and not flag 0x100, it **turns to face the
   player**: chara +0x64 ← +0x60, +0x60 ← the direction toward the player: dx = player x − chara
   x, dy = player y − chara y; dx = 0 or (dy ≠ 0 and |dx| ≤ |dy|) → (dy ≥ 0 ? 1 : 0), else
   (dx ≥ 0 ? 3 : 2).

``IsSelectedEvent(chara, dir)`` (fx:103830, the "can talk" test) uses the same cell rule and
returns whether an appearing event with a chara is there.

The tables ``s_MoveDirToMoves`` and ``s_AttributeEffectToFlags`` (19 entries) are inputs.
HIGH (ARM, ``tools/event_oracle.py`` family ``select``).
"""

from __future__ import annotations

from . import scheduler as S

PLAYER_FACING = 0x5c
CH_FACE, CH_FACE_OLD = 0x60, 0x64


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


class MapGrid:
    """What SelectedEvent reads of the map: size, layers (dicts with 'tiles' (bool),
    'attr' (bool), 'wrap_x', 'wrap_y', 'tile_words' list, 'attr_bytes' list), chip flags
    {(set, chip): u32} and the attribute effect table."""

    def __init__(self, w, h, layers, chip_flags, effect_flags):
        self.w, self.h, self.layers = w, h, layers
        self.chip_flags, self.effect_flags = chip_flags, effect_flags

    def cell_flags(self, layer, x, y):
        attr, chip = 1, 0
        if layer >= 0 and x >= 0 and layer < len(self.layers) and y >= 0 and x < self.w and y < self.h:
            L = self.layers[layer]
            i = x + self.w * y
            attr = self.effect_flags[L['attr_bytes'][i]] if L['attr'] else 0
            chip = L['tile_words'][i] if L['tiles'] else 0
        flags = self.chip_flags.get((chip >> 8, chip & 0xff), 0)
        return attr if attr != 0 else flags

    def step(self, layer, v, d, axis):
        if 0 <= layer < len(self.layers) and self.layers[layer]['wrap_x' if axis == 0 else 'wrap_y']:
            n = self.w if axis == 0 else self.h
            s = v + d + n
            return s - (_cdiv(s, n) if n else 0) * n
        return v + d


def target_cell(grid, dirs, layer, x, y, d):
    dx, dy = dirs[d], dirs[8 + d]
    tx, ty = x + dx, y + dy
    if grid.cell_flags(layer, tx, ty) >> 5 & 1:
        if 0 <= layer < len(grid.layers):
            tx = grid.step(layer, tx, dx, 0) if grid.layers[layer]['wrap_x'] else tx + dx
            ty = grid.step(layer, ty, dy, 1) if grid.layers[layer]['wrap_y'] else ty + dy
        else:
            tx, ty = tx + dx, ty + dy
    return tx, ty


def appear_event_at(sched, layer, x, y, after_position, hooks):
    """GetAppearEventDataOfPosition over the map events."""
    for e in sched.events[:sched.n_map]:
        h = e.header
        if h[7] == 0:
            a = sched.chara_of(e.id)
            p = after_position(e.id if a is not None else None)
            hooks.append(('FieldClass::GetAfterPosition', e.id if a is not None else None))
            el, ex, ey, w, hh = p >> 20 & 0xf, p & 0xff, p >> 8 & 0xff, 1, 1
        else:
            el, ex, ey, w, hh = h[0x2e], h[2], h[3], h[4], h[5]
        if ey <= y and ex <= x and (el & 0xf) == layer and x < ex + w and y < ey + hh \
                and sched.check_appear(h):
            return e
    return None


def selected_event(sched, grid, dirs, player, after_position, hooks):
    """SelectedEvent(player chara at FieldClass offset *player*)."""
    m = sched.m
    layer, x, y = (_s32(m.r32(player + o)) for o in (8, 0xc, 0x10))
    d = _s32(m.r32(player + PLAYER_FACING))
    tx, ty = target_cell(grid, dirs, layer, x, y, d)
    e = appear_event_at(sched, layer, tx, ty, after_position, hooks)
    if e is None:
        return None
    sched.add_trigger(0x1e, e.id)
    a = sched.chara_of(e.id)
    if a is None:
        return e
    flags = m.r32(a + S.CH_FLAGS)
    if not flags & 1:
        return e
    dx = x - _s32(m.r32(a + 0xc))
    dy = y - _s32(m.r32(a + 0x10))
    if dx == 0 or (dy != 0 and abs(dx) <= abs(dy)):
        face = 1 if dy >= 0 else 0
    else:
        face = 3 if dx >= 0 else 2
    if flags >> 8 & 1:
        return e
    old = m.r32(a + CH_FACE)
    m.w32(a + CH_FACE, face)
    m.w32(a + CH_FACE_OLD, old)
    return e
