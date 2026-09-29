"""KO, death scripts, revival and the battle-end decision.

Reference models of the machine code (``libjniproxy.so``), ARM-verified with
``tools/battle_oracle.py`` (cases ``guard``, ``clrcmd``, ``resetact``, ``dropitem``,
``dropdata``, ``dead``, ``revive``, ``btlend``, ``endtype``, ``deadscript``,
``reflect``, ``dmgexec``, ``endaction``; chained inside ``scadule`` / ``schedauto``).
Spec: ``docs/formats/battle_resolution.md`` §8.6.  Calls into other modelled routines
go through ``ffd.battle.actor.call`` (model when the vector runs it natively, hook
otherwise).

The lifecycle::

    damage / tick / status  ──►  pending deltas (+0xc8 …)
      DamageActionExec       commit (bit10), counter-eligible (bit23)
      ReflectionDamage ─► ReflectionDamageOne per actor with bit10:
          HP ≤ 0 → DeadBtlCharacter(a, check_hook=True)
          a KO'd actor with HP > 0 → ReturnBtlCharacter (revival)
      DeadBtlCharacter(a, True):  no-death byte → nothing
          monster with a death script (bank-0 hook 3) and not already in it
              → result bit28 only (the actor stays alive with HP ≤ 0)
          else → death: drops (enemies), animation or disappearance,
                 living-enemy count −1, HP 0, ClsDeadChrStatus, KO bit,
                 ClearCommand (drops it from both queues), InitATBWait
      next scheduler pass: bit28 → hook 3 runs (act bit9 set); its END_ACTION (FF)
          → DeadBtlCharacter(a, False) (no hook test) and act bit9 cleared;
          a death script that ends with END (00) instead leaves the actor alive
      CheckBattleEnd (every pass, and after scripts that set BC+0x7df0 bit17):
          no living party → defeat (phase 4); else no living enemy → victory (3)

"Living" everywhere = present byte set and status & (Stone | KO) == 0.
"""

from __future__ import annotations

from .actor import Battle, Btlact, call
from .cint import cdiv, s32
from . import status as ST
from . import scheduler as SC


def cls_chr_guard(bt: Battle, a: Btlact) -> None:
    """BattleClass::ClsChrGuard — end guard-type stances: state bits 18/20/24/25
    (with their partner fields), 19 (charge, +0x1fc), 21 (song, +0x638/+0x500),
    23, 28; act bits 8 (parry) and 20 (Runic)."""
    st = a.state
    if st & 0x3140000:
        if st >> 25 & 1:
            a.set32(0x638, 0)
        if st >> 18 & 1:
            a.b[0x4d8:0x4e0] = bytes(8)
        st &= 0xfcebffff
    st1 = st & 0xfff7ffff
    a.set32(0x1fc, 0)
    a.set32(0xb8, st1)
    if st >> 21 & 1:
        a.set32(0x638, 0)
        a.set32(0x500, 0)
        a.set32(0xb8, st & 0xffd7ffff)
        bt.hook('ClsWaitEffect')
        st1 = a.state
        st = st1
    if st >> 23 & 1:
        st1 &= 0xff7fffff
        a.set32(0xb8, st1)
    act = a.act
    if act >> 8 & 1:
        act &= 0xfffffeff
        a.set32(0xc0, act)
    if st1 >> 28 & 1:
        a.set32(0xb8, st1 & 0xefffffff)
    if act >> 20 & 1:
        a.set32(0xc0, act & 0xffefffff)


