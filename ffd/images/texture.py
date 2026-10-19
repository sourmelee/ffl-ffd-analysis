"""How the Android engine turns an image file into a GL texture: ``MtxTexture`` and the ICP / INP
loaders.

Reference model of the original routines (spec ``docs/formats/sprites.md`` "ICP container";
HIGH: ARM, ``tools/texture_oracle.py``):

* **The Java seam.** Both loaders hand the file's image bytes (after the 4-byte INP or 12-byte
  ICP header) to ``MainActivity.loadTexture([B)[I``: ``BitmapFactory.decodeByteArray`` (not
  scaled) and ``getPixels`` → an ``int[]`` of ``w, h`` and then ``w·h`` ARGB pixels (not
  premultiplied).  :func:`java_load_texture` is that step for a PNG (Pillow); everything after
  it is native code and modelled exactly.
* **INP** (``LoadImageBuffer``): RGBA rows into a buffer of the next powers of two (rows at the
  power-of-two stride; the padding is not written — ``malloc`` contents in the original, zero
  here), then ``CreateTexture(buffer, pw, ph)`` → ``glTexImage2D`` RGBA.  Texture +0x38 / +0x3c =
  the picture's size, +0x40 / +0x44 = the powers of two.
* **ICP** (``LoadICPDataBuffer``): pixel 0 is a channel marker — its bytes B, G, R, A (memory
  order of the ARGB int) name, for packed byte 0 / 1 / 2 / 3, which byte of every pixel carries
  it (a marker byte ≥ 0x80 is skipped; byte B ≥ 0x80 means "slot 3").  Every pixel, the marker
  included, contributes 3 packed bytes: ``out[3k + j] = pixel_k[slot[j]]``.  The texture is
  uploaded as ``GL_PALETTE8_RGBA8_OES`` (0x8b96) at the **header's** physical size from
  ``out + 4``: 256 RGBA palette entries, then one index per texel (``W·H + 0x400`` bytes).
  Texture +0x38 / +0x3c = header bytes 4..7 (s16, the drawn size), +0x40 / +0x44 = bytes 8..11
  (s16), +0x10 = 2 (paletted; 0 for RGBA).
* **Byte 3** of both headers: bit 0 → texture +0x64.  The loaders always upload with
  ``GL_LINEAR`` (0x2601) and store it at +0x68 / +0x6c; at draw time ``DrawMapChips``,
  ``DrawChara``, ``SetTextureFileter`` and ``LoadCharaImage`` switch a texture with +0x64 set to
  ``GL_NEAREST`` (0x2600) — the first three only while the field view mode (FieldClass+0xaf0)
  is 1.  Other bits are ignored.  The magic test is ``'I'`` then ``'N'`` (INP; byte 2 is not
  checked) or ``'C', 'P'`` (ICP).
* ``calcUpper2Pow(n)`` = the smallest power of two ≥ n, at least 2.  ``SetImage2D`` copies a
  rectangle clamped to the texture's **drawn** size at its **physical** stride, then re-uploads
  the whole texture.  ``ReCreate`` (after a lost GL context) re-uploads +0x48 by kind with the
  stored filters and **clamp** wrapping.
"""

from __future__ import annotations

import io
import struct
from typing import List, Optional, Sequence, Tuple

GL_TEXTURE_2D = 0xde1
GL_RGBA = 0x1908
GL_UNSIGNED_BYTE = 0x1401
GL_PALETTE8_RGBA8_OES = 0x8b96
GL_NEAREST, GL_LINEAR = 0x2600, 0x2601
GL_MAG_FILTER, GL_MIN_FILTER, GL_WRAP_S, GL_WRAP_T = 0x2800, 0x2801, 0x2802, 0x2803
GL_CLAMP_TO_EDGE = 0x812f

TEX_SIZE = 0x78
#: MtxTexture fields
T_CREATED, T_NAME, T_RBO, T_FBO, T_KIND, T_KIND2 = 0x0, 0x4, 0x8, 0xc, 0x10, 0x14
T_W, T_H, T_PW, T_PH, T_BUF, T_BUF2 = 0x38, 0x3c, 0x40, 0x44, 0x48, 0x50
T_FLAG, T_MIN, T_MAG, T_70 = 0x64, 0x68, 0x6c, 0x70
KIND_RGBA, KIND_PALETTE = 0, 2

