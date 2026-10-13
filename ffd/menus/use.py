"""Field item and magic use — reference models of the original Android routines, checked
byte-for-byte by ``tools/use_oracle.py``.

The model works on the equipment model's GameClass image (:class:`ffd.menus.equip.World`:
members at 0x1a180 + i·0x4c4, items at 0x25380 + n·0x60, the bag, the party table, the
MenuClass at 0x34460, the job / ability tables, the members' passive abilities) plus what
:class:`UseWorld` adds: the magic table (``*(GC+0x343c0)``, 0x58 per spell), the command
table (``*(GC+0x343e8)``, 0x30 per command), the field command list and its *enabled* bytes
(``*(GC+0x34440)`` / ``*(GC+0x34438)``), the boot §10 spell links (``*(GC+0x4de68)``), a
``GetRand`` sequence and the answers of ``FieldClass::IsSaveEnabled`` /
``IsTeleportEnabled`` / ``GameClass::GetDialogResult``.

Routines (``MenuClass::`` unless noted; spec ``docs/formats/field_use.md``):

* :func:`add_hit_point`, :func:`add_magic_point`, :func:`add_max_hit_point`,
  :func:`add_max_magic_point` — ``GameClass::`` HP / MP and max HP / MP changes by party
  position.
* :func:`is_item_select` — may the bag slot be chosen on the Item screen?
* :func:`is_item_delete` — *Discard* (a confirmation dialog, or straight away).
* :func:`use_item` — the chosen item's hand-off: item event, event-only items, target
  selection (state 5), the Memory screen (state 6), equipment (state 4).
* :func:`item_effect` — the item applied to a party position: max HP / MP up, or its spell.
* :func:`use_magic` — a spell cast from the field menu (or an item's spell): HP / MP
  restore by formula, the all-target split, status set / cure, revival, full restore,
  the caster's MP.
* :func:`is_potencial_magic`, :func:`is_list_select`, :func:`calc_item_list_select_count`.
* :func:`make_list_mgc` — ``GameClass::MakeList_Mgc``: a magic command's spell list and which
  spells may be cast here.
* :func:`create_member_menu_command` — ``GameClass::CreateMemberMenuCommand``: which magic /
  ability commands the field Magic screen lists for a member.
* :func:`item_display` — ``MenuClass::DrawMenuItem``'s colour / icon rule for a bag item.
"""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

from ..battle.cint import cdiv, param_limit_adjust, s32
from . import equip as E
from .equip import (BAG_SLOTS, ITEM_SIZE, ITEMS, L_BITS, L_COUNT, L_CURSOR, L_CURSOR2, L_IDS,
                    L_KEYS, L_MODE, L_SEL, L_TOP, MEMBER_BASE, MEMBER_SIZE, MENU, World,
                    _i32, _s16, _u16, _u32, _w16, _w32)

# --------------------------------------------------------------- layout ---
MGC_PTR, MGC_SIZE, MGC_COUNT = 0x343c0, 0x58, 0x343e0
MGC_TABLE = 0x280                           # spells the model's table holds (list ids may be item ids)
CMD_PTR, CMD_SIZE, CMD_COUNT = 0x343e8, 0x30, 0x343e4
CMD_LIST_PTR, CMD_ON_PTR, CMD_N = 0x34440, 0x34438, 0x34430   # the field command list
ABIL_COUNT = 0x34408
LINKS_PTR = 0x4de68
GAME_MODE = 0x175f8                         # 3 = field
NO_USE = 0x42d01                            # byte: items with use flag bit 1 are refused
BAG_MAGIC = 0x21494                         # 32 B of learned-spell bits per bag
BAG_ABIL = 0x214f4                          # 16 B of learned-ability bits per bag
L_ICONS = 0x1806c                           # u16 per list entry (MakeList_Mgc's 0x6a/0x6c/0x6e)
QS_STACK = (0x199c0, 0x19ec4)               # QuickSort's work stack (scratch)

# member fields
M_LEVEL, M_HP, M_MP, M_STATUS = 0x114, 0x118, 0x11c, 0x120
M_MAXHP, M_MAXMP, M_INT, M_MND = 0x1f0, 0x1f4, 0x204, 0x208
M_HP_BONUS, M_MP_BONUS = 0x3c, 0x3e         # s16, raised by max-HP / max-MP items
M_INDEX, M_SIDE = 0x30, 0x32
M_MAGIC_BITS, M_ABIL_BITS = 0x5c, 0x9c
M_POTENTIAL = 0x28c                         # s16 per spell category
M_CASTABLE = 0x2b4                          # 64 B: spell may be cast (bit = spell id)
M_INNATE_N, M_INNATE = 0x2f4, 0x2f6         # s16 count, ids (the job's innate abilities)
M_SLOTS, M_ABIL = 0x302, 0x304              # s16 count, ids (set abilities)
ST_KO, ST_STONE = 0x80, 0x40                # status (+0x120) bits; low byte & 0xc0 = KO / stone

# item fields
I_TYPE, I_CAT, I_EVENT, I_MAGIC, I_USE, I_FLAGS, I_PARAM = 0x10, 0x18, 0x1a, 0x1c, 0x20, 0x26, 0x38
CAT_ALL, CAT_MAXHP, CAT_MAXMP, CAT_MEMORY = 4, 7, 8, 0x11
# use flags (+0x20): bit 0 usable in the field, 1 refused while GC+0x42d01, 3 needs a save
# point (MenuClass +0x1d bit 2 and IsSaveEnabled), 4 consumed, 5 event only
U_FIELD, U_NO_USE, U_SAVE, U_CONSUME, U_EVENT_ONLY = 1, 2, 8, 0x10, 0x20
F_NO_DISCARD = 8                            # item +0x26 bit 3

# magic fields
G_CAT, G_LEVEL, G_COST, G_USE = 0x10, 0x11, 0x19, 0x20
G_KIND, G_MODE, G_SRC, G_FORMULA, G_POWER, G_FACTOR = 0x22, 0x24, 0x26, 0x28, 0x2a, 0x2c
G_SPECIAL, G_EVENT, G_STMODE, G_STMASK, G_FLAGS, G_TARGET = 0x34, 0x3c, 0x3e, 0x40, 0x42, 0x44
SP_TELEPORT = 7
#: ``GameClass::icontbl`` (.so 0x319abc): the item icon of each item type 0..25
ICONTBL = (58, 60, 62, 64, 66, 68, 70, 72, 74, 76, 78, 80, 82, 84, 86, 88, 90, 92, 94, 96, 98, 100,
           102, 104, 110, 0)
COLOR_WHITE, COLOR_GREY = 0xFFFFFFFF, 0x808080FF

# command fields
C_CMD_MODE, C_CATS, C_SIDE, C_SORT, C_FIELD = 0x1e, 0x20, 0x2a, 0x2b, 0x2c
# ability fields
A_CMD, A_ON, A_HIDE = 0x16, 0x18, 0x24

# MenuClass (GameClass + 0x34460)
MN_MODE, MN_FLAGS, MN_CUR, MN_CUR2, MN_TARGET, MN_CASTER, MN_STATE = 0x14, 0x1d, 0x28, 0x2c, 0x30, 0x38, 0x40
MN_DELAY, MN_GONE, MN_MODEL_POS = 0x48, 0x50, 0x54
MN_ALL, MN_ITEM_MODE, MN_ALL_OK, MN_LIST_N, MN_SORT_SHOWN = 0x2b4, 0x2bc, 0x2c4, 0x2c8, 0x2cc
MN_MODEL_ID = 0x808
SE_OK, SE_HEAL, SE_BUZZER = 1, 2, 3
SE_REVIVE = 0x3c
SE2_STATUS_SET, SE2_TOGGLE = 0x37, 0x2d
MSG_DISCARD = 0x30                          # system message: discard the item?
DIALOG_YES, DIALOG_NO, DIALOG_CANCEL = 100, 0x65, 0x67


class UseWorld(World):
    """The equipment model's world + the magic / command tables and the field answers."""

    def __init__(self, gc=None, jobs=None, abilities=None, passive=None, magic=None,
                 commands=None, cmd_list=None, cmd_on=None, links=b'\0\0', rand=None,
                 save_enabled=0, teleport_enabled=0, dialog_result=0):
        super().__init__(gc, jobs, abilities, passive)
        self.magic = bytearray(magic) if magic is not None else bytearray(MGC_SIZE * MGC_TABLE)
        self.commands = bytearray(commands) if commands is not None else bytearray(CMD_SIZE * 64)
        n = len(self.commands) // CMD_SIZE
        self.cmd_list: List[int] = list(cmd_list) if cmd_list is not None else [0] * n
        self.cmd_on = bytearray(cmd_on) if cmd_on is not None else bytearray(n)
        self.links = bytes(links)
        self.rand_values: List[int] = list(rand or [])
        self.rand_used = 0
        self.save_enabled = int(save_enabled)
        self.teleport_enabled = int(teleport_enabled)
        self.dialog_result = int(dialog_result)
        self.widget: Optional['Widget'] = None

    # ---------------------------------------------- SetMemberEquipStatus ---
    def member_equip_status(self, chara: int) -> None:
        """GameClass::SetMemberEquipStatus with its last pass, the *castable spells*: member
        +0x2b4..+0x2f3 (one bit per spell) and the s16 per-category counts +0x264.. are
        cleared, then every spell below GameClass+0x343e0 that the member knows
        (``is_magic_learn`` of the member index +0x30) and whose level (+0x11) is 0 or whose
        bit is set in the member's potential word for its category (``is_potencial_magic``)
        gets its castable bit, and its category's count + 1 (+0x264 + 2·category, unchecked)."""
        super().member_equip_status(chara)
        mo = self.m(chara)
        gc = self.gc
        gc[mo + M_CASTABLE:mo + M_CASTABLE + 0x40] = bytes(0x40)
        gc[mo + 0x264:mo + 0x28c] = bytes(0x28)
        owner = MEMBER_BASE + struct.unpack_from('<b', gc, mo + M_INDEX)[0] * MEMBER_SIZE
        for sid in range(_i32(gc, MGC_COUNT)):
            if not is_magic_learn(self, owner, sid):
                continue
            cat, lv = self.g8(sid, G_CAT), self.g8(sid, G_LEVEL)
            if lv == 0 or (_s16(gc, mo + M_POTENTIAL + 2 * cat) & 0xFFFFFFFF) >> ((lv - 1) & 31) & 1:
                gc[mo + M_CASTABLE + (sid >> 3)] |= 1 << (sid & 7)
                o = mo + 0x264 + 2 * cat
                _w16(gc, o, _s16(gc, o) + 1)

    # ----------------------------------------------------------- random ---
    def get_rand(self) -> int:
        v = self.rand_values[self.rand_used] if self.rand_used < len(self.rand_values) else 0
        self.rand_used += 1
        return v & 0xFFFFFFFF

    def rand(self, n: int) -> int:
        """GameClass::Rand(n): 0 for n = 0 (no draw), else ``(GetRand() & 0x7fffffff)``
        C-remainder n."""
        n = s32(n)
        if n == 0:
            return 0
        r = self.get_rand() & 0x7FFFFFFF
        return s32(r - cdiv(r, n) * n)

    # ------------------------------------------------------------ magic ---
    def mgc(self, spell: int) -> int:
        """Offset of spell *spell* in :attr:`magic` (GetMgcData: no bounds check)."""
        return MGC_SIZE * spell

    def g8(self, spell, off): return self.magic[self.mgc(spell) + off]
    def g16(self, spell, off): return _u16(self.magic, self.mgc(spell) + off)
    def gs16(self, spell, off): return _s16(self.magic, self.mgc(spell) + off)

    def cmd(self, cid: int, off: int, fmt: str = 'B') -> int:
        return struct.unpack_from('<' + fmt, self.commands, CMD_SIZE * cid + off)[0]

    # ----------------------------------------------------------- member ---
    def mi32(self, mo: int, off: int) -> int:
        return _i32(self.gc, mo + off)

    def set_mi32(self, mo: int, off: int, v: int) -> None:
        _w32(self.gc, mo + off, v)

    def member_off(self, pos: int) -> int:
        """GameClass::GetPartyMemberID(pos) → the member's offset (no checks; a missing
        member, -1, is the caller's business)."""
        return MEMBER_BASE + self.party_member(pos) * MEMBER_SIZE

    def chara_at(self, mo: int) -> int:
        return (mo - MEMBER_BASE) // MEMBER_SIZE

    def menu8(self, off: int) -> int:
        return self.gc[MENU + off]

    def set_menu8(self, off: int, v: int) -> None:
        self.gc[MENU + off] = v & 0xFF

    def item_u16(self, iid: int, off: int) -> int:
        return _u16(self.gc, ITEMS + ITEM_SIZE * iid + off)

    def item_u8(self, iid: int, off: int) -> int:
        return self.gc[ITEMS + ITEM_SIZE * iid + off]


