#!/usr/bin/env python3
"""draworder_oracle.py — the ORIGINAL field draw order under emulation, diffed against
``ffd/field/draw_order.py``.

``FieldClass::SortIndexOfChara`` runs natively with ``GameClass::IndexSort``,
``IsShakeTargetOfChara`` (+ ``IndexToOffset`` / ``IndexToBit``),
``MtxGraphics3D::UnProjectRatio`` and ``vector4::Mul`` on a synthetic FieldClass: a chip world
(``tools/chip_oracle.py`` layout: layers, chip records, the flag table, ``field_constant.dat``),
effect controllers, per-layer scroll records, shake state, camera, zoom, two unprojection
matrices and 64 charas.

* ``indexsort`` — ``GameClass::IndexSort`` alone (keys with ties, both directions);
* ``unproject`` — ``MtxGraphics3D::UnProjectRatio`` alone: s0..s3 as binary32 bits;
* ``sort2d`` / ``sort3d`` — ``SortIndexOfChara`` in view mode 0 / 1: the sorted index array
  and the sorted keys (read back from the routine's dead stack frame);
* ``drawall`` — ``DrawMapAll`` with ``MtxEfcCtrl::Draw``, ``DrawMapChips``, ``DrawChara`` and
  ``SetDepthTest`` logged.

No game data: every table is synthetic.

    python tools/draworder_oracle.py diff [--n N] [--family F]
    python tools/draworder_oracle.py export-vectors [--out FILE]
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
from ffd.effects.keyframe import f32  # noqa: E402
from ffd.field import chips as C  # noqa: E402
from ffd.field import draw_order as DO  # noqa: E402

FN = '_ZN10FieldClass'
SYM = {
    'sort': FN + '16SortIndexOfCharaEP13MtxGraphics3D8intarray',
    'drawall': FN + '10DrawMapAllEP13MtxGraphics3DP8matrix44',
    'indexsort': '_ZN9GameClass9IndexSortE8intarrayS0_b',
    'unproject': '_ZN13MtxGraphics3D14UnProjectRatioER7vector3',
}
NATIVE = tuple(SYM.values()) + (FN + '20IsShakeTargetOfCharaEPi', FN + '13IndexToOffsetEi',
                                FN + '10IndexToBitEi', '_ZN7vector43MulER8matrix44')
DRAWS = {'_ZN10MtxEfcCtrl4DrawER13MtxGraphics3DP8matrix44': 'efc',
         FN + '12DrawMapChipsEP13MtxGraphics3Diii': 'chips',
         FN + '9DrawCharaEP13MtxGraphics3DPiP8matrix44': 'chara',
         '_ZN13MtxGraphics3D12SetDepthTestEb': 'depth'}
FC_VIEW, FC_EFC_N, FC_EFC, FC_THRESH, FC_SCROLL = 0xaf0, 0xe460, 0xdc60, 0xdc2c, 0xdba8
FC_SHAKE, FC_SHAKE_XY, FC_MASK, FC_CAM, FC_ZOOM = 0xda78, 0xda88, 0xda98, 0xfc14, 0xdbb8
CHARAS, CHARA_SIZE = 0xc68, 200
ENTRY_SP = STACK + STACK_SZ - 0x1000
KEYS_AT = ENTRY_SP - 0x590            # SortIndexOfChara: sp0 − 0x70 − 0x550 + 0x30

if HAVE_DEPS:
    import chip_oracle as CO  # noqa: E402

    class DrawOrderOracle(CO.ChipOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = NATIVE
            self.arg_count = 6

        def is_native(self, name):
            return name in self.native
else:                                                   # pragma: no cover
    DrawOrderOracle = None


# ------------------------------------------------------------------ harness side ---
def _f32w(o, a, v):
    o.write(a, struct.pack('<f', v))


def install_scene(o, sc: DO.Scene):
    """The chip world (``chip_oracle.install``) plus everything ``SortIndexOfChara`` reads."""
    CO.install(o, sc.world)
    F, A = o.F, o.A
    o.w32(F + FC_VIEW, sc.view)
    o.w32(F + FC_EFC_N, len(sc.effects))
    o.efc = {}
    for i, order in enumerate(sc.effects):
        e = o.alloc(0x120)
        o.w32(e + 0x11c, order)
        o.w64(F + FC_EFC + 8 * i, e)
        o.efc[e] = i
    o.w32(F + FC_THRESH, sc.threshold)
    sp = o.alloc(0x30 * len(sc.scroll))
    for k, s in enumerate(sc.scroll):
        o.w32(sp + 0x30 * k, s[0]); o.w32(sp + 0x30 * k + 4, s[1])
        o.w32(sp + 0x30 * k + 0x28, s[2]); o.w32(sp + 0x30 * k + 0x2c, s[3])
    o.w64(F + FC_SCROLL, sp + 0x30)                   # scroll[0] is layer −1
    o.w32(F + FC_SHAKE, sc.shake)
    o.w32(F + FC_SHAKE_XY, sc.shake_xy[0]); o.w32(F + FC_SHAKE_XY + 4, sc.shake_xy[1])
    for k, v in enumerate(sc.mask):
        o.w32(F + FC_MASK + 4 * k, v)
    _f32w(o, F + FC_CAM, sc.cam[0]); _f32w(o, F + FC_CAM + 4, sc.cam[1])
    _f32w(o, F + FC_ZOOM, sc.zoom[0]); _f32w(o, F + FC_ZOOM + 4, sc.zoom[1])
    o.w32(A + 8, sc.app)
    o.charas = {}
    for c in range(DO.N_CHARAS):
        a = F + CHARAS + CHARA_SIZE * c
        o.charas[a] = c
        ch = sc.charas.get(c)
        if ch is None:
            continue
        for off, v in zip(DO.Chara.OFFSETS, ch.as_list()):
            o.w32(a + off, v)
    g = o.alloc(0x100)
    o.write(g + 0x1c, struct.pack('<16f', *sc.m1))
    o.write(g + 0x5c, struct.pack('<16f', *sc.m2))
    return g


def _ints_at(o, a, n):
    return [o.r32(a + 4 * k, True) for k in range(n)]


def arm_case(o, case):
    fam, a = case['case'], case['args']
    if fam == 'indexsort':
        o.setup()
        n = len(a['keys'])
        kp, ip = o.alloc(4 * n + 16), o.alloc(4 * n + 16)
        o.write(kp, struct.pack(f'<{n}i', *a['keys']))
        o.write(ip, struct.pack(f'<{n}i', *a['idx']))
        o.call(SYM['indexsort'], o.A, kp, n, ip, n, int(a['asc']))
        return {'keys': _ints_at(o, kp, n), 'idx': _ints_at(o, ip, n), 'null': 0}
    if fam == 'unproject':
        o.setup()
        g = o.alloc(0x100)
        o.write(g + 0x1c, bytes.fromhex(a['m1']))
        o.write(g + 0x5c, bytes.fromhex(a['m2']))
        v = o.alloc(16)
        o.write(v, bytes.fromhex(a['v']))
        o.call(SYM['unproject'], g, v)
        from unicorn.arm64_const import (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2,
                                         UC_ARM64_REG_S3)
        out = b''.join(struct.pack('<I', o.uc.reg_read(r) & 0xffffffff)
                       for r in (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2,
                                 UC_ARM64_REG_S3))
        return {'out': out.hex(), 'null': 0}
    sc = DO.scene_of(case['state'])
    g = install_scene(o, sc)
    o.null_hits.clear()
    if fam == 'drawall':
        ops = []
        for sym, name in DRAWS.items():
            def f(args, name=name):
                if name == 'efc':
                    ops.append(['efc', o.efc.get(args[0], -1)])
                elif name == 'chips':
                    ops.append(['chips'] + [o.s32(x) for x in args[2:5]])
                elif name == 'chara':
                    ops.append(['chara', o.charas.get(args[2], -1)])
                else:
                    ops.append(['depth'] if (args[1] & 0xff) == 0 else ['depth', 1])
                return 0
            o.retval[sym] = f
        o.native = NATIVE + (SYM['sort'],)
        try:
            o.call(SYM['drawall'], o.F, g, o.alloc(0x40), max_ins=50_000_000)
        finally:
            o.native = NATIVE
        return {'draw': ops, 'null': len(o.null_hits)}
    ip = o.alloc(4 * DO.N_SLOTS + 16)
    o.call(SYM['sort'], o.F, g, ip, DO.N_SLOTS, max_ins=50_000_000)
    return {'idx': _ints_at(o, ip, DO.N_SLOTS), 'keys': _ints_at(o, KEYS_AT, DO.N_SLOTS),
            'null': len(o.null_hits)}


def model_case(case):
    return DO.model_vector(case) | {'null': 0}


# ------------------------------------------------------------------ generators ---
def _f(r, *xs):
    return f32(r.choice(xs))


def _rand_f(r):
    """A binary32 with a varied exponent and a full mantissa."""
    return f32(r.choice((1, -1)) * r.uniform(1, 2) * 2.0 ** r.randint(-12, 8))


def rand_matrices(r, kind=None):
    """(m1, m2): mostly a perspective-like pair whose z / w lands in [0, 1] for typical charas;
    some fully random, some with w = 0."""
    kind = kind or r.choice(('ratio', 'ratio', 'ratio', 'persp', 'random', 'wzero'))
    m1 = [1.0 if i % 5 == 0 else 0.0 for i in range(16)]
    m2 = [0.0] * 16
    if kind == 'random':
        return [_rand_f(r) for _ in range(16)], [_rand_f(r) for _ in range(16)]
    for i in (0, 5, 10):
        m1[i] = _f(r, 1.0, 1.0, 0.5, 2.0, 1 / 320, -1.0, _rand_f(r))
    for i in (12, 13, 14):
        m1[i] = _f(r, 0.0, 0.0, 0.25, -3.5, _rand_f(r))
    if r.random() < 0.3:
        for i in r.sample(range(12), 3):
            m1[i] = _rand_f(r) / 64
    for i in (0, 1, 4, 5, 8, 9, 12, 13):
        m2[i] = _f(r, 0.0, 1.0, _rand_f(r))
    m2[2], m2[6] = _f(r, 0.0, 1 / 2048, -1 / 2048, _rand_f(r) / 4096), \
        _f(r, 0.0, 1 / 2048, -1 / 1024, _rand_f(r) / 4096)
    m2[10], m2[14] = _f(r, 0.0, 1 / 256, -1 / 256, _rand_f(r) / 1024), _f(r, 0.5, 0.25, 0.75,
                                                                          0.999, 0.0, 1.0)
    if kind == 'persp':
        m2[3], m2[7], m2[11], m2[15] = 0.0, _f(r, 0.0, 1 / 4096), _f(r, -1 / 512, 1 / 512), 1.0
    elif kind == 'wzero':
        m2[2] = m2[6] = m2[10] = m2[14] = _f(r, 0.0, 0.0, 1.0)
    else:
        m2[15] = _f(r, 1.0, 1.0, 2.0, 0.5)
    return m1, m2


def _boost(r, w: C.ChipWorld):
    """Give some chips and plane values the weight / hide bits."""
    bits = (0x80, 0x1000, 0x2000, 0x1080, 0x3000, 0x2080, 0x40, 0x41, 0, 1, r.getrandbits(16))
    for c in w.pal:
        if r.random() < 0.6:
            w.records[c >> 8][c & 0xff][2] = r.choice(bits)
    for k in range(len(w.effects)):
        if r.random() < 0.4:
            w.effects[k] = r.choice(bits)


def _chara(r, c, n, W, H):
    flags = r.choice((0xc00, 0xc00, 0xc00, 0xc00 | r.getrandbits(16), 0x400, 0x800,
                      r.getrandbits(16) | 0xc00, 0))
    layer = r.choice((0, 0, min(1, n), min(2, n), -1, n, r.randrange(max(1, n))))
    cx = r.choice((r.randrange(W), r.randrange(W), -1, W))
    cy = r.choice((r.randrange(H), r.randrange(H), -1, H))
    px = cx * 32 + 16 + r.choice((0, 0, r.randint(-31, 31)))
    py = cy * 32 + 16 + r.choice((0, 0, r.randint(-31, 31), 0x7fffffef - cy * 32))
    return DO.Chara(flags, layer, cx, cy, r.choice((0, 0, 8, 16, -4, r.randrange(64))),
                    r.randrange(16), r.choice((0, 0, r.randint(-8, 8))),
                    r.choice((0, 0, -16, r.randint(-8, 8))), px, py,
                    r.choice((c, c, r.randrange(64), -r.randrange(1, 97), r.randrange(64, 96))))


def rand_scene(r, view, edge=None):
    w = CO.rand_world(r)
    _boost(r, w)
    n = len(w.layers)
    if edge == 'zero':                       # a 0-wide or 0-high map: the wrap divides by 0
        if r.random() < 0.5:
            w.w = 0
        else:
            w.h = 0
        for L in w.layers:
            L.wrap_x = L.wrap_y = True
            L.tile = [] if L.tile is not None else None
            L.flags_plane = [] if L.flags_plane is not None else None
    if edge == 'full':
        while len(w.layers) < 4:
            w.layers.append(C.Layer(True, False, False, False, False, [0] * (w.w * w.h), None))
        for L in w.layers:
            if not L.tiles:
                L.tiles, L.tile = True, L.tile or [0] * (w.w * w.h)
        n = len(w.layers)
    n_efc = {'full': 256, 'empty': 0}.get(edge, r.choice((0, 1, 2, 5, 12, r.randrange(40))))
    order_pool = [0, 1, 2, -1, 3, r.randrange(100), r.getrandbits(16) - 0x8000]
    if edge == 'over':
        order_pool += [0x0fff, 0x1000, 0x7fff, -0x8000]
    effects = [r.choice(order_pool) for _ in range(n_efc)]
    scroll = [[r.choice((0, 0, r.randint(-2000, 2000))), r.choice((0, 0, r.randint(-2000, 2000))),
               r.getrandbits(8), r.choice((0, 1, 2, -1))] for _ in range(n + 2)]
    m1, m2 = rand_matrices(r, 'wzero' if edge == 'nan' else None)
    W, H = max(1, w.w), max(1, w.h)
    if edge == 'empty':
        charas = {}
    else:
        if edge in ('full', 'ties', 'shake'):
            ids = list(range(64))
        else:
            ids = r.sample(range(64), r.choice((0, 1, 3, 8, 20, 40, 64)))
        charas = {c: _chara(r, c, n, W, H) for c in ids}
        if edge == 'full':
            for k, w_rec in enumerate(w.records):
                for rec in w_rec:
                    rec[2] &= ~0x40
            w.effects = [v & ~0x40 for v in w.effects]
            for ch in charas.values():
                ch.flags |= 0xc00
        if edge == 'ties':
            for ch in charas.values():
                ch.py, ch.prio, ch.layer = 48, 0, 0
            effects = [0] * len(effects)
    sc = DO.Scene(w, view, effects,
                  r.choice((-1, 0, 1, 2, n, r.randint(-2, 5))), scroll,
                  r.choice((0, 0, 0, 2, 1, 3, r.getrandbits(8))),
                  (r.choice((0, 0, r.randint(-8, 8))), r.choice((0, 0, r.randint(-8, 8)))),
                  [r.choice((0, 0, 0, r.getrandbits(32), 1 << r.randrange(32))) for _ in range(6)],
                  (_f(r, 0.0, 160.0, 320.0, -12.5, r.uniform(-500, 500), 320.75),
                   _f(r, 0.0, 120.0, 192.0, -7.25, r.uniform(-500, 500))),
                  (_f(r, 1.0, 1.0, 2.0, 0.5, 1.5, r.uniform(0.25, 3)),
                   _f(r, 1.0, 1.0, 2.0, 0.5, 1.5, r.uniform(0.25, 3))),
                  r.choice((0, 1, 1, 2)), m1, m2, charas)
    if edge == 'shake':                      # mask words / bits at the word boundaries
        sc.shake, sc.shake_xy = 0, (5, 9)
        sc.mask = [r.getrandbits(32) for _ in range(6)]
        for ch in sc.charas.values():
            ch.index = r.choice((31, 32, 33, 63, 64, 65, -1, -31, -32, -33, -64, -65, 0, 95))
    if edge == 'full' and view == 1:
        sc.m1, sc.m2 = [1.0 if i % 5 == 0 else 0.0 for i in range(16)], [0.0] * 16
        sc.m2[14] = sc.m2[15] = 0.5                      # every ratio = 1
    return sc


EDGES = ('full', 'empty', 'ties', 'over', 'nan', 'zero', 'shake', 'shake')


def _scene_case(r, fam, edge=None):
    view = {'sort2d': 0, 'sort3d': 1}.get(fam, r.choice((0, 1)))
    if edge == 'nan' and view == 0:
        edge = None
    sc = rand_scene(r, view, edge)
    case = {'case': fam, 'args': {'edge': edge}, 'state': DO.scene_json(sc)}
    return case


def gen_sort2d(r, edge=None):
    return _scene_case(r, 'sort2d', edge)


def gen_sort3d(r, edge=None):
    return _scene_case(r, 'sort3d', edge)


def gen_drawall(r, edge=None):
    return _scene_case(r, 'drawall', edge)


def gen_indexsort(r, edge=None):
    n = r.choice((0, 1, 2, 3, 5, 8, 17, 40))
    pool = [0, 1, -1, 2, 0x0fffffff, -0x80000000, 0x7fffffff, r.getrandbits(31),
            -r.getrandbits(31), 7, 7, 7]
    keys = [r.choice(pool) for _ in range(n)]
    idx = r.sample(range(1000), n) if r.random() < 0.7 else [r.choice((-1, 0, 5)) for _ in range(n)]
    return {'case': 'indexsort', 'args': {'keys': keys, 'idx': idx, 'asc': r.choice((0, 1, 1))},
            'state': {}}


def gen_unproject(r, edge=None):
    m1, m2 = rand_matrices(r, r.choice(('ratio', 'persp', 'random', 'random')))
    v = [f32(r.choice((0.0, r.uniform(-1000, 1000), _rand_f(r), r.randint(-640, 640))))
         for _ in range(2)] + [f32(r.choice((0.0, -8.0, -r.randrange(64), _rand_f(r))))]
    return {'case': 'unproject',
            'args': {'m1': struct.pack('<16f', *m1).hex(), 'm2': struct.pack('<16f', *m2).hex(),
                     'v': struct.pack('<3f', *v).hex()}, 'state': {}}


GEN = {'indexsort': gen_indexsort, 'unproject': gen_unproject, 'sort2d': gen_sort2d,
       'sort3d': gen_sort3d, 'drawall': gen_drawall}
EXPORT_N = {'indexsort': 80, 'unproject': 120, 'sort2d': 70, 'sort3d': 90, 'drawall': 50}


def run(o, case):
    return arm_case(o, case), model_case(case)


def _cases(r, fam, n):
    cases = []
    if fam in ('sort2d', 'sort3d', 'drawall'):
        cases = [GEN[fam](r, e) for e in EDGES]
    return cases + [GEN[fam](r) for _ in range(max(0, n - len(cases)))]


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(DO.FAMILIES)
    total = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        bad, first = 0, None
        cases = _cases(r, fam, a.n)
        for case in cases:
            try:
                got, exp = run(o, case)
            except Exception as e:                       # noqa: BLE001
                got, exp = {'error': repr(e)}, {}
            if got != exp:
                bad += 1
                if first is None:
                    keys = [k for k in set(got) | set(exp) if got.get(k) != exp.get(k)]
                    first = (case['args'], {k: (str(got.get(k))[:900], str(exp.get(k))[:900])
                                            for k in keys})
        total += bad
        print(f'{fam:10s} {len(cases) - bad:5d}/{len(cases)} match', flush=True)
        if first:
            print('   first:', str(first)[:4000])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': DO.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android field draw order '
                    '(libjniproxy.so arm64 under Unicorn, tools/draworder_oracle.py). No game '
                    'data. Replay: tests/test_draw_order.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in DO.FAMILIES:
        r = random.Random(f'{a.seed}:{fam}')
        for case in _cases(r, fam, EXPORT_N[fam]):
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam} ({case["args"]})')
            got.pop('null')
            case['expect'] = got
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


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
                                                 'draw_order_vectors.json'))
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = DrawOrderOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