JAVA_METHOD = ('loadTexture', '([B)[I')


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def calc_upper_2pow(n: int) -> int:
    """``calcUpper2Pow``: the smallest power of two ≥ n, at least 2.  For n > 2^30 the doubling
    wraps to 0 and the original never returns."""
    if n > 1 << 30:
        raise ValueError('calcUpper2Pow loops forever above 2^30')
    p = 2
    while True:
        q = p
        p = _s32(q << 1)
        if not q < n:
            return q


def java_load_texture(png: bytes) -> List[int]:
    """``MainActivity.loadTexture``: [w, h, ARGB…] of a PNG (non-premultiplied ``getPixels``).
    Exact for opaque pixels; Android un-premultiplies translucent ones (rounding)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert('RGBA')
    w, h = im.size
    px = im.tobytes()
    out = [w, h]
    for i in range(w * h):
        r, g, b, a = px[4 * i:4 * i + 4]
        out.append(_s32(a << 24 | r << 16 | g << 8 | b))
    return out


class Texture:
    """An ``MtxTexture`` (0x78 bytes) plus the contents of its pixel buffers.  ``buf`` / ``buf2``
    stand for the pointers at +0x48 / +0x50 (None = null)."""

    def __init__(self, image: bytes = bytes(TEX_SIZE), buf: Optional[bytes] = None,
                 buf2: Optional[bytes] = None):
        self.b = bytearray(image)
        self.buf = None if buf is None else bytearray(buf)
        self.buf2 = buf2

    def u32(self, o):
        return struct.unpack_from('<I', self.b, o)[0]

    def i32(self, o):
        return struct.unpack_from('<i', self.b, o)[0]

    def w32(self, o, v):
        struct.pack_into('<I', self.b, o, v & 0xFFFFFFFF)

    def w64(self, o, v):
        struct.pack_into('<Q', self.b, o, v & 0xFFFFFFFFFFFFFFFF)

    def image(self) -> bytes:
        """The struct with the two pointers blanked (they are compared as contents)."""
        b = bytearray(self.b)
        b[T_BUF:T_BUF + 16] = bytes(16)
        return bytes(b)


class GL:
    """The GL / JNI / allocator side the routines call: answers come from the case, calls are
    logged as tuples (the oracle logs the same)."""

    def __init__(self, names: Sequence[int] = (1,), errors: Sequence[int] = (),
                 is_texture: Sequence[int] = (1,), malloc_ok: bool = True,
                 java: Optional[List[int]] = None):
        self.names, self.errors = list(names), list(errors)
        self.is_texture = list(is_texture)
        self.malloc_ok = malloc_ok
        self.java = java
        self.calls: List[tuple] = []

    def _pop(self, lst, default):
        return lst.pop(0) if lst else default

    def gen(self):
        n = self._pop(self.names, 0)
        self.calls.append(('glGenTextures', 1))
        return n

    def error(self):
        e = self._pop(self.errors, 0)
        self.calls.append(('glGetError',))
        return e

    def istex(self, name):
        self.calls.append(('glIsTexture', name & 0xFFFFFFFF))
        return self._pop(self.is_texture, 0)

    def call(self, *c):
        self.calls.append(tuple(_s32(v) if isinstance(v, int) else v for v in c))

    def load_texture(self, data: bytes) -> List[int]:
        n = len(data)
        self.calls += [('NewByteArray', n), ('SetByteArrayRegion', 0, n, data[:8].hex()),
                       ('GetStaticMethodID',) + JAVA_METHOD, ('CallStaticObjectMethod',),
                       ('GetIntArrayElements', 0)]
        return self.java


def _px_bytes(ints, k):
    return struct.pack('<i', _s32(ints[2 + k]))


# ------------------------------------------------------------------ loaders ---
def release(t: Texture, gl: GL) -> None:
    """``MtxTexture::Release``."""
    if t.u32(T_FBO):
        gl.call('glDeleteFramebuffers', 1)
    if t.u32(T_RBO):
        gl.call('glDeleteRenderbuffers', 1)
    if t.b[T_CREATED] and gl.istex(t.u32(T_NAME)):
        gl.call('glDeleteTextures', 1)
    if t.buf is not None:
        gl.call('_FREE', 'buf')
        t.buf = None
    if t.buf2 is not None:
        gl.call('_FREE', 'buf2')
    t.b[T_CREATED] = 0
    t.w64(T_RBO, 0)
    t.w32(T_NAME, 0)
    t.w64(T_70, 0)
    for o in (0x18, 0x1c, 0x20, 0x24):
        struct.pack_into('<f', t.b, o, 1.0)
    t.w64(T_KIND, 0x210000000000)
    t.b[T_FLAG] = 0
    t.w64(0x30, 0x3f80000000000000)
    t.w64(0x28, 0)
    t.w64(T_PW, 0)
    t.w64(T_W, 0)
    t.buf2 = None
    t.buf = None


def load_image_buffer(data: bytes, gl: GL):
    """``LoadImageBuffer`` → (buffer or None, w, h, pw, ph)."""
    ints = gl.load_texture(data)
    w, h = _s32(ints[0]), _s32(ints[1])
    pw, ph = calc_upper_2pow(w), calc_upper_2pow(h)
    gl.call('_MALLOC', _s32(pw * ph * 4))
    if not gl.malloc_ok:
        return None, w, h, pw, ph
    buf = bytearray(max(0, pw * ph * 4))
    for y in range(h if w > 0 else 0):
        for x in range(w):
            b, g, r, a = _px_bytes(ints, x + y * w)
            o = (pw * 4 * y) + 4 * x
            buf[o:o + 4] = bytes((r, g, b, a))
    gl.call('ReleaseIntArrayElements', 0)
    return buf, w, h, pw, ph


def load_icp_data_buffer(data: bytes, gl: GL):
    """``LoadICPDataBuffer`` → (buffer or None, size = 4·w·h).  Only the first 3·w·h bytes are
    written (the rest is ``malloc`` contents in the original, zero here)."""
    ints = gl.load_texture(data)
    n = _s32(_s32(ints[0]) * _s32(ints[1]))
    size = _s32(n * 4)
    gl.call('_MALLOC', size)
    if not gl.malloc_ok:
        return None, size
    m = _px_bytes(ints, 0) if n > 0 else bytes(4)
    slot = [None] * 4
    slot[m[0] if m[0] < 0x80 else 3] = 0
    for j in (1, 2, 3):
        if m[j] < 0x80:
            if m[j] > 3:
                raise ValueError('ICP channel marker outside the permutation table')
            slot[m[j]] = j
    if m[0] < 0x80 and m[0] > 3:
        raise ValueError('ICP channel marker outside the permutation table')
    buf = bytearray(max(0, size))
    if n > 0:
        if None in slot[:3]:
            raise ValueError('incomplete ICP channel permutation (the original reads stack junk)')
        for k in range(n):
            p = _px_bytes(ints, k)
            buf[3 * k:3 * k + 3] = bytes((p[slot[0]], p[slot[1]], p[slot[2]]))
    gl.call('ReleaseIntArrayElements', 0)
    return buf, size


def create_texture_from(t: Texture, buf, w: int, h: int, gl: GL) -> bool:
    """``MtxTexture::CreateTexture(char*, w, h)`` (keeps *buf* as the caller's)."""
    release(t, gl)
    name = gl.gen()
    t.w32(T_NAME, name)
    if not name:
        return False
    t.b[T_CREATED] = 1
    gl.call('glBindTexture', GL_TEXTURE_2D, name)
    t.w32(T_MIN, GL_LINEAR)
    t.w32(T_MAG, GL_LINEAR)
    for p, v in ((GL_MIN_FILTER, GL_LINEAR), (GL_MAG_FILTER, GL_LINEAR),
                 (GL_WRAP_S, GL_CLAMP_TO_EDGE), (GL_WRAP_T, GL_CLAMP_TO_EDGE)):
        gl.call('glTexParameteri', GL_TEXTURE_2D, p, v)
    gl.call('glTexImage2D', GL_TEXTURE_2D, 0, GL_RGBA, _s32(w), _s32(h), 0, GL_RGBA,
            GL_UNSIGNED_BYTE)
    for o, v in ((T_W, w), (T_H, h), (T_PW, w), (T_PH, h)):
        t.w32(o, v)
    return True


def create_texture(t: Texture, w: int, h: int, gl: GL) -> bool:
    """``MtxTexture::CreateTexture(w, h)``: an empty (zeroed) RGBA texture of the next powers
    of two; +0x38 / +0x3c = w / h."""
    release(t, gl)
    name = gl.gen()
    t.w32(T_NAME, name)
    if not name:
        return False
    t.b[T_CREATED] = 1
    pw, ph = calc_upper_2pow(w), calc_upper_2pow(h)
    gl.call('_MALLOC', _s32(pw * ph * 4))
    if not gl.malloc_ok:
        return False
    t.buf = bytearray(pw * ph * 4)
    gl.call('glBindTexture', GL_TEXTURE_2D, name)
    t.w32(T_MIN, GL_LINEAR)
    t.w32(T_MAG, GL_LINEAR)
    for p, v in ((GL_MIN_FILTER, GL_LINEAR), (GL_MAG_FILTER, GL_LINEAR),
                 (GL_WRAP_S, GL_CLAMP_TO_EDGE), (GL_WRAP_T, GL_CLAMP_TO_EDGE)):
        gl.call('glTexParameteri', GL_TEXTURE_2D, p, v)
    gl.call('glTexImage2D', GL_TEXTURE_2D, 0, GL_RGBA, pw, ph, 0, GL_RGBA, GL_UNSIGNED_BYTE)
    for o, v in ((T_W, w), (T_H, h), (T_PW, pw), (T_PH, ph)):
        t.w32(o, v)
    return True


def load_texture_from_icp_buffer(t: Texture, data: bytes, gl: GL) -> int:
    """``MtxTexture::LoadTextureFromICPBuffer`` (an INP or ICP file in memory) → 1 / 0.
    The uploaded bytes of a paletted texture are ``t.buf[4:4 + W·H + 0x400]``."""
    release(t, gl)
    if len(data) < 2 or data[0] != 0x49:
        return 0
    if data[1] == 0x4e:                                         # 'IN?'
        flag = data[3]
        buf, w, h, pw, ph = load_image_buffer(data[4:], gl)
        if buf is None or not create_texture_from(t, buf, pw, ph, gl):
            return 0
        t.w32(T_PW, pw)
        t.w32(T_PH, ph)
        t.buf = buf
        t.w32(T_KIND, KIND_RGBA)
        t.w32(T_W, w)
        t.w32(T_H, h)
        t.b[T_FLAG] = flag & 1
        return 1
    if len(data) < 3 or data[1] != 0x43 or data[2] != 0x50:     # 'ICP'
        return 0
    flag = data[3]
    lw, lh, pw, ph = struct.unpack_from('<4h', data, 4)
    buf, _size = load_icp_data_buffer(data[12:], gl)
    if buf is None:
        return 0
    name = gl.gen()
    t.w32(T_NAME, name)
    if not name:
        return 0
    t.b[T_CREATED] = 1
    gl.call('glBindTexture', GL_TEXTURE_2D, name)
    t.w32(T_MIN, GL_LINEAR)
    t.w32(T_MAG, GL_LINEAR)
    for p, v in ((GL_MIN_FILTER, GL_LINEAR), (GL_MAG_FILTER, GL_LINEAR),
                 (GL_WRAP_S, GL_CLAMP_TO_EDGE), (GL_WRAP_T, GL_CLAMP_TO_EDGE)):
        gl.call('glTexParameteri', GL_TEXTURE_2D, p, v)
    gl.call('glCompressedTexImage2D', GL_TEXTURE_2D, 0, GL_PALETTE8_RGBA8_OES, pw, ph, 0,
            _s32(ph * pw + 0x400))
    t.buf = buf
    for o, v in ((T_W, lw), (T_H, lh), (T_PW, pw), (T_PH, ph)):
        t.w32(o, v)
    t.b[T_FLAG] = flag & 1
    t.w32(T_KIND, KIND_PALETTE)
    return 1


def set_image_2d(t: Texture, src: bytes, x: int, y: int, w: int, h: int, sx: int, sy: int,
                 sw: int, sh: int, gl: GL) -> None:
    """``MtxTexture::SetImage2D(src, x, y, w, h, sx, sy, sw, sh)``: the source rectangle at
    (sx, sy) of a ``sw``-wide RGBA image, clamped to min(w, sw) × min(h, sh) and to the drawn
    size, into the buffer at (x, y) with the physical stride; then the whole texture again."""
    if t.u32(T_NAME) == 0 and t.buf is not None:
        return
    x2 = min(min(w, sw) + x, t.i32(T_W))
    y2 = min(min(h, sh) + y, t.i32(T_H))
    rows = y2 - y
    if rows > 0:
        n = (x2 - x) * 4
        if n < 0:
            raise ValueError('negative row length (the original memcpy crashes)')
        so = (sx + sw * sy) * 4
        pw = t.i32(T_PW)
        for r in range(rows):
            do = (x + pw * (y + r)) * 4
            if so + n > len(src) or do + n > len(t.buf):
                raise ValueError('SetImage2D reads or writes past a buffer')
            t.buf[do:do + n] = src[so:so + n]
            so += sw * 4
    gl.call('glBindTexture', GL_TEXTURE_2D, t.u32(T_NAME))
    gl.call('glTexImage2D', GL_TEXTURE_2D, 0, GL_RGBA, t.i32(T_PW), t.i32(T_PH), 0, GL_RGBA,
            GL_UNSIGNED_BYTE)


def re_create(t: Texture, gl: GL) -> int:
    """``MtxTexture::ReCreate`` → 1 / 0 (the GL errors come from *gl*)."""
    if t.u32(T_NAME) == 0 or t.buf is None:
        return 1
    name = gl.gen()
    if gl.error():
        return 0
    if not name:
        return 0
    gl.call('glBindTexture', GL_TEXTURE_2D, name)
    if gl.error():
        return 0
    gl.call('glTexParameteri', GL_TEXTURE_2D, GL_MIN_FILTER, t.u32(T_MIN))
    gl.call('glTexParameteri', GL_TEXTURE_2D, GL_MAG_FILTER, t.u32(T_MAG))
    if gl.error():
        return 0
    gl.call('glTexParameteri', GL_TEXTURE_2D, GL_WRAP_S, GL_CLAMP_TO_EDGE)
    gl.call('glTexParameteri', GL_TEXTURE_2D, GL_WRAP_T, GL_CLAMP_TO_EDGE)
    if gl.error():
        return 0
    kind = t.u32(T_KIND)
    if kind < 2 or kind == 2:
        if kind < 2:
            gl.call('glTexImage2D', GL_TEXTURE_2D, 0, GL_RGBA, t.i32(T_PW), t.i32(T_PH), 0,
                    GL_RGBA, GL_UNSIGNED_BYTE)
        else:
            gl.call('glCompressedTexImage2D', GL_TEXTURE_2D, 0, GL_PALETTE8_RGBA8_OES,
                    t.i32(T_PW), t.i32(T_PH), 0, _s32(t.i32(T_PH) * t.i32(T_PW) + 0x400))
        if gl.error():
            return 0
    if gl.istex(name):
        t.w32(T_NAME, name)
        return 1
    return 0


def _f32(v):
    return struct.unpack('<f', struct.pack('<f', v))[0]


def _trunc_i32(v):
    """fcvtzs: toward zero, saturating."""
    if v != v:
        return 0
    return max(-(1 << 31), min((1 << 31) - 1, int(v)))


def calc_image_draw_uv(t: Texture, x: float, y: float, w: float, h: float):
    """``MtxGraphics3D::CalcImageDrawUV``: the UVs of a pixel rectangle — corners (int)x,
    (int)(x + w), (int)y, (int)(y + h) over the **physical** size — as u0 v0, u1 v0, u0 v1,
    u1 v1; None (output untouched) for a texture without a GL name."""
    if t.u32(T_NAME) == 0:
        return None
    x, y, w, h = _f32(x), _f32(y), _f32(w), _f32(h)
    pw, ph = _f32(float(t.i32(T_PW))), _f32(float(t.i32(T_PH)))

    def q(a, b):
        return _f32(_f32(float(a)) / b) if b else (float('nan') if a == 0 else
                                                     float('inf') if a > 0 else float('-inf'))
    u0, u1 = q(_trunc_i32(x), pw), q(_trunc_i32(_f32(x + w)), pw)
    v0, v1 = q(_trunc_i32(y), ph), q(_trunc_i32(_f32(y + h)), ph)
    return [u0, v0, u1, v0, u0, v1, u1, v1]


# ------------------------------------------------------------------ vectors ---
SCHEMA = 'fforacle.texture/1'
FAMILIES = ('upper2pow', 'icpdata', 'imagebuf', 'icpbuf', 'release', 'create', 'setimage',
            'recreate', 'uv')


def _tex_of(st) -> Texture:
    return Texture(bytes.fromhex(st['tex']),
                   None if st.get('buf') is None else bytes.fromhex(st['buf']),
                   None if st.get('buf2') is None else bytes.fromhex(st['buf2']))


def _gl_of(st) -> GL:
    return GL(st.get('names', (1,)), st.get('errors', ()), st.get('is_texture', (1,)),
              st.get('malloc_ok', True), st.get('java'))


def _tex_out(t: Texture, written: Optional[int] = None) -> dict:
    buf = None if t.buf is None else bytes(t.buf if written is None else t.buf[:written])
    return {'tex': t.image().hex(), 'buf': None if buf is None else buf.hex(),
            'buf2': t.buf2 is not None}


def model_case(case) -> dict:
    """One vector's expected outputs from the model."""
    fam, a, st = case['case'], case['args'], case['state']
    if fam == 'upper2pow':
        return {'ret': calc_upper_2pow(a['n'])}
    gl = _gl_of(st)
    if fam == 'icpdata':
        buf, size = load_icp_data_buffer(bytes.fromhex(a['data']), gl)
        n = _s32(_s32(st['java'][0]) * _s32(st['java'][1]))
        return {'buf': None if buf is None else bytes(buf[:3 * n]).hex(), 'size': size,
                'calls': [list(c) for c in gl.calls]}
    if fam == 'imagebuf':
        buf, w, h, pw, ph = load_image_buffer(bytes.fromhex(a['data']), gl)
        return {'buf': None if buf is None else _rows(buf, w, h, pw), 'dims': [w, h, pw, ph],
                'calls': [list(c) for c in gl.calls]}
    t = _tex_of(st)
    if fam == 'uv':
        uv = calc_image_draw_uv(t, *a['rect'])
        return {'uv': None if uv is None else [struct.pack('<f', v).hex() for v in uv]}
    if fam == 'release':
        release(t, gl)
        ret = 0
    elif fam == 'create':
        ret = int(create_texture(t, a['w'], a['h'], gl))
    elif fam == 'icpbuf':
        ret = load_texture_from_icp_buffer(t, bytes.fromhex(a['data']), gl)
        out = _tex_out(t)
        if ret and t.u32(T_KIND) == KIND_PALETTE:
            n = t.i32(T_PW) * t.i32(T_PH) + 0x400
            out['buf'] = bytes(t.buf[4:4 + n]).hex()
        elif ret:
            out['buf'] = _rows(t.buf, t.i32(T_W), t.i32(T_H), t.i32(T_PW))
        return dict(out, ret=ret, calls=[list(c) for c in gl.calls])
    elif fam == 'setimage':
        set_image_2d(t, bytes.fromhex(a['src']), *a['rect'], gl=gl)
        ret = 0
    elif fam == 'recreate':
        ret = re_create(t, gl)
    else:
        raise KeyError(fam)
    return dict(_tex_out(t), ret=ret, calls=[list(c) for c in gl.calls])


def _rows(buf, w, h, pw) -> str:
    """The written part of an RGBA buffer: w pixels of each of h rows at stride pw."""
    out = bytearray()
    for y in range(max(0, h) if w > 0 else 0):
        out += buf[pw * 4 * y:pw * 4 * y + 4 * w]
    return bytes(out).hex()


def replay(vec) -> Tuple[bool, dict]:
    """(model output == ``vec['expect']``, the model output)."""
    got = model_case(vec)
    return all(got.get(k) == v for k, v in vec['expect'].items()), got
