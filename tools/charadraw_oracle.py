#!/usr/bin/env python3
"""charadraw_oracle.py — the ORIGINAL field chara drawing (``FieldClass::DrawChara``, both
routines) under emulation, every OpenGL ES call logged, diffed against
``ffd/field/chara_draw.py`` (and the ``UnProjectRatio1`` / ``SetScissor`` / ``ResetScissor`` of
``ffd/images/graphics3d.py``).

``DrawChara`` runs natively with ``MtxAnmData::GetAnimeRect``, ``IsShakeTargetOfChara``,
``MtxAnmCtrl::Draw`` → ``MtxAnmData::Draw`` and every ``MtxGraphics3D`` routine they reach
(``tools/gl_oracle.py``'s set plus ``UnProject``, ``UnProjectRatio1``, ``SetScissor``,
``ResetScissor``), ``MtxTexture::SetInterpolateFilter`` and the vector copies;
``Get3DAnimeAlphaOfPosition`` (whose result the routine throws away) is a stub.  The FieldClass
is the draw-order oracle's synthetic scene (chip world, scroll records, shake, camera, charas)
plus the screen size, zoom vector, 3D fade words, alpha levels and the charas' controllers
(``MtxAnmCtrl`` with a synthetic record set by the original ``SetData``, real ``MtxTexture``
objects).

* ``unproj1`` — ``UnProjectRatio1`` on random matrices and points (s0–s3 as bits);
* ``scissor`` — ``SetScissor`` / ``ResetScissor`` programs on random viewports, screen ratios
  and slot indices;
* ``chara2d`` / ``chara3d`` — ``DrawChara(gfx, chara, matrix)`` in view mode 0 / 1: the GL
  calls, the graphics state with the scissor, the two controllers' position and colour, the
  texture filters.

No game data: every table is synthetic.  ``retail`` draws your field charas (diff only).

    python tools/charadraw_oracle.py diff [--n N] [--family F]
    python tools/charadraw_oracle.py export-vectors [--out FILE]
    python tools/charadraw_oracle.py retail --obb DIR [--start K] [--count N]
    python tools/charadraw_oracle.py export-engine --out FILE     (no ARM needed)

``export-engine`` projects the ``chara2d`` / ``chara3d`` vectors for an engine that draws
through its own renderer (FFSmith): per vector the draw-order scene, the screen size, the
animation box ``GetAnimeRect`` gives, the chara's state and alpha level, and what the outer
``DrawChara`` decides before any GL call — ``[x, y, alpha, wading]`` or null (culled or hidden;
``drawn`` = 0 when the inner routine returns at once on state −1).  The decision is pinned by
the vector's GL calls (the translate, the colour, the scissor), so it is ARM-backed.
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
from ffd.effects import anime as A  # noqa: E402
from ffd.effects.keyframe import SineTable, f32  # noqa: E402
from ffd.field import chara_draw as CD  # noqa: E402
from ffd.field import chips as C  # noqa: E402
from ffd.field import draw_order as DO  # noqa: E402
from ffd.images import graphics3d as G  # noqa: E402

FN, G3 = '_ZN10FieldClass', '_ZN13MtxGraphics3D'
SYM = {'chara': FN + '9DrawCharaEP13MtxGraphics3DPiP8matrix44',
       'inner': FN + '9DrawCharaEP13MtxGraphics3DPiiiiiiP8matrix44',
       'unproj1': G3 + '15UnProjectRatio1ER7vector3',
       'scissor': G3 + '10SetScissorEiiii', 'reset': G3 + '12ResetScissorEv'}
EXTRA = (G3 + '9UnProjectER7vector3', FN + '20IsShakeTargetOfCharaEPi', FN + '13IndexToOffsetEi',
         FN + '10IndexToBitEi', '_ZN7vector43MulER8matrix44', '_ZN7vector4aSERKS_',
         '_ZN7vector3aSERKS_', '_ZN7vector2aSERKS_',
         '_ZN10MtxTexture20SetInterpolateFilterENS_18INTERPOLATE_FILTERES0_')
F_SCREEN, F_ZOOM3, F_FADE = 0xc, 0xdbc4, (0xf9d4, 0xf8bc, 0xf8ac)
G_RT, G_ORIGIN, G_VIEWPORT, G_RATIO = 0x10, 0x4c0, 0x4c8, 0x5b4
G_SCISSOR, G_SIDX, G_SRECT = 0x4e0, 0x4e4, 0x4e8
CH_STATE, CH_LEVEL = 4, 0x6c

if HAVE_DEPS:
    import anm_oracle as AO  # noqa: E402
    import chip_oracle as CO  # noqa: E402
    import draworder_oracle as DRO  # noqa: E402
    import gl_oracle as GO  # noqa: E402
    import mapdraw_oracle as MO  # noqa: E402

    class CharaDrawOracle(GO.GLOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = tuple(self.native) + tuple(SYM.values()) + EXTRA + CO.NATIVE

        def setup(self):
            self.clear_heap()
            self.null_hits.clear()
            self.retval = {}
            self.A = self.alloc(0x50000)
            self.set_applet(self.A)
            self.F = self.alloc(0x10000)
else:                                                   # pragma: no cover
    CharaDrawOracle = None


# ------------------------------------------------------------------ harness side ---
def _floats(o, a, vals):
    o.write(a, struct.pack(f'<{len(vals)}f', *vals))


def _stubs(o):
    GO._gl_stubs(o)

    def scissor(a):
        o.gl.append(['glScissor'] + [o.s32(a[k]) for k in range(4)])
        return 0
    o.retval['glScissor'] = scissor


def _gfx(o, st):
    g = GO.install_gfx(o, st)
    _floats(o, g + G_ORIGIN, list(st.get('origin', (0.0, 0.0))) + list(st['viewport']))
    _floats(o, g + G_RATIO, st.get('ratio', (1.0, 1.0)))
    o.w64(g + G_RT, 0)
    o.w32(g + G_SIDX, st.get('sidx', 0))
    return g


def _snapshot(o, g):
    idx = o.r32(g + G_SIDX, True)
    return dict(GO.snapshot(o, g), scissor=o.r8(g + G_SCISSOR),
                rect=o.read(g + G_SRECT + 16 * idx, 16).hex())


def _ctrl(o, base, d):
    o.write(base, bytes.fromhex(d['ctrl']))
    if d.get('rec'):
        p, _pad = AO._record(o, d['rec'], 0)
        o.call(AO.SYM['SetData'], base + A.C_DATA, p, 0)
        o.w8(base + A.C_DATA + 0x14, int(d.get('half', 0)))
    else:
        o.w64(base + A.C_DATA, 0)
    arr = o.alloc(8 * max(1, len(d['tex'])) + 8)
    texs = []
    for k, t in enumerate(d['tex']):
        p = MO._tex(o, t) if t else 0
        o.w64(arr + 8 * k, p)
        texs.append(p)
    o.w64(base + A.C_TEX, arr)
    o.w32(base + A.C_NTEX, d.get('ntex', len(d['tex'])))
    return texs


def _ctrl_out(o, base):
    return o.read(base + A.C_POS, 12).hex() + o.read(base + A.C_COLOUR, 4).hex()


def arm_case(o, case):
    st, a = case['state'], case['args']
    fam = case['case']
    if fam in ('unproj1', 'scissor'):
        o.setup()
        _stubs(o)
        g = _gfx(o, st['gfx'])
        if fam == 'unproj1':
            v = o.alloc(16)
            out = []
            for p in a['points']:
                _floats(o, v, p)
                o.call(SYM['unproj1'], g, v)
                out.append(''.join(GO._hx(o.sbits(k)) for k in range(4)))
            return {'out': out, 'null': len(o.null_hits)}
        for op in a['ops']:
            if op[0] == 'set':
                o.w32(g + G_SIDX, op[5])
                o.call(SYM['scissor'], g, *[v & 0xffffffff for v in op[1:5]])
            else:
                o.call(SYM['reset'], g)
        return {'gl': o.gl, 'state': _snapshot(o, g), 'null': len(o.null_hits)}
    sc = DO.scene_of(st['scene'])
    DRO.install_scene(o, sc)                       # (resets the heap)
    _stubs(o)
    o.retval[FN + '25Get3DAnimeAlphaOfPositionEiii'] = lambda args: 100
    F = o.F
    _floats(o, F + F_SCREEN, st['screen'])
    _floats(o, F + F_ZOOM3, st['zoom'])
    for off, v in zip(F_FADE, st['fade']):
        _floats(o, F + off, [v])
    for c, (state, level) in st['extra'].items():
        a_ch = F + DRO.CHARAS + DRO.CHARA_SIZE * int(c)
        o.w32(a_ch + CH_STATE, state & 0xffffffff)
        o.w32(a_ch + CH_LEVEL, level & 0xffffffff)
    texs = {}
    for idx, d in st['ctrls'].items():
        texs[int(idx)] = _ctrl(o, F + CD.CTRL_BASE + CD.CTRL_STRIDE * int(idx), d)
    for idx, d in st['shadows'].items():
        _ctrl(o, F + CD.SHADOW_BASE + CD.CTRL_STRIDE * int(idx), d)
    g = _gfx(o, st['gfx'])
    m = 0
    if a.get('matrix'):
        m = o.alloc(64)
        o.write(m, bytes.fromhex(a['matrix']))
    o.null_hits.clear()
    o.call(SYM['chara'], F, g, F + DRO.CHARAS + DRO.CHARA_SIZE * a['chara'], m,
           max_ins=100_000_000)
    idx = sc.charas[a['chara']].index
    out = {'gl': o.gl, 'state': _snapshot(o, g),
           'ctrl': _ctrl_out(o, F + CD.CTRL_BASE + CD.CTRL_STRIDE * idx),
           'filters': [[o.r32(t + 0x68, True), o.r32(t + 0x6c, True)] if t else None
                       for t in texs[idx]], 'null': len(o.null_hits)}
    if str(idx) in st['shadows']:
        out['shadow'] = _ctrl_out(o, F + CD.SHADOW_BASE + CD.CTRL_STRIDE * idx)
    return out


def model_case(case, sine):
    out = CD.model_vector(case, sine)
    return None if out is None else out | {'null': 0}


# ------------------------------------------------------------------ generators ---
def _f(r, *xs):
    return f32(r.choice(xs))


def _rot_free(raw: bytes) -> bytes:
    """The record with every part's rotation 0 (the parts are the last section)."""
    b = bytearray(raw)
    sec = struct.unpack_from('<6i', b, 0)
    for p in range(sec[5], len(b) - 19, 20):
        struct.pack_into('<f', b, p + 0x10, 0.0)
    return bytes(b)