def clear_command(bt: Battle, a: Btlact) -> None:
    """BattleClass::ClearCommand — forget the actor's current and queued action and
    take it out of both queues (the other queued actors are re-queued in order).

    Clears: overrides/dmg_rate, +0x638, +0x420, the action record +0x418..+0x467
    (magic id −1, item id −1), state bits 10 (off-field: a Jump in the air ends)
    and 12–15, 30, 31; result bits 19–21 (ATB states); act bits 5–7, 11–18, 25–30."""
    a.set32(0xb0, 0)
    a.set32(0x638, 0)
    a.set32(0x420, 0)
    a.set32(0xa8, 100)
    a.set32(0xac, 0)
    a.set32(0xb8, a.state & 0x3fff0bff)
    a.set32(0xbc, a.result & 0xffc7ffff)
    a.set32(0xc0, a.act & 0x81f8071f)
    a.set32(0x470, 0xffffffff)
    a.set32(0x418, 0)
    a.set32(0x41c, 0)
    a.set32(0x468, 0)
    a.set32(0x46c, 0xffffffff)
    a.b[0x448:0x468] = bytes(0x20)
    a.b[0x424:0x444] = bytes(0x20)
    slot = a.party_slot
    keep = []
    for _ in range(13):
        if bt.menu_head == bt.menu_tail:
            break
        x = bt.menu_queue[bt.menu_head]
        bt.menu_queue[bt.menu_head] = None
        bt.menu_head = (bt.menu_head + 1) % 13
        if x is None:
            break
        if x.party_slot != slot:
            keep.append(x)
    for x in keep:
        call(bt, 'AddMenuQueue', SC.add_menu_queue, bt, x)
    keep = []
    for _ in range(13):
        if bt.cmd_head == bt.cmd_tail:
            break
        x = bt.cmd_queue[bt.cmd_head]
        bt.cmd_queue[bt.cmd_head] = None
        bt.cmd_head = (bt.cmd_head + 1) % 13
        if x is None:
            break
        if x.party_slot != slot:
            keep.append(x)
    for x in keep:
        call(bt, 'AddCommandQueue', SC.add_command_queue, bt, x)


def reset_action(bt: Battle, a: Btlact) -> None:
    """BattleClass::ResetAction — drop the actor's in-flight action: its entry in the
    pending table BC+0x8138[13] (count +0x8134), the top of its action stack
    (+0x608 depth, 32-byte records at +0x508); the acting flag +0x504 when the stack
    empties (and the wait counter BC+0x6ce8 when +0x506 was set).  Clears the
    break-limit flag BC+0x7df0 bit16."""
    slot = a.party_slot
    if slot not in bt.pending:
        return
    idx = bt.pending.index(slot)
    d = a.i32(0x608)
    o = 0x508 + 0x20 * d
    a.b[o:o + 0x20] = bytes(0x20)
    if o <= 0x4f0 < o + 0x20:                  # depth -1 wipes +0x4e8..+0x507 (last-attacker record too)
        object.__setattr__(a, 'hit_by', None)
    a.set32(0x608, s32(d - 1))
    if d < 1:
        a.b[0x504] = 0
        if a.b[0x506]:
            a.b[0x506] = 0
            bt.wait_count = s32(bt.wait_count - 1)
    elif a.b[0x504]:
        return
    bt.pending[idx] = -1
    bt.pending_count = s32(bt.pending_count - 1)
    bt.flags_7df0 &= 0xfffeffff


def add_drop_item(bt: Battle, item: int) -> None:
    """BattleClass::AddDropItem — the battle's drop list (10 entries: id, count)."""
    if item < 1:
        return
    n = bt.drop_count
    for i in range(10):
        if n == i:
            bt.drop_items[i] = item
            bt.drop_nums[i] = s32(bt.drop_nums[i] + 1)
            bt.drop_count = n + 1
            return
        if bt.drop_items[i] == item:
            bt.drop_nums[i] = s32(bt.drop_nums[i] + 1)
            return


def _neg_div100(x: int) -> int:
    """The compiler's ``-(x / 100)`` (C truncation) used by AddEnemyDropData."""
    iv = s32((s32(x) * -0x51eb851f) >> 32)
    return (iv >> 5) - (iv >> 31)


