#!/usr/bin/env python3
"""HUD oracle: the touch input of FFD's widgets and the field's touch pad and buttons, run in the
ORIGINAL libjniproxy.so (arm64) under Unicorn and compared with the models (0.38.0).

Families (programs of ops on the menu text's synthetic GameClass world, ``tools/menutext_oracle.py``):

* ``touch``   — ``MenuWidget::Update`` frame by frame on widgets of ``MenuItem`` /
  ``JobsMenuButton`` / ``JobsMenuSlidePad`` items under synthetic touch-panel states (gestures:
  down, held and moving, a second finger, release, idle), with ``SetActiveItem``,
  ``ResetActiveItem``, ``ResetSelectState`` and the pad's ``CalcDir`` / ``CalcSubDir`` /
  ``CalcAngle`` / ``CalcLength`` / ``CalcMove`` / ``GetPadSize`` / ``Update`` in between
  (``ffd.menus.touch``, ``ffd.menus.slide_pad``);
* ``paddraw`` — ``JobsMenuSlidePad::Draw`` (and ``MenuWidget::Draw`` of a widget holding a pad)
  in every pad type, idle and held, steered, fading, a second finger down — down to the GL calls,
  the pad's sprite draws (``MtxAnmData::Draw``) recorded.

``GetTouchInfo`` answers the world's touch panel, ``MtxAnmData::GetAnimeRect`` a synthetic rect
per case (recorded), ``atan2f`` the binary32 of the double ``atan2``; everything else they reach
runs native.  ``diff`` compares; ``export-vectors`` writes ``tests/fixtures/hud_vectors.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import menutext_oracle as MO  # noqa: E402
import text_oracle as TO  # noqa: E402
from arm_harness import DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.effects.keyframe import f32  # noqa: E402
from ffd.menus import mem as M  # noqa: E402
from ffd.menus import hud_vectors as HV  # noqa: E402
from ffd.menus import slide_pad as SP  # noqa: E402
from ffd.menus import touch as TC  # noqa: E402
from ffd.menus import widgets as W  # noqa: E402

SP_ = '_ZN16JobsMenuSlidePad'
MW_ = '_ZN10MenuWidget'
PSYM = {'dir': SP_ + '7CalcDirEPf', 'subdir': SP_ + '10CalcSubDirEv', 'angle': SP_ + '9CalcAngleEv',
        'clen': SP_ + '10CalcLengthEv', 'cmove': SP_ + '8CalcMoveEv', 'psize': SP_ + '10GetPadSizeEv',
        'padupd': SP_ + '6UpdateEv', 'paddraw': SP_ + '4DrawER13MtxGraphics3D'}
WSYM = {'update': MW_ + '6UpdateEv', 'active': MW_ + '13SetActiveItemEP8MenuItem',
        'reset': MW_ + '15ResetActiveItemEv', 'select': MW_ + '16ResetSelectStateEv',
        'wdraw': MW_ + '4DrawER13MtxGraphics3D'}
HNATIVE = ('_ZN10MenuWidget', '_ZN8MenuItem', '_ZN14JobsMenuButton7TouchUp', '_ZN14JobsMenuButton9TouchDown',
           '_ZN14JobsMenuButton9TouchMove', '_ZN14JobsMenuButton10TouchEnter', '_ZN14JobsMenuButton10TouchLeave',
           '_ZN14JobsMenuButton6Update', SP_, '_ZN7vector2', '_ZN7vector3', '_ZNK7vector2', '_Z9MATH_MINFff',
           '_Z9MATH_MAXFff', '_Z8MATH_MINii', '_Z8MATH_MAXii', '_Z10Atan2ToDegff', '_ZN13MtxTouchPanel11GetPositionEi',
           '_ZN14SoundCtrlClass9ReserveSEEi', '_ZN14JobsMenuButtonC', '_ZN10FieldClass14FieldSceneInitEv',
           '_ZN10FieldClass15AddScriptButtonEiPKciiiibb', '_ZN10FieldClass18RemoveScriptButtonEi',
           '_ZN10FieldClass16InitScriptButtonEv', '_ZN10FieldClass19ReleaseScriptButtonEv',
           '_ZN10FieldClass16SyncScriptButtonEv', '_ZN10FieldClass30IsScriptButtonSelectPushEnableEv',
           '_ZN10FieldClass21GetPushScriptButtonIDEv', '_ZN10FieldClass20ResetSystemMenuStateEv',
           '_ZN10FieldClass26ResetSystemMenuButtonStateEib', '_ZN9GameClass8GetColorEiiii')
FN_ = '_ZN10FieldClass'
FSYM = {'init': FN_ + '14FieldSceneInitEv', 'sbinit': FN_ + '16InitScriptButtonEv',
        'sbadd': FN_ + '15AddScriptButtonEiPKciiiibb', 'sbremove': FN_ + '18RemoveScriptButtonEi',
        'sbrelease': FN_ + '19ReleaseScriptButtonEv', 'sbsync': FN_ + '16SyncScriptButtonEv',
        'sbpush': FN_ + '30IsScriptButtonSelectPushEnableEv', 'sbid': FN_ + '21GetPushScriptButtonIDEv',
        'rstate': FN_ + '20ResetSystemMenuStateEv', 'rbtn': FN_ + '26ResetSystemMenuButtonStateEib'}
STUB_RECT = '_ZN10MtxAnmData12GetAnimeRectEi'
STUB_TOUCH = '_Z12GetTouchInfov'
REC_DRAWT = '_ZN10MtxAnmData4DrawER13MtxGraphics3DR10MtxTextureiiR7vector3ii'
NOT_NATIVE = {STUB_RECT, STUB_TOUCH, REC_DRAWT, 'atan2f'}

if HAVE_DEPS:
    from unicorn import UcError  # noqa: E402
    from arm_harness import FRet  # noqa: E402

    class HudOracle(MO.MenuTextOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            # (the GL oracle matches native names exactly: the prefixes expanded over the symbols)
            self.native = tuple(self.native) + tuple(sorted(
                n for n in self.syms if any(n.startswith(p) for p in HNATIVE)))

        def is_native(self, name):
            return name not in NOT_NATIVE and super().is_native(name)
else:                                                   # pragma: no cover
    HudOracle = None


# ================================================================== generators ===
def _base(r):
    """The menu text's widget world plus the touch panel, the pad type, the frame rate, the
    sound control and the pad's rect."""
    st, mem, pool, gc = MO._widget_base(r)
    ti = pool.alloc(TC.T_SIZE)
    sx, sy = r.choice(((1.0, 1.0), (1.0, 1.0), (0.5, 0.5), (2.0, 2.0), (1.5, 1.25)))
    ox, oy = r.choice(((0.0, 0.0), (0.0, 0.0), (8.0, -6.0)))
    mem.wf32(ti + TC.T_SCALE, sx)
    mem.wf32(ti + TC.T_SCALE + 4, sy)
    mem.wf32(ti + TC.T_OFF, ox)
    mem.wf32(ti + TC.T_OFF + 4, oy)
    mem.w32(gc + SP.GC_PAD_TYPE, r.choice((0, 0, 1, 2, 3, 3)))
    mem.w32(gc + SP.GC_FPS, r.choice((30, 30, 60, 15, 20)))
    w, h = r.choice(((128.0, 128.0), (96.0, 112.0), (160.0, 140.0), (64.0, 64.0), (r.randint(40, 200) * 1.0,
                                                                                   r.randint(40, 200) * 1.0)))
    st['hud'] = {'ti': ti, 'rect': [f32(r.uniform(-80, 0)), f32(r.uniform(-80, 0)), w, h]}
    return st, mem, pool, gc, ti, (sx, sy, ox, oy)


