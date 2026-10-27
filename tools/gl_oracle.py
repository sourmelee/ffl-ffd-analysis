#!/usr/bin/env python3
"""gl_oracle.py — the ORIGINAL ``MtxGraphics3D`` under emulation with every OpenGL ES call
logged, diffed against ``ffd/images/graphics3d.py``.

A case is a *program*: an initial ``MtxGraphics3D`` state (both matrices, the matrix mode, the
push stack, cached env / blend modes, the colour register, the line-width scale, the env colour
mode and colours), synthetic textures, and a list of routine calls.  The routines run natively
(with ``matrix44``, ``CalcFlipMatrix``, ``Sin`` / ``Cos``, ``color4f``, ``MATH_MINF`` /
``MATH_MAXF``, ``MtxTexture::Bind``); every ``gl*`` import is a stub that records its arguments,
reads the matrices / colours it is handed, and at ``glDrawArrays`` dumps every enabled client
array (a GL shadow tracks the client states and pointers).  ``_MALLOC`` / ``_FREE`` are
implemented.

* ``matrix`` — mode, identity, load / set / mul, push / pop (past the 8 slots too), translate,
  scale, rotate (any axis), flip, ortho, ``Set2DModeMatrix``, ``SetTransposeMatrix``;
* ``state`` — blend / alpha / depth / texture enables, env mode / colour, polygon / material
  colour, line width, ``BindTexture`` with and without colour in env colour modes 0 / 1 / 2;
* ``image`` — ``DrawImageEx`` / ``DrawImage``: orientations 0..9, anchors, textures without a
  name, mixed with matrix ops;
* ``shape`` — lines (4 forms), triangle, point, filled / outlined / coloured rectangles,
  circles (outline, fan, coloured fan), ellipses;
* ``anmgl`` — ``MtxAnmData::Draw`` (synthetic ``btlanm_sp`` records) with the graphics routines
  native: the animation model (``ffd.effects.anime``) feeding this one, end to end;
* ``camera`` — ``Perspective`` (``matrix44::Perspective`` through the sine table), ``LookAt``
  (zero view directions too), the fog routines (``SetFogEnable`` / ``SetFogLinear`` /
  ``SetFogExp`` / ``SetFogExp2`` / ``SetFogColor``) mixed with matrix ops.

The final state (matrices, mode, depth, the used stack slots, env / blend caches, bound name,
alpha-test byte) is compared too.  No game data: every table is synthetic; the sine table is
read from your ``libjniproxy.so``.

    python tools/gl_oracle.py diff [--n N] [--family F]
    python tools/gl_oracle.py export-vectors [--out FILE]
    python tools/gl_oracle.py retail --file btlanm_sp.dat     # every retail animation; diff only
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

from arm_harness import DEFAULT_SO, HAVE_DEPS, STACK, STACK_SZ  # noqa: E402
from ffd.effects.keyframe import SineTable, f32  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402

G3 = '_ZN13MtxGraphics3D'
OPS = {   # op: (symbol, argument kinds) — i int, f float, m matrix (16 f, by pointer),
    #       v vector3 (by pointer), c color4f (by pointer), t texture
    'mode': ('13SetMatrixModeEi', 'i'),
    'identity': ('12LoadIdentiryEv', ''),
    'load': ('10LoadMatrixER8matrix44', 'm'),
    'set': ('9SetMatrixER8matrix44', 'm'),
    'mul': ('3MulER8matrix44', 'm'),
    'push': ('10PushMatrixEv', ''),
    'pop': ('9PopMatrixEv', ''),
    'translate': ('9TranslateEfff', 'fff'),
    'scale': ('5ScaleEffff', 'ffff'),
    'rotate': ('9RotateRadERK7vector3f', 'vf'),
    'flip': ('4FlipEi', 'i'),
    'ortho': ('5OrthoEffffff', 'ffffff'),
    '2d': ('15Set2DModeMatrixEff', 'ff'),
    'transpose': ('18SetTransposeMatrixEfffR8matrix44', 'fffm'),
    'blend': ('12SetBlendModeEi', 'i'),
    'alphatest': ('12SetAlphaTestEb', 'i'),
    'depthtest': ('12SetDepthTestEb', 'i'),
    'texenable': ('16SetTextureEnableEb', 'i'),
    'envmode': ('17SetTextureEnvModeEN10MtxTexture16TEXTURE_ENV_MODEE', 'i'),
    'envcolor': ('18SetTextureEnvColorER7color4f', 'c'),
    'envcolorf': ('18SetTextureEnvColorEffff', 'ffff'),
    'resetbind': ('16ResetBindTextureEv', ''),
    'polycolor': ('15SetPolygonColorER7color4f', 'c'),
    'polycolorf': ('15SetPolygonColorEffff', 'ffff'),
    'material': ('16SetMaterialColorEv', ''),
    'linewidth': ('12SetLineWidthEf', 'f'),
    'bind': ('11BindTextureER10MtxTexture', 't'),
    'bindc': ('11BindTextureER10MtxTextureR7color4f', 'tc'),
    'image': ('11DrawImageExER10MtxTextureffffffffiii', 'tffffffffiii'),
    'imagea': ('9DrawImageER10MtxTextureffffffffii', 'tffffffffii'),
    'line': ('8DrawLineEiiii', 'iiii'),
    'linef': ('8DrawLineEffffff', 'ffffff'),
    'linev': ('8DrawLineER7vector3S1_', 'vv'),
    'linec': ('8DrawLineER7vector3S1_ii', 'vvii'),
    'tri': ('12FillTriangleER7vector3S1_S1_', 'vvv'),
    'point': ('9DrawPointEfff', 'fff'),
    'fillrect': ('8FillRectEiiii', 'iiii'),
    'fillrectc': ('8FillRectEiiiiiiii', 'iiiiiiii'),
    'rect': ('8DrawRectEiiii', 'iiii'),
    'circle': ('10DrawCircleEiifi', 'iifi'),
    'fillcircle': ('10FillCircleEiifi', 'iifi'),
    'fillcirclec': ('10FillCircleEiifiii', 'iifiii'),
    'ellipse': ('11FillEllipseEiifiiiiii', 'iifiiiiii'),
    'ellipse7': ('11FillEllipseEiifiiii', 'iifiiii'),
    'persp': ('11PerspectiveEffff', 'ffff'),
    'lookat': ('6LookAtERK7vector3S2_S2_', 'vvv'),
    'fogon': ('12SetFogEnableEb', 'i'),
    'foglinear': ('12SetFogLinearEff', 'ff'),
    'fogexp': ('9SetFogExpEf', 'f'),
    'fogexp2': ('10SetFogExp2Ef', 'f'),
    'fogcolor': ('11SetFogColorEffff', 'ffff'),
}
NATIVE = tuple(G3 + s for s, _k in OPS.values()) + (
    '_ZN8matrix448IdentityEv', '_ZN8matrix444CopyERS_', '_ZN8matrix443MulERS_',
    '_ZN8matrix449TranslateEfff', '_ZN8matrix445ScaleEffff', '_ZN8matrix449RotateRadERK7vector3f',
    '_ZN8matrix445OrthoEffffff', '_ZN8matrix449TransposeEv', '_Z14CalcFlipMatrixi', '_Z3Sinf',
    '_Z3Cosf', '_ZN7color4f8FromRGBAEi', '_ZN7color4f3AddERKS_', '_ZN7color4f6ToRGBAEv',
    '_Z9MATH_MINFff', '_Z9MATH_MAXFff', '_ZN10MtxTexture4BindEv', '_Z8MATH_MINii',
    '_Z8MATH_MAXii', '_ZN8matrix4411PerspectiveEffff',
    '_ZN8matrix446LookAtERK7vector3S2_S2_')
GFX_SIZE = 0x600
F_MODE, F_M0, F_M1, F_DEPTH, F_STACK = 0x18, 0x1c, 0x5c, 0x9c, 0xa0
F_ENV, F_BLEND, F_COLOUR, F_LINE, F_BOUND = 0x4a0, 0x4a4, 0x4ac, 0x5b0, 0x568
F_ECM, F_EC, F_AC, F_ALPHA = 0x5bc, 0x5c0, 0x5d0, 0x5e0
F_CLEAR = 0x4a8                                    # ClearView's colour (RGBA)
SP0 = STACK + STACK_SZ - 0x1000
ARRAYS = {G.GL_VERTEX_ARRAY: 'v', G.GL_COLOR_ARRAY: 'c', G.GL_TEXTURE_COORD_ARRAY: 't',
          G.GL_NORMAL_ARRAY: 'n'}

if HAVE_DEPS:
    from unicorn.arm64_const import (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2,
                                     UC_ARM64_REG_S3, UC_ARM64_REG_S4, UC_ARM64_REG_S5,
                                     UC_ARM64_REG_S6, UC_ARM64_REG_S7)
    from arm_harness import ArmHarness  # noqa: E402
    import anm_oracle as AO  # noqa: E402
    SREGS = (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2, UC_ARM64_REG_S3,
             UC_ARM64_REG_S4, UC_ARM64_REG_S5, UC_ARM64_REG_S6, UC_ARM64_REG_S7)

    class GLOracle(ArmHarness):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path, native=NATIVE + AO.NATIVE, null_guard=True)
            self.arg_count = 8
            with open(so_path, 'rb') as fh:
                self.sine = SineTable.from_so(fh.read())

        def is_native(self, name):
            return name in self.native

        def sbits(self, k):
            return self.uc.reg_read(SREGS[k]) & 0xffffffff

        def set_floats(self, vals):
            for reg, v in zip(SREGS, vals):
                self.uc.reg_write(reg, struct.unpack('<I', struct.pack('<f', v))[0])
else:                                                   # pragma: no cover
    GLOracle = None


# ------------------------------------------------------------------ harness side ---
def _hx(bits):
    return struct.pack('<I', bits).hex()


def _gl_stubs(o):
    """Every gl* import → a recorder (with the GL shadow for the client arrays)."""
    o.gl = []
    o.client, o.ptr = {}, {}
    log = o.gl

    def mk(name):
        def f(a):
            if name in ('glMatrixMode', 'glEnable', 'glDisable', 'glClear'):
                log.append([name, a[0] & 0xffffffff])
            elif name == 'glLoadMatrixf':
                log.append([name, o.read(a[0], 64).hex()])
            elif name in ('glPushMatrix', 'glPopMatrix'):
                log.append([name])
            elif name == 'glBlendFunc':
                log.append([name, a[0] & 0xffffffff, a[1] & 0xffffffff])
            elif name == 'glAlphaFunc':
                log.append([name, a[0] & 0xffffffff, _hx(o.sbits(0))])
            elif name == 'glTexEnvi':
                log.append([name, a[0] & 0xffffffff, a[1] & 0xffffffff, o.s32(a[2])])
            elif name == 'glTexEnvfv':
                log.append([name, a[0] & 0xffffffff, a[1] & 0xffffffff, o.read(a[2], 16).hex()])
            elif name == 'glColor4f':
                log.append([name, ''.join(_hx(o.sbits(k)) for k in range(4))])
            elif name == 'glBindTexture':
                log.append([name, a[0] & 0xffffffff, o.s32(a[1])])
            elif name == 'glLineWidth':
                log.append([name, _hx(o.sbits(0))])
            elif name == 'glFlush':
                log.append([name])
            elif name == 'glClearColor':
                log.append([name, ''.join(_hx(o.sbits(k)) for k in range(4))])
            elif name == 'glFogf':
                log.append([name, a[0] & 0xffffffff, _hx(o.sbits(0))])
            elif name == 'glFogfv':
                log.append([name, a[0] & 0xffffffff, o.read(a[1], 16).hex()])
            elif name in ('glEnableClientState', 'glDisableClientState'):
                o.client[a[0] & 0xffffffff] = name == 'glEnableClientState'
                log.append([name, a[0] & 0xffffffff])
            elif name in ('glVertexPointer', 'glColorPointer', 'glTexCoordPointer'):
                cap = {'glVertexPointer': G.GL_VERTEX_ARRAY, 'glColorPointer': G.GL_COLOR_ARRAY,
                       'glTexCoordPointer': G.GL_TEXTURE_COORD_ARRAY}[name]
                o.ptr[cap] = (o.s32(a[0]), a[1] & 0xffffffff, a[3])
                log.append([name, o.s32(a[0]), a[1] & 0xffffffff, o.s32(a[2])])
            elif name == 'glNormalPointer':
                o.ptr[G.GL_NORMAL_ARRAY] = (3, a[0] & 0xffffffff, a[2])
                log.append([name, a[0] & 0xffffffff, o.s32(a[1])])
            elif name == 'glDrawArrays':
                count = o.s32(a[2])
                arrays = {}
                for cap, key in ARRAYS.items():
                    if not o.client.get(cap):
                        continue
                    p = o.ptr.get(cap)
                    if p is None:
                        arrays[key] = None
                        continue
                    size, typ, ptr = p
                    n = max(0, count) * size * (1 if typ == G.GL_UNSIGNED_BYTE else 4)
                    arrays[key] = o.read(ptr, n).hex() if n else ''
                log.append([name, o.s32(a[0]), o.s32(a[1]), count, arrays])
            else:
                log.append([name] + [a[k] & 0xffffffff for k in range(3)])
            return 0
        return f
    for sym in o.imports:
        if sym.startswith('gl'):
            o.retval[sym] = mk(sym)

    def malloc(a):
        n = o.s32(a[0])
        return o.alloc(max(16, n + 16))
    o.retval['_Z7_MALLOCi'] = malloc
    o.retval['_Z5_FREEPv'] = lambda a: 0


def _write_floats(o, addr, vals):
    o.write(addr, struct.pack(f'<{len(vals)}f', *vals))


def install_gfx(o, st):
    """A zeroed MtxGraphics3D with the case's fields written in."""
    g = o.alloc(GFX_SIZE)
    o.w32(g + F_MODE, st['mode'])
    _write_floats(o, g + F_M0, G._unarr(st['m0']))
    _write_floats(o, g + F_M1, G._unarr(st['m1']))
    o.w32(g + F_DEPTH, st['depth'])
    for k, (a, b) in enumerate(st.get('stack', [])):
        _write_floats(o, g + F_STACK + 0x80 * k, G._unarr(a))
        _write_floats(o, g + F_STACK + 0x80 * k + 0x40, G._unarr(b))
    o.w32(g + F_ENV, st['env']); o.w32(g + F_BLEND, st['blend'])
    o.w32(g + F_COLOUR, st['colour']); _write_floats(o, g + F_LINE, [st['line']])
    o.w32(g + F_BOUND, st.get('bound', 0)); o.w32(g + F_ECM, st['ecm'])
    _write_floats(o, g + F_EC, G._unarr(st['ec'])); _write_floats(o, g + F_AC, G._unarr(st['ac']))
    o.w8(g + F_ALPHA, st.get('alpha_test', 0))
    o.w32(g + F_CLEAR, st.get('clear', 0))
    return g


