#!/usr/bin/env python3
"""handover_oracle.py — the field side of a battle in the ORIGINAL FFD engine under emulation.

Three routine families, each run natively in the user's own ``libjniproxy.so`` (arm64,
Unicorn) on a synthetic FieldClass / GameClass / BattleClass and diffed against
``ffd/field/handover.py``:

* ``getref``  — ``FieldClass::GetReferenceBattle(target, type, index)`` (script reference
  target 8): every type / index, random bank-0 variables and system-descriptor bytes, the
  result word BC+0x7dec;
* ``encount`` — event op 0x50: ``FieldClass::ScriptEncount`` with GetReferenceIndex,
  GetScriptWorkParams, GetReferenceBattle, InitDropData, InitAppearEnemy,
  ``BattleClass::LoadFormation`` (on a synthetic ``form.bin`` image), the GameClass ROM
  reader and ``createArray2D`` native; ``BufferControl`` stubbed (``Get`` = the image);
* ``pause``   — one frame of ``FieldClass::ModeBattlePause`` in every field mode
  0x40000..0x41000 (+ neighbours) with GetVariable, SetWipe, ModeCheck and SetMapChange
  native; the effect calls (EffectPlay / GetEfcManager / MtxEfcCtrl) stubbed.

The NULL guard is on; no case may dereference NULL.  ``retail`` runs LoadFormation over
every formation of the user's own ``form.bin`` (diff-only, never exported).

    python tools/handover_oracle.py diff [--n N] [--seed S] [--family F]
    python tools/handover_oracle.py export-vectors   # tests/fixtures/field_handover_vectors.json
    python tools/handover_oracle.py retail --form path/to/form.bin
    python tools/handover_oracle.py trailing [--so path/to/libjniproxy.so]  # 23-byte retail op 0x50

Needs ``pip install unicorn pyelftools`` and your own ``libjniproxy.so``.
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

from arm_harness import ArmHarness, DEFAULT_SO  # noqa: E402
from ffd.field import handover as H  # noqa: E402

SCHEMA = 'fforacle.field.handover/1'
FAMILIES = ('getref', 'encount', 'pause')
PROJECT = os.path.dirname(os.path.dirname(HERE))
RETAIL_FORM = os.path.join(PROJECT, 'Android', 'proper_obb', 'form.bin')
NATIVE = (
    '_ZN10FieldClass18GetReferenceBattleEiii', '_ZN10FieldClass13ScriptEncountEPc',
    '_ZN10FieldClass17GetReferenceIndexEbi', '_ZN10FieldClass19GetScriptWorkParamsEv',
    '_ZN9GameClass13GetBuffToWordEPci', '_Z13GetBuffToWordPci',
    '_ZN11BattleClass12InitDropDataEv', '_ZN11BattleClass15InitAppearEnemyEv',
    '_ZN11BattleClass13LoadFormationEi', '_ZN9GameClass10SetRomReadEPci',
    '_ZN9GameClass14RomReadBooleanEv', '_ZN9GameClass15RomReadShortBigEv',
    '_ZN9GameClass12RomReadUByteEv', '_Z13createArray2Diii',
    '_ZN10FieldClass15ModeBattlePauseEv', '_ZN10FieldClass11GetVariableEii',
    '_ZN9GameClass7SetWipeEiii', '_ZN9GameClass9ModeCheckEi',
    '_ZN10FieldClass12SetMapChangeEiiiiiibb')
BC_OFF = 0x44d80
N_WORDS = 640                     # FieldClass words from +0xe7ac (banks 0 and 2)
HOOK_NAMES = {
    '_ZN11BattleClass10EffectPlayEiiP6BTLACTS1_i': ('BattleClass::EffectPlay', 2),
    '_ZN14SoundCtrlClass10ReserveSE2Ei': ('SoundCtrlClass::ReserveSE2', 1),
    '_ZN15MtxEfcEventCtrl10InitializeEv': ('MtxEfcEventCtrl::Initialize', 0),
    '_ZN10MtxEfcCtrl4ExecEv': ('MtxEfcCtrl::Exec', 0),
    '_Z13GetEfcManagerv': ('GetEfcManager', 0),
    '_ZN10MtxEfcCtrl8FinalizeEv': ('MtxEfcCtrl::Finalize', 0),
    '_ZN10MtxEfcCtrl10InitializeEv': ('MtxEfcCtrl::Initialize', 0),
    '_ZN9GameClass10ModeChangeEi': ('GameClass::ModeChange', 1),
    '_ZN13BufferControl4LoadEv': ('BufferControl::Load', 0),
    '_ZN13BufferControl3GetEv': ('BufferControl::Get', 0),
    '_ZN13BufferControl7ReleaseEv': ('BufferControl::Release', 0),
}
#: BattleClass words ScriptEncount / LoadFormation may touch (read back as u32)
BC_WORDS = ([0x6cec] + list(range(0x6cf0, 0x6d70, 4)) + list(range(0x7dc4, 0x7df0, 4))
            + [0x7e04, 0x7e08, 0x7e0c] + list(range(0x7e2c, 0x7e80, 4)) + [0x8bc0, 0x8bc4])
WORK = 0xf46c                     # GetScriptWorkParams: FieldClass+0xf46c, 10 words


class HandoverOracle(ArmHarness):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE, null_guard=True)
        self.retval['_Z7_MALLOCi'] = lambda a: self.alloc(max(16, a[0] & 0xffffffff), 16)

    def is_native(self, name):
        return name in self.native

    def setup(self, party_count=4):
        self.clear_heap()
        self.null_hits.clear()
        self.retval = {'_Z7_MALLOCi': self.retval['_Z7_MALLOCi']}
        self.A = self.alloc(0x50000)
        self.set_applet(self.A)
        self.BC = self.A + BC_OFF
        self.F = self.alloc(0x10000)
        self.w32(self.syms['g_ActivePartyCount'], party_count)

    def hooks(self):
        out = []
        for name, args in self.calls:
            if name in HOOK_NAMES:
                short, n = HOOK_NAMES[name]
                out.append([short] + [self.s32(a) for a in args[1:1 + n]])
        return out


def _sha256(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _pick(r, *xs):
    return r.choice(xs)


def _words(r, desc, extra=6):
    """Sparse FieldClass words (index → value) touching the descriptor's indices."""
    w = {}
    for k in range(0x28, 0x2f):
        if r.random() < 0.8:
            w[desc[k]] = _pick(r, 0, 1, 1, 2, -1, r.randint(0, 0xfff), r.getrandbits(32))
    for _ in range(extra):
        w[r.randrange(N_WORDS)] = _pick(r, 0, 1, r.randint(0, 300), r.getrandbits(32))
    return w


