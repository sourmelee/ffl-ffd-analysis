"""Party-data event ops: merging the item bags, the Recollect memory counters, a member
field, the encounter effect (``FieldClass::MoveScript`` fx:125490; ``docs/formats/events.md``
"Party-data ops").

* **0x6f MergePartyData** → ``GameClass::MargePartyData``: bag 0's gil = min(gil₀ + gil₁ +
  gil₂ (32-bit), 99 999 999), bags 1 / 2's gil = 0; ``MargeItem`` (bags 1 and 2 added into bag
  0 item by item — quantities clamped to 0..99, items of type 0x19 never stored — then all
  three bags re-sorted by ``SortItem``); bag 0's magic- and ability-learned tables |= bags 1
  and 2's, which are cleared.  The bag in use becomes 0.
* ``SortItem(bag)`` rebuilds the bag's slot list from its quantities alone: every item with a
  quantity > 0 and type < 0x19 (others get quantity 0) sorted by a 64-bit key (row, type,
  class, ``MenuClass::CalcSortValue``, id — see ``sort_key``); ``QuickSort`` leaves its work
  stack in GameClass+0x199c0..+0x19ec3 (scratch, not modelled) and every sort key slot
  GameClass+0x185c0 + 8·id at 0x7fffffff for an empty bag.
* **0x7b SetPartyMemory** ``[0x7b, flags, index, value s16]`` — bit 3 value indirect; bit 0
  memories 0..4, else *index* (bit 2 indirect); bit 1 absolute, else relative: memory =
  clamp(memory + Δ, 10, 255) (``SetMemory``); every call re-runs ``SetMemberEquipStatus`` for
  members 0..7 (a hook).
* **0xab** ``[0xab, mask, member s16, value s16]`` — member +0x58 = value (no bounds check).
* **0x74 SetEncountEffect** ``[0x74, effect, s16 (ignored)]`` — FieldClass+0xfb8c.. from the
  ``.so`` tables ``s_EncountEffectTimes / FadeStarts / Flags`` (4 entries each; an input).

HIGH (ARM, ``tools/field_oracle.py`` family ``pdata``).
"""

from __future__ import annotations

import struct

from . import vm_vars as VM

MEMBER_BASE, MEMBER_SIZE = 0x1a180, 0x4c4
GIL, BAG_NO, BAG_QTY, BAG_LIST, BAG_STRIDE, BAG_SLOTS = 0x21488, 0x21730, 0x21734, 0x23534, 0xa00, 640
BAG_PTRS = (0x25338, 0x25340)
MAGIC_TAB, ABIL_TAB = 0x21494, 0x214f4
ITEMS, ITEM_SIZE = 0x25380, 0x60
SORT_MODE, SORT_KEYS = 0x21420, 0x185c0
MEMORY = 0x4deb4
ENC = 0xfb8c                    # FieldClass: effect, +4, +8, +0xc, +0x10, +0x14
GIL_MAX, QTY_MAX = 99_999_999, 99


def _r32(b, o):
    return struct.unpack_from('<i', b, o)[0]


def _w32(b, o, v):
    struct.pack_into('<I', b, o, v & 0xFFFFFFFF)


def _s32(v):
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def _cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def calc_sort_value(rec: bytes, order_table) -> int:
    """MenuClass::CalcSortValue(item, 0, 100)."""
    t = rec[0x10]
    if not 1 <= t <= 23:
        c = rec[0x18]
        return order_table[c] << 8 if c < 0x12 else 0xffff
    return _s32(struct.unpack_from('<h', rec, 0x3a)[0] + struct.unpack_from('<h', rec, 0x38)[0] * 0x100)


def sort_key(gc, iid: int, order_table) -> int:
    """SortItem's signed 64-bit key of item *iid* (type < 0x19)."""
    rec = bytes(gc[ITEMS + ITEM_SIZE * iid:ITEMS + ITEM_SIZE * (iid + 1)])
    t = rec[0x10]
    cls = 0
    if t == 0:
        f = struct.unpack_from('<H', rec, 0x20)[0]
        cls = 0x300_0000_0000
        if f & 8:
            cls = 0x100_0000_0000
        if f & 1:
            cls = 0
        if f & 0x200:
            cls = 0x200_0000_0000
    l2 = 5 if (t & 0xf8) == 0x10 else 3
    l3 = 4 if 0 <= t - 1 <= 0xd else l2
    x = l3 - _r32(gc, SORT_MODE)
    row = (x - 3 * _cdiv(x, 3)) & 0xFFFFFFFF
    key = (iid | t << 52) + cls + (row << 60) + calc_sort_value(rec, order_table) * 0x400
    key &= (1 << 64) - 1
    return key - (1 << 64) if key >> 63 else key