def install_tex(o, d):
    if d is None:
        return 0
    t = o.alloc(0x80)
    o.w32(t + 4, d['name']); o.w32(t + 0x14, d['env'])
    o.write(t + 0x18, bytes.fromhex(d['mul'])); o.write(t + 0x28, bytes.fromhex(d['add']))
    o.w32(t + 0x40, d['pw']); o.w32(t + 0x44, d['ph'])
    return t


def snapshot(o, g):
    depth = o.r32(g + F_DEPTH, True)
    return {'mode': o.r32(g + F_MODE, True), 'm0': o.read(g + F_M0, 64).hex(),
            'm1': o.read(g + F_M1, 64).hex(), 'depth': depth,
            'stack': [[o.read(g + F_STACK + 0x80 * k, 64).hex(),
                       o.read(g + F_STACK + 0x80 * k + 0x40, 64).hex()]
                      for k in range(max(0, min(depth, G.N_STACK)))],
            'env': o.r32(g + F_ENV, True), 'blend': o.r32(g + F_BLEND, True),
            'bound': o.r32(g + F_BOUND, True), 'alpha_test': o.r8(g + F_ALPHA)}


def _run_op(o, g, texs, op):
    name, args = op[0], op[1:]
    if name == 'colour':                                 # direct writes, not routines
        o.w32(g + F_COLOUR, args[0])
        return
    if name == 'ecm':
        o.w32(g + F_ECM, args[0])
        _write_floats(o, g + F_EC, args[1:5])
        _write_floats(o, g + F_AC, args[5:9])
        return
    sym, kinds = OPS[name]
    ints, floats = [g], []
    k = 0
    for kind in kinds:
        if kind == 'i':
            ints.append(args[k] & 0xffffffff); k += 1
        elif kind == 'f':
            floats.append(args[k]); k += 1
        elif kind == 't':
            ints.append(texs[args[k]]); k += 1
        elif kind in 'mvc':
            n = {'m': 16, 'v': 3, 'c': 4}[kind]
            p = o.alloc(4 * n + 16)
            _write_floats(o, p, args[k:k + n])
            ints.append(p); k += n
    o.set_floats(floats + [0.0] * (8 - len(floats)))
    for j, v in enumerate(ints[8:]):                      # arguments past x7
        o.w64(SP0 + 8 * j, v)
    o.call(G3 + sym, *ints[:8], max_ins=20_000_000)