def _desc(r):
    d = bytearray(r.getrandbits(8) for _ in range(0x40))
    for k in range(0x28, 0x2f):
        d[k] = _pick(r, r.randrange(128), r.randrange(256), 5, 5)
    return bytes(d)


def _full(words):
    out = [0] * N_WORDS
    for k, v in words.items():
        out[int(k)] = v & 0xFFFFFFFF
    return out


def _install_common(o, st):
    o.write(o.F + H.VARS_OFF, b''.join(struct.pack('<I', v) for v in _full(st['words'])))
    desc = o.alloc(0x40)
    o.write(desc, bytes.fromhex(st['desc']))
    o.w64(o.A + 0x44c90, desc)
    o.w32(o.BC + 0x7dec, st['result_word'])


# ------------------------------------------------------------- getref ----
def gen_getref(r):
    desc = _desc(r)
    return {'family': 'getref', 'desc': desc.hex(), 'words': {str(k): v for k, v in _words(r, desc).items()},
            'result_word': _pick(r, 0, 0x100, 0x200, 0x400, 0x600, r.getrandbits(16)),
            'target': r.randint(0, 9), 'type': _pick(r, 0, 0, 1, 1, 2, 3, 3, -1, 4, r.randint(-3, 9)),
            'index': _pick(r, 0, 1, 2, 3, -1, 4, r.randint(-3, 9))}


