"""Replay of the field view / backdrop / screen-effect / frame vectors
(``tests/fixtures/field_view_vectors.json``, schema ``fforacle.field.view/1``, made by
``tools/fieldview_oracle.py``): one vector's state → what the models
(``field_view``, ``backdrop``, ``screen_draw``, ``ffd.effects.obj_draw``, the effect draw
``keyframe.draw_ops`` → ``graphics3d.apply_efc_ops`` and ``field_frame``) do with it.

A vector is ``{'case': family, 'state': {...}, 'args': {...}, 'sine': bool, 'expect': {...}}``;
``model_vector(vec, sine)`` returns the expected outputs (None when the vector needs the engine's
sine table and *sine* is None).
"""

from __future__ import annotations

import struct

from ffd.effects import anime as A
from ffd.effects import obj_draw as OD
from ffd.field import backdrop as BD
from ffd.field import chara_draw as CD
from ffd.field import field_view as FV
from ffd.field import screen_draw as SD
from ffd.images import graphics3d as G

SCHEMA = 'fforacle.field.view/1'
SCREEN_FAMS = frozenset(('fade', 'wipe', 'filter', 'fills', 'encstate'))
SINE_FAMS = frozenset(('upvec', 'view3d', 'efcgl'))
BACKDROP_FAMS = frozenset(('far', 'farmove', 'bganim'))
FAMILIES = ('mat44', 'upvec', 'view3d', 'fogs', 'far', 'farmove', 'bganim', 'fade', 'wipe',
            'filter', 'fills', 'encstate', 'efcgl', 'objdraw', 'mapfield', 'encount', 'scene')


def _fl(vals):
    return struct.pack(f'<{len(vals)}f', *vals)


def _bits(v):
    return struct.pack('<f', v).hex()


def _fw_of(words) -> FV.FieldWords:
    fw = FV.FieldWords()
    for k, (t, v) in words.items():
        off = int(k, 16)
        if t == 'i':
            fw.set_i(off, v)
        else:
            fw.set_f(off, v)
    return fw


def _const_of(hexs):
    b = bytearray(0x400)
    raw = bytes.fromhex(hexs)
    b[:len(raw)] = raw
    return bytes(b)


OUT = {'view3d': ((FV.ZOOM, 12), (FV.DIST, 4), (FV.FAR_POINT, 16), (FV.TRANSPOSE, 64),
                  (FV.FOG_END, 4)),
       'fogs': ((FV.FOG_COLOUR, 0x30),),
       'farmove': ((BD.FAR_ACC, 0x30),),
       'encstate': ((SD.ENC_KIND, 0x18),),
       'bganim': ((BD.BGA_OFS, 8),)}


def _fc_out(read, fam):
    return {f'{off:#x}': read(off, n).hex() for off, n in OUT.get(fam, ())}



def _rotates(raw: bytes) -> bool:
    sec = struct.unpack_from('<6i', raw, 0)
    return any(struct.unpack_from('<f', raw, p + 0x10)[0] != 0.0
               for p in range(sec[5], len(raw) - 19, 20))


def ctrl_needs_sine(d) -> bool:
    """Whether drawing an ``MtxAnmCtrl`` state reads the sine table (a rotation)."""
    c = bytes.fromhex(d['ctrl'])
    return struct.unpack_from('<f', c, A.C_ROT)[0] != 0.0 or \
        bool(d.get('rec') and _rotates(bytes.fromhex(d['rec'])))



