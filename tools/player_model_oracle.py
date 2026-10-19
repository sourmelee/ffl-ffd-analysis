#!/usr/bin/env python3
"""player_model_oracle.py — the ORIGINAL party-model selection under emulation, diffed against
``ffd/battle/player_model.py``.

``BattleClass::ReadBtlPlayerModel``, ``GameClass::ReadPlayerJobModel`` and
``GameClass::LoadCharaImage`` run natively (with ``GetJobData``, ``MtxAnmCtrl::SetAnimeData``
and ``SetImageList``) on a synthetic GameClass: the job table, a one-bank ``btlanm_sp``-style
archive, a member record, a controller.  The palette controller, the texture manager, the file
test and ``GetTexture`` are logged stubs.

* ``btlmodel`` / ``menumodel`` — the key returned, every call, the controller afterwards;
* ``charaimage`` — ``LoadCharaImage(slot, model, palette, menu)``.

No game data: every table is synthetic.

    python tools/player_model_oracle.py diff [--n N] [--family F]
    python tools/player_model_oracle.py export-vectors [--out FILE]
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
from chip_oracle import _cstr, _vsprintf  # noqa: E402
from ffd.battle import player_model as PM  # noqa: E402
from ffd.effects import anime as A  # noqa: E402
from anm_oracle import _rel_ctrl, rand_record  # noqa: E402

SYM = {
    'btl': '_ZN11BattleClass18ReadBtlPlayerModelE13MEMBER_STATUSR10MtxAnmCtrliibbi',
    'menu': '_ZN9GameClass18ReadPlayerJobModelER13MEMBER_STATUSR10MtxAnmCtrliibbib',
    'chara': '_ZN9GameClass14LoadCharaImageEiiib',
}
NATIVE = tuple(SYM.values()) + ('_ZN9GameClass10GetJobDataEi', '_ZN10MtxAnmCtrl12SetAnimeDataEPci',
                                '_ZN10MtxAnmCtrl12SetImageListEiP10MtxTexture')
PC = '_ZN16PaletteCtrlClass'
STUBS = {PC + '17ResetPaletteEventEi': 'ResetPaletteEvent', PC + '12DisposeImageEi': 'DisposeImage',
         PC + '23ReadResourceImageForICPEPKci': 'ReadResourceImageForICP',
         '_ZN17MtxTextureManager3GetEi': 'TextureManager::Get', '_Z10GetTexturei': 'GetTexture',
         '_ZN9GameClass11isFileExistEPKc': 'isFileExist'}
GC_JOBS, GC_ANM, GC_PAL, GC_TEXMAN = 0x4ddd0, 0x4dea0, 0x180, 0x173f8
SCALE_CELL = 0x188

if HAVE_DEPS:
    from arm_harness import ArmHarness  # noqa: E402

    class ModelOracle(ArmHarness):
        def __init__(self, so_path=DEFAULT_SO):
            super().__init__(so_path, native=NATIVE, null_guard=True)
            self.arg_count = 8

        def is_native(self, name):
            return name in self.native
else:                                                   # pragma: no cover
    ModelOracle = None


def install(o, case):
    o.clear_heap()
    o.null_hits.clear()
    o.retval = {}
    st = case['state']
    o.log = []
    gc = o.alloc(0x50000)
    cell = o.alloc(0x200)
    o.set_applet(gc, cell)
    o.w64(cell + SCALE_CELL, int(st.get('scale', '3f8000003f800000'), 16))
    jobs = bytes.fromhex(st['jobs'])
    jp = o.alloc(len(jobs) + 16)
    o.write(jp, jobs)
    o.w64(gc + GC_JOBS, jp)
    arc = bytes.fromhex(st['arc'])
    ap = o.alloc(len(arc) + 16)
    o.write(ap, arc)
    o.w64(gc + GC_ANM, ap)
    o.arc = ap
    tex = o.alloc(0x80)
    o.w32(tex + 4, 7 if st.get('loaded', 1) else 0)
    o.tex = tex
    exists = st.get('exists', 1)

    def log(name):
        def f(a):
            if name in ('ResetPaletteEvent', 'DisposeImage', 'TextureManager::Get'):
                o.log.append([name, o.s32(a[1])])
            elif name == 'GetTexture':
                o.log.append([name, o.s32(a[0])])
            elif name == 'isFileExist':
                o.log.append([name, _cstr(o, a[1])])
                return int(exists)
            else:
                o.log.append([name, _cstr(o, a[1]), o.s32(a[2])])
            return tex if name in ('TextureManager::Get', 'GetTexture') else 0
        return f
    for sym, name in STUBS.items():
        o.retval[sym] = log(name)

    def vsprintf_chk(a):
        o.write(a[0], _vsprintf(o, a[3], a[4]).encode() + b'\0')
        return 0
    o.retval['__vsprintf_chk'] = vsprintf_chk

    def malloc(a):
        n = o.s32(a[0])
        o.log.append(['_MALLOC', n])
        return o.alloc(max(16, n + 16))
    o.retval['_Z7_MALLOCi'] = malloc
    o.retval['_Z5_FREEPv'] = lambda a: (o.log.append(['_FREE']), 0)[1]
    return gc


def _ctrl(o, st):
    c = o.alloc(A.CTRL_SIZE + 16)
    o.write(c, bytes.fromhex(st['ctrl']))
    if st.get('list') is None:
        o.w64(c + A.C_TEX, 0)
    else:
        lst = o.alloc(8 * 4 + 16)
        o.write(lst, bytes(32))
        o.w64(c + A.C_TEX, lst)
    return c


def _ctrl_out(o, c):
    b = bytearray(o.read(c, A.CTRL_SIZE))
    lst = struct.unpack_from('<Q', b, A.C_TEX)[0]
    first = None
    if lst:
        v = o.r64(lst)
        first = 'tex' if v == o.tex else ('null' if v == 0 else 'other')
    return _rel_ctrl(b, o.arc), first


def arm_case(o, case):
    gc = install(o, case)
    fam, a, st = case['case'], case['args'], case['state']
    if fam == 'charaimage':
        r = o.call(SYM['chara'], gc, a['slot'], a['model'], a['pal'], int(a['menu']))
        return {'ret': r & 1, 'calls': o.log, 'null': len(o.null_hits)}
    member = bytes.fromhex(st['member'])
    mp = o.alloc(0x4d0)
    o.write(mp, member.ljust(0x4c4, b'\0'))
    c = _ctrl(o, st)
    if fam == 'btlmodel':
        bt = o.alloc(0x100)
        r = o.call(SYM['btl'], bt, mp, c, a['slot'], a['prev'] & 0xffffffff, int(a['ko_own']),
                   int(a['job']), a['flags'] & 0xffffffff)
    else:
        sp = STACK + STACK_SZ - 0x1000
        o.w64(sp, int(a['menu']))
        r = o.call(SYM['menu'], gc, mp, c, a['slot'], a['prev'] & 0xffffffff, int(a['ko_own']),
                   int(a['job']), a['flags'] & 0xffffffff)
    ctrl, first = _ctrl_out(o, c)
    return {'ret': o.s32(r), 'calls': o.log, 'ctrl': ctrl, 'list0': first,
            'null': len(o.null_hits)}


def model_case(case):
    return PM.model_vector(case) | {'null': 0}


# ------------------------------------------------------------------ generators ---
def _archive(r, n):
    """A one-bank archive: u32 bank count, bank offset 8; bank 0 = count + entry offsets +
    records (synthetic ``btlanm_sp`` records)."""
    recs = [rand_record(r) for _ in range(n)]
    head = 4 + 4 * n
    offs, body = [], b''
    for x in recs:
        offs.append(head + len(body))
        body += x + bytes((-len(x)) % 4)
    bank = struct.pack('<I', n) + b''.join(struct.pack('<i', v) for v in offs) + body
    return struct.pack('<II', 1, 8) + bank


def _jobs(r, n=4):
    b = bytearray(r.getrandbits(8) for _ in range(PM.JOB_SIZE * n))
    for j in range(n):
        for v in range(3):
            b[j * PM.JOB_SIZE + 0x11 + v] = r.choice((0, 30, 31, 45, 49))
            b[j * PM.JOB_SIZE + 0x14 + v] = r.choice((1, 1, 0, 2, 5))
    return bytes(b)


def _member(r, n_jobs=4, n_recs=6):
    m = bytearray(r.getrandbits(8) for _ in range(0xc0))
    m[PM.M_VARIANT] = r.randrange(3)
    m[PM.M_JOB] = r.randrange(n_jobs)
    m[PM.M_OVR] = r.choice((0, 0, 0, 1))
    for o in (PM.M_OVR_MODEL, PM.M_MODEL):
        struct.pack_into('<h', m, o, r.choice((13, 14, 20, 2, 4, -1, 300)))
    for o in (PM.M_OVR_PAL, PM.M_PAL, PM.M_JOB_PAL):
        m[o] = r.choice((0, 0, 1, 2, 7))
    for o in (PM.M_OVR_REC, PM.M_REC):
        m[o] = r.choice((0, 1, 4, 9, r.randrange(n_recs), n_recs + 2))
    return bytes(m)


def _ctrl_state(r):
    c = bytearray(r.getrandbits(8) for _ in range(A.CTRL_SIZE))
    c[A.C_MODE] = r.choice((0, 0, 1, 2))
    for off in (0xa0, 0xb8, 0xc0, 0xc8, 0xd0, 0xd8, 0xe0):    # no record bound yet
        struct.pack_into('<Q', c, off, 0)
    struct.pack_into('<i', c, 0xb0, r.choice((0, 1, 2)))
    return c.hex(), (None if r.random() < 0.4 else 'list')


def _model_case(r, fam):
    n_recs = r.choice((3, 6, 10))
    st = {'jobs': _jobs(r).hex(), 'arc': _archive(r, n_recs).hex(),
          'member': _member(r, 4, n_recs).hex(),
          'loaded': int(r.random() < 0.85), 'exists': int(r.random() < 0.8),
          'scale': f'{r.getrandbits(64):016x}'}
    st['ctrl'], st['list'] = _ctrl_state(r)
    member = bytes.fromhex(st['member'])
    flags = r.choice((0, 0, 0x10, 0x20, 0x80, 0x80, 0x30, 0x81, r.getrandbits(16)))
    a = {'slot': r.choice((14, 15, 20, 3)), 'ko_own': r.random() < 0.7, 'job': r.random() < 0.8,
         'flags': flags}
    if fam == 'menumodel':
        a['menu'] = r.random() < 0.5
        mdl, pal, rec = PM.choose_menu(member, bytes.fromhex(st['jobs']), flags, a['ko_own'],
                                       a['job'], a['menu'])
    else:
        mdl, pal, rec = PM.choose_battle(member, bytes.fromhex(st['jobs']), flags, a['ko_own'],
                                         a['job'])
        if not 0 <= rec < n_recs:                     # battle loads the record unchecked
            st['loaded'] = 0
    a['prev'] = PM.key_of(mdl, pal, rec) if r.random() < 0.2 else r.choice((0, -1, 0x01000002))
    return {'case': fam, 'args': a, 'state': st}


def gen_btlmodel(r):
    return _model_case(r, 'btlmodel')


def gen_menumodel(r):
    return _model_case(r, 'menumodel')


def gen_charaimage(r):
    st = {'jobs': _jobs(r).hex(), 'arc': _archive(r, 1).hex(),
          'loaded': int(r.random() < 0.8), 'exists': int(r.random() < 0.7)}
    return {'case': 'charaimage', 'args': {'slot': r.choice((14, 15, 3, 40)),
                                           'model': r.choice((13, 30, 49, 2, 4, 0)),
                                           'pal': r.choice((0, 1, 2, 7)), 'menu': r.random() < 0.4},
            'state': st}


GEN = {'btlmodel': gen_btlmodel, 'menumodel': gen_menumodel, 'charaimage': gen_charaimage}
EXPORT_N = {'btlmodel': 120, 'menumodel': 120, 'charaimage': 40}


def run(o, case):
    return arm_case(o, case), model_case(case)


def cmd_diff(o, a):
    fams = a.family.split(',') if a.family else list(PM.FAMILIES)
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
                    keys = [k for k in set(got) | set(exp) if got.get(k) != exp.get(k)]
                    first = (case['args'], {k: (str(got.get(k))[:600], str(exp.get(k))[:600])
                                            for k in keys})
        total += bad
        print(f'{fam:10s} {a.n - bad:5d}/{a.n} match', flush=True)
        if first:
            print('   first:', str(first)[:3000])
    return total


def cmd_export(o, a):
    with open(a.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': PM.SCHEMA,
           'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android party-model selection '
                    '(libjniproxy.so arm64 under Unicorn, tools/player_model_oracle.py). No game '
                    'data. Replay: tests/test_anm_playback.py.',
           'so_sha256': sha, 'seed': a.seed, 'vectors': []}
    for fam in PM.FAMILIES:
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
                                                 'player_model_vectors.json'))
    a = ap.parse_args(argv)
    if not HAVE_DEPS:
        raise SystemExit('needs unicorn + pyelftools')
    o = ModelOracle(a.so)
    if a.cmd == 'diff':
        return 1 if cmd_diff(o, a) else 0
    cmd_export(o, a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