def arm_getref(o, st):
    o.setup()
    _install_common(o, st)
    v = o.call('_ZN10FieldClass18GetReferenceBattleEiii', o.F, st['target'], st['type'], st['index'])
    printed = any('_sprintf' in n for n, _ in o.calls)
    return {'value': v & 0xFFFFFFFF, 'printed': printed}


def model_getref(st):
    words = _full(st['words'])
    desc = bytes.fromhex(st['desc'])
    v = H.get_reference_battle(words, desc, st['result_word'], st['type'], st['index'])
    t, i = st['type'], st['index']
    ok = t in (2, 3) or (t == 0 and i in (0, 1, 2)) or (t == 1 and i in (0, 1, 2, 3))
    return {'value': v, 'printed': not ok}


# ------------------------------------------------------------ encount ----
def gen_form(r, n_ids, party_count, bank):
    """A synthetic form.bin image: 16 section offsets, the bank's section (BE u16 table +
    records); a second section for another bank as a decoy."""
    recs, table = b'', []
    base = 2 * n_ids
    for fid in range(n_ids):
        if r.random() < 0.15:
            table.append(0)
            continue
        rec = bytearray([_pick(r, 0, 0, 1, r.randint(2, 255))])
        rec += struct.pack('>h', _pick(r, 0, -1, r.randint(1, 1200), r.randint(-40000, 40000) & 0x7fff))
        n = _pick(r, 0, 1, 2, 3, 4, 5, 8, r.randint(9, 11))
        rec.append(n)
        for _ in range(n):
            rec += struct.pack('>hhh', r.randint(-5, 700), r.randint(-100, 400), r.randint(-100, 300))
            rec.append(_pick(r, 0, 0, 1, 2, 3, r.getrandbits(8)))
        m = _pick(r, 0, 0, 0, 1, 2, 3) if party_count > 0 else 0
        rec.append(m)
        for _ in range(m):
            rec += bytes([r.randrange(party_count), r.randint(0, 22)]) + struct.pack('>h', r.randint(-5, 3000))
        table.append(base + len(recs))
        recs += bytes(rec)
    section = b''.join(struct.pack('>H', t) for t in table) + recs
    head = bytearray(4 + 4 * 16)
    sec = len(head)
    struct.pack_into('<I', head, 4 + 4 * bank, sec)
    decoy = (bank + 1) % 16
    struct.pack_into('<I', head, 4 + 4 * decoy, sec + len(section))
    return bytes(head) + section + bytes(r.getrandbits(8) for _ in range(64))


def gen_encount(r):
    desc = _desc(r)
    words = _words(r, desc)
    party_count = _pick(r, 4, 4, 1, 2, 3, 5)
    bank = r.randrange(16)
    n_ids = r.randint(1, 14)
    op = bytearray([0x50])
    fid = r.randrange(n_ids)
    vals = [fid, r.randint(0, 60), r.randint(0, 5), _pick(r, 0, 0, 1, 2, 3, 4, r.randint(0, 0xffff)),
            r.randint(0, 40), 0, _pick(r, 0, 1, 2, 3, r.randint(0, 0xffff))]
    vals[5] = vals[4] if r.random() < 0.3 else r.randint(0, 40)
    if r.random() < 0.3:                          # the bank-0 variable GetReferenceBattle(0, 0, 2)
        words[desc[0x2c]] = _pick(r, 1, 1, 0, 2)
    free = [i for i in range(128) if H.BANK2 + i not in words]
    r.shuffle(free)
    for k, v in enumerate(vals):
        ind = r.random() < 0.25
        if ind:
            idx = free.pop()
            words[H.BANK2 + idx] = v if k != 3 or r.random() < 0.8 else r.getrandbits(32)
            op += bytes([_pick(r, 1, r.randint(1, 255))]) + struct.pack('>H', idx)
        else:
            op += b'\x00' + struct.pack('>H', v)
    bc = {hex(o_): r.getrandbits(32) for o_ in BC_WORDS}
    return {'family': 'encount', 'desc': desc.hex(), 'words': {str(k): v & 0xFFFFFFFF for k, v in words.items()},
            'result_word': r.getrandbits(16), 'op': bytes(op).hex(), 'bank': bank,
            'party_count': party_count, 'form': gen_form(r, n_ids, party_count, bank).hex(),
            'bc': bc, 'auto': _pick(r, 0, 1, 1), 'work': [r.getrandbits(32) for _ in range(10)]}


