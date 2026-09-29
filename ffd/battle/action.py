"""The action layer: ``ChrActionExec`` and the per-action step machines.

Reference model of the original Android routines that sit between "an action was
started" (``SetStartAction`` / ``SetPlayAction``) and the already-specified
resolution primitives (targeting, hit, damage, status, commit/apply, death).
Spec: ``docs/formats/battle_resolution.md`` §8.9.  Every routine is ported from
the decompile (``fx:N`` = line in ``Decomp/Functions/libjniproxy_c.c``) and run
against the original machine code by ``tools/battle_oracle.py`` (the whole-action
cases execute ``BattleScadule`` frame after frame with every gameplay routine
native and only presentation stubbed).

Structure of an action
----------------------
An actor's in-flight actions form a stack (BTLACT ``+0x508 + 0x20·depth``, depth
``+0x608``).  A record is ``{+0 action id, +4 sequence number, +8 step, +0xc..+0x1c
scratch}``; ``ChrActionExec`` runs, once per frame, the *top* record of every actor
in the pending table whose sequence number is ≥ BC+0x8130 (the newest), by action
id (table in :func:`chr_action_exec`).  ``SetPlayAction`` pushes a nested record
when the actor already has an action in flight (the nested one then runs first
and ``ResetAction`` pops it), otherwise it starts a fresh stack.

Presentation vs gameplay
------------------------
Calls into animation / effect / palette / sound / message routines are
*presentation*: the model records them as hooks (the oracle stubs them and
compares the call sequence).  ``MovePos`` returns "a movement was started"; the
step machines branch on it only to wait for the movement, so its return value is
an input of the model (``bt.move_results``, consumed in call order, default 0).
Everything else (steps, target lists, flags, HP/MP/status via the resolution
routines, RNG draws, sequence numbers, the pending table) is gameplay state and
is compared byte for byte.
"""

from __future__ import annotations

from .actor import Battle, Btlact, Magic, call, deref
from .cint import cdiv, s32
from . import physical as P
from . import magic as MG
from . import status as ST
from . import death as DE
from . import scheduler as SC
from . import auto as AU

_f32 = AU._f32
_i = AU._i


# ------------------------------------------------------------------ helpers ---

def _rec(a: Btlact) -> int:
    """Offset of the actor's top action record (+0x508 + 0x20·depth)."""
    return 0x508 + 0x20 * a.i32(0x608)


def _step(a: Btlact) -> int:
    return a.i32(_rec(a) + 8)


def _set_step(a: Btlact, v: int) -> None:
    a.set32(_rec(a) + 8, v)


def mgc(bt: Battle, mid: int) -> Magic:
    """GameClass::GetMgcData(id) (a zero record for ids the case does not define)."""
    return bt.magic.get(mid) or Magic()


def _alt(bt: Battle, i: int):
    return bt.alt_targets[i] if i < len(bt.alt_targets) else None


def _set_alt(bt: Battle, i: int, x) -> None:
    while len(bt.alt_targets) <= i:
        bt.alt_targets.append(None)
    bt.alt_targets[i] = x


def _copy_targets(bt: Battle) -> None:
    """``memmove(BC+0x7ea0, BC+0x7f10, n·8)``: the resolved list = the target list
    (no alternates); the libc call only happens for a non-empty list."""
    if bt.targets:
        bt.hook('memmove')
    bt.cur_targets = list(bt.targets)


def resolve_targets(bt: Battle) -> None:
    """The inlined "SetTargetBuf" idiom: the resolved list BC+0x7e9c/+0x7ea0 becomes
    the target list BC+0x7f08/+0x7f10 with every target whose result bit2
    (reflected) is set replaced by its alternate BC+0x7f80[i]."""
    out = []
    for i, x in enumerate(bt.targets):
        out.append(_alt(bt, i) if deref(x, 'SetTargetBuf: NULL target').result >> 2 & 1 else x)
    bt.cur_targets = out


def stamp_hit_by(bt: Battle, a: Btlact) -> None:
    """Every resolved target records the attacker (+0x4f0), its command (+0x4f8)
    and effect id (+0x4fc) — read by BSC IF_HIT_BY and the counters — unless
    BC+0x7df0 bit9 (set while a counterattack runs)."""
    for x in bt.cur_targets:
        if bt.flags_7df0 >> 9 & 1:
            continue
        x = deref(x, 'stamp_hit_by: resolved target is NULL (result bit2 with no alternate)')
        object.__setattr__(x, 'hit_by', a)
        x.set32(0x4f8, a.i32(0x418))
        x.set32(0x4fc, a.i32(0x46c))


def _msg_timer(bt: Battle) -> None:
    """Top-message timer: 0x7d74 = −1, 0x7d70 = max(1, msg_unit·40/16), wait bit8."""
    bt.msg_icon = -1
    bt.msg_timer = max(1, cdiv(s32(bt.msg_unit * 40), 16))
    bt.wait_flags |= 0x100


def _message(bt: Battle, system_id=None) -> None:
    """A top message: GetSystemMessage (when a system text) + strcpy into BC+0x7c6d.

    The system-message id is recorded as a hook argument (the oracle compares it for
    whole-action vectors; the routine-level vectors compare hook names only)."""
    if system_id is not None:
        bt.hook('GameClass::GetSystemMessage', system_id)
    bt.msg_on = 1
    bt.hook('__strcpy_chk')


def _wait(bt: Battle, frames: int) -> None:
    bt.wait_time = max(bt.wait_time, frames)
    bt.wait_flags |= 2


def move_pos(bt: Battle, a: Btlact) -> int:
    """BattleClass::MovePos (presentation): starts a sprite movement; 1 if one was
    started.  The model takes the value from ``bt.move_results`` (call order)."""
    bt.hook('MovePos')
    q = bt.move_results
    v = q[bt.move_pos] if bt.move_pos < len(q) else 0
    bt.move_pos += 1
    return v


def _obj_pos(a: Btlact, x: float, y: float) -> None:
    if a.obj_pos is not None:
        a.obj_pos[0] = _f32(x)
        a.obj_pos[1] = _f32(y)


def base_x(a: Btlact) -> int:
    """Home x of an actor (party: slot·12 + 376, or +0x63c; monsters +0x63c).  A
    Confused party member stands at slot·12 + 376 facing the wrong way and gets
    result bit15; otherwise bit15 is cleared.  (MoveBasePos, ChrActionEnd …)"""
    if a.side == 0:
        if a.status >> 10 & 1:
            a.set32(0xbc, a.result | 0x8000)
            return a.party_slot * 0xc + 0x178
        a.set32(0xbc, a.result & 0xffff7fff)
    return a.i32(0x63c)


def _go_home(bt: Battle, a: Btlact) -> int:
    x = base_x(a)
    _obj_pos(a, float(x), float(a.i32(0x640)))
    return move_pos(bt, a)


def move_base_pos(bt: Battle, a: Btlact, speed: int, keep_facing: bool = False) -> int:
    """BattleClass::MoveBasePos fx:72607 — walk back to the home position."""
    return _go_home(bt, a) & 1


def set_play_action(bt: Battle, a: Btlact, action: int) -> None:
    """BattleClass::SetPlayAction fx:80193 — run ``action`` for ``a``: nested on top
    of its current action when the actor is in the pending table (depth + 1,
    record zeroed, id, next sequence number), else a fresh SetStartAction."""
    if a.party_slot not in bt.pending:
        call(bt, 'SetStartAction', SC.set_start_action, bt, a, action)
        return
    d = s32(a.i32(0x608) + 1)
    a.set32(0x608, d)
    o = 0x508 + 0x20 * d
    a.b[o:o + 0x20] = bytes(0x20)
    a.set32(o, action)
    bt.seq = s32(bt.seq + 1)
    a.set32(o + 4, bt.seq)


def _all_wait_anim(bt: Battle) -> None:
    for s in range(13):
        x = bt.actors.get(s)
        if x is not None and x.present and not x.b[0x504]:
            bt.hook('SetChrWaitAnim')


def end_command(bt: Battle, a: Btlact) -> None:
    """The command epilogue shared by ChrActionStart step 0xcb and ChrActionEnd
    step 3: transient state bits off (state &= 0x3fff0bff), +0x630 = 1, act &=
    0x81f8071f, damage rate 100 and overrides 0, the current action record
    (+0x418..+0x467) cleared (magic −1, item −1), the action popped (ResetAction),
    and the ATB restarted when +0x62e is set."""
    a.set32(0xb8, a.state & 0x3fff0bff)
    a.put(0x630, 1, 'u16')
    a.set32(0xc0, a.act & 0x81f8071f)
    a.set32(0xa8, 100)
    a.set32(0xac, 0)
    a.set32(0x470, -1)
    a.b[0x154] = 0
    a.set32(0x158, 0)
    a.set32(0xb0, 0)
    a.set32(0x418, 0)
    a.set32(0x41c, 0)
    a.set32(0x420, 0)
    a.set32(0x468, 0)
    a.set32(0x46c, -1)
    a.b[0x448:0x468] = bytes(0x20)
    a.b[0x424:0x444] = bytes(0x20)
    a.b[0x180:0x188] = bytes(8)
    call(bt, 'ResetAction', DE.reset_action, bt, a)
    if a.b[0x62e]:
        call(bt, 'InitATBWait', ST.init_atb_wait, bt, a)
    bt.hook('SetChrWaitAnim')


# --------------------------------------------------------------- dispatcher ---

def chr_action_exec(bt: Battle) -> int:
    """BattleClass::ChrActionExec fx:71071 — one frame of every action in flight.

    For each entry of the pending table (in table order) whose top record's
    sequence number is ≥ BC+0x8130: an absent actor is dropped (ResetAction); while
    the wait counter BC+0x6ce8 is ≥ 1 only actors with the wait byte +0x506 run; an
    actor waiting on another (+0x610) waits while that one acts.  Returns 1 when
    an action ran (BattleScadule then skips the script VM this frame).

    Action ids: 0 idle (ResetAction, InitATBWait, wait pose 0) · 1 attack
    (ChrActionAttack) · 2 magic / item (ChrActionMagic) · 3 defend (guard pose,
    state bit20) · 4 row change (Change: row ^= 1 unless Toad/Stone/KO-type status
    0x4c0 or off-field 0x20c00) · 10 command (ChrActionStart) · 0xb magic use ·
    0xc magic effect · 0xd cover (ChrActionProtection) · 0xe Libra · 0xf "No
    effect." message · 0x10 walk home · 0x11 end of a monster action · 0x12
    monster action (EneActionStart) · 0x15 transform · 0x16 monster revival ·
    0x17 drained (message, then death 0x18/0x19) · 0x18 death · 0x19 boss death ·
    0x1a rewards + hide · 0x1b Zantetsuken death · 0x1d swap · 0x20 self-destruct
    · 0x21 chain explosion.  Any other id does nothing but still counts as
    "running" — the actor stays in flight for ever (no retail path creates one)."""
    ret = 0
    if bt.pending_count < 1:
        return 0
    for i in range(13):
        s = bt.pending[i]
        if s < 0:
            continue
        a = bt.actors[s]
        d = a.i32(0x608)
        if bt.seq > a.i32(0x50c + 0x20 * d):
            continue
        if not a.present:
            call(bt, 'ResetAction', DE.reset_action, bt, a)
            continue
        if bt.wait_count >= 1 and not a.b[0x506]:
            continue
        ret = 1
        act = a.i32(0x508 + 0x20 * d)
        fn = _ACTIONS.get(act)
        if fn is not None:
            fn(bt, a)
    return ret


def _act_idle(bt, a):
    call(bt, 'ResetAction', DE.reset_action, bt, a)
    call(bt, 'InitATBWait', ST.init_atb_wait, bt, a)
    a.set32(0x638, 0)
    bt.hook('SetChrWaitAnim')


def _act_defend(bt, a):
    bt.hook('MtxAnmCtrl::SetAnimeID')
    _wait(bt, 2)
    a.set32(0xb8, a.state | 0x100000)
    call(bt, 'ResetAction', DE.reset_action, bt, a)


def _act_row(bt, a):
    if not (a.u32(0xb4) & 0x4c0) and not (a.state & 0x20c00):
        a.set32(0xa0, (~a.u32(0xa0)) & 1)
        bt.hook('SetPlayerBasePos')
        call(bt, 'MoveBasePos', move_base_pos, bt, a, 3)
        bt.wait_flags |= 4
        call(bt, 'ResetAction', DE.reset_action, bt, a)


