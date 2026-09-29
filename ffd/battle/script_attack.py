"""The battle-script ``ATTACK`` op (0x6E) and the native glue it calls.

Reference model of the machine code (``libjniproxy.so``; ARM-verified with
``tools/battle_oracle.py`` cases ``atkstat`` … ``bscatk``).  Monster AI and
bank-1 action scripts (``ffd.bsc``) use this op to deal damage without going
through the ordinary command / spell pipeline.

Operands (after ``6E``): ``[1] sub, [2] flag, [3] p3, [4] ind, [5..6] power``
(``power = var[power]`` when ``ind == 1``), then per sub-op:

====  =====================  =============================================================
sub   operands               native path
====  =====================  =============================================================
0     u8 element, u8 race,   ``SetUseWeaponParam(a, a.hand_in_use)``, overrides,
      s16 status             ``BSC_SetAttackStatus``, ``SetTargetNormalPhysicAttack(a, flag)``
1     u8 ind2, s16 base,     overrides, ``BSC_SetAttackStatus``,
      u8 element, u8 race,   ``SetTargetNormalMagicAttack(a, use_int=True, heal=flag, base)``
      s16 status
2     (as 1)                 as 1 with ``use_int=False`` (MND)
3     s16 magic              ``a.magic = magic; SetActionMagicAttack(a)`` when magic > 0
4     formula                ``ATK_FORMULA``: per *resolved* target, BSC value × power % ± spread
5     s16 what               ``ATK_STEAL``: per resolved target, 1 gil / 2 the steal item
====  =====================  =============================================================

``a`` is the frame's *selected* actor (``BC+0x81dc``); nothing happens when it
is not a battle actor (slot ≥ 13).  Sub-ops 0–2 write the overrides
``+0xa8 = power`` (``dmg_rate``), ``+0xac = element``, ``+0xb0 = race`` and
afterwards reset them (``+0xa8 = 100``, ``+0xac = 0``, ``+0xb0 = 0``) together
with ``BSC_ClearAttackStatus`` — the attack-status bits never outlive the op.
"""

from __future__ import annotations

from typing import Callable, Optional, Sequence

from .actor import Battle, Btlact, deref
from .cint import cdiv, s32
from . import magic as MG
from . import physical as P

#: ``BSC_SetAttackStatus`` bit -> (word offset, bit set, meaning).  Bit 12 clears
#: act bit 11 instead of setting anything.
ATTACK_STATUS_BITS = {
    0: (0xb8, 13, 'sure hit'),
    1: (0xb8, 14, 'ignore defence (and Shell/MDEF for magic)'),
    2: (0xb8, 15, 'no row penalty'),
    3: (0xc0, 5, 'MP damage'),
    4: (0xc0, 6, 'heal'),
    5: (0xc0, 7, 'drain'),
    6: (0xc0, 11, 'may critical'),
    7: (0xc0, 12, 'weapon on-hit status'),
    8: (0xc0, 13, 'fails on boss-class targets (+0xa4)'),
    9: (0xc0, 14, 'misses Float'),
    10: (0xc0, 15, 'weapon specials'),
    11: (0xc0, 18, 'override element only'),
    12: (0xc0, -11, 'no critical (clears act bit 11)'),
}

STATE_CLEAR = 0xffff1fff        # BSC_ClearAttackStatus: state bits 13..15
ACT_CLEAR = 0xfffb071f          # act bits 5..7, 11..15, 18

#: op length per sub-op (including the 7-byte header)
ATTACK_LEN = {0: 11, 1: 14, 2: 14, 3: 9, 4: 15, 5: 9}


def s16(hi: int, lo: int) -> int:
    v = (hi << 8) | lo
    return v - 0x10000 if v & 0x8000 else v


def bsc_set_attack_status(a: Btlact, status: int) -> None:
    """BattleClass::BSC_SetAttackStatus fx:92029 — OR the bits of ``status``
    into the attacker's state (+0xb8) and act (+0xc0) words (bit 12 clears)."""
    for b in range(12):
        if status >> b & 1:
            off, k, _ = ATTACK_STATUS_BITS[b]
            a.or32(off, 1 << k)
    if status >> 12 & 1:
        a.set32(0xc0, a.u32(0xc0) & 0xfffff7ff)


def bsc_clear_attack_status(a: Btlact) -> None:
    """BattleClass::BSC_ClearAttackStatus fx:92079."""
    a.set32(0xb8, a.u32(0xb8) & STATE_CLEAR)
    a.set32(0xc0, a.u32(0xc0) & ACT_CLEAR)


