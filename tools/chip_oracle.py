#!/usr/bin/env python3
"""chip_oracle.py — the ORIGINAL map-chip routines under emulation, diffed against
``ffd/field/chips.py``.

Every family runs the user's own ``libjniproxy.so`` (arm64) under Unicorn on a synthetic
FieldClass: map size, layers (tile words, flag planes, wrap flags), the clear chip, the field
frame counter, the two sheet slots, 2 × 256 chip records, ``field_constant.dat`` (random
bytes) and the effect table ``s_AttributeEffectToFlags`` (overwritten with a synthetic one).

* ``loadattr`` — ``LoadChipAttribute(capk, slot, mc)`` on a synthetic ``capk.dat``: the slot's
  256 records (compared as the non-zero ones) and its trailer info;
* ``loadimg`` — ``LoadChipImage(slot, mc, variant)``: the slot words, the debug prints, the
  file test and the texture load (``isFileExist`` answered by the case);
* ``lookup`` — one of ``GetUseChipImageCount``, ``GetChipIDOfPosition``, ``ChipIDToImageID``,
  ``ChipIDToInnerChipID``, ``GetChipAttributeInfoOfPosition`` / ``OfChipID`` / ``Info`` /
  ``Infos``, ``GetChipImageAttributeInfo``, ``GetFloorAttributeOfPosition`` / ``OfChara``,
  ``GetFieldAttributeOfPosition``, ``GetLayerOfPosition``, ``GetCurrentChipAnime`` (record /
  chip / position), the ``IsCurrentChipAnime*`` and ``IsCurrentChipPaletteAnime*`` tests,
  ``GetClearChipID``, ``GetUpdateChipIDOfPosition``, ``GetUpdateChipID`` — the return value
  compared (record pointers as slot / index);
* ``minimap`` — ``CreateMiniMapImage``: the RGBA texture handed to ``SetImage2D`` and the
  wrap modes;
* ``edges`` (diff only; exported with ``lookup``) — every position routine with exactly one of
  layer / x / y just outside a map ≥ 2 × 2 whose cells are all non-zero.

No game data: the vectors are synthetic. ``retail`` reads the user's ``capk.dat`` and only
reports differences.

    python tools/chip_oracle.py diff [--n N] [--family F]
    python tools/chip_oracle.py export-vectors [--out FILE]
    python tools/chip_oracle.py retail --capk CAPK      # every retail chip record, natively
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

from arm_harness import DEFAULT_SO, HAVE_DEPS  # noqa: E402
from ffd.field import chips as C  # noqa: E402
from ffd.field.chip_vectors import (FAMILIES, LOOKUPS, SCHEMA, _sparse, model_case,  # noqa: E402
                                    world_json, world_of)

FN = '_ZN10FieldClass'
SYM = {
    'LoadChipAttribute': FN + '17LoadChipAttributeEPcii',
    'LoadChipImage': FN + '13LoadChipImageEiii',
    'GetUseChipImageCount': FN + '20GetUseChipImageCountEv',
    'GetChipIDOfPosition': FN + '19GetChipIDOfPositionEiii',
    'ChipIDToImageID': FN + '15ChipIDToImageIDEi',
    'ChipIDToInnerChipID': FN + '19ChipIDToInnerChipIDEi',
    'GetChipAttributeInfoOfPosition': FN + '30GetChipAttributeInfoOfPositionEiii',
    'GetChipAttributeInfoOfChipID': FN + '28GetChipAttributeInfoOfChipIDEi',
    'GetChipAttributeInfo': FN + '20GetChipAttributeInfoEii',
    'GetChipAttributeInfos': FN + '21GetChipAttributeInfosEi',
    'GetChipImageAttributeInfo': FN + '25GetChipImageAttributeInfoEi',
    'GetFloorAttributeOfPosition': FN + '27GetFloorAttributeOfPositionEiii',
    'GetFloorAttributeOfChara': FN + '24GetFloorAttributeOfCharaEPi',
    'GetFieldAttributeOfPosition': FN + '27GetFieldAttributeOfPositionEiii',
    'GetLayerOfPosition': FN + '18GetLayerOfPositionEiii',
    'GetCurrentChipAnime': FN + '19GetCurrentChipAnimeEPi',
    'GetCurrentChipAnimeOfChipID': FN + '27GetCurrentChipAnimeOfChipIDEi',
    'GetCurrentChipAnimeOfPosition': FN + '29GetCurrentChipAnimeOfPositionEiii',
    'IsCurrentChipAnime': FN + '18IsCurrentChipAnimeEPi',
    'IsCurrentChipAnimeOfChipID': FN + '26IsCurrentChipAnimeOfChipIDEi',
    'IsCurrentChipAnimeOfPosition': FN + '28IsCurrentChipAnimeOfPositionEiii',
    'IsCurrentChipPaletteAnime': FN + '25IsCurrentChipPaletteAnimeEPi',
    'IsCurrentChipPaletteAnimeOfChipID': FN + '33IsCurrentChipPaletteAnimeOfChipIDEi',
    'IsCurrentChipPaletteAnimeOfPosition': FN + '35IsCurrentChipPaletteAnimeOfPositionEiii',
    'GetClearChipID': FN + '14GetClearChipIDEv',
    'GetUpdateChipIDOfPosition': FN + '25GetUpdateChipIDOfPositionEiii',
    'GetUpdateChipID': FN + '15GetUpdateChipIDEiiiii',
    'CreateMiniMapImage': FN + '18CreateMiniMapImageEv',
}
NATIVE = tuple(SYM.values()) + ('_Z13GetBuffToWordPci', '_Z13GetBuffToLongPci',
                                '_ZN11BattleClass13GetBuffToInt3EPci', '_Z8MATH_MAXii',
                                '_Z8MATH_MINii')
EFFECT_SYM = FN + '24s_AttributeEffectToFlagsE'
N_EFFECTS = 32
SPRINTF = '_ZN9GameClass8_sprintfEPKcz'
HOOKS = {SPRINTF: 'print', '_ZN9GameClass11isFileExistEPKc': 'isFileExist',
         '_ZN10MtxTexture22LoadTextureFromICPFileEPKcP14MtxFileManager': 'LoadTextureFromICPFile',
         '_ZN10MtxTexture20SetInterpolateFilterENS_18INTERPOLATE_FILTERES0_': 'SetInterpolateFilter',
         '_ZN9GameClass19SetDbgTextureFilterEP10MtxTexture': 'SetDbgTextureFilter',
         '_ZN10MtxTexture7ReleaseEv': 'Release', '_ZN10MtxTexture10InitializeEv': 'Initialize',
         '_ZN10MtxTexture13CreateTextureEii': 'CreateTexture',
         '_ZN10MtxTexture11SetWrapModeENS_9WRAP_MODEES0_': 'SetWrapMode',
         '_ZN10MtxTexture10SetImage2DEPciiiiiiii': 'SetImage2D'}

RET = {'GetChipIDOfPosition': 'u16', 'ChipIDToInnerChipID': 'u8', 'GetUseChipImageCount': 'u8',
       'GetChipAttributeInfoOfPosition': 'rec', 'GetChipAttributeInfoOfChipID': 'rec',
       'GetChipAttributeInfo': 'rec', 'GetChipAttributeInfos': 'tab',
       'GetChipImageAttributeInfo': 'tinfo', 'IsCurrentChipAnime': 'bool',
       'IsCurrentChipAnimeOfChipID': 'bool', 'IsCurrentChipAnimeOfPosition': 'bool',
       'IsCurrentChipPaletteAnime': 'bool', 'IsCurrentChipPaletteAnimeOfChipID': 'bool',
       'IsCurrentChipPaletteAnimeOfPosition': 'bool'}

if HAVE_DEPS:
    import field_oracle as FO  # noqa: E402

    class ChipOracle(FO.FieldOracle):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path)
            self.native = NATIVE
            self.arg_count = 8
else:                                                   # pragma: no cover
    ChipOracle = None


# ------------------------------------------------------------------ harness side ---
def _cstr(o, a, n=128):
    b = o.read(a, n)
    return b.split(b'\0', 1)[0].decode('latin-1')


def _vsprintf(o, fmt_addr, va):
    """__vsprintf_chk's formatting of %d / %s with an AArch64 va_list."""
    stack, gr_top = o.r64(va), o.r64(va + 8)
    gr_offs = o.r32(va + 0x18, True)

    def nxt():
        nonlocal stack, gr_offs
        if gr_offs < 0:
            v = o.r64(gr_top + gr_offs)
            gr_offs += 8
        else:
            v = o.r64(stack)
            stack += 8
        return v
    fmt, out, k = _cstr(o, fmt_addr), '', 0
    while k < len(fmt):
        ch = fmt[k]
        if ch == '%' and k + 1 < len(fmt):
            t = fmt[k + 1]
            if t == 'd':
                out += str(o.s32(nxt()))
            elif t == 's':
                out += _cstr(o, nxt())
            else:
                out += '%' + t
            k += 2
        else:
            out += ch
            k += 1
    return out


