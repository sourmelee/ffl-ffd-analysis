"""The battle scheduler pass — where periodic statuses sit in the battle timeline.

Reference model of ``BattleClass::BattleScaduleMain`` (fx:71283) and the helpers
it drives, ARM-verified with ``tools/battle_oracle.py`` (cases ``sched``,
``queue``, ``basetimer``, ``startatb``).  Spec: ``docs/formats/battle_resolution.md``
§8.5.

One *pass* runs from ``BattleScadule`` in battle phase 2 whenever no action and
no script frame is pending (``ChrActionExec`` / ``BattleScriptExec`` run instead),
after ``DamageActionExec`` and ``ReflectionDamage`` had their turn:

1. *hold*: in wait mode the ATB stops while a sub-menu is open (below);
2. per-actor init scripts (bank-0 hook 0, once each), the formation script (mode 100);
3. ``CalcBattleFieldParam``; death scripts (result bit28 → hook 3);
4. ``CheckCounter``, ``CheckBattleEnd``; unless held, ``CheckChrStatusInterval``
   (status ticks, ``ffd.battle.status``) — anything to show ends the pass here;
5. tick counter +1; pop one actor from the command queue and start its turn
   (enemy: AI script mode 4 or its confused/berserk auto action; player: the
   queued command) — that ends the pass;
6. otherwise every able actor's ATB moves: gauge += speed' (``speed_factor``, 8 /
   16 / 24, with the side modifier k5); at the threshold a player goes to the menu
   queue (or acts automatically when confused/berserk) and an enemy waits
   ``time_unit/8`` more (the "charge" bar) before joining the command queue.

Calls into scripts, animation and menus are hooks; ``StartBattleScript``,
``CheckCounter``, ``CheckBattleEnd``, ``CheckEnemyAutoAction`` and
``CheckPlayerAutoCommand`` are taken to return 0 (as in the oracle).
"""

from __future__ import annotations

from .actor import Battle, Btlact
from .cint import bit, cdiv, s32
from . import status as ST


def _able(x, need_present=True) -> bool:
    """(Present,) not Stone/KO/Sleep/Paralysis (status & 0x18c0), not Stopped, stop
    timer out.  The queue pop does not test ``present``."""
    return (x is not None and (x.present or not need_present) and (x.status & 0x18c0) == 0
            and not bit(x.state, 1) and x.i32(0x1b0) < 1)


def atb_hold(bt: Battle, actors: dict) -> bool:
    """True when the ATB (and the status ticks) are frozen this pass.

    Normally: wait mode on (BC+0x6e0d) and the config word GameClass+0x1a14c 0,
    and either BC+0x7c4c or a menu depth (BC+0x6e18) > 1.  With battle-control
    bit0 (BC+0x7dec) the pass is held outright when BC+0x7de8 bit4 is set, when
    there is no party, or when every able party member is off-field (state bits
    10/17); otherwise the normal rule applies."""
    def normal():
        if bt.wait_mode == 0 or bt.cfg_active != 0:
            return False
        if bt.menu_busy:
            return True
        return bt.menu_depth > 1
    if not bt.control_flags & 1:
        return normal()
    if not bit(bt.start_flags, 4) and bt.party_count > 0:
        live = off = 0
        for slot in range(bt.party_count):
            x = actors.get(slot)
            if x is not None and x.present and (x.status & 0x1ec0) == 0 and not bit(x.state, 1):
                live += 1
                if x.state & 0x20400:
                    off += 1
        if live != off:
            return normal()
    return True


def add_command_queue(bt: Battle, x: Btlact) -> None:
    """BattleClass::AddCommandQueue — append to the ready ring (13 slots) unless an
    actor with the same slot number is already in it."""
    if any(q is not None and q.party_slot == x.party_slot for q in bt.cmd_queue):
        return
    bt.cmd_queue[bt.cmd_tail] = x
    bt.cmd_tail = (bt.cmd_tail + 1) % 13


def add_menu_queue(bt: Battle, x: Btlact) -> None:
    """BattleClass::AddMenuQueue — players only; same de-duplication."""
    if x.side == 1:
        return
    if any(q is not None and q.party_slot == x.party_slot for q in bt.menu_queue):
        return
    bt.menu_queue[bt.menu_tail] = x
    bt.menu_tail = (bt.menu_tail + 1) % 13


_COPY = ((0x434, 0x490, 8), (0x46c, None, 8), (0x424, 0x47c, 8), (0x418, 0x474, 4), (0x42c, 0x484, 4),
         (0x43c, 0x498, 4), (0x458, 0x4b0, 8), (0x430, 0x488, 4), (0x440, 0x49c, 4), (0x450, 0x4a8, 8),
         (0x448, 0x4a0, 8), (0x460, 0x4b8, 8), (0x41c, 0, 4), (0x420, 0x478, 4), (0x468, 0x4d0, 4))


def _start_player_turn(x: Btlact) -> None:
    """The queued command (+0x474.. / +0x490..) becomes the current action (+0x418..)."""
    for dst, src, n in _COPY:
        if src is None:
            x.b[dst:dst + n] = b'\xff' * n
        elif src == 0:
            x.b[dst:dst + n] = bytes(n)
        else:
            x.b[dst:dst + n] = bytes(x.b[src:src + n])