def copy_targets(bt: Battle, a: Btlact) -> None:
    """The prologue shared by SetTargetNormalPhysicAttack, SetTargetNormalMagicAttack,
    SetActionMagicAttack (and SetTargetMagicDamage): rebuild the *resolved* list
    ``BC+0x7e9c`` count / ``+0x7ea0`` from the chosen targets ``+0x7f08``/``+0x7f10``,
    replacing a target whose result bit2 is set by its alternate (``+0x7f80``,
    the reflect bounce), then — unless ``BC+0x7df0`` bit9 — record the attacker
    on every resolved target: ``+0x4f0 = a``, ``+0x4f8 = a.command (+0x418)``,
    ``+0x4fc = a.magic (+0x46c)`` (read by the BSC ``IF_HIT_BY`` op)."""
    bt.cur_targets = []
    if len(bt.targets) <= 0:
        return
    for i, t in enumerate(bt.targets):
        t = deref(t, 'CopyTarget: NULL chosen target')      # (TARGET 0xFE copies NULL entries)
        alt = bt.alt_targets[i] if i < len(bt.alt_targets) else None
        bt.cur_targets.append(alt if t.u32(0xbc) & 4 else t)
    if bt.flags_7df0 >> 9 & 1:
        return
    cmd, mid = a.i32(0x418), a.i32(0x46c)
    for x in bt.cur_targets:
        x = deref(x, 'CopyTarget: NULL alternate target')
        object.__setattr__(x, 'hit_by', a)
        x.set32(0x4f8, cmd)
        x.set32(0x4fc, mid)


def set_target_normal_physic_attack(bt: Battle, a: Btlact, heal: bool) -> None:
    """BattleClass::SetTargetNormalPhysicAttack fx:83415 — copy the targets,
    then ``SetNormalPhysicAttack(a, t, heal)`` on each resolved target."""
    copy_targets(bt, a)
    i = 0
    while i < len(bt.cur_targets):
        P.set_normal_physic_attack(bt, a, bt.cur_targets[i], heal)
        i += 1


def set_target_normal_magic_attack(bt: Battle, a: Btlact, use_int: bool, heal: bool, base: int) -> None:
    """BattleClass::SetTargetNormalMagicAttack fx:83758 — copy the targets,
    then ``SetNormalMagicAttack(a, t, use_int, heal, base)`` on each resolved target."""
    copy_targets(bt, a)
    i = 0
    while i < len(bt.cur_targets):
        MG.set_normal_magic_attack(bt, a, bt.cur_targets[i], use_int, heal, base)
        i += 1


def set_action_magic_attack(bt: Battle, a: Btlact) -> None:
    """BattleClass::SetActionMagicAttack fx:85248 — cast ``a.magic`` (+0x46c)
    at the chosen targets *without* the command pipeline: copy the targets (as
    above), then for every **original** target (``+0x7f10``, alternates are
    *not* substituted here) roll ``IsMagicHit(a, t, reflected=False)``: miss →
    result bit1; hit → result bit0 and ``SetMagicDamage(a, t)``."""
    copy_targets(bt, a)
    if not bt.targets:
        return
    i = 0
    while i < len(bt.targets):
        t = bt.targets[i]
        if MG.is_magic_hit(bt, a, t, False):
            t.or32(0xbc, 1)
            MG.set_magic_damage(bt, a, t)
        else:
            t.or32(0xbc, 2)
        i += 1


