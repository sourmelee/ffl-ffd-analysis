"""The end phases — ``BattleScaduleWin`` (3), ``Lose`` (4), ``End`` (6), ``Telepo`` (7).

Reference model of the original Android routine (fx:71585; spec
``docs/formats/battle_resolution.md`` §8.17).  A per-frame state machine in
BC+0x6e00 (``phase_step``), with the member index BC+0x6e04 (``phase_timer``) and the
learned-list index BC+0x6e08 (``phase_timer2``):

====== ==================================================================================
0      victory pose: (BSC flag 0x6e7b) victory BGM unless BC+0x7dd4 bit2 / start bit8;
       every standing party member walks home (MovePos); wait bits 2|4, ≥ 10 frames
1      (0x6e7b) victory animation 0xe; **rewards**: bonus percents summed over standing
       party-side members (member +0x164 EXP, +0x160 gil, +0x168 AP, +0x16c, +0x170);
       gil += gil·bonus/100 → AddMoney; EXP += EXP·bonus/100, **split** over the standing
       party (any side), at least 1; AP += AP·bonus/100 only when a standing member passes
       IsMemberAddApEnable (else 0).  Nothing to give → fade, 300
2      EXP > 0 → 3 (index 0); else 100 (AP > 0) or the result window (200)
3 / 5  per member (5 / 0x68 advance the index): AddExp + LevelUp → "level up" (0x103) → 4
4, 100 AP > 0 → 0x65: IsMemberAddApEnable + AddAp → "job level up" (0x105) → 0x66
0x66   the job name message → 0x67 (learned entries) or 0x68
0x67   one message per learned entry (kind 3 id 1: 0x151; 2 spell: 0x13e + category, 0x106;
       1 ability: 0x13d, 0x107; other kinds skipped) → 0x68
200    after the result window: fade layer B → 0xc9
0xc9 / 300  message off; BattleMain state 3 (item window: drops) or 4 (end)
====== ==================================================================================

The GameClass reward routines are outside the battle contract: ``AddMoney``,
``AddExp``, ``LevelUp``, ``AddAp`` and ``IsMemberAddApEnable`` are recorded with their
arguments; the answers of the three predicates come from ``Battle.gc_results`` (call
order — the oracle stubs them the same way; ``ffd.jobs.progression`` models AddAp /
IsMemberAddApEnable, ARM-verified by ``tools/job_oracle.py``).  HIGH (ARM, whole-action
oracle kind ``win``).
"""

from __future__ import annotations

from .actor import Battle, call, deref, OriginalNullDeref as A_null
from .cint import cdiv, s32
from . import action as AC


def _gc(bt: Battle, name: str, *args) -> int:
    """A stubbed GameClass predicate: recorded, answered from ``bt.gc_results`` (call
    order) — or by a sandbox substitute in ``bt.overrides`` (the Battle Sandbox plugs the
    ``ffd.jobs.progression`` models in; oracle runs never set it)."""
    bt.hook(name, *args)
    f = bt.overrides.get(name)
    if f is not None:
        return int(f(*args))
    q = bt.gc_results.get(name, [])
    i = bt.gc_pos.get(name, 0)
    bt.gc_pos[name] = i + 1
    return q[i] if i < len(q) else 0


def _gc_call(bt: Battle, name: str, *args) -> None:
    """A GameClass reward call without a result (AddMoney, AddExp): recorded; a sandbox
    substitute in ``bt.overrides`` applies it."""
    bt.hook(name, *args)
    f = bt.overrides.get(name)
    if f is not None:
        f(*args)


def _standing(x) -> bool:
    return x is not None and x.present and not x.status & 0xc0


def _party(bt: Battle):
    return [bt.actors.get(s) for s in range(max(0, bt.party_count))]


def _fade_out(bt: Battle) -> None:
    """Layer B fade to black (to half when items dropped): BC+0xa8.. , wait bit5."""
    if bt.control_flags >> 11 & 1:
        return
    dropped = bt.drop_count >= 1
    fr = 8 if dropped else 0x10
    bt.fx2_bc = bt.fx2_c0 = fr
    bt.fx2_b4 = 0
    bt.fx2_b8 = 0x80 if dropped else 0xff
    bt.fx2_ac = bt.fx2_b0 = 0xff
    bt.screen_fx2 = (bt.screen_fx2 & 0xfffffff0) | 3
    bt.wait_flags |= 0x20


