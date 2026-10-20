"""Software rasteriser for the effect draw stream — a *preview* of what ``MtxGraphics3D`` does
with ``keyframe.draw_ops`` and ``anime.AnimeData.draw`` (float64 matrices, not bit-exact f32).

Grounded in the decompile (MEDIUM until a GL-trace oracle exists):

* matrix stack: ``Translate`` / ``RotateRad`` about +z (x' = x·cos − y·sin, y' = x·sin + y·cos) /
  ``Scale`` / ``Flip`` post-multiplied onto the current matrix (column vectors, like GL);
* ``CalcFlipMatrix`` (c:35512): flip n in 1..7 reads four 7-entry tables at ELF 0x317fc4 /
  0x317fe0 / 0x317ffc / 0x318018 → m00, m01, m10, m11 (``FLIP`` below; 1 = mirror x,
  2 = mirror y, 3 = both, 4..7 the quarter-turn / transpose family); anything else identity;
* ``DrawImageEx`` (c:46598): the quad's texture u axis runs along edge e1 and v along e2, per
  orientation 0..7 (``ORIENT``); anchor bits 1 / 2 centre / right-align x, 4 / 5 centre /
  bottom-align y (widths swap when orientation bit 2 is set); nearest texel sampling
  (GL_NEAREST — pixel art is never smoothed); vertex colour modulates the texel;
* ``SetBlendMode`` (c:~0x4708b0): 0 off, 1 / 3 (SRC_ALPHA, ONE_MINUS_SRC_ALPHA), 2 (SRC_ALPHA,
  ONE), 4 (ZERO, SRC_COLOR), 5 (DST_COLOR, ZERO), 6 (DST_COLOR, ONE), 7 (DST_COLOR,
  ONE_MINUS_SRC_COLOR); alpha test GREATER 0.01.

Rectangles and circle outlines (layer kinds 5 / 7) are drawn as filled / outlined local-space
shapes.  Filled circles follow the original's triangle fan (``MtxGraphics3D::FillCircle``): n rim
points **22.5° apart whatever n is**, closed back to the first, centre-to-rim colour, every
triangle blended on its own — so n = 16 is a disc, n = 6 a 112.5° wedge plus a chord triangle,
n = 32 a disc covered twice.

The exact OpenGL ES stream (matrices and vertices to the bit) is ``ffd.images.graphics3d``
(HIGH, ARM); this module remains a float64 *preview* of what GL then rasterises.
"""
from __future__ import annotations

import math
from typing import Callable, Optional

import numpy as np

# CalcFlipMatrix tables (index flip − 1) — m00, m01, m10, m11.
FLIP = {
    1: (-1, 0, 0, 1), 2: (1, 0, 0, -1), 3: (-1, 0, 0, -1), 4: (0, 1, -1, 0),
    5: (0, 1, 1, 0), 6: (0, -1, -1, 0), 7: (0, -1, 1, 0),
}
# DrawImageEx orientation → (origin shift in (w, h) units, e1 unit, e2 unit)
ORIENT = {
    0: ((0, 0, 0, 0), (1, 0), (0, 1)),
    1: ((1, 0, 0, 0), (-1, 0), (0, 1)),       # x += w
    2: ((0, 0, 0, 1), (1, 0), (0, -1)),       # y += h
    3: ((1, 0, 0, 1), (-1, 0), (0, -1)),
    4: ((0, 0, 1, 0), (0, -1), (1, 0)),       # y += w
    5: ((0, 0, 0, 0), (0, 1), (1, 0)),
    6: ((0, 1, 1, 0), (0, -1), (-1, 0)),      # x += h, y += w
    7: ((0, 1, 0, 0), (0, 1), (-1, 0)),       # x += h
}


def rgba_floats(c: int):
    c &= 0xffffffff
    return np.array([(c >> 24) & 0xff, (c >> 16) & 0xff, (c >> 8) & 0xff, c & 0xff], np.float32) / 255.0


