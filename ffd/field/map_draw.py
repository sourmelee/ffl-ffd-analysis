"""How the field draws a map layer: ``FieldClass::DrawMapChips`` down to OpenGL ES.

Reference model of the original routine (spec ``docs/formats/maps.md`` "Drawing a layer";
HIGH: ARM, ``tools/mapdraw_oracle.py``).  ``DrawMapAll`` calls it for every tiled layer in the
draw order with the layer's scroll record words +0x28 / +0x2c as the pixel offsets (sx, sy):

1. **Two primitives per layer**, one per sheet slot (``*(FieldClass+0xdbb0) + 0xc0·layer`` and
   ``+ 0x60``; ``GL_TRIANGLES`` with texcoords, 3 276 vertices each — ``FieldSceneInit``): the
   counts reset, the textures 0x6c / 0x6d attached, ``1 / width`` and ``1 / height`` of each
   texture's **physical** size kept; a texture with a GL name is bound (``BindTexture``) and
   filtered ``GL_NEAREST`` when its ICP draw-nearest flag (+0x64) is set and the field is in
   3D view mode (+0xaf0 = 1), else ``GL_LINEAR`` (``SetInterpolateFilter``).
2. **Rows**: py = camera y (+0xfc18) + sy; rows r from ``trunc((py − (H/2 + 96)) / 32)`` up to
   (not including) ``trunc((py + H/2 + 32) / 32)`` (H = FieldClass+0x10).  For each, y0 =
   32·r − py, y1 = y0 + 32; ``UnProject`` (0, y0, 0) and (0, y1, 0) to window coordinates —
   the row is skipped when the first is above the window (y < 0) or the second below
   (y > ``GetDestinationHeight``); otherwise the window points (0, y) and (W, y) of the row's
   top are taken back to map space with ``Project`` through FieldClass+0xf8cc / +0xf90c /
   +0xf94c (the inverse viewport, projection and modelview ``DrawMapField`` stores) and the
   clip-space ``UnProjectRatio`` of (0, y0, 0); columns c0 = ``trunc((px + left − 32) / 32)``
   … c1 = ``trunc((px + right + 32) / 32)``, px = camera x (+0xfc14) + sx.
3. **Cells**: ``GetUpdateChipIDOfPosition(layer, x, y)`` (``ffd.field.chips``) for x = c0 … c1;
   on a layer that wraps, x = (c0 + W + k) mod W / y = (H + r) mod H (C remainder; W, H = the
   map size in cells).  The clear-chip answer 0xfffffffe and chip 0 draw nothing; else the
   chip's sheet (id >> 8), column (id & 15) and row (id >> 4 & 15) on the 512-px-wide sheet.
4. **Runs**: neighbouring cells on the same sheet and sheet row whose sheet columns count up by
   one become one quad; each quad = 2 triangles (6 vertices, z 0) from (32·c − px, y0) to
   (… + 32·n, y1) with texcoords ``(32·col + 0.5) / pw`` … ``(32·(col + n) − 0.5) / pw``,
   ``(32·row + 0.5) / ph`` … ``(32·row + 32 − 0.5) / ph`` — **half a texel inside** each edge.
5. ``DrawPrimitive`` for each sheet that got a quad (the first sheet only when the row range
   was not empty).

A view wider than 256 cells overflows the original's stack arrays (refused here).
"""

from __future__ import annotations

from typing import List, Optional

from ffd.effects.keyframe import f32, trunc_i32
from ffd.field import chips as C
from ffd.images import graphics3d as G

MAX_CELLS = 256
NEAREST, LINEAR = 0x2600, 0x2601


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _sdiv(a: int, b: int) -> int:
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b > 0) else -q)


def _cmod(a: int, b: int) -> int:
    """``sdiv`` + ``msub``: the C remainder (a when b is 0)."""
    return _s32(a - _s32(_sdiv(a, b) * b))


