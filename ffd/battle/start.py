"""Battle start — ``InitBtl`` and the routines it composes.

Reference model of the original Android routines (``fx:N`` = line of the decompile;
spec ``docs/formats/battle_resolution.md`` §8.19):

* ``InitDropData`` fx:80999, ``InitAppearEnemy`` fx:61303 — reset by ``ScriptEncount``
  before ``LoadFormation`` fills the formation (BC+0x6cec count, 0x10-byte entries at
  +0x6cf0: monster id, x, y, flags; BC+0x8bc0 the formation battle script; BC+0x8bb8 an
  optional party-placement table; form.bin byte 0 clears the Auto toggle BC+0x6e35);
* ``SetBtlEnemyParam(a, id, x, y, flags)`` fx:79682 — a monster actor;
* ``InitBtlPlayerParam`` fx:78391 — the party actors from the GameClass party table;
* ``AppearBtlCharacter`` fx:78758 — rows flipped on a back attack, the entry pose, the
  equipment's start statuses;
* ``InitBtl`` fx:62786 — the whole battle start (BattleScene state 0).

HIGH (ARM, whole-action oracle driver ``initbtl``).
"""

from __future__ import annotations

from .actor import Battle, Btlact, call, deref
from .cint import cdiv, s32
from . import derive as DV
from . import status as ST
from . import scheduler as SC
from . import escape as ES
from . import action as AC

#: ``GameClass+0x1a150`` (battle speed 0..5) → time unit BC+0x7de0 (table DAT_00418780)
TIME_UNIT = (60, 76, 90, 100, 112, 124)
#: ``GameClass+0x1a154`` (message speed 0..5) → message unit BC+0x7de4 (table DAT_00418798)
MSG_UNIT = (16, 24, 32, 40, 48, 56)
#: ``SetBtlEnemyParam`` flags: bit0 = a reserve monster (spawned KO'd), bit1 = model 0x42
F_RESERVE, F_MODEL42 = 1, 2


def init_drop_data(bt: Battle) -> None:
    """BattleClass::InitDropData fx:80999: the EXP / gil / AP pools, the drop list
    (count BC+0x7e2c, ids +0x7e30.., counts +0x7e58..) and BC+0x7e7c are zeroed."""
    bt.exp_total = bt.gil_total = bt.ap_total = 0
    bt.drop_count = 0
    bt.drop_items = [0] * 10
    bt.drop_nums = [0] * 10
    bt.drop_x7e7c = 0


def init_appear_enemy(bt: Battle) -> None:
    """BattleClass::InitAppearEnemy fx:61303: the formation list is emptied (count 0,
    every entry −1)."""
    bt.formation = []


def _init(bt: Battle, a: Btlact) -> None:
    """BTLACT::Init (its two MtxAnmCtrl::Initialize calls are presentation)."""
    bt.hook('MtxAnmCtrl::Initialize')
    bt.hook('MtxAnmCtrl::Initialize')
    DV.btlact_init(a)
    _clear_obj(a)
    object.__setattr__(a, 'hit_by', None)                # +0x4f0 is in a range Init zeroes


def _new_obj(bt: Battle, a: Btlact, byte19: int = 1) -> None:
    """A fresh MtxObjCtrl from ``GetObjManager()``'s free list (presentation; the model
    tracks the pool count and the object fields the gameplay reads)."""
    bt.hook('GetObjManager')
    if bt.obj_pool is not None:
        if bt.obj_pool <= 0:
            from .actor import OriginalNullDeref
            raise OriginalNullDeref('GetObjManager: object pool empty')
        bt.obj_pool -= 1
    object.__setattr__(a, 'obj_visible', 0)
    object.__setattr__(a, 'obj_size', (0.0, 0.0))
    object.__setattr__(a, 'obj_box', (0.0, 0.0))
    object.__setattr__(a, 'obj_pos', [0.0, 0.0, 0.0, 0.0])


