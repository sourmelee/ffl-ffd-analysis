"""Status application — timed statuses, status add/remove, and the commit step.

Transcribed from the Android ``libjniproxy.so`` (fx:N = line in
``Decomp/Functions/libjniproxy_c.c``); differential-tested by
``tools/battle_oracle.py diff``.  Calls into routines outside the resolution
contract (command queue, animation, ATB, death/revival) are recorded in
``Battle.hooks`` in the order the original makes them.
"""

from __future__ import annotations

from .actor import Battle, Btlact, Magic
from .cint import bit, cdiv, s32


def calc_my_timer(bt: Battle, a: Btlact) -> int:
    """BattleClass::CalcMyTimer fx:67279 — one 'turn' of this actor in ATB ticks:
    max(1, max(1, time_unit * atb_base / max(1, SPD')) << 4), SPD' boosted like STR."""
    spd = a.spd
    b26 = bit(a.state, 26)
    bonus = (a.i32(0x208) if bit(a.act, 2) else 0) + (a.i32(0x250) if b26 else 0)
    cnt = b26
    if bit(a.act, 2):
        cnt = 2 if b26 else 1
    if bonus > 0:
        spd = cdiv(s32((((100 - 100 * cnt) if cnt >= 2 else 0) + bonus) * spd), 100)
    d = max(1, max(0, spd))
    t = cdiv(s32(bt.time_unit * bt.atb_base), d)
    return max(1, s32(max(1, t) << 4))


def _quarter(x):
    return cdiv(x, 4) if x >= 0 else (x + 3) >> 2


def set_magic_status(bt: Battle, a: Btlact, k: int, t: int) -> int:
    """BattleClass::SetMagicStatus fx:86417 — make timed status k active for t units.

    Returns 1 when the status is newly applied / refreshed (see per-case notes).
    Timer slots are BTLACT +0x1b0 + 4*idx; one unit = BattleClass+0x7de0 ticks.
    """
    if (a.timed_immune >> (k & 31)) & 1:
        return 0
    tu = bt.time_unit
    if k == 0:                                     # float
        if not bit(a.b[0x95], 5):
            a.or32(0xb4, 0x2000)
            return 1
        return 0
    if k in (1, 2, 6, 7, 8, 9, 10, 11):
        # (factor field, value, timer offset, "already stronger" test)
        field, val, timer = {
            1: (0x138, 0x18, 0x1b4), 2: (0x138, 8, 0x1b4),
            6: (0x140, 0x28, 0x1b8), 7: (0x140, 0x18, 0x1b8),
            8: (0x144, 0x18, 0x1bc), 9: (0x144, 0x28, 0x1bc),
            10: (0x14c, 0x18, 0x1c0), 11: (0x14c, 0x28, 0x1c0)}[k]
        old = a.i32(field)
        # returned value: 1 when the factor was on the other side of neutral / neutral
        if k in (1, 6, 9, 11):
            ret = int(old < val)
            same = old >= val
        else:
            ret = int(old > val)
            same = old <= val
        new_t = s32(tu * t)
        a.set32(field, val)
        if same and new_t <= a.i32(timer):
            return 0
        a.set32(timer, new_t)
        return ret
    if k == 3:                                     # stop
        a.or32(0xb8, 2)
        if a.i32(0x1b0) < s32(tu * t):
            a.set32(0x1b0, s32(tu * t))
        bt.hook('ClearCommand')
        bt.hook('ClsChrGuard')
        if bit(a.state, 23):
            a.set32(0xb8, a.state & 0xff7fffff)
        if bit(a.act, 8):
            a.set32(0xc0, a.act & 0xfffffeff)
        return 1
    if k == 4:                                     # regen
        st = a.state
        ret = int(not bit(st, 7))
        if not bit(st, 7):
            a.set32(0xb8, st | 0x80)
            a.set32(0x1c8, tu)
        a.set32(0x1cc, t)
        return ret
    if k == 5:                                     # sap / slip
        st = a.state
        ret = int(not bit(st, 6))
        if not bit(st, 6):
            a.set32(0xb8, st | 0x40)
            a.set32(0x1d0, cdiv(s32(tu << 4), 6))
        a.set32(0x1d4, t)
        return ret
    if k == 12:                                    # image
        ret = bit(a.state, 2)
        a.or32(0xb8, 4)
        a.set32(0x1dc, min(2, t))
        return ret
    if k in (13, 14, 15):                          # reflect / timed14 / timed15
        sb, timer = {13: (0x20, 0x1e0), 14: (8, 0x1e4), 15: (0x10, 0x1e8)}[k]
        st = a.state
        a.set32(0xb8, st | sb)
        had = 1 if st & sb else 0
        if had or a.i32(timer) < s32(tu * t):
            a.set32(timer, s32(tu * t))
            return had
        return 0
    if k == 16:                                    # ATB reset
        bt.hook('ClearCommand')
        bt.hook('ClsChrGuard')
        act = a.act
        if bit(act, 2):
            a.set32(0x204, 0)
            a.set32(0x208, 0)
            a.set32(0xc0, act & 0xfffffffb)
            bt.hook('ClsWaitEffect')
            act = a.act
        a1 = act
        if bit(act, 3):
            a.set32(0x20c, 0)
            a.set32(0x210, 0)
            a1 = act & 0xfffffff7
            a.set32(0xc0, a1)
        if bit(act, 4):
            a.set32(0x214, 0)
            a.set32(0x218, 0)
            a.set32(0xc0, a1 & 0xffffffef)
        bt.hook('InitATBWait')
        return 1
    if k == 17:                                    # doom
        if not bit(a.state, 0):
            a.or32(0xb8, 1)
            a.set32(0x1ec, cdiv(s32(tu << 5), 5))
        else:
            if a.i32(0x1f0) <= min(99, t):
                return 1
            a.set32(0x1ec, cdiv(s32(tu << 5), 5))
        a.set32(0x1f0, min(99, t))
        return 1
    return 0


