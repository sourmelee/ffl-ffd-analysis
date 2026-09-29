"""Escape / Run, the encounter-start roll and the battle-frame gate.

Reference model of the original Android routines (``fx:N`` = line of the
decompile; spec ``docs/formats/battle_resolution.md`` §8.10):

* ``InitBtlStatus`` fx:78545 — at battle start: the preemptive / sneak-attack /
  back-attack roll and the escape hold time ``BC+0x7e88``;
* ``CheckEscape`` fx:63903, ``IsEscapeOK`` fx:67562, ``IsChrAction`` fx:67666 —
  the hold-to-run button, evaluated once per frame *before* the scheduler;
* ``IsBtlWait`` fx (``BattleClass::IsBtlWait``) — the presentation-wait gate that
  keeps ``BattleScadule`` from running while a wait flag's condition holds;
* ``BattleScaduleEscape`` fx:72139 — battle phase 5 (the party runs off, fade,
  leave the battle).

``battle_frame`` composes them the way ``BattleMain`` does (fx:63020):
``CheckEscape`` → (0) ``IsBtlWait`` → (0) ``BattleScadule``.

Escaping in FFD is **not a chance roll**: holding the Escape button fills a
counter once per frame while the battle is idle; the party escapes when it reaches
``BC+0x7e88`` = time_unit × clamp(256·avg enemy level / avg party level, 64, 512)
/ 256 frames.  The command ``Flee`` (command 29, bank-1 script 829) escapes at once
(unless the battle forbids it), and a battle script can end the battle as an
escape with op ``F2``.  Nothing is awarded for an escape (phase 5 skips the
victory phase: no EXP / gil / AP / items, and no after-battle HP/MP recovery).

Presentation calls (wait poses, run-off movement, sound, messages) are recorded as
hooks; their positions / timings are not gameplay.
"""

from __future__ import annotations

from .actor import Battle, call
from .cint import cdiv, s32
from . import auto as AU

_f32, _i = AU._f32, AU._i

#: Status bits that make a party member unable to act for escape purposes:
#: Stone, KO, Berserk, Confuse, Sleep, Paralyze (status word +0xb4).
ESCAPE_BLOCK_STATUS = 0x1ec0
#: State bits "off the field" (Jump etc., +0xb8 bits 10 and 17).
OFF_FIELD_STATE = 0x20400
#: Run-off x coordinate (BattleScaduleEscape): party sprites move to x = 680.
RUN_X = 680.0


# ------------------------------------------------------------ battle start ---

def init_btl_status(bt: Battle) -> None:
    """BattleClass::InitBtlStatus fx:78545 — the encounter-start roll and the
    escape hold time.

    avg_e = mean level (+0x28) of the present monsters (slots 5..12; 0 if none),
    avg_p = mean level of the present party slots 0..party_count-1 (KO counts),
    both floored at 1 (C integer division).

    Roll — only when no present monster has a non-zero ``+0xa4`` (boss classes /
    special flags) and no initiative bit (BC+0x7de8 & 0xf) is set yet:
      thr = max(0xe1, (avg_p − avg_e)/4 + 0xef)       (division toward 0)
      r = Rand(256): r < thr → preemptive (bit0) iff r ≥ 0xe0, else nothing;
      r ≥ thr → r2 = Rand(256): r2 < 0xbf → sneak attack (bit1), else back
      attack (bit2); then every present party member whose MEMBER_STATUS
      modifier (+0x158 for bit1, +0x15c for bit2) is > 0 rolls Rand(100) <
      modifier — the first success cancels the ambush (stop rolling).
    Escape hold time BC+0x7e88 = time_unit · clamp((avg_e<<8)/avg_p, 64, 512) / 256
    (toward 0)."""
    ac = bt.actors
    lv_e = n_e = 0
    special = False
    for s in range(5, 13):
        x = ac.get(s)
        if x is not None and x.present:
            n_e += 1
            lv_e = s32(lv_e + x.i32(0x28))
            special = special or x.i32(0xa4) != 0
    avg_e = cdiv(lv_e, n_e) if n_e else lv_e
    avg_e = max(avg_e, 1)
    lv_p = n_p = 0
    for s in range(max(0, bt.party_count)):
        x = ac.get(s)
        if x is not None and x.present:
            n_p += 1
            lv_p = s32(lv_p + x.i32(0x28))
    avg_p = (cdiv(lv_p, n_p) if n_p > 0 else lv_p) if bt.party_count >= 1 else 0
    avg_p = max(avg_p, 1)
    if not special and (bt.start_flags & 0xf) == 0:
        thr = max(0xe1, cdiv(s32(avg_p - avg_e), 4) + 0xef)
        r = bt.rand(0x100)
        if r < thr:
            if r > 0xdf:
                bt.start_flags |= 1
        else:
            if bt.rand(0x100) < 0xbf:
                bit, off = 2, 0x158
            else:
                bit, off = 4, 0x15c
            bt.start_flags |= bit
            for s in range(max(0, bt.party_count)):
                x = ac.get(s)
                if x is None or not x.present:
                    continue
                v = x.member.i32(off) if x.member is not None else 0
                if v > 0 and bt.rand(100) < v:
                    bt.start_flags &= ~bit
                    break
    ratio = cdiv(s32(avg_e << 8), avg_p)
    ratio = min(max(0x40, ratio), 0x200)
    bt.escape_frames = cdiv(s32(bt.time_unit * ratio), 256)