def _rotates(raw: bytes) -> bool:
    sec = struct.unpack_from('<6i', raw, 0)
    return any(struct.unpack_from('<f', raw, p + 0x10)[0] != 0.0
               for p in range(sec[5], len(raw) - 19, 20))


def _n_images(raw):
    sec = struct.unpack_from('<6i', raw, 0)
    return struct.unpack_from('<Ihh', raw, sec[0])


def _tex(r):
    if r.random() < 0.06:
        return None
    d = GO._tex(r, 0 if r.random() < 0.1 else None)
    d['nearest'] = r.choice((0, 1, 1))
    return d


def rand_ctrl(r, keep_rot=False, mode=None):
    want = r.random() < 0.9                    # mostly an animation with drawable parts
    for _ in range(40):
        raw = AO.rand_record(r)
        if not keep_rot:
            raw = _rot_free(raw)
        na, _ns, ni = _n_images(raw)
        anim = r.randrange(na)
        rect = A.anime_rect(A.AnimeData(raw), anim)
        if math.isfinite(rect[2]) == want:
            break
    c = AO._ctrl_bytes(r)
    c[A.C_VISIBLE] = r.choice((1, 1, 1, 1, 1, 1, 1, 0))
    c[A.C_MODE] = mode if mode is not None else r.choice((0, 0, 0, 0, 1))
    struct.pack_into('<i', c, A.C_ANIM, anim)
    struct.pack_into('<i', c, A.C_OVERRIDE, r.choice((-1, -1, -1, -1, r.randrange(na))))
    struct.pack_into('<f', c, A.C_TIME, r.choice((0.0, 1.5, 3.99, 7.0, r.uniform(0, 60))))
    if not keep_rot:
        struct.pack_into('<f', c, A.C_ROT, 0.0)
    for off in (A.C_SCALE1, A.C_SCALE1 + 4, A.C_SCALE1 + 8, A.C_SCALE2, A.C_SCALE2 + 4,
                A.C_SCALE2 + 8):
        struct.pack_into('<f', c, off, r.choice((1.0, 1.0, 1.0, 2.0, 0.5, -1.0)))
    tex = [_tex(r) for _ in range(ni + 1)]
    ntex = r.choice((len(tex), len(tex), len(tex), max(0, len(tex) - 1), 0, len(tex) + 1))
    return {'ctrl': c.hex(), 'rec': raw.hex(), 'half': int(r.random() < 0.2), 'tex': tex,
            'ntex': ntex}