def sort_item(gc, bag: int, order_table) -> None:
    """GameClass::SortItem(bag)."""
    qty, lst = BAG_QTY + BAG_STRIDE * bag, BAG_LIST + BAG_STRIDE * bag
    keyed = []
    for iid in range(BAG_SLOTS):
        struct.pack_into('<q', gc, SORT_KEYS + 8 * iid, 0x7fffffff)
        if _r32(gc, qty + 4 * iid) > 0:
            if gc[ITEMS + ITEM_SIZE * iid + 0x10] < 0x19:
                keyed.append((sort_key(gc, iid, order_table), iid))
            else:
                _w32(gc, qty + 4 * iid, 0)
    keyed.sort()
    for pos, (k, iid) in enumerate(keyed):
        struct.pack_into('<q', gc, SORT_KEYS + 8 * pos, k)
        _w32(gc, lst + 4 * pos, iid)
    for pos in range(len(keyed), BAG_SLOTS):
        _w32(gc, lst + 4 * pos, 0)


def _set_bag(gc, bag, gc_addr=0):
    _w32(gc, BAG_NO, bag)
    struct.pack_into('<Q', gc, BAG_PTRS[0], (gc_addr + BAG_QTY + BAG_STRIDE * bag) & (1 << 64) - 1)
    struct.pack_into('<Q', gc, BAG_PTRS[1], (gc_addr + BAG_LIST + BAG_STRIDE * bag) & (1 << 64) - 1)


def merge_item(gc, order_table, gc_addr=0) -> None:
    """GameClass::MargeItem."""
    _set_bag(gc, 0, gc_addr)
    for src in (1, 2):
        for iid in range(BAG_SLOTS):
            o = BAG_QTY + BAG_STRIDE * src + 4 * iid
            n = _r32(gc, o)
            if n <= 0:
                continue
            if gc[ITEMS + ITEM_SIZE * iid + 0x10] != 0x19:
                q = _r32(gc, BAG_QTY + 4 * iid)
                new = max(min(_s32(q + n), QTY_MAX), 0)
                _w32(gc, BAG_QTY + 4 * iid, new)
                # (the slot-list bookkeeping here is rebuilt by SortItem below)
            _w32(gc, o, 0)
    for bag in range(3):
        sort_item(gc, bag, order_table)


def merge_party_data(gc, order_table, gc_addr=0) -> None:
    """GameClass::MargePartyData."""
    total = _s32(_r32(gc, GIL) + _r32(gc, GIL + 4) + _r32(gc, GIL + 8))
    _w32(gc, GIL + 4, 0)
    _w32(gc, GIL + 8, 0)
    _w32(gc, GIL, min(total, GIL_MAX))
    merge_item(gc, order_table, gc_addr)
    for base, size in ((MAGIC_TAB, 0x20), (ABIL_TAB, 0x10)):
        for k in range(size):
            gc[base + k] |= gc[base + size + k] | gc[base + 2 * size + k]
        gc[base + size:base + 3 * size] = bytes(2 * size)


def set_memory(gc, i: int, delta: int) -> None:
    """GameClass::SetMemory: clamp(memory + delta, 10, 255)."""
    o = MEMORY + 4 * i
    _w32(gc, o, max(min(_s32(_r32(gc, o) + delta), 0xff), 10))


def _bank2(fm, k):
    return VM._s32(fm.r32(VM.VAR_BASE[2][0] + 4 * k))


def run_pdata_op(gc, fm: VM.FieldMem, op: bytes, hooks: list, order_table=(0,) * 18,
                 enc_tables=None, gc_addr=0) -> None:
    code = op[0]
    if code == 0x6f:
        merge_party_data(gc, order_table, gc_addr)
        return
    if code == 0x7b:
        fl, idx = op[1], op[2]
        v = struct.unpack_from('>h', op, 3)[0]
        if fl >> 3 & 1:
            v = _bank2(fm, v)
        absolute = fl >> 1 & 1
        targets = range(5) if fl & 1 else [_bank2(fm, idx) if fl >> 2 & 1 else idx]
        for i in targets:
            cur = _r32(gc, MEMORY + 4 * i) if absolute else 0
            set_memory(gc, i, v - cur)
            for m in range(8):
                hooks.append(('GameClass::SetMemberEquipStatus', m))
        return
    if code == 0xab:
        for k in range(10):
            fm.w32(VM.WORK + 4 * k, 0)
        m = struct.unpack_from('>h', op, 2)[0]
        if op[1] & 1:
            m = _bank2(fm, m)
        fm.w32(VM.WORK, m)
        if not 0 <= m < 24:
            raise NotImplementedError('op 0xab: member outside 0..23 writes outside the member table')
        _w32(gc, MEMBER_BASE + MEMBER_SIZE * m + 0x58, struct.unpack_from('>h', op, 4)[0])
        return
    if code == 0x74:
        n = op[1]
        times, fades, flags = enc_tables
        if n >= len(times):
            raise NotImplementedError('op 0x74: effect outside the 4-entry tables')
        t3 = times[n] * 3
        fm.w32(ENC, n)
        fm.w32(ENC + 4, 0)
        fm.w32(ENC + 8, (t3 + 1 if t3 < 0 else t3) >> 1)
        fm.w32(ENC + 0xc, fades[n])
        fm.w32(ENC + 0x10, flags[n])
        fm.w32(ENC + 0x14, 0)
        return
    raise NotImplementedError(f'party-data op 0x{code:02x}')