def set_magic_status_time(bt: Battle, a: Btlact, idx: int, t: int, force: bool):
    """BattleClass::SetMagicStatusTime — timer slot idx = max(old, t units) (or forced)."""
    v = s32(bt.time_unit * t)
    if v <= a.i32(0x1b0 + 4 * idx) and not force:
        return
    a.set32(0x1b0 + 4 * idx, v)


def add_slowly_stone(bt: Battle, a: Btlact, step: int) -> int:
    """BattleClass::AddSlowlyStone fx:67238 — gradual petrification: counter +0x1f8
    grows by ``step`` per application; above 19 the actor turns to stone."""
    st = a.status
    if not bit(st, 8):
        a.set32(0x1f8, 0)
        a.set32(0xb4, st | 0x100)
    else:
        c = s32(a.i32(0x1f8) + step)
        a.set32(0x1f8, c)
        if c > 0x13:
            a.set32(0xb4, st & 0xfffffeff)
            if a.side == 1:
                bt.hook('DeadBtlCharacter')
                return 1
            bt.hook('ClsDeadChrStatus')
            bt.hook('ClearCommand')
            a.or32(0xb4, 0x40)
            return 1
    a.set32(0x1f4, _quarter(s32(calc_my_timer(bt, a) * 5)))
    return 0