def _model_screen(case, sine):
    fam, st, a = case['case'], case['state'], case['args']
    fw = _fw_of(st['words'])
    const = _const_of(st['const'])
    g = G.graphics_of(st['gfx'], sine)
    ss = SD.ScreenState(g, st.get('gc_colour', 0))
    out = {}
    op = a['op']
    if op == 'fade':
        SD.draw_fade(ss, g, a['rec'], const)
    elif op == 'wipe':
        SD.draw_wipe(ss, g, a['kind'], a['count'], a['frames'], bool(a['forward'] & 1))
    elif op == 'filter':
        SD.draw_screen_filter(fw, g)
    elif op == 'flash':
        SD.draw_flash(ss, g, a['alpha'])
    elif op == 'chipbg':
        SD.draw_map_chip_bg_color(g, a['x'], a['y'], a['colour'])
    else:
        res = []
        for step in a['steps']:
            k = step[0]
            if k in ('encset', 'encset2'):
                SD.set_encount_effect(fw, step[1])
            elif k == 'encname':
                res.append(SD.encount_effect_name(step[1]))
            elif k == 'encactive':
                res.append(int(SD.is_encount_effect_active(fw)))
            elif k == 'encmove':
                SD.move_encount_effect(fw)
            elif k == 'encinfo':
                SD.init_encount_effect_info(fw)
            else:
                SD.init_encount_effect_start(fw)
        out['res'] = res
    out.update({'gl': g.gl, 'state': g.snapshot(), 'gc': ss.gc_colour,
                'fc': _fc_out(lambda off, n: bytes(fw.fc[off:off + n]), fam), 'null': 0})
    return out


def model_efc_ops(st, sine, matrix=None):
    """(the draw ops with layer markers, refs) of an ``efcgl``-style controller state."""
    from ffd.effects import keyframe as K
    d = K.EffectData(bytes.fromhex(st['record']))
    ov = lambda x: K.ObjView(*x) if x is not None else None           # noqa: E731
    v = K.View(st['view'][0], st['view'][1], ov(st['base']), ov(st['target']), tuple(st['caps'][0]),
               tuple(st['caps'][1]), False, sine)
    kps = [K.KeyFrameParam() for _ in range(d.nlayers)]
    K.set_view_param(d, kps, st['frame'], v)
    refs = [(None, None)] * max(1, d.nlayers)
    bound = {}
    for li, rd in st['refs'].items():
        li = int(li)
        tex = None if rd.get('tex') is None else G.Tex.of(rd['tex'])
        anm = None if rd.get('anm') is None else CD.ctrl_of(rd['anm'])
        refs[li] = (tex, anm)
        kind = d.layer(li)[1]
        bound[li] = (kind == 1 and tex is not None) or (kind == 3 and anm is not None)
    dc = K.DrawCtrl(st['view'][0], st['view'][1], pos=tuple(st['pos']), flip=st['flip'],
                    color=st['colour'] & 0xffffffff, nested=False, variant=-1, matrix=(st.get('matrix') is not None) if matrix is None else matrix,
                    bound=bound)
    return K.draw_ops(d, kps, dc, tag_layers=True), refs


def _model_efc(case, sine):
    st = case['state']
    ops, refs = model_efc_ops(st, sine)
    g = CD.gfx_of(st['gfx'], sine)
    g.dest_h = st['gfx'].get('dest_h', int(st['gfx']['viewport'][1]))
    G.apply_efc_ops(g, ops, None if st.get('matrix') is None else G._unarr(st['matrix']), refs)
    out_anm = []
    for li in sorted(st['refs'], key=int):
        a = refs[int(li)][1]
        out_anm.append(None if a is None else bytes(a.c[A.C_POS:A.C_POS + 12]).hex() + bytes(a.c[0x84:0x8c]).hex()
                       + bytes(a.c[0x60:0x68]).hex())
    return {'gl': g.gl, 'state': CD.snapshot(g), 'anm': out_anm, 'null': 0}


def obj_needs_sine(d) -> bool:
    """An effect object's draw rotates: its controller does, or its afterimage copies take the
    object's own rotation (+0x54)."""
    raw = bytes.fromhex(d['raw'])
    trails = struct.unpack_from('<I', raw, OD.OBJ_TRAILS)[0] & 3
    return ctrl_needs_sine(d['ctrl']) or bool(trails and struct.unpack_from('<f', raw, OD.OBJ_ROT)[0] != 0.0)


def model_objects(objs):
    out = []
    for d in objs:
        ct = CD.ctrl_of(d['ctrl'])
        out.append(OD.EffectObject(bytes.fromhex(d['raw']), ct))
    return out


