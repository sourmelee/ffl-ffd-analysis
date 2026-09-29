"""Status application — timed statuses, status add/remove, and the commit step.

Transcribed from the Android ``libjniproxy.so`` (fx:N = line in
``Decomp/Functions/libjniproxy_c.c``); differential-tested by
``tools/battle_oracle.py diff``.  Calls into routines outside the resolution
contract (command queue, animation, ATB, death/revival) are recorded in
``Battle.hooks`` in the order the original makes them.
"""

from __future__ import annotations

from .actor import Battle, Btlact, Magic, call, deref
from .cint import bit, cdiv, s32


def _sched():
    from . import scheduler
    return scheduler


def _death():
    from . import death
    return death


def _set_hp_critical_quiet(a: Btlact) -> None:
    """state bit29 = HP <= max/8 (no animation hook)."""
    st = a.state
    a.set32(0xb8, (st & 0xc0000000) | (st & 0x1fffffff) | (int(a.hp <= _cdiv8(a.max_hp)) << 29))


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
        call(bt, 'ClearCommand', _death().clear_command, bt, a)
        call(bt, 'ClsChrGuard', _death().cls_chr_guard, bt, a)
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
        call(bt, 'ClearCommand', _death().clear_command, bt, a)
        call(bt, 'ClsChrGuard', _death().cls_chr_guard, bt, a)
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
        call(bt, 'InitATBWait', init_atb_wait, bt, a)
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
                call(bt, 'DeadBtlCharacter', _death().dead_btl_character, bt, a, True)
                return 1
            call(bt, 'ClsDeadChrStatus', cls_dead_chr_status, bt, a)
            call(bt, 'ClearCommand', _death().clear_command, bt, a)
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
                call(bt, 'ClsChrGuard', _death().cls_chr_guard, bt, a)
                v = 9 if getattr(a, 'hit_by', None) is a else 8   # +0x4f0 == self
                if bit(m, 10):
                    a.set32(0x238, v + bt.rand(3) - 1)
                elif bit(m, 9):
                    a.set32(0x23c, v)
                r = a.result
                call(bt, 'ClearCommand', _death().clear_command, bt, a)
                if r & 0x380000:                   # it had a command: pick the forced one now
                    from . import auto
                    call(bt, 'CheckPlayerAutoCommand', auto.check_player_auto_command, bt, a)
            m = a.u32(0xe4)
            if m & 3:                              # poison / venom
                w = a.status | (m & 3)
                if w & 2:
                    w &= 0xfffffffe
                a.set32(0xb4, w)
                a.set32(0x1d8, _quarter(s32(calc_my_timer(bt, a) * 5)))
                m = a.u32(0xe4)
            if m & 0x1800:                         # sleep / paralyse
                call(bt, 'ClsChrGuard', _death().cls_chr_guard, bt, a)
                if bit(m, 12):
                    a.set32(0x22c, 0xffff9c00)
                    a.set32(0x1c4, _quarter(calc_my_timer(bt, a)))
                if bit(m, 11):
                    a.set32(0x234, 0xffff9c00)
                    a.set32(0x230, _quarter(calc_my_timer(bt, a)))
                a.or32(0xb4, m & 0x1800)
                call(bt, 'ClearCommand', _death().clear_command, bt, a)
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
            call(bt, 'ClsDeadChrStatus', cls_dead_chr_status, bt, a)
            call(bt, 'ClearCommand', _death().clear_command, bt, a)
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
            call(bt, 'ClearCommand', _death().clear_command, bt, a)
        if u & 3:
            a.set32(0xb4, a.status & 0xfffffffc)
        if bit(u, 12):
            a.set32(0x1c4, 0)
            a.set32(0x22c, 0)
            a.set32(0xb4, a.status & ((u & 0x1000) ^ 0xffffffff))
            call(bt, 'ClearCommand', _death().clear_command, bt, a)
        if bit(u, 11):
            a.set32(0x230, 0)
            a.set32(0x234, 0)
            a.set32(0xb4, a.status & ((u & 0x800) ^ 0xffffffff))
            call(bt, 'ClearCommand', _death().clear_command, bt, a)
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
        call(bt, 'DeadBtlCharacter', _death().dead_btl_character, bt, a, True)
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
            call(bt, 'ReturnBtlCharacter', _death().return_btl_character, bt, a)
            return 1
        return 0
    if bit(old_status, 6):
        if bit(a.status, 6):
            return 0
        a.set32(0x638, 0)
        call(bt, 'InitATBWait', init_atb_wait, bt, a)
        st = a.state
        crit = int(a.hp <= cdiv(a.max_hp, 8))
        a.set32(0xb8, (st & 0xc0000000) | (st & 0x1fffffff) | (crit << 29))
        call(bt, 'SetStartAction', _sched().set_start_action, bt, a, 0x10)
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
        call(bt, 'DeadBtlCharacter', _death().dead_btl_character, bt, a, True)
    elif bit(a.result, 14) and a.side == 1:
        ret = 1
        from . import action as AC
        call(bt, 'SetEnemyTransformStatus', AC.set_enemy_transform_status, bt, a, True)
        if a.b[0x504] and not a.b[0x506]:
            a.b[0x506] = 1
            bt.wait_count += 1
    elif bit(a.result, 14) and a.side == 0:
        from . import action as AC
        call(bt, 'SetPlayerTransform', AC.set_player_transform, bt, a)
        if a.status & 0x30:
            call(bt, 'ClsChrGuard', _death().cls_chr_guard, bt, a)
        ret = 1
    else:
        ret = 0
    if a.b[0x504]:
        return ret
    if a.status & 0xc0:
        bt.hook('SetChrWaitAnim')
        return 1
    call(bt, 'SetStartAction', _sched().set_start_action, bt, a, 0x10, True)
    return 1


