"""Battle parameters from game data — how a BTLACT is filled.

* :func:`member_equip_status` — the battle half of ``GameClass::SetMemberEquipStatus``
  fx:138746 (equipment, weapon hands, stat bonuses, clamps): MEMBER_STATUS base
  stats + equipped items -> the member's battle totals (+0x1f0..+0x260).
* :func:`member_to_btlact` — ``BattleClass::SetMemberStatus`` fx:75543.
* :func:`btl_equip_param` — ``BattleClass::SetBtlEquipParam`` fx:75605 (hand items).
* :func:`enemy_to_btlact` — the numeric part of ``BattleClass::SetBtlEnemyParam``
  fx:79679.

All oracle-verified (``tools/battle_oracle.py diff --cases equip,member,equipparam,enemy``).
"""

from __future__ import annotations

from .actor import Battle, Btlact, Member, Monster
from .cint import cdiv, param_limit_adjust, s32


def _i16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def member_equip_status(bt: Battle, m: Member, abilities=None, recollect_stats=None,
                        job_equip_mask=0, passive=None):
    """Battle totals of one member (SetMemberEquipStatus minus the castable-spell pass).

    Inputs read from ``m``: level byte +0x114, dominant hand +0x33, base stats
    +0x1d4..+0x1ec (HP, MP, STR, SPD, VIT, INT, MND), equipment +0x4e..+0x56
    (slot 0/1 = hands), selected ability list +0x310/+0x312.
    ``passive(m)`` stands for SetMemberPassiveAbility: it runs after +0x124,
    +0x12c, +0x130 and the modifier block +0x138..+0x1b7 are zeroed and fills
    them (+0x12c bit1 two-hand grip, bit2 dual wield, bit3 Recollect stats).
    ``abilities``: {ability id: (stat_mask, flat, pct, command)} from the ability
    struct (+0x11, +0x12, +0x13, +0x16).
    ``recollect_stats``: GameClass+0x4deb4..+0x4dec4 (STR..MND) used when
    +0x12c bit3 is set.  ``job_equip_mask``: job struct +0x18 -> +0x128.
    """
    abilities = abilities or {}
    lv = m.get(0x114, 'i8') + 1
    for off in (0x124, 0x130, 0x12c):
        m.set32(off, 0)
    m.b[0x138:0x1b8] = bytes(0x80)
    m.set32(0x128, job_equip_mask)
    if passive is not None:
        passive(m)
    n_sel = m.get(0x310, 'i16')
    sel = [m.get(0x312 + 2 * i, 'i16') for i in range(max(0, n_sel))]
    m.b[0x412:0x494] = bytes(0x82)                     # battle command list
    cnt = 0
    for aid in sel:
        cmd = abilities.get(aid, (0, 0, 0, 0))[3]
        if cmd:
            m.put(0x414 + 2 * cnt, cmd, 'u16')
            cnt += 1
            m.put(0x412, cnt, 'u16')
    for cmd in (2, 3, 4):                               # Item, Defend, Change
        m.put(0x412, cnt + 1, 'u16')
        m.put(0x414 + 2 * cnt, cmd, 'u16')
        cnt += 1
    flags = m.u32(0x12c)
    if (flags >> 3) & 1:
        rs = recollect_stats or [0] * 5
        for k in range(5):
            m.set32(0x1dc + 4 * k, min(0xff, rs[k]))
    # +0x1f0.. = base; snapshot for % bonuses
    for k in range(7):
        m.set32(0x1f0 + 4 * k, m.i32(0x1d4 + 4 * k))
    snap = [m.i32(0x1d4 + 4 * k) for k in range(7)]
    n_sel = m.get(0x310, 'i16')
    for aid in sel:
        mask, flat, pct, _cmd = abilities.get(aid, (0, 0, 0, 0))
        for k in range(8):
            if (mask >> k) & 1:
                off = 0x1f0 + 4 * k
                m.set32(off, s32(m.i32(off) + flat))
                if pct:
                    snapk = snap[k] if k < 7 else 0
                    m.set32(off, s32(m.i32(off) + max(1, cdiv(s32(snapk * pct), 100))))
    for off in (0x244, 0x248, 0x24c, 0x250, 0x23c, 0x240, 0x254, 0x20c, 0x260,
                0x214, 0x218, 0x21c, 0x220, 0x224, 0x228, 0x22c, 0x230, 0x234):
        m.set32(off, 0)
    m.set32(0x25c, m.u32(0x124))
    unarmed = True
    items = [m.get(0x4e + 2 * s, 'i16') for s in range(5)]
    for slot, iid in enumerate(items):
        if iid == 0:
            continue
        it = bt.item(iid & 0xFFFF)
        t = it.type
        if 0x10 <= t < 0x18:                              # armour (shields in hands too)
            for k, off in enumerate((0x214, 0x218, 0x21c, 0x220)):
                m.set32(off, s32(m.i32(off) + it.get(0x38 + 2 * k, 'i16')))
            for k, off in enumerate((0x246, 0x248, 0x24a, 0x24c)):
                m.put(off, m.get(off, 'u16') | it.b[0x29 + k], 'u16')
            m.put(0x252, m.get(0x252, 'u16') | it.b[0x31], 'u16')
            m.set32(0x25c, m.u32(0x25c) | (it.get(0x2e, 'i16') & 0xFFFFFFFF))
            if slot < 2:
                m.put(0x240 + 2 * slot, t, 'u16')
        elif t < 0x1a and ((1 << t) & 0x3000001):          # type 0 / 24 / 25: no stats
            if slot < 2:
                m.put(0x240 + 2 * slot, t, 'u16')
        else:                                             # weapon (or other)
            unarmed = False
            if slot < 2:
                h = 2 * slot
                m.put(0x224 + h, m.get(0x224 + h, 'i16') + it.get(0x38, 'i16'), 'u16')
                m.put(0x228 + h, m.get(0x228 + h, 'i16') + it.get(0x3a, 'i16'), 'u16')
                m.put(0x230 + h, m.get(0x230 + h, 'u16') | it.b[0x31], 'u16')
                m.put(0x22c + h, m.get(0x22c + h, 'u16') | it.b[0x28], 'u16')
                m.put(0x23c + h, iid, 'u16')
                m.put(0x238 + h, it.b[0x30], 'u16')
                m.put(0x234 + h, m.get(0x234 + h, 'u16') | it.get(0x2e, 'u16'), 'u16')
                m.put(0x240 + h, t, 'u16')
        for k in range(5):                                # stat bonuses, clamp 1..255
            off = 0x1f8 + 4 * k
            m.set32(off, min(0xff, max(1, s32(m.i32(off) + it.get(0x40 + 2 * k, 'i16')))))
        m.set32(0x260, m.u32(0x260) | it.u32(0x34))
        mt = it.get(0x4a, 'u16')
        if _i16(mt) < 1:
            continue
        off = 0x138 + 4 * mt
        mv = it.get(0x4c, 'i16')
        if (mt & 0xfffe) == 0x1a:
            m.set32(off, max(m.i32(off), mv))
        else:
            m.set32(off, s32(m.i32(off) + mv))
    hit_sum = 0
    n = 0
    for hand in (0, 1):
        this_id = items[hand]
        other_id = items[1 - hand]
        h = 2 * hand
        active = False
        ty = m.get(0x240 + h, 'u16')
        if 1 <= ty <= 15:
            s = param_limit_adjust(m.i32(0x1f8))
            sp = param_limit_adjust(m.i32(0x1fc))
            atk = _i16(m.get(0x224 + h, 'i16') + cdiv(s + lv, 8) + 2)
            m.put(0x224 + h, atk, 'u16')
            m.put(0x228 + h, m.get(0x228 + h, 'i16') + cdiv(sp + lv, 16), 'u16')
            fl = m.u32(0x12c)
            active = True
            if ((fl >> 2) & 1) == 0 or other_id == 0:
                if (fl >> 1) & 1 and other_id == 0:
                    if (bt.item(this_id & 0xFFFF).flags >> 1) & 1:
                        atk = _i16(cdiv(atk + atk * 2, 2))
                        m.put(0x224 + h, atk, 'u16')
            else:
                oi = bt.item(other_id & 0xFFFF)
                if (1 <= oi.type <= 15 and (bt.item(this_id & 0xFFFF).flags >> 2) & 1
                        and (oi.flags >> 2) & 1):
                    atk = _i16(cdiv(atk + atk * 2, 4))
                    m.put(0x224 + h, atk, 'u16')
        else:
            if unarmed:
                if m.get(0x23c + h, 'i16') >= 0 and hand == m.b[0x33]:
                    active = True
                    m.put(0x240 + h, 0, 'u16')
                    s = param_limit_adjust(m.i32(0x1f8))
                    sp = param_limit_adjust(m.i32(0x1fc))
                    m.put(0x224 + h, cdiv(s + lv, 8) + 2, 'u16')
                    m.put(0x228 + h, cdiv(sp + lv, 16) + 0x50, 'u16')
            else:
                m.put(0x23c + h, -1, 'u16')
        m.put(0x224 + h, max(0, m.get(0x224 + h, 'i16')), 'u16')
        m.put(0x228 + h, max(0, m.get(0x228 + h, 'i16')), 'u16')
        if active:
            hit_sum += m.get(0x228 + h, 'i16')
            n += 1
            m.put(0x244, m.get(0x244, 'u16') | m.get(0x22c + h, 'u16'), 'u16')
            m.set32(0x20c, s32(m.i32(0x20c) + m.get(0x224 + h, 'i16')))
            m.put(0x24e, m.get(0x24e, 'u16') | m.get(0x230 + h, 'u16'), 'u16')
            m.set32(0x254, m.u32(0x254) | (m.get(0x234 + h, 'i16') & 0xFFFFFFFF))
    hit = hit_sum if n <= 1 else cdiv(hit_sum, n)
    m.set32(0x20c, max(0, m.i32(0x20c)))
    m.set32(0x210, max(0, hit))
    for off in (0x214, 0x21c, 0x218, 0x220):
        m.set32(off, max(0, m.i32(off)))
    m.set32(0x1f0, min(9999, m.i32(0x1f0)))
    m.set32(0x1f4, min(999, m.i32(0x1f4)))
    for k in range(5):
        m.set32(0x1f8 + 4 * k, min(0xff, m.i32(0x1f8 + 4 * k)))
    m.set32(0x118, min(m.i32(0x118), m.i32(0x1f0)))     # current HP / MP <= max
    m.set32(0x11c, min(m.i32(0x11c), m.i32(0x1f4)))
    m.b[0x2b4:0x2f4] = bytes(0x40)                      # learned-spell bitmap (rebuilt next)
    m.b[0x264:0x28c] = bytes(0x28)                      # castable counts per category
    return m