def add_status(bt: Battle, a: Btlact) -> int:
    """BattleClass::AddStatus fx:86259 — apply the committed add mask (+0xe4) to the
    status word, with each status's side effects.  Returns 1 when the actor died
    (stone/KO on an enemy)."""
    m = a.u32(0xe4)
    if not bit(m, 7):
        if not bit(m, 6):
            if bit(m, 8):
                if add_slowly_stone(bt, a, 5) & 1:
                    if a.side != 1:
                        return 0
                    a.hp = 0
                    return 1
                m = a.u32(0xe4)
            if m & 0x600c:
                a.or32(0xb4, m & 0x600c)
                if bit(m, 3):                      # silence: stop chanting / singing
                    st = a.state
                    if bit(st, 21):
                        a.set32(0x638, 0)
                        a.set32(0x500, 0)
                        a.set32(0xb8, st & 0xffdfffff)
                        bt.hook('ClsWaitEffect')
                        st = a.state
                    if bit(st, 28):
                        a.set32(0xb8, st & 0xefffffff)
                    if bit(a.act, 20):
                        a.set32(0xc0, a.act & 0xffefffff)
            m = a.u32(0xe4)
            if m & 0x600:                          # berserk / confuse
                a.or32(0xb4, m & 0x600)
                bt.hook('ClsChrGuard')
                v = 9 if getattr(a, 'hit_by', None) is a else 8   # +0x4f0 == self
                if bit(m, 10):
                    a.set32(0x238, v + bt.rand(3) - 1)
                elif bit(m, 9):
                    a.set32(0x23c, v)
                r = a.result
                bt.hook('ClearCommand')
                if r & 0x380000:
                    bt.hook('CheckPlayerAutoCommand')
            m = a.u32(0xe4)
            if m & 3:                              # poison / venom
                w = a.status | (m & 3)
                if w & 2:
                    w &= 0xfffffffe
                a.set32(0xb4, w)
                a.set32(0x1d8, _quarter(s32(calc_my_timer(bt, a) * 5)))
                m = a.u32(0xe4)
            if m & 0x1800:                         # sleep / paralyse
                bt.hook('ClsChrGuard')
                if bit(m, 12):
                    a.set32(0x22c, 0xffff9c00)
                    a.set32(0x1c4, _quarter(calc_my_timer(bt, a)))
                if bit(m, 11):
                    a.set32(0x234, 0xffff9c00)
                    a.set32(0x230, _quarter(calc_my_timer(bt, a)))
                a.or32(0xb4, m & 0x1800)
                bt.hook('ClearCommand')
                m = a.u32(0xe4)
            if not m & 0x30:
                return 0
            w = a.status ^ (m & 0x30)              # mini / toad TOGGLE
            a.set32(0xb4, w)
            a.or32(0xbc, 0x4000)
            if not bit(w, 5):
                return 0
            st = a.state
            if bit(st, 21):
                a.set32(0x638, 0)
                a.set32(0x500, 0)
                a.set32(0xb8, st & 0xffdfffff)
                bt.hook('ClsWaitEffect')
                st = a.state
            if bit(st, 28):
                a.set32(0xb8, st & 0xefffffff)
            if bit(a.act, 20):
                a.set32(0xc0, a.act & 0xffefffff)
            return 0
        if a.side != 1:                            # stone (party)
            bt.hook('ClsDeadChrStatus')
            bt.hook('ClearCommand')
            a.or32(0xb4, 0x40)
            return 0
    a.hp = 0                                       # KO, or stone on an enemy
    return 0


def cls_status(bt: Battle, a: Btlact):
    """BattleClass::ClsStatus fx:86188 — remove the committed removal mask (+0xdc)."""
    u = a.u32(0xdc) & a.status
    if not bit(u, 7):
        keep = 0xffffffff if (u & 0x40) == 0 else ((u & 0x40) ^ 0xfffffeff)
        w = a.status & keep & ((u & 0x614c) ^ 0xffffffff)
        if u & 0x614c:
            a.set32(0xb4, w)
        if u & 0x600:
            a.set32(0xb4, w & ((u & 0x600) ^ 0xffffffff))
            bt.hook('ClearCommand')
        if u & 3:
            a.set32(0xb4, a.status & 0xfffffffc)
        if bit(u, 12):
            a.set32(0x1c4, 0)
            a.set32(0x22c, 0)
            a.set32(0xb4, a.status & ((u & 0x1000) ^ 0xffffffff))
            bt.hook('ClearCommand')
        if bit(u, 11):
            a.set32(0x230, 0)
            a.set32(0x234, 0)
            a.set32(0xb4, a.status & ((u & 0x800) ^ 0xffffffff))
            bt.hook('ClearCommand')
        if u & 0x30:
            a.set32(0xb4, a.status & ((u & 0x30) ^ 0xffffffff))
            a.or32(0xbc, 0x4000)
        return
    mx = a.max_hp                                  # revival
    if a.i32(0xbc) >= 0 and a.side != 1:
        q = cdiv(mx, 16)
        heal = max(bt.rand(max(0, q)) + q, 1)
        hp = s32(a.hp + heal)
        a.hp = hp
        if hp <= a.max_hp:
            return
    a.hp = mx


