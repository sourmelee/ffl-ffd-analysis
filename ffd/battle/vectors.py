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


def unruns(rs, size) -> bytearray:
    b = bytearray(size)
    for off, hx in rs:
        chunk = bytes.fromhex(hx)
        b[off:off + len(chunk)] = chunk
    return b


# ------------------------------------------------------------------ state ---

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
    }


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
                                  if a.member is not None else None)}
    return {'ret': s32(ret), 'rand_used': bt.rng.pos,
            'bc': [bt.flags_7df0 & 0xFFFFFFFF, bt.field_magic & 0xFFFFFFFF, bt.wait_count & 0xFFFFFFFF],
            'hooks': [h[0] for h in bt.hooks], 'actors': out}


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


def replay(vec: dict):
    """Run the model on one exported vector; return (ok, problems)."""
    bt, actors = decode_state(vec['state'])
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
    for s, v in exp['actors'].items():
        if got['actors'][s]['b'] != v['b']:
            probs.append(f'actor {s} bytes differ')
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
