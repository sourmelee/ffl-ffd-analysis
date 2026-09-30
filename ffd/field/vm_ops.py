"""The event VM's data ops as ``FieldClass::MoveScript`` decodes them (``fx:125490``).

Ops (``docs/formats/events.md`` "VM data ops"):

* **0x03 SetReferenceVariable** ``[0x03, target, mask, bank s16, idx s16, calc s16, p2 s16,
  k s16, i s32]`` — mask bits 0..5 make the six operands (bank, idx, calc, p2, k, i) indirect
  (the value names a bank-2 variable); then ``SetReferenceVariable(bank, idx, calc, target, p2,
  k, i)`` (:func:`ffd.field.vm_vars.set_reference_variable`);
* **0x04 SetReferenceFlag** ``[0x04, mask, bank, n, control]`` (three s16, mask bits 0..2);
* **0x06 script timer** ``[0x06, mode, shown, down, mask, minutes s16, seconds s16]`` —
  FieldClass byte 0 (bit 0 running, bit 1 shown, bit 2 the *down* operand, bit 3 set when mode 0
  starts a stopped timer and kept only while it is shown),
  FC+4 = the timer in ticks (15 per second: minutes·900 + seconds·15), FC+8 its sub-counter;
* **0x3f Jump** / **0x40 RandomJump** ``[0x40, n, n × s16 targets]`` — the script frame's
  words 4..6 = (1, target, 0); RandomJump draws ``GameClass::Rand(n)``;
* **0x5e DungeonReset** ``[0x5e, mask, a, d, b, c]`` → ``GameClass::DegeonReset(a, b, c, d)``
  (GameClass+0x25348 / +0x2534c / +0x25350 / +0x25354);
* **0x6b BulkSetVars** ``[0x6b, bank, n, n × (idx s16, value s32)]`` — ``SetVariable`` per pair
  for banks 0..5 (bank-5 specials as :func:`set_variable`); any other bank: nothing;
* **0x6e** ``[0x6e, value s32]`` → FC+0xf9d0;
* **0x70 app flags** ``[0x70, values s16, mask s16]`` — bits 0..10 of GameClass+0x3447c: each
  bit set in *mask* takes the bit of *values*.

Every op that reads a parameter block first clears the work area FC+0xf46c..+0xf493 (10 words)
and leaves its decoded operands there.

HIGH (ARM, ``tools/field_oracle.py`` family ``vmop``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM

TIMER_FLAGS, TIMER, TIMER_SUB = 0x0, 0x4, 0x8       # FieldClass
OP_6E = 0xf9d0                                     # FieldClass word op 0x6e sets
DUNGEON = 0x25348                                  # GameClass, 4 words
APP_FLAGS = 0x3447c                                # GameClass
WORK_WORDS = 10


def _s16(op, o):
    return struct.unpack_from('>h', op, o)[0]


def _s32(op, o):
    return struct.unpack_from('>i', op, o)[0]


def _bank2(m, k):
    return VM._s32(m.r32(VM.VAR_BASE[2][0] + 4 * k))


def _clear_work(m):
    for k in range(WORK_WORDS):
        m.w32(VM.WORK + 4 * k, 0)


def _params_short(m, op, off, n):
    """ReadScriptVariableParamsOfShort(op, off, n) into the work area."""
    mask = op[off]
    out = []
    for j in range(n):
        v = _s16(op, off + 1 + 2 * j)
        out.append(_bank2(m, v) if mask >> j & 1 else v)
    for j, v in enumerate(out):
        m.w32(VM.WORK + 4 * j, v)
    return out


def _jump(frame, target):
    frame[4], frame[5], frame[6] = 1, target, 0


def run_vm_op(m: VM.FieldMem, op: bytes, frame: list, gcw: dict, rand=None, **refs) -> None:
    """One op through MoveScript.  ``frame`` = the script frame's int words (list, modified);
    ``gcw`` = GameClass words by offset (DungeonReset, the app flags); ``rand(n)`` =
    ``GameClass::Rand``; ``refs`` go to ``GetReference`` (as :func:`set_reference_variable`)."""
    code = op[0]
    if code == 0x03:
        _clear_work(m)
        target, mask = op[1], op[2]
        vals = []
        for j, (o, n) in enumerate(((3, 2), (5, 2), (7, 2), (9, 2), (0xb, 2), (0xd, 4))):
            v = _s16(op, o) if n == 2 else _s32(op, o)
            if mask >> j & 1:
                v = _bank2(m, v)
            m.w32(VM.WORK + 4 * j, v)
            vals.append(v)
        bank, idx, calc, p2, k, i = vals
        VM.set_reference_variable(m, bank, idx, calc, target, p2, k, i, rand=rand, **refs)
        return
    if code == 0x04:
        _clear_work(m)
        bank, n, ctl = _params_short(m, op, 1, 3)
        VM.set_reference_flag(m, bank, n, ctl)
        return
    if code == 0x06:
        mode, shown, down = op[1], op[2], op[3]
        _clear_work(m)
        w = _params_short(m, op, 4, 2)
        b = m.fc[TIMER_FLAGS]
        if mode == 2:
            b |= 1
        elif mode == 1:
            b &= 0xfe
        elif mode == 0:
            if b & 1 == 0:
                nb = b | 8
                m.w32(TIMER_SUB, 0)
            else:
                nb = b | 1
            m.w32(TIMER, w[1] * 15 + w[0] * 900)
            b = nb & 0xfb | (4 if down else 0)
        if shown == 0:
            if b & 8:
                b = b & 0xf4 | 1
            b &= 0xfd
        else:
            b |= 2
        m.fc[TIMER_FLAGS] = b & 0xff
        return
    if code == 0x3f:
        _jump(frame, _s16(op, 1))
        return
    if code == 0x40:
        k = rand(op[1]) if rand else 0
        _jump(frame, _s16(op, 2 + 2 * k))
        return
    if code == 0x5e:
        _clear_work(m)
        a, d, b, c = _params_short(m, op, 1, 4)
        for j, v in enumerate((a, b, c, d)):
            gcw[DUNGEON + 4 * j] = v & 0xFFFFFFFF
        return
    if code == 0x6b:
        bank, n = VM._s32(op[1] - 0x100 if op[1] & 0x80 else op[1]), op[2]
        for e in range(n):
            idx, val = _s16(op, 3 + 6 * e), _s32(op, 5 + 6 * e)
            if 0 <= bank <= 5:
                VM.set_variable(m, bank, idx, val)
        return
    if code == 0x6e:
        m.w32(OP_6E, _s32(op, 1))
        return
    if code == 0x70:
        vals, mask = _s16(op, 1) & 0xFFFFFFFF, _s16(op, 3) & 0xFFFFFFFF
        w = gcw.get(APP_FLAGS, 0)
        for bit in range(11):
            if mask >> bit & 1:
                w = w | 1 << bit if vals >> bit & 1 else w & ~(1 << bit)
        gcw[APP_FLAGS] = w & 0xFFFFFFFF
        return
    raise NotImplementedError(f'vm op 0x{code:02x}')
