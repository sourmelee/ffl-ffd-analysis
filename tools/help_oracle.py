#!/usr/bin/env python3
"""help_oracle.py — the ORIGINAL Help screen under emulation, diffed against ``ffd/menus/help.py``.

Every Help-screen routine of ``libjniproxy.so`` runs natively on a synthetic GameClass (the
help strings, the column ranges, the help table, ``layout.dat``, the MenuClass at +0x34460):
``GameClass::LoadHelp`` / ``InitHelpInfo`` / ``GetHelp*``, ``MenuClass::SetHelpDialog`` (both),
``SetHelp`` (both), ``HelpFuncStart``, ``InitHelpInfo``, ``HelpFunc`` / ``HelpFuncColumn`` /
``HelpFuncPage`` / ``HelpFuncPageReturn``, ``InitHelpReturn``, ``InitMenuMode`` (11, 12 and the
modes help returns to), ``ResetWidget`` / ``AddWidget`` / ``GameClass::GetLayoutDataParam``,
``MoveWidget`` (the touch layer; the touch position answered as floats), ``DrawHelp`` /
``DrawHelpColumn`` / ``DrawHelpPage`` / ``DrawMenu`` and ``MenuFunc`` frame after frame — with
``MATH_MAX`` / ``MATH_MIN``, ``vector2::operator=`` and ``GetColor`` native.  Keys, sounds, the
touch panel, the draw calls, the debug print, the allocator and the privacy-policy JNI call
(a fake ``JNIEnv``) are logged stubs; libc ``memset`` is implemented.

Families (``ffd.menus.help.FAMILIES``): ``load``, ``get``, ``set``, ``func``, ``reset``,
``return``, ``touch``, ``draw``, ``frame``; ``edges`` runs forced corner cases.  No game data:
every string, range, layout record and touch is synthetic.

    python tools/help_oracle.py diff [--n N] [--family F]
    python tools/help_oracle.py export-vectors [--out FILE]
    python tools/help_oracle.py export-engine [--vectors FILE] [--out FILE]   # no ARM needed
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from arm_harness import DEFAULT_SO, FRet, HAVE_DEPS, STUB_BASE  # noqa: E402
from ffd.battle.vectors import changed, runs, unruns  # noqa: E402
from ffd.menus import help as H  # noqa: E402
from ffd.menus import help_vectors as HV  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(HERE), 'tests', 'fixtures')

SYM = {
    'GameClass::LoadHelp': '_ZN9GameClass8LoadHelpEv',
    'GameClass::InitHelpInfo': '_ZN9GameClass12InitHelpInfoEv',
    'GameClass::GetHelpColumnCount': '_ZN9GameClass18GetHelpColumnCountEv',
    'GameClass::GetHelpPageCount': '_ZN9GameClass16GetHelpPageCountEi',
    'GameClass::GetHelpTotalLineCount': '_ZN9GameClass21GetHelpTotalLineCountEi',
    'GameClass::GetHelpLineCount': '_ZN9GameClass16GetHelpLineCountEii',
    'GameClass::GetHelpMessageColumn': '_ZN9GameClass20GetHelpMessageColumnEi',
    'GameClass::GetHelpMessageLine': '_ZN9GameClass18GetHelpMessageLineEiii',
    'GameClass::GetLayoutDataParam': '_ZN9GameClass18GetLayoutDataParamEii',
    'MenuClass::InitHelpInfo': '_ZN9MenuClass12InitHelpInfoEv',
    'MenuClass::SetHelpDialog()': '_ZN9MenuClass13SetHelpDialogEv',
    'MenuClass::SetHelpDialog': '_ZN9MenuClass13SetHelpDialogEiib',
    'MenuClass::SetHelp': '_ZN9MenuClass7SetHelpEiiib',
    'MenuClass::SetHelp()': '_ZN9MenuClass7SetHelpEv',
    'MenuClass::HelpFuncStart': '_ZN9MenuClass13HelpFuncStartEv',
    'MenuClass::HelpFunc': '_ZN9MenuClass8HelpFuncEv',
    'MenuClass::HelpFuncColumn': '_ZN9MenuClass14HelpFuncColumnEv',
    'MenuClass::HelpFuncPage': '_ZN9MenuClass12HelpFuncPageEv',
    'MenuClass::HelpFuncPageReturn': '_ZN9MenuClass18HelpFuncPageReturnEv',
    'MenuClass::ResetWidget': '_ZN9MenuClass11ResetWidgetEbb',
    'MenuClass::AddWidget': '_ZN9MenuClass9AddWidgetEii',
    'MenuClass::InitHelpReturn': '_ZN9MenuClass14InitHelpReturnEv',
    'MenuClass::InitMenuMode': '_ZN9MenuClass12InitMenuModeEibb',
    'MenuClass::MoveWidget': '_ZN9MenuClass10MoveWidgetEv',
    'MenuClass::DrawHelp': '_ZN9MenuClass8DrawHelpEP13MtxGraphics3D',
    'MenuClass::DrawHelpColumn': '_ZN9MenuClass14DrawHelpColumnEP13MtxGraphics3D',
    'MenuClass::DrawHelpPage': '_ZN9MenuClass12DrawHelpPageEP13MtxGraphics3D',
    'MenuClass::DrawMenu': '_ZN9MenuClass8DrawMenuEP13MtxGraphics3D',
    'MenuClass::MenuFunc': '_ZN9MenuClass8MenuFuncEv',
}
NATIVE = frozenset(SYM.values()) | {'_Z8MATH_MAXii', '_Z8MATH_MINii', '_ZN7vector2aSERKS_',
                                    '_ZN9GameClass8GetColorEiiii'}
RESET = SYM['MenuClass::ResetWidget']
GAMECLASS = {k for k in SYM if k.startswith('GameClass::')}
DRAW_GFX = ('MenuClass::DrawHelp', 'MenuClass::DrawHelpColumn', 'MenuClass::DrawHelpPage',
            'MenuClass::DrawMenu')
JNI = {0x388: 'GetStaticMethodID', 0x538: 'NewStringUTF'}
ACTIVITY, MID, JSTR = 0xAC71, 0x3E7, 0x5715
GC_SIZE = 0x7c000
FONT = 0xF0A7

if HAVE_DEPS:
    from arm_harness import ArmHarness  # noqa: E402

    class HelpOracle(ArmHarness):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path, native=NATIVE, null_guard=True)
            self.arg_count = 8
            self.native = set(NATIVE)
            base = STUB_BASE + 0x80000
            self.jni_addr = {}
            for k, (off, name) in enumerate(sorted(JNI.items())):
                a = base + 8 * k
                self.stub_names[a] = name
                self.jni_addr[off] = a

        def is_native(self, name):
            return name in self.native
else:                                                   # pragma: no cover
    HelpOracle = None


def _cstr(o, a, n=96):
    return o.read(a, n).split(b'\0', 1)[0].decode('latin-1')


def _f(bits):
    return H.ffrom(bits)


# ======================================================================= ARM ===
def install(o, case):
    """A fresh heap holding the case's GameClass, MenuClass, strings, tables and stubs."""
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    o.log = _Log()
    st = case['state']
    o.native = set(NATIVE)
    if not st.get('native_reset', True):
        o.native.discard(RESET)
    gc = o.alloc(GC_SIZE)
    app = o.alloc(0x40)
    o.set_applet(gc, app)
    menu = gc + H.MENU
    o.gc, o.menu = gc, menu
    lay = HV.layout_bytes(st.get('layout'))
    lp = o.alloc(len(lay) + 16)
    o.write(lp, lay)
    o.w64(gc + H.GC_LAYOUT, lp)
    o.gcgfx = o.alloc(16)
    o.w64(gc + H.GC_GFX, o.gcgfx)
    # the help strings and the ranges
    o.refs, line_ptr = {}, {}
    lines = st.get('lines', [])
    arr = o.alloc(8 * len(lines) + 16)
    for i, s in enumerate(lines):
        b = s.encode('utf-8') + b'\0'
        p = o.alloc(len(b) + 1, 1)
        o.write(p, b)
        o.w64(arr + 8 * i, p)
        o.refs[p], line_ptr[i] = i, p
    o.w64(gc + H.GC_HELP_TEXT, arr)
    rg = st.get('ranges', [])
    rp = o.alloc(4 * len(rg) + 16)
    for i, (s, e) in enumerate(rg):
        o.write(rp + 4 * i, struct.pack('<hh', s, e))
    o.w64(gc + H.GC_RANGES, rp)
    o.w32(gc + H.GC_COLUMNS, st.get('columns_n', 0))
    o.w32(gc + H.GC_LAST, st.get('last', 0))
    o.ends = set()
    hi = st.get('help')
    if hi is not None:
        o.w32(gc + H.GC_HELP, hi['count'])
        if hi['counts'] is not None:
            cp = o.alloc(4 * len(hi['counts']) + 16)
            for i, c in enumerate(hi['counts']):
                o.w32(cp + 4 * i, 0 if c is None else c)
            o.w64(gc + H.GC_HELP + 8, cp)
        if hi['columns'] is not None:
            colp = o.alloc(8 * len(hi['columns']) + 16)
            for i, ent in enumerate(hi['columns']):
                if ent is None:
                    continue
                ap = o.alloc(8 * len(ent) + 16)
                for j, e in enumerate(ent):
                    if e == H.END:
                        p = o.alloc(1, 1)
                        o.ends.add(p)
                    else:
                        p = line_ptr[e]
                    o.w64(ap + 8 * j, p)
                o.w64(colp + 8 * i, ap)
            o.w64(gc + H.GC_HELP + 0x10, colp)
    # MenuClass
    o.write(menu, unruns(st['menu'], H.MENU_SIZE))
    o.anim_ptr = {}
    for k in st.get('anims', ()):
        c = o.alloc(0x100)
        o.w64(menu + H.MN_ANIMS + 8 * k, c)
        o.anim_ptr[c] = k
    o.widget_ptr = {}
    for k, on in enumerate(st.get('widgets', (0, 0, 0))):
        if on:
            p = o.alloc(0x50)
            o.w64(menu + H.MN_WIDGETS[k], p)
            o.widget_ptr[p] = k
    o.gfx = o.alloc(0x500)
    o.w64(o.gfx + 0x4b0, FONT if st.get('font', 1) else 0)
    o.touch = o.alloc(0x40)
    env = o.alloc(16)
    table = o.alloc(0x800)
    o.w64(env, table)
    for off, addr in o.jni_addr.items():
        o.w64(table + off, addr)
    o.w64(o.syms['g_JNIEnv'], env)
    o.w64(o.syms['g_JNIActivity'], ACTIVITY)
    o.inp = H.Input()
    _stubs(o)
    return gc, menu


