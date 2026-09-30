"""Message, choice and menu ops as ``FieldClass::MoveScript`` decodes them (fx:125490;
``docs/formats/events.md`` "Dialog and menu ops").

The message / menu machinery itself (``SetMessage``, ``ScriptSentence``, the choice setup, the
menus, the script buttons) is **hooks** here: the model states exactly which calls each op
makes with which arguments, and the wait it requests in the script frame (words 11..16:
``(1, kind, value, 1, next mode, extra)`` — see ``flow_ops``).  Inputs: whether
``ScriptSentence`` returns a sentence and its flag byte +0x44, ``IsMessageActive``.

FieldClass bytes: +0x5b0 message skip mode (op 0x30), +0x5b1 show the map name (op 0x02;
``LoadMap`` restores it from +0x5b2), +0x5b4 the map-name id (op 0x02; saved at record 0x2af9),
+0xfca8 (op 0x77).

HIGH (ARM, ``tools/field_oracle.py`` family ``dialog``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM

SKIP_MODE, MAP_NAME_SHOWN, MAP_NAME_ID, TEXTBOX = 0x5b0, 0x5b1, 0x5b4, 0xfca8
MENU_WAITS = {0x16: 0x30001, 0x51: 0x30005, 0xaa: 0x30007}   # party menu, item bag, special


def _s16(op, o):
    return struct.unpack_from('>h', op, o)[0]


def _wait(frame, kind, mode, extra, value=0):
    frame[0xb], frame[0xc], frame[0xd], frame[0xe], frame[0xf], frame[0x10] = 1, kind, value, 1, mode, extra


class Dialog:
    """Inputs of the message ops and the calls they make."""

    def __init__(self, sentence=None, message_active=False):
        self.sentence = sentence            # None = ScriptSentence returns NULL, else its byte +0x44
        self.message_active = message_active
        self.hooks = []

    def call(self, *h):
        self.hooks.append(h)


def message_arg6(b7: int) -> int:
    """SetMessage's 6th argument from byte 7: 1 << (b7 / 3) | 0x10 << (b7 % 3) (shifts mod 32)."""
    q = b7 // 3
    return ((1 << (q & 31)) | (0x10 << ((b7 - 3 * q) & 31))) & 0xFFFFFFFF


def run_dialog_op(m: VM.FieldMem, op: bytes, frame: list, d: Dialog) -> None:
    code = op[0]
    if code == 0x00:                  # SetMessage [msg s16, b3, arg s16, b6, b7]
        b3, b6, b7 = op[3], op[6], op[7]
        d.call('FieldClass::SetMessage', (~(b6 >> 4)) & 1, _s16(op, 1), (~(b6 >> 3)) & 1, _s16(op, 4),
               b3 >> 1, message_arg6(b7), (b6 >> 3 & 4) | (b6 & 3), int(b3 == 0), b6 >> 2 & 1)
        if b6 >> 6 & 1:
            _wait(frame, 8, 0x20100, 1)
        return
    if code == 0x01:                  # ScriptSentence
        d.call('FieldClass::ScriptSentence')
        if d.sentence is not None and d.sentence & 1:
            _wait(frame, 9, 0x20100, 0)
        return
    if code == 0x02:                  # show the map name [set, id s16]
        if op[1]:
            m.w32(MAP_NAME_ID, _s16(op, 2))
        m.fc[MAP_NAME_SHOWN] = 1
        return
    if code == 0x30:
        m.fc[SKIP_MODE] = int(op[1] != 0)
        return
    if code == 0x31:
        m.fc[SKIP_MODE] = m.fc[MAP_NAME_SHOWN] = 0
        d.call('FieldClass::SetMessageNextMode', 0)
        return
    if code == 0x3b:                  # yes / no [msg s16, flags, no-block s16]
        msg, fl, alt = _s16(op, 1), op[3], _s16(op, 4)
        d.call('FieldClass::SetMessageYesNo', fl & 1, msg, fl >> 2 & 1)
        d.call('FieldClass::SetDivergeInfo', 0, fl >> 1 & 1, 2, fl >> 3 & 1)
        d.call('FieldClass::SetDivergeParam', 0, 0, VM._s32(frame[3] + 1))
        d.call('FieldClass::SetDivergeParam', 1, 0, alt)
        d.call('FieldClass::SetDivergeParam', 2, 0, alt)
        d.call('FieldClass::StartMessageSelect')
        d.call('GameClass::DelTrigger', -1)
        _wait(frame, 4, 0x20101, 1)
        return
    if code == 0x3c:                  # choice [flags, n, n × (s16, s16)]
        fl, n = op[1], op[2]
        d.call('FieldClass::SetMessageDiverge', fl & 1)
        d.call('FieldClass::SetDivergeInfo', 1, 0, n, fl >> 1 & 1)
        for i in range(n):
            d.call('FieldClass::SetDivergeParam', i, _s16(op, 3 + 4 * i), _s16(op, 5 + 4 * i))
        d.call('FieldClass::SetDivergeParam', n, -1, VM._s32(frame[3] + 1))
        d.call('FieldClass::StartMessageSelect')
        d.call('GameClass::DelTrigger', -1)
        _wait(frame, 5, 0x20101, 1)
        return
    if code == 0x76:                  # help dialog [flag, a, b]
        d.call('MenuClass::SetHelpDialog', op[2], op[3], int(op[1] != 0))
        _wait(frame, 0x14, 0x30004, 1)
        return
    if code == 0x6c:                  # name input [a s16, b s16, c, d]
        d.call('FieldClass::SetMenuNameInput', _s16(op, 1), _s16(op, 3), op[5], op[6])
        _wait(frame, 0x14, 0x30003, 1)
        return
    if code in MENU_WAITS:
        _wait(frame, 0x14, MENU_WAITS[code], 1)
        return
    if code == 0x54:                  # wait for the battle: mode only
        frame[0xe], frame[0xf], frame[0x10] = 1, 0x100000, 1
        return
    if code == 0x77:
        m.w32(TEXTBOX, 0)
        if op[1]:
            _wait(frame, 0x17, 0x60000, 1)
        else:
            _wait(frame, 0x16, 0x20100, 1)
        return
    if code == 0x78:                  # wait while a message is shown
        if d.message_active:
            if op[1]:
                _wait(frame, 0x17, 0x60001, 1)
            else:
                _wait(frame, 8, 0x20100, 1)
        return
    if code == 0xa0:                  # script button [id, bank, msg s16, x, y, w, h s16, b13, b14]
        d.call('FieldClass::GetMessageData', op[2], _s16(op, 3))
        d.call('FieldClass::AddScriptButton', op[1], ('msg', op[2], _s16(op, 3)), _s16(op, 5), _s16(op, 7),
               _s16(op, 9), _s16(op, 0xb), int(op[0xd] != 0), int(op[0xe] != 0))
        return
    if code == 0xa1:
        d.call('FieldClass::RemoveScriptButton', op[1])
        return
    raise NotImplementedError(f'dialog op 0x{code:02x}')
