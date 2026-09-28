#!/usr/bin/env python3
"""effect_oracle.py — the field image-effect lifecycle of the ORIGINAL FFD engine under emulation.

Builds a synthetic FieldClass / GameClass (13 effect records, 13 borrowed battle actors, the
MtxObjCtrl / MtxEfcCtrl / MtxAnmCtrl pools, a synthetic effect archive, one event whose script
uses 0x25 / 0x26 / 0x32 / 0x57) and runs the original code frame by frame in the
``FieldClass::MoveMainProcess`` order: ``MoveEvent(0, true)`` → trigger queue emptied (the
inlined loop at ELF 0x3b4400, verified separately by ``trigger-clear``) → ``MoveEffect()``.
Everything gameplay-relevant runs natively (MoveEvent / MoveEventScript / MoveScript / MoveWait /
UpdateWait / AddEffect / SetEffect / EffectPlay / SetEffectData / MtxEfcManager::Exec /
SetViewParam / MtxObjManager::Exec / GetEffectState / SetTriggerEffectEnd / RemoveEffect /
Alloc/FreeObjCtrl / BTLACT::Init); file and texture loading (``ReadPackBufferImage``,
``GetTexture``), debug printing and ``UpdateEventAppear`` are stubbed.  The harness NULL guard is
on: a case in which the original dereferences NULL passes only if the model raises
``OriginalNullDeref`` too, and is never exported.

    python tools/effect_oracle.py diff [--n N] [--seed S]
    python tools/effect_oracle.py export-vectors      # tests/fixtures/effect_lifecycle_vectors.json
    python tools/effect_oracle.py retail              # the real opening packet on btlefc_sp.dat
    python tools/effect_oracle.py trigger-clear       # MoveMainProcess's post-MoveEvent loop
    python tools/effect_oracle.py keyframe [--n N]    # SetViewParam: every KeyFrameParam byte
    python tools/effect_oracle.py draw [--n N]        # MtxEfcData::Draw: the graphics call sequence
    python tools/effect_oracle.py export-keyframe-vectors   # tests/fixtures/effect_keyframe_vectors.json
    python tools/effect_oracle.py retail-trace        # the opening effect 7/72 per tick (layers + draw)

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

from arm_harness import ArmHarness, HEAP, DEFAULT_SO, ARG_REGS, STACK, STACK_SZ  # noqa: E402
from ffd.battle.actor import OriginalNullDeref  # noqa: E402
from ffd.effects import lifecycle as L  # noqa: E402
from ffd.effects import keyframe as K  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
NATIVE = ('FieldClass', 'BattleClass10EffectPlay', 'BattleClass12AllocObjCtrl', 'BattleClass11FreeObjCtrl',
          'EfcCtrlWorkExec', 'ObjCtrlWorkExec', 'MtxEfc', 'MtxAnm', 'MtxObj', 'Manager', 'BTLACT4Init',
          'GetBuffToWord', 'vector3', 'vector2', 'color4f', 'Rectf', 'CosToDeg', 'SinToDeg')
STUBBED = ('UpdateEventAppear', 'CheckStartEvent', 'GetModeName', '_sprintf', 'ReadPackBufferImage',
           'GetTexture', 'TextureManager', 'LoadCharaImage', 'ReadWeaponImage', 'MemoryListType')
OBJ_STRIDE, EFC_STRIDE, ANM_STRIDE = 0x1b8, 0x168, 0xf0
SCHEMA = 'fforacle.field.effect_lifecycle/1'
RPBI = '_ZN11BattleClass19ReadPackBufferImageEiii'
# benign NULL-page reads (harness seams) — none known for this oracle
BENIGN_NULL_READS = ()


class EffectOracle(ArmHarness):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE, heap_size=0x0400_0000, null_guard=True)
        self.trace, self.trace_set = [], set()
        self.retval['_Znam'] = self.retval['_Znwm'] = self.retval['_Z7_MALLOCi'] = \
            lambda a: self.alloc(max(16, a[0] & 0xffffffff), 16)
        self.retval['memset'] = self._memset
        self.retval['memcpy'] = self._memcpy

    def is_native(self, name):
        if any(s in name for s in STUBBED) or name.startswith('_ZN13MtxGraphics3D') \
                or '10MtxAnmCtrl4Draw' in name or name == 'glLoadMatrixf':
            return False
        ok = any(n in name for n in self.native)
        if ok and name in self.trace_set:
            self.trace.append(name)
        return ok

    # graphics calls are stubbed and recorded with their float arguments (s0..s7)
    ops = None
    anm_layer = {}
    G = 0

    def _hook(self, uc, addr, size, _):
        from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_PC, UC_ARM64_REG_X30, UC_ARM64_REG_S0
        if addr in self.fstarts and addr != self.target:
            name = self.fstarts[addr]
            if self.is_native(name):
                return
        elif 0x1000_0000 <= addr < 0x1010_0000:
            name = self.stub_names.get(addr, '?')
        else:
            return
        x = [uc.reg_read(r) for r in ARG_REGS[:6]]
        if self.ops is not None and (name.startswith('_ZN13MtxGraphics3D') or '10MtxAnmCtrl4Draw' in name):
            s = [struct.unpack('<f', struct.pack('<I', uc.reg_read(UC_ARM64_REG_S0 + i) & 0xffffffff))[0] for i in range(8)]
            self._record_op(name, x, s)
        self.calls.append((name, x[:5]))
        rv = self.retval.get(name, 0)
        if callable(rv):
            rv = rv(x[:5])
        uc.reg_write(UC_ARM64_REG_X0, rv & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    def _record_op(self, name, x, s):
        i32 = lambda v: (v & 0xffffffff) - (1 << 32) if v & 0x80000000 else v & 0xffffffff
        g, ops = self.G, self.ops
        if 'PushMatrix' in name: ops.append(('push',))
        elif 'PopMatrix' in name: ops.append(('pop',))
        elif 'SetTransposeMatrix' in name: ops.append(('transpose', s[0], s[1], s[2]))
        elif 'Translate' in name: ops.append(('translate', s[0], s[1], s[2]))
        elif 'SetBlendMode' in name: ops.append(('blend', i32(x[1])))
        elif 'Flip' in name: ops.append(('flip', i32(x[1])))
        elif 'RotateRad' in name: ops.append(('rotate', s[0]))
        elif 'Scale' in name: ops.append(('scale', s[0], s[1], s[2], s[3]))
        elif 'DrawImageEx' in name: ops.append(('image', s[0], s[1], s[2], s[3], s[4], s[5], i32(x[2]), x[3] & 0xffffffff))
        elif '10MtxAnmCtrl4Draw' in name:
            a = x[0]
            ops.append(('anm', self.anm_layer.get(a, -1), self.r32(a + 0x84, signed=True),
                        struct.unpack('<f', self.read(a + 0x88, 4))[0], self.r32(a + 0x60, signed=True), self.r32(a + 0x64)))
        elif 'FillRect' in name or 'DrawRect' in name:
            ops.append(('rect_fill' if 'Fill' in name else 'rect', i32(x[1]), i32(x[2]), i32(x[3]), i32(x[4]), self.r32(g + 0x4ac)))
        elif 'FillCircle' in name: ops.append(('circle_fill', s[0], x[3] & 0xffffffff, x[4] & 0xffffffff, i32(x[5])))
        elif 'DrawCircle' in name: ops.append(('circle', s[0], i32(x[3]), self.r32(g + 0x4ac)))
        elif 'CalcTransposeMatrix' in name: pass
        else: ops.append(('?', name))

    def _memset(self, a):
        if a[2] & 0xffffffff:
            self.write(a[0], bytes([a[1] & 0xff]) * (a[2] & 0xffffffff))
        return a[0]

    def _memcpy(self, a):
        if a[2] & 0xffffffff:
            self.write(a[0], self.read(a[1], a[2] & 0xffffffff))
        return a[0]

    def null_faults(self):
        ok = {self.syms[n] + off for n, off in BENIGN_NULL_READS}
        return [h for h in self.null_hits if h[3] or h[0] not in ok]


# ------------------------------------------------------ synthetic archive ----
def effect_record(d: L.EffectDef) -> bytes:
    """A minimal btlefc record: 24 section offsets, section 0 = (duration, layer count),
    section 1 = 16-byte layer records, section 23 = variant count; everything else empty."""
    hdr = 96
    body = struct.pack('<2i', d.duration, len(d.layers))
    body += b''.join(struct.pack('<8h', x.type, x.kind, x.a, x.b, 0, 0, 0, 0) for x in d.layers)
    zero = hdr + len(body)
    body += b'\0' * 32
    var = hdr + len(body)
    body += struct.pack('<i', d.variants) + b'\0' * (4 * max(d.variants, 1))
    offs = [hdr, hdr + 8] + [zero] * 21 + [var]
    return struct.pack('<24i', *offs) + body


def anime_record(bindings) -> bytes:
    """A minimal btlanm record: 6 section offsets, section 0 = (u32 0, s16 0, s16 n, n bindings)."""
    hdr = 24
    s0 = struct.pack('<Ihh', 0, 0, len(bindings)) + b''.join(struct.pack('<hh', g, e) for g, e in bindings)
    zero = hdr + len(s0)
    return struct.pack('<6i', hdr, zero, zero, zero, zero, zero) + s0 + b'\0' * 32


def archive_bytes(defs: dict, rec=None) -> bytes:
    rec = rec or effect_record
    nb = (max(defs) + 1) if defs else 0
    blobs = []
    for b in range(nb):
        ents = defs.get(b, {})
        ne = (max(ents) + 1) if ents else 0
        head = 4 + 4 * ne
        data, offs = b'', []
        for e in range(ne):
            rec_b = rec(ents[e])
            offs.append(head + len(data))
            data += rec_b + b'\0' * ((-len(rec_b)) % 8)
        blobs.append(struct.pack('<i', ne) + struct.pack(f'<{ne}i', *offs) + data)
    head = 4 + 4 * nb
    out, offs = b'', []
    for bl in blobs:
        offs.append(head + len(out))
        out += bl + b'\0' * ((-len(bl)) % 8)
    return struct.pack('<i', nb) + struct.pack(f'<{nb}i', *offs) + out


# ----------------------------------------------------------- ARM scene ----
class Scene:
    """Synthetic FieldClass + GameClass for one event script."""

    def __init__(self, o, cmds, efc: bytes, anm: bytes = b'\0' * 16, pools=(32, 32, 64), lang=0,
                 screen=(640.0, 384.0), busy_actors=(), view=None):
        self.o = o
        o.clear_heap()
        o.null_hits.clear()
        self.A = A = o.alloc(0x50000)
        o.set_applet(A)
        o.w32(A + 0xc, lang)
        self.EFC = o.alloc(len(efc) + 16); o.write(self.EFC, efc); o.w64(A + 0x4dea8, self.EFC)
        self.ANM = o.alloc(len(anm) + 16); o.write(self.ANM, anm); o.w64(A + 0x4dea0, self.ANM)
        o.call('_ZN18MtxObjectAllocaterI10MtxAnmCtrlE6CreateEi', A + 0x17410, pools[2])
        o.call('_ZN18MtxObjectAllocaterI10MtxObjCtrlE6CreateEi', A + 0x17460, pools[0])
        o.call('_ZN18MtxObjectAllocaterI10MtxEfcCtrlE6CreateEi', A + 0x17438, pools[1])
        self.pool = {k: o.r64(A + off + 0x20) for k, off in (('obj', 0x17460), ('efc', 0x17438), ('anm', 0x17410))}
        for i in busy_actors:
            o.w8(A + 0x44f28 + 0x840 * i, 1)
        self.TEX = o.alloc(0x4000)
        o.retval['_Z10GetTexturei'] = lambda a: self.TEX + (a[0] & 0xff) * 0x40
        self.tex = []

        def rpbi(a):
            self.tex.append([o.s32(a[1]), o.s32(a[2]), o.s32(a[3])])
            return len(self.tex) - 1
        o.retval[RPBI] = rpbi
        self.F = F = o.alloc(0x10000)
        o.write(F + 0xc, struct.pack('<ff', *screen))
        o.w32(F + 0xc18, 0x20100); o.w32(F + 0xc20, 0x20100)
        o.w8(F + 0xdc35, 1)                          # no event start checks
        v = dict(origin=(0, 0), layers=0, wrap=(0, 0), map=(0, 0), cam=(0.0, 0.0))
        v.update(view or {})
        lay = o.alloc(0x30 * 4); o.w32(lay, v['origin'][0]); o.w32(lay + 4, v['origin'][1]); o.w64(F + 0xdba8, lay)
        att = o.alloc(0x28 * 4); o.w8(att + 3, v['wrap'][0]); o.w8(att + 4, v['wrap'][1]); o.w64(F + 0xdc40, att)
        o.w32(F + 0xdc38, v['layers']); o.w32(F + 0xdc18, v['map'][0]); o.w32(F + 0xdc1c, v['map'][1])
        o.write(F + 0xfc14, struct.pack('<ff', *v['cam']))
        o.write(F + 0xdbb8, struct.pack('<ff', *((view or {}).get('zoom') or (1.0, 1.0))))
        o.w32(F + 0xf3d8, 1); o.w32(F + 0xf3f8, 0)
        stack = o.alloc(8 * 10)
        self.recs = [o.alloc(0x20) for _ in range(10)]
        for i, r in enumerate(self.recs):
            o.w64(stack + 8 * i, r)
        t = o.alloc(8); o.w64(t, stack); o.w64(F + 0xf418, t)
        self.depth = o.alloc(8); o.w64(F + 0xf420, self.depth)
        ctab = o.alloc(8 * max(1, len(cmds)))
        for i, c in enumerate(cmds):
            a = o.alloc(len(c) + 16); o.write(a, c); o.w64(ctab + 8 * i, a)
        t = o.alloc(8); o.w64(t, ctab); o.w64(F + 0xf3f0, t)
        cnt = o.alloc(8); o.w32(cnt, len(cmds)); o.w64(F + 0xf3e8, cnt)
        name = o.alloc(16); o.write(name, b'\x00\x00'); t = o.alloc(8); o.w64(t, name); o.w64(F + 0xf3e0, t)
        self.wait = o.alloc(16); t = o.alloc(8); o.w64(t, self.wait); o.w64(F + 0xf3d0, t)
        o.call('_ZN10FieldClass13PushEventInfoEiiiii', F, 0, 1, 0, 0, 0)

    # -------- readback
    def idx(self, kind, p):
        if p == 0:
            return None
        base, stride = self.pool[kind], {'obj': OBJ_STRIDE, 'efc': EFC_STRIDE, 'anm': ANM_STRIDE}[kind]
        d = p - base
        return d // stride if d >= 0 and d % stride == 0 else ('?', hex(p))

    def chain(self, head, kind):
        out, n = [], 0
        while head and n < 4096:
            out.append(self.idx(kind, head)); head = self.o.r64(head + 8); n += 1
        return out

    def kps(self):
        """Per active controller: the KeyFrameParam bytes of every layer (hex)."""
        o, out = self.o, []
        c = o.r64(self.A + 0x17438)
        while c:
            kp, n = o.r64(c + 0x108), o.r32(c + 0x54, signed=True)
            out.append([o.read(kp + 0xb4 * i, 0xb4).hex() for i in range(max(0, n))] if kp else [])
            c = o.r64(c + 8)
        return out

    def objs(self):
        """Per actor: its MtxObjCtrl position (+0x1c, +0x20) or None."""
        o, out = self.o, []
        for i in range(13):
            p = o.r64(self.A + 0x44f28 + 0x840 * i + 0x648)
            out.append(list(struct.unpack('<ff', o.read(p + 0x1c, 8))) if p else None)
        return out

    def snapshot(self):
        o, F, A = self.o, self.F, self.A
        d = o.r32(self.depth, signed=True)
        top = [o.r32(self.recs[d - 1] + 4 * i, signed=True) for i in range(7)] if d > 0 else None
        w = [o.r32(self.wait + 4 * i, signed=True) for i in range(3)]
        recs = []
        for k in range(13):
            b = F + 0x64 + 0x30 * k
            r = [o.r32(b + 4 * i, signed=True) for i in range(12)]
            if r[0]:
                recs.append([k] + r + [self.idx('efc', o.r64(F + 0x2d8 + 8 * k))])
        ctrls = []
        c = o.r64(A + 0x17438)
        while c:
            f = lambda off: struct.unpack('<f', o.read(c + off, 4))[0]
            ctrls.append([self.idx('efc', c), o.r8(c + 0x18), o.r8(c + 0x19), o.r8(c + 0x1a), f(0x34), f(0x38),
                          o.r32(c + 0x50, signed=True), o.r32(c + 0x54, signed=True),
                          self.idx('obj', o.r64(c + 0x130)), self.idx('obj', o.r64(c + 0x138)),
                          o.r32(c + 0x118, signed=True), o.r32(c + 0x11c, signed=True)])
            c = o.r64(c + 8)
        n = o.r32(F + 0xf2cc, signed=True)
        trig = [[o.r32(F + 0xf2d0 + 8 * i, signed=True), o.r32(F + 0xf2d4 + 8 * i, signed=True)] for i in range(max(0, min(n, 32)))]
        actors = [[o.r8(A + 0x44f28 + 0x840 * i), self.idx('obj', o.r64(A + 0x44f28 + 0x840 * i + 0x648))] for i in range(13)]
        return {
            'event': {'done': d == 0, 'pc': top[6] if top else None, 'wait': w[1:] if d else [0, 0]},
            'records': recs, 'ctrls': ctrls, 'triggers': trig, 'actors': actors,
            'obj_used': self.chain(o.r64(A + 0x17460), 'obj'), 'obj_free': self.chain(o.r64(A + 0x17470), 'obj'),
            'efc_free': self.chain(o.r64(A + 0x17448), 'efc'), 'textures': [list(t) for t in self.tex],
            'anm_used': self.chain(o.r64(A + 0x17410), 'anm'), 'anm_free': self.chain(o.r64(A + 0x17420), 'anm'),
            'obj_pos': [[i] + list(struct.unpack('<ff', o.read(o.r64(A + 0x44f28 + 0x840 * i + 0x648) + 0x1c, 8)))
                        for i in range(13) if o.r8(A + 0x44f28 + 0x840 * i) and o.r64(A + 0x44f28 + 0x840 * i + 0x648)],
        }

    def frame(self):
        o = self.o
        o.call('_ZN10FieldClass9MoveEventEib', self.F, 0, 1)
        o.w32(self.F + 0xf2cc, 0)
        o.call('_ZN10FieldClass10MoveEffectEv', self.F)


# ------------------------------------------------------------- model side ----
def model_snapshot(fx: L.FieldEffects, sc: L.Script):
    recs = []
    for k, r in enumerate(fx.records):
        if r.state:
            c = fx.ctrl_of[k]
            recs.append([k, r.state, r.index, r.flags, r.chara_src, r.chara_dst, r.act_src, r.act_dst,
                         r.observe] + list(r.pos) + [c.idx if c else None])
    ctrls = [[c.idx, c.auto, c.active, c.playing, c.elapsed, c.speed, c.duration, c.layers,
              c.base.idx if c.base else None, c.target.idx if c.target else None, c.variant, c.draw_order]
             for c in fx.efc_list]
    return {
        'event': {'done': sc.done, 'pc': None if sc.done else sc.pc, 'wait': list(sc.wait) if not sc.done else [0, 0]},
        'records': recs, 'ctrls': ctrls, 'triggers': [list(t) for t in fx.triggers],
        'actors': [[fx.present[i], fx.actor_obj[i].idx if fx.actor_obj[i] else None] for i in range(13)],
        'obj_used': list(fx.objs.used), 'obj_free': list(fx.objs.free), 'efc_free': list(fx.efcs.free),
        'textures': [list(t) for t in fx.texture_refs],
        'anm_used': list(fx.anms.used), 'anm_free': list(fx.anms.free),
        'obj_pos': [[i] + list(fx.actor_obj[i].pos) for i in range(13) if fx.present[i] and fx.actor_obj[i] is not None],
    }


def _view(state):
    v = state.get('view')
    if not v:
        return None
    return dict(origin=tuple(v['origin']), layers=v['layers'], wrap=tuple(v['wrap']), map=tuple(v['map']),
                cam=tuple(v['cam']), zoom=tuple(v.get('zoom', (1.0, 1.0))))


def run_model(state: dict, n_frames: int):
    """Replay a vector's ``state`` through ``ffd.effects.lifecycle``; returns the snapshots, or
    raises OriginalNullDeref."""
    defs = {int(b): {int(e): L.EffectDef(d['duration'], [L.Layer(*x) for x in d['layers']], d.get('variants', 0))
                     for e, d in ents.items()} for b, ents in state['effects'].items()}
    pools = state['pools']
    anime = {int(b): {int(e): [tuple(x) for x in v] for e, v in ents.items()} for b, ents in state.get('anime', {}).items()}
    fx = L.FieldEffects(L.EffectArchive(defs), obj_pool=pools[0], efc_pool=pools[1], anm_pool=pools[2],
                        screen=tuple(state['screen']), anime=L.AnimeArchive(anime), view=_view(state))
    for i in state.get('busy_actors', []):
        fx.present[i] = 1
    sc = L.Script(fx, [bytes.fromhex(c) for c in state['script']])
    snaps = []
    for n in range(n_frames):
        L.frame(fx, [sc], n)
        snaps.append(model_snapshot(fx, sc))
    return snaps


# ---------------------------------------------------------------- scenarios ----
ANIME_BANKS = (2, 3, 4, 6, 7)
LEAF_BANK = 9                      # effects without nested layers (targets of kind-4 layers)


def rand_layers(r, anime, nested_ok=True):
    ls, bound = [], set()
    for _ in range(r.choice([0, 0, 1, 2, 3, 4])):
        k = r.random()
        if k < 0.25:
            a = r.choice([0, 1])
            ls.append(L.Layer(0, r.choice([2, 3]), a, r.randint(0, 3)))      # bind, or child MtxAnmCtrl
        elif k < 0.5:
            a = r.choice(ANIME_BANKS)
            ls.append(L.Layer(0, r.choice([2, 3]), a, r.randrange(len(anime[a]))))
        elif k < 0.6:
            ls.append(L.Layer(0, 1, r.randint(0, 9), r.randint(0, 40)))     # image layer
        elif k < 0.7 and nested_ok:
            ls.append(L.Layer(0, 4, LEAF_BANK, r.randint(0, 2)))            # nested effect
        elif k < 0.8:
            ls.append(L.Layer(1, r.choice([0, 1, 3]), r.randint(0, 3), r.randint(0, 3)))   # event layer
        else:
            ls.append(L.Layer(0, r.choice([2, 3, 4, 1]), -1, 0))            # disabled (a < 0)
    return ls


def packet(r, bank, entry):
    low = r.choice([5, 5, 5, 7, 4, 6, 0xd, 0x9, 0x0c, 0x85, 0x45, 0x25, 1, 2, 0, 0x31, 0x13])
    m1, m2 = r.choice([(2, 2), (2, 2), (1, 1), (1, 2), (2, 1), (3, 2), (2, 4), (1, 7)])
    big = lambda: r.choice([r.randint(-40, 700), r.randint(0, 60), r.randint(-3000, 3000)])
    return bytes([0x25, bank, entry, r.randint(0, 3), r.randint(0, 4), r.randint(0, 3), m1]) + \
        struct.pack('>hh', big(), big()) + bytes([m2]) + struct.pack('>hh', big(), big()) + bytes([low])


def scenario(r):
    anime = {b: {e: [(r.randint(0, 9), r.randint(0, 60)) for _ in range(r.choice([0, 1, 1, 2, 4]))]
                 for e in range(r.randint(1, 4))} for b in ANIME_BANKS}
    anime[6][0] = [(3, 3), (3, 4)]                     # 6/0: bindings the original skips
    effects = {LEAF_BANK: {e: L.EffectDef(r.choice([0, 1, 2, 3, 6]), rand_layers(r, anime, False), 0)
                           for e in range(3)}}
    for _ in range(r.randint(1, 4)):
        b = r.choice([0, 1, 2, 3, 5])
        n = r.randint(1, 7)
        effects[b] = {e: L.EffectDef(r.choice([0, 1, 2, 2, 2, 3, 5, 8, 20]), rand_layers(r, anime),
                                     r.choice([0, 0, 2, 4])) for e in range(n)}
    keys = [(b, e) for b, ents in effects.items() for e in ents]
    cmds = []
    for _ in range(r.randint(1, 5)):
        k = r.random()
        if k < 0.55:
            k2 = r.random()
            if k2 < 0.85:
                b, e = r.choice(keys)
            elif k2 < 0.92:                                 # one past the last entry / bank
                b = r.choice(sorted(effects))
                b, e = (b, len(effects[b])) if r.random() < 0.6 else (max(effects) + 1, 0)
            else:
                b, e = r.choice([0, 1, 2, 3, 5, 12]), r.randint(0, 9)
            cmds.append(packet(r, b, e))
        elif k < 0.75:
            cmds.append(bytes([0x32]) + struct.pack('>h', r.choice([0, 1, 2, 3, 6])))
        else:
            cmds.append(bytes([0x26, r.randint(0, 3)]))
    cmds.append(b'\x57')
    pools = [r.choice([32, 32, 32, 3, 4, 6]), r.choice([32, 32, 1, 2, 3, 5]), r.choice([64, 64, 2, 4])]
    busy = sorted(r.sample(range(13), r.choice([0, 0, 0, 1, 5, 10, 11, 12])))
    if r.random() < 0.15:                                   # actors 0..n-1 busy: 11 / 12 are the last pair
        busy = list(range(r.choice([9, 10, 11, 12])))
    return {'effects': {str(b): {str(e): {'duration': d.duration, 'layers': [[x.type, x.kind, x.a, x.b] for x in d.layers],
                                          'variants': d.variants} for e, d in ents.items()} for b, ents in effects.items()},
            'anime': {str(b): {str(e): [list(x) for x in v] for e, v in ents.items()} for b, ents in anime.items()},
            'script': [c.hex() for c in cmds], 'pools': pools, 'busy_actors': busy,
            'screen': r.choice([[640.0, 384.0], [640.0, 384.0], [800.0, 480.0], [1280.0, 721.0]]),
            'view': {'origin': [r.randint(-200, 900), r.randint(-200, 900)], 'layers': r.choice([0, 1, 3]),
                     'wrap': [r.choice([0, 1]), r.choice([0, 1])], 'map': [r.choice([0, 1, 20, 64]), r.choice([0, 1, 15, 64])],
                     'cam': [r.choice([0.0, 12.75, -7.5, 320.0, 99.99]), r.choice([0.0, 3.5, -12.25, 192.0])],
                     'zoom': r.choice([[1.0, 1.0], [1.0, 1.0], [2.0, 2.0], [0.75, 1.25], [1.5, 0.5]])}}


def defs_of(state):
    return {int(b): {int(e): L.EffectDef(d['duration'], [L.Layer(*x) for x in d['layers']], d.get('variants', 0))
                     for e, d in ents.items()} for b, ents in state['effects'].items()}


def run_arm(o, state, n_frames):
    anime = {int(b): {int(e): v for e, v in ents.items()} for b, ents in state.get('anime', {}).items()}
    sc = Scene(o, [bytes.fromhex(c) for c in state['script']], archive_bytes(defs_of(state)),
               archive_bytes(anime, anime_record) if anime else b'\0' * 16, pools=state['pools'], view=_view(state), busy_actors=state.get('busy_actors', ()), screen=tuple(state['screen']))
    o.null_hits.clear()
    snaps = []
    for _ in range(n_frames):
        try:
            sc.frame()
        except Exception as e:                   # the original crashed after going through NULL
            if o.null_faults():
                return snaps, o.null_faults()
            raise RuntimeError(f'emulation failed without a NULL access: {e}') from e
        if o.null_faults():
            return snaps, o.null_faults()
        snaps.append(sc.snapshot())
    return snaps, []


def run_case(o, r, n_frames=None):
    state = scenario(r)
    n_frames = n_frames or r.choice([4, 6, 10])
    arm, faults = run_arm(o, state, n_frames)
    vec = {'case': 'effect_lifecycle', 'state': state, 'n_frames': n_frames}
    if faults:
        pc, ad, _sz, wr = faults[0]
        vec['fault'] = {'kind': 'null_deref', 'pc': pc, 'addr': ad, 'write': bool(wr), 'frame': len(arm)}
        try:
            run_model(state, len(arm) + 1)
        except OriginalNullDeref:
            return True, [], vec
        return False, [f'ARM went through NULL at frame {len(arm)} (pc {pc:#x}) but the model did not'], vec
    vec['expect'] = arm
    try:
        mod = run_model(state, n_frames)
    except OriginalNullDeref as e:
        return False, [f'model raised OriginalNullDeref ({e}) but the ARM run was clean'], vec
    probs = []
    for f, (a, m) in enumerate(zip(arm, mod)):
        for key in a:
            if a[key] != m[key]:
                probs.append(f'frame {f} {key}: arm={a[key]} model={m[key]}')
    return not probs, probs, vec


def replay(vec):
    """Vector replay against the model (no ARM): (ok, problems)."""
    if 'fault' in vec:
        try:
            run_model(vec['state'], vec['fault']['frame'] + 1)
        except OriginalNullDeref:
            return True, []
        return False, ['expected an original NULL dereference']
    mod = run_model(vec['state'], vec['n_frames'])
    probs = [f'frame {f} {k}' for f, (a, m) in enumerate(zip(vec['expect'], mod)) for k in a if a[k] != m[k]]
    return not probs, probs


# --------------------------------------------------------------- retail ----
OPENING_PACKET = bytes.fromhex('2507480103000201400096020000000005')


def retail(o, frames=6, so=DEFAULT_SO):
    raw = os.path.join(PROJECT, 'Android', 'raw_obb')
    with open(os.path.join(raw, 'btlefc_sp.dat'), 'rb') as fh:
        efc = fh.read()
    with open(os.path.join(raw, 'btlanm_sp.dat'), 'rb') as fh:
        anm = fh.read()
    sc = Scene(o, [OPENING_PACKET, b'\x57'], efc, anm, pools=(0x20, 0x100, 0x400), lang=1,
               view=dict(cam=(320.0, 192.0)))                  # 2D field: camera = view centre
    out = []
    for f in range(frames):
        sc.frame()
        s = sc.snapshot()
        s['kps'], s['objs'] = sc.kps(), sc.objs()
        out.append(s)
    return out, o.null_faults()


def trigger_clear(o, cases=33):
    from unicorn.arm64_const import UC_ARM64_REG_X19, UC_ARM64_REG_X22, UC_ARM64_REG_SP
    F = o.alloc(0x10000)
    r = random.Random(1)
    res = []
    for n in range(cases):
        o.w32(F + 0xf2cc, n)
        for i in range(n):
            o.w32(F + 0xf2d0 + 8 * i, r.randint(0, 40)); o.w32(F + 0xf2d4 + 8 * i, r.randint(-5, 20))
        o.uc.reg_write(UC_ARM64_REG_X19, F); o.uc.reg_write(UC_ARM64_REG_X22, F + 0xe468)
        o.uc.reg_write(UC_ARM64_REG_SP, 0x3000_0000 + 0x80000)
        o.uc.emu_start(o.syms['_ZN10FieldClass15MoveMainProcessEv'] + 0x50,
                       o.syms['_ZN10FieldClass15MoveMainProcessEv'] + 0x150, count=200000)
        res.append(o.r32(F + 0xf2cc, signed=True))
    return res



# ========================================================== per-tick evaluation ====
SVP = '_ZN10MtxEfcData12SetViewParamEPNS_13KeyFrameParamEiP10MtxEfcCtrlP15MtxEfcEventCtrlb'
EDRAW = '_ZN10MtxEfcData4DrawER13MtxGraphics3DPNS_9EfcRefObjEPNS_13KeyFrameParamER7vector3P8matrix44iibi'
KF_SCHEMA = 'fforacle.effect.keyframe/1'


def gen_record(r, polar=True):
    """A random effect record exercising every channel, loop and key-search path (flags 0/1 only:
    other interpolation flags read uninitialised stack in the original)."""
    nl = r.randint(1, 4)
    layers, tracks, keys, loops = [], [], [], []
    tables = {6: (24, 6), 8: (16, 6), 9: (16, 4), 10: (20, 6), 12: (24, 6), 13: (4, 8), 14: (12, 8), 15: (12, 8),
              16: (4, 8), 17: (12, 8), 18: (16, 8), 19: (4, 6)}
    blob = {}
    fl = lambda: r.choice([0.0, 1.0, -1.0, r.uniform(-500, 500), r.uniform(0, 2), 0.1, 0.3, 1e-4, 359.9, -720.5])
    for sec, (st, n) in tables.items():
        out = b''
        for _ in range(n):
            if sec == 13:
                out += bytes([r.choice([0, 1, 2, 3, 4, 5, 6, 7]), r.choice([0, 1, 2, 255, 3, 127, 128]),
                              r.choice([0, 1, 2, 3, 4, 5, 6, 9]), r.choice([0, 1, 2, 254, 128])])
            elif sec == 19:
                out += struct.pack('<i', r.choice([0, 1, 2, 3]))
            elif sec in (6, 8, 9, 10, 12):
                raw = bytearray(r.getrandbits(8) for _ in range(st))
                struct.pack_into('<i', raw, 0, r.choice([0, 1, 1, 2]))
                if sec in (8, 9):
                    struct.pack_into('<hhhhf', raw, 4, r.choice([0, 0, 1]), r.randint(-2, 9), r.randint(-3, 20),
                                     r.choice([0, 1]), r.choice([0.0, 1.0, 0.5, -1.25, 2.0]))
                else:
                    for off in range(4, st, 4):
                        struct.pack_into('<f', raw, off, r.choice([0.0, 1.0, r.uniform(-300, 300), 1e-3]))
                    if sec == 12:
                        struct.pack_into('<i', raw, 0xc, r.randint(-10, 64))
                    if sec == 10:
                        struct.pack_into('<i', raw, 4, r.choice([0, 1]))
                out += bytes(raw)
            elif sec == 15:
                out += struct.pack('<3f', fl(), fl() if polar else 0.0, fl() if polar else 0.0)
            else:
                out += struct.pack(f'<{st // 4}f', *[fl() for _ in range(st // 4)])
        blob[sec] = out
    for _ in range(nl):
        typ = 0 if r.random() < 0.9 else 1
        kind = r.choice([1, 3, 4, 5, 7, 0, 2])
        nt = 8 if typ == 0 else 4
        first = len(tracks)
        for ch in range(nt):
            nk = r.choice([0, 1, 1, 2, 3, 5])
            if (ch == 0 and kind in (5, 7)) or ch == 1:     # interpolated content / anchors
                nk = r.choice([nk, 2, 3, 5])
            fk, fr = len(keys), r.randint(-3, 4)
            for _ in range(nk):
                keys.append((fr, r.choice([0, 1, 1]), r.randint(0, (5 if ch in (0, 7) else 7) - 1)))
                fr += r.choice([0, 1, 2, 5, 13])
            nlp, flp = r.choice([0, 0, 1, 2]), len(loops)
            for _ in range(nlp):
                st_ = r.randint(-2, 20)
                loops.append((st_, st_ + r.choice([0, 1, 3, 8, -2]), r.choice([0, 0, -1, 1, 2, 10, 40, st_ + 3])))
            tracks.append((ch, nk, fk, nlp, flp))
        layers.append((typ, kind, r.randint(-1, 9), r.randint(0, 5), nt, first, r.choice([0, 1]), 0))
    secs = {0: struct.pack('<2i', r.randint(0, 60), nl), 1: b''.join(struct.pack('<8h', *x) for x in layers),
            2: b''.join(struct.pack('<5h', *x) for x in tracks), 3: b''.join(struct.pack('<3h', *x) for x in keys),
            4: b''.join(struct.pack('<3h', *x) for x in loops)}
    secs.update(blob)
    body, offs = b'', []
    for i in range(24):
        offs.append(96 + len(body))
        body += secs.get(i, b'') if i != 23 else struct.pack('<i', 0)
        body += b'\0' * ((-len(body)) % 4)
    return struct.pack('<24i', *offs) + body + b'\0' * 64


class KeyframeScene:
    """One MtxEfcCtrl built natively (``Initialize`` + ``SetEffectData``) around a record, with
    synthetic base / target MtxObjCtrls; ``tick`` runs ``SetViewParam``, ``draw`` runs
    ``MtxEfcData::Draw`` with the graphics calls recorded."""

    def __init__(self, o, st):
        self.o, self.st = o, st
        o.clear_heap()
        o.set_applet(o.alloc(0x50000))
        rec = bytes.fromhex(st['record'])
        self.data = o.alloc(len(rec) + 16); o.write(self.data, rec)
        c = self.ctrl = o.alloc(0x200)
        o.call('_ZN10MtxEfcCtrl10InitializeEv', c)
        o.call('_ZN10MtxEfcCtrl13SetEffectDataEPci', c, self.data, 0)
        objs = []
        for ob in (st['base'], st['target']):
            if ob is None:
                objs.append(0)
                continue
            p = o.alloc(0x200)
            o.write(p + 0x1c, struct.pack('<ff', ob[0], ob[1])); o.write(p + 0x64, struct.pack('<ff', ob[2], ob[3]))
            objs.append(p)
        o.w64(c + 0x130, objs[0]); o.w64(c + 0x138, objs[1])
        (bx, by), (tx, ty) = st['caps']
        o.write(c + 0x140, struct.pack('<3f', bx, by, 0.0)); o.write(c + 0x14c, struct.pack('<3f', tx, ty, 0.0))
        o.write(c + 0x110, struct.pack('<ii', *st['view']))
        o.w8(c + 0x1b, st['nested'])
        self.nl = o.r32(c + 0x54, signed=True)
        self.G = o.alloc(0x800)
        self.M = o.alloc(0x40)
        o.write(self.M, struct.pack('<16f', 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))
        ref = o.r64(c + 0x100)
        o.anm_layer = {}
        for li in st['draw']['bound']:
            fake = o.alloc(0x200)
            o.anm_layer[fake] = li
            o.w64(ref + 0x20 * li, fake); o.w64(ref + 0x20 * li + 8, fake)

    def tick(self, frame):
        o, c = self.o, self.ctrl
        o.call(SVP, c + 0x40, o.r64(c + 0x108), frame, c, 0, o.r8(c + 0x1b))
        kp = o.r64(c + 0x108)
        return [o.read(kp + 0xb4 * i, 0xb4).hex() for i in range(self.nl)]

    def draw(self):
        o, c, dr = self.o, self.ctrl, self.st['draw']
        o.ops, o.G = [], self.G
        sp = STACK + STACK_SZ - 0x1000
        o.w64(sp, self.st['nested']); o.w64(sp + 8, 0xffffffff)          # stack: bool nested, int variant −1
        o.call(EDRAW, c + 0x40, self.G, o.r64(c + 0x100), o.r64(c + 0x108), c + 0x20,
               self.M if dr['matrix'] else 0, dr['flip'], dr['color'])
        ops, o.ops = o.ops, None
        return [list(x) for x in ops]


def _loop_limits(d, r):
    """Frames equal to some loop limits (the inclusive ``f <= limit`` boundary)."""
    lim = sorted({d.loop(t[4] + i)[2] for li in range(d.nlayers) for t in
                  (d.track(d.layer(li)[5] + c) for c in range(d.layer(li)[4])) for i in range(t[3])} - {0, -1})
    return r.sample(lim, min(3, len(lim)))


def kf_state(r):
    polar = r.random() < 0.5
    rec = gen_record(r, polar)
    d = K.EffectData(rec)
    kinds = {li: d.layer(li)[1] for li in range(d.nlayers)}
    return {'record': rec.hex(), 'needs_sine_table': polar,
            'view': list(r.choice([(640, 384), (640, 384), (641, 385), (0, 0), (-3, 7), (-4, 6), (1, -2)])),
            'base': None if r.random() < 0.1 else [r.uniform(-100, 700), r.uniform(-100, 500), r.choice([32.0, 0.0, 17.5]),
                                                    r.choice([48.0, 3.25])],
            'target': None if r.random() < 0.1 else [300.0, 200.0, 32.0, 48.0],
            'caps': [[10.0, 20.0], [30.0, 40.0]], 'nested': r.choice([0, 0, 0, 1]),
            'frames': r.sample(range(-3, 70), 8) + [0, 1, 2, r.choice([1, 2, 3, 10, 40])] + _loop_limits(d, r),
            'draw': {'bound': [li for li in range(d.nlayers) if kinds[li] != 4 and r.random() < 0.7],
                     'flip': r.choice([0, 0, 1, 2]), 'color': r.choice([0xffffffff, 0x80ff40c0, 0x12345678, 0xff000000]),
                     'matrix': r.choice([True, False])}}


def kf_model(st, sine: K.SineTable):
    d = K.EffectData(bytes.fromhex(st['record']))
    ov = lambda x: K.ObjView(*x) if x is not None else None
    v = K.View(st['view'][0], st['view'][1], ov(st['base']), ov(st['target']), tuple(st['caps'][0]),
               tuple(st['caps'][1]), bool(st['nested']), sine)
    kps = [K.KeyFrameParam() for _ in range(d.nlayers)]
    dr = st['draw']
    dc = K.DrawCtrl(st['view'][0], st['view'][1], flip=dr['flip'], color=dr['color'], nested=bool(st['nested']),
                    matrix=dr['matrix'], bound={li: True for li in dr['bound']})
    out_k, out_o = [], []
    for fr in st['frames']:
        K.set_view_param(d, kps, fr, v)
        out_k.append([bytes(k.b).hex() for k in kps])
        out_o.append([list(x) for x in K.draw_ops(d, kps, dc)])
    return out_k, out_o


def run_kf_case(o, r, sine):
    st = kf_state(r)
    sc = KeyframeScene(o, st)
    ak, ao = [], []
    for fr in st['frames']:
        ak.append(sc.tick(fr))
        ao.append(sc.draw())
    vec = {'case': 'effect_keyframe', 'state': st, 'expect': {'kps': ak, 'ops': ao}}
    try:
        mk, mo = kf_model(st, sine)
    except NotImplementedError as e:
        return None, [str(e)], vec
    probs = []
    for i, (a, m) in enumerate(zip(ak, mk)):
        if a != m:
            probs.append(f'frame {st["frames"][i]}: KeyFrameParam differs in layers '
                         f'{[li for li, (x, y) in enumerate(zip(a, m)) if x != y]}')
    for i, (a, m) in enumerate(zip(ao, mo)):
        if json.loads(json.dumps(a)) != json.loads(json.dumps(m)):
            probs.append(f'frame {st["frames"][i]}: draw ops differ: arm={a[:6]} model={m[:6]}')
    return not probs, probs, vec


def replay_kf(vec, sine=None):
    st = vec['state']
    if st.get('needs_sine_table') and sine is None:
        return None, ['needs the SinToDeg table (SineTable.from_so)']
    mk, mo = kf_model(st, sine or K.SineTable.approximate())
    ok = mk == vec['expect']['kps'] and json.loads(json.dumps(mo)) == vec['expect']['ops']
    return ok, [] if ok else ['mismatch']


def retail_trace(o, frames=6):
    """The opening's effect 7/72 on the real archives: per frame the lifecycle snapshot, every
    layer's KeyFrameParam and the draw call sequence (FieldClass+0xdbd0 identity in 2D mode)."""
    raw = os.path.join(PROJECT, 'Android', 'raw_obb')
    with open(os.path.join(raw, 'btlefc_sp.dat'), 'rb') as fh:
        efc = fh.read()
    with open(os.path.join(raw, 'btlanm_sp.dat'), 'rb') as fh:
        anm = fh.read()
    sc = Scene(o, [OPENING_PACKET, b'\\x57'], efc, anm, pools=(0x20, 0x100, 0x400), lang=1,
               view=dict(cam=(320.0, 192.0)))
    G = o.alloc(0x800)
    M = o.alloc(0x40)
    o.write(M, struct.pack('<16f', 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))
    out = []
    for _ in range(frames):
        sc.frame()
        s = sc.snapshot()
        s['kps'], s['objs'] = sc.kps(), sc.objs()
        c = o.r64(sc.A + 0x17438)
        ref = o.r64(c + 0x100)
        o.anm_layer = {o.r64(ref + 0x20 * li + 8): li for li in range(o.r32(c + 0x54)) if o.r64(ref + 0x20 * li + 8)}
        o.ops, o.G = [], G
        o.call('_ZN10MtxEfcCtrl4DrawER13MtxGraphics3DP8matrix44', c, G, M)
        s['ops'], o.ops = [list(x) for x in o.ops], None
        out.append(s)
    return out, o.null_faults()