def _window(bt: Battle, timer: int) -> None:
    """The result window: BC+0x38 = 1, bytes 0x3c..0x3f = 20 00 10 01, BC+0x40 = timer."""
    bt.result_wait = 1
    bt.result_x3c = [0x20, 0, 0x10]
    bt.result_wait_mode = 1
    bt.result_wait_timer = timer


def _message(bt: Battle, icon: int = -1) -> None:
    bt.msg_on = 1
    bt.hook('__strcpy_chk')
    _window(bt, 6)
    bt.msg_timer = -1
    bt.msg_icon = icon
    bt.wait_flags |= 1


def _to_results(bt: Battle) -> None:
    bt.wait_flags |= 1
    bt.phase_step = 200
    _window(bt, 8)


def _rewards(bt: Battle) -> None:
    party = _party(bt)
    if bt.bsc_x6e7b:
        for x in party:
            if x is not None and x.present and not x.status & 0xc0 and not x.b[0xb9] & 0xc:
                bt.hook('MtxAnmCtrl::SetAnimeID', 0xe)
    bt.party_bonus = [0] * 5
    for x in party:
        if _standing(x) and x.side == 0:
            m = deref(x.member, 'BattleScaduleWin: party member without MEMBER_STATUS')
            for k, off in enumerate((0x164, 0x160, 0x168, 0x16c, 0x170)):
                bt.party_bonus[k] = s32(bt.party_bonus[k] + m.i32(off))
    if bt.gil_total < 1:
        bt.gil_total = 0
    else:
        bt.gil_total = s32(cdiv(s32(bt.party_bonus[1] * bt.gil_total), 100) + bt.gil_total)
        _gc_call(bt, 'GameClass::AddMoney', bt.gil_total)
    if bt.exp_total < 1:
        bt.exp_total = 0
    else:
        bt.exp_total = s32(cdiv(s32(bt.party_bonus[0] * bt.exp_total), 100) + bt.exp_total)
        n = sum(1 for x in party if _standing(x))
        if n > 0:
            v = cdiv(bt.exp_total, n)
            bt.exp_total = 1 if v < 2 else v
    for x in party:
        if _standing(x):
            if _gc(bt, 'GameClass::IsMemberAddApEnable', x.member_id) & 1:
                if bt.ap_total > 0:
                    bt.ap_total = s32(cdiv(s32(bt.party_bonus[2] * bt.ap_total), 100) + bt.ap_total)
                    if bt.gil_total > 0 or bt.exp_total > 0 or bt.ap_total >= 1:
                        bt.phase_step = 2
                    else:                                # a negative bonus ate the AP (kept)
                        _fade_out(bt)
                        bt.phase_step = 300
                    return
                break
    bt.ap_total = 0
    if bt.gil_total < 1 and bt.exp_total < 1:
        _fade_out(bt)
        bt.phase_step = 300
        return
    bt.phase_step = 2


def _ap_step(bt: Battle) -> None:
    """States 100 / 0x65 (fall-through within the frame)."""
    bt.phase_step = 100
    if bt.ap_total > 0:
        bt.phase_step = 0x65
        _ap_member(bt)
        return
    bt.phase_step = 5


def _ap_member(bt: Battle) -> None:
    x = bt.actors.get(bt.phase_timer)
    if (_standing(x) and _gc(bt, 'GameClass::IsMemberAddApEnable', x.member_id) & 1
            and _gc(bt, 'GameClass::AddAp', x.party_slot, bt.ap_total) & 1):
        bt.bsc_vars[0] = x.member_id
        bt.hook('GameClass::GetSystemMessage', 0x105)
        _message(bt)
        bt.phase_timer2 = 0
        bt.phase_step = 0x66
        return
    bt.phase_step = 5