def start_initiative(bt: Battle) -> None:
    """The caller's follow-up (battle init, fx:62832 / fx:62869): on a sneak or back
    attack (start_flags & 6) BC+0x7e80 = the monster count — **no escape until the
    monsters have taken that many turns** (each monster turn popped from the ready
    queue decrements it; ``StartBattleMenu`` zeroes it, so the first player command
    menu also lifts the block) — and the battle starts in phase 0 (start message)
    when any of bits 0..2 is set, else phase 1."""
    if bt.start_flags & 6:
        bt.enemy_turns = bt.enemy_count
    bt.phase = int((bt.start_flags & 7) == 0)


# ------------------------------------------------------------- escape gate ---

def _can_run(x) -> bool:
    return (x is not None and x.present and (x.status & ESCAPE_BLOCK_STATUS) == 0
            and not x.state >> 1 & 1)


def _live_off(bt: Battle):
    live = off = 0
    for s in range(max(0, bt.party_count)):
        x = bt.actors.get(s)
        if _can_run(x):
            live += 1
            if x.state & OFF_FIELD_STATE:
                off += 1
    return live, off


def is_escape_ok(bt: Battle) -> int:
    """BattleClass::IsEscapeOK fx:67562 — 1 unless the battle forbids escaping
    (BC+0x7de8 bit4) or no party member can run: able = present, none of Stone /
    KO / Berserk / Confuse / Sleep / Paralyze (status & 0x1ec0), not Stopped
    (state bit1), and at least one of them on the field (not state bits 10/17)."""
    if bt.start_flags >> 4 & 1 or bt.party_count < 1:
        return 0
    live, off = _live_off(bt)
    return int(live != off)


def is_chr_action(bt: Battle) -> int:
    """BattleClass::IsChrAction fx:67666 — 1 while anything is in flight: the
    commit step pending (BC+0x7db0), the BSC display byte (BC+0x7db2), a live
    sequence number (BC+0x8130 ≥ 0; > 0 when the battle has a formation script,
    whose monitor frame holds number 0), or an actor in the pending table with its
    acting byte (+0x504) set."""
    if bt.dmg_phase or bt.script_display:
        return 1
    if bt.formation_script < 1:
        if bt.seq >= 0:
            return 1
    elif bt.seq > 0:
        return 1
    for s in bt.pending:
        if s >= 0:
            x = bt.actors.get(s)
            if x is not None and x.b[0x504]:
                return 1
    return 0


def _wait_poses(bt: Battle) -> None:
    for s in range(max(0, bt.party_count)):
        x = bt.actors.get(s)
        if x is not None and x.present and not x.b[0x504] and not x.status & 0xc0:
            bt.hook('SetChrWaitAnim')


def _cant_escape(bt: Battle, cf: int) -> None:
    """"Can't escape!" (system message 0xff), once per hold (bit1), no timer."""
    if bt.msg_on or cf >> 1 & 1:
        return
    bt.control_flags = cf | 2
    bt.hook('GameClass::GetSystemMessage', 0xff)          # "Can't escape!"
    bt.msg_on = 1
    bt.hook('__strcpy_chk')
    bt.msg_timer = -1
    bt.msg_icon = -1