def _read_party(o, ptr, n):
    rows = []
    for s in range(n):
        row = o.r64(ptr + 8 * s)
        rows.append([o.r32(row, True), o.r32(row + 4, True)])
    return rows


def arm_encount(o, st):
    o.setup(st['party_count'])
    _install_common(o, st)
    o.w32(o.A + 0x19fe0, st['bank'])
    form = bytes.fromhex(st['form'])
    fb = o.alloc(len(form) + 16)
    o.write(fb, form)
    o.retval['_ZN13BufferControl3GetEv'] = fb
    for k, v in st['bc'].items():
        o.w32(o.BC + int(k, 16), v)
    o.w8(o.BC + 0x6e35, st['auto'])
    o.w64(o.BC + 0x8bb8, 0)
    for i, v in enumerate(st['work']):
        o.w32(o.F + WORK + 4 * i, v)
    op = o.alloc(32)
    o.write(op, bytes.fromhex(st['op']))
    o.call('_ZN10FieldClass13ScriptEncountEPc', o.F, op)
    ptr = o.r64(o.BC + 0x8bb8)
    return {'bc': {hex(k): o.r32(o.BC + k) for k in BC_WORDS}, 'auto': o.r8(o.BC + 0x6e35),
            'party': _read_party(o, ptr, st['party_count']) if ptr else None,
            'work': [o.r32(o.F + WORK + 4 * i) for i in range(10)], 'hooks': o.hooks(),
            'null': len(o.null_hits)}


def model_encount(st):
    words = _full(st['words'])
    e = H.script_encount(words, bytes.fromhex(st['desc']), st['result_word'], bytes.fromhex(st['op']),
                         bytes.fromhex(st['form']), st['bank'], st['party_count'])
    bc = {int(k, 16): v for k, v in st['bc'].items()}
    for k in (0x7e04, 0x7e08, 0x7e0c, 0x7e7c) + tuple(range(0x7e2c, 0x7e7c, 4)):
        bc[k] = 0                                                 # InitDropData
    bc[0x7dd4], bc[0x7de8] = e.encounter_flags, e.start_flags
    bc[0x7dc4], bc[0x7dc8], bc[0x7dcc], bc[0x7dd0] = (v & 0xFFFFFFFF for v in (
        e.formation_id, e.bg, e.bg_variant, e.bgm))
    bc[0x7dd8] = bc[0x7ddc] = 0
    f = e.formation
    bc[0x6cec] = len(f.enemies)
    for i in range(8):
        ent = f.enemies[i] if i < len(f.enemies) else (-1, -1, -1, -1)
        for j, v in enumerate(ent):
            bc[0x6cf0 + 0x10 * i + 4 * j] = v & 0xFFFFFFFF
    bc[0x8bc4] = e.formation_id & 0xFFFFFFFF
    auto = st['auto']
    if f.found:
        bc[0x8bc0] = f.script & 0xFFFFFFFF
        if f.auto_off:
            auto = 0
    work = [p & 0xFFFFFFFF for p in e.params] + [0, 0, 0]
    return {'bc': {hex(k): bc[k] for k in BC_WORDS}, 'auto': auto,
            'party': f.party if f.found else None, 'work': work,
            'hooks': [['BufferControl::Load'], ['BufferControl::Get'], ['BufferControl::Release']],
            'null': 0}