def _sine_needed(d):
    c = bytes.fromhex(d['ctrl'])
    return struct.unpack_from('<f', c, A.C_ROT)[0] != 0.0 or \
        (d.get('rec') and _rotates(bytes.fromhex(d['rec'])))


def _boost(r, w):
    bits = (0x100, 0x100, 0x140, 0x180, 0x40, 0x1100, 0, 1, 0x80, r.getrandbits(16))
    for c in w.pal:
        if r.random() < 0.6:
            w.records[c >> 8][c & 0xff][2] = r.choice(bits)
    for k in range(len(w.effects)):
        if r.random() < 0.4:
            w.effects[k] = r.choice(bits)


def _viewport(r):
    s = r.choice((1.0, 1.0, 1.875, 2.8125, 3.0, 2.0))
    vw, vh = float(int(640 * s)), float(int(384 * s))
    origin = r.choice(((0.0, 0.0), (0.0, 0.0), (60.0, 0.0), (0.0, 36.0)))
    return [vw, vh], list(origin), [f32(640.0 / vw), f32(384.0 / vh)]


def _gfx_state(r, m0, m1):
    st = GO._state(r, 0)
    st.pop('tex')
    st.update({'mode': 0, 'depth': 0, 'stack': [], 'm0': G._arrhex(m0), 'm1': G._arrhex(m1)})
    st['viewport'], st['origin'], st['ratio'] = _viewport(r)
    return st