def member_to_btlact(a: Btlact, m: Member, member_id: int):
    """BattleClass::SetMemberStatus fx:75543 (the BTLACT +0x8 pointer is ``a.member``)."""
    object.__setattr__(a, 'member', m)
    a.level = m.get(0x114, 'i8') + 1
    a.max_hp = m.i32(0x1f0)
    a.max_mp = m.i32(0x1f4)
    a.str = param_limit_adjust(m.i32(0x1f8))
    a.vit = param_limit_adjust(m.i32(0x200))
    a.int = param_limit_adjust(m.i32(0x204))
    a.mnd = param_limit_adjust(m.i32(0x208))
    a.weapon_atk = m.i32(0x20c)
    a.hit = m.i32(0x210)
    a.defense = m.i32(0x214)
    a.evade = m.i32(0x218)
    a.mdef = m.i32(0x21c)
    a.mevade = m.i32(0x220)
    a.spd = param_limit_adjust(m.i32(0x1fc))
    for k in range(8):                                 # element / race words (s16)
        a.set32(0x6c + 4 * k, m.get(0x244 + 2 * k, 'i16'))
    a.set32(0x8c, m.u32(0x254))
    a.set32(0x90, m.u32(0x258))
    a.set32(0x94, m.u32(0x25c))
    a.set32(0x98, 0)
    a.set32(0x9c, m.u32(0x260))
    return a