# -------------------------------------------------------------- pause ----
MODES = (H.BP_INIT, H.BP_INIT2, H.BP_FADE, 0x40003, H.BP_TO_BATTLE, H.BP_MAIN, H.BP_END)
NODES = ('E', 'P', 'N', 'F')


def gen_pause(r):
    frames = _pick(r, 0, 1, 5, 20, r.randint(-2, 60))
    frame = _pick(r, 0, frames - 1, frames, r.randint(-2, 60))
    e_prev, e_next = _pick(r, None, 'P'), _pick(r, None, 'N')
    mode = _pick(r, *MODES, *MODES, r.choice((0x40005, 0x40200, 0x20000)))
    if mode == H.BP_INIT and r.random() < 0.6:      # an encounter effect to start
        frames = r.randint(1, 30)
    efc = r.random() < (0.9 if mode == H.BP_TO_BATTLE else 0.6)
    return {'family': 'pause', 'mode': mode,
            'next_mode': r.getrandbits(20), 'next_param': r.getrandbits(8),
            'efc_type': _pick(r, 2, 3, 2, 3, 0, 1, r.randint(0, 6)), 'efc_frame': frame, 'efc_frames': frames,
            'efc': efc, 'play': _pick(r, None, 10, 16, r.randint(0, 40)),
            'alive': _pick(r, 1, 1, 1, 0), 'x19': r.getrandbits(8),
            'map_id': r.randint(0, 400), 'return_map': r.randint(0, 400),
            'triggers': [r.randint(0, 12) for _ in range(_pick(r, 0, 1, 3, 0x1f, 0x20))],
            'game_mode': _pick(r, 3, 3, 4, 4, 1, 0), 'req_mode': r.randint(0, 6), 'req_flag': r.getrandbits(8),
            'return_mode': r.getrandbits(8), 'busy': r.getrandbits(8),
            'links': {'E.prev': e_prev, 'E.next': e_next,
                      'mgr0': _pick(r, 'E', 'P', None) if e_prev else _pick(r, 'E', None),
                      'mgr1': _pick(r, 'E', 'N', None) if e_next else _pick(r, 'E', None),
                      'mgr2': _pick(r, 'F', None)}}


