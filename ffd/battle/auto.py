"""Automatic actions (Confuse, Berserk, AI-controlled guests), command entry and
action targeting.

Reference models of the machine code (``libjniproxy.so``), ARM-verified with
``tools/battle_oracle.py`` (cases ``autoplayer``, ``autoenemy``, ``setcmd``,
``tgtbuf``, ``tgtlist``, ``startscript``).  Spec: ``docs/formats/battle_resolution.md``
§8.7.

How an automatic action flows::

    party member's ATB full ─► CheckPlayerAutoCommand
        neither Berserk (status bit9) nor Confuse (bit10): the member's own AI
            (StartBattleScript bank 0, mode 4 — guests); no script → the menu
        else: target mode (+0x490) chosen, +0x478 = 1, SetCommand(a, 1 = Attack)
            → the ordinary "Attack" command: charge (≥ ¼ turn while Berserk or
              Confused), command queue, turn start copies +0x490 → +0x434,
              SetStartAction(10) → the normal physical-attack pipeline
    monster's turn popped from the command queue ─► CheckEnemyAutoAction
        Berserk, or Confuse without a "confused" hook (bank-0 hook 2):
            +0x434 = target mode, SetStartAction(0x12) with play action 1 (attack)
        otherwise StartBattleScript(mode 4): a Confused monster runs its hook 2

The "kinds" are **target modes** of ``SetAtkTargetBuf`` (absolute sides:
0 chosen party member / random party member, 1 all party, 2 random party member,
3 KO'd party, 4 chosen enemy / first enemy in cursor order, 5 all enemies,
6 random enemy, 7 KO'd enemies, 8 everyone, 9 chosen, 10 random enemy, 11 own
side except self, 12 random ally except self).
"""

from __future__ import annotations

import struct

from .actor import Battle, Btlact, call
from .cint import cdiv, s32
from . import physical as P
from . import status as ST


# ------------------------------------------------------------- targeting ---

def _set_target(bt: Battle, x: Btlact, mask: int) -> bool:
    return P.set_target(bt, x, mask, bt.cur_targets)


def set_random_target(bt: Battle, side: int, mask: int, exclude: Btlact = None) -> int:
    """BattleClass::SetRandomTarget fx:81622 at list level: the resolved list
    (BC+0x7e9c/+0x7ea0) becomes the one actor drawn by
    ``physical.set_random_target`` (side 0 = party slots 0..party_count−1, anything
    else = monster slots 5..12), or empty.  Returns 1 if one was taken.  (The
    machine code first fills the list with every candidate and then keeps the
    winner; the weighted walk cannot fail, so the result is the same.)"""
    x = P.set_random_target(bt, side, mask, exclude)
    bt.cur_targets = [x] if x is not None else []
    return int(x is not None)


def _f32(v) -> float:
    return struct.unpack('<f', struct.pack('<f', float(v)))[0]


def _i(v: float) -> int:
    """float → int32 as FCVTZS (truncate, saturate)."""
    if v != v:
        return 0
    if v >= 2147483647.0:
        return 0x7fffffff
    if v <= -2147483648.0:
        return -0x80000000
    return int(v)


def enemy_cursor_key(a: Btlact, k: int) -> int:
    """CreateTargetIDList sort key of monster slot 5 + k: left edge (x − w/2) in
    bits 20.., bottom (y + h/2) in bits 8.., 8 − k in the low byte (int32 wrap).
    x, y = BTLACT +0x63c/+0x640 (screen position), w, h = the object's size floats
    (MtxObjCtrl +0x64/+0x68)."""
    w, h = a.obj_size or (0.0, 0.0)
    left = _i(_f32(_f32(float(a.i32(0x63c))) - _f32(_f32(w) * 0.5)))
    bottom = _i(_f32(_f32(_f32(h) * 0.5) + _f32(float(a.i32(0x640)))))
    return s32(((8 - k) | (left << 20) | (bottom << 8)) & 0xFFFFFFFF)


def _can_list(x: Btlact) -> bool:
    if x is None or not x.present or x.obj_visible is None:
        return False
    if x.side == 1:
        return not x.status & 0xc0
    return x.side != 0 or not x.state & 0x20400