def btl_equip_param(bt: Battle, a: Btlact, hand_items):
    """BattleClass::SetBtlEquipParam fx:75605 — hand items and hand mode.

    ``hand_items``: (member +0x4e, +0x50) for the party, monster +0x4a/+0x4c
    (body[60..63]) for enemies.  hand_mode bit0/bit1 = hand 0/1 holds a weapon;
    with no weapon: 1 << dominant hand (party) or 1 (enemies).
    """
    i0, i1 = _i16(hand_items[0]), _i16(hand_items[1])
    a.hand1_type = 0
    a.hand0_type = 0
    a.hand0_item = i0
    a.hand1_item = i1
    it0, it1 = bt.item(i0), bt.item(i1)
    if it0 is None or it1 is None:              # GetItemData(id > 0x27f) = NULL, then +0x10 is read
        from .actor import OriginalNullDeref
        raise OriginalNullDeref(f'SetBtlEquipParam: hand item {i0 if it0 is None else i1} outside the item table')
    w0 = it0 if (it0 is not None and 1 <= it0.type <= 15) else None
    w1 = it1 if (it1 is not None and 1 <= it1.type <= 15) else None
    a.hand_mode = 0
    if w0 is None and w1 is None:
        mode = 1 << (a.member.b[0x33] & 31) if a.side == 0 else 1
        a.dual_armed = 0
    else:
        a.dual_armed = 1 if (w0 is not None and w1 is not None) else 0
        if w0 is None:
            mode = 2
        else:
            mode = 3
            a.hand0_type = w0.type
            a.hand_mode = 1
        if w1 is None:
            return a
        a.hand1_type = w1.type
    a.hand_mode = mode
    return a