def _ref(o, p):
    if p == 0:
        return None
    if p in o.refs:
        return o.refs[p]
    if p in o.ends:
        return H.END
    return 'other'


class _Log(list):
    """The case's call log; ``append`` answers 0 so a logging lambda is a stub's return."""

    def append(self, x):
        super().append(x)
        return 0


def _stubs(o):
    log = o.log
    R = o.retval
    s32 = o.s32

    def malloc(a):
        n = s32(a[0])
        log.append(['_MALLOC', n])
        p = o.alloc(max(n, 1) + 16, 8)
        if max(n, 1) == 1:
            o.ends.add(p)
        return p
    R['_Z7_MALLOCi'] = malloc

    def memset(a):
        o.write(a[0], bytes([a[1] & 0xff]) * (a[2] & 0xffffffff))
        return a[0]
    R['memset'] = memset
    R['_ZN3App17setMemoryListTypeEi'] = lambda a: log.append(['App::setMemoryListType', s32(a[1])])
    R['_ZN3App19resetMemoryListTypeEv'] = lambda a: log.append(['App::resetMemoryListType'])
    R['_ZN9GameClass8_sprintfEPKcz'] = lambda a: log.append(
        ['_sprintf', _cstr(o, a[1]), s32(a[2]), s32(a[3]), s32(a[4]), s32(a[5])])
    R['_ZN9GameClass11ReserveSoftEii'] = lambda a: log.append(['ReserveSoft', s32(a[1]), s32(a[2])])
    R['_ZN14SoundCtrlClass9ReserveSEEi'] = lambda a: log.append(['ReserveSE', s32(a[1])])

    def key(name, attr):
        def f(a):
            m = s32(a[1])
            log.append([name, m])
            return int(bool(getattr(o.inp, attr) & m))
        return f
    R['_ZN9GameClass10KeyTriggerEi'] = key('KeyTrigger', 'trigger')
    R['_ZN9GameClass9KeyRepeatEi'] = key('KeyRepeat', 'repeat')

    def touch_info(a):
        log.append(['GetTouchInfo'])
        o.w8(o.touch + 6, o.inp.touching)
        o.w8(o.touch + 0x10, o.inp.touch10)
        return o.touch
    R['_Z12GetTouchInfov'] = touch_info

    def position(a):
        log.append(['MtxTouchPanel::GetPosition', s32(a[1])])
        return FRet((o.inp.x, o.inp.y))
    R['_ZN13MtxTouchPanel11GetPositionEi'] = position
    R['_ZN10MenuWidget16ResetSelectStateEv'] = lambda a: log.append(
        ['MenuWidget::ResetSelectState', o.widget_ptr.get(a[0], 'other')])
    R['_ZN9MenuClass27InitMenuItemCtrlSelectParamEi'] = lambda a: log.append(
        ['InitMenuItemCtrlSelectParam', s32(a[1])])
    R['_ZN9GameClass15SetRemainDialogEb'] = lambda a: log.append(['SetRemainDialog', a[1] & 0xff])
    R[RESET] = lambda a: log.append(['ResetWidget', a[1] & 0xff, a[2] & 0xff])
    R['_ZN9MenuClass10ConfigFuncEv'] = lambda a: log.append(['ConfigFunc'])
    R['_ZN9MenuClass10DrawConfigEP13MtxGraphics3D'] = lambda a: log.append(['DrawConfig'])
    R['_ZN10MtxAnmCtrl4ExecEv'] = lambda a: log.append(
        ['MtxAnmCtrl::Exec', o.anim_ptr.get(a[0], 'other'), o.r32(a[0] + H.ANIM_TIME)])
    # drawing
    R['_ZN9GameClass10DrawMenuBGEP13MtxGraphics3D'] = lambda a: log.append(
        ['DrawMenuBG'] if a[1] == o.gfx else ['DrawMenuBG', 'bad gfx'])
    R['_ZN9GameClass14DrawLayoutDataEiii'] = lambda a: log.append(
        ['DrawLayoutData', s32(a[1]), s32(a[2]), s32(a[3])])
    R['_ZN9GameClass8SetColorEi'] = lambda a: log.append(['SetColor', s32(a[1])])
    R['_ZN9MenuClass10DrawWidgetEP13MtxGraphics3D'] = lambda a: log.append(
        ['DrawWidget'] if a[1] == o.gfx else ['DrawWidget', 'bad gfx'])
    R['_ZN13MtxGraphics3D10SetScissorEiiii'] = lambda a: log.append(
        ['SetScissor', s32(a[1]), s32(a[2]), s32(a[3]), s32(a[4])] + ([] if a[0] == o.gfx else ['bad gfx']))
    R['_ZN13MtxGraphics3D12ResetScissorEv'] = lambda a: log.append(
        ['ResetScissor'] + ([] if a[0] == o.gfx else ['bad gfx']))

    def border(a):
        sp = o.sp()
        return log.append(['DrawBorderWindow', s32(a[2]), s32(a[3]), s32(a[4]), s32(a[5]), s32(a[6]),
                    s32(a[7]), o.r32(sp, True), o.r8(sp + 8)] + ([] if a[1] == o.gcgfx else ['bad gfx']))
    R['_ZN9GameClass16DrawBorderWindowEP13MtxGraphics3Diiiiiiib'] = border
    R['_ZN9GameClass14SetUserMessageEiPKc'] = lambda a: log.append(
        ['SetUserMessage', s32(a[1]), _ref(o, a[2])])
    R['_ZN7MtxFont7SetSizeEib'] = lambda a: log.append(
        ['MtxFont::SetSize', s32(a[1]), a[2] & 0xff] + ([] if a[0] == FONT else ['bad font']))
    R['_ZN13MtxGraphics3D8FillRectEiiii'] = lambda a: log.append(
        ['FillRect', s32(a[1]), s32(a[2]), s32(a[3]), s32(a[4]), o.r32(o.gfx + 0x4ac)])

    # the privacy-policy column (JNI)
    def method_id(a):
        log.append(['GetStaticMethodID', _cstr(o, a[2]), _cstr(o, a[3])]
                   + ([] if a[1] == ACTIVITY else ['bad class']))
        return MID

    def new_string(a):
        log.append(['NewStringUTF', _cstr(o, a[1])])
        return JSTR

    def call_static(a):
        ok = a[1] == ACTIVITY and a[2] == MID and a[3] == JSTR
        log.append(['CallStaticVoidMethod', 'webTo' if ok else 'mismatch'])
        return 0
    R['GetStaticMethodID'] = method_id
    R['NewStringUTF'] = new_string
    R['_ZN7_JNIEnv20CallStaticVoidMethodEP7_jclassP10_jmethodIDz'] = call_static


