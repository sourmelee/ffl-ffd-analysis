"""Physical attack resolution — reference model of the original routines.

Every function is a line-level transcription of the named ``BattleClass``
method in the Android ``libjniproxy.so`` (fx:N = line in
``Decomp/Functions/libjniproxy_c.c``) and is differential-tested against the
machine code by ``tools/battle_oracle.py diff`` (see
``docs/formats/battle_resolution.md`` §4).  Integer semantics are C ``int``.
"""

from __future__ import annotations

from .actor import Battle, Btlact
from .cint import asr, bit, cdiv, s32


# ---------------------------------------------------------------- helpers ---

def calc_element_point(bt: Battle, t: Btlact, elem: int, phys: bool) -> int:
    """BattleClass::CalcElementPoint fx:82532.  16 = neutral; negative = absorb."""
    elem &= 0xFFFFFFFF
    if bt.field_element_turns < 1 or (bt.field_element & elem) == 0:
        e = 16
    else:
        e = cdiv(s32(bt.field_element_pct << 4), 100)
    st = t.state
    mode = t.elem_shift_mode
    shifted = bool(phys and bit(st, 22) and (t.elem_shift_mask & elem))
    skip_half = False
    if shifted and mode == 1:                  # forced weakness
        e = cdiv(s32(e * 24), 16)
        t.or32(0xbc, 0x1000)
    else:
        if t.elem_weak & elem:
            e = cdiv(s32(e * 24), 16)
        if shifted and mode == 2:              # forced half
            e = cdiv(e, 2)
            t.or32(0xbc, 0x1000)
            skip_half = True
    if not skip_half:
        if t.elem_half & elem:
            e = cdiv(e, 2)
        if shifted and mode == 3:              # forced null (skips absorb too)
            t.or32(0xbc, 0x1000)
            return 0
    if t.elem_null & elem:
        e = 0
    if shifted and mode == 4:                  # forced absorb
        t.or32(0xbc, 0x1000)
        return -e
    return -e if (t.elem_absorb & elem) else e


def calc_race_point(t: Btlact, mask: int) -> int:
    """BattleClass::CalcRacePoint fx:82609 (16 neutral, 24 killer, halved by resist)."""
    r = 24 if (t.race & mask) else 16
    return r >> (1 if (t.race_resist & mask) else 0)


def calc_revision_dmg(bt: Battle, a: Btlact, dmg: int, phys: bool) -> int:
    """BattleClass::CalcRevisionDmg fx:82626 — attacker-side status/ability scaling."""
    st = a.status
    if phys:
        v = asr(((dmg >> 1) if bit(st, 9) else 0) + dmg, bit(st, 14))   # berserk x1.5, curse /2
        if st & 0x30:                                                     # mini / toad
            v = 0
        rev = a.member.phys_rev if (a.present and a.side == 0) else None
    else:
        v = asr(asr(dmg, bit(st, 3)), bit(st, 14))                        # silence /2, curse /2
        if st & 0x20:                                                     # toad
            v = 0
        rev = a.member.mag_rev if (a.present and a.side == 0) else None
    if rev is not None:
        r = min(200, max(0, rev + 100))
        v = max(0, cdiv(s32(r * v), 100))
    if bit(a.state, 19):
        a.or32(0xc0, 0x80000000)
        v = cdiv(s32(a.dmg_rate2 * v), 100)
    return cdiv(s32(a.dmg_rate * v), 100)


def check_equip_flag(bt: Battle, a: Btlact, mask: int) -> bool:
    """BattleClass::CheckEquipFlag fx:81364 — any of the 5 equipped items has flags & mask."""
    if not a.present or a.side != 0 or a.member is None:
        return False
    for k in range(5):
        iid = a.member.get(0x4e + 2 * k, 'i16')
        if iid < 1:
            continue
        it = bt.item(iid & 0xFFFF)
        if it is not None and (it.flags & mask):
            return True
    return False


def _ranged(bt, iid):
    it = bt.item(iid)
    return bit(it.flags, 5) if it is not None else 0