def _item(r, mem, pool, vt, cls, ident, widget, frame=None):
    it = pool.alloc(0x100)
    mem.w64(it, W.CLASS_TAGS[cls])
    vt.append(it)
    mem.w32(it + W.I_ID, ident)
    for off, v in ((TC.I_SHOWN, r.random() < 0.93), (TC.I_DRAWN, r.random() < 0.9), (TC.I_TOUCH, r.random() < 0.1),
                   (TC.I_INSIDE, r.random() < 0.1), (TC.I_DRAG, r.random() < 0.15), (TC.I_TOGGLE, r.random() < 0.3),
                   (TC.I_TOGGLE_ON, r.random() < 0.3), (TC.I_ENABLED, r.random() < 0.92), (TC.I_KEEP, r.random() < 0.4),
                   (TC.I_ANYWHERE, cls == 'JobsMenuSlidePad' and r.random() < 0.85 or r.random() < 0.05)):
        mem.w8(it + off, int(v))
    mem.w32(it + TC.I_KIND, r.choice((0, 0, 1, 2)))
    mem.w64(it + TC.I_WIDGET, widget if r.random() < 0.95 else 0)
    if frame is None:
        frame = (float(r.randrange(0, 600)), float(r.randrange(0, 360)), float(r.randrange(16, 300)),
                 float(r.randrange(16, 200)))
    for k, v in enumerate(frame):
        mem.wf32(it + TC.I_X + 4 * k, v)
    mem.wf32(it + TC.I_MX, r.choice((0.0, 0.0, 4.0, 12.5)))
    mem.wf32(it + TC.I_MY, r.choice((0.0, 0.0, 4.0, 10.0)))
    mem.wf32(it + TC.I_CW, frame[2] + r.choice((0.0, 0.0, 100.0)))
    mem.wf32(it + TC.I_CH, frame[3] + r.choice((0.0, 0.0, 240.0)))
    mem.wf32(it + TC.I_SX, r.choice((0.0, 0.0, -20.0)))
    mem.wf32(it + TC.I_SY, r.choice((0.0, 0.0, -36.0)))
    for off in (TC.I_DOWN, TC.I_PREV, TC.I_CUR):
        mem.wf32(it + off, f32(r.uniform(-20, 300)))
        mem.wf32(it + off + 4, f32(r.uniform(-20, 300)))
    mem.w32(it + TC.I_LAST_FRAMES, r.randrange(0, 40))
    mem.w32(it + TC.I_FRAMES, r.randrange(0, 40))
    if cls == 'JobsMenuButton':
        mem.w32(it + TC.B_SE, r.randrange(0, 60))
    if cls == 'JobsMenuSlidePad':
        mem.w8(it + SP.P_SHOWN, int(r.random() < 0.5))
        mem.w8(it + SP.P_HELD, int(r.random() < 0.3))
        mem.w8(it + SP.P_STEERED, int(r.random() < 0.3))
        mem.w32(it + SP.P_FRAMES, r.randrange(0, 30))
        mem.wf32(it + SP.P_CX, f32(r.uniform(-30, 680)))
        mem.wf32(it + SP.P_CY, f32(r.uniform(-30, 420)))
        mem.wf32(it + SP.P_TIME, f32(r.choice((0.0, 10.0, 29.5, 30.0, 31.0, 44.0, 45.0, 60.0, r.uniform(0, 70)))))
        mem.wf32(it + SP.P_RATIO, r.choice((1.0, 1.0, 0.5, 1.5, 2.25)))
    return it


