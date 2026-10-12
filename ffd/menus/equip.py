"""Equipment rules — reference models of the original Android routines, checked
byte-for-byte by ``tools/menu_oracle.py``.

The model works on the same **GameClass image** as the field models (``World.gc``, a
bytearray; member *i* at 0x1a180 + i·0x4c4, item *n* at 0x25380 + n·0x60, the MenuClass at
0x34460) plus the two tables GameClass points at: the job table (``*(GC+0x4ddd0)``, 0x98 per
job) and the ability table (``*(GC+0x34410)``, 0x30 per ability).  The bag in use (GC+0x21730)
holds its quantities at GC+0x21734 + 0xa00·bag and its slot list at GC+0x23534 + 0xa00·bag.

``GameClass::SetMemberEquipStatus`` is :func:`ffd.battle.derive.member_equip_status` (ARM-
verified on its own); its ``SetMemberPassiveAbility`` step — which ORs the abilities' equip
types into member +0x128 and their flags into +0x12c (bit 1 two-hand grip, bit 2 dual wield,
bits 0–2 the *equip ability*) — is an input, :class:`Passive`, as in the battle oracle.

Routines (``MenuClass::`` unless noted; spec ``docs/formats/equipment.md``):

* :func:`is_equip` — ``IsEquip(item, part, chara, battle)``: may *item* go in *part*?
* :func:`is_part_equip`, :func:`is_both_hand` — slot selectable / the hand item takes both hands.
* :func:`equip`, :func:`unequip` — through the bag (``GameClass::AddItem``).
* :func:`equip_take_off_all`, :func:`is_equip_take_off_all` — *Remove all*.
* :func:`make_sort` — the equipment list of a slot and its three-pass sort.
* :func:`set_equip_strong` — *Optimal*; :func:`set_equip_strong_for_ability`.
* :func:`calc_view_atc`, :func:`set_after_equip_status`, :func:`calc_after_equip_status` —
  the stat preview.
* :func:`check_remove_ability_equip_change`, :func:`is_equip_change_ability`,
  :func:`equip_ability`, :func:`equip_ability_changed` — the equip-changing abilities.
* :func:`battle_equip_list` — the battle *Equip* command's list
  (``BattleClass::StartBattleMenuEquipChange``, decompile-read).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..battle import derive as DV
from ..battle.actor import Item, Member
from ..battle.cint import cdiv, s32

# --------------------------------------------------------------- layout ---
GC_SIZE = 0x4e000
MEMBER_BASE, MEMBER_SIZE, MEMBERS = 0x1a180, 0x4c4, 0x18
ITEMS, ITEM_SIZE, ITEM_COUNT = 0x25380, 0x60, 0x280
BAG_NO, BAG_QTY, BAG_LIST, BAG_STRIDE, BAG_SLOTS = 0x21730, 0x21734, 0x23534, 0xa00, 640
BAG_PTRS = (0x25338, 0x25340)
PARTY_NO, PARTY = 0x21424, 0x21428          # 8 member ids (-1 = empty) per side, 0x20 apart
MSG_TABLE = 0x4de00                         # *(GC+0x4de00): system-message pointers
MENU_FLAGS = 0x4deb0                        # bit 1: the Equip screen is locked to one member
RECOLLECT = 0x4deb4                         # STR..MND for Recollect (+0x12c bit 3)
BASE_SNAPSHOT = 0x21400                     # SetMemberEquipStatus: last member's base HP..MND
JOB_PTR, ABIL_PTR = 0x4ddd0, 0x34410
JOB_SIZE, ABIL_SIZE = 0x98, 0x30
JOB_TYPES, JOB_CLASS = 0x18, 0x1c
A_COST, A_STATMASK, A_FLAT, A_PCT, A_CMD, A_EQUIP = 0x10, 0x11, 0x12, 0x13, 0x16, 0x22

# the equipment list (GameClass)
L_MODE, L_COUNT, L_CURSOR, L_CURSOR2, L_TOP, L_TOP2, L_SEL = (
    0x17650, 0x17654, 0x17658, 0x1765c, 0x17660, 0x17664, 0x17668)
L_IDS, L_BITS, L_KEYS = 0x1766c, 0x1856c, 0x185c0

# member fields
M_INDEX, M_HAND, M_JOB = 0x30, 0x33, 0x34
M_EQUIP, M_LOCK = 0x4e, 0x58                # 5 × s16 (0/1 hands, 2 head, 3 body, 4 accessory)
M_LEVEL, M_HP, M_MP = 0x114, 0x118, 0x11c
M_TYPES, M_FLAGS = 0x128, 0x12c             # equip-type mask (bit t−1), ability flags
M_STATS, M_ATK, M_STR = 0x1f0, 0x20c, 0x1f8
M_SLOTS, M_ABIL = 0x302, 0x304              # set-ability count, ids

# item fields
I_TYPE, I_FLAGS, I_SORT, I_JOBS = 0x10, 0x26, 0x38, 0x5c
F_TWO_HANDED, F_GRIP, F_DUAL = 1, 2, 4      # item +0x26 bits
T_SHIELD, T_KEY = 0x10, 0x19
HEAD, BODY, ACCESSORY = (0x11, 0x12, 0x13), (0x14, 0x15, 0x16), 0x17

# MenuClass (GameClass + 0x34460)
MENU = 0x34460
MN_BAGFULL = 0x2b4                          # set when a swap found the bag full
MN_NOW, MN_AFTER = 0x308, 0x33c             # 13 ints each: the stats now / after the change
MN_ABIL_SNAPSHOT = 0x3d0                    # the equip ability when the Ability screen opened

STACK_MAX = 99
#: ``MenuClass::g_EquipSortValList`` (.so 0x319f28): the Equip screen's sort flags by
#: ``mode + 3·part`` (mode = MenuClass +0x2d4, cycled 0..2)
EQUIP_SORT_FLAGS = (0, 1, 2, 0, 1, 2, 1, 5, 2, 1, 5, 2, 1, 5, 2)
#: ``MenuClass::g_EquipStrongSortValList`` (.so 0x319fa0): Optimal's sort flags by part
STRONG_SORT_FLAGS = (0, 0, 1, 1, 1)
#: system messages (offsets into the pointer table at *(GC+0x4de00))
MSG_EQUIP_CHANGED, MSG_BAG_FULL = 0x178, 0x190
SE_OK, SE_BUZZER = 1, 3


def _u16(b, o): return struct.unpack_from('<H', b, o)[0]
def _s16(b, o): return struct.unpack_from('<h', b, o)[0]
def _u32(b, o): return struct.unpack_from('<I', b, o)[0]
def _i32(b, o): return struct.unpack_from('<i', b, o)[0]
def _w16(b, o, v): struct.pack_into('<H', b, o, v & 0xFFFF)
def _w32(b, o, v): struct.pack_into('<I', b, o, v & 0xFFFFFFFF)
def _i64(b, o): return struct.unpack_from('<q', b, o)[0]
def _w64(b, o, v): struct.pack_into('<Q', b, o, v & 0xFFFFFFFFFFFFFFFF)


def _s64(v: int) -> int:
    v &= 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v >> 63 else v


@dataclass
class Passive:
    """What ``SetMemberPassiveAbility`` gives one member (an input of the model).

    ``types`` is ORed into +0x128 (after the job's mask), ``f124`` / ``f12c`` become +0x124 /
    +0x12c, ``mods`` the modifier words +0x138 + 4·k; ``item_f12c`` stands for item-granted
    abilities (item +0x19): each equipped item id listed ORs its bits into +0x12c."""
    types: int = 0
    f124: int = 0
    f12c: int = 0
    mods: Dict[int, int] = field(default_factory=dict)
    item_f12c: Dict[int, int] = field(default_factory=dict)

    def apply(self, m: Member) -> None:
        m.set32(M_TYPES, m.u32(M_TYPES) | self.types)
        m.set32(0x124, self.f124)
        f = self.f12c
        for s in range(5):
            f |= self.item_f12c.get(m.get(M_EQUIP + 2 * s, 'i16'), 0)
        m.set32(M_FLAGS, f)
        for k, v in self.mods.items():
            m.set32(0x138 + 4 * k, v)

    def to_json(self):
        return {'types': self.types, 'f124': self.f124, 'f12c': self.f12c,
                'mods': {str(k): v for k, v in self.mods.items()},
                'item_f12c': {str(k): v for k, v in self.item_f12c.items()}}

    @classmethod
    def from_json(cls, d):
        return cls(d['types'], d['f124'], d['f12c'], {int(k): v for k, v in d['mods'].items()},
                   {int(k): v for k, v in d['item_f12c'].items()})


class World:
    """GameClass image + the job and ability tables + the members' passive abilities."""

    def __init__(self, gc=None, jobs=None, abilities=None, passive=None):
        self.gc = bytearray(gc) if gc is not None else bytearray(GC_SIZE)
        self.jobs = bytearray(jobs) if jobs is not None else bytearray(JOB_SIZE * 24)
        self.abilities = bytearray(abilities) if abilities is not None else bytearray(ABIL_SIZE * 64)
        self.passive: Dict[int, Passive] = dict(passive or {})
        self.hooks: List[tuple] = []

    @classmethod
    def wrap(cls, gc: bytearray, jobs=None, abilities=None, passive=None) -> 'World':
        """A world that edits *gc* in place (e.g. the image the field event ops work on)."""
        w = cls(None, jobs, abilities, passive)
        w.gc = gc
        return w

    def hook(self, *a):
        self.hooks.append(tuple(a))

    # ---------------------------------------------------------- members ---
    @staticmethod
    def m(chara: int) -> int:
        return MEMBER_BASE + chara * MEMBER_SIZE

    def slot(self, chara: int, part: int) -> int:
        return _s16(self.gc, self.m(chara) + M_EQUIP + 2 * part)

    def set_slot(self, chara: int, part: int, item: int) -> None:
        _w16(self.gc, self.m(chara) + M_EQUIP + 2 * part, item)

    def locked(self, chara: int, part: int) -> bool:
        return bool((_u32(self.gc, self.m(chara) + M_LOCK) >> (part & 31)) & 1)

    def mflags(self, chara: int) -> int:
        return self.gc[self.m(chara) + M_FLAGS]

    # ------------------------------------------------------------ items ---
    def itype(self, item: int) -> int:
        return self.gc[ITEMS + ITEM_SIZE * item + I_TYPE]

    def iflags(self, item: int) -> int:
        return _u16(self.gc, ITEMS + ITEM_SIZE * item + I_FLAGS)

    def ijobs(self, item: int) -> int:
        return _u32(self.gc, ITEMS + ITEM_SIZE * item + I_JOBS)

    def istat(self, item: int, k: int) -> int:
        return _s16(self.gc, ITEMS + ITEM_SIZE * item + I_SORT + 2 * k)

    def item(self, item: int) -> Optional[Item]:            # for derive.member_equip_status
        if not 0 <= item < ITEM_COUNT:
            return None
        o = ITEMS + ITEM_SIZE * item
        return Item(self.gc[o:o + ITEM_SIZE])

    def equip_class(self, chara: int) -> int:
        return self.jobs[JOB_SIZE * self.gc[self.m(chara) + M_JOB] + JOB_CLASS]

    # -------------------------------------------------------------- bag ---
    def bag(self) -> int:
        return _i32(self.gc, BAG_NO)

    def count(self, item: int) -> int:
        return _i32(self.gc, BAG_QTY + BAG_STRIDE * self.bag() + 4 * item)

    def set_count(self, item: int, n: int) -> None:
        _w32(self.gc, BAG_QTY + BAG_STRIDE * self.bag() + 4 * item, n)

    def bag_slot(self, k: int) -> int:
        return _i32(self.gc, BAG_LIST + BAG_STRIDE * self.bag() + 4 * k)

    def set_bag_slot(self, k: int, item: int) -> None:
        _w32(self.gc, BAG_LIST + BAG_STRIDE * self.bag() + 4 * k, item)

    def add_item(self, item: int, n: int) -> int:
        """GameClass::AddItem (``ffd.shops.model.add_item`` on the image): returns what did not
        fit; items of type 0x19 are never stored (returns *n*)."""
        if self.itype(item) == T_KEY:
            return n
        old = self.count(item)
        new = max(min(s32(old + n), STACK_MAX), 0)
        self.set_count(item, new)
        if new == 0:
            for k in range(BAG_SLOTS):
                if self.bag_slot(k) == item:
                    self.set_bag_slot(k, 0)
                    break
        elif old == 0:
            for k in range(BAG_SLOTS):
                if self.bag_slot(k) == 0:
                    self.set_bag_slot(k, item)
                    break
        return s32(old + n) - new

    # ------------------------------------------------------------ party ---
    def party_member(self, pos: int) -> int:
        """GameClass::GetPartyMemberID(pos) (no bounds check)."""
        return _i32(self.gc, PARTY + 0x20 * _i32(self.gc, PARTY_NO) + 4 * pos)

    def party_member_data(self, pos: int) -> Optional[int]:
        """GameClass::GetPartyMemberData(pos): the member's GameClass offset or None."""
        if not 0 <= pos < 8:
            return None
        mid = self.party_member(pos)
        return None if mid == -1 else MEMBER_BASE + mid * MEMBER_SIZE

    # ------------------------------------------------------------- menu ---
    def menu32(self, off: int) -> int:
        return _i32(self.gc, MENU + off)

    def set_menu32(self, off: int, v: int) -> None:
        _w32(self.gc, MENU + off, v)

    # ---------------------------------------------- SetMemberEquipStatus ---
    def member_equip_status(self, chara: int) -> None:
        """GameClass::SetMemberEquipStatus(member *chara*) — ffd.battle.derive."""
        o = self.m(chara)
        m = Member(self.gc[o:o + MEMBER_SIZE])
        mask = _u32(self.jobs, JOB_SIZE * m.b[M_JOB] + JOB_TYPES)
        ab = {}
        n_sel = m.get(0x310, 'i16')
        for i in range(max(0, n_sel)):
            aid = m.get(0x312 + 2 * i, 'i16')
            a = ABIL_SIZE * aid
            if 0 <= a and a + ABIL_SIZE <= len(self.abilities):
                t = self.abilities
                ab[aid] = (t[a + A_STATMASK], t[a + A_FLAT], t[a + A_PCT], t[a + A_CMD])
        rec = [_i32(self.gc, RECOLLECT + 4 * k) for k in range(5)]
        pas = self.passive.get(chara, Passive())
        DV.member_equip_status(self, m, ab, rec, mask, pas.apply)
        self.gc[o:o + MEMBER_SIZE] = m.b
        for k in range(7):                  # the base stats the % bonuses were taken from
            _w32(self.gc, BASE_SNAPSHOT + 4 * k, m.i32(0x1d4 + 4 * k))


# ============================================================ predicates ===

def is_equip(w: World, item: int, part: int, chara: int, battle: bool = False) -> int:
    """MenuClass::IsEquip(item, part, chara, battle) fx:195009.

    Item ids 1..0x27f, parts 0..4 and members 0..23 only (else a debug print and 0).  A locked
    slot (member +0x58 bit *part*) refuses everything; a hand refuses while the other hand
    holds a two-handed item (item +0x26 bit 0) or, for a member with two-hand grip (+0x12c bit
    1), a grip-able one (bit 1).  An item with a job mask (+0x5c) needs its bit (equip class
    + 1) for the member's job.  Weapons (types 1–14) go in hands: a two-handed weapon needs
    the other hand empty — outside battle a shield there, or dual wield (+0x12c bit 2), is
    also fine; without dual wield the other hand may not hold a weapon (types 1–15); with dual
    wield *in battle* a second weapon needs item bit 2.  Shields (0x10) go in a hand, not
    beside a shield; types 0x11–0x13 the head, 0x14–0x16 the body, 0x17 the accessory; other
    types nothing.  Then: job mask → yes; else member +0x128 bit (type − 1)."""
    if not 1 <= item <= 0x27f:
        w.hook('print', 'IsEquip item', item)
        return 0
    if not 0 <= part < 5:
        w.hook('print', 'IsEquip parts', part)
        return 0
    if not 0 <= chara < 0x18:
        w.hook('print', 'IsEquip chara', chara)
        return 0
    if w.locked(chara, part):
        return 0
    f12c = w.mflags(chara)
    if part < 2:
        other = w.slot(chara, part == 0)
        if other != 0:
            of = w.iflags(other)
            if of & F_TWO_HANDED or ((f12c >> 1) & 1 and (of >> 1) & 1):
                return 0
    jm = w.ijobs(item)
    cls = w.equip_class(chara) & 31
    if jm and not ((jm >> cls) >> 1) & 1:
        return 0
    t = w.itype(item)
    if 1 <= t <= 14:
        if part > 1:
            return 0
        other = w.slot(chara, part == 0)
        fl = w.iflags(item)
        dual = (f12c >> 2) & 1
        if fl & F_TWO_HANDED:
            if not battle:
                if other != 0 and not dual and w.itype(other) != T_SHIELD:
                    return 0
            elif other != 0:
                return 0
        if not dual:
            if other != 0 and 1 <= w.itype(other) <= 15:
                return 0
        elif other != 0 and battle and 1 <= w.itype(other) <= 15 and not (fl >> 2) & 1:
            return 0
    elif t == T_SHIELD:
        if part > 1:
            return 0
        other = w.slot(chara, part == 0)
        if other != 0 and w.itype(other) == T_SHIELD:
            return 0
    elif t in HEAD:
        if part != 2:
            return 0
    elif t in BODY:
        if part != 3:
            return 0
    elif t == ACCESSORY:
        if part != 4:
            return 0
    else:
        return 0
    if jm:
        return 1
    return (_u32(w.gc, w.m(chara) + M_TYPES) >> ((t - 1) & 31)) & 1


def is_part_equip(w: World, part: int, chara: int) -> int:
    """MenuClass::IsPartEquip fx:184548 — the slot can be chosen: not locked, and (hands) the
    other hand's item does not take both hands."""
    if w.locked(chara, part):
        return 0
    if 0 <= part < 2:
        other = w.slot(chara, part == 0)
        if other != 0:
            of = w.iflags(other)
            if of & F_TWO_HANDED or ((w.mflags(chara) >> 1) & 1 and (of >> 1) & 1):
                return 0
    return 1


def is_both_hand(w: World, part: int, chara: int) -> int:
    """MenuClass::IsBothHand fx:194930 — the item in hand *part* takes both hands."""
    if 0 <= part < 2:
        it = w.slot(chara, part)
        if it != 0:
            f = w.iflags(it)
            if f & F_TWO_HANDED or ((w.mflags(chara) >> 1) & 1 and (f >> 1) & 1):
                return 1
    return 0


def _takes_both(w: World, item: int, chara: int) -> bool:
    f = w.iflags(item)
    return bool(f & F_TWO_HANDED or ((w.mflags(chara) >> 1) & 1 and (f >> 1) & 1))


# ============================================================ equip / off ===

def equip(w: World, item: int, part: int, chara: int) -> int:
    """MenuClass::Equip fx:184610 → 1 when *item* is now in *part*.

    Needs ``is_equip`` and a bag quantity > 0.  An item taking both hands first returns the
    other hand's item to the bag (bag full → MenuClass +0x2b4 = 1, nothing changes, 0).  The
    item leaves the bag; the slot's old item returns to it — if that does not fit, the new item
    goes back, +0x2b4 = 1 and 0 (the other hand stays emptied)."""
    if not is_equip(w, item, part, chara):
        return 0
    if w.count(item) == 0:
        return 0
    if part < 2 and _takes_both(w, item, chara):
        other = w.slot(chara, part == 0)
        if other != 0:
            if w.add_item(other, 1) != 0:
                w.set_menu32(MN_BAGFULL, 1)
                return 0
            w.set_slot(chara, part == 0, 0)
    w.add_item(item, -1)
    old = w.slot(chara, part)
    if old != 0:
        if w.add_item(old, 1) != 0:
            w.set_menu32(MN_BAGFULL, 1)
            w.add_item(item, 1)
            return 0
        w.set_slot(chara, part, 0)
    w.set_slot(chara, part, item)
    return 1


def unequip(w: World, part: int, chara: int) -> int:
    """MenuClass::UnEquip fx:184579 → 1 when the slot's item went back to the bag (an empty
    slot, a full stack or a type-0x19 item → 0)."""
    if not 0 <= part < 5:
        w.hook('print', 'UnEquip parts', part)
        return 0
    old = w.slot(chara, part)
    if old == 0 or w.add_item(old, 1) != 0:
        return 0
    w.set_slot(chara, part, 0)
    return 1


def _takeoff_blocked(w: World, chara: int) -> bool:
    """A slot item whose stack could not take it back: 99 already (98 for the same item in
    both hands).  Slot ids are tested as signed 16-bit > 0."""
    s = [w.slot(chara, k) for k in range(5)]
    if s[0] > 0:
        c = w.count(s[0] & 0xFFFF)
        if (s[0] == s[1] and c > 97) or c > 98:
            return True
    return any(s[k] > 0 and w.count(s[k] & 0xFFFF) > 98 for k in range(1, 5))


def is_equip_take_off_all(w: World, chara: int) -> int:
    """MenuClass::IsEquipTakeOffAll fx:183615 → 1 when *Remove all* can succeed."""
    return 0 if _takeoff_blocked(w, chara) else 1


def equip_take_off_all(w: World, pos: int) -> int:
    """MenuClass::EquipTakeOffAll(party position) fx:183268 → 0 done, 1 refused (buzzer).

    The stack test uses the member named by the record's +0x30 byte; every unlocked slot
    holding an item (> 0) is emptied into the bag (``AddItem`` result ignored), then
    ``SetMemberEquipStatus``."""
    mo = w.party_member_data(pos)
    if mo is None:
        raise ValueError('EquipTakeOffAll: empty party position (the original dereferences NULL)')
    chara = struct.unpack_from('<b', w.gc, mo + M_INDEX)[0]
    if _takeoff_blocked(w, chara):
        w.hook('SE', SE_BUZZER)
        return 1
    lock = _u32(w.gc, mo + M_LOCK)
    for k in range(5):
        it = _s16(w.gc, mo + M_EQUIP + 2 * k)
        if not (lock >> k) & 1 and it > 0:
            _w16(w.gc, mo + M_EQUIP + 2 * k, 0)
            w.add_item(it, 1)
            lock = _u32(w.gc, mo + M_LOCK)
    w.member_equip_status(chara)
    return 0


# ================================================================== list ===

def _pass_key(w: World, iid: int, flags: int, pas: int) -> int:
    t = w.itype(iid)
    if pas == 0:
        k = ((flags & 1) ^ int(not 1 <= t <= 15)) << 8
        if flags & 2:
            k |= t
        return k
    if int(pas != 2) == (flags & 4) >> 2:
        a, b = w.istat(iid, 2), w.istat(iid, 3)
    else:
        a, b = w.istat(iid, 0), w.istat(iid, 1)
    return (0xffff - s32(b + a * 0x100)) & 0xFFFFFFFF


def make_sort(w: World, part: int, chara: int, with_remove: bool, flags: int) -> None:
    """MenuClass::MakeSort(part, chara, with_remove, flags) fx:184750 — the equipment list.

    GameClass+0x1766c gets every bag-slot item (in slot order) that ``is_equip`` allows —
    *after* a 0 entry ("remove") when *with_remove* — and +0x1856c bit *k* is set for each
    entry *k* (never cleared).  Then three sort passes over entries ``with_remove``..end, each
    keyed by (rank of the previous order, this pass's key, id):

    * pass 0: ``((flags & 1) ^ not weapon(1–15)) << 8``, ``| type`` with flags bit 1;
    * passes 1 and 2: ``0xffff − (s16 b + 256·s16 a)`` (high first) with (a, b) = item
      (+0x38, +0x3a) or (+0x3c, +0x3e) — pass 1 uses +0x38 unless flags bit 2, pass 2 the
      other pair.

    The 64-bit key ``rank·2³² + (s32)(key << 10) + id`` (rank: dense rank of the previous
    key ≫ 10 counted from 0, so negative previous keys share rank 0) is left at
    GameClass+0x185c0 + 8·position.  Finally +0x17650 = 5, cursor and top (+0x17658..+0x17663)
    = 0, +0x17664 = −1."""
    gc = w.gc
    n = 0
    _w32(gc, L_COUNT, 0)
    if with_remove:
        _w32(gc, L_IDS, 0)
        n = 1
        _w32(gc, L_BITS, _u32(gc, L_BITS) | 1)
    _w32(gc, L_COUNT, n)
    for k in range(BAG_SLOTS):
        iid = w.bag_slot(k)
        if iid != 0 and is_equip(w, iid, part, chara, False):
            _w32(gc, L_IDS + 4 * n, iid)
            o = L_BITS + 4 * (n >> 5)
            _w32(gc, o, _u32(gc, o) | (1 << (n & 31)))
            n += 1
            _w32(gc, L_COUNT, n)
    lo = 1 if with_remove else 0
    for pas in range(3):
        rank, last = 0, 0
        for p in range(n):
            iid = _i32(gc, L_IDS + 4 * p)
            if iid == 0:
                _w64(gc, L_KEYS + 8 * p, 0)
                continue
            hi = 0
            if pas:
                prev = _i64(gc, L_KEYS + 8 * p) >> 10
                if last < prev:
                    rank += 1
                    last = prev
                hi = (rank & 0xFFFFFFFF) << 32
            key = _pass_key(w, iid, flags, pas)
            _w64(gc, L_KEYS + 8 * p, hi + iid + s32(key << 10))
        if lo < n - 1:
            ent = sorted(((_i64(gc, L_KEYS + 8 * p), _i32(gc, L_IDS + 4 * p)) for p in range(lo, n)),
                         key=lambda e: e[0])
            for p, (k, iid) in enumerate(ent, lo):
                _w64(gc, L_KEYS + 8 * p, k)
                _w32(gc, L_IDS + 4 * p, iid)
    _w32(gc, L_MODE, 5)
    _w64(gc, L_CURSOR, 0)
    _w32(gc, L_TOP, 0)
    _w32(gc, L_TOP2, -1)


def list_ids(w: World) -> List[int]:
    n = _i32(w.gc, L_COUNT)
    return [_i32(w.gc, L_IDS + 4 * p) for p in range(max(0, n))]


# =============================================================== optimal ===

def _hands_sum(w: World, chara: int):
    n, s = 0, 0
    for h in (0, 1):
        it = w.slot(chara, h)
        if it != 0:
            n += 1
            s += w.istat(it & 0xFFFF, 0)
    return n, s


def set_equip_strong(w: World, chara: int) -> int:
    """MenuClass::SetEquipStrong(member) fx:175536 — *Optimal* → 1, or 0 when an equipped
    item's stack already holds 99 (nothing changes).

    1. Every unlocked slot returns its item to the bag; ``SetMemberEquipStatus``.
    2. Hands, the dominant hand (+0x33 == 1 → slot 1, else 0) first: each empty hand whose
       *lock bit for its pass* is clear (bit 0 for the first pass, bit 1 for the second,
       whatever slot that is) gets the head of ``make_sort(hand, flags 0)`` (weapons first,
       by +0x38 / +0x3a then +0x3c / +0x3e, high first, then lowest id).
    3. Dual wield (+0x12c bit 2) with exactly one hand filled: the hands are emptied again
       and refilled, each with the first list entry that is not two-handed; if that gives two
       items whose +0x38 sum ×3/4 (C division) is at least the single item's +0x38, they
       stay; otherwise both hands are emptied and the single item(s) re-equipped in their
       original slots.
    4. Head, body, accessory (lock bits 2–4): the head of ``make_sort(part, flags 1)``
       (armour first).
    5. ``SetMemberEquipStatus``; current HP / MP clamped to the new maxima (from the values
       before step 1)."""
    o = w.m(chara)
    gc = w.gc
    idx = struct.unpack_from('<b', gc, o + M_INDEX)[0]
    w.hook('print', 'SetEquipStrong', idx)
    hp0, mp0 = _i32(gc, o + M_HP), _i32(gc, o + M_MP)
    for k in range(5):
        it = w.slot(chara, k)
        if it != 0 and w.count(it) > 98:
            return 0

    def lock(k):
        return (_u32(gc, o + M_LOCK) >> k) & 1

    def strip(parts):
        for k in parts:
            it = w.slot(chara, k)
            if not lock(k) and it != 0:
                w.set_slot(chara, k, 0)
                w.add_item(it, 1)

    def best(part, flags, pick=None):
        make_sort(w, part, idx, False, flags)
        ids = list_ids(w)
        if pick is None:
            if ids:
                equip(w, ids[0], part, idx)
            return
        for iid in ids:
            if iid != 0 and pick(iid):
                equip(w, iid, part, idx)
                return

    strip(range(5))
    w.member_equip_status(chara)
    dominant = gc[o + M_HAND] == 1

    def hands(pick=None):
        if not lock(0):
            h = 1 if dominant else 0
            if w.slot(chara, h) == 0:
                best(h, STRONG_SORT_FLAGS[h], pick)
        if not lock(1):
            h = 0 if dominant else 1
            if w.slot(chara, h) == 0:
                best(h, STRONG_SORT_FLAGS[h], pick)

    hands()
    if (gc[o + M_FLAGS] >> 2) & 1:
        n, single = _hands_sum(w, chara)
        if n == 1:
            s0, s1 = w.slot(chara, 0), w.slot(chara, 1)
            strip((0, 1))
            hands(lambda iid: not w.iflags(iid) & F_TWO_HANDED)
            n2, pair = _hands_sum(w, chara)
            if n2 == 1 or single > cdiv(s32(pair * 3), 4):
                strip((0, 1))
                if not lock(0) and s0 != 0:
                    equip(w, s0, 0, idx)
                if not lock(1) and s1 != 0:
                    equip(w, s1, 1, idx)
    for part in (2, 3, 4):
        if not lock(part) and w.slot(chara, part) == 0:
            best(part, STRONG_SORT_FLAGS[part])
    w.member_equip_status(chara)
    _w32(gc, o + M_HP, min(hp0, _i32(gc, o + M_STATS)))
    _w32(gc, o + M_MP, min(mp0, _i32(gc, o + M_STATS + 4)))
    return 1


def set_equip_strong_for_ability(w: World, chara: int) -> bool:
    """MenuClass::SetEquipStrongForAbility(member) fx:183376 (the Ability screen after the
    member's equip ability changed): ``equip_take_off_all(MenuClass +0x38)``; done →
    ``set_equip_strong`` and dialog 0x178 (kind 0, then ``SetRemainDialog(1)``); refused →
    buzzer and dialog 0x190 (kind 2)."""
    r = equip_take_off_all(w, w.menu32(0x38))
    if r == 0:
        set_equip_strong(w, chara)
        w.hook('Dialog', MSG_EQUIP_CHANGED)
        w.hook('SetRemainDialog', 1)
        return True
    w.hook('SE', SE_BUZZER)
    w.hook('Dialog', MSG_BAG_FULL)
    return False


# =============================================================== preview ===

def calc_view_atc(m: bytes, base: int = 0) -> int:
    """GameClass::CalcViewAtc(member) fx:157543 — the attack the menus show:
    attack (+0x20c) + (level byte + 1) / 4 + STR' + 3, STR' = STR above 99 counting half."""
    s = _i32(m, base + M_STR)
    lv = s32(struct.unpack_from('<b', m, base + M_LEVEL)[0] + 1)
    if s > 99:
        s = (((s - 100) & 0xFFFFFFFF) >> 1) + 100
    return s32(_i32(m, base + M_ATK) + (s32(lv + ((lv & 0xc000) >> 14)) >> 2) + s + 3)


def set_after_equip_status(w: World, chara: int) -> None:
    """MenuClass::SetAfterEquipStatus fx:175510 — MenuClass +0x33c.. = the member's 13 stat
    words +0x1f0.. (max HP, max MP, STR, SPD, VIT, INT, MND, attack, hit, DEF, EVA, MDEF,
    MEVA) with word 7 = ``calc_view_atc``."""
    o = w.m(chara)
    for k in range(13):
        v = calc_view_atc(w.gc, o) if k == 7 else _i32(w.gc, o + M_STATS + 4 * k)
        w.set_menu32(MN_AFTER + 4 * k, v)


def calc_after_equip_status(w: World, chara: int, part: int, item: int) -> None:
    """MenuClass::CalcAfterEquipStatus(chara, part, item) fx:184676 — the preview: *item* is
    put in *part* (an item taking both hands also empties the other hand), the stats are
    computed (``SetMemberEquipStatus``) and copied as ``set_after_equip_status``, the slots are
    restored and ``SetMemberEquipStatus`` runs again.  The bag is untouched; the current HP /
    MP clamp of the first ``SetMemberEquipStatus`` stays."""
    juggled, other_part, other = False, 0, 0
    if 0 <= part < 2 and _takes_both(w, item, chara):
        other_part = int(part == 0)
        other = w.slot(chara, other_part)
        if other != 0:
            juggled = True
            w.set_slot(chara, other_part, 0)
    old = w.slot(chara, part)
    w.set_slot(chara, part, item)
    w.member_equip_status(chara)
    set_after_equip_status(w, chara)
    w.set_slot(chara, part, old)
    if juggled:
        w.set_slot(chara, other_part, other)
    w.member_equip_status(chara)


# ============================================================= abilities ===

def is_equip_change_ability(w: World, aid: int) -> bool:
    """GameClass::IsEquipChangeAbility fx:156990 — ability +0x22 & 7 (an equip ability)."""
    if aid <= 0:
        return False
    return bool(_u16(w.abilities, ABIL_SIZE * aid + A_EQUIP) & 7)


def check_remove_ability_equip_change(w: World, chara: int, slot: int, aid: int) -> int:
    """GameClass::CheckRemoveAbilityEquipChange(member, slot, ability) fx:157003 → 1 when
    setting *ability* (cost = ability +0x10 slots) at *slot* would overwrite an equip
    ability: one of the set abilities in slots slot..slot+cost−1 (within the member's slot
    count +0x302) has +0x22 & 7."""
    if slot < 0 or aid <= 0:
        return 0
    o = w.m(chara)
    cost = w.abilities[ABIL_SIZE * aid + A_COST]
    if cost == 0 or slot + cost > _s16(w.gc, o + M_SLOTS):
        return 0
    for k in range(cost):
        a = _u16(w.gc, o + M_ABIL + 2 * (slot + k))
        if s32(a << 16) >> 16 > 0 and _u16(w.abilities, ABIL_SIZE * a + A_EQUIP) & 7:
            return 1
    return 0


def equip_ability(w: World, chara: int) -> int:
    """MenuClass::set_equipAbility — the member's equip ability, +0x12c & 7."""
    return _u32(w.gc, w.m(chara) + M_FLAGS) & 7


def equip_ability_changed(w: World, chara: int) -> bool:
    """MenuClass::check_equipAbility — differs from the snapshot MenuClass +0x3d0."""
    return w.menu32(MN_ABIL_SNAPSHOT) != equip_ability(w, chara)


def event_equip_result(w: World):
    """An ``equip_result`` for :class:`ffd.field.progression_ops.Prog`: event op 0x09's
    ``MenuClass::Equip`` / ``UnEquip`` calls run these rules on *w* (whose ``gc`` should be the
    image the event ops edit — :meth:`World.wrap`)."""
    def result(kind, *a):
        if kind == 'equip':
            item, slot, chara = a
            return equip(w, item, slot, chara)
        slot, chara = a
        return unequip(w, slot, chara)
    return result


# ================================================================ battle ===

def battle_equip_list(w: World, hand: int, chara: int):
    """The battle *Equip* command's list (``BattleClass::StartBattleMenuEquipChange(hand)``
    fx:80538 and ``CheckBattleMenuSkill`` fx:~, decompile-read).

    The hand: *hand* if ``is_part_equip``, else hand 0 if selectable, else hand 1 if
    selectable, else *hand*; the menu mode is 4 for hand 0, 5 for hand 1.  Entries: every
    bag-slot item with a quantity > 0 that ``is_equip(…, battle=True)`` allows, in bag order;
    then, when the hand holds an item (> 0) whose stack is below 99, a 0 entry ("remove") at
    the next **odd** index (a −1 gap before it when needed); the length is padded with −1 to
    at least 2 and to an even count (two columns).  An entry is enabled when it is 0, or > 0
    with a quantity > 0 and ``is_equip`` still true.

    Choosing an entry (``BattleMenuEquipChange`` state 4): the slot must be unlocked; 0 →
    ``AddItem(old, 1)`` must return 0, then the slot is emptied; > 0 → ``equip``; on success
    ``SetMemberEquipStatus``, ``SetMemberStatus``, ``SetBtlEquipParam``,
    ``SetBtlPlayerAbility``, ``CheckBattleMenuCommand`` and back to the command's sub-menu.

    Returns ``(hand, mode, entries, enabled)``."""
    if is_part_equip(w, hand, chara):
        h = hand
    elif is_part_equip(w, 0, chara):
        h = 0
    elif is_part_equip(w, 1, chara):
        h = 1
    else:
        h = hand
    ent: List[int] = []
    for k in range(BAG_SLOTS):
        iid = w.bag_slot(k)
        if iid > 0 and w.count(iid) > 0 and is_equip(w, iid, h, chara, True):
            ent.append(iid)
    cur = w.slot(chara, h)
    if cur > 0 and w.count(cur) < 99:
        at = len(ent) + (1 if len(ent) % 2 == 0 else 0)
        ent += [-1] * (at - len(ent)) + [0]
    n = max(len(ent), 2)
    n += n & 1
    ent += [-1] * (n - len(ent))
    enabled = [e == 0 or (e > 0 and w.count(e) > 0 and bool(is_equip(w, e, h, chara, True)))
               for e in ent]
    return h, (4 if h == 0 else 5), ent, enabled


# ========================================================== Equip screen ===

# MenuClass fields of the Equip screen
MN_MODE, MN_VIEWONLY, MN_PART, MN_POS, MN_PARTY, MN_STATE = 0x14, 0x28, 0x2c, 0x30, 0x38, 0x40
MN_TAKEOFF_FAILED, MN_SORT = 0x50, 0x2d4
MN_TAP = 0xba8                              # touch button id of this frame
MN_SWIPE, MN_SWIPE_DIR = 0xbd0, 0xbd8       # MoveSlide: 4 = swiped, direction
MN_SCROLL, MN_ROWS, MN_ROW_H, MN_VIEW_H = 0xbe4, 0xbe8, 0xbf4, 0xbf8
EQUIP_MODE = 5                              # MenuClass +0x14 while the Equip screen is up

# GameClass::KeyTrigger / KeyRepeat masks
K_OK, K_CANCEL, K_SORT, K_ANY = 0x100020, 0x400000, 0x200000, 0x7f03fe
K_UP, K_DOWN, K_PREV, K_NEXT = 0x20004, 0x80100, 0x82, 0x208
# touch ids
B_SORT, B_BACK, B_OPTIMAL, B_REMOVE_ALL, B_PART, B_ROW = 0x18a, 0x186, 0xa8, 0xa9, 10000, 20000


@dataclass
class Input:
    """One frame of input: held / newly pressed key masks, the touch flag (GetTouchInfo()
    +0x10), ``CalcPlayerIconTapIndex()`` (a member icon tapped, else −1),
    ``ChangeCurrentMember(0xa4)`` (the member-arrow taps: −1 / 0 / 1) and ``IsDialogExec()``.
    The tapped button id is MenuClass +0xba8 in the image."""
    repeat: int = 0
    trigger: int = 0
    touch: int = 0
    icon: int = -1
    slide: int = 0
    dialog: int = 0

    def rep(self, mask): return bool(self.repeat & mask)
    def trg(self, mask): return bool(self.trigger & mask)


def member_count(w: World) -> int:
    """GameClass::GetMemberNum — party positions of the current side holding a member."""
    side = _i32(w.gc, PARTY_NO)
    return sum(_i32(w.gc, PARTY + 0x20 * side + 4 * k) != -1 for k in range(8))


def _crem(a: int, b: int) -> int:
    """C ``a % b`` (the sign of *a*)."""
    return a % b if a >= 0 else -((-a) % b)


def _cmod8(x: int) -> int:
    return _crem(s32(x), 8)


def next_member_pos(w: World, pos: int, d: int) -> int:
    """GameClass::GetNextMemberPos(pos, d): from (pos+8) mod 8, step d until a position
    holds a member — seven tests, the eighth candidate is returned untested (C remainders)."""
    i = _cmod8(pos + 8)
    for _ in range(7):
        if w.party_member(i) != -1:
            return i
        i = _cmod8(i + d + 8)
    return i


def _commit_preview(w: World) -> None:
    """MenuClass +0x308.. (the stats shown as *now*) = +0x33c.. (*after*)."""
    w.gc[MENU + MN_NOW:MENU + MN_NOW + 52] = w.gc[MENU + MN_AFTER:MENU + MN_AFTER + 52]


def _rebuild(w: World, keep: int, preview: bool) -> None:
    part = w.menu32(MN_PART)
    chara = w.party_member(w.menu32(MN_PARTY))
    mode = max(0, w.menu32(MN_SORT))
    make_sort(w, part, chara, True, EQUIP_SORT_FLAGS[mode + 3 * part])
    w.set_menu32(MN_POS, 0)
    w.set_menu32(MN_SCROLL, 0)
    n = _i32(w.gc, L_COUNT)
    w.set_menu32(MN_ROWS, n)
    if n > 1:
        w.set_menu32(MN_POS, 1)
        _w32(w.gc, L_SEL, 1)
        _w32(w.gc, L_CURSOR, 1)
        _w32(w.gc, L_CURSOR2, 1)
    if 0 <= keep < n:
        w.set_menu32(MN_POS, keep)
        _w32(w.gc, L_SEL, keep)
        _w32(w.gc, L_CURSOR, keep)
    if preview:
        calc_after_equip_status(w, w.party_member(w.menu32(MN_PARTY)), part,
                                _i32(w.gc, L_IDS + 4 * w.menu32(MN_POS)))


def _switch_member(w: World, new: int) -> None:
    w.hook('SE', SE_OK)
    w.member_equip_status(w.party_member(new))
    w.set_menu32(MN_PARTY, new)
    set_after_equip_status(w, w.party_member(new))
    _commit_preview(w)
    w.hook('ResetWidget')


def equip_func(w: World, inp: Input) -> None:
    """MenuClass::EquipFunc fx:180767 — one frame of the Equip screen.

    States (MenuClass +0x40): **0** enter → part 0, state 1, list rebuilt; **1** choose a
    part; **2** choose from the part's list; **10** / **11** = 1 / 2 just after the sort order
    changed (wait for any key or touch, then behave as 1 / 2; back to 1 / 2 once +0x14 is 5).
    Other states do nothing; nothing happens while a dialog is open.

    *Part state*: OK (or tapping the current part) enters the list when the screen is not
    view-only (+0x28 = 0) and ``is_part_equip``, else buzzer; Sort cycles the order (+0x2d4,
    0→1→2→0) and re-sorts; Cancel / Back leaves (+0x14 = 0); unless the screen is locked to
    one member (GameClass+0x4deb0 bit 1): L / R, a swipe (+0xbd0 = 4, by +0xbd8), the member
    icons and arrows switch member (``next_member_pos``); Up / Down cycle the five parts,
    tapping another part selects it; *Remove all* (tap 0xa9) and *Optimal* (tap 0xa8) apply
    ``equip_take_off_all`` / ``set_equip_strong`` (failure: buzzer and dialog 0x190; Remove
    all also sets +0x50) and the stats shown become the result.

    *List state*: Sort re-sorts and recomputes the preview; Up / Down / a row tap move the
    cursor (scrolling the list so the row is visible); OK (or tapping the cursor row) chooses:
    the 0 entry ``unequip``s (stays in the list), an item is ``equip``ped (back to the part
    state); failure → buzzer, and when the bag was full dialog 0x190; Cancel / Back / tapping a
    part returns to the part state.  The preview (``calc_after_equip_status``) follows the
    cursor.  Every list rebuild uses ``make_sort(part, member, with_remove,
    EQUIP_SORT_FLAGS[mode + 3·part])`` and puts the cursor on entry 1 when there is one."""
    pos = w.menu32(MN_PARTY)
    chara = w.party_member(pos)
    mo = w.party_member_data(pos)
    if inp.dialog:
        return
    state = w.menu32(MN_STATE)
    tap = w.menu32(MN_TAP)
    keep, preview = -1, False
    if state == 0:
        w.set_menu32(MN_PART, 0)
        w.set_menu32(MN_STATE, 1)
        w.hook('ResetWidget')
        _rebuild(w, -1, False)
        return
    if state not in (1, 2, 10, 11):
        return
    if state in (10, 11):
        w.hook('ReserveSoft', 0x12, 1)
        if not inp.trg(K_ANY) and not inp.touch:
            return
    if state in (1, 10):
        refresh = _part_state(w, inp, pos, chara, mo, tap)
        if refresh == 'sorted':
            _rebuild(w, -1, False)
            return
        if w.menu32(MN_STATE) == 10 and w.menu32(MN_MODE) == EQUIP_MODE:
            w.set_menu32(MN_STATE, 1)
            w.hook('ResetWidget')
        if not refresh:
            return
        _rebuild(w, -1, refresh == 'list')
        return
    # list state (2 / 11)
    w.hook('ReserveSoft', 0x12, 1)
    if inp.trg(K_SORT) or tap == B_SORT:
        w.set_menu32(MN_SORT, _crem(s32(w.menu32(MN_SORT) + 1), 3))
        w.hook('SE', SE_OK)
        w.set_menu32(MN_STATE, 11)
        w.hook('ResetWidget')
        _rebuild(w, -1, True)
        return
    cur = _i32(w.gc, L_CURSOR)
    chosen = None
    if inp.trg(K_OK) or tap == cur + B_ROW:
        w.hook('SE', SE_OK)
        keep = _i32(w.gc, L_CURSOR)
        chosen = _i32(w.gc, L_IDS + 4 * keep)
        new = cur
    else:
        if inp.rep(K_UP):
            new = cur - 1
        elif inp.rep(K_DOWN):
            new = cur + 1
        else:
            new = tap - B_ROW if tap >= B_ROW else cur
    if 0 <= new and new != _i32(w.gc, L_CURSOR) and new < w.menu32(MN_ROWS):
        w.hook('SE', SE_OK)
        rh, scroll = w.menu32(MN_ROW_H), w.menu32(MN_SCROLL)
        _w32(w.gc, L_CURSOR, new)
        _w32(w.gc, L_CURSOR2, new)
        y = s32(rh * new)
        if y < scroll:
            w.set_menu32(MN_SCROLL, y)
        else:
            y = s32(rh + rh * new - w.menu32(MN_VIEW_H))
            if scroll < y:
                w.set_menu32(MN_SCROLL, y)
    refresh = False
    part = w.menu32(MN_PART)
    if chosen is None or chosen == -1:
        k = (tap - B_PART) & 0xFFFFFFFF
        if inp.trg(K_CANCEL) or tap == B_BACK or (k >> 4) <= 0x270:
            if not (inp.trg(K_CANCEL) or tap == B_BACK):
                w.set_menu32(MN_PART, s32(k))
            w.hook('SE', SE_OK)
            refresh = True
            w.set_menu32(MN_STATE, 1)
            w.hook('ResetWidget')
    elif chosen == 0:
        if unequip(w, part, chara):
            refresh = True
            w.hook('SE', SE_OK)
            w.member_equip_status(chara)
            _commit_preview(w)
        else:
            w.hook('SE', SE_BUZZER)
            if w.slot(chara, part) != 0:
                refresh = True
                w.hook('Dialog', MSG_BAG_FULL)
                w.member_equip_status(chara)
    else:
        w.set_menu32(MN_BAGFULL, 0)
        if equip(w, chosen, part, chara):
            w.hook('SE', SE_OK)
            w.member_equip_status(chara)
            _commit_preview(w)
            refresh = True
            w.set_menu32(MN_STATE, 1)
            w.hook('ResetWidget')
        else:
            w.hook('SE', SE_BUZZER)
            if w.menu32(MN_BAGFULL) != 0:
                refresh = True
                w.hook('Dialog', MSG_BAG_FULL)
                w.member_equip_status(chara)
    at = _i32(w.gc, L_CURSOR) + _i32(w.gc, L_TOP)
    if w.menu32(MN_POS) != at:
        w.set_menu32(MN_POS, at)
        calc_after_equip_status(w, w.party_member(w.menu32(MN_PARTY)), w.menu32(MN_PART),
                                _i32(w.gc, L_IDS + 4 * at))
    if w.menu32(MN_STATE) == 11 and w.menu32(MN_MODE) == EQUIP_MODE:
        w.set_menu32(MN_STATE, 2)
        w.hook('ResetWidget')
    if refresh:
        _rebuild(w, keep, preview)


def _part_state(w: World, inp: Input, pos: int, chara: int, mo, tap: int):
    """The part state's frame; returns False (no list rebuild), 'sorted', True (rebuild) or
    'list' (rebuild + preview: the list was entered)."""
    w.hook('ReserveSoft', 0x12, 1)
    locked_member = (_u32(w.gc, MENU_FLAGS) >> 1) & 1
    if member_count(w) > 1 and not locked_member:
        w.hook('MoveSlide')
    part = w.menu32(MN_PART)
    if inp.trg(K_OK) or tap == part + B_PART:
        if w.menu32(MN_VIEWONLY) == 0:
            c = struct.unpack_from('<b', w.gc, mo + M_INDEX)[0]
            if is_part_equip(w, part, c):
                w.hook('SE', SE_OK)
                w.set_menu32(MN_STATE, 2)
                w.hook('ResetWidget')
                return 'list'
            w.hook('SE', SE_BUZZER)
        return False
    if inp.trg(K_SORT) or tap == B_SORT:
        w.set_menu32(MN_SORT, _crem(s32(w.menu32(MN_SORT) + 1), 3))
        w.hook('SE', SE_OK)
        w.set_menu32(MN_STATE, 10)
        w.hook('ResetWidget')
        return 'sorted'
    if inp.trg(K_CANCEL) or tap == B_BACK:
        w.hook('SE', SE_OK)
        w.set_menu32(MN_MODE, 0)
        return False

    def go(target, d):
        new = next_member_pos(w, target, d)
        if new != w.menu32(MN_PARTY):
            _switch_member(w, new)
            return True
        return False

    if not locked_member:
        if inp.rep(K_PREV):
            return go(pos - 1, -1)
        if inp.rep(K_NEXT):
            return go(pos + 1, 1)
        if w.menu32(MN_SWIPE) == 4:
            d = w.menu32(MN_SWIPE_DIR)
            return go(pos - d, -d)
    d = -1 if inp.rep(K_UP) else 1 if inp.rep(K_DOWN) else 0
    if d == 0 and 0 <= tap - B_PART < 5:
        d = tap - B_PART - part
        if d == 0:
            return False
    if d:
        w.hook('SE', SE_OK)
        w.set_menu32(MN_PART, _crem(s32(d + part + 5), 5))
        return True
    if tap == B_REMOVE_ALL:
        if equip_take_off_all(w, pos) != 0:
            w.hook('SE', SE_BUZZER)
            w.hook('Dialog', MSG_BAG_FULL)
            w.set_menu32(MN_TAKEOFF_FAILED, 1)
            return False
        w.hook('SE', SE_OK)
        w.member_equip_status(w.party_member(pos))
        set_after_equip_status(w, w.party_member(w.menu32(MN_PARTY)))
        _commit_preview(w)
        return True
    if tap == B_OPTIMAL:
        ok = set_equip_strong(w, (mo - MEMBER_BASE) // MEMBER_SIZE)
        if not ok:
            w.hook('Dialog', MSG_BAG_FULL)
        w.hook('SE', SE_OK if ok else SE_BUZZER)
        set_after_equip_status(w, chara)
        _commit_preview(w)
        return bool(ok)
    if not locked_member:
        icon = inp.icon
        if icon < 0:
            if inp.slide != 0:
                return go(inp.slide + pos, inp.slide)
            return False
        if icon != w.menu32(MN_PARTY):
            _switch_member(w, icon)
            return True
    return False