def _plain(sc, ch):
    """Scroll, camera, shake and offsets out of the way: screen x = px, y = py + 16."""
    sc.scroll = [[0, 0, 0, 0] for _ in sc.scroll]
    sc.cam, sc.shake, sc.mask = (0.0, 0.0), 0, [0] * 6
    ch.ox = ch.oy = 0
    ch.height = 0


def _edge(r, kind, sc, ch, rect, screen):
    """Place the chara on a cull boundary, across the wrap seam or wading near the top."""
    w = sc.world
    half, halfh = rect[2] * 0.5, rect[3] * 0.5
    d = r.choice((0, 0, 1, -1))
    if kind in ('cullx', 'cully', 'wade'):
        _plain(sc, ch)
        if 0 <= ch.layer < len(w.layers):
            w.layers[ch.layer].wrap_x = w.layers[ch.layer].wrap_y = False
    if kind == 'cullx':
        ch.px = int(r.choice((screen[0] + half, -screen[0] - half))) + d
    elif kind == 'cully':
        ch.py = int(r.choice((screen[1] + halfh, -screen[1] - halfh))) + d - 16
    elif kind == 'wade':
        ch.py = r.choice((-216, -208, -200, -193, -192, -180, -170, 100)) - 16
        ch.height = r.choice((0, 0, 8, 15))
        if not (0 <= ch.layer < len(w.layers)) or not (0 <= ch.cx < w.w and 0 <= ch.cy < w.h):
            ch.layer, ch.cx, ch.cy = 0, 0, 0
        if not w.layers:
            w.layers.append(C.Layer(True, False, False, False, False, [0] * (w.w * w.h), None))
        L = w.layers[ch.layer]
        if L.plane and L.flags_plane:
            w.effects[L.flags_plane[ch.cx + w.w * ch.cy]] |= 0x100
        if L.tiles and L.tile:
            t = L.tile[ch.cx + w.w * ch.cy]
            w.records[t >> 8 & 1][t & 0xff][2] = (w.records[t >> 8 & 1][t & 0xff][2] | 0x100) & ~0x40
        if not (L.plane and L.flags_plane) and not (L.tiles and L.tile):
            L.tiles, L.tile = True, [0] * (w.w * w.h)
            w.records[0][0][2] = 0x100
    else:                                       # seam: a wrapping layer, the box off one side
        if not (0 <= ch.layer < len(w.layers)):
            if not w.layers:
                return
            ch.layer = r.randrange(len(w.layers))
        w.layers[ch.layer].wrap_x = True
        sc.scroll[ch.layer + 1][0] = r.choice((0, 0, r.randint(-40, 40)))
        sc.shake = r.choice((0, 0, 2))
        sc.shake_xy = (r.choice((0, r.randint(-8, 8))), sc.shake_xy[1])
        m = 32 * max(1, w.w)
        sc.cam = (0.0, sc.cam[1])
        rem = DO._axis(sc, ch, ch.ox + ch.px, 0, True, w.w, 0.0)
        if r.random() < 0.8:                    # the box reaches past the seam: x + w ≥ M
            ch.px += (m - 1 - rem) - r.randrange(max(1, min(m, int(rect[2]))))
            rem = DO._axis(sc, ch, ch.ox + ch.px, 0, True, w.w, 0.0)
        side = r.choice((1, 1, 1, -1))
        off = r.choice((1 + r.randrange(m), m, m, 0, -r.randrange(max(1, int(half) + 1))))
        cam = rem - side * (screen[0] + half + off)
        sc.cam = (f32(float(int(cam))), sc.cam[1])


