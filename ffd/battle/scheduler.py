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
``CheckCounter``, ``CheckEnemyAutoAction`` and ``CheckPlayerAutoCommand`` are
taken to return 0 (as in the oracle) unless the case runs them natively
(``bt.native``); ``CheckBattleEnd`` is ``ffd.battle.death.check_battle_end``.
"""

from __future__ import annotations

from .actor import Battle, Btlact, call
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
    from . import action as AC
    hold = atb_hold(bt, actors)
    if not bt.hooks_off:
        for slot in range(13):
            if not bt.hook0_done[slot]:
                bt.hook0_done[slot] = 1
                x = actors.get(slot)
                if x is not None and x.present and call(      # bank-0 hook 0 (init)
                        bt, 'StartBattleScript', lambda: start_battle_script(bt, 0, x, 0, x.i32(0x18))[0]) & 1:
                    bt.flags_7df0 |= 1
                    return
    if bt.formation_script > 0 and not hold:
        for slot in range(13):
            x = actors.get(slot)
            if x is not None and x.present:
                if call(bt, 'StartBattleScript',                # formation script, mode 100
                        lambda: start_battle_script(bt, 0, x, 100, bt.formation_script)[0]) & 1:
                    bt.flags_7df0 |= 4
                    if call(bt, 'BattleScriptExec', AC.battle_script_exec, bt) & 1:
                        return
                break
    bt.flags_7df0 &= 0xfffffffb
    call(bt, 'CalcBattleFieldParam', ST.calc_battle_field_param, bt)
    for slot in range(13):
        x = actors.get(slot)
        if x is not None and x.present and bit(x.result, 28):
            x.set32(0xbc, x.result & 0xefffffff)
            if call(bt, 'StartBattleScript',                    # death hook (mode 3)
                    lambda: start_battle_script(bt, 0, x, 3, x.i32(0x18))[0]) & 1:
                x.or32(0xc0, 0x200)
                if call(bt, 'BattleScriptExec', AC.battle_script_exec, bt) & 1:
                    return
    from . import death as DE
    from . import auto as AU
    if call(bt, 'CheckCounter', AC.check_counter, bt) & 1:
        return
    # CheckBattleEnd runs even when the ATB is held; a decided battle ends the pass
    # before the status ticks and the queue (fx:71465).
    if call(bt, 'CheckBattleEnd', DE.check_battle_end, bt) & 1 or hold:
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
                if call(bt, 'CheckEnemyAutoAction', AU.check_enemy_auto_action, bt, x) & 1:
                    call(bt, 'SetStartAction', set_start_action, bt, x, 0x12)   # auto attack
                else:
                    call(bt, 'StartBattleScript',
                         lambda: start_battle_script(bt, 0, x, 4, x.i32(0x18))[0])   # AI turn
                bt.enemy_turns = s32(bt.enemy_turns - 1)
            elif x.side == 0:
                _start_player_turn(x)
                call(bt, 'SetStartAction', set_start_action, bt, x, 10)
                x.set32(0x19c, s32(x.i32(0x19c) + 1))     # turn counter (BSC param 0)
            x.or32(0xbc, 0x2000000)
            call(bt, 'CheckEnemyPosition', AC.check_enemy_position, bt)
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
                if call(bt, 'CheckPlayerAutoCommand', AU.check_player_auto_command, bt, x) & 1:
                    continue                              # acts by itself: no menu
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


# ------------------------------------------------------------- frame driver ---

def check_action_wait(bt: Battle) -> int:
    """BattleClass::CheckActionWait fx:71017 — 1 while an action or a script frame
    is in flight.

    Every started action (pending table BC+0x8138, record +0x508+0x20·depth, field
    +4) and every BSC frame (BC+0x81cc+0x2c·i, field +8, i = 0..BC+0x81c0) carries a
    *sequence number* taken from BC+0x8130 + 1 when it starts.  Busy = any of them
    ≥ 0.  BC+0x8130 then drops to the highest live number (−1 if none), so the most
    recently started action/frame is always the one that runs (BattleScriptExec
    only steps its top frame while BC+0x8130 ≤ the frame's number) and an
    interrupted one resumes when the newer one ends."""
    top, busy = -1, False
    for k in range(13):
        s = bt.pending[k]
        if s >= 0:
            x = bt.actors.get(s)
            v = x.i32(0x50c + 0x20 * x.i32(0x608)) if x is not None else 0
            busy |= v > top
            top = max(top, v)
    for i in range(bt.script_top + 1):
        v = bt.frame_seq[i] if i < len(bt.frame_seq) else 0
        busy |= v > top
        top = max(top, v)
    if top < bt.seq:
        bt.seq = top
    return int(busy)


def battle_scadule(bt: Battle) -> None:
    """BattleClass::BattleScadule fx:64106 — one battle frame.

    1. DamageActionExec (commit; returns 1 while numbers are shown) → stop;
    2. apply request BC+0x7db4 → ReflectionDamage (1 = a death/revival/animation
       to play) → stop;
    3. anything in flight (CheckActionWait, inlined) → ChrActionExec, else
       BattleScriptExec; then BC+0x7df0 bit16 off, and if bit17 (set by the
       Self-Destruct type, magic special 10) → bits 16/17 off and CheckBattleEnd
       right away.  Stop;
    4. else: roster-changed bit (BC+0x7dec bit14) off, and the battle phase runs:
       0 start message (preemptive 0x109 / sneak attack 0x10a / back attack
       0x10b, BC+0x7df4 |= 0x100, BC+0x7d70 = max(1, time_unit·40/16) when −1)
       → phase 1; 1 SetChrWaitAnim on every present actor → phase 2;
       2 BattleScaduleMain; 3 Win; 4 Lose; 5 Escape; 6 End; 7 Teleport.
       Phases 0/1 also zero BC+0x6e04/+0x6e08 (u64 store with the phase word)."""
    from . import death as DE
    if call(bt, 'DamageActionExec', DE.damage_action_exec, bt) & 1:
        return
    if bt.apply_pending and call(bt, 'ReflectionDamage', DE.reflection_damage, bt) & 1:
        return
    if check_action_wait(bt):
        from . import action as AC
        if call(bt, 'ChrActionExec', AC.chr_action_exec, bt) & 1:
            return
        if call(bt, 'BattleScriptExec', AC.battle_script_exec, bt) & 1:
            return
        f = bt.flags_7df0
        bt.flags_7df0 = f & 0xfffeffff
        if f >> 17 & 1:
            bt.flags_7df0 = f & 0xfffcffff
            call(bt, 'CheckBattleEnd', DE.check_battle_end, bt)
        return
    if bt.control_flags >> 14 & 1:
        bt.control_flags &= 0xffffbfff
    ph = bt.phase & 0xFFFFFFFF
    if ph > 7:
        return
    if ph == 0:
        sf = bt.start_flags
        if sf & 1 or sf & 6:
            bt.hook('GameClass::GetSystemMessage',        # 0x109 / 0x10a / 0x10b
                    0x109 if sf & 1 else 0x10a if sf & 2 else 0x10b)
            bt.hook('StartTopMessage')
        bt.wait_flags |= 0x100
        if bt.msg_timer == -1:
            bt.msg_timer = max(1, cdiv(s32(bt.msg_unit * 40), 16))
        nxt = 1
    elif ph == 1:
        for s in range(13):
            x = bt.actors.get(s)
            if x is not None and x.present:
                bt.hook('SetChrWaitAnim')
        nxt = 2
    elif ph == 2:
        call(bt, 'BattleScaduleMain', battle_scadule_main, bt, bt.actors)
        return
    elif ph == 5:
        from . import escape as ES
        call(bt, 'BattleScaduleEscape', ES.battle_scadule_escape, bt)
        return
    else:
        from . import victory as VI
        name, fn = {3: ('BattleScaduleWin', VI.battle_scadule_win),
                    4: ('BattleScaduleLose', VI.battle_scadule_lose),
                    6: ('BattleScaduleEnd', VI.battle_scadule_end),
                    7: ('BattleScaduelTelepo', VI.battle_scadule_telepo)}[ph]
        call(bt, name, fn, bt)
        return
    bt.phase_timer = bt.phase_timer2 = 0
    bt.phase, bt.phase_step = nxt, 0


def start_battle_script(bt: Battle, bank: int, a: Btlact, mode: int, sid: int) -> int:
    """BattleClass::StartBattleScript fx:67978 — push a BSC frame; 1 if pushed.

    No push when the stack is full (BC+0x81c0 ≥ 31) or ``sid`` is −1.  The entry:
    mode 4 (the turn) of a **Confused** actor (status bit10) becomes mode 2 (the
    "confused" hook); modes 4 and 100 enter at the record body (+8) — bank 0
    mode 4 also counts a turn (+0x19c += 1; not when redirected to hook 2) —
    other modes at record + 2·mode + hook[mode] and fail (0) when that hook is
    negative.  The frame keeps the *requested* mode (so END_ACTION of a confused
    turn still restarts the ATB), owner / selected / attacker = the actor's slot,
    +0x18 = 0xff, +0x24/+0x28 = −1, and the next sequence number (BC+0x8130 + 1,
    which becomes the newest); BC+0x81c8 = 0 and the actor's +0x174 = −1.
    Returns ``(1, pc)`` / ``(0, None)``; ``pc`` is the file offset of the entry
    in ``bsc.dat`` (``bt.bsc_offsets[sid]`` = the record's offset)."""
    if bt.script_top >= 0x1f:
        return 0, None
    bt.hook('BufferControl::Get')
    if sid == -1:
        return 0, None
    rec = (bt.bsc_offsets if bank == 0 else bt.bsc_offsets1).get(sid, 0)
    eff = 2 if a.b[0xb5] & 4 else 4
    if mode != 4:
        eff = mode
    if eff in (100, 4):
        pc = rec + 8
        if bank == 0 and eff == 4:
            a.set32(0x19c, s32(a.i32(0x19c) + 1))
    else:
        h = (bt.bsc_hooks.get(sid) or (-1, -1, -1, -1))[eff] if 0 <= eff < 4 else -1
        if h < 0:
            return 0, None
        pc = rec + 2 * eff + h
    bt.script_top = s32(bt.script_top + 1)
    bt.seq = s32(bt.seq + 1)
    if 0 <= bt.script_top < len(bt.frame_seq):
        bt.frame_seq[bt.script_top] = bt.seq
        bt.frames[bt.script_top] = {'bank': bank, 'mode': mode, 'owner': a.party_slot,
                                    'sel': a.party_slot, 'pc': pc, 'op': 0xff,
                                    'a1': a.party_slot, 'a2': a.party_slot, 'tmode': -1, 'tslot': -1}
    bt.bsc_x81c8 = 0
    a.set32(0x174, -1)
    return 1, pc


def set_start_action(bt: Battle, a: Btlact, action: int, quiet: bool = False) -> None:
    """BattleClass::SetStartAction fx:81224 — start an action for ``a`` from scratch.

    BC+0x7df4 bit3; the actor's slot goes into the pending table BC+0x8138[13]
    (its existing entry, else the first free one — count +0x8134 + 1 — and nothing
    at all when the table is full); a player command (action 10) with equipment flag
    0x8000 sets the break-damage-limit bit BC+0x7df0 bit16; the action stack is
    **reset to depth 0** (+0x608 = 0; any nested action is dropped) with record
    {+0x508 action id, +0x50c = ++BC+0x8130 (the newest sequence number)}, the
    acting byte +0x504 = 1; SetChrStatusNoDisp unless ``quiet``.

    Action ids (ChrActionExec): 1 attack, 2 magic, 10 player command start, 0xb magic
    use, 0xc magic effect, 0xd protect, 0xe Libra, 0x10 walk back (party revival),
    0x11 end, 0x12 monster action, 0x15 transform, 0x16 monster return (revival),
    0x17 drained (message 0x10e, then 0x18/0x19), 0x18 death, 0x19 boss death,
    0x1a rewards + hide, 0x1b cut down (Zantetsuken), 0x1d swap, 0x20 self-destruct,
    0x21 chain explosion."""
    bt.wait_flags |= 8
    slot = a.party_slot
    if slot in bt.pending:
        idx = bt.pending.index(slot)
    elif -1 in bt.pending:
        idx = bt.pending.index(-1)
        bt.pending_count = s32(bt.pending_count + 1)
    else:
        return
    bt.pending[idx] = slot
    if action == 10:
        from . import physical as P
        if P.check_equip_flag(bt, a, 0x8000):
            bt.flags_7df0 |= 0x10000
    a.set32(0x608, 0)
    a.b[0x508:0x528] = bytes(0x20)
    a.set32(0x508, action)
    bt.seq = s32(bt.seq + 1)
    a.b[0x504] = 1
    a.set32(0x50c, bt.seq)
    if not quiet:
        bt.hook('SetChrStatusNoDisp')