def _exp_member(bt: Battle, idx: int) -> None:
    if bt.party_count <= idx:
        _to_results(bt)
        return
    x = bt.actors.get(idx)
    if x is None:
        raise NotImplementedError(f'BattleScaduleWin: no actor in party slot {idx}')
    if _standing(x):
        _gc_call(bt, 'GameClass::AddExp', x.party_slot, bt.exp_total)
        if _gc(bt, 'GameClass::LevelUp', x.party_slot) & 1:
            bt.bsc_vars[0] = x.member_id
            bt.hook('GameClass::GetSystemMessage', 0x103)
            _message(bt)
            bt.phase_step = 4
            bt.phase_timer2 = 0
            return
        _ap_step(bt)
        return
    bt.phase_step = 5


def _show(bt: Battle, i: int) -> None:
    bt.msg_on = 1
    bt.hook('__strcpy_chk')
    bt.result_wait = 1
    bt.msg_timer, bt.msg_icon = -1, 0
    bt.wait_flags |= 1
    bt.phase_timer2 = i
    _window(bt, 6)


def _learned(bt: Battle) -> None:
    n = len(bt.win_learned)
    i = bt.phase_timer2
    while i < n:
        kind, lid = bt.win_learned[i]
        i += 1
        if kind in (1, 2, 3):
            if kind == 3:
                if lid == 1:
                    bt.hook('GameClass::GetSystemMessage', 0x151)
                    bt.hook('__strcpy_chk')
            elif kind == 2:
                m = bt.mgc(lid)
                bt.hook('GameClass::GetSystemMessage', m.b[0x10] + 0x13e)
                bt.hook('GameClass::GetSystemMessage', 0x106)
                bt.hook('__vsprintf_chk')
            else:
                bt.hook('GameClass::GetPassiveAbilityData', lid)
                bt.hook('GameClass::GetSystemMessage', 0x13d)
                bt.hook('GameClass::GetSystemMessage', 0x107)
                bt.hook('__vsprintf_chk')
            _show(bt, i)
            if i < n:
                return
            break
        bt.phase_timer2 = i
    bt.phase_step = 0x68


def battle_scadule_win(bt: Battle) -> None:
    """BattleClass::BattleScaduleWin fx:71585 — one frame of the victory phase."""
    st = bt.phase_step
    if st >= 200:
        if st == 200:
            if bt.drop_count >= 1:
                bt.msg_on = 0
            _fade_out(bt)
            bt.phase_step = 0xc9
        elif st in (0xc9, 300):
            bt.msg_on = 0
            bt.main_state = 3 if bt.drop_count >= 1 else 4
        return
    if st == 0:
        if not bt.bsc_x6e7b:
            bt.phase_step = 1
            return
        if not bt.encounter_flags >> 2 & 1 and not bt.start_flags >> 8 & 1:
            bt.hook('SoundCtrlClass::ReserveBGM', 0x25, 0)
        for x in _party(bt):
            if x is not None and x.present and not x.status & 0xc0 and not x.b[0xb9] & 0xc:
                bx = AC.base_x(x)
                y = x.i32(0x640)
                AC._obj_pos(x, float(bx), float(y))
                AC.move_pos(bt, x)
        bt.wait_flags |= 4
        bt.wait_time = max(bt.wait_time, 10)
        bt.wait_flags |= 2
        bt.phase_step = 1
    elif st == 1:
        _rewards(bt)
    elif st == 2:
        if bt.exp_total > 0:
            bt.phase_step, bt.phase_timer = 3, 0
            return
        bt.phase_step = 100
        if bt.ap_total > 0:
            return
        _to_results(bt)
    elif st == 3:
        _exp_member(bt, bt.phase_timer)
    elif st in (5, 0x68):
        bt.phase_timer = s32(bt.phase_timer + 1)
        _exp_member(bt, bt.phase_timer)
    elif st in (4, 100):
        _ap_step(bt)
    elif st == 0x65:
        _ap_member(bt)
    elif st == 0x66:
        x = deref(bt.actors.get(bt.phase_timer) and bt.actors[bt.phase_timer].member,
                  'BattleScaduleWin: job message for a slot without MEMBER_STATUS')
        bt.hook('GameClass::GetJobData', x.b[0x34])
        bt.hook('strstr')
        bt.hook('__strcpy_chk')
        bt.hook('__strcat_chk')
        bt.msg_on = 1
        bt.hook('__strcpy_chk')
        bt.result_wait = 1
        bt.msg_timer, bt.msg_icon = -1, -1
        bt.wait_flags |= 1
        _window(bt, 6)
        bt.phase_step = 0x67 if len(bt.win_learned) >= 1 else 0x68
    elif st == 0x67:
        _learned(bt)