def is_atk_range_back(bt: Battle, a: Btlact) -> bool:
    """BattleClass::IsAtkRangeBack fx:82794 — True = back-row halving applies.

    Party: a ranged weapon (item flags bit5) in the swinging hand, or in *both*
    hands when dual-wielding, removes the penalty; so does member ability flag
    +0x12c bit4.  Everyone: state bits 10/15, result bit13 or an equipped item
    with flags bit13 (0x2000) remove it.
    """
    def flags_check():
        if bit(a.result, 13) == 0 and (a.state & 0x8400) == 0:
            return not check_equip_flag(bt, a, 0x2000)
        return False

    if a.side != 0:
        return flags_check()

    def ea90():
        if bit(a.member.ability_flags, 4) == 0:
            return flags_check()
        return False

    if a.hand_in_use == -1:
        u = 0
        if a.hand0_item > 0 and a.hand0_type > 0:
            u = _ranged(bt, a.hand0_item)
        if a.hand1_item < 1 or a.hand1_type < 1:
            if a.dual_armed:
                return ea90()
            return False if u else ea90()
        u += _ranged(bt, a.hand1_item)
        if a.dual_armed == 0 or u != 2:
            if a.dual_armed:
                return ea90()
            return False if u else ea90()
        return False
    if a.weapon_in_use != 0 and _ranged(bt, a.weapon_in_use):
        return False
    return ea90()


# --------------------------------------------------------------- hit/crit ---

def is_physic_attack_hit(bt: Battle, a: Btlact, t: Btlact) -> bool:
    """BattleClass::IsPhysicAttackHit fx:82851.

    chance = ((HIT - EVA') * 10000 + 1480000) / 255 [>>1 if attacker blind],
    hit iff Rand(10000) <= chance; EVA' = EVA/2 when the target is blind.
    """
    act = a.act
    if (bit(act, 13) and t.enemy_flags != 0) or (bit(act, 14) and bit(t.status, 13)):
        return False                                  # boss-proof attack vs boss class / Float
    if bit(a.state, 13) or (t.status & 0x2000030):
        return True                                   # sure-hit (crit) / target mini/toad
    eva = t.evade
    if t.status & 4:
        eva = cdiv(eva, 2)
    r = bt.rand(10000)
    return r <= asr(cdiv(s32((a.hit - eva) * 10000 + 1480000), 255), bit(a.status, 2))


def check_critical(bt: Battle, a: Btlact) -> bool:
    """BattleClass::CheckClitical fx:82494 — critical-hit roll.

    Enemies 5%; party: armed with one weapon 5%, two-handed grip
    (MenuClass::IsBothHand) 8%, unarmed *or dual-wielding* 3%.

    DECOMPILER ERROR: Ghidra renders the guard as ``h1 || (h0 && !dual)``; the
    machine code (VA 0x39e4b4..0x39e4cc) is ``(h1 | h0) != 0 && !dual``.
    Oracle-confirmed.
    """
    if (a.status & 0x30) or not bit(a.act, 11) or (a.b[0xbf] & 9):
        return False
    rate = 500
    if a.side == 0 and a.member is not None:
        rate = 300
        if (a.hand1_type | a.hand0_type) != 0 and a.dual_armed == 0:
            both = bt.both_hand.get((0, a.party_slot), False) or bt.both_hand.get((1, a.party_slot), False)
            rate = 800 if both else 500
    return bt.rand(10000) < rate


# ----------------------------------------------------------------- damage ---

def _boosted(stat, act, state, pct_a, pct_b):
    """Shared STR/VIT boost block of CalcPhysicAttackDmg (act bit2 / state bit26)."""
    b26 = bit(state, 26)
    bonus = (pct_a if bit(act, 2) else 0) + (pct_b if b26 else 0)
    cnt = b26
    if bit(act, 2):
        cnt = 2 if b26 else 1
    if bonus > 0:
        base = 0 if cnt < 2 else 100 - 100 * cnt
        stat = cdiv(s32((base + bonus) * stat), 100)
    return stat