def install(o, w: C.ChipWorld):
    o.setup()
    F, A = o.F, o.A
    o.w32(F + C.FC_W, w.w); o.w32(F + C.FC_H, w.h)
    o.w32(F + C.FC_LAYERS_N, len(w.layers)); o.w32(F + C.FC_CLEAR, w.clear)
    o.w32(F + C.FC_FRAME, w.frame)
    for s in range(2):
        for k in range(4):
            o.w32(F + C.FC_SLOTS + 16 * s + 4 * k, w.slots[s][k])
            o.w32(F + C.FC_TINFO + 16 * s + 4 * k, w.tinfo[s][k])
    lt = o.alloc(0x28 * max(1, len(w.layers)))
    o.w64(F + 0xdc40, lt)
    for k, L in enumerate(w.layers):
        a = lt + 0x28 * k
        for j, v in enumerate((L.tiles, L.plane1, L.plane, L.wrap_x, L.wrap_y)):
            o.w8(a + j, int(v))
        if L.tile is not None:
            p = o.alloc(max(2, 2 * len(L.tile)))
            o.write(p, struct.pack(f'<{len(L.tile)}H', *L.tile)); o.w64(a + 0x10, p)
        if L.flags_plane is not None:
            p = o.alloc(max(1, len(L.flags_plane)))
            o.write(p, bytes(L.flags_plane)); o.w64(a + 0x20, p)
    top = o.alloc(16)
    o.w64(F + 0xdaf0, top)
    o.recs, o.tabs = {}, {}
    for s in range(2):
        arr = o.alloc(256 * 8)
        o.w64(top + 8 * s, arr)
        o.tabs[arr] = s
        for i in range(256):
            r = o.alloc(0x30)
            o.write(r, struct.pack('<11i', *[C._s32(v) for v in w.records[s][i]]))
            o.w64(arr + 8 * i, r)
            o.recs[r] = (s, i)
    ca = o.alloc(max(16, len(w.const)))
    o.write(ca, w.const)
    o.w64(A + 0x44c90, ca); o.w64(F + 0xfbc0, ca)
    for k, v in enumerate(w.effects):
        o.w32(o.syms[EFFECT_SYM] + 4 * k, v)

    def vsprintf_chk(a):                        # (buf, flag, size, fmt, va_list)
        o.write(a[0], _vsprintf(o, a[3], a[4]).encode() + b'\0')
        return 0
    o.retval['__vsprintf_chk'] = vsprintf_chk
    o.retval['_Z7_MALLOCi'] = lambda a: o.alloc(max(16, a[0] & 0xffffffff), 16)


