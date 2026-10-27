#!/usr/bin/env python3
"""fieldview_oracle.py — the ORIGINAL field view, backdrop and screen effects
(``libjniproxy.so`` arm64 under Unicorn, every OpenGL ES call logged), diffed against
``ffd/field/field_view.py``, ``ffd/field/backdrop.py`` and ``ffd/field/screen_draw.py``.

Families (synthetic FieldClass words, ``field_constant`` bytes, controllers and textures; no
game data):

* ``upvec`` — ``camera3D::BuildUpVector(angle)`` on random cameras;
* ``mat44`` — ``matrix44::Invert`` (pivoting, the give-up test, NaN / singular inputs) and
  ``matrix44::ViewPort``;
* ``view3d`` — ``FieldClass::Set3DMode`` then ``Set3DFog`` (the GL calls, FC+0xdbb8 zoom,
  +0xf8ac distance, +0xf8b0 far point, +0xdbd0 matrix, +0xf9d4 fog end);
* ``fogs`` — ``InitFog`` / ``GetFogAlpha`` / ``GetFogLength`` / ``IsFogPositive``;
* ``far`` — ``DrawFar`` (layers through ``DrawFarOfFore``, the clear-colour fill without a far)
  and ``DrawFarOfBack``, with ``MtxAnmCtrl::Draw`` → GL natively;
* ``farmove`` — ``MoveFar`` / ``MoveFarScroll`` / ``MoveFarAnime`` (the scroll record, the
  accumulated offsets, each layer's offsets, the controllers' clocks);
* ``bganim`` — ``DrawBGLayerAnime`` in 2D and in the 3D camera of ``Set3DMode`` (rows through
  ``UnProject`` / ``UnProjectRatio`` / ``Project``) and ``MoveBGLayerAnime``;
* ``fade`` — ``DrawFade`` on a fade record (plain fades, wipes, the flash blink) with the
  GameClass colour (GC+0x10) and graphics (GC+0x172f8);
* ``wipe`` — ``GameClass::DrawWipe`` (kinds −1..3, both directions);
* ``filter`` — ``DrawScreenFilter`` (kinds 0..3, strengths around 0..2);
* ``fills`` — ``DrawFlash`` / ``DrawMapChipBgColor`` (no caller in retail);
* ``encstate`` — ``SetEncountEffect`` (both overloads), ``MoveEncountEffect``,
  ``IsEncountEffectActive``, ``InitEncountEffectInfo`` / ``Start``, ``GetEncountEffectName``;
* ``efcgl`` — an effect controller built natively (``MtxEfcCtrl::Initialize`` /
  ``SetEffectData`` on a synthetic record, ``SetViewParam`` at a frame), then
  ``MtxEfcCtrl::Draw`` down to GL — image layers on textures, animation layers on real
  ``MtxAnmCtrl`` objects, rectangles and circles — vs ``keyframe.draw_ops`` →
  ``graphics3d.apply_efc_ops``;
* ``objdraw`` — ``FieldClass::DrawEffect`` → ``BattleClass::ObjCtrlWorkDraw`` →
  ``MtxObjManager::Draw`` → ``MtxObjCtrl::Draw`` (afterimages) on a synthetic object list;
* ``mapfield`` — ``FieldClass::DrawMapField`` whole: the 3D view and fog, the far backdrop,
  the BG layer animation, ``DrawMapAll`` (layers, charas, effects in their draw order), the
  screen filter, the fade, on synthetic maps, charas and effects;
* ``encount`` — ``DrawEncountEffect`` (both overloads) and ``CreateEncountEffectScreen``: the
  transition kinds over a rendered field;
* ``scene`` — ``FieldClass::SceneDraw`` (each scene state, the main process with its recorded
  calls — timer, mini-map, map name, message, menu — the battle pause, the dim, the blackout).

The libm imports ``tanf`` / ``sinf`` are stubbed as the double result rounded to binary32 (the
model does the same; see ``ffd.images.graphics3d.tan_deg``).

    python tools/fieldview_oracle.py diff [--n N] [--family F]
    python tools/fieldview_oracle.py export-vectors [--out FILE]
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

from arm_harness import DEFAULT_SO, HAVE_DEPS, FRet  # noqa: E402
from ffd.effects.keyframe import f32  # noqa: E402
from ffd.effects import anime as A  # noqa: E402
from ffd.effects import obj_draw as OD  # noqa: E402
from ffd.field import backdrop as BD  # noqa: E402
from ffd.field import chara_draw as CD  # noqa: E402
from ffd.field import field_view as FV  # noqa: E402
from ffd.field import screen_draw as SD  # noqa: E402
from ffd.field import view_vectors as VV  # noqa: E402
from ffd.field.view_vectors import (BACKDROP_FAMS, OUT, SCHEMA, SCREEN_FAMS, SINE_FAMS,  # noqa: E402
                                    _const_of, _fc_out, _fw_of, model_efc_ops, model_objects)
from ffd.images import graphics3d as G  # noqa: E402

FN, G3 = '_ZN10FieldClass', '_ZN13MtxGraphics3D'
SYM = {'upvec': '_ZN8camera3D13BuildUpVectorEf',
       'invert': '_ZN8matrix446InvertEv', 'viewport': '_ZN8matrix448ViewPortEffff',
       'set3d': FN + '9Set3DModeEP13MtxGraphics3D',
       'fog': FN + '8Set3DFogER13MtxGraphics3Db',
       'initfog': FN + '7InitFogEv', 'fogalpha': FN + '11GetFogAlphaEv',
       'foglen': FN + '12GetFogLengthEv', 'fogpos': FN + '13IsFogPositiveEv',
       'far': FN + '7DrawFarEP13MtxGraphics3D',
       'fore': FN + '13DrawFarOfForeEP13MtxGraphics3DP10MtxAnmCtrliii',
       'back': FN + '13DrawFarOfBackEP13MtxGraphics3DP10MtxAnmCtrl',
       'movefar': FN + '7MoveFarEv', 'farscroll': FN + '13MoveFarScrollEv',
       'faranime': FN + '12MoveFarAnimeEv',
       'bgdraw': FN + '16DrawBGLayerAnimeEP13MtxGraphics3D',
       'bgmove': FN + '16MoveBGLayerAnimeEv',
       'fade': FN + '8DrawFadeEP13MtxGraphics3DPi',
       'wipe': '_ZN9GameClass8DrawWipeEP13MtxGraphics3Diiib',
       'filter': FN + '16DrawScreenFilterEP13MtxGraphics3D',
       'flash': FN + '9DrawFlashEP13MtxGraphics3Di',
       'chipbg': FN + '18DrawMapChipBgColorEP13MtxGraphics3Diii',
       'encset': FN + '16SetEncountEffectEi', 'encset2': FN + '16SetEncountEffectEii',
       'encmove': FN + '17MoveEncountEffectEv', 'encactive': FN + '21IsEncountEffectActiveEv',
       'encinfo': FN + '21InitEncountEffectInfoEv', 'encstart': FN + '22InitEncountEffectStartEv',
       'encname': FN + '20GetEncountEffectNameEi',
       'drawefc': FN + '10DrawEffectEP13MtxGraphics3D'}
EXTRA = ('_Z8SinToDegf', '_Z8CosToDegf', '_Z8TanToDegf', '_Z14Micro3DApp_sini',
         '_ZN7vector33MulEf', '_ZN7vector4aSERKS_', '_ZN7vector3aSERKS_', '_Z9MATH_ABSFf',
         G3 + '15UnProjectRatio1ER7vector3', G3 + '19CalcTransposeMatrixEv',
         '_ZN8matrix449TransposeEv', '_ZN7vector43MulER8matrix44', '_ZN9GameClass8GetColorEiiii',
         G3 + '9UnProjectER7vector3', G3 + '14UnProjectRatioER7vector3',
         G3 + '7ProjectER7vector2R7vector4R8matrix44S5_S5_', G3 + '20GetDestinationHeightEv',
         '_ZN7vector2aSERKS_', '_ZN10MtxTexture20SetInterpolateFilterENS_18INTERPOLATE_FILTERES0_',
         '_ZN9GameClass8SetColorEP13MtxGraphics3Di', '_ZN9GameClass8setColorEi',
         '_ZN9GameClass8FillRectEiiii', '_ZN9GameClass8fillRectEiiii',
         '_ZN11BattleClass15ObjCtrlWorkDrawEP13MtxGraphics3D', '_Z13GetObjManagerv',
         '_ZN13MtxObjManager4DrawER13MtxGraphics3D', '_ZN10MtxObjCtrl4DrawER13MtxGraphics3D')
GC_GFX, GC_CONST = 0x172f8, 0x44c90

G_DEST, G_RT, G_ORIGIN, G_RATIO, G_SIDX = 0x8, 0x10, 0x4c0, 0x5b4, 0x4e4
_SINE = []                                  # the sine table, for the 3D generators

EFC_INIT, EFC_SET = '_ZN10MtxEfcCtrl10InitializeEv', '_ZN10MtxEfcCtrl13SetEffectDataEPci'
EFC_DRAW = '_ZN10MtxEfcCtrl4DrawER13MtxGraphics3DP8matrix44'
EFC_SVP = '_ZN10MtxEfcData12SetViewParamEPNS_13KeyFrameParamEiP10MtxEfcCtrlP15MtxEfcEventCtrlb'
NATIVE_PARTS = ('MtxEfc', '10MtxAnmCtrl', '10MtxAnmData', 'color4f', '7vector2', '7vector3',
                '7vector4', 'Rectf', 'ToDegf', 'GetBuffToWord')

if HAVE_DEPS:
    import charadraw_oracle as CDO  # noqa: E402
    import chip_oracle as CO  # noqa: E402
    import draworder_oracle as DRO  # noqa: E402
    import effect_oracle as EO  # noqa: E402
    import gl_oracle as GO  # noqa: E402
    import mapdraw_oracle as MO  # noqa: E402

    class FieldViewOracle(GO.GLOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = frozenset(tuple(self.native) + tuple(SYM.values()) + EXTRA)

        def is_native(self, name):
            if name in self.native:
                return True
            if name.startswith(G3) or name.startswith('gl'):
                return False
            return any(p in name for p in NATIVE_PARTS)

        def setup(self):
            self.clear_heap()
            self.null_hits.clear()
            self.retval = {}
            self.A = self.alloc(0x50000)
            self.set_applet(self.A)
            self.F = self.alloc(0x10000)
            self.C = self.alloc(0x400)
            self.w64(self.A + GC_CONST, self.C)
            GO._gl_stubs(self)
            self.retval['tanf'] = lambda a: FRet((f32(math.tan(self.fregs(1)[0])),))
            self.retval['sinf'] = lambda a: FRet((f32(math.sin(self.fregs(1)[0])),))
            self.retval['_Znam'] = self.retval['_Znwm'] = lambda a: self.alloc(max(16, a[0] & 0xffffffff), 16)
            self.retval['memset'] = self._memset
            self.retval['memcpy'] = self._memcpy

        def _memset(self, a):
            if a[2] & 0xffffffff:
                self.write(a[0], bytes([a[1] & 0xff]) * (a[2] & 0xffffffff))
            return a[0]

        def _memcpy(self, a):
            if a[2] & 0xffffffff:
                self.write(a[0], self.read(a[1], a[2] & 0xffffffff))
            return a[0]
else:                                                   # pragma: no cover
    FieldViewOracle = None


# ------------------------------------------------------------------ helpers ---
def _fl(vals):
    return struct.pack(f'<{len(vals)}f', *vals)


def _bits(v):
    return struct.pack('<f', v).hex()


def _words_in(o, words):
    """FieldClass words of a vector: {'0xoff': ['i', int] | ['f', float]}."""
    for k, (t, v) in words.items():
        off = int(k, 16)
        if t == 'i':
            o.w32(o.F + off, v)
        else:
            o.write(o.F + off, _fl([v]))


#: FieldClass bytes a family's result reports (offset, length)
# ------------------------------------------------------------------ harness side ---
def arm_case(o, case):
    o.setup()
    fam, st, a = case['case'], case['state'], case['args']
    if fam == 'mat44':
        m = o.alloc(64)
        out = []
        for op in a['ops']:
            if op[0] == 'invert':
                o.write(m, bytes.fromhex(op[1]))
                o.call(SYM['invert'], m)
            else:
                o.set_floats(op[1:5])
                o.call(SYM['viewport'], m)
            out.append(o.read(m, 64).hex())
        return {'out': out, 'null': len(o.null_hits)}
    if fam == 'upvec':
        cam = o.alloc(0x40)
        o.write(cam, _fl(a['eye'] + a['target'] + a['up']))
        o.set_floats([a['angle']])
        o.call(SYM['upvec'], cam)
        return {'up': o.read(cam + 0x18, 12).hex(), 'null': len(o.null_hits)}
    _words_in(o, st.get('words', {}))
    o.write(o.C, _const_of(st.get('const', '')))
    if fam in BACKDROP_FAMS:
        return _arm_backdrop(o, case)
    if fam in SCREEN_FAMS:
        return _arm_screen(o, case)
    if fam == 'efcgl':
        return _arm_efc(o, case)
    if fam == 'objdraw':
        return _arm_objs(o, case)
    if fam in VV.FRAME_FAMS:
        return _arm_frame(o, case)
    if fam == 'scene':
        return _arm_scene(o, case)
    g = GO.install_gfx(o, st['gfx'])
    o.w64(o.A + GC_GFX, g)
    out = {}
    if fam == 'view3d':
        o.call(SYM['set3d'], o.F, g, max_ins=20_000_000)
        if a.get('fog'):
            o.call(SYM['fog'], o.F, g, a['fog'] & 1, max_ins=5_000_000)
    elif fam == 'fogs':
        out['alpha'] = o.s32(o.call(SYM['fogalpha'], o.F))
        out['length'] = o.s32(o.call(SYM['foglen'], o.F))
        out['positive'] = o.call(SYM['fogpos'], o.F) & 1
        o.call(SYM['initfog'], o.F)
    out.update({'gl': o.gl, 'state': GO.snapshot(o, g),
                'fc': _fc_out(lambda off, n: o.read(o.F + off, n), fam), 'null': len(o.null_hits)})
    return out


def _gfx_full(o, st):
    """A graphics object with the viewport, origin, ratio and a destination of height
    ``dest_h``."""
    g = CDO._gfx(o, st)
    view = o.alloc(16)
    o.w32(view, int(st['viewport'][0])); o.w32(view + 4, st.get('dest_h', int(st['viewport'][1])))
    o.w64(g + G_DEST, view)
    return g


def _arm_ctrl(o, d):
    base = o.alloc(A.CTRL_SIZE + 16)
    texs = CDO._ctrl(o, base, d)
    return base, texs


def _arm_backdrop(o, case):
    fam, st, a = case['case'], case['state'], case['args']
    F = o.F
    g = _gfx_full(o, st['gfx'])
    o.w64(o.A + GC_GFX, g)
    ctrls = []
    for k, d in enumerate(st.get('far', [])):
        base = 0
        if d is not None:
            base, _t = _arm_ctrl(o, d)
        o.w64(F + BD.FAR_CTRLS + 8 * k, base)
        ctrls.append(base)
    bg = 0
    if st.get('bg') is not None:
        bg, _t = _arm_ctrl(o, st['bg'])
    o.w64(F + 0xdb60, bg)
    if 'scroll' in st:
        p = o.alloc(64)
        o.write(p, struct.pack('<10i', *st['scroll']))
        o.w64(F + BD.SCROLL_PTR, p)
    for off, h in zip((BD.INV_VP, BD.INV_PROJ, BD.INV_MV), st.get('inv', ())):
        o.write(F + off, bytes.fromhex(h))
    o.null_hits.clear()
    op = a['op']
    if op == 'back':
        o.call(SYM['back'], F, g, ctrls[a['ctrl']], max_ins=50_000_000)
    elif op == 'fore':
        o.call(SYM['fore'], F, g, ctrls[a['ctrl']], a['sx'] & 0xffffffff, a['sy'] & 0xffffffff,
               a['div'] & 0xffffffff, max_ins=50_000_000)
    elif op in ('far', 'bgdraw'):
        o.call(SYM[op], F, g, max_ins=200_000_000)
    else:
        o.call(SYM[op], F, max_ins=5_000_000)
    out = {'gl': o.gl, 'state': CDO._snapshot(o, g),
           'ctrl': [o.read(c + A.C_POS, 12).hex() + o.read(c + A.C_TIME, 4).hex() if c else None
                    for c in ctrls + [bg]],
           'fc': _fc_out(lambda off, n: o.read(F + off, n), fam), 'null': len(o.null_hits)}
    return out


GC_COLOUR = 0x10


def _arm_screen(o, case):
    fam, st, a = case['case'], case['state'], case['args']
    F = o.F
    g = GO.install_gfx(o, st['gfx'])
    o.w64(o.A + GC_GFX, g)
    o.w32(o.A + GC_COLOUR, st.get('gc_colour', 0))
    o.null_hits.clear()
    out = {}
    op = a['op']
    if op == 'fade':
        rec = F + a['at']
        o.write(rec, struct.pack('<9I', *[v & 0xffffffff for v in a['rec']]))
        o.call(SYM['fade'], F, g, rec, max_ins=5_000_000)
    elif op == 'wipe':
        o.call(SYM['wipe'], o.A, g, a['kind'] & 0xffffffff, a['count'] & 0xffffffff,
               a['frames'] & 0xffffffff, a['forward'], max_ins=5_000_000)
    elif op == 'filter':
        o.call(SYM['filter'], F, g, max_ins=5_000_000)
    elif op == 'flash':
        o.call(SYM['flash'], F, g, a['alpha'] & 0xffffffff)
    elif op == 'chipbg':
        o.call(SYM['chipbg'], F, g, a['x'] & 0xffffffff, a['y'] & 0xffffffff, a['colour'] & 0xffffffff)
    else:                                               # encstate: a program
        res = []
        for step in a['steps']:
            k = step[0]
            if k in ('encset', 'encset2'):
                o.call(SYM[k], F, step[1] & 0xffffffff, 0x5a)
            elif k == 'encname':
                p = o.call(SYM[k], F, step[1] & 0xffffffff)
                res.append(o.read(p, 16).split(b'\0')[0].decode())
            elif k == 'encactive':
                res.append(o.call(SYM[k], F) & 1)
            else:
                o.call(SYM[k], F)
        out['res'] = res
    out.update({'gl': o.gl, 'state': GO.snapshot(o, g), 'gc': o.r32(o.A + GC_COLOUR),
                'fc': _fc_out(lambda off, n: o.read(F + off, n), fam), 'null': len(o.null_hits)})
    return out


# ------------------------------------------------------------- the frame ---
FRAME_SYM = {'field': FN + '12DrawMapFieldEP13MtxGraphics3Df',
             'enc': FN + '17DrawEncountEffectEP13MtxGraphics3Diiiii',
             'enc1': FN + '17DrawEncountEffectEP13MtxGraphics3D',
             'create': FN + '25CreateEncountEffectScreenEP13MtxGraphics3D'}
FC_PLAYER, FC_ENC_EFC, FC_EFC, FC_BG = 0x9a68, 0xfba8, 0xdc60, 0xdb60


def _frame_native():
    return frozenset(DRO.NATIVE + tuple(MO.SYM.values()) + MO.EXTRA + tuple(CDO.SYM.values())
                     + CDO.EXTRA + CO.NATIVE + tuple(FRAME_SYM.values())
                     + (FN + '10DrawMapAllEP13MtxGraphics3DP8matrix44',
                        FN + '16SortIndexOfCharaEP13MtxGraphics3D8intarray',
                        G3 + '9GetMatrixEi', G3 + '5FlushEv', G3 + '9ClearViewEv'))


def frame_scene(st):
    from ffd.field import draw_order as DO
    sc = DO.scene_of(st['scene'])
    wx = st.get('world_extra')
    if wx:
        sc.world.clear, sc.world.frame = wx['clear'], wx['frame']
        sc.world.slots, sc.world.tinfo = [list(v) for v in wx['slots']], [list(v) for v in wx['tinfo']]
    return sc


def _arm_frame(o, case):
    st, a = case['state'], case['args']
    sc = frame_scene(st)
    DRO.install_scene(o, sc)                        # (o.setup: resets the heap)
    CDO._stubs(o)
    o.retval[FN + '25Get3DAnimeAlphaOfPositionEiii'] = lambda args: 100
    F = o.F
    _words_in(o, st['words'])
    for c, (state, level) in st['extra'].items():
        a_ch = F + DRO.CHARAS + DRO.CHARA_SIZE * int(c)
        o.w32(a_ch + CDO.CH_STATE, state & 0xffffffff)
        o.w32(a_ch + CDO.CH_LEVEL, level & 0xffffffff)
    for idx, d in st['ctrls'].items():
        CDO._ctrl(o, F + CD.CTRL_BASE + CD.CTRL_STRIDE * int(idx), d)
    for idx, d in st['shadows'].items():
        CDO._ctrl(o, F + CD.SHADOW_BASE + CD.CTRL_STRIDE * int(idx), d)
    texs = [MO._tex(o, d) for d in st['tex']]
    o.retval['_Z10GetTexturei'] = lambda args: texs[0] if (args[0] & 0xff) == 0x6c else texs[1]
    base = o.alloc(0xc0 * max(4, len(sc.world.layers)) + 16)
    o.w64(F + MO.F_PRIMS, base)
    prim_at = {}
    for k, ps in st['prims'].items():
        for s_, d in enumerate(ps):
            prim_at.setdefault(k, []).append(base + 0xc0 * int(k) + 0x60 * s_)
            MO._prim(o, prim_at[k][-1], d, 0)
    far = []
    for k, d in enumerate(st.get('far', [])):
        c = _arm_ctrl(o, d)[0] if d is not None else 0
        o.w64(F + BD.FAR_CTRLS + 8 * k, c)
        far.append(c)
    bg = _arm_ctrl(o, st['bg'])[0] if st.get('bg') is not None else 0
    o.w64(F + FC_BG, bg)
    for i, e in enumerate(st['effects']):
        c = arm_efc_ctrl(o, e)
        o.w32(c + 0x11c, sc.effects[i] & 0xffffffff)
        o.w64(F + FC_EFC + 8 * i, c)
    o.w64(F + FC_ENC_EFC, arm_efc_ctrl(o, st['enc']) if st.get('enc') is not None else 0)
    objs = arm_objects(o, st['objs'])
    player = st.get('player', 0)
    o.w64(F + FC_PLAYER, F + DRO.CHARAS + DRO.CHARA_SIZE * player)
    g = _gfx_full(o, st['gfx'])
    o.w64(o.A + GC_GFX, g)
    o.w32(o.A + GC_COLOUR, st.get('gc_colour', 0) & 0xffffffff)
    o.gl.clear()
    o.null_hits.clear()
    saved = o.native
    o.native = saved | _frame_native()
    try:
        op = a['op']
        if op == 'field':
            o.set_floats([a['zoom']])
            o.call(FRAME_SYM['field'], F, g, max_ins=800_000_000)
        elif op == 'enc':
            o.call(FRAME_SYM['enc'], F, g, 0, a['t'] & 0xffffffff, a['T'] & 0xffffffff,
                   a['flags'] & 0xffffffff, a['fade_start'] & 0xffffffff, max_ins=800_000_000)
        else:
            o.call(FRAME_SYM[op], F, g, max_ins=800_000_000)
    finally:
        o.native = saved
    out = {'gl': o.gl, 'state': CDO._snapshot(o, g),
           'fc': {f'{off:#x}': o.read(F + off, n).hex() for off, n in VV.FRAME_OUT},
           'ctrls': {str(k): CDO._ctrl_out(o, F + CD.CTRL_BASE + CD.CTRL_STRIDE * int(k))
                     for k in sorted(st['ctrls'], key=int)},
           'shadows': {str(k): CDO._ctrl_out(o, F + CD.SHADOW_BASE + CD.CTRL_STRIDE * int(k))
                       for k in sorted(st['shadows'], key=int)},
           'far': [o.read(c + A.C_POS, 12).hex() if c else None for c in far + [bg]],
           'prims': {k: [MO._prim_read(o, p) for p in ps] for k, ps in prim_at.items() if ps},
           'filters': [[o.r32(t + 0x68, True), o.r32(t + 0x6c, True)] for t in texs],
           'objs': [o.read(p + OD.OBJ_CTRL + OD.C_POS, 12).hex() for p in objs],
           'player': o.r32(F + DRO.CHARAS + DRO.CHARA_SIZE * player + 0x48),
           'gc': o.r32(o.A + GC_COLOUR), 'null': len(o.null_hits)}
    return out


# ------------------------------------------------------------- the scene ---
SCENE_SYM = {'scene': FN + '14FieldSceneDrawEP13MtxGraphics3D',
             'main': FN + '15DrawMainProcessEP13MtxGraphics3D',
             'modemain': FN + '12DrawModeMainEP13MtxGraphics3D',
             'pause': FN + '19DrawModeBattlePauseEP13MtxGraphics3D'}
SCENE_NATIVE = frozenset(tuple(SCENE_SYM.values()) + (FN + '9SceneDrawEP13MtxGraphics3D',
                                                      '_Z8MATH_MINii', '_Z8MATH_MAXii'))
SCENE_CALLS = {FN + n: name for n, name in (
    ('9DrawTimerEP13MtxGraphics3D', 'DrawTimer'), ('11DrawMiniMapEP13MtxGraphics3D', 'DrawMiniMap'),
    ('11DrawMapNameEP13MtxGraphics3D', 'DrawMapName'),
    ('12DrawSentenceEP13MtxGraphics3D', 'DrawSentence'),
    ('15DrawMoneyWindowEP13MtxGraphics3D', 'DrawMoneyWindow'),
    ('11DrawMessageEP13MtxGraphics3D', 'DrawMessage'),
    ('17DrawMessageSelectEP13MtxGraphics3D', 'DrawMessageSelect'),
    ('18DrawConnectCertifyEP13MtxGraphics3D', 'DrawConnectCertify'),
    ('27IsMovePlayerActiveOfTriggerEv', 'IsMovePlayerActiveOfTrigger'),
    ('22IsDiseaseDamageEnabledEv', 'IsDiseaseDamageEnabled'),
    ('15IsDamagedPoisonEv', 'IsDamagedPoison'), ('14IsDamagedFloorEv', 'IsDamagedFloor'),
    ('20CheckSyncEventActiveEv', 'CheckSyncEventActive'))}
APP_SCALE, APP_RATIO, FC_WORLD = 0x178, 0x184, 0xdc40


def _arm_scene(o, case):
    st, a = case['state'], case['args']
    F = o.F
    o.w64(F + FC_WORLD, o.alloc(0x40) if st['world'] else 0)
    menu = o.alloc(0x40)
    o.w64(F + 0xfbd8, menu)
    app = o.alloc(0x200)                            # g_myApplet: the App (+0 the GameClass)
    o.set_applet(o.A, app)
    o.write(app + APP_SCALE, _fl(st['scale']))
    o.write(app + APP_RATIO, _fl([st['ratio']]))
    g = GO.install_gfx(o, st['gfx'])
    o.w64(o.A + GC_GFX, g)
    o.w32(o.A + GC_COLOUR, st.get('gc_colour', 0) & 0xffffffff)
    answers = st['answers']
    for sym, name in SCENE_CALLS.items():
        def f(args, name=name):
            o.gl.append(['call', name])
            return int(bool(answers.get(name, False)))
        o.retval[sym] = f

    def map_field(args):
        o.gl.append(['call', 'DrawMapField', GO._hx(o.sbits(0))])
        return 0
    o.retval[FN + '12DrawMapFieldEP13MtxGraphics3Df'] = map_field

    def encount(args):
        o.gl.append(['call', 'DrawEncountEffect'] + [o.s32(args[k]) for k in range(3, 7)])
        return 0
    o.retval[FRAME_SYM['enc']] = encount

    def menu_draw(args):
        o.gl.append(['call', 'MenuWidget::Draw'] + ([] if args[0] == menu else ['bad-ptr']))
        return 0
    o.retval['_ZN10MenuWidget4DrawER13MtxGraphics3D'] = menu_draw
    o.gl.clear()
    o.null_hits.clear()
    saved = o.native
    o.native = saved | SCENE_NATIVE
    try:
        o.call(SCENE_SYM[a['op']], F, g, max_ins=20_000_000)
    finally:
        o.native = saved
    return {'gl': o.gl, 'state': GO.snapshot(o, g), 'gc': o.r32(o.A + GC_COLOUR),
            'fc': {f'{off:#x}': o.read(F + off, n).hex() for off, n in VV.SCENE_OUT},
            'null': len(o.null_hits)}


def arm_efc_ctrl(o, st):
    """An MtxEfcCtrl built natively around ``st['record']`` (as ``effect_oracle``'s keyframe
    scene) with its bound layers' textures / MtxAnmCtrls, the view parameters at
    ``st['frame']``; returns its address."""
    rec = bytes.fromhex(st['record'])
    data = o.alloc(len(rec) + 16)
    o.write(data, rec)
    c = o.alloc(0x200)
    o.call(EFC_INIT, c)
    o.call(EFC_SET, c, data, 0)
    objs = []
    for ob in (st['base'], st['target']):
        if ob is None:
            objs.append(0)
            continue
        p = o.alloc(0x200)
        o.write(p + 0x1c, struct.pack('<ff', ob[0], ob[1])); o.write(p + 0x64, struct.pack('<ff', ob[2], ob[3]))
        objs.append(p)
    o.w64(c + 0x130, objs[0]); o.w64(c + 0x138, objs[1])
    (bx, by), (tx, ty) = st['caps']
    o.write(c + 0x140, struct.pack('<3f', bx, by, 0.0)); o.write(c + 0x14c, struct.pack('<3f', tx, ty, 0.0))
    o.write(c + 0x110, struct.pack('<ii', *st['view']))
    o.w8(c + 0x1b, 0)
    ref = o.r64(c + 0x100)
    for li, d in st['refs'].items():
        li = int(li)
        if d.get('tex') is not None:
            o.w64(ref + 0x20 * li, GO.install_tex(o, d['tex']))
        if d.get('anm') is not None:
            base, _t = _arm_ctrl(o, d['anm'])
            o.w64(ref + 0x20 * li + 8, base)
    o.call(EFC_SVP, c + 0x40, o.r64(c + 0x108), st['frame'] & 0xffffffff, c, 0, 0, max_ins=50_000_000)
    o.write(c + 0x20, struct.pack('<3f', *st['pos']))
    o.write(c + 0x2c, struct.pack('<iI', st['flip'], st['colour'] & 0xffffffff))
    o.w32(c + 0x118, 0xffffffff)
    return c


def _arm_efc(o, case):
    st = case['state']
    g = _gfx_full(o, st['gfx'])
    c = arm_efc_ctrl(o, st)
    m = 0
    if st.get('matrix') is not None:
        m = o.alloc(64)
        o.write(m, bytes.fromhex(st['matrix']))
    o.gl.clear()
    o.null_hits.clear()
    o.call(EFC_DRAW, c, g, m, max_ins=100_000_000)
    ref = o.r64(c + 0x100)
    anms = [o.r64(ref + 0x20 * int(li) + 8) for li in sorted(st['refs'], key=int)]
    return {'gl': o.gl, 'state': CDO._snapshot(o, g),
            'anm': [o.read(a + A.C_POS, 12).hex() + o.read(a + 0x84, 8).hex() + o.read(a + 0x60, 8).hex()
                    if a else None for a in anms], 'null': len(o.null_hits)}


def arm_objects(o, objs):
    """The object list at GC+0x17460 (raw words, the controller at +0x70); returns the
    addresses."""
    addrs = []
    for d in objs:
        p = o.alloc(OD.OBJ_SIZE + 16)
        o.write(p, bytes.fromhex(d['raw']))
        CDO._ctrl(o, p + OD.OBJ_CTRL, d['ctrl'])
        addrs.append(p)
    for k, p in enumerate(addrs):
        o.w64(p + OD.OBJ_NEXT, addrs[k + 1] if k + 1 < len(addrs) else 0)
    o.w64(o.A + OD.GC_OBJ_MANAGER, addrs[0] if addrs else 0)
    return addrs


def _obj_out(read, p):
    """An object's controller words after the draw — the position, colour and rotation the
    trails borrow must be back (``OD.CTRL_WORDS``: all but the texture list and the data object)."""
    return ''.join(read(p + OD.OBJ_CTRL + a, b - a).hex() for a, b in OD.CTRL_WORDS)


def _arm_objs(o, case):
    st = case['state']
    g = _gfx_full(o, st['gfx'])
    addrs = arm_objects(o, st['objs'])
    o.gl.clear()
    o.null_hits.clear()
    o.call(SYM['drawefc'], o.F, g, max_ins=200_000_000)
    return {'gl': o.gl, 'state': CDO._snapshot(o, g),
            'objs': [_obj_out(o.read, p) for p in addrs], 'null': len(o.null_hits)}


# ------------------------------------------------------------------ generators ---
def _rf(r, *xs):
    return f32(r.choice(xs))


def _v3(r):
    return [_rf(r, 0.0, 0.0, 1.0, -1.0, 0.5, 300.0, -200.0, r.uniform(-500, 500), r.uniform(-1, 1))
            for _ in range(3)]


def _mat_rand(r):
    k = r.random()
    if k < 0.25:
        m, p = MO._matrices_2d(r, (640.0, 384.0))
        return r.choice((m, p))
    if k < 0.45:
        m, p = MO._matrices_3d(r, (640.0, 384.0))
        return r.choice((m, p))
    if k < 0.55:
        return G.mat_viewport(0.0, 0.0, 640.0, 384.0)
    m = [_rf(r, 0.0, 0.0, 1.0, -1.0, 0.5, 2.0, r.uniform(-10, 10), r.uniform(-1000, 1000)) for _ in range(16)]
    if k < 0.62:                                        # singular: a zero column / row / duplicate
        j = r.randrange(4)
        for i in range(4):
            if r.random() < 0.5:
                m[4 * j + i] = 0.0
            else:
                m[4 * i + j] = 0.0
    elif k < 0.66:
        m[r.randrange(16)] = r.choice((math.nan, math.inf, -math.inf))
    return [f32(v) for v in m]


def gen_mat44(r):
    ops = []
    for _ in range(r.choice((1, 2, 4))):
        if r.random() < 0.8:
            ops.append(['invert', G._arrhex(_mat_rand(r))])
        else:
            ops.append(['viewport', _rf(r, 0.0, 0.0, 10.0, r.uniform(-50, 50)), _rf(r, 0.0, 0.0, -5.0, r.uniform(-50, 50)),
                        _rf(r, 640.0, 1920.0, 1200.0, r.uniform(0, 3000)), _rf(r, 384.0, 1080.0, 720.0, r.uniform(0, 3000))])
    return {'case': 'mat44', 'state': {}, 'args': {'ops': ops}}


def gen_upvec(r):
    eye, target = _v3(r), _v3(r)
    k = r.random()
    if k < 0.15:                                       # looking along ±y (the other reference)
        target = [eye[0] + _rf(r, 0.0, 0.0, 1e-4, -2e-4), eye[1] + _rf(r, 5.0, -3.0, 100.0),
                  eye[2] + _rf(r, 0.0, 1e-4, -1e-4)]
    elif k < 0.2:
        target = list(eye)
    elif k < 0.45:                                     # Set3DMode's camera shape
        h = _rf(r, 0.0, 32.0, -64.0, r.uniform(-300, 300))
        eye = [0.0, _rf(r, 400.0, 463.5, r.uniform(-600, 600)), _rf(r, -h - 300.0, r.uniform(-800, 800))]
        target = [0.0, 0.0, -h]
    angle = _rf(r, 180.0, 180.0, 0.0, 0.0, 90.0, -45.0, 360.0, r.uniform(-720, 720))
    return {'case': 'upvec', 'state': {}, 'args': {'eye': eye, 'target': target,
                                                   'up': _v3(r), 'angle': angle}}


def _gfx_state(r):
    st = GO._state(r, 0)
    st.pop('tex')
    return st


def _const_bytes(r):
    b = bytearray(r.getrandbits(8) for _ in range(0xb0))
    b[0x9e] = r.choice((0, 30, 45, 60, 90, 120, 180, 255, r.randrange(256)))
    return b.hex()


def gen_view3d(r):
    words = {}
    w, h = r.choice(((640.0, 384.0), (640.0, 384.0), (853.3333, 384.0), (640.0, 480.0),
                     (r.uniform(100, 2000), r.uniform(100, 2000))))
    words[f'{FV.SCREEN:#x}'] = ['f', f32(w)]
    words[f'{FV.SCREEN + 4:#x}'] = ['f', f32(h)]
    words[f'{FV.SCALE3D:#x}'] = ['f', _rf(r, 1.0, 1.0, 1.125, 0.5, 2.0, r.uniform(0.1, 4))]
    words[f'{FV.MAP_ZOOM:#x}'] = ['i', r.choice((4096, 4096, 4096, 2048, 8192, 5000, r.randint(1, 20000)))]
    words[f'{FV.OBLIQUE:#x}'] = ['i', r.choice((0, 30, 45, 60, 20, 90, r.randint(-120, 200)))]
    look = r.choice((0, 0, 1, 2, 3))
    words[f'{FV.LOOK:#x}'] = ['i', look]
    words[f'{FV.CHARA_STRIDE * look + FV.LOOK_HEIGHT:#x}'] = ['i', r.choice((0, 0, 16, 32, -16, 64, r.randint(-500, 500)))]
    words[f'{FV.FOG_COLOUR:#x}'] = ['i', r.getrandbits(32)]
    return {'case': 'view3d', 'state': {'words': words, 'const': _const_bytes(r), 'gfx': _gfx_state(r)},
            'args': {'fog': r.choice((0, 1, 2, 3))}}


def gen_fogs(r):
    words = {f'{FV.OBLIQUE:#x}': ['i', r.choice((0, 45, 60, 90, -30, r.randint(-1 << 31, (1 << 31) - 1),
                                                 r.randint(-300, 300)))],
             f'{FV.FOG_A:#x}': ['f', _rf(r, 0.0, 100.0, -50.5, 1e9, r.uniform(-1e4, 1e4))],
             f'{FV.FOG_B:#x}': ['f', _rf(r, 0.0, 100.0, 99.75, -1e9, r.uniform(-1e4, 1e4))]}
    for k in range(FV.FOG_COLOUR, FV.OBLIQUE, 4):
        if r.random() < 0.3:
            words.setdefault(f'{k:#x}', ['i', r.getrandbits(32)])
    return {'case': 'fogs', 'state': {'words': words, 'const': _const_bytes(r), 'gfx': _gfx_state(r)},
            'args': {}}


def _w(words, off, kind, v):
    words[f'{off:#x}'] = [kind, v]


def _far_ctrls(r, max_layers=3):
    """A far record (≤ *max_layers* animations) shared by its layer controllers, anim id k."""
    for _ in range(60):
        d0 = CDO.rand_ctrl(r)
        na = CDO._n_images(bytes.fromhex(d0['rec']))[0]
        if na <= max_layers:
            break
    ctrls = []
    for k in range(3):
        if k >= na and r.random() < 0.7:
            ctrls.append(None if r.random() < 0.5 else CDO.rand_ctrl(r))
            continue
        d = dict(d0) if k == 0 else CDO.rand_ctrl(r)
        c = bytearray.fromhex(d['ctrl'])
        struct.pack_into('<i', c, A.C_ANIM, min(k, na - 1) if k else struct.unpack_from('<i', c, A.C_ANIM)[0])
        d = dict(d, ctrl=c.hex(), rec=d0['rec'], tex=d0['tex'], half=d0['half'], ntex=d0['ntex'])
        ctrls.append(d)
    return ctrls, na


def _cam_words(r, words):
    cx, cy = (320.0, 192.0) if r.random() < 0.7 else (_rf(r, 0.0, 427.0, r.uniform(-500, 900)),
                                                       _rf(r, 0.0, 240.0, r.uniform(-500, 900)))
    _w(words, BD.CAM, 'f', f32(cx))
    _w(words, BD.CAM + 4, 'f', f32(cy))


def _far_scene(r):
    words = {}
    _cam_words(r, words)
    on = r.random() < 0.88
    words[f'{BD.FAR_ON:#x}'] = ['i', int(on) | (r.getrandbits(8) << 8 if r.random() < 0.2 else 0)]
    w, h = r.choice(((640, 384), (512, 256), (256, 256), (320, 192), (0, 100), (128, 0),
                     (r.randint(1, 900), r.randint(1, 600))))
    _w(words, BD.FAR_RECT, 'i', r.randint(-50, 50))
    _w(words, BD.FAR_RECT + 4, 'i', r.randint(-50, 50))
    _w(words, BD.FAR_RECT + 8, 'i', w)
    _w(words, BD.FAR_RECT + 12, 'i', h)
    for k in range(1, 3):
        _w(words, BD.FAR_OX + 4 * k, 'i', r.choice((0, 0, 17, -33, 640, r.randint(-5000, 5000),
                                                    r.randint(-1 << 31, (1 << 31) - 1))))
        _w(words, BD.FAR_OY + 4 * k, 'i', r.choice((0, 0, 9, -21, 384, r.randint(-5000, 5000))))
    _w(words, BD.CLEAR, 'i', r.getrandbits(32))
    const = bytearray.fromhex(_const_bytes(r))
    const[BD.C_FAR_DIV] = r.choice((0, 1, 2, 2, 3, 4, 8, 255))
    return words, const.hex()


def _gfx2d(r, zoom=None):
    mv, p = MO._matrices_2d(r, (640.0, 384.0), zoom)
    st = CDO._gfx_state(r, mv, p)
    st['dest_h'] = int(st['viewport'][1]) if r.random() < 0.85 else r.choice((0, 240, 1000))
    return st, mv, p


def gen_far(r):
    words, const = _far_scene(r)
    ctrls, na = _far_ctrls(r)
    gfx, _mv, _p = _gfx2d(r)
    k = r.random()
    if k < 0.6:
        a = {'op': 'far'}
    elif k < 0.9:
        a = {'op': 'fore', 'ctrl': r.choice([i for i, c in enumerate(ctrls) if c is not None] or [0]),
             'sx': r.choice((0, 10, -10, 1000, r.randint(-1 << 31, (1 << 31) - 1), r.randint(-9000, 9000))),
             'sy': r.choice((0, 7, -7, 500, r.randint(-9000, 9000))),
             'div': r.choice((0, 1, 2, 3, 4, -2, r.randint(-8, 8), 1 << 30))}
        if r.random() < 0.25:                   # a whole number of picture widths: ox = 0, x = 2w
            w = words[f'{BD.FAR_RECT + 8:#x}'][1]
            a['div'] = r.choice((1, 2, 3))
            a['sx'] = w * a['div'] * r.choice((0, 1, 2, -1, 5))
        elif r.random() < 0.15:                 # a picture 0 (nothing drawn) or 1 pixel wide / high
            _w(words, BD.FAR_RECT + r.choice((8, 12)), 'i', r.choice((0, 1)))
    else:
        a = {'op': 'back', 'ctrl': r.choice([i for i, c in enumerate(ctrls) if c is not None] or [0])}
    if a['op'] in ('fore', 'back') and ctrls[a['ctrl']] is None:
        ctrls[a['ctrl']] = CDO.rand_ctrl(r)
    return {'case': 'far', 'state': {'words': words, 'const': const, 'far': ctrls, 'gfx': gfx},
            'args': a}


def gen_farmove(r):
    words, const = _far_scene(r)
    ctrls, na = _far_ctrls(r)
    for k in (0, 1):
        _w(words, BD.CELLS + 4 * k, 'i', r.choice((20, 40, 64, 1, 0, r.randint(0, 300))))
        _w(words, BD.FAR_ACC + 4 * k, 'i', r.choice((0, 0, 100, -64, r.randint(-1 << 31, (1 << 31) - 1),
                                                    r.randint(-20000, 20000))))
    cells = words[f'{BD.CELLS:#x}'][1] * 32
    now = [r.choice((0, 64, cells - 8, r.randint(-100, cells + 100))) for _ in range(2)]
    step = [r.choice((0, 2, -2, 4, cells - 4, -(cells - 6), r.randint(-50, 50),
                      cells - 32, cells - 31, -(cells - 31), cells - 33)) for _ in range(2)]   # the unwrap edge
    if r.random() < 0.15:                       # last frame's position exactly 0
        k = r.randrange(2)
        now[k] = step[k]
    scroll = [now[0], now[1]] + [r.randint(-99, 99) for _ in range(6)] + \
        [now[0] - step[0], now[1] - step[1]]
    gfx, _mv, _p = _gfx2d(r)
    return {'case': 'farmove', 'state': {'words': words, 'const': const, 'far': ctrls, 'gfx': gfx,
                                         'scroll': scroll},
            'args': {'op': r.choice(('movefar', 'movefar', 'farscroll', 'faranime'))}}


def _gfx3d(r, words):
    """The matrices of the original's own 3D camera (the model of ``Set3DMode``) for these
    words; the zoom words become Set3DMode's."""
    fw = _fw_of(words)
    g = G.Graphics3D(_SINE[0])
    FV.set_3d_mode(fw, g)
    zoom = fw.fs(BD.ZOOM, 3)
    mv = G.mat_mul(g.m[0], G.mat_scale(*zoom, 1.0))      # DrawMapField moves the zoom into it
    keep = r.random() < 0.3
    for k, off in enumerate((BD.ZOOM, BD.ZOOM + 4, BD.ZOOM + 8)):
        _w(words, off, 'f', zoom[k] if keep else 1.0)
    st = CDO._gfx_state(r, mv, g.m[1])
    st['dest_h'] = int(st['viewport'][1]) if r.random() < 0.85 else r.choice((0, 240, 1000))
    return st, mv, g.m[1]


