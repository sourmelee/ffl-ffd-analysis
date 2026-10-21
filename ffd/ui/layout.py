"""``layout.dat``: the element table of the original menus (``GameClass::DrawLayoutData``).

Big-endian.  ``u16 count`` then 14-byte records; readers refuse indices >= count (the retail file
carries 558 records for a count of 467).  Each record places one element -- a message string, a
texture rectangle, a window, a runtime string or number, an animation, a cursor, status icons, an
item -- relative to the caller's origin, anchored by the flags.  Spec:
``docs/development/menus_ui_survey.md`` ("layout.dat").  ``GameClass::GetLayoutDataParam`` (the
touch layer's reader, ``ffd.menus.help.layout_param``) sign-extends every 16-bit field, x too.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import List, Tuple

RECORD_SIZE = 14

KINDS = {
    1: "message string",
    2: "texture rectangle",
    3: "window",
    4: "runtime string slot",
    5: "member string",
    6: "animation slot",
    7: "play time",
    8: "number",
    9: "layout cursor",
    10: "status icons",
    11: "item",
    12: "system counter",
    13: "fixed picture",
}

H_CENTRE, H_RIGHT = 2, 4
V_MIDDLE, V_BOTTOM = 0x10, 0x20
F_MULTILINE = 0x40


@dataclass(frozen=True)
class LayoutRecord:
    index: int
    kind: int
    param: int
    x: int          # u16
    y: int          # s16
    u: int
    v: int
    w: int
    h: int
    flags: int

    def origin(self, ox: int = 0, oy: int = 0) -> Tuple[int, int]:
        """Where ``DrawLayoutData`` draws the element for a caller origin (ox, oy)."""
        x = self.x + ox
        if self.flags & 7 == H_RIGHT:
            x += self.w
        elif self.flags & 7 == H_CENTRE:
            x += self.w >> 1
        y = self.y + oy
        if self.flags & 0x38 == V_BOTTOM:
            y += self.h
        elif self.flags & 0x38 == V_MIDDLE:
            y += self.h >> 1
        return x, y

    @property
    def align(self) -> int:
        """The alignment passed to the string drawers (flags & 0x3f)."""
        return self.flags & 0x3F

    @property
    def drawable(self) -> bool:
        return 1 <= self.kind <= 13


@dataclass
class Layout:
    count: int
    records: List[LayoutRecord]           # every record in the file, including those past count

    def get(self, i: int) -> LayoutRecord:
        """A record the game can draw (``0 <= i < count``)."""
        if not 0 <= i < self.count:
            raise IndexError(f"layout record {i} outside 0..{self.count - 1}")
        return self.records[i]

    @property
    def active(self) -> List[LayoutRecord]:
        return self.records[:self.count]

    @property
    def unused(self) -> List[LayoutRecord]:
        return self.records[self.count:]


def parse_layout(data: bytes) -> Layout:
    if len(data) < 2:
        raise ValueError("layout.dat too short")
    count = struct.unpack_from(">H", data, 0)[0]
    recs = []
    for i in range((len(data) - 2) // RECORD_SIZE):
        o = 2 + RECORD_SIZE * i
        kind, param, x, y, u, v, w, h, flags = struct.unpack_from(">BHHhBBHHB", data, o)
        recs.append(LayoutRecord(i, kind, param, x, y, u, v, w, h, flags))
    return Layout(count, recs)
