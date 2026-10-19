"""Exported battle-menu / target-selection vectors (``tests/fixtures/battle_menu_vectors.json``,
schema ``fforacle.battle.menu/1``): encoding and replay against :mod:`ffd.battle.menu`.

A vector is ``{case, routine, args, state, expect}``.  ``state`` is a synthetic
:class:`ffd.battle.menu.World`: the field-use world (``ffd.menus.use_vectors``: the GameClass
image with members and items, the magic and command tables) plus runs of the BattleClass
image (``bc``, actors included), the sprite objects (``objs``), the list controls
(``lists``), their item arrays (``items``), the menu widgets (``widgets``), the touch info
(``touch``), the frame's input (``inp``), the party count and ``s_ListRowCountAdj``.
Pointers are addresses of the synthetic layout in :mod:`ffd.battle.menu`.  ``expect`` holds
the bytes that changed in each image, the objects the routine created (``new``), the return
value (``ret``) and the recorded calls (``hooks``).
"""

from __future__ import annotations

import struct
from typing import Callable, Dict, Tuple

from ..menus import use_vectors as UV
from ..menus.vectors import ret_value
from . import menu as M
from .vectors import _run_diff, changed, runs, unruns

SCHEMA = 'fforacle.battle.menu/1'

#: the images compared, by attribute name
IMAGES = ('gc', 'bc', 'objs', 'lists', 'widgets', 'touch', 'itemmem', 'new')

#: case -> (original routine, return kind, model call)
CALLS: Dict[str, Tuple[str, str, Callable]] = {
    'tgtlist': ('BattleClass::CreateTargetIDList', 'int',
                lambda w, a: M.create_target_id_list_call(w, a['out'], a['kind'], a['flags'], a['who'])),
    'tgtmode': ('BattleClass::IsTargetModeEnable', 'u8', lambda w, a: M.is_target_mode_enable(w, a['mode'])),
    'tgtok': ('BattleClass::IsSeleTargetEnable', 'u8',
              lambda w, a: M.is_sele_target_enable(w, M.actor_addr(a['slot']))),
    'settgt': ('BattleClass::SetSelectTarget', 'u8', lambda w, a: M.set_select_target(w, a['id'])),
    'onealll': ('BattleClass::ChangeTargetOne_or_All', 'void', lambda w, a: M.change_target_one_or_all(w)),
    'moveply': ('BattleClass::MovePlayerTargetCursor', 'u8',
                lambda w, a: M.move_player_target_cursor(w, a['dir'])),
    'moveenm': ('BattleClass::MoveEnemyTargetCursor', 'int',
                lambda w, a: M.move_enemy_target_cursor(w, a['dir'])),
    'cursormove': ('BattleClass::GetCursorMove', 'int', lambda w, a: M.get_cursor_move(w)),
    'inittgt': ('BattleClass::InitTargetCursor', 'u8', lambda w, a: M.init_target_cursor(w, a['mode'])),
    'starttgt': ('BattleClass::StartSelectTarget', 'void', lambda w, a: M.start_select_target(w, a['flags'])),
    'drawcur': ('BattleClass::DrawTargetCursor', 'void',
                lambda w, a: M.draw_target_cursor(w, a['slot'], a['alpha'])),
    'tgtdraw': ('BattleClass::SelectTargetDraw', 'void', lambda w, a: M.select_target_draw(w)),
    'tgtexec': ('BattleClass::SelectTargetExec', 'u8', lambda w, a: M.select_target_exec(w)),
    'skillcheck': ('BattleClass::CheckBattleMenuSkill', 'void', lambda w, a: M.check_battle_menu_skill(w)),
    'skillstart': ('BattleClass::StartBattleMenuSkill', 'void',
                   lambda w, a: M.start_battle_menu_skill(w, a['build'], a['keep'])),
    'selitem': ('BattleClass::SelectItem', 'u8', lambda w, a: M.select_item(w, a['item'], a['keep'])),
    'cmdlist': ('BattleClass::SetBtlPlayerCommand', 'void', lambda w, a: M.set_btl_player_command(w)),
    'addmq': ('BattleClass::AddMenuQueue', 'void', lambda w, a: M.add_menu_queue(w, M.actor_addr(a['slot']))),
    'mqset': ('BattleClass::IsMenuQueueSetting', 'u8',
              lambda w, a: M.is_menu_queue_setting(w, M.actor_addr(a['slot']))),
    'getmq': ('BattleClass::GetMenuQueue', 'ptr', lambda w, a: M.get_menu_queue(w)),
    'topmq': ('BattleClass::GetTopMenuQueue', 'ptr', lambda w, a: M.get_top_menu_queue(w)),
    'resetmq': ('BattleClass::ResetMenuQueue', 'void', lambda w, a: M.reset_menu_queue(w, M.actor_addr(a['slot']))),
    'actok': ('BattleClass::IsActActionEnable', 'u8', lambda w, a: M.is_act_action_enable(w, M.actor_addr(a['slot']))),
    'menustop': ('BattleClass::CheckBattleMenuStop', 'u8', lambda w, a: M.check_battle_menu_stop(w)),
    'resetsel': ('BattleClass::ResetMenuSelectParam', 'void', lambda w, a: M.reset_menu_select_param(w)),
    'updcmd': ('BattleClass::UpdateMenuCommandScript', 'void', lambda w, a: M.update_menu_command_script(w, a['cmd'])),
    'startmenu': ('BattleClass::StartBattleMenu', 'void', lambda w, a: M.start_battle_menu(w, M.actor_addr(a['slot']))),
    'endmenu': ('BattleClass::EndBattleMenu', 'void', lambda w, a: M.end_battle_menu(w, a['commit'])),
    'menuexec': ('BattleClass::BattleMenuExec', 'void', lambda w, a: M.battle_menu_exec(w)),
    'menumain': ('BattleClass::BattleMenuMain', 'void', lambda w, a: M.battle_menu_main(w)),
    'menuskill': ('BattleClass::BattleMenuSkill', 'void', lambda w, a: M.battle_menu_skill(w)),
    'menuitem': ('BattleClass::BattleMenuItem', 'void', lambda w, a: M.battle_menu_item(w)),
}