def create_target_id_list(bt: Battle, kind: int, flags: int, who: Btlact = None) -> list:
    """BattleClass::CreateTargetIDList fx:68505 — the target cursor's id list
    (used by the menu and by Berserk).

    kind 0/1: flags bit0 → party slots in order (present, drawn, targetable: KO /
    Stone monsters excluded, off-field party excluded), bit1 → −2 ("all") appended;
    kind 4/5: flags bit2 → the drawn living monsters sorted by
    :func:`enemy_cursor_key` **descending** (right-most left edge first), bit3 → −4
    appended; 8 → [−6]; 9 → [the menu actor's slot] (BC+0x6e20) or [who's], none
    → []; 11 → [−2]; others → []."""
    out = []
    if kind in (0, 1):
        if flags & 1:
            for s in range(max(0, bt.party_count)):
                if _can_list(bt.actors.get(s)):
                    out.append(s)
        if flags >> 1 & 1:
            out.append(-2)
    elif kind in (4, 5):
        if flags >> 2 & 1:
            keyed = []
            for k in range(8):
                x = bt.actors.get(5 + k)
                if _can_list(x):
                    keyed.append((enemy_cursor_key(x, k), 5 + k))
            keyed.sort(reverse=True)
            out = [s for _, s in keyed]
        if flags >> 3 & 1:
            out.append(-4)
    elif kind == 8:
        out = [-6]
    elif kind == 9:
        if bt.menu_actor is not None:
            out = [bt.menu_actor.party_slot]
        elif who is not None:
            out = [who.party_slot]
        else:
            return []
    elif kind == 11:
        out = [-2]
    else:
        return []
    if out:
        bt.hook('memcpy')                         # copied to the caller's buffer
    return out


def set_atk_target_buf(bt: Battle, mode: int, a: Btlact, chosen, mask: int) -> None:
    """BattleClass::SetAtkTargetBuf fx:81740 — build the action's target list
    (BC+0x7f08/+0x7f10) for target ``mode`` (module doc), attacker ``a`` and the
    chosen target ``chosen`` (BTLACT +0x448 of the pass).

    Quirks kept: mode 0 with no usable chosen party member (and mask bit0 clear)
    falls back to a *random* party member; mode 10 "random" draws from the
    monster side only; mode 8 takes party slots 0..4 regardless of the party size;
    mode 4 for a party attacker with no chosen monster takes the first monster in
    cursor order *without* SetTarget's checks, and a monster attacker falls back to
    a random monster.  The resolved list is cleared afterwards and the mask is kept
    in BC+0x7e98.

    The prologue also clears the **alternate** list (reflect / Cover destinations) and
    — through the u64 store at BC+0x7f74 — the **Cover count** BC+0x7f78, so a Cover
    rolled for an earlier pass does not survive a new target build."""
    bt.alt_targets = []
    bt.cur_targets = []
    bt.targets = []
    bt.cover_count = 0
    party = [bt.actors.get(s) for s in range(max(0, bt.party_count))]
    monsters = [bt.actors.get(s) for s in range(5, 13)]
    extra = None
    if mode == 0:
        if chosen is not None and chosen.side == 0:
            _set_target(bt, chosen, mask)
        if not bt.cur_targets and not mask & 1:
            set_random_target(bt, 0, mask)
    elif mode == 1:
        for x in party:
            if x is not None:
                _set_target(bt, x, mask)
    elif mode == 2:
        set_random_target(bt, 0, mask)
    elif mode == 3:
        for x in party:
            if x is not None and x.present and x.status & 0x80:
                _set_target(bt, x, mask | 4)
    elif mode == 4:
        if chosen is not None and chosen.side == 1:
            _set_target(bt, chosen, mask)
        if not bt.cur_targets and not mask & 1:
            ids = create_target_id_list(bt, 4, 4) if a.side == 0 else []
            if ids and ids[0] >= 0:
                extra = bt.actors[ids[0]]
            else:
                set_random_target(bt, 1, mask)
    elif mode == 5:
        for x in monsters:
            if x is not None:
                _set_target(bt, x, mask)
    elif mode in (6, 10):
        set_random_target(bt, 1, mask)
    elif mode == 7:
        for x in monsters:
            if x is not None and x.present and x.status & 0x80:
                _set_target(bt, x, mask | 4)
    elif mode == 8:
        for s in range(5):
            x = bt.actors.get(s)
            if x is not None:
                _set_target(bt, x, mask)
        for x in monsters:
            if x is not None:
                _set_target(bt, x, mask)
    elif mode == 9:
        if chosen is not None:
            _set_target(bt, chosen, mask)
    elif mode == 11:
        rng = range(5, 13) if a.side == 1 else range(max(0, bt.party_count))
        for s in rng:
            x = bt.actors.get(s)
            if x is not None and x.party_slot != a.party_slot:
                _set_target(bt, x, mask)
    elif mode == 12:
        set_random_target(bt, int(a.side != 0), mask | 8, exclude=a)
    lst = list(bt.cur_targets) + ([extra] if extra is not None else [])
    bt.target_mask = mask
    bt.targets = lst
    bt.cur_targets = []


