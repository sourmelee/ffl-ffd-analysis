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

from .actor import Battle, Btlact, call, deref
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


# ------------------------------------------------------------ Auto-battle ---

def is_item_select_for_command(c, it, strict: bool = False) -> bool:
    """GameClass::IsItemSelectForCommand(command, item, strict): command +0x1e bit8 and item
    +0x20 bit2 (with ``strict``: not item type 1..23); or bit10 / 11 / 12 with item +0x20 bit
    6 / 7 / 8."""
    f, g = c.get(0x1e, 'u16'), it.get(0x20, 'u16')
    ok = bool(f >> 8 & 1 and g >> 2 & 1 and not (strict and 1 <= it.b[0x10] <= 23))
    if f >> 10 & 1 and g >> 6 & 1:
        ok = True
    if f >> 11 & 1 and g >> 7 & 1:
        ok = True
    if f >> 12 & 1 and g >> 8 & 1:
        ok = True
    return ok


def _sealed(a: Btlact, m) -> bool:
    st = a.u32(0xb4)
    return ((m.b[0x10] < 0x11 or st & 0x20)
            and ((st >> 3 & 1 and m.b[0x20] >> 5 & 1) or (st >> 5 & 1 and not m.b[0x20] >> 6 & 1)))


def set_auto_mode_command(bt: Battle, a: Btlact) -> None:
    """BattleClass::SetAutoModeCommand fx:68050 — **Auto-battle** (BC+0x6e35 set): a party
    member whose turn comes repeats the command it last chose from the menu, as recorded in
    its MEMBER_STATUS by EndBattleMenu (+0x494 command, +0x498 play-action type, +0x49c
    passes, per pass +0x4a0 spell / item id, +0x4a8 "from a hand" byte, +0x4ac target mode,
    +0x4b4 target slot, +0x4bc the +0x4c0 value).

    The record is replayed when the command is still in the actor's menu (+0x2b0 / +0x2b4)
    and IsAbilityUse allows it, and — for a spell command (command +0x1e bit0, +0x20 bit0
    clear) — every pass's spell is still castable (act bit30, or the character's bitmap),
    not sealed by Silence / Toad and affordable (cost types 1/2: MP ≥ GetMagicUseLostValue;
    other nonzero types fail); for an item command (+0x20 bit0) every item is still
    selectable for the command and in the bag (or in a hand when the byte says so).  Passes
    get their spell / flag / mode / +0x4c0 back and the target: the recorded slot if it is
    still in CreateTargetIDList(mode, 5), else the list's first entry — **written to pass 0's
    target** whatever the pass (quirk).  Otherwise: the first menu command with default play
    action 1 → **command 1** against the first monster (mode 4; mode 5 = all when that
    command's +0x1c bit3); none → **Defend** (command 3, self, mode 9).  Then SetCommand."""
    from .action import get_magic_use_lost_value, mgc
    from .commands import is_ability_use
    if not bt.auto_on:
        return
    if bt.menu_actor is a:
        bt.hook('EndBattleMenu')
    m = deref(a.member, 'SetAutoModeCommand: player without MEMBER_STATUS')
    bt.hook('SetBtlPlayerAbility')
    cmd = m.get(0x494, 'i16')
    n = m.i32(0x49c)
    restore = None
    if cmd >= 0 and a.i32(0x2b0) > 0:
        for i in range(a.u32(0x2b0)):
            if a.u32(0x2b4 + 4 * i) != cmd & 0xffff:
                continue
            if is_ability_use(bt, a, cmd):
                c = bt.command(cmd)
                if not c.get(0x1e, 'u16') & 1:
                    restore = n
                elif not c.b[0x20] & 1:                      # spells
                    k = 0
                    while n > 0:
                        sp = m.get(0x4a0 + 2 * k, 'i16')
                        mg = mgc(bt, sp)
                        if sp < 1 or (not a.b[0xc3] >> 6 & 1
                                      and not _member_can_cast(bt, m.get(0x30, 'i8'), sp)):
                            break
                        if _sealed(a, mg):
                            break
                        cost = get_magic_use_lost_value(bt, a, mg)
                        if (mg.b[0x18] - 1) & 0xff < 2:
                            if a.i32(0x38) < cost:
                                break
                        elif mg.b[0x18] != 0:
                            break
                        k += 1
                        if n <= k:
                            break
                    restore = n if k == n else None
                else:                                        # items
                    k = 0
                    while n > 0:
                        iid = m.get(0x4a0 + 2 * k, 'i16')
                        it = bt.item(iid)
                        if it is not None and not is_item_select_for_command(c, it, False):
                            break
                        if m.b[0x4a8 + k] == 0:
                            if not 0 <= iid < 0x280:
                                raise NotImplementedError(f'SetAutoModeCommand: bag index {iid}')
                            if bt.bag.get(iid, 0) < 1:
                                break
                        elif m.get(0x4e, 'i16') != iid and m.get(0x50, 'i16') != iid:
                            break
                        k += 1
                        if n <= k:
                            break
                    restore = n if k == n else None
            break
    if restore is not None:
        for i in range(max(0, restore)):
            a.set32(0x47c + 4 * i, m.get(0x4a0 + 2 * i, 'i16'))
            a.b[0x48c + i] = m.b[0x4a8 + i]
            mode = m.get(0x4ac + 2 * i, 'i16')
            a.set32(0x490 + 4 * i, mode)
            a.set32(0x4c0 + 4 * i, m.get(0x4bc + 2 * i, 'i16'))
            ids = call(bt, 'CreateTargetIDList', create_target_id_list, bt, mode, 5, a) or []
            slot = m.get(0x4b4 + 2 * i, 'u16')
            if slot < 13 and slot in ids:
                a.set_ptr(0x4a0 + 8 * i, bt.actors[slot])
            else:                                     # quirk: pass 0's target; an empty list
                a.set_slot_ptr(bt, 0x4a0, ids[0] if ids else -1)   # leaves −1 ("slot −1")
        a.set32(0x478, n)
        a.set32(0x4d0, m.i32(0x498))
        cmd_out = cmd
    else:
        cmd_out = 3
        j = 0
        while True:
            if j >= 64:                                   # the list ends with −1 (64 entries)
                raise NotImplementedError('SetAutoModeCommand: command list without end marker')
            v = a.i32(0x2b4 + 4 * j)
            if v < 0:
                break
            c = bt.command(v)
            if c.b[0x26] == 1:
                allm = bool(c.b[0x1c] & 8)
                mode = 5 if allm else 4
                ids = call(bt, 'CreateTargetIDList', create_target_id_list, bt, mode, 8 if allm else 4, None) or []
                a.set32(0x490, mode)
                a.set32(0x4d0, 0)
                a.set32(0x478, 1)
                if ids:
                    a.set_slot_ptr(bt, 0x4a0, ids[0])          # may be −4: "all monsters"
                else:
                    a.set_ptr(0x4a0, a)
                cmd_out = 1
                break
            j += 1
        if cmd_out == 3:
            a.set_ptr(0x4a0, a)
            a.set32(0x4d0, 0)
            a.set32(0x490, 9)
            a.set32(0x478, 1)
    call(bt, 'SetCommand', set_command, bt, a, cmd_out)