def _act_no_effect(bt, a):
    _message(bt, 0x10c)
    _msg_timer(bt)
    call(bt, 'ResetAction', DE.reset_action, bt, a)


def _act_drained(bt, a):
    _message(bt, 0x10e)
    _msg_timer(bt)
    call(bt, 'SetStartAction', SC.set_start_action, bt, a, 0x19 if a.b[0xa4] >> 2 & 1 else 0x18)


def _act_rewards(bt, a):
    call(bt, 'ResetAction', DE.reset_action, bt, a)
    call(bt, 'AddEnemyDropData', DE.add_enemy_drop_data, bt, a)
    if a.side == 1:
        a.set32(0xb4, a.status | 0x80)
        if not a.b[0x628]:
            object.__setattr__(a, 'obj_visible', 0)
        else:
            bt.hook('MtxAnmCtrl::SetAnimeID')


# ---------------------------------------------------------- ChrActionStart ---

def _is_use_magic(m, mid: int) -> bool:
    """GameClass::IsUseMagic(MEMBER_STATUS&, id): the member's castable-spell bitmap +0x2b4."""
    i = (mid + 7 if mid < 0 else mid) >> 3
    if not 0 <= 0x2b4 + i < len(m.b):
        raise NotImplementedError(f'IsUseMagic({mid}) outside MEMBER_STATUS')
    return bool(m.b[0x2b4 + i] >> (mid & 7) & 1)


def check_invoke_fusion(bt: Battle, a: Btlact, kind: int, ident: int) -> int:
    """BattleClass::CheckInvokeFusion fx:85515 — the **Fusion** roll (battle_resolution.md
    §8.12): the component ``(kind, ident)`` the actor is using (1 command +0x418, 2 spell
    +0x46c).  Nothing for a monster, a member without MEMBER_STATUS, member +0xbc bit1 or
    an empty table.  For every fusion record (magic, rate, a, b) in table order whose
    result spell the character (member +0x30) has **not learned yet** (IsMagicLearn):
    ``Rand(256) < rate``; then if either component equals (kind, ident), the *other* must be
    usable now — a spell in the member's castable bitmap (+0x2b4) that Silence / Toad do not
    seal, or a command the actor has (+0x3b4 + id) and IsAbilityUse allows — and the result
    spell must not be sealed either: return it.  −1 when nothing fuses."""
    if a.side == 1 or a.member is None or a.member.b[0xbc] >> 1 & 1 or bt.fusion_count <= 0:
        return -1
    from .commands import is_ability_use, is_magic_learn
    m = a.member
    chara = m.get(0x30, 'i8')
    for i in range(bt.fusion_count):
        if i >= len(bt.fusions):
            raise NotImplementedError('fusion table shorter than GameClass+0x4ddf0')
        fid, rate, ta, ia, tb, ib = bt.fusions[i]
        if is_magic_learn(bt, bt.member_record(chara), fid):
            continue
        if not bt.rand(0x100) < rate:
            continue
        for (t, c), (pt, pc) in (((ta, ia), (tb, ib)), ((tb, ib), (ta, ia))):
            if t != kind or c != ident:
                continue
            if pt == 2:
                ok = _is_use_magic(m, pc) and not magic_blocked(a, mgc(bt, pc))
            elif pt == 1:
                ok = bool(a.b[0x3b4 + pc]) and is_ability_use(bt, a, pc)
            else:
                ok = False
            if ok and not magic_blocked(a, mgc(bt, fid)):
                return fid
    return -1


def learn_magic(bt: Battle, chara: int, mid: int) -> None:
    """GameClass::LearnMagic(chara, id): member +0x5c bit ``id`` (ids < 0x100)."""
    if mid < 0x100:
        m = bt.member_record(chara)
        i = (mid + 7 if mid < 0 else mid) >> 3
        m.b[0x5c + i] |= 1 << (mid & 7)


def _fusion_mode(m) -> int:
    """The target mode a fused spell starts with (magic +0x44): bit6 → 8 (everyone),
    bit3 → 5 (all monsters), bit2 → 4 (one monster), bit1 → 1 (all party), bits 4 and
    not 0 → 11, else 0 (one party member)."""
    f = m.b[0x44]
    if f >> 6 & 1:
        return 8
    if f >> 3 & 1:
        return 5
    if f >> 2 & 1:
        return 4
    if f >> 1 & 1:
        return 1
    return 0xb if (f & 0x11) == 0x10 else 0


def _start_fusion(bt: Battle, a: Btlact, fid: int) -> None:
    """ChrActionStart step 0 when a Fusion fires: act bit27, the character learns the spell
    (GameClass::LearnMagic; SetMemberEquipStatus and SetBtlPlayerAbility rebuild its lists),
    the pass becomes command 5 casting it with its own target mode, message 0x153 → 500."""
    a.or32(0xc0, 0x8000000)
    m = mgc(bt, fid)
    call(bt, 'GameClass::LearnMagic', learn_magic, bt, a.member.get(0x30, 'i8'), fid)
    bt.hook('GameClass::SetMemberEquipStatus')
    bt.hook('SetBtlPlayerAbility')
    mode = _fusion_mode(m)
    p = a.i32(0x41c)
    a.set32(0x418, 5)
    a.set32(0x424 + 4 * p, fid)
    a.set32(0x490 + 4 * p, mode)
    a.set32(0x47c + 4 * p, fid)
    a.set32(0x434 + 4 * p, mode)
    _message(bt, 0x153)
    bt.msg_timer = -1
    bt.msg_icon = -1
    a.set32(_rec(a) + 8, 500)


