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


# ----------------------------------------------------------- party table ops ----
#: GameClass layout: the party table of side s at +0x21428 + s·0x20 (8 character ids, −1 =
#: empty; the current side at +0x21424), the 24 member records at +0x1a180 + id·0x4c4 (a
#: member's "party value" — SetPartyMember's third argument — at record +0x134), the entry
#: bits of op 0x14 at +0x2172c (3 bytes, bit = character id).
PARTY_TABLE, PARTY_SIDE, ENTRY_BITS, MEMBER_BASE, MEMBER_SIZE = 0x21428, 0x21424, 0x2172c, 0x1a180, 0x4c4


class PartyState:
    """The party table of the current side, the member records and the entry bits."""

    def __init__(self, slots, members, entry=(0, 0, 0)):
        self.slots = [_s32(v) for v in slots]          # 8 character ids of the current side
        self.members = members                          # id → Member (with .value = +0x134)
        self.entry = list(entry)
        self.prints = 0
        self.hooks = []

    def member_data(self, slot):
        """GameClass::GetPartyMemberData."""
        if 0 <= slot < PARTY_SLOTS and self.slots[slot] != -1:
            return self.members.get(self.slots[slot])
        return None

    def control_pos(self):
        """GameClass::GetControlMemberPos: the first occupied slot — **0 when the party is
        empty** (not −1)."""
        return next((s for s in range(PARTY_SLOTS) if self.slots[s] != -1), 0)

    def member_no(self, chara):
        """GameClass::GetMemberNo: the first slot holding ``chara`` (−1 none)."""
        return next((s for s in range(PARTY_SLOTS) if self.slots[s] == chara), -1)

    def empty_position(self):
        """FieldClass::GetPartyEmptyPosition."""
        return next((s for s in range(PARTY_SLOTS) if self.slots[s] == -1), -1)


def set_party_member(ps: PartyState, slot: int, chara: int, value: int) -> None:
    """FieldClass::SetPartyMember(slot, chara, value): nothing when the slot is not 0..7 or
    ``chara`` is already in the party; else the slot takes ``chara`` (−1 empties it), a real
    member's +0x134 = value, and ``SetControlMember(first occupied slot)`` when the slot is
    at or before it (presentation: the player sprite)."""
    if not (0 <= slot < PARTY_SLOTS) or member_position(ps.slots, chara) != -1:
        return
    ps.slots[slot] = chara
    if chara != -1:
        mb = ps.members.get(chara)
        if mb is not None:
            mb.value = value
    cp = ps.control_pos()
    if slot <= cp:
        ps.hooks.append(('FieldClass::SetControlMember', cp))


def party_member_away(ps: PartyState) -> None:
    """FieldClass::PartyMemberAway: when **any** party member is KO or Stone, every party
    member loses KO / Stone (``SetMemberCondition(m, 0xc0, clear)``, which also repairs:
    HP 0 → 1)."""
    ok = True
    for s in range(PARTY_SLOTS):
        mb = ps.member_data(s)
        if mb is not None and mb.status & 0xc0:
            ok = False
    if ok:
        return
    for s in range(PARTY_SLOTS):
        mb = ps.member_data(s)
        if mb is not None:
            set_member_condition(mb, 0xc0, False, True)


