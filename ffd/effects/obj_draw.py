"""How effect objects are drawn: ``FieldClass::DrawEffect`` → ``BattleClass::ObjCtrlWorkDraw`` →
``MtxObjManager::Draw`` → ``MtxObjCtrl::Draw``.

Reference model (spec ``docs/formats/effects.md`` "Drawing effect objects"; HIGH: ARM,
``tools/fieldview_oracle.py`` family ``objdraw``).

* ``FieldClass::DrawEffect(gfx)`` = ``BattleClass::ObjCtrlWorkDraw`` of the GameClass's battle
  object (GC+0x44d80), which draws the object manager ``GetObjManager()`` = GC+0x17460: its
  objects are a linked list (head at +0, next at object +8); each with byte +0x19 set is
  drawn.
* ``MtxObjCtrl::Draw``: the object's ``MtxAnmCtrl`` lives at +0x70.  With no afterimages
  (+0x174 & 3 = 0) it is drawn as it is.  With k = 1..3 afterimages it is drawn k + 1 times at
  x + 0, 12, 24, 36 (y, z unchanged): the first copy with alpha (A · 0x5858b0) >> 23 (≈ 0.69 A),
  copy i ≥ 1 with A >> 2 & 0x3f when the object's counter (+0x1b0) mod (k + 1) = i, else
  A >> 1 & 0x7f; every copy takes its rotation from +0x54 (into the controller's +0x74).  The
  position and colour are put back afterwards; the rotation keeps +0x54.
"""

from __future__ import annotations

import struct
from typing import List, Optional

from ffd.effects.keyframe import f32

OBJ_SIZE, OBJ_NEXT, OBJ_SHOWN, OBJ_ROT, OBJ_CTRL, OBJ_TRAILS, OBJ_COUNTER = \
    0x1b8, 0x8, 0x19, 0x54, 0x70, 0x174, 0x1b0
C_POS, C_COLOUR, C_ROT = 0x48, 0x64, 0x74
#: the controller byte ranges a check compares after the draw: all but the texture list
#: (+0x28 pointer, +0x30 count) and the data object (+0xa0, its record pointer)
CTRL_WORDS = ((0x00, 0x28), (0x34, 0xa0))
GC_OBJ_MANAGER, GC_BATTLE = 0x17460, 0x44d80


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class EffectObject:
    """An ``MtxObjCtrl``: its words (*raw*, 0x1b8 bytes; the controller bytes at +0x70 are
    ``ctrl.c``) and its ``MtxAnmCtrl`` model (``ffd.field.chara_draw.Ctrl``)."""

    def __init__(self, raw: bytes, ctrl):
        self.raw = bytearray(raw)
        self.ctrl = ctrl

    def i32(self, off):
        return struct.unpack_from('<i', self.raw, off)[0]


def draw_object(o: EffectObject, g) -> None:
    """``MtxObjCtrl::Draw(gfx)``."""
    ct = o.ctrl
    k = o.i32(OBJ_TRAILS) & 3
    if k == 0:
        ct.draw(g)
        return
    saved = bytes(ct.c[C_POS:C_POS + 12])
    x = struct.unpack_from('<f', ct.c, C_POS)[0]
    c = struct.unpack_from('<I', ct.c, C_COLOUR)[0]
    rgb, a = c & 0xFFFFFF00, c & 0xff
    quarter, half = c >> 2 & 0x3f, c >> 1 & 0x7f
    rot = o.raw[OBJ_ROT:OBJ_ROT + 4]
    n, counter = k + 1, o.i32(OBJ_COUNTER)
    from ffd.field.screen import sdiv
    phase = _s32(counter - _s32(sdiv(counter, n) * n))
    for i, dx in enumerate((0.0, 12.0, 24.0, 36.0)[:n]):
        ct.c[C_POS:C_POS + 12] = struct.pack('<f', f32(x + dx)) + saved[4:]
        alpha = (a * 0x5858b0) >> 23 if i == 0 else (quarter if phase == i else half)
        struct.pack_into('<I', ct.c, C_COLOUR, rgb | alpha)
        ct.c[C_ROT:C_ROT + 4] = rot
        ct.draw(g)
    ct.c[C_POS:C_POS + 12] = saved
    struct.pack_into('<I', ct.c, C_COLOUR, c)
    ct.c[C_ROT:C_ROT + 4] = rot


def draw_objects(objs: List[Optional[EffectObject]], g) -> None:
    """``MtxObjManager::Draw`` over the list in order (``FieldClass::DrawEffect``)."""
    for o in objs:
        if o.raw[OBJ_SHOWN]:
            draw_object(o, g)