def calc_physic_attack_dmg(bt: Battle, a: Btlact, t: Btlact, pct: int = 100) -> int:
    """BattleClass::CalcPhysicAttackDmg fx:82890.  Returns damage (negative = absorbed)."""
    if a.b[0x631]:
        return s32(t.hp - 1)
    if a.b[0x154]:
        return a.fixed_dmg
    if a.side == 0:
        lv = max(0, cdiv(s32(bt.side_mod[0][0] * a.level), 100) + a.level)
        st = _boosted(a.str, a.act, a.state, a.boost_a_pct, a.boost_b_str_pct)
        st = max(0, cdiv(s32(bt.side_mod[0][3] * st), 100) + st)
        w = a.weapon_atk
        m = a.member
        if m.atk_hp_bonus > 0:
            p = cdiv(s32(a.hp * 100), a.max_hp) if a.max_hp else 0
            w = cdiv(s32(p * cdiv(s32(m.atk_hp_bonus * w), 100)), 100) + w
        if m.atk_lowhp_bonus > 0:
            p = cdiv(s32(a.hp * 100), a.max_hp) if a.max_hp else 0
            w = cdiv(s32((100 - p) * cdiv(s32(m.atk_lowhp_bonus * w), 100)), 100) + w
        power = max(0x40, s32((st * 3 + lv) * 4))
    else:
        w = max(0, cdiv(s32(bt.side_mod[a.side][3] * a.weapon_atk), 100) + a.weapon_atk)
        power = s32(a.enemy_power << 6)
    if pct > 0:
        power = cdiv(s32(power * pct), 100)

    race_mask = a.race_override
    if bit(a.act, 18) == 0 or a.side == 1:
        elem = a.elem_override or a.atk_element
        if race_mask == 0:
            race_mask = a.race_killer
    else:
        elem = a.elem_override
    e = calc_element_point(bt, t, elem, True)
    rp = 24 if (t.race & race_mask) else 16

    spread = max(0x80, cdiv(s32(w << 6), 20))
    small = (t.status & 0x30) != 0                    # mini / toad target: x2, DEF 0
    d = cdiv(s32(s32(w << (7 if small else 6)) * a.atk_factor), 32)
    defn = asr(asr(s32(t.defense << 6), bit(t.status, 14)), bit(t.state, 19))
    if small:
        defn = 0
    act = a.act
    if bit(act, 28):
        d = cdiv(s32(a.phys_out_pct * d), 100)
    if not bit(act, 25):
        d = bt.rand(spread) + d
    if not bit(a.state, 14):                          # not defence-ignoring
        d = cdiv(s32(t.phys_taken * max(0, d - defn)), 32)
        if not (e < 0 and t.phys_taken_pct < 101):
            d = cdiv(s32(d * t.phys_taken_pct), 100)
        if t.side == 0:
            v = max(0, _boosted(t.vit, t.act, t.state, t.boost_a_pct, t.boost_b_vit_pct))
            d = cdiv(s32(max(0, 256 - v) * d), 256)
        if bit(t.act, 28):
            d = cdiv(s32(t.phys_in_pct * d), 100)
    if bit(act, 10):
        d = cdiv(s32(d * 150), 100)
    d = cdiv(s32(d * abs(e)), 16)
    d = cdiv(s32(d * (rp >> (1 if (t.race_resist & race_mask) else 0))), 16)
    d = calc_revision_dmg(bt, a, d, True)
    if is_atk_range_back(bt, a):
        d = asr(asr(d, 1 if a.row == 1 else 0), 1 if t.row == 1 else 0)
    v = asr(s32(asr(d, bit(t.state, 20)) * power), 12)
    if a.status & 0x20:
        v = 1
    v = max(0, v)
    return -v if e < 0 else v


def calc_attack_add_status(bt: Battle, a: Btlact, t: Btlact) -> bool:
    """BattleClass::CalcAttackAddStatus fx:83104 — weapon on-hit status roll."""
    if ((t.status & 0xc0) == 0 and (t.state & 0xc00) == 0 and t.enemy_flags == 0
            and (t.status_immune & a.add_status) == 0
            and (t.status & a.add_status & 0xfffffeff) == 0 and a.add_status_rate > 0):
        if bt.rand(99) < a.add_status_rate and (t.side == 1 or (t.b[0xbe] & 0x30) == 0):
            return True
    return False


# ------------------------------------------------------ damage accumulation ---

def clamp_hp_delta(bt: Battle, v: int) -> int:
    """|v| capped at 9999, or 9999 + (|v|-9999)/2 up to 99999 with break-limit (BC+0x7df2 bit0)."""
    m = abs(v)
    if bt.break_limit:
        c = s32(((m - 9999) & 0xFFFFFFFF) >> 1) + 9999 if m >= 10000 else m
        m = min(c, 99999)
    else:
        m = min(m, 9999)
    return m if v >= 0 else -m


def add_damage_hp(bt: Battle, a: Btlact, v: int):
    """BattleClass::AddDamageHP fx:82667 — pending HP delta += v (negative = damage)."""
    a.or32(0xbc, 0x19 if v < 0 else 0x11)
    a.hp_delta = s32(a.hp_delta + v)
    a.hp_delta = clamp_hp_delta(bt, a.hp_delta)