def atk_formula(bt: Battle, a: Optional[Btlact], code: Sequence[int], power: int,
                value: Callable[[int, int, int], int], sel: int) -> None:
    """Sub-op 4 (``ATK_FORMULA``): ``[7] stat, [8] s8 lo, [9] s8 hi, [10] bank,
    [11..14] s32 key``.  For every *resolved* target x (``BC+0x7e9c``/``+0x7ea0`` —
    the list the previous ATTACK / target op built; this sub-op does not copy):

    * with a battle actor selected, x is skipped with result bit1 when it is
      boss-class against a boss-proof attack (``a.act`` bit13 and ``x+0xa4``),
      off-field (``x`` state bits 10/11) or Stone/KO (status bits 6/7);
    * else ``v = value(bank, key)`` read with the frame's selected actor
      temporarily set to x when ``p3`` (``[3]``) is non-zero;
      ``v = v·power/100``; ``v += v·(Rand((hi−lo)·100) + lo·100)/10000`` (C division);
    * stat 0: pending HP ``x+0xc8 ∓= v`` (``+`` when ``flag``), result ``|= 0x19``,
      magnitude capped at 9,999 (break-limit ``BC+0x7df0`` bit16: above 9,999 at
      half rate, cap 99,999); stat 1: pending MP ``x+0xd0``, result ``|= 0x29``,
      clamped to ±999; any other stat: nothing (the Rand draw still happens).

    ``value(bank, key, selected_slot)`` is the host's ``BSC_GetValue``."""
    stat, lo, hi, bank = code[7], _s8(code[8]), _s8(code[9]), code[10]
    key = s32(int.from_bytes(bytes(code[11:15]), 'big'))
    flag, p3 = code[2], code[3]
    i = 0
    while i < len(bt.cur_targets):
        x = bt.cur_targets[i]
        i += 1
        if a is not None:
            x = deref(x, 'ATK_FORMULA: NULL resolved target')
            if (a.act >> 13 & 1 and x.i32(0xa4) != 0) or x.b[0xb9] & 0xc or x.b[0xb4] & 0xc0:
                x.or32(0xbc, 2)
                continue
        x = deref(x, 'ATK_FORMULA: NULL resolved target')   # its slot (+4) is loaded unconditionally
        v = s32(value(bank, key, x.party_slot if p3 else sel))
        v = cdiv(s32(v * power), 100)
        r = bt.rand(s32((hi - lo) * 100))
        v = s32(cdiv(s32(s32(r + lo * 100) * v), 10000) + v)
        if stat in (0, 1):
            x = deref(x, 'ATK_FORMULA: NULL resolved target')
        if stat == 1:
            d = s32(x.i32(0xd0) + (v if flag else -v))
            x.set32(0xd0, max(-999, min(999, d)))
            x.or32(0xbc, 0x29)
        elif stat == 0:
            d = s32(x.i32(0xc8) + (v if flag else -v))
            x.set32(0xc8, d)
            x.or32(0xbc, 0x19)
            m = abs(d)
            if bt.flags_7df0 >> 16 & 1:
                if m >= 10000:
                    m = ((m - 9999) >> 1) + 9999
                m = min(m, 99999)
            else:
                m = min(m, 9999)
            x.set32(0xc8, m if d >= 0 else -m)


def atk_steal(bt: Battle, what: int) -> None:
    """Sub-op 5 (``ATK_STEAL``): ``[7..8] s16 what``; only with a battle actor
    selected and ``what > 0``.  For every resolved target x (monster record of
    ``x+0x10``): what 2 → ``BC+0x7e14 = steal item`` (monster +0x44) and
    ``AddItem(item, 1)``; what 1 → ``BC+0x7e10 = max(1, gil/4)`` (monster +0x14,
    C division) and ``AddMoney`` of it.  No checks — the calling script decides
    success (bank-1 Steal 830 / Mug 831, ``battle_scripts.md`` §8)."""
    for x in list(bt.cur_targets):
        if what not in (1, 2):
            continue
        x = deref(x, 'ATK_STEAL: NULL resolved target')
        mon = bt.enemy_data(x.i32(0x10), 'ATK_STEAL')
        if what == 2:
            bt.stolen_item = mon.get(0x44, 'i16')
            bt.hook('GameClass::AddItem', bt.stolen_item, 1)
        elif what == 1:
            g = mon.i32(0x14)
            bt.stolen_gil = max(1, cdiv(g, 4))
            bt.hook('GameClass::AddMoney', bt.stolen_gil)