def model_retail_trace(efc: bytes, anm: bytes, so: bytes, frames=6):
    """The same trace as ``retail_trace`` from the Python models alone (the archives and the .so's
    localisation / sine tables are read from your local files)."""
    tab = [list(struct.unpack_from('<6i', so, 0x319024 + 24 * i)) for i in range(13)]
    fx = L.FieldEffects(L.RawEffectArchive(efc), obj_pool=0x20, efc_pool=0x100, anm_pool=0x400, lang_table=tab,
                        lang=1, anime=L.RawAnimeArchive(anm), view=dict(cam=(320.0, 192.0)),
                        sine=K.SineTable.from_so(so))
    sc = L.Script(fx, [OPENING_PACKET, b'\x57'])
    out = []
    for n in range(frames):
        L.frame(fx, [sc], n)
        s = model_snapshot(fx, sc)
        s['kps'] = [[bytes(k.b).hex() for k in c.kps] for c in fx.efc_list]
        s['objs'] = [list(fx.actor_obj[i].pos) if fx.actor_obj[i] else None for i in range(13)]
        c = fx.efc_list[0]
        s['ops'] = [list(x) for x in K.draw_ops(c.data, c.kps, K.DrawCtrl(
            flip=0, color=0xffffffff, matrix=True, bound={li: c.anm[li] is not None for li in range(c.layers)}))]
        out.append(s)
    return out


