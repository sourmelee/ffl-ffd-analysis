"""What the engine's ``MtxGraphics3D`` hands to OpenGL ES 1.x: the matrix stack, the render
state, images, lines, rectangles and circles, down to the exact ``gl*`` calls and the bits of
every matrix and vertex array.

Reference model of the original routines (spec ``docs/formats/effects.md`` §4.2; HIGH: ARM,
``tools/gl_oracle.py``):

* **Matrices live on the CPU.**  Two current matrices (column-major ``matrix44``):
  ``+0x1c`` (index 0, ``GL_MODELVIEW``) and ``+0x5c`` (index 1, ``GL_PROJECTION``); the index in
  use is ``+0x18`` (``SetMatrixMode``).  Every change multiplies the current one on the right
  (``matrix44::Mul``: ``out[4j+i] = fma(A[12+i], B[4j+3], fma(A[8+i], B[4j+2], fma(A[4+i],
  B[4j+1], fma(A[i], B[4j], 0))))`` — fused, binary32) and reloads it with ``glLoadMatrixf``.
  ``Translate`` skips (0, 0, 0), ``Scale`` skips (1, 1, 1, 1), ``RotateRad`` skips angle 0,
  ``Flip`` skips 0 (other values outside 1..7 multiply by the identity).  ``PushMatrix`` saves
  *both* matrices into slot ``depth`` (``+0xa0 + 0x80·depth``, 8 slots; deeper pushes only
  count) and calls ``glPushMatrix``; ``PopMatrix`` (depth > 0) restores both from slot
  ``depth − 1`` when it is < 8 (reloading each with its matrix mode), puts the matrix mode
  back and calls ``glPopMatrix``.
* ``RotateRad(axis, a)`` normalises the axis (``1 / sqrt``; a zero axis gives 0) and reads sine
  and cosine from the engine's 721-entry table (``Sin`` / ``Cos``, ELF 0x317480 — the same table
  as ``SinToDeg``): sin at ``trunc(8·deg)``, cos at ``trunc(8·(90 − deg))``, deg =
  ``a · 57.29578``.  The usual axis-angle matrix, with the fused multiply-adds of the original.
* **Images** (``DrawImageEx(tex, x, y, w, h, u, v, tw, th, orient, rgba, anchor)``): nothing for
  a texture without a GL name; else a 4-vertex ``GL_TRIANGLE_STRIP`` (2D vertices) with
  texcoords ``(int)u / pw`` … ``(int)(u + tw) / pw`` over the **physical** size (+0x40 /
  +0x44), the colour through ``BindTexture(tex, colour)``, then the texture env mode back to
  ``GL_MODULATE``.  ``DrawImage`` = white with the given alpha, anchor 9.
* ``BindTexture(tex, colour)``: colour × the texture's colour (+0x18); with the graphics' env
  colour mode +0x5bc = 1 (mix toward +0x5c0 by +0x5cc, ``min(1, …)``) or 2 (add,
  ``max(1, …)`` — the original clamps the wrong way) the texture env becomes ``GL_BLEND`` with
  that colour as the env colour and the vertex colour is the texture's additive colour (+0x28,
  plus the graphics' +0x5d0, each ``min(1, …)``) with the multiplied alpha; otherwise the env
  mode is the texture's (+0x14) and the vertex colour the multiplied one.
* **Shapes** use the colour register +0x4ac (``r / 255.0`` …): ``FillRect`` a strip, ``DrawRect``
  a line loop inset by ¼ px, ``DrawCircle`` a loop of *n* points 360/n° apart, ``FillCircle``
  a fan stepping **22.5° whatever n is** (π/8; n = 16 closes it), the 6-argument
  ``FillCircle`` / ``FillEllipse`` with per-vertex float colours (centre / rim).
* **State**: ``SetBlendMode`` (cached in +0x4a4: 0 off; 1 / 3, 2, 4, 5, 6, 7 → blend funcs, each
  with ``glAlphaFunc(GL_GREATER, 0.01)``), ``SetAlphaTest`` (+0x5e0), ``SetDepthTest``,
  ``SetTextureEnable``, ``SetTextureEnvMode`` (cached in +0x4a0), ``SetLineWidth`` (the scale
  +0x5b0 applies only above width 1).

GL calls are logged as lists; floats as little-endian binary32 hex, matrices and arrays as the
bytes the call reads.  The sine table is an input (:class:`ffd.effects.keyframe.SineTable`).
"""

from __future__ import annotations

import math
import struct
from fractions import Fraction
from typing import Dict, List, Optional, Sequence

from ffd.effects.keyframe import SineTable, f32, trunc_i32
from ffd.effects.keyframe import fma32 as _fma32_exact

# ------------------------------------------------------------------ GL enums ---
GL_TEXTURE_2D, GL_BLEND, GL_ALPHA_TEST, GL_DEPTH_TEST = 0xde1, 0xbe2, 0xbc0, 0xb71
GL_SCISSOR_TEST = 0xc11
GL_MODELVIEW, GL_PROJECTION = 0x1700, 0x1701
GL_VERTEX_ARRAY, GL_NORMAL_ARRAY, GL_COLOR_ARRAY, GL_TEXTURE_COORD_ARRAY = \
    0x8074, 0x8075, 0x8076, 0x8078
GL_FLOAT, GL_UNSIGNED_BYTE = 0x1406, 0x1401
GL_POINTS, GL_LINES, GL_LINE_LOOP, GL_TRIANGLE_STRIP, GL_TRIANGLE_FAN = 0, 1, 2, 5, 6
GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_TEXTURE_ENV_COLOR, GL_MODULATE = \
    0x2300, 0x2200, 0x2201, 0x2100
GL_GREATER = 0x204
GL_FOG, GL_FOG_DENSITY, GL_FOG_START, GL_FOG_END, GL_FOG_MODE, GL_FOG_COLOR = \
    0xb60, 0xb62, 0xb63, 0xb64, 0xb65, 0xb66
GL_EXP, GL_EXP2, GL_LINEAR = 2048.0, 2049.0, 9729.0          # glFogf(GL_FOG_MODE, …) as floats
BLEND_FUNCS = {1: (0x302, 0x303), 3: (0x302, 0x303), 2: (0x302, 1), 4: (0, 0x300),
               5: (0x307, 0), 6: (0x307, 1), 7: (0x307, 0x301)}
ALPHA_REF = f32(0.01)                    # 0x3c23d70a
DEG_PER_RAD = f32(57.29578)              # 0x42652ee1
RAD_PER_DEG = f32(0.017453292)           # 0x3c8efa35
FAN_STEP = f32(0.3926991)                # FillCircle: π/8 per point, whatever the count
N_STACK = 8
#: CalcFlipMatrix(n) → (m[0], m[4], m[1], m[5]) for n = 1..7 (tables at ELF 0x317fc4 …)
FLIP = {1: (-1.0, 0.0, 0.0, 1.0), 2: (1.0, 0.0, 0.0, -1.0), 3: (-1.0, 0.0, 0.0, -1.0),
        4: (0.0, 1.0, -1.0, 0.0), 5: (0.0, 1.0, 1.0, 0.0), 6: (0.0, -1.0, -1.0, 0.0),
        7: (0.0, -1.0, 1.0, 0.0)}
AXIS_Z = (0.0, 0.0, 1.0)                 # ELF 0x318034, the axis MtxAnmData::Draw rotates about


# ------------------------------------------------------------------ binary32 ---
def _bits(v: float) -> int:
    return struct.unpack('<I', struct.pack('<f', v))[0]


def _from_bits(b: int) -> float:
    return struct.unpack('<f', struct.pack('<I', b & 0xFFFFFFFF))[0]


def _next32(r: float, toward: float) -> float:
    b = _bits(r)
    if r == 0.0:
        return _from_bits(1) if toward > 0 else _from_bits(0x80000001)
    up = (toward > r) == (r > 0)
    return _from_bits(b + 1 if up else b - 1)


#: AArch64's default NaN (FPCR.DN = 0 still generates it for invalid operations): +qNaN
DEFAULT_NAN = struct.unpack('<f', bytes.fromhex('0000c07f'))[0]


def _fma_special(a: float, b: float, c: float) -> float:
    """``fmadd`` with a non-finite operand, as ``FPMulAdd``: a NaN operand is returned (the
    addend first), except a NaN addend with ∞ · 0, which is invalid like ∞ · 0 itself and
    ∞ − ∞: those give the default NaN (+qNaN) — not the host's NaN."""
    inf0 = (math.isinf(a) and b == 0.0) or (a == 0.0 and math.isinf(b))
    if c != c:
        return DEFAULT_NAN if inf0 else c
    if a != a:
        return a
    if b != b:
        return b
    if inf0:
        return DEFAULT_NAN
    r = a * b + c
    return DEFAULT_NAN if r != r else f32(r)