def hooks(o):
    out = []
    strs = getattr(o, 'strs', {})
    for k, (n, a) in enumerate(o.calls):
        h = HOOKS.get(n)
        if h is None:
            continue
        if h == 'print':                        # GameClass::_sprintf(this, fmt, ...)
            fmt = _cstr(o, a[1])
            out.append(['print', fmt % tuple(o.s32(x) for x in a[2:2 + fmt.count('%')])])
        elif h == 'isFileExist':
            out.append([h, strs.get(k, _cstr(o, a[1]))])
        elif h == 'LoadTextureFromICPFile':
            out.append([h, o.texidx.get(a[0], -1), _cstr(o, a[1])])
        elif h in ('SetInterpolateFilter', 'SetWrapMode'):
            out.append([h, a[1] & 0xffffffff, a[2] & 0xffffffff])
        elif h == 'CreateTexture':
            out.append([h, o.s32(a[1]), o.s32(a[2])])
        elif h == 'SetImage2D':
            out.append([h] + [o.s32(x) for x in a[2:8]])
        else:
            out.append([h])
    return out


def _textures(o, sizes=None):
    o.texidx = {}
    texs = {}

    def get(a):
        i = o.s32(a[0])
        if i not in texs:
            t = o.alloc(0x100)
            tw, th = (sizes or {}).get(i, (0, 0))
            o.w32(t + 4, 1); o.w32(t + 0x40, tw); o.w32(t + 0x44, th)
            texs[i] = t
            o.texidx[t] = i
        return texs[i]
    o.retval['_Z10GetTexturei'] = get
    o.retval['_Z14GetFileManagerv'] = lambda a: 0x20f00000