def enemy_to_btlact(bt: Battle, a: Btlact, mon: Monster, monster_id: int, spd_rand=None):
    """BattleClass::SetBtlEnemyParam fx:79679 — the numeric fields (model/animation omitted).

    Rand: one draw ``Rand(spd_max - spd_min + 1)`` when spd_max > spd_min.
    The auto statuses (+0x9c) are then applied with SetMagicStatus(bit, 10).
    """
    a.present = 1
    a.member_id = monster_id
    a.side = 1
    a.monster_id = monster_id
    lv = mon.level
    hp = mon.hp
    a.level = lv
    a.hp = hp
    a.weapon_atk = mon.weapon_atk
    a.enemy_power = mon.power
    a.hit = mon.hit
    a.defense = mon.defense
    a.evade = mon.evade
    a.mdef = mon.mdef
    a.mevade = mon.mevade
    a.speed_factor = 0x10
    a.atk_factor = 0x20
    a.phys_taken = 0x20
    a.spd = mon.spd_min
    a.mag_taken = 0x20
    a.phys_taken_pct = mon.phys_taken_pct
    a.str = lv
    a.vit = lv
    a.mag_taken_pct = mon.mag_taken_pct
    a.int = mon.magic_stat
    a.mnd = mon.magic_stat
    a.max_hp = hp
    a.max_mp = cdiv(hp, 8)
    a.mp = cdiv(hp, 8)
    a.enemy_flags = mon.flags & 6
    d = mon.spd_max - mon.spd_min
    if d > 0:
        a.spd = a.spd + bt.rand(d + 1)
    a.atk_element = 0
    a.elem_weak = mon.elem_weak
    a.elem_half = mon.elem_half
    a.elem_null = mon.elem_null
    a.elem_absorb = mon.elem_absorb
    a.race = mon.race
    a.race_resist = 0
    a.add_status = mon.add_status
    a.race_killer = mon.race
    a.add_status_rate = mon.add_status_rate
    a.status_immune = mon.status_immune
    a.timed_immune = mon.timed_immune
    a.auto_timed = mon.auto_timed
    if mon.auto_timed & 1:
        a.or32(0xb4, 0x2000)
    if mon.flags & 1:
        a.or32(0xbc, 0x2000)
    if mon.steal_rate == 0 or mon.steal_item < 1:
        a.or32(0xc0, 2)
    if mon.gil < 1:
        a.or32(0xc0, 1)
    a.set32(0x1c, mon.model_sub - 1)                  # s8 body[59] - 1
    return a