def chr_action_start(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionStart fx:87744 — a party member's (or counter/backup
    attacker's) command, step by step (record +8):

    0     hands in use cleared; equipment flag 0x8000 → break-limit; CheckEnemyPosition
          (monster rows); then — only in battle phase 2 and not while BC+0x7dec
          bit10 — a status in the command's block mask (+0x18) ends here (wait
          pose 0) and a party member without status 0x1ef0 may trigger a Fusion.
    1     walk forward (commands with flags bit0, actors with +0x62c)
    2     the command's name as a top message (commands with flags bit1, unless
          flags bit2 and a spell id is set); a blocked command → 0xca
    3     act bits from the command flags (12→0x800, 13→0x1000, 14→0x8000,
          15→0x40000, 6→0x4000000); the command's bank-1 script
          (StartBattleScript(1, a, 4, script − 1)) or its default play action
          (SetPlayAction) runs; → 100 (blocked → 0xca)
    100   next pass: pass + 1 < passes → the queued command +0x474 becomes current
          (+0x468 = +0x4d0) → 300 (apply request) → 0x12d: the actor can still act
          and both sides have a living member → back to 0; else → 200
    200   Backup (see battle_resolution.md §8.9.3) → 0xc9 (apply request) → 0xca
    0xca  Focus charges reset unless flags bit7; backup allies walk home; a
          Confused actor with ≤ 1 turn left recovers; walk home → 0xcb
    0xcb  end_command (+ ATB restart when +0x62e) …
    500..502  the Fusion flash."""
    cmd = bt.command(a.i32(0x418))
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step < 300:
        if step == 0:
            a.set32(0x178, 0)
            a.set32(0x174, 0)
            if call(bt, 'CheckEquipFlag', P.check_equip_flag, bt, a, 0x8000) & 1:
                bt.flags_7df0 |= 0x10000
            call(bt, 'CheckEnemyPosition', check_enemy_position, bt)
            a.set32(rec + 8, 1)
            c2 = bt.command(a.i32(0x418))
            if bt.phase != 2 or bt.control_flags >> 10 & 1:
                return
            if a.status & s32(c2.get(0x18, 'i16')):
                a.set32(0x638, 0)
                return
            if a.side == 0 and not (a.status & 0x1ef0):
                if a.i32(0x420) > 0:
                    v = a.i32(0x424 + 4 * a.i32(0x41c))
                    a.set32(0x46c, v)
                    a.set32(0x470, v)
                fid = call(bt, 'CheckInvokeFusion', check_invoke_fusion, bt, a, 1, a.i32(0x418))
                if not s32(fid) > 0 and a.i32(0x46c) > 0 and not cmd.b[0x20] & 1:
                    fid = call(bt, 'CheckInvokeFusion', check_invoke_fusion, bt, a, 2, a.i32(0x46c))
                if s32(fid) > 0:
                    _start_fusion(bt, a, s32(fid))
                    return
            step = 1
        if step == 1:
            a.set32(rec + 8, a.i32(rec + 8) + 1)
            if a.b[0x62c] and cmd.get(0x24, 'u16') & 1:
                if a.side == 0:
                    x = a.party_slot * 0xc + (400 if a.result >> 15 & 1 else 0x178)
                else:
                    x = a.i32(0x63c)
                _obj_pos(a, float(x), float(a.i32(0x640)))
                move_pos(bt, a)
                bt.wait_flags |= 4
                return
            step = 2
        if step == 2:
            if a.side == 0 and a.i32(0x420) > 0:
                mid = a.i32(0x424 + 4 * a.i32(0x41c))
                a.set32(0x46c, mid)
                a.set32(0x470, mid)
            else:
                mid = a.i32(0x46c)
            fl = cmd.get(0x24, 'u16')
            if (mid > 0 and fl >> 2 & 1) or not fl >> 1 & 1:
                a.set32(rec + 8, a.i32(rec + 8) + 1)
                return
            _message(bt)
            bt.msg_timer = -1
            bt.msg_icon = -1
            c3 = bt.command(a.i32(0x418))
            if bt.phase == 2 and not bt.control_flags >> 10 & 1:
                if not (a.status & s32(c3.get(0x18, 'i16'))):
                    a.set32(rec + 8, a.i32(rec + 8) + 1)
                    return
                a.set32(0x638, 0)
            _wait(bt, 10)
            a.set32(rec + 8, 0xca)
            return
        if step == 3:
            fl = cmd.get(0x24, 'u16')
            for b, m in ((12, 0x800), (13, 0x1000), (14, 0x8000), (15, 0x40000), (6, 0x4000000)):
                if fl >> b & 1:
                    a.or32(0xc0, m)
            if cmd.get(0x28, 'i16') < 1:
                call(bt, 'SetPlayAction', set_play_action, bt, a, cmd.b[0x26])
            else:
                call(bt, 'StartBattleScript',
                     lambda: SC.start_battle_script(bt, 1, a, 4, cmd.get(0x28, 'u16') - 1)[0])
            c2 = bt.command(a.i32(0x418))
            if bt.phase == 2 and not bt.control_flags >> 10 & 1:
                if not (a.status & s32(c2.get(0x18, 'i16'))):
                    a.set32(rec + 8, 100)
                    return
                a.set32(0x638, 0)
            a.set32(rec + 8, 0xca)
            return
        nxt = 0xca
        if step == 0xca:
            a.set32(rec + 8, 0xcb)
            if not cmd.get(0x24, 'u16') >> 7 & 1:
                a.set32(0x1fc, 0)
                a.set32(0xb8, a.state & 0xfff7ffff)
            for k in range(13):
                x = bt.actors.get(k)
                if (k == a.party_slot or x is None or not x.present or x.side != a.side
                        or not x.result >> 27 & 1):
                    continue
                bt.hook('SetChrWaitAnim')
                px = base_x(x)
                _obj_pos(x, float(px), float(x.i32(0x640)))
                move_pos(bt, x)
                x.set32(0xa8, 100)
                x.set32(0xbc, x.result & 0xf7ffffff)
            if a.status >> 10 & 1 and a.i32(0x238) < 2:
                a.set32(0xb4, a.status & 0xfffffbff)
                a.set32(0x238, 0)
            if a.b[0x62c] and a.b[0x62d]:
                if _go_home(bt, a) & 1:
                    bt.wait_flags |= 4
                    return
            step = 0xcb
        if step == 0xcb:
            bt.msg_on = 0
            _all_wait_anim(bt)
            end_command(bt, a)
            if not a.result >> 24 & 1:
                a.set32(0x638, 0)
            bt.hook('SetChrWaitAnim')
            return
        if step == 100:
            p = s32(a.i32(0x41c) + 1)
            a.set32(0x41c, p)
            if p < a.i32(0x420):
                a.set32(0x418, a.i32(0x474))
                a.set32(0x468, a.i32(0x4d0))
                a.set32(rec + 8, 300)
                return
            step = 200
        if step == 200:
            a.set32(rec + 8, 0xc9)
            if (not a.result >> 24 & 1 and (a.act & 0x14000000) == 0x4000000
                    and cmd.get(0x24, 'u16') >> 6 & 1):
                t = a.ptr(bt, 0x448)
                if bt.cur_targets and bt.cur_targets[0] is not None:
                    t = bt.cur_targets[0]
                if t is not None and a.side != t.side:
                    if _backup(bt, a, t):
                        return
                    nxt = s32(a.i32(rec + 8) + 1)
            step = 0xc9
        if step == 0xc9:
            a.set32(rec + 8, nxt)
            bt.wait_flags |= 8
            if not bt.script_hold:
                bt.apply_pending = 1
                bt.apply_flag = 1
        return
    if step == 300:
        if not bt.script_hold:
            bt.apply_pending = 1
            bt.apply_flag = 1
        a.set32(rec + 8, 0x12d)
        return
    if step == 0x12d:
        if not (a.status & 0x18c0) and not a.state >> 1 & 1 and a.i32(0x1b0) < 1 and not (a.status & 0x600):
            np_ = ne = 0
            for k in range(13):
                x = bt.actors.get(k)
                if x is not None and x.present and not (x.b[0xb4] & 0xc0):
                    if x.side == 0:
                        np_ += 1
                    else:
                        ne += 1
            if np_ > 0 and ne > 0 and not bt.control_flags >> 10 & 1:
                a.set32(rec + 8, 0)
                return
        a.set32(rec + 8, 200)
        return
    if step == 500:                                  # the Fusion flash (white, 1 frame in / out)
        _flash(bt, 0xff, 0xff, 0, 0xb0, 1, 1)
        bt.screen_fx1 = (bt.screen_fx1 & 0xfffffff0) | 3
        bt.wait_flags |= 0x10
        step = 501
    if step == 501:                                  # the Fusion effect (EffectPlay 1, 6)
        bt.hook('EffectPlay')
        bt.wait_flags |= 8
        a.set32(rec + 8, 0x1f6)
        return
    if step == 502:
        bt.screen_fx1 &= 0xffffffc0
        a.set32(rec + 8, 1)


def _backup(bt: Battle, a: Btlact, t: Btlact) -> bool:
    """ChrActionStart step 200, "Backup" (message 0x13b): after an attack command
    with flags bit6 (act bit26 set, bit28 clear, not itself a counter/backup), every
    other able ally with state bit23 (slots 12 → 0) joins in: its next pass gets
    the attacker's target mode and target, its first menu command whose default
    play action is 1 decides the mode (4, or 5 = all monsters when the command's
    target class has bit3), command 1 at 50 % damage, result bit27 (a backup
    swing: no Cover check, no status messages), and SetPlayAction(ally, Attack's
    play action).  The sequence counter is set back to the first ally's number, so
    all backup swings run in the same frames.  Returns True if anyone joined."""
    found = False
    seq0 = bt.seq
    for k in range(12, -1, -1):
        x = bt.actors.get(k)
        if (k == a.party_slot or x is None or not x.present or x.side != a.side
                or x.status & 0x18c0 or x.state >> 1 & 1 or x.i32(0x1b0) > 0
                or not x.state >> 23 & 1):
            continue
        p = x.i32(0x41c)
        x.set32(0x434 + 4 * p, a.i32(0x434))
        x.set_ptr(0x448 + 8 * p, t)
        x.set32(0x420, s32(x.i32(0x420) + 1))
        j = 0
        while True:
            cid = x.i32(0x2b4 + 4 * j)
            if cid < 0:
                break
            c = bt.command(cid)
            if c.b[0x26] == 1:
                x.set32(0x434 + 4 * p, 5 if c.b[0x1c] & 8 else 4)
                break
            j += 1
        x.set32(0x418, 1)
        x.set32(0x468, 0)
        x.set32(0xa8, 0x32)
        call(bt, 'SetPlayAction', set_play_action, bt, x, bt.command(1).b[0x26])
        if not found:
            seq0 = bt.seq
        found = True
        x.set32(0xbc, x.result | 0x8000000)
    if found:
        _message(bt, 0x13b)
        bt.seq = seq0
        bt.msg_timer = -1
        bt.msg_icon = -1
    return found


# --------------------------------------------------------- ChrActionAttack ---

def chr_action_attack(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionAttack fx:88275 — one weapon swing per pass through
    steps 0/1 (record +0xc counts swings, +0x10 the status-message index, +0x14 a
    covering ally to wait for).

    0/1   (sprite flash for non-animated models on step 0) then the swing:
          targets (SetAtkTargetBuf with the pass's mode/target — first swing only),
          SetUseWeaponParam(hand = swing no.), **Cover** (CheckProtect on the first
          target, not for backup swings), **Counter stance** (a single target with
          act bit8 may block: Rand(100) ≤ its +0x21c → step 500), CheckClitical
          (sure hit + ×1.5), resolved list with reflect alternates, hit-by stamps,
          SetNormalPhysicAttack on each resolved target; no target at all → the
          attack ends (ResetAction, no damage phase).
    2..4  status-landed messages of the attacker's +0xc4 (Petrify / KO stop the
          attack: → 5); wait for the covering ally.
    5     damage phase requested (BC+0x7db0); a single target in counter stance
          that is not going down → 500; a second hand (+0x15c) swings again
          (→ 0); else the attack ends.
    500/501  the target in counter stance counterattacks (its own Attack, 50 %
          not applied here — see CheckCounter), the attacker's attack ends."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    nxt5 = 5
    if step == 0:
        a.set32(rec + 8, 1)
        if not a.b[0x628]:
            _wait(bt, 6)
            return
    elif step == 1:
        if not a.b[0x628]:
            bt.hook('SetStatusPal')
    elif 2 <= step <= 5:
        if step == 2:
            bt.screen_fx1 &= 0xffffffcf                  # the critical flash (below) ends
            step = 3
            a.set32(rec + 8, 3)
        if step == 3:
            msk = a.u32(0xc4)
            if not a.result >> 27 & 1 and msk != 0:
                idx = a.i32(rec + 0x10)
                if idx < 0xf:
                    while True:
                        bv = 1 << (idx & 0x1f)
                        if bv & msk:
                            bt.hook('GameClass::GetSystemMessage', 299 + idx)   # status-landed text
                            if bv & 0xc0:
                                a.set32(rec + 8, 5)
                                return
                            a.set32(rec + 0x10, s32(a.i32(rec + 0x10) + 1))
                            return
                        idx += 1
                        a.set32(rec + 0x10, idx)
                        if idx == 0xf:
                            break
                a.set32(0xc4, 0)
            nxt5 = step + 2
            a.set32(rec + 8, step + 1)
            step = 4
        if step == 4:
            w = a.i32(rec + 0x14)
            if w >= 0 and a.b[0x628]:
                _set_wait_act(bt, bt.actors.get(w))
                a.set32(rec + 0x14, -1)
                return
            a.set32(rec + 8, nxt5)
        # step 5
        bt.cur_targets = []
        n = len(bt.targets)
        bt.dmg_phase = 1
        bt.dmg_phase_hold = 1
        if n >= 1:
            resolve_targets(bt)
            if n == 1:
                t = bt.targets[0]
                if (t.act >> 8 & 1 and not t.status >> 5 & 1 and a.side != t.side
                        and not bt.flags_7df0 >> 9 & 1 and not t.result >> 24 & 1
                        and (s32(t.i32(0xc8) + t.hp) > 0 or not (t.get(0xe0, 'u16') & 0x1ee0))):
                    a.set32(rec + 8, 500)
                    return
        if a.b[0x15c] and a.i32(rec + 0xc) < 2:
            a.set32(rec + 8, 0)
            return
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        return
    elif step == 500:
        bt.wait_flags |= 8
        w = a.i32(rec + 0x14)
        if w >= 0 and a.b[0x628]:
            _set_wait_act(bt, bt.actors.get(w))
            a.set32(rec + 0x14, -1)
        a.set32(rec + 8, 501)
        return
    elif step == 501:
        t = bt.targets[0]
        _message(bt)
        t.or32(0xc0, 0x10000000)
        bt.msg_timer = -1
        bt.msg_icon = -1
        r0 = t.result
        t.set32(0xbc, r0 & 0xff7fffff)
        if t.side == 0:
            x = t.party_slot * 0xc + (400 if r0 >> 15 & 1 else 0x178)
        else:
            x = t.i32(0x63c)
        _obj_pos(t, float(x), float(t.i32(0x640)))
        move_pos(bt, t)
        t.set_ptr(0x448, a)
        t.or32(0xbc, 0x1000000)
        bt.flags_7df0 |= 0x200
        bt.wait_flags |= 4
        t.set32(0x420, 1)
        t.set32(0x468, 0)
        t.set32(0x418, 1)
        t.set32(0x41c, 0)
        t.set32(0x434, 4 if a.side == 1 else 0)
        call(bt, 'SetStartAction', SC.set_start_action, bt, t, 10)
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        return
    else:
        return
    _swing(bt, a, rec, step)


def _set_wait_act(bt: Battle, x) -> None:
    """BattleClass::SetWaitAct fx:86635 (inlined): an actor that acts gets the wait
    byte +0x506 and the counter BC+0x6ce8 + 1 (ChrActionExec then runs only such
    actors until they finish)."""
    if x is not None and x.b[0x504] and not x.b[0x506]:
        x.b[0x506] = 1
        bt.wait_count = s32(bt.wait_count + 1)


def _swing(bt: Battle, a: Btlact, rec: int, step: int) -> None:
    a.set32(rec + 0x10, 0)
    a.set32(rec + 0x14, -1)
    if a.i32(rec + 0xc) == 0:
        p = a.i32(0x41c)
        call(bt, 'SetAtkTargetBuf', AU.set_atk_target_buf, bt, a.i32(0x434 + 4 * p), a,
             a.ptr(bt, 0x448 + 8 * p), 0)
    if len(bt.targets) < 1:
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        return
    call(bt, 'SetUseWeaponParam', MG.set_use_weapon_param, bt, a, a.i32(rec + 0xc))
    if not a.result >> 27 & 1 and call(bt, 'CheckProtect', check_protect, bt, a, bt.targets[0]) & 1:
        seq0 = bt.seq
        cov = _alt(bt, 0)
        cov.set_ptr(0x4e0, a)
        cov.set_ptr(0x4e8, bt.targets[0])
        bt.targets[0] = cov
        call(bt, 'SetStartAction', SC.set_start_action, bt, cov, 0xd)
        if not a.b[0x628]:
            _set_wait_act(bt, bt.targets[0])
        else:
            bt.seq = seq0
            a.set32(rec + 0x14, bt.targets[0].party_slot)
    if len(bt.targets) == 1:
        t = bt.targets[0]
        if (t.act >> 8 & 1 and not t.status >> 5 & 1 and a.side != t.side
                and not bt.flags_7df0 >> 9 & 1 and not t.result >> 24 & 1):
            t.or32(0xc0, 0x10000000)
            if bt.rand(100) <= t.i32(0x21c):
                _message(bt)
                bt.msg_timer = -1
                bt.msg_icon = -1
                bt.hook('MtxAnmCtrl::SetAnimeID')
                bt.cur_targets = [t]
                if a.b[0x628]:
                    bt.hook('PlayAttackMotion')
                bt.hook('PlayAttackEffect')
                bt.hook('PlayActionEffect')
                bt.wait_flags |= 8
                a.set32(rec + 8, 500)
                return
    if call(bt, 'CheckClitical', P.check_critical, bt, a) & 1:
        a.set32(0xb8, a.state | 0x2000)
        a.or32(0xc0, 0x400)
        start_area_flash(bt, -1, 3, 2)                   # critical: StartBtlAreaFlash(-1, 3, 2) inlined
    bt.hook('MtxAnmCtrl::SetAnimeID')
    bt.cur_targets = []
    resolve_targets(bt)
    stamp_hit_by(bt, a)
    i = 0
    while True:
        call(bt, 'SetNormalPhysicAttack', P.set_normal_physic_attack, bt, a,
             deref(bt.cur_targets[i], 'ChrActionAttack: resolved target is NULL'), False)
        i += 1
        if not i < len(bt.cur_targets):
            break
    if a.b[0x628]:
        bt.hook('PlayAttackMotion')
    bt.hook('PlayAttackEffect')
    bt.wait_flags |= 8
    a.set32(0xc0, a.act & 0xfffffbff)
    a.set32(rec + 8, s32(a.i32(rec + 8) + 1))
    a.set32(rec + 0xc, s32(a.i32(rec + 0xc) + 1))


# ---------------------------------------------------------- ChrActionMagic ---

def magic_blocked(a: Btlact, m: Magic) -> bool:
    """Silence / Toad test shared by ChrActionMagic, IsMagicUse and Fusion: a spell
    with target flags bit5 is sealed by Silence (status bit3); under Toad (bit5)
    only spells with target flags bit6 work; category > 16 (not a spell school)
    is exempt from Silence (but not from Toad)."""
    st = a.status
    ok = ((m.category > 0x10 and not st >> 5 & 1)
          or ((not st >> 3 & 1 or not m.b[0x20] >> 5 & 1) and (not st >> 5 & 1 or m.b[0x20] >> 6 & 1)))
    return not ok


def is_magic_use(bt: Battle, a: Btlact, mid: int) -> int:
    """BattleClass::IsMagicUse fx:68461 — 1 unless Silence/Toad seal the spell."""
    return int(not magic_blocked(a, mgc(bt, mid)))


def get_magic_use_lost_value(bt: Battle, a: Btlact, m: Magic) -> int:
    """BattleClass::GetMagicUseLostValue fx:81456 — the MP a cast costs: cost types
    1/2 use byte +0x19; a party member scales it by clamp(member+0x190 + 100, 0, 200)
    % and then by clamp(100 − member+0x154, 0, 100) % (at least 1 if the base is
    not 0); categories 1/2 (white/black) also by clamp(member+0x194 + 100, 0, 200) %.
    Other cost types: 0."""
    if not (m.b[0x18] - 1) & 0xFF < 2:
        return 0
    base = m.b[0x19]
    v = base
    party = a.present and a.side == 0
    if party:
        pct = min(200, max(0, s32(a.member.i32(0x190) + 100)))
        v = max(0, cdiv(s32(pct * base), 100))
        pct = min(100, max(0, s32(100 - a.member.i32(0x154))))
        v = max(0, cdiv(s32(pct * v), 100))
    if base != 0:
        v = max(1, v)
    if (m.category - 1) & 0xFF < 2 and party:
        pct = min(200, max(0, s32(a.member.i32(0x194) + 100)))
        v = max(0, cdiv(s32(pct * v), 100))
    return v


def calc_magic_use_lost_value(bt: Battle, a: Btlact, m: Magic) -> int:
    """BattleClass::CalcMagicUseLostValue fx:81506 — pay the MP (1) or fail (0);
    cost type 0 is free, other types fail."""
    v = get_magic_use_lost_value(bt, a, m)
    if (m.b[0x18] - 1) & 0xFF < 2:
        if v <= a.mp:
            a.mp = s32(a.mp - v)
            return 1
        return 0
    return int(m.b[0x18] == 0)


def chr_action_magic(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionMagic fx:88638 — casting (play action 2): spells
    (+0x468 = 1), items (2), and the item-borne effects 3/4 (item +0x22 / +0x24).

    0    flash; a spell with special 5 cast from a script source (+0x468 = 1)
         resolves at once (SetMagicTarget / SetMagicHit / SetTargetMagicDamage).
    1    spell: name message; outside a script frame the Silence/Toad test and,
         for party members (not Fusion), the MP payment ("Insufficient MP." →
         400); inside a script frame monsters use IsMagicUse; the charge-time
         factor +0x13c ×= magic +0x1e %, a multi-cast counter from +0x4c.
         item: the item id is kept in +0x470, the effect id taken from the item;
         a party member needs one in the bag (or it equipped in either hand) →
         else 500; items with use flags bit4 are consumed (GameClass::AddItem −1);
         items with flags bit6 disable counters for this action (BC+0x7df0 bit1).
    2    the spell's bank-1 script (StartBattleScript(1, a, 4, magic+0x36)) or
         SetPlayAction(0xb, ChrActionMagicUse).
    100  damage phase + apply requested → 0x65: poses, ResetAction."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    nxt = 100
    if step < 100:
        if step == 0:
            mid = a.i32(0x46c)
            if mid > 0:
                m = mgc(bt, mid)
                if a.i32(0x468) != 1 or m.get(0x34, 'i16') != 5:
                    a.set32(rec + 8, 1)
                    if not a.b[0x628]:
                        bt.hook('StartFlushPalette')
                        _wait(bt, 6)
                        return
                    nxt = _magic_step1(bt, a, rec)
                    if nxt is None:
                        return
                else:
                    call(bt, 'SetMagicTarget', set_magic_target, bt, a, m)
                    if len(bt.targets) > 0:
                        call(bt, 'SetMagicHit', set_magic_hit, bt, a)
                        _copy_targets(bt)
                        call(bt, 'SetTargetMagicDamage', set_target_magic_damage, bt, a)
        elif step == 1:
            if not a.b[0x628]:
                bt.hook('SetStatusPal')
            nxt = _magic_step1(bt, a, rec)
            if nxt is None:
                return
        elif step == 2:
            m = mgc(bt, a.i32(0x46c))
            if m.category == 0 and a.b[0x628]:
                bt.hook('MtxAnmCtrl::SetAnimeID')
            if a.i32(0x468) == 2:
                bt.hook('MtxAnmCtrl::SetAnimeID')
            bt.hook('SetChrWaitAnim')
            if m.get(0x36, 'i16') < 1:
                call(bt, 'SetPlayAction', set_play_action, bt, a, 0xb)
            else:
                bt.hook('GameClass::_sprintf')
                call(bt, 'StartBattleScript',
                     lambda: SC.start_battle_script(bt, 1, a, 4, m.get(0x36, 'i16'))[0])
        else:
            return
    elif step < 400:
        if step == 100:
            resolve_targets(bt)
            bt.dmg_phase = 1
            bt.dmg_phase_hold = 1
            if not bt.script_hold:
                bt.apply_pending = 1
                bt.apply_flag = 1
            bt.wait_flags |= 8
            a.set32(rec + 8, 0x65)
            return
        if step != 0x65:
            return
        _all_wait_anim(bt)
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        if bt.flags_7df0 >> 17 & 1:
            bt.msg_on = 0
        return
    elif step == 400:
        bt.hook('MtxAnmCtrl::SetAnimeID')
        _message(bt, 0x10d)
        _msg_timer(bt)
    elif step != 500:
        return
    a.set32(rec + 8, nxt)


def _magic_step1(bt: Battle, a: Btlact, rec: int):
    """ChrActionMagic step 1 (LAB_668c); returns the next step or None (returned)."""
    bt.hook('MtxAnmCtrl::SetAnimeID')
    mid = a.i32(0x46c)
    typ = a.i32(0x468)
    if (typ - 2) & 0xFFFFFFFF > 2:
        if mid > 0:
            m = mgc(bt, mid)
            if bt.script_top < 0:
                if not magic_blocked(a, m):
                    if (a.side == 0 and not a.act >> 27 & 1
                            and not call(bt, 'CalcMagicUseLostValue', calc_magic_use_lost_value, bt, a, m) & 1):
                        a.set32(rec + 8, 400)
                        return None
                    _magic_ok(bt, a, m)
                    return s32(a.i32(rec + 8) + 1)
                return 100
            if a.side != 1 or call(bt, 'IsMagicUse', is_magic_use, bt, a, mid) & 1:
                _magic_ok(bt, a, m)
                return s32(a.i32(rec + 8) + 1)
            return 100
        return s32(a.i32(rec + 8) + 1)
    a.set32(0x470, mid)
    it = bt.item(mid)
    if it is None:
        return 100
    if typ == 4:
        a.set32(0x46c, it.get(0x24, 'u16'))
        _message(bt)
        bt.msg_icon = -1
        bt.msg_timer = -1
    elif typ == 3:
        a.set32(0x46c, it.get(0x22, 'u16'))
        _message(bt)
        bt.msg_icon = -1
        bt.msg_timer = -1
    elif typ == 2:
        fl = it.get(0x26, 'u16')
        a.set32(0x46c, it.get(0x1c, 'u16'))
        if fl >> 6 & 1:
            bt.flags_7df0 |= 2
        _message(bt)
        bt.msg_icon = it.type * 2 + 0x3a if it.type <= 0x17 else 0
        bt.msg_timer = -1
    c = bt.command(a.i32(0x418))
    if bt.phase == 2 and not bt.control_flags >> 10 & 1:
        if not (a.status & s32(c.get(0x18, 'i16'))):
            if bt.script_top < 0 and a.side == 0:
                iid = a.i32(0x470)
                if (bt.bag.get(iid, 0) < 1 and iid != a.member.get(0x4e, 'i16')
                        and iid != a.member.get(0x50, 'i16')):
                    a.set32(rec + 8, 500)
                    return None
                if it.get(0x20, 'u16') >> 4 & 1:
                    bt.hook('GameClass::AddItem', iid, -1)
            if a.b[0x62c]:
                bt.hook('MtxAnmCtrl::SetAnimeID')
                _wait(bt, 10)
            return s32(a.i32(rec + 8) + 1)
        a.set32(0x638, 0)
    return 100


def _magic_ok(bt: Battle, a: Btlact, m: Magic) -> None:
    if a.b[0x62c] and a.b[0x628] and (m.category - 1) & 0xFF < 0x10:
        bt.hook('PlayMagicStartEffect')
        bt.wait_flags |= 8
    a.set32(0x13c, cdiv(s32(a.i32(0x13c) * m.get(0x1e, 'i16')), 100))
    n = m.get(0x4c, 'i16')
    if n > 0:
        a.set32(0x190, 1)
        a.set32(0x194, (m.get(0x4c, 'u16') - 1) & 0xFFFFFFFF)
        a.set32(0x198, m.b[0x51])


# ------------------------------------------------------ ChrActionMagicUse ---

def chr_action_magic_use(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionMagicUse fx:88949 — the spell / item effect itself
    (play action 0xb), by magic special (+0x34):

    0    special 10 (Self-Destruct): BC+0x7df0 bit17, SetPlayAction(0x20) first;
         11: SetPlayAction(0x21) (chain explosion) → 200; 12: every KO'd reserve
         monster (result bit26) returns at full HP → 200; 13: SetMagicTarget and
         every target gets result bit0 and hit flag 0x10 (no damage) → 200;
         anything else → 1 at once.
    1    SetMagicTarget; no target → 100 (wait 8); else SetMagicHit (hit rolls,
         Reflect), SetTargetMagicDamage (the damage and status of every hit
         target), CalcActivateParam (field effect), SetPlayAction(0xc) → 2.
    2    reflected targets: the bounce destinations (deduplicated by slot) get
         their own SetPlayAction(0xc) effect → 100.
    100  resolved list, hit-by stamps; special 6 (Libra) → SetPlayAction(0xe) → 200.
    200  damage phase + apply requested → 0xc9: poses, ResetAction."""
    if a.i32(0x46c) < 1:
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        return
    m = mgc(bt, a.i32(0x46c))
    rec = _rec(a)
    step = a.i32(rec + 8)
    sp = m.get(0x34, 'i16')
    if step > 99:
        if step == 100:
            resolve_targets(bt)
            stamp_hit_by(bt, a)
            if sp == 6:
                call(bt, 'SetPlayAction', set_play_action, bt, a, 0xe)
            a.set32(rec + 8, 200)
            return
        if step == 200:
            resolve_targets(bt)
            bt.dmg_phase = 1
            bt.dmg_phase_hold = 1
            if not bt.script_hold:
                bt.apply_pending = 1
                bt.apply_flag = 1
            bt.wait_flags |= 8
            a.set32(rec + 8, 0xc9)
            return
        if step == 0xc9:
            _all_wait_anim(bt)
            call(bt, 'ResetAction', DE.reset_action, bt, a)
            if bt.flags_7df0 >> 17 & 1:
                bt.msg_on = 0
        return
    if step == 0:
        if sp == 10:
            bt.flags_7df0 |= 0x20000
            call(bt, 'SetPlayAction', set_play_action, bt, a, 0x20)
            a.set32(rec + 8, s32(a.i32(rec + 8) + 1))
            return
        if sp == 11:
            call(bt, 'SetPlayAction', set_play_action, bt, a, 0x21)
        elif sp == 12:
            _wait(bt, 10)
            for s in range(5, 13):
                x = bt.actors.get(s)
                if x is not None and x.present and x.status >> 7 & 1 and x.result >> 26 & 1:
                    x.hp = x.max_hp
                    call(bt, 'ReturnBtlCharacter', DE.return_btl_character, bt, x)
        elif sp == 13:
            call(bt, 'SetMagicTarget', set_magic_target, bt, a, m)
            _copy_targets(bt)
            for x in bt.cur_targets:
                x.or32(0xbc, 1)
                x.or32(0x1a4, 0x10)
        else:
            a.set32(rec + 8, 1)
            _magic_use_1(bt, a, rec, m)
            return
        a.set32(rec + 8, 200)
        return
    if step == 1:
        _magic_use_1(bt, a, rec, m)
        return
    if step != 2:
        return
    bt.cur_targets = _dedup_reflect(bt)
    if bt.cur_targets:
        call(bt, 'SetPlayAction', set_play_action, bt, a, 0xc)
    a.set32(rec + 8, 100)


