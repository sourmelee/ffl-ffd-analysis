"""Redistribution-safe test vectors for :mod:`ffd.battle`.

A vector is a *synthetic* battle state (random numbers, no game data), the call
that was made, and what the ORIGINAL ARM64 routine produced for it
(``tools/battle_oracle.py export-vectors``).  This module holds the shared
encoding and the table that maps each routine to its model call, so the oracle
tool and ``tests/test_battle.py`` replay exactly the same thing.

Byte images are stored sparsely as ``[[offset, "hex"], ...]`` runs of non-zero
bytes.
"""

from __future__ import annotations

from . import actor as A
from . import derive as DV
from . import magic as MG
from . import physical as P
from . import status as ST
from . import script_attack as SA
from . import scheduler as SC
from . import death as DE
from . import auto as AU
from . import screen as SCR
from . import victory as VI
from .cint import s32


# ------------------------------------------------------------------ bytes ---

def runs(b) -> list:
    out, i, n = [], 0, len(b)
    while i < n:
        if b[i] == 0:
            i += 1
            continue
        j = i
        while j < n and (b[j] != 0 or any(b[j + 1:j + 3])):   # bridge gaps of <= 2 zeros
            j += 1
        out.append([i, bytes(b[i:j]).hex()])
        i = j
    return out


def changed(before, after) -> list:
    """Runs of bytes that differ between two images (values from ``after``)."""
    out, i, n = [], 0, len(after)
    while i < n:
        if before[i] == after[i]:
            i += 1
            continue
        j = i
        while j < n and (before[j] != after[j] or before[j + 1:j + 3] != after[j + 1:j + 3]):
            j += 1
        out.append([i, bytes(after[i:j]).hex()])
        i = j
    return out