def _widget(r, mem, pool, vt, n_items=None, pad_first=True):
    """A widget: a pad (full screen, first) and buttons / plain items; a consistent list (head,
    tail, prev links, count); now and then an active item and a stale result."""
    w = pool.alloc(0x60)
    items = []
    kinds = []
    if pad_first and r.random() < 0.85:
        kinds.append('JobsMenuSlidePad')
    for _ in range(n_items if n_items is not None else r.choice((1, 2, 3))):
        kinds.append(r.choice(('JobsMenuButton', 'JobsMenuButton', 'MenuItem')))
    for k, cls in enumerate(kinds):
        frame = (0.0, 0.0, 640.0, 384.0) if cls == 'JobsMenuSlidePad' and r.random() < 0.8 else None
        items.append(_item(r, mem, pool, vt, cls, k + 1 if r.random() < 0.9 else 0x10000 | k, w, frame))
    prev = 0
    nodes = []
    for it in items:
        node = pool.alloc(0x18)
        mem.w64(node + 8, prev)
        mem.w64(node + 0x10, it)
        if prev:
            mem.w64(prev, node)
        prev = node
        nodes.append(node)
    mem.w64(w + TC.W_HEAD, nodes[0] if nodes else 0)
    mem.w64(w + TC.W_TAIL, nodes[-1] if nodes else 0)
    mem.w32(w + TC.W_COUNT, len(nodes))
    if items and r.random() < 0.25:
        a = r.choice(items)
        mem.w64(w + TC.W_ACTIVE, a)
        mem.w8(a + TC.I_ACTIVE, 1)
    if r.random() < 0.3:
        mem.w32(w + TC.W_RESULT, 1)
        mem.w32(w + TC.W_RESULT + 4, r.randrange(4))
    return w, items