def gen_bganim(r):
    words, const = _far_scene(r)
    _w(words, FV.SCREEN, 'f', 640.0)
    _w(words, FV.SCREEN + 4, 'f', 384.0)
    _w(words, BD.BGA_ON, 'i', int(r.random() < 0.9))
    for _ in range(40):
        d = CDO.rand_ctrl(r)
        if d.get('rec'):
            break
    bg = d if r.random() < 0.95 else None
    if bg is not None and r.random() < 0.05:
        bg = dict(bg, rec=None)
    w, h = r.choice(((640, 384), (256, 128), (64, 64), (320, 192), (r.randint(1, 700), r.randint(1, 500))))
    _w(words, BD.BGA_RECT + 8, 'i', w)
    _w(words, BD.BGA_RECT + 12, 'i', h)
    for k in (0, 1):
        _w(words, BD.CELLS + 4 * k, 'i', r.choice((20, 40, 64, 1, 0, r.randint(0, 300))))
        _w(words, BD.BGA_OFS + 4 * k, 'i', r.choice((0, 0, 10, -5, r.randint(-3000, 3000))))
        _w(words, BD.BGA_SPEED + 4 * k, 'i', r.choice((0, 1, -1, 2, r.randint(-40, 40))))
    view3d = r.random() < 0.5
    if view3d:
        _w(words, FV.SCALE3D, 'f', _rf(r, 1.0, 1.0, 1.5, r.uniform(0.5, 2)))
        _w(words, FV.MAP_ZOOM, 'i', r.choice((4096, 4096, 6000, r.randint(2000, 9000))))
        _w(words, FV.OBLIQUE, 'i', r.choice((0, 30, 45, 60, r.randint(-30, 100))))
        _w(words, FV.LOOK, 'i', 0)
        _w(words, FV.LOOK_HEIGHT, 'i', r.choice((0, 0, 32, r.randint(-100, 200))))
        gfx, mv, p = _gfx3d(r, words)
    else:
        z = _rf(r, 1.0, 1.0, 1.0, 2.0, 0.5, 1.5)
        for off in (BD.ZOOM, BD.ZOOM + 4, BD.ZOOM + 8):
            _w(words, off, 'f', 1.0 if r.random() < 0.7 else z)
        gfx, mv, p = _gfx2d(r, z)
    inv = [G._arrhex(MO._inv(MO._viewport(640.0, 384.0))), G._arrhex(MO._inv(p)), G._arrhex(MO._inv(mv))]
    return {'case': 'bganim', 'state': {'words': words, 'const': const, 'bg': bg, 'gfx': gfx,
                                        'inv': inv},
            'args': {'op': r.choice(('bgdraw', 'bgdraw', 'bgdraw', 'bgmove'))}}


