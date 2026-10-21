"""The Help-screen vectors projected for an engine (``fforacle.menus.help.engine/1``).

``tools/help_oracle.py export-engine`` writes ``{schema, source_schema, so_sha256, vectors}``
where each vector is ``{case, routine, args, data, before, after, ret, calls}``:

* ``args`` — the routine's arguments; ``inputs`` (per frame) with the touch position as floats;
* ``data`` — what the routine reads besides the screen state: the help strings (``lines``;
  only whether a string is empty matters), the column ranges, the column count (GameClass
  +0x4de30), the small-font column (+0x4de34), the help table (``help``), the ``layout.dat``
  records, the menu animation slots, which list widgets exist, whether the graphics object has
  a font, whether ``ResetWidget`` ran (``false``: it is a call in ``calls``);
* ``before`` / ``after`` — :func:`project_state`: the menu fields, the help state, the touch
  widgets, the touch state, the scrolling list (floats as numbers, exact binary32 values);
* ``ret`` and ``calls`` — as in ``fforacle.menus.help/1`` (string pointers as line indices,
  −1 a column's terminator, ``null`` NULL).

No offsets: an engine with its own state layout maps these names onto its fields.
"""

from __future__ import annotations

import json

from . import help as H
from .help_vectors import decode_world

ENGINE_SCHEMA = 'fforacle.menus.help.engine/1'


def project_state(w: H.World) -> dict:
    i = w.r32
    widgets = []
    for k in range(H.W_COUNT):
        o = H.W_TABLE + H.W_SIZE * k
        e = [i(o + 4 * j) for j in range(6)]
        if any(e):
            widgets.append([k] + e)
    return {
        'menu': {'mode': i(H.MN_CUR_MODE), 'requested': i(H.MN_MODE), 'phase': i(H.MN_PHASE),
                 'phase_frames': i(H.MN_PHASE_T), 'time': i(H.MN_TIME), 'closed': w.m[H.MN_CLOSED],
                 'config_cursor': i(H.MN_CUR), 'config_sel': i(H.MN_SEL0), 'flag34': i(H.MN_FLAG34),
                 'widget_state': i(H.MN_STATE), 'follow': i(H.MN_FOLLOW), 'dialog': w.m[H.MN_DIALOG]},
        'help': {'state': i(H.H_STATE), 'next': i(H.H_NEXT), 'column': i(H.H_COLUMN),
                 'page': i(H.H_PAGE), 'return': i(H.H_RETURN), 'top_start': i(H.H_TOP_START),
                 'top': i(H.H_TOP)},
        'widgets': widgets,                     # [index, id, x, y, w, h, flags] of non-empty entries
        'touch': {'press': i(H.T_PRESS), 'tap': i(H.T_TAP), 'down': i(H.T_DOWN), 'held': i(H.T_HELD),
                  'hold': i(H.T_HOLD), 'hit': i(H.T_HIT),
                  'pos': [w.rf(H.T_POS), w.rf(H.T_POS + 4)],
                  'start': [w.rf(H.T_START), w.rf(H.T_START + 4)], 'was': w.m[H.T_WAS],
                  'slide': i(H.MN_SLIDE)},
        'list': {'scroll': i(H.L_SCROLL), 'rows': i(H.L_ROWS), 'record': i(H.L_REC), 'top': i(H.L_TOP),
                 'row_h': i(H.L_ROW_H), 'view_h': i(H.L_VIEW_H), 'id_step': i(H.L_ID_STEP),
                 'flags': i(H.L_FLAGS), 'saved': i(H.L_SAVED), 'velocity': w.rf(H.L_VEL)},
    }


def _inputs(a: dict) -> dict:
    out = dict(a)
    if 'inputs' in a:
        out['inputs'] = [dict(x, x=H.ffrom(x.get('x', 0)), y=H.ffrom(x.get('y', 0))) for x in a['inputs']]
    return out


def project_vector(vec: dict) -> dict:
    st, exp = vec['state'], vec['expect']
    w0 = decode_world(st)
    w1 = decode_world(st)
    for off, hx in exp['menu']:
        chunk = bytes.fromhex(hx)
        w1.m[off:off + len(chunk)] = chunk
    data = {'lines': st.get('lines', []), 'ranges': st.get('ranges', []),
            'columns_n': st.get('columns_n', 0), 'small_column': st.get('last', 0),
            'help': st.get('help'), 'layout': st.get('layout'), 'anims': st.get('anims', []),
            'widgets': st.get('widgets', [0, 0, 0]), 'font': st.get('font', 1),
            'reset_widget_runs': st.get('native_reset', True)}
    out = {'case': vec['case'], 'routine': vec['routine'], 'args': _inputs(vec['args']), 'data': data,
           'before': project_state(w0), 'after': project_state(w1), 'ret': exp['ret'],
           'calls': exp['calls']}
    if 'help' in exp:
        out['help_after'] = exp['help']
    return out


def export(src: str, dst: str) -> int:
    with open(src) as fh:
        d = json.load(fh)
    vecs = [project_vector(v) for v in d['vectors']]
    with open(dst, 'w') as fh:
        json.dump({'schema': ENGINE_SCHEMA, 'source_schema': d['schema'], 'so_sha256': d['so_sha256'],
                   'about': 'The Help-screen vectors (fforacle.menus.help/1) on named fields for an '
                            'engine; see ffd/menus/help_engine.py and docs/development/contract_help.md.',
                   'vectors': vecs}, fh, separators=(',', ':'))
    return len(vecs)