def _hook_diff(got, want) -> str:
    i = next((k for k, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
    return (f'hooks differ at {i} of {len(got)}/{len(want)}: got {got[max(0, i - 2):i + 5]} '
            f'want {want[max(0, i - 2):i + 5]}')


def _run_diff(got, want, limit=8) -> str:
    """``off: got/want`` byte pairs of two change-run lists (for problem messages)."""
    def flat(rs):
        return {o + i: b for o, h in rs for i, b in enumerate(bytes.fromhex(h))}
    g, w = flat(got), flat(want)
    offs = sorted(o for o in set(g) | set(w) if g.get(o) != w.get(o))
    return ' '.join(f'{o:#x}:{g.get(o, "-")}/{w.get(o, "-")}' for o in offs[:limit]) + (' …' if len(offs) > limit else '')


def unruns(rs, size) -> bytearray:
    b = bytearray(size)
    for off, hx in rs:
        chunk = bytes.fromhex(hx)
        b[off:off + len(chunk)] = chunk
    return b


# ------------------------------------------------------------------ state ---

#: out-of-scope calls whose arguments the scene / result / EndBattle vectors compare
#: (``expect.hook_args``: [name, args…] in call order)
HOOK_ARGS = ('GameClass::AddItem', 'GameClass::ModeChange', 'SoundCtrlClass::ReserveBGM',
             'FieldClass::SetPartyMember')


def encode_state(bt: A.Battle, actors: dict) -> dict:
    return {
        'rand': list(bt.rng.raw),
        'side_mod': bt.side_mod, 'side_mod2': bt.side_mod2,
        'field': [bt.field_element, bt.field_element_pct, bt.field_element_turns, bt.field_magic],
        'time_unit': bt.time_unit, 'atb_base': bt.atb_base, 'flags_7df0': bt.flags_7df0,
        'wait_count': bt.wait_count,
        'both_hand': sorted([h, s] for (h, s), v in bt.both_hand.items() if v),
        'targets': [x.party_slot for x in bt.targets],
        'items': {str(i): runs(it.b) for i, it in bt.items.items() if any(it.b)},
        'magic': {str(i): runs(m.b) for i, m in bt.magic.items() if any(m.b)},
        'actors': {str(s): {'b': runs(_noptr(a.b)),
                            'member': runs(a.member.b) if a.member is not None else None,
                            'hit_by': a.hit_by.party_slot if a.hit_by is not None else None}
                   for s, a in actors.items()},
        **({'monsters': {str(i): runs(m.b) for i, m in bt.monsters.items()}} if bt.monsters else {}),
        **({'commands': {str(i): runs(c.b) for i, c in bt.commands.items()}} if bt.commands else {}),
        **({'bcx': _bcx(bt, nonzero=True)} if _bcx(bt, nonzero=True) else {}),
        **({'bcw': _bcw(bt, nonzero=True)} if _bcw(bt, nonzero=True) else {}),
        **({'party_count': bt.party_count} if bt.party_count else {}),
        **({'queues': _queues(bt)} if not _queues_default(bt) else {}),
        **({'alt_targets': [_slot(x) for x in bt.alt_targets]} if bt.alt_targets else {}),
        **({'cur_targets': [_slot(x) for x in bt.cur_targets]} if bt.cur_targets else {}),
        **({'extra': _extra(bt, actors)} if _extra(bt, actors) != _EXTRA_DEFAULT else {}),
        **({'scene': _scene(bt)} if _scene(bt) != _SCENE_DEFAULT else {}),
    }


_SCENE_DEFAULT = {**{k: 0 for k in A.SCENE}, 'bottom_table': None}


def _scene(bt):
    """BattleScene / result window / EndBattle state (``A.SCENE`` + the bottom-message table)."""
    d = {k: getattr(bt, k) & (0xff if size == 1 else 0xFFFFFFFF) for k, (_o, size) in A.SCENE.items()}
    d['bottom_table'] = None if bt.bottom_table is None else [int(bool(x)) for x in bt.bottom_table]
    return d


_EXTRA_DEFAULT = {'bsc_hooks': {}, 'pending': [-1] * 13, 'drops': [0, [0] * 10, [0] * 10],
                  'party_bonus': [0] * 5, 'obj': {}, 'frame_seq': [0] * 32, 'menu_actor': None,
                  'obj_size': {}, 'bsc_offsets': {}}


def _extra(bt, actors):
    """Death / result state that only the lifecycle cases use."""
    return {'bsc_hooks': {str(k): list(v) for k, v in sorted(bt.bsc_hooks.items())},
            'pending': list(bt.pending),
            'drops': [bt.drop_count, list(bt.drop_items), list(bt.drop_nums)],
            'party_bonus': list(bt.party_bonus),
            'obj': {str(s): a.obj_visible for s, a in actors.items() if a.obj_visible is not None},
            'frame_seq': list(bt.frame_seq),
            'menu_actor': _slot(bt.menu_actor),
            'obj_size': {str(s): list(a.obj_size) for s, a in actors.items()
                         if a.obj_size is not None and a.obj_visible is not None},
            'bsc_offsets': {str(k): v for k, v in sorted(bt.bsc_offsets.items())}}


_BCX_ALL = {**A.BCX, **A.GCX}
_BCX_IN = [k for k in _BCX_ALL if k not in ('field_element', 'field_element_turns', 'atb_base')]  # 'field'/'atb_base' keys


def _bcw(bt, nonzero=False):
    """The screen-layer / shake words BC+0x50..+0x118 (``A.BCW_OFFS``), keyed by hex offset."""
    d = {f'{off:#x}': bt.bcw(off) & 0xFFFFFFFF for off in A.BCW_OFFS}
    return {k: v for k, v in d.items() if v} if nonzero else d


def _bcx(bt, nonzero=False):
    names = _BCX_IN if nonzero else list(_BCX_ALL)
    d = {k: getattr(bt, k) & 0xFFFFFFFF for k in names}
    return {k: v for k, v in d.items() if v} if nonzero else d


def _queues(bt):
    return {'cmd': [_slot(x) for x in bt.cmd_queue], 'menu': [_slot(x) for x in bt.menu_queue],
            'hook0': list(bt.hook0_done)}


def _queues_default(bt):
    return (not any(x is not None for x in bt.cmd_queue + bt.menu_queue)) and not any(bt.hook0_done)


def _slot(x):
    return x.party_slot if x is not None else None


def _noptr(b):
    b = bytearray(b)
    for p in (0x8, 0x4f0, 0x648):
        b[p:p + 8] = bytes(8)
    return b


def decode_state(d: dict):
    bt = A.Battle(A.Rng(d['rand']))
    bt.side_mod = [list(x) for x in d['side_mod']]
    bt.side_mod2 = [list(x) for x in d['side_mod2']]
    bt.field_element, bt.field_element_pct, bt.field_element_turns, bt.field_magic = d['field']
    bt.time_unit, bt.atb_base = d['time_unit'], d['atb_base']
    bt.flags_7df0, bt.wait_count = d['flags_7df0'], d['wait_count']
    bt.both_hand = {(h, s): True for h, s in d['both_hand']}
    bt.items = {int(k): A.Item(unruns(v, A.ITEM_SIZE)) for k, v in d['items'].items()}
    bt.magic = {int(k): A.Magic(unruns(v, A.MAGIC_SIZE)) for k, v in d['magic'].items()}
    actors = {}
    for k, v in d['actors'].items():
        a = A.Btlact(unruns(v['b'], A.BTLACT_SIZE))
        if v['member'] is not None:
            object.__setattr__(a, 'member', A.Member(unruns(v['member'], A.MEMBER_SIZE)))
        actors[int(k)] = a
    for k, v in d['actors'].items():
        if v['hit_by'] is not None:
            object.__setattr__(actors[int(k)], 'hit_by', actors[v['hit_by']])
    bt.targets = [actors[s] for s in d['targets']]
    bt.monsters = {int(k): A.Monster(unruns(v, A.MONSTER_SIZE)) for k, v in d.get('monsters', {}).items()}
    if 'commands' in d:
        from .commands import Command, COMMAND_SIZE
        bt.commands = {int(k): Command(unruns(v, COMMAND_SIZE)) for k, v in d['commands'].items()}
    for k, v in d.get('bcx', {}).items():
        setattr(bt, k, s32(v) if _BCX_ALL[k][1] == 4 else v)
    for k, v in d.get('bcw', {}).items():
        bt.set_bcw(int(k, 16), v)
    bt.party_count = d.get('party_count', 0)
    for k, v in d.get('scene', {}).items():
        if k == 'bottom_table':
            bt.bottom_table = None if v is None else [bool(x) for x in v]
        else:
            setattr(bt, k, s32(v) if A.SCENE[k][1] == 4 else v)
    bt.alt_targets = [actors[s] if s is not None else None for s in d.get('alt_targets', [])]
    bt.cur_targets = [actors[s] if s is not None else None for s in d.get('cur_targets', [])]
    ex = d.get('extra')
    if ex is not None:
        bt.bsc_hooks = {int(k): tuple(v) for k, v in ex['bsc_hooks'].items()}
        bt.pending = list(ex['pending'])
        bt.drop_count, bt.drop_items, bt.drop_nums = ex['drops'][0], list(ex['drops'][1]), list(ex['drops'][2])
        bt.party_bonus = list(ex['party_bonus'])
        for k, v in ex['obj'].items():
            object.__setattr__(actors[int(k)], 'obj_visible', v)
        fs = list(ex.get('frame_seq', []))
        bt.frame_seq = fs + [0] * (32 - len(fs))
        bt.bsc_offsets = {int(k): v for k, v in ex.get('bsc_offsets', {}).items()}
        ma = ex.get('menu_actor')
        bt.menu_actor = actors[ma] if ma is not None else None
        for k, v in ex.get('obj_size', {}).items():
            object.__setattr__(actors[int(k)], 'obj_size', tuple(v))
    bt.actors = actors
    if 'queues' in d:
        q = d['queues']
        bt.cmd_queue = [actors[s] if s is not None else None for s in q['cmd']]
        bt.menu_queue = [actors[s] if s is not None else None for s in q['menu']]
        bt.hook0_done = list(q['hook0'])
    return bt, actors


def result_state(bt, actors, ret, before):
    """Outcome of one call; actor images are stored as changes against ``before``
    (the encoded input state)."""
    out = {}
    for s, a in actors.items():
        b0 = unruns(before['actors'][str(s)]['b'], A.BTLACT_SIZE)
        m0 = before['actors'][str(s)]['member']
        out[str(s)] = {'b': changed(b0, _noptr(a.b)),
                       'member': (changed(unruns(m0, A.MEMBER_SIZE), a.member.b)
                                  if a.member is not None and m0 is not None else None)}
    return {'ret': s32(ret), 'rand_used': bt.rng.pos,
            'bc': [bt.flags_7df0 & 0xFFFFFFFF, bt.field_magic & 0xFFFFFFFF, bt.wait_count & 0xFFFFFFFF],
            'hooks': [h[0] for h in bt.hooks], 'actors': out,
            'cur_targets': [_slot(x) for x in bt.cur_targets] + (['stale'] if bt.cur_stale else []),
            'targets': [_slot(x) for x in bt.targets],
            'hit_by': {str(s): _slot(a.hit_by) for s, a in actors.items()},
            'loot': [s32(bt.stolen_gil), s32(bt.stolen_item)],
            'bcx': _changed_dict(_bcx_of_state(before), _bcx(bt)),
            'bcw': _changed_dict(_bcw(decode_state(before)[0]), _bcw(bt)),
            'scene': _changed_dict(_scene(decode_state(before)[0]), _scene(bt)),
            'hook_args': [list(h) for h in bt.hooks if h[0] in HOOK_ARGS],
            'extra': _changed_dict(_extra(*decode_state(before)), _extra(bt, actors)),
            'queues': _queues(bt) if _queues(bt) != _queues_of_state(before) else None}


def _bcx_of_state(before):
    bt0, _ = decode_state(before)
    return _bcx(bt0)


def _queues_of_state(before):
    bt0, _ = decode_state(before)
    return _queues(bt0)


def _changed_dict(a, b):
    """Entries of ``b`` that differ from ``a`` (the BattleClass scalars an oracle call changed)."""
    return {k: v for k, v in b.items() if a.get(k) != v}


# ---------------------------------------------------------------- routines ---

def _a(ac, m):
    return ac[m['a']]


def _t(ac, m):
    return ac[m['t']]


#: case name -> (original routine, model call (bt, actors, meta) -> int)
MODEL_CALLS = {
    'elem': ('BattleClass::CalcElementPoint',
             lambda b, ac, m: P.calc_element_point(b, _t(ac, m), m['elem'], m['phys'])),
    'race': ('BattleClass::CalcRacePoint', lambda b, ac, m: P.calc_race_point(_t(ac, m), m['mask'])),
    'rev': ('BattleClass::CalcRevisionDmg',
            lambda b, ac, m: P.calc_revision_dmg(b, _a(ac, m), m['dmg'], m['phys'])),
    'rangeback': ('BattleClass::IsAtkRangeBack', lambda b, ac, m: int(P.is_atk_range_back(b, _a(ac, m)))),
    'hit': ('BattleClass::IsPhysicAttackHit',
            lambda b, ac, m: int(P.is_physic_attack_hit(b, _a(ac, m), _t(ac, m)))),
    'crit': ('BattleClass::CheckClitical', lambda b, ac, m: int(P.check_critical(b, _a(ac, m)))),
    'pdmg': ('BattleClass::CalcPhysicAttackDmg',
             lambda b, ac, m: P.calc_physic_attack_dmg(b, _a(ac, m), _t(ac, m), m['pct'])),
    'addst': ('BattleClass::CalcAttackAddStatus',
              lambda b, ac, m: int(P.calc_attack_add_status(b, _a(ac, m), _t(ac, m)))),
    'addhp': ('BattleClass::AddDamageHP', lambda b, ac, m: P.add_damage_hp(b, _t(ac, m), m['v']) or 0),
    'addmp': ('BattleClass::AddDamageMP', lambda b, ac, m: P.add_damage_mp(b, _t(ac, m), m['v']) or 0),
    'div': ('BattleClass::CalcTargetDivDamage',
            lambda b, ac, m: P.calc_target_div_damage(m['side'], m['dmg'], m['n'])),
    'swing': ('BattleClass::SetNormalPhysicAttack',
              lambda b, ac, m: P.set_normal_physic_attack(b, _a(ac, m), _t(ac, m), m['heal']) or 0),
    'cparam': ('BattleClass::GetCharacterParam',
               lambda b, ac, m: MG.get_character_param(b, _a(ac, m), m['idx'], m['k'])),
    'mhit': ('BattleClass::IsMagicHit',
             lambda b, ac, m: int(MG.is_magic_hit(b, _a(ac, m), _t(ac, m), m['refl']))),
    'weapon': ('BattleClass::SetUseWeaponParam',
               lambda b, ac, m: MG.set_use_weapon_param(b, _a(ac, m), m['hand']) or 0),
    'mdmg': ('BattleClass::CalcMagicDmg', lambda b, ac, m: MG.calc_magic_dmg(b, _a(ac, m), _t(ac, m))),
    'mhp': ('BattleClass::CalcMagicHpDamage',
            lambda b, ac, m: MG.calc_magic_hp_damage(b, MG.magic_of(b, _a(ac, m)), _a(ac, m), _t(ac, m)) or 0),
    'mmp': ('BattleClass::CalcMagicMpDamage',
            lambda b, ac, m: MG.calc_magic_mp_damage(b, MG.magic_of(b, _a(ac, m)), _a(ac, m), _t(ac, m)) or 0),
    'nmdmg': ('BattleClass::CalcNormalMagicAttackDmg',
              lambda b, ac, m: MG.calc_normal_magic_attack_dmg(b, _a(ac, m), _t(ac, m), m['int'], m['base'])),
    'nmswing': ('BattleClass::SetNormalMagicAttack',
                lambda b, ac, m: MG.set_normal_magic_attack(b, _a(ac, m), _t(ac, m), m['int'], m['heal'],
                                                            m['base']) or 0),
    'atkstat': ('BattleClass::BSC_SetAttackStatus / BSC_ClearAttackStatus',
                lambda b, ac, m: (SA.bsc_set_attack_status(_a(ac, m), m['status']) if m['set']
                                  else SA.bsc_clear_attack_status(_a(ac, m))) or 0),
    'tnphys': ('BattleClass::SetTargetNormalPhysicAttack',
               lambda b, ac, m: SA.set_target_normal_physic_attack(b, _a(ac, m), m['heal']) or 0),
    'tnmagic': ('BattleClass::SetTargetNormalMagicAttack',
                lambda b, ac, m: SA.set_target_normal_magic_attack(b, _a(ac, m), m['int'], m['heal'],
                                                                   m['base']) or 0),
    'tacast': ('BattleClass::SetActionMagicAttack',
               lambda b, ac, m: SA.set_action_magic_attack(b, _a(ac, m)) or 0),
    'bscatk': ('BattleClass::BattleScriptExec (op 0x6E ATTACK)',
               lambda b, ac, m: _bscatk(b, ac, m)),
    'msint': ('BattleClass::CheckMagicStatusInterval',
              lambda b, ac, m: ST.check_magic_status_interval(b, _t(ac, m), m['k'])),
    'csint': ('BattleClass::CheckChrStatusInterval',
              lambda b, ac, m: ST.check_chr_status_interval(b, ac)),
    'atbwait': ('BattleClass::InitATBWait', lambda b, ac, m: ST.init_atb_wait(b, _t(ac, m)) or 0),
    'clsdead': ('BattleClass::ClsDeadChrStatus', lambda b, ac, m: ST.cls_dead_chr_status(b, _t(ac, m)) or 0),
    'guard': ('BattleClass::ClsChrGuard', lambda b, ac, m: DE.cls_chr_guard(b, _t(ac, m)) or 0),
    'clrcmd': ('BattleClass::ClearCommand', lambda b, ac, m: DE.clear_command(b, _t(ac, m)) or 0),
    'resetact': ('BattleClass::ResetAction', lambda b, ac, m: DE.reset_action(b, _t(ac, m)) or 0),
    'dropitem': ('BattleClass::AddDropItem', lambda b, ac, m: DE.add_drop_item(b, m['item']) or 0),
    'dropdata': ('BattleClass::AddEnemyDropData', lambda b, ac, m: DE.add_enemy_drop_data(b, _t(ac, m)) or 0),
    'dead': ('BattleClass::DeadBtlCharacter', lambda b, ac, m: DE.dead_btl_character(b, _t(ac, m), m['check']) or 0),
    'revive': ('BattleClass::ReturnBtlCharacter', lambda b, ac, m: DE.return_btl_character(b, _t(ac, m)) or 0),
    'btlend': ('BattleClass::CheckBattleEnd', lambda b, ac, m: DE.check_battle_end(b)),
    'endtype': ('BattleClass::GetBtlEndType', lambda b, ac, m: DE.get_btl_end_type(b)),
    'deadscript': ('BattleClass::CheckDeadScript', lambda b, ac, m: DE.check_dead_script(b)),
    'reflect': ('BattleClass::ReflectionDamage', lambda b, ac, m: DE.reflection_damage(b)),
    'dmgexec': ('BattleClass::DamageActionExec', lambda b, ac, m: DE.damage_action_exec(b)),
    'actwait': ('BattleClass::CheckActionWait', lambda b, ac, m: SC.check_action_wait(b)),
    'autoplayer': ('BattleClass::CheckPlayerAutoCommand', lambda b, ac, m: AU.check_player_auto_command(b, _t(ac, m))),
    'autoenemy': ('BattleClass::CheckEnemyAutoAction', lambda b, ac, m: AU.check_enemy_auto_action(b, _t(ac, m))),
    'setcmd': ('BattleClass::SetCommand', lambda b, ac, m: AU.set_command(b, _t(ac, m), m['cmd']) or 0),
    'automode': ('BattleClass::SetAutoModeCommand', lambda b, ac, m: _automode(b, ac, m)),
    'shake': ('BattleClass::ShakeExec', lambda b, ac, m: SCR.shake_exec(b, m['base']) or 0),
    'scrfx': ('BattleClass::ScreenEffectExec', lambda b, ac, m: SCR.screen_effect_exec(b, m['base']) or 0),
    'bgexec': ('BattleClass::BtlBgExec', lambda b, ac, m: SCR.btl_bg_exec(b) or 0),
    'result': ('BattleClass::BattleResult', lambda b, ac, m: VI.battle_result(b) or 0),
    'endbattle': ('BattleClass::EndBattle', lambda b, ac, m: VI.end_battle(b) or 0),
    'scene': ('BattleClass::BattleScene', lambda b, ac, m: _scene_call(b, m)),
    'tgtbuf': ('BattleClass::SetAtkTargetBuf', lambda b, ac, m: AU.set_atk_target_buf(
        b, m['mode'], ac[m.get('att', m['a'])], ac.get(m['chosen']) if m['chosen'] is not None else None,
        m['mask']) or 0),
    'tgtlist': ('BattleClass::CreateTargetIDList', lambda b, ac, m: _tgtlist(b, ac, m)),
    'startscript': ('BattleClass::StartBattleScript', lambda b, ac, m: _startscript(b, ac, m)),
    'startaction': ('BattleClass::SetStartAction', lambda b, ac, m: SC.set_start_action(
        b, _t(ac, m), m['action'], m['quiet']) or 0),
    'scadule': ('BattleClass::BattleScadule', lambda b, ac, m: SC.battle_scadule(b) or 0),
    'endaction': ('BattleClass::BattleScriptExec (END_ACTION 0xFF/0xFE)',
                  lambda b, ac, m: DE.end_action(b, m['bank'], m['mode'], _t(ac, m), m['op'] == 0xfe)),
    'sched': ('BattleClass::BattleScaduleMain', lambda b, ac, m: SC.battle_scadule_main(b, ac) or 0),
    'schedauto': ('BattleClass::BattleScaduleMain (auto actions native)',
                  lambda b, ac, m: SC.battle_scadule_main(b, ac) or 0),
    'basetimer': ('BattleClass::InitBaseTimer', lambda b, ac, m: SC.init_base_timer(b, ac) or 0),
    'startatb': ('BattleClass::SetStartATB', lambda b, ac, m: SC.set_start_atb(b, ac) or 0),
    'queue': ('BattleClass::AddCommandQueue / AddMenuQueue',
              lambda b, ac, m: (SC.add_menu_queue if m['menu'] else SC.add_command_queue)(b, _t(ac, m)) or 0),
    'caddst': ('BattleClass::CalcAddStatus',
               lambda b, ac, m: int(MG.calc_add_status(m['mask'], _t(ac, m), m['force']))),
    'cmstat': ('BattleClass::CalcMagicStatus',
               lambda b, ac, m: int(MG.calc_magic_status(b, _t(ac, m), m['k'], m['t_'], m['n']))),
    'setmdmg': ('BattleClass::SetMagicDamage', lambda b, ac, m: MG.set_magic_damage(b, _a(ac, m), _t(ac, m)) or 0),
    'setstat': ('BattleClass::SetMagicStatus',
                lambda b, ac, m: ST.set_magic_status(b, _t(ac, m), m['k'], m['t_'])),
    'addstatus': ('BattleClass::AddStatus', lambda b, ac, m: ST.add_status(b, _t(ac, m))),
    'clsstatus': ('BattleClass::ClsStatus', lambda b, ac, m: ST.cls_status(b, _t(ac, m)) or 0),
    'timer': ('BattleClass::CalcMyTimer', lambda b, ac, m: ST.calc_my_timer(b, _t(ac, m))),
    'apply': ('BattleClass::ReflectionDamageOne', lambda b, ac, m: ST.reflection_damage_one(b, _t(ac, m))),
    'settime': ('BattleClass::SetMagicStatusTime',
                lambda b, ac, m: ST.set_magic_status_time(b, _t(ac, m), m['idx'], m['t_'], m['force']) or 0),
}


def _bscatk(b, ac, m):
    def var(k):
        return m['vars'].get(str(k), 0)
    return SA.bsc_attack(b, ac.get(m['sel']) if m['sel'] < 13 else None, bytes.fromhex(m['code']), var,
                         SA.bsc_value_subset(b, ac, var), m['sel'])


def _startscript(b, ac, m):
    ok, pc = SC.start_battle_script(b, 0, _t(ac, m), m['mode'], m['sid'])
    return pc if ok else -1


def _scene_call(b, m):
    b.touch = m.get('touch', 0)
    VI.battle_scene(b)
    return 0


def _automode(b, ac, m):
    b.bag = {int(k): v for k, v in m.get('bag', {}).items()}
    AU.set_auto_mode_command(b, _t(ac, m))
    return 0


def _tgtlist(b, ac, m):
    lst = AU.create_target_id_list(b, m['kind'], m['flags'], ac.get(m['who']) if m['who'] is not None else None)
    v = lst[m['idx']] if m['idx'] < len(lst) else -99
    return s32((len(lst) << 8) | (v & 0xff))


def replay(vec: dict):
    """Run the model on one exported vector; return (ok, problems)."""
    bt, actors = decode_state(vec['state'])
    bt.native = frozenset(vec['args'].get('native', ()))
    _name, fn = MODEL_CALLS[vec['case']]
    ret = fn(bt, actors, vec['args'])
    got = result_state(bt, actors, ret, vec['state'])
    exp = vec['expect']
    probs = []
    if got['ret'] != exp['ret']:
        probs.append(f"ret {got['ret']} != {exp['ret']}")
    if got['rand_used'] != exp['rand_used']:
        probs.append(f"rand draws {got['rand_used']} != {exp['rand_used']}")
    if got['bc'] != exp['bc']:
        probs.append(f"battleclass {got['bc']} != {exp['bc']}")
    if got['hooks'] != exp['hooks']:
        probs.append(f"hooks {got['hooks']} != {exp['hooks']}")
    for k in ('cur_targets', 'targets', 'hit_by', 'loot', 'bcx', 'bcw', 'queues', 'extra', 'scene',
              'hook_args'):  # newer vectors only
        if k in exp and got[k] != exp[k]:
            probs.append(f'{k} {got[k]} != {exp[k]}')
    for s, v in exp['actors'].items():
        if got['actors'][s]['b'] != v['b']:
            probs.append(f'actor {s} bytes differ: {_run_diff(got["actors"][s]["b"], v["b"])}')
        if v['member'] is not None and got['actors'][s]['member'] != v['member']:
            probs.append(f'actor {s} member differs')
    return (not probs), probs


# ------------------------------------------------------------ derive cases ---

def replay_equip(vec: dict):
    """SetMemberEquipStatus vector: member + items + abilities -> member bytes."""
    d = vec['state']
    bt = A.Battle()
    bt.items = {int(k): A.Item(unruns(v, A.ITEM_SIZE)) for k, v in d['items'].items()}
    m = A.Member(unruns(d['member'], A.MEMBER_SIZE))
    abilities = {int(k): tuple(v) for k, v in d['abilities'].items()}
    mods = {int(k): v for k, v in d['mods'].items()}

    def passive(mm):
        mm.set32(0x124, d['f124'])
        mm.set32(0x12c, d['flags12c'])
        for k, v in mods.items():
            mm.set32(0x138 + 4 * k, v)
    m0 = bytes(m.b)
    DV.member_equip_status(bt, m, abilities, d['recollect'], d['job_mask'], passive)
    ok = changed(m0, m.b) == vec['expect']['member']
    return ok, ([] if ok else ['member bytes differ'])


# ----------------------------------------------- command menu / Memory cases ---
# GameClass-level state (ffd.battle.commands.GameState) + one actor + the
# BattleClass menu block; produced by tools/command_oracle.py.

def encode_game(gs, actor=None, menu=None) -> dict:
    return {
        'rand': list(gs.rng.raw),
        'members': {str(i): runs(m.b) for i, m in gs.members.items()},
        'member_count': gs.member_count,
        'abilities': {str(i): runs(a.b) for i, a in gs.abilities.items() if any(a.b)},
        'ability_count': gs.ability_count,
        'commands': {str(i): runs(c.b) for i, c in gs.commands.items() if any(c.b)},
        'items': {str(i): runs(it.b) for i, it in gs.items.items() if any(it.b)},
        'magic': {str(i): runs(m.b) for i, m in gs.magic.items() if any(m.b)},
        'magic_count': gs.magic_count,
        'inventory': [[k, v] for k, v in enumerate(gs.inventory) if v],
        'counts': {str(k): v for k, v in gs.counts.items()},
        'bag_side': gs.bag_side,
        'bag_abilities': {str(k): bytes(v).hex() for k, v in gs.bag_abilities.items()},
        'bag_magic': {str(k): bytes(v).hex() for k, v in gs.bag_magic.items()},
        'links': [list(x) for x in gs.magic_links],
        'memory': list(gs.memory),
        'pool': _trim([gs.pool_count] + list(gs.pool)),
        'actor': runs(actor.b) if actor is not None else None,
        'menu': runs(menu.b) if menu is not None else None,
    }


def _trim(xs):
    xs = list(xs)
    while xs and xs[-1] == 0:
        xs.pop()
    return xs


def decode_game(d):
    from . import commands as C
    gs = C.GameState(A.Rng(d['rand']))
    gs.members = {int(k): A.Member(unruns(v, A.MEMBER_SIZE)) for k, v in d['members'].items()}
    gs.member_count = d['member_count']
    gs.abilities = {int(k): C.Ability(unruns(v, C.ABILITY_SIZE)) for k, v in d['abilities'].items()}
    gs.ability_count = d['ability_count']
    gs.commands = {int(k): C.Command(unruns(v, C.COMMAND_SIZE)) for k, v in d['commands'].items()}
    gs.items = {int(k): A.Item(unruns(v, A.ITEM_SIZE)) for k, v in d['items'].items()}
    gs.magic = {int(k): A.Magic(unruns(v, A.MAGIC_SIZE)) for k, v in d['magic'].items()}
    gs.magic_count = d['magic_count']
    for k, v in d['inventory']:
        gs.inventory[k] = v
    gs.counts = {int(k): v for k, v in d['counts'].items()}
    gs.bag_side = d['bag_side']
    gs.bag_abilities = {int(k): bytes.fromhex(v) for k, v in d['bag_abilities'].items()}
    gs.bag_magic = {int(k): bytes.fromhex(v) for k, v in d['bag_magic'].items()}
    gs.magic_links = [tuple(x) for x in d['links']]
    gs.memory = list(d['memory'])
    pool = list(d['pool']) + [0] * (129 - len(d['pool']))
    gs.pool_count, gs.pool = pool[0], pool[1:]
    actor = A.Btlact(unruns(d['actor'], A.BTLACT_SIZE)) if d['actor'] is not None else None
    menu = C.MenuState(unruns(d['menu'], C.MenuState.SIZE)) if d['menu'] is not None else None
    return gs, actor, menu


def game_result(gs, actor, menu, ret, before) -> dict:
    """What a game-family call changed (compared field by field by replay_game)."""
    from . import commands as C
    out = {'ret': s32(ret), 'rand_used': gs.rng.pos,
           'hooks': [list(h) for h in gs.hooks],
           'members': {}, 'pool': _trim([gs.pool_count] + list(gs.pool)),
           'list': list(gs.list), 'memory': list(gs.memory)}
    for k, m in gs.members.items():
        m0 = before['members'].get(str(k))
        out['members'][str(k)] = changed(unruns(m0, A.MEMBER_SIZE) if m0 is not None
                                         else bytes(A.MEMBER_SIZE), m.b)
    out['actor'] = changed(unruns(before['actor'], A.BTLACT_SIZE), actor.b) if actor is not None else None
    out['menu'] = changed(unruns(before['menu'], C.MenuState.SIZE), menu.b) if menu is not None else None
    return out


def _game_calls():
    from . import commands as C
    return {
        'btlability': ('BattleClass::SetBtlPlayerAbility',
                       lambda gs, a, mn, m: C.set_btl_player_ability(gs, a) or 0),
        'abiluse': ('BattleClass::IsAbilityUse',
                    lambda gs, a, mn, m: int(C.is_ability_use(gs, a, m['cmd']))),
        'menucmd': ('BattleClass::CheckBattleMenuCommand',
                    lambda gs, a, mn, m: C.check_battle_menu_command(gs, mn, a) or 0),
        'selcmd': ('BattleClass::StartSelectCommand',
                   lambda gs, a, mn, m: C.start_select_command(gs, mn, a) or 0),
        'mklist': ('GameClass::MakeListToCommand',
                   lambda gs, a, mn, m: C.make_list_to_command(gs, gs.member_of(m['idx']), m['cmd'],
                                                               m['p3'], m['p4'])),
        'alearn': ('GameClass::IsAbilityLearn',
                   lambda gs, a, mn, m: int(C.is_ability_learn(gs, m['idx'], m['aid']))),
        'mlearn': ('GameClass::IsMagicLearn',
                   lambda gs, a, mn, m: int(C.is_magic_learn(gs, gs.member_of(m['idx']), m['spell']))),
        'memory': ('GameClass::SetMemory/GetMemory/CheckMemory',
                   lambda gs, a, mn, m: {'set': lambda: C.set_memory(gs, m['k'], m['v']),
                                         'get': lambda: C.get_memory(gs, m['k']),
                                         'check': lambda: int(C.check_memory(gs, m['k']))}[m['op']]()),
        'memedit': ('MenuClass::UpdateMemoryParam',
                    lambda gs, a, mn, m: C.update_memory_param(gs, m['cursor'], m['deltas'], m['used']) or 0),
        'partymem': ('FieldClass::SetPartyMemoryParam',
                     lambda gs, a, mn, m: C.set_party_memory_param(gs, m['k'], m['v'], m['abs']) or 0),
    }


def replay_game(vec: dict):
    """Run the model on one command/Memory vector; return (ok, problems)."""
    gs, actor, menu = decode_game(vec['state'])
    _name, fn = _game_calls()[vec['case']]
    ret = fn(gs, actor, menu, vec['args'])
    got = game_result(gs, actor, menu, ret, vec['state'])
    exp = vec['expect']
    probs = [f'{k}: {got[k]!r:.120} != {exp[k]!r:.120}'
             for k in ('ret', 'rand_used', 'hooks', 'pool', 'memory', 'actor', 'menu')
             if got[k] != exp[k]]
    if exp.get('list') is not None and got['list'] != exp['list']:
        probs.append(f"list {got['list'][:12]} != {exp['list'][:12]}")
    for k, v in exp['members'].items():
        if got['members'].get(k, []) != v:
            probs.append(f'member {k} differs')
    return (not probs), probs


# ------------------------------------------------------------ whole actions ---
#
# ``tools/action_oracle.py`` runs the ORIGINAL BattleScadule frame after frame
# (every gameplay routine native, presentation stubbed) from a synthetic battle
# state with an action, a script or a reaction pending; an action vector stores
# that state, the number of frames and everything the frames changed.  Schema:
# ``fforacle.battle.action/1`` (docs/development/conformance_vectors.md).

#: BattleClass routines the whole-action cases run natively (demangled names; the
#: oracle adds the base resolution routines of ``battle_oracle.NATIVE``).
ACTION_NATIVE = (
    'ShakeExec', 'BtlBgExec', 'BattleScaduleWin', 'BattleScaduleLose', 'BattleScaduleEnd',
    'BattleScaduelTelepo', 'BattleScadule', 'DamageActionExec', 'ReflectionDamage', 'ReflectionDamageOne',
    'ChrActionExec', 'BattleScriptExec', 'BattleScaduleMain', 'CheckChrStatusInterval',
    'CheckCounter', 'CheckBattleEnd',
    'ChrActionStart', 'ChrActionAttack', 'ChrActionMagic', 'ChrActionMagicUse',
    'ChrActionPlayMagicEffect', 'ChrActionProtection', 'ChrActionRibra', 'ChrActionMoveBasePos',
    'ChrActionEnd', 'EneActionStart', 'EneActionTransform', 'EneActionReturn', 'EneActionDead',
    'EneActionBossDead', 'EneActionZanntetuDead', 'EneActionSwap', 'ActionMyExprosion',
    'ActionChainExprosion',
    'SetPlayAction', 'SetStartAction', 'ResetAction', 'InitATBWait', 'ClsDeadChrStatus',
    'ClearCommand', 'ClsChrGuard', 'AddCommandQueue', 'AddMenuQueue', 'DeadBtlCharacter',
    'ReturnBtlCharacter', 'AddEnemyDropData', 'AddDropItem', 'CheckEnemyPosition',
    'CheckInvokeFusion', 'MoveBasePos', 'SetAtkTargetBuf', 'SetRandomTarget', 'CreateTargetIDList',
    'CheckProtect', 'CheckClitical', 'SetMagicTarget', 'SetMagicHit', 'SetTargetMagicDamage',
    'CheckRefrec', 'CalcActivateParam', 'CalcMagicUseLostValue', 'GetMagicUseLostValue',
    'IsMagicUse', 'StartBattleScript', 'BSC_SetAction', 'BSC_SetTarget',
    'CheckPlayerAutoCommand', 'CheckEnemyAutoAction', 'SetCommand',
    'SetEnemyTransformStatus', 'SetPlayerTransform',
    'CheckEscape', 'IsEscapeOK', 'IsChrAction', 'IsBtlWait', 'BattleScaduleEscape', 'InitBtlStatus',
    # base resolution routines (battle_oracle.NATIVE)
    'CalcElementPoint', 'CalcRacePoint', 'CalcRevisionDmg', 'IsAtkRangeBack', 'CheckEquipFlag',
    'GetCharacterParam', 'CalcPhysicAttackDmg', 'IsPhysicAttackHit', 'CalcAttackAddStatus',
    'AddDamageHP', 'AddDamageMP', 'CheckDamageHPMax', 'CheckDamageMPMax', 'CalcTargetDivDamage',
    'IsMagicHit', 'CalcMagicDmg', 'CalcNormalMagicAttackDmg', 'SetUseWeaponParam',
    'CalcMagicHpDamage', 'CalcMagicMpDamage', 'CalcAddStatus', 'CalcMagicStatus',
    'SetMagicStatus', 'SetMagicStatusTime', 'AddStatus', 'ClsStatus', 'CalcMyTimer',
    'AddSlowlyStone', 'SetBtlEquipParam', 'SetTarget', 'SetNormalPhysicAttack',
    'SetNormalMagicAttack', 'SetMagicDamage', 'BSC_SetAttackStatus', 'BSC_ClearAttackStatus',
    'SetTargetNormalPhysicAttack', 'SetTargetNormalMagicAttack', 'SetActionMagicAttack',
    'CheckMagicStatusInterval',
    'SetBtlPlayerParam', 'SetMemberStatus',                 # BSC JOIN_PARTY
    'InitBtlPlayerParam', 'SetBtlEnemyParam', 'AppearBtlCharacter', 'SetStartATB',  # InitBtl
    'GameClass::GetPartyMemberID',
    'CalcBattleFieldParam',                                 # songs / dances (the side tables)
    'IsAbilityUse', 'GameClass::LearnMagic', 'GameClass::IsMagicLearn',  # Fusion
    'GameClass::IsUseMagic', 'GameClass::GetFusionData', 'GameClass::IsAbilityLearn',
    # battle scripts (bsc_exec): the BattleClass side of the ops
    'BSC_GetFlag', 'BSC_SetFlag', 'BSC_GetValue', 'BSC_SetValue', 'BSC_GetParamValue',
    'BSC_SetParamValue', 'BSC_GetStatus', 'BSC_SetStatus', 'BSC_SearchCharacter',
    'BSC_GetOtherValue', 'BSC_SetOtherValue', 'BSC_GetItemParam', 'BSC_SetItemParam',
    'BSC_SetEventStartParam',
)

#: BattleClass scalars only the whole-action vectors carry (name -> (offset, size)).
BCX2 = {'msg_on': (0x7c6c, 1), 'msg_icon': (0x7d74, 4), 'cover_count': (0x7f78, 4),
        # escape / frame gate (ffd.battle.escape)
        'escape_count': (0x7e84, 4), 'escape_frames': (0x7e88, 4), 'main_state': (0x6dec, 4),
        'bottom_msg': (0x7d78, 1), 'bottom_msg2': (0x7d79, 1), 'result_wait': (0x38, 1),
        'result_wait_mode': (0x3f, 1), 'result_wait_timer': (0x40, 4), 'screen_fx1': (0x50, 4),
        'screen_fx2': (0xa8, 4), 'fx2_ac': (0xac, 4), 'fx2_b0': (0xb0, 4), 'fx2_b4': (0xb4, 4),
        'fx2_b8': (0xb8, 4), 'fx2_bc': (0xbc, 4), 'fx2_c0': (0xc0, 4),
}
#: BattleClass scalars the battle-script ops write, carried in ``aux['bsc']['bcx']`` (only by
#: vectors that have ``aux['bsc']`` — kind ``ai``)
BSC_BCX = {'bsc_x6e7b': (0x6e7b, 1), 'bsc_other100': (0x8bc4, 4), 'party_joins': (0x7dfc, 4),
           'fx1_54': (0x54, 4), 'fx1_58': (0x58, 4), 'fx1_5c': (0x5c, 4), 'fx1_60': (0x60, 4),
           'fx1_64': (0x64, 4), 'fx1_68': (0x68, 4),
           'evp_on': (0x81a8, 1), 'evp_a': (0x81ac, 4), 'evp_b': (0x81b0, 4), 'evp_c': (0x81b4, 4),
           'shake_e4': (0xe4, 4), 'shake_e8': (0xe8, 4), 'shake_ec': (0xec, 4), 'shake_f0': (0xf0, 4),
           'shake_f4': (0xf4, 4), 'shake_f8': (0xf8, 4), 'shake_fc': (0xfc, 4),
           'exp_total': (0x7e04, 4), 'gil_total': (0x7e08, 4), 'ap_total': (0x7e0c, 4),
           'stolen_gil': (0x7e10, 4), 'stolen_item': (0x7e14, 4)}
#: battle-script arrays carried in ``aux['bsc']`` (sizes the oracle installs / reads back)
BSC_VARS, BSC_FLAGS = 128, 128        # BC+0x87cc s32[128] (ends where TARGET_SAVE starts), BC+0x874c u8[128]


def encode_aux(bt, actors) -> dict:
    """The state an action vector adds to :func:`encode_state`."""
    return {
        'frames': [None if f is None else dict(f) for f in bt.frames],
        'bsc_image': bytes(bt.bsc_image).hex(),
        'bsc_offsets1': {str(k): v for k, v in sorted(bt.bsc_offsets1.items())},
        'move_results': list(bt.move_results),
        'bag': {str(k): v for k, v in sorted(bt.bag.items())},
        'obj_pos': {str(s): [float(v) for v in a.obj_pos] for s, a in actors.items() if a.obj_pos is not None},
        'obj_box': {str(s): [float(v) for v in a.obj_box] for s, a in actors.items() if a.obj_box is not None},
        'alt': [_slot(x) for x in bt.alt_targets],
        'bcx2': {k: getattr(bt, k) for k in BCX2},
        'fusion_count': bt.fusion_count,
        **({'fusion': {'recs': [list(x) for x in bt.fusions], 'bag_side': bt.bag_side,
                       'bag_magic': {str(k): bytes(v).hex() for k, v in sorted(bt.bag_magic.items())},
                       'bag_abilities': {str(k): bytes(v).hex() for k, v in sorted(bt.bag_abilities.items())},
                       'links': [list(x) for x in bt.magic_links]}}
           if (bt.fusions or bt.bag_magic or bt.bag_abilities or bt.magic_links) else {}),
        'present_actors': sorted(int(s) for s in actors),
        'escape_held': bt.escape_held,
        **({'win': encode_win(bt)} if (bt.phase in (3, 4, 6, 7) or bt.win_learned or bt.gc_results) else {}),
        **({'start': encode_start(bt)} if getattr(bt, 'driver', None) == 'initbtl' else {}),
    }


def encode_start(bt) -> dict:
    """InitBtl inputs (``ffd.battle.start``): the formation, its script and party table, the
    GameClass party table and speed settings, the BGM, the model sizes, the object pool."""
    return {'formation': [list(e) for e in bt.formation],
            'formation_script': bt.formation_script,
            'formation_party': None if bt.formation_party is None else [list(e) for e in bt.formation_party],
            'party_ids': list(bt.party_ids), 'battle_speed': bt.battle_speed, 'msg_speed': bt.msg_speed,
            'battle_bgm': bt.battle_bgm, 'game_mode': bt.game_mode, 'obj_pool': bt.obj_pool,
            'model_boxes': [[k[0], k[1], v[0], v[1]] for k, v in sorted(bt.model_boxes.items())],
            'start_flags': bt.start_flags,
            'monsters': {str(k): runs(m.b) for k, m in sorted(bt.monsters.items())},
            'roster': {str(k): runs(m.b) for k, m in sorted(bt.roster.items())}}


#: GameClass calls of the victory phase compared with their arguments (aux ``win.gc_calls``)
WIN_CALLS = ('GameClass::AddMoney', 'GameClass::AddExp', 'GameClass::LevelUp', 'GameClass::AddAp',
             'GameClass::IsMemberAddApEnable', 'GameClass::GetJobData', 'GameClass::GetPassiveAbilityData')


def encode_win(bt) -> dict:
    """The victory-phase inputs (``ffd.battle.victory``): BC+0x3c..+0x3e, BC+0x7dd4, battle var 0, the GameClass learned list and the stubbed answers."""
    return {'x3c': list(bt.result_x3c), 'encounter_flags': bt.encounter_flags, 'return_mode': bt.return_mode,
            'var0': bt.bsc_vars.get(0, 0), 'learned': [list(x) for x in bt.win_learned],
            'gc_results': {k: list(v) for k, v in sorted(bt.gc_results.items())}}


def _win_result(bt) -> dict:
    return {'x3c': list(bt.result_x3c), 'return_mode': s32(bt.return_mode),
            'var0': s32(bt.bsc_vars.get(0, 0)),
            'gc_calls': [list(h) for h in bt.hooks if h[0] in WIN_CALLS]}


def encode_bsc(bt, inputs: bool = False) -> dict:
    """The battle-script state (kind ``ai`` vectors): battle vars / flags, TARGET_SAVE
    slots, the TARGET 0xFE source list and the :data:`BSC_BCX` scalars."""
    d = {'bcx': {k: getattr(bt, k) & (0xff if size == 1 else 0xFFFFFFFF) for k, (_o, size) in BSC_BCX.items()},
         'vars': {str(k): v for k, v in sorted(bt.bsc_vars.items()) if v},
         'flags': {str(k): v for k, v in sorted(bt.bsc_flags.items()) if v},
         'tsave': {str(i): v for i, v in enumerate(bt.tsave) if v},
         'tpad': bytes(bt.tsave_pad).hex(),
         **({'ui_auto': bt.ui_auto} if bt.ui_auto is not None else {}),
         'saved': [_slot(x) for x in bt.saved_targets]}
    if inputs:                          # state only: the join roster and GameClass+8
        d['game_mode'] = bt.game_mode
        d['obj_pool'] = bt.obj_pool
        d['roster'] = {str(k): runs(m.b) for k, m in sorted(bt.roster.items())
                       if not any(x.member is m for x in bt.actors.values())}
    return d


def apply_aux(bt, actors, aux: dict) -> None:
    bt.frames = [None if f is None else dict(f) for f in aux['frames']]
    bt.bsc_image = bytes.fromhex(aux['bsc_image'])
    bt.bsc_offsets1 = {int(k): v for k, v in aux['bsc_offsets1'].items()}
    bt.move_results = list(aux['move_results'])
    bt.move_pos = 0
    bt.bag = {int(k): v for k, v in aux['bag'].items()}
    for k, v in aux['obj_pos'].items():
        object.__setattr__(actors[int(k)], 'obj_pos', [float(x) for x in v])
    for k, v in aux['obj_box'].items():
        object.__setattr__(actors[int(k)], 'obj_box', tuple(float(x) for x in v))
    bt.alt_targets = [actors[s] if s is not None else None for s in aux['alt']]
    for k, v in aux['bcx2'].items():
        setattr(bt, k, v)
    bt.fusion_count = aux['fusion_count']
    f = aux.get('fusion')
    if f:
        bt.fusions = [tuple(x) for x in f['recs']]
        bt.bag_side = f['bag_side']
        bt.bag_magic = {int(k): bytes.fromhex(v) for k, v in f['bag_magic'].items()}
        bt.bag_abilities = {int(k): bytes.fromhex(v) for k, v in f.get('bag_abilities', {}).items()}
        bt.magic_links = [tuple(x) for x in f['links']]
    bt.escape_held = aux.get('escape_held', 0)
    st = aux.get('start')
    if st:
        bt.formation = [tuple(e) for e in st['formation']]
        bt.formation_script = st['formation_script']
        bt.formation_party = None if st['formation_party'] is None else [list(e) for e in st['formation_party']]
        bt.party_ids = list(st['party_ids'])
        bt.battle_speed, bt.msg_speed = st['battle_speed'], st['msg_speed']
        bt.battle_bgm, bt.game_mode, bt.obj_pool = st['battle_bgm'], st['game_mode'], st['obj_pool']
        bt.model_boxes = {(a, b): (w, h) for a, b, w, h in st['model_boxes']}
        bt.start_flags = st['start_flags']
        bt.monsters = {int(k): A.Monster(bytearray(unruns(v, A.MONSTER_SIZE))) for k, v in st['monsters'].items()}
        bt.roster = {int(k): A.Member(bytearray(unruns(v, A.MEMBER_SIZE))) for k, v in st['roster'].items()}
        bt._roster_linked = True
    w = aux.get('win')
    if w:
        bt.result_x3c = list(w['x3c'])
        bt.encounter_flags = w['encounter_flags']
        bt.return_mode = s32(w.get('return_mode', 0))
        if w['var0']:
            bt.bsc_vars[0] = s32(w['var0'])
        bt.win_learned = [tuple(x) for x in w['learned']]
        bt.gc_results = {k: list(v) for k, v in w['gc_results'].items()}
        bt.gc_pos = {}
    b = aux.get('bsc')
    if b:
        bt.bsc_vars = {int(k): v for k, v in b['vars'].items()}
        bt.bsc_flags = {int(k): v for k, v in b['flags'].items()}
        bt.tsave = [0] * A.TSAVE_WORDS
        for i, v in b['tsave'].items():
            bt.tsave[int(i)] = s32(v)
        bt.tsave_pad = bytearray.fromhex(b.get('tpad', '00' * 6))
        bt.ui_auto = b.get('ui_auto')
        bt.game_mode = b.get('game_mode', 0)
        bt.obj_pool = b.get('obj_pool')
        bt.roster = {int(k): A.Member(bytes(unruns(v, A.MEMBER_SIZE))) for k, v in b.get('roster', {}).items()}
        bt.saved_targets = [actors[s] if s is not None else None for s in b['saved']]
        for k, v in b.get('bcx', {}).items():
            size = BSC_BCX[k][1]
            setattr(bt, k, v if size == 1 else s32(v))


def action_result(bt, actors, before) -> dict:
    """What a whole-action run changed (compared by :func:`replay_action`)."""
    out = result_state(bt, actors, 0, before)
    out.pop('ret')
    out['aux'] = {
        'frames': [None if f is None else dict(f) for f in bt.frames[:max(0, bt.script_top + 1)]],
        'obj_pos': {str(s): [float(v) for v in a.obj_pos] for s, a in actors.items() if a.obj_pos is not None},
        'alt': [_slot(x) for x in bt.alt_targets[:13]],
        'bcx2': {k: getattr(bt, k) & (0xff if BCX2[k][1] == 1 else 0xFFFFFFFF) for k in BCX2},
        'side': [[s32(v) for v in row] for row in bt.side_mod] + [[s32(v) for v in row] for row in bt.side_mod2],
        'moves_used': bt.move_pos,
        'item_calls': [list(h[1:]) for h in bt.hooks if h[0] == 'GameClass::AddItem'],
        'messages': [h[1] for h in bt.hooks if h[0] == 'GameClass::GetSystemMessage' and len(h) > 1],
        'escape_held': bt.escape_held & 0xff,
        'bsc': encode_bsc(bt),
        'win': _win_result(bt),
        'obj_box': {str(s): [float(v) for v in a.obj_box] for s, a in actors.items() if a.obj_box is not None},
        'start': {'enemy_count': s32(bt.enemy_count), 'party_joins': s32(bt.party_joins),
                  'time_unit': s32(bt.time_unit), 'msg_unit': s32(bt.msg_unit),
                  'start_flags': bt.start_flags & 0xFFFFFFFF, 'phase': bt.phase & 0xFFFFFFFF,
                  'main_state': bt.main_state & 0xFFFFFFFF, 'enemy_turns': s32(bt.enemy_turns),
                  'escape_frames': s32(bt.escape_frames),
                  'pool_left': bt.obj_pool if bt.obj_pool is not None else -1},
    }
    return out


def run_action_model(bt, n_frames: int, driver: str = 'scadule', inputs=()) -> None:
    """Drive the model like the oracle drove the original: ``scadule`` = BattleScadule
    per frame; ``escape`` = BattleMain's gate (the Escape-button input, CheckEscape →
    IsBtlWait → BattleScadule) per frame; ``init`` = one InitBtlStatus."""
    from . import escape as ES
    if driver == 'init':
        ES.init_btl_status(bt)
        return
    if driver == 'initbtl':
        from . import start as STT
        STT.init_btl(bt)
        return
    if driver == 'frames':
        for _ in inputs:
            SC.battle_scadule(bt)
        return
    if driver == 'escape':
        for held in inputs:
            bt.escape_held = held
            ES.battle_frame(bt)
        return
    for _ in range(n_frames):
        SC.battle_scadule(bt)


def _diff_into(probs, name, g, v):
    """Append ``name got != want`` lines, naming the differing entries of nested dicts."""
    if g == v:
        return
    if isinstance(v, dict) and isinstance(g, dict):
        for kk in sorted(set(v) | set(g), key=str):
            _diff_into(probs, f'{name}.{kk}', g.get(kk), v.get(kk))
    else:
        probs.append(f'{name} {g} != {v}')


def replay_action(vec: dict):
    """Replay one whole-action vector on the model; return (ok, problems)."""
    bt, actors = decode_state(vec['state'])
    apply_aux(bt, actors, vec['state']['aux'])
    bt.native = frozenset(ACTION_NATIVE)
    if vec.get('needs_so_tables'):
        from .bsc_exec import load_color_table
        bt.color_table = load_color_table()
        if bt.color_table is None:
            return None, ['needs GameClass::_color_tbl from libjniproxy.so (FFD_LIBJNIPROXY)']
    exp = vec['expect']
    probs = []
    try:
        run_action_model(bt, exp['n_frames'], vec.get('driver', 'scadule'), vec.get('inputs', ()))
    except NotImplementedError as e:          # a path the model does not cover (vector marks it)
        return False, [f'not modelled: {e}']
    got = action_result(bt, actors, vec['state'])
    if got['hooks'] != exp['hooks']:
        probs.append(_hook_diff(got['hooks'], exp['hooks']))
    for k in ('rand_used', 'bc', 'cur_targets', 'targets', 'hit_by', 'loot', 'bcx', 'queues', 'extra'):
        if got[k] != exp[k]:
            probs.append(f'{k} {got[k]} != {exp[k]}')
    if 'bcw' in exp and got['bcw'] != exp['bcw']:
        probs.append(f"bcw {got['bcw']} != {exp['bcw']}")
    if 'hook_args' in exp and got['hook_args'] != exp['hook_args']:
        probs.append(f"hook_args {got['hook_args']} != {exp['hook_args']}")
    for s, v in exp['actors'].items():
        if got['actors'][s]['b'] != v['b']:
            probs.append(f'actor {s} bytes differ: {_run_diff(got["actors"][s]["b"], v["b"])}')
        if got['actors'][s]['member'] != v['member']:
            probs.append(f'member {s} differs: '
                         + (_run_diff(got['actors'][s]['member'] or [], v['member'] or [])))
    for k, v in exp['aux'].items():
        _diff_into(probs, f'aux {k}', got['aux'].get(k), v)
    return not probs, probs