# ------------------------------------------------------------------ families ---
def _ret(kind, v, o=None):
    if kind == 'u16':
        return v & 0xffff
    if kind == 'u8':
        return v & 0xff
    if kind == 'bool':
        return v & 1
    if kind == 'rec':
        return list(o.recs.get(v, (-1, -1))) if o else v
    if kind == 'tab':
        return o.tabs.get(v, -1) if o else v
    if kind == 'tinfo':
        return (v - o.F) if o else v
    return o.s32(v) if o else v


def arm_case(o, case):
    w = world_of(case['state'])
    install(o, w)
    o.strs = {}
    _textures(o, {0x6e: tuple(case['args'].get('tex', (0, 0)))})
    F = o.F
    fam, a = case['case'], case['args']
    if fam == 'loadattr':
        buf = bytes.fromhex(a['capk'])
        p = o.alloc(len(buf) + 16); o.write(p, buf)
        o.call(SYM['LoadChipAttribute'], F, p, a['slot'], a['mc'])
        top = o.r64(F + 0xdaf0)
        arr = o.r64(top + 8 * a['slot'])
        recs = _sparse(list(struct.unpack('<11i', o.read(o.r64(arr + 8 * i), 0x2c)))
                       for i in range(256))
        tinfo = [o.r32(F + C.FC_TINFO + 16 * a['slot'] + 4 * k, True) for k in range(4)]
        return {'records': recs, 'tinfo': tinfo, 'hooks': hooks(o), 'null': len(o.null_hits)}
    if fam == 'loadimg':
        def exists(x):
            o.strs[len(o.calls) - 1] = _cstr(o, x[1])      # the buffer is reused afterwards
            return int(a['exists'])
        o.strs = {}
        o.retval['_ZN9GameClass11isFileExistEPKc'] = exists
        o.call(SYM['LoadChipImage'], F, a['slot'], a['mc'], a['variant'])
        slots = [[o.r32(F + C.FC_SLOTS + 16 * s + 4 * k, True) for k in range(4)] for s in range(2)]
        return {'slots': slots, 'hooks': hooks(o), 'null': len(o.null_hits)}
    if fam == 'minimap':
        img = {}

        def set_image(x):
            img['px'] = o.read(x[1], 4 * o.s32(x[4]) * o.s32(x[5])).hex()
            return 0
        o.retval['_ZN10MtxTexture10SetImage2DEPciiiiiiii'] = set_image
        o.retval['_Z5_FREEPv'] = 0
        r = o.call(SYM['CreateMiniMapImage'], F)
        return {'ret': o.s32(r), 'px': img.get('px'), 'hooks': hooks(o), 'null': len(o.null_hits)}
    name = a['fn']
    args = []
    for k in LOOKUPS[name]:
        if k == 'r':
            s, i = a['rec']
            arr = o.r64(o.r64(F + 0xdaf0) + 8 * s)
            args.append(o.r64(arr + 8 * i))
        elif k == 'h':
            ch = o.alloc(0x100)
            o.w32(ch + 8, a['l']); o.w32(ch + 0xc, a['x']); o.w32(ch + 0x10, a['y'])
            args.append(ch)
        else:
            args.append(a[{'l': 'l', 'x': 'x', 'y': 'y', 'c': 'c', 's': 's', 'i': 'i', 'p': 'px',
                           'q': 'py'}[k]])
    this = 0 if name in ('IsCurrentChipAnime', 'IsCurrentChipPaletteAnime') else F
    r = o.call(SYM[name], this, *args)
    return {'ret': _ret(RET.get(name, 'int'), r, o), 'null': len(o.null_hits)}