def _gesture(r, ti, scale, frames):
    """Touch-panel states of a few gestures: [down, held, held2, up, tap, raw x, raw y]."""
    sx, sy, ox, oy = scale
    out = []
    while len(out) < frames:
        kind = r.random()
        x, y = r.uniform(-20, 660), r.uniform(-20, 404)
        if kind < 0.15:
            out.append([0, 0, 0, 0, int(r.random() < 0.2), x, y])
            continue
        n = r.choice((0, 1, 2, 3, 6, 10))
        out.append([1, 1, 0, 0, int(r.random() < 0.3), x, y])
        step = r.choice((0.0, 1.0, 3.0, 8.0, 25.0))
        ang = r.uniform(0, 2 * math.pi)
        for _ in range(n):
            if r.random() < 0.3:
                ang += r.uniform(-1.2, 1.2)
            x += step * math.cos(ang) + r.uniform(-0.5, 0.5)
            y += step * math.sin(ang) + r.uniform(-0.5, 0.5)
            out.append([0, 1, int(r.random() < 0.1), 0, 0, x, y])
        if r.random() < 0.9:
            out.append([0, 0, 0, 1, int(r.random() < 0.5), x, y])
        if r.random() < 0.15:
            out.append([1, 0, 0, 1, 0, x, y])                       # odd states
    out = out[:frames]
    # the raw points the panel holds: (point / scale) + offset
    return [[d, h, h2, u, t, f32(px / sx + ox), f32(py / sy + oy)] for d, h, h2, u, t, px, py in out]


def gen_touch(r):
    st, mem, pool, gc, ti, scale = _base(r)
    vt = []
    w, items = _widget(r, mem, pool, vt)
    pads = [it for it in items if W.class_of(mem, it) == 'JobsMenuSlidePad']
    ops = []
    for fr in _gesture(r, ti, scale, r.choice((4, 8, 16, 24))):
        ops.append(['touch'] + fr)
        ops.append(['update', w])
        if pads and r.random() < 0.35:
            p = pads[0]
            ops.append([r.choice(('dir', 'dir', 'dirlen', 'subdir', 'angle', 'clen', 'cmove', 'psize', 'padupd')), p])
        if items and r.random() < 0.05:
            ops.append(['active', w, r.choice(items + [0])])
        if r.random() < 0.04:
            ops.append([r.choice(('reset', 'select')), w])
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    return {'case': 'touch', 'state': st, 'args': {'ops': ops}}


def gen_paddraw(r):
    st, mem, pool, gc, ti, scale = _base(r)
    vt = []
    w, items = _widget(r, mem, pool, vt, n_items=0)
    pads = [it for it in items if W.class_of(mem, it) == 'JobsMenuSlidePad']
    if not pads:
        pads = [_item(r, mem, pool, vt, 'JobsMenuSlidePad', 1, w, (0.0, 0.0, 640.0, 384.0))]
    p = pads[0]
    ops = []
    for _ in range(r.choice((2, 4, 6))):
        k = r.random()
        if k < 0.3:
            ops.append(['w8', p + TC.I_ACTIVE, int(r.random() < 0.6)])
            ops.append(['w8', p + SP.P_HELD, int(r.random() < 0.7)])
        elif k < 0.5:
            ops.append(['wf', p + TC.I_CUR, f32(r.uniform(-50, 700))])
            ops.append(['wf', p + TC.I_CUR + 4, f32(r.uniform(-50, 430))])
        elif k < 0.6:
            ops.append(['w8', ti + TC.T_HELD2, int(r.random() < 0.5)])
        elif k < 0.7:
            ops.append(['wf', p + SP.P_TIME, f32(r.choice((0.0, 29.0, 30.0, 30.5, 35.0, 44.9, 45.0, 80.0)))])
        elif k < 0.75:
            ops.append(['w32', gc + SP.GC_PAD_TYPE, r.choice((0, 1, 2, 3))])
        ops.append(['paddraw', p] if r.random() < 0.7 else ['wdraw', w])
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    return {'case': 'paddraw', 'state': st, 'args': {'ops': ops}}


def edge_pad_angles(r):
    """The direction at every 5 degrees (and ±1 around each boundary) in each pad type: CalcDir,
    CalcSubDir, CalcAngle and the draw."""
    st, mem, pool, gc, ti, scale = _base(r)
    vt = []
    w, _items = _widget(r, mem, pool, vt, n_items=0, pad_first=False)
    p = _item(r, mem, pool, vt, 'JobsMenuSlidePad', 1, w, (0.0, 0.0, 640.0, 384.0))
    mem.w8(p + TC.I_ACTIVE, 1)
    mem.w8(p + SP.P_HELD, 1)
    mem.w8(p + SP.P_SHOWN, 1)
    mem.wf32(p + SP.P_RATIO, 1.0)
    mem.wf32(p + SP.P_CX, 200.0)
    mem.wf32(p + SP.P_CY, 200.0)
    ops = []
    degs = sorted(set(list(range(0, 360, 5)) + [b + d for b in (20, 45, 70, 110, 135, 160, 200, 225, 250, 290, 315, 340)
                                                for d in (-1, 0, 1)]))
    for kind in (0, 2, 3):
        ops.append(['w32', gc + SP.GC_PAD_TYPE, kind])
        for dg in degs:
            rad = math.radians(dg + 0.37)
            ln = r.choice((3.0, 30.0, 60.0, 150.0))
            ops.append(['wf', p + TC.I_CUR, f32(200.0 + ln * math.sin(rad))])
            ops.append(['wf', p + TC.I_CUR + 4, f32(200.0 + ln * math.cos(rad))])
            ops += [['dirlen', p], ['subdir', p], ['angle', p]]
        ops.append(['paddraw', p])
    st['world'] = M.encode(mem)
    st['vtables'] = vt
    return {'case': 'touch', 'state': st, 'args': {'ops': ops}}