def add_damage_mp(bt: Battle, a: Btlact, v: int):
    """BattleClass::AddDamageMP fx:~82740.  NB: the original clamps the *HP* delta
    (+0xc8) to +-9999 here, not the MP delta — reproduced as-is."""
    a.or32(0xbc, 0x29 if v < 0 else 0x21)
    a.mp_delta = s32(a.mp_delta + v)
    if a.hp_delta <= -10000:
        a.hp_delta = -9999
    elif a.hp_delta >= 10000:
        a.hp_delta = 9999


def calc_target_div_damage(side: int, dmg: int, n: int) -> int:
    """BattleClass::CalcTargetDivDamage fx:82239 — spread damage across n targets."""
    if n > 1:
        if side == 0:
            return cdiv(s32(dmg * 500), 1000)
        return cdiv(s32(dmg * (cdiv(700, n) + 300)), 1000)
    return dmg


def set_normal_physic_attack(bt: Battle, a: Btlact, t: Btlact, heal: bool = False):
    """BattleClass::SetNormalPhysicAttack fx:83131 — one weapon swing against one target.

    Writes: target hit_flags/result/pending HP-MP deltas/status_add, attacker
    act2 and (drain/absorb) pending deltas.  Consumes Rand(10000) for the hit
    roll (unless sure-hit), Rand(spread) inside the damage formula (unless act
    bit25) and Rand(99) for an on-hit status (only when every precondition holds).
    """
    st_t = t.state
    if st_t & 0x808:                                   # stop/timed14-type states: auto miss
        t.or32(0xbc, 2)
        return
    if bit(st_t, 2):                                   # image absorbs the hit
        c = t.blink_count
        t.blink_count = c - 1
        if c - 1 == 0 or c < 1:
            t.set32(0xb8, st_t & 0xfffffffb)
        t.or32(0xbc, 2)
        return
    if bit(a.state, 10):
        t.or32(0x1a4, 0x40)
    act = a.act
    if (bit(act, 13) and t.enemy_flags != 0) or (bit(act, 14) and bit(t.status, 13)):
        t.or32(0xbc, 2)
        return
    if not bit(a.state, 13) and (t.status & 0x2000030) == 0:
        eva = t.evade
        if t.status & 4:
            eva = cdiv(eva, 2)
        r = bt.rand(10000)
        if asr(cdiv(s32((a.hit - eva) * 10000 + 1480000), 255), bit(a.status, 2)) < r:
            t.or32(0xbc, 2)
            return
    hf = t.u32(0x1a4)
    t.set32(0x1a4, hf | 1)
    if a.side == 0:
        t.set32(0x1a4, hf | 0x81)
    elif a.side == 1:
        t.set32(0x1a4, hf | 0x101)

    dmg = calc_physic_attack_dmg(bt, a, t, 100)
    act = a.act
    val = dmg
    if heal or (act & 0x20040):                        # healing swing (undead: still damage)
        val = dmg if (t.race & 0x80) else -dmg
    elem = a.elem_override or a.atk_element
    recv, drainer = t, None
    v3 = val
    if (act & 0x10080) or (elem & 0x100):             # drain
        drainer = a
        if t.race & 0x80:                             # undead reverses the drain
            recv, drainer = a, t
        if bit(act, 5):
            m = min(abs(val), max(0, recv.mp_delta_commit + recv.mp))
            v3 = m if val >= 0 else -m
    if recv.b[0xbb] & 1:                              # state bit24: immune to this damage
        v3 = 0
    if not bit(act, 5):                               # HP damage
        if v3 < 0:
            amt, sign = max(0, abs(v3)), -1
        else:
            amt, sign = min(max(0, recv.hp_delta_commit + recv.hp), abs(v3)), 1
        gain = amt * sign
        if drainer is not None:
            drainer.or32(0xbc, 0x19 if gain < 0 else 0x11)
            drainer.hp_delta = clamp_hp_delta(bt, s32(drainer.hp_delta + gain))
        recv.or32(0xbc, 0x11 if v3 < 1 else 0x19)
        recv.hp_delta = clamp_hp_delta(bt, s32(recv.hp_delta - v3))
        if ((a.b[0xbf] >> 3) & 1) == 0 and a.party_slot != recv.party_slot and a.side != recv.side:
            m = a.member
            if a.side == 0 and gain != 0 and bit(a.act, 15) and m.hp_absorb_pct > 0:
                x = min(recv.hp, abs(cdiv(s32(m.hp_absorb_pct * v3), 100))) * sign
                if recv is a:
                    x = None if drainer is a else -x
                if x is not None:
                    add_damage_hp(bt, a, x)
            if recv.side == 0 and v3 > 0 and recv.member.mp_convert_pct > 0:
                x = max(1, cdiv(s32(recv.member.mp_convert_pct * v3), 100))
                recv.or32(0xbc, 0x29 if x < 0 else 0x21)
                recv.mp_delta = s32(recv.mp_delta + x)
                _clamp_hp_pending(recv)
    else:                                             # MP damage (act bit5)
        if drainer is not None:
            drainer.or32(0xbc, 0x29 if v3 < 0 else 0x21)
            drainer.mp_delta = s32(drainer.mp_delta + v3)
            _clamp_hp_pending(drainer)
        recv.or32(0xbc, 0x21 if v3 < 1 else 0x29)
        recv.mp_delta = s32(recv.mp_delta - v3)
        _clamp_hp_pending(recv)
    if bit(t.result, 4) and (t.b[0xb5] & 0xc):        # damaged while asleep/paralysed: wake
        t.or32(0xd8, 0xc00)
    if (bit(a.act, 12) and t.hp_delta + t.hp > 0 and not bit(a.state, 30)
            and (t.status & 0xc0) == 0 and (t.state & 0xc00) == 0 and t.enemy_flags == 0
            and (t.status_immune & a.add_status) == 0
            and (t.status & a.add_status & 0xfffffeff) == 0 and a.add_status_rate > 0):
        if bt.rand(99) < a.add_status_rate and (t.side == 1 or (t.result & 0x300000) == 0):
            mask = a.add_status
            if recv.side == 1:
                mask &= 0xffffdfff                    # float can't be added to enemies
            t.or32(0xbc, 0x81)
            t.or32(0xe0, mask)
            a.or32(0xc4, mask)
    if a.b[0x630]:
        return
    recv.or32(0xbc, 0x20000000)
    if drainer is not None:
        drainer.or32(0xbc, 0x20000000)