def ptr_value(v: int) -> int:
    """A returned BTLACT pointer as its slot (−1 for null)."""
    v &= 0xFFFFFFFFFFFFFFFF
    return -1 if v == 0 else (v - M.actor_addr(0)) // M.ACTOR_SIZE


def value(kind: str, v: int) -> int:
    return ptr_value(v) if kind == 'ptr' else ret_value(kind, v)


def encode_world(w: M.World) -> dict:
    d = UV.encode_world(w)
    for k in ('bc', 'objs', 'lists', 'widgets', 'touch', 'itemmem'):
        d[k] = runs(getattr(w, k))
    d['inp'] = w.inp.to_json()
    d['party_count'] = w.party_count
    d['list_adj'] = w.list_adj
    return d


def decode_world(s: dict) -> M.World:
    u = UV.decode_world(s)
    return M.World(u.gc, u.magic, u.commands, unruns(s['bc'], M.BC_SIZE),
                   unruns(s['objs'], M.OBJ_SIZE * 13), unruns(s['lists'], M.LIST_SIZE * M.LISTS),
                   unruns(s['widgets'], M.WIDGET_SIZE * M.WIDGETS), unruns(s['touch'], M.TOUCH_SIZE),
                   unruns(s['itemmem'], M.ITEMS_STRIDE * M.LISTS), M.Input.from_json(s['inp']),
                   s['party_count'], s['list_adj'], u.jobs, u.abilities)


def run(vec: dict):
    """Run the model on a vector's state; returns (world after, return value)."""
    w = decode_world(vec['state'])
    _routine, kind, fn = CALLS[vec['case']]
    r = fn(w, vec['args'])
    return w, value(kind, int(r or 0))


def expect_of(w0: M.World, w: M.World, ret: int, hooks) -> dict:
    exp = {k: changed(getattr(w0, k), getattr(w, k)) for k in IMAGES}
    exp['ret'] = ret
    exp['hooks'] = hooks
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
            if k in IMAGES:
                probs.append(f'{k} ' + _run_diff(got[k], exp[k]))
            else:
                probs.append(f'{k} {got.get(k)} != {exp.get(k)}')
    return not probs, probs


# ================================================================ projection ===
ENGINE_SCHEMA = 'fforacle.battle.menu.engine/1'


