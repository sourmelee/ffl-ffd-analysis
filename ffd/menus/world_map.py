"""The World Map screen, Android FFD: event op 0xaa -> field mode 0x30007 -> ``MenuInit(0x10)``.

Reference model from the decompile (``docs/formats/world_map.md``), not yet ARM-verified:

* ``MenuClass::SetWorldMapParam`` (c:176009): one 0x20-byte record per appearing local event
  whose header byte 0x2f is not 0.
* ``MenuClass::CreateWorldMapPlaceList`` (c:195306): the Town (kind 2) or Dungeon (kind 3)
  list, sorted by ``record | order << 8``.
* ``MenuClass::ExecWorldMap`` (c:182475): list event 2 centres a place, ``MoveValue`` eases the
  view, zoom is clamped to 1.0..3.5.
* ``MenuClass::DrawWorldMap`` (c:193701): where a cell lands in the 384 x 384 view.

Floats are binary32 (:func:`ffd.effects.keyframe.f32`), as on the device.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Callable, List, Optional, Sequence, Tuple

from ffd.effects.keyframe import f32

VIEW = 384.0
TABS = {0: 2, 1: 3}            # tab -> place kind (0x1ea "Town", 0x1eb "Dungeon")
BUTTONS = ((0x184, 2, 0x7E, 0x28, 0x1EA), (0x202, 2, 0x7E, 0x28, 0x1EB))
WINDOW = (0x184, 0x2C, 0xFC, 0x124)
LIST = (388, 44, 216, 292)
BACK_BUTTON = (0x200, 0x158, 0x80, 0x28, 0x1B8)
PLAYER_ICON = 0xA5
VEHICLE_ICONS = (-1, 167, 166, -1, -1)   # DAT 0x41a0a0; only vehicles 1 and 2 are drawn


@dataclass
class Place:
    """A ``SetWorldMapParam`` record (MenuClass+0xc40 + 0x20·i)."""
    kind: int          # +0x04 header byte 0x2f
    message: int       # +0x08 header word 0x30 (story message, GetMessageData(0, id))
    x: int             # +0x0c GetEventPosition cell
    y: int             # +0x10
    width: int = 1     # +0x14 header byte 4 for an area event, else 1
    height: int = 1    # +0x18 header byte 5 for an area event, else 1
    order: int = 0     # +0x1c header word 0x32 & 0xffff


def _f32_neighbours(v: float) -> Tuple[float, float]:
    bits = struct.unpack('<I', struct.pack('<f', v))[0]
    def at(b):
        return struct.unpack('<f', struct.pack('<I', b & 0xFFFFFFFF))[0]
    step = 1 if v >= 0 else -1
    return at(bits - step), at(bits + step)


def fmaf(a: float, b: float, c: float) -> float:
    """ARM64 ``fmadd`` in binary32: a·b + c rounded once (ties to even)."""
    exact = Fraction(a) * Fraction(b) + Fraction(c)
    guess = f32(float(exact))
    if math.isinf(guess):
        return guess
    best = guess
    for cand in _f32_neighbours(guess):
        if math.isinf(cand):
            continue
        d_best, d_cand = abs(Fraction(best) - exact), abs(Fraction(cand) - exact)
        if d_cand < d_best or (d_cand == d_best and
                               struct.unpack('<I', struct.pack('<f', cand))[0] % 2 == 0):
            best = cand
    return best


def _word(header: Sequence[int], at: int) -> int:
    v = header[at] << 8 | header[at + 1]
    return v - 0x10000 if v & 0x8000 else v


def places(headers: Sequence[Sequence[int]], appears: Callable[[int], bool],
           chara_cell: Callable[[int], Tuple[int, int]]) -> List[Place]:
    """``SetWorldMapParam`` over the local events (FieldClass+0xf3d8) in order.

    *appears(i)* is ``CheckEventAppear``; *chara_cell(i)* is the after-position of event *i*'s
    chara, used when header byte 7 is 0 (a chara event)."""
    out = []
    for i, h in enumerate(headers):
        if not appears(i) or not h[0x2F]:
            continue
        if h[7]:
            x, y, w, hh = h[2], h[3], h[4], h[5]
        else:
            cx, cy = chara_cell(i)
            x, y, w, hh = cx & 0xFF, cy & 0xFF, 1, 1
        out.append(Place(h[0x2F], _word(h, 0x30), x, y, w, hh, _word(h, 0x32) & 0xFFFF))
    return out


def place_list(records: Sequence[Place], tab: int) -> List[int]:
    """``CreateWorldMapPlaceList(tab)``: the record indices of the tab's kind, in list order.

    Keys ``record | order << 8`` go to GameClass+0x185c0; the record index makes them unique,
    so ``QuickSort`` gives ascending order. At most 256 entries (the stack array)."""
    kind = TABS.get(tab, -1)
    keys = [i | p.order << 8 for i, p in enumerate(records) if p.kind == kind][:256]
    return [k & 0xFF for k in sorted(keys)]


def move_value(cur: float, target: float, step: float) -> float:
    """``MoveValue(float, float, float)``: one step of |step| toward *target*, landing on it."""
    d = f32(target - cur)
    s = abs(step)
    if s <= abs(d):
        if d >= 0.0:
            return f32(s + cur) if d > 0.0 else target
        return f32(cur - s)
    return target


@dataclass
class WorldMap:
    """The MenuClass fields of mode 0x10. ``InitWorldMap``: view 0, zoom 1.0."""
    records: List[Place]
    map_size: Tuple[int, int]               # +0xc50 / +0xc54 = FieldClass+0xdc18 (cells)
    texture: Tuple[int, int] = (512, 512)   # texture 0xb (sys_etc_img0_0) width, height
    tab: int = 0                            # +0xc48
    view: List[float] = field(default_factory=lambda: [0.0, 0.0])    # +0xc58
    zoom: List[float] = field(default_factory=lambda: [1.0, 1.0])    # +0xc60
    target: List[float] = field(default_factory=lambda: [0.0, 0.0])  # +0xc68

    def scale(self, axis: int) -> float:
        return f32(f32(VIEW / float(self.texture[axis])) * self.zoom[axis])

    def step_cells(self, axis: int) -> float:
        return f32(float(self.texture[axis] - 0x24) / float(self.map_size[axis]))

    def point(self, x: int, y: int) -> Tuple[float, float]:
        """DrawWorldMap's position of a cell in the 384 x 384 view (the marks' top left).
        Fused multiply-adds as in ExecWorldMap (not yet checked against DrawWorldMap)."""
        return tuple(fmaf(self.scale(a), fmaf(self.step_cells(a), float(c), 18.0), self.view[a])
                     for a, c in ((0, x), (1, y)))

    def low(self, axis: int) -> float:
        return f32(f32(-f32(self.zoom[axis] * 384.0)) - -384.0)

    def center(self, record: int) -> None:
        """List event 2: the target that puts the place at the view's centre (192, 192)."""
        p = self.records[record]
        for a, c in ((0, p.x), (1, p.y)):
            # ARM: fmadd(fw, cell, 18), then fmadd(that, scale, view) (worldmap_oracle).
            at = fmaf(fmaf(self.step_cells(a), float(c), 18.0), self.scale(a), self.view[a])
            t = f32(f32(192.0 - at) + self.view[a])
            self.target[a] = min(0.0, max(t, self.low(a)))

    def ease(self) -> None:
        """The end of ``ExecWorldMap``: clamp zoom and target, then step the view."""
        self.zoom = [max(1.0, min(z, 3.5)) for z in self.zoom]
        self.target = [min(0.0, max(self.target[a], self.low(a))) for a in (0, 1)]
        if self.target[0] != self.view[0]:
            step = max(8.0, min(f32(abs(f32(self.target[0] - self.view[0])) * 0.25), 32.0))
            self.view[0] = move_value(self.view[0], self.target[0], f32(step * self.zoom[0]))
        if self.target[1] != self.view[1]:
            # The original measures the vertical step from the horizontal target (+0xc68).
            step = max(8.0, min(f32(abs(f32(self.target[0] - self.view[1])) * 0.25), 32.0))
            self.view[1] = move_value(self.view[1], self.target[1], f32(step * self.zoom[1]))
        self.view = [min(0.0, max(self.view[a], self.low(a))) for a in (0, 1)]

    def highlight_blinks(self, frame: int) -> bool:
        """The highlighted place's filled frame shows while ``(frame / 8) % 4 < 3``."""
        return (frame // 8) % 4 < 3


def vehicles(const: Sequence[int], flag: Callable[[int], bool],
             shown_cell: Callable[[int], Optional[Tuple[int, int]]]) -> List[Tuple[int, int, int]]:
    """DrawWorldMap's vehicle icons: (icon, x, y) for vehicles 1 and 2 whose enable byte
    (0x128 + i), flag 0:[0x126 + i] and shown chara (event 0x127 + i) hold."""
    out = []
    for i in (1, 2):
        if not const[0x128 + i] or not flag(const[0x126] + i):
            continue
        cell = shown_cell(const[0x127] + i)
        if cell is not None:
            out.append((VEHICLE_ICONS[i], cell[0], cell[1]))
    return out