# ------------------------------------------------------ automatic actions ---

def check_player_auto_command(bt: Battle, a: Btlact) -> int:
    """BattleClass::CheckPlayerAutoCommand fx:67767 — a party member whose ATB is
    full: 1 when it acts without the menu.

    Neither Berserk (status bit9) nor Confuse (bit10): the member's own battle
    script (StartBattleScript(0, a, 4, +0x18); guests with AI) decides.  Else the
    menu is closed if it was open for this member, and the queued action becomes
    command 1 (Attack) with target mode (+0x490):

    * Confused (with or without Berserk): Rand(9999) ≤ 6999 → 2 (a random party
      member — the attacker itself included), else 6 (a random monster); chosen
      target +0x4a0 = self (unused by these modes);
    * Berserk only: 4 with no chosen target → the first monster in cursor order;
    * Berserk + Confuse that rolled 6: if the first command in the member's list
      (+0x2b4, −1-terminated) whose default action is 1 has target-class bit3
      ("all"), mode 5 (every monster).
    """
    st = a.status
    if not st & 0x600:
        from . import scheduler as SC
        return call(bt, 'StartBattleScript', lambda: SC.start_battle_script(bt, 0, a, 4, a.i32(0x18))[0])
    if bt.menu_actor is not None and bt.menu_actor.party_slot == a.party_slot:
        bt.hook('EndBattleMenu')
        st = a.status
    a.set_ptr(0x4a0, a)
    if not st >> 10 & 1:
        mode = 4
        a.set_ptr(0x4a0, None)
    else:
        mode = 6 if bt.rand(9999) > 6999 else 2
        st = a.status
    a.set32(0x490, mode)
    a.set32(0x478, 1)
    if st >> 9 & 1 and mode == 6:
        i = 0
        cid = a.i32(0x2b4)
        while cid >= 0:
            c = bt.command(cid)
            if c.b[0x26] == 1:
                if c.b[0x1c] >> 3 & 1:
                    a.set32(0x490, 5)
                break
            i += 1
            cid = a.i32(0x2b8 + 4 * (i - 1))
    call(bt, 'SetCommand', set_command, bt, a, 1)
    return 1


def check_enemy_auto_action(bt: Battle, a: Btlact) -> int:
    """BattleClass::CheckEnemyAutoAction fx:68705 — a monster's turn: 1 when it
    attacks automatically (BattleScaduleMain then SetStartAction(a, 0x12) and the
    play action BC+0x81c4 = 1, the plain attack).

    Berserk: target mode 2 (random party member) — or, when also Confused and
    Rand(9999) ≤ 6999, 6 (a random monster).  Confuse alone: a monster with a
    bank-0 hook 2 returns 0 (StartBattleScript then runs that "confused" hook);
    otherwise Rand(9999) ≤ 6999 → 6 (a random fellow monster), else 2.
    The pass is reset: +0x448 (chosen) = 0, +0x41c (pass) = 0, +0x420 (passes) = 1.
    """
    st = a.status
    if not st >> 9 & 1:
        if not st >> 10 & 1:
            return 0
        sid = a.i32(0x18)
        if sid != -1:
            bt.hook('BufferControl::Get')
            h = bt.bsc_hooks.get(sid)
            if h is not None and h[2] >= 0:
                return 0
        bt.play_action = 1
        mode = 6 if bt.rand(9999) <= 6999 else 2
    else:
        bt.play_action = 1
        if not st >> 10 & 1 or bt.rand(9999) > 6999:
            mode = 2
        else:
            mode = 6
    a.set32(0x434, mode)
    a.set_ptr(0x448, None)
    a.set32(0x41c, 0)
    a.set32(0x420, 1)
    return 1