def gen_chara(r, view):
    w = CO.rand_world(r)
    _boost(r, w)
    n = len(w.layers)
    W, H = max(1, w.w), max(1, w.h)
    c = r.randrange(64)
    ch = DRO._chara(r, c, n, W, H)
    ch.index = c if r.random() < 0.8 else r.randrange(64)
    ch.flags = (ch.flags | r.choice((0, 0, 8, 0x20, 0x28, 8))) & 0xffffffff
    ch.height = r.choice((0, 0, 8, 15, 16, 24, -4, ch.height))
    ch.py = ch.py if ch.py < 0x10000 else ch.cy * 32 + 16
    scroll = [[r.choice((0, 0, 0, 0, r.randint(-64, 64), r.randint(-1500, 1500))),
               r.choice((0, 0, 0, 0, r.randint(-64, 64), r.randint(-900, 900))), 0, 0]
              for _ in range(n + 2)]
    sc = DO.Scene(w, view, [], 0, scroll, r.choice((0, 0, 0, 2, 1, r.getrandbits(8))),
                  (r.choice((0, 0, r.randint(-8, 8))), r.choice((0, 0, r.randint(-8, 8)))),
                  [r.choice((0, 0, 0, r.getrandbits(32))) for _ in range(6)],
                  (_f(r, 0.0, 0.0, 160.0, 16.5, r.uniform(-200, 300)),
                   _f(r, 0.0, 0.0, 96.0, -7.25, r.uniform(-200, 200))),
                  (1.0, 1.0), 0, None, None, {c: ch})
    rot = r.random() < 0.25
    ctrl = rand_ctrl(r, rot, mode=0 if r.random() < 0.9 else 1)
    shadow = rand_ctrl(r, rot)
    if r.random() < 0.2:
        shadow['rec'] = None
    screen = r.choice(([640.0, 384.0],) * 8 + ([320.0, 192.0], [64.0, 48.0]))
    rect = A.anime_rect(A.AnimeData(bytes.fromhex(ctrl['rec'])),
                        struct.unpack_from('<i', bytes.fromhex(ctrl['ctrl']), A.C_ANIM)[0])
    if math.isfinite(rect[2]) and r.random() < 0.5:
        _edge(r, r.choice(('cullx', 'cully', 'cully', 'seam', 'seam', 'seam', 'wade')), sc, ch,
              rect, screen)
    mv, p = (MO._matrices_2d(r, (640.0, 384.0)) if view == 0 else
             MO._matrices_3d(r, (640.0, 384.0)))
    st = {'scene': DO.scene_json(sc),
          'screen': screen,
          'zoom': r.choice(([1.0, 1.0, 1.0],) * 3 + ([2.0, 2.0, 1.0], [0.5, 0.5, 1.0],
                                                     [1.5, 1.5, 1.5], [2.0, 1.0, 1.0],
                                                     [1.0, 0.5, 2.0])),
          'fade': [_f(r, 0.0, 16.0, 100.0, 1000.0, 2048.0), _f(r, 2048.0, 500.0, 0.0, 64.0),
                   _f(r, 0.0, 10.0, 300.0, 1024.0, r.uniform(0, 2000))],
          'extra': {str(c): [r.choice((0, 0, 0, 0, 0, 1, 1, -1)),
                             r.choice((0, 1, 2, 3, 4, 8, 255, -3, r.randrange(300)))]},
          'ctrls': {str(ch.index): ctrl}, 'shadows': {str(ch.index): shadow},
          'gfx': _gfx_state(r, mv, p)}
    if r.random() < 0.3:
        b = bytearray.fromhex(st['scene']['world']['const'])
        b[CD.ALPHA_DEN] = r.choice((0, 1, 4, 8, 16, 255))
        st['scene']['world']['const'] = b.hex()
    st['sine'] = bool(_sine_needed(ctrl) or _sine_needed(shadow))
    a = {'chara': c, 'matrix': G._arrhex(GO._mat(r)) if r.random() < 0.4 else None}
    case = {'case': 'chara2d' if view == 0 else 'chara3d', 'args': a, 'state': st}
    try:
        CD.model_vector(case, SineTable.approximate() if st['sine'] else None)
    except ValueError:
        return gen_chara(r, view)
    return case


def gen_chara2d(r):
    return gen_chara(r, 0)


def gen_chara3d(r):
    return gen_chara(r, 1)


def gen_unproj1(r):
    for _ in range(100):
        st = {'gfx': _gfx_state(r, GO._mat(r), GO._mat(r))}
        pts = [[_f(r, 0.0, 1.0, -16.0, 320.0, GO._rf(r) * 64) for _ in range(3)]
               for _ in range(r.choice((1, 3, 6)))]
        case = {'case': 'unproj1', 'args': {'points': pts}, 'state': st}
        out = CD.model_vector(case)['out']
        if all(math.isfinite(v) for h in out for v in G._unarr(h)):
            return case
    raise RuntimeError('no finite unprojection')