def set_btl_enemy_param(bt: Battle, a: Btlact, mid: int, x: int, y: int, flags: int) -> None:
    """BattleClass::SetBtlEnemyParam fx:79682 — BTLACT::Init, a fresh object, id / side 1 /
    script = ``mid``, the monster's numbers (:func:`derive.enemy_to_btlact`: one speed
    draw), flags bit1 → model 0x42 and state bit16, +0x1c = model sub − 1 (+0x628 = 1 when
    the sub > 0: an animated boss model), ``SetBtlEnemyModel`` (presentation: it sizes the
    object — ``bt.model_boxes[(model, sub)]`` = (w, h), the harness' stand-in), the
    **position = the formation's (x, y) + half the model size** (the model's centre:
    ``CheckEnemyPosition`` reads it), flags bit0 → a **reserve** monster (HP 0, result
    bit26, KO; hidden or the death pose), else BC+0x7e00 += 1; ``SetBtlEquipParam``;
    ``SetMagicStatus(k, 10)`` for each start status bit k of +0x9c."""
    _init(bt, a)
    a.present = 1
    _new_obj(bt, a)
    mon = bt.enemy_data(mid, 'SetBtlEnemyParam')
    a.set32(0x10, mid)
    a.set32(0x14, 1)
    a.set32(0x18, mid)
    a.set32(0x63c, x)
    a.set32(0x640, y)
    DV.enemy_to_btlact(bt, a, mon, mid)
    if flags >> 1 & 1:
        model, sub = 0x42, 0
        a.set32(0xb8, a.state | 0x10000)
    else:
        model, sub = mon.get(0x46, 'i16'), mon.get(0x48, 'i8')
    body49 = mon.get(0x49, 'i8')
    a.set32(0x1c, body49 - 1)
    if body49 > 0:
        a.b[0x628] = 1
    bt.hook('MtxAnmCtrl::Initialize')
    bt.hook('MtxAnmCtrl::Initialize')
    a.set32(0x830, 0)
    bt.hook('SetBtlEnemyModel', model, sub)
    w, h = bt.model_boxes.get((model, sub), (0.0, 0.0))
    object.__setattr__(a, 'obj_box', (w, h))
    bt.hook('MtxAnmCtrl::CopyAnimeData')
    f32 = AC._f32
    a.set32(0x63c, AC._i(f32(f32(w * 0.5) + f32(float(x)))))
    a.set32(0x640, AC._i(f32(f32(h * 0.5) + f32(float(y)))))
    if flags & 1:
        a.set32(0x30, 0)
        a.set32(0xbc, a.result | 0x4000000)
        if a.i32(0x14) == 1:
            a.set32(0xb4, a.status | 0x80)
            if a.b[0x628] == 0:
                object.__setattr__(a, 'obj_visible', 0)
            else:
                bt.hook('MtxAnmCtrl::SetAnimeID', 9)
    else:
        bt.enemy_count = s32(bt.enemy_count + 1)
    call(bt, 'SetBtlEquipParam', DV.btl_equip_param, bt, a,
         (mon.get(0x4a, 'i16'), mon.get(0x4c, 'i16')))
    for k in range(18):
        if a.u32(0x9c) >> k & 1:
            call(bt, 'SetMagicStatus', ST.set_magic_status, bt, a, k, 10)


def _party_id(bt: Battle, slot: int) -> int:
    """GameClass::GetPartyMemberID: GameClass+0x21428 + side·0x20 + slot·4."""
    return bt.party_ids[slot] if 0 <= slot < len(bt.party_ids) else -1


def init_btl_player_param(bt: Battle) -> None:
    """BattleClass::InitBtlPlayerParam fx:78391 — party slots 0..g_ActivePartyCount−1:
    BTLACT::Init, then ``SetBtlPlayerParam(slot, GetPartyMemberID(slot))`` for every
    non-empty slot (BC+0x7dfc counts them).  With a formation party-placement table
    (BC+0x8bb8; no retail formation has one) each wanted character is placed where the
    party table has it (actor +0x18 = its script; start flags bit3), and the ones not in
    the party take the first empty slot through ``FieldClass::SetPartyMember``."""
    bt.party_joins = 0
    pc = max(0, bt.party_count)
    for s in range(pc):
        _init(bt, bt.actors[s])
    tab = bt.formation_party
    if tab is None:
        for s in range(pc):
            cid = _party_id(bt, s)
            if cid != -1:
                call(bt, 'SetBtlPlayerParam', DV.set_btl_player_param, bt, bt.actors[s], cid)
                bt.party_joins = s32(bt.party_joins + 1)
        return
    for k in range(pc):
        ch = tab[k][0]
        if ch == -1:
            continue
        for i in range(pc):
            cid = _party_id(bt, i)
            if cid != -1 and cid == ch:
                call(bt, 'SetBtlPlayerParam', DV.set_btl_player_param, bt, bt.actors[i], cid)
                bt.actors[i].set32(0x18, tab[k][1])
                tab[k][0] = -1
                bt.start_flags |= 8
                bt.party_joins = s32(bt.party_joins + 1)
                break
    for k in range(pc):
        ch = tab[k][0]
        if ch == -1:
            continue
        tgt = bt.actors[k] if not bt.actors[k].present else next(
            (bt.actors[i] for i in range(pc) if not bt.actors[i].present), None)
        if tgt is None:
            continue
        bt.hook('FieldClass::SetPartyMember', tgt.party_slot, ch)
        call(bt, 'SetBtlPlayerParam', DV.set_btl_player_param, bt, tgt, ch)
        bt.start_flags |= 8
        bt.party_joins = s32(bt.party_joins + 1)
        tgt.set32(0x18, tab[k][1])


