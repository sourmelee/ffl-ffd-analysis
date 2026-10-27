"""How the field sets up its view: the 2D projection, the 3D camera and fog.

Reference model of ``FieldClass::Set3DMode`` / ``Set3DFog`` / ``InitFog`` / ``GetFogAlpha`` /
``GetFogLength`` / ``IsFogPositive``, ``camera3D::BuildUpVector`` and the projection prologue of
``FieldClass::DrawMapField`` (spec ``docs/formats/maps.md`` "The field view"; HIGH: ARM,
``tools/fieldview_oracle.py`` families ``mat44``, ``upvec``, ``view3d``, ``fogs``).  Offsets
are FieldClass (``FC``) bytes; ``const`` is ``field_constant.dat`` (``GameClass+0x44c90``).

* **2D** (view mode FC+0xaf0 ≠ 1, every ``DrawMapField``): the zoom vector FC+0xdbb8..0xdbc0 ←
  FC+0x14; projection = identity · ``Ortho(−w/2, w/2, h/2, −h/2, 0, 1024)`` (w, h = FC+0xc /
  +0x10); modelview = identity; FC+0xfc1c = 0, FC+0xfc14 / +0xfc18 = (w/2, h/2); FC+0xdbd0 =
  ``CalcTransposeMatrix()`` of the modelview.
* **3D** (``Set3DMode``): the zoom vector ← FC+0x18, times 1 / (FC+0xfa14 / 4096) (the map
  zoom); the camera looks at (0, 0, −height) (height = the height word +0x14 of the chara
  ``GetCharaOfLook`` returns: index FC+0x9d78 into the chara table FC+0xc68, 200 bytes each)
  from distance d = (w/2 / tanf(22.5°)) / (w / h) (FC+0xf8ac) at the
  angle 90 − 0.75 · FC+0xfa00 (the oblique): eye (0, d·cos, −(sin·d + height)) through the
  engine's sine table; the up vector is ``BuildUpVector(180)`` of (0, 0, −1).  Projection =
  ``Perspective(45, w / h, 1, 1024)``, modelview = ``LookAt``; the far plane is then moved to
  the w of ``UnProjectRatio1(0, zoom.y · −(h/2 + 64), 0)`` (the screen's lower edge plus 64)
  and that point is unprojected again into FC+0xf8b0 (x/w, y/w, z/w, w).  FC+0xdbd0 =
  ``CalcTransposeMatrix()`` · ``CalcFlipMatrix(2)``.
* ``camera3D::BuildUpVector(angle)``: v = normalise(target − eye); the reference axis is
  (0, 0, 1) unless |v.x| + ||v.y| − 1| + |v.z| < 0.001 (looking along y), then (0, 1, 0);
  up = normalise(v × normalise(reference × v)) — with the original's fused order — then turned
  by *angle* degrees about v (``matrix44::RotateRad``) when the angle is not 0.
* **Fog** (``Set3DFog``, 3D only): end = d + ((int)(h / 2) · ``Micro3DApp_sin(const[0x9e])``
  >> 12) (FC+0xf9d4); ``SetFogEnable(1)`` (the bool argument is unused), ``SetFogLinear(d,
  end)``, colour = FC+0xf9d0 as 0x??RRGGBB / 255 with alpha min(FC+0xfa00 · 254 /
  const[0x9e], 254) / 255 (``GetFogAlpha``; division by 0 gives 0).  ``InitFog``: FC+0xf9d0 =
  ``GetColor(const[0xa5], const[0xa6], const[0xa7], 255)``, FC+0xf9d4..0xf9ff cleared.
  ``GetFogLength`` = (int)(FC+0xf9fc − FC+0xf9f0); ``IsFogPositive`` = that > 0.
"""

from __future__ import annotations

import struct
from typing import List, Optional, Sequence

from ffd.effects.keyframe import SineTable, f32, trunc_i32
from ffd.images import graphics3d as G