def text_ref(v: int):
    """A list item's / button's text pointer as what it names (the synthetic layout's pointer
    patterns): ``['msg', id]``, ``['member', i]``, ``['enemy', id]``, ``['command', id]``,
    ``['magic', id]``, ``['item', id]`` or None."""
    v &= 0xFFFFFFFFFFFFFFFF
    if v == 0:
        return None
    if v < 0x10000:
        return ['msg', v]
    if M.member_addr(0) <= v < M.member_addr(24) and (v - M.member_addr(0)) % 0x4c4 == 0:
        return ['member', (v - M.member_addr(0)) // 0x4c4]
    for base, kind in ((M.ENAME_BASE, 'enemy'), (0x7c00_0000, 'command'), (0x7d00_0000, 'magic'),
                       (0x7e00_0000, 'item')):
        if base <= v < base + 0x10000:
            return [kind, v - base]
    return ['ptr', v]


def _slot(v: int):
    v &= 0xFFFFFFFFFFFFFFFF
    if v == 0:
        return None
    k, rem = divmod(v - M.actor_addr(0), M.ACTOR_SIZE)
    return k if rem == 0 and -6 <= k <= 12 else ['ptr', v]


def project_state(w: M.World) -> dict:
    """The engine view of a world: named BattleClass fields, the 13 actors' menu fields, the
    members' cursor memory, the list controls and their entries, the widgets' frame results,
    the touch info, the sprite objects' floats, and the GameClass inputs the routines read.
    Pointers become actor slots / text references."""
    b = lambda off: w.b32(off)                                  # noqa: E731
    bc = {'phase': b(M.B_PHASE), 'menu_on': w.b8(M.B_MENU_ON), 'frames': b(M.B_MENU_FRAMES),
          'cmd_mode': b(M.B_CMD_MODE), 'state': b(M.B_STATE), 'actor': _slot(w.b64(M.B_ACTOR)),
          'cmd': b(M.B_CMD), 'mem_on': w.b8(M.B_MEM_ON), 'mem_cmd': w.b8(M.B_MEM_CMD),
          'delay': b(M.B_DELAY), 'switch': w.b8(M.B_SWITCH),
          'touch': [w.b8(M.B_TOUCH_DOWN), w.b8(M.B_TOUCH_DRAG), w.b8(M.B_TOUCH_UP)],
          'cmd_n': b(M.B_CMD_N), 'cmds': [b(M.B_CMDS + 4 * k) for k in range(8)],
          'cmd_on': [k for k in range(256) if w.b8(M.B_CMD_ON + k)],
          'cols': b(M.B_COLS), 'list_n': b(M.B_LIST_N),
          'list': [b(M.B_LIST + 4 * k) for k in range(32)],
          'list_on': [w.b8(M.B_LIST_ON + k) for k in range(32)],
          'tgt': {'on': w.b8(M.B_TGT_ON), 'class': b(M.B_TGT_CLASS), 'mode': b(M.B_TGT_MODE),
                  'mode0': b(M.B_TGT_MODE0), 'id': b(M.B_TGT_ID), 'actor': _slot(w.b64(M.B_TGT_ACTOR)),
                  'settle': b(M.B_TGT_SETTLE)},
          'frame': b(M.B_FRAME), 'start': b(M.B_START), 'control': b(M.B_CONTROL) & 0xFFFFFFFF,
          'enemy_turns': b(M.B_ENEMY_TURNS),
          'mq': {'head': b(M.B_MQ_HEAD), 'tail': b(M.B_MQ_TAIL),
                 'cells': [_slot(w.b64(M.B_MQ + 8 * i)) for i in range(M.MQ_LEN)],
                 'tmp': [_slot(w.b64(M.B_MQ_TMP + 8 * i)) for i in range(M.MQ_LEN)]}}
    actors = []
    for s in range(13):
        a = M.actor_addr(s)
        actors.append({
            'present': w.r8(a), 'slot': w.i32(a + M.A_SLOT), 'side': w.i32(a + M.A_SIDE),
            'id': w.i32(a + M.A_ID), 'member': text_ref(w.u64(a + M.A_MEMBER)),
            'mp': w.i32(a + M.A_MP), 'status': w.u32(a + M.A_STATUS), 'state': w.u32(a + M.A_STATE),
            'result': w.u32(a + M.A_RESULT), 'act': w.u32(a + M.A_ACT), 'stop': w.i32(a + M.A_STOP),
            'x': w.i32(a + M.A_X), 'y': w.i32(a + M.A_Y), 'obj': int(bool(w.u64(a + M.A_OBJ))),
            'record': {'depth': w.i32(a + M.A_DEPTH), 'kind': w.i32(a + M.A_KIND),
                       'pick': [w.i32(a + M.A_PICK + 4 * k) for k in range(4)],
                       'hand': [w.r8(a + M.A_HAND + k) for k in range(4)],
                       'mode': [w.i32(a + M.A_TMODE + 4 * k) for k in range(4)],
                       'target': [_slot(w.u64(a + M.A_TPTR + 8 * k)) for k in range(4)],
                       'entry': [w.i32(a + M.A_TID + 4 * k) for k in range(4)],
                       'raw': bytes(w.bc[a - M.BC_ADDR + M.A_REC:a - M.BC_ADDR + M.A_REC + 0x60]).hex()},
            'wait': w.i32(a + M.A_WAIT), 'song': w.i32(a + M.A_SONG)})
    members = []
    for i in range(8):
        m = M.member_addr(i)
        members.append({'chara': w.r8(m + M.M_CHARA), 'hand': w.r8(m + M.M_HAND),
                        'equip': [w.i16(m + 0x4e + 2 * k) for k in range(2)],
                        'last': {'cmd': w.i16(m + M.M_LAST_CMD), 'kind': w.i32(m + M.M_LAST_KIND),
                                 'n': w.i32(m + M.M_LAST_N),
                                 'pick': [w.i16(m + M.M_LAST_PICK + 2 * k) for k in range(4)],
                                 'hand': [w.r8(m + M.M_LAST_HAND + k) for k in range(4)],
                                 'mode': [w.i16(m + M.M_LAST_MODE + 2 * k) for k in range(4)],
                                 'slot': [w.i16(m + M.M_LAST_SLOT + 2 * k) for k in range(4)],
                                 'entry': [w.i16(m + M.M_LAST_ID + 2 * k) for k in range(4)]}})
    lists = []
    for i in range(M.LISTS):
        la = M.list_addr(i)
        arr = w.u64(la + M.L_ITEMS)
        n = w.i32(la + M.L_COUNT)
        items = []
        if arr:
            for k in range(max(0, min(n, 40))):
                it = arr + M.ITEM_REC * k
                items.append([w.r8(it), w.i32(it + 4), text_ref(w.u64(it + 8)), w.i32(it + 0x10),
                              w.i32(it + 0x14)])
        lists.append({'id': w.i32(la + M.L_ID), 'count': n, 'items_on': int(bool(arr)), 'items': items,
                      'sel': w.i32(la + M.L_SEL), 'alt': w.i32(la + M.L_ALT), 'head': w.r8(la + M.L_HEAD),
                      'head_id': w.i32(la + M.L_HEAD_ID), 'cols': w.i32(la + M.L_COLS),
                      'rows': w.i32(la + M.L_ROWS)})
    widgets = [{'busy': w.r8(M.widget_addr(i) + M.W_BUSY), 'event': w.i32(M.widget_addr(i) + M.W_EVENT),
                'event_id': w.i32(M.widget_addr(i) + M.W_EVENT_ID),
                'event_index': w.i32(M.widget_addr(i) + M.W_EVENT_INDEX)} for i in range(M.WIDGETS)]
    objs = []
    for s in range(13):
        o = M.OBJ_ADDR + M.OBJ_SIZE * s
        objs.append({k: w.f32(o + off) for k, off in (('tx', 0x1c), ('ty', 0x20), ('w', 0x64), ('h', 0x68),
                                                     ('y2', 0x2c), ('bw', 0xb0), ('bh', 0xb4), ('cx', 0xb8),
                                                     ('cy', 0xbc), ('dx', 0xc4), ('dy', 0xc8))} |
                    {'drawn': w.r8(o + 0x8e)})
    gc = {'cursor_memory': struct.unpack_from('<i', w.gc, M.G_CURSOR_MEMORY)[0],
          'mklist': [struct.unpack_from('<i', w.gc, M.G_MKLIST + 4 * k)[0]
                     for k in range(max(0, min(struct.unpack_from('<i', w.gc, M.G_MKLIST_N)[0], 64)))],
          'language': struct.unpack_from('<I', w.gc, 0xc)[0]}
    return {'party_count': w.party_count, 'list_adj': w.list_adj, 'bc': bc, 'actors': actors,
            'members': members, 'lists': lists, 'widgets': widgets,
            'touch': {'pending': w.touch[M.T_PENDING], 'up': w.touch[M.T_UP], 'flick': w.touch[M.T_FLICK],
                      'flick_frames': struct.unpack_from('<i', w.touch, M.T_FLICK_FRAMES)[0]},
            'objs': objs, 'gc': gc, 'inp': w.inp.to_json()}


def _after(vec: dict) -> M.World:
    """The world after the routine, rebuilt from the vector's state and expected changes."""
    w = decode_world(vec['state'])
    exp = vec['expect']
    for k in IMAGES:
        buf = getattr(w, k)
        for off, hx in exp[k]:
            chunk = bytes.fromhex(hx)
            buf[off:off + len(chunk)] = chunk
    return w


def project_vector(vec: dict) -> dict:
    """One vector in the engine view: ``{case, routine, args, before, after, ret, hooks}`` —
    ``before`` / ``after`` are :func:`project_state` of the worlds; the hooks keep the model's
    names, with ``['new', offset]`` object references renumbered in creation order."""
    w0 = decode_world(vec['state'])
    w1 = _after(vec)
    refs = {}

    def fix(h):
        out = []
        for x in h:
            if isinstance(x, list) and len(x) == 2 and x[0] == 'new':
                out.append(['new', refs.setdefault(x[1], len(refs))])
            else:
                out.append(x)
        return out
    hooks = [fix(h) for h in vec['expect']['hooks']]
    for h in hooks:
        if h and h[0] == 'Button' and isinstance(h[5], int):
            h[5] = text_ref(h[5])
    return {'case': vec['case'], 'routine': vec['routine'], 'args': vec['args'],
            'before': project_state(w0), 'after': project_state(w1), 'ret': vec['expect']['ret'],
            'hooks': hooks}