# ------------------------------------------------------------------ generators ---
def rand_record(r, s, i):
    return [r.choice(((s << 8) + i, (s << 8) + i, (s << 8) + i, r.randrange(0x200))),
            r.getrandbits(8),
            r.choice((0, 0, 1, 0x20, 0x100, 0x500, 0x40, 2, 4, 8, 0x800, 0x10, r.getrandbits(23))),
            r.choice((0, 0, 1)), r.choice((0, 1, 1, 2, 3)), r.choice((3, 3, 0, 1, 2, 4, 15)),
            r.randrange(8), r.choice((0, 1, 8, 12, 15, 18, 63)), r.choice((0, 15, 3)),
            r.randrange(6), r.choice((0, 0, 1))]


def rand_world(r, n_layers=None):
    """A small map: its cells use a palette of a dozen chip ids, and only those (and the clear
    chip) have non-zero records — the rest stay zero, as an unloaded slot does."""
    W, H = r.choice((1, 2, 3, 4, 5, 8)), r.choice((1, 2, 3, 4, 6))
    n = n_layers if n_layers is not None else r.choice((0, 1, 1, 2, 2, 3, 4))
    hb = r.choice((0, 1))
    pal = sorted({0} | {r.choice((r.randrange(16), r.randrange(256), 0x100 + r.randrange(16),
                                  0x100 + r.randrange(256))) & (0x1ff if hb else 0xff)
                        for _ in range(r.choice((1, 4, 8, 12)))})
    layers = []
    for _ in range(n):
        tiles = r.random() < 0.85
        plane = r.random() < 0.5
        tile = [r.choice(pal) for _ in range(W * H)] if tiles or r.random() < 0.3 else None
        fp = [r.choice((0, 0, 0, r.randrange(19), r.randrange(N_EFFECTS))) for _ in range(W * H)] \
            if plane or r.random() < 0.3 else None
        if tiles and tile is None:
            tile = [0] * (W * H)
        if plane and fp is None:
            fp = [0] * (W * H)
        layers.append(C.Layer(tiles, r.random() < 0.2, plane, r.random() < 0.4, r.random() < 0.4,
                              tile, fp))
    clear = r.choice((0, 0, r.choice(pal), r.randrange(256), 0x100 + r.randrange(256)))
    records = [[[0] * 11 for _ in range(256)] for _ in range(2)]
    for c in set(pal) | {clear}:
        if r.random() < 0.95:
            records[c >> 8][c & 0xff] = rand_record(r, c >> 8, c & 0xff)
    const = bytes(r.choice((0, 1, 2, 3, 4, 8, r.getrandbits(8))) for _ in range(0x100))
    effects = [r.choice((0, 0, 1, 2, 4, 8, 0x10, 0x20, 0x40, 0x100, 0x200, 0x400, 0x800, 0x500,
                         r.getrandbits(16))) for _ in range(N_EFFECTS)]
    slots = [[r.choice((-1, 0, 12, 40)), r.choice((0, 1, 2)), r.getrandbits(8), r.choice((0, 0, 1))]
             for _ in range(2)]
    tinfo = [[r.getrandbits(8) for _ in range(4)] for _ in range(2)]
    frame = r.choice((0, r.randrange(1000), r.randrange(1 << 20), -r.randrange(1000), 7, 15))
    w = C.ChipWorld(W, H, layers, clear, frame, slots, records, tinfo, effects, const)
    w.pal = pal
    return w


def _pos(r, w):
    """Half inside the map and a layer; half with exactly one of layer / x / y just outside."""
    n = len(w.layers)
    p = {'l': r.randrange(n) if n else 0, 'x': r.randrange(w.w), 'y': r.randrange(w.h)}
    if r.random() < 0.5:
        k = r.choice('lxy')
        p[k] = r.choice({'l': (-1, n, n + 1, -2), 'x': (-1, w.w, w.w + 1, -2),
                         'y': (-1, w.h, w.h + 1, -2)}[k])
    return p


def _chip(r, w):
    return r.choice((0, r.choice(w.pal), r.choice(w.pal), r.randrange(256),
                     0x100 + r.randrange(256)))


EDGES = ('x=W', 'x=-1', 'y=H', 'y=-1', 'l=n', 'l=-1')