def _model_objs(case, sine):
    st = case['state']
    objs = model_objects(st['objs'])
    g = CD.gfx_of(st['gfx'], sine)
    g.dest_h = st['gfx'].get('dest_h', int(st['gfx']['viewport'][1]))
    OD.draw_objects(objs, g)
    out = [''.join(bytes(ob.ctrl.c[a:b]).hex() for a, b in OD.CTRL_WORDS) for ob in objs]   # after the draw
    return {'gl': g.gl, 'state': CD.snapshot(g), 'objs': out, 'null': 0}


def _model_backdrop(case, sine):
    fam, st, a = case['case'], case['state'], case['args']
    fw = _fw_of(st['words'])
    const = _const_of(st['const'])
    far = [None if d is None else CD.ctrl_of(d) for d in st.get('far', [])]
    bg = None if st.get('bg') is None else CD.ctrl_of(st['bg'])
    bd = BD.Backdrop(fw, const, far, bg, st.get('scroll'),
                     [G._unarr(h) for h in st['inv']] if st.get('inv') else None)
    g = CD.gfx_of(st['gfx'], sine)
    g.dest_h = st['gfx'].get('dest_h', int(st['gfx']['viewport'][1]))
    op = a['op']
    if op == 'back':
        BD.draw_far_of_back(bd, g, far[a['ctrl']])
    elif op == 'fore':
        BD.draw_far_of_fore(bd, g, far[a['ctrl']], a['sx'], a['sy'], a['div'])
    elif op == 'far':
        BD.draw_far(bd, g)
    elif op == 'bgdraw':
        BD.draw_bg_layer_anime(bd, g)
    else:
        {'movefar': BD.move_far, 'farscroll': BD.move_far_scroll, 'faranime': BD.move_far_anime,
         'bgmove': BD.move_bg_layer_anime}[op](bd)
    cts = far + [bg]
    return {'gl': g.gl, 'state': CD.snapshot(g),
            'ctrl': [None if c is None else bytes(c.c[A.C_POS:A.C_POS + 12]).hex()
                     + bytes(c.c[A.C_TIME:A.C_TIME + 4]).hex() for c in cts],
            'fc': _fc_out(lambda off, n: bytes(fw.fc[off:off + n]), fam), 'null': 0}


def needs_sine(case) -> bool:
    if case['case'] in SINE_FAMS or case['case'] in FRAME_FAMS:
        return True
    if case['case'] == 'objdraw':
        return any(obj_needs_sine(d) for d in case['state']['objs'])
    if case['case'] == 'filter':                        # FillCircle reads the sine table
        return case['state']['words'][f'{SD.FILTER_KIND:#x}'][1] == 2
    if case['case'] in BACKDROP_FAMS:
        st = case['state']
        return any(d is not None and ctrl_needs_sine(d) for d in st.get('far', []) + [st.get('bg')])
    return False


def model_vector(case, sine=None):
    fam, st, a = case['case'], case['state'], case['args']
    if sine is None and needs_sine(case):
        return None
    if fam == 'scene':
        return _model_scene(case, sine)
    if fam in FRAME_FAMS:
        try:
            return _model_frame(case, sine)
        except NotImplementedError as e:
            return {'unmodelled': str(e)}
    if fam in BACKDROP_FAMS:
        return _model_backdrop(case, sine)
    if fam in SCREEN_FAMS:
        return _model_screen(case, sine)
    if fam == 'objdraw':
        return _model_objs(case, sine)
    if fam == 'efcgl':
        try:
            return _model_efc(case, sine)
        except NotImplementedError as e:
            return {'unmodelled': str(e)}
    if fam == 'mat44':
        out = []
        for op in a['ops']:
            m = G.mat_invert(G._unarr(op[1])) if op[0] == 'invert' else G.mat_viewport(*op[1:5])
            out.append(G._arrhex(m))
        return {'out': out, 'null': 0}
    if fam == 'upvec':
        if sine is None:
            return None
        return {'up': _fl(FV.build_up_vector(sine, a['eye'], a['target'], a['angle'])).hex(),
                'null': 0}
    if sine is None and fam == 'view3d':
        return None
    fw = _fw_of(st['words'])
    const = _const_of(st['const'])
    g = G.graphics_of(st['gfx'], sine)
    out = {}
    if fam == 'view3d':
        FV.set_3d_mode(fw, g)
        if a.get('fog'):
            FV.set_3d_fog(fw, g, const)
    elif fam == 'fogs':
        out['alpha'] = FV.fog_alpha(fw, const)
        out['length'] = FV.fog_length(fw)
        out['positive'] = int(FV.fog_length(fw) > 0)
        FV.init_fog(fw, const)
    out.update({'gl': g.gl, 'state': g.snapshot(),
                'fc': _fc_out(lambda off, n: bytes(fw.fc[off:off + n]), fam), 'null': 0})
    return out



