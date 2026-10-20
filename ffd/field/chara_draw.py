"""How the field draws a chara: ``FieldClass::DrawChara`` down to OpenGL ES.

Reference model of both ``DrawChara`` routines (spec ``docs/formats/maps.md`` "Drawing a chara";
HIGH: ARM, ``tools/charadraw_oracle.py``).  ``DrawMapAll`` (and ``DrawEncountEffect``) call
``DrawChara(gfx, chara, matrix)`` for a chara the draw order lists:

1. **Size**: ``MtxAnmData::GetAnimeRect`` of the chara's controller (``FieldClass+0x3e68 +
   0xf0·index``, index = chara +0x50) for its animation (+0x84) — only w and h are used.
2. **Screen point**, as the draw order computes it: x = +0x34 + pixel x (+0x54) (+ shake x),
   y = pixel y (+0x58) + 16 (+ shake y), each minus the layer's scroll and ``(int)`` camera, or
   wrapped by the map size when the layer wraps (``ffd.field.draw_order``).
3. **Wrap seam** (a layer wrapping in x only): a chara whose box is off the screen (its centre
   more than the screen width plus half its width from 0 either way) is tried at
   ``wrap(x + w) − w``; that point is kept unless it is still off the right side.
4. **Cull**: not drawn when x ± w/2 or y ± h/2 (y = +0x38 + screen y − height in 2D, +0x38 +
   screen y in 3D) is more than the screen width / height (FieldClass+0xc / +0x10) from 0.
5. **Cell flags** (``GetFloorAttributeOfPosition`` of the chara's layer and cell): 0x40 hides
   the chara; **0x100 with height < 16 is wading** (below).
6. **Alpha** = +0x6c · 255 / ``field_constant[0x58]`` (C division; 0 when the byte is 0).  In 3D
   view mode it fades with depth: with a = +0xf9d4, b = +0xf8bc, c = +0xf8ac (binary32), m = a +
   (b − a)/2, s = c + (m − c)/2, range = m − s and w = ``UnProjectRatio1``'s w of the point,
   alpha · (range − clamp(w − s, 0, range)) / range; z = −height.
7. **Shadow** (chara flag 0x8): the shadow controller (``+0x9d80 + 0xf0·index``) drawn at
   (x, y − +0x38) with alpha / 2, its position zeroed.
8. **Body**: ``SetTransposeMatrix(x, y, z, matrix)`` (``Translate`` without a matrix), the
   inverse of the field zoom (+0xdbc4, three floats) unless chara flag 0x20; the controller's
   position zeroed; every texture of its list with a GL name bound and filtered (nearest only for
   a flagged texture in 3D view mode, as the map layers); the controller drawn with alpha in its
   colour's low byte (``0xffffff00 | alpha``).  **Wading**: ``UnProject`` of the local point
   (0, −16) gives the water line; below it (``SetScissor``) the chara is drawn at half alpha,
   above it at full alpha.

``Get3DAnimeAlphaOfPosition`` is called on the way and its result thrown away;
``DrawCharaShadow`` has no caller.
"""

from __future__ import annotations

import struct
from typing import Dict, List, Optional

from ffd.effects import anime as A
from ffd.effects.keyframe import f32, trunc_i32
from ffd.field import draw_order as DO
from ffd.images import graphics3d as G

CTRL_BASE, SHADOW_BASE, CTRL_STRIDE = 0x3e68, 0x9d80, 0xf0
F_HIDE, F_WATER = 0x40, 0x100
CH_SHADOW, CH_NOZOOM = 0x8, 0x20
NEAREST, LINEAR = 0x2600, 0x2601
ALPHA_DEN = 0x58                       # field_constant byte: the alpha level count
WATER_Y = -16.0


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _half_alpha(a: int) -> int:
    """``cinc`` + ``lsr #1``: a / 2 toward zero as an unsigned shift."""
    return ((a + (1 if _s32(a) < 0 else 0)) & 0xFFFFFFFF) >> 1


def colour_of(a: int) -> int:
    return 0xFFFFFF00 | (a & 0xFFFFFFFF)