def _member_can_cast(bt: Battle, chara: int, sp: int) -> bool:
    """GameClass::IsUseMagic(chara, id): MEMBER_STATUS[chara] castable bitmap +0x2b4."""
    from .action import _is_use_magic
    return _is_use_magic(bt.member_record(chara), sp)


def record_last_command(a: Btlact, cmd: int) -> None:
    """What EndBattleMenu stores for Auto-battle when the "remember" setting GameClass+0x1a158
    == 1 and a command is confirmed (ARM since 0.22.0: ``ffd.battle.menu.end_battle_menu`` is the
    byte-exact model, ``docs/formats/battle_menu.md`` §5): member +0x494 = −1, +0x498 / +0x49c =
    0, +0x4a0 / +0x4ac / +0x4b4 = −1 first, then — unless act bit30 (Memorandom pick: the record
    stays cleared, +0x494 = −1) — +0x49c = passes (+0x478), +0x494 = command, +0x498 = +0x4d0 and
    per pass +0x4a0 spell / item (+0x47c), +0x4a8 hand byte (+0x48c), +0x4ac mode (+0x490),
    +0x4b4 target slot (+0x4a0 → +4), +0x4bc (+0x4c0).  (The original loops over every pass; this
    helper stops at the four the record has room for.)"""
    m = a.member
    if m is None:
        return
    m.put(0x494, -1, 'i16')
    m.set32(0x498, 0)
    m.set32(0x49c, 0)
    m.b[0x4a0:0x4a8] = b'\xff' * 8
    m.b[0x4ac:0x4bc] = b'\xff' * 16
    if a.b[0xc3] >> 6 & 1:
        return
    n = a.i32(0x478)
    m.set32(0x49c, n)
    m.put(0x494, cmd, 'i16')
    m.set32(0x498, a.i32(0x4d0))
    for i in range(max(0, min(n, 4))):
        m.put(0x4a0 + 2 * i, a.i32(0x47c + 4 * i), 'i16')
        m.b[0x4a8 + i] = a.b[0x48c + i]
        m.put(0x4ac + 2 * i, a.i32(0x490 + 4 * i), 'i16')
        v = int.from_bytes(a.b[0x4a0 + 8 * i:0x4a8 + 8 * i], 'little')
        if v:
            m.put(0x4b4 + 2 * i, (v - 1) & 0xffff if 0 < v <= 13 else 0xffff, 'u16')
        m.put(0x4bc + 2 * i, a.i32(0x4c0 + 4 * i), 'i16')
