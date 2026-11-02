"""Replay of the battle-text vectors (``tests/fixtures/battle_text_vectors.json``,
``fforacle.battle.text/1``): each vector a program of ``BattleClass`` text routines on a synthetic
GameClass + BattleClass world and what the original ARM code did (``tools/btltext_oracle.py``)."""

from __future__ import annotations

from typing import Callable, List, Optional

from ffd.battle import text as BT
from ffd.menus import mem as M
from ffd.menus import text_vectors as MV

SCHEMA = 'fforacle.battle.text/1'
FAMILIES = ('bmsg', 'bparam', 'bmenu', 'bwin', 'bdamage')
compact = MV.compact


def syn_icon_rect(seed: int) -> Callable[[int], tuple]:
    """``MtxAnmData::GetUVDataSize(id, &x, &y, &w, &h)`` answered from a seed: w, h as the menu
    vectors' ``syn_icon_size``, x, y in 0..15."""
    size = MV.syn_icon_size(seed)

    def f(i):
        w, h = size(i)
        return ((((i * 0x2545F491 + seed) & 0xFFFFFFFF) >> 5) % 16,
                (((i * 0x9E3779B9 + seed) & 0xFFFFFFFF) >> 13) % 16, w, h)
    return f


def syn_touch(seed: int) -> Callable[[int], int]:
    """``GetTouchInfo()->+0x10`` (a tap) at the *n*-th call, from a seed."""
    return lambda n: (((n * 0x9E3779B1 + seed) & 0xFFFFFFFF) >> 7) & 1


def _strip(world: dict, base: int, off: int, n: int) -> dict:
    """The world diff without bytes [base+off, base+off+n) (a heap pointer on the ARM side)."""
    key = f'{base:#x}'
    if key not in world:
        return world
    runs = []
    for o, hx in world[key]:
        b = bytes.fromhex(hx)
        s, e = o, o + len(b)
        if e <= off or s >= off + n:
            runs.append([o, hx])
            continue
        if s < off:
            runs.append([s, b[:off - s].hex()])
        if e > off + n:
            runs.append([off + n, b[off + n - s:].hex()])
    out = dict(world)
    if runs:
        out[key] = runs
    else:
        del out[key]
    return out


def mask_bottom(out: dict, lines: Optional[List[Optional[str]]]) -> dict:
    """The bottom message's line array (+0x7d80) masked, its lines compared by text."""
    out = dict(out)
    out['world'] = _strip(out['world'], BT.BC, BT.B_BOTTOM_LINES, 8)
    out['bottom'] = lines
    return out


def _program(case, handle) -> dict:
    env = MV.Env(case['state'])
    st = case['state']
    syn = st.get('syn', {})
    bt = BT.BattleText(env.game, env.g, lambda: 0, lambda: 0, {k: v[1] for k, v in st.get('globals', {}).items()})
    bt.keep = env.put_str
    rect = syn_icon_rect(syn.get('icon', 0))

    def icon_rect(i):
        env.calls.append(['GetUVDataSize', i])
        return rect(i)
    bt.icon_rect_fn = icon_rect
    bt.icon_size_fn = lambda i: icon_rect(i)[2:]
    tsyn = syn_touch(syn.get('touch', 0))

    def touch():
        n = sum(1 for c in env.calls if c[0] == 'GetTouchInfo')
        env.calls.append(['GetTouchInfo'])
        return tsyn(n)
    bt.touch_fn = touch
    bt.record_fn = lambda *a: env.calls.append(list(a))
    effs = st.get('effects', [])

    def effect(*a):
        k = sum(1 for c in env.calls if c[0] == 'EffectPlay')
        env.calls.append(['EffectPlay'] + list(a))
        return effs[k] if k < len(effs) else 0
    bt.effect_play_fn = effect
    bt.bottom = []
    ret: list = []
    for op in case['args']['ops']:
        try:
            if op[0] == 'sync':
                env.font.sync(bool(op[1] & 1))
                ret.append(None)
            elif MV._common(env, bt, op):
                ret.append(None)
            else:
                ret.append(handle(bt, op))
        except (RuntimeError, MemoryError):
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    out = env.output(ret)
    p = env.mem.u64(BT.BC + BT.B_BOTTOM_LINES)
    return mask_bottom(out, None if p == 0 else [None if s is None else s.hex() for s in bt.bottom])


OPS = {'topexec': 'top_message_exec', 'topdraw': 'top_message_draw', 'bottomend': 'end_bottom_message',
       'bottomdraw': 'bottom_msg_draw', 'party': 'draw_player_param_window',
       'target': 'draw_player_param_window_target_mode', 'enemy': 'draw_enemy_param_window',
       'skill': 'draw_skill_info_window', 'menu': 'battle_menu_draw', 'mmain': 'draw_battle_menu_main',
       'mskill': 'draw_battle_menu_skill', 'mitem': 'draw_battle_menu_item',
       'mequip': 'draw_battle_menu_equip_change', 'act': 'draw_menu_act_cursor', 'status': 'status_disp_draw',
       'win': 'battle_scadule_win_draw', 'result': 'battle_result_draw'}


def _handle(bt, op):
    k, a = op[0], op[1:]
    if k == 'top':
        bt.start_top_message(bytes.fromhex(a[0]), a[1])
    elif k == 'topicon':
        bt.start_top_message_icon(bytes.fromhex(a[0]), a[1], a[2])
    elif k == 'bottom':
        bt.start_bottom_message(bytes.fromhex(a[0]))
    elif k == 'erricon':
        bt.draw_player_error_status_icon(bt.act(a[0]), a[1], a[2])
    elif k == 'errmsg':
        bt.draw_player_error_status2_msg(bt.act(a[0]), a[1], a[2])
    elif k == 'magicicon':
        bt.draw_player_magic_status_icon(bt.act(a[0]), a[1], a[2])
    elif k == 'damage':
        return bt.play_damage_efc(bt.act(a[0]), bool(a[1]))
    elif k == 'miss':
        return bt.play_miss_efc(bt.act(a[0]))
    else:
        getattr(bt, OPS[k])()
    return None


def model_vector(case) -> dict:
    return _program(case, _handle)


def replay(vec):
    """(model output == ``vec['expect']``, the model output)."""
    import json
    from ffd.text.vectors import _is_digest, digest
    got = json.loads(json.dumps(model_vector(vec)))
    for k, v in vec['expect'].items():
        if _is_digest(v) and k in got and not _is_digest(got[k]):
            got[k] = digest(got[k])
    return got == vec['expect'], got


__all__ = ['SCHEMA', 'FAMILIES', 'model_vector', 'replay', 'syn_icon_rect', 'syn_touch', 'mask_bottom']