def fmul32(a: float, b: float) -> float:
    """``fmul`` (∞ · 0 → the default NaN)."""
    r = a * b
    if r != r:
        return a if a != a else b if b != b else DEFAULT_NAN
    return f32(r)


def fadd32(a: float, b: float) -> float:
    """``fadd`` (∞ − ∞ → the default NaN)."""
    r = a + b
    if r != r:
        return a if a != a else b if b != b else DEFAULT_NAN
    return f32(r)


def fma32(a: float, b: float, c: float) -> float:
    """``fmadd``: a·b + c rounded once to binary32.  Fast path: the product is exact in a double
    and TwoSum gives the double sum's error; only a sum on a binary32 rounding midpoint (or an
    overflow) needs the exact rational."""
    if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(c)):
        return _fma_special(a, b, c)
    p = a * b
    s = p + c
    if not math.isfinite(s):
        return _fma32_exact(a, b, c)
    bb = s - p
    err = (p - (s - bb)) + (c - bb)
    r = f32(s)
    if err == 0.0 or s == r:
        return r
    if not math.isfinite(r):
        return _fma32_exact(a, b, c)
    n = _next32(r, s)
    if Fraction(r) + Fraction(n) == 2 * Fraction(s):
        return _fma32_exact(a, b, c)
    return r


def fms32(a: float, b: float, c: float) -> float:
    """``fnmsub``: a·b − c rounded once."""
    return fma32(a, b, -c)


def _hx(v: float) -> str:
    return struct.pack('<f', v).hex()


def _arr(vals: Sequence[float]) -> str:
    return struct.pack(f'<{len(vals)}f', *vals).hex()


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def min_f(a: float, b: float) -> float:
    """``MATH_MINF``: a when a < b, else b (NaN → b)."""
    return a if a < b else b


def max_f(a: float, b: float) -> float:
    """``MATH_MAXF``: a when a > b, else b."""
    return a if a > b else b


def from_rgba(c: int) -> List[float]:
    """``color4f::FromRGBA`` (each byte / 255.0)."""
    c &= 0xFFFFFFFF
    return [f32(float(c >> 24) / 255.0), f32(float(c >> 16 & 0xff) / 255.0),
            f32(float(c >> 8 & 0xff) / 255.0), f32(float(c & 0xff) / 255.0)]


# ------------------------------------------------------------------ matrix44 ---
def identity() -> List[float]:
    return [1.0 if i % 5 == 0 else 0.0 for i in range(16)]


def mat_mul(a: Sequence[float], b: Sequence[float]) -> List[float]:
    """``matrix44::Mul``: a · b (column-major), four fused multiply-adds from 0 per element."""
    out = [0.0] * 16
    for j in range(4):
        b0, b1, b2, b3 = b[4 * j:4 * j + 4]
        for i in range(4):
            acc = fma32(a[i], b0, 0.0)
            acc = fma32(a[4 + i], b1, acc)
            acc = fma32(a[8 + i], b2, acc)
            out[4 * j + i] = fma32(a[12 + i], b3, acc)
    return out


def mat_translate(x: float, y: float, z: float) -> List[float]:
    m = identity()
    m[12], m[13], m[14] = x, y, z
    return m


def mat_scale(x: float, y: float, z: float, w: float) -> List[float]:
    m = [0.0] * 16
    m[0], m[5], m[10], m[15] = x, y, z, w
    return m


def mat_ortho(l: float, r: float, b: float, t: float, n: float, f: float) -> List[float]:
    """``matrix44::Ortho``."""
    m = [0.0] * 16
    rl, tb, fn = f32(r - l), f32(t - b), f32(f - n)
    m[0] = _div(2.0, rl)
    m[5] = _div(2.0, tb)
    m[10] = _div(-2.0, fn)
    m[12] = _div(-f32(l + r), rl)
    m[13] = _div(-f32(b + t), tb)
    m[14] = _div(-f32(n + f), fn)
    m[15] = 1.0
    return m


def _div(a: float, b: float) -> float:
    if b == 0.0:
        if a == 0.0 or a != a:
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1.0, b)
    return f32(a / b)


def flip_matrix(n: int) -> List[float]:
    """``CalcFlipMatrix(n)``."""
    m = identity()
    if 1 <= n <= 7:
        m[0], m[4], m[1], m[5] = FLIP[n]
    return m


def _sin_deg(sine: SineTable, deg: float) -> float:
    return sine._look(trunc_i32(f32(deg) * 8.0))


def sin_rad(sine: SineTable, x: float) -> float:
    """``Sin(float)``: the table at trunc(8 · x · 57.29578)."""
    return _sin_deg(sine, f32(x * DEG_PER_RAD))


def cos_rad(sine: SineTable, x: float) -> float:
    """``Cos(float)``: the table at trunc(8 · (x · −57.29578 + 90)) (multiply, then add)."""
    return _sin_deg(sine, f32(f32(x * -DEG_PER_RAD) + 90.0))


def mat_rotate(sine: SineTable, axis: Sequence[float], a: float) -> List[float]:
    """``matrix44::RotateRad(axis, a)``."""
    ax, ay, az = (f32(v) for v in axis)
    ln = math.sqrt(fma32(az, az, fma32(ax, ax, f32(ay * ay))))
    ln = f32(ln)
    deg = f32(a * DEG_PER_RAD)
    s = _sin_deg(sine, deg)
    inv = _div(1.0, ln) if ln > 0.0 else 0.0
    c = _sin_deg(sine, f32(90.0 - deg))
    nx, ny, nz = f32(ax * inv), f32(ay * inv), f32(az * inv)
    k = f32(1.0 - c)
    xk, yk = f32(nx * k), f32(ny * k)
    zs, ys, xs = f32(nz * s), f32(ny * s), f32(nx * s)
    m = [0.0] * 16
    m[0] = fma32(k, f32(nx * nx), c)
    m[5] = fma32(k, f32(ny * ny), c)
    m[10] = fma32(k, f32(nz * nz), c)
    m[1] = fma32(xk, ny, zs)
    m[4] = fms32(xk, ny, zs)
    m[8] = fma32(xk, nz, ys)
    m[2] = fms32(xk, nz, ys)
    m[6] = fma32(yk, nz, xs)
    m[9] = fms32(yk, nz, xs)
    m[15] = 1.0
    return m


def mat_viewport(x: float, y: float, w: float, h: float) -> List[float]:
    """``matrix44::ViewPort(x, y, w, h)``: diag(w/2, −h/2, 1, 1) with the translation
    (w/2 + x, h/2 + y)."""
    m = [0.0] * 16
    hw, hh = f32(f32(w) * 0.5), f32(f32(h) * 0.5)
    m[0], m[5], m[10], m[15] = hw, f32(f32(h) * -0.5), 1.0, 1.0
    m[12], m[13] = f32(hw + f32(x)), f32(hh + f32(y))
    return m


def mat_invert(m: Sequence[float]) -> List[float]:
    """``matrix44::Invert``: Gauss–Jordan on the 16 floats seen as four groups of four (group g
    = m[4g .. 4g+3]; the elimination runs over the index inside the groups): for step i the
    pivot is the index p ≥ i whose |m[4i + p]| is the largest (the first on ties); the step
    gives up — the result is the **identity** — when m[4p + i] (the transposed element, not the
    pivot) is 0; indices i and p are swapped in every group of both matrices, index i is
    divided by the pivot m[4i + i], and every other index r is reduced by m[4i + r] (read
    first) times index i with a fused multiply-subtract."""
    a = [f32(v) for v in m]
    b = identity()
    for i in range(4):
        p = i
        if i < 3:
            for j in range(i + 1, 4):
                if abs(a[4 * i + j]) > abs(a[4 * i + p]):
                    p = j
        if a[4 * p + i] == 0.0:
            return identity()
        for gi in range(4):
            for mat in (a, b):
                mat[4 * gi + i], mat[4 * gi + p] = mat[4 * gi + p], mat[4 * gi + i]
        piv = a[5 * i]
        for gi in range(4):
            a[4 * gi + i] = _div(a[4 * gi + i], piv)
            b[4 * gi + i] = _div(b[4 * gi + i], piv)
        for r in range(4):
            if r == i:
                continue
            f = a[4 * i + r]
            for gi in range(4):
                a[4 * gi + r] = fmsub32(a[4 * gi + i], f, a[4 * gi + r])
                b[4 * gi + r] = fmsub32(b[4 * gi + i], f, b[4 * gi + r])
    return b


