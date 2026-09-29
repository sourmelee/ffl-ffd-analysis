"""Magic / ability resolution — reference model of the original routines.

Transcribed from the Android ``libjniproxy.so`` (fx:N = line in
``Decomp/Functions/libjniproxy_c.c``) and differential-tested against the
machine code by ``tools/battle_oracle.py diff``.  Where the decompiler output
is wrong the machine code wins; each such place is marked DECOMPILER ERROR.

Sign convention: :func:`calc_magic_dmg` returns an **HP delta** — negative for
ordinary damage, positive when the target absorbs the element.
"""

from __future__ import annotations

from .actor import Battle, Btlact, Magic
from .cint import asr, bit, cdiv, s32
from .physical import (calc_element_point, calc_physic_attack_dmg, calc_revision_dmg,
                       clamp_hp_delta)


def get_character_param(bt: Battle, a: Btlact, mod_idx: int, k: int) -> int:
    """BattleClass::GetCharacterParam fx:67327 — effective stat k with boosts and the
    side modifier ``BattleClass+0x11c[side][mod_idx]`` (skipped when mod_idx < 0).

    k: 0 level, 1 STR, 2 weapon attack, 3 INT, 4 MND, 5 speed factor, 6 SPD, 7 VIT.
    Boosts: act bit2 adds ``+0x208`` % to STR/INT/MND/SPD/VIT; state bit26 adds the
    per-stat % at +0x240 STR / +0x244 VIT / +0x248 INT / +0x24c MND / +0x250 SPD;
    INT also takes +0x210 % under act bit3, MND +0x218 % under act bit4.  With two
    or more boosts active the percentages are summed and 100 * (n-1) subtracted.
    """
    act, st = a.act, a.state
    if k == 0:
        v = a.level
    elif k == 2:
        v = a.weapon_atk
    elif k == 5:
        v = a.speed_factor
    elif k in (1, 6, 7):
        v = {1: a.str, 6: a.spd, 7: a.vit}[k]
        pb = a.i32({1: 0x240, 6: 0x250, 7: 0x244}[k])
        bonus = pb if bit(st, 26) else 0
        if bit(act, 2):
            bonus += a.i32(0x208)
            cnt = 2 if bit(st, 26) else 1
        else:
            cnt = bit(st, 26)
        if bonus > 0:
            v = cdiv(s32((((100 - 100 * cnt) if cnt >= 2 else 0) + bonus) * v), 100)
    elif k in (3, 4):
        own_bit = 3 if k == 3 else 4
        v = a.int if k == 3 else a.mnd
        own = a.i32(0x210 if k == 3 else 0x218)
        pb = a.i32(0x248 if k == 3 else 0x24c)
        bonus = (own if bit(act, own_bit) else 0) + (pb if bit(st, 26) else 0)
        cnt = bit(act, own_bit)
        if bit(st, 26):
            cnt = 2 if bit(act, own_bit) else 1
        if bit(act, 2):
            bonus += a.i32(0x208)
            cnt += 1
        if bonus > 0:
            v = cdiv(s32((((100 - 100 * cnt) if cnt >= 2 else 0) + bonus) * v), 100)
    else:
        v = 0
    if mod_idx >= 0:
        v = cdiv(s32(_side_mod(bt, a.side, mod_idx) * v), 100) + v
    return max(0, v)