def _menu_image(o):
    b = bytearray(o.read(o.menu, H.MENU_SIZE))
    for lo, hi in H.POINTER_RANGES:
        b[lo:hi] = bytes(hi - lo)
    return b


def _help_out(o):
    gc = o.gc
    n = o.r32(gc + H.GC_HELP, True)
    cp, colp = o.r64(gc + H.GC_HELP + 8), o.r64(gc + H.GC_HELP + 0x10)
    counts = cols = None
    if cp:
        counts = []
        for i in range(max(n, 0)):
            c = o.r32(cp + 4 * i, True)
            counts.append(None if c == 0 else c)
    if colp:
        cols = []
        for i in range(max(n, 0)):
            ap = o.r64(colp + 8 * i)
            if not ap or counts is None or counts[i] is None:
                cols.append(None)
                continue
            cols.append([_ref(o, o.r64(ap + 8 * j)) for j in range(counts[i])])
    return {'count': n, 'counts': counts, 'columns': cols}


def arm_case(o, case):
    gc, menu = install(o, case)
    routine, a = case['routine'], case['args']
    before = _menu_image(o)
    sym = SYM[routine]
    this = gc if routine in GAMECLASS else menu
    _fam, kind, _fn = HV.CALLS[routine]
    if routine == 'MenuClass::MenuFunc':
        rets = []
        for i, inp in enumerate(a['inputs']):
            o.log.append(['frame', i])
            o.inp = H.Input.from_json(inp)
            rets.append(o.call(sym, menu) & 0xff)
            o.call(SYM['MenuClass::DrawMenu'], menu, o.gfx)
        ret = rets
    else:
        if a.get('inputs'):
            o.inp = H.Input.from_json(a['inputs'][0])
        args = {
            'GameClass::GetHelpPageCount': ('col',), 'GameClass::GetHelpTotalLineCount': ('col',),
            'GameClass::GetHelpLineCount': ('col', 'page'),
            'GameClass::GetHelpMessageColumn': ('col',),
            'GameClass::GetHelpMessageLine': ('col', 'page', 'line'),
            'GameClass::GetLayoutDataParam': ('rec', 'k'),
            'MenuClass::SetHelpDialog': ('col', 'page', 'top'),
            'MenuClass::SetHelp': ('col', 'page', 'ret', 'top'),
            'MenuClass::ResetWidget': ('a', 'b'), 'MenuClass::AddWidget': ('id', 'flags'),
            'MenuClass::InitMenuMode': ('mode', 'a', 'b'),
        }.get(routine, ())
        vals = [a[k] for k in args]
        if routine in DRAW_GFX:
            vals = [o.gfx]
        r = o.call(sym, this, *vals)
        if kind == 'ref':
            ret = _ref(o, r)
        else:
            ret = HV.ret_value(kind, r)
    out = {'ret': ret, 'menu': changed(before, _menu_image(o)), 'calls': o.log}
    if routine in ('GameClass::LoadHelp', 'GameClass::InitHelpInfo'):
        out['help'] = _help_out(o)
    return out


def run(o, case):
    got = arm_case(o, case)
    if o.null_hits:
        got['null'] = len(o.null_hits)
    return got, HV.model_vector(case)


# ================================================================ generators ===
LAYOUT_RECS = (H.LO_FRAME, H.LO_LIST, H.LO_ROW_TEXT, H.LO_ROW_CURSOR, H.LO_TITLE, H.LO_LINE, H.B_BACK)


def rand_layout(r, count=None):
    if count is None:
        count = r.choice((467, 467, 467, 0x187, 0x17a, 0x150, 0, -3))
    recs = {}
    for i in LAYOUT_RECS + tuple(r.randrange(0, 470) for _ in range(3)):
        recs[str(i)] = [r.randrange(1, 14), r.randrange(-40, 600), r.choice((20, 26, 0, -6, 300)),
                        r.choice((48, 50, 60, -10, 340)), r.randrange(256), r.randrange(256),
                        r.choice((600, 592, 40, 0, -8)), r.choice((296, 300, 40, 8, 4, 0, -20)),
                        r.randrange(256)]
    if r.random() < 0.7:                                 # the retail-like list frame
        recs[str(H.LO_FRAME)] = [3, 0, 20, 50, 0, 0, 600, r.choice((296, 300, 320)), 0]
        recs[str(H.B_BACK)] = [2, 9, 560, 4, 0, 0, 72, 40, 0]
    return {'count': count, 'records': recs}


def rand_lines(r, n):
    out = []
    for i in range(n):
        out.append('' if r.random() < 0.3 else f'l{i}' + 'x' * r.randrange(3))
    return out


def rand_text(r, n_cols=None, skip=True):
    """lines + ranges + column count (``load``)."""
    n = r.choice((0, 5, 20, 40, 60)) if n_cols != 0 else 10
    n = max(n, 1)
    lines = rand_lines(r, n)
    if n_cols is None:
        n_cols = r.choice((0, 1, 3, 8, 15, 16))
    ranges = []
    for _ in range(max(n_cols, 0) + r.choice((0, 0, 2))):
        s = r.randrange(n)
        ln = r.choice((-1, 0, 1, 2, 5, 17, 18, 30)) if skip else r.choice((0, 1, 2, 5, 17, 18, 30))
        e = min(s + ln - 1, n - 1)
        ranges.append([s, e])
    return lines, ranges, n_cols


def rand_help(r, n_cols=None):
    """A consistent help table (every column built; no skipped column)."""
    lines, ranges, n = rand_text(r, n_cols if n_cols is not None else r.choice((1, 3, 8, 15, 16, 20)),
                                 skip=False)
    w = H.World(lines=lines, ranges=ranges, n_columns=n)
    H.load_help(w)
    hi = w.help.to_json()
    if r.random() < 0.2 and n > 1:
        hi['count'] = r.randrange(n)                      # fewer columns than built
    return lines, ranges, n, hi


def rand_float(r, lo, hi):
    v = r.choice((r.randrange(lo, hi), r.randrange(lo, hi) + 0.5, r.randrange(lo, hi) + 0.25,
                  r.uniform(lo, hi)))
    return H.fbits(v)


def _w(m, off, v):
    struct.pack_into('<I', m, off, v & 0xffffffff)