def set_command(bt: Battle, a: Btlact, cmd: int) -> None:
    """BattleClass::SetCommand fx:67827 — a command was chosen (menu, auto action,
    BSC COMMAND): start its charge.

    result bit19 (in the menu queue) off; KO / Stone → nothing more.  +0x474 =
    command; the base time is the actor's turn length (CalcMyTimer) unless the
    command's flags (+0x12) say bit1 → time_unit·16, or (bit0 clear) bit2 → the
    spells' cast times (the largest of turn·magic+0x1c/100 over the +0x478 queued
    spells, at least 125 % of their mean when there are several).  Charge =
    base·command+0x10/100; **Berserk or Confuse: at least base/4**; party members
    × (100 − MEMBER_STATUS+0x14c) % (clamped 0..100, floor 0).  +0x414 = charge,
    +0x410 = 0, +0x13c = command+0x14, result bit20 (charging).  Stances end: state
    bits 24/25; 20 unless the command is 3 (Defend); unless act bit2: ClsWaitEffect
    and 21 (song: +0x638/+0x500); 23; act bit8; state bit28; act bit20.  Command
    +0x16 ≠ 0 → wait pose +0x638 = it − 1.  An able actor with no charge joins the
    command queue at once (result bit20 → bit21)."""
    a.set32(0xbc, a.result & 0xfff7ffff)
    if a.b[0xb4] & 0xc0:
        return
    a.set32(0x474, cmd)
    c = bt.command(cmd)
    t = ST.calc_my_timer(bt, a)
    f = c.b[0x12]
    base = t
    if not f & 1:
        if f >> 1 & 1:
            base = s32(bt.time_unit << 4)
        elif f >> 2 & 1:
            n = a.i32(0x478)
            if n < 1:
                base = 0
            else:
                tot = mx = 0
                for i in range(n):
                    m = bt.magic.get(a.i32(0x47c + 4 * i))
                    ct = m.get(0x1c, 'i16') if m is not None else 0
                    v = cdiv(s32(t * ct), 100)
                    tot = s32(v + tot)
                    mx = max(v, mx)
                base = mx
                if n > 1:
                    base = max(base, cdiv(cdiv(s32(tot * 125), 100), n))
            bt.hook('GameClass::_sprintf')
    charge = cdiv(s32(base * c.get(0x10, 'i16')), 100)
    if a.b[0xb5] & 6:
        charge = max(charge, (base + 3) >> 2 if base < 0 else base >> 2)
    if a.present and a.side == 0:
        p = min(100, max(0, 100 - a.member.i32(0x14c)))
        charge = max(0, cdiv(s32(p * charge), 100))
    st = a.state
    a.set32(0x414, charge)
    a.set32(0x410, 0)
    a.set32(0x13c, c.get(0x14, 'i16'))
    a.set32(0xbc, a.result | 0x100000)
    if st & 0x3000000:
        st &= 0xfcffffff
        a.set32(0xb8, st)
    if st >> 20 & 1 and a.i32(0x474) != 3:
        st &= 0xffefffff
        a.set32(0xb8, st)
    if not a.b[0xc0] >> 2 & 1:
        bt.hook('ClsWaitEffect')
        st = a.state
    if st >> 21 & 1:
        a.set32(0x638, 0)
        a.set32(0x500, 0)
        a.set32(0xb8, st & 0xffdfffff)
        bt.hook('ClsWaitEffect')
        st = a.state
    if st >> 23 & 1:
        st &= 0xff7fffff
        a.set32(0xb8, st)
    act = a.act
    if act >> 8 & 1:
        act &= 0xfffffeff
        a.set32(0xc0, act)
    if st >> 28 & 1:
        a.set32(0xb8, st & 0xefffffff)
    if act >> 20 & 1:
        a.set32(0xc0, act & 0xffefffff)
    w = c.b[0x16]
    if w:
        a.set32(0x638, w - 1)
        bt.hook('SetChrWaitAnim')
    if (not a.status & 0x18c0 and not a.state >> 1 & 1 and a.i32(0x1b0) < 1
            and not a.result >> 21 & 1 and a.i32(0x414) < 1):
        a.set32(0xbc, a.result & 0xffefffff)
        from . import scheduler as SC
        call(bt, 'AddCommandQueue', SC.add_command_queue, bt, a)
        a.set32(0xbc, a.result | 0x200000)