class MapView:
    """What ``DrawMapChips`` reads besides the chip world: the field size (+0xc / +0x10,
    floats), camera (+0xfc14 / +0xfc18), view mode (+0xaf0), the three inverse matrices
    (+0xf8cc / +0xf90c / +0xf94c) and the two sheet textures with their primitives."""

    def __init__(self, world: C.ChipWorld, size=(640.0, 384.0), cam=(320.0, 192.0), view=0,
                 inv_vp=None, inv_proj=None, inv_mv=None, tex=None, prims=None):
        self.world, self.size, self.cam, self.view = world, tuple(size), tuple(cam), view
        ident = G.identity()
        self.inv_vp, self.inv_proj, self.inv_mv = (list(m or ident) for m in
                                                   (inv_vp, inv_proj, inv_mv))
        self.tex = list(tex or [G.Tex(), G.Tex()])
        self.prims = list(prims or [G.Primitive(), G.Primitive()])


def draw_map_chips(mv: MapView, g: G.Graphics3D, layer: int, sx: int, sy: int) -> List[list]:
    """``FieldClass::DrawMapChips(gfx, layer, sx, sy)``; returns the quads emitted as
    ``[sheet, column c, cell count n, row r]`` (the GL calls go to ``g.gl``)."""
    w = mv.world
    py = f32(mv.cam[1] + f32(float(sy)))
    half = f32(mv.size[1] * 0.5)
    lo = f32(py - f32(half + 96.0))
    hi = f32(py + f32(half + 32.0))
    inv = []
    for s in (0, 1):
        t, p = mv.tex[s], mv.prims[s]
        p.init_count()
        p.tex = t
        inv.append((G._div(1.0, f32(float(t.pw))), G._div(1.0, f32(float(t.ph)))))
        if t.name != 0:
            g.bind_texture(t)
            f = NEAREST if t.nearest and mv.view == 1 else LINEAR
            g.set_interpolate_filter(t, f, f)
    r0, r1 = trunc_i32(f32(lo * 0.03125)), trunc_i32(f32(hi * 0.03125))
    px = f32(mv.cam[0] + f32(float(sx)))
    used = [False, False]
    quads = []
    W, H = w.w, w.h
    valid = 0 <= layer < len(w.layers)
    lay = w.layers[layer] if valid else None
    for r in range(r0, r1):
        y0 = f32(f32(float(_s32(r << 5))) - py)
        y1 = f32(y0 + 32.0)
        top = g.unproject((0.0, y0, 0.0))[1]
        bot = g.unproject((0.0, y1, 0.0))[1]
        if top < 0.0:
            continue
        if bot > f32(float(g.dest_h)):
            continue
        v4 = g.unproject_ratio((0.0, y0, 0.0))
        left = g.project((0.0, top), v4, mv.inv_vp, mv.inv_proj, mv.inv_mv)[0]
        right = g.project((mv.size[0], top), v4, mv.inv_vp, mv.inv_proj, mv.inv_mv)[0]
        c0 = trunc_i32(f32(f32(f32(px + left) + -32.0) * 0.03125))
        c1 = trunc_i32(f32(f32(f32(px + right) + 32.0) * 0.03125))
        if c0 > c1:
            continue
        n = c1 - c0 + 1
        if n > MAX_CELLS:
            raise ValueError('more than 256 visible cells in a row')
        cells: List[Optional[tuple]] = []
        for k in range(n):
            x, y = _s32(c0 + k), r
            if valid:
                if lay.wrap_x:
                    x = _cmod(_s32(c0 + W + k), W)
                if lay.wrap_y:
                    y = _cmod(_s32(H + r), H)
            chip = C.update_chip_id_of_position(w, layer, x, y) & 0xFFFFFFFF
            if chip == 0xFFFFFFFE or chip == 0:
                cells.append(None)
                continue
            sheet = _s32(chip) >> 8
            cells.append(None if sheet < 0 else (sheet, chip & 0xf, (chip & 0xff) >> 4))
        c, k = c0, 0
        while True:
            cell = cells[k]
            if cell is not None:
                sheet, col, row = cell
                run = 1
                while k + run < n:
                    nx = cells[k + run]
                    if nx is None or nx[0] != sheet or nx[2] != row:
                        break
                    if col + run != nx[1]:
                        break
                    run += 1
                if sheet not in (0, 1):
                    raise ValueError('a sheet slot past 1 reads outside the original arrays')
                iw, ih = inv[sheet]
                xl = f32(f32(float(_s32(c << 5))) - px)
                xr = G.fma32(f32(float(run)), 32.0, xl)
                u0 = f32(f32(f32(float(_s32(col << 5))) + 0.5) * iw)
                u1 = f32(f32(f32(float(_s32((run + col) << 5))) - 0.5) * iw)
                v0 = f32(f32(f32(float(_s32(row << 5))) + 0.5) * ih)
                v1 = f32(f32(f32(float(_s32((row << 5) + 32))) - 0.5) * ih)
                p = mv.prims[sheet]
                used[sheet] = True
                for vx, vy, tu, tv in ((xl, y0, u0, v0), (xr, y0, u1, v0), (xl, y1, u0, v1),
                                       (xr, y0, u1, v0), (xr, y1, u1, v1), (xl, y1, u0, v1)):
                    p.vertex3f(vx, vy, 0.0)
                    p.texcoord2f(tu, tv)
                quads.append([sheet, c, run, r])
                c += run - 1
                k += run - 1
            k += 1
            if c >= c1:
                break
            c += 1
    if r0 < r1 and used[0]:
        g.draw_primitive(mv.prims[0])
    if used[1]:
        g.draw_primitive(mv.prims[1])
    return quads


