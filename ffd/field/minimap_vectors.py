"""Replay of the mini-map vectors (``tests/fixtures/minimap_vectors.json``,
``fforacle.field.minimap/1``): each vector a program of ``FieldClass`` mini-map routines on a
synthetic GameClass + FieldClass world and what the original ARM code did
(``tools/minimap_oracle.py``).

Injected answers (logged in ``calls``, in order): ``CheckEventAppear(i)`` (a seed),
``GetEventPosition(record)`` (the case's list, by call), ``IsFlagEnabled(bank, n)`` (the menu
vectors' ``syn_flag2``), ``GetReferenceVariable`` (the case's value), ``GetCharaOfEventID(id)``
(the case's table of eight charas, by id & 7) and ``GetTexture(id)`` (the case's texture).
"""

from __future__ import annotations

from typing import Callable

from ffd.field import minimap as MM
from ffd.menus import text_vectors as MV

SCHEMA = 'fforacle.field.minimap/1'
FAMILIES = ('range', 'floor', 'point', 'event', 'draw')
compact = MV.compact


def syn_appear(seed: int) -> Callable[[int], int]:
    """``FieldClass::CheckEventAppear(i)`` from a seed: three events in four."""
    return lambda i: 1 if (((i * 0x9E3779B1 + seed) & 0xFFFFFFFF) >> 9) & 3 else 0


def _program(case, handle) -> dict:
    env = MV.Env(case['state'])
    st = case['state']
    syn = st.get('syn', {})
    mm = MM.MiniMap(env.game, env.g, lambda: 0, lambda: 0, {k: v[1] for k, v in st.get('globals', {}).items()})
    mm.keep = env.put_str
    app = syn_appear(syn.get('appear', 0))

    def appear(i):
        env.calls.append(['CheckEventAppear', i])
        return app(i)
    mm.appear_fn = appear
    pos = st.get('positions', [])

    def position(rec):
        k = sum(1 for c in env.calls if c[0] == 'GetEventPosition')
        env.calls.append(['GetEventPosition', rec])
        return pos[k] if k < len(pos) else 0
    mm.position_fn = position
    fl = MV.syn_flag2(syn.get('flag', 0))

    def flag(bank, n):
        env.calls.append(['IsFlagEnabled', bank, n])
        return fl(bank, n)
    mm.flag_fn = flag

    def ref(a, b, n):
        env.calls.append(['GetReferenceVariable', a, b, n])
        return syn.get('refv', 0)
    mm.ref_fn = ref

    def chara(ident):
        env.calls.append(['GetCharaOfEventID', ident])
        tab = syn.get('charas', 0)
        return env.mem.u64(tab + 8 * (ident & 7)) if tab else 0
    mm.chara_fn = chara

    def texture(ident):
        env.calls.append(['GetTexture', ident])
        return syn.get('tex', 0)
    mm.texture_fn = texture
    ret: list = []
    for op in case['args']['ops']:
        try:
            if MV._common(env, mm, op):
                ret.append(None)
            else:
                ret.append(handle(mm, op))
        except (RuntimeError, MemoryError):
            ret.append('hang')
            break
    if 'hang' in ret:
        return {'ret': ret}
    return env.output(ret)


OPS = {'init': 'init', 'move': 'move', 'floor': 'draw_floor', 'events': 'draw_events',
       'player': 'draw_player', 'draw': 'draw'}


def _handle(mm, op):
    k, a = op[0], op[1:]
    if k == 'startx':
        return mm.start_x()
    if k == 'starty':
        return mm.start_y()
    if k == 'rangex':
        return mm.range_x()
    if k == 'rangey':
        return mm.range_y()
    if k == 'valid':
        return int(mm.is_valid(*a))
    if k in ('distx', 'disty'):
        rect = [MM._s32(v) for v in a[0]]
        return mm.distance(0 if k == 'distx' else 1, rect, a[1])
    if k == 'visible':
        return int(mm.visible())
    if k == 'positions':
        mm.floor_positions()
        return None
    if k == 'point':
        mm.draw_point(*a)
        return None
    getattr(mm, OPS[k])()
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


__all__ = ['SCHEMA', 'FAMILIES', 'model_vector', 'replay', 'syn_appear']