def _alive(w: World, mo: int) -> bool:
    """Neither KO nor stone (status low byte & 0xc0 == 0)."""
    return not (w.gc[mo + M_STATUS] & 0xC0)


# =================================================== HP / MP (GameClass) ===

def add_hit_point(w: UseWorld, pos: int, n: int) -> None:
    """GameClass::AddHitPoint(pos, n) fx:155016: HP = clamp(HP + n, 0, max HP) for the member
    at party position *pos* (0..7, else nothing; an empty position, nothing)."""
    if not 0 <= pos < 8 or w.party_member(pos) == -1:
        return
    mo = w.member_off(pos)
    v = min(max(s32(w.mi32(mo, M_HP) + n), 0), w.mi32(mo, M_MAXHP))
    w.set_mi32(mo, M_HP, v)


def add_magic_point(w: UseWorld, pos: int, n: int) -> None:
    """GameClass::AddMagicPoint(pos, n) fx:155052: MP = clamp(MP + n, 0, max MP)."""
    if not 0 <= pos < 8 or w.party_member(pos) == -1:
        return
    mo = w.member_off(pos)
    v = min(max(s32(w.mi32(mo, M_MP) + n), 0), w.mi32(mo, M_MAXMP))
    w.set_mi32(mo, M_MP, v)


def _add_bonus(w: UseWorld, pos: int, n: int, off: int, cap: int) -> None:
    if not 0 <= pos < 8 or w.party_member(pos) == -1:
        return
    mo = w.member_off(pos)
    v = min(max(s32(_s16(w.gc, mo + off) + n), 0), cap)
    _w16(w.gc, mo + off, v)
    w.hook('SetJobStatus', w.chara_at(mo), 0)


def add_max_hit_point(w: UseWorld, pos: int, n: int) -> None:
    """GameClass::AddMaxHitPoint(pos, n) fx:155072: the member's max-HP bonus (s16 +0x3c,
    added to the job's max HP by ``SetJobStatus``) = clamp(bonus + n, 0, 9999), then
    ``SetJobStatus(member, false)`` (a hook here)."""
    _add_bonus(w, pos, n, M_HP_BONUS, 9999)


def add_max_magic_point(w: UseWorld, pos: int, n: int) -> None:
    """GameClass::AddMaxMagicPoint(pos, n) fx:155094: s16 +0x3e, clamped to 0..999."""
    _add_bonus(w, pos, n, M_MP_BONUS, 999)


def set_party_member_job_status(w: UseWorld, pos: int) -> None:
    """GameClass::SetPartyMemberJobStatus(pos): ``SetJobStatus`` of that position's member
    (no checks)."""
    w.hook('SetJobStatus', w.party_member(pos), 0)