def arm_case(o, case):
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    _gl_stubs(o)
    st = case['state']
    if case['case'] == 'anmgl':
        return _arm_anmgl(o, case)
    g = install_gfx(o, st)
    texs = [install_tex(o, d) for d in st.get('tex', [])]
    for op in case['args']['ops']:
        _run_op(o, g, texs, op)
    return {'gl': o.gl, 'state': snapshot(o, g), 'null': len(o.null_hits)}


def _arm_anmgl(o, case):
    st, a = case['state'], case['args']
    g = install_gfx(o, st)
    p, pad = AO._record(o, st['rec'], st.get('pad', 0))
    d = o.alloc(0x50)
    o.call(AO.SYM['SetData'], d, p, pad)
    o.w8(d + 0x14, int(st.get('half', 0)))
    arr = o.alloc(8 * max(1, len(st['tex'])) + 8)
    for i, t in enumerate(st['tex']):
        o.w64(arr + 8 * i, install_tex(o, t))
    pos = o.alloc(16)
    _write_floats(o, pos, a['pos'])
    o.call(AO.SYM['Draw'], d, g, arr, a['anim'], a['frame'], pos, a['flip'],
           a['colour'] & 0xffffffff, max_ins=50_000_000)
    return {'gl': o.gl, 'state': snapshot(o, g), 'null': len(o.null_hits)}