def gen_scissor(r):
    st = {'gfx': _gfx_state(r, G.identity(), G.identity())}
    if r.random() < 0.3:
        st['gfx']['ratio'] = [_f(r, 1.0, 0.5, 0.333333, 2.0, r.uniform(0.2, 3)) for _ in range(2)]
    ops = []
    for _ in range(r.choice((1, 2, 4))):
        if r.random() < 0.75:
            ops.append(['set', r.choice((0, 0, 7, -10, r.randint(-100, 700))),
                        r.choice((0, 100, 192, 383, -5, r.randint(-100, 500))),
                        r.choice((640, 640, 0, 1, r.randint(-50, 800))),
                        r.choice((384, 192, 0, 1, 93, r.randint(-50, 500))), r.choice((0, 0, 1, 3))])
        else:
            ops.append(['reset'])
    return {'case': 'scissor', 'args': {'ops': ops}, 'state': st}


GEN = {'unproj1': gen_unproj1, 'scissor': gen_scissor, 'chara2d': gen_chara2d,
       'chara3d': gen_chara3d}
EXPORT_N = {'unproj1': 40, 'scissor': 60, 'chara2d': 200, 'chara3d': 120}


def run(o, case):
    return arm_case(o, case), model_case(case, o.sine)


def _diff_keys(got, exp):
    out = {}
    for k in set(got) | set(exp or {}):
        g, e = got.get(k), (exp or {}).get(k)
        if g == e:
            continue
        if k == 'gl' and isinstance(g, list) and isinstance(e, list):
            i = next((j for j in range(min(len(g), len(e))) if g[j] != e[j]), min(len(g), len(e)))
            out[k] = (i, str(g[i:i + 2])[:600], str(e[i:i + 2])[:600], len(g), len(e))
        else:
            out[k] = (str(g)[:600], str(e)[:600])
    return out


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(CD.FAMILIES)
    total = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        bad, first, drawn = 0, None, 0
        for _ in range(a.n):
            case = GEN[fam](r)
            try:
                got, exp = run(o, case)
            except Exception:                              # noqa: BLE001
                import traceback
                got, exp = {'error': traceback.format_exc()[-1500:]}, {}
            if fam.startswith('chara') and any(c[0] == 'glDrawArrays' for c in got.get('gl', [])):
                drawn += 1
            if got != exp:
                bad += 1
                if first is None:
                    first = (str(case['args'])[:200], _diff_keys(got, exp))
        total += bad
        extra = f' ({drawn} drew)' if fam.startswith('chara') else ''
        print(f'{fam:8s} {a.n - bad:5d}/{a.n} match{extra}', flush=True)
        if first:
            print('   first:', str(first)[:4000])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': CD.SCHEMA,
           'about': 'Synthetic field scenes + the OpenGL ES calls of the ORIGINAL FFD Android '
                    'FieldClass::DrawChara (libjniproxy.so arm64 under Unicorn, '
                    'tools/charadraw_oracle.py); vectors marked "sine" replay only with the '
                    'sine table of a libjniproxy.so. No game data. Replay: tests/test_chara_draw.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in CD.FAMILIES:
        r = random.Random(f'{a.seed}:{fam}')
        for _ in range(EXPORT_N[fam]):
            case = GEN[fam](r)
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {_diff_keys(got, exp)}')
            got.pop('null')
            case['expect'] = got
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


def _plain_ctrl(anim, time):
    c = bytearray(A.CTRL_SIZE)
    c[A.C_VISIBLE] = 1
    for off in (A.C_SCALE2, A.C_SCALE2 + 4, A.C_SCALE2 + 8, A.C_SCALE1, A.C_SCALE1 + 4,
                A.C_SCALE1 + 8):
        struct.pack_into('<f', c, off, 1.0)
    struct.pack_into('<i', c, A.C_ANIM, anim)
    struct.pack_into('<i', c, A.C_OVERRIDE, -1)
    struct.pack_into('<f', c, A.C_TIME, float(time))
    struct.pack_into('<I', c, A.C_COLOUR, 0xffffffff)
    return c.hex()


def _retail_tex(n):
    return [dict(G.Tex(1 + k, pw=256, ph=256).as_dict(), nearest=1) for k in range(n + 1)]