def rand_menu(r, n_cols=8, mode=H.MODE_HELP, state=None):
    m = bytearray(H.MENU_SIZE)
    for off in (H.MN_PHASE_T, H.MN_TIME, H.MN_SEL0, H.MN_CUR, H.MN_FLAG34, H.MN_STATE):
        _w(m, off, r.choice((0, 0, 1, 3, 7, r.getrandbits(32))))
    _w(m, H.MN_PHASE, r.choice((1, 1, 1, 0, 2, 3)))
    _w(m, H.MN_CUR_MODE, mode)
    _w(m, H.MN_MODE, mode)
    _w(m, H.MN_FOLLOW, r.choice((-1, -1, 0, 3, -7)))
    _w(m, H.H_STATE, state if state is not None else r.choice((0, 1, 1, 2, 2, 3, -1)))
    _w(m, H.H_NEXT, r.choice((0, 1, 2, 1, 2)))
    _w(m, H.H_COLUMN, r.randrange(max(n_cols, 1)))
    _w(m, H.H_PAGE, r.choice((0, 0, 1, 2, -1, 5)))
    _w(m, H.H_RETURN, r.choice((-1, -1, 8, 8, 3)))
    _w(m, H.H_TOP_START, r.choice((0, 1, 1, 2, 3)))
    _w(m, H.H_TOP, r.choice((0, 2, 9)))
    for i in range(r.choice((0, 3, 9, 32))):              # widget table
        o = H.W_TABLE + H.W_SIZE * i
        for j, v in enumerate((r.choice((H.ROW_ID + i, 0x186, 99, -2)), r.randrange(-50, 640),
                               r.randrange(-50, 384), r.randrange(-10, 600), r.randrange(-10, 120),
                               r.choice((0, 8, 3, 9)))):
            _w(m, o + 4 * j, v)
    for off in (H.T_PRESS, H.T_TAP, H.T_DOWN, H.T_HELD, H.T_HOLD, H.T_HIT):
        _w(m, off, r.choice((0, 0, 0x186, H.ROW_ID + 2, 9, r.choice((10, 11, 12)))))
    for off in (H.T_POS, H.T_POS + 4, H.T_START, H.T_START + 4):
        _w(m, off, rand_float(r, -20, 660))
    m[H.T_WAS] = r.choice((0, 0, 1))
    _w(m, H.MN_SLIDE, r.choice((0, 0, 0, 0, 1, 2, 4, 5, 6)))
    _w(m, H.L_SCROLL, r.choice((0, 0, 10, 44, 100, 300, 700, 2000)))
    _w(m, H.L_ROWS, r.choice((n_cols, 0, 1, 20, 40)))
    _w(m, H.L_REC, r.choice((H.LO_FRAME, H.LO_FRAME, 0, 0x186, 900)))
    _w(m, H.L_TOP, r.choice((52, 50, 0, 100)))
    _w(m, H.L_ROW_H, r.choice((44, 24, 24, 0, 7)))
    _w(m, H.L_VIEW_H, r.choice((292, 296, 316, 0, 30, -6)))
    _w(m, H.L_ID_STEP, r.choice((1, 1, 0, 2)))
    _w(m, H.L_FLAGS, r.choice((H.L_BAR, H.L_BAR, 0, H.L_EDGE, H.L_BAR | H.L_EDGE)))
    _w(m, H.L_SAVED, r.choice((0, 44, 88, 300)))
    _w(m, H.L_VEL, H.fbits(r.choice((0.0, 0.0, 0.5, -0.95, 1.0, -1.0, 3.25, -12.5, 40.0))))
    m[H.MN_DIALOG] = r.choice((0, 0, 0, 1))
    return m


def _state(r, n_cols, hi, lines, ranges, menu, **kw):
    st = {'menu': runs(menu), 'lines': lines, 'ranges': ranges, 'columns_n': n_cols,
          'last': r.choice((n_cols - 1, n_cols - 1, 3, 0)), 'help': hi, 'layout': rand_layout(r),
          'anims': sorted(r.sample(range(H.N_ANIMS), r.choice((0, 0, 1, 3)))),
          'widgets': [int(r.random() < 0.5) for _ in range(3)], 'font': int(r.random() < 0.8),
          'native_reset': True}
    st.update(kw)
    return st


def _base(r, mode=H.MODE_HELP, state=None, n_cols=None):
    lines, ranges, n, hi = rand_help(r, n_cols)
    m = rand_menu(r, hi['count'], mode, state)
    return lines, ranges, n, hi, m


K_SET = (0, 0, H.K_OK, H.K_CANCEL, H.K_UP, 0x80100, H.K_LEFT, 0x40040, 0x20, 0x100000, 0x7f03fe)


def rand_keys(r):
    t = r.choice(K_SET) | (r.choice(K_SET) if r.random() < 0.2 else 0)
    rep = r.choice(K_SET) | (r.choice(K_SET) if r.random() < 0.2 else 0)
    return t, rep


def rand_input(r, touching=None):
    t, rep = rand_keys(r)
    return {'trigger': t, 'repeat': rep,
            'touching': int(r.random() < 0.5) if touching is None else touching,
            'touch10': int(r.random() < 0.2), 'x': rand_float(r, -20, 660), 'y': rand_float(r, -20, 400)}


# --- families -----------------------------------------------------------------
def gen_load(r):
    lines, ranges, n = rand_text(r)
    n = min(n, len(ranges)) if r.random() < 0.9 else r.choice((-2, 0, min(n, len(ranges))))
    m = bytearray(H.MENU_SIZE)
    hi = {'count': r.randrange(-3, 40), 'counts': None, 'columns': None}
    return {'case': 'load', 'routine': 'GameClass::LoadHelp', 'args': {},
            'state': {'menu': runs(m), 'lines': lines, 'ranges': ranges, 'columns_n': n,
                      'last': n - 1, 'help': hi}}


def gen_get(r):
    lines, ranges, n, hi = rand_help(r)
    routine = r.choice(('GameClass::GetHelpColumnCount', 'GameClass::GetHelpPageCount',
                        'GameClass::GetHelpTotalLineCount', 'GameClass::GetHelpLineCount',
                        'GameClass::GetHelpMessageColumn', 'GameClass::GetHelpMessageLine',
                        'GameClass::GetHelpMessageLine', 'GameClass::InitHelpInfo'))
    a = {}
    nb = len(hi['columns'])
    if routine in ('GameClass::GetHelpPageCount', 'GameClass::GetHelpTotalLineCount',
                   'GameClass::GetHelpLineCount'):
        a['col'] = r.randrange(nb)
        if r.random() < 0.3:                              # any count (only the counts are read)
            hi['counts'][a['col']] = r.choice((0, 1, 16, 17, 18, 34, 35, -5, 0x7ffffff0, r.getrandbits(32) - 2**31))
        a['page'] = r.choice((0, 0, 1, 2, 3, -1, 126322568, r.randrange(-3, 6)))
    elif routine == 'GameClass::GetHelpMessageColumn':
        a['col'] = r.choice((r.randrange(nb), r.randrange(nb + 3), hi['count'], hi['count'] - 1))
        a['col'] = max(a['col'], 0)
        if a['col'] < hi['count'] and a['col'] >= nb:
            a['col'] = nb - 1
    elif routine == 'GameClass::GetHelpMessageLine':
        col = r.choice((r.randrange(nb), r.randrange(nb + 3)))
        if col < hi['count'] and col >= nb:
            col = nb - 1
        c = hi['counts'][min(col, nb - 1)]
        idx = r.choice((-1, 0, 1, c - 2, c - 1, c, c + 3, r.randrange(-1, c + 2)))
        page = r.choice((0, 0, 1, 2))
        a = {'col': col, 'page': page, 'line': idx - 17 * page}
    m = bytearray(H.MENU_SIZE)
    return {'case': 'get', 'routine': routine, 'args': a,
            'state': {'menu': runs(m), 'lines': lines, 'ranges': ranges, 'columns_n': n,
                      'last': n - 1, 'help': hi}}


def _safe_mode(r):
    return r.choice((H.MODE_HELP, H.MODE_HELP, H.MODE_HELP, 9, 10, 12, 14, 20, -1))


def gen_set(r):
    routine = r.choice(('MenuClass::InitHelpInfo', 'MenuClass::SetHelpDialog()', 'MenuClass::SetHelp()',
                        'MenuClass::SetHelpDialog', 'MenuClass::SetHelpDialog', 'MenuClass::SetHelp',
                        'MenuClass::SetHelp', 'MenuClass::HelpFuncStart'))
    lines, ranges, n, hi, m = _base(r, _safe_mode(r))
    nb = len(hi['columns'])
    a = {}
    if routine in ('MenuClass::SetHelpDialog', 'MenuClass::SetHelp'):
        a = {'col': r.choice((r.randrange(nb), 0, 7, 14)), 'page': r.choice((0, 1, 3, -2, 99)),
             'top': r.choice((0, 0, 1, 2, 3, 0xff))}
        if a['col'] >= nb:
            a['col'] = nb - 1
        if routine == 'MenuClass::SetHelp':
            a['ret'] = r.choice((-1, 8, 8, 3, 0))
    return {'case': 'set', 'routine': routine, 'args': a,
            'state': _state(r, n, hi, lines, ranges, m)}


