#!/usr/bin/env python3
"""mapdraw_oracle.py — the ORIGINAL map-layer drawing (``FieldClass::DrawMapChips``) and
``MtxPrimitive`` / ``MtxGraphics3D::DrawPrimitive`` under emulation, every OpenGL ES call
logged, diffed against ``ffd/field/map_draw.py`` and ``ffd/images/graphics3d.py``.

``DrawMapChips`` runs natively with ``GetUpdateChipIDOfPosition`` (and the chip routines it
calls), ``UnProject`` / ``UnProjectRatio`` / ``Project`` / ``vector4::Mul``,
``GetDestinationHeight``, ``BindTexture``, ``SetInterpolateFilter``, the ``MtxPrimitive``
routines and ``DrawPrimitive``; ``GetTexture(0x6c / 0x6d)`` answers the case's two sheet
textures; the gl* imports are the recorders of ``tools/gl_oracle.py``.  The chip world is the
``tools/chip_oracle.py`` layout; the matrices are ``DrawMapField``'s (2D: the centred ortho and
the zoom; 3D: a synthetic perspective with a tilt), their inverses given as inputs.

* ``proj`` — ``UnProject`` / ``UnProjectRatio`` / ``Project`` on random matrices, viewports
  and points (all three results' components);
* ``prim`` — a primitive (mode, flags, capacity, colour, texture or none) filled by
  ``Vertex3f`` / ``TexCoord2f`` / ``Color4d`` / ``Normal3f`` (past the capacity too), reset by
  ``InitPrimitiveCount`` and drawn;
* ``chips2d`` / ``chips3d`` — ``DrawMapChips(layer, sx, sy)`` on a synthetic map in view mode
  0 / 1: the GL calls, both primitives' arrays, the texture filters, the graphics state.

No game data: every table is synthetic.  ``retail`` draws your maps (diff only).

    python tools/mapdraw_oracle.py diff [--n N] [--family F]
    python tools/mapdraw_oracle.py export-vectors [--out FILE]
    python tools/mapdraw_oracle.py retail --obb DIR [--start K] [--count N]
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

from arm_harness import DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.effects.keyframe import f32  # noqa: E402
from ffd.field import chips as C  # noqa: E402
from ffd.field import map_draw as MD  # noqa: E402
from ffd.field.chip_vectors import world_json  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402

FN, G3, PR = '_ZN10FieldClass', '_ZN13MtxGraphics3D', '_ZN12MtxPrimitive'
SYM = {'draw': FN + '12DrawMapChipsEP13MtxGraphics3Diii',
       'drawprim': G3 + '13DrawPrimitiveER12MtxPrimitive',
       'reset': PR + '18InitPrimitiveCountEv', 'v': PR + '8Vertex3fEfff',
       't': PR + '10TexCoord2fEff', 'c': PR + '7Color4dEiiii', 'n': PR + '8Normal3fEfff',
       'un': G3 + '9UnProjectER7vector3', 'ratio': G3 + '14UnProjectRatioER7vector3',
       'project': G3 + '7ProjectER7vector2R7vector4R8matrix44S5_S5_'}
EXTRA = (G3 + '20GetDestinationHeightEv',
         '_ZN7vector43MulER8matrix44', '_ZN10MtxTexture20SetInterpolateFilterENS_18INTERPOLATE_FILTERES0_')
F_SIZE, F_VIEW, F_PRIMS, F_INV, F_CAM = 0xc, 0xaf0, 0xdbb0, (0xf8cc, 0xf90c, 0xf94c), 0xfc14
G_DEST, G_VIEWPORT = 0x8, 0x4c8
P_TEX, P_MODE, P_FLAGS, P_NV, P_NT, P_NC, P_NN = 0, 8, 0x10, 0x14, 0x18, 0x1c, 0x20
P_V, P_N, P_T, P_C, P_CAP, P_COL = 0x28, 0x30, 0x38, 0x40, 0x48, 0x4c

if HAVE_DEPS:
    import chip_oracle as CO  # noqa: E402
    import gl_oracle as GO  # noqa: E402

    class MapDrawOracle(GO.GLOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = (tuple(self.native) + tuple(SYM.values()) + EXTRA + CO.NATIVE)

        def setup(self):
            self.clear_heap()
            self.null_hits.clear()
            self.retval = {}
            self.A = self.alloc(0x50000)
            self.set_applet(self.A)
            self.F = self.alloc(0x10000)
else:                                                   # pragma: no cover
    MapDrawOracle = None


# ------------------------------------------------------------------ harness side ---
def _floats(o, a, vals):
    o.write(a, struct.pack(f'<{len(vals)}f', *vals))


def _tex(o, d):
    t = GO.install_tex(o, d)
    o.w8(t + 0x64, d.get('nearest', 0))
    return t


def _gfx(o, st):
    g = GO.install_gfx(o, st)
    _floats(o, g + G_VIEWPORT, st['viewport'])
    view = o.alloc(16)
    o.w32(view, int(st['viewport'][0])); o.w32(view + 4, st['dest_h'])
    o.w64(g + G_DEST, view)
    return g


def _prim(o, p, d, tex):
    cap = d['cap']
    o.w64(p + P_TEX, tex); o.w32(p + P_MODE, d['mode']); o.w32(p + P_FLAGS, d['flags'])
    o.w32(p + P_CAP, cap)
    o.w64(p + P_V, o.alloc(12 * max(cap, 1) + 16))
    o.w64(p + P_N, o.alloc(12 * max(cap, 1) + 16) if d['flags'] & 4 else 0)
    o.w64(p + P_T, o.alloc(8 * max(cap, 1) + 16) if d['flags'] & 1 else 0)
    o.w64(p + P_C, o.alloc(4 * max(cap, 1) + 16) if d['flags'] & 2 else 0)
    o.write(p + P_COL, bytes.fromhex(d['colour']))


def _prim_read(o, p):
    nv, nt = o.r32(p + P_NV, True), o.r32(p + P_NT, True)
    v = o.read(o.r64(p + P_V), 12 * nv).hex() if nv > 0 else ''
    t = o.read(o.r64(p + P_T), 8 * nt).hex() if nt > 0 and o.r64(p + P_T) else ''
    return {'v': v, 't': t}


def arm_case(o, case):
    st, a = case['state'], case['args']
    if case['case'] == 'prim':
        o.setup()
        GO._gl_stubs(o)
        g = _gfx(o, st['gfx'])
        d = st['prim']
        p = o.alloc(0x60)
        _prim(o, p, d, _tex(o, d['tex']) if d.get('tex') else 0)
        for op in a['ops']:
            k = op[0]
            if k == 'reset':
                o.call(SYM['reset'], p)
            elif k in ('v', 'n'):
                o.set_floats(list(op[1:4]) + [0.0] * 5)
                o.call(SYM[k], p)
            elif k == 't':
                o.set_floats(list(op[1:3]) + [0.0] * 6)
                o.call(SYM['t'], p)
            elif k == 'c':
                o.call(SYM['c'], p, *[x & 0xffffffff for x in op[1:5]])
            elif k == 'draw':
                o.call(SYM['drawprim'], g, p)
        counts = [o.r32(p + off, True) for off in (P_NV, P_NT, P_NC, P_NN)]
        return {'gl': o.gl, 'counts': counts, 'state': GO.snapshot(o, g),
                'null': len(o.null_hits)}
    if case['case'] == 'proj':
        o.setup()
        g = _gfx(o, st['gfx'])
        buf = o.alloc(0x100)
        out = []
        for op in a['ops']:
            if op[0] == 'project':
                _floats(o, buf, op[1:3])
                o.write(buf + 0x10, bytes.fromhex(op[3]))
                for k, h in enumerate(op[4:7]):
                    o.write(buf + 0x20 + 0x40 * k, bytes.fromhex(h))
                o.call(SYM['project'], g, buf, buf + 0x10, buf + 0x20, buf + 0x60, buf + 0xa0)
            else:
                _floats(o, buf, op[1:4])
                o.call(SYM[op[0]], g, buf)
            out.append(''.join(GO._hx(o.sbits(k)) for k in range(3 if op[0] == 'un' else 4)))
        return {'out': out, 'null': len(o.null_hits)}
    from ffd.field.chip_vectors import world_of
    CO.install(o, world_of(st['world']))         # (resets the heap)
    GO._gl_stubs(o)
    g = _gfx(o, st['gfx'])
    F = o.F
    _floats(o, F + F_SIZE, st['size']); _floats(o, F + F_CAM, st['cam'])
    o.w32(F + F_VIEW, st['view'])
    for off, key in zip(F_INV, ('inv_vp', 'inv_proj', 'inv_mv')):
        o.write(F + off, bytes.fromhex(st[key]))
    texs = [_tex(o, d) for d in st['tex']]
    o.retval['_Z10GetTexturei'] = lambda args: texs[0] if (args[0] & 0xff) == 0x6c else texs[1]
    base = o.alloc(0x60 * 8)
    o.w64(F + F_PRIMS, base)
    layer = a['layer']
    for s in (0, 1):
        _prim(o, base + 0xc0 * layer + 0x60 * s, st['prims'][s], 0)
    o.call(SYM['draw'], F, g, layer, a['sx'] & 0xffffffff, a['sy'] & 0xffffffff,
           max_ins=200_000_000)
    prims = [_prim_read(o, base + 0xc0 * layer + 0x60 * s) for s in (0, 1)]
    filters = [[o.r32(t + 0x68, True), o.r32(t + 0x6c, True)] for t in texs]
    return {'gl': o.gl, 'prims': prims, 'filters': filters, 'state': GO.snapshot(o, g),
            'null': len(o.null_hits)}


def model_case(case):
    return MD.model_vector(case) | {'null': 0}


# ------------------------------------------------------------------ generators ---
def _f(r, *xs):
    return f32(r.choice(xs))


def _gfx_state(r, size, m0, m1):
    st = GO._state(r, 0)
    st.update({'mode': 0, 'depth': 0, 'stack': [], 'm0': G._arrhex(m0),
               'm1': G._arrhex(m1), 'viewport': [size[0], size[1]],
               'dest_h': int(size[1]) if r.random() < 0.85 else r.choice((0, 240, 1000))})
    st.pop('tex')
    return st


def _f32m(m):
    return [f32(float(v)) for v in m]


def _inv(m):
    import numpy as np
    a = np.array(m, dtype=np.float64).reshape(4, 4).T          # column-major → row-major
    try:
        inv = np.linalg.inv(a)
    except np.linalg.LinAlgError:
        inv = np.eye(4)
    return _f32m(inv.T.reshape(-1))


def _viewport(w, h):
    m = [0.0] * 16
    m[0], m[5], m[10], m[15] = f32(w * 0.5), f32(h * -0.5), 1.0, 1.0
    m[12], m[13] = f32(w * 0.5), f32(h * 0.5)
    return m


def _matrices_2d(r, size, zoom=None):
    w, h = size
    p = G.mat_mul(G.identity(), G.mat_ortho(f32(w * -0.5), f32(w * 0.5), f32(h * 0.5),
                                            f32(h * -0.5), 0.0, 1024.0))
    mv = G.identity()
    zv = _f(r, 1.0, 1.0, 1.0, 2.0, 0.5, 1.5, -1.0) if zoom is None else zoom
    z = _f(r, 1.0, 1.0, 1.0, 2.0, 0.75) if zoom is None else 1.0
    for sc in ((zv, zv, zv, 1.0), (z, z, z, 1.0)):
        if sc != (1.0, 1.0, 1.0, 1.0):
            mv = G.mat_mul(mv, G.mat_scale(*sc))
    return mv, p


def _matrices_3d(r, size):
    import numpy as np
    w, h = size
    fov = math.radians(r.uniform(25, 60))
    near, far = r.choice((16.0, 32.0, 64.0)), 2048.0
    f = 1 / math.tan(fov / 2)
    pm = np.zeros((4, 4))
    pm[0, 0], pm[1, 1] = f / (w / h), -f
    pm[2, 2], pm[2, 3] = (far + near) / (near - far), 2 * far * near / (near - far)
    pm[3, 2] = -1
    tilt = math.radians(r.uniform(0, 40))
    rx = np.eye(4)
    rx[1, 1], rx[1, 2], rx[2, 1], rx[2, 2] = math.cos(tilt), -math.sin(tilt), math.sin(tilt), \
        math.cos(tilt)
    t = np.eye(4)
    t[2, 3] = -(h / 2) * f * r.uniform(0.9, 1.3)
    z = r.choice((1.0, 1.0, 1.5))
    mv = t @ rx @ np.diag([z, z, z, 1.0])
    return _f32m(mv.T.reshape(-1)), _f32m(pm.T.reshape(-1))


def _world(r):
    W, H = r.choice((1, 2, 6, 12, 20, 32, 40, 64)), r.choice((1, 2, 5, 10, 15, 24, 30, 48))
    n = r.choice((1, 1, 2, 3, 4))
    sheets = (0, 1) if r.random() < 0.7 else (r.choice((0, 1)),)
    layers = []
    for _ in range(n):
        tiles = r.random() < 0.9
        tile = []
        for _y in range(H):
            x = 0
            while x < W:
                run = r.choice((1, 1, 2, 3, 4, 6, 16))
                s = r.choice(sheets)
                row = r.randrange(16)
                col = r.randrange(16)
                kind = r.random()
                for k in range(min(run, W - x)):
                    if kind < 0.12:
                        tile.append(0)
                    elif kind < 0.2:
                        tile.append((s << 8) | r.randrange(256))
                    else:
                        tile.append((s << 8) | (row << 4) | ((col + k) & 15))
                x += run
        plane = r.random() < 0.3
        layers.append(C.Layer(tiles, False, plane, r.random() < 0.35, r.random() < 0.35,
                              tile if tiles or r.random() < 0.5 else None,
                              [r.choice((0, 0, 1, 5)) for _ in range(W * H)] if plane else None))
    pal = sorted({t for L in layers for t in (L.tile or [])})
    records = [[[0] * 11 for _ in range(256)] for _ in range(2)]
    for c in pal[:200]:
        if r.random() < 0.3:
            rec = CO.rand_record(r, c >> 8, c & 0xff)
            rec[0] = r.choice(((c >> 8) << 8 | (c & 0xff), r.randrange(0x1e0)))
            records[c >> 8][c & 0xff] = rec
    clear = r.choice((0, 0, r.choice(pal or [0]), 0x101))
    w = C.ChipWorld(W, H, layers, clear, r.choice((0, 7, 15, r.randrange(1000))),
                    [[r.choice((-1, 0, 12)), 0, 0, 0] for _ in range(2)], records,
                    effects=list(C.EFFECT_TO_FLAGS) + [0] * 13,
                    const=bytes(r.choice((1, 2, 3, 4, 8)) for _ in range(0x100)))
    return w


def _map_tex(r, name=None):
    d = GO._tex(r, name)
    d['pw'] = r.choice((512, 512, 256, 1024, 600))
    d['ph'] = r.choice((512, 512, 256, 1024, 480))
    d['nearest'] = r.choice((0, 1))
    return d


def _prim_d(r, cap=None):
    return {'mode': 4, 'flags': 1, 'cap': cap or r.choice((0xccc,) * 6 + (6, 12, 30, 120)),
            'colour': G._arrhex(r.choice(([1.0] * 4, [1.0] * 4, GO._col(r))))}


def _scene_case(r, view):
    if view == 0 and r.random() < 0.06:
        return _widest_case(r)
    for _ in range(50):
        size = r.choice(((640.0, 384.0),) * 6 + ((480.0, 320.0), (800.0, 480.0), (64.0, 48.0)))
        case = _scene(r, view, size, _world(r))
        try:
            MD.model_vector(case)
        except ValueError:                       # a row wider than the original's arrays
            continue
        return case
    raise RuntimeError('no drawable scene')


def _widest_case(r):
    """Zoom 1/8 and the widest window that still fits: a row of exactly 256 cells."""
    world, last = _world(r), None
    rs = r.getstate()
    for w in range(1000, 1040, 2):
        r.setstate(rs)
        case = _scene(r, 0, (float(w), 384.0), world, zoom=0.125)
        try:
            MD.model_vector(case)
        except ValueError:
            break
        last = case
    return last


def _scene(r, view, size, world, zoom=None):
    mv, p = _matrices_2d(r, size, zoom) if view == 0 else _matrices_3d(r, size)
    cam = (f32(size[0] * 0.5), f32(size[1] * 0.5)) if r.random() < 0.8 else \
        (_f(r, 0.0, 100.5, r.uniform(-300, 900)), _f(r, 0.0, -50.25, r.uniform(-300, 900)))
    st = {'world': world_json(world), 'size': list(size), 'cam': list(cam), 'view': view,
          'inv_vp': G._arrhex(_inv(_viewport(*size))), 'inv_proj': G._arrhex(_inv(p)),
          'inv_mv': G._arrhex(_inv(mv)),
          'tex': [_map_tex(r, 0 if r.random() < 0.08 else None) for _ in range(2)],
          'prims': [_prim_d(r), _prim_d(r)], 'gfx': _gfx_state(r, size, mv, p)}
    a = {'layer': r.choice((0, 0, 1, 2, 3)),
         'sx': r.choice((0, 32, -16, 7, r.randint(-400, 32 * world.w))),
         'sy': r.choice((0, 32, -16, 9, r.randint(-400, 32 * world.h)))}
    return {'case': 'chips2d' if view == 0 else 'chips3d', 'args': a, 'state': st}


def gen_chips2d(r):
    return _scene_case(r, 0)


def gen_chips3d(r):
    return _scene_case(r, 1)


def gen_prim(r):
    size = (640.0, 384.0)
    st = {'gfx': _gfx_state(r, size, G.identity(), G.identity())}
    d = _prim_d(r, r.choice((1, 2, 3, 4, 6, 12, 64)))
    d['mode'] = r.choice((4, 5, 6, 0, 1, 2))
    d['flags'] = r.randrange(8)
    d['tex'] = None if r.random() < 0.3 else GO._tex(r, 0 if r.random() < 0.15 else None)
    st['prim'] = d
    ops = []
    for _ in range(r.choice((1, 4, 10, 30, 60))):
        k = r.choices(('v', 't', 'c', 'n', 'reset', 'draw'), (4, 3, 3, 3, 1, 1))[0]
        if k in ('v', 'n'):
            ops.append([k] + [_f(r, 0.0, 1.5, -2.0, r.uniform(-500, 500)) for _ in range(3)])
        elif k == 't':
            ops.append([k] + [_f(r, 0.0, 0.5, 1.0, r.random()) for _ in range(2)])
        elif k == 'c':
            ops.append([k] + [r.choice((0, 255, r.randrange(256), r.randrange(-300, 600)))
                              for _ in range(4)])
        else:
            ops.append([k])
    ops.append(['draw'])
    return {'case': 'prim', 'args': {'ops': ops}, 'state': st}


def _vec(r, n):
    return [_f(r, 0.0, 1.0, -1.0, 0.5, 32.0, -96.0, GO._rf(r) * 64) for _ in range(n)]


def gen_proj(r):
    for _ in range(100):
        vp = r.choice(([640.0, 384.0], [640.0, 384.0], [641.0, 383.0], [480.5, 320.25],
                       [1.0, 3.0], [-640.0, 384.0], [0.0, 0.0], [r.uniform(1, 2000), 384.0]))
        st = {'gfx': _gfx_state(r, [f32(v) for v in vp], GO._mat(r), GO._mat(r))}
        ops = []
        for _k in range(r.choice((1, 3, 8))):
            k = r.choice(('un', 'ratio', 'project'))
            if k == 'project':
                ops.append([k] + _vec(r, 2) + [G._arrhex(_vec(r, 4))] +
                           [G._arrhex(GO._mat(r)) for _ in range(3)])
            else:
                ops.append([k] + _vec(r, 3))
        case = {'case': 'proj', 'args': {'ops': ops}, 'state': st}
        out = MD.model_vector(case)['out']
        if all(math.isfinite(v) for h in out for v in G._unarr(h)):
            return case                          # NaN payloads are not part of the contract
    raise RuntimeError('no finite projection')


GEN = {'prim': gen_prim, 'proj': gen_proj, 'chips2d': gen_chips2d, 'chips3d': gen_chips3d}
EXPORT_N = {'prim': 100, 'proj': 60, 'chips2d': 110, 'chips3d': 80}


def run(o, case):
    return arm_case(o, case), model_case(case)


def _diff_keys(got, exp):
    out = {}
    for k in set(got) | set(exp):
        g, e = got.get(k), exp.get(k)
        if g == e:
            continue
        if k == 'gl' and isinstance(g, list) and isinstance(e, list):
            i = next((j for j in range(min(len(g), len(e))) if g[j] != e[j]), min(len(g), len(e)))
            out[k] = (i, str(g[i:i + 2])[:700], str(e[i:i + 2])[:700], len(g), len(e))
        else:
            out[k] = (str(g)[:700], str(e)[:700])
    return out


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(MD.FAMILIES)
    total = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        bad, first = 0, None
        for _ in range(a.n):
            case = GEN[fam](r)
            try:
                got, exp = run(o, case)
            except Exception:                              # noqa: BLE001
                import traceback
                got, exp = {'error': traceback.format_exc()[-1500:]}, {}
            if got != exp:
                bad += 1
                if first is None:
                    first = (str(case['args'])[:300], _diff_keys(got, exp))
        total += bad
        print(f'{fam:8s} {a.n - bad:5d}/{a.n} match', flush=True)
        if first:
            print('   first:', str(first)[:4000])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': MD.SCHEMA,
           'about': 'Synthetic maps + the OpenGL ES calls of the ORIGINAL FFD Android '
                    'FieldClass::DrawMapChips and MtxPrimitive / DrawPrimitive (libjniproxy.so '
                    'arm64 under Unicorn, tools/mapdraw_oracle.py). No game data. Replay: '
                    'tests/test_map_draw.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in MD.FAMILIES:
        r = random.Random(f'{a.seed}:{fam}')
        for _ in range(EXPORT_N[fam]):
            case = GEN[fam](r)
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {_diff_keys(got, exp)}')
            got.pop('null')
            got.pop('prims', None)               # = the arrays glDrawArrays logs
            case['expect'] = got
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


def retail_world(info, capk, const=b''):
    """A ChipWorld from a retail map header (``ffd.field.map_header.load_map_info``) and the
    chip records ``LoadChipAttribute`` reads from capk.dat for its two chip images."""
    W, H = info['words'][0xdc18], info['words'][0xdc1c]
    layers = []
    for L in info['layers']:
        td, ad = L['tile_data'], L['attr_data']
        layers.append(C.Layer(L['tiles'], L['second'], L['attr'], L['wrap_x'], L['wrap_y'],
                              list(struct.unpack(f'<{W * H}H', td)) if td else None,
                              list(ad) if ad else None))
    w = C.ChipWorld(W, H, layers, info['words'][0xdc20] & 0xffffffff, const=const)
    for h in info['hooks']:
        if h[0] == 'FieldClass::LoadChipImage':
            _n, slot, mc, variant = h
            w.slots[slot] = [mc & 0xffffffff, variant, 0, 0]
            if mc != -1:
                C.load_chip_attribute(w, capk, slot, mc)
    return w


def cmd_retail(o, a):
    """Every retail map's tiled layers drawn by the original DrawMapChips vs the model, at the
    top-left, the centre and the bottom-right of the map (2D, two frame counters) and once
    through a synthetic 3D camera (your files; nothing exported)."""
    from ffd.android_export.ffsmith_bake import _FolderFiles, iter_android_maps
    from ffd.field.chip_vectors import world_json
    from ffd.field.map_header import load_map_info
    files = _FolderFiles(a.obb)
    capk, const = files['capk.dat'], files['field_constant.dat']
    r = random.Random(a.seed)
    size = (640.0, 384.0)
    mats = {0: _matrices_2d(random.Random(0), size, 1.0), 1: _matrices_3d(random.Random(3), size)}
    k = n_maps = n_runs = n_quads = bad = refused = 0
    for _g, _p, _mid, raw in iter_android_maps(files):
        k += 1
        if k <= a.start or k > a.start + a.count:
            continue
        n_maps += 1
        w = retail_world(load_map_info(bytes(raw[4:])), capk, const)
        wj = world_json(w)
        for layer, L in enumerate(w.layers):
            if not L.tiles:
                continue
            ends = [(0, 0), (16 * w.w - 320, 16 * w.h - 192), (32 * w.w - 640, 32 * w.h - 384)]
            runs = [(0, sx, sy, f) for sx, sy in ends for f in (0, 1 + r.randrange(5000))]
            runs.append((1, r.randint(-320, 32 * w.w), r.randint(-192, 32 * w.h), 0))
            for view, sx, sy, frame in runs:
                mv, p = mats[view]
                wj['frame'] = frame
                st = {'world': wj, 'size': list(size), 'cam': [320.0, 192.0], 'view': view,
                      'inv_vp': G._arrhex(_inv(_viewport(*size))), 'inv_proj': G._arrhex(_inv(p)),
                      'inv_mv': G._arrhex(_inv(mv)),
                      'tex': [dict(G.Tex(1 + s, pw=512, ph=512).as_dict(), nearest=1) for s in (0, 1)],
                      'prims': [{'mode': 4, 'flags': 1, 'cap': 0xccc,
                                 'colour': G._arrhex([1.0] * 4)}] * 2,
                      'gfx': _gfx_state(random.Random(1), size, mv, p)}
                st['gfx']['dest_h'] = 384
                case = {'case': 'chips2d' if view == 0 else 'chips3d', 'state': st,
                        'args': {'layer': layer, 'sx': sx, 'sy': sy}}
                try:
                    exp = model_case(case)
                except ValueError:
                    refused += 1
                    continue
                got = arm_case(o, case)
                n_runs += 1
                n_quads += sum(len(c[4].get('v') or '') // 144 for c in exp['gl']
                               if c[0] == 'glDrawArrays')
                if got != exp:
                    bad += 1
                    if bad <= 3:
                        print('differs:', k, layer, view, sx, sy, frame, _diff_keys(got, exp))
    print(f'{n_maps} maps, {n_runs} layer draws, {n_quads} quads — {bad} differences'
          f' ({refused} refused)')
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=100)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--family', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20261020)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'map_draw_vectors.json'))
    p = sub.add_parser('retail')
    p.add_argument('--obb', required=True, help='folder with mpkh*.dat, mpk*_*.dat, capk.dat, '
                                                'field_constant.dat')
    p.add_argument('--start', type=int, default=0)
    p.add_argument('--count', type=int, default=100000)
    p.add_argument('--seed', type=int, default=1)
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = MapDrawOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    if a.cmd == 'retail':
        return 1 if cmd_retail(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