#: output values longer than this (JSON characters) are stored as their digest
DIGEST_OVER = 16000


def digest(v) -> dict:
    """``{'sha256', 'n'}`` of an output value (canonical JSON; *n* = its length)."""
    import hashlib
    import json
    raw = json.dumps(v, separators=(',', ':')).encode()
    return {'sha256': hashlib.sha256(raw).hexdigest(), 'n': len(v)}


def _is_digest(v) -> bool:
    return isinstance(v, dict) and set(v) == {'sha256', 'n'}


def compact(out: dict) -> dict:
    """An output as the fixture stores it: any value over :data:`DIGEST_OVER` JSON characters
    (the GL list of a whole frame, a frame's primitives) becomes its digest."""
    import json
    return {k: digest(v) if isinstance(v, (list, dict)) and
            len(json.dumps(v, separators=(',', ':'))) > DIGEST_OVER else v for k, v in out.items()}


def replay(vec, sine=None):
    """(model output == ``vec['expect']``, the model output); (None, None) when the vector
    needs the sine table and none is given.  Expected digests are compared with the digests
    of the model's values."""
    got = model_vector(vec, sine)
    if got is None:
        return None, None
    got = {k: v for k, v in got.items() if k != 'null'}
    for k, v in vec['expect'].items():
        if _is_digest(v) and k in got and not _is_digest(got[k]):
            got[k] = digest(got[k])
    return got == vec['expect'], got


# ------------------------------------------------------------- the frame ---
FRAME_FAMS = frozenset(('mapfield', 'encount'))
#: FieldClass bytes the frame families report: the zoom pair and the transpose matrix, the
#: distance / far point / inverse matrices, the fog end, the half screen
FRAME_OUT = ((0xdbb8, 0x58), (0xf8ac, 0xe0), (0xf9d4, 4), (0xfc14, 12))


def frame_of(case, sine):
    """(``field_frame.FieldFrame``, graphics model) of a ``mapfield`` / ``encount`` vector."""
    from ffd.field import draw_order as DO
    from ffd.field import field_frame as FF
    from ffd.field import map_draw as MD
    st = case['state']
    sc = DO.scene_of(st['scene'])
    wx = st.get('world_extra')
    if wx:
        sc.world.clear, sc.world.frame = wx['clear'], wx['frame']
        sc.world.slots, sc.world.tinfo = [list(v) for v in wx['slots']], [list(v) for v in wx['tinfo']]
    fw = FV.FieldWords()
    FF.scene_words(fw, sc)
    for k, (t, v) in st['words'].items():
        (fw.set_i if t == 'i' else fw.set_f)(int(k, 16), v)
    const = bytes(sc.world.const) + bytes(max(0, 0x100 - len(sc.world.const)))
    ctrls = {int(k): CD.ctrl_of(v) for k, v in st['ctrls'].items()}
    shadows = {int(k): CD.ctrl_of(v) for k, v in st['shadows'].items()}
    cv = CD.CharaView(sc, fw.fs(FV.SCREEN, 2), (1.0, 1.0, 1.0), (0.0, 0.0, 0.0),
                      {int(k): tuple(v) for k, v in st['extra'].items()}, ctrls, shadows)
    texs = [MD._tex_of(d) for d in st['tex']]
    prims = [[MD._prim_of(d, None) for d in st['prims'].get(str(k), st['prims'].get(k, []))]
             for k in range(len(sc.world.layers))]
    far = [None if d is None else CD.ctrl_of(d) for d in st.get('far', [])]
    bg = None if st.get('bg') is None else CD.ctrl_of(st['bg'])
    bd = BD.Backdrop(fw, const, far, bg)
    effects = {}
    for i, e in enumerate(st['effects']):
        effects[i] = FF.Effect(*model_efc_ops(e, sine, matrix=True))
    enc = None if st.get('enc') is None else FF.Effect(*model_efc_ops(st['enc'], sine, matrix=False))
    objs = model_objects(st['objs'])
    ff = FF.FieldFrame(fw, const, sc, texs, prims, cv, bd, effects, enc, objs, st.get('player', 0),
                       st.get('gc_colour', 0))
    g = CD.gfx_of(st['gfx'], sine)
    g.dest_h = st['gfx'].get('dest_h', int(st['gfx']['viewport'][1]))
    return ff, g


