"""Exported field item / magic use vectors (``tests/fixtures/menu_use_vectors.json``, schema
``fforacle.menus.use/1``): encoding and replay against :mod:`ffd.menus.use`.

A vector is ``{case, routine, args, state, expect}``.  ``state`` is a synthetic
:class:`ffd.menus.use.UseWorld`: ``gc`` / ``jobs`` / ``abilities`` / ``passive`` as in the
equipment vectors, ``magic`` (runs of the 512-spell table), ``commands`` (runs of the command
table) with ``cmd_list`` / ``cmd_on`` (the field command list and its enabled bytes),
``links`` (hex of the boot §10 spell links), ``rand`` (the ``GetRand`` values in order) and
the answers ``save`` (IsSaveEnabled), ``teleport`` (IsTeleportEnabled) and ``dialog``
(GetDialogResult).  ``expect`` holds the GameClass bytes that changed (``gc``), the return
value (``ret``), the recorded calls (``hooks``), the number of ``GetRand`` values used
(``rand_used``) and, when they changed, ``cmd_list`` / ``cmd_on``.
"""

from __future__ import annotations

from typing import Callable, Dict, Tuple

from ..battle.vectors import changed, runs, unruns
from . import equip as E
from . import use as U
from .vectors import ret_value

SCHEMA = 'fforacle.menus.use/1'


def _inp(a):
    return U.UseInput(a['repeat'], a['trigger'], a['touch'], a['icon'], a['slide'], a['dialog'])


#: case -> (original routine, return kind, model call)
CALLS: Dict[str, Tuple[str, str, Callable]] = {
    'addhp': ('GameClass::AddHitPoint', 'void', lambda w, a: U.add_hit_point(w, a['pos'], a['n'])),
    'addmp': ('GameClass::AddMagicPoint', 'void', lambda w, a: U.add_magic_point(w, a['pos'], a['n'])),
    'addmaxhp': ('GameClass::AddMaxHitPoint', 'void', lambda w, a: U.add_max_hit_point(w, a['pos'], a['n'])),
    'addmaxmp': ('GameClass::AddMaxMagicPoint', 'void', lambda w, a: U.add_max_magic_point(w, a['pos'], a['n'])),
    'select': ('MenuClass::IsItemSelect', 'u8', lambda w, a: U.is_item_select(w, a['slot'])),
    'delete': ('MenuClass::IsItemDelete', 'u8', lambda w, a: U.is_item_delete(w, a['slot'], bool(a['ask']))),
    'useitem': ('MenuClass::UseItem', 'int', lambda w, a: U.use_item(w)),
    'effect': ('MenuClass::ItemEffect', 'int', lambda w, a: U.item_effect(w, a['data'], a['pos'], a['iid'])),
    'magic': ('MenuClass::UseMagic', 'int', lambda w, a: U.use_magic(w, a['spell'], bool(a['menu']))),
    'potential': ('MenuClass::IsPotencialMagic', 'int', lambda w, a: U.is_potencial_magic(w, a['chara'], a['spell'])),
    'listsel': ('GameClass::IsListSelect', 'int', lambda w, a: U.is_list_select(w, a['i'])),
    'count': ('MenuClass::CalcItemListSelectCount', 'void', lambda w, a: U.calc_item_list_select_count(w)),
    'mklist': ('GameClass::MakeList_Mgc', 'int', lambda w, a: U.make_list_mgc(w, a['chara'], a['cmd'])),
    'commands': ('GameClass::CreateMemberMenuCommand', 'void',
                 lambda w, a: U.create_member_menu_command(w, a['chara'])),
    'draw': ('MenuClass::DrawMenuItem', 'void', lambda w, a: U.draw_menu_item(w, a['iid'], a['n'])),
    'itemfunc': ('MenuClass::ItemFunc', 'int', lambda w, a: U.item_func(w, _inp(a))),
    'magicfunc': ('MenuClass::MagicFunc', 'u8', lambda w, a: U.magic_func(w, _inp(a))),
}


def encode_world(w: U.UseWorld) -> dict:
    d = {'gc': runs(w.gc), 'jobs': runs(w.jobs), 'jobs_size': len(w.jobs),
         'abilities': runs(w.abilities), 'abilities_size': len(w.abilities),
         'passive': {str(k): p.to_json() for k, p in sorted(w.passive.items())},
         'magic': runs(w.magic), 'magic_size': len(w.magic),
         'commands': runs(w.commands), 'commands_size': len(w.commands),
         'cmd_list': list(w.cmd_list), 'cmd_on': list(w.cmd_on), 'links': w.links.hex(),
         'rand': list(w.rand_values), 'save': w.save_enabled, 'teleport': w.teleport_enabled,
         'dialog': w.dialog_result}
    if w.widget is not None:
        d['widget'] = w.widget.to_json()
    return d


def decode_world(s: dict) -> U.UseWorld:
    w = U.UseWorld(unruns(s['gc'], E.GC_SIZE), unruns(s['jobs'], s['jobs_size']),
                   unruns(s['abilities'], s['abilities_size']),
                   {int(k): E.Passive.from_json(v) for k, v in s['passive'].items()},
                   unruns(s['magic'], s['magic_size']), unruns(s['commands'], s['commands_size']),
                   s['cmd_list'], bytes(s['cmd_on']), bytes.fromhex(s['links']), s['rand'],
                   s['save'], s['teleport'], s['dialog'])
    if 'widget' in s:
        w.widget = U.Widget.from_json(s['widget'])
    return w


def run(vec: dict):
    """Run the model on a vector's state; returns (world after, return value)."""
    w = decode_world(vec['state'])
    _routine, kind, fn = CALLS[vec['case']]
    r = fn(w, vec['args'])
    return w, ret_value(kind, int(r or 0))


def expect_of(w0: U.UseWorld, w: U.UseWorld, ret: int, hooks) -> dict:
    exp = {'gc': changed(w0.gc, w.gc), 'ret': ret, 'hooks': hooks, 'rand_used': w.rand_used}
    if list(w.cmd_list) != list(w0.cmd_list) or bytes(w.cmd_on) != bytes(w0.cmd_on):
        exp['cmd_list'] = list(w.cmd_list)
        exp['cmd_on'] = list(w.cmd_on)
    if w.widget is not None and w0.widget is not None and w.widget.to_json() != w0.widget.to_json():
        exp['widget'] = w.widget.to_json()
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