# ------------------------------------------------------ periodic statuses ---
# The battle timeline (docs/formats/battle_resolution.md §8.x): every scheduler
# pass (BattleScaduleMain, when no action or script is running and the menu does
# not hold time) calls CheckChrStatusInterval once *before* the ATB gauges move;
# if it reports anything (a tick number to show, a death) the ATB does not move
# on that pass.  Pending HP set here is committed by DamageActionExec and applied
# by ReflectionDamage on the next BattleScadule calls, like any action.

def _cdiv8(x: int) -> int:
    return (x + 7) >> 3 if x < 0 else x >> 3


def _set_hp_critical(bt: Battle, a: Btlact, hp: int) -> None:
    """state bit29 = HP <= max/8; SetChrWaitAnim when it flips."""
    st = a.state
    new = (st & 0xc0000000) | (st & 0x1fffffff) | (int(hp <= _cdiv8(a.max_hp)) << 29)
    a.set32(0xb8, new)
    if new != st:
        bt.hook('SetChrWaitAnim')


def _rebuild_resolved(bt: Battle) -> None:
    """The target-copy prologue without the last-attacker stamps (tick paths)."""
    bt.cur_targets = [(bt.alt_targets[i] if i < len(bt.alt_targets) else None)
                      if deref(t, 'rebuild resolved list: NULL target').u32(0xbc) & 4 else t
                      for i, t in enumerate(bt.targets)]


def _damage_phase(bt: Battle) -> None:
    bt.dmg_phase, bt.dmg_phase_hold = 1, 0           # u16 store at +0x7db0
    if not bt.script_hold:
        bt.apply_pending, bt.apply_flag = 1, 0       # u16 store at +0x7db4


def boosted_vit(a: Btlact) -> int:
    """VIT with the boost-A (+0x208, act bit2) and boost-B (+0x244, state bit26)
    percentages, as GetCharacterParam k7 but without the side modifier."""
    b26 = bit(a.state, 26)
    bonus = a.i32(0x244) if b26 else 0
    if bit(a.act, 2):
        cnt = 2 if b26 else 1
        bonus = s32(a.i32(0x208) + bonus)
    else:
        cnt = b26
    v = a.vit
    if bonus > 0:
        v = cdiv(s32((((100 - 100 * cnt) if cnt >= 2 else 0) + bonus) * v), 100)
    return v