# ------------------------------------------------------- the other end phases ---

def _fade_black(bt: Battle, frames: int, wait: bool = True) -> None:
    """Layer B fade to black over ``frames`` (Lose 30, End 15, Telepo 30)."""
    bt.fx2_bc = bt.fx2_c0 = frames
    bt.fx2_b4, bt.fx2_b8 = 0, 0xff
    bt.fx2_ac = bt.fx2_b0 = 0xff
    bt.screen_fx2 = (bt.screen_fx2 & 0xfffffff0) | 3
    if wait:
        bt.wait_flags |= 0x20


def battle_scadule_lose(bt: Battle) -> None:
    """BattleClass::BattleScaduleLose fx:72099 (phase 4): 0 the defeat message (0xfd,
    window timer 10) → 1 fade to black (30 frames; not with control bit11) → 2 return
    mode BC+0x8bb0 = 1 (**Game Over**) unless BC+0x7dd4 bit1 ("defeat allowed"), then
    BattleMain state 4 (EndBattle)."""
    st = bt.phase_step
    if st == 2:
        if not bt.encounter_flags >> 1 & 1:
            bt.return_mode = 1
        bt.main_state = 4
    elif st == 1:
        if not bt.control_flags >> 11 & 1:
            _fade_black(bt, 0x1e)
        bt.phase_step = 2
    elif st == 0:
        bt.hook('GameClass::GetSystemMessage', 0xfd)
        bt.msg_on = 1
        bt.hook('__strcpy_chk')
        _window(bt, 0xa)
        bt.msg_timer, bt.msg_icon = -1, -1
        bt.wait_flags |= 1
        bt.phase_step = s32(st + 1)


def battle_scadule_end(bt: Battle) -> None:
    """BattleClass::BattleScaduleEnd fx:72223 (phase 6, battle-script F0): 0 fade to black
    (15 frames; not with control bit11) → 1 BattleMain state 4.  No rewards."""
    st = bt.phase_step
    if st == 1:
        bt.main_state = 4
    elif st == 0:
        if not bt.control_flags >> 11 & 1:
            _fade_black(bt, 0xf)
        bt.phase_step = 1


def battle_scadule_telepo(bt: Battle) -> None:
    """BattleClass::BattleScaduelTelepo fx:72248 (phase 7, Teleport): 0 SE 0x2b + white
    flash on layer A (20 frames) → 1 layer B fade (30 frames, no wait bit) → 2 two black
    bars close in 4 px per frame (BC+0x6e04) until > 0x77 → 3 black screen, SE 0,
    BattleMain state 4.  No rewards (like an escape)."""
    st = bt.phase_step & 0xFFFFFFFF
    if st == 0:
        bt.hook('SoundCtrlClass::ReserveSE2', 0x2b)
        bt.fx1_64 = bt.fx1_68 = 0x14
        bt.wait_flags |= 0x10
        bt.fx1_5c, bt.fx1_60 = 0, 0x80
        bt.fx1_54 = bt.fx1_58 = s32(0xff00ffff)
        bt.screen_fx1 = (bt.screen_fx1 & 0xfffffff0) | 3
        bt.phase_step = 1
    elif st == 1:
        _fade_black(bt, 0x1e, wait=False)
        bt.phase_step = 2
    elif st == 2:
        bt.phase_timer = s32(bt.phase_timer + 4)
        for _ in range(2):
            bt.hook('GameClass::GetColor')
            bt.hook('SpriteClass::BoxFSet')
        if bt.phase_timer > 0x77:
            bt.wait_flags |= 0x20
            bt.phase_step = 3
    elif st == 3:
        bt.hook('GameClass::GetColor')
        bt.hook('SpriteClass::BoxFSet')
        bt.hook('SoundCtrlClass::ReserveSE2', 0)
        bt.main_state = 4