def mat_set_transpose(x: float, y: float, z: float, mat: Sequence[float]) -> List[float]:
    """The matrix ``SetTransposeMatrix(x, y, z, mat)`` multiplies in: translate · mat."""
    return mat_mul(mat_translate(x, y, z), mat)


def fmsub32(n: float, m: float, a: float) -> float:
    """``fmsub``: a − n·m rounded once."""
    return fma32(-n, m, a)


def fnmadd32(n: float, m: float, a: float) -> float:
    """``fnmadd``: (−a) + (−n)·m rounded once — not −(n·m + a), which differs in the sign of
    an exact zero."""
    return fma32(-n, m, -a)


def sqrt32(v: float) -> float:
    """``fsqrt`` (correctly rounded; NaN for v < 0)."""
    if v != v or v < 0.0:
        return math.nan
    return f32(math.sqrt(v))


def _rsqrt_or_0(n: float) -> float:
    """``1 / n`` when n > 0, else 0 (``fcmp`` + ``fcsel gt``; a NaN length gives 0)."""
    return _div(1.0, n) if n > 0.0 else 0.0


def tan_deg(deg: float) -> float:
    """``TanToDeg``: libm ``tanf(deg · 0.017453292)`` — the import is modelled as the double
    result rounded to binary32 (bionic's msun kernel computes in double)."""
    return f32(math.tan(f32(f32(deg) * RAD_PER_DEG)))


def micro3d_sin(deg: int) -> int:
    """``Micro3DApp_sin(int)``: ``(int)(sinf(deg · 0.017453292) · 4096)`` (``fcvtzs #12``)."""
    x = f32(f32(float(_s32(deg))) * RAD_PER_DEG)
    return trunc_i32(f32(math.sin(x)) * 4096.0)


def mat_perspective(sine: SineTable, fovy: float, aspect: float, near: float,
                    far: float) -> List[float]:
    """``matrix44::Perspective(fovy, aspect, near, far)``: half the angle through degrees
    (``fovy · 0.5 · 0.017453292 · 57.29578``), cot = Cos / Sin of the engine's table."""
    half = f32(f32(f32(f32(fovy) * 0.5) * RAD_PER_DEG) * DEG_PER_RAD)
    cot = _div(sine.cos(half), sine.sin(half))
    fn = f32(far - near)
    m = [0.0] * 16
    m[0] = _div(cot, aspect)
    m[5] = cot
    m[10] = _div(-f32(near + far), fn)
    m[11] = -1.0
    m[14] = _div(f32(f32(far * -2.0) * near), fn)
    return m


def mat_look_at(eye: Sequence[float], c: Sequence[float], up: Sequence[float]) -> List[float]:
    """``matrix44::LookAt(eye, centre, up)``: f = normalise(eye − centre), s = normalise(up × f),
    u = normalise(f × s) (each by ``1 / fsqrt`` of the fused sum of squares, 0 unless > 0); then
    the rotation with rows s, u, f times the translation by −eye, written out in full: every
    ``+ 0`` and ``· 0`` of the generic product is evaluated, fused as the original (a non-finite
    input reaches every element)."""
    ex, ey, ez = (f32(v) for v in eye)
    cx, cy, cz = (f32(v) for v in c)
    ux, uy, uz = (f32(v) for v in up)
    dy, dx, dz = f32(ey - cy), f32(ex - cx), f32(ez - cz)
    inv = _rsqrt_or_0(sqrt32(fma32(dz, dz, fma32(dx, dx, f32(dy * dy)))))
    fx, fy, fz = f32(dx * inv), f32(dy * inv), f32(dz * inv)
    a = fma32(uz, fx, f32(fz * -ux))                   # (up × f).y
    b = fma32(uy, fz, f32(fy * -uz))                   # (up × f).x
    cc = fma32(ux, fy, f32(fx * -uy))                  # (up × f).z
    inv = _rsqrt_or_0(sqrt32(fma32(cc, cc, fma32(b, b, f32(a * a)))))
    sx, sy, sz = f32(b * inv), f32(a * inv), f32(cc * inv)
    d = fma32(fz, sx, f32(sz * -fx))                   # (f × s).y
    e = fma32(fx, sy, f32(sx * -fy))                   # (f × s).z
    g = fma32(fy, sz, f32(sy * -fz))                   # (f × s).x
    inv = _rsqrt_or_0(sqrt32(fma32(e, e, fma32(g, g, f32(d * d)))))
    rows = ((sx, sy, sz), (f32(g * inv), f32(d * inv), f32(e * inv)), (fx, fy, fz))
    m = [0.0] * 16
    for i, r in enumerate(rows):
        for j in range(3):                              # rotation · identity column j
            acc = 0.0
            for k in range(3):
                acc = f32(r[k] + acc) if k == j else fma32(r[k], 0.0, acc)
            m[4 * j + i] = f32(acc + 0.0)
        acc = 0.0                                       # rotation · (−eye)
        for k, ev in enumerate((ex, ey, ez)):
            acc = fmsub32(r[k], ev, acc)
        m[12 + i] = f32(acc + 0.0)
    acc = 0.0
    for ev in (ex, ey, ez):
        acc = fmsub32(ev, 0.0, acc)
    m[15] = f32(acc + 1.0)
    return m


def mul4(v: Sequence[float], m: Sequence[float]) -> List[float]:
    """``vector4::Mul(matrix44)``: row vector × matrix, ``fma(M[12+k], w, fma(M[8+k], z,
    fma(M[k], x, M[4+k]·y)))``."""
    x, y, z, w = v
    return [fma32(m[12 + k], w, fma32(m[8 + k], z, fma32(m[k], x, f32(m[4 + k] * y))))
            for k in range(4)]


def _half_int(v: float) -> float:
    return f32(float(trunc_i32(f32(v * 0.5))))


# ------------------------------------------------------------------ textures ---
class Tex:
    """The ``MtxTexture`` fields the draws read: GL name (+4), env mode (+0x14), colour
    (+0x18, RGBA floats), additive colour (+0x28), physical size (+0x40 / +0x44)."""

    __slots__ = ('name', 'env', 'mul', 'add', 'pw', 'ph', 'nearest', 'min_filter', 'mag_filter')

    def __init__(self, name=1, env=GL_MODULATE, mul=(1.0, 1.0, 1.0, 1.0),
                 add=(0.0, 0.0, 0.0, 1.0), pw=64, ph=64, nearest=0):
        self.name, self.env = name, env
        self.mul, self.add = [f32(v) for v in mul], [f32(v) for v in add]
        self.pw, self.ph = pw, ph
        self.nearest = nearest                  # +0x64: the ICP byte-3 draw-nearest flag
        self.min_filter = self.mag_filter = 0   # +0x68 / +0x6c

    def as_dict(self):
        return {'name': self.name, 'env': self.env, 'mul': _arr(self.mul),
                'add': _arr(self.add), 'pw': self.pw, 'ph': self.ph}

    @classmethod
    def of(cls, d):
        return cls(d['name'], d['env'], struct.unpack('<4f', bytes.fromhex(d['mul'])),
                   struct.unpack('<4f', bytes.fromhex(d['add'])), d['pw'], d['ph'])


# ---------------------------------------------------------------- primitives ---
class Primitive:
    """``MtxPrimitive`` (0x60 bytes): texture (+0), GL mode (+8), flags (+0x10: bit 0
    texcoords, 1 colours, 2 normals), counts (+0x14 vertices, +0x18 texcoords, +0x1c colours,
    +0x20 normals), arrays (+0x28 vertices, +0x30 normals, +0x38 texcoords, +0x40 colours), the
    capacity (+0x48) and the colour ``DrawPrimitive`` binds the texture with (+0x4c).  Each
    ``Vertex3f`` / ``TexCoord2f`` / ``Color4d`` / ``Normal3f`` past the capacity is dropped."""

    def __init__(self, tex: Optional['Tex'] = None, mode=4, flags=1, cap=0xccc,
                 colour=(1.0, 1.0, 1.0, 1.0)):
        self.tex, self.mode, self.flags, self.cap = tex, mode, flags, cap
        self.colour = [f32(v) for v in colour]
        self.v: List[float] = []
        self.t: List[float] = []
        self.c: List[int] = []
        self.n: List[float] = []

    def init_count(self):
        """``InitPrimitiveCount``: every count to 0 (the arrays keep their bytes)."""
        self.v, self.t, self.c, self.n = [], [], [], []

    def vertex3f(self, x, y, z):
        if len(self.v) // 3 < self.cap:
            self.v += [f32(x), f32(y), f32(z)]

    def texcoord2f(self, u, v):
        if self.flags & 1 and len(self.t) // 2 < self.cap:
            self.t += [f32(u), f32(v)]

    def color4d(self, r, g, b, a):
        if self.flags & 2 and len(self.c) // 4 < self.cap:
            self.c += [r & 0xff, g & 0xff, b & 0xff, a & 0xff]

    def normal3f(self, x, y, z):
        if self.flags & 4 and len(self.n) // 3 < self.cap:
            self.n += [f32(x), f32(y), f32(z)]