class Ctrl:
    """A chara's ``MtxAnmCtrl``: its 0xf0 bytes, the record set into it (or None), the textures
    of its list (None = a null entry) and the list's count (+0x30)."""

    def __init__(self, raw: bytes, rec: Optional[bytes] = None, half=0,
                 tex: Optional[List[Optional[G.Tex]]] = None, ntex=None):
        self.c = bytearray(raw)
        self.ad = A.AnimeData(rec) if rec else None
        if self.ad is not None:
            self.ad.half_texel = bool(half)
            self.c[A.C_DATA + 0x14] = int(bool(half))
        self.tex = list(tex or [])
        self.ntex = len(self.tex) if ntex is None else ntex

    def anim(self) -> int:
        return struct.unpack_from('<i', self.c, A.C_ANIM)[0]

    def zero_pos(self):
        self.c[A.C_POS:A.C_POS + 12] = bytes(12)

    def set_colour(self, v: int):
        struct.pack_into('<I', self.c, A.C_COLOUR, v & 0xFFFFFFFF)

    def draw(self, g: G.Graphics3D):
        """``MtxAnmCtrl::Draw`` (``ffd.effects.anime.ctrl_draw``) straight into *g*."""
        ids = [None if t is None else k for k, t in enumerate(self.tex)]
        rec = A.Gfx()
        A.ctrl_draw(bytes(self.c), self.ad, rec, ids, ids[0] if ids else None)
        G.apply_anime_ops(g, self.tex, rec.ops)


class CharaView:
    """What ``DrawChara`` reads besides the graphics object: the draw-order scene (chip world with
    ``field_constant.dat`` and the flag table, view mode, scroll records, shake, camera), the
    screen size (+0xc / +0x10), the zoom vector (+0xdbc4), the 3D fade words (+0xf9d4, +0xf8bc,
    +0xf8ac), the charas' extra words (+4 state, +0x6c alpha level) and their controllers."""

    def __init__(self, scene: DO.Scene, screen=(640.0, 384.0), zoom=(1.0, 1.0, 1.0),
                 fade=(0.0, 0.0, 0.0), extra=None, ctrls=None, shadows=None):
        self.scene, self.screen = scene, tuple(screen)
        self.zoom, self.fade = tuple(zoom), tuple(fade)
        self.extra: Dict[int, tuple] = dict(extra or {})          # chara → (state, alpha)
        self.ctrls: Dict[int, Ctrl] = dict(ctrls or {})
        self.shadows: Dict[int, Ctrl] = dict(shadows or {})


def screen_point(cv: CharaView, ch: DO.Chara, rect) -> Optional[tuple]:
    """``DrawChara(gfx, chara, matrix)`` up to its call of the inner routine: (x, y, alpha,
    wading) or None when the chara is culled or hidden."""
    sc, w = cv.scene, cv.scene.world
    rw, rh = rect[2], rect[3]
    layer = _s32(ch.layer)
    lay = w.layers[layer] if 0 <= layer < len(w.layers) else None
    wx, wy = bool(lay and lay.wrap_x), bool(lay and lay.wrap_y)
    sx = DO._axis(sc, ch, _s32(ch.ox + ch.px), 0, wx, w.w, sc.cam[0])
    sy = DO._axis(sc, ch, _s32(ch.py + 0x10), 1, wy, w.h, sc.cam[1])
    FW, FH = cv.screen
    if wx:
        half = f32(rw * 0.5)
        sxf = f32(float(sx))
        if f32(half + sxf) < -FW or f32(sxf - half) > FW:
            x2 = _s32(ch.ox + ch.px)
            if DO._shaking(sc, ch):
                x2 = _s32(x2 + sc.shake_xy[0])
            t = trunc_i32(f32(rw + f32(float(x2))))
            m = _s32(w.w << 5)
            t = _s32(_s32(t - _s32(sc.scroll_of(layer)[0])) + m)
            t = _s32(t - _s32(DO._sdiv(t, m) * m))
            sx2 = _s32(t - trunc_i32(f32(sc.cam[0])))
            f = f32(f32(float(sx2)) - rw)
            if not f32(f32(float(trunc_i32(f))) - half) > FW:
                sx = trunc_i32(f)
    half = f32(rw * 0.5)
    sxf = f32(float(sx))
    zsub = 0 if sc.view == 1 else _s32(ch.height)
    if f32(half + sxf) < -FW or f32(sxf - half) > FW:
        return None
    y = _s32(_s32(ch.oy + sy) - zsub)
    halfh = f32(rh * 0.5)
    yf = f32(float(y))
    if f32(halfh + yf) < -FH or f32(yf - halfh) > FH:
        return None
    flags = DO.cell_flags(sc, ch) & 0xFFFFFFFF
    if flags & F_HIDE:
        return None
    state, level = cv.extra.get(_chara_id(cv, ch), (0, 0))
    den = w.const_byte(ALPHA_DEN)
    num = _s32(_s32(level << 8) - level)
    alpha = 0 if den == 0 else _s32(DO._sdiv(num, den))
    wading = int(_s32(ch.height) < 16) & (flags >> 8)
    return sx, y, alpha, wading & 1