def model_case(case, sine):
    out = G.model_vector(case, sine)
    return None if out is None else out | {'null': 0}


# ------------------------------------------------------------------ generators ---
def _f(r, *xs):
    return f32(r.choice(xs))


def _rf(r):
    """A binary32 with a varied exponent and a full mantissa."""
    return f32(r.choice((1, -1)) * r.uniform(1, 2) * 2.0 ** r.randint(-8, 8))


def _mat(r):
    kind = r.choice(('ident', 'affine', 'affine', 'random', 'ortho'))
    m = G.identity()
    if kind == 'random':
        return [_rf(r) for _ in range(16)]
    if kind == 'ortho':
        return G.mat_ortho(0.0, _f(r, 640.0, 320.0, 480.0), _f(r, 384.0, 240.0), 0.0, 0.0, 1024.0)
    if kind == 'affine':
        for i in (0, 1, 4, 5):
            m[i] = _f(r, 1.0, 0.0, -1.0, 0.5, 2.0, _rf(r))
        for i in (12, 13, 14):
            m[i] = _f(r, 0.0, 320.0, -192.0, 12.5, _rf(r) * 16)
    return m


def _col(r):
    return [_f(r, 1.0, 0.0, 0.5, 0.25, 0.75, r.random()) for _ in range(4)]