# ------------------------------------------------------------------ the object ---

def _close_fan(pts: List[float], n: int) -> List[float]:
    """The closing rim vertex of ``FillCircle`` / ``FillEllipse``: written at index n + 1 as a
    copy of vertex 1 (zeros when n = 0, vertex 1 never being written).  With n = −1 it lands on
    the centre — the one vertex drawn — copied from just past the 12-byte buffer (zeros under
    the oracle's allocator, whatever follows the buffer on a device), and the colour fans'
    closing rim colour replaces the centre colour the same way.  With n < −1 ``_MALLOC`` makes
    a 1-byte buffer (it allocates max(1, size)), the copy lands before it and the draw count
    n + 2 ≤ 0 draws nothing."""
    if n > 0:
        return pts + pts[3:6]
    if n == -1:
        return [0.0, 0.0, 0.0]
    return pts + [0.0, 0.0, 0.0]

class Graphics3D:
    """``MtxGraphics3D`` state and the GL calls its routines make (``self.gl``)."""

    def __init__(self, sine: Optional[SineTable] = None, mode=0, m0=None, m1=None,
                 depth=0, stack=None, env=-1, blend=0, colour=0xffffffff, line=1.0,
                 ecm=0, ec=(1.0, 1.0, 1.0, 0.0), ac=(0.0, 0.0, 0.0, 1.0), bound=0,
                 alpha_test=0):
        self.sine = sine
        self.mode = mode
        self.m = [list(m0 or identity()), list(m1 or identity())]
        self.depth = depth
        self.stack = [list(s) for s in (stack or [])]          # [m0, m1] per slot
        while len(self.stack) < N_STACK:
            self.stack.append([identity(), identity()])
        self.env, self.blend, self.colour, self.line = env, blend, colour & 0xFFFFFFFF, line
        self.ecm, self.ec, self.ac = ecm, [f32(v) for v in ec], [f32(v) for v in ac]
        self.bound, self.alpha_test = bound, alpha_test
        self.viewport = (640.0, 384.0)          # +0x4c8: the viewport size (floats)
        self.vp_origin = (0.0, 0.0)             # +0x4c0: the viewport origin (floats)
        self.ratio = (1.0, 1.0)                 # +0x5b4: SetScreenRatio (640 / 384 over the viewport)
        self.dest_h = 384                       # GetDestinationHeight
        self.clear_colour = 0                   # +0x4a8: ClearView's colour (RGBA)
        self.font = None                        # +0x4b0: the MtxFont (ffd.text.font)
        self.scissor_on = 0                     # +0x4e0
        self.scissor_idx = 0                    # +0x4e4: which +0x4e8 + 16·i slot SetScissor fills
        self.scissor_rect: Dict[int, tuple] = {}
        self.gl: List[list] = []
        self.client: Dict[int, bool] = {}
        self.ptr: Dict[int, tuple] = {}

    # ---------------------------------------------------------------- GL side ---
    def _call(self, *c):
        self.gl.append(list(c))

    def _enable_client(self, cap):
        self.client[cap] = True
        self._call('glEnableClientState', cap)

    def _disable_client(self, cap):
        self.client[cap] = False
        self._call('glDisableClientState', cap)

    def _pointer(self, name, cap, size, typ, data):
        self.ptr[cap] = (size, typ, data)
        self._call(name, size, typ, 0)

    def _draw(self, mode, count):
        arrays = {}
        for cap, key in ((GL_VERTEX_ARRAY, 'v'), (GL_COLOR_ARRAY, 'c'),
                         (GL_TEXTURE_COORD_ARRAY, 't'), (GL_NORMAL_ARRAY, 'n')):
            if not self.client.get(cap):
                continue
            p = self.ptr.get(cap)
            if p is None:
                arrays[key] = None
                continue
            size, typ, data = p
            n = max(0, count) * size
            arrays[key] = (bytes(data[:n]).hex() if typ == GL_UNSIGNED_BYTE
                           else _arr(data[:n]))
        self._call('glDrawArrays', mode, 0, count, arrays)

    def _load(self, idx=None):
        self._call('glLoadMatrixf', _arr(self.m[self.mode if idx is None else idx]))

    def _colour_reg(self):
        c = self.colour
        self._call('glColor4f', _arr([f32(float(c >> 24) / 255.0),
                                      f32(float(c >> 16 & 0xff) / 255.0),
                                      f32(float(c >> 8 & 0xff) / 255.0),
                                      f32(float(c & 0xff) / 255.0)]))

    # ---------------------------------------------------------------- matrices ---
    def _apply(self, mat):
        self.m[self.mode] = mat_mul(self.m[self.mode], mat)
        self._load()

    def set_matrix_mode(self, mode: int):
        self._call('glMatrixMode', GL_PROJECTION if mode == 1 else GL_MODELVIEW)
        self.mode = mode

    def load_identity(self):
        self.m[self.mode] = identity()
        self._load()

    def load_matrix(self, mat):
        """``LoadMatrix`` / ``SetMatrix``: copy, then load."""
        self.m[self.mode] = [f32(v) for v in mat]
        self._load()

    def mul(self, mat):
        self._apply([f32(v) for v in mat])

    def push_matrix(self):
        if self.depth < N_STACK:
            self.stack[self.depth] = [list(self.m[0]), list(self.m[1])]
        self.depth += 1
        self._call('glPushMatrix')

    def pop_matrix(self):
        old, mode = self.depth, self.mode
        if old > 0:
            self.depth = old - 1
            if old < 9:
                self._call('glMatrixMode', GL_MODELVIEW)
                self.mode = 0
                self.m[0] = list(self.stack[self.depth][0])
                self._load(0)
                self._call('glMatrixMode', GL_PROJECTION)
                self.mode = 1
                self.m[1] = list(self.stack[self.depth][1])
                self._load(1)
        self._call('glMatrixMode', GL_PROJECTION if mode == 1 else GL_MODELVIEW)
        self.mode = mode
        self._call('glPopMatrix')

    def translate(self, x, y, z):
        if x != 0.0 or y != 0.0 or z != 0.0:
            self._apply(mat_translate(x, y, z))

    def scale(self, x, y, z, w):
        if not (x == 1.0 and y == 1.0 and z == 1.0 and w == 1.0):
            self._apply(mat_scale(x, y, z, w))

    def rotate_rad(self, axis, a):
        if a != 0.0:
            self._apply(mat_rotate(self.sine, axis, a))

    def flip(self, n: int):
        if n != 0:
            self._apply(flip_matrix(n))

    def ortho(self, l, r, b, t, n, f):
        self._apply(mat_ortho(l, r, b, t, n, f))

    def flush(self):
        """``Flush``: ``glFlush``."""
        self._call('glFlush')

    def clear_view(self):
        """``ClearView``: ``glClearColor`` from the clear colour +0x4a8 (RGBA / 255), then
        ``glClear(COLOR | DEPTH)``."""
        c = self.clear_colour & 0xFFFFFFFF
        self._call('glClearColor', _arr([_div(f32(float(v)), 255.0) for v in
                                         (c >> 24, c >> 16 & 0xff, c >> 8 & 0xff, c & 0xff)]))
        self._call('glClear', 0x4100)

    def perspective(self, fovy, aspect, near, far):
        """``Perspective``: ``matrix44::Perspective`` multiplied in."""
        self._apply(mat_perspective(self.sine, f32(fovy), f32(aspect), f32(near), f32(far)))

    def look_at(self, eye, centre, up):
        """``LookAt(vector3, vector3, vector3)``: ``matrix44::LookAt`` multiplied in."""
        self._apply(mat_look_at(eye, centre, up))

    def calc_transpose_matrix(self) -> List[float]:
        """``CalcTransposeMatrix``: the current matrix transposed, then its translation row and
        column cleared (m[3], m[7], m[11], m[12..14] = 0, m[15] = 1)."""
        cur = self.m[self.mode]
        t = [cur[4 * (k % 4) + k // 4] for k in range(16)]
        for k in (3, 7, 11, 12, 13, 14):
            t[k] = 0.0
        t[15] = 1.0
        return t

    # ---------------------------------------------------------------- fog ---
    def set_fog_enable(self, on: int):
        self._call('glEnable' if on & 1 else 'glDisable', GL_FOG)

    def set_fog_linear(self, start: float, end: float):
        self._call('glFogf', GL_FOG_MODE, _hx(GL_LINEAR))
        self._call('glFogf', GL_FOG_START, _hx(f32(start)))
        self._call('glFogf', GL_FOG_END, _hx(f32(end)))

    def set_fog_exp(self, density: float, mode=GL_EXP):
        """``SetFogExp`` (``SetFogExp2``: *mode* GL_EXP2)."""
        self._call('glFogf', GL_FOG_MODE, _hx(mode))
        self._call('glFogf', GL_FOG_DENSITY, _hx(f32(density)))

    def set_fog_color(self, r, g, b, a):
        self._call('glFogfv', GL_FOG_COLOR, _arr([f32(v) for v in (r, g, b, a)]))

    def set_2d_mode_matrix(self, w, h):
        self._call('glMatrixMode', GL_PROJECTION)
        self.mode = 1
        self.m[1] = identity()
        self._load(1)
        self._apply(mat_ortho(0.0, w, h, 0.0, 0.0, 1024.0))
        self._call('glMatrixMode', GL_MODELVIEW)
        self.mode = 0
        self.m[0] = identity()
        self._load(0)

    def set_transpose_matrix(self, x, y, z, mat):
        self._apply(mat_set_transpose(x, y, z, [f32(v) for v in mat]))

    # ---------------------------------------------------------------- state ---
    def set_blend_mode(self, mode: int):
        if self.blend == mode:
            return
        if mode == 0:
            self._call('glDisable', GL_BLEND)
        elif mode in BLEND_FUNCS:
            self._call('glEnable', GL_BLEND)
            self._call('glBlendFunc', *BLEND_FUNCS[mode])
            self._call('glAlphaFunc', GL_GREATER, _hx(ALPHA_REF))
        self.blend = mode

    def set_alpha_test(self, on: int):
        self._call('glEnable' if on & 1 else 'glDisable', GL_ALPHA_TEST)
        self.alpha_test = on & 1

    def set_depth_test(self, on: int):
        self._call('glEnable' if on & 1 else 'glDisable', GL_DEPTH_TEST)

    def set_texture_enable(self, on: int):
        self._call('glEnable' if on & 1 else 'glDisable', GL_TEXTURE_2D)

    def set_texture_env_mode(self, mode: int):
        if self.env != mode:
            self._call('glTexEnvi', GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, mode)
            self.env = mode

    def set_texture_env_color(self, rgba):
        self._call('glTexEnvfv', GL_TEXTURE_ENV, GL_TEXTURE_ENV_COLOR, _arr([f32(v) for v in rgba]))

    def reset_bind_texture(self):
        self.set_texture_env_mode(GL_MODULATE)

    def set_polygon_color(self, rgba):
        self._call('glColor4f', _arr([f32(v) for v in rgba]))

    def set_material_color(self):
        self._colour_reg()

    def set_line_width(self, w: float):
        s = self.line if w > 1.0 else 1.0
        self._call('glLineWidth', _hx(f32(s * w)))

    def bind_texture(self, t: Tex):
        """``BindTexture(tex)``."""
        self._call('glBindTexture', GL_TEXTURE_2D, t.name)
        self.bound = t.name
        self.set_texture_env_mode(GL_MODULATE)

    def bind_texture_colour(self, t: Tex, col: Sequence[float]):
        """``BindTexture(tex, colour)``."""
        self._call('glBindTexture', GL_TEXTURE_2D, t.name)
        self.bound = t.name
        if t.name == 0:
            return
        r, g, b = (f32(t.mul[k] * col[k]) for k in range(3))
        add = [min_f(1.0, f32(t.add[k] + self.ac[k])) for k in range(4)]
        f = self.ec[3]
        if self.ecm == 2:
            r, g, b = (max_f(1.0, fma32(self.ec[k], f, v)) for k, v in enumerate((r, g, b)))
            env = GL_BLEND
        elif self.ecm == 1:
            k1 = f32(1.0 - f)
            r, g, b = (min_f(1.0, fma32(self.ec[k], f, f32(v * k1)))
                       for k, v in enumerate((r, g, b)))
            env = GL_BLEND
        else:
            env = t.env
        self.set_texture_env_mode(env)
        a = f32(t.mul[3] * col[3])
        if env == GL_BLEND:
            self._call('glTexEnvfv', GL_TEXTURE_ENV, GL_TEXTURE_ENV_COLOR, _arr([r, g, b, 1.0]))
            r, g, b = add[0], add[1], add[2]
        self._call('glColor4f', _arr([r, g, b, a]))

    # ---------------------------------------------------------------- images ---
    def draw_image_ex(self, t: Tex, x, y, w, h, u, v, tw, th, orient: int, rgba: int,
                      anchor: int):
        if t.name == 0:
            return
        col = from_rgba(rgba)
        iw, ih = trunc_i32(w), trunc_i32(h)
        ix, iy = (ih, iw) if orient & 4 else (iw, ih)
        if anchor >> 1 & 1:
            ox = _s32(-(ix + (ix < 0) >> 1))
        else:
            ox = _s32(-ix) if anchor >> 2 & 1 else 0
        if anchor >> 4 & 1:
            oy = _s32(-(iy + (iy < 0) >> 1))
        else:
            oy = _s32(-iy) if anchor >> 5 & 1 else 0
        e1x, e1y, e2x, e2y = 1.0, 0.0, 0.0, 1.0
        o = orient
        if o == 1:
            x, e1x, e1y, e2x, e2y = f32(x + w), -1.0, 0.0, 0.0, 1.0
        elif o == 2:
            y, e1x, e1y, e2x, e2y = f32(y + h), 1.0, 0.0, 0.0, -1.0
        elif o == 3:
            x, y = f32(x + w), f32(y + h)
            e1x, e1y, e2x, e2y = -1.0, 0.0, 0.0, -1.0
        elif o == 4:
            y, e1x, e1y, e2x, e2y = f32(y + w), 0.0, -1.0, 1.0, 0.0
        elif o == 5:
            e1x, e1y, e2x, e2y = 0.0, 1.0, 1.0, 0.0
        elif o == 6:
            x, y = f32(x + h), f32(y + w)
            e1x, e1y, e2x, e2y = 0.0, -1.0, -1.0, 0.0
        elif o == 7:
            x, e1x, e1y, e2x, e2y = f32(x + h), 0.0, 1.0, -1.0, 0.0
        ex, ey = fma32(w, e1x, x), fma32(w, e1y, y)
        fox, foy = float(ox), float(oy)
        x0, y0, ex0, ey0 = f32(x + 0.0), f32(y + 0.0), f32(ex + 0.0), f32(ey + 0.0)
        verts = [f32(x0 + fox), f32(y0 + foy),
                 f32(ex0 + fox), f32(ey0 + foy),
                 f32(fma32(h, e2x, x0) + fox), f32(fma32(h, e2y, y0) + foy),
                 f32(fma32(h, e2x, ex) + fox), f32(fma32(h, e2y, ey) + foy)]
        pw, ph = f32(float(t.pw)), f32(float(t.ph))
        u0 = _div(f32(float(trunc_i32(u))), pw)
        u1 = _div(f32(float(trunc_i32(f32(u + tw)))), pw)
        v0 = _div(f32(float(trunc_i32(v))), ph)
        v1 = _div(f32(float(trunc_i32(f32(v + th)))), ph)
        uv = [u0, v0, u1, v0, u0, v1, u1, v1]
        self._call('glEnable', GL_TEXTURE_2D)
        self.bind_texture_colour(t, col)
        self._pointer('glVertexPointer', GL_VERTEX_ARRAY, 2, GL_FLOAT, verts)
        self._enable_client(GL_VERTEX_ARRAY)
        self._disable_client(GL_COLOR_ARRAY)
        self._pointer('glTexCoordPointer', GL_TEXTURE_COORD_ARRAY, 2, GL_FLOAT, uv)
        self._enable_client(GL_TEXTURE_COORD_ARRAY)
        self._draw(GL_TRIANGLE_STRIP, 4)
        self._disable_client(GL_TEXTURE_COORD_ARRAY)
        self._call('glDisable', GL_TEXTURE_2D)
        self.set_texture_env_mode(GL_MODULATE)

    def draw_image(self, t: Tex, x, y, w, h, u, v, tw, th, orient: int, alpha: int):
        self.draw_image_ex(t, x, y, w, h, u, v, tw, th, orient, alpha | 0xffffff00, 9)

    # ---------------------------------------------------------------- shapes ---
    def _plain(self, mode, verts, count=None):
        self._call('glDisable', GL_TEXTURE_2D)
        self._pointer('glVertexPointer', GL_VERTEX_ARRAY, 3, GL_FLOAT, verts)
        self._enable_client(GL_VERTEX_ARRAY)
        self._disable_client(GL_COLOR_ARRAY)
        self._colour_reg()
        self._draw(mode, len(verts) // 3 if count is None else count)

    def draw_line(self, x0: int, y0: int, x1: int, y1: int):
        """``DrawLine(int, int, int, int)`` (it disables the colour array twice)."""
        self._call('glDisable', GL_TEXTURE_2D)
        self._disable_client(GL_COLOR_ARRAY)
        self._pointer('glVertexPointer', GL_VERTEX_ARRAY, 3, GL_FLOAT,
                      [f32(float(x0)), f32(float(y0)), 0.0, f32(float(x1)), f32(float(y1)), 0.0])
        self._enable_client(GL_VERTEX_ARRAY)
        self._disable_client(GL_COLOR_ARRAY)
        self._colour_reg()
        self._draw(GL_LINES, 2)

    def draw_line_f(self, a: Sequence[float], b: Sequence[float]):
        """``DrawLine(6 floats)`` / ``DrawLine(vector3, vector3)``."""
        self._plain(GL_LINES, [f32(v) for v in a] + [f32(v) for v in b])

    def draw_line_c(self, a, b, ca: int, cb: int):
        """``DrawLine(vector3, vector3, rgba, rgba)``: a colour array of bytes."""
        self._call('glDisable', GL_TEXTURE_2D)
        self._pointer('glVertexPointer', GL_VERTEX_ARRAY, 3, GL_FLOAT,
                      [f32(v) for v in a] + [f32(v) for v in b])
        self._enable_client(GL_VERTEX_ARRAY)
        cols = list(((ca & 0xFFFFFFFF).to_bytes(4, 'big')) + ((cb & 0xFFFFFFFF).to_bytes(4, 'big')))
        self._pointer('glColorPointer', GL_COLOR_ARRAY, 4, GL_UNSIGNED_BYTE, cols)
        self._enable_client(GL_COLOR_ARRAY)
        self._draw(GL_LINES, 2)

    def fill_triangle(self, a, b, c):
        self._plain(GL_TRIANGLE_STRIP, [f32(v) for p in (a, b, c) for v in p])

    def draw_point(self, x, y, z):
        self._plain(GL_POINTS, [f32(x), f32(y), f32(z)])

    @staticmethod
    def _rect(x, y, w, h):
        x0, y0 = f32(float(x)), f32(float(y))
        x1, y1 = f32(float(_s32(w + x))), f32(float(_s32(h + y)))
        return [x0, y0, 0.0, x1, y0, 0.0, x0, y1, 0.0, x1, y1, 0.0]

    def fill_rect(self, x: int, y: int, w: int, h: int):
        self._plain(GL_TRIANGLE_STRIP, self._rect(x, y, w, h))

    def fill_rect_c(self, x: int, y: int, w: int, h: int, c0, c1, c2, c3):
        """``FillRect(x, y, w, h, 4 corner colours)``: a byte colour array."""
        self._call('glDisable', GL_TEXTURE_2D)
        self._pointer('glVertexPointer', GL_VERTEX_ARRAY, 3, GL_FLOAT, self._rect(x, y, w, h))
        self._enable_client(GL_VERTEX_ARRAY)
        cols = list(b''.join((c & 0xFFFFFFFF).to_bytes(4, 'big') for c in (c0, c1, c2, c3)))
        self._pointer('glColorPointer', GL_COLOR_ARRAY, 4, GL_UNSIGNED_BYTE, cols)
        self._enable_client(GL_COLOR_ARRAY)
        self._draw(GL_TRIANGLE_STRIP, 4)

    def draw_rect(self, x: int, y: int, w: int, h: int):
        fx, fy = f32(float(x)), f32(float(y))
        x0, y0 = f32(fx + 0.25), f32(fy + 0.25)
        x1 = f32(f32(fx - 0.25) + f32(float(w)))
        y1 = f32(f32(fy - 0.25) + f32(float(h)))
        self._plain(GL_LINE_LOOP, [x0, y0, 0.0, x1, y0, 0.0, x1, y1, 0.0, x0, y1, 0.0])

    def _ring(self, cx, cy, r, n, step, first=0.0):
        fx, fy = f32(float(cx)), f32(float(cy))
        pts, ang = [], first
        for _ in range(n):
            pts += [fma32(cos_rad(self.sine, ang), r, fx), fma32(sin_rad(self.sine, ang), r, fy),
                    0.0]
            ang = f32(ang + step)
        return pts

    def draw_circle(self, cx: int, cy: int, r: float, n: int):
        step = f32(_div(360.0, f32(float(n))) * RAD_PER_DEG) if n > 0 else 0.0
        pts = self._ring(cx, cy, r, n, step) if n > 0 else []
        self._plain(GL_LINE_LOOP, pts, n)

    def fill_circle(self, cx: int, cy: int, r: float, n: int):
        pts = [f32(float(cx)), f32(float(cy)), 0.0]
        ring = self._ring(cx, cy, r, n, FAN_STEP) if n > 0 else []
        pts += ring
        self._plain(GL_TRIANGLE_FAN, _close_fan(pts, n), n + 2)

    def _fan_c(self, pts, centre, rim, n):
        cols = list(centre) + list(rim) * (n + 1) if n != -1 else list(rim)
        self._call('glDisable', GL_TEXTURE_2D)
        self._pointer('glVertexPointer', GL_VERTEX_ARRAY, 3, GL_FLOAT, pts)
        self._enable_client(GL_VERTEX_ARRAY)
        self._enable_client(GL_COLOR_ARRAY)
        self._pointer('glColorPointer', GL_COLOR_ARRAY, 4, GL_FLOAT, cols)
        self._draw(GL_TRIANGLE_FAN, n + 2)
        self._disable_client(GL_COLOR_ARRAY)

    def fill_circle_c(self, cx: int, cy: int, r: float, c_in: int, c_out: int, n: int):
        """``FillCircle(x, y, r, centre rgba, rim rgba, n)``."""
        pts = [f32(float(cx)), f32(float(cy)), 0.0]
        pts += self._ring(cx, cy, r, n, FAN_STEP) if n > 0 else []
        self._fan_c(_close_fan(pts, n), from_rgba(c_in), from_rgba(c_out), n)

    def fill_ellipse(self, cx: int, cy: int, rx: float, ry: int, a0: int, a1: int,
                     c_in: int, c_out: int, n: int):
        """``FillEllipse(x, y, rx, ry, start°, end°, centre, rim, n)``."""
        fx, fy, fry = f32(float(cx)), f32(float(cy)), f32(float(ry))
        pts = [fx, fy, 0.0]
        acc = 0
        for _ in range(n):
            d = int(acc / (n - 1)) if n - 1 != 0 else 0
            ang = f32(f32(float(_s32(d + a0))) * RAD_PER_DEG)
            pts += [fma32(cos_rad(self.sine, ang), rx, fx), fma32(sin_rad(self.sine, ang), fry, fy),
                    0.0]
            acc = _s32(acc + _s32(a1 - a0))
        self._fan_c(_close_fan(pts, n), from_rgba(c_in), from_rgba(c_out), n)

    # ---------------------------------------------------------------- primitives ---
    def draw_primitive(self, p: Primitive):
        """``DrawPrimitive``: the vertex array always, the texcoord / colour / normal arrays by
        the flags, ``glDrawArrays(mode, 0, min of the counts in use)``."""
        if p.tex is not None:
            self._call('glEnable', GL_TEXTURE_2D)
            self.bind_texture_colour(p.tex, p.colour)
        self._enable_client(GL_VERTEX_ARRAY)
        self._pointer('glVertexPointer', GL_VERTEX_ARRAY, 3, GL_FLOAT, p.v)
        count = len(p.v) // 3
        if p.flags >> 1 & 1:
            self._enable_client(GL_COLOR_ARRAY)
            self._pointer('glColorPointer', GL_COLOR_ARRAY, 4, GL_UNSIGNED_BYTE, p.c)
            count = min(count, len(p.c) // 4)
        else:
            self._disable_client(GL_COLOR_ARRAY)
        if p.flags & 1:
            self._enable_client(GL_TEXTURE_COORD_ARRAY)
            self._pointer('glTexCoordPointer', GL_TEXTURE_COORD_ARRAY, 2, GL_FLOAT, p.t)
            count = min(count, len(p.t) // 2)
        else:
            self._disable_client(GL_TEXTURE_COORD_ARRAY)
        if p.flags >> 2 & 1:
            self._enable_client(GL_NORMAL_ARRAY)
            self.ptr[GL_NORMAL_ARRAY] = (3, GL_FLOAT, p.n)
            self._call('glNormalPointer', GL_FLOAT, 0)
            count = min(count, len(p.n) // 3)
        else:
            self._disable_client(GL_NORMAL_ARRAY)
        self._draw(p.mode, count)
        self._disable_client(GL_COLOR_ARRAY)
        self._disable_client(GL_TEXTURE_COORD_ARRAY)
        self._disable_client(GL_NORMAL_ARRAY)
        self._call('glDisable', GL_TEXTURE_2D)
        self.set_texture_env_mode(GL_MODULATE)

    def set_interpolate_filter(self, t: 'Tex', mn: int, mg: int):
        """``MtxTexture::SetInterpolateFilter`` (texture +0x68 / +0x6c)."""
        t.min_filter, t.mag_filter = mn, mg
        self._call('glTexParameteri', GL_TEXTURE_2D, 0x2801, mn)
        self._call('glTexParameteri', GL_TEXTURE_2D, 0x2800, mg)

    # ---------------------------------------------------------------- projection ---
    def unproject(self, v3) -> List[float]:
        """``UnProject(vector3)``: (x, y, z, 1) × modelview × projection, then window
        coordinates ``h + h·x/w`` with h = (int)(viewport / 2) per axis (fused), and z / w."""
        a, b, c, d = mul4(mul4((v3[0], v3[1], v3[2], 1.0), self.m[0]), self.m[1])
        hx, hy = _half_int(self.viewport[0]), _half_int(self.viewport[1])
        return [fma32(hx, _div(a, d), hx), fma32(hy, _div(b, d), hy), _div(c, d)]

    def unproject_ratio(self, v3) -> List[float]:
        """``UnProjectRatio(vector3)``: the clip-space vector4."""
        return mul4(mul4((v3[0], v3[1], v3[2], 1.0), self.m[0]), self.m[1])

    def unproject_ratio1(self, v3) -> List[float]:
        """``UnProjectRatio1(vector3)``: (a / d, b / d, c / d, d) of the clip-space vector."""
        a, b, c, d = mul4(mul4((v3[0], v3[1], v3[2], 1.0), self.m[0]), self.m[1])
        return [_div(a, d), _div(b, d), _div(c, d), d]

    @staticmethod
    def project(v2, v4, m1, m2, m3) -> List[float]:
        """``Project(vector2, vector4, m1, m2, m3)``: (x, y, 0, 1) × m1, x and y × v4.w, then
        (x, y, v4.z, v4.w) × m2 × m3."""
        p = mul4((v2[0], v2[1], 0.0, 1.0), m1)
        return mul4(mul4((f32(p[0] * v4[3]), f32(p[1] * v4[3]), v4[2], v4[3]), m2), m3)

    # ---------------------------------------------------------------- scissor ---
    def set_scissor(self, x: int, y: int, w: int, h: int):
        """``SetScissor(x, y, w, h)`` without a render target (+0x10 null): the rectangle in
        640 × 384 units is stored (+0x4e8 + 16·[+0x4e4]), turned into viewport pixels with the
        screen ratio and the viewport origin (y from the bottom) and handed to ``glScissor``."""
        fx, fy, fw, fh = (f32(float(_s32(v))) for v in (x, y, w, h))
        self.scissor_rect[self.scissor_idx] = (fx, fy, fw, fh)
        self._call('glEnable', GL_SCISSOR_TEST)
        rx, ry = self.ratio
        vh = f32(float(trunc_i32(self.viewport[1])))
        sx = trunc_i32(f32(_div(fx, rx) + self.vp_origin[0]))
        sy = trunc_i32(f32(self.vp_origin[1] + f32(vh - _div(f32(fy + fh), ry))))
        self._call('glScissor', sx, sy, trunc_i32(_div(fw, rx)), trunc_i32(_div(fh, ry)))
        self.scissor_on = 1

    def reset_scissor(self):
        """``ResetScissor``."""
        self._call('glDisable', GL_SCISSOR_TEST)
        self.scissor_on = 0

    # ---------------------------------------------------------------- snapshot ---
    def snapshot(self) -> dict:
        return {'mode': self.mode, 'm0': _arr(self.m[0]), 'm1': _arr(self.m[1]),
                'depth': self.depth,
                'stack': [[_arr(a), _arr(b)] for a, b in self.stack[:min(self.depth, N_STACK)]],
                'env': _s32(self.env), 'blend': _s32(self.blend), 'bound': _s32(self.bound),
                'alpha_test': self.alpha_test}


# ----------------------------------------------------------------- vectors ---
SCHEMA = 'fforacle.graphics3d/1'
FAMILIES = ('matrix', 'state', 'image', 'shape', 'anmgl', 'camera')
SINE_OPS = frozenset(('rotate', 'circle', 'fillcircle', 'fillcirclec', 'ellipse', 'ellipse7',
                      'persp'))


def _arrhex(vals: Sequence[float]) -> str:
    return _arr([f32(v) for v in vals])


def _unarr(h: str) -> List[float]:
    raw = bytes.fromhex(h)
    return list(struct.unpack(f'<{len(raw) // 4}f', raw))


def graphics_of(st: dict, sine: Optional[SineTable]) -> Graphics3D:
    """The initial object of a vector's ``state``."""
    g = Graphics3D(sine, st['mode'], _unarr(st['m0']), _unarr(st['m1']), st['depth'],
                   [[_unarr(a), _unarr(b)] for a, b in st.get('stack', [])], st['env'],
                   st['blend'], st['colour'], st['line'], st['ecm'], _unarr(st['ec']),
                   _unarr(st['ac']), st.get('bound', 0), st.get('alpha_test', 0))
    g.clear_colour = st.get('clear', 0) & 0xFFFFFFFF        # +0x4a8, ClearView's colour
    return g


def apply(g: Graphics3D, texs: List[Optional[Tex]], op: list) -> None:
    """One program step (see ``tools/gl_oracle.py`` ``OPS``; ``colour`` and ``ecm`` write the
    colour register / the env colour mode and colours directly)."""
    k, a = op[0], op[1:]
    if k == 'colour':
        g.colour = a[0] & 0xFFFFFFFF
    elif k == 'ecm':
        g.ecm, g.ec, g.ac = a[0], [f32(v) for v in a[1:5]], [f32(v) for v in a[5:9]]
    elif k == 'mode':
        g.set_matrix_mode(a[0])
    elif k == 'identity':
        g.load_identity()
    elif k in ('load', 'set'):
        g.load_matrix(a)
    elif k == 'mul':
        g.mul(a)
    elif k == 'push':
        g.push_matrix()
    elif k == 'pop':
        g.pop_matrix()
    elif k == 'translate':
        g.translate(*a)
    elif k == 'scale':
        g.scale(*a)
    elif k == 'rotate':
        g.rotate_rad(a[:3], a[3])
    elif k == 'flip':
        g.flip(a[0])
    elif k == 'ortho':
        g.ortho(*a)
    elif k == '2d':
        g.set_2d_mode_matrix(*a)
    elif k == 'persp':
        g.perspective(*a)
    elif k == 'lookat':
        g.look_at(a[:3], a[3:6], a[6:9])
    elif k == 'fogon':
        g.set_fog_enable(a[0])
    elif k == 'foglinear':
        g.set_fog_linear(*a)
    elif k == 'fogexp':
        g.set_fog_exp(a[0])
    elif k == 'fogexp2':
        g.set_fog_exp(a[0], GL_EXP2)
    elif k == 'fogcolor':
        g.set_fog_color(*a)
    elif k == 'transpose':
        g.set_transpose_matrix(a[0], a[1], a[2], a[3:])
    elif k == 'blend':
        g.set_blend_mode(a[0])
    elif k == 'alphatest':
        g.set_alpha_test(a[0])
    elif k == 'depthtest':
        g.set_depth_test(a[0])
    elif k == 'texenable':
        g.set_texture_enable(a[0])
    elif k == 'envmode':
        g.set_texture_env_mode(a[0])
    elif k in ('envcolor', 'envcolorf'):
        g.set_texture_env_color(a)
    elif k == 'resetbind':
        g.reset_bind_texture()
    elif k in ('polycolor', 'polycolorf'):
        g.set_polygon_color(a)
    elif k == 'material':
        g.set_material_color()
    elif k == 'linewidth':
        g.set_line_width(a[0])
    elif k == 'bind':
        g.bind_texture(texs[a[0]])
    elif k == 'bindc':
        g.bind_texture_colour(texs[a[0]], [f32(v) for v in a[1:5]])
    elif k == 'image':
        g.draw_image_ex(texs[a[0]], *a[1:9], a[9], a[10] & 0xFFFFFFFF, a[11])
    elif k == 'imagea':
        g.draw_image(texs[a[0]], *a[1:9], a[9], a[10] & 0xFFFFFFFF)
    elif k == 'line':
        g.draw_line(*a)
    elif k in ('linef', 'linev'):
        g.draw_line_f(a[:3], a[3:6])
    elif k == 'linec':
        g.draw_line_c(a[:3], a[3:6], a[6], a[7])
    elif k == 'tri':
        g.fill_triangle(a[:3], a[3:6], a[6:9])
    elif k == 'point':
        g.draw_point(*a)
    elif k == 'fillrect':
        g.fill_rect(*a)
    elif k == 'fillrectc':
        g.fill_rect_c(*a)
    elif k == 'rect':
        g.draw_rect(*a)
    elif k == 'circle':
        g.draw_circle(*a)
    elif k == 'fillcircle':
        g.fill_circle(*a)
    elif k == 'fillcirclec':
        g.fill_circle_c(*a)
    elif k == 'ellipse':
        g.fill_ellipse(*a)
    elif k == 'ellipse7':
        g.fill_ellipse(a[0], a[1], a[2], a[3], 0, 360, a[4], a[5], a[6])
    else:
        raise KeyError(k)


def apply_anime_ops(g: Graphics3D, texs: List[Optional[Tex]], ops: List[list]) -> None:
    """``ffd.effects.anime.Gfx`` operations (what ``MtxAnmData::Draw`` asks for) as GL."""
    for op in ops:
        k = op[0]
        fl = [_unarr(h)[0] for h in op[1:] if isinstance(h, str)]
        if k == 'Push':
            g.push_matrix()
        elif k == 'Pop':
            g.pop_matrix()
        elif k == 'Translate':
            g.translate(*fl)
        elif k == 'Flip':
            g.flip(op[1])
        elif k == 'RotateRad':
            g.rotate_rad(AXIS_Z, fl[0])
        elif k == 'Scale':
            g.scale(*fl)
        elif k == 'DrawImageEx':
            g.draw_image_ex(texs[op[9]], *fl[:8], op[10], op[11], op[12])
        else:
            raise KeyError(k)


#: ``MtxEfcData::Draw``'s rotation axis (ELF 0x45e968)
EFC_AXIS = (0.0, 0.0, 1.0)


def apply_efc_ops(g: Graphics3D, ops: List[tuple], matrix: Optional[Sequence[float]],
                  refs: Sequence[tuple]) -> None:
    """``ffd.effects.keyframe.draw_ops`` (what ``MtxEfcData::Draw`` asks for) as GL.  *matrix* is
    the matrix ``SetTransposeMatrix`` multiplies (FieldClass+0xdbd0); ``refs[layer]`` = (texture
    or None, an ``MtxAnmCtrl`` — an object with the 0xf0 bytes ``.c`` and ``.draw(g)`` — or
    None) — the ``EfcRefObj`` entries +0 / +8; *ops* need the ``('layer', k)`` markers of
    ``draw_ops(..., tag_layers=True)``.  The calls, in order: ``PushMatrix``,
    ``Translate``, per layer ``PushMatrix``, ``SetBlendMode``, the parent's / own ``Translate``
    / ``Flip`` / ``SetTransposeMatrix`` / ``RotateRad(z)`` / ``Scale``, the content, then
    ``PopMatrix``; ``SetBlendMode(1)``, ``PopMatrix``.  Content: kind 1 ``DrawImageEx(tex,
    −w/2, −h/2, w, h, u, v, w, h, orientation, colour, 9)``; kind 3 the layer's
    ``MtxAnmCtrl`` with time, position 0, animation, flip and colour set, then ``Draw``; kind 5
    the colour register then ``DrawRect`` / ``FillRect``; kind 7 the colour register then
    ``DrawCircle(0, 0, r, n)``, or ``FillCircle(0, 0, r, rim, centre, n)``."""
    layer = -1
    for op in ops:
        k, a = op[0], op[1:]
        if k == 'layer':                                # draw_ops(..., tag_layers=True)
            layer = a[0]
        elif k == 'push':
            g.push_matrix()
        elif k == 'pop':
            g.pop_matrix()
        elif k == 'translate':
            g.translate(*a)
        elif k == 'blend':
            g.set_blend_mode(a[0])
        elif k == 'flip':
            g.flip(a[0])
        elif k == 'transpose':
            g.set_transpose_matrix(a[0], a[1], a[2], matrix)
        elif k == 'rotate':
            g.rotate_rad(EFC_AXIS, f32(a[0]))
        elif k == 'scale':
            g.scale(*a)
        elif k == 'image':
            x, y, w, h, u, v, orient, rgba = a
            g.draw_image_ex(refs[layer][0], x, y, w, h, u, v, w, h, orient, rgba, 9)
        elif k == 'anm':
            li, anim, frame, flip, rgba = a
            ct = refs[li][1]
            struct.pack_into('<f', ct.c, 0x88, f32(frame))
            struct.pack_into('<fff', ct.c, 0x48, 0.0, 0.0, 0.0)
            struct.pack_into('<i', ct.c, 0x84, anim)
            struct.pack_into('<i', ct.c, 0x60, flip)
            struct.pack_into('<I', ct.c, 0x64, rgba & 0xFFFFFFFF)
            ct.draw(g)
        elif k in ('rect', 'rect_fill'):
            x, y, w, h, rgba = a
            g.colour = rgba & 0xFFFFFFFF
            (g.fill_rect if k == 'rect_fill' else g.draw_rect)(x, y, w, h)
        elif k == 'circle':
            r, n, rgba = a
            g.colour = rgba & 0xFFFFFFFF
            g.draw_circle(0, 0, r, n)
        elif k == 'circle_fill':
            r, outer, inner, n = a
            g.fill_circle_c(0, 0, r, outer, inner, n)
        else:
            raise KeyError(k)


def needs_sine(case) -> bool:
    if case['case'] == 'anmgl':
        return True
    return any(op[0] in SINE_OPS for op in case['args']['ops'])


def model_vector(case, sine: Optional[SineTable]) -> Optional[dict]:
    """One vector's expected outputs (schema ``fforacle.graphics3d/1``); None when it needs the
    sine table and none is given."""
    if sine is None and needs_sine(case):
        return None
    st = case['state']
    g = graphics_of(st, sine)
    texs = [None if d is None else Tex.of(d) for d in st.get('tex', [])]
    if case['case'] == 'anmgl':
        from ffd.effects import anime as A
        a = case['args']
        ad = A.AnimeData(bytes.fromhex(st['rec']))
        rec = A.Gfx()
        A.draw_ops(ad, rec, [None if t is None else i for i, t in enumerate(texs)], a['anim'],
                   a['frame'], tuple(f32(v) for v in a['pos']), a['flip'], a['colour'],
                   bool(st.get('half', 0)))
        apply_anime_ops(g, texs, rec.ops)
    else:
        for op in case['args']['ops']:
            apply(g, texs, op)
    return {'gl': g.gl, 'state': g.snapshot()}


def replay(vec, sine: Optional[SineTable] = None):
    """(model output == ``vec['expect']``, the model output); (None, None) when the vector needs
    the sine table and none is given."""
    got = model_vector(vec, sine)
    if got is None:
        return None, None
    return all(got.get(k) == v for k, v in vec['expect'].items()), got
