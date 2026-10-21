"""Exported Help-screen vectors (``tests/fixtures/menu_help_vectors.json``, schema
``fforacle.menus.help/1``): encoding and replay against :mod:`ffd.menus.help`.

A vector is ``{case, routine, args, state, expect}``; ``case`` is the family
(:data:`ffd.menus.help.FAMILIES`).  ``state``:

* ``menu`` — runs of the MenuClass image (``ffd.battle.vectors.runs``; pointer fields zero);
* ``lines`` (the help strings, ``''`` = empty), ``ranges`` ([first, last] per column),
  ``columns_n`` (GameClass +0x4de30), ``last`` (+0x4de34), ``help`` (the table at +0x7bfd0:
  ``{count, counts, columns}``, entries are line indices, −1 the terminator, ``null`` a column
  ``LoadHelp`` skipped or a NULL array);
* ``layout`` — ``{count, records: {index: [kind, param, x, y, u, v, w, h, flags]}}``, built into
  a ``layout.dat`` image;
* ``anims`` (MenuClass animation slots holding a controller), ``widgets`` (which of the three
  list widgets exist), ``font`` (the graphics object has a font), ``native_reset`` (``False``:
  ``ResetWidget`` is a recorded call — the cases that leave for the Config screen).

``args`` holds the routine's arguments and, for the families that read input, ``inputs`` (one
:class:`ffd.menus.help.Input` per frame; floats as f32 bit patterns).  ``expect``: ``ret`` (the
return value, ``null`` for void, a list per frame for ``MenuFunc``), ``menu`` (the MenuClass
bytes that changed), ``calls`` (every recorded call in order; string pointers as line indices,
−1 the terminator, ``null`` NULL) and, for ``LoadHelp`` / ``GameClass::InitHelpInfo``, ``help``.
"""

from __future__ import annotations

import struct
from typing import Callable, Dict, Tuple

from ..battle.vectors import changed, unruns
from . import help as H

#: routine -> (family, return kind, model call)
CALLS: Dict[str, Tuple[str, str, Callable]] = {
    'GameClass::LoadHelp': ('load', 'u8', lambda w, a: H.load_help(w)),
    'GameClass::InitHelpInfo': ('get', 'void', lambda w, a: H.gc_init_help_info(w)),
    'GameClass::GetHelpColumnCount': ('get', 'int', lambda w, a: H.get_help_column_count(w)),
    'GameClass::GetHelpPageCount': ('get', 'int', lambda w, a: H.get_help_page_count(w, a['col'])),
    'GameClass::GetHelpTotalLineCount': ('get', 'int',
                                         lambda w, a: H.get_help_total_line_count(w, a['col'])),
    'GameClass::GetHelpLineCount': ('get', 'int',
                                    lambda w, a: H.get_help_line_count(w, a['col'], a['page'])),
    'GameClass::GetHelpMessageColumn': ('get', 'ref',
                                        lambda w, a: H.get_help_message_column(w, a['col'])),
    'GameClass::GetHelpMessageLine': ('get', 'ref', lambda w, a: H.get_help_message_line(
        w, a['col'], a['page'], a['line'])),
    'MenuClass::InitHelpInfo': ('set', 'void', lambda w, a: H.init_help_info(w)),
    'MenuClass::SetHelpDialog()': ('set', 'void', lambda w, a: H.set_help_default(w, H.RETURN_NONE)),
    'MenuClass::SetHelp()': ('set', 'void', lambda w, a: H.set_help_default(w, H.RETURN_CONFIG)),
    'MenuClass::SetHelpDialog': ('set', 'void',
                                 lambda w, a: H.set_help_dialog(w, a['col'], a['page'], a['top'])),
    'MenuClass::SetHelp': ('set', 'void',
                           lambda w, a: H.set_help(w, a['col'], a['page'], a['ret'], a['top'])),
    'MenuClass::HelpFuncStart': ('set', 'u8', lambda w, a: H.help_func_start(w)),
    'MenuClass::HelpFunc': ('func', 'u8', lambda w, a: H.help_func(w)),
    'MenuClass::HelpFuncColumn': ('func', 'u8', lambda w, a: H.help_func_column(w)),
    'MenuClass::HelpFuncPage': ('func', 'u8', lambda w, a: H.help_func_page(w)),
    'MenuClass::HelpFuncPageReturn': ('func', 'u8', lambda w, a: H.help_func_page_return(w)),
    'MenuClass::ResetWidget': ('reset', 'void', lambda w, a: H.reset_widget(w, a['a'], a['b'])),
    'MenuClass::AddWidget': ('reset', 'void', lambda w, a: H.add_widget(w, a['id'], a['flags'])),
    'GameClass::GetLayoutDataParam': ('reset', 'int',
                                      lambda w, a: H.layout_param(w.layout, a['rec'], a['k'])),
    'MenuClass::InitHelpReturn': ('return', 'void', lambda w, a: H.init_help_return(w)),
    'MenuClass::InitMenuMode': ('return', 'u8',
                                lambda w, a: H.init_menu_mode(w, a['mode'], a['a'], a['b'])),
    'MenuClass::MoveWidget': ('touch', 'void', lambda w, a: H.move_widget(w)),
    'MenuClass::DrawHelp': ('draw', 'void', lambda w, a: H.draw_help(w)),
    'MenuClass::DrawHelpColumn': ('draw', 'void', lambda w, a: H.draw_help_column(w)),
    'MenuClass::DrawHelpPage': ('draw', 'void', lambda w, a: H.draw_help_page(w)),
    'MenuClass::DrawMenu': ('draw', 'void', lambda w, a: H.draw_menu(w)),
    'MenuClass::MenuFunc': ('frame', 'u8', None),
}