def _tex(r, name=None):
    return G.Tex(name if name is not None else r.choice((1, 2, 7, 38, 0x10, 0x21)),
                 r.choice((G.GL_MODULATE, G.GL_MODULATE, 0x1e01, G.GL_BLEND, 0x2101)),
                 _col(r) if r.random() < 0.3 else (1.0, 1.0, 1.0, 1.0),
                 _col(r) if r.random() < 0.3 else (0.0, 0.0, 0.0, 1.0),
                 r.choice((32, 64, 128, 256, 512, 1024, 2, 100, 0)),
                 r.choice((32, 64, 128, 256, 512, 1024, 2, 60, 0))).as_dict()


def _state(r, n_tex=3):
    depth = r.choice((0, 0, 0, 1, 2, 7, 8, 9))
    st = {'mode': r.choice((0, 0, 1)), 'm0': G._arrhex(_mat(r)), 'm1': G._arrhex(_mat(r)),
          'depth': depth,
          'stack': [[G._arrhex(_mat(r)), G._arrhex(_mat(r))] for _ in range(G.N_STACK)],
          'env': r.choice((-1, G.GL_MODULATE, G.GL_BLEND, 0x1e01, 0)),
          'blend': r.choice((0, 1, 2, 3, -1, 7)),
          'colour': r.choice((0xffffffff, 0x80402010, r.getrandbits(32), 0xff0000ff)),
          'line': _f(r, 1.0, 2.0, 1.5, 0.0, 3.25),
          'ecm': r.choice((0, 0, 0, 1, 2, 3)), 'ec': G._arrhex(_col(r)), 'ac': G._arrhex(_col(r)),
          'bound': r.choice((0, 7)), 'alpha_test': r.choice((0, 1)),
          'tex': [_tex(r, 0 if r.random() < 0.15 else None) for _ in range(n_tex)]}
    return st


def _op_matrix(r):
    k = r.choice(('mode', 'identity', 'load', 'set', 'mul', 'push', 'push', 'pop', 'pop',
                  'translate', 'translate', 'scale', 'scale', 'rotate', 'rotate', 'flip', 'flip',
                  'ortho', '2d', 'transpose'))
    if k == 'mode':
        return [k, r.choice((0, 1))]
    if k in ('load', 'set', 'mul'):
        return [k] + _mat(r)
    if k == 'translate':
        return [k] + [_f(r, 0.0, 0.0, 1.0, -320.0, 0.5, _rf(r)) for _ in range(3)]
    if k == 'scale':
        return [k] + [_f(r, 1.0, 1.0, -1.0, 2.0, 0.5, _rf(r)) for _ in range(3)] + \
            [_f(r, 1.0, 1.0, 0.5)]
    if k == 'rotate':
        axis = r.choice(([0.0, 0.0, 1.0], [0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 0.0, 0.0],
                         [0.0, 0.0, -2.0], [_rf(r) for _ in range(3)]))
        a = _f(r, 0.0, 1.5707964, 3.1415927, -0.7853982, 0.017453292, r.uniform(-20, 20),
               r.uniform(-1, 1))
        return [k] + axis + [a]
    if k == 'flip':
        return [k, r.choice((0, 1, 2, 3, 4, 5, 6, 7, 8, -1))]
    if k == 'ortho':                         # never degenerate: l ≠ r, b ≠ t, n ≠ f
        v = []
        for _ in range(3):
            a = _f(r, 0.0, 640.0, 384.0, -1.0, 1.0, 1024.0, _rf(r))
            b = _f(r, 0.0, 640.0, 384.0, -1.0, 1.0, 1024.0, _rf(r))
            v += [a, b if b != a else f32(a + 1.0)]
        return [k] + v
    if k == '2d':
        return [k, _f(r, 640.0, 320.0, 1280.0, f32(abs(_rf(r)) * 64)),
                _f(r, 384.0, 240.0, f32(-abs(_rf(r)) * 64))]
    if k == 'transpose':
        return [k] + [_f(r, 0.0, 10.0, -3.5, _rf(r)) for _ in range(3)] + _mat(r)
    return [k]