def bsc_attack(bt: Battle, a: Optional[Btlact], code: Sequence[int], var: Callable[[int], int] = lambda k: 0,
               value: Optional[Callable[[int, int, int], int]] = None, sel: Optional[int] = None) -> int:
    """Execute one ``ATTACK`` instruction (``code[0] == 0x6E``) for the frame's
    selected actor ``a`` (``None`` = slot ≥ 13: operands are consumed, nothing
    happens except sub-op 4's unconditional part).  ``var(k)`` reads script
    variable k (``BC+0x87cc``); ``value(bank, key, selected)`` is ``BSC_GetValue``
    (needed by sub-op 4 only); ``sel`` is the selected slot (defaults to
    ``a.party_slot``).  Returns the instruction length."""
    sub, flag, _p3, ind = code[1], code[2], code[3], code[4]
    power = s16(code[5], code[6])
    if ind == 1:
        power = s32(var(power))
    if sel is None:
        sel = a.party_slot if a is not None else 0xff
    if sub == 0:
        if a is not None:
            element, race, status = code[7], code[8], s16(code[9], code[10])
            MG.set_use_weapon_param(bt, a, a.i32(0x174))
            a.set32(0xb0, race)
            a.set32(0xa8, power)
            a.set32(0xac, element)
            bsc_set_attack_status(a, status)
            set_target_normal_physic_attack(bt, a, flag != 0)
            _reset(a)
        return ATTACK_LEN[0]
    if sub in (1, 2):
        ind2 = code[7]
        base = s16(code[8], code[9])
        if ind2 == 1:
            base = s32(var(base))
        element, race, status = code[10], code[11], s16(code[12], code[13])
        if a is not None:
            a.set32(0xb0, race)
            a.set32(0xa8, power)
            a.set32(0xac, element)
            bsc_set_attack_status(a, status)
            set_target_normal_magic_attack(bt, a, sub == 1, flag != 0, base)
            _reset(a)
        return ATTACK_LEN[1]
    if sub == 3:
        mid = s16(code[7], code[8])
        if a is not None and mid > 0:
            a.set32(0x46c, mid)
            a.set32(0xa8, power)
            set_action_magic_attack(bt, a)
            a.set32(0xa8, 100)
        return ATTACK_LEN[3]
    if sub == 4:
        if bt.cur_targets:
            if value is None:
                raise NotImplementedError('ATK_FORMULA needs the host BSC_GetValue')
            atk_formula(bt, a, code, power, value, sel)
        return ATTACK_LEN[4]
    if sub == 5:
        what = s16(code[7], code[8])
        if a is not None and what > 0:
            atk_steal(bt, what)
        return ATTACK_LEN[5]
    return 7


def _s8(v: int) -> int:
    return v - 0x100 if v & 0x80 else v


def _reset(a: Btlact) -> None:
    """The post-call reset of sub-ops 0–2 (an 8-byte store of 100 at +0xa8)."""
    a.set32(0xb0, 0)
    a.set32(0xa8, 100)
    a.set32(0xac, 0)
    bsc_clear_attack_status(a)


# ------------------------------------------------ BSC_GetValue (reference subset) ---

#: ``BSC_GetParamValue`` keys that are plain 32-bit loads from the BTLACT
#: (``battle_scripts.md`` §5; the rest — HP %, job byte, steal data … — are not
#: needed by the ATTACK oracle and are left to the VM host).
PARAM_FIELDS = {0: 0x19c, 1: 0x1a0, 2: 0x28, 3: 0x2c, 4: 0x34, 5: 0x30, 6: 0x38,
                11: 0x4c, 12: 0x54, 13: 0x58, 14: 0x5c, 15: 0x60, 16: 0x64, 17: 0x3c,
                18: 0x40, 19: 0x48, 20: 0x44, 21: 0x68, 22: 0x148, 23: 0x150, 24: 0x138,
                25: 0x140, 26: 0x144, 27: 0x14c, 100: 0xc8, 101: 0xd0, 102: 0xcc, 103: 0xd4}
PARAM_FIELDS.update({k: 0x1b0 + 4 * (k - 200) for k in range(200, 244)})


def bsc_value_subset(bt: Battle, actors: dict, var: Callable[[int], int]):
    """``BattleClass::BSC_GetValue`` for banks 0 (immediate), 1 (actor var
    ``+0x270+4k``), 2 (the :data:`PARAM_FIELDS` params, plus 7/8 = HP/MP lost),
    3 (battle var) and 5 (``Rand(hi−lo+1)+lo``); banks 1/2 read the selected
    actor and give 0 when none (slot ≥ 13).  Returns ``value(bank, key, sel)``."""
    def value(bank, key, sel):
        if bank == 0:
            return key
        if bank == 3:
            return s32(var(key))
        if bank == 5:
            lo, span = (key & 0xFFFFFFFF) >> 16, (key & 0xffff) - ((key & 0xFFFFFFFF) >> 16)
            return lo if span < 0 else s32(bt.rand(span + 1) + lo)
        if bank in (1, 2):
            if not 0 <= sel < 13:
                return 0
            x = actors.get(sel)
            if x is None:
                return 0
            if bank == 1:
                return x.i32(0x270 + 4 * key)
            if key == 7:
                return s32(x.i32(0x2c) - x.i32(0x30))
            if key == 8:
                return s32(x.i32(0x34) - x.i32(0x38))
            if key in PARAM_FIELDS:
                return x.i32(PARAM_FIELDS[key])
        raise NotImplementedError(f'BSC_GetValue bank {bank} key {key}')
    return value
