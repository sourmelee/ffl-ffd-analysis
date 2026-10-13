"""Exported Ability / Job / Formation vectors (``tests/fixtures/menu_ability_vectors.json``,
schema ``fforacle.menus.ability/1``): encoding and replay against :mod:`ffd.menus.ability`.

A vector is ``{case, routine, args, state, expect}``.  ``state`` is a synthetic
:class:`ffd.menus.ability.AbilityWorld`: everything the field-use vectors hold
(``ffd.menus.use_vectors``) plus ``levels`` (hex of the boot §8 level table) and, for the
Formation screen, ``form`` (the touch list: ``[chosen, row, drag row, drag item, marks]``).
``expect`` holds the GameClass bytes that changed (``gc``), the return value (``ret``), the
recorded calls (``hooks``), the ``GetRand`` values used (``rand_used``) and, for the
Formation screen, the touch list's row highlights (``form``).
"""

from __future__ import annotations

from typing import Callable, Dict, Tuple

from ..battle.vectors import changed
from . import ability as A
from . import use_vectors as UV
from .vectors import ret_value

SCHEMA = 'fforacle.menus.ability/1'


def _inp(a):
    return A.Input(a['repeat'], a['trigger'], a['touch'], a['icon'], a['slide'], a['dialog'])


def _form(w, a):
    return A.formation_func(w, _inp(a), w.form)


#: case -> (original routine, return kind, model call)
CALLS: Dict[str, Tuple[str, str, Callable]] = {
    'setslot': ('GameClass::SetMemberSlotAbility', 'u8',
                lambda w, a: A.set_member_slot_ability(w, w.m(a['chara']), a['cell'], a['aid'])),
    'addslot': ('GameClass::AddMemberSlotAbility', 'u8',
                lambda w, a: A.add_member_slot_ability(w, w.m(a['chara']), a['aid'])),
    'release': ('GameClass::ReleaseMemberSlotAbility', 'u8',
                lambda w, a: A.release_member_slot_ability(w, w.m(a['chara']), a['cell'])),
    'fits': ('GameClass::IsSetMemberSlotAbility', 'u8',
             lambda w, a: A.is_set_member_slot_ability(w, w.m(a['chara']), a['cell'], a['aid'])),
    'upper': ('GameClass::IsSetMemberSlotAbilityToUpper', 'int',
              lambda w, a: A.is_set_member_slot_ability_to_upper(w, w.m(a['chara']), a['cell'], a['aid'])),
    'initslot': ('GameClass::InitMemberAbilitySlot', 'void',
                 lambda w, a: A.init_member_ability_slot(w, w.m(a['chara']), bool(a['reset']))),
    'sellist': ('GameClass::CreateMemberSelectAbilityList', 'int',
                lambda w, a: A.create_member_select_ability_list(w, w.m(a['chara']), bool(a['commands']))),
    'sortlist': ('GameClass::SortMemberSelectAbilityList', 'void',
                 lambda w, a: A.sort_member_select_ability_list(w, w.m(a['chara']), a['mode'])),
    'setcheck': ('GameClass::MakeList_AbilitySetCheck', 'void',
                 lambda w, a: A.make_list_ability_set_check(w, w.m(a['chara']))),
    'ischeck': ('GameClass::IsAbilitySetCheck', 'int', lambda w, a: A.is_ability_set_check(w, a['aid'])),
    'jobstatus': ('GameClass::SetJobStatus', 'void',
                  lambda w, a: A.set_job_status(w, w.m(a['chara']), bool(a['init']))),
    'changejob': ('GameClass::ChangeJob', 'u8',
                  lambda w, a: A.change_job(w, w.m(a['chara']), a['job'], bool(a['unequip']))),
    'allmaster': ('GameClass::IsJobAllMaster', 'u8', lambda w, a: A.is_job_all_master(w, w.m(a['chara']))),
    'learnjob': ('GameClass::IsLearnJob', 'u8', lambda w, a: A.is_learn_job(w, a['job'])),
    'menulist': ('MenuClass::CreateSelectAbilityList', 'void',
                 lambda w, a: A.create_select_ability_list(w, w.m(a['chara']))),
    'joblist': ('MenuClass::CreateJobList', 'void', lambda w, a: A.create_job_list(w, w.m(a['chara']))),
    'lvmax': ('MenuClass::GetMemberJobLvMax', 'int', lambda w, a: A.get_member_job_lv_max(w, a['job'])),
    'jobmaster': ('MenuClass::check_jobMaster', 'u8',
                  lambda w, a: A.check_job_master(w, w.m(a['chara']), a['job'])),
    'joballmaster': ('MenuClass::check_jobAllMaster', 'u8',
                     lambda w, a: A.check_job_all_master(w, w.m(a['chara']))),
    'abilityfunc': ('MenuClass::AbilityFunc', 'int', lambda w, a: A.ability_func(w, _inp(a))),
    'jobfunc': ('MenuClass::JobFunc', 'int', lambda w, a: A.job_func(w, _inp(a))),
    'formfunc': ('MenuClass::FormationFunc', 'void', _form),
    'open': ('MenuClass::InitMenuMode', 'u8',
             lambda w, a: {1: lambda: A.open_job_screen(w, bool(a['reset'])),
                           2: lambda: A.open_ability_screen(w, bool(a['reset'])),
                           7: lambda: A.open_formation_screen(w, bool(a['first']), bool(a['reset']))}[a['mode']]()),
}


def encode_world(w: A.AbilityWorld) -> dict:
    d = UV.encode_world(w)
    d['levels'] = bytes(w.levels).hex()
    if getattr(w, 'form', None) is not None:
        d['form'] = w.form.to_json()
    return d


def decode_world(s: dict) -> A.AbilityWorld:
    u = UV.decode_world(s)
    w = A.AbilityWorld(u.gc, u.jobs, u.abilities, u.passive, u.magic, u.commands, u.cmd_list,
                       u.cmd_on, u.links, u.rand_values, u.save_enabled, u.teleport_enabled,
                       u.dialog_result, bytes.fromhex(s['levels']))
    w.widget = u.widget
    w.form = A.FormWidget.from_json(s['form']) if 'form' in s else None
    return w


def run(vec: dict):
    """Run the model on a vector's state; returns (world after, return value)."""
    w = decode_world(vec['state'])
    _routine, kind, fn = CALLS[vec['case']]
    r = fn(w, vec['args'])
    return w, ret_value(kind, int(r or 0))


def expect_of(w0: A.AbilityWorld, w: A.AbilityWorld, ret: int, hooks) -> dict:
    exp = {'gc': changed(w0.gc, w.gc), 'ret': ret, 'hooks': hooks, 'rand_used': w.rand_used}
    if getattr(w, 'form', None) is not None:
        exp['form'] = list(w.form.marks)
    return exp


def replay(vec: dict):
    """(ok, problems) for one vector."""
    w0 = decode_world(vec['state'])
    w, r = run(vec)
    got = expect_of(w0, w, r, [list(h) for h in w.hooks])
    exp = vec['expect']
    probs = []
    for k in sorted(set(got) | set(exp)):
        if got.get(k) != exp.get(k):
            if k == 'gc':
                from ..battle.vectors import _run_diff
                probs.append('gc ' + _run_diff(got['gc'], exp['gc']))
            else:
                probs.append(f'{k} {got.get(k)} != {exp.get(k)}')
    return not probs, probs