# ----------------------------------------------------------------- vectors ---
SCHEMA = 'fforacle.field.map_draw/1'
FAMILIES = ('prim', 'proj', 'chips2d', 'chips3d')


def _tex_of(d) -> G.Tex:
    t = G.Tex.of(d)
    t.nearest = d.get('nearest', 0)
    return t


def _prim_of(d, tex) -> G.Primitive:
    return G.Primitive(tex, d['mode'], d['flags'], d['cap'], G._unarr(d['colour']))


def view_of(st) -> MapView:
    from ffd.field.chip_vectors import world_of
    texs = [_tex_of(d) for d in st['tex']]
    return MapView(world_of(st['world']), st['size'], st['cam'], st['view'],
                   G._unarr(st['inv_vp']), G._unarr(st['inv_proj']), G._unarr(st['inv_mv']),
                   texs, [_prim_of(d, t) for d, t in zip(st['prims'], texs)])


def _gfx_of(st) -> G.Graphics3D:
    g = G.graphics_of(st['gfx'], None)
    g.viewport = tuple(st['gfx']['viewport'])
    g.dest_h = st['gfx']['dest_h']
    return g


def _prim_out(p: G.Primitive) -> dict:
    return {'v': G._arr(p.v), 't': G._arr(p.t)}


def model_vector(case) -> dict:
    """One vector's expected outputs (schema ``fforacle.field.map_draw/1``)."""
    st, a = case['state'], case['args']
    g = _gfx_of(st)
    if case['case'] == 'prim':
        d = st['prim']
        tex = _tex_of(d['tex']) if d.get('tex') else None
        p = G.Primitive(tex, d['mode'], d['flags'], d['cap'], G._unarr(d['colour']))
        for op in a['ops']:
            k = op[0]
            if k == 'reset':
                p.init_count()
            elif k == 'v':
                p.vertex3f(*op[1:4])
            elif k == 't':
                p.texcoord2f(*op[1:3])
            elif k == 'c':
                p.color4d(*op[1:5])
            elif k == 'n':
                p.normal3f(*op[1:4])
            elif k == 'draw':
                g.draw_primitive(p)
        return {'gl': g.gl, 'counts': [len(p.v) // 3, len(p.t) // 2, len(p.c) // 4,
                                       len(p.n) // 3], 'state': g.snapshot()}
    if case['case'] == 'proj':
        out = []
        for op in a['ops']:
            if op[0] == 'un':
                out.append(G._arr(g.unproject(op[1:4])))
            elif op[0] == 'ratio':
                out.append(G._arr(g.unproject_ratio(op[1:4])))
            else:
                out.append(G._arr(G.Graphics3D.project(op[1:3], *map(G._unarr, op[3:7]))))
        return {'out': out}
    mv = view_of(st)
    draw_map_chips(mv, g, a['layer'], a['sx'], a['sy'])
    return {'gl': g.gl, 'prims': [_prim_out(p) for p in mv.prims],
            'filters': [[t.min_filter, t.mag_filter] for t in mv.tex], 'state': g.snapshot()}


def replay(vec):
    got = model_vector(vec)
    return all(got.get(k) == v for k, v in vec['expect'].items()), got