def check_magic_status_interval(bt: Battle, a: Btlact, k: int) -> int:
    """BattleClass::CheckMagicStatusInterval fx:67017 — advance timed status k by one
    scheduler pass.  Returns 0 nothing, 1 a status ended, 2 the actor died (Sap,
    Doom), 3 a Regen tick (pending HP set, damage phase requested).

    Timers (BTLACT, set by SetMagicStatus): Haste/Slow +0x1b4, Stop +0x1b0,
    Atk± +0x1b8, Protect/Def− +0x1bc, Shell/MDef− +0x1c0 count down 1 per pass
    (`t·time_unit`); Reflect/timed14/15 +0x1e0/+0x1e4/+0x1e8 likewise; Regen
    +0x1c8 counts down 2 per pass and ticks every time_unit·½ passes, +0x1cc ticks
    left; Sap +0x1d0 counts down 16 per pass (period (time_unit·16)/6), +0x1d4 ticks
    left; Doom +0x1ec counts down by the speed factor (period time_unit·32/5),
    +0x1f0 is the number shown.  Float (0), Slow (2 — shares Haste's timer), the
    "down" halves 7/9/11, Image (12) and ATB reset (16) have no interval."""
    if not 1 <= k <= 17:
        return 0
    if k in (1, 6, 8, 10):                           # factor statuses: back to neutral
        timer, field, neutral = {1: (0x1b4, 0x138, 0x10), 6: (0x1b8, 0x140, 0x20),
                                 8: (0x1bc, 0x144, 0x20), 10: (0x1c0, 0x14c, 0x20)}[k]
        t = a.i32(timer)
        if t > 0 or a.i32(field) != neutral:
            a.set32(timer, s32(t - 1))
            if t - 1 == 0 or t < 1:
                a.set32(field, neutral)
                return 1
        return 0
    if k == 3:                                       # Stop
        if not bit(a.state, 1):
            return 0
        t = a.i32(0x1b0)
        a.set32(0x1b0, s32(t - 1))
        if t - 1 != 0 and t > 0:
            return 0
        a.set32(0xb8, a.state & 0xfffffffd)
        return 1
    if k == 4:                                       # Regen
        if not bit(a.state, 7):
            return 0
        t = a.i32(0x1c8)
        a.set32(0x1c8, s32(t - 2))
        if t >= 2:
            return 0
        mh = a.max_hp
        a.set32(0xc8, max((mh + 0x3f) >> 6 if mh < 0 else mh >> 6, 1))   # pending heal = maxHP/64
        a.or32(0xbc, 0x11)
        _rebuild_resolved(bt)
        _damage_phase(bt)
        c = a.i32(0x1cc)
        a.set32(0x1cc, s32(c - 1))
        if c - 1 == 0 or c < 1:
            a.set32(0xb8, a.state & 0xffffff7f)
            return 3
        a.set32(0x1c8, bt.time_unit)
        return 3
    if k == 5:                                       # Sap: direct HP loss, no number
        if not bit(a.state, 6):
            return 0
        t = a.i32(0x1d0)
        a.set32(0x1d0, s32(t - 0x10))
        if t - 0x10 != 0 and t > 0xf:
            return 0
        mh = a.max_hp
        hp = s32(a.hp - max((mh + 0x7f) >> 7 if mh < 0 else mh >> 7, 1))
        a.hp = hp
        if hp < 1:
            hp = 0
            a.hp = 0
            if not a.b[0x62f]:
                if a.side == 1:
                    a.or32(0xbc, 0x20000)
                    call(bt, 'DeadBtlCharacter', _death().dead_btl_character, bt, a, True)
                    return 2
                if a.side == 0:
                    call(bt, 'DeadBtlCharacter', _death().dead_btl_character, bt, a, True)
                    bt.hook('SetChrWaitAnim')
                return 2
        _set_hp_critical(bt, a, hp)
        c = a.i32(0x1d4)
        a.set32(0x1d4, s32(c - 1))
        if c - 1 != 0 and c > 0:
            a.set32(0x1d0, cdiv(s32(bt.time_unit << 4), 6))
            return 0
        a.set32(0xb8, a.state & 0xffffffbf)
        return 1
    if k in (13, 14, 15):                            # Reflect / timed14 / timed15
        timer, mask = {13: (0x1e0, 0xffffffdf), 14: (0x1e4, 0xfffffff7), 15: (0x1e8, 0xffffffef)}[k]
        t = a.i32(timer)
        if t > 0:
            a.set32(timer, s32(t - 1))
            if t - 1 == 0:
                a.set32(0xb8, a.state & mask)
                return 1
        return 0
    if k == 17:                                      # Doom (not while stopped)
        if a.state & 3 != 1:
            return 0
        t = s32(a.i32(0x1ec) - a.speed_factor)
        a.set32(0x1ec, t)
        if t > 0:
            return 0
        c = a.i32(0x1f0)
        a.set32(0x1f0, s32(c - 1))
        if c > 0:
            a.set32(0x1ec, cdiv(s32(bt.time_unit << 5), 5))
            return 0
        a.set32(0xb8, a.state & 0xfffffffe)
        call(bt, 'DeadBtlCharacter', _death().dead_btl_character, bt, a, True)
        return 2
    return 0