def gen_func(r):
    routine = r.choice(('MenuClass::HelpFunc', 'MenuClass::HelpFunc', 'MenuClass::HelpFuncColumn',
                        'MenuClass::HelpFuncPage', 'MenuClass::HelpFuncPageReturn'))
    lines, ranges, n, hi, m = _base(r, H.MODE_HELP)
    col = struct.unpack_from('<i', m, H.H_COLUMN)[0]
    if r.random() < 0.15:
        _w(m, H.H_COLUMN, H.COLUMN_PRIVACY if len(hi['columns']) > 14 else col)
    col = struct.unpack_from('<i', m, H.H_COLUMN)[0]
    _w(m, H.T_TAP, r.choice((0, 0, H.B_BACK, H.ROW_ID + col, H.ROW_ID + col + 1, 7)))
    _w(m, H.T_DOWN, r.choice((0, 0, H.ROW_ID - 1, H.ROW_ID, H.ROW_ID + 3, 30000, -1)))
    inp = rand_input(r)
    return {'case': 'func', 'routine': routine, 'args': {'inputs': [inp]},
            'state': _state(r, n, hi, lines, ranges, m)}


def gen_reset(r):
    routine = r.choice(('MenuClass::ResetWidget', 'MenuClass::ResetWidget', 'MenuClass::ResetWidget',
                        'MenuClass::AddWidget', 'GameClass::GetLayoutDataParam'))
    lines, ranges, n, hi, m = _base(r, _safe_mode(r), r.choice((0, 1, 1, 2, 2, 5)))
    st = _state(r, n, hi, lines, ranges, m)
    if routine == 'MenuClass::ResetWidget':
        a = {'a': r.choice((0, 1)), 'b': r.choice((0, 1, 1, 2, 3))}
    elif routine == 'MenuClass::AddWidget':
        recs = [int(k) for k in st['layout']['records']]
        a = {'id': r.choice(recs + [-1, 900]), 'flags': r.choice((3, 0, 8, -1))}
    else:
        recs = [int(k) for k in st['layout']['records']]
        a = {'rec': r.choice(recs + [-1, st['layout']['count'], st['layout']['count'] - 1]),
             'k': r.choice((0, 1, 2, 3, 4, 5, 6, 7, 8, 9, -1))}
        if 0 <= a['rec'] < st['layout']['count'] and str(a['rec']) not in st['layout']['records']:
            a['rec'] = H.LO_FRAME
    return {'case': 'reset', 'routine': routine, 'args': a, 'state': st}


def gen_return(r):
    routine = r.choice(('MenuClass::InitHelpReturn', 'MenuClass::InitMenuMode', 'MenuClass::InitMenuMode'))
    lines, ranges, n, hi, m = _base(r, H.MODE_HELP)
    _w(m, H.H_RETURN, r.choice((-1, 8, 8, 9, 11, 14, 17, -5)))
    a = {}
    if routine == 'MenuClass::InitMenuMode':
        a = {'mode': r.choice((12, 12, 12, 11, 8, 9, 14, -1, 30)), 'a': r.choice((0, 1)),
             'b': r.choice((0, 1, 2, 3))}
    return {'case': 'return', 'routine': routine, 'args': a,
            'state': _state(r, n, hi, lines, ranges, m, native_reset=False)}


def _row_point(r, st, m):
    """A touch point inside (or near) a list row."""
    rec = st['layout']['records'].get(str(H.LO_FRAME))
    x0, y0 = (rec[2], rec[3]) if rec else (20, 50)
    k = r.randrange(8)
    x = x0 + 2 + r.choice((0, 1, 100, 300, 587, 588, 589, -1))
    y = y0 + 2 + 44 * k + r.choice((0, 1, 22, 43, 44))
    return float(x) + r.choice((0, 0.5, 0.25)), float(y) + r.choice((0, 0.5, -0.5))


def gen_touch(r):
    lines, ranges, n, hi, m = _base(r, H.MODE_HELP, r.choice((1, 2)))
    st = _state(r, n, hi, lines, ranges, m)
    if r.random() < 0.6:                                  # a real list: the widgets ResetWidget makes
        w = HV.decode_world(st)
        H.reset_widget(w, 1, r.choice((0, 1)))
        _w(w.m, H.L_SCROLL, r.choice((0, 0, 20, 44, 88, 130, 500)))
        for off, v in ((H.T_PRESS, r.choice((0, H.ROW_ID + 1, 0x186))), (H.L_VEL, H.fbits(r.choice((0.0, 0.0, 5.5, -2.0, 0.9))))):
            _w(w.m, off, v)
        w.m[H.T_WAS] = r.choice((0, 1))
        _w(w.m, H.T_START, H.fbits(r.choice((300.0, 600.0, 610.5, 30.0))))
        _w(w.m, H.T_START + 4, H.fbits(r.choice((100.0, 60.0, 200.25, 340.0))))
        st['menu'] = runs(w.m)
        m = w.m
    inp = rand_input(r)
    if r.random() < 0.5:
        x, y = _row_point(r, st, m)
        inp['x'], inp['y'] = H.fbits(x), H.fbits(y)
    return {'case': 'touch', 'routine': 'MenuClass::MoveWidget', 'args': {'inputs': [inp]}, 'state': st}


def gen_draw(r):
    routine = r.choice(('MenuClass::DrawHelp', 'MenuClass::DrawHelpColumn', 'MenuClass::DrawHelpPage',
                        'MenuClass::DrawHelpPage', 'MenuClass::DrawMenu'))
    mode = r.choice((H.MODE_HELP, H.MODE_HELP, H.MODE_HELP, H.MODE_CONFIG, 12, 14, 20))
    lines, ranges, n, hi, m = _base(r, mode, r.choice((0, 1, 1, 2, 2, 3, -1)))
    _w(m, H.L_ROW_H, r.choice((44, 24, 24, 0, 7)))
    _w(m, H.L_SCROLL, r.choice((0, 0, 10, 44, 100, 300, 700)))
    _w(m, H.MN_PHASE_T, r.choice((0, 1, 4, 5, 6, -2)))
    nb = len(hi['columns'])
    col = r.choice((r.randrange(nb), r.randrange(nb), hi['count'] + 1))
    if hi['count'] > col >= nb:
        col = nb - 1
    _w(m, H.H_COLUMN, col)
    st = _state(r, n, hi, lines, ranges, m)
    st['last'] = r.choice((col, col, n - 1, -1))
    return {'case': 'draw', 'routine': routine, 'args': {}, 'state': st}


def _touch_script(r, st, m, frames):
    """Per-frame inputs: keys, and touch strokes on the list (tap, hold, drag, scroll bar)."""
    out = []
    while len(out) < frames:
        kind = r.choice(('keys', 'keys', 'tap', 'drag', 'bar', 'idle'))
        if kind == 'keys':
            out.append(rand_input(r, touching=0))
        elif kind == 'idle':
            out.append({'trigger': 0, 'repeat': 0, 'touching': 0, 'touch10': 0, 'x': 0, 'y': 0})
        else:
            x, y = _row_point(r, st, m)
            if kind == 'bar':
                rec = st['layout']['records'].get(str(H.LO_FRAME)) or [0, 0, 20, 50, 0, 0, 600, 296, 0]
                x = float(rec[2] + rec[6] - r.choice((1, 20, 47, 48)))
            n = r.choice((1, 2, 3, 12)) if kind == 'tap' else r.choice((2, 4, 6))
            for i in range(n):
                dy = 0.0 if kind == 'tap' else r.choice((-30.0, -9.5, 6.0, 25.0)) * i
                out.append({'trigger': 0, 'repeat': 0, 'touching': 1, 'touch10': int(i == 0),
                            'x': H.fbits(x), 'y': H.fbits(y + dy)})
            out.append({'trigger': 0, 'repeat': 0, 'touching': 0, 'touch10': 0,
                        'x': H.fbits(x), 'y': H.fbits(y)})
    return out[:frames]