def arm_pause(o, st):
    o.setup()
    F, A = o.F, o.A
    node = {k: o.alloc(0x200) for k in NODES}
    addr = {v: k for k, v in node.items()}
    ptr = lambda k: 0 if k is None else node[k]             # noqa: E731
    L = st['links']
    o.w64(node['E'] + 0x10, ptr(L['E.prev']))
    o.w64(node['E'] + 8, ptr(L['E.next']))
    if L['E.prev']:
        o.w64(node['P'] + 8, node['E'])
    if L['E.next']:
        o.w64(node['N'] + 0x10, node['E'])
    o.w8(node['E'] + 0x18, st['alive'])
    o.w8(node['E'] + 0x19, st['x19'])
    mgr = o.alloc(0x20)
    for i in range(3):
        o.w64(mgr + 8 * i, ptr(L['mgr%d' % i]))
    o.retval['_Z13GetEfcManagerv'] = mgr
    if st['play'] is not None:
        o.w32(node['E'] + 0x50, st['play'])
    o.retval['_ZN11BattleClass10EffectPlayEiiP6BTLACTS1_i'] = 0 if st['play'] is None else node['E']
    o.w32(F + 0xc18, st['mode'])
    o.w32(F + 0xc20, st['next_mode'])
    o.w32(F + 0xc2c, st['next_param'])
    o.w32(F + 0xfb8c, st['efc_type'])
    o.w32(F + 0xfb90, st['efc_frame'])
    o.w32(F + 0xfb94, st['efc_frames'])
    o.w64(F + 0xfba8, node['E'] if st['efc'] else 0)
    o.w32(F + 0xdc10, st['map_id'])
    o.w32(F + 0xdc14, st['return_map'])
    o.w32(F + 0xf2cc, len(st['triggers']))
    for i, t in enumerate(st['triggers']):
        o.w64(F + 0xf2d0 + 8 * i, t)
    for off in range(0xc50, 0xc68, 4):
        o.w32(F + off, 0x7777)
    o.w32(A + 0x175f8, st['game_mode'])
    o.w32(A + 0x17600, st['req_mode'])
    o.w8(A + 0x17604, st['req_flag'])
    o.w32(A + 0x17608, st['return_mode'])
    o.w8(A + 0x169c8, st['busy'])
    o.call('_ZN10FieldClass15ModeBattlePauseEv', F)
    name = lambda p: None if p == 0 else addr.get(p, hex(p))  # noqa: E731
    n = o.r32(F + 0xf2cc)
    mc = [o.r32(F + off, True) for off in range(0xc50, 0xc68, 4)]
    fba8 = o.r64(F + 0xfba8)
    return {'next_mode': o.r32(F + 0xc20), 'next_param': o.r32(F + 0xc2c),
            'efc_frame': o.r32(F + 0xfb90, True), 'efc_frames': o.r32(F + 0xfb94, True),
            'efc': name(fba8), 'return_map': o.r32(F + 0xdc14, True),
            'triggers': [o.r64(F + 0xf2d0 + 8 * i) for i in range(min(n, 0x20))],
            'map_change': None if mc[0] == 0x7777 else mc,
            'req_mode': o.r32(A + 0x17600), 'req_flag': o.r8(A + 0x17604),
            'return_mode': o.r32(A + 0x17608), 'busy': o.r8(A + 0x169c8),
            'x19': o.r8(node['E'] + 0x19),
            'links': {'E.prev': name(o.r64(node['E'] + 0x10)), 'E.next': name(o.r64(node['E'] + 8)),
                      'P.next': name(o.r64(node['P'] + 8)), 'N.prev': name(o.r64(node['N'] + 0x10)),
                      **{'mgr%d' % i: name(o.r64(mgr + 8 * i)) for i in range(3)}},
            'hooks': o.hooks(), 'null': len(o.null_hits)}


def model_pause(st):
    L0 = st['links']
    links = {('E', 'prev'): L0['E.prev'], ('E', 'next'): L0['E.next'],
             ('P', 'next'): 'E' if L0['E.prev'] else None, ('N', 'prev'): 'E' if L0['E.next'] else None,
             **{('mgr', i): L0['mgr%d' % i] for i in range(3)}}
    p = H.Pause(mode=st['mode'], next_mode=st['next_mode'], next_param=st['next_param'],
                efc_type=st['efc_type'], efc_frame=st['efc_frame'], efc_frames=st['efc_frames'],
                efc=st['efc'], map_id=st['map_id'], return_map=st['return_map'],
                triggers=list(st['triggers']), game_mode=st['game_mode'], req_mode=st['req_mode'],
                req_flag=st['req_flag'], return_mode=st['return_mode'], encounter_busy=st['busy'],
                play=st['play'], efc_bytes={0x18: st['alive'], 0x19: st['x19']}, links=links)
    H.mode_battle_pause(p)
    L = p.links
    return {'next_mode': p.next_mode & 0xFFFFFFFF, 'next_param': p.next_param,
            'efc_frame': p.efc_frame, 'efc_frames': p.efc_frames, 'efc': 'E' if p.efc else None,
            'return_map': p.return_map, 'triggers': p.triggers,
            'map_change': None if p.map_change is None else list(p.map_change),
            'req_mode': p.req_mode, 'req_flag': p.req_flag, 'return_mode': p.return_mode,
            'busy': p.encounter_busy, 'x19': p.efc_bytes[0x19],
            'links': {'E.prev': L[('E', 'prev')], 'E.next': L[('E', 'next')],
                      'P.next': L[('P', 'next')], 'N.prev': L[('N', 'prev')],
                      **{'mgr%d' % i: L[('mgr', i)] for i in range(3)}},
            'hooks': [list(h) for h in p.hooks], 'null': 0}