def calc_battle_field_param(bt: Battle) -> None:
    """BattleClass::CalcBattleFieldParam fx:72302 — the **song / dance field**, rebuilt from
    scratch on every call (each scheduler pass, after an apply step, when a song starts).

    Both side tables (BC+0x11c ``side_mod`` and BC+0x160 ``side_mod2``, [side][k] percent,
    k = 0 level, 1 HP regen, 2 MP regen, 3 strength / weapon attack, 4 (magic), 5 speed) are
    zeroed; every present actor with state bit21 (singing) contributes its song (magic id
    +0x500): for each k in the magic's mask (+0x2e), side = the other side when magic
    +0x26 == 2 else its own, table = side_mod2 when magic +0x42 bit11 else side_mod, value =
    magic +0x2c for k = 1, 2 when that is > 0 else magic +0x2a, negated when magic +0x24 == 1;
    it is stored only when larger in magnitude than the entry (the strongest song wins — songs
    do not add up).  Then side_mod += side_mod2 entry by entry; with no HP regen on either
    side the HP tick timer BC+0x14c restarts at 4·time_unit, likewise MP (+0x150)."""
    t1 = [[0] * 6 for _ in range(2)]
    t2 = [[0] * 6 for _ in range(2)]
    for slot in range(13):
        a = bt.actors.get(slot)
        if a is None or not a.present or not a.state >> 21 & 1:
            continue
        m = bt.magic.get(a.i32(0x500)) or Magic()
        mask = m.get(0x2e, 'i16') & 0xFFFFFFFF
        amt, amt12 = m.get(0x2a, 'i16'), m.get(0x2c, 'i16')
        neg, other = m.get(0x24, 'i16') == 1, m.get(0x26, 'i16') == 2
        tab = t2 if m.get(0x42, 'u16') & 0x800 else t1
        side = (~a.u32(0x14) & 1) if other else a.u32(0x14)
        if side > 1:
            raise NotImplementedError(f'CalcBattleFieldParam: side {side} indexes past the tables')
        for k in range(6):
            if not mask >> k & 1:
                continue
            v = amt12 if (k in (1, 2) and amt12 >= 1) else amt
            if abs(tab[side][k]) < v:
                tab[side][k] = -v if neg else v
    bt.side_mod = [[s32(t1[s][k] + t2[s][k]) for k in range(6)] for s in range(2)]
    bt.side_mod2 = t2
    if bt.side_mod[0][1] == 0 and bt.side_mod[1][1] == 0:
        bt.hp_regen_timer = s32(bt.time_unit << 2)
    if bt.side_mod[0][2] == 0 and bt.side_mod[1][2] == 0:
        bt.mp_regen_timer = s32(bt.time_unit << 2)


def _period(bt: Battle, name: str) -> bool:
    """A BattleClass countdown of 16 per pass; True (and reloaded to time_unit·4)
    when it runs out.  0 or negative = off."""
    v = getattr(bt, name)
    if v < 1:
        return False
    setattr(bt, name, s32(v - 0x10))
    if v > 0xf and v - 0x10 != 0:
        return False
    setattr(bt, name, s32(bt.time_unit << 2))
    return True