def check_escape(bt: Battle) -> int:
    """BattleClass::CheckEscape fx:63903 — the Escape button, once per frame in
    battle phase 2.  Returns 1 only on the frame the button is let go (that
    frame's scheduler pass is skipped).

    ``bt.escape_held`` is the button's pressed byte (UI); a bottom message
    (BC+0x7d78) counts as released.  Released: nothing if not running (BC+0x7dec
    bit0); else clear bits 0/1 (and the failure message if bit1), clear the
    button byte, wait poses → 1.  Pressed, first frame: counter BC+0x7e84 = 0,
    bit0 on, run poses → 0.  Pressed while running: nothing while anything is in
    flight (IsChrAction); no runnable member / escape forbidden → "Can't escape!";
    otherwise the count pauses (no increment) while monsters still owe ambush turns
    (BC+0x7e80 > 0), the formation script runs (BC+0x7df0 bit2), or — in wait
    mode (config GameClass+0x1a14c = 0) — a menu is up (BC+0x7c4c, or battle
    menu open with depth > 1); then IsEscapeOK → counter + 1, and when it reaches
    BC+0x7e88 → phase 5 (step and timers 0)."""
    if bt.phase != 2:
        return 0
    if not bt.escape_held or bt.bottom_msg:
        cf = bt.control_flags
        if not cf & 1:
            return 0
        if cf >> 1 & 1:
            bt.msg_on = 0
        bt.control_flags = cf & ~3
        bt.escape_held = 0
        _wait_poses(bt)
        return 1
    cf = bt.control_flags
    if not cf & 1:
        bt.escape_count = 0
        bt.control_flags = cf | 1
        if bt.party_count < 1:
            return 0
        _wait_poses(bt)
        return 0
    if call(bt, 'IsChrAction', is_chr_action, bt) & 1:
        return 0
    if not bt.start_flags >> 4 & 1 and bt.party_count >= 1:
        live, off = _live_off(bt)
        if live != off:
            if bt.enemy_turns > 0 or bt.flags_7df0 >> 2 & 1:
                return 0
            if bt.cfg_active == 0:
                if bt.menu_busy or (bt.wait_mode and bt.menu_depth > 1):
                    return 0
            if call(bt, 'IsEscapeOK', is_escape_ok, bt) & 1:
                bt.escape_count = s32(bt.escape_count + 1)
                if bt.escape_count < bt.escape_frames:
                    return 0
                bt.phase_timer = bt.phase_timer2 = 0
                bt.phase, bt.phase_step = 5, 0
                return 0
    _cant_escape(bt, cf)
    return 0


# --------------------------------------------------------- presentation gate ---

def is_btl_wait(bt: Battle) -> int:
    """BattleClass::IsBtlWait — 1 while a presentation wait is pending; each
    BC+0x7df4 bit is cleared once its condition is over (all checked every call):
    bit0 result window (BC+0x38; touch / key with the BC+0x40 counter run out),
    bit1 wait timer (BC+0x7df8 frames, counted down here), bit2 sprites moving,
    bit3 effects playing, bit4 / bit5 screen effects BC+0x50 / BC+0xa8 active
    (mode byte & 0x11), bit8 top message with a timer (BC+0x7c6c and BC+0x7d70 ≠
    −1), bit9 bottom message (BC+0x7d78 and not BC+0x7d79), bit10 BC+0x20.
    The UI inputs (touch, keys) and the sprite / effect managers are hooks that
    report "idle" (the oracle's stubs)."""
    ret = 0
    if bt.wait_flags & 1 and bt.result_wait:
        # touch / key input (UI): ``bt.touch`` (the oracle's input is always "nothing
        # pressed"; the Battle Sandbox taps).  A tap once the counter BC+0x40 has run out
        # closes the window (SE 1, BC+0x38 = 0, wait bit0 off).
        bt.hook('GetTouchInfo')
        touched = bool(bt.touch)
        if bt.result_wait_mode & 1:
            bt.hook('GetTouchInfo')
            if not touched:
                bt.hook('GameClass::KeyRepeat')
        if touched and bt.result_wait_timer < 1:
            bt.hook('SoundCtrlClass::ReserveSE', 1)
            bt.result_wait = 0
            bt.wait_flags &= ~1
        else:
            ret = 1
            bt.result_wait_timer = s32(bt.result_wait_timer - 1)
    if bt.wait_flags >> 1 & 1:
        if bt.wait_time < 1:
            bt.wait_flags &= ~2
        else:
            ret = 1
            bt.wait_time -= 1
    if bt.wait_flags >> 2 & 1:
        bt.hook('GetObjManager')
        bt.hook('MtxObjManager::IsObjMoving')
        bt.wait_flags &= ~4
    if bt.wait_flags >> 3 & 1:
        bt.hook('GetEfcManager')
        bt.hook('MtxEfcManager::IsPlaying')
        bt.wait_flags &= ~8
    if bt.wait_flags >> 4 & 1:
        if bt.screen_fx1 & 0x11:
            ret = 1
        else:
            bt.wait_flags &= ~0x10
    if bt.wait_flags >> 5 & 1:
        if bt.screen_fx2 & 0x11:
            ret = 1
        else:
            bt.wait_flags &= ~0x20
    if bt.wait_flags >> 8 & 1:
        if not bt.msg_on or bt.msg_timer == -1:
            bt.wait_flags &= ~0x100
        else:
            ret = 1
    if bt.wait_flags >> 9 & 1:
        if not bt.bottom_msg or bt.bottom_msg2:
            bt.wait_flags &= ~0x200
        else:
            ret = 1
    if bt.wait_flags >> 10 & 1:
        if not bt.bg_dirty:
            bt.wait_flags &= ~0x400
        else:
            ret = 1
    return ret