def add_enemy_drop_data(bt: Battle, a: Btlact) -> None:
    """BattleClass::AddEnemyDropData — on a monster's death: EXP / gil / AP to the
    battle totals (× GameClass rate %, capped 9 999 999 / 9 999 999 / 999), the party
    bonus sums (living party members' MEMBER_STATUS +0x164/+0x160/+0x168/+0x16c/+0x170)
    and the item-drop roll (``battles.md`` "Rewards")."""
    if a.side != 1:
        return
    mon = bt.monsters.get(a.i32(0x10))
    mget = (lambda off, k='i32': mon.get(off, k)) if mon is not None else (lambda off, k='i32': 0)
    bt.party_bonus = [0] * 5
    for slot in range(max(0, bt.party_count)):
        x = bt.actors.get(slot)
        if x is not None and x.present and x.side == 0 and not x.status & 0xc0:
            m = x.member
            for k, off in enumerate((0x164, 0x160, 0x168, 0x16c, 0x170)):
                bt.party_bonus[k] = s32(bt.party_bonus[k] + m.i32(off))
    exp = s32(cdiv(s32(bt.exp_rate * mget(0x10)), 100) + bt.exp_total)
    gil = s32(cdiv(s32(bt.gil_rate * mget(0x14)), 100) + bt.gil_total)
    if exp > 9999998:
        exp = 9999999
    ap = s32(cdiv(s32(bt.ap_rate * mget(0x18, 'u8')), 100) + bt.ap_total)
    if gil > 9999998:
        gil = 9999999
    if ap > 998:
        ap = 999
    bt.exp_total, bt.gil_total, bt.ap_total = exp, gil, ap
    rate = mget(0x3c, 'u8')
    if rate == 0:
        return
    base = rate * 0x100
    if bt.rand(0xff00) > cdiv(s32(bt.party_bonus[3] * base), 100) + base:
        return
    common, rare = mget(0x3d, 'u8'), mget(0x3e, 'u8')
    w = common + rare
    if bt.party_bonus[4] > 0:
        w = s32(cdiv(s32(bt.party_bonus[4] * rare), 100) + w)
    r = s32(bt.rand(w + 1) - common)
    if r < 1:
        item = mget(0x40, 'i16')
    else:
        r = s32(r - rare)
        if bt.party_bonus[4] > 0:
            r = s32(_neg_div100(bt.party_bonus[4] * rare) + r)
        if r > 0:
            return
        item = mget(0x42, 'i16')
    call(bt, 'AddDropItem', add_drop_item, bt, item)


def has_death_script(bt: Battle, a: Btlact) -> bool:
    """Bank-0 record of the actor's script id (+0x18) has hook 3 (``bsc.dat``)."""
    h = bt.bsc_hooks.get(a.i32(0x18))
    return h is not None and h[3] >= 0


def dead_btl_character(bt: Battle, a: Btlact, check_hook: bool) -> None:
    """BattleClass::DeadBtlCharacter fx:66703 — the death of one actor (see module doc).

    Enemy part: drops (unless already KO, result bit18 or act bit19), then — when
    its model is not drawn (obj+0x8e == 0) — ResetAction, KO bit and hide/anim 9;
    otherwise the death animation SetStartAction(0x1b if result bit16, 0x17 if bit17
    (Sap), 0x19 boss death (+0xa4 bit2) unless fled (bit18), else 0x18; 0x18 for
    actors with +0x628); living-enemy count −1 and BC+0x7dec bit14 (roster changed)."""
    if a.b[0x62f]:
        return
    if check_hook and a.i32(0x18) != -1:
        bt.hook('BufferControl::Get')                         # the bsc.dat image
        if has_death_script(bt, a) and not a.b[0xc1] >> 1 & 1:
            a.or32(0xbc, 0x10000000)
            return
    if a.side == 1:
        if not a.b[0xbe] >> 2 & 1 and not a.act >> 19 & 1:
            if not a.b[0xb4] & 0x80:
                call(bt, 'AddEnemyDropData', add_enemy_drop_data, bt, a)
            a.set32(0xc0, a.act & 0xfff7ffff)
        if a.obj_visible == 0:
            call(bt, 'ResetAction', reset_action, bt, a)
            if a.side == 1:
                a.or32(0xb4, 0x80)
                if a.b[0x628] == 0:
                    a.obj_visible = 0
                else:
                    bt.hook('MtxAnmCtrl::SetAnimeID')
        else:
            call(bt, 'SetStartAction', SC.set_start_action, bt, a, death_animation(a))   # death action
        bt.enemy_count = s32(bt.enemy_count - 1)
        bt.control_flags |= 0x4000
    a.hp = 0
    call(bt, 'ClsDeadChrStatus', ST.cls_dead_chr_status, bt, a)
    a.or32(0xb4, 0x80)
    if a.side == 0:
        bt.hook('SetBtlPlayerModel')
    call(bt, 'ClearCommand', clear_command, bt, a)
    call(bt, 'InitATBWait', ST.init_atb_wait, bt, a)