def check_chr_status_interval(bt: Battle, actors: dict) -> int:
    """BattleClass::CheckChrStatusInterval fx:66303 — one scheduler pass of every
    periodic status.  Returns 1 when something must be shown or resolved (the ATB
    then does not advance this pass).  ``actors``: slot -> Btlact (slots 0..12).

    Order: battlefield-element countdown (16/pass; on expiry only the palette
    fade happens this pass) → side HP/MP ticks every time_unit·4/16 passes
    (side_mod[side][1]/[2] ‰ of max per tick, /255) → per living, on-field actor:
    HP tick, MP tick, re-apply auto statuses (+0x9c, t = 10), the 18 timed
    statuses (check_magic_status_interval), then — unless Stopped — petrification,
    paralysis, sleep and poison, each on its own countdown of speed-factor per pass."""
    fe = bt.field_element_turns
    if fe >= 1:
        bt.field_element_turns = s32(fe - 0x10)
        if not (fe > 0xf and fe - 0x10 != 0):
            bt.field_element_turns = 0
            for k in range(8):
                if bt.field_element >> k & 1:
                    bt.hook('GetTexture')            # palette fade of the element colour (UI)
                    bt.bg_dirty = 1
            bt.wait_time = max(bt.wait_time, 8)
            bt.wait_flags |= 2
            return 1
    hp_tick = _period(bt, 'hp_regen_timer')
    mp_tick = _period(bt, 'mp_regen_timer')
    ret = 0
    for slot in range(13):
        a = actors.get(slot)
        if a is None or not a.present or a.status & 0xc0 or a.b[0xb9] & 0xc:
            continue
        if hp_tick:
            k1 = bt.side_mod[a.side][1]
            if k1 >= 0:
                hp = a.hp
                if k1:
                    inc = max(cdiv(s32(a.max_hp * k1), 0xff), 1)
                    hp = a.max_hp if s32(a.hp + inc) > a.max_hp else s32(a.hp + inc)
                    a.hp = hp
                _set_hp_critical(bt, a, hp)
            else:
                hp = s32(a.hp + min(cdiv(s32(a.max_hp * k1), 0xff), -1))
                a.hp = hp
                if hp < 1:
                    a.hp = hp = 0
                    if not a.b[0x62f]:
                        ret = 1
                        call(bt, 'DeadBtlCharacter', _death().dead_btl_character, bt, a, True)
                        if a.side == 0:
                            bt.hook('SetChrWaitAnim')
                        continue
                _set_hp_critical(bt, a, hp)
        if mp_tick:
            k2 = bt.side_mod[a.side][2]
            if k2 < 0:
                a.mp = max(0, s32(a.mp + min(cdiv(s32(a.max_mp * k2), 0xff), -1)))
            elif k2 > 0:
                v = s32(a.mp + max(cdiv(s32(a.max_mp * k2), 0xff), 1))
                a.mp = a.max_mp if a.max_mp <= v else v
        for k in range(18):
            if a.u32(0x9c) >> k & 1:
                set_magic_status(bt, a, k, 10)
        changed = False
        for k in range(18):
            r = check_magic_status_interval(bt, a, k)
            if r == 3:
                ret = 1
                bt.regen_display = 1
            elif r == 2:
                ret = 1
                changed = True
            elif r == 1:
                changed = True
        if not bit(a.state, 1):
            st = a.status
            if bit(st, 8):                              # petrifying
                c = s32(a.i32(0x1f4) - a.speed_factor)
                a.set32(0x1f4, c)
                if c < 1:
                    if add_slowly_stone(bt, a, 1) & 1:
                        if a.side == 1:
                            ret |= int(a.b[0x504] != 0)
                        bt.hook('SetChrWaitAnim')
                        continue
                    st = a.status
                    changed = True
            if bit(st, 12):                             # paralysis: VIT-based recovery
                c = s32(a.i32(0x1c4) - a.speed_factor)
                a.set32(0x1c4, c)
                if c < 1:
                    r = bt.rand(10000)
                    v = a.i32(0x22c)
                    if v < 80000 and cdiv(v, 32) <= r:
                        a.set32(0x1c4, _quarter(calc_my_timer(bt, a)))
                        x = s32(max(0, boosted_vit(a)) * 100 + 0xc800)
                        a.set32(0x22c, s32(v + cdiv(x, 16)))
                        st = a.status
                    else:
                        a.set32(0x1c4, 0)
                        changed = True
                        a.set32(0x22c, 0)
                        st = a.status & 0xffffefff
                        a.set32(0xb4, st)
            if bit(st, 11):                             # sleep: MND-based recovery
                c = s32(a.i32(0x230) - a.speed_factor)
                a.set32(0x230, c)
                if c < 1:
                    r = bt.rand(10000)
                    v = a.i32(0x234)
                    if v < 80000 and cdiv(v, 32) <= r:
                        a.set32(0x230, _quarter(calc_my_timer(bt, a)))
                        a.set32(0x234, s32(v + cdiv(s32(a.mnd * 100 + 0xc800), 16)))
                        st = a.status
                    else:
                        changed = True
                        a.set32(0x230, 0)
                        a.set32(0x234, 0)
                        st = a.status & 0xfffff7ff
                        a.set32(0xb4, st)
            if st & 3:                                  # poison (1/16) / venom (1/8)
                c = s32(a.i32(0x1d8) - a.speed_factor)
                a.set32(0x1d8, c)
                if c < 1:
                    div = 8 if st & 2 else 16
                    mh = a.max_hp
                    x = s32(max(0, boosted_vit(a)) * mh)
                    iv = s32((x * -0x51eb851f) >> 32)
                    dmg = max(((iv >> 10) - (iv >> 31)) + cdiv(mh, div), 1)   # maxHP/div - VIT'*maxHP/3200
                    a.set32(0xc8, -dmg)
                    a.or32(0xbc, 0x11)
                    a.set32(0x1d8, _quarter(s32(calc_my_timer(bt, a) * 5)))
                    _rebuild_resolved(bt)
                    ret = 1
                    _damage_phase(bt)
        if changed:
            bt.hook('SetChrWaitAnim')
    return ret