# ------------------------------------------------------------------ phase 5 ---

def _fade_out(bt: Battle) -> None:
    """Screen effect BC+0xa8: fade to black over 15 frames (mode 3)."""
    bt.fx2_ac = bt.fx2_b0 = bt.fx2_b8 = 0xff                  # BC+0xac..+0xc0 parameters
    bt.fx2_b4 = 0
    bt.fx2_bc = bt.fx2_c0 = 0xf                                # 15 frames
    bt.screen_fx2 = (bt.screen_fx2 & ~0xf) | 3
    bt.wait_flags |= 0x20


def battle_scadule_escape(bt: Battle) -> None:
    """BattleClass::BattleScaduleEscape fx:72139 — battle phase 5, by step BC+0x6e00:

    0  menu flag off, **escaped bit (BC+0x7dec bit10)**, EndBattleMenu; every present
       party member not KO / Stone: SetChrStatusNoDisp and the run-off (unless state
       bit10): sprite x → 680 (snap when within 12, else a move of |dx|/12 frames
       and the run animation 0xd); wait for sprites (BC+0x7df4 |= 4); the escape
       sound unless BC+0x7de8 bit6 (the Flee script sets it); → 1
    1  fade out (unless BC+0x7dec bit11: the Flee script already faded); → 2
    2  top message off; BC+0x6dec = 4 → ``EndBattle`` next frame (no rewards)."""
    step = bt.phase_step
    if step == 2:
        bt.msg_on = 0
        bt.main_state = 4
        return
    if step == 1:
        if not bt.control_flags >> 11 & 1:
            _fade_out(bt)
        bt.phase_step = 2
        return
    if step != 0:
        return
    bt.menu_busy = 0
    bt.control_flags |= 0x400
    bt.hook('EndBattleMenu')
    for s in range(max(0, bt.party_count)):
        x = bt.actors.get(s)
        if x is None or not x.present or x.status & 0xc0:
            continue
        bt.hook('SetChrStatusNoDisp')
        p = x.obj_pos
        if p is None:
            continue
        y = p[1]
        dx = _i(_f32(p[2] - RUN_X))
        if (dx != 0 or _i(p[3]) != _i(y)) and not x.state >> 10 & 1:
            ad = abs(dx) if dx != -0x80000000 else dx
            if ad < 12:
                p[3] = _f32(float(_i(y)))
                p[2] = RUN_X
            else:
                bt.hook('MtxObjCtrl::SetMove')
                bt.hook('MtxAnmCtrl::SetAnimeID')
    bt.wait_flags |= 4
    if not bt.start_flags >> 6 & 1:
        bt.hook('SoundCtrlClass::ReserveSE')
    bt.phase_step = s32(bt.phase_step + 1)


# ---------------------------------------------------------------- the frame ---

def battle_frame(bt: Battle) -> None:
    """The gameplay part of ``BattleMain`` state 2 (fx:63020): CheckEscape, then —
    unless it returned 1 — IsBtlWait, then — unless waiting — BattleScadule.
    (BattleMain also restores wait poses after a hit effect and opens the next
    command menu from the menu queue; those are outside this model.)"""
    from . import scheduler as SC
    if call(bt, 'CheckEscape', check_escape, bt) & 1:
        return
    if call(bt, 'IsBtlWait', is_btl_wait, bt) & 1:
        return
    call(bt, 'BattleScadule', SC.battle_scadule, bt)