def _clear_obj(a: Btlact) -> None:
    """BTLACT::Init zeroes +0x648: the actor has no object until one is taken."""
    for name in ('obj_visible', 'obj_size', 'obj_box', 'obj_pos'):
        object.__setattr__(a, name, None)


def _pop_stack(bt: Battle, a: Btlact) -> None:
    """The action-stack pop AppearBtlCharacter does inline (like ResetAction's, without
    the pending table)."""
    d = a.i32(0x608)
    o = 0x508 + 0x20 * d
    if 0 <= o and o + 0x20 <= len(a.b):
        a.b[o:o + 0x20] = bytes(0x20)
    else:
        raise NotImplementedError(f'AppearBtlCharacter: action-stack depth {d}')
    a.set32(0x608, s32(d - 1))
    if d < 1:
        a.b[0x504] = 0
        if a.b[0x506]:
            a.b[0x506] = 0
            bt.wait_count = s32(bt.wait_count - 1)


def appear_btl_character(bt: Battle) -> None:
    """BattleClass::AppearBtlCharacter fx:78758 — the entry of every present actor:

    * party (slots < g_ActivePartyCount): on a **back attack** (start flags bit2) the row
      +0xa0 is flipped; the action stack is popped; +0x638 = 0; wait pose / status
      display (presentation); a party member's home x (+0x63c) = by GameClass+8 (mode 1:
      0x1b8 front / 0x1cc back + slot·8; mode 0: 400 / 0x19c + slot·12; else kept);
      the object is placed there; a standing member walks in (from x + 0x110) unless an
      initiative bit is set — a Confused one to slot·12 + 376 with result bit15;
    * monsters (slots 5–12): the stack pop, the object placed at (+0x63c, +0x640);
    * every present actor: ``SetMagicStatus(k, 10)`` for the start-status bits of +0x9c
      (monsters get them a second time — SetBtlEnemyParam applied them already), then
      the status palette;
    * wait ≥ 5 frames, wait bits 1 | 2."""
    f32 = AC._f32
    sf = bt.start_flags
    for s in range(max(0, bt.party_count)):
        x = bt.actors[s]
        if not x.present:
            continue
        if sf >> 2 & 1:
            x.set32(0xa0, (~x.i32(0xa0)) & 1)
        _pop_stack(bt, x)
        x.set32(0x638, 0)
        bt.hook('SetChrWaitAnim')
        bt.hook('SetChrStatusNoDisp')
        side = x.i32(0x14)
        if side != 1:
            if bt.game_mode == 1:
                x.set32(0x63c, s32((0x1cc if x.i32(0xa0) else 0x1b8) + x.party_slot * 8))
            elif bt.game_mode == 0:
                x.set32(0x63c, s32((0x19c if x.i32(0xa0) else 400) + x.party_slot * 0xc))
        px, py = x.i32(0x63c), x.i32(0x640)
        pos = deref(x.obj_pos, 'AppearBtlCharacter: party actor without an object')
        fx, fy = f32(float(px)), f32(float(py))
        pos[0], pos[1] = fx, fy
        if not x.status & 0xc0 and not sf >> 7 & 1:
            if (sf & 7) == 0:
                pos[3] = fy
                pos[2] = f32(float(s32(px + 0x110)))
                if side == 0:
                    if x.status >> 10 & 1:
                        x.set32(0xbc, x.result | 0x8000)
                        fx = f32(float(x.party_slot * 0xc + 0x178))
                    else:
                        x.set32(0xbc, x.result & 0xffff7fff)
                pos[0], pos[1] = fx, fy
                d = AC._i(f32(pos[2] - f32(float(AC._i(fx)))))  # signed (its sign bit = facing)
                if (d != 0 or AC._i(pos[3]) != AC._i(fy)) and not x.b[0xb9] >> 2 & 1:
                    bt.hook('MtxObjCtrl::SetMove')
                    bt.hook('MtxAnmCtrl::SetAnimeID', 0xd)
            else:
                pos[2], pos[3] = fx, fy
        else:
            pos[2], pos[3] = fx, fy
    for s in range(5, 13):
        x = bt.actors.get(s)
        if x is None or not x.present:
            continue
        _pop_stack(bt, x)
        pos = deref(x.obj_pos, 'AppearBtlCharacter: monster without an object')
        fx, fy = f32(float(x.i32(0x63c))), f32(float(x.i32(0x640)))
        pos[0], pos[1] = fx, fy
        pos[2], pos[3] = fx, fy
    for s in range(13):
        x = bt.actors.get(s)
        if x is None or not x.present:
            continue
        for k in range(18):
            if x.u32(0x9c) >> k & 1:
                call(bt, 'SetMagicStatus', ST.set_magic_status, bt, x, k, 10)
        bt.hook('SetStatusPal')
    bt.wait_time = max(bt.wait_time, 5)
    bt.wait_flags |= 6