def init_atb_wait(bt: Battle, a: Btlact) -> None:
    """BattleClass::InitATBWait fx:80077 — restart the actor's ATB after it acted
    (also at battle start and death).  Skipped for a counterattack (result bit24)
    while BC+0x7df0 bit9.  Counts down the per-*turn* statuses: boost A (+0x204),
    INT boost (+0x20c), MND boost (+0x214), **Confuse** (+0x238) and **Berserk**
    (+0x23c; both set by AddStatus to 8 (9 if self-inflicted), Confuse ±1 random);
    gauge +0x408 = 0, threshold +0x40c = max(1, CalcMyTimer · delay%(+0x13c) / 100),
    +0x13c back to 100."""
    r = a.result
    if bit(r, 24) and bit(bt.flags_7df0, 9):
        return
    if bit(a.act, 2):
        c = a.i32(0x204)
        a.set32(0x204, s32(c - 1))
        if c - 1 == 0 or c < 1:
            a.set32(0x204, 0)
            a.set32(0x208, 0)
            a.set32(0xc0, a.act & 0xfffffffb)
            bt.hook('ClsWaitEffect')
            r = a.result
    a.set32(0x408, 0)
    a.set32(0xbc, r & 0xffc7ffff)
    t = calc_my_timer(bt, a)
    a.set32(0x40c, max(1, cdiv(s32(a.i32(0x13c) * t), 100)))
    act = a.act
    a.set32(0x13c, 100)
    if bit(act, 3):
        c = a.i32(0x20c)
        a.set32(0x20c, s32(c - 1))
        if c - 1 == 0 or c < 1:
            act &= 0xfffffff7
            a.set32(0x20c, 0)
            a.set32(0x210, 0)
            a.set32(0xc0, act)
    if bit(act, 4):
        c = a.i32(0x214)
        a.set32(0x214, s32(c - 1))
        if c - 1 == 0 or c < 1:
            a.set32(0x214, 0)
            a.set32(0x218, 0)
            a.set32(0xc0, act & 0xffffffef)
    st0 = a.status
    st = st0
    if bit(st0, 10):
        c = a.i32(0x238)
        a.set32(0x238, s32(c - 1))
        if c - 1 == 0 or c < 1:
            st = st0 & 0xfffffbff
            a.set32(0xb4, st)
            if not a.b[0x504] and (st0 & 0xc0) == 0:
                call(bt, 'SetStartAction', _sched().set_start_action, bt, a, 0x10, True)   # walk back
                st = a.status
    if bit(st, 9):
        c = a.i32(0x23c)
        a.set32(0x23c, s32(c - 1))
        if c - 1 == 0 or c < 1:
            a.set32(0xb4, st & 0xfffffdff)


def cls_dead_chr_status(bt: Battle, a: Btlact) -> None:
    """BattleClass::ClsDeadChrStatus — what KO / stone wipes.  Keeps Mini/Toad (and
    Stone/KO, bit15) on party members only; clears every timed status and timer,
    the boosts, the factor fields, most state/result bits; re-applies the auto
    statuses (t = 10)."""
    a.set32(0x408, 0)
    call(bt, 'ClsChrGuard', _death().cls_chr_guard, bt, a)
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
    st = a.status
    a.speed_factor = 0x10
    a.set32(0x140, 0x20)
    a.set32(0x144, 0x20)
    a.set32(0xb4, st & 0xffff80f0)
    a.set32(0x14c, 0x20)
    if a.side == 1:
        a.set32(0xb4, st & 0xffff80c0)
    a.set32(0xb0, 0)
    for off in range(0x1b0, 0x1d0, 4):
        a.set32(off, 0)
    a.set32(0xa8, 100)
    a.set32(0xac, 0)
    for off in range(0x1d0, 0x1f0, 4):
        a.set32(off, 0)
    a.set32(0xb8, a.state & 0x430000)
    a.set32(0xbc, a.result & 0x4008000)
    for off in range(0x1f0, 0x260, 4):
        a.set32(off, 0)
    for k in range(18):
        if a.u32(0x9c) >> k & 1:
            set_magic_status(bt, a, k, 10)