# ------------------------------------------------ result window and EndBattle ---

def battle_result(bt: Battle) -> None:
    """BattleClass::BattleResult fx:63387 (inlined in BattleScene state 3) — BattleMain
    state 3, the item window after a victory with drops.  Step BC+0x6df4:

    * 0: **the drops enter the bag here** — ``AddItem(id, n)`` for every one of the ten
      drop slots (BC+0x7e30 ids / +0x7e58 counts) with id > 0 and n > 0 (the bag caps
      stacks at 99, ``ffd.shops``); then the result window (BC+0x38, timer 6, wait bit0) → 2;
    * 2: (after the window was acknowledged — BattleScene only calls this when IsBtlWait
      is 0) the window closes over 11 frames: BC+0x6df8 += 0x18 until the old value > 0xe7,
      then step 100 (BC+0x6df8 = 0xff);
    * 100: BattleMain state 4 (EndBattle).

    Nothing else changes.  HIGH (ARM routine family ``result``)."""
    st = bt.scene_step
    if st == 100:
        bt.main_state = 4
    elif st == 2:
        t = bt.scene_timer
        bt.scene_timer = s32(t + 0x18)
        if t > 0xe7:
            bt.scene_step, bt.scene_timer = 100, 0xff
    elif st == 0:
        for iid, n in zip(bt.drop_items, bt.drop_nums):
            if iid > 0 and n > 0:
                bt.hook('GameClass::AddItem', iid, n)
                f = bt.overrides.get('GameClass::AddItem')
                if f is not None:
                    f(iid, n)
        bt.result_wait = 1
        bt.result_x3c = [0x20, 0, 0x10]
        bt.result_wait_mode, bt.result_wait_timer = 1, 6
        bt.wait_flags |= 1
        bt.scene_step = 2


#: member-status bits that survive a battle (status & 0x20ff → member +0x120): the
#: statuses 0..7 (poison, venom → poison, blind, silence, mini, toad, stone, KO) and bit13
PERSISTENT_STATUS = 0x20ff