#: Non-zero bytes left by ``BTLACT::Init`` on a zeroed actor (ARM-extracted:
#: tools/battle_oracle.py runs Init natively).  (offset, u32 value)
INIT_DEFAULTS = (
    [(0x18, 0xffffffff), (0xa8, 100), (0x13c, 100), (0x140, 0x20), (0x144, 0x20),
     (0x148, 100), (0x14c, 0x20), (0x150, 100), (0x160, 0xffffffff), (0x164, 0xffffffff),
     (0x168, 0xffffffff)]
    + [(o, 0xffffffff) for o in range(0x2b4, 0x3b4, 4)]      # command menu (-1 terminated)
    + [(o, 0xffffffff) for o in range(0x3f8, 0x408, 4)]      # Memorandom picks
    + [(0x46c, 0xffffffff), (0x470, 0xffffffff), (0x4f8, 0xffffffff), (0x4fc, 0xffffffff),
       (0x504, 0x100), (0x620, 0xffffffff), (0x624, 0xffffffff), (0x62c, 0x10101), (0x630, 1)])


#: The byte ranges BTLACT::Init writes (ARM-extracted: an actor filled with 0xAA / 0x55,
#: then Init).  It does **not** touch +0x1..+0x17 (party slot, member pointer, member id,
#: side), act2 +0xc4, +0x15d..+0x15f, +0x174, the menu count +0x2b0, +0x444, +0x48c,
#: +0x4c0..+0x4cf, +0x4d4, +0x4e0..+0x4e7, +0x500, +0x507, +0x60c, +0x633, the two
#: MtxAnmCtrl blocks +0x650..+0x833 (their own Initialize, presentation), +0x835..+0x837,
#: +0x83e.  Within the ranges the values are 0 except INIT_DEFAULTS.
INIT_RANGES = ((0x0, 0x1), (0x18, 0xc4), (0xc8, 0x155), (0x158, 0x15d), (0x160, 0x174),
               (0x178, 0x2b0), (0x2b4, 0x444), (0x448, 0x48c), (0x490, 0x4c0), (0x4d0, 0x4d4),
               (0x4d8, 0x4e0), (0x4e8, 0x500), (0x504, 0x507), (0x508, 0x60c), (0x610, 0x633),
               (0x634, 0x650), (0x834, 0x835), (0x838, 0x83e))


def btlact_init(a: Btlact = None) -> Btlact:
    """BTLACT::Init: the ranges it writes are reset to the defaults every actor starts
    from; the rest of the actor is kept (a fresh actor is all zero there anyway)."""
    a = a or Btlact()
    for lo, hi in INIT_RANGES:
        a.b[lo:hi] = _INIT_IMAGE[lo:hi]
    return a


