#!/usr/bin/env python3
"""texture_oracle.py — the ORIGINAL texture loaders under emulation, diffed against
``ffd/images/texture.py``.

The user's own ``libjniproxy.so`` (arm64) runs under Unicorn: ``MtxTexture`` routines on a
synthetic 0x78-byte texture, with the GL calls, the allocator and the JNI calls stubbed and
logged.  ``MainActivity.loadTexture`` (Java: ``BitmapFactory`` + ``getPixels``) is the case's
``int[]`` — the native code reads it through a fake ``JNIEnv`` table.

* ``upper2pow`` — ``calcUpper2Pow(n)``;
* ``icpdata`` — ``LoadICPDataBuffer``: the channel-marker permutation and the packed stream;
* ``imagebuf`` — ``LoadImageBuffer``: ARGB ints → RGBA rows at a power-of-two stride;
* ``icpbuf`` — ``MtxTexture::LoadTextureFromICPBuffer`` on synthetic INP / ICP / other files:
  the whole texture struct, the uploaded bytes and every call;
* ``release`` / ``create`` — ``MtxTexture::Release`` / ``CreateTexture(w, h)``;
* ``setimage`` — ``MtxTexture::SetImage2D``;
* ``recreate`` — ``MtxTexture::ReCreate`` with injected GL errors;
* ``uv`` — ``MtxGraphics3D::CalcImageDrawUV`` (pixel rectangle → UVs over the physical size).

No game data: every input is synthetic.

    python tools/texture_oracle.py diff [--n N] [--family F]
    python tools/texture_oracle.py export-vectors [--out FILE]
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

from arm_harness import DEFAULT_SO, HAVE_DEPS, STACK, STACK_SZ, STUB_BASE  # noqa: E402
from ffd.images import texture as T  # noqa: E402

TX = '_ZN10MtxTexture'
SYM = {
    'calcUpper2Pow': '_Z13calcUpper2Powi',
    'LoadICPDataBuffer': '_Z17LoadICPDataBufferR9bytearrayRi',
    'LoadImageBuffer': '_Z15LoadImageBufferR9bytearrayRiS1_S1_S1_',
    'LoadTextureFromICPBuffer': TX + '24LoadTextureFromICPBufferER9bytearray',
    'Release': TX + '7ReleaseEv',
    'CreateTexture2': TX + '13CreateTextureEii',
    'CreateTextureBuf': TX + '13CreateTextureEPcii',
    'SetImage2D': TX + '10SetImage2DEPciiiiiiii',
    'ReCreate': TX + '8ReCreateEv',
    'SetWrapMode': TX + '11SetWrapModeENS_9WRAP_MODEES0_',
    'CalcImageDrawUV': '_ZN13MtxGraphics3D15CalcImageDrawUVEPfR10MtxTextureffffi',
}
NATIVE = tuple(SYM.values()) + ('_Z8MATH_MAXii', '_Z8MATH_MINii')
JNI = {0x580: 'NewByteArray', 0x680: 'SetByteArrayRegion', 0x388: 'GetStaticMethodID',
       0x5d8: 'GetIntArrayElements', 0x618: 'ReleaseIntArrayElements'}
CALL_OBJ = '_ZN7_JNIEnv22CallStaticObjectMethodEP7_jclassP10_jmethodIDz'
MALLOC, FREE = '_Z7_MALLOCi', '_Z5_FREEPv'
GL_LOGGED = ('glGenTextures', 'glBindTexture', 'glTexParameteri', 'glTexImage2D',
             'glCompressedTexImage2D', 'glDeleteTextures', 'glDeleteFramebuffers',
             'glDeleteRenderbuffers', 'glIsTexture', 'glGetError')

if HAVE_DEPS:
    from arm_harness import ArmHarness  # noqa: E402

    class TextureOracle(ArmHarness):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path, native=NATIVE, null_guard=True)
            self.arg_count = 8
            base = STUB_BASE + 0x80000
            self.jni_addr = {}
            for k, (off, name) in enumerate(sorted(JNI.items())):
                a = base + 8 * k
                self.stub_names[a] = name
                self.jni_addr[off] = a

        def is_native(self, name):
            return name in self.native
else:                                                   # pragma: no cover
    TextureOracle = None


def _cstr(o, a, n=64):
    return o.read(a, n).split(b'\0', 1)[0].decode('latin-1')


def install(o, case):
    """A fresh heap: the JNI environment, the stubs answering from ``case['state']``."""
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    st = case['state']
    o.log = []
    o.labels, o.buflen = {}, {}
    env = o.alloc(16)
    table = o.alloc(0x800)
    o.w64(env, table)
    for off, a in o.jni_addr.items():
        o.w64(table + off, a)
    o.w64(o.syms['g_JNIEnv'], env)
    o.w64(o.syms['g_JNIActivity'], 0xAC71)
    names = list(st.get('names', (1,)))
    errors = list(st.get('errors', ()))
    istex = list(st.get('is_texture', (1,)))
    java = st.get('java')
    o.java_ptr = None

    def log(*c):
        o.log.append(list(c))

    def gen(a):
        n = names.pop(0) if names else 0
        o.w32(a[1], n)
        log('glGenTextures', o.s32(a[0]))
        return 0

    def error(a):
        log('glGetError')
        return errors.pop(0) if errors else 0

    def is_texture(a):
        log('glIsTexture', a[0] & 0xffffffff)
        return istex.pop(0) if istex else 0

    def new_array(a):
        log('NewByteArray', o.s32(a[1]))
        o.jarray = o.alloc(16)
        return o.jarray

    def set_region(a):
        log('SetByteArrayRegion', o.s32(a[2]), o.s32(a[3]), o.read(a[4], min(8, o.s32(a[3]))).hex())
        return 0

    def method_id(a):
        log('GetStaticMethodID', _cstr(o, a[2]), _cstr(o, a[3]))
        return 0x3E7

    def call_obj(a):
        log('CallStaticObjectMethod')
        return 0x51A7

    def int_elements(a):
        log('GetIntArrayElements', o.s32(a[2]))
        p = o.alloc(4 * len(java) + 16)
        o.write(p, struct.pack(f'<{len(java)}i', *[T._s32(v) for v in java]))
        o.java_ptr = p
        return p

    def release_ints(a):
        log('ReleaseIntArrayElements', o.s32(a[3]))
        return 0

    def malloc(a):
        size = o.s32(a[0])
        log('_MALLOC', size)
        if not st.get('malloc_ok', True):
            return 0
        p = o.alloc(max(16, size + 16))
        o.labels[p] = 'new'
        o.buflen[p] = max(0, size)
        return p

    def free(a):
        log('_FREE', o.labels.get(a[0], hex(a[0])))
        return 0

    def memcpy(a):
        n = a[2]
        if n:
            o.write(a[0], o.read(a[1], n))
        return a[0]

    def memset(a):
        o.write(a[0], bytes([a[1] & 0xff]) * a[2])
        return a[0]

    def gl(name, nargs, fmt=None):
        def f(a):
            log(name, *[o.s32(x) if fmt is None else fmt(x) for x in a[:nargs]])
            if name == 'glCompressedTexImage2D':
                o.uploaded = o.read(a[7], o.s32(a[6]))
            return 0
        return f

    o.retval.update({
        'glGenTextures': gen, 'glGetError': error, 'glIsTexture': is_texture,
        'NewByteArray': new_array, 'SetByteArrayRegion': set_region,
        'GetStaticMethodID': method_id, CALL_OBJ: call_obj,
        'GetIntArrayElements': int_elements, 'ReleaseIntArrayElements': release_ints,
        MALLOC: malloc, FREE: free, 'memcpy': memcpy, 'memset': memset,
        'glBindTexture': gl('glBindTexture', 2),
        'glTexParameteri': gl('glTexParameteri', 3),
        'glTexImage2D': gl('glTexImage2D', 8),
        'glCompressedTexImage2D': gl('glCompressedTexImage2D', 7),
        'glDeleteTextures': gl('glDeleteTextures', 1),
        'glDeleteFramebuffers': gl('glDeleteFramebuffers', 1),
        'glDeleteRenderbuffers': gl('glDeleteRenderbuffers', 1),
    })
    o.uploaded = None


def _texture(o, st):
    t = o.alloc(T.TEX_SIZE + 8)
    o.write(t, bytes.fromhex(st['tex']))
    for off, key in ((T.T_BUF, 'buf'), (T.T_BUF2, 'buf2')):
        if st.get(key) is not None:
            b = bytes.fromhex(st[key])
            p = o.alloc(len(b) + 16)
            o.write(p, b)
            o.labels[p] = key
            o.buflen[p] = len(b)
            o.w64(t + off, p)
        else:
            o.w64(t + off, 0)
    return t


def _bytearray(o, data):
    p = o.alloc(len(data) + 16)
    o.write(p, data)
    ba = o.alloc(16)
    o.w64(ba, p)
    o.w32(ba + 8, len(data))
    return ba


def arm_case(o, case):
    install(o, case)
    fam, a, st = case['case'], case['args'], case['state']
    if fam == 'upper2pow':
        return {'ret': o.s32(o.call(SYM['calcUpper2Pow'], a['n'])), 'null': len(o.null_hits)}
    if fam == 'icpdata':
        ba = _bytearray(o, bytes.fromhex(a['data']))
        sz = o.alloc(16)
        p = o.call(SYM['LoadICPDataBuffer'], ba, sz)
        n = T._s32(T._s32(st['java'][0]) * T._s32(st['java'][1]))
        return {'buf': o.read(p, 3 * n).hex() if p else None, 'size': o.r32(sz, True),
                'calls': o.log, 'null': len(o.null_hits)}
    if fam == 'imagebuf':
        ba = _bytearray(o, bytes.fromhex(a['data']))
        dims = o.alloc(32)
        p = o.call(SYM['LoadImageBuffer'], ba, dims, dims + 4, dims + 8, dims + 12)
        w, h, pw, ph = [o.r32(dims + 4 * k, True) for k in range(4)]
        rows = None
        if p:
            rows = b''.join(o.read(p + pw * 4 * y, 4 * w) for y in range(h)) if w > 0 else b''
            rows = rows.hex()
        return {'buf': rows, 'dims': [w, h, pw, ph], 'calls': o.log, 'null': len(o.null_hits)}
    t = _texture(o, st)
    if fam == 'uv':
        from unicorn.arm64_const import (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2,
                                         UC_ARM64_REG_S3)
        out = o.alloc(32)
        o.write(out, b'\xee' * 32)
        for reg, v in zip((UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2, UC_ARM64_REG_S3),
                          a['rect']):
            o.uc.reg_write(reg, struct.unpack('<I', struct.pack('<f', v))[0])
        o.call(SYM['CalcImageDrawUV'], 0x6A0000, out, t, a.get('flags', 0))
        raw = o.read(out, 32)
        uv = None if raw == b'\xee' * 32 else [raw[4 * k:4 * k + 4].hex() for k in range(8)]
        return {'uv': uv, 'null': len(o.null_hits)}
    if fam == 'release':
        o.call(SYM['Release'], t)
        ret = 0
    elif fam == 'create':
        ret = o.call(SYM['CreateTexture2'], t, a['w'], a['h']) & 1
    elif fam == 'icpbuf':
        ba = _bytearray(o, bytes.fromhex(a['data']))
        ret = o.call(SYM['LoadTextureFromICPBuffer'], t, ba) & 1
    elif fam == 'setimage':
        src = o.alloc(len(a['src']) // 2 + 16)
        o.write(src, bytes.fromhex(a['src']))
        rect = [x & 0xffffffff for x in a['rect']]
        sp = STACK + STACK_SZ - 0x1000              # the 9th / 10th arguments (AAPCS64 stack)
        o.w64(sp, rect[6]); o.w64(sp + 8, rect[7])
        o.call(SYM['SetImage2D'], t, src, *rect[:6])
        ret = 0
    elif fam == 'recreate':
        ret = o.call(SYM['ReCreate'], t) & 1
    else:
        raise KeyError(fam)
    img = bytearray(o.read(t, T.TEX_SIZE))
    p, p2 = struct.unpack_from('<QQ', img, T.T_BUF)
    img[T.T_BUF:T.T_BUF + 16] = bytes(16)
    out = {'tex': bytes(img).hex(), 'buf2': bool(p2), 'ret': ret, 'calls': o.log,
           'null': len(o.null_hits)}
    kind = struct.unpack_from('<I', img, T.T_KIND)[0]
    w, h, pw, ph = struct.unpack_from('<4i', img, T.T_W)
    if not p:
        out['buf'] = None
    elif fam == 'icpbuf' and ret and kind == T.KIND_PALETTE:
        out['buf'] = o.uploaded.hex()
    elif fam == 'icpbuf' and ret:
        out['buf'] = b''.join(o.read(p + pw * 4 * y, 4 * w) for y in range(max(0, h))).hex() \
            if w > 0 else ''
    else:
        out['buf'] = o.read(p, o.buflen[p]).hex()
    return out


def model_case(case):
    out = T.model_case(case)
    out.setdefault('null', 0)
    return out


# ------------------------------------------------------------------ generators ---
def rand_tex(r, with_buf=None):
    b = bytearray(r.getrandbits(8) for _ in range(T.TEX_SIZE))
    if r.random() < 0.5:
        b[T.T_CREATED] = r.choice((0, 1))
    for o_ in (T.T_RBO, T.T_FBO):
        if r.random() < 0.5:
            struct.pack_into('<I', b, o_, 0)
    if r.random() < 0.3:
        struct.pack_into('<I', b, T.T_NAME, 0)
    st = {'tex': bytes(b).hex(), 'buf': None, 'buf2': None}
    if with_buf if with_buf is not None else r.random() < 0.5:
        st['buf'] = bytes(r.getrandbits(8) for _ in range(r.choice((16, 64)))).hex()
    if r.random() < 0.3:
        st['buf2'] = bytes(r.getrandbits(8) for _ in range(16)).hex()
    return st


def _argb(r, opaque=False):
    a = 255 if opaque or r.random() < 0.7 else r.getrandbits(8)
    return T._s32(a << 24 | r.getrandbits(24))


MARKERS = ([0, 1, 2, 0xff],                     # retail: B, G, R carry packed bytes 0, 1, 2
           [2, 1, 0, 0xff], [0, 1, 2, 3], [3, 0, 1, 2], [1, 2, 0, 0x80],
           [0x80, 0, 1, 2], [0xff, 2, 0, 1],       # B ≥ 0x80: slot 3 gets packed byte 0
           [0, 0, 1, 2],                           # a later byte overrides an earlier slot
           [2, 0x80, 0, 1], [1, 0, 0xc0, 2])       # a skipped G / R


def _marker(r):
    """Pixel-0 bytes B, G, R, A naming the packed slots (retail: 0, 1, 2, 0xff); every choice
    assigns slots 0..2 (otherwise the original reads stack junk)."""
    if r.random() < 0.7:
        return list(r.choice(MARKERS))
    while True:
        m = [r.choice((0, 1, 2, 3, 3, 0x80, 0xff)) for _ in range(4)]
        slot = [None] * 4
        slot[m[0] if m[0] < 0x80 else 3] = 0
        for j in (1, 2, 3):
            if m[j] < 0x80:
                slot[m[j]] = j
        if None not in slot[:3]:
            return m


def gen_icpdata(r, w=None, h=None):
    w = w or r.choice((1, 2, 3, 5, 8, 11, 16, 17, 33))
    h = h or r.choice((1, 2, 3, 4, 7, 16))
    m = _marker(r)
    java = [w, h, T._s32(struct.unpack('<I', bytes(m))[0])] + [_argb(r) for _ in range(w * h - 1)]
    data = bytes(r.getrandbits(8) for _ in range(r.choice((4, 9, 20))))
    st = {'java': java, 'malloc_ok': r.random() > 0.05}
    return {'case': 'icpdata', 'args': {'data': data.hex()}, 'state': st}


def gen_imagebuf(r):
    w, h = r.choice((1, 2, 3, 5, 8, 9, 16, 17, 30)), r.choice((1, 2, 3, 4, 6, 16, 9))
    java = [w, h] + [_argb(r) for _ in range(w * h)]
    data = bytes(r.getrandbits(8) for _ in range(r.choice((4, 9, 20))))
    return {'case': 'imagebuf', 'args': {'data': data.hex()},
            'state': {'java': java, 'malloc_ok': r.random() > 0.05}}


def _icp_file(r, flag, lw, lh, pw, ph):
    head = b'ICP' + bytes([flag]) + struct.pack('<4h', lw, lh, pw, ph)
    return head + bytes(r.getrandbits(8) for _ in range(r.choice((6, 12, 30))))


def gen_icpbuf(r):
    st = rand_tex(r)
    st['names'] = [r.choice((1, 7, 0x41, 0x41, 0))]
    st['is_texture'] = [r.choice((0, 1))]
    kind = r.random()
    flag = r.choice((0, 1, 1, 2, 3, 0x80, 0xff))
    if kind < 0.45:                             # ICP: the stream holds palette + indices
        pw, ph = r.choice((2, 4, 8, 16)), r.choice((2, 4, 8, 16))
        lw, lh = r.randrange(1, pw + 1), r.randrange(1, ph + 1)
        need = 4 + 1024 + pw * ph
        ew = r.choice((8, 16, 32))
        eh = -(-need // (3 * ew)) + r.choice((0, 0, 1, 2))
        m = _marker(r)
        java = [ew, eh, T._s32(struct.unpack('<I', bytes(m))[0])] + \
            [_argb(r) for _ in range(ew * eh - 1)]
        data = _icp_file(r, flag, lw, lh, pw, ph)
    elif kind < 0.8:                            # INP (byte 2 is not checked)
        w, h = r.choice((1, 3, 5, 8, 12, 16)), r.choice((1, 2, 5, 8, 9))
        java = [w, h] + [_argb(r) for _ in range(w * h)]
        data = b'IN' + bytes([r.choice((0x50, 0x50, 0x00, 0x43))]) + bytes([flag]) + \
            bytes(r.getrandbits(8) for _ in range(r.choice((8, 20))))
    else:                                       # not an image
        java = [1, 1, 0]
        data = r.choice((b'PNG\x00', b'IXP\x01', b'ICQ\x01', b'I\x00\x00\x00', b'\x89PNG')) + \
            bytes(r.getrandbits(8) for _ in range(12))
    st['java'] = java
    st['malloc_ok'] = r.random() > 0.05
    return {'case': 'icpbuf', 'args': {'data': data.hex()}, 'state': st}


def gen_release(r):
    st = rand_tex(r)
    st['is_texture'] = [r.choice((0, 1))]
    return {'case': 'release', 'args': {}, 'state': st}


def gen_create(r):
    st = rand_tex(r)
    st['names'] = [r.choice((1, 9, 0))]
    st['is_texture'] = [r.choice((0, 1))]
    st['malloc_ok'] = r.random() > 0.1
    return {'case': 'create', 'args': {'w': r.choice((1, 2, 3, 5, 8, 9, 16, 20)),
                                      'h': r.choice((1, 2, 4, 7, 8, 13))}, 'state': st}


def gen_setimage(r):
    lw, lh = r.randrange(1, 17), r.randrange(1, 17)
    pw, ph = T.calc_upper_2pow(lw), T.calc_upper_2pow(lh)
    b = bytearray(r.getrandbits(8) for _ in range(T.TEX_SIZE))
    struct.pack_into('<4i', b, T.T_W, lw, lh, pw, ph)
    struct.pack_into('<I', b, T.T_NAME, r.choice((0, 5, 5, 5)))
    has_buf = r.random() < 0.9
    st = {'tex': bytes(b).hex(),
          'buf': bytes(r.getrandbits(8) for _ in range(pw * ph * 4)).hex() if has_buf else None,
          'buf2': None}
    sw, sh = r.randrange(1, 20), r.randrange(1, 20)
    src = bytes(r.getrandbits(8) for _ in range(sw * sh * 4 + 64))
    while True:
        x, y = r.randrange(0, lw), r.randrange(0, lh)
        w, h = r.randrange(0, 20), r.randrange(-2, 20)
        sx, sy = r.randrange(0, sw), r.randrange(0, sh)
        x2 = min(min(w, sw) + x, lw)
        y2 = min(min(h, sh) + y, lh)
        rows, n = y2 - y, (x2 - x) * 4
        end = (sx + sw * sy) * 4 + (rows - 1) * sw * 4 + n
        if rows <= 0 or (n >= 0 and end <= len(src)):
            break
    if not has_buf and r.random() < 0.5:
        struct.pack_into('<I', b, T.T_NAME, 5)
        st['tex'] = bytes(b).hex()
        h = -1                                  # rows ≤ 0: nothing copied
    if not has_buf:
        h = -1
    return {'case': 'setimage', 'args': {'src': src.hex(), 'rect': [x, y, w, h, sx, sy, sw, sh]},
            'state': st}


def gen_recreate(r):
    st = rand_tex(r, with_buf=r.random() < 0.85)
    b = bytearray.fromhex(st['tex'])
    pw, ph = r.choice((1, 2, 4)), r.choice((1, 2, 4))
    struct.pack_into('<2i', b, T.T_PW, pw, ph)
    struct.pack_into('<I', b, T.T_KIND, r.choice((0, 1, 2, 2, 3, 0xffffffff)))
    if r.random() < 0.85:
        struct.pack_into('<I', b, T.T_NAME, r.choice((3, 0x40)))
    st['tex'] = bytes(b).hex()
    st['buf'] = bytes(r.getrandbits(8) for _ in range(pw * ph * 4 + 0x404)).hex() \
        if st['buf'] is not None else None
    st['names'] = [r.choice((11, 11, 0))]
    st['errors'] = [r.choice((0, 0, 0, 0, 0x500)) for _ in range(6)]
    st['is_texture'] = [r.choice((1, 1, 0))]
    return {'case': 'recreate', 'args': {}, 'state': st}


def gen_upper2pow(r):
    return {'case': 'upper2pow', 'args': {'n': r.choice((
        -5, 0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 100, 255, 256, 257, 1000, 1024, 1025,
        r.randrange(1, 5000), r.randrange(1 << 20), 1 << 30, -(1 << 31)))}, 'state': {}}


def gen_uv(r):
    b = bytearray(r.getrandbits(8) for _ in range(T.TEX_SIZE))
    pw, ph = r.choice((1, 2, 8, 16, 64, 128, 256, 512, 1024, 0)), r.choice((2, 16, 64, 256, 1024))
    struct.pack_into('<2i', b, T.T_PW, pw, ph)
    struct.pack_into('<I', b, T.T_NAME, r.choice((0, 3, 3, 3)))

    def coord():
        return r.choice((0.0, 1.0, float(r.randrange(600)), r.uniform(-20, 600),
                         r.randrange(600) + 0.5, -0.5, -1.5, 31.999))
    rect = [coord(), coord(), r.choice((0.0, 16.0, 48.0, r.uniform(-40, 300))),
            r.choice((0.0, 16.0, 48.0, r.uniform(-40, 300)))]
    if r.random() < 0.2:                        # a zero physical size: ±inf / NaN UVs
        struct.pack_into('<2i', b, T.T_PW, 0, r.choice((0, 16)))
        rect[0] = r.choice((0.0, 1.0, -1.0, 5.5, -0.5))
        rect[2] = r.choice((0.0, 1.0, -2.0))
    rect = [struct.unpack('<f', struct.pack('<f', v))[0] for v in rect]
    return {'case': 'uv', 'args': {'rect': rect, 'flags': r.choice((0, 1, 9))},
            'state': {'tex': bytes(b).hex(), 'buf': None, 'buf2': None}}


GEN = {'uv': gen_uv, 'upper2pow': gen_upper2pow, 'icpdata': gen_icpdata, 'imagebuf': gen_imagebuf,
       'icpbuf': gen_icpbuf, 'release': gen_release, 'create': gen_create,
       'setimage': gen_setimage, 'recreate': gen_recreate}
EXPORT_N = {'upper2pow': 40, 'icpdata': 60, 'imagebuf': 40, 'icpbuf': 120, 'release': 40,
            'create': 40, 'setimage': 80, 'recreate': 60, 'uv': 60}


def run(o, case):
    return arm_case(o, case), model_case(case)


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(T.FAMILIES)
    total = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        bad, first = 0, None
        for _ in range(a.n):
            case = GEN[fam](r)
            try:
                got, exp = run(o, case)
            except Exception as e:                       # noqa: BLE001
                got, exp = {'error': repr(e)}, {}
            if got != exp:
                bad += 1
                if first is None:
                    shown = {k: (v[:40] if isinstance(v, str) else v)
                             for k, v in case['args'].items()}
                    first = (shown,
                             {k: (str(got.get(k))[:300], str(exp.get(k))[:300])
                              for k in set(got) | set(exp) if got.get(k) != exp.get(k)})
        total += bad
        print(f'{fam:10s} {a.n - bad:5d}/{a.n} match', flush=True)
        if first:
            print('   first:', str(first)[:1500])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': T.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android texture loaders '
                    '(libjniproxy.so arm64 under Unicorn, tools/texture_oracle.py); the Java '
                    'decode is the given int[]. No game data. Replay: tests/test_texture.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in T.FAMILIES:
        r = random.Random(f'{a.seed}:{fam}')
        for _ in range(EXPORT_N[fam]):
            case = GEN[fam](r)
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}')
            got.pop('null')
            case['expect'] = got
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=300)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--family', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20261020)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'texture_vectors.json'))
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = TextureOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