def _op_state(r, nt):
    k = r.choice(('blend', 'blend', 'alphatest', 'depthtest', 'texenable', 'envmode',
                  'envcolor', 'envcolorf', 'resetbind', 'polycolor', 'polycolorf', 'material',
                  'linewidth', 'bind', 'bindc', 'bindc', 'bindc', 'ecm', 'colour'))
    if k == 'blend':
        return [k, r.choice((0, 1, 2, 3, 4, 5, 6, 7, 8, -1, 1))]
    if k in ('alphatest', 'depthtest', 'texenable'):
        return [k, r.choice((0, 1, 2, 3))]
    if k == 'envmode':
        return [k, r.choice((G.GL_MODULATE, G.GL_BLEND, 0x1e01, 0x2101))]
    if k in ('envcolor', 'envcolorf', 'polycolor', 'polycolorf'):
        return [k] + _col(r)
    if k == 'linewidth':
        return [k, _f(r, 1.0, 0.5, 2.0, 1.0000001, 3.5, 0.0)]
    if k == 'bind':
        return [k, r.randrange(nt)]
    if k == 'bindc':
        return [k, r.randrange(nt)] + _col(r)
    if k == 'ecm':
        return [k, r.choice((0, 1, 2, 3)), *_col(r), *_col(r)]
    if k == 'colour':
        return [k, r.getrandbits(32)]
    return [k]


def _op_image(r, nt):
    k = r.choice(('image', 'image', 'image', 'imagea'))
    w = _f(r, 32.0, 48.0, 16.0, 7.0, 13.5, -8.0, 0.0, r.uniform(0, 300))
    h = _f(r, 32.0, 48.0, 16.0, 9.0, 5.5, -3.0, r.uniform(0, 300))
    xs = [_f(r, 0.0, -0.0, -16.0, 160.0, 0.5, r.uniform(-640, 640)),
          _f(r, 0.0, -0.0, -24.0, 96.0, r.uniform(-400, 400)), w, h,
          _f(r, 0.0, 32.0, 0.5, 63.75, r.uniform(0, 512)), _f(r, 0.0, 16.0, 0.5, r.uniform(0, 512)),
          _f(r, w, w, 31.0, -1.0), _f(r, h, h, 47.0, r.uniform(-4, 64))]
    orient = r.choice((0, 1, 2, 3, 4, 5, 6, 7, 0, 0, 8, 9))
    if k == 'image':
        return [k, r.randrange(nt)] + xs + [orient, r.choice((-1, 0x80ff40c0, r.getrandbits(32))),
                                             r.choice((9, 9, 0, 2, 4, 0x10, 0x20, 0x12, 0x24, 6,
                                                       0x30, r.getrandbits(8)))]
    return [k, r.randrange(nt)] + xs + [orient, r.choice((0xff, 0x80, 0, r.getrandbits(32)))]