TEXTS = (b'Talk', b'OK', b'Use item', b'Open the door', b'\xe3\x81\x82\xe3\x81\x84', b'', b'A very long label here')


def gen_field(r):
    """The field HUD: ``FieldSceneInit``, then script buttons added / moved / removed / released and
    synced, the system-menu resets, the buttons shown, touches through the field widget, its draw;
    a dump of the HUD after each step."""
    st, mem, pool, gc, ti, scale = _base(r)
    mem.w8(gc + 0x3447c, r.choice((0, 1, 1, 3)))
    st['hud']['events'] = [[r.choice((0, 1, 2)), r.choice((0, 1, 1, 2)), r.choice((0, 0, 1))]
                           for _ in range(r.choice((0, 0, 1, 2, 3)))]
    ops = [['init'], ['dump']]
    if r.random() < 0.9:
        ops.append(['sbinit'])
    ids = [r.randrange(6) for _ in range(4)]
    for _ in range(r.choice((4, 8, 12, 16))):
        k = r.random()
        if k < 0.25:
            ops.append(['sbadd', r.choice(ids), r.choice(TEXTS).hex(), r.choice((20, 100, 300, 500)),
                        r.choice((6, 60, 300)), r.choice((0x40, 0x60, 0xa0)), r.choice((0x28, 0x30)),
                        int(r.random() < 0.5), int(r.random() < 0.5)])
        elif k < 0.32:
            ops.append(['sbremove', r.choice(ids)])
        elif k < 0.34:
            ops.append(['sbrelease'])
        elif k < 0.42:
            ops.append(['sbsync', int(r.random() < 0.2), int(r.random() < 0.7)])
        elif k < 0.46:
            ops.append([r.choice(('sbpush', 'sbid'))])
        elif k < 0.5:
            ops.append(['rstate'] if r.random() < 0.5 else ['rbtn', r.choice((0, 3, -1)), int(r.random() < 0.5)])
        elif k < 0.6:
            ops.append(['wi', r.choice(('menu', 'save')), TC.I_SHOWN, 2, r.choice((0, 0x101))])
        elif k < 0.85:
            for fr in _gesture(r, ti, scale, r.choice((1, 3, 6))):
                ops += [['touch'] + fr, ['fupdate']]
                if r.random() < 0.3:
                    ops.append(['sbid'])
        else:
            ops.append(['fdraw'])
        ops.append(['dump'])
    st['world'] = M.encode(mem)
    st['vtables'] = []
    return {'case': 'field', 'state': st, 'args': {'ops': ops}}


def edge_field_results(r):
    """The field widget's results and resets head on: script buttons up (synced with menus
    enabled), ``GetPushScriptButtonID`` after every kind of result, the tap consumed or kept by
    each reset, an active script button removed, the menu button active through a reset."""
    st, mem, pool, gc, ti, scale = _base(r)
    mem.w8(gc + 0x3447c, 1)
    st['hud']['events'] = []
    ops = [['init'], ['sbinit']]
    for k, ident in enumerate((0, 3, 0x7fff)):
        ops.append(['sbadd', ident, TEXTS[k].hex(), 20 + 120 * k, 300, 0x60, 0x28, k & 1, k == 2])
    ops += [['sbsync', 0, 1], ['dump']]
    for kind, ident in ((1, 0x10000), (1, 0x10003), (1, 0x17fff), (1, 0x10005), (1, 3), (2, 0x10003), (1, 0x30003),
                        (0, 0x10003), (1, 0x1ffff)):
        ops += [['wres', kind, ident], ['sbid'], ['sbpush']]
    for flag in (0, 1):
        ops += [['wtap', 1], ['rbtn', 2, flag], ['dump']]
    ops += [['wtap', 1], ['rstate'], ['dump'], ['wact', 'menu'], ['rbtn', 0, 0], ['dump'], ['wact', 1], ['sbremove', 3],
            ['dump'], ['wact', 0], ['sbrelease'], ['dump']]
    st['world'] = M.encode(mem)
    st['vtables'] = []
    return {'case': 'field', 'state': st, 'args': {'ops': ops}}