def death_animation(a: Btlact) -> int:
    """The SetStartAction id DeadBtlCharacter would use for a drawn enemy."""
    if a.b[0x628]:
        return 0x18
    r = a.result
    if r >> 16 & 1:
        return 0x1b
    if r >> 17 & 1:
        return 0x17
    if a.b[0xa4] >> 2 & 1 and not r >> 18 & 1:
        return 0x19
    return 0x18


def return_btl_character(bt: Battle, a: Btlact) -> None:
    """BattleClass::ReturnBtlCharacter — revival: KO bit off; enemies: living count +1,
    roster flag, SetStartAction(0x16); players: +0x638 = 0, SetStartAction(0x10);
    then ClsDeadChrStatus (auto statuses back), the HP ≤ max/8 flag, the player model,
    ClearCommand and InitATBWait (the ATB restarts from 0)."""
    a.set32(0xb4, a.status & 0xffffff7f)
    if a.side == 1:
        bt.enemy_count = s32(bt.enemy_count + 1)
        bt.control_flags |= 0x4000
    else:
        a.set32(0x638, 0)
    call(bt, 'SetStartAction', SC.set_start_action, bt, a, 0x16 if a.side == 1 else 0x10)
    call(bt, 'ClsDeadChrStatus', ST.cls_dead_chr_status, bt, a)
    ST._set_hp_critical_quiet(a)
    if a.side == 0:
        bt.hook('SetBtlPlayerModel')
    call(bt, 'ClearCommand', clear_command, bt, a)
    call(bt, 'InitATBWait', ST.init_atb_wait, bt, a)


def living(a) -> bool:
    return a is not None and a.present and not a.b[0xb4] & 0xc0


def check_battle_end(bt: Battle) -> int:
    """BattleClass::CheckBattleEnd fx:66115 — 1 when the battle is decided.

    No living party member → defeat first (BC+0x7dec bit9, phase 4), else no living
    enemy → victory (bit8, phase 3).  Only the present byte and Stone/KO count:
    asleep, paralysed, stopped, confused and off-field (Jump) actors keep a side
    alive; a monster waiting for its death script (HP ≤ 0, bit28) is still alive."""
    ac = bt.actors
    party = sum(1 for s in range(13) if living(ac.get(s)) and ac[s].side == 0)
    enemy = sum(1 for s in range(13) if living(ac.get(s)) and ac[s].side != 0)
    if party < 1 or enemy < 1:
        bt.menu_busy = 0
        bt.hook('EndBattleMenu')
        bt.battle_menu_on = 0
        bt.phase_timer = bt.phase_timer2 = 0
        if party < 1:
            bt.control_flags |= 0x200
            bt.phase, bt.phase_step = 4, 0
        else:
            bt.control_flags |= 0x100
            bt.phase, bt.phase_step = 3, 0
            for _ in range(max(0, bt.party_count)):
                bt.hook('SetChrStatusNoDisp')
        return 1
    return 0


def get_btl_end_type(bt: Battle) -> int:
    """BattleClass::GetBtlEndType — 0x200 no living party, 0x100 no living enemy,
    else the escaped bit (BC+0x7dec & 0x400)."""
    ac = bt.actors
    party = sum(1 for s in range(13) if living(ac.get(s)) and ac[s].side == 0)
    enemy = sum(1 for s in range(13) if living(ac.get(s)) and ac[s].side != 0)
    if party > 0:
        if enemy > 0:
            return bt.control_flags & 0x400
        return 0x100
    return 0x200


def check_dead_script(bt: Battle) -> int:
    """BattleClass::CheckDeadScript — for every present actor with result bit28:
    clear it and start its death script (StartBattleScript(0, a, 3, +0x18)); when a
    script starts, act bit9 is set and BattleScriptExec runs it (not modelled here:
    StartBattleScript is taken to return 0).  Returns 0 after a full sweep."""
    for slot in range(13):
        x = bt.actors.get(slot)
        if x is not None and x.present and x.result >> 28 & 1:
            x.set32(0xbc, x.result & 0xefffffff)
            bt.hook('StartBattleScript')
    return 0


