"""The scheduler-relevant parts of two corridor ops, and the op dispatcher the whole-event
runs use.

* **0x41 MapChange** ``[0x41, mask, map, layer, x, y, dir (s16)]`` — operands through
  ``ReadScriptVariableParamsOfShort`` (mask bits 0..4 → bank-2 variables), then
  ``SetMapChangeSelect`` = ``SetMapChange(0, map, layer, x, y, dir, reload=false,
  wipe=false)``: FieldClass+0xc50..+0xc60 = the five operands, +0xc64 = 0,
  ``GameClass::ModeChange(3)`` unless ``GameClass::ModeCheck(3)``, next field mode
  0x10000 (``init_select``, param 0).  No frame request: the scheduler sees the pending
  scene change and leaves the event (its record is not pushed back — the map load that
  follows re-initialises every stack).  Byte FC+0xfc22 = 1 when FC+0xfc21 was set; +0xfc21 = 0.
* **0x55 MovePlayer** ``[0x55, mask, map, layer, x, y, dir]`` — FieldClass+0xdc10 (the
  current map id) = map; ``SetCharaPosition(player, layer, x, y, dir)``; then a wait of kind
  0x14 (``menu_pause_end``) with next field mode 0x30006 (``menu_pause_clear``) and the
  *extra* flag set, so even a parallel event switches the mode.

HIGH for what the scheduler observes (ARM, ``tools/event_oracle.py``); the chara side of 0x55
(``SetCharaPosition``) is Astra's.
"""

from __future__ import annotations

import struct

from . import vm_vars as VM
from . import vm_ops as VO
from . import flow_ops as FL

MAP_CHANGE = 0xc50            # five words + reload flag at +0xc64
CUR_MAP = 0xdc10
FC21, FC22 = 0xfc21, 0xfc22
VM_CODES = (0x03, 0x04, 0x06, 0x3f, 0x40, 0x5e, 0x6b, 0x6e, 0x70)
FLOW_CODES = (0x57, 0x66, 0x67, 0x32, 0x2a, 0x2b, 0x2c, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39,
              0x3a, 0x75)
CODES = VM_CODES + FLOW_CODES + (0x3d, 0x41, 0x55)


def _params(m, op, n):
    VO._clear_work(m)
    return VO._params_short(m, op, 1, n)


def set_map_change(sched, kind, mapid, layer, x, y, d, reload=False):
    m = sched.m
    for k, v in enumerate((mapid, layer, x, y, d, int(reload))):
        m.w32(MAP_CHANGE + 4 * k, v)
    sched.hooks.append(('GameClass::ModeChange', 3))
    m.prints += 3
    sched.set_next_mode(0x10000 + kind, 0)


def run_op(sched, op: bytes, frame: list, gcw: dict, rand=None):
    """One command as MoveScript runs it, for the op families the whole-event oracle uses.
    Hooks go to ``sched.hooks``; ``gcw`` = GameClass words (vm ops)."""
    m, code = sched.m, op[0]
    if code in VM_CODES:
        VO.run_vm_op(m, op, frame, gcw, rand=rand)
    elif code == 0x3d:
        t = VM.script_if(m, op, rand=rand)
        if t is not None:
            frame[4], frame[5], frame[6] = 0, 0, t
    elif code in FLOW_CODES:
        hooks = []
        FL.run_flow_op(m, op, frame, hooks, sched.event_index)
        sched.hooks.extend(h for h in hooks if h[0] != 'FieldClass::EventIDToIndex')
    elif code == 0x41:
        v = _params(m, op, 5)
        set_map_change(sched, 0, *v)
        if m.fc[FC21]:
            m.fc[FC22] = 1
        m.fc[FC21] = 0
    elif code == 0x55:
        v = _params(m, op, 5)
        m.w32(CUR_MAP, v[0])
        sched.hooks.append(('FieldClass::SetCharaPosition',) + tuple(v[1:4]))
        frame[11], frame[12], frame[13] = 1, 0x14, 0
        frame[14], frame[15], frame[16] = 1, 0x30006, 1
    else:
        raise NotImplementedError(f'op 0x{code:02x} in a whole-event run')