def end_battle(bt: Battle) -> None:
    """BattleClass::EndBattle fx:63427 — BattleMain state 4, the last battle frame:

    1. start flags BC+0x7de8 = 0; bottom message off (BC+0x7d78 = 0, +0x7d79 = 1); the
       bottom-message line table is freed (BC+0x7d80 / +0x7d88 / +0x7d8c = 0);
    2. **after-battle recovery sums** over the standing (present, not KO / Stone) party
       slots: Σ member +0x17c (HP %) and Σ member +0x180 (MP %);
    3. per present party slot, **writeback to MEMBER_STATUS**: +0x118 = the actor's HP,
       +0x11c = its MP; **on a victory** (BC+0x7dec bit8) a standing member recovers
       max(1, max HP (actor +0x2c) · (own +0x174 + ΣHP) / 100) HP when that percentage is
       > 0, and likewise MP (+0x178 + ΣMP, actor +0x34); both are clamped to the member's
       max HP / MP (+0x1f0 / +0x1f4); Venom becomes Poison (status bit1 → bit0) on the
       actor; member +0xb0 = 0; member +0x120 = status & 0x20ff (the persistent statuses);
    4. per present actor MtxAnmCtrl::Release ×2; the battle palettes 12..511 are reset /
       disposed (presentation);
    5. BattleScene state and main state = 0; **return mode BC+0x8bb0 = 3** (back to the
       field) when BC+0x7dd4 bit3 and bit1 ("defeat allowed") are set and the battle was
       lost (BC+0x7dec bit9); battle BGM stopped unless BC+0x7dd4 bit2 ("keep BGM" — the
       start-flag test is dead: BC+0x7de8 was cleared in step 1);
    6. ``GameClass::ModeChange(return mode)`` — 1 = title (Game Over), 3 = field (the mode
       saved at BattleSceneInit from GameClass+0x17608), 4 would re-enter battle.

    EXP / gil / AP / items were already committed (BattleScaduleWin, BattleResult).  An
    escape, a Teleport or a script end has no victory bit → no recovery.  HIGH (ARM
    routine family ``endbattle``)."""
    bt.start_flags = 0
    bt.bottom_msg, bt.bottom_msg2 = 0, 1
    if bt.bottom_count > 0:
        tab = bt.bottom_table
        if tab is None:
            raise A_null('EndBattle: bottom-message table NULL with lines')
        for i in range(bt.bottom_count):
            if i < len(tab) and tab[i]:
                bt.hook('_FREE')
                tab[i] = False
    if bt.bottom_table is not None:
        bt.hook('_FREE')
    bt.bottom_table = None
    bt.bottom_count = bt.bottom_line = 0
    party = _party(bt)
    hp_sum = mp_sum = 0
    for x in party:
        if _standing(x):
            m = deref(x.member, 'EndBattle: party member without MEMBER_STATUS')
            hp_sum = s32(hp_sum + m.i32(0x17c))
            mp_sum = s32(mp_sum + m.i32(0x180))
    for x in party:
        if x is None or not x.present:
            continue
        m = deref(x.member, 'EndBattle: party member without MEMBER_STATUS')
        hp, mp = x.hp, x.mp
        mp_pct = m.i32(0x178)
        if not x.status & 0xc0 and bt.control_flags >> 8 & 1:
            r = s32(m.i32(0x174) + hp_sum)
            if r > 0:
                hp = s32(hp + max(1, cdiv(s32(x.i32(0x2c) * r), 100)))
            r = s32(mp_pct + mp_sum)
            if r > 0:
                mp = s32(mp + max(1, cdiv(s32(x.i32(0x34) * r), 100)))
        m.set32(0x118, min(m.i32(0x1f0), hp))
        m.set32(0x11c, min(m.i32(0x1f4), mp))
        st = x.status
        if st >> 1 & 1:
            st = (st & 0xfffffffc) | 1
            x.status = st
        m.b[0xb0] = 0
        m.set32(0x120, st & PERSISTENT_STATUS)
    for s in range(13):
        x = bt.actors.get(s)
        if x is not None and x.present:
            bt.hook('MtxAnmCtrl::Release')
            bt.hook('MtxAnmCtrl::Release')
    for _ in range(0xc, 0x200):
        bt.hook('PaletteCtrlClass::ResetPaletteEvent')
        bt.hook('PaletteCtrlClass::DisposeImage')
    ef = bt.encounter_flags
    bt.scene_state = bt.main_state = 0
    if ef >> 3 & 1 and bt.control_flags >> 9 & 1 and ef >> 1 & 1:
        bt.return_mode = 3
    if not ef >> 2 & 1 and not bt.start_flags >> 8 & 1:
        bt.hook('SoundCtrlClass::ReserveBGM', 0, 0)
    bt.hook('App::releaseMemoryList')
    bt.hook('GameClass::ModeChange', bt.return_mode)


def battle_scene(bt: Battle) -> None:
    """BattleClass::BattleScene fx:62634 for the states after the battle proper: the
    scene-frame counter BC+0x7dbc (+1 unless paused, state 5), ``ReserveSoft``, the state
    switch (BC+0x6de8 follows BC+0x6dec; entering a state zeroes BC+0x6df0 / +0x6df4 /
    +0x6df8), then state 3 = ``IsBtlWait`` → ``BattleResult`` (inlined), state 4 =
    ``EndBattle``.  States 0–2 and 5 (InitBtl, the fade-in, BattleMain, pause) are not
    modelled here (``escape.battle_frame`` + ``screen.battle_main_screen`` are state 2's
    gameplay and screen parts)."""
    from . import escape as ES
    if bt.scene_state != 5:
        bt.scene_frames = s32(bt.scene_frames + 1)
    bt.hook('GameClass::ReserveSoft')
    if bt.scene_state != bt.main_state:
        bt.scene_state = bt.main_state
        bt.scene_timer = bt.scene_count = bt.scene_step = 0
    st = bt.scene_state
    if st == 3:
        if not call(bt, 'IsBtlWait', ES.is_btl_wait, bt) & 1:
            battle_result(bt)
    elif st == 4:
        end_battle(bt)
    elif st not in (5,) and not 0 <= st <= 2:
        return
    else:
        raise NotImplementedError(f'BattleScene state {st} (InitBtl / fade-in / BattleMain / pause)')
