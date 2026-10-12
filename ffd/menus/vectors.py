"""Exported equipment-rule vectors (``tests/fixtures/menu_equip_vectors.json``, schema
``fforacle.menus.equip/1``): encoding and replay against :mod:`ffd.menus.equip`.

A vector is ``{case, routine, args, state, expect}``.  ``state`` is a synthetic world:
``gc`` (runs of the GameClass image — members, items, the bag, the party table, MenuClass
fields), ``jobs`` / ``abilities`` (runs of the two tables) and ``passive`` (member index →
:class:`ffd.menus.equip.Passive`).  ``expect`` holds the GameClass bytes that changed
(``gc``), the return value (``ret``) and the recorded calls (``hooks``: sound effects,
dialogs, debug prints).  Pointer words and the QuickSort work stack are not part of the image.
"""

from __future__ import annotations

from typing import Callable, Dict, Tuple

from ..battle.vectors import changed, runs, unruns
from . import equip as E

SCHEMA = 'fforacle.menus.equip/1'

#: case -> (original routine, return kind, model call)
CALLS: Dict[str, Tuple[str, str, Callable]] = {
    'isequip': ('MenuClass::IsEquip', 'u8',
                lambda w, a: E.is_equip(w, a['item'], a['part'], a['chara'], bool(a['battle']))),
    'partequip': ('MenuClass::IsPartEquip', 'int', lambda w, a: E.is_part_equip(w, a['part'], a['chara'])),
    'bothhand': ('MenuClass::IsBothHand', 'int', lambda w, a: E.is_both_hand(w, a['part'], a['chara'])),
    'equip': ('MenuClass::Equip', 'int', lambda w, a: E.equip(w, a['item'], a['part'], a['chara'])),
    'unequip': ('MenuClass::UnEquip', 'int', lambda w, a: E.unequip(w, a['part'], a['chara'])),
    'takeoff': ('MenuClass::EquipTakeOffAll', 'int', lambda w, a: E.equip_take_off_all(w, a['pos'])),
    'cantakeoff': ('MenuClass::IsEquipTakeOffAll', 'int', lambda w, a: E.is_equip_take_off_all(w, a['chara'])),
    'sort': ('MenuClass::MakeSort', 'void',
             lambda w, a: E.make_sort(w, a['part'], a['chara'], bool(a['remove']), a['flags'])),
    'strong': ('MenuClass::SetEquipStrong', 'int', lambda w, a: E.set_equip_strong(w, a['chara'])),
    'strongab': ('MenuClass::SetEquipStrongForAbility', 'u8',
                 lambda w, a: int(E.set_equip_strong_for_ability(w, a['chara']))),
    'preview': ('MenuClass::CalcAfterEquipStatus', 'void',
                lambda w, a: E.calc_after_equip_status(w, a['chara'], a['part'], a['item'])),
    'after': ('MenuClass::SetAfterEquipStatus', 'void', lambda w, a: E.set_after_equip_status(w, a['chara'])),
    'viewatc': ('GameClass::CalcViewAtc', 'int', lambda w, a: E.calc_view_atc(w.gc, w.m(a['chara']))),
    'remabil': ('GameClass::CheckRemoveAbilityEquipChange', 'int',
                lambda w, a: E.check_remove_ability_equip_change(w, a['chara'], a['slot'], a['aid'])),
    'eqabil': ('GameClass::IsEquipChangeAbility', 'u8', lambda w, a: int(E.is_equip_change_ability(w, a['aid']))),
    'abil': ('MenuClass::set_equipAbility', 'int', lambda w, a: E.equip_ability(w, a['chara'])),
    'abilchg': ('MenuClass::check_equipAbility', 'u8', lambda w, a: int(E.equip_ability_changed(w, a['chara']))),
    'screen': ('MenuClass::EquipFunc', 'void',
               lambda w, a: E.equip_func(w, E.Input(a['repeat'], a['trigger'], a['touch'], a['icon'],
                                                    a['slide'], a['dialog']))),
}


def encode_world(w: E.World) -> dict:
    return {'gc': runs(w.gc), 'jobs': runs(w.jobs), 'jobs_size': len(w.jobs),
            'abilities': runs(w.abilities), 'abilities_size': len(w.abilities),
            'passive': {str(k): p.to_json() for k, p in sorted(w.passive.items())}}


def decode_world(s: dict) -> E.World:
    return E.World(unruns(s['gc'], E.GC_SIZE), unruns(s['jobs'], s['jobs_size']),
                   unruns(s['abilities'], s['abilities_size']),
                   {int(k): E.Passive.from_json(v) for k, v in s['passive'].items()})


def ret_value(kind: str, v: int) -> int:
    v &= 0xFFFFFFFFFFFFFFFF
    if kind == 'void':
        return 0
    if kind == 'u8':
        return v & 0xFF
    v &= 0xFFFFFFFF
    return v - 0x1_0000_0000 if v & 0x8000_0000 else v


def run(vec: dict) -> Tuple[E.World, int]:
    """Run the model on a vector's state; returns (world after, return value)."""
    w = decode_world(vec['state'])
    _routine, kind, fn = CALLS[vec['case']]
    r = fn(w, vec['args'])
    return w, ret_value(kind, int(r or 0))


def replay(vec: dict):
    """(ok, problems) for one vector."""
    before = unruns(vec['state']['gc'], E.GC_SIZE)
    w, r = run(vec)
    exp = vec['expect']
    probs = []
    if r != exp['ret']:
        probs.append(f"ret {r} != {exp['ret']}")
    got = changed(before, w.gc)
    if got != exp['gc']:
        from ..battle.vectors import _run_diff
        probs.append('gc ' + _run_diff(got, exp['gc']))
    hooks = [list(h) for h in w.hooks]
    if hooks != exp['hooks']:
        probs.append(f"hooks {hooks} != {exp['hooks']}")
    return not probs, probs