#: FieldClass bytes the scene family reports: the screen / scale words, both fade records, the
#: zoom vector
SCENE_OUT = ((0xc, 0x10), (0x1c, 0x48), (0xdbb8, 12))


def _model_scene(case, sine):
    from ffd.field import field_frame as FF
    st, a = case['state'], case['args']
    fw = _fw_of(st['words'])
    const = _const_of(st['const'])
    g = G.graphics_of(st['gfx'], sine)
    ss = SD.ScreenState(g, st.get('gc_colour', 0))
    hooks = FF.SceneHooks(g, st['answers'])
    op = a['op']
    if op == 'scene':
        FF.scene_draw(fw, g, hooks, ss, const, st['scale'], st['ratio'], st['world'])
    elif op in ('main', 'modemain'):
        FF.draw_main_process(fw, g, hooks, ss, const, st['world'])
    else:
        FF.draw_mode_battle_pause(fw, g, hooks, ss, const, st['world'])
    return {'gl': g.gl, 'state': g.snapshot(), 'gc': ss.gc_colour,
            'fc': {f'{off:#x}': bytes(fw.fc[off:off + n]).hex() for off, n in SCENE_OUT}, 'null': 0}


def _model_frame(case, sine):
    from ffd.field import field_frame as FF
    from ffd.field import map_draw as MD
    a = case['args']
    ff, g = frame_of(case, sine)
    op = a['op']
    if op == 'field':
        FF.draw_map_field(ff, g, a['zoom'])
    elif op == 'enc':
        FF.draw_encount_effect(ff, g, a['t'], a['T'], a['flags'], a['fade_start'])
    elif op == 'enc1':
        FF.draw_encount_effect_stored(ff, g)
    else:
        FF.create_encount_effect_screen(ff, g)
    fw = ff.fw
    pl = ff.scene.charas.get(ff.player)
    return {'gl': g.gl, 'state': CD.snapshot(g),
            'fc': {f'{off:#x}': bytes(fw.fc[off:off + n]).hex() for off, n in FRAME_OUT},
            'ctrls': {str(k): CD._ctrl_out(c) for k, c in sorted(ff.cv.ctrls.items())},
            'shadows': {str(k): CD._ctrl_out(c) for k, c in sorted(ff.cv.shadows.items())},
            'far': [None if c is None else bytes(c.c[A.C_POS:A.C_POS + 12]).hex()
                    for c in ff.bd.far[:len(case['state'].get('far', []))] + [ff.bd.bg]],
            'prims': {str(k): [MD._prim_out(p) for p in ps] for k, ps in enumerate(ff.layer_prims) if ps},
            'filters': [[t.min_filter, t.mag_filter] for t in ff.map_tex],
            'objs': [bytes(o.ctrl.c[OD.C_POS:OD.C_POS + 12]).hex() for o in ff.objects],
            'player': None if pl is None else pl.flags & 0xFFFFFFFF, 'gc': ff.gc_colour, 'null': 0}