def layout_bytes(lay) -> bytes:
    """A ``layout.dat`` image from ``{count, records}`` (zero records up to the count, at most
    1000, so every index a reader accepts is inside the image)."""
    if not lay:
        return b'\0\0'
    recs = {int(k): v for k, v in lay['records'].items()}
    n = max(max(recs) + 1 if recs else 0, lay['count'] if 0 < lay['count'] <= 1000 else 0)
    b = bytearray(2 + 14 * n)
    struct.pack_into('>h', b, 0, lay['count'])
    for i, (kind, param, x, y, u, v, ww, hh, fl) in recs.items():
        struct.pack_into('>BhhhBBhhB', b, 2 + 14 * i, kind & 0xff, param, x, y, u & 0xff,
                         v & 0xff, ww, hh, fl & 0xff)
    return bytes(b)


def decode_world(st: dict) -> H.World:
    return H.World(unruns(st['menu'], H.MENU_SIZE), st.get('lines', ()), st.get('ranges', ()),
                   st.get('columns_n', 0), st.get('last', 0), H.HelpInfo.from_json(st.get('help')),
                   layout_bytes(st.get('layout')), st.get('anims', ()), st.get('widgets', (0, 0, 0)),
                   st.get('font', 1), st.get('native_reset', True))


def ret_value(kind: str, v):
    if kind == 'void':
        return None
    if kind == 'ref':
        return v
    v = int(v or 0)
    if kind == 'u8':
        return v & 0xFF
    return H.s32(v)


def model_vector(case: dict) -> dict:
    """One vector's expected outputs."""
    w = decode_world(case['state'])
    before = bytes(w.m)
    a = case['args']
    _fam, kind, fn = CALLS[case['routine']]
    if case['routine'] == 'MenuClass::MenuFunc':
        rets = []
        for i, inp in enumerate(a['inputs']):
            w.call('frame', i)
            w.inp = H.Input.from_json(inp)
            rets.append(H.menu_func(w) & 0xFF)
            H.draw_menu(w)
        ret = rets
    else:
        if a.get('inputs'):
            w.inp = H.Input.from_json(a['inputs'][0])
        ret = ret_value(kind, fn(w, a))
    out = {'ret': ret, 'menu': changed(before, w.m), 'calls': w.calls}
    if case['routine'] in ('GameClass::LoadHelp', 'GameClass::InitHelpInfo'):
        out['help'] = w.help.to_json()
    return out


def replay(vec: dict):
    """(model output == ``vec['expect']``, the model output)."""
    got = model_vector(vec)
    return got == vec['expect'], got