def _sha256(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', choices=('diff', 'export-vectors', 'retail', 'trigger-clear', 'keyframe', 'draw',
                                    'export-keyframe-vectors', 'retail-trace'))
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    ap.add_argument('--n', type=int, default=200)
    ap.add_argument('--seed', type=int, default=20260928)
    ap.add_argument('--show', type=int, default=4)
    ap.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                  'effect_lifecycle_vectors.json'))
    args = ap.parse_args(argv)
    o = EffectOracle(args.so)
    if args.cmd == 'trigger-clear':
        res = trigger_clear(o)
        print('queue length after the loop for 0..32 queued triggers:', res)
        return 0 if all(x == 0 for x in res) else 1
    if args.cmd in ('keyframe', 'draw', 'export-keyframe-vectors'):
        with open(args.so, 'rb') as fh:
            sine = K.SineTable.from_so(fh.read())
        r = random.Random(args.seed)
        if args.cmd == 'export-keyframe-vectors':
            out = args.out if args.out.endswith('keyframe_vectors.json') else os.path.join(
                os.path.dirname(HERE), 'tests', 'fixtures', 'effect_keyframe_vectors.json')
            vecs = []
            while len(vecs) < args.n:
                ok, probs, vec = run_kf_case(o, r, sine)
                if ok is None:
                    continue
                if not ok:
                    raise SystemExit(f'model mismatch: {probs[:3]}')
                vecs.append(vec)
            with open(out, 'w') as fh:
                json.dump({'schema': KF_SCHEMA,
                           'about': 'Synthetic effect records evaluated by the ORIGINAL MtxEfcData::SetViewParam and '
                                    'MtxEfcData::Draw (libjniproxy.so arm64 under Unicorn): every KeyFrameParam byte and '
                                    'the graphics call sequence per frame; no game data.  Vectors with needs_sine_table '
                                    'use polar offsets and need the SinToDeg table of your own libjniproxy.so.',
                           'so_sha256': _sha256(args.so), 'seed': args.seed, 'vectors': vecs}, fh, separators=(',', ':'))
            print(f'wrote {len(vecs)} vectors to {out}')
            return 0
        bad = skipped = shown = 0
        for i in range(args.n):
            ok, probs, _vec = run_kf_case(o, r, sine)
            if ok is None:
                skipped += 1
            elif not ok:
                bad += 1
                if shown < args.show:
                    shown += 1
                    print(f'case {i}:', probs[:3])
        print(f'{args.n - bad - skipped}/{args.n - skipped} match (KeyFrameParam bytes and draw calls; '
              f'{skipped} not modelled: nested-effect draw)')
        return 1 if bad else 0
    if args.cmd == 'retail-trace':
        snaps, faults = retail_trace(o)
        for f, s in enumerate(snaps):
            print(f'frame {f}: event={s["event"]} kps={s["kps"]}')
            print('   ops', json.dumps(s['ops']))
        print('NULL' if faults else 'no NULL access')
        return 0
    if args.cmd == 'retail':
        snaps, faults = retail(o)
        for f, s in enumerate(snaps):
            print(f'frame {f}:', json.dumps({k: s[k] for k in ('event', 'records', 'ctrls', 'triggers')}))
        print('textures', snaps[-1]['textures'], 'NULL' if faults else 'no NULL access')
        return 0
    r = random.Random(args.seed)
    if args.cmd == 'diff':
        bad = shown = faults = 0
        for i in range(args.n):
            ok, probs, vec = run_case(o, r)
            faults += bool(ok and 'fault' in vec)
            if not ok:
                bad += 1
                if shown < args.show:
                    shown += 1
                    print(f'case {i}:', json.dumps(vec['state'])[:400])
                    for p in probs[:6]:
                        print('   ', p[:400])
        print(f'{args.n - bad}/{args.n} match ({faults} NULL dereferences in the original, model refused too)')
        return 1 if bad else 0
    vecs, skipped = [], 0
    while len(vecs) < args.n:
        ok, probs, vec = run_case(o, r)
        if not ok:
            raise SystemExit(f'model mismatch: {probs[:3]}')
        if 'fault' in vec:
            skipped += 1
            continue
        vecs.append(vec)
    with open(args.out, 'w') as fh:
        json.dump({'schema': SCHEMA,
                   'about': 'Synthetic field-effect scripts (0x25 / 0x26 / 0x32 / 0x57) run frame by frame through '
                            'the ORIGINAL MoveEvent → trigger clear → MoveEffect (libjniproxy.so arm64 under Unicorn); '
                            'synthetic effect archives, no game data.',
                   'so_sha256': _sha256(args.so), 'seed': args.seed, 'vectors': vecs}, fh, separators=(',', ':'))
    print(f'wrote {len(vecs)} vectors to {args.out} (skipped {skipped} NULL-dereference cases)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