def _chara_id(cv: CharaView, ch: DO.Chara) -> int:
    for k, v in cv.scene.charas.items():
        if v is ch:
            return k
    return -1


def _inv_zoom(g: G.Graphics3D, zoom) -> None:
    g.scale(G._div(1.0, zoom[0]), G._div(1.0, zoom[1]), G._div(1.0, zoom[2]), 1.0)


def draw_at(cv: CharaView, g: G.Graphics3D, ch: DO.Chara, x: int, y: int, alpha: int,
            wading: int, matrix: Optional[List[float]]) -> None:
    """The inner ``DrawChara(gfx, chara, x, y, ·, alpha, wading, matrix)``."""
    cid = _chara_id(cv, ch)
    state, _level = cv.extra.get(cid, (0, 0))
    if _s32(state) == -1:
        return
    xf, yf = f32(float(_s32(x))), f32(float(_s32(y)))
    fl = ch.flags & 0xFFFFFFFF
    idx = _s32(ch.index)
    z, fade = 0.0, alpha
    if cv.scene.view == 1:
        a, b, c = cv.fade
        mid = f32(a + f32(f32(b - a) * 0.5))
        s = f32(c + f32(f32(mid - c) * 0.5))
        rng = f32(mid - s)
        wv = g.unproject_ratio1((xf, yf, 0.0))[3]
        t = G.min_f(G.max_f(f32(wv - s), 0.0), rng)
        fade = trunc_i32(f32(G._div(f32(rng - t), rng) * f32(float(_s32(alpha)))))
        z = f32(float(_s32(-ch.height)))
    if fl & CH_SHADOW:
        g.push_matrix()
        g.translate(xf, f32(yf - f32(float(_s32(ch.oy)))), 0.0)
        if not fl & CH_NOZOOM:
            _inv_zoom(g, cv.zoom)
        sh = cv.shadows[idx]
        sh.zero_pos()
        sh.set_colour(colour_of(_half_alpha(alpha)))
        sh.draw(g)
        g.pop_matrix()
    g.push_matrix()
    if matrix is not None:
        g.set_transpose_matrix(xf, yf, z, matrix)
    else:
        g.translate(xf, yf, z)
    if not fl & CH_NOZOOM:
        _inv_zoom(g, cv.zoom)
    ct = cv.ctrls[idx]
    ct.zero_pos()
    for k in range(max(0, ct.ntex)):
        t = ct.tex[k] if k < len(ct.tex) else None
        if t is None or t.name == 0:
            continue
        g.bind_texture(t)
        f = NEAREST if t.nearest and cv.scene.view == 1 else LINEAR
        g.set_interpolate_filter(t, f, f)
    if wading == 1:
        _wx, wy, _wz = g.unproject((0.0, WATER_Y, 0.0))
        cut = G.max_f(0.0, f32(f32(g.viewport[1] - wy) * g.ratio[1]))
        g.set_scissor(0, trunc_i32(cut), 640, trunc_i32(f32(384.0 - cut)))
        ct.set_colour(colour_of(_half_alpha(fade)))
        ct.draw(g)
        g.reset_scissor()
        ct.set_colour(colour_of(fade))
        if cut > 0.0:
            g.set_scissor(0, 0, 640, trunc_i32(f32(cut + 1.0)))
            ct.draw(g)
            g.reset_scissor()
    else:
        ct.set_colour(colour_of(fade))
        ct.draw(g)
    g.pop_matrix()


