#!/usr/bin/env python3
"""minimap_oracle.py — the Android field mini-map against the ORIGINAL ARM64 code (Unicorn).

Built on ``tools/menutext_oracle.py`` (the GameClass image, the graphics, the recorded calls):
each case adds a ``FieldClass`` image (``ffd.field.minimap.FC``) with the map's size, its layer
records (the loop flags), 64 charas, the events and ``field_constant``, runs a program of
mini-map routines natively and compares the GL calls (the fills through ``GameClass::FillRect``;
the map image a recorded ``DrawImage``), the injected calls and every byte of the world with
``ffd.field.minimap`` (``ffd.field.minimap_vectors``).  ``CheckEventAppear``,
``GetEventPosition``, ``IsFlagEnabled``, ``GetReferenceVariable``, ``GetCharaOfEventID`` and
``GetTexture`` are answered from the case.  Nothing from the binary is stored.

    python tools/minimap_oracle.py diff --n 100
    python tools/minimap_oracle.py export-vectors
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

import menutext_oracle as MT  # noqa: E402
import text_oracle as TO  # noqa: E402
from arm_harness import DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.field import minimap as MM  # noqa: E402
from ffd.field import minimap_vectors as MV2  # noqa: E402
from ffd.menus import mem as M  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(HERE), 'tests', 'fixtures', 'minimap_vectors.json')
F_ = '_ZN10FieldClass'
G3D = 'EP13MtxGraphics3D'
FSYM = {
    'init': F_ + '11InitMiniMapEv', 'move': F_ + '11MoveMiniMapEv',
    'startx': F_ + '16GetMiniMapStartXEv', 'starty': F_ + '16GetMiniMapStartYEv',
    'rangex': F_ + '16GetMiniMapRangeXEv', 'rangey': F_ + '16GetMiniMapRangeYEv',
    'valid': F_ + '19IsValidMiniMapRangeEiiii', 'distx': F_ + '19GetMiniMapDistanceXEPii',
    'disty': F_ + '19GetMiniMapDistanceYEPii', 'visible': F_ + '16IsMiniMapVisibleEv',
    'positions': F_ + '24GetMiniMapFloorPositionsEv', 'floor': F_ + '18DrawMiniMapOfFloor' + G3D,
    'events': F_ + '18DrawMiniMapOfEvent' + G3D, 'player': F_ + '19DrawMiniMapOfPlayer' + G3D,
    'point': F_ + '18DrawMiniMapOfPoint' + G3D + 'iiiii', 'draw': F_ + '11DrawMiniMap' + G3D,
}
FNATIVE = tuple(FSYM.values()) + (
    F_ + '37SetMiniMapFloorPositionOutRangeFaceLBEPiS0_', F_ + '37SetMiniMapFloorPositionOutRangeFaceRBEPiS0_',
    F_ + '18IsLayerLoopXEnableEi', F_ + '18IsLayerLoopYEnableEi', F_ + '12IsCharaFlagsEPii',
    MT.STUB_SHOW, F_ + '14GetCharaOfLookEv', F_ + '13GetEventCountEv', F_ + '12GetEventDataEi',
    F_ + '15CompressToCellXEi', F_ + '15CompressToCellYEi', '_Z8MATH_MAXii', '_Z8MATH_MINii')
STUB_APPEAR = F_ + '16CheckEventAppearEi'
STUB_POS = F_ + '16GetEventPositionEPc'
STUB_TEX = '_Z10GetTexturei'
RECT = M.WORLD_BASE + 0x0070_0000                   # GetMiniMapDistance*'s rectangle


def _fix_names(o):
    missing = [n for n in FNATIVE + (STUB_APPEAR, STUB_POS, STUB_TEX) if n not in o.syms]
    if missing:
        raise SystemExit(f'symbols not in the .so: {missing}')


if HAVE_DEPS:
    class MiniMapOracle(MT.MenuTextOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = tuple(self.native) + FNATIVE
            _fix_names(self)

        def is_native(self, name):
            if name in (STUB_APPEAR, STUB_POS, STUB_TEX, MT.STUB_FLAG, MT.STUB_CHARA, MT.STUB_REF):
                return False
            return name == MT.STUB_SHOW or super().is_native(name)
else:                                                   # pragma: no cover
    MiniMapOracle = None


# ================================================================== the ARM side ===
def _minimap_stubs(o, case):
    st = case['state']
    syn = st.get('syn', {})
    R = o.retval
    app = MV2.syn_appear(syn.get('appear', 0))

    def appear(a):
        i = o.s32(a[1])
        o.mcalls.append(['CheckEventAppear', i])
        return app(i)
    R[STUB_APPEAR] = appear
    pos = st.get('positions', [])

    def position(a):
        k = sum(1 for c in o.mcalls if c[0] == 'GetEventPosition')
        o.mcalls.append(['GetEventPosition', a[1]])
        return (pos[k] if k < len(pos) else 0) & 0xffffffff
    R[STUB_POS] = position

    def ref(a):
        o.mcalls.append(['GetReferenceVariable', o.s32(a[1]), o.s32(a[2]), o.s32(a[3])])
        return syn.get('refv', 0) & 0xffffffff
    R[MT.STUB_REF] = ref

    def texture(a):
        o.mcalls.append(['GetTexture', o.s32(a[0])])
        return syn.get('tex', 0)
    R[STUB_TEX] = texture


def minimap_op(o, op, g, gc, max_ins):
    done, v = MT._common_op(o, op, g, gc, max_ins)
    if done:
        return v
    k, a = op[0], op[1:]
    fc = MM.FC
    sym = o.syms[FSYM[k]]

    def call(*args):
        return o.call(sym, *args, max_ins=max_ins)
    if k in ('startx', 'starty', 'rangex', 'rangey'):
        return o.s32(call(fc))
    if k in ('valid', 'visible'):
        return call(fc, *[v & 0xffffffff for v in a]) & 1
    if k in ('distx', 'disty'):
        o.write(RECT, struct.pack('<4i', *a[0]))
        return o.s32(call(fc, RECT, a[1] & 0xffffffff))
    if k == 'point':
        call(fc, g, *[v & 0xffffffff for v in a])
        return None
    if k in ('floor', 'events', 'player', 'draw'):
        call(fc, g)
        return None
    call(fc)                                            # init, move, positions (its _MALLOC is not compared)
    return None


def arm_minimap(o, case):
    def handle(op, g, gc, max_ins):
        return minimap_op(o, op, g, gc, max_ins)
    orig = MT._menu_stubs

    def stubs(o_, case_):
        orig(o_, case_)
        _minimap_stubs(o_, case_)
    MT._menu_stubs = stubs
    try:
        return MT._run_ops(o, case, handle)
    finally:
        MT._menu_stubs = orig


def run(o, case):
    return arm_minimap(o, case), MV2.model_vector(case)


# ================================================================== worlds ===
def add_field_world(r, mem, pool):
    """The FieldClass image: the map's size, layers, charas, events, field_constant."""
    m = mem
    fc = MM.FC
    mem.map(fc, MM.FC_SIZE)
    gc = M.GC_BASE
    W = r.choice((1, 5, 20, 30, 40, 59, 60, 61, 64, 80, 100, 128, 200, 255, 0))
    H = r.choice((1, 5, 20, 30, 40, 59, 60, 61, 64, 80, 100, 128, 200, 255, 0))
    m.w32(fc + MM.F_W, W)
    m.w32(fc + MM.F_H, H)
    n_layers = r.choice((0, 1, 1, 1, 2, 3))
    layers = pool.alloc(0x28 * 4)
    for k in range(4):
        m.w8(layers + 0x28 * k + 3, r.choice((0, 0, 1, 2)))
        m.w8(layers + 0x28 * k + 4, r.choice((0, 0, 1, 2)))
    m.w64(fc + MM.F_LAYERS, layers)
    m.w32(fc + MM.F_LAYER_N, n_layers)
    for k in range(MM.N_CHARAS):
        ch = fc + MM.CHARAS + MM.CHARA_SIZE * k
        m.w32(ch + 0xc, r.choice((0, 1, W - 1, W, W // 2, -1, r.randint(-3, max(W, 1) + 3))))
        m.w32(ch + 0x10, r.choice((0, 1, H - 1, H, H // 2, -1, r.randint(-3, max(H, 1) + 3))))
        m.w32(ch + 0x48, r.choice((0x800, 0xc00, 0xc00 | 0x800, 0, r.getrandbits(16), 0xffffffff)))
    m.w32(fc + MM.F_LOOK, r.randrange(MM.N_CHARAS))
    m.w64(fc + MM.F_PLAYER, fc + MM.CHARAS + MM.CHARA_SIZE * r.randrange(MM.N_CHARAS))
    m.w32(fc + MM.F_FRAME, r.choice((0, 8, 16, 24, 31, -1, -9, r.randint(-100, 1000))))
    m.w8(fc + MM.F_ON, r.choice((0, 1, 1, 1)))
    m.w32(gc + MM.GC_SHOW, r.choice((0, 1, 1, 1, -1)))
    m.w32(fc + MM.F_ALPHA, r.choice((62, 62, 0, 100, 50, 1, 255, -10, r.randrange(101))))
    m.w32(fc + MM.F_TEX, r.choice((0x6e, 0x6e, 0, 5)))
    for k in range(4):                                  # a view (MoveMiniMap may replace it)
        lim = W if k % 2 == 0 else H
        m.w32(fc + MM.F_VIEW + 4 * k, r.choice((0, 1, -5, 30, 60, lim, lim + 3, r.randint(-60, max(lim, 1) + 60))))
    n_ev = r.choice((0, 1, 3, 6, 10))
    evs = pool.alloc(8 * max(n_ev, 1))
    positions = []
    for k in range(n_ev):
        e = pool.alloc(0x40)
        m.w8(e + 4, r.choice((1, 2, 3, 0, 5)))
        m.w8(e + 5, r.choice((1, 2, 3, 0, 5)))
        m.w8(e + 7, r.choice((0, 1)))
        m.w8(e + 0x2f, r.choice((0, 2, 3, 5, 7, 0xff)))
        m.w64(evs + 8 * k, e)
        positions.append(r.choice((0, (r.randrange(max(W, 1)) | r.randrange(max(H, 1)) << 8),
                                   r.getrandbits(24), 0xff | 0xff << 8)))
    m.w64(fc + MM.F_EVENTS, evs)
    m.w32(fc + MM.F_EVENT_N, n_ev)
    const = pool.alloc(0x400)
    for k in range(0x400):
        m.w8(const + k, r.getrandbits(8))
    for k in range(5):
        m.w8(const + 0x128 + k, r.choice((0, 1, 1)))
        m.w8(const + 0x12d + k, r.choice((1, 2, 4, 9)))
    m.w8(const + 0x125, r.randrange(16))
    m.w8(const + 0x126, r.randrange(16))
    base = r.randrange(8)
    m.w8(const + 0x127, base)
    m.w64(gc + MM.GC_CONST, const)
    tab = pool.alloc(8 * 8)
    for k in range(8):
        m.w64(tab + 8 * k, 0 if r.random() < 0.15 else fc + MM.CHARAS + MM.CHARA_SIZE * r.randrange(MM.N_CHARAS))
    syn = {'appear': r.getrandbits(16), 'flag': r.getrandbits(16), 'charas': tab,
           'refv': r.choice((base, base + 1, base + 2, base + 4, -1, 99)), 'tex': r.choice((0, 0x7700_1230, 0x7700_1230))}
    return positions, syn


def _base(r):
    st, mem, pool, gc = MT._widget_base(r)
    positions, syn = add_field_world(r, mem, pool)
    st['positions'] = positions
    st['syn'].update(syn)
    st['globals'] = dict(st.get('globals', {}))
    st['globals']['g_FiledMiniMapPosition'] = [4, r.choice((0, 0, 1, 2))]
    return {'state': st}, st, mem, pool


def _finish(case, st, mem, fam, ops):
    st['world'] = M.encode(mem)
    case['case'] = fam
    case['args'] = {'ops': ops}
    return case


def _cell(r, n):
    return r.choice((0, 1, n - 1, n, n + 1, -1, -2, r.randint(-70, max(n, 1) + 70)))


def gen_range(r):
    case, st, mem, pool = _base(r)
    W, H = mem.s32(MM.FC + MM.F_W), mem.s32(MM.FC + MM.F_H)
    ops = [['move']] if r.random() < 0.7 else []
    ops += [[k] for k in ('startx', 'starty', 'rangex', 'rangey', 'visible')]
    for _ in range(r.choice((4, 8, 12))):
        k = r.random()
        if k < 0.6:
            ops.append(['valid', _cell(r, W), _cell(r, H), r.choice((1, 1, 2, 3, 0, -1)), r.choice((1, 1, 2, 3, 0, -1))])
        else:
            rect = [_cell(r, W), _cell(r, H), _cell(r, W), _cell(r, H)]
            ops.append([r.choice(('distx', 'disty')), rect, _cell(r, W if k < 0.8 else H)])
    return _finish(case, st, mem, 'range', ops)


def gen_floor(r):
    case, st, mem, pool = _base(r)
    ops = ([['move']] if r.random() < 0.5 else []) + [['positions'], ['floor']]
    return _finish(case, st, mem, 'floor', ops)


def gen_point(r):
    case, st, mem, pool = _base(r)
    W, H = mem.s32(MM.FC + MM.F_W), mem.s32(MM.FC + MM.F_H)
    ops = [['move']] if r.random() < 0.7 else []
    for _ in range(r.choice((1, 2, 4))):
        ops.append(['point', r.choice((0, 1, 2, 5, 9, 255)), _cell(r, W), _cell(r, H), r.choice((1, 1, 2, 3, 0)),
                    r.choice((1, 1, 2, 3, 0))])
    ops.append(['player'])
    return _finish(case, st, mem, 'point', ops)


def gen_event(r):
    case, st, mem, pool = _base(r)
    ops = ([['move']] if r.random() < 0.8 else []) + [['events']]
    return _finish(case, st, mem, 'event', ops)


def gen_draw(r):
    case, st, mem, pool = _base(r)
    ops = ([['init']] if r.random() < 0.3 else []) + [['move'], ['draw']]
    if r.random() < 0.3:
        ops += [['w32', MM.FC + MM.F_FRAME, r.choice((0, 24, 25))], ['move'], ['draw']]
    return _finish(case, st, mem, 'draw', ops)


GEN = {'range': gen_range, 'floor': gen_floor, 'point': gen_point, 'event': gen_event, 'draw': gen_draw}
EDGES = {}
EXPORT_N = {'range': 40, 'floor': 50, 'point': 40, 'event': 40, 'draw': 40}


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(GEN)
    bad = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        ok, first = 0, None
        for i in range(a.n + len(edges)):
            case = GEN[fam](r) if i < a.n else edges[i - a.n]
            got, exp = run(o, case)
            got, exp = json.loads(json.dumps(got)), json.loads(json.dumps(exp))
            if got == exp:
                ok += 1
            elif first is None:
                first = (i, MT._diff_keys(got, exp), case['args']['ops'])
        bad += a.n + len(edges) - ok
        print(f'{fam:10s} {ok}/{a.n + len(edges)} match', flush=True)
        if first:
            print('   first:', json.dumps(first)[:1500], flush=True)
    return bad


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': MV2.SCHEMA,
           'about': 'Synthetic GameClass + FieldClass worlds (the map size, layer loop flags, 64 charas, events, '
                    'field_constant), graphics states + what the ORIGINAL FFD Android mini-map routines do '
                    '(libjniproxy.so arm64 under Unicorn, tools/minimap_oracle.py). No game data. Replay: '
                    'ffd.field.minimap_vectors.replay, tests/test_minimap.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    bad = []
    for fam in (a.family.split(',') if a.family else list(GEN)):
        r = random.Random(f'{a.seed}:{fam}')
        edges = [f(random.Random(f'{a.seed}:{fam}:edge{k}')) for k, f in enumerate(EDGES.get(fam, ()))]
        for i in range(EXPORT_N[fam] + len(edges)):
            case = GEN[fam](r) if i < EXPORT_N[fam] else edges[i - EXPORT_N[fam]]
            got, exp = run(o, case)
            got = json.loads(json.dumps(got))
            if got != json.loads(json.dumps(exp)):
                bad.append((fam, i))
                print('DISAGREE', fam, i, flush=True)
                continue
            case['expect'] = MV2.compact(got)
            ok, _ = MV2.replay(json.loads(json.dumps(case)))
            if not ok:
                bad.append((fam, i, 'replay'))
                continue
            out['vectors'].append(case)
        print(fam, 'done', flush=True)
    if bad:
        raise SystemExit(f'{len(bad)} cases disagree: {bad}')
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff')
    d.add_argument('--n', type=int, default=50)
    d.add_argument('--family', default='')
    d.add_argument('--seed', default='20261103')
    e = sub.add_parser('export-vectors')
    e.add_argument('--out', default=FIXTURE)
    e.add_argument('--family', default='')
    e.add_argument('--seed', default='20261103')
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('unicorn is needed')
    o = MiniMapOracle(a.so)
    return (cmd_diff if a.cmd == 'diff' else cmd_export)(o, a)


if __name__ == '__main__':
    sys.exit(main())
