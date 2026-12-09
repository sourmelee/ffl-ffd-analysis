"""World Map screen (op 0xaa, MenuInit 0x10) reference model: ffd.menus.world_map."""

from ffd.effects.keyframe import f32
from ffd.menus.world_map import WorldMap, fmaf, move_value, place_list, places, vehicles


def _header(kind, message, order, area, x, y, ident=0):
    h = [0] * 63
    h[0x2F] = kind
    h[0x30], h[0x31] = message >> 8 & 0xFF, message & 0xFF
    h[0x32], h[0x33] = order >> 8 & 0xFF, order & 0xFF
    h[7], h[2], h[3], h[4], h[5], h[1] = area, x, y, 2, 3, ident
    return h


HEADERS = [_header(2, 0x120, 5, 1, 10, 20), _header(2, 0x121, 0, 1, 1, 1), _header(3, 0x122, 2, 1, 30, 40),
           _header(0, 0, 0, 1, 0, 0), _header(2, 0x123, 1, 0, 0, 0, 77), _header(2, 0x124, 5, 1, 50, 60)]


def _records():
    return places(HEADERS, lambda i: i != 1, lambda i: (0x305, 0x406))


def test_records_keep_appearing_tagged_events():
    r = _records()
    assert len(r) == 4
    assert (r[0].kind, r[0].message, r[0].x, r[0].y, r[0].width, r[0].height, r[0].order) == (2, 0x120, 10, 20, 2, 3, 5)
    assert (r[2].x, r[2].y, r[2].width, r[2].height) == (5, 6, 1, 1)     # chara: after-position, 1 x 1


def test_lists_sort_by_order_then_record():
    r = _records()
    assert place_list(r, 0) == [2, 0, 3]
    assert place_list(r, 1) == [1]
    assert place_list(r, 2) == []


def test_point_uses_texture_scale_and_border():
    m = WorldMap(_records(), (64, 64))
    fw = f32(476 / 64)
    assert m.point(10, 20) == (fmaf(0.75, fmaf(fw, 10.0, 18.0), 0.0), fmaf(0.75, fmaf(fw, 20.0, 18.0), 0.0))


def test_centre_and_ease():
    m = WorldMap(_records(), (64, 64))
    m.center(0)
    assert m.target == [0.0, 0.0]                      # zoom 1: every target clamps to 0
    m.zoom = [2.0, 2.0]
    m.view = [-192.0, -192.0]
    m.target = list(m.view)
    m.center(0)
    sx = f32(f32(384 / 512) * 2)
    at = fmaf(fmaf(f32(476 / 64), 10.0, 18.0), sx, -192.0)
    assert m.target[0] == min(0.0, max(f32(f32(192 - at) - 192), -384.0))
    before = m.view[0]
    m.ease()
    d = abs(m.target[0] - before)
    step = max(8.0, min(d * 0.25, 32.0)) * 2
    assert m.view[0] == (m.target[0] if step > d else before + (step if m.target[0] > before else -step))
    for _ in range(64):
        m.ease()
    assert m.view == m.target


def test_vertical_step_uses_horizontal_target():
    m = WorldMap(_records(), (64, 64), zoom=[3.5, 3.5], view=[0.0, 0.0], target=[-100.0, -900.0])
    m.ease()
    # x: |−100 − 0|·0.25 = 25 → 25·3.5; y: also from |target x − view y| = 100, not 900.
    assert m.view == [-87.5, -87.5]


def test_zoom_clamps():
    m = WorldMap(_records(), (64, 64), zoom=[0.5, 9.0])
    m.ease()
    assert m.zoom == [1.0, 3.5]


def test_fmaf_rounds_once():
    # 1 + 2^-24 is not a binary32 value: a·b + c is rounded once, unlike f32(f32(a·b) + c).
    a = 1.0 + 2.0 ** -12
    assert fmaf(a, a, -1.0) == f32(2.0 ** -11 + 2.0 ** -24)
    assert f32(f32(a * a) - 1.0) != fmaf(a, a, -1.0)


def test_move_value():
    assert move_value(0.0, 5.0, 8.0) == 5.0
    assert move_value(0.0, -20.0, 8.0) == -8.0
    assert move_value(3.0, 3.0, 8.0) == 3.0
    assert move_value(0.0, 20.0, -8.0) == 8.0


def test_vehicles_one_and_two_only():
    const = [0] * 0x140
    const[0x126], const[0x127] = 40, 100
    for i in range(5):
        const[0x128 + i] = 1
    shown = {101: (3, 4), 102: (5, 6), 103: (7, 8)}
    assert vehicles(const, lambda f: f in (41, 42, 43), shown.get) == [(167, 3, 4), (166, 5, 6)]
    assert vehicles(const, lambda f: f == 42, shown.get) == [(166, 5, 6)]


def test_arm_vectors():
    """ExecWorldMap on the original ARM code (tools/worldmap_oracle.py): centring, easing,
    Back and tab requests, float for float."""
    import json
    import os
    import struct
    from ffd.menus.world_map import Place
    path = os.path.join(os.path.dirname(__file__), 'fixtures', 'worldmap_vectors.json')
    data = json.load(open(path, encoding='utf-8'))
    assert data['schema'] == 'fforacle.worldmap/1'
    tex = tuple(data['texture'])
    f = lambda xs: [struct.unpack('<f', struct.pack('<I', b))[0] for b in xs]
    kinds = set()
    for v in data['vectors']:
        kinds.add(v['kind'])
        m = WorldMap([Place(k, msg, x, y, 1, 1, o) for k, msg, x, y, o in v['places']], tuple(v['map']), tex,
                     v['tab'], f(v['view']), f(v['zoom']), f(v['target']))
        ret, se, create = 0, [], []
        if v['kind'] == 'tab':
            tab = 0 if v['button'] == 1 else 1
            create = [tab] if tab != v['tab'] else []
        elif v['kind'] == 'back':
            ret, se = 1, [1]
        elif v['kind'] == 'center':
            m.center(v['item'])
        else:
            m.ease()
        out = v['out']
        assert (ret, se, create) == (out['ret'], out['se'], out['create'])
        assert (m.view, m.zoom, m.target) == (f(out['view']), f(out['zoom']), f(out['target']))
    assert kinds == {'ease', 'center', 'back', 'tab'}