def _side_mod(bt, side, idx):
    """BattleClass+0x11c + (side*6 + idx)*4 (idx may run into the second table)."""
    flat = side * 6 + idx
    if 0 <= flat < 12:
        return bt.side_mod[flat // 6][flat % 6]
    if 12 <= flat < 24:            # +0x14c.. wraps into other BattleClass fields
        return 0
    return 0


def magic_of(bt: Battle, a: Btlact) -> Magic:
    """GameClass::GetMgcData(actor+0x46c) — the spell/ability being executed."""
    return bt.magic.get(a.i32(0x46c)) or Magic()


# --------------------------------------------------------------------- hit ---

def is_magic_hit(bt: Battle, a: Btlact, t: Btlact, reflected: bool = False) -> bool:
    """BattleClass::IsMagicHit fx:83893.

    Sure hit: special==5, flags bit2, attacker state bit13, same side, or an
    un-reflected reflectable spell (flags bit0) against Reflect (state bit5).
    Otherwise h = hit% - MEVA (MEVA halved when the target is blind) and
    hit iff Rand(9999) <= h*100 + h*stat/2, stat = INT (formula 1), MND
    (formula 2) or the level (with the side level modifier).
    """
    act = a.act
    if (bit(act, 13) and t.enemy_flags != 0) or (bit(act, 14) and bit(t.status, 13)):
        return False
    m = magic_of(bt, a)
    if (t.state & 0xc10) and not bit(m.flags, 7):
        return False
    st = t.status
    if bit(st, 7) and (m.status_mode != 2 or not bit(m.status_mask, 7)):
        return False                               # KO: only a KO-removing spell
    if bit(st, 6) and (m.status_mode != 2 or not bit(m.status_mask, 6)):
        return False                               # stone: only a stone-removing spell
    if t.enemy_flags != 0 and not bit(m.target_flags, 3):
        return False
    fl = m.flags
    if bit(fl, 3) and bit(st, 13):
        return False
    if (m.get(0x34, 'i16') == 5 or bit(fl, 2) or bit(a.state, 13) or a.side == t.side
            or (not reflected and bit(t.state, 5) and bit(fl, 0))):
        return True
    stat = max(0, cdiv(s32(_side_mod(bt, a.side, 0) * a.level), 100) + a.level)
    f = m.get(0x28, 'i16')
    if f == 1:
        stat = get_character_param(bt, a, 4, 3)
    elif f == 2:
        stat = get_character_param(bt, a, 4, 4)
    h = m.hit - asr(t.mevade, bit(t.status, 2))
    x = cdiv(s32(h * stat), 2)
    return bt.rand(9999) <= s32(h * 100 + x)


# ------------------------------------------------------------------ damage ---

def set_use_weapon_param(bt: Battle, a: Btlact, hand: int):
    """BattleClass::SetUseWeaponParam fx:84253 — load one hand's weapon numbers
    (hand = -1: the combined totals) into the actor before a weapon-based action."""
    act = a.act
    a.hand_in_use = hand
    a.set32(0xc0, act & 0xfffcffff)
    h = hand
    if hand == -1:
        h = 1 if a.i32(0x16c + (a.u32(0x160) & 1) * 4) != 0 else 0
    h = (~(a.u32(0x160) + h)) & 1
    a.set32(0x178, h)
    if (a.status & 0x30) == 0 and a.i32(0x16c + h * 4) != 0:
        w = a.i32(0x164 + h * 4)
        a.weapon_in_use = w
        if w != 0 and bit(act, 15):
            it = bt.item(w)
            fl = it.flags if it is not None else 0
            if bit(fl, 11):
                a.or32(0xc0, 0x20000)
            if bit(fl, 12):
                a.or32(0xc0, 0x10000)
    else:
        a.weapon_in_use = 0
    if a.side == 0:
        m = a.member
        if hand == -1 or a.u32(0x178) > 1:
            a.weapon_atk = m.i32(0x20c)
            a.hit = m.i32(0x210)
            el = m.get(0x244, 'i16')
            rk = m.get(0x24e, 'i16')
            a.set32(0x8c, m.u32(0x254))
            a.set32(0x90, m.u32(0x258))
        else:
            o = 2 * h
            a.weapon_atk = m.get(0x224 + o, 'i16')
            a.hit = m.get(0x228 + o, 'i16')
            a.add_status = m.get(0x234 + o, 'i16')
            a.add_status_rate = m.get(0x238 + o, 'i16')
            el = m.get(0x22c + o, 'i16')
            rk = m.get(0x230 + o, 'i16')
        a.atk_element = el
        a.race_killer = rk


def count_live_targets(bt: Battle) -> int:
    """Targets in BattleClass+0x7f08/+0x7f10 not KO/stone and without state bits 10/11."""
    n = 0
    for x in bt.targets:
        if x is not None and (x.status & 0xc0) == 0 and (x.state & 0xc00) == 0:
            n += 1
    return n


def calc_magic_dmg(bt: Battle, a: Btlact, t: Btlact) -> int:
    """BattleClass::CalcMagicDmg fx:83967 (machine code VA 0x3a03b0).

    Returns the HP delta for ``t`` (negative = damage, positive = absorbed).
    DECOMPILER ERROR: Ghidra loses that formulas 3-7 (and out-of-range formula
    values) also take the random spread and the "halved" state shift; the ARM
    code (0x3a05b0..0x3a05fc) routes them through the same spread block with
    multiplier 0x40.  Formula 8 alone skips both.
    """
    m = magic_of(bt, a)
    if a.b[0x631]:
        return s32(1 - t.hp)
    if a.b[0x154]:
        return a.fixed_dmg
    fl = m.flags
    if bit(fl, 10):
        a.or32(0xb8, 0x8000)
    if bit(fl, 4):
        a.or32(0xb8, 0x4000)                         # ignore MDEF/Shell/INT+MND
    if bit(fl, 5):
        a.or32(0xc0, 0x2000000)                      # no random spread
    e = calc_element_point(bt, t, m.element, True)
    ae = abs(e)
    f = m.get(0x28, 'i16')
    fu = f & 0xffff
    src = t if m.get(0x26, 'u16') == 2 else a
    power = m.get(0x2a, 'i16')
    factor = m.get(0x2c, 'i16')
    if not 1 <= f <= 8:
        base = 0
    elif f == 3:
        base = cdiv(s32(src.max_hp * power), 100)
    elif f == 4:
        base = cdiv(s32(src.hp * power), 100)
    elif f == 5:
        base = cdiv(s32((src.max_hp - src.hp) * power), 100)
    elif f == 6:
        base = s32(factor * power)
    elif f == 7:
        base = bt.rand(max(power, 0)) + factor
    elif f == 8:
        set_use_weapon_param(bt, a, a.hand_in_use)
        base = abs(calc_physic_attack_dmg(bt, a, t, power))
        if factor >= 1:
            base = cdiv(s32(base * factor), 100)
    else:                                            # 1, 2
        base = s32((factor if factor > 1 else 1) * power)
    d = s32(base << 6)
    spread = True
    if (fu - 1) & 0xffffffff <= 1:
        if a.i32(0x468) == 2:                        # item use: item power
            it = bt.item(a.i32(0x470))
            mult = max(1, it.item_power if it is not None else 0) << 4
        else:
            stat = get_character_param(bt, a, 4, 3 if fu == 1 else 4)
            if a.side != 0:
                mult = max(stat, 1) << 4
            else:
                lv = max(0, cdiv(s32(bt.side_mod[0][0] * a.level), 100) + a.level)
                mult = cdiv(s32((lv + stat * 2) * 64), 9) + 64
    else:
        mult = 0x40
        if fu == 8:
            spread = False
    if spread and not bit(m.flags, 5) and not bit(a.act, 25):
        d = bt.rand(max(0x80, cdiv(d, 20))) + d
    d = asr(s32(cdiv(s32(d * ae), 16) * mult), 6)
    if (a.side != t.side and not bit(m.flags, 4) and not bit(a.state, 14)
            and fu != 6 and fu != 8 and m.get(0x24, 'u16') != 3):
        md = 0 if (t.status & 0x20) else t.mdef
        d = cdiv(s32((0xff - min(0xff, md)) * d), 0xff)
        if not (e < 0 and t.mag_taken < 101):
            d = cdiv(s32(d * t.mag_taken), 32)
        if t.side == 0:
            s = get_character_param(bt, t, 4, 3) + get_character_param(bt, t, 4, 4)
            d = cdiv(s32(max(0, 0x200 - s) * d), 512)
    cat = m.category
    if cat != 0 and ((fu - 1) & 0xffff) < 2 and a.i32(0x468) != 2:
        d = calc_revision_dmg(bt, a, d, False)
        if (cat - 1) & 0xffffffff < 2 and a.present and a.side == 0:
            r = min(200, max(0, a.member.mag_cat_pct + 100))
            d = max(0, cdiv(s32(r * d), 100))
    if spread and a.side != t.side:
        d = asr(d, bit(t.state, 20))
    v = asr(d, 6)
    if not bit(m.flags, 8):
        n = count_live_targets(bt) if bt.targets else 0
        if n > 1:
            mul = 500 if t.side == 0 else (700 // n) + 300
            v = cdiv(s32(mul * v), 1000)
    v = cdiv(s32(max(0, v) * t.mag_taken_pct), 100)
    return v if e < 0 else -v


def _clamp999(x: Btlact):
    """The MP routines clamp the *HP* pending delta (+0xc8) to +-999 — original quirk."""
    if x.hp_delta < -999:
        x.hp_delta = -999
    elif x.hp_delta > 999:
        x.hp_delta = 999


def calc_magic_hp_damage(bt: Battle, m: Magic, a: Btlact, t: Btlact):
    """BattleClass::CalcMagicHpDamage fx:84326 — apply an HP-effect spell to one target.

    mode (magic +0x24): 1 damage, 2 heal (sign flipped; undead reversed),
    3 set HP to |value| (only if lower), 4 caster-side effect; flags bit1 = drain
    (undead target swaps drainer and victim, the drain is capped at the victim's HP).
    """
    v = calc_magic_dmg(bt, a, t)
    p7 = t
    drain = bit(m.flags, 1)
    if not drain:
        p9 = None
    else:
        p9 = a
        if t.race & 0x80:
            p9, p7 = t, a
        if v < 0:
            v = max(v, -max(0, p7.hp_delta_commit + p7.hp))
    p6 = p7
    mode = m.get(0x24, 'u16')
    skip_first = False
    b3 = False
    if mode == 1:
        fl, p7 = 0x19, p9
    elif mode == 2:
        fl = 0x19
        p6 = p9
        if p9 is None:
            skip_first, b3 = True, True
    elif mode == 3:
        fl = 0x20000019
        x = max(abs(v), 1)
        v = s32(x - p7.hp)
        if x < p7.hp:
            p7.b[0x632] = 1
            p7.set32(0x634, x)
        else:
            v = 0
        p7 = p9
    elif mode == 4:
        fl = 0
        p7 = a if p9 is None else p9
        a.or32(0xbc, 0x801)
        t.or32(0xbc, 0x19)
    else:
        fl, p7 = 0, p9
    if not skip_first:
        p6.hp_delta = clamp_hp_delta(bt, s32(p6.hp_delta + v))
        p6.or32(0xbc, fl)
        if p7 is None:
            if a.b[0x630]:
                return
            p6.or32(0xbc, 0x20000000)
            return
    if drain and not skip_first:
        nv = s32(p7.hp_delta - v)
    elif (p7.race & 0x80) == 0 and mode != 4:
        nv = s32(p7.hp_delta - v)
    else:
        nv = s32(p7.hp_delta + v)
    p7.hp_delta = nv
    p7.or32(0xbc, fl)
    p7.hp_delta = clamp_hp_delta(bt, p7.hp_delta)
    if a.b[0x630]:
        return
    if not b3:
        p6.or32(0xbc, 0x20000000)
    p7.or32(0xbc, 0x20000000)


def calc_magic_mp_damage(bt: Battle, m: Magic, a: Btlact, t: Btlact):
    """BattleClass::CalcMagicMpDamage fx:84478 — MP counterpart of calc_magic_hp_damage.

    Quirk (original): after each MP write it clamps the pending **HP** delta to +-999.
    """
    v = calc_magic_dmg(bt, a, t)
    p7 = t
    drain = bit(m.flags, 1)
    if not drain:
        p8 = None
    else:
        p8 = a
        if t.race & 0x80:
            p8, p7 = t, a
        if v < 0:
            v = max(v, -max(0, p7.mp_delta_commit + p7.mp))
    p6 = p8
    mode = m.get(0x24, 'u16')
    direct = False
    b1 = False
    if mode == 1:
        fl, p8 = 0x29, p7
    elif mode == 2:
        fl = 0x29
        p6 = p7
        if p8 is None:
            direct, b1 = True, True
    elif mode == 3:
        x = max(abs(v), 1)
        v = s32(x - p7.mp)
        if p7.mp <= x:
            v = 0
        fl, p8 = 0x20000029, p7
    elif mode == 4:
        fl = 0
        p6 = a if p8 is None else p8
        a.or32(0xbc, 1)
        t.or32(0xbc, 0x29)
        p8 = p7
    else:
        fl, p8 = 0, p7
    if not direct:
        p8.mp_delta = s32(p8.mp_delta + v)
        p8.or32(0xbc, fl)
        _clamp999(p8)
        if p6 is None:
            if a.b[0x630]:
                return
            p8.or32(0xbc, 0x20000000)
            return
        p7 = p6
    # p7 = the second recipient
    if drain and not direct:
        nv = s32(p7.mp_delta + v) if mode == 4 else s32(p7.mp_delta - v)
    elif p7.b[0x84] & 0x80:
        nv = s32(p7.mp_delta + v)
    elif mode == 4:
        nv = s32(p7.mp_delta + v)
    else:
        nv = s32(p7.mp_delta - v)
    p7.mp_delta = nv
    p7.or32(0xbc, fl)
    _clamp999(p7)
    if a.b[0x630]:
        return
    if not b1:
        p8.or32(0xbc, 0x20000000)
    p7.or32(0xbc, 0x20000000)


# ------------------------------------------------------------------ status ---

def calc_add_status(mask: int, t: Btlact, force: bool) -> bool:
    """BattleClass::CalcAddStatus fx:84650 — queue status bits on t (pending +0xe0)."""
    mask &= 0xFFFFFFFF
    if not force:
        if bit(t.state, 16) == 0:
            m2 = (mask & 0xffffdfff) if t.side == 1 else mask
            m2 &= ~t.status_immune & 0xFFFFFFFF
            if m2:
                t.or32(0xe0, m2)
                t.or32(0xbc, 0x81)
                return True
        t.or32(0xbc, 2)
        return False
    t.or32(0xe0, mask)
    t.or32(0xbc, 0x81)
    return True


def _timed_one(bt, t, k, time, n, rolls):
    """Shared per-bit logic of SetMagicDamage / CalcMagicStatus (timed statuses)."""
    b = 1 << k
    if t.timed_immune & b:
        return False
    half = cdiv(time, 2) if n >= 2 else time
    if k == 17:
        val = time
    elif k == 16:
        if bt.rand(100) <= time:
            if rolls:
                t.or32(0xbc, 0x40000000)
            val = half
        else:
            return False
    else:
        if k == 0 and (t.side == 1 or bit(t.status_immune, 13)):
            return False
        val = half
    t.or32(0xe8, b)
    t.set32(0xec + 4 * k, val)
    return True


def calc_magic_status(bt: Battle, t: Btlact, k: int, time: int, n: int) -> bool:
    """BattleClass::CalcMagicStatus fx:85196 — queue one timed status (no result flags).

    Time is halved (toward 0) when the spell has >= 2 live targets, except Doom
    (bit17), which also always lands; bit16 (ATB reset) lands iff Rand(100) <= time;
    bit0 (Float) never lands on enemies or on status-immune bit13 actors.
    """
    b = 1 << (k & 31)
    if t.timed_immune & b:
        return False
    half = cdiv(time, 2) if n >= 2 else time
    if k == 17:
        val = time
    elif k == 16:
        if bt.rand(100) <= time:
            t.or32(0xbc, 0x40000000)
            val = half
        else:
            return False
    else:
        if k == 0 and not (t.side != 1 and not bit(t.status_immune, 13)):
            return False
        val = half
    t.or32(0xe8, b)
    t.set32(0xec + 4 * k, val)
    return True


def set_magic_damage(bt: Battle, a: Btlact, t: Btlact):
    """BattleClass::SetMagicDamage fx:84783 — everything one spell does to one target."""
    m = magic_of(bt, a)
    fl = m.flags
    if bit(fl, 6):
        bt.flags_7df0 |= 0x10000                     # this action breaks the damage limit
    if a.i32(0x468) == 1 and bit(fl, 9) and bit(t.act, 20):
        t.mp_delta = m.mp_cost                       # interrupts a chant: refund-type MP
        t.set32(0xbc, (t.u32(0xbc) & 0xfffff7ff) | 0x29)
        bt.hook('MtxAnmCtrl::SetAnimeID')
        t.or32(0xc0, 0x100000)
        return
    hf = t.u32(0x1a4)
    h2 = hf | 2
    if m.category == 3:
        h2 = hf | 6
    if a.side == 0:
        h2 |= 0x80
    elif a.side == 1:
        h2 |= 0x100
    t.set32(0x1a4, h2)
    if bit(m.get(0x56, 'u16'), 10):
        t.or32(0xbc, 0x200)
    sp = m.get(0x34, 'u16')
    t.set32(0x1a8, m.element)
    if sp == 1:
        t.hp_delta = 9999
        t.or32(0xbc, 0x19)
    elif sp == 2:
        t.mp_delta = 999
        t.or32(0xbc, 0x29)
    elif sp == 3:
        t.hp_delta = 9999
        t.mp_delta = 999
        t.or32(0xbc, 0x39)
    elif sp == 4:                                    # dispel-type reset
        for off in (0x1c8, 0x1cc, 0x1d0, 0x1d4, 0x1e4, 0x1e8, 0x1c0, 0x1dc, 0x1e0,
                    0x1b8, 0x1bc, 0x1b4):
            t.set32(off, 0)
        t.speed_factor = 0x10
        t.atk_factor = 0x20
        t.phys_taken = 0x20
        t.mag_taken = 0x20
        t.set32(0xb4, t.u32(0xb4) & 0xfffffdff)
        t.set32(0xb8, t.u32(0xb8) & 0xffffff43)
        t.or32(0xbc, 0x101)
    ek = m.get(0x22, 'u16')
    if ek == 1:
        calc_magic_hp_damage(bt, m, a, t)
    elif ek == 2:
        calc_magic_mp_damage(bt, m, a, t)
    elif ek == 3:
        a.set32(0x500, a.i32(0x46c))
        a.or32(0xb8, 0x200000)
        a.or32(0xbc, 0x800)
        from .actor import call
        from .status import calc_battle_field_param
        call(bt, 'CalcBattleFieldParam', calc_battle_field_param, bt)
    elif ek == 4:
        t.set32(0x134, a.i32(0x46c))
    elif ek == 5:
        bt.field_magic = a.i32(0x46c)
        bt.flags_7df0 |= 2
    smode = m.b[0x3e]
    mask = m.get(0x40, 'i16') & 0xFFFFFFFF           # sign-extended (bit15 -> bits 16..31)
    if smode == 1:
        _status_add(t, mask, sp == 5)
    elif smode == 2:
        t.or32(0xd8, mask)
        t.or32(0xbc, 0x41)
    elif smode == 3:
        m16 = m.get(0x40, 'u16')
        cnt = bin(m16).count('1')
        if cnt:
            r = bt.rand(cnt)
            for b in range(16):
                if m16 & (1 << b):
                    if r > 0:
                        r -= 1
                        continue
                    _status_add(t, 1 << b, sp == 5)
                    break
    n = 1
    if not bit(fl, 8):
        n = count_live_targets(bt) if bt.targets else 0
    tm = m.u32(0x38)
    time = m.get(0x32, 'i16')
    for k in range(18):
        b = 1 << k
        if not tm & b:
            continue
        ok = _timed_one(bt, t, k, time, n, True)
        if ok:
            t.set32(0xbc, (t.u32(0xbc) & 0xfffffffd) | 0x101)
        elif not t.u32(0xbc) & 1:
            t.or32(0xbc, 2)


def _status_add(t, mask, force):
    if force:
        t.or32(0xe0, mask)
        t.or32(0xbc, 0x81)
        return
    if bit(t.state, 16) == 0:
        m2 = (mask & 0xffffdfff) if t.side == 1 else mask
        m2 &= ~t.status_immune & 0xFFFFFFFF
        if m2:
            t.or32(0xe0, m2)
            t.or32(0xbc, 0x81)
            return
    t.or32(0xbc, 2)


# ------------------------------------------------- BSC "normal magic attack" ---

def calc_normal_magic_attack_dmg(bt: Battle, a: Btlact, t: Btlact, use_int: bool, base: int) -> int:
    """BattleClass::CalcNormalMagicAttackDmg fx:83494 — the damage of BSC ATTACK
    sub-ops 1 (INT) / 2 (MND): a stat-scaled magic hit of fixed ``base`` power
    with the element / race-killer masks of the ATTACK operands (BTLACT +0xac / +0xb0).

    Unlike CalcMagicDmg: race factor 24/16 (halved by race-resist), no
    multi-target split, CalcRevisionDmg always applies, and the result is
    ``(v >> 6 if v > 63 else 0) * mag_taken_pct / 100``.  Returns the HP delta
    for ``t`` (negative = damage, positive when absorbed)."""
    if a.b[0x631]:
        return s32(t.hp - 1)
    if a.b[0x154]:
        return a.fixed_dmg
    stat = get_character_param(bt, a, 4, 3 if use_int else 4)
    if a.side == 0:
        lv = max(0, cdiv(s32(bt.side_mod[0][0] * a.level), 100) + a.level)
        mult = cdiv(s32((lv + stat * 2) * 64), 9) + 64
    else:
        mult = max(stat, 1) << 4
    race_mask = a.u32(0xb0)
    e = calc_element_point(bt, t, a.i32(0xac), True)
    ae = abs(e)
    d = s32(base * 0x40)
    race = 0x18 if t.u32(0x84) & race_mask else 0x10
    if not bit(a.act, 25):
        d = s32(bt.rand(max(0x80, cdiv(d, 0x14))) + d)
    d = cdiv(s32(d * ae), 16)
    d = cdiv(s32(d * (race >> (1 if t.u32(0x88) & race_mask else 0))), 16)
    v = asr(s32(d * mult), 6)
    if a.side != t.side and not bit(a.state, 14):
        md = 0 if (t.status & 0x20) else t.mdef
        v = cdiv(s32((0xff - min(0xff, md)) * v), 0xff)
        if e >= 0 or t.mag_taken > 100:
            v = cdiv(s32(v * t.mag_taken), 32)
        if t.side == 0:
            s = get_character_param(bt, t, 4, 3) + get_character_param(bt, t, 4, 4)
            v = cdiv(s32(max(0, 0x200 - s) * v), 512)
    v = calc_revision_dmg(bt, a, v, False)
    r = asr(v, 6) if v > 0x3f else 0
    r = cdiv(s32(r * t.mag_taken_pct), 100)
    return r if e < 0 else -r


def set_normal_magic_attack(bt: Battle, a: Btlact, t: Btlact, use_int: bool, heal: bool, base: int):
    """BattleClass::SetNormalMagicAttack fx:83631 — apply one BSC normal magic
    attack to ``t``: miss (result bit1) on a boss-class (+0xa4) / Float / off-field
    target when the act word says so; heal flag or act bit6 negates (undead
    reverse it); element bit8 (0x100 on +0xac) drains into the attacker (roles
    swapped against undead).  Only pending HP (+0xc8) and result bits change."""
    if ((bit(a.act, 13) and t.i32(0xa4) != 0) or (bit(a.act, 14) and bit(t.status, 13))
            or t.b[0xb9] & 0xc):
        t.or32(0xbc, 2)
        return
    t.or32(0x1a4, 2)
    if a.side == 0:
        t.or32(0x1a4, 0x82)
    elif a.side == 1:
        t.or32(0x1a4, 0x102)
    v = calc_normal_magic_attack_dmg(bt, a, t, use_int, base)
    dv = v
    if heal or bit(a.act, 6):
        dv = v if t.b[0x84] & 0x80 else s32(-v)
    elem = a.u32(0xac)
    victim, drainer = t, None
    if bit(elem, 8):
        victim, drainer = (a, t) if t.u32(0x84) & 0x80 else (t, a)
        drainer.or32(0xbc, 0x19 if dv >= 1 else 0x11)
        drainer.set32(0xc8, _clamp_pending(bt, s32(drainer.i32(0xc8) - dv)))
    victim.or32(0xbc, 0x19 if dv < 0 else 0x11)
    victim.set32(0xc8, _clamp_pending(bt, s32(victim.i32(0xc8) + dv)))
    if a.b[0x630]:
        return
    victim.or32(0xbc, 0x20000000)
    if drainer is not None:
        drainer.or32(0xbc, 0x20000000)


def _clamp_pending(bt: Battle, v: int) -> int:
    from .physical import clamp_hp_delta
    return clamp_hp_delta(bt, v)