def _init_image() -> bytes:
    """The bytes BTLACT::Init leaves inside INIT_RANGES (zero + INIT_DEFAULTS; the 32-bit
    defaults at +0x504 / +0x630 are clipped by the ranges: +0x507 / +0x633 are kept)."""
    img = bytearray(0x840)
    for off, v in INIT_DEFAULTS:
        img[off:off + 4] = (v & 0xFFFFFFFF).to_bytes(4, 'little')
    return bytes(img)


_INIT_IMAGE = _init_image()


def set_btl_player_param(bt: Battle, a: Btlact, chara: int) -> None:
    """BattleClass::SetBtlPlayerParam fx:79351 as called on a live actor (BSC JOIN_PARTY):
    a fresh MtxObjCtrl from the object manager's pool (presentation — the model gives the
    actor a zeroed object, as the oracle's pool holds), actor id / side / present, the base
    y position by GameClass+8 (1: slot·50 + 108; 0: (210 / party count)·slot + 80; else
    kept), ``GameClass::SetJobStatus(member, false)`` (stubbed here: the job model is
    verified on its own, :mod:`ffd.jobs.progression`), then :func:`player_to_btlact`
    (SetMemberStatus and the rest).  ``chara < 0`` → nothing.  ARM (kind ``ai``)."""
    if chara < 0:
        return
    m = bt.member_record(chara)
    bt.hook('GetObjManager')
    if bt.obj_pool is not None:                 # the pool's free list is popped unchecked
        if bt.obj_pool <= 0:
            from .actor import OriginalNullDeref
            raise OriginalNullDeref('SetBtlPlayerParam: object pool empty')
        bt.obj_pool -= 1
    object.__setattr__(a, 'obj_visible', 0)
    object.__setattr__(a, 'obj_size', (0.0, 0.0))
    object.__setattr__(a, 'obj_box', (0.0, 0.0))
    object.__setattr__(a, 'obj_pos', [0.0, 0.0, 0.0, 0.0])
    a.member_id = chara
    a.side = 0
    a.present = 1
    if bt.game_mode == 1:
        a.set32(0x640, s32(a.party_slot * 0x32 + 0x6c))
    elif bt.game_mode == 0:
        n = bt.party_count & 0xFFFFFFFF
        a.set32(0x640, s32((0xd2 // n if n else 0) * a.party_slot + 0x50))
    bt.hook('GameClass::SetJobStatus')
    player_to_btlact(bt, a, m, chara)


def player_to_btlact(bt: Battle, a: Btlact, m: Member, member_id: int):
    """Numeric part of BattleClass::SetBtlPlayerParam fx:79351 (after BTLACT::Init).

    SetJobStatus/SetMemberEquipStatus must already have produced the member's
    totals (:func:`member_equip_status`).  MEDIUM-HIGH: the order below is read
    from the decompile; every callee it relies on is ARM-verified.
    """
    from .status import calc_my_timer
    a.member_id = member_id
    a.side = 0
    a.present = 1
    member_to_btlact(a, m, member_id)
    a.hp = m.i32(0x118)
    a.mp = m.i32(0x11c)
    a.atk_factor = 0x20
    a.phys_taken = 0x20
    a.speed_factor = 0x10
    a.mag_taken = 0x20
    a.row = m.i32(0x134)
    a.status = m.u32(0x120)                          # the member's persistent status word
    crit = int(a.hp <= cdiv(a.max_hp, 8))
    st = a.state
    a.state = (st & 0xc0000000) | (st & 0x1fffffff) | (crit << 29)
    bt.hook('SetBtlPlayerAbility')
    bt.hook('SetBtlPlayerModel')
    bt.hook('SetStatusPal')
    if a.status & 1:                                  # poisoned: first tick timer
        v = s32(calc_my_timer(bt, a) * 5)
        a.set32(0x1d8, cdiv(v, 4))
    a.b[0x834] = 1
    a.set32(0x838, 0xffffffff)
    btl_equip_param(bt, a, (m.get(0x4e, 'i16'), m.get(0x50, 'i16')))
    return a