def _dedup_reflect(bt: Battle) -> list:
    """SetTargetBuf_Refrec fx:82110 (inlined in ChrActionMagicUse step 2): the
    bounce destinations of the reflected targets, in target order.  A reflected
    target is skipped when an earlier kept *destination* has the target's own
    slot (the check compares a target with destinations — so two targets that
    bounce to the same actor both play; see battle_resolution.md §8.9.5)."""
    out = []
    for i, x in enumerate(bt.targets):
        if not x.result >> 2 & 1:
            continue
        if any(j < len(bt.targets) and bt.targets[j] is not None and out[j] is not None
               and out[j].party_slot == x.party_slot for j in range(len(out))):
            continue
        out.append(_alt(bt, i))
    return out


def _magic_use_1(bt: Battle, a: Btlact, rec: int, m: Magic) -> None:
    call(bt, 'SetMagicTarget', set_magic_target, bt, a, m)
    if len(bt.targets) < 1:
        _wait(bt, 8)
        a.set32(rec + 8, 100)
        return
    call(bt, 'SetMagicHit', set_magic_hit, bt, a)
    _copy_targets(bt)
    call(bt, 'SetTargetMagicDamage', set_target_magic_damage, bt, a)
    call(bt, 'CalcActivateParam', calc_activate_param, bt, False)
    _copy_targets(bt)
    call(bt, 'SetPlayAction', set_play_action, bt, a, 0xc)
    a.set32(rec + 8, s32(a.i32(rec + 8) + 1))