GEN = {'touch': gen_touch, 'paddraw': gen_paddraw, 'field': gen_field}
def edge_field_slots(r):
    """All eight script-button slots filled (a ninth finds none), *select* on the last one only;
    removed from the back and refilled, each slot's id asked for, released."""
    st, mem, pool, gc, ti, scale = _base(r)
    mem.w8(gc + 0x3447c, 1)
    st['hud']['events'] = []
    ops = [['init'], ['sbinit']]
    for ident in range(9):
        ops.append(['sbadd', 10 + ident, TEXTS[ident % len(TEXTS)].hex(), 8 + 70 * (ident % 8), 300, 0x40, 0x28,
                    int(ident == 7), int(ident == 6)])
    ops += [['sbsync', 0, 1], ['sbpush'], ['dump']]
    for ident in range(9):
        ops += [['wres', 1, 0x10000 | (10 + ident)], ['sbid']]
    for ident in (17, 16, 15, 14):
        ops += [['sbremove', ident], ['sbpush'], ['dump']]
    ops += [['sbadd', 30, TEXTS[0].hex(), 8, 300, 0x40, 0x28, 1, 0], ['sbpush'], ['dump'], ['sbrelease'], ['sbpush'],
            ['dump'], ['sbadd', 31, TEXTS[1].hex(), 8, 300, 0x40, 0x28, 0, 0], ['dump']]
    st['world'] = M.encode(mem)
    st['vtables'] = []
    return {'case': 'field', 'state': st, 'args': {'ops': ops}}


EDGES = {'touch': (edge_pad_angles,), 'field': (edge_field_results, edge_field_slots)}


# ================================================================== ARM side ===
def _hx(v):
    return struct.pack('<f', v).hex()


def _arm_hud(o, case, max_ins=40_000_000):
    hud = case['state']['hud']
    mem = M.decode(case['state']['world'])
    o.vt_class = {a: W.TAG_CLASS[mem.u64(a)] for a in case['state'].get('vtables', ())}

    def handle(op, g, gc, mx):
        R = o.retval
        if STUB_TOUCH not in R:
            R[STUB_TOUCH] = hud['ti']
            rect = tuple(hud['rect'])

            def get_rect(a):
                o.mcalls.append(['GetAnimeRect', a[0], o.s32(a[1])])
                return FRet(rect)
            R[STUB_RECT] = get_rect

            def atan2f(a):
                y, x = o.fregs(2)
                return FRet((f32(math.atan2(y, x)),))
            R['atan2f'] = atan2f

            def drawt(a):
                v = a[5]
                o.gl.append(['MtxAnmData::DrawT', a[0], a[2], o.s32(a[3]), o.s32(a[4])]
                            + [o.read(v + 4 * k, 4).hex() for k in range(3)] + [o.s32(a[6]), o.s32(a[7])])
                return 0
            R[REC_DRAWT] = drawt
        done, v = MO._common_op(o, op, g, gc, mx)
        if done:
            return v
        k, a = op[0], op[1:]
        if k == 'touch':
            ti = hud['ti']
            for off, b in zip((TC.T_DOWN, TC.T_HELD, TC.T_HELD2, TC.T_UP, TC.T_TAP), a[:5]):
                o.w8(ti + off, b)
            o.write(ti + TC.T_POS, struct.pack('<2f', a[5], a[6]))
            return None
        if k == 'wf':
            o.write(a[0], struct.pack('<f', a[1]))
            return None
        if k in ('update', 'reset', 'select'):
            o.call(o.syms[WSYM[k]], a[0], max_ins=mx)
            return None
        if k == 'active':
            o.call(o.syms[WSYM[k]], a[0], a[1], max_ins=mx)
            return None
        if k == 'wdraw':
            o.call(o.syms[WSYM[k]], a[0], g, max_ins=mx)
            return None
        if k == 'paddraw':
            o.call(o.syms[PSYM[k]], a[0], g, max_ins=mx)
            return None
        if k in ('dir', 'dirlen'):
            out = o.alloc(16) if k == 'dirlen' else 0
            if out:
                o.write(out, struct.pack('<f', -1.0))
            d = o.call(o.syms[PSYM['dir']], a[0], out, max_ins=mx) & 0xffffffff
            return [d, o.read(out, 4).hex()] if out else d
        if k == 'subdir':
            return o.call(o.syms[PSYM[k]], a[0], max_ins=mx) & 0xffffffff
        if k in ('angle', 'clen', 'psize'):
            o.call(o.syms[PSYM[k]], a[0], max_ins=mx)
            return _hx(o.fregs(1)[0])
        if k == 'cmove':
            o.call(o.syms[PSYM[k]], a[0], max_ins=mx)
            return [_hx(v) for v in o.fregs(2)]
        if k == 'padupd':
            o.call(o.syms[PSYM[k]], a[0], max_ins=mx)
            return None
        raise ValueError(k)
    return MO._run_ops(o, case, handle, max_ins)