def _op_shape(r):
    k = r.choice(('line', 'linef', 'linev', 'linec', 'tri', 'point', 'fillrect', 'fillrectc',
                  'rect', 'circle', 'fillcircle', 'fillcirclec', 'ellipse', 'ellipse7',
                  'colour', 'linewidth'))
    i = lambda: r.choice((0, 10, -5, 320, r.randint(-1000, 1000)))  # noqa: E731
    f = lambda: _f(r, 0.0, 1.5, -2.25, r.uniform(-640, 640))          # noqa: E731
    if k in ('line', 'fillrect', 'rect'):
        return [k, i(), i(), r.choice((16, 1, 0, -8, 100, r.randint(-300, 300))),
                r.choice((16, 1, 0, -8, 60, r.randint(-300, 300)))]
    if k == 'fillrectc':
        return [k, i(), i(), r.randint(-50, 300), r.randint(-50, 300)] + \
            [r.getrandbits(32) for _ in range(4)]
    if k in ('linef', 'linev'):
        return [k] + [f() for _ in range(6)]
    if k == 'linec':
        return [k] + [f() for _ in range(6)] + [r.getrandbits(32), r.getrandbits(32)]
    if k == 'tri':
        return [k] + [f() for _ in range(9)]
    if k == 'point':
        return [k] + [f() for _ in range(3)]
    rad = _f(r, 16.0, 8.5, 1.0, 0.0, -4.0, r.uniform(0, 200))
    n = r.choice((16, 16, 8, 32, 1, 3, 24, 64))
    if k == 'circle':
        return [k, i(), i(), rad, r.choice((n, 0))]
    fan_n = n if r.random() < 0.85 else r.choice((0, -1, -1))    # the closing-vertex edges (n ≤ −2 writes
    # outside the vertex / colour allocations: undefined, not a vector)
    if k == 'fillcircle':
        return [k, i(), i(), rad, fan_n]
    if k == 'fillcirclec':
        return [k, i(), i(), rad, r.getrandbits(32), r.getrandbits(32), fan_n]
    if k == 'ellipse':
        a0 = r.choice((0, 0, 90, -45, 30, r.randint(-720, 720)))
        a1 = r.choice((360, 360, 180, 0, a0 + 10, r.randint(-720, 720)))
        return [k, i(), i(), rad, r.randint(-100, 200), a0, a1, r.getrandbits(32),
                r.getrandbits(32), r.choice((n, 2, 1, fan_n))]
    if k == 'ellipse7':
        return [k, i(), i(), rad, r.randint(-100, 200), r.getrandbits(32), r.getrandbits(32), fan_n]
    if k == 'colour':
        return [k, r.getrandbits(32)]
    return [k, _f(r, 1.0, 2.0, 0.5)]


def _vec3(r):
    return [f32(r.choice((0.0, 0.0, 1.0, -1.0, 64.0, -300.0, r.uniform(-500, 500),
                          r.uniform(-1, 1), r.uniform(-1e4, 1e4)))) for _ in range(3)]


def _op_camera(r):
    k = r.random()
    if k < 0.3:
        return ['persp', _f(r, 45.0, 45.0, 30.0, 90.0, 0.0, 179.0, 360.0, -45.0, r.uniform(-400, 400)),
                _f(r, 1.6666666, 1.3333334, 1.0, 0.0, -1.0, r.uniform(0.1, 4)),
                _f(r, 1.0, 1.0, 0.1, 0.0, r.uniform(0, 10)),
                _f(r, 1024.0, 1024.0, 1.0, 100.0, r.uniform(-10, 4000))]
    if k < 0.6:
        eye, c = _vec3(r), _vec3(r)
        if r.random() < 0.1:
            c = list(eye)                                # zero view direction
        up = r.choice(([0.0, 0.0, -1.0], [0.0, 1.0, 0.0], _vec3(r), list(eye)))
        return ['lookat'] + eye + c + up
    if k < 0.7:
        return ['fogon', r.choice((0, 1, 2, 3))]
    if k < 0.8:
        return ['foglinear', _rf(r), _rf(r)]
    if k < 0.85:
        return [r.choice(('fogexp', 'fogexp2')), _rf(r)]
    if k < 0.92:
        return ['fogcolor'] + [_f(r, 0.0, 1.0, 0.5, r.uniform(0, 1), r.uniform(-2, 2)) for _ in range(4)]
    return _op_matrix(r)


def _program(r, fam):
    st = _state(r)
    nt = len(st['tex'])
    ops = []
    for _ in range(r.choice((1, 3, 6, 12, 20))):
        if fam == 'matrix':
            ops.append(_op_matrix(r))
        elif fam == 'state':
            ops.append(_op_state(r, nt))
        elif fam == 'camera':
            ops.append(_op_camera(r))
        elif fam == 'image':
            ops.append(_op_image(r, nt) if r.random() < 0.6 else
                       _op_matrix(r) if r.random() < 0.7 else _op_state(r, nt))
        else:
            ops.append(_op_shape(r) if r.random() < 0.75 else _op_matrix(r))
    return {'case': fam, 'args': {'ops': ops}, 'state': st}


def gen_matrix(r):
    return _program(r, 'matrix')


def gen_state(r):
    return _program(r, 'state')


def gen_image(r):
    return _program(r, 'image')


def gen_shape(r):
    return _program(r, 'shape')


def gen_anmgl(r):
    raw, st0 = AO._base(r)
    na, _ns, ni = AO._n(raw)
    st = _state(r, 0)
    st.update(st0)
    st['tex'] = [None if t is None else _tex(r, 0 if r.random() < 0.1 else None)
                 for t in AO._texlist(r, ni)]
    anim = r.choice((r.randrange(na),) * 4 + (-1, na))
    a = {'anim': anim, 'frame': AO._frame(r, raw, anim),
         'pos': [f32(r.choice((0.0, 12.5, -3.0, r.uniform(-200, 200)))) for _ in range(3)],
         'flip': r.choice((0, 0, 1, 2, 3, 5)),
         'colour': r.choice((-1, -1, 0x80ff40c0, r.getrandbits(32), 0xffffff7f))}
    return {'case': 'anmgl', 'args': a, 'state': st}