def calc_target_div_damage(kind: int, amount: int, n: int) -> int:
    """BattleClass::CalcTargetDivDamage(kind, amount, n) fx:91337: split between *n* > 1
    targets — kind 0 halves (500/1000), else (300 + 700/n)/1000."""
    if n > 1:
        f = 500 if kind == 0 else 300 + (700 // n)
        return cdiv(s32(f * amount), 1000)
    return amount


# ============================================================ items ===

def is_item_select(w: UseWorld, slot: int) -> int:
    """MenuClass::IsItemSelect(slot) fx:183918 — may bag slot *slot* be chosen?

    An empty slot: no.  Use flag bit 3 (a save-point item) with MenuClass +0x1d bit 2 and
    ``IsSaveEnabled``: yes.  Otherwise use flag bit 1 while GameClass+0x42d01 is set: no;
    use flag bit 0 (usable in the field): yes; else only equipment (type 1..0x17, not 0x0f)
    — which the Item screen hands to the equipment details."""
    iid = w.bag_slot(slot)
    if iid == 0:
        return 0
    t = w.item_u8(iid, I_TYPE)
    f = w.item_u16(iid, I_USE)
    if (f >> 3) & 1 and (w.menu8(MN_FLAGS) >> 2) & 1 and w.save_enabled:
        return 1
    if (f >> 1) & 1 and w.gc[NO_USE] != 0:
        return 0
    if f & 1:
        return 1
    return int(t != 0x0F and 1 <= t <= 0x17)


def is_item_delete(w: UseWorld, slot: int, ask: bool) -> int:
    """MenuClass::IsItemDelete(slot, ask) fx:183966 — *Discard*.

    An item without ``+0x26`` bit 3: with *ask*, SE 1, user value 0xf = the id and the
    yes / no dialog (system message 0x30); without, one is removed from the bag.  An empty
    slot or an undiscardable item: buzzer.  Returns ``id > 0`` (an undiscardable item too)."""
    iid = w.bag_slot(slot)
    if iid > 0 and not (w.item_u16(iid, I_FLAGS) >> 3) & 1:
        if not ask:
            w.add_item(iid, -1)
        else:
            w.hook('SE', SE_OK)
            w.hook('SetUserValue', 0xF, iid)
            w.hook('Dialog', MSG_DISCARD)
        return 1
    w.hook('SE', SE_BUZZER)
    return int(iid > 0)


def is_equipment_type(t: int) -> bool:
    """Types 1..0x17 except 0x0f — the Item screen's *equipment* test."""
    return t != 0x0F and 1 <= t <= 0x17


def _reload_models(w: UseWorld) -> None:
    """The party's field models are re-read (``ReadPlayerJobModel`` per occupied position,
    whose result — 0 here — lands at MenuClass +0x808 + 4·pos, +0x54 + 4·pos = pos)."""
    for k in range(8):
        if w.party_member(k) != -1:
            w.hook('JobModel', k)
            w.set_menu32(MN_MODEL_ID + 4 * k, 0)
            w.set_menu32(MN_MODEL_POS + 4 * k, k)


def use_item(w: UseWorld) -> int:
    """MenuClass::UseItem() fx:184010 — the item in bag slot MenuClass +0x28 was chosen.

    Equipment (``is_equipment_type``) → state 4 (its details).  Anything else: its item
    event (+0x1a ≠ 0: ``CallItemEvent(+0x1a − 1)``, debug print ``SetItemEvent``); an
    event-only item (use flag bit 5) is consumed with bit 4 and returns 1 (the menu closes);
    use category < 9 → target selection (state 5): all-target (+0x2c4) iff category 4, the
    cursor on the first occupied position, the party models reloaded; category 0x11 → the
    Memory screen (state 6, ``CreateMemoryList``); others → 0, nothing else."""
    iid = w.bag_slot(w.menu32(MN_CUR))
    t = w.item_u8(iid, I_TYPE) if 0 <= iid < 0x280 else 0
    if 0 <= iid < 0x280 and is_equipment_type(t):
        state = 4
    else:
        ev = w.item_u16(iid, I_EVENT)
        if ev != 0:
            w.hook('print', 'SetItemEvent', ev - 1)
            w.hook('CallItemEvent', ev - 1)
        f = w.item_u16(iid, I_USE)
        if (f >> 5) & 1:
            if (f >> 4) & 1:
                w.add_item(iid, -1)
            return 1
        cat = w.item_u8(iid, I_CAT)
        if cat < 9:
            w.set_menu8(MN_ALL_OK, int(cat == CAT_ALL))
            w.set_menu32(MN_TARGET, E.next_member_pos(w, 0, 1))
            _reload_models(w)
            state = 5
        elif cat == CAT_MEMORY:
            w.set_menu32(MN_TARGET, 0)
            create_memory_list(w)
            state = 6
        else:
            return 0
    w.set_menu32(MN_STATE, state)
    w.hook('ResetWidget')
    return 0


def item_effect(w: UseWorld, data: int, pos: int, iid: int) -> int:
    """MenuClass::ItemEffect(ITEM_DATA* of *data*, pos, iid) fx:184161 → 1 when used.

    Position *pos* must be 0..8 and hold a member.  Use category 8: +s16 (+0x38) max-MP bonus
    unless the member is KO / stone or max MP > 998 (SE 2, then ``SetPartyMemberJobStatus``);
    category 7: the same for max HP (> 9998).  Others cast spell +0x1c (``use_magic(spell,
    False)``; spell 0 or no effect → 0).  Used: one *iid* leaves the bag with use flag bit 4."""
    if not 0 <= pos <= 8 or w.party_member(pos) == -1:
        return 0
    base = ITEMS + ITEM_SIZE * data
    cat = w.gc[base + I_CAT]
    if cat in (CAT_MAXMP, CAT_MAXHP):
        mo = w.party_member_data(pos)
        if w.gc[mo + M_STATUS] & 0xC0:
            return 0
        if cat == CAT_MAXMP:
            if w.mi32(mo, M_MAXMP) > 998:
                return 0
            w.hook('SE', SE_HEAL)
            add_max_magic_point(w, pos, _s16(w.gc, base + I_PARAM))
        else:
            if w.mi32(mo, M_MAXHP) > 9998:
                return 0
            w.hook('SE', SE_HEAL)
            add_max_hit_point(w, pos, _s16(w.gc, base + I_PARAM))
        set_party_member_job_status(w, pos)
    else:
        spell = _u16(w.gc, base + I_MAGIC)
        if spell == 0 or not use_magic(w, spell, False):
            return 0
    if (_u16(w.gc, base + I_USE) >> 4) & 1:
        w.add_item(iid, -1)
    return 1


# ============================================================ magic ===

def use_magic(w: UseWorld, spell: int, from_menu: bool) -> int:
    """MenuClass::UseMagic(spell, from_menu) fx:184225 → 1 when the spell did something.

    Targets: every party position 0..7 when MenuClass +0x2b4 = 1, else position +0x30.  The
    caster is position +0x38 (``SetMemberEquipStatus`` first).  KO / stone targets are skipped
    except by a revive.

    *Restore* (spell +0x22 = 1 HP / 2 MP and +0x24 = 2): formula +0x28 = 6 → factor × power
    (no variance); otherwise ``max(factor, 1) · power · ((((level + 1 + s) · 256) / 9) + 256)
    >> 8`` with s = 2·adj(MND) (formula 2), 2·adj(INT) (formula 1), else 2 (adj: stats above
    99 count half), variance on unless +0x42 bit 5; cast on all with more than one wounded
    (HP < max) living member: halved.  Per living target, the stats of the caster (or the
    target, +0x26 = 2): formula 3 max HP·power/100, 4 HP·power/100, 5 (max HP − HP)·power/100,
    7 Rand(power) + factor, else the amount; + Rand(max(2, amount·3/100)) with variance; HP
    (MP) restored only if not full — SE 2.

    *Status* (+0x3e): 1 sets mask +0x40 on living targets (bits 4–5 toggle; SE2 0x37 for
    bit 13, SE2 0x2d for a toggle bit); 2 cures it — a stone member only when the mask has
    bit 6; a KO member only when the mask has bit 7: revived with Rand(max HP/16) + max HP/16
    (≥ 1) HP (SE 0x3c for a mask with bit 7, else 2).

    *Full restore* (+0x34): 3 HP and MP, 2 MP, 1 HP (SE 0x3c with mask bit 7), each only
    when not full.  A status change reloads the party models.  From the menu, a spell that
    did something costs the caster +0x19 MP."""
    all_ = w.menu32(MN_ALL) == 1
    lo, hi = (0, 8) if all_ else (w.menu32(MN_TARGET), w.menu32(MN_TARGET) + 1)
    caster_pos = w.menu32(MN_CASTER)
    cid = w.party_member(caster_pos)
    cmo: Optional[int] = None
    if cid != -1:
        cmo = MEMBER_BASE + cid * MEMBER_SIZE
        w.member_equip_status(cid)
    did = 0
    kind, mode = w.g16(spell, G_KIND), w.gs16(spell, G_MODE)
    power, factor = w.gs16(spell, G_POWER), w.gs16(spell, G_FACTOR)
    if 1 <= kind <= 2 and mode == 2:
        formula = w.gs16(spell, G_FORMULA)
        if formula == 6:
            variance = False
            amount = s32(factor * power)
        else:
            level = struct.unpack_from('<b', w.gc, cmo + M_LEVEL)[0]
            if formula == 2:
                s = s32(param_limit_adjust(w.mi32(cmo, M_MND)) << 1)
            elif formula == 1:
                s = s32(param_limit_adjust(w.mi32(cmo, M_INT)) << 1)
            else:
                s = 2
            f = factor if factor >= 2 else 1
            variance = not (w.g8(spell, G_FLAGS) & 0x20)
            amount = s32(s32(s32(f * power) * s32(cdiv(s32((level + 1 + s) * 0x100), 9) + 0x100)) >> 8)
            if all_:
                n = 0
                for p in range(lo, hi):
                    if w.party_member(p) == -1:
                        continue
                    mo = w.party_member_data(p)
                    if _alive(w, mo) and w.mi32(mo, M_HP) != w.mi32(mo, M_MAXHP):
                        n += 1
                if n > 1:
                    amount = calc_target_div_damage(0, amount, n)
        form = w.g16(spell, G_FORMULA)
        for p in range(lo, hi):
            if w.party_member(p) == -1:
                continue
            mo = w.party_member_data(p)
            if not _alive(w, mo):
                continue
            src = mo if w.gs16(spell, G_SRC) == 2 else cmo
            v = amount
            if form == 3:
                v = cdiv(s32(w.mi32(src, M_MAXHP) * power), 100)
            elif form == 4:
                v = cdiv(s32(w.mi32(src, M_HP) * power), 100)
            elif form == 5:
                v = cdiv(s32(s32(w.mi32(src, M_MAXHP) - w.mi32(src, M_HP)) * power), 100)
            elif form == 7:
                v = s32(w.rand(max(power, 0)) + factor)
            if variance:
                v = s32(w.rand(max(2, cdiv(s32(amount * 3), 100))) + v)
            if w.gs16(spell, G_KIND) == 2:
                if w.mi32(mo, M_MP) != w.mi32(mo, M_MAXMP):
                    add_magic_point(w, p, v)
                    w.hook('SE', SE_HEAL)
                    did = 1
            elif w.gs16(spell, G_KIND) == 1:
                if w.mi32(mo, M_HP) != w.mi32(mo, M_MAXHP):
                    add_hit_point(w, p, v)
                    w.hook('SE', SE_HEAL)
                    did = 1
    changed = False
    smode = w.g8(spell, G_STMODE)
    mask16 = w.g16(spell, G_STMASK)
    if smode == 1:
        mk = s32(struct.unpack('<h', struct.pack('<H', mask16))[0])
        tog = mk & 0x30
        for p in range(lo, hi):
            if w.party_member(p) == -1:
                continue
            mo = w.party_member_data(p)
            if not _alive(w, mo):
                continue
            st = _u32(w.gc, mo + M_STATUS)
            new = ((st ^ tog) | (mk & 0xFFFFFFCF)) & 0xFFFFFFFF
            _w32(w.gc, mo + M_STATUS, new)
            if new != st:
                if (mask16 >> 13) & 1:
                    w.hook('SE2', SE2_STATUS_SET)
                if tog:
                    w.hook('SE2', SE2_TOGGLE)
                changed = True
                did = 1
    elif smode == 2:
        keep = struct.unpack('<h', struct.pack('<H', ~mask16 & 0xFFFF))[0] & 0xFFFFFFFF
        for p in range(lo, hi):
            if w.party_member(p) == -1:
                continue
            mo = w.party_member_data(p)
            st = _u32(w.gc, mo + M_STATUS)
            if not (st >> 7) & 1:
                if (st >> 6) & 1 and not (mask16 >> 6) & 1:
                    continue
            elif (mask16 >> 7) & 1:
                q = cdiv(w.mi32(mo, M_MAXHP), 16)
                r = w.rand(max(0, q))
                add_hit_point(w, p, max(s32(r + q), 1))
                st = _u32(w.gc, mo + M_STATUS)
            else:
                continue
            new = st & keep
            _w32(w.gc, mo + M_STATUS, new)
            if new != st:
                w.hook('SE', SE_REVIVE if mask16 & 0x80 else SE_HEAL)
                changed = True
                did = 1
    sp = w.gs16(spell, G_SPECIAL)
    for p in range(lo, hi):
        if w.party_member(p) == -1:
            continue
        mo = w.party_member_data(p)
        if not _alive(w, mo):
            continue
        hp_full = w.mi32(mo, M_HP) == w.mi32(mo, M_MAXHP)
        mp_full = w.mi32(mo, M_MP) == w.mi32(mo, M_MAXMP)
        if sp == 3 and not (hp_full and mp_full):
            add_hit_point(w, p, 9999)
            add_magic_point(w, p, 999)
            w.hook('SE', SE_HEAL)
            did = 1
        elif sp == 2 and not mp_full:
            add_magic_point(w, p, 999)
            w.hook('SE', SE_HEAL)
            did = 1
        elif sp == 1 and not hp_full:
            add_hit_point(w, p, 9999)
            w.hook('SE', SE_REVIVE if (mask16 >> 7) & 1 else SE_HEAL)
            did = 1
    if changed:
        _reload_models(w)
    if from_menu and did:
        add_magic_point(w, caster_pos, -w.g8(spell, G_COST))
    return did


def is_potencial_magic(w: UseWorld, chara: int, spell: int) -> int:
    """MenuClass::IsPotencialMagic(member, spell) fx:195195: bit (level − 1) of the member's
    s16 word for the spell's category (+0x28c + 2·category)."""
    mo = w.m(chara)
    v = _s16(w.gc, mo + M_POTENTIAL + 2 * w.g8(spell, G_CAT)) & 0xFFFFFFFF
    return (v >> ((w.g8(spell, G_LEVEL) - 1) & 31)) & 1


def is_list_select(w: World, i: int) -> int:
    """GameClass::IsListSelect(i) fx:154115: bit *i* of GameClass+0x1856c (C division)."""
    return (_u32(w.gc, L_BITS + 4 * cdiv(i, 32)) >> (i & 31)) & 1


def calc_item_list_select_count(w: World) -> None:
    """MenuClass::CalcItemListSelectCount fx:175451: the Item screen's row count (+0x2c8) =
    1 + the last occupied bag slot, made even, at least 2; the cursor (+0x28) is kept below
    it; +0xbe8 = count / 2 (rows of two)."""
    n = 2
    for k in range(BAG_SLOTS):
        if w.bag_slot(k) != 0:
            n = k + 1
    if n & 1:
        n += 1
    n = max(n, 2)
    w.set_menu32(MN_LIST_N, n)
    if n - 1 <= w.menu32(MN_CUR):
        w.set_menu32(MN_CUR, n - 1)
    w.set_menu32(0xbe8, n // 2)


# ======================================================= command lists ===

def _links(w: UseWorld) -> List[Tuple[int, int]]:
    b = w.links
    n = struct.unpack_from('>H', b, 0)[0] if len(b) >= 2 else 0
    n = n - 0x10000 if n & 0x8000 else n
    return [struct.unpack_from('>HH', b, 2 + 4 * k) for k in range(max(0, n))]


def is_magic_learn(w: UseWorld, mo: int, spell: int) -> bool:
    """GameClass::IsMagicLearn(member, spell) on the image (see ``commands.is_magic_learn``)."""
    if spell >= 0x100:
        return False
    if spell < 0:
        return False
    side = w.bag()
    if (w.gc[BAG_MAGIC + 0x20 * side + (spell >> 3)] >> (spell & 7)) & 1:
        return True
    if (w.gc[mo + M_MAGIC_BITS + (spell >> 3)] >> (spell & 7)) & 1:
        return True
    if (w.g8(spell, G_CAT) - 1) & 0xFF < 0xD:
        for a, b in _links(w):
            if a == spell and is_magic_learn(w, mo, b):
                return True
    return False


def make_list_to_command(w: UseWorld, chara: int, cmd: int, include_unknown: bool,
                         memorandom: bool) -> int:
    """GameClass::MakeListToCommand(member, command, include_unknown, memorandom) fx:153784 on
    the image — the writes as the original makes them (``ffd.battle.commands`` has the same
    list as a value).  For each category bit 0..19 of command +0x20: bit 0 appends the bag
    items that pass the command's item filter (+0x1e bits 8 / 10 / 11 / 12); a spell
    category appends its known spells (castable bit required only without *memorandom* and
    with +0x1e bit 13) and a 0 for each unknown one unless command +0x2c bit 3, then the count
    falls back to the last known spell (*keep*, which items never raise) padded with 0 to
    the columns — so trailing placeholders, and items followed by a category without a
    known spell, stay written past the count."""
    gc = w.gc
    _w32(gc, L_COUNT, 0)
    if cmd == 0:
        return 0
    mode, cats, fl = w.cmd(cmd, C_CMD_MODE, 'H'), w.cmd(cmd, C_CATS, 'I'), w.cmd(cmd, C_FIELD)
    cols = 3 if mode & 4 else 2
    keep = 0
    mo = w.m(chara)
    owner = MEMBER_BASE + struct.unpack_from('<b', gc, mo + M_INDEX)[0] * MEMBER_SIZE

    def push(v):
        n = _i32(gc, L_COUNT)
        _w32(gc, L_COUNT, n + 1)
        _w32(gc, L_IDS + 4 * n, v)
        return n + 1

    for cat in range(20):
        if not (cats >> cat) & 1:
            continue
        if cat == 0:
            for k in range(BAG_SLOTS):
                iid = w.bag_slot(k)
                if iid == 0 or w.count(iid) <= 0:
                    continue
                uf = w.item_u16(iid, I_USE)
                u = 0
                if (mode >> 8) & 1 and (uf >> 2) & 1:
                    t = w.item_u8(iid, I_TYPE)
                    u = int(t == 0 or t >= 0x18)
                if (mode >> 10) & 1:
                    u |= (uf >> 6) & 1
                if (mode >> 11) & 1:
                    u |= (uf >> 7) & 1
                if (u or (uf >> 8) & 1) if (mode >> 12) & 1 else u:
                    push(iid)
            continue
        for sid in range(_i32(gc, MGC_COUNT)):
            if w.g8(sid, G_CAT) != cat:
                continue
            if not is_magic_learn(w, owner, sid) and not include_unknown:
                if not (fl >> 3) & 1:
                    push(0)
            elif (memorandom or not (mode >> 13) & 1
                  or (gc[mo + M_CASTABLE + (sid >> 3)] >> (sid & 7)) & 1):
                keep = max(push(sid), keep)
        while keep % cols:
            _w32(gc, L_IDS + 4 * keep, 0)
            keep += 1
        _w32(gc, L_COUNT, keep)
    return _i32(gc, L_COUNT)


def make_list_mgc(w: UseWorld, chara: int, cmd: int) -> int:
    """GameClass::MakeList_Mgc(member, command) fx:153974 — a magic command's spell list.

    Resets the list (mode 2, cursor / top 0, +0x17664 = −1, the selectable bits, ids), then
    ``make_list_to_command(member, command, false, true)`` (known spells of the command's
    categories, unknown ones as 0 placeholders unless command +0x2c bit 3, padded to the
    columns).  With entries: the icon kind of every entry (+0x1806c, u16) is 0x6a / 0x6c /
    0x6e for command category bit 1 / 2 / 3 (bit 0 alone: stop here; none: 0), the mode
    becomes the column count (3 when command +0x1e bit 2, else 2), and entry *k* is
    selectable (+0x1856c bit *k*) when the member's castable bit (+0x2b4) for the spell is
    set and the spell is field-usable (+0x20 bit 0), its MP cost (+0x19) ≤ MP, the member is
    not KO / stone / silenced (status & 0xc8), not a toad (status bit 5) unless the spell
    sets status (+0x3e = 1) with mask bit 5, and it is not Teleport (+0x34 = 7) unless the
    game is in the field (GameClass+0x175f8 = 3) and ``IsTeleportEnabled``.  The count is
    rounded up to a multiple of the columns.  Returns the count from MakeListToCommand."""
    gc = w.gc
    _w32(gc, L_MODE, 2)
    struct.pack_into('<qi', gc, L_CURSOR2, 0, -1)
    struct.pack_into('<q', gc, L_COUNT, 0)
    gc[L_BITS:L_BITS + 0x50] = bytes(0x50)
    gc[L_SEL:L_SEL + 0xA04] = bytes(0xA04)
    mo = w.m(chara)
    n = make_list_to_command(w, chara, cmd, False, True)
    _w32(gc, L_COUNT, n)
    if n <= 0:
        return n
    cats = w.cmd(cmd, C_CATS, 'I')
    if (cats >> 1) & 1:
        icon = 0x6A
    elif (cats >> 2) & 1:
        icon = 0x6C
    elif (cats >> 3) & 1:
        icon = 0x6E
    elif cats & 1:
        return n
    else:
        icon = 0
    cols = 3 if w.cmd(cmd, C_CMD_MODE, 'H') & 4 else 2
    _w32(gc, L_MODE, cols)
    st = _u32(gc, mo + M_STATUS)
    mp = w.mi32(mo, M_MP)
    for k in range(n):
        sid = _i32(gc, L_IDS + 4 * k)
        _w16(gc, L_ICONS + 2 * k, icon)
        if not (gc[mo + M_CASTABLE + (cdiv(sid, 8))] >> (sid & 7)) & 1:
            continue
        if not w.g8(sid, G_USE) & 1 or w.g8(sid, G_COST) > mp or st & 0xC8:
            continue
        if (st >> 5) & 1 and not (w.g8(sid, G_STMODE) == 1 and (w.g16(sid, G_STMASK) >> 5) & 1):
            continue
        if w.gs16(sid, G_SPECIAL) == SP_TELEPORT and not (_i32(gc, GAME_MODE) == 3 and w.teleport_enabled):
            continue
        o = L_BITS + 4 * (k >> 5)
        _w32(gc, o, _u32(gc, o) | (1 << (k & 31)))
    cnt, cols = _i32(gc, L_COUNT), _i32(gc, L_MODE)
    rem = cnt - cdiv(cnt, cols) * cols if cols else cnt
    if rem > 0:
        _w32(gc, L_COUNT, cols + cnt - rem)
    return n


def quick_sort(keys: List[int], vals: List[int], lo: int, hi: int) -> None:
    """GameClass::QuickSort(vals, lo, hi) fx:154226 — ascending by the signed 64-bit *keys*
    (GameClass+0x185c0), moving *vals* along; not stable (equal keys keep the order this
    exact algorithm leaves them in)."""
    if lo >= hi:
        return

    def s64(v):
        v &= 0xFFFFFFFFFFFFFFFF
        return v - (1 << 64) if v >> 63 else v

    stack = [(lo, hi)]
    while stack:
        L, H = stack.pop()
        d = H - L
        if d == 0 or L > H:
            continue
        mid = L + (d >> 1)
        tot = s64(keys[mid] + keys[L] + keys[H])
        piv = abs(tot) // 3 * (1 if tot >= 0 else -1)
        i, j = L, H
        while True:
            a_i = i
            while keys[a_i] < piv:
                a_i += 1
            b_j = j
            while piv < keys[b_j]:
                b_j -= 1
            cnt = a_i - i + 1
            if b_j <= a_i or keys[a_i] == keys[b_j]:
                break
            keys[a_i], keys[b_j] = keys[b_j], keys[a_i]
            vals[a_i], vals[b_j] = vals[b_j], vals[a_i]
            i, j = a_i, b_j
        if H <= L + 1 or (L + 1) - i == cnt:
            continue
        if a_i - 1 != L and L <= a_i - 1:
            stack.append((L, a_i - 1))
        if H <= a_i:
            continue
        stack.append((a_i, H))


def create_member_menu_command(w: UseWorld, chara: int) -> int:
    """GameClass::CreateMemberMenuCommand(member) fx:156330 — the field Magic screen's
    command list (``*(GC+0x34440)``, count GC+0x34430) and which entries are *enabled*
    (``*(GC+0x34438)``).

    The categories offered by abilities: every innate (+0x2f4 / +0x2f6) and set (+0x302 /
    +0x304, positive ids) ability with a command (+0x16 ≠ 0) and +0x18 ≠ 0 adds its command's
    categories (+0x20) to both masks *set* and *all*; every learned ability (bag bits or the
    member's own, ids < 128) that is not hidden (+0x24 & 0xc) adds them to *all*.  The
    categories of every spell the member knows form *known*.  Commands with field flag
    (+0x2c) bit 0, side mask (+0x2a) 0 or matching member +0x32, and either (bit 1 and
    categories ∩ *all*) or (bit 2 and categories ∩ *known*) are listed, sorted by +0x2b
    (``quick_sort``); an entry is enabled when its categories meet *set*."""
    mo = w.m(chara)
    gc = w.gc
    n = _i32(gc, CMD_COUNT)
    for k in range(max(0, n)):
        w.cmd_list[k] = 0
        w.cmd_on[k] = 0
    ab = w.abilities

    def acmd(aid):
        a = E.ABIL_SIZE * aid
        return ab[a + A_CMD], _u16(ab, a + A_ON)

    every = 0
    cur = 0
    for k in range(max(0, _s16(gc, mo + M_INNATE_N))):
        c, on = acmd(_s16(gc, mo + M_INNATE + 2 * k))
        if c and on:
            m = w.cmd(c, C_CATS, 'I')
            every |= m
            cur |= m
    for k in range(max(0, _s16(gc, mo + M_SLOTS))):
        aid = _s16(gc, mo + M_ABIL + 2 * k)
        if aid > 0:
            c, on = acmd(aid)
            if c and on:
                m = w.cmd(c, C_CATS, 'I')
                every |= m
                cur |= m
    side = w.bag()
    owner = MEMBER_BASE + struct.unpack_from('<b', gc, mo + M_INDEX)[0] * MEMBER_SIZE
    for aid in range(min(_i32(gc, ABIL_COUNT), 0x80)):
        bitv = 1 << (aid & 7)
        if not (gc[BAG_ABIL + 0x10 * side + (aid >> 3)] & bitv or gc[owner + M_ABIL_BITS + (aid >> 3)] & bitv):
            continue
        a = E.ABIL_SIZE * aid
        if ab[a + A_HIDE] & 0xC or ab[a + A_CMD] == 0:
            continue
        every |= w.cmd(ab[a + A_CMD], C_CATS, 'I')
    known = 0
    for sid in range(_i32(gc, MGC_COUNT)):
        if is_magic_learn(w, owner, sid):
            known |= 1 << (w.g8(sid, G_CAT) & 31)
    out, keys = [], []
    mside = gc[mo + M_SIDE]
    for cid in range(max(0, n)):
        fl = w.cmd(cid, C_FIELD)
        if not fl & 1:
            continue
        sm = w.cmd(cid, C_SIDE)
        if sm and not (mside & sm):
            continue
        cats = w.cmd(cid, C_CATS, 'I')
        if not (((fl >> 1) & 1 and cats & every) or ((fl >> 2) & 1 and cats & known)):
            continue
        if cats & cur:
            w.cmd_on[cid] = 1
        w.cmd_list[len(out)] = cid
        struct.pack_into('<Q', gc, L_KEYS + 8 * len(out), w.cmd(cid, C_SORT))
        out.append(cid)
        keys.append(w.cmd(cid, C_SORT))
    vals = list(out)
    quick_sort(keys, vals, 0, len(out) - 1)
    for k, (key, v) in enumerate(zip(keys, vals)):
        w.cmd_list[k] = v
        struct.pack_into('<q', gc, L_KEYS + 8 * k, key)
    _w32(gc, CMD_N, len(out))
    return len(out)


# =========================================================== display ===

def item_display(w: UseWorld, iid: int) -> Tuple[bool, int]:
    """MenuClass::DrawMenuItem's rule for a bag item → (white, icon variant 0 / 1).

    Save-point items (use flag bit 3): white with MenuClass +0x1d bit 2 and IsSaveEnabled.
    Others, *refused* = use flag bit 1 and GameClass+0x42d01: field-usable items (bit 0) of
    category 0x0e need the field (mode 3), IsTeleportEnabled and not refused; category 0x0d
    the field and not refused; category 0 is grey; others white unless refused.  Other items:
    types 0 / 0x0f grey (icon variant 1), types ≥ 0x18 grey, the rest (equipment) white
    unless refused.  Grey items draw icon variant 1 except where noted."""
    base = ITEMS + ITEM_SIZE * iid
    f = _u16(w.gc, base + I_USE)
    white = False
    if (f >> 3) & 1:
        white = bool((w.menu8(MN_FLAGS) >> 2) & 1 and w.save_enabled)
    else:
        refused = bool((f >> 1) & 1 and w.gc[NO_USE] != 0)
        if f & 1:
            cat = w.gc[base + I_CAT]
            field = _i32(w.gc, GAME_MODE) == 3
            if cat == 0x0E:
                white = field and bool(w.teleport_enabled) and not refused
            elif cat == 0x0D:
                white = field and not refused
            elif cat != 0:
                white = not refused
        else:
            t = w.gc[base + I_TYPE]
            if t < 0x18 and t not in (0, 0x0F):
                white = not refused
    return white, (0 if white else 1)


def draw_menu_item(w: UseWorld, iid: int, n: int) -> None:
    """MenuClass::DrawMenuItem(item, n, …) fx:194590 — one row of the Item screen: the icon
    (``ICONTBL[type]`` + the grey variant, types < 0x19 with a non-zero entry), the colour
    (white / grey by :func:`item_display`), the name and the quantity *n*."""
    white, var = item_display(w, iid)
    t = w.item_u8(iid, I_TYPE)
    if t < 0x19 and ICONTBL[t]:
        w.hook('Icon', ICONTBL[t] + var)
    w.hook('Color', COLOR_WHITE if white else COLOR_GREY)
    w.hook('Text')
    w.hook('Value', n)


# ============================================================ screens ===

UseInput = E.Input
K_OK, K_CANCEL, K_SORT, K_ANY = E.K_OK, E.K_CANCEL, E.K_SORT, E.K_ANY
K_UP, K_DOWN, K_PREV, K_NEXT = E.K_UP, E.K_DOWN, E.K_PREV, E.K_NEXT
K_LEFT, K_RIGHT = 0x10010, 0x40040          # the Item screen's columns, the mode row
K_ALL, K_ALL_HELD = 0x250050, 0xa0104       # MagicFunc: toggle single / all targets
B_BACK, B_ROW = E.B_BACK, E.B_ROW
B_USE, B_SORT, B_DISCARD = 0x93, 0x94, 0x95  # the Item screen's mode buttons
B_ALL = 0x192                               # the target window's *all* button
B_MEMORY_OK = 0x170
#: ``g_NormalItemSortOrderTable`` (.so 0x45e984): SortItem's order of the use categories 0..17
ITEM_SORT_ORDER = (255, 0, 1, 2, 3, 4, 5, 100, 100, 100, 6, 7, 100, 100, 100, 100, 100, 8)

# MenuClass fields of the two screens
MN_TAP, MN_HOLD_ROW, MN_HELD_TAP, MN_HOLD_FRAMES, MN_DRAGGING = 0xba8, 0xba4, 0xbb0, 0xbb4, 0xbcc
MN_SWIPE, MN_SWIPE_DIR = 0xbd0, 0xbd8
MN_SCROLL, MN_ROWS, MN_ROW_H, MN_VIEW_H, MN_COLS, MN_SCROLL_SAVE = 0xbe4, 0xbe8, 0xbf4, 0xbf8, 0xbfc, 0xc04
MN_PICKED = 0xbb8                           # ItemFunc state 1: the row under the dragged item
MN_MEM_DIALOG, MN_MEM_IMAGES, MN_MEM_DELTA, MN_MEM_USED = 0x868, 0x86c, 0x870, 0x884
MN_MEM_MODEL = 0x828
SORT_MODE = 0x21420                         # GameClass: SortItem's row order (cycled 0..2)
MEMBER_N = 0x1a17c                          # GameClass: characters (UpdateMemoryParam's loop)
MEMORY = 0x4deb4                            # GameClass: the Recollect pool (5 ints)


class Widget:
    """The target window's touch widget (MenuClass +0xc18): touch active (+0x40), what was
    touched (+0x44: 0 a member row, 1 the *all* button), the row (+0x48), and the row a first
    tap highlighted (widget item 0 +0xe0: −1 none, k row k, −2 anything else)."""

    def __init__(self, active=0, kind=0, row=0, sel=-1):
        self.active, self.kind, self.row, self.sel = active, kind, row, sel

    def to_json(self):
        return [self.active, self.kind, self.row, self.sel]

    @classmethod
    def from_json(cls, d):
        return cls(*d)


def _scroll_to(w: UseWorld, row: int) -> None:
    rh, scroll = w.menu32(MN_ROW_H), w.menu32(MN_SCROLL)
    y = s32(rh * row)
    if y < scroll:
        w.set_menu32(MN_SCROLL, y)
    else:
        y = s32(rh + rh * row - w.menu32(MN_VIEW_H))
        if scroll < y:
            w.set_menu32(MN_SCROLL, y)


def sort_item(w: UseWorld) -> None:
    """GameClass::SortItem() — the bag in use (``ffd.field.party_data_ops.sort_item``)."""
    from ..field import party_data_ops as PD
    PD.sort_item(w.gc, w.bag(), ITEM_SORT_ORDER)


def _sort_bag(w: UseWorld) -> None:
    """The Item screen's *Sort*: cursor, target and scroll reset, ``sort_item``, the row
    count, and the shown sort row (+0x2cc) = GameClass+0x21420, which then cycles 0..2."""
    struct.pack_into('<q', w.gc, MENU + MN_CUR, 0)
    w.set_menu32(MN_TARGET, 0)
    w.set_menu32(MN_SCROLL, 0)
    sort_item(w)
    calc_item_list_select_count(w)
    v = _i32(w.gc, SORT_MODE)
    w.set_menu32(MN_SORT_SHOWN, v)
    _w32(w.gc, SORT_MODE, E._crem(s32(v + 1), 3))


def create_memory_list(w: UseWorld) -> None:
    """MenuClass::CreateMemoryList fx:183823 — the Memory screen opens: +0x868..+0x887 (dialog
    flag, image count, the five deltas, items used) cleared; the models of characters 0, 3, 1
    and 2 are read (images 0x13..0x16); +0x74 = 8; image count 4."""
    w.gc[MENU + MN_MEM_DIALOG:MENU + MN_MEM_DIALOG + 0x20] = bytes(0x20)
    w.hook('JobModel', 0x13 - 0xb)
    w.set_menu32(MN_MEM_MODEL, 0)
    w.set_menu32(0x74, 8)
    for k in range(3):
        slot = 9 + k
        w.set_menu32(MN_MEM_IMAGES, k + 1)
        w.hook('JobModel', 0x14 + k - 0xb)
        w.set_menu32(MN_MODEL_ID + 4 * slot, 0)
        w.set_menu32(MN_MODEL_POS + 4 * slot, slot)
    w.set_menu32(MN_MEM_IMAGES, 4)


def set_memory(w: UseWorld, k: int, d: int) -> None:
    """GameClass::SetMemory(k, d): Recollect value k = clamp(value + d, 10, 255)."""
    o = MEMORY + 4 * k
    _w32(w.gc, o, max(min(s32(_i32(w.gc, o) + d), 0xFF), 10))


def update_memory_param(w: UseWorld) -> None:
    """MenuClass::UpdateMemoryParam fx:183777 — the Memory screen's *OK*: the items used leave
    the bag, each Recollect value still below 255 gets its delta (``set_memory``), then
    ``SetMemberEquipStatus`` for characters 0..GameClass+0x1a17c−1."""
    w.add_item(w.bag_slot(w.menu32(MN_CUR)), -w.menu32(MN_MEM_USED))
    for k in range(5):
        if _i32(w.gc, MEMORY + 4 * k) < 0xFF:
            set_memory(w, k, w.menu32(MN_MEM_DELTA + 4 * k))
    i = 0
    while i < _i32(w.gc, MEMBER_N):
        w.member_equip_status(i)
        i += 1


def select_member(w: UseWorld, inp: UseInput, switch: bool) -> int:
    """MenuClass::SelectMember(switch, …) fx:183156: OK → 1; Cancel / Back leave the menu
    (+0x14 = 0); with *switch*, L / R, a swipe, a member icon or the arrows change the member
    (+0x38): SE 1, ``SetMemberEquipStatus``, the stat panel (+0x33c.., +0x308..) refreshed."""
    pos0 = w.menu32(MN_CASTER)
    if E.member_count(w) > 1:
        w.hook('MoveSlide')
    if inp.trg(K_OK):
        return 1
    if inp.trg(K_CANCEL) or w.menu32(MN_TAP) == B_BACK:
        w.hook('SE', SE_OK)
        w.set_menu32(MN_MODE, 0)
        return 0
    if not switch:
        return 0
    if inp.rep(K_PREV):
        new = E.next_member_pos(w, pos0 - 1, -1)
    elif inp.rep(K_NEXT):
        new = E.next_member_pos(w, pos0 + 1, 1)
    elif w.menu32(MN_SWIPE) == 4:
        d = w.menu32(MN_SWIPE_DIR)
        new = E.next_member_pos(w, s32(pos0 - d), s32(-d))
    elif inp.icon >= 0:
        new = inp.icon
    elif inp.slide != 0:
        new = E.next_member_pos(w, s32(inp.slide + pos0), inp.slide)
    else:
        new = pos0
    if new != w.menu32(MN_CASTER):
        E._switch_member(w, new)
    return 0


def _apply_item(w: UseWorld, iid: int) -> None:
    """ItemFunc state 5: the item is applied to +0x30 (all with +0x2b4); buzzer when it did
    nothing; the last one used → state 10 (+0x48 = 6 frames, +0x50 = the id)."""
    if not item_effect(w, iid, w.menu32(MN_TARGET), iid):
        w.hook('SE', SE_BUZZER)
    if w.count(iid) < 1:
        w.set_menu32(MN_GONE, iid)
        w.set_menu32(MN_DELAY, 6)
        w.set_menu32(MN_STATE, 10)
        w.hook('ResetWidget')


def _leave_target(w: UseWorld) -> None:
    w.set_menu32(MN_STATE, 0)
    w.hook('ResetWidget')
    w.set_menu8(MN_ALL_OK, 0)


def _item_list_move(w: UseWorld, d: int) -> None:
    new = s32(w.menu32(MN_CUR) + d)
    if new < 0 or new >= w.menu32(MN_LIST_N):
        return
    w.hook('SE', SE_OK)
    w.set_menu32(MN_CUR, new)
    _scroll_to(w, cdiv(new, 2))


def _item_tap_buttons(w: UseWorld) -> int:
    """The Item screen's mode buttons (MenuClass +0xba8): Use / Discard set +0x2bc; Sort sorts
    the bag (state 12).  Returns 1 when ItemFunc ends with a ResetWidget, else 0."""
    tap = w.menu32(MN_TAP)
    if tap == B_USE:
        w.hook('SE', SE_OK)
        w.set_menu32(MN_ITEM_MODE, 0)
        return 0
    if tap == B_DISCARD:
        w.hook('SE', SE_OK)
        w.set_menu32(MN_ITEM_MODE, 2)
        return 0
    if tap != B_SORT:
        return 0
    w.hook('SE', SE_OK)
    _sort_bag(w)
    w.set_menu32(MN_STATE, 0xC)
    return 1


def item_func(w: UseWorld, inp: UseInput) -> int:
    """MenuClass::ItemFunc fx:179246 — one frame of the Item screen; returns 1 when the menu
    should close (an event-only item was used).

    States (+0x40): **0** the bag list (two columns; cursor +0x28; mode +0x2bc: 0 use, 1 sort,
    2 discard); **1** an item picked up by a long press, dropped on the row +0xbb8 − 20000
    (swap); **2** the mode row; **3** the discard dialog; **4** equipment details (any key);
    **5** the target window; **6** the Memory screen; **10** the last one was used (wait
    +0x48 frames); **12** just sorted (any key); **13** a *use?* dialog.

    *List*: OK (or tapping the cursor row) — discard mode → ``is_item_delete(ask)`` (state 3);
    use mode → ``is_item_select`` (buzzer if not): equipment → state 4; else the item event,
    event-only items (consumed with bit 4) close the menu, category < 9 opens the target
    window (all-target for category 4), 0x11 the Memory screen.  The Sort key on equipment →
    state 4.  Cancel / Back leaves.  Left / Right ±1, Up / Down ±2 (within the row count
    +0x2c8), a row tap moves there; a long press (+0xbb4 ≥ 30 frames on row +0xba4) picks the
    item up (state 1).  The Use / Sort / Discard buttons.

    *Target*: Up / Down move between members (not with all-target), OK (or tapping the
    member — 0x192 with all-target) applies ``item_effect`` to +0x30 (all with +0x2c4);
    touch: tap a row twice, or the *all* button.  Cancel / Back → the list.

    *Memory screen*: Up / Down choose a row 0..5 (wrapping); the ± buttons (+0xbb0 = 20000 +
    2·row + (1 plus / 0 minus)) add / take the item's points (+0x38) to row's delta while the
    new value stays ≥ the current one, the items used ≤ the bag's quantity and the value <
    255 + points; OK (0x170) with items used asks (dialog 0x15c), *yes* runs
    ``update_memory_param``; Cancel / Back closes."""
    w.hook('ReserveSoft', 0, 1)
    state = w.menu32(MN_STATE)
    if state in (0, 1):
        w.hook('ReserveSoft', 0, 1)
        equip_here = False
        if state == 0:
            iid = w.bag_slot(w.menu32(MN_CUR))
            if 0 <= iid < 0x280 and is_equipment_type(w.item_u8(iid, I_TYPE)):
                equip_here = True
                w.hook('ReserveSoft', 0xC, 1)
        if state == 1:
            t = w.menu32(MN_PICKED)
            w.set_menu32(MN_CUR, t - 20000 if t >= 20000 else w.menu32(MN_CUR2))
            if w.menu8(MN_DRAGGING):
                return 0
            w.hook('SE', SE_OK)
            a, b = w.menu32(MN_CUR), w.menu32(MN_CUR2)
            if a != b:
                ia, ib = w.bag_slot(a), w.bag_slot(b)
                w.set_bag_slot(a, ib)
                w.set_bag_slot(b, ia)
                calc_item_list_select_count(w)
            w.set_menu32(MN_STATE, 0)
            w.hook('ResetWidget')
            return 0
        tap = w.menu32(MN_TAP)
        cur = w.menu32(MN_CUR)
        if inp.trg(K_OK) or tap == cur + 20000:
            w.hook('SE', SE_OK)
            mode = w.menu32(MN_ITEM_MODE)
            if mode == 2:
                if not is_item_delete(w, cur, True):
                    w.set_menu32(MN_STATE, 0)
                    w.hook('ResetWidget')
                else:
                    w.set_menu32(MN_STATE, 3)
                    w.hook('ResetWidget')
                return _item_tap_buttons_then(w)
            if mode != 0:
                return _item_tap_buttons_then(w)
            if not is_item_select(w, cur):
                w.hook('SE', SE_BUZZER)
                return _item_tap_buttons_then(w)
            iid = w.bag_slot(cur)
            if is_equipment_type(w.item_u8(iid, I_TYPE)):
                w.set_menu32(MN_STATE, 4)
                w.hook('ResetWidget')
                return 0
            ev = w.item_u16(iid, I_EVENT)
            if ev != 0:
                w.hook('CallItemEvent', ev - 1)
            f = w.item_u16(iid, I_USE)
            if (f >> 5) & 1:
                if (f >> 4) & 1:
                    w.add_item(iid, -1)
                return 1
            cat = w.item_u8(iid, I_CAT)
            if cat < 9:
                w.set_menu8(MN_ALL_OK, int(cat == CAT_ALL))
                w.set_menu32(MN_TARGET, E.next_member_pos(w, 0, 1))
                w.hook('ReadMenuImage_All')
                w.set_menu32(MN_STATE, 5)
            elif cat == CAT_MEMORY:
                w.set_menu32(MN_TARGET, 0)
                create_memory_list(w)
                w.set_menu32(MN_STATE, 6)
            else:
                return _item_tap_buttons_then(w)
            w.hook('ResetWidget')
            return _item_tap_buttons_then(w)
        if equip_here and inp.trg(K_SORT):
            w.hook('SE', SE_OK)
            w.set_menu32(MN_STATE, 4)
            w.hook('ResetWidget')
        elif inp.trg(K_CANCEL) or tap == B_BACK:
            w.hook('SE', SE_OK)
            if w.menu32(MN_STATE) == 1:
                w.set_menu32(MN_STATE, 0)
                w.hook('ResetWidget')
            elif w.menu32(MN_STATE) == 0:
                w.set_menu32(MN_MODE, 0)
        else:
            d = (-1 if inp.rep(K_LEFT) else 1 if inp.rep(K_RIGHT) else -2 if inp.rep(K_UP)
                 else 2 if inp.rep(K_DOWN) else 0)
            if d:
                _item_list_move(w, d)
                return 0
            if tap < 20000:
                if (w.menu32(MN_HOLD_FRAMES) > 0x1D and w.menu32(MN_STATE) == 0
                        and w.menu32(MN_HOLD_ROW) > 19999):
                    w.hook('SE', SE_OK)
                    w.set_menu32(MN_STATE, 1)
                    w.set_menu32(MN_CUR, w.menu32(MN_HOLD_ROW) - 20000)
                    w.set_menu32(MN_CUR2, w.menu32(MN_HOLD_ROW) - 20000)
                    w.hook('ResetWidget')
            else:
                d = s32(tap - cur - 20000)
                if d != 0:
                    _item_list_move(w, d)
                    return 0
        return _item_tap_buttons_then(w)
    if state == 2:
        w.hook('ReserveSoft', 0, 1)
        if inp.trg(K_OK):
            w.hook('SE', SE_OK)
            if (w.menu32(MN_ITEM_MODE) | 2) != 2:
                _sort_bag(w)
                w.set_menu32(MN_STATE, 0xC)
                w.hook('ResetWidget')
                return 0
            w.set_menu32(MN_STATE, 0)
            w.hook('ResetWidget')
            struct.pack_into('<q', w.gc, MENU + MN_CUR, 0)
            w.set_menu32(MN_TARGET, 0)
            w.set_menu32(MN_SCROLL, 0)
        elif inp.trg(K_CANCEL) or w.menu32(MN_TAP) == B_BACK:
            w.hook('SE', SE_OK)
            w.set_menu32(MN_MODE, 0)
        else:
            d = 4 if inp.rep(K_RIGHT) else 2 if inp.rep(K_LEFT) else 0
            if d:
                w.hook('SE', SE_OK)
                w.set_menu32(MN_ITEM_MODE, E._crem(s32(d + w.menu32(MN_ITEM_MODE)), 3))
        if w.menu32(MN_STATE) != 0xC or w.menu32(MN_MODE) != 3:
            return 0
        w.set_menu32(MN_STATE, 2)
        w.hook('ResetWidget')
        return 0
    if state == 3:
        r = w.dialog_result
        if r not in (DIALOG_CANCEL, DIALOG_NO):
            if r != DIALOG_YES:
                return 0
            iid = w.bag_slot(w.menu32(MN_CUR))
            if iid < 1 or (w.item_u16(iid, I_FLAGS) >> 3) & 1:
                w.hook('SE', SE_BUZZER)
            else:
                w.add_item(iid, -1)
            calc_item_list_select_count(w)
        w.set_menu32(MN_STATE, 0)
        w.hook('ResetWidget')
        return 0
    if state == 4:
        w.hook('ReserveSoft', 0, 1)
        if not inp.trg(K_CANCEL) and not inp.touch and not inp.trg(0xFFFFFFFF):
            return 0
        w.hook('SE', SE_OK)
        w.set_menu32(MN_STATE, 0)
        w.hook('ResetWidget')
        return 0
    if state == 5:
        return _item_target(w, inp)
    if state == 6:
        return _memory_screen(w, inp)
    if state == 10:
        v = w.menu32(MN_DELAY)
        w.set_menu32(MN_DELAY, v - 1)
        if v - 1 != 0 and v > 0:
            return 0
        _leave_target(w)
        return 0
    if state == 0xC:
        w.hook('ReserveSoft', 0, 1)
        if w.menu32(MN_TAP) == B_SORT:
            w.hook('SE', SE_OK)
            _sort_bag(w)
            return 0
        if not inp.trg(K_ANY) and not inp.touch:
            return 0
        w.set_menu32(MN_STATE, 0)
        w.hook('ResetWidget')
        return 0
    if state == 0xD:
        r = w.dialog_result
        if r not in (DIALOG_CANCEL, DIALOG_NO):
            if r != DIALOG_YES:
                return 0
            if use_item(w):
                return 1
            calc_item_list_select_count(w)
        w.set_menu32(MN_STATE, 0)
        w.hook('ResetWidget')
        return 0
    return 0


def _item_tap_buttons_then(w: UseWorld) -> int:
    if _item_tap_buttons(w):
        w.hook('ResetWidget')
    return 0


def _item_target(w: UseWorld, inp: UseInput) -> int:
    wd = w.widget or Widget()
    w.hook('ReserveSoft', 0, 1)
    pos = w.menu32(MN_TARGET)
    iid = w.bag_slot(w.menu32(MN_CUR))
    if wd.active == 1:
        if wd.kind == 1:
            wd.sel = -1
            if w.menu8(MN_ALL_OK) != 0:
                w.set_menu32(MN_ALL, 1)
                _apply_item(w, iid)
                calc_item_list_select_count(w)
        elif wd.kind == 0:
            k = wd.row
            if w.party_member(k) != -1:
                if wd.sel == k:
                    w.set_menu32(MN_TARGET, k)
                    w.set_menu32(MN_ALL, 0)
                    pos = k
                    _apply_item(w, iid)
                    calc_item_list_select_count(w)
                else:
                    wd.sel = k
                    w.set_menu32(MN_ALL, 0)
    all_ok = w.menu8(MN_ALL_OK)
    if inp.rep(K_UP) and all_ok == 0:
        new = E.next_member_pos(w, pos - 1, -1)
    elif inp.rep(K_DOWN) and all_ok == 0:
        new = E.next_member_pos(w, pos + 1, 1)
    else:
        tap = w.menu32(MN_TAP)
        if inp.trg(K_CANCEL) or tap == B_BACK:
            w.hook('SE', SE_OK)
            _leave_target(w)
            return 0
        if not inp.trg(K_OK):
            want = B_ALL if all_ok else w.menu32(MN_TARGET) + 20000
            if tap != want:
                if (tap & 0xFFFFFFFF) >> 3 != 0x9C4 or all_ok:
                    return 0
                if w.party_member(tap - 20000) == -1:
                    return 0
                w.hook('SE', SE_OK)
                w.set_menu32(MN_TARGET, tap - 20000)
                return 0
        w.set_menu32(MN_ALL, all_ok)
        _apply_item(w, iid)
        calc_item_list_select_count(w)
        return 0
    if new == w.menu32(MN_TARGET):
        return 0
    w.hook('SE', SE_OK)
    w.set_menu32(MN_TARGET, new)
    return 0


def _memory_close(w: UseWorld) -> int:
    w.set_menu32(MN_STATE, 0)
    w.hook('ResetWidget')
    n = w.menu32(MN_MEM_IMAGES)
    k = 0
    while k < n:
        w.hook('DisposeImage', k + 0x13)
        w.set_menu32(MN_MEM_MODEL + 4 * k, -1)
        k += 1
        n = w.menu32(MN_MEM_IMAGES)
    return 0


def _memory_screen(w: UseWorld, inp: UseInput) -> int:
    dlg = w.menu32(MN_MEM_DIALOG)
    if dlg == 1:
        w.hook('SetRemainDialog', 0)
        if w.dialog_result != DIALOG_YES:
            w.set_menu32(MN_MEM_DIALOG, 0)
            return 0
        update_memory_param(w)
        return _memory_close(w)
    if dlg != 0:
        return 0
    w.hook('ReserveSoft', 0, 1)
    row = w.menu32(MN_TARGET)
    d = -1 if inp.rep(K_UP) else 1 if inp.rep(K_DOWN) else 0
    new = s32(row + d)
    new = 5 if new < 0 else 0 if new > 5 else new
    if new != w.menu32(MN_TARGET):
        w.hook('SE', SE_OK)
        w.set_menu32(MN_TARGET, new)
    if inp.trg(K_OK) or w.menu32(MN_TAP) == B_MEMORY_OK:
        if w.menu32(MN_MEM_USED) > 0:
            w.hook('SE', SE_OK)
            w.hook('Dialog', 0x15C)
            w.hook('DialogSelectSE', 2)
            w.hook('SetRemainDialog', 1)
            w.set_menu32(MN_MEM_DIALOG, 1)
            return 0
        w.hook('SE', SE_BUZZER)
        return 0
    held = w.menu32(MN_HELD_TAP)
    if ((held - 20000) & 0xFFFFFFFF) > 9:
        if not inp.trg(K_CANCEL) and w.menu32(MN_TAP) != B_BACK:
            return 0
        w.hook('SE', SE_OK)
        return _memory_close(w)
    used = w.menu32(MN_MEM_USED)
    iid = w.bag_slot(w.menu32(MN_CUR))
    k = ((held + 0xE0) >> 1) & 0x7F
    sgn = 1 if held & 1 else -1
    have = w.count(iid)
    step = _s16(w.gc, ITEMS + ITEM_SIZE * iid + I_PARAM)
    delta = w.menu32(MN_MEM_DELTA + 4 * k)
    mem = _i32(w.gc, MEMORY + 4 * k)
    new = s32(s32(sgn * step) + delta + mem)
    if mem <= new and used + sgn <= have and new - 0xFF < step:
        w.set_menu32(MN_MEM_DELTA + 4 * k, s32(delta + sgn * step))
        w.set_menu32(MN_MEM_USED, used + sgn)
        w.hook('ResetWidget')
        w.hook('SE', SE_OK)
        return 0
    w.hook('SE', SE_BUZZER)
    return 0


def _magic_list(w: UseWorld, mo_pos: int) -> None:
    """InitTempList + MakeList_Mgc(the member at *mo_pos*, the command under +0x28)."""
    _w32(w.gc, L_COUNT, 0)
    if _i32(w.gc, CMD_N) > 0:
        make_list_mgc(w, w.party_member(mo_pos), w.cmd_list[w.menu32(MN_CUR)])


def magic_func(w: UseWorld, inp: UseInput) -> int:
    """MenuClass::MagicFunc fx:180159 — one frame of the Magic screen; returns 1 when the menu
    should close (a field-event spell with +0x20 bit 4).

    States (+0x40): **0** the member's magic commands (``create_member_menu_command``; cursor
    +0x28, the spell list of the command under the cursor shown beside it); **1** the spell
    list (cursor GameClass+0x17658, columns +0xbfc); **2** the target window; **3** cast again
    or back to the list when the MP no longer suffice.

    *Commands*: ``select_member(switch=True)`` (OK enters the list when there are commands);
    Up / Down / a row tap move the cursor and rebuild the spell list; a member change
    rebuilds the commands.  *Spell list*: Cancel / Back → commands; L / R, a swipe, an icon
    or the arrows change member (back to the commands); Left / Right ±1, Up / Down ± the
    columns; OK (or tapping the cursor) on a selectable spell (``is_list_select``): a field
    event spell (+0x3c) with enough MP runs ``CallItemEvent(+0x3c − 1)`` and costs its MP,
    else the target window opens (first member).  *Target*: Up / Down move (single target
    only), the all-toggle keys or the *all* button (0x192) switch single / all when the spell
    allows it (+0x44 bit 1), OK casts ``use_magic(spell, True)`` — on success state 3 and the
    spell list rebuilt with the cursor kept; failure: buzzer."""
    pos0 = w.menu32(MN_CASTER)
    state = w.menu32(MN_STATE)
    if state == 0:
        w.hook('ReserveSoft', 0, 1)
        n = _i32(w.gc, CMD_N)
        sel = select_member(w, inp, True)
        cur = w.menu32(MN_CUR)
        tap = w.menu32(MN_TAP)
        if not sel and tap != cur + 20000:
            if n > 0:
                d = -1 if inp.rep(K_UP) else 1 if inp.rep(K_DOWN) else 0
                v = s32(cur + d)
                new = 0 if v < 0 else (n - 1 if (v & 0xFFFFFFFF) >= (n & 0xFFFFFFFF) else v)
                w.set_menu32(MN_CUR, new)
                if tap > 19999 and ((tap - 20000) & 0xFFFFFFFF) < (n & 0xFFFFFFFF):
                    new = tap - 20000
                    w.set_menu32(MN_CUR, new)
                if cur != new:
                    w.hook('SE', SE_OK)
                    _scroll_to(w, new)
                    _magic_list(w, pos0)
        elif n > 0:
            w.hook('SE', SE_OK)
            w.set_menu32(MN_STATE, 1)
            _w32(w.gc, L_SEL, 0)
            _w32(w.gc, L_CURSOR2, 0)
            w.hook('ResetWidget')
            w.set_menu32(MN_CUR2, 0)
            w.set_menu32(MN_ALL, 0)
            cols = w.menu32(MN_COLS)
            rows = cdiv(_i32(w.gc, L_COUNT), cols) if cols else 0
            w.set_menu32(MN_SCROLL_SAVE, w.menu32(MN_SCROLL))
            w.set_menu32(MN_SCROLL, 0)
            w.set_menu32(MN_ROWS, rows)
        if pos0 != w.menu32(MN_CASTER):
            create_member_menu_command(w, w.party_member(w.menu32(MN_CASTER)))
            cur = w.menu32(MN_CUR)
            n2 = _i32(w.gc, CMD_N)
            if n2 <= cur:
                cur = max(0, n2 - 1)
                w.set_menu32(MN_CUR, cur)
            w.set_menu32(MN_ROWS, n2)
            _scroll_to(w, cur)
            _magic_list(w, w.menu32(MN_CASTER))
        return 0
    if state == 1:
        w.hook('ReserveSoft', 0, 1)
        if E.member_count(w) > 1:
            w.hook('MoveSlide')
        tap = w.menu32(MN_TAP)
        if inp.trg(K_CANCEL) or tap == B_BACK:
            w.hook('SE', SE_OK)
            w.set_menu32(MN_STATE, 0)
            w.hook('ResetWidget')
            w.set_menu32(MN_SCROLL, w.menu32(MN_SCROLL_SAVE))
            _w32(w.gc, L_TOP, 0)
            _w32(w.gc, L_CURSOR, 0)
            w.set_menu32(MN_ROWS, _i32(w.gc, CMD_N))
            return 0
        if inp.rep(K_PREV):
            new = E.next_member_pos(w, pos0 - 1, -1)
        elif inp.rep(K_NEXT):
            new = E.next_member_pos(w, pos0 + 1, 1)
        elif w.menu32(MN_SWIPE) == 4:
            d = w.menu32(MN_SWIPE_DIR)
            new = E.next_member_pos(w, s32(pos0 - d), s32(-d))
        elif inp.icon >= 0:
            new = inp.icon
        elif inp.slide != 0:
            new = E.next_member_pos(w, s32(inp.slide + pos0), inp.slide)
        else:
            new = pos0
            cur = _i32(w.gc, L_CURSOR)
            chosen = False
            cols = w.menu32(MN_COLS)
            if inp.trg(K_OK) or tap == cur + 20000:
                if is_list_select(w, cur):
                    w.hook('SE', SE_OK)
                    chosen = True
                else:
                    w.hook('SE', SE_BUZZER)
                nc = cur
            elif inp.rep(K_LEFT):
                nc = cur - 1
            elif inp.rep(K_RIGHT):
                nc = cur + 1
            elif inp.rep(K_UP):
                nc = s32(cur - cols)
            elif inp.rep(K_DOWN):
                nc = s32(cols + cur)
            else:
                nc = tap - 20000 if tap >= 20000 else cur
            if nc >= 0 and nc != _i32(w.gc, L_CURSOR) and nc < _i32(w.gc, L_COUNT):
                w.hook('SE', SE_OK)
                row = cdiv(nc, cols) if cols else 0
                _w32(w.gc, L_CURSOR, nc)
                _scroll_to(w, row)
            if chosen:
                at = _i32(w.gc, L_CURSOR)
                if not is_list_select(w, at):
                    w.hook('SE', SE_BUZZER)
                else:
                    w.hook('SE', SE_OK)
                    sid = _i32(w.gc, L_IDS + 4 * at)
                    ev = w.g8(sid, G_EVENT)
                    if ev:
                        cmo = w.party_member_data(w.menu32(MN_CASTER))
                        if w.g8(sid, G_COST) <= w.mi32(cmo, M_MP):
                            w.hook('CallItemEvent', ev - 1)
                            add_magic_point(w, w.menu32(MN_CASTER), -w.g8(sid, G_COST))
                            return (w.g8(sid, G_USE) >> 4) & 1
                        w.hook('SE', SE_BUZZER)
                        return 0
                    w.set_menu32(MN_STATE, 2)
                    w.hook('ResetWidget')
                    w.set_menu32(MN_TARGET, E.next_member_pos(w, 0, 1))
                    w.hook('ReadMenuImage_All')
        if new == w.menu32(MN_CASTER):
            return 0
        w.hook('SE', SE_OK)
        w.set_menu32(MN_CASTER, new)
        create_member_menu_command(w, w.party_member(new))
        w.set_menu32(MN_CUR, 0)
        w.set_menu32(MN_SCROLL, 0)
        w.set_menu32(MN_ROWS, _i32(w.gc, CMD_N))
        _w32(w.gc, L_TOP, 0)
        _w32(w.gc, L_CURSOR, 0)
        _magic_list(w, new)
        w.set_menu32(MN_STATE, 0)
        w.hook('ResetWidget')
        return 0
    if state == 2:
        return _magic_target(w, inp, pos0)
    if state == 3:
        sid = _i32(w.gc, L_IDS + 4 * _i32(w.gc, L_CURSOR))
        cmo = w.party_member_data(w.menu32(MN_CASTER))
        if w.mi32(cmo, M_MP) < w.g8(sid, G_COST):
            w.set_menu32(MN_STATE, 1)
            w.hook('ResetWidget')
            w.set_menu32(MN_ALL, 0)
            return 0
        w.set_menu32(MN_STATE, 2)
        w.hook('ResetWidget')
        return 0
    return 0


def _magic_target(w: UseWorld, inp: UseInput, pos0: int) -> int:
    wd = w.widget or Widget()
    sid = _i32(w.gc, L_IDS + 4 * _i32(w.gc, L_CURSOR))
    allow = (w.g8(sid, G_TARGET) >> 1) & 1
    w.hook('ReserveSoft', (w.menu32(MN_ALL) + 0xF) & 0xFFFFFFFF if allow else 0, 1)
    cast = False
    if wd.active == 1:
        if wd.kind == 1:
            if w.menu32(MN_ALL) == 0:
                wd.sel = -1
                w.set_menu32(MN_ALL, 1)
                return 0
            wd.sel = -1
            cast = True
        else:
            if wd.kind != 0:
                return 0
            k = wd.row
            if w.party_member(k) == -1:
                return 0
            if wd.sel != k:
                wd.sel = k
                w.set_menu32(MN_ALL, 0)
                return 0
            w.set_menu32(MN_TARGET, k)
            w.set_menu32(MN_ALL, 0)
            cast = True
    else:
        if inp.trg(K_OK):
            cast = True
        else:
            tap = w.menu32(MN_TAP)
            want = B_ALL if w.menu32(MN_ALL) != 0 else w.menu32(MN_TARGET) + 20000
            if tap == want:
                cast = True
            elif inp.trg(K_CANCEL) or tap == B_BACK:
                w.hook('SE', SE_OK)
                w.set_menu32(MN_STATE, 1)
                w.hook('ResetWidget')
                w.set_menu32(MN_ALL, 0)
                return 0
            elif inp.trg(K_ALL) or (w.menu32(MN_ALL) == 1 and inp.rep(K_ALL_HELD)) or tap == B_ALL:
                if not allow:
                    return 0
                w.hook('SE', SE_OK)
                w.set_menu32(MN_ALL, w.menu32(MN_ALL) ^ 1)
                return 0
            else:
                if inp.rep(K_UP) and w.menu32(MN_ALL) == 0:
                    w.hook('SE', SE_OK)
                    new = E.next_member_pos(w, w.menu32(MN_TARGET) - 1, -1)
                elif inp.rep(K_DOWN) and w.menu32(MN_ALL) == 0:
                    w.hook('SE', SE_OK)
                    new = E.next_member_pos(w, w.menu32(MN_TARGET) + 1, 1)
                else:
                    if (tap & 0xFFFFFFFF) >> 3 != 0x9C4:
                        return 0
                    w.hook('SE', SE_OK)
                    w.set_menu32(MN_ALL, 0)
                    w.set_menu32(MN_TARGET, tap - 20000)
                    return 0
                if new != w.menu32(MN_TARGET):
                    w.set_menu32(MN_TARGET, new)
                return 0
    if not cast:
        return 0
    cur, top = _i32(w.gc, L_CURSOR), _i32(w.gc, L_TOP)
    if use_magic(w, _i32(w.gc, L_IDS + 4 * cur), True):
        w.set_menu32(MN_STATE, 3)
        w.hook('ResetWidget')
        make_list_mgc(w, w.party_member(pos0), w.cmd_list[w.menu32(MN_CUR)])
        _w32(w.gc, L_TOP, top)
        _w32(w.gc, L_CURSOR, cur)
        return 0
    w.hook('SE', SE_BUZZER)
    return 0


def open_item_screen(w: UseWorld) -> None:
    """MenuClass::InitMenuMode(3) — the Item screen opens (DEC, fx:~InitMenuMode case 3):
    cursors and +0x24..+0x33 cleared, mode *Use*, no all-target, the bag's sort row
    (GameClass+0x21420) back to 0, the row count (``calc_item_list_select_count``), state 0."""
    struct.pack_into('<qq', w.gc, MENU + 0x24, 0, 0)
    w.set_menu32(MN_ITEM_MODE, 0)
    w.set_menu8(MN_ALL_OK, 0)
    _w32(w.gc, SORT_MODE, 0)
    calc_item_list_select_count(w)
    w.set_menu32(MN_STATE, 0)


def open_magic_screen(w: UseWorld) -> None:
    """MenuClass::InitMenuMode(4) — the Magic screen opens for the member at +0x38 (DEC):
    ``SetMemberEquipStatus``, command cursor 0, ``create_member_menu_command``, the first
    command's spell list, +0xbe8 = the command count, state 0."""
    chara = w.party_member(w.menu32(MN_CASTER))
    w.member_equip_status(chara)
    w.set_menu32(MN_CUR, 0)
    create_member_menu_command(w, chara)
    n = _i32(w.gc, CMD_N)
    if n > 0:
        make_list_mgc(w, chara, w.cmd_list[0])
    w.set_menu32(MN_ROWS, _i32(w.gc, CMD_N))
    w.set_menu32(MN_STATE, 0)