class Canvas:
    """RGB float canvas + GL-ish state (matrix stack, blend mode)."""

    def __init__(self, w=640, h=384, bg=(0.10, 0.10, 0.12)):
        self.w, self.h = w, h
        self.px = np.empty((h, w, 3), np.float32)
        self.px[:] = bg
        self.m = np.eye(3)
        self.stack = []
        self.blend = 1
        self.stats = {'quads': 0, 'pixels': 0, 'missing_textures': set()}

    # ---- matrix stack
    def push(self):
        self.stack.append(self.m.copy())

    def pop(self):
        self.m = self.stack.pop() if self.stack else np.eye(3)

    def mul(self, a, b, c, d, tx=0.0, ty=0.0):
        self.m = self.m @ np.array([[a, b, tx], [c, d, ty], [0, 0, 1.0]])

    def translate(self, x, y, _z=0.0):
        self.mul(1, 0, 0, 1, x, y)

    def rotate(self, rad):
        c, s = math.cos(rad), math.sin(rad)
        self.mul(c, -s, s, c)

    def scale(self, sx, sy, *_):
        self.mul(sx, 0, 0, sy)

    def flip(self, n):
        if n in FLIP:
            self.mul(*FLIP[n])

    # ---- rasterising
    def _bbox(self, pts):
        xs, ys = pts[:, 0], pts[:, 1]
        x0, x1 = max(0, int(math.floor(xs.min()))), min(self.w, int(math.ceil(xs.max())))
        y0, y1 = max(0, int(math.floor(ys.min()))), min(self.h, int(math.ceil(ys.max())))
        return x0, y0, x1, y1

    def _local(self, fwd, box):
        """Pixel centres of ``box`` mapped through the inverse of the 3×3 ``fwd``."""
        x0, y0, x1, y1 = box
        inv = np.linalg.inv(fwd).astype(np.float32)
        gx = (np.arange(x0, x1, dtype=np.float32) + 0.5)[None, :]
        gy = (np.arange(y0, y1, dtype=np.float32) + 0.5)[:, None]
        lx = inv[0, 0] * gx + inv[0, 1] * gy + inv[0, 2]
        ly = inv[1, 0] * gx + inv[1, 1] * gy + inv[1, 2]
        return lx, ly

    def _blend(self, ys, xs, s, a):
        """Blend source pixels (N×3 colour, N alpha) into canvas pixels (ys, xs)."""
        keep = a > 0.01                                  # alpha test
        if not keep.all():
            ys, xs, s, a = ys[keep], xs[keep], s[keep], a[keep]
        if len(ys) == 0:
            return
        flat = self.px.reshape(-1, 3)
        idx = ys * self.w + xs
        d = np.take(flat, idx, axis=0)
        a = a[:, None]
        m = self.blend
        if m == 0:
            out = s
        elif m == 2:
            out = s * a + d
        elif m in (4, 5):
            out = s * d
        elif m == 6:
            out = s * d + d
        elif m == 7:
            out = s * d + d * (1 - s)
        else:                                            # 1, 3 (and unknown)
            out = s * a + d * (1 - a)
        out = np.clip(out, 0.0, 1.0)
        flat[idx] = out
        self.stats['pixels'] += len(ys)

    def image(self, tex: Optional[np.ndarray], x, y, w, h, u, v, tw, th, orient, rgba, anchor=9):
        """``DrawImageEx(tex, x, y, w, h, u, v, tw, th, orient, rgba, anchor)``; ``tex`` is an
        (H, W, 4) float32 array in 0..1 (``None`` draws a magenta placeholder)."""
        if w == 0 or h == 0:
            return
        ww, hh = (h, w) if orient & 4 else (w, h)
        iw, ih = int(ww), int(hh)
        ax = -int(iw / 2) if anchor & 2 else (-iw if anchor & 4 else 0)
        ay = -int(ih / 2) if anchor & 16 else (-ih if anchor & 32 else 0)
        (sw, sw2, sh, sh2), e1, e2 = ORIENT.get(orient, ORIENT[0])
        ox = x + sw * w + sw2 * h + ax
        oy = y + sh * w + sh2 * h + ay
        # local quad: P(s, t) = o + e1·s·w + e2·t·h, s, t ∈ [0, 1]
        q = np.array([[e1[0] * w, e2[0] * h, ox], [e1[1] * w, e2[1] * h, oy], [0, 0, 1.0]])
        fwd = self.m @ q
        corners = np.array([fwd @ np.array([s_, t_, 1.0]) for s_ in (0, 1) for t_ in (0, 1)])[:, :2]
        box = self._bbox(corners)
        if box[0] >= box[2] or box[1] >= box[3]:
            return
        try:
            s, t = self._local(fwd, box)
        except np.linalg.LinAlgError:
            return
        iy, ix = np.nonzero((s >= 0) & (s < 1) & (t >= 0) & (t < 1))
        if len(iy) == 0:
            return
        s, t = s[iy, ix], t[iy, ix]
        col = rgba_floats(rgba)
        if tex is None:
            texel = np.broadcast_to(np.array([1.0, 0.0, 1.0, 0.6], np.float32), (len(iy), 4))
        else:
            H, W = tex.shape[:2]
            tu = np.floor(u + s * tw).astype(np.int32)
            tv = np.floor(v + t * th).astype(np.int32)
            ok = (tu >= 0) & (tu < W) & (tv >= 0) & (tv < H)
            if not ok.all():
                iy, ix, tu, tv = iy[ok], ix[ok], tu[ok], tv[ok]
            texel = tex[tv, tu]
        src = texel * col
        self.stats['quads'] += 1
        self._blend(iy + box[1], ix + box[0], src[:, :3], src[:, 3])

    def shape(self, kind, rgba, w=0.0, h=0.0, x=0.0, y=0.0, radius=0.0, inner=None, outline=False):
        """Untextured rectangle (x, y, w, h) or circle (radius; ``inner`` colour at the centre)."""
        if kind == 'rect':
            corners_l = [(x, y), (x + w, y), (x, y + h), (x + w, y + h)]
        else:
            corners_l = [(-radius, -radius), (radius, -radius), (-radius, radius), (radius, radius)]
        pts = np.array([(self.m @ np.array([cx, cy, 1.0]))[:2] for cx, cy in corners_l])
        box = self._bbox(pts)
        if box[0] >= box[2] or box[1] >= box[3]:
            return
        try:
            lx, ly = self._local(self.m, box)
        except np.linalg.LinAlgError:
            return
        col = rgba_floats(rgba)
        if kind == 'rect':
            inside = (lx >= x) & (lx < x + w) & (ly >= y) & (ly < y + h)
            if outline:
                inside &= ~((lx >= x + 1) & (lx < x + w - 1) & (ly >= y + 1) & (ly < y + h - 1))
            iy, ix = np.nonzero(inside)
            src = np.broadcast_to(col, (len(iy), 4))
        else:
            r = np.hypot(lx, ly)
            inside = r <= radius
            if outline:
                inside &= r >= radius - 1
            iy, ix = np.nonzero(inside)
            if inner is not None and radius > 0:
                f = np.clip(r[iy, ix] / radius, 0, 1)[:, None]
                src = rgba_floats(inner) * (1 - f) + col * f
            else:
                src = np.broadcast_to(col, (len(iy), 4))
        if len(iy):
            self._blend(iy + box[1], ix + box[0], src[:, :3], src[:, 3])

    def fan(self, radius, rim, centre, n, step=math.pi / 8):
        """``FillCircle(0, 0, radius, centre, rim, n)``: GL_TRIANGLE_FAN of the centre and n
        rim points ``step`` apart (closed back to the first), Gouraud centre → rim colour."""
        if n < 1:
            return
        rim_c, cen_c = rgba_floats(rim), rgba_floats(centre)
        pts = [(radius * math.cos(k * step), radius * math.sin(k * step)) for k in range(n)]
        for k in range(n):
            a, b = pts[k], pts[(k + 1) % n]
            det = a[0] * b[1] - a[1] * b[0]
            if det == 0:
                continue
            tri = np.array([(self.m @ np.array([px, py, 1.0]))[:2]
                            for px, py in ((0.0, 0.0), a, b)])
            box = self._bbox(tri)
            if box[0] >= box[2] or box[1] >= box[3]:
                continue
            try:
                lx, ly = self._local(self.m, box)
            except np.linalg.LinAlgError:
                return
            la = (lx * b[1] - ly * b[0]) / det
            lb = (a[0] * ly - a[1] * lx) / det
            inside = (la >= 0) & (lb > 0) & (la + lb <= 1)
            iy, ix = np.nonzero(inside)
            if not len(iy):
                continue
            t = (la + lb)[iy, ix][:, None]
            src = cen_c * (1 - t) + rim_c * t
            self._blend(iy + box[1], ix + box[0], src[:, :3], src[:, 3])

    def to_image(self, zoom: int = 1):
        from PIL import Image
        im = Image.fromarray((self.px * 255 + 0.5).astype(np.uint8), 'RGB')
        if zoom > 1:                                   # integer nearest-neighbour only
            im = im.resize((self.w * zoom, self.h * zoom), Image.NEAREST)
        return im