def damage_action_exec(bt: Battle) -> int:
    """BattleClass::DamageActionExec fx:70736 — the *commit* step of a damage phase
    (BC+0x7db0 set by an action, a status tick, BSC ATTACK …); runs first in every
    BattleScadule frame.  Returns 1 while the numbers are on screen.

    Display (UI; the effect players are hooks returning no effect object):
    per present actor without result bit11 — result bit3 with a negative pending
    HP/MP delta and not Stopped → SetChrStatusNoDisp, hurt byte +0x629 = 1, hit
    effect (BC+0x7db6 = 1); then, with result bit0|bit1 and neither KO/Stone nor
    a pending KO (add bytes +0xe0/+0xe4 bit7): the HP number (bit4) or the miss
    text (bit1, or no bit4..9), the MP number (bit5), the "stun" text (result
    bits 30..29 = 10); an actor whose action is still running (+0x504) makes the
    step report 1 when BC+0x7db1 asked to wait for numbers.

    Commit, for every present actor with result bit0 (hit) or bit1 (miss):
    pending HP/MP deltas are *added* to the committed ones (+0xcc/+0xd4), status
    remove/add masks OR-ed in (+0xdc/+0xe4), the pending words zeroed; result
    bits 0..11 and 29..30 cleared, bit10 (apply) set, and bit23 (counter-eligible)
    unless BC+0x7df0 & 3.  Every present actor: act bit31 (a charged attack was
    used) clears the charge (+0x1fc, state bit19); act bit20 clears itself and
    state bit28.  Then BC+0x7df0 bit1 off, BC+0x7df4 bit3 if anything is waiting,
    BC+0x7db0 and the u16 at BC+0x7db2 zeroed."""
    if not bt.dmg_phase:
        return 0
    ac = bt.actors
    wait_numbers = 0
    if bt.dmg_phase_hold:
        for s in range(5):
            x = ac.get(s)
            if x is not None and x.present and not x.result >> 11 & 1 and (x.hp_delta or x.mp_delta):
                wait_numbers = 1
                break
    if bt.dmg_wait_force:
        bt.dmg_wait_force = 0
        wait_numbers = 1
    busy = wait_numbers
    for s in range(13):
        x = ac.get(s)
        if x is None or not x.present or x.result >> 11 & 1:
            continue
        r = x.result
        shown = False
        if r >> 3 & 1 and (x.hp_delta < 0 or x.mp_delta < 0) and not x.state >> 1 & 1:
            bt.hook('SetChrStatusNoDisp')
            x.b[0x629] = 1
            bt.hook('EffectPlay')
            shown = True
            bt.hit_effect = 1
            r = x.result
        if not r >> 29 & 1 and r & 3:
            if not x.status & 0xc0 and not x.b[0xe0] & 0x80 and not x.b[0xe4] & 0x80:
                if r >> 4 & 1:
                    shown = True
                    bt.hook('PlayDamageEfc')
                elif r >> 1 & 1 or not r & 0x3f0:
                    bt.hook('PlayMissEfc')
                    shown = True
                if r >> 5 & 1:
                    bt.hook('PlayDamageEfc')
                    shown = True
        if (x.result & 0x60000000) == 0x40000000:
            bt.hook('PlayStanEfc')
        if shown and x.b[0x504]:
            busy = 1
    f = bt.flags_7df0
    for s in range(13):
        x = ac.get(s)
        if x is None or not x.present:
            continue
        if x.result & 3:
            x.hp_delta_commit = s32(x.hp_delta_commit + x.hp_delta)
            x.mp_delta_commit = s32(x.mp_delta_commit + x.mp_delta)
            x.hp_delta = x.mp_delta = 0
            x.status_remove_commit |= x.status_remove
            x.status_add_commit |= x.status_add
            x.status_remove = x.status_add = 0
            r = (x.result & 0x9ffff000) | 0x400
            if not f & 3:
                r |= 0x800000
            x.set32(0xbc, r)
        act = x.act
        if act >> 31 & 1:
            act &= 0x7fffffff
            x.set32(0x1fc, 0)
            x.set32(0xc0, act)
            x.set32(0xb8, x.state & 0xfff7ffff)
        if act >> 20 & 1:
            if x.state >> 28 & 1:
                x.set32(0xb8, x.state & 0xefffffff)
            x.set32(0xc0, act & 0xffefffff)
    bt.flags_7df0 = f & 0xfffffffd
    if busy:
        bt.wait_flags |= 8
    bt.dmg_phase = 0
    ret = int(bool(bt.dmg_phase_hold) and bool(busy))
    bt.script_display = bt.regen_display = 0
    return ret


