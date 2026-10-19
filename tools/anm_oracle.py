#!/usr/bin/env python3
"""anm_oracle.py — the ORIGINAL animation playback (``MtxAnmData`` / ``MtxAnmCtrl``) under
emulation, diffed against ``ffd/effects/anime.py``.

The user's own ``libjniproxy.so`` (arm64) runs under Unicorn on synthetic ``btlanm_sp``-style
records (``ffd.effects.archive.AnmRecord``); every ``MtxGraphics3D`` call is a stub that logs its
arguments (floats as f32 bit patterns), ``color4b`` and ``MATH_*`` run natively.

* ``loop`` / ``index`` — ``CalcLoopFrame`` / ``CalcFrameIndex``;
* ``draw`` — ``MtxAnmData::Draw(gfx, textures, anim, frame, pos, flip, colour)``: every call;
* ``rect`` — ``GetAnimeRect`` (the four floats it returns);
* ``uvsize`` / ``uvdraw`` / ``uvdrawex`` — ``GetUVDataSize``, ``DrawUVData``, ``DrawUVDataEx``;
* ``ctrlset`` — ``MtxAnmCtrl::SetAnimeData(record, offset)``: the controller bytes;
* ``ctrlexec`` — ``SetAnimeID`` then N × ``Exec``;
* ``ctrldraw`` — ``MtxAnmCtrl::Draw`` (record mode and single-image mode).

No game data: every record is synthetic.

    python tools/anm_oracle.py diff [--n N] [--family F]
    python tools/anm_oracle.py export-vectors [--out FILE]
    python tools/anm_oracle.py retail --file btlanm_sp.dat     # every retail animation; diff only
    python tools/anm_oracle.py retail --file field_anm.dat --flat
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

from arm_harness import DEFAULT_SO, HAVE_DEPS, STACK, STACK_SZ  # noqa: E402
from ffd.effects import anime as A  # noqa: E402
from ffd.effects.archive import AnmRecord  # noqa: E402

AD, AC, G3 = '_ZN10MtxAnmData', '_ZN10MtxAnmCtrl', '_ZN13MtxGraphics3D'
SYM = {
    'SetData': AD + '7SetDataEPci',
    'CalcLoopFrame': AD + '13CalcLoopFrameEii',
    'CalcFrameIndex': AD + '14CalcFrameIndexEii',
    'Draw': AD + '4DrawER13MtxGraphics3DPP10MtxTextureiiR7vector3ii',
    'GetAnimeRect': AD + '12GetAnimeRectEi',
    'GetUVDataSize': AD + '13GetUVDataSizeEiRiS0_S0_S0_',
    'DrawUVData': AD + '10DrawUVDataER13MtxGraphics3DPP10MtxTextureiR7vector3iii',
    'DrawUVDataEx': AD + '12DrawUVDataExER13MtxGraphics3DPP10MtxTextureiiiiiiii',
    'CtrlInit': AC + '10InitializeEv',
    'SetAnimeData': AC + '12SetAnimeDataEPci',
    'SetAnimeID': AC + '10SetAnimeIDEi',
    'Exec': AC + '4ExecEv',
    'CtrlDraw': AC + '4DrawER13MtxGraphics3D',
}
NATIVE = tuple(SYM.values()) + ('_ZN7color4b3MulERKS_', '_ZN7color4b6ToRGBAEv', '_Z8MATH_MAXii',
                                '_Z8MATH_MINii', '_Z9MATH_MAXFff', '_Z9MATH_MINFff',
                                '_ZN7vector3pLERKS_')
GFX = {G3 + '10PushMatrixEv': 'Push', G3 + '9PopMatrixEv': 'Pop',
       G3 + '9TranslateEfff': 'Translate', G3 + '4FlipEi': 'Flip',
       G3 + '9RotateRadERK7vector3f': 'RotateRad', G3 + '5ScaleEffff': 'Scale',
       G3 + '11DrawImageExER10MtxTextureffffffffiii': 'DrawImageEx'}
MALLOC = '_Z7_MALLOCi'

if HAVE_DEPS:
    from unicorn.arm64_const import (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2,
                                     UC_ARM64_REG_S3, UC_ARM64_REG_S4, UC_ARM64_REG_S5,
                                     UC_ARM64_REG_S6, UC_ARM64_REG_S7)
    from arm_harness import ArmHarness  # noqa: E402
    SREGS = (UC_ARM64_REG_S0, UC_ARM64_REG_S1, UC_ARM64_REG_S2, UC_ARM64_REG_S3,
             UC_ARM64_REG_S4, UC_ARM64_REG_S5, UC_ARM64_REG_S6, UC_ARM64_REG_S7)

    class AnmOracle(ArmHarness):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path, native=NATIVE, null_guard=True)
            self.arg_count = 8

        def is_native(self, name):
            return name in self.native

        def sbits(self, k):
            return self.uc.reg_read(SREGS[k]) & 0xffffffff

        def set_floats(self, vals):
            for reg, v in zip(SREGS, vals):
                self.uc.reg_write(reg, struct.unpack('<I', struct.pack('<f', v))[0])
else:                                                   # pragma: no cover
    AnmOracle = None


def _hx(bits):
    return struct.pack('<I', bits).hex()


def install(o, case):
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    o.log = []
    o.texidx = {}

    def gfx(name):
        def f(a):
            if name in ('Push', 'Pop'):
                o.log.append([name])
            elif name == 'Translate':
                o.log.append([name] + [_hx(o.sbits(k)) for k in range(3)])
            elif name == 'Flip':
                o.log.append([name, o.s32(a[1])])
            elif name == 'RotateRad':
                o.log.append([name, _hx(o.sbits(0))])
            elif name == 'Scale':
                o.log.append([name] + [_hx(o.sbits(k)) for k in range(4)])
            else:
                o.log.append([name] + [_hx(o.sbits(k)) for k in range(8)] +
                             [o.texidx.get(a[1], -1), o.s32(a[2]), a[3] & 0xffffffff, o.s32(a[4])])
            return 0
        return f
    for sym, name in GFX.items():
        o.retval[sym] = gfx(name)

    def malloc(a):
        n = o.s32(a[0])
        o.log.append(['_MALLOC', n])
        return o.alloc(max(16, n + 16))
    o.retval[MALLOC] = malloc
    o.retval['_Z5_FREEPv'] = lambda a: (o.log.append(['_FREE']), 0)[1]


def _record(o, rec_hex, pad=0):
    raw = bytes.fromhex(rec_hex)
    p = o.alloc(len(raw) + pad + 64)
    o.write(p + pad, raw)
    return p, pad


def _textures(o, tex):
    """An array of MtxTexture pointers for ids (None = null); id k → a fake texture."""
    arr = o.alloc(8 * max(1, len(tex)) + 8)
    for i, t in enumerate(tex):
        if t is None:
            o.w64(arr + 8 * i, 0)
        else:
            p = o.alloc(0x80)
            o.w32(p + 4, 0x10 + t)
            o.texidx[p] = t
            o.w64(arr + 8 * i, p)
    return arr


def _data(o, case):
    """A MtxAnmData set from the record by the original SetData (+ the half-texel byte)."""
    p, pad = _record(o, case['state']['rec'], case['state'].get('pad', 0))
    d = o.alloc(0x50)
    o.call(SYM['SetData'], d, p, pad)
    o.w8(d + 0x14, int(case['state'].get('half', 0)))
    return d


def arm_case(o, case):
    install(o, case)
    fam, a, st = case['case'], case['args'], case['state']
    if fam in ('loop', 'index'):
        d = _data(o, case)
        r = o.call(SYM['CalcLoopFrame' if fam == 'loop' else 'CalcFrameIndex'], d, a['anim'],
                   a['frame'])
        return {'ret': o.s32(r), 'null': len(o.null_hits)}
    if fam == 'rect':
        d = _data(o, case)
        o.set_floats([0.0] * 4)
        o.call(SYM['GetAnimeRect'], d, a['anim'])
        return {'rect': [_hx(o.sbits(k)) for k in range(4)], 'null': len(o.null_hits)}
    if fam == 'uvsize':
        d = _data(o, case)
        outs = o.alloc(32)
        o.write(outs, b'\x5a' * 16)
        o.call(SYM['GetUVDataSize'], d, a['sprite'], outs, outs + 4, outs + 8, outs + 12)
        raw = o.read(outs, 16)
        return {'ret': None if raw == b'\x5a' * 16 else list(struct.unpack('<4i', raw)),
                'null': len(o.null_hits)}
    if fam in ('draw', 'uvdraw', 'uvdrawex'):
        d = _data(o, case)
        tex = _textures(o, st['tex'])
        gfx = o.alloc(0x100)
        if fam == 'draw':
            pos = o.alloc(16)
            o.write(pos, struct.pack('<3f', *a['pos']))
            o.call(SYM['Draw'], d, gfx, tex, a['anim'], a['frame'], pos, a['flip'],
                   a['colour'] & 0xffffffff)
        elif fam == 'uvdraw':
            pos = o.alloc(16)
            o.write(pos, struct.pack('<3f', *a['pos']))
            o.call(SYM['DrawUVData'], d, gfx, tex, a['sprite'], pos, a['anchor'], a['orient'],
                   a['colour'] & 0xffffffff)
        else:
            sp = STACK + STACK_SZ - 0x1000           # arguments 9..11 on the stack
            o.w64(sp, a['anchor'] & 0xffffffff)
            o.w64(sp + 8, a['orient'] & 0xffffffff)
            o.w64(sp + 16, a['colour'] & 0xffffffff)
            o.call(SYM['DrawUVDataEx'], d, gfx, tex, a['sprite'], a['x'], a['y'], a['w'], a['h'])
        return {'calls': o.log, 'null': len(o.null_hits)}
    if fam == 'ctrlset':
        p, pad = _record(o, st['rec'], st.get('pad', 0))
        c = o.alloc(A.CTRL_SIZE + 16)
        o.write(c, bytes.fromhex(st['ctrl']))
        o.w64(c + A.C_TEX, 0)
        o.call(SYM['SetAnimeData'], c, p if a.get('null') is None else 0, pad)
        b = bytearray(o.read(c, A.CTRL_SIZE))
        return {'ctrl': _rel_ctrl(b, p), 'calls': o.log, 'null': len(o.null_hits)}
    if fam == 'ctrlexec':
        c = o.alloc(A.CTRL_SIZE + 16)
        o.write(c, bytes.fromhex(st['ctrl']))
        o.call(SYM['SetAnimeID'], c, a['anim'])
        for _ in range(a['n']):
            o.call(SYM['Exec'], c)
        return {'ctrl': o.read(c, A.CTRL_SIZE).hex(), 'null': len(o.null_hits)}
    if fam == 'ctrldraw':
        c = o.alloc(A.CTRL_SIZE + 16)
        o.write(c, bytes.fromhex(st['ctrl']))
        if st.get('rec'):
            p, pad = _record(o, st['rec'])
            o.call(SYM['SetData'], c + A.C_DATA, p, 0)
            o.w8(c + A.C_DATA + 0x14, int(st.get('half', 0)))
        else:
            o.w64(c + A.C_DATA, 0)
        o.w64(c + A.C_TEX, _textures(o, st['tex']) if st['tex'] is not None else 0)
        gfx = o.alloc(0x100)
        o.call(SYM['CtrlDraw'], c, gfx)
        return {'calls': o.log, 'null': len(o.null_hits)}
    raise KeyError(fam)


def _rel_ctrl(b, base):
    """Controller bytes with the record pointers as offsets from the record (and the texture
    list pointer as a flag)."""
    out = bytearray(b)
    for off in (A.C_DATA, 0xb8, 0xc0, 0xc8, 0xd0, 0xd8, 0xe0):
        v = struct.unpack_from('<Q', b, off)[0]
        struct.pack_into('<q', out, off, v - base if v else -1)
    struct.pack_into('<Q', out, A.C_TEX, 1 if struct.unpack_from('<Q', b, A.C_TEX)[0] else 0)
    return out.hex()


# ------------------------------------------------------------------ the model side ---
def model_case(case):
    return A.model_vector(case) | {'null': 0}


# ------------------------------------------------------------------ generators ---
def rand_record(r, big=False):
    ns = r.randint(1, 6)
    ni = r.randint(0, 3)
    rec = AnmRecord()
    rec.bindings = [(r.randrange(8), r.randrange(40)) for _ in range(ni)]
    rec.sprites = [[r.choice((-1, 0, 0, 1, 2, ni, ni + 1)) if r.random() < 0.3 else
                    r.randrange(max(1, ni + 1)), r.randrange(256), r.randrange(256),
                    r.choice((1, 8, 16, 24, 48, r.randrange(1, 100))),
                    r.choice((1, 8, 16, 24, 48, r.randrange(1, 100)))] for _ in range(ns)]
    nparts_total = r.choice((0, 2, 4, 6, 8, 12))
    rec.parts = [[r.choice((-1, ns, ns + 1)) if r.random() < 0.15 else r.randrange(ns),
                  r.randint(-60, 60), r.randint(-60, 60), 1, 1,
                  r.choice((0, 0, 1, 2, 3, 4, 5, 6, 7, 9, -1)),
                  bytes(r.choice((255, r.randrange(256))) for _ in range(4)),
                  r.choice((0.0, 0.0, 90.0, -45.0, r.uniform(-360, 360)))]
                 for _ in range(nparts_total)]
    nk_total = r.randint(1, 8)
    rec.keys = []
    for _ in range(nk_total):
        first = r.randrange(max(1, nparts_total))
        top = max(0, nparts_total - first)
        n = r.randint(min(top, 1 if r.random() < 0.85 else 0), top)
        if r.random() < 0.05:
            n = -1
        rec.keys.append([r.choice((0, 1, 2, 3, 5, 8, -2)) if r.random() < 0.9 else
                         r.randrange(30), n, first if nparts_total else 0])
    nl_total = r.randint(0, 5)
    rec.loops = [[r.choice((0, 1, 2, 4)), r.choice((0, 2, 4, 6, 10, 1)),
                  r.choice((0, 0, -1, 1, 3, 8, 20))] for _ in range(nl_total)]
    na = r.randint(1, 4)
    rec.anims = []
    for _ in range(na):
        fk = r.randrange(nk_total)
        nk = r.randint(0, nk_total - fk)
        fl = r.randrange(max(1, nl_total + 1)) if nl_total else 0
        nl = r.randint(0, max(0, nl_total - fl)) if nl_total else 0
        rec.anims.append([nk, fk, nl, fl])
    rec.n_anims = na
    return rec.build()


def _texlist(r, ni):
    return [None if r.random() < 0.15 else k for k in range(ni + 1)]


def _base(r):
    raw = rand_record(r)
    st = {'rec': raw.hex(), 'pad': r.choice((0, 0, 8)), 'half': int(r.random() < 0.25)}
    return raw, st


def _n_images(raw):
    sec = struct.unpack_from('<6i', raw, 0)
    return struct.unpack_from('<Ihh', raw, sec[0])[2]


def _n(raw):
    sec = struct.unpack_from('<6i', raw, 0)
    return struct.unpack_from('<Ihh', raw, sec[0])


def _frame(r, raw=None, anim=None):
    """A frame; often one of the animation's loop bounds (or one off), where the rules
    switch."""
    if raw is not None and r.random() < 0.5:
        rec = AnmRecord.parse(raw)
        loops = rec.loops
        if anim is not None and 0 <= anim < len(rec.anims):
            _nk, _fk, nl, fl = rec.anims[anim]
            loops = rec.loops[fl:fl + nl] or loops
        if loops:
            v = r.choice(r.choice(loops))
            return v + r.choice((-1, 0, 0, 1))
    return r.choice((0, 1, 2, 3, 4, 5, 7, 9, 12, 20, 33, r.randrange(200), -1, -5))


def _limited_loop(r, raw, anim):
    """Give *anim* one limited loop (limit ≥ end) and a frame at its edges: the case where
    'frame ≤ limit' decides."""
    rec = AnmRecord.parse(raw)
    s0 = r.choice((0, 1, 2))
    e0 = s0 + r.choice((2, 3, 4))
    lim = e0 + r.choice((0, 1, 3))
    if not rec.loops:
        rec.loops = [[0, 0, 0]]
    rec.loops[0] = [s0, e0, lim]
    rec.anims[anim][2:] = [1, 0]
    return rec.build(), r.choice((lim, lim, lim + 1, e0, s0 - 1))


def gen_loop(r):
    raw, st = _base(r)
    na = _n(raw)[0]
    anim = r.randrange(na)
    frame = _frame(r, raw, anim)
    if r.random() < 0.35:
        raw, frame = _limited_loop(r, raw, anim)
        st['rec'] = raw.hex()
    return {'case': 'loop', 'args': {'anim': anim, 'frame': frame}, 'state': st}


def gen_index(r):
    raw, st = _base(r)
    na = _n(raw)[0]
    anim = r.randrange(na)
    return {'case': 'index', 'args': {'anim': anim, 'frame': _frame(r, raw, anim)}, 'state': st}


def gen_draw(r):
    raw, st = _base(r)
    na, _ns, ni = _n(raw)
    st['tex'] = _texlist(r, ni)
    anim = r.choice((r.randrange(na),) * 4 + (-1, na))
    return {'case': 'draw', 'args': {'anim': anim, 'frame': _frame(r, raw, anim),
                                     'pos': [r.choice((0.0, 12.5, -3.0, r.uniform(-200, 200)))
                                             for _ in range(3)],
                                     'flip': r.choice((0, 0, 1, 2, 3, 5)),
                                     'colour': r.choice((-1, -1, 0x80ff40c0, r.getrandbits(32),
                                                         0xffffff7f))}, 'state': st}


def gen_rect(r):
    raw, st = _base(r)
    na = _n(raw)[0]
    return {'case': 'rect', 'args': {'anim': r.choice((r.randrange(na),) * 4 + (-1, na))},
            'state': st}


def gen_uvsize(r):
    raw, st = _base(r)
    ns = _n(raw)[1]
    return {'case': 'uvsize', 'args': {'sprite': r.choice((r.randrange(ns),) * 3 + (-1, ns))},
            'state': st}


def _uv_sprite(r, raw):
    """A sprite index whose image indexes the texture list (DrawUVData does not check it)."""
    ns, ni = _n(raw)[1], _n(raw)[2]
    sec = struct.unpack_from('<6i', raw, 0)
    ok = [k for k in range(ns) if 0 <= struct.unpack_from('<h', raw, sec[1] + 10 * k)[0] <= ni]
    if not ok or r.random() < 0.15:
        return r.choice((-1, ns)), ok
    return r.choice(ok), ok


def gen_uvdraw(r):
    raw, st = _base(r)
    spr, _ok = _uv_sprite(r, raw)
    st['tex'] = _texlist(r, _n(raw)[2])
    return {'case': 'uvdraw', 'args': {'sprite': spr, 'pos': [r.uniform(-50, 50) for _ in range(3)],
                                       'anchor': r.choice((0, 9, 18)),
                                       'orient': r.choice((0, 1, 5)),
                                       'colour': r.getrandbits(32)}, 'state': st}


def gen_uvdrawex(r):
    raw, st = _base(r)
    spr, _ok = _uv_sprite(r, raw)
    st['tex'] = _texlist(r, _n(raw)[2])
    return {'case': 'uvdrawex', 'args': {'sprite': spr, 'x': r.randint(-50, 300),
                                         'y': r.randint(-50, 300), 'w': r.randint(0, 100),
                                         'h': r.randint(0, 100), 'anchor': r.choice((0, 9, 18)),
                                         'orient': r.choice((0, 2, 7)),
                                         'colour': r.getrandbits(32)}, 'state': st}


def _ctrl_bytes(r):
    c = bytearray(r.getrandbits(8) for _ in range(A.CTRL_SIZE))
    for off in range(0x38, 0x9c, 4):                     # sane floats in the float area
        struct.pack_into('<f', c, off, r.choice((0.0, 1.0, 0.5, 2.0, -1.0, r.uniform(-100, 100))))
    c[A.C_RUN] = r.choice((0, 1, 1))
    c[A.C_VISIBLE] = r.choice((0, 1, 1, 1))
    c[A.C_MODE] = r.choice((0, 0, 1, 2))
    struct.pack_into('<i', c, A.C_FLIP, r.choice((0, 1, 3)))
    struct.pack_into('<I', c, A.C_COLOUR, r.choice((0xffffffff, r.getrandbits(32))))
    return c


def gen_ctrlset(r):
    raw, st = _base(r)
    st['ctrl'] = _ctrl_bytes(r).hex()
    return {'case': 'ctrlset', 'args': {'null': True} if r.random() < 0.1 else {}, 'state': st}


def gen_ctrlexec(r):
    c = _ctrl_bytes(r)
    struct.pack_into('<f', c, A.C_STEP, r.choice((1.0, 0.5, 0.25, 2.0, 0.1, -1.0, 0.0)))
    return {'case': 'ctrlexec', 'args': {'anim': r.randrange(-1, 6), 'n': r.randint(0, 40)},
            'state': {'ctrl': c.hex()}}


def gen_ctrldraw(r):
    raw, st = _base(r)
    na, _ns, ni = _n(raw)
    c = _ctrl_bytes(r)
    struct.pack_into('<i', c, A.C_ANIM, r.randrange(-1, na + 1))
    struct.pack_into('<i', c, A.C_OVERRIDE, r.choice((-1, -1, r.randrange(na))))
    struct.pack_into('<f', c, A.C_TIME, r.choice((0.0, 1.5, 3.99, 7.0, r.uniform(0, 60), -0.5)))
    st['ctrl'] = c.hex()
    if r.random() < 0.15:
        st['rec'] = None
    st['tex'] = _texlist(r, ni)
    if r.random() < 0.1 and (c[A.C_MODE] != 0 or st.get('rec') is None):
        st['tex'] = None                        # no texture list (mode 0 would read NULL)
    return {'case': 'ctrldraw', 'args': {}, 'state': st}


GEN = {'loop': gen_loop, 'index': gen_index, 'draw': gen_draw, 'rect': gen_rect,
       'uvsize': gen_uvsize, 'uvdraw': gen_uvdraw, 'uvdrawex': gen_uvdrawex,
       'ctrlset': gen_ctrlset, 'ctrlexec': gen_ctrlexec, 'ctrldraw': gen_ctrldraw}
EXPORT_N = {'loop': 60, 'index': 50, 'draw': 200, 'rect': 60, 'uvsize': 30, 'uvdraw': 40,
            'uvdrawex': 40, 'ctrlset': 40, 'ctrlexec': 50, 'ctrldraw': 160}


def run(o, case):
    return arm_case(o, case), model_case(case)


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(A.FAMILIES)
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
                    first = ({k: v for k, v in case['args'].items()},
                             {k: (str(got.get(k))[:500], str(exp.get(k))[:500])
                              for k in set(got) | set(exp) if got.get(k) != exp.get(k)})
        total += bad
        print(f'{fam:10s} {a.n - bad:5d}/{a.n} match', flush=True)
        if first:
            print('   first:', str(first)[:2500])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': A.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android animation playback '
                    '(MtxAnmData / MtxAnmCtrl; libjniproxy.so arm64 under Unicorn, '
                    'tools/anm_oracle.py). No game data. Replay: tests/test_anm_playback.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in A.FAMILIES:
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


def _retail_records(raw, flat):
    if flat:
        n = struct.unpack_from('<i', raw, 0)[0]
        return [(0, k, struct.unpack_from('<i', raw, 4 + 4 * k)[0]) for k in range(n)]
    from ffd.effects.archive import Archive
    arc = Archive(raw)
    return [(b, e, arc.record_offset(b, e)) for b in range(arc.bank_count())
            for e in range(len(arc.banks[b]['offsets']))]


def cmd_retail(o, a):
    """Every animation of every record of a retail file: Draw at every frame of its timeline
    (plus loops) and GetAnimeRect, original vs model.  Nothing is written."""
    raw = open(a.file, 'rb').read()
    recs = _retail_records(raw, a.flat)
    n_anim = n_frames = n_draws = bad = 0
    for b, e, off in recs:
        ad = A.AnimeData(raw, off)
        end = len(raw) if (b, e, off) == recs[-1] else None
        rec = raw[off:end] if end else raw[off:]
        st = {'rec': rec.hex(), 'pad': 0, 'half': 0, 'tex': list(range(ad.n_images + 1))}
        for anim in range(ad.n_anims):
            n_anim += 1
            nk, fk, nl, fl = ad.anim(anim)
            span = ad.total_duration(anim) + max([ad._u(3, 6, fl + i, '<3h')[1] for i in range(nl)]
                                                 or [0]) + 4
            for frame in range(0, min(max(span, 1), a.max_frames)):
                case = {'case': 'draw', 'args': {'anim': anim, 'frame': frame, 'pos': [0.0] * 3,
                                                 'flip': 0, 'colour': -1}, 'state': st}
                got, exp = run(o, case)
                n_frames += 1
                n_draws += sum(1 for c in exp.get('calls', []) if c[0] == 'DrawImageEx')
                if got != exp:
                    bad += 1
                    if bad <= 3:
                        print('differs', b, e, anim, frame)
            got, exp = run(o, {'case': 'rect', 'args': {'anim': anim}, 'state': st})
            if got != exp:
                bad += 1
                print('rect differs', b, e, anim)
    print(f'{a.file}: {len(recs)} records, {n_anim} animations, {n_frames} frames, '
          f'{n_draws} sprite draws — {bad} differences')
    return bad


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
                                                 'anm_playback_vectors.json'))
    p = sub.add_parser('retail')
    p.add_argument('--file', required=True, help='btlanm_sp.dat (banked) or field_anm / sysanm / '
                   'feanm .dat with --flat')
    p.add_argument('--flat', action='store_true')
    p.add_argument('--max-frames', type=int, default=240)
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = AnmOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    if a.cmd == 'retail':
        return 1 if cmd_retail(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