TextureFn = Callable[[int, int], Optional[np.ndarray]]      # (group, entry) -> RGBA float array


def render_ops(canvas: Canvas, ops: list, layer_anime: dict, textures: TextureFn, layer_image: dict = None,
               log: list = None) -> None:
    """Execute a ``keyframe.draw_ops`` stream.  ``layer_anime[li] = AnimeData`` for kind-3 layers
    (``MtxAnmCtrl::Draw``: push, flip, ``MtxAnmData::Draw`` at (int)frame, pop);
    ``layer_image[li] = (group, entry)`` for kind-1 layers."""
    layer_image = layer_image or {}
    cur_layer = None
    for op in ops:
        k = op[0]
        if k == 'push':
            canvas.push()
        elif k == 'pop':
            canvas.pop()
        elif k in ('translate', 'transpose'):
            canvas.translate(*op[1:3])
        elif k == 'rotate':
            canvas.rotate(op[1])
        elif k == 'scale':
            canvas.scale(op[1], op[2])
        elif k == 'flip':
            canvas.flip(op[1])
        elif k == 'blend':
            canvas.blend = op[1]
        elif k == 'anm':
            _li, aid, fr, fl, rgba = op[1:]
            ad = layer_anime.get(_li)
            if ad is None:
                canvas.shape('rect', 0xff00ff80, 16, 16, -8, -8, outline=True)
                if log is not None:
                    log.append(f'layer {_li}: no animation data (object-bound layer)')
                continue
            canvas.push()
            canvas.flip(fl)
            col = rgba_floats(rgba)
            for p in ad.draw(aid, int(fr)):
                g_e = ad.bindings[p.image] if p.image < len(ad.bindings) else None
                tex = textures(*g_e) if g_e else None
                if tex is None:
                    canvas.stats['missing_textures'].add(g_e)
                canvas.push()
                canvas.translate(p.x, p.y)
                canvas.rotate(p.rot * 0.017453292)
                pr = [min(255, int(cv * pv)) for cv, pv in zip(col, p.rgba)]
                canvas.image(tex, 0, 0, p.w, p.h, p.u, p.v, p.w, p.h, p.orient,
                             (pr[0] << 24) | (pr[1] << 16) | (pr[2] << 8) | pr[3], 9)
                canvas.pop()
            canvas.pop()
        elif k == 'image':
            x, y, w, h, u, v, fl, rgba = op[1:]
            g_e = layer_image.get(cur_layer)
            tex = textures(*g_e) if g_e else None
            canvas.image(tex, x, y, w, h, u, v, w, h, fl, rgba, 9)
        elif k in ('rect', 'rect_fill'):
            x, y, w, h, rgba = op[1:]
            canvas.shape('rect', rgba, w, h, x, y, outline=(k == 'rect'))
        elif k == 'circle':
            canvas.shape('circle', op[3], radius=op[1], outline=True)
        elif k == 'circle_fill':
            canvas.fan(op[1], op[2], op[3], op[4])
        elif k == 'layer':                # optional marker some callers insert
            cur_layer = op[1]
