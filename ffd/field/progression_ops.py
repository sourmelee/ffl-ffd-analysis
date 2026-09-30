"""Event ops that change what members know, their level, JP, job and equipment
(``FieldClass::MoveScript`` fx:125490; ``docs/formats/events.md`` "Progression ops").

The model works on a **GameClass image** (``gc``, a bytearray; member *i* at
0x1a180 + i·0x4c4) and the FieldClass words it needs (:class:`ffd.field.vm_vars.FieldMem`:
bank 2, the work area).  Deep routines are **hooks**, recorded and without effect:
``SetJobStatus`` / ``InitMemberAbilitySlot`` (derived stats, ability slots; the member *index*
is recorded), ``GameClass::ChangeJob``, ``MenuClass::Equip`` / ``UnEquip`` (their result comes
from ``equip_result``), ``GameClass::AddItem``, the debug prints.

* **0x0d** ``[0x0d, member, ability, flags]`` — flags bit 1: the bag's ability-learned table
  (``Learn/ForgetAbilityGlobal``: then ``SetJobStatus`` for members 0..count−1, count =
  GameClass+0x1a17c) else member *m*'s table (+0x9c, 128 bits; then ``InitMemberAbilitySlot``
  + ``SetJobStatus``); bit 0 learn / forget; ids ≥ 128 do nothing.
* **0x0e** ``[0x0e, member, magic s16, flags]`` — the same for magic: the bag's magic table or
  member +0x5c (256 bits); ids ≥ 256 do nothing; no ``SetJobStatus``.
* **0x6d** ``[0x6d, _, job, flags]`` — bit 0: ``LearnJob`` (jobs 0..19) / ``ForgetJob`` (any
  byte: job ≥ 24 clears a bit past the 3-byte mask) on GameClass+0x21524.
* **0x73** ``[0x73, flags, member, amount]`` — ``AddJp``: bit 3 amount indirect, bit 0 every
  member 0..23, else *member* (bit 2 indirect); JP (+0xc0) = clamp(JP + amount, 0, 255), only
  for members whose +0xbc bit 0 is set.
* **0x7c** ``[0x7c, flags, member, level s16]`` — bit 3 level indirect; bit 0: every party
  slot 0..7 of the current side, else *member* (bit 2 indirect; ≥ 24: nothing); bit 1 absolute,
  else relative (level + current).  ``SetLV(m, lv)``: if lv − 1 ≠ the level byte (+0x114,
  signed): level byte = max(0, lv − 1), EXP (+0x38) = the BE32 at *(GameClass+0x213f8) +
  9·level + 7; then ``SetJobStatus``; HP / MP capped at max HP / MP.
* **0x0b** ``[0x0b, mask, member s16, job s16]`` — member < 24 and job learned (``IsLearnJob``):
  ``ChangeJob``; else a debug print.
* **0x09** ``[0x09, force, slot, mask, member s16, item s16]`` — member < 24 (else a print):
  item 0: ``UnEquip(slot, m)``; failing and *force*: the equipment word = 0.  Else
  ``Equip(item, slot, m)``; failing and *force*: ``AddItem(item, −1)``, the equipment word =
  item, then the two-handed rule for the hands (slots 0 / 1; item flag word +0x46 bit 0 of
  the item table GameClass+0x25360): after equipping hand *h*, if the new item or the item in
  the other hand is two-handed, the other hand is unequipped (``UnEquip``; when it returns 0 the
  op zeroes that hand's word itself — as it writes the new item itself when ``Equip`` returns 0
  and *force* is set).

HIGH (ARM, ``tools/field_oracle.py`` family ``prog``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM

MEMBER_BASE, MEMBER_SIZE, MEMBERS = 0x1a180, 0x4c4, 24
M_MAGIC, M_ABIL, M_ENABLE, M_JP, M_LEVEL, M_EXP = 0x5c, 0x9c, 0xbc, 0xc0, 0x114, 0x38
M_HP, M_MP, M_MAXHP, M_MAXMP, M_EQUIP = 0x118, 0x11c, 0x1f0, 0x1f4, 0x4e
JOBS_MASK, BAG_NO, BAG_MAGIC, BAG_ABIL, MEMBER_COUNT = 0x21524, 0x21730, 0x21494, 0x214f4, 0x1a17c
EXP_TABLE_PTR = 0x213f8
PARTY_SIDE, PARTY_TABLE = 0x21424, 0x21428
ITEM_FLAGS = 0x253a6           # u16 at +id·0x60: bit 0 = two-handed


def _r32(gc, o):
    return struct.unpack_from('<i', gc, o)[0]


def _w32(gc, o, v):
    struct.pack_into('<I', gc, o, v & 0xFFFFFFFF)


def _s8(v):
    return v - 0x100 if v & 0x80 else v


def _bit(gc, base, n, on):
    """byte[base + n/8 (C division)] bit (n & 7)."""
    q = n >> 3 if n >= 0 else -((-n) >> 3)
    o = base + q
    if on:
        gc[o] |= 1 << (n & 7)
    else:
        gc[o] &= ~(1 << (n & 7)) & 0xff


def _member(i):
    return MEMBER_BASE + MEMBER_SIZE * i


class Prog:
    """Hooks and inputs of the progression ops."""

    def __init__(self, exp_table=None, equip_result=None):
        self.hooks = []
        self.prints = 0
        self.exp_table = exp_table or (lambda lvl: 0)          # BE32 at table + 9·lvl + 7
        self.equip_result = equip_result or (lambda *a: 0)     # MenuClass::Equip / UnEquip → bool

    def job_status(self, i):
        self.hooks.append(('GameClass::SetJobStatus', i, 0))

    def init_slot(self, i):
        self.hooks.append(('GameClass::InitMemberAbilitySlot', i, 0))


def set_lv(gc, p: Prog, i: int, lv: int) -> None:
    """GameClass::SetLV(i, lv)."""
    m = _member(i)
    if lv - 1 != _s8(gc[m + M_LEVEL]):
        b = max(0, lv - 1) & 0xff
        if _s8(b) < 0:
            raise NotImplementedError('SetLV: a level byte >= 0x80 indexes before the EXP table')
        gc[m + M_LEVEL] = b
        _w32(gc, m + M_EXP, p.exp_table(_s8(b)))
    p.job_status(i)
    _w32(gc, m + M_HP, min(_r32(gc, m + M_MAXHP), _r32(gc, m + M_HP)))
    _w32(gc, m + M_MP, min(_r32(gc, m + M_MAXMP), _r32(gc, m + M_MP)))


def add_jp(gc, i: int, n: int) -> None:
    m = _member(i)
    if gc[m + M_ENABLE] & 1:
        _w32(gc, m + M_JP, max(0, min(0xff, _r32(gc, m + M_JP) + n)))


def _bank2(fm, k):
    return VM._s32(fm.r32(VM.VAR_BASE[2][0] + 4 * k))


def _clear_work(fm):
    for k in range(10):
        fm.w32(VM.WORK + 4 * k, 0)


def _params(fm, op, off, n):
    mask, out = op[off], []
    for j in range(n):
        v = struct.unpack_from('>h', op, off + 1 + 2 * j)[0]
        out.append(_bank2(fm, v) if mask >> j & 1 else v)
    for j, v in enumerate(out):
        fm.w32(VM.WORK + 4 * j, v)
    return out


def _bag(gc):
    return _r32(gc, BAG_NO)


def run_prog_op(gc, fm: VM.FieldMem, op: bytes, p: Prog) -> None:
    code = op[0]
    if code == 0x0e:
        mid, magic, fl = op[1], struct.unpack_from('>h', op, 2)[0], op[4]
        if magic >= 0x100:
            return
        base = BAG_MAGIC + 0x20 * _bag(gc) if fl >> 1 & 1 else _member(mid) + M_MAGIC
        _bit(gc, base, magic, fl & 1)
        return
    if code == 0x0d:
        mid, ab, fl = op[1], op[2], op[3]
        if ab >= 0x80:
            return
        if fl >> 1 & 1:
            _bit(gc, BAG_ABIL + 0x10 * _bag(gc), ab, fl & 1)
            for i in range(_r32(gc, MEMBER_COUNT)):
                p.job_status(i)
        else:
            _bit(gc, _member(mid) + M_ABIL, ab, fl & 1)
            p.init_slot(mid)
            p.job_status(mid)
        return
    if code == 0x6d:
        job, fl = op[2], op[3]
        if fl & 1:
            if job < 20:
                _bit(gc, JOBS_MASK, job, True)
        else:
            _bit(gc, JOBS_MASK, job, False)
        return
    if code == 0x73:
        fl = op[1]
        amount = _bank2(fm, op[3]) if fl >> 3 & 1 else op[3]
        if fl & 1:
            for i in range(MEMBERS):
                add_jp(gc, i, amount)
        else:
            add_jp(gc, _bank2(fm, op[2]) if fl >> 2 & 1 else op[2], amount)
        return
    if code == 0x7c:
        fl = op[1]
        lv = struct.unpack_from('>h', op, 3)[0]
        if fl >> 3 & 1:
            lv = _bank2(fm, lv)
        if fl & 1:
            side = _r32(gc, PARTY_SIDE)
            for s in range(8):
                i = _r32(gc, PARTY_TABLE + 0x20 * side + 4 * s)
                if 0 <= i < MEMBERS:
                    set_lv(gc, p, i, lv if fl >> 1 & 1 else lv + 1 + _s8(gc[_member(i) + M_LEVEL]))
            return
        i = _bank2(fm, op[2]) if fl >> 2 & 1 else op[2]
        if not 0 <= i < MEMBERS:
            return
        set_lv(gc, p, i, lv if fl >> 1 & 1 else lv + _s8(gc[_member(i) + M_LEVEL]) + 1)
        return
    if code == 0x0b:
        _clear_work(fm)
        i, job = _params(fm, op, 1, 2)
        if not 0 <= i < MEMBERS:
            p.prints += 1
            return
        if 0 <= job < 20 and gc[JOBS_MASK + (job >> 3)] >> (job & 7) & 1:
            p.hooks.append(('GameClass::ChangeJob', i, job))
            return
        p.prints += 1
        return
    if code == 0x09:
        force, slot = op[1], op[2]
        _clear_work(fm)
        i, item = _params(fm, op, 3, 2)
        if not 0 <= i < MEMBERS:
            p.prints += 1
            return
        eq = _member(i) + M_EQUIP

        def unequip(k):
            p.hooks.append(('MenuClass::UnEquip', k, i))
            return p.equip_result('unequip', k, i)

        def two_handed(item_id):
            return struct.unpack_from('<H', gc, ITEM_FLAGS + 0x60 * item_id)[0] & 1

        if item == 0:
            if unequip(slot) or not force:
                return
            struct.pack_into('<h', gc, eq + 2 * slot, 0)
            return
        p.hooks.append(('MenuClass::Equip', item, slot, i))
        if p.equip_result('equip', item, slot, i) or not force:
            return
        p.hooks.append(('GameClass::AddItem', item, -1))
        struct.pack_into('<h', gc, eq + 2 * slot, item)
        if not two_handed(item):
            if slot == 0:
                other = struct.unpack_from('<h', gc, eq + 2)[0]
                if two_handed(other) and not unequip(1):
                    struct.pack_into('<h', gc, eq + 2, 0)
                return
            if slot != 1 or not two_handed(struct.unpack_from('<h', gc, eq)[0]):
                return
        elif slot != 1:
            if slot == 0 and not unequip(1):
                struct.pack_into('<h', gc, eq + 2, 0)
            return
        if not unequip(0):                      # a two-handed item in slot 1 empties slot 0
            struct.pack_into('<h', gc, eq, 0)
        return
    raise NotImplementedError(f'progression op 0x{code:02x}')