def gen_frame(r):
    config = r.random() < 0.35
    lines, ranges, n, hi = rand_help(r, r.choice((8, 15, 16, 20)))
    w = H.World(lines=lines, ranges=ranges, n_columns=n, help_info=H.HelpInfo.from_json(hi),
                layout=HV.layout_bytes(rand_layout(r, 467)))
    if config:
        _w(w.m, H.MN_CUR_MODE, H.MODE_CONFIG)
        _w(w.m, H.MN_MODE, H.MODE_HELP)
        _w(w.m, H.H_STATE, r.choice((0, 0, 1)))
        _w(w.m, H.H_NEXT, 0)
    else:
        _w(w.m, H.MN_CUR_MODE, H.MODE_HELP)
        _w(w.m, H.MN_MODE, H.MODE_HELP)
        nb = len(hi['columns'])
        H.set_help_dialog(w, r.randrange(nb), r.choice((0, 1)), r.choice((0, 1, 1)))
        w.calls.clear()
    _w(w.m, H.MN_PHASE, r.choice((0, 1, 1)))
    _w(w.m, H.MN_PHASE_T, r.choice((0, 3, 5)))
    _w(w.m, H.MN_FOLLOW, -1)
    w.m[H.MN_DIALOG] = int(r.random() < 0.1)
    st = {'menu': runs(w.m), 'lines': lines, 'ranges': ranges, 'columns_n': n, 'last': n - 1,
          'help': hi, 'layout': None, 'anims': sorted(r.sample(range(H.N_ANIMS), r.choice((0, 1, 2)))),
          'widgets': [int(r.random() < 0.5) for _ in range(3)], 'font': 1,
          'native_reset': not config}
    lay = rand_layout(r, 467)
    lay['records'][str(H.LO_FRAME)] = [3, 0, 20, 50, 0, 0, 600, 300, 0]
    st['layout'] = lay
    if not config:                                        # rebuild the widgets on this layout
        w2 = HV.decode_world(st)
        H.reset_widget(w2, 1, 1)
        st['menu'] = runs(w2.m)
    inputs = _touch_script(r, st, w.m, r.choice((6, 10, 16, 24)))
    return {'case': 'frame', 'routine': 'MenuClass::MenuFunc', 'args': {'inputs': inputs}, 'state': st}


GEN = {'load': gen_load, 'get': gen_get, 'set': gen_set, 'func': gen_func, 'reset': gen_reset,
       'return': gen_return, 'touch': gen_touch, 'draw': gen_draw, 'frame': gen_frame}
EXPORT_N = {'load': 40, 'get': 60, 'set': 50, 'func': 80, 'reset': 50, 'return': 30, 'touch': 80,
            'draw': 50, 'frame': 40}


# ================================================================ edges ===
FIXED_LAYOUT = {'count': 467, 'records': {str(H.LO_FRAME): [3, 0, 20, 50, 0, 0, 600, 300, 0],
                                          str(H.B_BACK): [2, 9, 560, 4, 0, 0, 72, 40, 0],
                                          str(H.LO_LIST): [1, 5, 0, 0, 0, 0, 0, 0, 0]}}