def battle_scadule_main(bt: Battle, actors: dict) -> None:
    """BattleClass::BattleScaduleMain fx:71283 — one scheduler pass (see module doc)."""
    hold = atb_hold(bt, actors)
    if not bt.hooks_off:
        for slot in range(13):
            if not bt.hook0_done[slot]:
                bt.hook0_done[slot] = 1
                x = actors.get(slot)
                if x is not None and x.present:
                    bt.hook('StartBattleScript')          # bank-0 hook 0 (returns 0 here)
    if bt.formation_script > 0 and not hold:
        for slot in range(13):
            x = actors.get(slot)
            if x is not None and x.present:
                bt.hook('StartBattleScript')              # formation script, mode 100
                break
    bt.flags_7df0 &= 0xfffffffb
    bt.hook('CalcBattleFieldParam')
    for slot in range(13):
        x = actors.get(slot)
        if x is not None and x.present and bit(x.result, 28):
            x.set32(0xbc, x.result & 0xefffffff)
            bt.hook('StartBattleScript')                  # death hook (mode 3)
    bt.hook('CheckCounter')
    bt.hook('CheckBattleEnd')
    if hold:
        return
    if ST.check_chr_status_interval(bt, actors) & 1:
        return
    bt.tick_count = s32(bt.tick_count + 1)
    if bt.cmd_head != bt.cmd_tail:
        h = bt.cmd_head
        x = bt.cmd_queue[h]
        bt.cmd_queue[h] = None
        bt.cmd_head = (h + 1) % 13
        if _able(x, need_present=False) and bit(x.result, 21):
            bt.flags_7df0 &= 0xfffffffe
            if x.side == 1:
                bt.hook('CheckEnemyAutoAction')
                bt.hook('StartBattleScript')              # AI turn, mode 4
                bt.enemy_turns = s32(bt.enemy_turns - 1)
            elif x.side == 0:
                _start_player_turn(x)
                bt.hook('SetStartAction')
                x.set32(0x19c, s32(x.i32(0x19c) + 1))     # turn counter (BSC param 0)
            x.or32(0xbc, 0x2000000)
            bt.hook('CheckEnemyPosition')
            return
    for slot in range(13):
        x = actors.get(slot)
        if not _able(x) or bit(x.result, 21):
            continue
        sp = max(0, cdiv(s32(bt.side_mod[x.side][5] * x.speed_factor), 100) + x.speed_factor)
        r = x.result
        if not bit(r, 20):
            if bit(r, 19):
                continue                                  # waiting in the menu queue
            g = s32(x.i32(0x408) + sp)
            x.set32(0x408, g)
            if x.i32(0x40c) > g:
                continue
            if x.side == 0:
                if bit(x.state, 21):                      # a song stops when the turn comes
                    x.set32(0x638, 0)
                    x.set32(0x500, 0)
                    x.set32(0xb8, x.state & 0xffdfffff)
                    bt.hook('ClsWaitEffect')
                    bt.hook('SetChrWaitAnim')
                bt.hook('CheckPlayerAutoCommand')         # confused / berserk: acts by itself
                add_menu_queue(bt, x)
                x.or32(0xbc, 0x80000)
            else:
                x.set32(0x410, 0)
                tu = bt.time_unit
                x.set32(0x414, (tu + 7) >> 3 if tu < 0 else tu >> 3)
                x.or32(0xbc, 0x100000)
        else:
            v = s32(x.i32(0x410) + sp)
            x.set32(0x410, v)
            if x.i32(0x414) <= v:
                x.set32(0xbc, x.result & 0xffefffff)
                add_command_queue(bt, x)
                x.or32(0xbc, 0x200000)


def init_base_timer(bt: Battle, actors: dict) -> None:
    """BattleClass::InitBaseTimer — atb_base (BC+0x7e8c) = max(1, average SPD (+0x68)
    of the present party members, slots 0..party_count−1)."""
    tot = n = 0
    for slot in range(max(0, bt.party_count)):
        x = actors.get(slot)
        if x is not None and x.present:
            tot = s32(tot + x.spd)
            n += 1
    bt.atb_base = max(1, cdiv(tot, n) if n > 0 else tot)


def set_start_atb(bt: Battle, actors: dict) -> None:
    """BattleClass::SetStartATB — battle start: atb_base as InitBaseTimer, then for every
    present actor InitATBWait and, unless Stone/KO, the opening gauge: preemptive
    (BC+0x7de8 bit0) = party full / enemies' threshold doubled; back attack (bit1) =
    enemies full / party empty; otherwise threshold·Rand(8)/24 (0 … 7/24 full)."""
    init_base_timer(bt, actors)
    for slot in range(13):
        x = actors.get(slot)
        if x is None or not x.present:
            continue
        ST.init_atb_wait(bt, x)
        if x.status & 0xc0:
            continue
        thr = x.i32(0x40c)
        if bt.start_flags & 1:
            if x.side != 0:
                x.set32(0x40c, s32(thr << 1))
                continue
            x.set32(0x408, thr)
        elif bt.start_flags & 2:
            if x.side != 1:
                continue
            x.set32(0x408, thr)
        else:
            x.set32(0x408, cdiv(s32(thr * bt.rand(8)), 0x18))