# --------------------------------------------- effect, cover, Libra, walking ---

def _shake(bt: Battle, on: int, f0: int, fc: int) -> None:
    """The screen-shake block BC+0xe4..+0xfc (+0xe4 on, +0xf0 amplitude, +0xfc mode; the
    rest cleared) as ChrActionPlayMagicEffect / EneActionBossDead / BSC SHAKE write it."""
    bt.shake_e4, bt.shake_e8, bt.shake_ec, bt.shake_f0 = on, 0, 0, f0
    bt.shake_f4, bt.shake_f8, bt.shake_fc = 0, 0, fc


def _shake_block(bt: Battle, base: int, on: int, amp_y: int, period: int) -> None:
    """A 7-word shake block (flags, x, y, amp x, amp y, counter, period) at ``base``
    (BC+0xe4 background shake, BC+0x100 actor shake) as the effect code writes it."""
    for k, v in enumerate((on, 0, 0, amp_y, 0, 0, period)):
        bt.set_bcw(base + 4 * k, v)


def start_area_flash(bt: Battle, colour: int, frames: int, repeats: int) -> None:
    """BattleClass::StartBtlAreaFlash fx:77467 — layer C (BC+0x7c) flash: +0x6c colour,
    +0x70/+0x74 counter + reload, +0x78 repeats; layer-A word BC+0x50 |= 0x30."""
    bt.set_bcw(0x6c, colour)
    bt.set_bcw(0x70, frames)
    bt.set_bcw(0x74, frames)
    bt.set_bcw(0x78, repeats)
    bt.screen_fx1 |= 0x30


def _flash(bt: Battle, c54: int, c58: int, v5c: int, v60: int, v64: int, v68: int) -> None:
    """The screen-flash parameters BC+0x54..+0x68 (colours, levels, fade frames)."""
    bt.fx1_54, bt.fx1_58, bt.fx1_5c, bt.fx1_60, bt.fx1_64, bt.fx1_68 = c54, c58, v5c, v60, v64, v68