def reflection_damage_one(bt: Battle, a: Btlact) -> int:
    """BattleClass::ReflectionDamageOne fx:85934 — commit and APPLY one actor's
    pending results: HP/MP deltas, status removal (ClsStatus) and addition
    (AddStatus), queued timed statuses (SetMagicStatus with the queued time) and
    the actor's auto statuses (re-applied with t = 10), the element-shift barrier
    (effect kind 4) and the "HP <= max/8" flag (state bit29).  Death, revival,
    transformation and animation are hooks.
    """
    old_status = a.status
    hp_c = s32(a.hp_delta_commit + a.hp_delta)
    rem_new, rem_c = a.status_remove, a.status_remove_commit
    mp_c = s32(a.mp_delta_commit + a.mp_delta)
    a.hp_delta = 0
    a.hp_delta_commit = hp_c
    a.mp_delta = 0
    a.mp_delta_commit = mp_c
    add_c = a.status_add_commit | a.status_add
    a.status_remove = 0
    a.status_remove_commit = rem_c | rem_new
    a.status_add = 0
    a.status_add_commit = add_c
    if a.b[0xbe] & 1:
        bt.hook('DeadBtlCharacter')
        bt.hook('SetChrWaitAnim')
        return 1
    if hp_c != 0:
        hp = s32(a.hp + hp_c)
        a.hp = hp
        if a.b[0x632]:
            hp = a.i32(0x634)
            a.set32(0x634, 0)
            a.hp = hp
        a.b[0x632] = 0
        if hp_c < 0:
            a.or32(0x1a4, 0x200)
            a.set32(0x1ac, a.i32(0x1ac) + 1)
            if hp < 1:
                a.hp = 0
        elif a.max_hp < hp:
            a.hp = a.max_hp
    if mp_c != 0:
        mp = s32(a.mp + mp_c)
        a.mp = mp
        if mp < 0:
            a.mp = 0
        elif mp > a.max_mp:
            a.mp = a.max_mp
    if rem_c | rem_new:
        cls_status(bt, a)
        add_c = a.status_add_commit
    if add_c and (a.status & 0xc0) == 0 and a.hp > 0 and (add_status(bt, a) & 1):
        return 1
    if bit(old_status, 7):
        if a.hp > 0:
            bt.hook('ReturnBtlCharacter')
            return 1
        return 0
    if bit(old_status, 6):
        if bit(a.status, 6):
            return 0
        a.set32(0x638, 0)
        bt.hook('InitATBWait')
        st = a.state
        crit = int(a.hp <= cdiv(a.max_hp, 8))
        a.set32(0xb8, (st & 0xc0000000) | (st & 0x1fffffff) | (crit << 29))
        bt.hook('SetStartAction')
        if not bit(a.result, 14) or a.side != 0:
            return 1
        if a.present:
            bt.hook('SoundCtrlClass::ReserveSE2')
            bt.hook('SetBtlPlayerModel')
            a.set32(0xbc, a.result & 0xffffbfff)
        return 1
    for k in range(18):
        if (a.u32(0xe8) >> k) & 1:
            set_magic_status(bt, a, k, a.i32(0xec + 4 * k))
    for k in range(18):
        if (a.u32(0x9c) >> k) & 1:
            set_magic_status(bt, a, k, 10)
    if bit(a.result, 12):
        c = a.i32(0x228)
        a.set32(0x228, c - 1)
        if c - 1 == 0 or c < 1:
            a.set32(0x220, 0)
        a.set32(0xbc, a.result & 0xffffefff)
    if a.i32(0x134) < 1:
        st = a.state
    else:
        m = bt.magic.get(a.i32(0x134)) or Magic()
        mode = m.get(0x24, 'i16')
        if (mode - 5) & 0xffffffff < 4:
            a.set32(0x220, mode - 4)
        st = a.state | 0x400000
        a.set32(0x224, m.element)
        a.set32(0x228, m.get(0x2a, 'i16'))
    crit = int(a.hp <= cdiv(a.max_hp, 8))
    a.set32(0xb8, (st & 0xc0000000) | (st & 0x1fffffff) | (crit << 29))
    if a.hp < 1:
        ret = 1
        bt.hook('DeadBtlCharacter')
    elif bit(a.result, 14) and a.side == 1:
        ret = 1
        bt.hook('SetEnemyTransformStatus')
        if a.b[0x504] and not a.b[0x506]:
            a.b[0x506] = 1
            bt.wait_count += 1
    elif bit(a.result, 14) and a.side == 0:
        bt.hook('SetPlayerTransform')
        if a.status & 0x30:
            bt.hook('ClsChrGuard')
        ret = 1
    else:
        ret = 0
    if a.b[0x504]:
        return ret
    if a.status & 0xc0:
        bt.hook('SetChrWaitAnim')
        return 1
    bt.hook('SetStartAction')
    return 1