class _Rd:
    def __init__(self, o):
        self.o = o

    def u8(self, a):
        return self.o.r8(a)

    def s32(self, a):
        return self.o.r32(a, True)

    def u32(self, a):
        return self.o.r32(a)

    def u64(self, a):
        return self.o.r64(a)

    def read(self, a, n):
        return self.o.read(a, n)

    def cstr(self, a):
        return MO._cstr(self.o, a)


def _arm_field(o, case, max_ins=60_000_000):
    from ffd.field import hud as HU
    hud = case['state']['hud']
    st = {'fc': 0}
    vt_cls = {}

    def cls_of(it):
        if not vt_cls:
            for c in ('MenuItem', 'MenuButton', 'JobsMenuButton', 'JobsMenuSlidePad'):
                vt_cls[o.syms['_ZTV%d%s' % (len(c), c)] + 0x10] = c
        return vt_cls.get(o.r64(it), '?')

    def handle(op, g, gc, mx):
        R = o.retval
        if not st['fc']:
            fc = st['fc'] = o.alloc(0x10000)
            evs = hud.get('events', [])
            o.w32(fc + 0xf3d8, len(evs))
            if evs:
                cnt, tab = o.alloc(4 * len(evs) + 8), o.alloc(8 * len(evs) + 8)
                for k, (n, f0, f4) in enumerate(evs):
                    fr = o.alloc(0x20)
                    o.w32(fr, f0)
                    o.w32(fr + 0x10, f4)
                    cell = o.alloc(16)
                    o.w64(cell, fr)
                    o.w64(tab + 8 * k, cell)
                    o.w32(cnt + 4 * k, n)
                o.w64(fc + 0xf420, cnt)
                o.w64(fc + 0xf418, tab)
            R[STUB_TOUCH] = hud['ti']
            rect = tuple(hud['rect'])

            def get_rect(a):
                o.mcalls.append(['GetAnimeRect', a[0], o.s32(a[1])])
                return FRet(rect)
            R[STUB_RECT] = get_rect
            R['atan2f'] = lambda a: FRet((f32(math.atan2(*o.fregs(2))),))

            def drawt(a):
                v = a[5]
                o.gl.append(['MtxAnmData::DrawT', a[0], a[2], o.s32(a[3]), o.s32(a[4])]
                            + [o.read(v + 4 * k, 4).hex() for k in range(3)] + [o.s32(a[6]), o.s32(a[7])])
                return 0
            R[REC_DRAWT] = drawt
            R['_ZN12MtxPrimitive4InitEiii'] = lambda a: o.mcalls.append(
                ['MtxPrimitive::Init', (a[0] - o.r64(st['fc'] + HU.PRIMS)) // 0x60, o.s32(a[1]), o.s32(a[2]),
                 o.s32(a[3])]) or 0
            R[FN_ + '19GetCommonEventCountEv'] = 0
        fc = st['fc']
        done, v = MO._common_op(o, op, g, gc, mx)
        if done:
            return v
        k, a = op[0], op[1:]
        if k == 'touch':
            ti = hud['ti']
            for off, b in zip((TC.T_DOWN, TC.T_HELD, TC.T_HELD2, TC.T_UP, TC.T_TAP), a[:5]):
                o.w8(ti + off, b)
            o.write(ti + TC.T_POS, struct.pack('<2f', a[5], a[6]))
            return None
        if k == 'dump':
            return HU.dump(_Rd(o), fc, cls_of)
        if k == 'fupdate':
            o.call(o.syms[WSYM['update']], o.r64(fc + HU.WIDGET), max_ins=mx)
            return None
        if k == 'fdraw':
            o.call(o.syms[WSYM['wdraw']], o.r64(fc + HU.WIDGET), g, max_ins=mx)
            return None
        if k == 'wres':
            w = o.r64(fc + HU.WIDGET)
            o.w32(w + TC.W_RESULT, a[0]); o.w32(w + TC.W_RESULT + 4, a[1])
            return None
        if k == 'wtap':
            o.w8(hud['ti'] + TC.T_TAP, a[0])
            return None
        if k == 'wact':
            w = o.r64(fc + HU.WIDGET)
            it = (o.r64(fc + HU.SB_ITEMS + 8 * a[0]) if isinstance(a[0], int)
                  else o.r64(fc + {'menu': HU.MENU_BTN, 'save': HU.SAVE_BTN, 'pad': HU.PAD}[a[0]]))
            o.w64(w + TC.W_ACTIVE, it)
            return None
        if k == 'wi':
            it = o.r64(fc + {'menu': HU.MENU_BTN, 'save': HU.SAVE_BTN, 'pad': HU.PAD}[a[0]])
            o.write(it + a[1], (a[3] & ((1 << 8 * a[2]) - 1)).to_bytes(a[2], 'little'))
            return None
        if k == 'sbadd':
            p = TO._put_str(o, bytes.fromhex(a[1]))
            MO._call_stack(o, FSYM[k], [fc, a[0], p, a[2], a[3], a[4], a[5], a[6]], [a[7]], mx)   # (follow on the stack)
            return None
        if k == 'sbsync':
            R[FN_ + '20IsUpdateNextMainModeEv'] = lambda _a, v=a[0]: o.mcalls.append(['IsUpdateNextMainMode']) or v
            R[FN_ + '8GetCharaEi'] = lambda _a: o.mcalls.append(['GetChara', o.s32(_a[1])]) or 0
            R[FN_ + '18IsMovePlayerActiveEv'] = lambda _a, v=a[1]: o.mcalls.append(['IsMovePlayerActive']) or v
            o.call(o.syms[FSYM[k]], fc, max_ins=mx)
            return None
        if k in ('sbpush', 'sbid'):
            v = o.call(o.syms[FSYM[k]], fc, max_ins=mx)
            return int(v & 1) if k == 'sbpush' else o.s32(v)
        if k in ('sbremove',):
            o.call(o.syms[FSYM[k]], fc, a[0], max_ins=mx)
            return None
        if k == 'rbtn':
            o.call(o.syms[FSYM[k]], fc, a[0], a[1], max_ins=mx)
            return None
        o.call(o.syms[FSYM[k]], fc, max_ins=mx)
        return None
    return MO._run_ops(o, case, handle, max_ins)