def edge_cases():
    """Forced corners: the 17-line page boundary, empty / one-line / skipped columns, the
    privacy column, OK on the last page, a tap on the selected row, Back, the 4-px drag
    threshold, a touch on a coasting list, the scroll clamp, the scroll bar strip, the slide
    lock, ÷ 0 row heights, the fade steps."""
    out = []
    # LoadHelp: 16 and 17 body lines (the terminator makes the 17-line column 2 pages)
    lines = ['T'] + [f'b{i}' for i in range(40)] + ['', '', 'z', '']
    for rg in ([0, 16], [0, 17], [0, 18], [41, 43], [42, 42], [41, 40], [41, 39], [5, 4], [44, 44]):
        out.append({'case': 'load', 'routine': 'GameClass::LoadHelp', 'args': {},
                    'state': {'menu': runs(bytearray(H.MENU_SIZE)), 'lines': lines, 'ranges': [rg, [0, 3]],
                              'columns_n': 2, 'last': 1, 'help': {'count': 0, 'counts': None, 'columns': None}}})
    w = H.World(lines=lines, ranges=[[0, 16], [0, 17], [0, 33], [0, 34], [41, 40]], n_columns=5)
    H.load_help(w)
    hi = w.help.to_json()
    for col in range(5):
        for page in (0, 1, 2):
            for routine in ('GameClass::GetHelpPageCount', 'GameClass::GetHelpLineCount'):
                out.append({'case': 'get', 'routine': routine, 'args': {'col': col, 'page': page},
                            'state': {'menu': runs(bytearray(H.MENU_SIZE)), 'lines': lines,
                                      'ranges': [], 'columns_n': 5, 'last': 4, 'help': hi}})
        for line in (-1, 0, 15, 16, 17, 33):
            out.append({'case': 'get', 'routine': 'GameClass::GetHelpMessageLine',
                        'args': {'col': col, 'page': 0, 'line': line},
                        'state': {'menu': runs(bytearray(H.MENU_SIZE)), 'lines': lines, 'ranges': [],
                                  'columns_n': 5, 'last': 4, 'help': hi}})
    lines16, ranges16, n16, hi16 = rand_help(random.Random('e16'), 16)
    hi16['count'] = 16

    def st_of(m, **kw):
        s = {'menu': runs(m), 'lines': lines16, 'ranges': ranges16, 'columns_n': 16, 'last': 15,
             'help': hi16, 'layout': FIXED_LAYOUT, 'anims': [],
             'widgets': [1, 0, 1], 'font': 1, 'native_reset': True}
        s.update(kw)
        return s

    def menu(state, col=0, page=0, ret=-1, top=1, fields=None):
        m = bytearray(H.MENU_SIZE)
        for off, v in ((H.MN_CUR_MODE, 11), (H.MN_MODE, 11), (H.MN_PHASE, 1), (H.MN_FOLLOW, -1),
                       (H.H_STATE, state), (H.H_NEXT, state), (H.H_COLUMN, col), (H.H_PAGE, page),
                       (H.H_RETURN, ret), (H.H_TOP_START, top), (H.L_ROW_H, 44), (H.L_VIEW_H, 292),
                       (H.L_TOP, 52), (H.L_ROWS, 16), (H.L_ID_STEP, 1), (H.L_FLAGS, H.L_BAR),
                       (H.L_REC, H.LO_FRAME)):
            _w(m, off, v)
        for off, v in (fields or {}).items():
            _w(m, off, v)
        return m

    def inp(trigger=0, repeat=0, touching=0, x=0.0, y=0.0, touch10=0):
        return {'trigger': trigger, 'repeat': repeat, 'touching': touching, 'touch10': touch10,
                'x': H.fbits(x), 'y': H.fbits(y)}

    for col, tap, trig in ((14, 0, H.K_OK), (14, H.ROW_ID + 14, 0), (3, H.ROW_ID + 3, 0), (3, H.ROW_ID + 4, 0),
                           (3, H.B_BACK, 0), (0, 0, H.K_CANCEL), (15, 0, 0)):
        for ret in (-1, 8):
            m = menu(1, col, ret=ret, fields={H.T_TAP: tap, H.T_DOWN: H.ROW_ID + 5})
            out.append({'case': 'func', 'routine': 'MenuClass::HelpFuncColumn',
                        'args': {'inputs': [inp(trigger=trig, repeat=H.K_UP if col == 0 else 0x80100)]},
                        'state': st_of(m)})
    for page in (0, 1, 2):
        for rep in (H.K_OK, 0x40040, H.K_LEFT, H.K_LEFT | H.K_OK):
            for top in (0, 1):
                m = menu(2, 1, page, top=top)
                out.append({'case': 'func', 'routine': 'MenuClass::HelpFuncPage',
                            'args': {'inputs': [inp(repeat=rep)]}, 'state': st_of(m)})
    # MoveWidget: the 4-px threshold, a touch while coasting, clamps, the bar strip, the slide lock
    for dy in (-4.0, -4.5, 4.0, 4.25, 0.0):
        w = HV.decode_world(st_of(menu(1)))
        H.reset_widget(w, 1, 1)
        w.m[H.T_WAS] = 1
        _w(w.m, H.T_PRESS, H.ROW_ID + 2)
        _w(w.m, H.T_START, H.fbits(100.0))
        _w(w.m, H.T_START + 4, H.fbits(160.0))
        _w(w.m, H.T_POS + 4, H.fbits(160.0))
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=100.0, y=160.0 + dy)]}, 'state': st_of(w.m)})
    for vel, was, touching in ((3.5, 0, 1), (3.5, 1, 1), (1.1, 1, 0), (1.0, 0, 0), (-1.12, 0, 0), (0.0, 1, 0)):
        w = HV.decode_world(st_of(menu(1)))
        H.reset_widget(w, 1, 1)
        w.m[H.T_WAS] = was
        _w(w.m, H.L_VEL, H.fbits(vel))
        _w(w.m, H.L_SCROLL, 88)
        _w(w.m, H.T_PRESS, H.ROW_ID + 3)
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=touching, x=200.0, y=190.0)]}, 'state': st_of(w.m)})
    for scroll, vel in ((0, 2.0), (0, -2.0), (412, -3.0), (412, 3.0), (300, -200.0)):
        w = HV.decode_world(st_of(menu(1)))
        H.reset_widget(w, 1, 1)
        _w(w.m, H.L_SCROLL, scroll)
        _w(w.m, H.L_VEL, H.fbits(vel))
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp()]}, 'state': st_of(w.m)})
    for sx in (571.5, 572.0, 619.75, 620.0):
        for y in (50.0, 76.0, 200.0, 345.5):
            w = HV.decode_world(st_of(menu(2, 1)))
            H.reset_widget(w, 1, 1)
            w.m[H.T_WAS] = 1
            _w(w.m, H.T_START, H.fbits(sx))
            _w(w.m, H.T_START + 4, H.fbits(120.0))
            out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                        'args': {'inputs': [inp(touching=1, x=sx, y=y)]},
                        'state': st_of(w.m, layout={'count': 467, 'records': {
                            str(H.LO_FRAME): [3, 0, 20, 50, 0, 0, 600, 300, 0],
                            str(H.B_BACK): [2, 0, 560, 4, 0, 0, 72, 40, 0]}})})
    for slide in (1, 2, 5, 6):
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=40.0, y=80.0)]},
                    'state': st_of(menu(1, fields={H.MN_SLIDE: slide, H.T_PRESS: 7, H.L_VEL: H.fbits(2.0)}))})
    for rowh in (0, 24):
        for routine in ('MenuClass::DrawHelpPage', 'MenuClass::DrawHelpColumn'):
            out.append({'case': 'draw', 'routine': routine, 'args': {},
                        'state': st_of(menu(2, 15, fields={H.L_ROW_H: rowh, H.L_SCROLL: 30}), last=15)})
    for phase, t in ((0, 0), (0, 4), (0, 5), (2, 1), (2, 5), (2, 9), (1, 0)):
        out.append({'case': 'draw', 'routine': 'MenuClass::DrawMenu', 'args': {},
                    'state': st_of(menu(1, fields={H.MN_PHASE: phase, H.MN_PHASE_T: t}))})
    # an unknown help state closes the screen
    for state in (3, -1):
        m = menu(state)
        out.append({'case': 'func', 'routine': 'MenuClass::HelpFunc', 'args': {'inputs': [inp()]},
                    'state': st_of(m)})
    # float corners of the scroll: a huge velocity, the scroll-bar formula over a 48-px record
    for vel in (3.0e9, -3.0e9):
        w = HV.decode_world(st_of(menu(1)))
        H.reset_widget(w, 1, 1)
        _w(w.m, H.L_VEL, H.fbits(vel))
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget', 'args': {'inputs': [inp()]},
                    'state': st_of(w.m)})
    for y in (74.0, 60.0, 90.0):                         # 0 / 0, −x / 0, +x / 0
        w = HV.decode_world(st_of(menu(2, 1)))
        H.reset_widget(w, 1, 1)
        w.m[H.T_WAS] = 1
        _w(w.m, H.L_REC, 0x150)
        _w(w.m, H.T_START, H.fbits(600.0))
        _w(w.m, H.T_START + 4, H.fbits(60.0))
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=600.0, y=y)]},
                    'state': st_of(w.m, layout={'count': 467, 'records': {
                        '336': [3, 0, 20, 50, 0, 0, 600, 48, 0],
                        str(H.LO_FRAME): [3, 0, 20, 50, 0, 0, 600, 300, 0]}})})
    # boundaries the random cases rarely reach (each one kills a model mutant)
    def listw(**fields):
        w = HV.decode_world(st_of(menu(1)))
        H.reset_widget(w, 1, 1)
        for off, v in fields.items():
            _w(w.m, int(off[1:], 16), v)
        return w

    for ret, tap in ((8, 0), (3, 0), (-1, 0), (8, H.B_BACK)):              # Cancel / Back, no keys held
        m = menu(1, 5, ret=ret, fields={H.T_TAP: tap})
        out.append({'case': 'func', 'routine': 'MenuClass::HelpFuncColumn',
                    'args': {'inputs': [inp(trigger=H.K_CANCEL if not tap else 0)]}, 'state': st_of(m)})
    for down in (H.ROW_ID - 1, H.ROW_ID, H.ROW_ID + 9):                    # a row touched down
        m = menu(1, 5, fields={H.T_DOWN: down})
        out.append({'case': 'func', 'routine': 'MenuClass::HelpFuncColumn',
                    'args': {'inputs': [inp()]}, 'state': st_of(m)})
    for hold in (9, 10, 11):                                               # a held row: +0xbb0 from 11 frames
        w = listw(x0ba4=H.ROW_ID + 2, x0bb4=hold, x0bc4=H.fbits(100.0), x0bc8=H.fbits(150.0),
                  x0bc0=H.fbits(150.0))
        w.m[H.T_WAS] = 1
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=100.0, y=151.0)]}, 'state': st_of(w.m)})
    for flags in (H.L_BAR | H.L_EDGE, H.L_EDGE, 0):                        # a moved finger keeps the row with bit 17
        w = listw(x0ba4=H.ROW_ID + 2, x0bc4=H.fbits(100.0), x0bc8=H.fbits(150.0),
                  x0bc0=H.fbits(150.0), x0c00=flags)
        w.m[H.T_WAS] = 1
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=100.0, y=158.0)]}, 'state': st_of(w.m)})
    for py in (51.5, 52.0, 347.5, 348.0, 200.0):                           # edge auto-scroll
        w = listw(x0c00=H.L_EDGE, x0be4=88, x0bc0=H.fbits(py))
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget', 'args': {'inputs': [inp()]},
                    'state': st_of(w.m)})
    for y in (52.0, 51.75, 348.0, 347.75):                                 # the list view's edges
        w = listw()
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=22.0, y=y)]}, 'state': st_of(w.m)})
    for x in (22.0, 21.75, 609.75, 610.0):                                 # a row's left / right edge
        w = listw()
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=x, y=100.0)]}, 'state': st_of(w.m)})
    w = listw()                                                            # a free entry ends the scan
    w.m[H.W_TABLE:H.W_TABLE + H.W_SIZE] = bytes(H.W_SIZE)
    out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                'args': {'inputs': [inp(touching=1, x=100.0, y=100.0)]}, 'state': st_of(w.m)})
    for scroll, vel in ((410, 2.0), (410, 1.5), (5, 5.0)):                 # landing exactly on a clamp
        w = listw(x0be4=scroll, x0c08=H.fbits(vel))
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget', 'args': {'inputs': [inp()]},
                    'state': st_of(w.m)})
    for bits in (0x3f8e38e4, 0xbf8e38e4, 0x3f8e38e3):                      # decays to exactly ±1.0 / just under
        w = listw(x0be4=100, x0c08=bits)
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget', 'args': {'inputs': [inp()]},
                    'state': st_of(w.m)})
    w = listw(x0be4=0, x0c08=H.fbits(-2147483648.0))                       # scroll − vel = 2^31 saturates
    out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget', 'args': {'inputs': [inp()]},
                'state': st_of(w.m)})
    w = listw(x0c00=0, x0bc4=H.fbits(600.0), x0bc8=H.fbits(120.0))         # the bar strip without the bar flag
    w.m[H.T_WAS] = 1
    out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                'args': {'inputs': [inp(touching=1, x=600.0, y=200.0)]},
                'state': st_of(w.m, layout={'count': 467, 'records': {
                    str(H.LO_FRAME): [3, 0, 20, 50, 0, 0, 600, 300, 0]}})})
    for view in (-24, -48, -25):                                           # view / row height = −1, −2
        out.append({'case': 'draw', 'routine': 'MenuClass::DrawHelpPage', 'args': {},
                    'state': st_of(menu(2, 1, fields={H.L_ROW_H: 24, H.L_VIEW_H: view, H.L_ROWS: 6}))})
    for mode in (16, 9, 31):                                               # ResetWidget: modes that add nothing
        out.append({'case': 'reset', 'routine': 'MenuClass::ResetWidget', 'args': {'a': 1, 'b': 1},
                    'state': st_of(menu(1, fields={H.MN_CUR_MODE: mode}))})
    lay = {'count': 0x17a, 'records': {str(H.LO_FRAME): [3, -300, -2, 50, 201, 202, 600, 300, 203],
                                       '378': [9, 1, 2, 3, 4, 5, 6, 7, 8],
                                       '0': [7, 0x1234, -5, 6, 7, 8, 9, 10, 11]}}
    for rec in (H.LO_FRAME, 0x17a, -1, 0):                                 # every parameter; rec = count refused
        for k in range(-1, 10):
            out.append({'case': 'reset', 'routine': 'GameClass::GetLayoutDataParam',
                        'args': {'rec': rec, 'k': k}, 'state': st_of(menu(1), layout=lay)})
    # a 3-page column: the page index wraps both ways
    lines3 = ['T'] + [f'p{i}' for i in range(40)]
    w3 = H.World(lines=lines3, ranges=[[0, 40], [0, 5]], n_columns=2)
    H.load_help(w3)
    for page in (0, 1, 2):
        for rep in (0x40040, H.K_LEFT):
            out.append({'case': 'func', 'routine': 'MenuClass::HelpFuncPage', 'args': {'inputs': [inp(repeat=rep)]},
                        'state': st_of(menu(2, 0, page), lines=lines3, ranges=[[0, 40], [0, 5]], columns_n=2,
                                       last=1, help=w3.help.to_json())})
    # rows moved by a scroll that is not a multiple of the row height; the start y, not the last y
    for y in (95.0, 96.0, 139.5, 140.0):
        w = listw(x0be4=50)
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=100.0, y=y)]}, 'state': st_of(w.m)})
    w = listw(x0ba4=H.ROW_ID + 2, x0bc4=H.fbits(100.0), x0bc8=H.fbits(150.0), x0bc0=H.fbits(152.0))
    w.m[H.T_WAS] = 1
    out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                'args': {'inputs': [inp(touching=1, x=100.0, y=156.0)]}, 'state': st_of(w.m)})
    w = listw(x0ba4=1)                                                     # a pressed widget with id 1
    w.m[H.T_WAS] = 1
    out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                'args': {'inputs': [inp(touching=1, x=100.0, y=100.0)]}, 'state': st_of(w.m)})
    for sy in (49.75, 50.0, 349.75, 350.0):                                # the bar strip's top / bottom
        w = listw(x0bc4=H.fbits(600.0), x0bc8=H.fbits(sy))
        w.m[H.T_WAS] = 1
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=600.0, y=200.0)]}, 'state': st_of(w.m)})
    for last_y, y in ((2147483648.0, 0.0), (0.0, 2147483648.0)):           # scroll − velocity = ±2^31
        w = listw(x0be4=0, x0bc0=H.fbits(last_y))
        w.m[H.T_WAS] = 1
        out.append({'case': 'touch', 'routine': 'MenuClass::MoveWidget',
                    'args': {'inputs': [inp(touching=1, x=700.0, y=y)]}, 'state': st_of(w.m)})
    # MenuFunc: a pending follow-up state on a mode change; modes with no screen routine
    for mode in (14, 12):
        m = menu(1, fields={H.MN_CUR_MODE: mode, H.MN_MODE: mode})
        out.append({'case': 'frame', 'routine': 'MenuClass::MenuFunc', 'args': {'inputs': [inp(), inp()]},
                    'state': st_of(m, anims=[3])})
    for follow, mode in ((2, 11), (0, 11), (0, 20)):
        m = menu(1, fields={H.MN_CUR_MODE: 8 if mode == 11 else mode, H.MN_MODE: mode,
                            H.MN_FOLLOW: follow})
        out.append({'case': 'frame', 'routine': 'MenuClass::MenuFunc',
                    'args': {'inputs': [inp(), inp(trigger=H.K_OK)]},
                    'state': st_of(m, anims=[0, 5], native_reset=mode != 11)})
    return out