def chr_action_play_magic_effect(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionPlayMagicEffect fx:89271 (play action 0xc) — the
    spell's visual effect on the resolved list (presentation), in three steps:
    0 screen flash setup (skipped when the caster's state bit31 is set: the action
    ends at once); 1 PlayTargetMagicEffect (magic +0x56 bit9: shake + targets with
    result 0x3f0 get +0x83d); 100 flash off, SetStatusPal on the hit targets
    (magic +0x52) → 0x65 → ResetAction.  No gameplay state changes except the
    step, the wait bits and the (presentation) byte +0x83d."""
    m = mgc(bt, a.i32(0x46c))
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step < 100:
        if step == 0:
            if a.i32(0xb8) < 0:
                call(bt, 'ResetAction', DE.reset_action, bt, a)
                return
            if m.get(0x56, 'u16') & 1:                   # dark flash (screen effect A, mode 3)
                _flash(bt, 0, 0, 0, 0x80, 5, 5)
                bt.screen_fx1 = (bt.screen_fx1 & ~0xf) | 3
                bt.wait_flags |= 0x10
            if m.b[0x53] and m.b[0x54] and m.b[0x55]:    # coloured flash (mode 7 = looping when +0x54 == 2)
                col = s32(bt.color(m.b[0x53] - 1))
                _flash(bt, col, col, 0x68 if m.b[0x10] == 3 else 0, 0xc0 if m.b[0x10] == 3 else 0x80,
                       m.b[0x55], m.b[0x55])
                bt.screen_fx1 = (bt.screen_fx1 | 7) if m.b[0x54] == 2 else (bt.screen_fx1 & ~0xf) | 3
                if m.b[0x54] != 2:
                    bt.wait_flags |= 0x10
            if len(bt.cur_targets) > 0:
                a.set32(rec + 8, s32(step + 1))
                return
            a.set32(rec + 8, 100)
            return
        if step != 1:
            return
        bt.hook('PlayTargetMagicEffect')
        bt.wait_flags |= 8
        if m.get(0x56, 'u16') >> 9 & 1:
            for x in bt.cur_targets:
                if x.get(0xbc, 'u16') & 0x3f0:
                    x.b[0x83d] = 1
            _shake_block(bt, 0x100, 1, 4, 2)             # actor shake
            _shake(bt, 1, 8, 3)                          # background shake
        a.set32(rec + 8, 100)
        return
    if step == 100:
        f = bt.screen_fx1
        if f >> 1 & 1:                                   # looping flash: fade out from its peak
            bt.fx1_5c, bt.fx1_60, bt.fx1_64 = max(s32(bt.fx1_5c), s32(bt.fx1_60)), 0, bt.fx1_68
        bt.screen_fx1 = (f & ~0x3f) | 3 if f >> 1 & 1 else f & 0xffffffce
        bt.wait_flags |= 0x10
        if m.b[0x52] and len(bt.cur_targets) > 0:
            for x in list(bt.cur_targets):
                if x.b[0xbc] & 1:
                    bt.hook('SetStatusPal')
        if m.get(0x56, 'u16') >> 9 & 1:
            for x in bt.cur_targets:
                if x.get(0xbc, 'u16') & 0x3f0:
                    x.b[0x83d] = 0
            _shake_block(bt, 0x100, 0, 0, 0)
            _shake(bt, 0, 0, 0)
        a.set32(rec + 8, s32(step + 1))
        return
    if step == 0x65:
        bt.screen_fx1 &= 0xffffffc0
        call(bt, 'ResetAction', DE.reset_action, bt, a)


def chr_action_protection(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionProtection fx:89434 (action 0xd) — **Cover**: the
    covering ally (+0x4e0 = attacker, +0x4e8 = the protected member) steps in front
    of the protected member and takes its row (own row saved in the record); step
    1 walks back, restores the row, clears +0x4e0/+0x4e8 and ends.  Against an
    animated attacker it waits (step 2) until the attacker releases it (+0x506);
    otherwise it waits 15 frames."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 2:
        if not a.b[0x506]:
            return
        a.set32(rec + 8, 1)
        return
    if step == 1:
        if a.obj_pos is not None:
            px, py = a.i32(rec + 0xc), a.i32(rec + 0x10)
            a.obj_pos[0] = a.obj_pos[2] = _f32(float(px))
            a.obj_pos[1] = a.obj_pos[3] = _f32(float(py))
        a.b[0x4e0:0x4f0] = bytes(0x10)
        a.set32(0xa0, a.i32(rec + 0x14))
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        bt.hook('SetChrWaitAnim')
        return
    if step != 0:
        return
    p = a.ptr(bt, 0x4e8)
    op = a.obj_pos if a.obj_pos is not None else [0.0] * 4
    pp = p.obj_pos if p.obj_pos is not None else [0.0] * 4
    a.set32(rec + 0xc, _i(op[0]))
    a.set32(rec + 0x10, _i(op[1]))
    a.set32(rec + 0x14, a.i32(0xa0))
    fx = _f32(pp[2] - 16.0)
    if a.obj_pos is not None:
        a.obj_pos[1] = pp[3]
        a.obj_pos[3] = pp[3]
        a.obj_pos[0] = fx
        a.obj_pos[2] = fx
    a.set32(0xa0, p.i32(0xa0))
    bt.hook('MtxAnmCtrl::SetAnimeID')
    att = a.ptr(bt, 0x4e0)
    if att is None or not att.b[0x628]:
        _wait(bt, 0xf)
        a.set32(rec + 8, 1)
    else:
        _wait(bt, 5)
        a.set32(rec + 8, 2)


def chr_action_ribra(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionRibra fx:89538 (action 0xe) — **Libra**: step 0 shows
    "HP/max" of the first resolved target if it was hit (result bit0; "???/???"
    for boss-class targets) and marks it (result bit11); step 1 lists its weak
    elements one message per frame (0x110 + element; "No weaknesses." 0x10f)."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 1:
        t = bt.cur_targets[0] if bt.cur_targets else None
        weak = t.u32(0x70) if t is not None else 0
        if weak == 0:
            _message(bt, 0x10f)
            _msg_timer(bt)
        else:
            k = a.i32(rec + 0xc)
            while k < 9:
                if weak >> (k & 0x1f) & 1:
                    _message(bt, 0x110 + k)
                    _msg_timer(bt)
                    a.set32(rec + 0xc, s32(a.i32(rec + 0xc) + 1))
                    return
                k += 1
                a.set32(rec + 0xc, k)
    elif step == 0:
        if len(bt.cur_targets) > 0:
            t = bt.cur_targets[0]
            if t.result & 1:
                t.or32(0xbc, 0x800)
                if t.i32(0xa4) == 0:
                    bt.hook('GameClass::_sprintf')
                    bt.msg_on = 1
                    bt.hook('__strcpy_chk')
                else:
                    bt.msg_on = 1
                _msg_timer(bt)
                a.set32(rec + 0xc, 0)
                a.set32(rec + 8, s32(a.i32(rec + 8) + 1))
                return
    else:
        return
    call(bt, 'ResetAction', DE.reset_action, bt, a)


def chr_action_move_base_pos(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionMoveBasePos fx:89671 (action 0x10) — walk home (after a
    party revival / Confuse wearing off)."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step != 1:
        if step != 0:
            return
        a.set32(rec + 8, 1)
        if _go_home(bt, a) & 1:
            bt.wait_flags |= 4
            return
    call(bt, 'ResetAction', DE.reset_action, bt, a)
    bt.hook('SetChrWaitAnim')


def chr_action_end(bt: Battle, a: Btlact) -> None:
    """BattleClass::ChrActionEnd fx:89717 (action 0x11) — the end of a monster's
    action (EneActionStart): 0 resolved list + damage phase; 1 apply request;
    2 poses and walk home; 3 end_command (the ATB restarts here only with
    +0x62e — monsters normally restart it at their script's END_ACTION)."""
    rec = _rec(a)
    step = a.u32(rec + 8)
    if step >= 4:
        return
    if step == 0:
        a.set32(rec + 8, 1)
        resolve_targets(bt)
        bt.dmg_phase = 1
        bt.dmg_phase_hold = 1
        return
    if step == 1:
        a.set32(rec + 8, 2)
        bt.wait_flags |= 8
        if not bt.script_hold:
            bt.apply_pending = 1
            bt.apply_flag = 1
        return
    if step == 2:
        a.set32(rec + 8, 3)
        _all_wait_anim(bt)
        if a.b[0x62c] and a.b[0x62d]:
            if _go_home(bt, a) & 1:
                bt.wait_flags |= 4
                return
    bt.msg_on = 0
    end_command(bt, a)


def ene_action_start(bt: Battle, a: Btlact) -> None:
    """BattleClass::EneActionStart fx:89854 (action 0x12) — a monster's action (a
    script ACTION, an auto-attack, a counter): 0 SetPlayAction(BC+0x81c4) (1
    attack, 2 magic/item …) → 1; 1 (after it popped) the record becomes 0x11
    (ChrActionEnd) at step 0."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 1:
        if a.party_slot in bt.pending:
            a.b[rec:rec + 0x20] = bytes(0x20)
            a.set32(rec, 0x11)
    elif step == 0:
        call(bt, 'SetPlayAction', set_play_action, bt, a, bt.play_action)
        a.set32(rec + 8, s32(a.i32(rec + 8) + 1))


# --------------------------------------------------------- monster actions ---

def ene_action_transform(bt: Battle, a: Btlact) -> None:
    """BattleClass::EneActionTransform fx:89889 (action 0x15, BSC ENEMY_MODEL): a
    flicker between the two models (3 × 3 frames, then the new model) — only
    presentation and the record counters; ResetAction at step 100."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 100:
        a.set32(0x830, (a.i32(0x830) + 1) % 2 if a.i32(0x830) + 1 >= 0 else -((-(a.i32(0x830) + 1)) % 2))
        for h in ('PaletteCtrlClass::ResetPaletteEvent', 'PaletteCtrlClass::DisposeImage',
                  'MtxAnmCtrl::CopyAnimeData', 'SetChrWaitAnim', 'SetStatusPal'):
            bt.hook(h)
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        return
    if step != 1:
        if step != 0:
            return
        a.set32(rec + 0x14, 3)
        a.set32(rec + 0x18, 0)
        a.set32(rec + 0xc, 2)
        a.set32(rec + 0x10, 2)
        bt.hook('SoundCtrlClass::ReserveSE2')
        a.set32(rec + 8, s32(a.i32(rec + 8) + 1))
    v = a.i32(rec + 0x10)
    a.set32(rec + 0x10, s32(v - 1))
    if v < 1:
        bt.hook('MtxAnmCtrl::CopyAnimeData')
        w = a.i32(rec + 0x14)
        a.set32(rec + 0x14, s32(w - 1))
        a.set32(rec + 0x18, s32(a.i32(rec + 0x18) + 1))
        if w < 1:
            c = a.i32(rec + 0xc)
            a.set32(rec + 0x14, 3)
            a.set32(rec + 0xc, s32(c - 1))
            if c < 1:
                a.set32(rec + 8, 100)
                return
            v2 = s32(c - 1)
        else:
            v2 = a.i32(rec + 0xc)
        a.set32(rec + 0x10, v2)


def ene_action_return(bt: Battle, a: Btlact) -> None:
    """BattleClass::EneActionReturn fx:89971 (action 0x16) — a revived monster fades
    back in (visible, 20 frames); at the end a monster's KO bit is cleared again."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 2:
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        if a.side == 1:
            object.__setattr__(a, 'obj_visible', 1)
            a.set32(0xb4, a.status & 0xffffff7f)
        return
    if step == 1:
        object.__setattr__(a, 'obj_visible', 1)
        _wait(bt, 0x14)
    elif step == 0:
        bt.hook('SetStatusPal')
    else:
        return
    a.set32(rec + 8, s32(a.i32(rec + 8) + 1))


def _death_end(bt: Battle, a: Btlact) -> None:
    call(bt, 'ResetAction', DE.reset_action, bt, a)
    if a.side == 1:
        a.set32(0xb4, a.status | 0x80)
        if a.b[0x628]:
            bt.hook('MtxAnmCtrl::SetAnimeID')
        else:
            object.__setattr__(a, 'obj_visible', 0)


def ene_action_dead(bt: Battle, a: Btlact) -> None:
    """BattleClass::EneActionDead fx:90026 (action 0x18) — the ordinary death: a
    fade (20 frames; sound 0xb for a monster that fled — result bit18, which is
    cleared here — else 0xd), then KO bit, hidden / death pose."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 100:
        bt.hook('SoundCtrlClass::Stop')
        _death_end(bt, a)
    elif step == 0:
        if not a.b[0x628]:
            if a.result >> 18 & 1:
                bt.hook('SoundCtrlClass::ReserveSE2')
                a.set32(0xbc, a.result & 0xfffbffff)
            else:
                bt.hook('SoundCtrlClass::ReserveSE2')
            _wait(bt, 0x14)
        a.set32(rec + 8, 100)


def ene_action_boss_dead(bt: Battle, a: Btlact) -> None:
    """BattleClass::EneActionBossDead fx:90146 (action 0x19) — the boss
    disintegration: effect 0x30, a 10-frame shake that draws Rand(8) once (and
    Rand(200) + Rand(300) per particle of the sprite — none for models without a
    sprite texture), a 9-frame pause, 60 frames, then KO bit and hidden."""
    rec = _rec(a)
    step = a.u32(rec + 8)
    if step > 4:
        return
    if step == 0:
        bt.hook('EffectPlay')
        a.set32(rec + 8, 1)
    elif step == 1:
        a.set32(rec + 0xc, _i(a.obj_box[1]) if a.obj_box is not None else 0)
        bt.hook('SoundCtrlClass::ReserveSE2')
        _shake(bt, 1, 4, 2)
        a.set32(rec + 8, 2)
    elif step == 2:
        bt.rand(8)
        c = a.i32(rec + 0xc)
        if c < 1:
            c = 10
            a.set32(rec + 8, 3)
            a.set32(rec + 0xc, 10)
        a.set32(rec + 0xc, s32(c - 1))
    elif step == 3:
        c = a.i32(rec + 0xc)
        a.set32(rec + 0xc, s32(c - 1))
        if c - 1 == 0 or c < 1:
            _shake(bt, 0, 0, 0)
            bt.hook('SoundCtrlClass::ReserveSE2')
            a.set32(rec + 0xc, 0x3c)
            a.set32(rec + 8, 4)
    else:
        c = a.i32(rec + 0xc)
        a.set32(rec + 0xc, s32(c - 1))
        if c - 1 == 0 or c < 1:
            _death_end(bt, a)


def ene_action_zanntetu_dead(bt: Battle, a: Btlact) -> None:
    """BattleClass::EneActionZanntetuDead fx:90330 (action 0x1b) — cut in two
    (Zantetsuken / Odin / Iai): 60 frames, then KO bit and hidden."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 1:
        _death_end(bt, a)
    elif step == 0:
        bt.hook('SoundCtrlClass::ReserveSE2')
        _wait(bt, 0x3c)
        a.set32(rec + 8, s32(a.i32(rec + 8) + 1))


def ene_action_swap(bt: Battle, a: Btlact) -> None:
    """BattleClass::EneActionSwap fx:90432 (action 0x1d) — swap the monster sets:
    blink (visibility toggles), then every monster whose result bit26 differs from
    the swapper's and whose KO state matches it is exchanged: living ones die
    quietly (count − 1, HP 0, ClsDeadChrStatus, KO + hidden), dead ones enter
    (count + 1, full HP, visible); all of them ResetAction, ClearCommand,
    InitATBWait; roster-changed bit BC+0x7dec bit14."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 0:
        a.set32(rec + 0x10, 1)
        a.set32(rec + 0x14, 3)
        a.set32(rec + 8, 1)
        a.set32(rec + 0xc, 2)
        return
    if step == 1:
        v = a.i32(rec + 0x10)
        a.set32(rec + 0x10, s32(v - 1))
        if v < 1:
            for s in range(5, 13):
                x = bt.actors.get(s)
                if x is not None and x.present and \
                        ((a.result ^ x.result) >> 26 ^ x.status >> 7) & 1 == 0:
                    if x.obj_visible is not None:
                        object.__setattr__(x, 'obj_visible', x.obj_visible ^ 1)
            w = a.i32(rec + 0x14)
            a.set32(rec + 0x14, s32(w - 1))
            if w < 1:
                c = a.i32(rec + 0xc)
                a.set32(rec + 0x14, 3)
                a.set32(rec + 0xc, s32(c - 1))
                if c < 1:
                    a.set32(rec + 8, 100)
                    return
                v2 = s32(c - 1)
            else:
                v2 = a.i32(rec + 0xc)
            a.set32(rec + 0x10, v2)
        return
    if step != 100:
        return
    for s in range(5, 13):
        x = bt.actors.get(s)
        if x is None or not x.present:
            continue
        if ((a.result ^ x.result) >> 26 & 1) != (x.status & 0x80) >> 7:
            continue
        if not x.status & 0x80:
            bt.enemy_count = s32(bt.enemy_count - 1)
            x.hp = 0
            call(bt, 'ClsDeadChrStatus', ST.cls_dead_chr_status, bt, x)
            if x.side == 1:
                x.set32(0xb4, x.status | 0x80)
                if not x.b[0x628]:
                    object.__setattr__(x, 'obj_visible', 0)
                else:
                    bt.hook('MtxAnmCtrl::SetAnimeID')
        else:
            bt.enemy_count = s32(bt.enemy_count + 1)
            x.hp = x.max_hp
            call(bt, 'ClsDeadChrStatus', ST.cls_dead_chr_status, bt, x)
            mh = x.max_hp
            crit = int(x.hp <= (cdiv(mh, 8) if mh < 0 else mh >> 3))
            x.set32(0xb8, (x.state & 0xc0000000) | (x.state & 0x1fffffff) | (crit << 29))
            if x.side == 1:
                object.__setattr__(x, 'obj_visible', 1)
                x.set32(0xb4, x.status & 0xffffff7f)
        call(bt, 'ResetAction', DE.reset_action, bt, x)
        call(bt, 'ClearCommand', DE.clear_command, bt, x)
        call(bt, 'InitATBWait', ST.init_atb_wait, bt, x)
    bt.control_flags |= 0x4000


def action_my_explosion(bt: Battle, a: Btlact) -> None:
    """BattleClass::ActionMyExprosion fx:90576 (action 0x20, Self-Destruct, before
    the spell resolves): step 0 targets the attacker itself (SetAtkTargetBuf mode 0/4,
    chosen = itself, mask 1), stamps hit-by, the effect; step 1 queues KO on
    itself (+0xe0 |= 0x80), act bit19 (no rewards), makes a monster visible and
    ends."""
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 1:
        a.or32(0xe0, 0x80)
        a.or32(0xc0, 0x80000)
        if a.side == 1:
            object.__setattr__(a, 'obj_visible', 1)
        call(bt, 'ResetAction', DE.reset_action, bt, a)
        bt.msg_on = 0
    elif step == 0:
        call(bt, 'SetAtkTargetBuf', AU.set_atk_target_buf, bt, 4 if a.side != 0 else 0, a, a, 1)
        a.or32(0xbc, 1)
        bt.cur_targets = []
        resolve_targets(bt)
        stamp_hit_by(bt, a)
        bt.hook('PlayTargetMagicEffect')
        bt.wait_flags |= 8
        a.or32(0xbc, 2)
        a.set32(rec + 8, s32(a.i32(rec + 8) + 1))


def _chain_copy_hooks(bt: Battle) -> None:
    """The by-value copy of one actor (BTLACT + its two embedded MtxAnmCtrl) — stubbed calls."""
    bt.hook('memcpy')
    for _ in range(2):
        bt.hook('Rectf')
        for _ in range(4):
            bt.hook('vector3')


def action_chain_explosion(bt: Battle, a: Btlact) -> None:
    """BattleClass::ActionChainExprosion fx:90659 (action 0x21, magic special 11 — no retail
    spell uses it).  Step 0: SetPlayAction(a, 0x20) (the Self-Destruct) and step 1 of this
    record.  Step 1: over the actor's own side (party slots < g_ActivePartyCount, or 5..12)
    the first other present actor that is not KO'd (status bit7) and has no pending KO (byte
    +0xe0 bit7) is meant to explode next — **but the original copies that actor by value
    onto the stack and starts action 0x21 on the copy** (+0x46c, SetStartAction / nested
    SetPlayAction, the "in action" bytes): only the BattleClass side effects survive — a
    pending-table entry and sequence number for that slot, and BC+0x6ce8 += 1 when the copy
    was already acting — while the real actor stays idle.  Then ResetAction(a).  The chain
    therefore never propagates (quirk; battle_resolution.md §8.9.8)."""
    bt.hook('MtxAnmCtrl::Initialize')
    bt.hook('MtxAnmCtrl::Initialize')
    rec = _rec(a)
    step = a.i32(rec + 8)
    if step == 1:
        lo, hi = (5, 13) if a.i32(0x14) != 0 else (0, bt.party_count)
        for s in range(lo, hi):
            real = bt.actors.get(s)
            if real is None:
                raise NotImplementedError(f'ActionChainExprosion: no actor in slot {s}')
            _chain_copy_hooks(bt)
            x = Btlact(bytes(real.b))                          # the stack copy
            object.__setattr__(x, 'member', real.member)
            if x.party_slot != a.party_slot and x.present and not x.b[0xb4] & 0x80 and not x.b[0xe0] & 0x80:
                x.set32(0x46c, a.i32(0x46c))
                if x.i32(0x608) < 1:
                    call(bt, 'SetStartAction', SC.set_start_action, bt, x, 0x21)
                else:
                    call(bt, 'SetPlayAction', set_play_action, bt, x, 0x21)
                if x.b[0x504] and not x.b[0x506]:
                    bt.wait_count = s32(bt.wait_count + 1)
                break
        call(bt, 'ResetAction', DE.reset_action, bt, a)
    elif step == 0:
        call(bt, 'SetPlayAction', set_play_action, bt, a, 0x20)
        a.set32(rec + 8, s32(a.i32(rec + 8) + 1))
    bt.hook('MtxAnmCtrl::Release')
    bt.hook('MtxAnmCtrl::Release')


_ACTIONS = {
    0: _act_idle, 1: chr_action_attack, 2: chr_action_magic, 3: _act_defend, 4: _act_row,
    10: chr_action_start, 0xb: chr_action_magic_use, 0xc: chr_action_play_magic_effect,
    0xd: chr_action_protection, 0xe: chr_action_ribra, 0xf: _act_no_effect,
    0x10: chr_action_move_base_pos, 0x11: chr_action_end, 0x12: ene_action_start,
    0x15: ene_action_transform, 0x16: ene_action_return, 0x17: _act_drained,
    0x18: ene_action_dead, 0x19: ene_action_boss_dead, 0x1a: _act_rewards,
    0x1b: ene_action_zanntetu_dead, 0x1d: ene_action_swap, 0x20: action_my_explosion,
    0x21: action_chain_explosion,
}


# -------------------------------------------------- targeting and reactions ---

def check_enemy_position(bt: Battle) -> None:
    """BattleClass::CheckEnemyPosition fx:72466 — monster rows from the screen: a
    living monster is in the **back row** (+0xa0 = 1) when another living monster
    stands further right (right edge x + w/2, w = model +0xb0) and their vertical
    extents overlap (tops y − h/2, h = the *first* monster's model +0xb4 used for
    both bands, 1-pixel margin); otherwise front row.  Runs at every party command
    start and every BSC ACTION.  Rows halve physical damage and weight random
    targeting (3 front / 2 back)."""
    for k in range(5, 13):
        x = bt.actors.get(k)
        if x is None or not x.present or x.b[0xb4] & 0xc0:
            continue
        x.set32(0xa0, 0)
        wx, hx = x.obj_box if x.obj_box is not None else (0.0, 0.0)
        top = _f32(_f32(float(x.i32(0x640))) - _f32(hx * 0.5))
        xr = _i(_f32(_f32(wx * 0.5) + _f32(float(x.i32(0x63c)))))
        for j in range(5, 13):
            if j == k:
                continue
            y = bt.actors.get(j)
            if y is None or not y.present or y.b[0xb4] & 0xc0:
                continue
            wy, hy = y.obj_box if y.obj_box is not None else (0.0, 0.0)
            ytop = _f32(_f32(float(y.i32(0x640))) - _f32(hy * 0.5))
            yr = _i(_f32(_f32(wy * 0.5) + _f32(float(y.i32(0x63c)))))
            if (xr < yr and _i(ytop) < _i(_f32(_f32(hx + _f32(float(_i(top)))) - 1.0))
                    and _i(top) < _i(_f32(_f32(hx + _f32(float(_i(ytop)))) - 1.0))):
                x.set32(0xa0, 1)
                break


def check_protect(bt: Battle, a: Btlact, t: Btlact) -> int:
    """BattleClass::CheckProtect fx:85325 — **Cover**.  Only a monster's physical
    swing (ChrActionAttack, not a backup swing) at a party member in critical HP
    (state bit29, HP ≤ max/8) who is not KO/Stone/off-field can be covered.  Each
    other party member (slots 0..party−1, in order) that is present, not the
    attacker or the target, has no status 0x1ef0 and no state 0xc02, rolls
    ``Rand(100) < member+0x140`` (its Cover %); an ally already in the target list
    is skipped *after* its roll; the first success is kept and later successes
    replace it only with more HP.  The coverer goes to BC+0x7f80[0] (the
    alternates list is cleared first) and the count BC+0x7f78; returns 1 if any."""
    bt.alt_targets = []
    bt.cover_count = 0
    if not (t.state >> 29 & 1 and a.side != 0 and t.side == 0):
        return 0
    if t.status & 0xc0 or t.state & 0xc00 or bt.party_count <= 0:
        return 0
    for k in range(bt.party_count):
        x = bt.actors.get(k)
        if (x is None or not x.present or x.party_slot == a.party_slot or x.party_slot == t.party_slot
                or x.get(0xb4, 'u16') & 0x1ef0 or x.get(0xb8, 'u16') & 0xc02 or x.member is None):
            continue
        if not bt.rand(100) < x.member.i32(0x140):
            continue
        if any(y is x for y in bt.targets):
            continue
        c = _alt(bt, 0)
        if c is None:
            _set_alt(bt, 0, x)
            bt.cover_count = s32(bt.cover_count + 1)
        elif c.hp < x.hp:
            _set_alt(bt, 0, x)
    return int(bt.cover_count > 0)


def check_refrec(bt: Battle, a: Btlact, t: Btlact) -> int:
    """BattleClass::CheckRefrec fx:83826 — **Reflect**.  A spell with flags bit0
    (reflectable) cast by an actor without state bit12 at a target with Reflect
    (state bit5) that is not KO/Stone bounces: SetRandomTarget draws one actor from
    the side *opposite the reflecting target* (party → a random monster, monster
    → a random party member — so a party Cure on a reflecting ally lands on a
    monster), with the last SetAtkTargetBuf mask (plus the spell's KO/Stone bits
    for status-removal spells); the draw goes to BC+0x7f80[i] of the target's
    index and the target gets result bit2.  No candidate → no bounce (0)."""
    m = mgc(bt, a.i32(0x46c))
    if a.state >> 12 & 1 or not m.get(0x42, 'u16') & 1 or not t.state >> 5 & 1 or t.b[0xb4] & 0xc0:
        return 0
    mask = bt.target_mask
    if m.b[0x3e] == 2:
        v = m.get(0x40, 'u16') >> 5
        mask |= (v & 2) | (v & 4)
    if t.side == 0:
        call(bt, 'SetRandomTarget', AU.set_random_target, bt, 1, mask)
    elif t.side == 1:
        call(bt, 'SetRandomTarget', AU.set_random_target, bt, 0, mask)
    ret = 0
    if len(bt.cur_targets) > 0 and len(bt.targets) > 0:
        for i, x in enumerate(bt.targets):
            if x.party_slot == t.party_slot:
                _set_alt(bt, i, bt.cur_targets[0])
                x.or32(0xbc, 4)
                ret = 1
                break
    bt.cur_targets = []
    return ret


def set_magic_target(bt: Battle, a: Btlact, m: Magic) -> None:
    """BattleClass::SetMagicTarget fx:87123.  **Runic** first: a spell (+0x468 = 1)
    with flags bit9 is drawn to the first actor (slot order) with state bit28 that
    is present, not KO/Stone and on the field — it becomes the only target (target
    and resolved lists rebuilt, alternates and Cover count cleared, mask 0), gets
    result 0x809 and act bit20.  Otherwise SetAtkTargetBuf with the pass's mode and
    chosen target and mask: bit0 when the mode is on the caster's own side (no
    random fallback), status-removal spells (status mode 2) add their Stone/KO
    bits (magic +0x40 bits 6/7 → mask bits 1/2) unless a party caster targets
    monsters."""
    p = a.i32(0x41c)
    mode = a.i32(0x434 + 4 * p)
    if a.i32(0x468) == 1 and m.get(0x42, 'u16') >> 9 & 1:
        for k in range(13):
            x = bt.actors.get(k)
            if (x is not None and x.state >> 28 & 1 and x.present and not (x.status & 0xc0)
                    and not (x.state & 0x20400)):
                bt.cur_targets = []
                bt.alt_targets = []
                bt.targets = []
                bt.cover_count = 0
                call(bt, 'SetTarget', AU._set_target, bt, x, 0)
                n = len(bt.cur_targets)
                bt.target_mask = 0
                bt.targets = list(bt.cur_targets)
                bt.cur_targets = []
                bt.hook('EffectPlay')
                x.or32(0xbc, 0x809)
                x.or32(0xc0, 0x100000)
                del n
                return
    side = a.side
    if m.b[0x3e] == 2:
        if side != 0 or mode < 4:
            mask = (m.get(0x40, 'u16') >> 5) & 6
            if side == 0 and mode < 4:
                mask |= 1
            else:
                mask |= int(side == 1 and mode > 3)
        else:
            mask = 0
    else:
        mask = 0
        if side == 0 and mode < 4:
            mask |= 1
        else:
            mask |= int(side == 1 and mode > 3)
    call(bt, 'SetAtkTargetBuf', AU.set_atk_target_buf, bt, mode, a, a.ptr(bt, 0x448 + 8 * p), mask)


def set_magic_hit(bt: Battle, a: Btlact) -> None:
    """BattleClass::SetMagicHit fx:84604 — per target: IsMagicHit; a miss → result
    bit1; a hit that CheckRefrec bounces → the bounce destination rolls
    IsMagicHit(reflected = True) (sure-hit rules minus the Reflect exemption) and
    gets bit0 or bit1 (bits 1/2 cleared first) — the destination is never checked
    for Reflect again, so a spell bounces at most once; an unreflected hit → bit0."""
    i = 0
    while i < len(bt.targets):
        t = bt.targets[i]
        if not call(bt, 'IsMagicHit', MG.is_magic_hit, bt, a, t, False) & 1:
            t.or32(0xbc, 2)
        elif call(bt, 'CheckRefrec', check_refrec, bt, a, t) & 1:
            d = _alt(bt, i)
            if call(bt, 'IsMagicHit', MG.is_magic_hit, bt, a, d, True) & 1:
                d.or32(0xbc, 1)
            else:
                d.set32(0xbc, (d.result & 0xfffffff9) | 2)
        else:
            t.or32(0xbc, 1)
        i += 1


def set_target_magic_damage(bt: Battle, a: Btlact) -> None:
    """BattleClass::SetTargetMagicDamage fx:84685 — SetMagicDamage on every hit
    target (the bounce destination for reflected ones), then the resolved list
    with alternates and the hit-by stamps."""
    if len(bt.targets) < 1:
        bt.cur_targets = []
        return
    i = 0
    while i < len(bt.targets):
        x = deref(bt.targets[i], 'SetTargetMagicDamage: NULL target')
        if x.result >> 2 & 1:
            x = _alt(bt, i)
        if deref(x, 'SetTargetMagicDamage: NULL alternate').result & 1:
            call(bt, 'SetMagicDamage', MG.set_magic_damage, bt, a, x)
        i += 1
    resolve_targets(bt)
    stamp_hit_by(bt, a)


def calc_activate_param(bt: Battle, wait: bool) -> None:
    """BattleClass::CalcActivateParam fx:86138 — a spell that changes the battle
    field (BC+0x7db8 = magic id, set by SetMagicDamage): field element mask
    (magic +0x3d) → BC+0x154, percent (+0x2a) → BC+0x158, duration (+0x2c)
    ·time_unit·16 → BC+0x15c; the background flashes per element (bg_dirty);
    BC+0x7db8 = 0."""
    mid = bt.field_magic
    if mid < 1:
        return
    m = mgc(bt, mid)
    bt.field_element = m.b[0x3d]
    bt.field_element_pct = m.get(0x2a, 'i16')
    bt.field_element_turns = s32(m.get(0x2c, 'i16') * bt.time_unit * 0x10)
    for k in range(8):
        if bt.field_element >> k & 1:
            bt.hook('GetTexture')
            bt.bg_dirty = 1
    if wait:
        _wait(bt, 10)
    bt.field_magic = 0


def check_counter(bt: Battle) -> int:
    """BattleClass::CheckCounter fx:70592 — the reaction pass (every scheduler pass,
    before CheckBattleEnd).  See battle_resolution.md §8.9.4.

    Finished counters are reset first (result bit24 → damage rate 100).  Then each
    actor (slots 0..12) that was hit or missed in the last damage phase (result
    bit23, set by DamageActionExec unless BC+0x7df0 bit0/bit1) loses bit23 and —
    unless a counter already started this pass — if it can act (no Stone/KO/
    Sleep/Paralysis 0x1cc0, not Berserk-without-status-lock, not Stop-without-lock)
    and its last attacker +0x4f0 is on the other side:

    * its bank-0 **counter hook** (hook 1) is started; the script runs at once
      (result bit24, BC+0x7df0 |= 0x201); if it yields (an ACTION) the pass ends;
    * no hook: a **party member** that was hit physically this phase (+0x1a4
      bit0) rolls ``Rand(100) < member+0x13c`` (Counter %); the attacker must be
      alive; → an Attack (command 1, one pass) on the attacker at 50 % damage,
      result bit24, BC+0x7df0 |= 0x201 (no hit-by stamps, no counter of the
      counter), message "Counter" (0x13a); the pass ends.

    Every visited actor's +0x1a4 hit flags are cleared (the first to counter keeps
    them, and the slots after it are visited next pass); at the end bits 0/9 of
    BC+0x7df0 are cleared.  Returns 1 when a counter started."""
    bt.flags_7df0 &= 0xfffffffe
    for k in range(13):
        x = bt.actors.get(k)
        if x is not None and x.present and x.result >> 24 & 1:
            x.set32(0xa8, 100)
            x.set32(0xbc, x.result & 0xfeffffff)
    for k in range(13):
        x = bt.actors.get(k)
        if x is None:
            continue
        if x.present and x.result >> 23 & 1:
            x.set32(0xbc, x.result & 0xff7fffff)
            if not bt.flags_7df0 & 1:
                st, sa = x.status, x.state
                if (not (st & 0x1cc0) and not (int(not (sa & 0x10000)) & (st >> 9) & 1)
                        and (sa & 0x10002) != 2):
                    att = x.hit_by
                    if att is not None and x.side != att.side:
                        ok = call(bt, 'StartBattleScript',
                                  lambda: SC.start_battle_script(bt, 0, x, 1, x.i32(0x18))[0])
                        if not ok & 1:
                            if (x.side == 0 and x.b[0x1a4] & 1 and x.member.i32(0x13c) > 0
                                    and bt.rand(100) < x.member.i32(0x13c)
                                    and x.hit_by is not None and not x.hit_by.b[0xb4] & 0xc0):
                                t = x.hit_by
                                x.set_ptr(0x448, t)
                                bt.flags_7df0 |= 0x201
                                x.set32(0x434, 4 if t.side == 1 else 0)
                                x.set32(0x418, 1)
                                x.set32(0x41c, 0)
                                x.set32(0x420, 1)
                                x.or32(0xbc, 0x1000000)
                                x.set32(0x468, 0)
                                x.set32(0xa8, 0x32)
                                call(bt, 'SetStartAction', SC.set_start_action, bt, x, 10)
                                _message(bt, 0x13a)
                                bt.msg_timer = -1
                                bt.msg_icon = -1
                                return 1
                        else:
                            x.or32(0xbc, 0x1000000)
                            bt.flags_7df0 |= 0x201
                            if call(bt, 'BattleScriptExec', battle_script_exec, bt) & 1:
                                return 1
        x.set32(0x1a4, 0)
    for k in range(13):
        x = bt.actors.get(k)
        if x is not None and x.present:
            x.set32(0x1a4, 0)
    bt.flags_7df0 &= 0xfffffdfe
    return 0


# ------------------------------------------------------ battle-script glue ---

def _frame(bt: Battle):
    return bt.frames[bt.script_top]


def bsc_set_target(bt: Battle, mode: int) -> int:
    """BattleClass::BSC_SetTarget fx:91680 (TARGET op and ACTION defaults): target
    mode ``mode`` for the frame's selected actor — 0..12 as SetAtkTargetBuf with
    the actor's chosen target of the pass; 0xfa the last attacker, 0xfb the
    actor's own mode, 0xfc/0xff itself, 0xfd its BSC target +0x618 (these four
    become mode 0/4 by that actor's side).  The resolved list = the targets; the
    frame keeps the mode (+0x24) and the first target's slot (+0x28, −1)."""
    fr = _frame(bt)
    sel = fr['sel']
    if not 0 <= sel <= 12:
        return 0
    a = bt.actors[sel]
    p = a.i32(0x41c)
    chosen = a.ptr(bt, 0x448 + 8 * p)
    if mode == 0xfa:
        chosen = deref(a.hit_by, 'BSC_SetTarget 0xfa: no last attacker (+0x4f0)')
        mode = int(chosen.side != 0) << 2
    elif mode == 0xfb:
        mode = a.i32(0x434 + 4 * p)
    elif mode in (0xfc, 0xff):
        chosen = a
        mode = int(a.side != 0) << 2
    elif mode == 0xfd:
        chosen = deref(a.ptr(bt, 0x618), 'BSC_SetTarget 0xfd: no BSC target (+0x618)')
        mode = int(chosen.side != 0) << 2
    elif mode == 0xfe:
        # the saved list (BC+0x6d78 count / +0x6d80) becomes both the target and the
        # resolved list; alternates cleared; the frame's TARGET mode / slot are untouched
        bt.targets = list(bt.saved_targets)
        bt.cur_targets = list(bt.saved_targets)
        bt.alt_targets = []
        return 1
    call(bt, 'SetAtkTargetBuf', AU.set_atk_target_buf, bt, mode, a, chosen, 0)
    _copy_targets(bt)
    fr['tmode'] = mode
    fr['tslot'] = bt.cur_targets[0].party_slot if bt.cur_targets and bt.cur_targets[0] is not None else -1
    return 1


def bsc_set_action(bt: Battle, typ: int, ident: int) -> int:
    """BattleClass::BSC_SetAction fx:90960 — the BSC ``ACTION`` op (0 command
    ability, 1 magic, 2 item, 3 none): returns 1 (the script yields until the
    action ends) or 0 (typ 3, no valid selected actor, a KO'd monster).

    Target: the frame's TARGET mode if one was set, else a default from the
    action's target class (2 = the actor's own side, 8 = the other side, anything
    else a single opponent — which, for a monster with no TARGET op, leaves the
    actor's own +0x434 mode (normally 0: a random party member) in charge).
    The chosen target goes to +0x618; state bits 13–15 and several act bits are
    cleared and BC+0x81c8 (ATTACK_MODS status) is re-applied.  A monster starts
    EneActionStart (0x12) with play action 2 (magic/item) or the command's play
    action (BC+0x81c4); a script-driven party member runs SetPlayAction.  Both
    finish with CheckEnemyPosition."""
    fr = _frame(bt)
    sel = fr['sel']
    if typ == 3 or not 0 <= sel <= 12:
        return 0
    a = bt.actors[sel]
    side = a.side
    if side != 0 and a.b[0xb4] & 0x80:
        return 0
    p = a.i32(0x41c)
    if fr['tmode'] == -1:
        cls = None
        if typ == 2:
            it = bt.item(ident)
            cls = it.b[0x1f] if it is not None else 0
        elif typ == 1:
            cls = mgc(bt, ident).b[0x44]
        elif typ == 0:
            cls = bt.command(ident).b[0x1c]
        if cls == 2:
            mode = 1 if side == 0 else 5
        elif cls == 8:
            mode = 5 if side == 0 else 1
        else:
            mode = 4 if side == 0 else 0
        call(bt, 'BSC_SetTarget', bsc_set_target, bt, mode)
        chosen = a.ptr(bt, 0x448 + 8 * p)
    else:
        s = fr['tslot']
        a.set32(0x434 + 4 * p, fr['tmode'])
        chosen = bt.actors.get(s) if s >= 0 else None
        a.set_ptr(0x448 + 8 * p, chosen)
    a.set_ptr(0x618, chosen)
    a.set32(0xb8, a.state & 0xffff1fff)
    a.set32(0xc0, a.act & 0xfffb071f)
    from . import script_attack as SA
    call(bt, 'BSC_SetAttackStatus', SA.bsc_set_attack_status, a, bt.bsc_x81c8)
    if side != 0:
        if typ == 2 or typ == 1:
            a.set32(0x46c, ident)
            a.set32(0x468, typ)
            bt.play_action = 2
        elif typ == 0:
            a.set32(0x418, ident)
            a.set32(0x468, 0)
            c = bt.command(ident)
            bt.play_action = c.b[0x26]
            if c.get(0x24, 'u16') >> 12 & 1:
                a.or32(0xc0, 0x800)
            if c.get(0x24, 'u16') >> 13 & 1:
                a.or32(0xc0, 0x1000)
        else:
            call(bt, 'CheckEnemyPosition', check_enemy_position, bt)
            return 1
        call(bt, 'SetStartAction', SC.set_start_action, bt, a, 0x12)
    else:
        if typ in (1, 2):
            a.set32(0x46c, ident)
            a.set32(0x468, typ)
            a.set32(0x424 + 4 * p, ident)
            pa = 2
        elif typ == 0:
            a.set32(0x418, ident)
            a.set32(0x468, 0)
            pa = bt.command(ident).b[0x26]
        else:
            call(bt, 'CheckEnemyPosition', check_enemy_position, bt)
            return 1
        call(bt, 'SetPlayAction', set_play_action, bt, a, pa)
    call(bt, 'CheckEnemyPosition', check_enemy_position, bt)
    return 1


def battle_script_exec(bt: Battle) -> int:
    """BattleClass::BattleScriptExec fx:68793 — the whole op set: ``ffd.battle.bsc_exec``."""
    from .bsc_exec import battle_script_exec as _exec
    return _exec(bt)


def set_enemy_transform_status(bt: Battle, a: Btlact, start: bool) -> None:
    """BattleClass::SetEnemyTransformStatus fx:80228 — a monster whose Mini/Toad
    changed (result bit14, from ReflectionDamageOne) changes model (status lock
    state bit16 → model 0x42, Toad 0x52, Mini 0x53, else its own) and plays the
    transform action 0x15 (SetStartAction when its stack depth is < 1, else
    nested), starting at step 0 (``start``) or 100; result bit14 cleared."""
    if not a.present or a.side != 1 or not a.result >> 14 & 1:
        return
    bt.hook('SetBtlEnemyModel')
    if a.i32(0x608) < 1:
        call(bt, 'SetStartAction', SC.set_start_action, bt, a, 0x15)
    else:
        call(bt, 'SetPlayAction', set_play_action, bt, a, 0x15)
    a.set32(_rec(a) + 8, 0 if start else 100)
    a.set32(0xbc, a.result & 0xffffbfff)


def set_player_transform(bt: Battle, a: Btlact) -> None:
    """BattleClass::SetPlayerTransform fx:80145 — a party member's Mini/Toad model
    swap (presentation) and result bit14 cleared."""
    if a.present and a.side == 0 and a.result >> 14 & 1:
        bt.hook('SoundCtrlClass::ReserveSE2')
        bt.hook('SetBtlPlayerModel')
        a.set32(0xbc, a.result & 0xffffbfff)