GEN = {'getref': gen_getref, 'encount': gen_encount, 'pause': gen_pause}
ARM = {'getref': arm_getref, 'encount': arm_encount, 'pause': arm_pause}
MODEL = {'getref': model_getref, 'encount': model_encount, 'pause': model_pause}


def _json(x):
    return json.loads(json.dumps(x))


def diff_one(got, exp):
    return [f'{k}: {got.get(k)!r} != {exp[k]!r}' for k in exp if _json(got.get(k)) != _json(exp[k])]


def replay(vec):
    """(ok, problems) of one exported vector against the model."""
    st = vec['state']
    try:
        got = MODEL[st['family']](st)
    except ValueError as e:
        return False, [f'model refused: {e}']
    probs = diff_one(got, vec['expect'])
    return not probs, probs


def run(o, r, family):
    st = GEN[family](r)
    exp = ARM[family](o, st)
    return st, exp


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('diff', 'export-vectors', 'retail', 'census', 'trailing'))
    ap.add_argument('--so', default=DEFAULT_SO)
    ap.add_argument('--n', type=int, default=150)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--family', default=None)
    ap.add_argument('--show', type=int, default=3)
    ap.add_argument('--form', default=RETAIL_FORM)
    ap.add_argument('--obb', default=os.path.dirname(RETAIL_FORM),
                    help='extracted OBB folder (census)')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                  'field_handover_vectors.json'))
    args = ap.parse_args(argv)
    if args.cmd == 'census':
        return census(args.obb)
    if args.cmd == 'trailing':
        return trailing(args.so, args.n, args.seed)
    o = HandoverOracle(args.so)
    if args.cmd == 'retail':
        return retail(o, args.form)
    fams = (args.family,) if args.family else FAMILIES
    r = random.Random(args.seed)
    stats, shown, vecs = {}, 0, []
    for i in range(args.n):
        fam = fams[i % len(fams)]
        st, exp = run(o, r, fam)
        vec = {'case': 'handover', 'family': fam, 'state': st, 'expect': exp}
        ok, probs = replay(vec)
        s = stats.setdefault(fam, [0, 0])
        s[0 if ok else 1] += 1
        if not ok and shown < args.show:
            shown += 1
            print(f'case {i} ({fam}):')
            for p in probs[:6]:
                print('   ', p[:400])
        if args.cmd == 'export-vectors':
            if not ok:
                print(f'model mismatch at case {i}: {probs[:2]}')
                return 2
            vecs.append(_json(vec))
    good = sum(s[0] for s in stats.values())
    print(f'{good}/{args.n} match {stats}')
    if args.cmd == 'export-vectors':
        with open(args.out, 'w') as fh:
            json.dump({'schema': SCHEMA,
                       'about': 'Synthetic field / battle hand-over states run through the ORIGINAL FFD '
                                'Android routines (libjniproxy.so arm64 under Unicorn); no game data.',
                       'so_sha256': _sha256(args.so), 'seed': args.seed, 'vectors': vecs},
                      fh, separators=(',', ':'))
        print(f'wrote {len(vecs)} vectors to {args.out}')
    return 0 if good == args.n else 1


#: the shape of the game's only op 0x50 (common event 257 script 11): every operand
#: indirect through bank-2 variables 0..6, plus the trailing byte retail packets carry
RETAIL_OP50 = bytes.fromhex('50 01 00 00 01 00 01 01 00 02 01 00 03 01 00 04 01 00 05 01 00 06 00')


