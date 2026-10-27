"""Script-flow, wait, screen and audio ops as ``FieldClass::MoveScript`` decodes them
(fx:125490; ``docs/formats/events.md`` "Flow, wait and audio ops").

The **script frame** (``MoveScript``'s second argument, an int array) carries the requests:

* words 4..6 — a jump / end: (1, block, 0) jump (ops 0x3f / 0x40, ``vm_ops``), (4, 0, 0) end;
* words 7..10 — a call: (1, event index, script, 0);
* words 11..16 — a wait: (1, kind, value, 1, next field mode, 0), next mode 0x20100 unless
  noted.  Kinds seen here: 1 trigger (op 0x32, value = the trigger id), 2 event (0x67, value
  = s32), 3 fade (0x2a), 0xb BGM fade (0x34, value = frames), 0xc background colour (0x2b),
  0xe screen shake (0x2c).

Op 0x96 ``SetScreenFilter`` [kind, colour u32, strength f32, b10, b11, w12, l14, f18] (22
bytes in all 664 retail uses) writes FC+0xdb88 kind, +0xdb8c colour, +0xdb90 strength (what
``DrawScreenFilter`` draws, ``screen_draw``), then +0xdb94 / +0xdb95 = b10 / b11 ≠ 0, +0xdb98 =
w12 ≠ 0, +0xdb9c = l14, +0xdba0 = f18 — written, never read (``MoveScreenFilter`` is empty;
retail always 0, 0, 30, 255, 0.5).

Deep calls are hooks: ``FieldClass::SetFade``, ``ScriptShake``, ``EventIDToIndex`` (an input
map), the ``SoundCtrlClass`` requests.

HIGH (ARM, ``tools/field_oracle.py`` family ``flow``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM

BGM_NOW, SHAKE_STATE, BG_COLOR, BG_FRAMES = 0xdc58, 0xdaa0, 0x38, 0x3c
BYTE_AE8, BYTE_AD0 = 0xae8, 0xad0
NEXT_MODE = 0x20100
#: op 0x96 SetScreenFilter: kind, colour 0xRRGGBBAA, strength (f32) — what DrawScreenFilter
#: reads — then two flag bytes, a flag word, a word and a float nothing reads
FILTER_KIND, FILTER_COLOUR, FILTER_STRENGTH = 0xdb88, 0xdb8c, 0xdb90
FILTER_FLAGS, FILTER_FLAG2, FILTER_WORD, FILTER_FLOAT = 0xdb94, 0xdb98, 0xdb9c, 0xdba0
FC_WORDS = (BG_COLOR, BG_FRAMES, BYTE_AD0, BYTE_AE8, SHAKE_STATE, BGM_NOW, FILTER_KIND,
            FILTER_COLOUR, FILTER_STRENGTH, FILTER_FLAGS, FILTER_FLAG2, FILTER_WORD, FILTER_FLOAT)


def _s16(op, o):
    return struct.unpack_from('>h', op, o)[0]


def _bank2(m, k):
    return VM._s32(m.r32(VM.VAR_BASE[2][0] + 4 * k))


def get_color(r, g, b, a):
    """GameClass::GetColor → 0xRRGGBBAA."""
    return (r << 24 | g << 16 | b << 8 | a) & 0xFFFFFFFF


def _wait(frame, kind, value=0, mode=NEXT_MODE):
    frame[0xb], frame[0xc], frame[0xd], frame[0xe], frame[0xf], frame[0x10] = 1, kind, value, 1, mode, 0


def run_flow_op(m: VM.FieldMem, op: bytes, frame: list, hooks: list, event_index=lambda e: -1) -> None:
    code = op[0]
    if code == 0x57:                                    # ScriptEnd
        frame[4], frame[5], frame[6] = 4, 0, 0
        return
    if code == 0x66:                                    # CallEvent [_, mask, event s16, script s16]
        for k in range(10):
            m.w32(VM.WORK + 4 * k, 0)
        mask = op[2]
        vals = []
        for j in range(2):
            v = _s16(op, 3 + 2 * j)
            vals.append(_bank2(m, v) if mask >> j & 1 else v)
            m.w32(VM.WORK + 4 * j, vals[-1])
        hooks.append(('FieldClass::EventIDToIndex', vals[0]))
        frame[9], frame[10], frame[7], frame[8] = vals[1], 0, 1, event_index(vals[0])
        return
    if code == 0x67:                                    # wait for event
        _wait(frame, 2, struct.unpack_from('>i', op, 1)[0])
        return
    if code == 0x32:                                    # wait for trigger
        _wait(frame, 1, _s16(op, 1))
        return
    if code == 0x2a:                                    # SetFade [a, b, r, g, b, a, frames s16, wait]
        color = get_color(op[3], op[4], op[5], op[6])
        hooks.append(('FieldClass::SetFade', op[1], op[2], color, _s16(op, 7)))
        if op[9]:
            _wait(frame, 3)
        return
    if code == 0x2b:                                    # background colour [r, g, b, frames s8]
        m.w32(BG_COLOR, get_color(op[1], op[2], op[3], 0xff))
        m.w32(BG_FRAMES, (op[4] - 0x100 if op[4] & 0x80 else op[4]) * 2)
        _wait(frame, 0xc)
        return
    if code == 0x2c:                                    # ScriptShake, wait if it asks
        hooks.append(('FieldClass::ScriptShake',))
        if VM._s32(m.r32(SHAKE_STATE)) == 1:
            _wait(frame, 0xe)
        return
    if code == 0x34:                                    # BGM fade [kind, wait, frames s16]
        n = _s16(op, 3)
        hooks.append(('SoundCtrlClass::BGMFadeSet', op[1], n))
        if op[2]:
            _wait(frame, 0xb, n)
        return
    if code in (0x35, 0x36, 0x75):                      # [indirect, id s16]
        v = _s16(op, 2)
        if op[1]:
            v = _bank2(m, v)
        if code == 0x75:
            hooks.append(('SoundCtrlClass::ReserveJINGLE', v))
        elif code == 0x36:
            hooks.append(('SoundCtrlClass::ReserveSE', v))
        elif v < 100:
            hooks.append(('SoundCtrlClass::ReserveBGM', v, 0))
            m.w32(BGM_NOW, v)
        return
    if code == 0x37:
        m.w32(BGM_NOW, 0)
        hooks.append(('SoundCtrlClass::ReserveBGM', 0, 0))
        return
    if code == 0x38:
        hooks.append(('SoundCtrlClass::ReserveSE', 0))
        return
    if code == 0x39:
        m.w32(BYTE_AE8, op[1])
        return
    if code == 0x3a:
        m.w32(BYTE_AD0, op[1])
        return
    if code == 0x96:                                    # SetScreenFilter (22-byte block)
        u32 = lambda o: struct.unpack_from('>I', op, o)[0]   # noqa: E731  GetBuffToLong / Float
        m.w32(FILTER_KIND, op[1])
        m.w32(FILTER_COLOUR, u32(2))
        m.w32(FILTER_STRENGTH, u32(6))
        m.fc[FILTER_FLAGS] = int(op[10] != 0)
        m.fc[FILTER_FLAGS + 1] = int(op[11] != 0)
        m.w32(FILTER_FLAG2, int(_s16(op, 12) != 0))
        m.w32(FILTER_WORD, u32(14))
        m.w32(FILTER_FLOAT, u32(18))
        return
    raise NotImplementedError(f'flow op 0x{code:02x}')