def _retail_gfx(view, big):
    size = (640.0, 384.0)
    mv, p = (MO._matrices_2d(random.Random(0), size, 1.0) if view == 0 else
             MO._matrices_3d(random.Random(3), size))
    st = GO._state(random.Random(1), 0)
    st.pop('tex')
    st.update({'mode': 0, 'depth': 0, 'stack': [], 'm0': G._arrhex(mv), 'm1': G._arrhex(p)})
    if big:                                     # a 1920 × 1080 screen: s = 2.8125, letterboxed
        st.update({'viewport': [1800.0, 1080.0], 'origin': [60.0, 0.0],
                   'ratio': [f32(640.0 / 1800.0), f32(384.0 / 1080.0)]})
    else:
        st.update({'viewport': [640.0, 384.0], 'origin': [0.0, 0.0], 'ratio': [1.0, 1.0]})
    return st


def _retail_case(view, world, ch, cam, rec_hex, n_images, anim, time, big, level=10):
    sc = DO.Scene(world, view, [], 0, [[0, 0, 0, 0] for _ in range(len(world.layers) + 2)],
                  0, (0, 0), [0] * 6, cam, (1.0, 1.0), 0, None, None, {0: ch})
    ctrl = {'ctrl': _plain_ctrl(anim, time), 'rec': rec_hex, 'half': 0,
            'tex': _retail_tex(n_images)}
    st = {'scene': DO.scene_json(sc), 'screen': [640.0, 384.0], 'zoom': [1.0, 1.0, 1.0],
          'fade': [0.0, 2048.0, 16.0], 'extra': {'0': [0, level]},
          'ctrls': {'0': ctrl}, 'shadows': {'0': dict(ctrl)}, 'gfx': _retail_gfx(view, big),
          'sine': True}
    return {'case': 'chara2d' if view == 0 else 'chara3d', 'args': {'chara': 0, 'matrix': None},
            'state': st}