def reflection_damage(bt: Battle) -> int:
    """BattleClass::ReflectionDamage fx:70967 — the apply step of a damage phase:
    ReflectionDamageOne for every present actor with result bit10 (committed by
    DamageActionExec), then for **every** slot: pending/committed HP, MP, status
    add/remove words (+0xc4..+0xeb) cleared, barrier id +0x134 = 0, result
    &= 0x5ffcf000 and — a compiler-index quirk — the queued time of timed status
    ``slot`` (+0xec + 4·slot) of actor ``slot`` zeroed.  Then CalcBattleFieldParam /
    CalcActivateParam, BC+0x7df4 bit3 when someone died or revived and BC+0x7db5,
    and the apply request BC+0x7db4 is cleared.  Returns 1 if any ReflectionDamageOne did.

    Quirk: the sequence counter BC+0x8130 is saved before and restored after, so
    the death / revival actions started here keep numbers above it and the next
    action started anywhere gets the same number again."""
    ret = 0
    seq = bt.seq                              # saved and restored around the apply step
    for slot in range(13):
        a = bt.actors.get(slot)
        if a is not None and a.present and a.result >> 10 & 1:
            a.b[0x629] = 0
            bt.hook('SetChrWaitAnim')
            ret |= call(bt, 'ReflectionDamageOne', ST.reflection_damage_one, bt, a)
        if a is not None:
            a.b[0xc4:0xec] = bytes(0x28)
            a.set32(0xec + 4 * slot, 0)
            a.set32(0x134, 0)
            a.set32(0xbc, a.result & 0x5ffcf000)
    call(bt, 'CalcBattleFieldParam', ST.calc_battle_field_param, bt)
    from . import action as AC
    call(bt, 'CalcActivateParam', AC.calc_activate_param, bt, True)
    bt.seq = seq
    if ret & 1 and bt.apply_flag:
        bt.wait_flags |= 8
    bt.apply_pending = 0
    return ret & 1


def end_action(bt: Battle, bank: int, mode: int, owner: Btlact, clear_turns: bool = False) -> int:
    """BSC ``END_ACTION`` (0xFF; 0xFE also zeroes the owner's turn counter +0x19c):
    unless the frame is the formation monitor (mode 100): a bank-0 frame of mode
    ≥ 2 (confused turn, death script, turn) restarts the owner's ATB (InitATBWait) —
    not while the owner is off-field (state bit10) or BC+0x7df0 bit9 — and a death
    script (mode 3) ends in DeadBtlCharacter(owner, check_hook=False) and act bit9 off.
    The frame is then popped."""
    if clear_turns:
        owner.set32(0x19c, 0)
    if mode == 100:
        return pop_frame(bt)
    if bank == 0 and mode > 1 and not owner.state >> 10 & 1 and not bt.flags_7df0 >> 9 & 1:
        call(bt, 'InitATBWait', ST.init_atb_wait, bt, owner)
    if mode == 3:
        call(bt, 'DeadBtlCharacter', dead_btl_character, bt, owner, False)
        owner.set32(0xc0, owner.act & 0xfffffdff)
    return pop_frame(bt)


def pop_frame(bt: Battle) -> int:
    """END / END_ACTION / END_TURN: the frame is popped (BC+0x81c0 − 1) and
    BattleScriptExec continues with the frame below, if any."""
    if bt.script_top >= 0:
        bt.script_top = s32(bt.script_top - 1)
    return bt.script_top