ARM = {'touch': _arm_hud, 'paddraw': _arm_hud, 'field': _arm_field}


# ================================================================== driver ===
def run(o, case):
    return ARM[case['case']](o, case), HV.model_vector(case)


def _diff_keys(got, exp):
    return TO._diff_keys(got, exp)


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(GEN)
    bad = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        n = a.n + len(edges)
        ok, first = 0, None
        for i in range(n):
            case = GEN[fam](r) if i < a.n else edges[i - a.n]
            got, exp = run(o, case)
            if got == exp:
                ok += 1
            elif first is None:
                first = (i, _diff_keys(got, exp))
        bad += n - ok
        print(f'{fam:10s} {ok}/{n} match' + (f' ({len(edges)} edge cases)' if edges else ''))
        if first:
            print('   first:', first)
    return bad


EXPORT_N = {'touch': 120, 'paddraw': 80, 'field': 100}


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': HV.SCHEMA,
           'about': "Synthetic widgets (MenuItem, JobsMenuButton, JobsMenuSlidePad), touch-panel states, pad "
                    "types and rects on the menu text's synthetic GameClass world, and what the ORIGINAL FFD "
                    "Android routines did (libjniproxy.so arm64 under Unicorn, tools/hud_oracle.py): returns, the "
                    "world bytes they changed, the recorded calls, the GL calls. No game data. Replay: "
                    "ffd.menus.hud_vectors.replay, tests/test_hud.py.",
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in (a.family.split(',') if a.family else GEN):
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        for i in range(EXPORT_N[fam] + len(edges)):
            case = GEN[fam](r) if i < EXPORT_N[fam] else edges[i - EXPORT_N[fam]]
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {_diff_keys(got, exp)}')
            case['expect'] = HV.compact(json.loads(json.dumps(got)))
            ok, _mine = HV.replay(json.loads(json.dumps(case)))
            if not ok:
                raise SystemExit(f'ffd.menus.hud_vectors disagrees on a {fam} case')
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff')
    d.add_argument('--n', type=int, default=100)
    d.add_argument('--family', default='')
    d.add_argument('--seed', default='20261103')
    e = sub.add_parser('export-vectors')
    e.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures', 'hud_vectors.json'))
    e.add_argument('--seed', default='20261103')
    e.add_argument('--family', default='')
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools (pip install unicorn pyelftools)')
    o = HudOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    return cmd_export(o, a)


if __name__ == '__main__':
    sys.exit(main())