def run_party_op(m: FieldMem, op: bytes, ps: PartyState) -> None:
    """Ops 0x14 (entry list), 0x17 (set the whole lineup), 0x18 (add / remove one member)."""
    code = op[0]
    if code == 0x14:
        ps.entry = [0, 0, 0]
        for k in range(op[1]):
            c = op[2 + k]
            if c > 0x17:
                ps.prints += 1
            else:
                ps.entry[c >> 3] |= 1 << (c & 7)
        return
    if code == 0x17:
        for s in range(PARTY_SLOTS):
            set_party_member(ps, s, -1, 0)
        for s in range(5):
            set_party_member(ps, s, struct.unpack_from('b', op, 1 + 2 * s)[0], op[2 + 2 * s])
        party_member_away(ps)
        return
    if code == 0x18:
        fl, mask = op[1], op[2]

        def arg(bit, v):
            return _bank2(m, v) if mask >> bit & 1 else v
        for k in range(10):
            m.w32(WORK + 4 * k, 0)
        chara, on, value, slot = arg(0, op[3]), arg(1, op[4]), arg(2, op[5]), arg(3, op[6])
        for k, v in enumerate((chara, on, value, slot)):
            m.w32(WORK + 4 * k, v)
        if not fl & 1:                                  # keep the member's own +0x134
            if 0 <= (chara & 0xFFFFFFFF) < 0x18:
                mb = ps.members.get(chara)
                value = mb.value if mb is not None else 0
            else:
                ps.prints += 1
                value = 0
        if fl >> 1 & 1:                                 # the given slot …
            if not 0 <= slot < PARTY_SLOTS:
                raise NotImplementedError('op 0x18: slot outside 0..7 reads beyond the party table')
            if not fl >> 2 & 1 and ps.slots[slot] != -1:
                slot = ps.empty_position()              # … unless taken (bit2: take it anyway)
        elif member_position(ps.slots, chara) != -1:
            slot = ps.member_no(chara)                  # already in: its own slot
        else:
            slot = ps.empty_position()
        if on == 0:
            set_party_member(ps, member_position(ps.slots, chara), -1, 0)
        else:
            set_party_member(ps, slot, chara, value)
        party_member_away(ps)
        return
    raise NotImplementedError(f'party op 0x{code:02x}')


# ----------------------------------------------------------- side / bag switch ----
BAG_NO, BAG_IDS, BAG_COUNTS, BAG_STRIDE = 0x21730, 0x21734, 0x23534, 0xa00
BAG_PTRS = (0x25338, 0x25340)                           # GameClass: the bag in use's two tables
SIDES = 3


class SideState:
    """The three party tables, the party side GameClass+0x21424 and the item bag in use
    GameClass+0x21730 (with its two table pointers, kept GameClass-relative)."""

    def __init__(self, side, tables, bag, bag_ptrs=None):
        self.side = _s32(side)
        self.tables = [[_s32(v) for v in t] for t in tables]
        self.bag = _s32(bag)
        self.bag_ptrs = list(bag_ptrs) if bag_ptrs is not None else \
            [BAG_IDS + self.bag * BAG_STRIDE, BAG_COUNTS + self.bag * BAG_STRIDE]
        self.hooks = []

    def control_pos(self):
        """GameClass::GetControlMemberPos of the current side (0 when empty)."""
        if not 0 <= self.side < SIDES:
            raise NotImplementedError('party side outside 0..2: its table overlaps other GameClass data')
        t = self.tables[self.side]
        return next((s for s in range(PARTY_SLOTS) if t[s] != -1), 0)


def set_use_item_bag_no(ss: SideState, bag: int) -> None:
    """GameClass::SetUseItemBagNo: the bag number and both table pointers (no range check)."""
    ss.bag = bag
    ss.bag_ptrs = [BAG_IDS + bag * BAG_STRIDE, BAG_COUNTS + bag * BAG_STRIDE]


def run_side_op(op: bytes, ss: SideState) -> None:
    """Event op 0x71 ``[0x71, flags, side, bag]`` (``MoveScript`` fx:~126978): flags bit 0 →
    ``GameClass::SetUsePartyNumber(side)`` then ``InitControlMember`` (= ``SetControlMember(
    GetControlMemberPos())`` of the new side: the player sprite); bit 1 →
    ``SetUseItemBagNo(bag)``.  Both operands are unsigned bytes, unchecked; the other flag
    bits are ignored."""
    if op[0] != 0x71:
        raise NotImplementedError(f'side op 0x{op[0]:02x}')
    fl = op[1]
    if fl & 1:
        ss.side = op[2]
        ss.hooks.append(('FieldClass::SetControlMember', ss.control_pos()))
    if fl >> 1 & 1:
        set_use_item_bag_no(ss, op[3])
