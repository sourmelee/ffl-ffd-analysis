"""Event ops that change the party: money, items, HP / MP, conditions, full heal.

Reference model of the ``FieldClass::MoveScript`` cases (``fx:N`` = line of the decompile;
spec ``docs/formats/events.md`` "Party-state ops"):

* **0x07 AddMoney** (6 bytes) fx:125675 — [indirect u8][amount s32 BE]; indirect → bank-2
  variable *amount*; ``GameClass::AddMoney(amount)`` (``ffd.shops``).
* **0x08 AddItem** (6 bytes) fx:125683 — [mask][item s16][count s16] through
  ``ReadScriptVariableParamsOfShort`` (mask bit n → operand n from bank 2); the script work
  area FC+0xf46c.. is zeroed (10 words) and receives the two operands;
  ``GameClass::AddItem(item, count)``.
* **0x10 SetMemberHP / 0x11 SetMemberMP** (5 bytes) fx:125844 — [flags][chara u8][value s16]:
  bit0 every party slot 0..7, bit1 absolute (else relative), bit2 chara from bank 2, bit3
  value from bank 2.  One member: slot = ``GetMemberPosition(chara)`` (the first of the 8 party
  slots holding that character id; −1 when none → no member), then ``SetMemberHp`` /
  ``SetMemberMp``.  HP: not for Stone; min(max(v, 1 unless KO), max HP); KO cleared when HP > 0.
  MP: not for Stone / KO; min(max(v, 0), max MP).
* **0x12 SetMemberCondition** (5 bytes) fx:125901 — [flags][chara u8][mask s16, sign-extended
  to 32 bits]: bit0 every slot, bit1 chara from bank 2, bit2 set (else clear), bit3 **repair**:
  afterwards a member without Stone / KO whose HP is 0 gets 1; one with Stone or KO loses
  status bits 0x223d (status &= 0xffffdfc2) and a KO one gets HP 0.
* **0x13 FullHeal** (2 bytes) fx:125942 — [chara s8]; −1 = every slot: status &= 0xffffdf02
  (keeps bit1 and bits 8..12, 14.. — clears poison, bits 2..7 incl. Stone / KO, bit13), HP 0 → 1,
  then HP = min(9999, max HP) and MP = min(999, max MP).

HIGH (ARM, ``tools/field_oracle.py`` family ``op``).
"""

from __future__ import annotations

import struct

from .hazards import Member, set_member_hp
from .vm_vars import FieldMem, VAR_BASE, WORK

PARTY_SLOTS = 8


def _s32(v):
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def _bank2(m: FieldMem, k: int) -> int:
    return _s32(m.r32(VAR_BASE[2][0] + 4 * k))


def read_params_short(m: FieldMem, op: bytes, off: int, n: int):
    """FieldClass::ReadScriptVariableParamsOfShort: mask byte at ``off``, n BE s16 operands."""
    mask = op[off]
    out = []
    for j in range(n):
        v = struct.unpack_from('>h', op, off + 1 + 2 * j)[0]
        out.append(_bank2(m, v) if mask >> (j & 31) & 1 else v)
    return out


def member_position(party_ids, chara: int) -> int:
    """FieldClass::GetMemberPosition."""
    if chara == -1:
        return -1
    for s in range(PARTY_SLOTS):
        if _s32(party_ids[s]) == chara:
            return s
    return -1


def set_member_mp(mb: Member, value: int, absolute: bool) -> None:
    """FieldClass::SetMemberMp."""
    if mb is None or (mb.status & 0xFF) & 0xc0:
        return
    v = value if absolute else _s32(mb.mp + value)
    mb.mp = min(max(v, 0), mb.max_mp)


def set_member_condition(mb: Member, mask: int, on: bool, repair: bool) -> None:
    """FieldClass::SetMemberCondition."""
    if mb is None:
        return
    st = (mb.status | mask) if on else (mb.status & ~mask)
    st &= 0xFFFFFFFF
    mb.status = st
    if repair:
        if st & 0xc0 == 0:
            if mb.hp == 0:
                mb.hp = 1
        else:
            mb.status = st & 0xffffdfc2
            if st >> 7 & 1:
                mb.hp = 0


def run_op(m: FieldMem, op: bytes, party, party_ids, hooks: list) -> None:
    """One party-state op (``party`` = 8 slots of Member or None)."""
    code = op[0]

    def slot_member(chara):
        s = member_position(party_ids, chara)
        return party[s] if 0 <= s < PARTY_SLOTS else None

    if code == 0x07:
        v = struct.unpack_from('>i', op, 2)[0]
        if op[1]:
            v = _bank2(m, v)
        hooks.append(('GameClass::AddMoney', v))
    elif code == 0x08:
        for k in range(10):
            m.w32(WORK + 4 * k, 0)
        item, n = read_params_short(m, op, 1, 2)
        m.w32(WORK, item)
        m.w32(WORK + 4, n)
        hooks.append(('GameClass::AddItem', item, n))
    elif code in (0x10, 0x11):
        fl, chara = op[1], op[2]
        v = struct.unpack_from('>h', op, 3)[0]
        if fl >> 3 & 1:
            v = _bank2(m, v)
        absolute = bool(fl >> 1 & 1)
        targets = party[:PARTY_SLOTS] if fl & 1 else \
            [slot_member(_bank2(m, chara) if fl >> 2 & 1 else chara)]
        for mb in targets:
            if mb is None:
                continue
            if code == 0x10:
                set_member_hp(mb, v, absolute)
            else:
                set_member_mp(mb, v, absolute)
    elif code == 0x12:
        fl, chara = op[1], op[2]
        mask = _s32(struct.unpack_from('>h', op, 3)[0])
        on, repair = bool(fl >> 2 & 1), bool(fl >> 3 & 1)
        targets = party[:PARTY_SLOTS] if fl & 1 else \
            [slot_member(_bank2(m, chara) if fl >> 1 & 1 else chara)]
        for mb in targets:
            set_member_condition(mb, mask, on, repair)
    elif code == 0x13:
        chara = struct.unpack_from('b', op, 1)[0]
        targets = party[:PARTY_SLOTS] if chara == -1 else [slot_member(chara)]
        for mb in targets:
            if mb is None:
                continue
            mb.status &= 0xffffdf02
            if mb.hp == 0:
                mb.hp = 1
            set_member_hp(mb, 9999, True)
            set_member_mp(mb, 999, True)
    else:
        raise NotImplementedError(f'party op 0x{code:02x}')