SCREEN, SCALE2D, SCALE3D = 0xc, 0x14, 0x18
VIEW_MODE, LOOK, CHARA_STRIDE, LOOK_HEIGHT = 0xaf0, 0x9d78, 200, 0xc7c   # chara table 0xc68 + 0x14
ZOOM, TRANSPOSE, HALF, HALF_Z = 0xdbb8, 0xdbd0, 0xfc14, 0xfc1c
DIST, FAR_POINT, FOG_COLOUR, FOG_END = 0xf8ac, 0xf8b0, 0xf9d0, 0xf9d4
OBLIQUE, MAP_ZOOM = 0xfa00, 0xfa14
FOG_A, FOG_B = 0xf9f0, 0xf9fc
C_FOG_ANGLE = 0x9e
UP_EPS = f32(0.001)
FOV, NEAR, FAR = 45.0, 1.0, 1024.0
EDGE = 64.0


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class FieldWords:
    """The FieldClass bytes these routines read and write (a 0x10000-byte image)."""

    def __init__(self, fc: Optional[bytearray] = None):
        self.fc = fc if fc is not None else bytearray(0x10000)

    def i32(self, off: int) -> int:
        return struct.unpack_from('<i', self.fc, off)[0]

    def u32(self, off: int) -> int:
        return struct.unpack_from('<I', self.fc, off)[0]

    def f(self, off: int) -> float:
        return struct.unpack_from('<f', self.fc, off)[0]

    def set_i(self, off: int, v: int):
        struct.pack_into('<I', self.fc, off, v & 0xFFFFFFFF)

    def set_f(self, off: int, v: float):
        struct.pack_into('<f', self.fc, off, v)

    def fs(self, off: int, n: int) -> List[float]:
        return list(struct.unpack_from(f'<{n}f', self.fc, off))

    def set_fs(self, off: int, vals: Sequence[float]):
        struct.pack_into(f'<{len(vals)}f', self.fc, off, *vals)


# ------------------------------------------------------------------ camera3D ---
def build_up_vector(sine: SineTable, eye: Sequence[float], target: Sequence[float],
                    angle: float) -> List[float]:
    """``camera3D::BuildUpVector(angle)`` for a camera at *eye* looking at *target*."""
    ex, ey, ez = (f32(v) for v in eye)
    tx, ty, tz = (f32(v) for v in target)
    dy, dx, dz = f32(ty - ey), f32(tx - ex), f32(tz - ez)
    inv = G._rsqrt_or_0(G.sqrt32(G.fma32(dz, dz, G.fma32(dx, dx, f32(dy * dy)))))
    vx, vy, vz = f32(dx * inv), f32(dy * inv), f32(dz * inv)
    nvx, nvy, nvz = -f32(dx * inv), -f32(dy * inv), -f32(dz * inv)
    near_y = f32(f32(abs(vx) + abs(f32(abs(vy) - 1.0))) + abs(vz)) < UP_EPS
    ry, rz = (1.0, 0.0) if near_y else (0.0, 1.0)          # the reference axis (0, ry, rz)
    p4 = f32(ry * nvx)
    a = G.fma32(vz, 0.0, p4)                              # (ref × v).z, kept unnegated
    b4 = G.fnmadd32(vz, 0.0, p4)
    p6 = f32(rz * nvz)
    c16 = G.fma32(vy, ry, p6)
    c1 = G.fnmadd32(vy, ry, p6)
    p5 = f32(vy * -0.0)
    d16 = G.fma32(vx, rz, p5)
    d3 = G.fnmadd32(vx, rz, p5)
    inv2 = G._rsqrt_or_0(G.sqrt32(G.fma32(d16, d16, G.fma32(c16, c16, f32(a * a)))))
    wx, wy, wz = f32(inv2 * d3), f32(inv2 * c1), f32(inv2 * b4)  # normalise(v × ref)
    ux = G.fma32(vy, wx, f32(wz * nvz))
    uy = G.fma32(vz, wy, f32(wx * nvx))
    uz = G.fma32(vx, wz, f32(wy * nvy))
    inv3 = G._rsqrt_or_0(G.sqrt32(G.fma32(uz, uz, G.fma32(ux, ux, f32(uy * uy)))))
    up = [f32(ux * inv3), f32(uy * inv3), f32(uz * inv3)]
    if angle != 0.0:
        m = G.mat_rotate(sine, (vx, vy, vz), f32(f32(angle) * G.RAD_PER_DEG))
        x, y, z = up
        up = [f32(G.fma32(z, m[8], G.fma32(x, m[0], f32(m[4] * y))) + m[12]),
              f32(G.fma32(z, m[9], G.fma32(x, m[1], f32(m[5] * y))) + m[13]),
              f32(m[14] + G.fma32(z, m[10], G.fma32(x, m[2], f32(y * m[6]))))]
    return up


# ------------------------------------------------------------------ the view ---
def set_2d_view(fw: FieldWords, g: G.Graphics3D) -> None:
    """``DrawMapField``'s 2D projection (also ``DrawEncountEffect``'s 2D branch)."""
    s = fw.f(SCALE2D)
    fw.set_fs(ZOOM, [s, s, s])
    w, h = fw.fs(SCREEN, 2)
    g.set_matrix_mode(1)
    g.load_identity()
    g.ortho(f32(w * -0.5), f32(w * 0.5), f32(h * 0.5), f32(h * -0.5), 0.0, 1024.0)
    g.set_matrix_mode(0)
    g.load_identity()
    fw.set_i(HALF_Z, 0)
    fw.set_fs(HALF, [f32(w * 0.5), f32(h * 0.5)])
    fw.set_fs(TRANSPOSE, g.calc_transpose_matrix())