def _clamp_hp_pending(x: Btlact):
    if x.hp_delta <= -10000:
        x.hp_delta = -9999
    elif x.hp_delta >= 10000:
        x.hp_delta = 9999


# --------------------------------------------------------------- targeting ---

def set_target(bt: Battle, x: Btlact, mask: int, chosen: list) -> bool:
    """BattleClass::SetTarget fx:81526 — append x to the candidate list if eligible.

    Ineligible: absent, already listed (by party_slot), state bits 10/17
    (off-field), stone unless mask bit1, KO unless mask bit2, a party member
    with state bit11.
    """
    if x is None or not x.present:
        return False
    if any(c.party_slot == x.party_slot for c in chosen):
        return False
    if (x.state & 0x20400) or (not (mask >> 1) & 1 and (x.status >> 6) & 1) \
            or (not (mask >> 2) & 1 and (x.status >> 7) & 1) \
            or (x.side == 0 and (x.state >> 11) & 1):
        return False
    chosen.append(x)
    return True


def set_random_target(bt: Battle, side: int, mask: int, exclude: Btlact = None):
    """BattleClass::SetRandomTarget fx:81622 — pick ONE target of a side.

    side 0: party slots 0..party_count-1; otherwise the enemy slots 5..12.  Dead
    enemies are never candidates; mask bit3 excludes ``exclude`` (the caster).
    A candidate with state bit25 (decoy) that can act is taken at once; else each
    candidate wearing an item with flags 0x4000 is taken with Rand(100) < 50 (in
    list order); else a weighted draw — front row weight 3, back row 2 — with
    ``r = Rand(total)``, walking r -= w and taking the first entry with r < 1.
    Returns the chosen actor or None.
    """
    chosen = []
    lo, hi = (0, bt.party_count) if side == 0 else (5, 13)
    total = 0
    for s in range(lo, hi):
        x = bt.actors.get(s)
        if x is None:
            continue
        if x.side == 1 and (x.b[0xb4] & 0x80):
            continue
        if (mask >> 3) & 1 and exclude is not None and exclude.party_slot == x.party_slot:
            continue
        if not set_target(bt, x, mask, chosen):
            continue
        if (x.state >> 25) & 1 and (x.status & 0x1ec0) == 0 and (x.state & 0xc02) == 0:
            return x
        total += 3 if x.row == 0 else 2
    if not chosen:
        return None
    for x in chosen:
        if check_equip_flag(bt, x, 0x4000) and bt.rand(100) < 50:
            return x
    r = bt.rand(total)
    for x in chosen:
        r += -3 if x.row == 0 else -2
        if r < 1:
            return x
    return None