def draw_chara(cv: CharaView, g: G.Graphics3D, ch: DO.Chara,
               matrix: Optional[List[float]] = None) -> Optional[tuple]:
    """``FieldClass::DrawChara(gfx, chara, matrix)``; returns the inner call's (x, y, alpha,
    wading) or None when nothing was drawn."""
    ct = cv.ctrls[_s32(ch.index)]
    rect = A.anime_rect(ct.ad, ct.anim()) if ct.ad is not None else None
    if rect is None:
        raise ValueError('a chara whose animation id is out of range (the original reads '
                         'whatever is in s2 / s3)')
    p = screen_point(cv, ch, rect)
    if p is None:
        return None
    draw_at(cv, g, ch, *p, matrix)
    return p


# ----------------------------------------------------------------- vectors ---
SCHEMA = 'fforacle.field.chara_draw/1'
FAMILIES = ('unproj1', 'scissor', 'chara2d', 'chara3d')


def _tex_of(d) -> Optional[G.Tex]:
    if d is None:
        return None
    t = G.Tex.of(d)
    t.nearest = d.get('nearest', 0)
    return t


def ctrl_of(d) -> Ctrl:
    return Ctrl(bytes.fromhex(d['ctrl']), bytes.fromhex(d['rec']) if d.get('rec') else None,
                d.get('half', 0), [_tex_of(t) for t in d['tex']], d.get('ntex'))


def gfx_of(st, sine=None) -> G.Graphics3D:
    g = G.graphics_of(st, sine)
    g.viewport = tuple(st['viewport'])
    g.vp_origin = tuple(st.get('origin', (0.0, 0.0)))
    g.ratio = tuple(st.get('ratio', (1.0, 1.0)))
    return g


def view_of(st) -> CharaView:
    sc = DO.scene_of(st['scene'])
    return CharaView(sc, st['screen'], st['zoom'], st['fade'],
                     {int(k): tuple(v) for k, v in st['extra'].items()},
                     {int(k): ctrl_of(v) for k, v in st['ctrls'].items()},
                     {int(k): ctrl_of(v) for k, v in st['shadows'].items()})


def snapshot(g: G.Graphics3D) -> dict:
    r = g.scissor_rect.get(g.scissor_idx)
    return dict(g.snapshot(), scissor=g.scissor_on,
                rect='00' * 16 if r is None else G._arr(list(r)))


def _ctrl_out(ct: Ctrl) -> str:
    return bytes(ct.c[A.C_POS:A.C_POS + 12]).hex() + bytes(ct.c[A.C_COLOUR:A.C_COLOUR + 4]).hex()


def needs_sine(case) -> bool:
    return bool(case['state'].get('sine'))


def model_vector(case, sine=None) -> Optional[dict]:
    """One vector's expected outputs (schema ``fforacle.field.chara_draw/1``); None when it needs
    the sine table and none is given."""
    if sine is None and needs_sine(case):
        return None
    st, a = case['state'], case['args']
    g = gfx_of(st['gfx'], sine)
    if case['case'] == 'unproj1':
        return {'out': [G._arr(g.unproject_ratio1(v)) for v in a['points']]}
    if case['case'] == 'scissor':
        for op in a['ops']:
            if op[0] == 'set':
                g.scissor_idx = op[5]
                g.set_scissor(*op[1:5])
            else:
                g.reset_scissor()
        return {'gl': g.gl, 'state': snapshot(g)}
    cv = view_of(st)
    ch = cv.scene.charas[a['chara']]
    mat = G._unarr(a['matrix']) if a.get('matrix') else None
    draw_chara(cv, g, ch, mat)
    idx = _s32(ch.index)
    out = {'gl': g.gl, 'state': snapshot(g), 'ctrl': _ctrl_out(cv.ctrls[idx]),
           'filters': [[t.min_filter, t.mag_filter] if t is not None else None
                       for t in cv.ctrls[idx].tex]}
    if idx in cv.shadows:
        out['shadow'] = _ctrl_out(cv.shadows[idx])
    return out


def replay(vec, sine=None):
    got = model_vector(vec, sine)
    if got is None:
        return None, None
    return all(got.get(k) == v for k, v in vec['expect'].items()), got