def camera_height(fw: FieldWords) -> int:
    """The height word (+0x14) of the chara the camera looks at (``GetCharaOfLook``: chara
    FC+0x9d78 of the table FC+0xc68, 200 bytes each)."""
    return fw.i32(CHARA_STRIDE * fw.i32(LOOK) + LOOK_HEIGHT)


def set_3d_mode(fw: FieldWords, g: G.Graphics3D) -> None:
    """``FieldClass::Set3DMode(gfx)``."""
    w, h = fw.fs(SCREEN, 2)
    aspect = G._div(w, h)
    s = fw.f(SCALE3D)
    fw.set_fs(ZOOM, [s, s, s])
    k = G._div(1.0, f32(f32(float(fw.i32(MAP_ZOOM))) * f32(1 / 4096)))
    fw.set_fs(ZOOM, [f32(v * k) for v in fw.fs(ZOOM, 3)])
    height = f32(float(camera_height(fw)))
    ang = f32(f32(f32(float(fw.i32(OBLIQUE))) * -0.75) + 90.0)
    d = G._div(G._div(f32(w * 0.5), G.tan_deg(22.5)), aspect)
    fw.set_f(DIST, d)
    eye = [0.0, f32(d * g.sine.cos(ang)), G.fnmadd32(g.sine.sin(ang), d, height)]
    target = [0.0, 0.0, -height]
    up = build_up_vector(g.sine, eye, target, 180.0)
    g.set_matrix_mode(1)
    g.load_identity()
    g.perspective(FOV, G._div(w, h), NEAR, FAR)
    g.set_matrix_mode(0)
    g.load_identity()
    g.look_at(eye, target, up)
    edge = [0.0, f32(fw.f(ZOOM + 4) * -f32(f32(h * 0.5) + EDGE)), 0.0]
    far = g.unproject_ratio1(edge)[3]
    g.set_matrix_mode(1)
    g.load_identity()
    g.perspective(FOV, G._div(w, h), NEAR, far)
    g.set_matrix_mode(0)
    edge = [0.0, f32(fw.f(ZOOM + 4) * -f32(f32(h * 0.5) + EDGE)), 0.0]
    fw.set_fs(FAR_POINT, g.unproject_ratio1(edge))
    fw.set_fs(TRANSPOSE, G.mat_mul(g.calc_transpose_matrix(), G.flip_matrix(2)))


def fog_alpha(fw: FieldWords, const: bytes) -> int:
    """``GetFogAlpha``: min(FC+0xfa00 · 254 / const[0x9e], 254) (sdiv; / 0 = 0)."""
    from ffd.field.screen import sdiv
    return min(sdiv(_s32(fw.i32(OBLIQUE) * 0xfe), const[C_FOG_ANGLE]), 0xfe)


def set_3d_fog(fw: FieldWords, g: G.Graphics3D, const: bytes) -> None:
    """``FieldClass::Set3DFog(gfx, bool)`` (the bool is not read)."""
    d = fw.f(DIST)
    half = trunc_i32(f32(fw.f(SCREEN + 4) * 0.5))
    end = f32(d + f32(float(_s32(G.micro3d_sin(const[C_FOG_ANGLE]) * half) >> 12)))
    fw.set_f(FOG_END, end)
    g.set_fog_enable(1)
    g.set_fog_linear(d, end)
    c = fw.u32(FOG_COLOUR)
    g.set_fog_color(G._div(float(c >> 16 & 0xff), 255.0), G._div(float(c >> 8 & 0xff), 255.0),
                    G._div(float(c & 0xff), 255.0), G._div(float(fog_alpha(fw, const)), 255.0))


def init_fog(fw: FieldWords, const: bytes) -> None:
    """``FieldClass::InitFog``."""
    fw.set_i(FOG_COLOUR, const[0xa5] << 24 | const[0xa6] << 16 | const[0xa7] << 8 | 0xff)
    for off in range(FOG_END, OBLIQUE, 4):
        fw.set_i(off, 0)


def fog_length(fw: FieldWords) -> int:
    """``GetFogLength``: (int)(FC+0xf9fc − FC+0xf9f0)."""
    return trunc_i32(f32(fw.f(FOG_B) - fw.f(FOG_A)))