def _screen_state(r, words=None):
    return {'words': words or {}, 'const': _const_bytes(r), 'gfx': _gfx_state(r),
            'gc_colour': r.getrandbits(32)}


def _ri(r, *xs):
    return r.choice(xs)


def gen_fade(r):
    frames = _ri(r, 0, 1, 8, 15, 30, 60, r.randint(-5, 120))
    count = _ri(r, 0, 1, frames, frames // 2, frames + 3, r.randint(-5, 130))
    rec = [_ri(r, 0, 1, 1, 1, 2, 3), _ri(r, 0, 1, 2, 3), _ri(r, 0, 1, 1, 2), _ri(r, 0, 0, 0, 1, 2, 3, 4, -1),
           _ri(r, 0x000000ff, 0xffffffff, 0x00000080, r.getrandbits(32)), count, frames,
           r.getrandbits(32), _ri(r, 0, 0, 1, 2, 3, 4, 7, 8, r.randint(-3, 60))]
    if r.random() < 0.1:                        # the colour fade's edge: alpha exactly 1 / 0
        rec[0], rec[3], rec[4] = 1, 0, (rec[4] & 0xffffff00) | 1
        rec[5], rec[6] = r.choice(((4, 4), (3, 4)))
    st = _screen_state(r)
    c = bytearray.fromhex(st['const'])
    c[SD.C_FLASH_MASK] = _ri(r, 0, 1, 2, 3, 4, 0xff, r.randrange(256))
    st['const'] = c.hex()
    return {'case': 'fade', 'state': st, 'args': {'op': 'fade', 'rec': rec, 'at': _ri(r, SD.FADE_LIVE, SD.FADE_KEPT)}}


def gen_wipe(r):
    frames = _ri(r, 0, 1, 8, 15, 30, 60, r.randint(-5, 120))
    count = _ri(r, 0, 1, frames, frames // 2, frames // 3, r.randint(-5, 130))
    if r.random() < 0.15:                       # ÷ 0: the band at ±inf (the i ≥ 1 test, no wrap)
        frames, count = 0, _ri(r, 1, -1, 2, -7)
    elif r.random() < 0.15:                     # the band's edges: i = 0 / 1, j = 384 / 383
        return {'case': 'wipe', 'state': _screen_state(r),
                'args': {'op': 'wipe', 'kind': 0, 'frames': 1000, 'count': _ri(r, 285, 286, 291, 292),
                         'forward': 1}}
    return {'case': 'wipe', 'state': _screen_state(r),
            'args': {'op': 'wipe', 'kind': _ri(r, 0, 0, 0, 1, 2, 3, -1), 'frames': frames,
                     'count': count, 'forward': _ri(r, 0, 1, 2, 3)}}


def gen_filter(r):
    words = {}
    _w(words, SD.FILTER_KIND, 'i', _ri(r, 0, 1, 1, 2, 2, 3, -1))
    _w(words, SD.FILTER_COLOUR, 'i', _ri(r, 0x000000ff, 0xffffff80, 0x20004080, r.getrandbits(32)))
    _w(words, SD.FILTER_STRENGTH, 'f', _rf(r, 0.0, 0.5, 1.0, 1.25, 2.0, 3.0, -0.5, 0.004,
                                          r.uniform(0, 2), r.uniform(-1, 3)))
    alpha = int(words[f'{SD.FILTER_COLOUR:#x}'][1]) & 0xff
    if alpha and r.random() < 0.2:              # the second pass's edge: (int)(b · A) = 0 / 1
        _w(words, SD.FILTER_STRENGTH, 'f', f32(1.0 + r.choice((0.5, 1.5)) / alpha))
    return {'case': 'filter', 'state': _screen_state(r, words), 'args': {'op': 'filter'}}


def gen_fills(r):
    if r.random() < 0.5:
        a = {'op': 'flash', 'alpha': _ri(r, 0, 1, 128, 255, 256, -1, r.randrange(1 << 16))}
    else:
        a = {'op': 'chipbg', 'x': r.randint(-64, 700), 'y': r.randint(-64, 450), 'colour': r.getrandbits(32)}
    return {'case': 'fills', 'state': _screen_state(r), 'args': a}


def gen_encstate(r):
    words = {}
    for off in range(SD.ENC_KIND, SD.ENC_EXTRA + 4, 4):
        _w(words, off, 'i', _ri(r, 0, 0, 1, 15, 22, r.randint(-5, 60)))
    steps = []
    for _ in range(r.randint(1, 12)):
        k = r.choice(('encset', 'encset2', 'encmove', 'encmove', 'encmove', 'encactive', 'encactive',
                      'encinfo', 'encstart', 'encname'))
        if k in ('encset', 'encset2'):
            steps.append([k, r.randrange(4)])
        elif k == 'encname':
            steps.append([k, _ri(r, 0, 1, 2, 3, 4, -1, 100)])
        else:
            steps.append([k])
    return {'case': 'encstate', 'state': _screen_state(r, words), 'args': {'op': 'encstate', 'steps': steps}}


def efc_state(r):
    """A synthetic effect controller state: ``effect_oracle``'s keyframe record and view, one
    frame, textures for image layers and real MtxAnmCtrls for animation layers.  States whose
    frame draws a circle of fewer than −1 points are drawn again: ``FillCircle`` /
    ``DrawCircle`` then write outside their vertex allocations (undefined — under the oracle's
    allocator the bytes land in the graphics object's env colours)."""
    while True:
        st = _efc_state(r)
        if not _SINE or not _bad_circle(st):
            return st


def _bad_circle(st):
    try:
        ops, _refs = model_efc_ops(st, _SINE[0], matrix=True)
    except Exception:                                   # noqa: BLE001  (unmodelled: kept)
        return False
    return any(op[0] in ('circle', 'circle_fill') and op[-1 if op[0] == 'circle_fill' else 2] < -1 for op in ops)


def _efc_state(r):
    from ffd.effects import keyframe as K
    st0 = EO.kf_state(r)
    d = K.EffectData(bytes.fromhex(st0['record']))
    refs = {}
    for li in range(d.nlayers):
        kind = d.layer(li)[1]
        if r.random() < 0.15:
            continue
        if kind == 1:
            refs[str(li)] = {'tex': GO._tex(r, 0 if r.random() < 0.08 else None)}
        elif kind == 3:
            refs[str(li)] = {'anm': CDO.rand_ctrl(r)}
    st = {'record': st0['record'], 'view': st0['view'], 'base': st0['base'], 'target': st0['target'],
          'caps': st0['caps'], 'frame': r.choice(st0['frames']), 'refs': refs,
          'pos': [_rf(r, 0.0, 0.0, 10.5, -32.0, r.uniform(-300, 300)) for _ in range(3)],
          'flip': r.choice((0, 0, 1, 2, 3)), 'colour': r.choice((0xffffffff, 0x80ff40c0, 0xff0000ff, r.getrandbits(32)))}
    m2d, p2d = MO._matrices_2d(r, (640.0, 384.0))
    st['matrix'] = G._arrhex(MO._matrices_2d(r, (640.0, 384.0))[0]) if r.random() < 0.7 else None
    st['gfx'] = CDO._gfx_state(r, m2d, p2d)
    return st


def rand_objects(r, n=None):
    objs = []
    for _ in range(r.choice((0, 1, 1, 2, 3, 4)) if n is None else n):
        raw = bytearray(r.getrandbits(8) for _ in range(OD.OBJ_SIZE))
        raw[OD.OBJ_SHOWN] = r.choice((0, 1, 1, 1, 2))
        struct.pack_into('<f', raw, OD.OBJ_ROT, _rf(r, 0.0, 0.0, 45.0, -90.0, r.uniform(-360, 360)))
        struct.pack_into('<I', raw, OD.OBJ_TRAILS, r.choice((0, 0, 1, 2, 3, 4, 7, r.getrandbits(32))))
        struct.pack_into('<i', raw, OD.OBJ_COUNTER, r.choice((0, 1, 2, 3, 5, -1, r.randint(-100, 100))))
        objs.append({'raw': raw.hex(), 'ctrl': CDO.rand_ctrl(r)})
    return objs


def gen_objdraw(r):
    m2d, p2d = MO._matrices_2d(r, (640.0, 384.0))
    return {'case': 'objdraw', 'state': {'objs': rand_objects(r), 'gfx': CDO._gfx_state(r, m2d, p2d)},
            'args': {}}


def gen_efcgl(r):
    return {'case': 'efcgl', 'state': efc_state(r), 'args': {}}


# ------------------------------------------------------------- the frame ---
def _frame_world(r):
    if r.random() < 0.75:
        w = CO.rand_world(r)
    else:
        w = MO._world(r)
        w.pal = sorted({t for L in w.layers for t in (L.tile or [])})
        if len(w.layers) > 4:
            w.layers = w.layers[:4]
    CDO._boost(r, w)
    return w


def _w3d(r, words):
    _w(words, FV.SCALE3D, 'f', _rf(r, 1.0, 1.0, 1.125, 0.5, 2.0, r.uniform(0.5, 2)))
    _w(words, FV.MAP_ZOOM, 'i', r.choice((4096, 4096, 4096, 2048, 8192, r.randint(2000, 12000))))
    _w(words, FV.OBLIQUE, 'i', r.choice((0, 30, 45, 60, 20, 90, r.randint(-60, 120))))
    _w(words, FV.FOG_COLOUR, 'i', r.getrandbits(32))


def frame_state(r, fam):
    """A whole field for ``DrawMapField``: chip world and charas (draw-order scene), their
    controllers, the map sheets and primitives, far / BG layer animation, effect controllers,
    effect objects, the screen filter and the view words; the player chara is always in the
    scene."""
    from ffd.field import chips as C
    from ffd.field import draw_order as DO
    w = _frame_world(r)
    n = len(w.layers)
    W, H = max(1, w.w), max(1, w.h)
    view = r.choice((0, 0, 1, 1, 1, 2))
    ids = r.sample(range(64), r.choice((1, 1, 2, 3, 5, 8)))
    charas = {}
    for c in ids:
        ch = DRO._chara(r, c, n, W, H)
        ch.index = c if r.random() < 0.8 else r.randrange(64)
        ch.flags = (ch.flags | r.choice((0, 0, 8, 0x20, 0x28, 8))) & 0xffffffff
        ch.height = r.choice((0, 0, 8, 15, 16, 24, -4, ch.height))
        ch.py = ch.py if ch.py < 0x10000 else ch.cy * 32 + 16
        charas[c] = ch
    player = r.choice(ids)
    n_efc = r.choice((0, 0, 1, 1, 2, 3))
    orders = [r.choice((0, 1, 2, -1, 3, r.randrange(100))) for _ in range(n_efc)]
    scroll = [[r.choice((0, 0, 0, r.randint(-64, 64), r.randint(-1500, 1500))),
               r.choice((0, 0, 0, r.randint(-64, 64), r.randint(-900, 900))),
               r.choice((0, 0, 32, -16, 7, r.randint(-400, 32 * W))),
               r.choice((0, 0, 32, -16, 9, r.randint(-400, 32 * H)))] for _ in range(n + 2)]
    ident = [1.0 if i % 5 == 0 else 0.0 for i in range(16)]
    sc = DO.Scene(w, view, orders, r.choice((-1, 0, 1, 2, n)), scroll,
                  r.choice((0, 0, 0, 2, 1, r.getrandbits(8))),
                  (r.choice((0, 0, r.randint(-8, 8))), r.choice((0, 0, r.randint(-8, 8)))),
                  [r.choice((0, 0, 0, r.getrandbits(32))) for _ in range(6)],
                  (0.0, 0.0), (1.0, 1.0), r.choice((0, 1, 1, 2)), ident, list(ident), charas)
    const = bytearray(w.const) + bytearray(max(0, 0x100 - len(w.const)))
    const[FV.C_FOG_ANGLE] = r.choice((0, 30, 45, 60, 90, 120, 255, r.randrange(256)))
    const[BD.C_FAR_DIV] = r.choice((0, 1, 2, 2, 3, 4, 8, 255))
    const[SD.C_FLASH_MASK] = r.choice((0, 1, 2, 3, 0xff, r.randrange(256)))
    if r.random() < 0.3:
        const[CD.ALPHA_DEN] = r.choice((0, 1, 4, 8, 16, 255))
    w.const = bytes(const)
    words, _c = _far_scene(r)
    words.pop(f'{BD.CAM:#x}', None)
    words.pop(f'{BD.CAM + 4:#x}', None)
    screen = r.choice(((640.0, 384.0),) * 6 + ((320.0, 192.0), (800.0, 480.0), (64.0, 48.0)))
    _w(words, FV.SCREEN, 'f', screen[0])
    _w(words, FV.SCREEN + 4, 'f', screen[1])
    _w(words, FV.SCALE2D, 'f', _rf(r, 1.0, 1.0, 1.0, 2.0, 0.5, 1.5))
    _w(words, FV.LOOK, 'i', r.choice(ids + [r.randrange(64)]))
    _w3d(r, words)
    for off, v in zip(CDO.F_FADE, (_rf(r, 0.0, 16.0, 100.0, 1000.0, 2048.0),
                                   _rf(r, 2048.0, 500.0, 0.0, 64.0),
                                   _rf(r, 0.0, 10.0, 300.0, 1024.0, r.uniform(0, 2000)))):
        _w(words, off, 'f', v)
    bg = None
    if r.random() < 0.5:
        _w(words, BD.BGA_ON, 'i', int(r.random() < 0.9))
        for _ in range(40):
            bg = CDO.rand_ctrl(r)
            if bg.get('rec'):
                break
        bw, bh = r.choice(((640, 384), (256, 128), (64, 64), (320, 192),
                           (r.randint(8, 700), r.randint(8, 500))))
        _w(words, BD.BGA_RECT + 8, 'i', bw)
        _w(words, BD.BGA_RECT + 12, 'i', bh)
        for k in (0, 1):
            _w(words, BD.BGA_OFS + 4 * k, 'i', r.choice((0, 0, 10, -5, r.randint(-3000, 3000))))
    _w(words, SD.FILTER_KIND, 'i', r.choice((0, 0, 0, 1, 2, 3)))
    _w(words, SD.FILTER_COLOUR, 'i', r.choice((0x000000ff, 0xffffff80, r.getrandbits(32))))
    _w(words, SD.FILTER_STRENGTH, 'f', _rf(r, 0.0, 0.5, 1.0, r.uniform(0, 2)))
    far = []
    if words[f'{BD.FAR_ON:#x}'][1] & 0xff:
        far, _na = _far_ctrls(r)
    ctrls, shadows, extra = {}, {}, {}
    for c, ch in charas.items():
        idx = ch.index
        rot = r.random() < 0.2
        if str(idx) not in ctrls:
            ctrls[str(idx)] = CDO.rand_ctrl(r, rot, mode=0 if r.random() < 0.9 else 1)
            sh = CDO.rand_ctrl(r, rot)
            if r.random() < 0.2:
                sh['rec'] = None
            shadows[str(idx)] = sh
        extra[str(c)] = [r.choice((0, 0, 0, 0, 0, 1, 1, -1)),
                         r.choice((0, 1, 2, 3, 4, 8, 255, -3, r.randrange(300)))]
    effects = []
    for _ in orders:
        e = efc_state(r)
        e.pop('gfx'), e.pop('matrix')
        effects.append(e)
    m2d, p2d = MO._matrices_2d(r, (640.0, 384.0))
    gfx = CDO._gfx_state(r, m2d, p2d)
    gfx['dest_h'] = int(gfx['viewport'][1]) if r.random() < 0.85 else r.choice((0, 240, 1000))
    st = {'scene': DO.scene_json(sc),
          'world_extra': {'clear': w.clear, 'frame': w.frame, 'slots': w.slots, 'tinfo': w.tinfo},
          'words': words, 'extra': extra, 'ctrls': ctrls, 'shadows': shadows,
          'tex': [MO._map_tex(r, 0 if r.random() < 0.05 else None) for _ in range(2)],
          'prims': {str(k): [MO._prim_d(r), MO._prim_d(r)] for k in range(n)},
          'far': far, 'bg': bg, 'effects': effects, 'enc': None,
          'objs': rand_objects(r, r.choice((0, 0, 1, 2))), 'player': player, 'gfx': gfx,
          'gc_colour': r.getrandbits(32)}
    return st


def _frame_case(r, fam, make):
    for _ in range(30):
        case = make(r)
        try:
            out = VV.model_vector(case, _SINE[0])
        except ValueError:
            continue
        if out is not None and 'unmodelled' not in out:
            return case
    raise RuntimeError(f'no modelled {fam} case')


def gen_mapfield(r):
    def make(r):
        st = frame_state(r, 'mapfield')
        return {'case': 'mapfield', 'state': st,
                'args': {'op': 'field', 'zoom': _rf(r, 1.0, 1.0, 1.0, 1.5, 0.75, 2.0, r.uniform(0.5, 3))}}
    return _frame_case(r, 'mapfield', make)


def gen_encount(r):
    def make(r):
        st = frame_state(r, 'encount')
        words = st['words']
        T = r.choice((30, 30, 60, 16, 1, 7, r.randint(1, 120)))
        t = r.choice((0, 1, T // 2, T - 1, T, r.randint(0, T + 5)))
        fs = r.choice((0, 0, T // 2, T - 4, T, t, t - 1, r.randint(-5, T)))
        flags = r.choice((0, 2, 8, 10, 3, 11, 0xf, 1, 9, 5, r.getrandbits(8)))
        for off, v in ((SD.ENC_COUNT, t), (SD.ENC_TIME, T), (SD.ENC_FADE, fs), (SD.ENC_FLAGS, flags)):
            _w(words, off, 'i', v)
        rec = [r.choice((0, 1, 1, 2, 3)), r.choice((0, 1, 2)), r.choice((0, 1, 1, 2)), r.choice((0, 0, 1, 2, -1)),
               r.choice((0x000000ff, 0xffffffff, r.getrandbits(32))), r.randint(0, 30), r.choice((0, 15, 30)),
               r.getrandbits(32), r.choice((0, 0, 1, 2, 7))]
        for k, v in enumerate(rec):
            _w(words, SD.FADE_LIVE + 4 * k, 'i', v)
        if r.random() < 0.6:
            e = efc_state(r)
            e.pop('gfx'), e.pop('matrix')
            st['enc'] = e
        pl = st['scene']['charas'][str(st['player'])]
        if r.random() < 0.6:
            pl[0] |= 0xc00                          # flags: shown
        op = r.choice(('enc', 'enc', 'enc', 'enc1', 'create'))
        a = {'op': op}
        if op == 'create':                          # ClearView's colour
            st['gfx']['clear'] = r.choice((0, 0xffffffff, r.getrandbits(32)))
        if op == 'enc':
            a.update(t=r.choice((t, t, r.randint(-2, 70))), T=r.choice((T, T, T, 0)),
                     flags=r.choice((flags, flags, 2, 10, 8, 0, 1, 9)), fade_start=fs)
        return {'case': 'encount', 'state': st, 'args': a}
    return _frame_case(r, 'encount', make)


def gen_scene(r):
    """SceneDraw (via FieldSceneDraw) / DrawMainProcess / DrawModeMain / DrawModeBattlePause
    over the scene words, with the children recorded and the predicates answered."""
    words = {}
    hi = r.choice((0x1, 0x1, 0x2, 0x2, 0x3, 0x3, 0x3, 0x4, 0x4, 0x4, 0x5, 0x5, 0x6, 0x7, 0xf, 0x10,
                   0x11, 0, 0xffff, r.randrange(0x20)))
    lo = r.choice((0, 0, 1, 2, 3, r.randrange(0x10000)))
    mode = (hi << 16 | lo) & 0xffffffff
    _w(words, 0xc18, 'i', mode)
    _w(words, 0xc20, 'i', r.choice((mode, mode, mode ^ 0x10000, mode ^ 5, r.getrandbits(32))))
    _w(words, 0xc38, 'i', r.choice((0, 0, 1, 2, 2, 3, -1)))
    _w(words, 0xc3c, 'i', r.choice((0, 1, 3, 6, 7, 8, 12, -2, r.randint(-100, 100))))
    on = r.random() < 0.4
    _w(words, 0xc40, 'i', int(on) | (r.getrandbits(8) << 8 if r.random() < 0.2 else 0))
    T = r.choice((0, 1, 16, 30, 60, r.randint(-5, 100)))
    _w(words, 0xc48, 'i', T)
    _w(words, 0xc44, 'i', r.choice((0, 1, T // 2, T, T + 3, r.randint(-5, 100))))
    _w(words, 0xe46c, 'i', r.choice((0, 0, 0, 1, -1, 5)))
    for base in (SD.FADE_LIVE, SD.FADE_KEPT):
        frames = r.choice((0, 15, 30, r.randint(1, 60)))
        rec = [r.choice((0, 0, 1, 1, 2, 3)), r.choice((0, 1, 2)), r.choice((0, 1, 1, 2)),
               r.choice((0, 0, 1, 2, 4)), r.choice((0x000000ff, 0xffffffff, r.getrandbits(32))),
               r.randint(0, frames + 2), frames, r.getrandbits(32), r.choice((0, 0, 1, 2, 7))]
        for k, v in enumerate(rec):
            _w(words, base + 4 * k, 'i', v)
    for off in (SD.ENC_COUNT, SD.ENC_TIME, SD.ENC_FADE, SD.ENC_FLAGS):
        _w(words, off, 'i', r.choice((0, 1, 15, 30, r.randint(-5, 60))))
    for off, v in ((FV.SCREEN, 1.0), (FV.SCREEN + 4, 2.0), (FV.SCALE2D, 3.0), (FV.SCALE3D, 4.0)):
        _w(words, off, 'f', v)                      # overwritten by SceneDraw
    W, H = r.choice(((640, 384), (640, 384), (1280, 768), (1920, 1080), (854, 480), (2400, 1080),
                     (800, 1280), (r.randint(100, 3000), r.randint(100, 3000))))
    scale = [f32(W / 640.0), f32(H / 384.0)]          # App::setScreenRatio: the screen / 640 x 384
    ratio = r.choice((min(scale), min(scale), min(scale), max(scale), 0.0, _rf(r, 1.0, r.uniform(0.25, 4))))
    answers = {name: r.random() < 0.5 for name in SCENE_CALLS.values() if name.startswith(('Is', 'Check'))}
    st = {'words': words, 'const': _const_bytes(r), 'gfx': _gfx_state(r), 'world': r.random() < 0.9,
          'scale': scale, 'ratio': ratio, 'answers': answers,
          'gc_colour': r.getrandbits(32)}
    c = bytearray.fromhex(st['const'])
    c[SD.C_FLASH_MASK] = r.choice((0, 1, 2, 3, 0xff, r.randrange(256)))
    st['const'] = c.hex()
    op = r.choice(('scene', 'scene', 'scene', 'scene', 'main', 'modemain', 'pause'))
    if op == 'pause' and r.random() < 0.6:          # DrawModeBattlePause's own modes
        _w(words, 0xc18, 'i', 0x40000 + r.choice((0, 1, 2, 2, 3)))
    if op == 'scene' and r.random() < 0.12:         # the dim's black screen
        _w(words, 0xc18, 'i', 0x30000 | lo)
        _w(words, 0xc38, 'i', 1)
    elif op in ('scene', 'main') and r.random() < 0.2:      # the dim's darkening / brightening
        _w(words, 0xc18, 'i', 0x30000 | lo)
        _w(words, 0xc38, 'i', r.choice((0, 2, 3)))
        _w(words, 0xc3c, 'i', r.randint(-1, 8))
    if r.random() < 0.1:                            # the blackout's edge: alpha 1 / 0
        _w(words, 0xc40, 'i', 1)
        _w(words, 0xc48, 'i', 255)
        _w(words, 0xc44, 'i', r.choice((254, 255)))
    return {'case': 'scene', 'state': st, 'args': {'op': op}}


GEN = {'mat44': gen_mat44, 'upvec': gen_upvec, 'view3d': gen_view3d, 'fogs': gen_fogs, 'far': gen_far,
       'farmove': gen_farmove, 'bganim': gen_bganim, 'fade': gen_fade, 'wipe': gen_wipe,
       'filter': gen_filter, 'fills': gen_fills, 'encstate': gen_encstate, 'efcgl': gen_efcgl,
       'objdraw': gen_objdraw, 'mapfield': gen_mapfield, 'encount': gen_encount,
       'scene': gen_scene}
EXPORT_N = {'mat44': 120, 'upvec': 80, 'view3d': 120, 'fogs': 60, 'far': 120, 'farmove': 100, 'bganim': 100,
            'fade': 120, 'wipe': 100, 'filter': 100, 'fills': 40, 'encstate': 60, 'efcgl': 200, 'objdraw': 100,
            'mapfield': 60, 'encount': 40, 'scene': 200}


model_case = VV.model_vector
_needs_sine = VV.needs_sine


def run(o, case):
    return arm_case(o, case), model_case(case, o.sine)


def _diff_keys(got, exp):
    if exp is None:
        return {'model': None}
    out = {}
    for k in set(got) | set(exp):
        g, e = got.get(k), exp.get(k)
        if g == e:
            continue
        if k == 'gl' and isinstance(g, list) and isinstance(e, list):
            i = next((j for j in range(min(len(g), len(e))) if g[j] != e[j]), min(len(g), len(e)))
            out[k] = (i, str(g[i:i + 2])[:900], str(e[i:i + 2])[:900], len(g), len(e))
        elif isinstance(g, dict) and isinstance(e, dict):
            out[k] = {kk: (g.get(kk), e.get(kk)) for kk in set(g) | set(e) if g.get(kk) != e.get(kk)}
        else:
            out[k] = (str(g)[:900], str(e)[:900])
    return out


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(GEN)
    total = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        bad, first = 0, None
        for _ in range(a.n):
            case = GEN[fam](r)
            try:
                got, exp = run(o, case)
            except Exception:                            # noqa: BLE001
                import traceback
                got, exp = {'error': traceback.format_exc()[-1500:]}, {}
            if got != exp:
                bad += 1
                if first is None:
                    first = (str(case['args'])[:600], _diff_keys(got, exp))
        total += bad
        print(f'{fam:8s} {a.n - bad:5d}/{a.n} match', flush=True)
        if first:
            print('   first:', str(first)[:5000])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': SCHEMA,
           'about': 'Synthetic FieldClass words, field_constant bytes and graphics states + what '
                    'the ORIGINAL FFD Android field view / backdrop / screen-effect routines do '
                    '(libjniproxy.so arm64 under Unicorn, tools/fieldview_oracle.py): GL calls, '
                    'graphics state, FieldClass outputs; an output over 16000 JSON characters (a '
                    "whole frame's GL list, its primitives) is stored as {\"sha256\", \"n\"} of its "
                    'canonical JSON. No game data; vectors marked '
                    '"sine" need the sine table of your libjniproxy.so (ELF 0x317480). Replay: '
                    'ffd.field.view_vectors.replay, tests/test_field_view.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in GEN:
        r = random.Random(f'{a.seed}:{fam}')
        for _ in range(EXPORT_N[fam]):
            case = GEN[fam](r)
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {_diff_keys(got, exp)}')
            got.pop('null')
            case['sine'] = _needs_sine(case)
            case['expect'] = VV.compact(got)
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff', help='random cases, ARM vs model')
    d.add_argument('--n', type=int, default=200)
    d.add_argument('--family', default='')
    d.add_argument('--seed', default='20261020')
    e = sub.add_parser('export-vectors', help='write the conformance fixture')
    e.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'field_view_vectors.json'))
    e.add_argument('--seed', default='20261020')
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools + capstone (pip install unicorn pyelftools capstone)')
    o = FieldViewOracle(a.so)
    _SINE.append(o.sine)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