def gen_lookup(r, fn=None, edge=None):
    """One lookup; with *edge* a position routine gets a map ≥ 2×2 whose cells are all non-zero
    and exactly that coordinate just outside (x = W would read the next row's first cell)."""
    w = rand_world(r)
    fn = fn or r.choice(list(LOOKUPS))
    a = {'fn': fn}
    kinds = LOOKUPS[fn]
    if edge:
        while w.w < 2 or w.h < 2 or not w.layers:
            w = rand_world(r)
        nz = [c for c in w.pal if c] or [1]
        for L in w.layers:
            L.tiles, L.tile = True, [r.choice(nz) for _ in range(w.w * w.h)]
            if L.plane and r.random() < 0.5:
                L.flags_plane = [0] * (w.w * w.h)
        for c in nz:
            if not any(w.records[c >> 8][c & 0xff]):
                w.records[c >> 8][c & 0xff] = rand_record(r, c >> 8, c & 0xff)
        p = {'l': r.randrange(len(w.layers)), 'x': r.randrange(w.w), 'y': r.randrange(w.h - 1)}
        k, v = edge.split('=')
        p[k] = {'W': w.w, 'H': w.h, 'n': len(w.layers)}.get(v, -1)
        a.update(p)
    elif 'l' in kinds or 'h' in kinds:
        a.update(_pos(r, w))
    if 'c' in kinds:
        a['c'] = _chip(r, w)
    if 'r' in kinds:
        c = _chip(r, w)
        a['rec'] = [c >> 8 & 1, c & 0xff]
    if 's' in kinds:
        a['s'] = r.choice((0, 1))
    if 'i' in kinds:
        a['i'] = r.randrange(256)
    if 'p' in kinds:
        a['px'] = r.choice((0, 31, 32, -1, -32, -33, r.randrange(-300, 300)))
        a['py'] = r.choice((0, 31, 32, -1, -32, -33, r.randrange(-300, 300)))
        a['x'] = r.choice((0, r.randrange(max(1, w.w)), r.randrange(max(1, w.w)), w.w - 1, -1,
                           w.w + 2))
        a['y'] = r.choice((0, r.randrange(max(1, w.h)), r.randrange(max(1, w.h)), w.h - 1, -1,
                           w.h + 2))
        if r.random() < 0.5:                    # the wrapping layers
            L = w.layers[a['l']] if 0 <= a['l'] < len(w.layers) else None
            if L is not None:
                L.wrap_x, L.wrap_y = r.random() < 0.7, r.random() < 0.7
    return {'case': 'lookup', 'args': a, 'state': world_json(w)}


def rand_capk(r):
    """A synthetic capk.dat; one section (the one loaded) gets a real record count, the others
    stay short."""
    n_sec = r.choice((1, 2, 3, 5))
    target = r.randrange(n_sec)
    secs = []
    for k in range(n_sec):
        cnt = r.choice((0, 1, 3, 16, 255, 256, r.randrange(257))) if k == target else r.randrange(3)
        recs = b''.join(struct.pack('>I', r.getrandbits(32)) + r.getrandbits(24).to_bytes(3, 'big')
                        for _ in range(cnt))
        secs.append(struct.pack('>H', cnt) + recs + bytes([r.getrandbits(8), r.getrandbits(8)]))
    toc = 4 * (n_sec + 2)
    offs, body = [], b''
    for s in secs:
        offs.append(toc + len(body)); body += s
    head = struct.pack('<I', n_sec) + b''.join(struct.pack('<I', x) for x in offs)
    head += struct.pack('<I', toc + len(body))
    return head + body, target


def gen_loadattr(r):
    w = rand_world(r)
    slot = r.choice((0, 1))
    for i in r.sample(range(256), 8):             # records the load must leave alone (or overwrite)
        w.records[slot][i] = rand_record(r, slot, i)
    buf, mc = rand_capk(r)
    return {'case': 'loadattr', 'args': {'capk': buf.hex(), 'slot': slot, 'mc': mc},
            'state': world_json(w)}


def gen_loadimg(r):
    w = rand_world(r)
    slot = r.choice((0, 1))
    mc = r.choice((-1, 0, 7, 12, 63, w.slots[slot][0]))
    var = r.choice((0, 1, 2, w.slots[slot][1]))
    return {'case': 'loadimg', 'args': {'slot': slot, 'mc': mc, 'variant': var,
                                        'exists': r.choice((0, 1, 1))}, 'state': world_json(w)}