def gen_camera(r):
    return _program(r, 'camera')


GEN = {'matrix': gen_matrix, 'state': gen_state, 'image': gen_image, 'shape': gen_shape,
       'anmgl': gen_anmgl, 'camera': gen_camera}
EXPORT_N = {'matrix': 120, 'state': 100, 'image': 120, 'shape': 120, 'anmgl': 80, 'camera': 100}


def run(o, case):
    return arm_case(o, case), model_case(case, o.sine)


def _diff_keys(got, exp):
    keys = [k for k in set(got) | set(exp) if got.get(k) != exp.get(k)]
    out = {}
    for k in keys:
        g, e = got.get(k), exp.get(k)
        if k == 'gl' and isinstance(g, list) and isinstance(e, list):
            i = next((j for j in range(min(len(g), len(e))) if g[j] != e[j]), min(len(g), len(e)))
            out[k] = (i, str(g[i:i + 2])[:900], str(e[i:i + 2])[:900], len(g), len(e))
        else:
            out[k] = (str(g)[:900], str(e)[:900])
    return out


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(G.FAMILIES)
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
                    first = (str(case['args'])[:1500], _diff_keys(got, exp))
        total += bad
        print(f'{fam:8s} {a.n - bad:5d}/{a.n} match', flush=True)
        if first:
            print('   first:', str(first)[:5000])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': G.SCHEMA,
           'about': 'Synthetic programs + the OpenGL ES calls of the ORIGINAL FFD Android '
                    'MtxGraphics3D (libjniproxy.so arm64 under Unicorn, tools/gl_oracle.py). No '
                    'game data; vectors marked "sine" need the sine table of your '
                    'libjniproxy.so (ELF 0x317480). Replay: tests/test_graphics3d.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in G.FAMILIES:
        r = random.Random(f'{a.seed}:{fam}')
        for _ in range(EXPORT_N[fam]):
            case = GEN[fam](r)
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {_diff_keys(got, exp)}')
            got.pop('null')
            case['sine'] = G.needs_sine(case)
            case['expect'] = got
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


def cmd_retail(o, a):
    """Every animation of a retail archive over its timeline (as ``anm_oracle retail``), drawn
    through the original MtxAnmData::Draw → MtxGraphics3D → GL and through the two models, on a
    fresh 2D screen matrix (``Set2DModeMatrix(640, 384)``) with synthetic textures.  Nothing is
    written."""
    from ffd.effects import anime as A
    raw = open(a.file, 'rb').read()
    recs = AO._retail_records(raw, a.flat)
    r = random.Random(7)
    n_frames = n_calls = bad = 0
    g0 = G.Graphics3D(o.sine)
    g0.set_2d_mode_matrix(640.0, 384.0)
    for b, e, off in recs:
        ad = A.AnimeData(raw, off)
        end = len(raw) if (b, e, off) == recs[-1] else None
        rec = raw[off:end] if end else raw[off:]
        st = _state(r, 0)
        st.update({'mode': 0, 'depth': 0, 'm0': G._arrhex(g0.m[0]), 'm1': G._arrhex(g0.m[1]),
                   'rec': rec.hex(), 'pad': 0, 'half': 0,
                   'tex': [_tex(r) for _ in range(ad.n_images + 1)]})
        for anim in range(ad.n_anims):
            nk, fk, nl, fl = ad.anim(anim)
            span = ad.total_duration(anim) + max([ad._u(3, 6, fl + i, '<3h')[1] for i in range(nl)]
                                                 or [0]) + 4
            for frame in range(0, min(max(span, 1), a.max_frames)):
                case = {'case': 'anmgl', 'state': st,
                        'args': {'anim': anim, 'frame': frame, 'pos': [320.0, 192.0, 0.0],
                                 'flip': 0, 'colour': -1}}
                got, exp = run(o, case)
                n_frames += 1
                n_calls += len(exp['gl'])
                if got != exp:
                    bad += 1
                    if bad <= 3:
                        print('differs:', b, e, anim, frame, _diff_keys(got, exp))
    print(f'{a.file}: {len(recs)} records, {n_frames} frames, {n_calls} GL calls — '
          f'{bad} differences')
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=200)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--family', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20261020)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'graphics3d_vectors.json'))
    p = sub.add_parser('retail')
    p.add_argument('--file', required=True)
    p.add_argument('--flat', action='store_true')
    p.add_argument('--max-frames', type=int, default=400)
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = GLOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    if a.cmd == 'retail':
        return 1 if cmd_retail(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