# ============================================================= commands ===
def _cmp(got, exp):
    if got == exp:
        return None
    keys = [k for k in sorted(set(got) | set(exp)) if got.get(k) != exp.get(k)]
    out = {}
    for k in keys:
        g, e = got.get(k), exp.get(k)
        if k == 'calls' and isinstance(g, list) and isinstance(e, list):
            i = next((j for j, (x, y) in enumerate(zip(g, e)) if x != y), min(len(g), len(e)))
            out[k] = {'at': i, 'got': g[i:i + 4], 'model': e[i:i + 4]}
        else:
            out[k] = (str(g)[:600], str(e)[:600])
    return out


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(H.FAMILIES) + ['edges']
    total = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        cases = edge_cases() if fam == 'edges' else [GEN[fam](r) for _ in range(a.n)]
        bad, first = 0, None
        for case in cases:
            try:
                got, exp = run(o, case)
            except Exception:                            # noqa: BLE001
                import traceback
                got, exp = {'error': traceback.format_exc()[-1500:]}, {}
            d = _cmp(got, exp)
            if d:
                bad += 1
                if first is None:
                    first = (case['routine'], case['args'] if case['case'] != 'frame' else '…', d)
        total += bad
        print(f'{fam:8s} {len(cases) - bad:5d}/{len(cases)} match', flush=True)
        if first:
            print('   first:', str(first)[:4000])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': H.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android Help screen '
                    '(libjniproxy.so arm64 under Unicorn, tools/help_oracle.py). No game data. '
                    'Replay: ffd.menus.help_vectors.replay; tests/test_menus_help.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in H.FAMILIES:
        r = random.Random(f'{a.seed}:{fam}')
        for _ in range(EXPORT_N[fam]):
            case = GEN[fam](r)
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {_cmp(got, exp)}')
            case['expect'] = got
            out['vectors'].append(case)
    for case in edge_cases():
        got, exp = run(o, case)
        if got != exp:
            raise SystemExit(f'model disagrees with ARM on an edge case: {_cmp(got, exp)}')
        case['edge'] = True
        case['expect'] = got
        out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff', help='random + forced cases, ARM vs model')
    p.add_argument('--n', type=int, default=200)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--family', default='', help='comma list of ' + ', '.join(H.FAMILIES) + ', edges')
    p = sub.add_parser('export-vectors', help='write the vector fixture')
    p.add_argument('--seed', type=int, default=20261021)
    p.add_argument('--out', default=os.path.join(FIXTURES, 'menu_help_vectors.json'))
    p = sub.add_parser('export-engine', help='project the vectors for an engine (no ARM needed)')
    p.add_argument('--vectors', default=os.path.join(FIXTURES, 'menu_help_vectors.json'))
    p.add_argument('--out', default='menu_help_engine.json')
    a = ap.parse_args(argv)
    if a.cmd == 'export-engine':
        from ffd.menus import help_engine as HE
        n = HE.export(a.vectors, a.out)
        print(f'wrote {a.out}: {n} vectors')
        return 0
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = HelpOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