def cmd_retail(o, a):
    """Every animation of field_anm.dat drawn as a chara (2D at three points, with and without
    shadow and wading, on a 640 × 384 and a letterboxed 1920 × 1080 screen; 3D once), then every
    retail map with a chara on each hidden / wading cell and on a sample of the others.  Diff
    only: nothing is written."""
    from ffd.android_export.ffsmith_bake import _FolderFiles, iter_android_maps
    from ffd.field.map_header import load_map_info
    files = _FolderFiles(a.obb)
    raw = files['field_anm.dat']
    capk, const = files['capk.dat'], files['field_constant.dat']
    recs = AO._retail_records(raw, True)
    offs = sorted(off for _b, _e, off in recs) + [len(raw)]
    r = random.Random(a.seed)
    n = bad = drew = 0

    def check(case, tag):
        nonlocal n, bad, drew
        got, exp = run(o, case)
        n += 1
        drew += any(c[0] == 'glDrawArrays' for c in exp['gl'])
        if got != exp:
            bad += 1
            if bad <= 3:
                print('differs:', tag, _diff_keys(got, exp))
    const_b = bytearray(const)
    one = C.ChipWorld(1, 1, [C.Layer(True, False, False, False, False, [0], None)],
                      const=bytes(const_b))
    wet = C.ChipWorld(1, 1, [C.Layer(True, False, False, False, False, [0], None)],
                      const=bytes(const_b))
    wet.records[0][0][2] = 0x100
    first = None
    if a.part in ('all', 'anm'):
        for _b, k, off in recs:
            rec = raw[off:offs[offs.index(off) + 1]]
            ad = A.AnimeData(rec)
            for anim in range(ad.n_anims):
                span = max(1, ad.total_duration(anim))
                for (px, py), world, flags, big in (((0, -16), one, 0xc00, False),
                                                    ((-300, -150), wet, 0xc08, True),
                                                    ((300, 170), wet, 0xc08, False)):
                    for time in (0, span // 2, span + 3):
                        ch = DO.Chara(flags, 0, 0, 0, 0, 0, 0, 0, px, py, 0)
                        check(_retail_case(0, world, ch, (0.0, 0.0), rec.hex(), ad.n_images,
                                           anim, time, big), ('anm', k, anim, px, time))
                ch = DO.Chara(0xc08, 0, 0, 0, 8, 0, 0, 0, 0, -16, 0)
                check(_retail_case(1, wet, ch, (0.0, 0.0), rec.hex(), ad.n_images, anim, 0,
                                   False), ('anm3d', k, anim))
        print(f'field_anm: {len(recs)} records, {n} draws ({drew} drew), {bad} differences',
              flush=True)
    if a.part in ('all', 'maps'):
        for _b, _k, off in recs:                # the first record with a drawable animation
            rec = raw[off:offs[offs.index(off) + 1]]
            ad = A.AnimeData(rec)
            anims = [i for i in range(ad.n_anims) if math.isfinite(A.anime_rect(ad, i)[2])]
            if anims:
                first = (rec.hex(), ad.n_images, anims[0])
                break
        n0, k = n, 0
        o.setup()                               # the flag table and the .so words after it
        table = list(struct.unpack('<256I', o.read(o.syms[CO.EFFECT_SYM], 1024)))
        for _g, _p, _mid, chunk in iter_android_maps(files):
            k += 1
            if k <= a.start or k > a.start + a.count:
                continue
            w = MO.retail_world(load_map_info(bytes(chunk[4:])), capk, const)
            w.effects = table                   # a plane byte past the 19 entries reads on
            cells = []
            ok = [k for k, L in enumerate(w.layers)       # (a plane without data is never read)
                  if L.tiles and (not L.plane or L.flags_plane is not None)]
            if not ok:
                continue
            for layer in ok:
                for y in range(w.h):
                    for x in range(w.w):
                        f = C.floor_attribute_of_position(w, layer, x, y)
                        if f & 0x140:
                            cells.append((layer, x, y))
            r.shuffle(cells)
            cells = cells[:a.per_map] + [(r.choice(ok), r.randrange(max(1, w.w)),
                                          r.randrange(max(1, w.h))) for _ in range(4)]
            for layer, x, y in cells:
                px, py = 32 * x + 16, 32 * y + 16
                ch = DO.Chara(0xc08, layer, x, y, r.choice((0, 0, 8, 16)), 0, 0, 0, px, py, 0)
                cam = (f32(float(px + r.randint(-200, 200))), f32(float(py + r.randint(-120, 120))))
                check(_retail_case(r.choice((0, 0, 0, 1)), w, ch, cam, first[0], first[1],
                                   first[2], r.randrange(8), r.random() < 0.3,
                                   r.choice((10, 10, 4))), ('map', k, layer, x, y))
        print(f'maps {a.start}..{min(k, a.start + a.count)}: {n - n0} draws, {bad} differences '
              f'in total ({drew} drew)', flush=True)
    return bad


def project_vector(v):
    """One chara2d / chara3d vector as the engine-level decision (``export-engine``)."""
    st, a = v['state'], v['args']
    cv = CD.view_of(st)
    ch = cv.scene.charas[a['chara']]
    ct = cv.ctrls[CD._s32(ch.index)]
    rect = A.anime_rect(ct.ad, ct.anim())
    p = CD.screen_point(cv, ch, rect)
    state, level = cv.extra.get(a['chara'], (0, 0))
    return {'case': v['case'], 'chara': a['chara'], 'scene': st['scene'],
            'screen': list(cv.screen), 'rect': [float(x) for x in rect], 'state': state,
            'level': level, 'expect': None if p is None else list(p),
            'drawn': int(p is not None and CD._s32(state) != -1)}


def cmd_export_engine(a):
    with open(a.fixture, 'rb') as fh:
        raw = fh.read()
    data = json.loads(raw)
    from ffd import __version__
    out = {'schema': 'ffsmith.field.chara_draw/1',
           'about': 'Engine-level projection of FFOracle chara_draw_vectors.json (synthetic; '
                    'docs/formats/maps.md "Drawing a chara" steps 1-6): the outer DrawChara '
                    'decision. Generated by tools/charadraw_oracle.py export-engine; do not edit.',
           'source': {'fixture': os.path.basename(a.fixture), 'sha256': hashlib.sha256(raw).hexdigest(),
                      'fforacle': __version__, 'schema': data['schema'], 'so_sha256': data['so_sha256']},
           'records': [project_vector(v) for v in data['vectors'] if v['case'] in ('chara2d', 'chara3d')]}
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['records'])} records")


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
                                                 'chara_draw_vectors.json'))
    p = sub.add_parser('retail')
    p.add_argument('--obb', required=True, help='folder with field_anm.dat, capk.dat, '
                                                'field_constant.dat, mpkh*.dat, mpk*_*.dat')
    p.add_argument('--part', choices=('all', 'anm', 'maps'), default='all')
    p.add_argument('--start', type=int, default=0)
    p.add_argument('--count', type=int, default=100000)
    p.add_argument('--per-map', type=int, default=24)
    p.add_argument('--seed', type=int, default=1)
    p = sub.add_parser('export-engine', help='project the vectors for an engine (no ARM needed)')
    p.add_argument('--fixture', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                     'chara_draw_vectors.json'))
    p.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    if a.cmd == 'export-engine':
        cmd_export_engine(a)
        return 0
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = CharaDrawOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    if a.cmd == 'retail':
        return 1 if cmd_retail(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