def _formation_script(bt: Battle) -> None:
    """InitBtl: the formation's battle script (BC+0x8bc0 > 0) — when its record's hook 0
    word is ≥ 0, ``StartBattleScript(bank 0, actor, mode 0, script)`` for every present
    actor in slot order, each followed at once by ``BattleScriptExec``."""
    sid = bt.formation_script
    if sid <= 0:
        return
    bt.hook('BufferControl::Get')
    hooks = bt.bsc_hooks.get(sid)
    if hooks is None:
        raise NotImplementedError(f'InitBtl: formation script {sid} not in the script image')
    if hooks[0] < 0:
        return
    for s in range(13):
        x = bt.actors.get(s)
        if x is None or not x.present:
            continue
        ok = call(bt, 'StartBattleScript', SC.start_battle_script, bt, 0, x, 0, sid)
        if (ok[0] if isinstance(ok, tuple) else ok) & 1:
            call(bt, 'BattleScriptExec', AC.battle_script_exec, bt)


def init_btl(bt: Battle) -> None:
    """BattleClass::InitBtl fx:62786 — BattleScene state 0, one frame:

    frame counters BC+0x7dbc / +0x7dc0 = 0; ``BTLACT::Init`` ×13; the target list, the
    alternate list, the ambush debt / escape counter / hold time and the flag words
    (wait, control, BC+0x7df0) zeroed; time unit and message unit from the speed
    settings (GameClass+0x1a150 / +0x1a154); ``InitBtlPlayerParam``; BC+0x7e00 = 0;
    ``SetBtlEnemyParam`` per formation entry (slots 5…); ``InitBtlStatus`` (the
    initiative roll, the escape hold time); a sneak / back attack sets the ambush debt
    BC+0x7e80 = the monster count; the battle background (presentation); the field
    element BC+0x154..+0x15c = 0; the formation battle script (per present actor);
    ``AppearBtlCharacter``; ``CheckEnemyPosition``; ``SetStartATB``; the battle BGM;
    BattleScene state 1 (fade-in), phase 0 when an initiative bit is set, else 1."""
    bt.hook('App::setMemoryListType')
    bt.scene_frames = 0
    bt.tick_count = 0
    for s in range(13):
        _init(bt, bt.actors[s])
    bt.targets = []
    bt.enemy_turns = bt.escape_count = 0
    bt.escape_frames = 0
    bt.wait_flags = bt.wait_time = 0
    bt.control_flags = 0
    bt.flags_7df0 = 0
    bt.time_unit = TIME_UNIT[bt.battle_speed] if 0 <= bt.battle_speed < 6 else _bad('battle speed')
    bt.msg_unit = MSG_UNIT[bt.msg_speed] if 0 <= bt.msg_speed < 6 else _bad('message speed')
    call(bt, 'InitBtlPlayerParam', init_btl_player_param, bt)
    bt.enemy_count = 0
    for i, (mid, x, y, fl) in enumerate(bt.formation[:8]):
        call(bt, 'SetBtlEnemyParam', set_btl_enemy_param, bt, bt.actors[5 + i], mid, x, y, fl)
    call(bt, 'InitBtlStatus', ES.init_btl_status, bt)
    if bt.start_flags & 6:
        bt.enemy_turns = bt.enemy_count
    bt.hook('__vsprintf_chk')
    bt.hook('PaletteCtrlClass::ReadResourceImageForICP')
    bt.field_element = bt.field_element_pct = bt.field_element_turns = 0
    _formation_script(bt)
    call(bt, 'AppearBtlCharacter', appear_btl_character, bt)
    call(bt, 'CheckEnemyPosition', AC.check_enemy_position, bt)
    call(bt, 'SetStartATB', SC.set_start_atb, bt, bt.actors)
    bt.hook('SoundCtrlClass::ReserveBGM', bt.battle_bgm, 0)
    bt.phase_timer2 = 0
    bt.main_state = 1
    bt.phase_step = bt.phase_timer = 0
    bt.phase = int((bt.start_flags & 7) == 0)
    bt.hook('App::resetMemoryListType')
    bt.hook('GetAnmManager')
    bt.hook('MtxAnmManager::Exec')
    bt.hook('GetObjManager')
    bt.hook('MtxObjManager::Exec')


def _bad(what):
    raise NotImplementedError(f'InitBtl: {what} outside the 6-entry table (reads other memory)')
