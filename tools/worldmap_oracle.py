#!/usr/bin/env python3
"""worldmap_oracle.py — the World Map screen's ``MenuClass::ExecWorldMap`` against the ORIGINAL
ARM64 code (Unicorn), compared with ``ffd.menus.world_map``.

Each case builds a synthetic MenuClass image (places at +0xc40, map size, view / zoom / target,
the tab and the list widgets at +0xc28 / +0xc30 / +0xc38), runs ``ExecWorldMap`` once and
compares its return value, the view, zoom and target floats, the recorded sound effect and the
``CreateWorldMapPlaceList`` request with the model. ``MoveValue`` and ``MATH_MINF`` /
``MATH_MAXF`` run natively. ``GetTexture`` answers a 512 x 512 texture, ``GetTouchInfo`` a
touch record with no touch, ``KeyTrigger`` the case's Back key; widget updates are stubs.
Touch pan / pinch / marker taps are not exercised. Nothing from the binary is stored.

    python tools/worldmap_oracle.py diff --n 300
    python tools/worldmap_oracle.py export-vectors --n 240

Vectors: ``tests/fixtures/worldmap_vectors.json`` (schema ``fforacle.worldmap/1``; floats as
binary32 bit patterns), replayed by ``tests/test_world_map.py``.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from arm_harness import ArmHarness, DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.effects.keyframe import f32  # noqa: E402
from ffd.menus.world_map import Place, WorldMap  # noqa: E402

TEX_W = TEX_H = 512


def f32bits(v):
    return struct.unpack('<I', struct.pack('<f', v))[0]


def bitsf(n):
    return struct.unpack('<f', struct.pack('<I', n & 0xFFFFFFFF))[0]


def find(h, part):
    names = [n for n in h.syms if part in n]
    if len(names) != 1:
        raise SystemExit(f'symbol {part!r}: {names[:4]}')
    return names[0]


def setup():
    h = ArmHarness(DEFAULT_SO, native=('MoveValue', 'MATH_MINF', 'MATH_MAXF', 'MATH_ABSF'))
    sym = {k: find(h, p) for k, p in (
        ('exec', 'MenuClass12ExecWorldMap'), ('texture', '_Z10GetTexturei'),
        ('touch', '_Z12GetTouchInfov'), ('key', 'GameClass10KeyTrigger'),
        ('se', 'SoundCtrlClass9ReserveSE'), ('create', 'MenuClass23CreateWorldMapPlaceList'))}
    return h, sym


def random_case(rng):
    mw, mh = rng.choice((32, 64, 100, 128, 200, 255)), rng.choice((32, 64, 100, 128, 200, 255))
    places = [Place(rng.choice((2, 3)), rng.randrange(1, 900), rng.randrange(mw), rng.randrange(mh),
                    1, 1, rng.randrange(0, 50)) for _ in range(rng.randrange(1, 12))]
    zoom = [rng.choice((1.0, 1.5, 2.0, 2.75, 3.5, 4.0, 0.5)) for _ in range(2)]
    view = [-rng.uniform(0, 900) if rng.random() < .8 else rng.uniform(0, 50) for _ in range(2)]
    target = [-rng.uniform(0, 900) for _ in range(2)]
    kind = rng.choice(('ease', 'ease', 'center', 'back', 'tab'))
    return dict(map=(mw, mh), places=places, zoom=[f32(z) for z in zoom], view=[f32(v) for v in view],
                target=[f32(t) for t in target], tab=rng.randrange(2), kind=kind,
                item=rng.randrange(len(places)), button=rng.choice((1, 2)))


def run_native(h, sym, case):
    h.clear_heap()
    applet = h.alloc(0x400)
    h.set_applet(applet)
    tex = h.alloc(0x80)
    h.w32(tex + 0x38, TEX_W)
    h.w32(tex + 0x3c, TEX_H)
    touch = h.alloc(0x40)
    this = h.alloc(0x1000)
    places = h.alloc(0x20 * len(case['places']) + 16)
    for i, p in enumerate(case['places']):
        a = places + 0x20 * i
        h.w8(a, 1)
        for off, v in ((4, p.kind), (8, p.message), (0xc, p.x), (0x10, p.y), (0x14, 1), (0x18, 1), (0x1c, p.order)):
            h.w32(a + off, v)
    tabw, listw, control = h.alloc(0x100), h.alloc(0x100), h.alloc(0x200)
    items = h.alloc(0x18 * len(case['places']) + 16)
    for i in range(len(case['places'])):
        h.w32(items + 0x18 * i + 0x10, i)          # list item i shows place i
    h.w64(control + 200, items)
    h.w32(control + 0xc0, len(case['places']))
    h.w64(this + 0xc28, tabw)
    h.w64(this + 0xc30, listw)
    h.w64(this + 0xc38, control)
    h.w64(this + 0xc40, places)
    h.w32(this + 0xc48, case['tab'])
    h.w32(this + 0xc4c, len(case['places']))
    h.w32(this + 0xc50, case['map'][0])
    h.w32(this + 0xc54, case['map'][1])
    for off, (a, b) in ((0xc58, case['view']), (0xc60, case['zoom']), (0xc68, case['target'])):
        h.w32(this + off, f32bits(a))
        h.w32(this + off + 4, f32bits(b))
    if case['kind'] == 'center':
        h.w32(listw + 0x40, 1)
        h.w32(listw + 0x44, 2)
        h.w32(listw + 0x48, case['item'])
    if case['kind'] == 'tab':
        h.w32(tabw + 0x40, 1)
        h.w32(tabw + 0x44, case['button'])
    h.retval = {sym['texture']: tex, sym['touch']: touch,
                sym['key']: 1 if case['kind'] == 'back' else 0}
    ret = h.call(sym['exec'], this) & 0xFFFFFFFF
    out = dict(ret=ret, view=[bitsf(h.r32(this + 0xc58)), bitsf(h.r32(this + 0xc5c))],
               zoom=[bitsf(h.r32(this + 0xc60)), bitsf(h.r32(this + 0xc64))],
               target=[bitsf(h.r32(this + 0xc68)), bitsf(h.r32(this + 0xc6c))],
               se=[a[1] for n, a in h.calls if n == sym['se']],
               create=[a[1] for n, a in h.calls if n == sym['create']])
    return out


def run_model(case):
    m = WorldMap(list(case['places']), case['map'], (TEX_W, TEX_H), case['tab'],
                 list(case['view']), list(case['zoom']), list(case['target']))
    out = dict(ret=0, se=[], create=[])
    if case['kind'] == 'tab':
        tab = 0 if case['button'] == 1 else 1
        if tab != case['tab']:
            out['create'] = [tab]
    elif case['kind'] == 'back':
        out['ret'], out['se'] = 1, [1]
    elif case['kind'] == 'center':
        m.center(case['item'])
    else:
        m.ease()
    out.update(view=m.view, zoom=m.zoom, target=m.target)
    return out


def diff(n, seed):
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn and pyelftools')
    h, sym = setup()
    rng = random.Random(seed)
    bad = 0
    kinds = {}
    for k in range(n):
        case = random_case(rng)
        native, model = run_native(h, sym, case), run_model(case)
        kinds[case['kind']] = kinds.get(case['kind'], 0) + 1
        if native != model:
            bad += 1
            if bad <= 5:
                print('MISMATCH', k, case['kind'], '\n  native', native, '\n  model ', model)
    print(f'{n} cases {kinds}: {bad} mismatches')
    return bad


FIXTURE = os.path.join(os.path.dirname(HERE), 'tests', 'fixtures', 'worldmap_vectors.json')


def encode(case, out):
    bits = lambda xs: [f32bits(x) for x in xs]
    return dict(kind=case['kind'], map=list(case['map']), tab=case['tab'], item=case['item'],
                button=case['button'], view=bits(case['view']), zoom=bits(case['zoom']),
                target=bits(case['target']),
                places=[[p.kind, p.message, p.x, p.y, p.order] for p in case['places']],
                out=dict(ret=out['ret'], view=bits(out['view']), zoom=bits(out['zoom']),
                         target=bits(out['target']), se=out['se'], create=out['create']))


def export(n, seed, path=FIXTURE):
    h, sym = setup()
    rng = random.Random(seed)
    vectors = []
    for _ in range(n):
        case = random_case(rng)
        native = run_native(h, sym, case)
        if native != run_model(case):
            raise SystemExit('model disagrees with the original; run diff first')
        vectors.append(encode(case, native))
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(dict(schema='fforacle.worldmap/1', source='MenuClass::ExecWorldMap (ARM, Unicorn)',
                       texture=[TEX_W, TEX_H], vectors=vectors), f, indent=0, separators=(',', ':'))
    print(f'{len(vectors)} vectors -> {path}')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('diff')
    d.add_argument('--n', type=int, default=300)
    d.add_argument('--seed', type=int, default=9)
    e = sub.add_parser('export-vectors')
    e.add_argument('--n', type=int, default=240)
    e.add_argument('--seed', type=int, default=11)
    e.add_argument('--out', default=FIXTURE)
    a = ap.parse_args()
    if a.cmd == 'export-vectors':
        export(a.n, a.seed, a.out)
        return
    raise SystemExit(1 if diff(a.n, a.seed) else 0)


if __name__ == '__main__':
    main()