def gen_minimap(r):
    w = rand_world(r, r.choice((0, 1, 1, 2, 4)))
    if w.layers and r.random() < 0.8:
        w.layers[0].tiles = True
        if w.layers[0].tile is None:
            w.layers[0].tile = [0] * (w.w * w.h)
    const = bytearray(w.const)
    n = r.choice((1, 3, 6, 8))
    const[C.CONST_MINI_N] = n
    for k in range(16):                         # every class a record can name stays < n
        const[C.CONST_MINI_CLASS + k] = r.randrange(n)
    w.const = bytes(const)
    tex = (r.choice((w.w, 8, 16, 1)), r.choice((w.h, 8, 16, 1)))
    return {'case': 'minimap', 'args': {'tex': list(tex)}, 'state': world_json(w)}


GEN = {'loadattr': gen_loadattr, 'loadimg': gen_loadimg, 'lookup': gen_lookup,
       'minimap': gen_minimap}
EXPORT_N = {'loadattr': 40, 'loadimg': 60, 'lookup': 40 * len(LOOKUPS), 'minimap': 60}


def run(o, case):
    got = arm_case(o, case)
    exp = model_case(case)
    return got, exp


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(FAMILIES) + ['edges']
    bad_total = 0
    for fam in fams:
        r = random.Random(f'{a.seed}:{fam}')
        if fam == 'edges':
            pos = [fn for fn, k in LOOKUPS.items() if k in ('lxy', 'h')]
            gen = lambda r: gen_lookup(r, r.choice(pos), r.choice(EDGES))  # noqa: E731
        else:
            gen = GEN[fam]
        bad, first = 0, None
        per = {}
        for k in range(a.n):
            case = gen(r)
            got, exp = run(o, case)
            if got != exp:
                bad += 1
                key = case['args'].get('fn', fam)
                per[key] = per.get(key, 0) + 1
                if first is None:
                    shown = {kk: v for kk, v in case['args'].items() if kk != 'capk'}
                    first = (shown,
                             {k2: (got[k2], exp.get(k2)) for k2 in got if got[k2] != exp.get(k2)})
        bad_total += bad
        print(f'{fam:10s} {a.n - bad:5d}/{a.n} match' + (f'  by fn {per}' if per else ''),
              flush=True)
        if first:
            print('   first:', str(first)[:600])
    return bad_total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android map-chip '
                    'routines (libjniproxy.so arm64 under Unicorn, tools/chip_oracle.py). '
                    'No game data. Replay: tests/test_field_chips.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in FAMILIES:
        r = random.Random(f'{a.seed}:{fam}')
        if fam == 'lookup':
            per = EXPORT_N[fam] // len(LOOKUPS)
            cases = [gen_lookup(r, fn) for fn in LOOKUPS for _ in range(per)]
            cases += [gen_lookup(r, fn, e) for fn, k in LOOKUPS.items() if k in ('lxy', 'h')
                      for e in EDGES]
        else:
            cases = [GEN[fam](r) for _ in range(EXPORT_N[fam])]
        for case in cases:
            got, exp = run(o, case)
            if got != exp:
                raise SystemExit(f'model disagrees with ARM on {fam}: {case["args"].get("fn")}')
            case['expect'] = got
            out['vectors'].append(case)
    with open(a.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {a.out}: {len(out['vectors'])} vectors")


def cmd_retail(o, a):
    """Every retail chip record through the original LoadChipAttribute vs the model."""
    capk = open(a.capk, 'rb').read()
    n = struct.unpack_from('<I', capk, 0)[0]
    bad = 0
    r = random.Random(1)
    for mc in range(n):
        w = rand_world(r)
        case = {'case': 'loadattr', 'args': {'capk': capk.hex(), 'slot': mc & 1, 'mc': mc},
                'state': world_json(w)}
        got, exp = run(o, case)
        if got != exp:
            bad += 1
            print('mc', mc, 'differs')
    total = sum(struct.unpack_from('>H', capk, struct.unpack_from('<i', capk, 4 + 4 * k)[0])[0]
                for k in range(n))
    print(f'{n} retail capk sections ({total} chip records): {n - bad} match, {bad} differ')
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
                                                 'field_chips_vectors.json'))
    p = sub.add_parser('retail')
    p.add_argument('--capk', required=True)
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = ChipOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    if a.cmd == 'export-vectors':
        cmd_export(o, a)
        return 0
    return 1 if cmd_retail(o, a) else 0


if __name__ == '__main__':
    sys.exit(main())