def trailing(so_path, n=60, seed=1):
    """Retail op 0x50 packets are 23 bytes; ScriptEncount reads bytes 1..21 only.

    Runs ``encount`` states natively with the 22-byte op and with the same op plus a
    trailing byte (random, 0x00, 0xff) and requires identical results.  Negative control:
    flipping the flags operand byte (offset 21) must be observable.  Every tenth state uses
    the retail shape.  Prints a summary; nothing is written.
    """
    r = random.Random(seed)
    bad = sensitive = 0
    for i in range(n):
        st = gen_encount(r)
        if i % 10 == 0:
            words = {int(k): v for k, v in st['words'].items()}
            for k, v in enumerate([r.randrange(4), r.randint(0, 60), r.randint(0, 5), r.randint(0, 3),
                                   r.randint(0, 40), r.randint(0, 40), r.randint(0, 3)]):
                words[H.BANK2 + k] = v
            st['words'] = {str(k): v for k, v in words.items()}
            st['op'] = RETAIL_OP50[:22].hex()
        base = bytes.fromhex(st['op'])
        runs = [arm_encount(HandoverOracle(so_path), dict(st, op=(base + tail).hex()))
                for tail in (b'', bytes([r.randrange(256)]), b'\x00', b'\xff')]
        flipped = bytearray(base)
        flipped[21] ^= 3
        sensitive += arm_encount(HandoverOracle(so_path), dict(st, op=bytes(flipped).hex())) != runs[0]
        if any(x != runs[0] for x in runs[1:]) or any(x['null'] for x in runs):
            bad += 1
            print(f'case {i}: trailing byte changed the result ({base.hex()})')
    print(f'trailing byte: {n - bad}/{n} identical over 4 variants; control sensitive {sensitive}/{n}; '
          f'so {_sha256(so_path)[:16]}')
    return 0 if not bad and sensitive else 1


def census(folder):
    """How the retail field starts battles (``ffd.field.census``; DATA, no ARM)."""
    from ffd.android_export.ffsmith_bake import _FolderFiles
    from ffd.field import census as C
    files = _FolderFiles(folder)
    sites = C.op50_sites(files)
    print(f'op 0x50 sites: {len(sites)}')
    for (m, e, si, hx), groups in sites.items():
        print(f'  map {m} event {e} script {si}: {hx}  ({len(groups)} group copies)')
    calls = C.battle_calls(files)
    for k, v in sorted(C.summarize(calls).items(), key=lambda kv: -kv[1]):
        print(f'{v:5d}  {k}')
    for x in calls:
        if not all(isinstance(v, int) for v in x['params']):
            print(f"  expr  map {x['map']} event {x['event']} script {x['script']}: {x['params']}")
    return 0


def retail(o, path):
    """LoadFormation (native) on every formation of every bank of the user's own form.bin
    vs :func:`ffd.field.handover.load_formation`.  Diff-only; nothing is written."""
    from ffd.formats.form_bin import parse_form_bin_android
    buf = open(path, 'rb').read()
    n_ok = n_bad = n_found = 0
    for bank, recs in sorted(parse_form_bin_android(buf).items()):
        for fid in range(max(recs) + 1):
            o.setup(4)
            fb = o.alloc(len(buf) + 16)
            o.write(fb, buf)
            o.w32(o.A + 0x19fe0, bank)
            o.retval['_ZN13BufferControl3GetEv'] = fb
            o.w64(o.BC + 0x8bb8, 0)
            o.call('_ZN11BattleClass13LoadFormationEi', o.BC, fid)
            n = o.r32(o.BC + 0x6cec)
            arm = {'enemies': [tuple(o.r32(o.BC + 0x6cf0 + 0x10 * i + 4 * j, True) for j in range(4))
                               for i in range(n)],
                   'script': o.r32(o.BC + 0x8bc0, True)}
            try:
                f = H.load_formation(buf, bank, fid, 4)
            except ValueError as e:
                print(f'bank {bank} id {fid}: model refused ({e})')
                n_bad += 1
                continue
            mod = {'enemies': [tuple(e) for e in f.enemies], 'script': f.script if f.found else 0}
            n_found += f.found
            if arm == mod:
                n_ok += 1
            else:
                n_bad += 1
                if n_bad <= 5:
                    print(f'bank {bank} id {fid}: {arm} != {mod}')
    print(f'retail LoadFormation: {n_ok} match, {n_bad} differ ({n_found} records)')
    return 0 if n_bad == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
