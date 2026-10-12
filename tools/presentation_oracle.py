#!/usr/bin/env python3
"""presentation_oracle.py — what the ORIGINAL FFD battle shows, frame by frame (research tool).

Builds on ``action_oracle.py``: the same synthetic battle states run through the original
``BattleClass::BattleScadule``, but presentation is native too — ``MovePos`` and the
``MtxObjCtrl`` movement, ``SetChrWaitAnim``, ``EffectPlay`` with the MtxEfcCtrl / MtxAnmCtrl /
MtxObjCtrl pools, the effect keyframes that drive actor objects (``SetViewParam``), and the
``IsBtlWait`` gate — in ``BattleClass::BattleMain``'s per-frame order:

    IsBtlWait → BattleScadule (when not waiting) → the 0x7db6 wait-pose refresh →
    MtxAnmManager::Exec → MtxObjManager::Exec → MtxEfcManager::Exec

After every frame it records, per actor object: the animation id and time of its controller,
the draw flag, the position, the facing flip, whether it is moving, and the effects playing.

Effects and animations come from an effect / animation archive: the user's own
``btlefc_sp.dat`` / ``btlanm_sp.dat`` for research runs (nothing derived from them is
exported), or synthetic archives for vectors.

Environment: ``FFD_LIBJNIPROXY`` (or ``--so``).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import battle_oracle as BO  # noqa: E402
import action_oracle as AO  # noqa: E402
from arm_harness import DEFAULT_SO  # noqa: E402
from ffd.battle import presentation as P  # noqa: E402

EXTRA = 0x2800_0000            # archives, pools, effect / anim controllers (32 MB)
EXTRA_SZ = 0x0200_0000
OBJ_STRIDE, EFC_STRIDE, ANM_STRIDE = 0x1b8, 0x168, 0xf0

#: presentation routines run natively on top of the action oracle's gameplay natives
PRES_NATIVE = (
    'MtxEfc', 'MtxAnm', 'MtxObj', '_Z13GetEfcManagerv', '_Z13GetObjManagerv', '_Z13GetAnmManagerv',
    'vector3', 'vector2', 'color4f', 'Rectf', 'CosToDeg', 'SinToDeg', 'MATH_ABS',
    '_ZN11BattleClass10EffectPlay', '_ZN11BattleClass7MovePos', '_ZN11BattleClass14SetChrWaitAnim',
    '_ZN11BattleClass16PlayAttackMotion', '_ZN11BattleClass16PlayAttackEffect',
    '_ZN11BattleClass16PlayActionEffect', '_ZN11BattleClass21PlayTargetMagicEffect',
    '_ZN11BattleClass15PlayMagicEffect', '_ZN11BattleClass22PlayMagicEffectInMagic',
    '_ZN11BattleClass19PlayThrowItemEffect', '_ZN11BattleClass13MoveActionPos',
    '_ZN11BattleClass11MoveBasePos', '_ZN11BattleClass20ChrActionMoveBasePos',
    '_ZN11BattleClass9IsBtlWait', '_ZN11BattleClass9IsObjMove', '_ZN11BattleClass12AllocObjCtrl',
    '_ZN11BattleClass11FreeObjCtrl', '_ZN11BattleClass12AllocEfcCtrl', '_ZN11BattleClass13ClsWaitEffect',
    '_ZN11BattleClass13PlayDamageEfc', '_ZN11BattleClass11PlayMissEfc', '_ZN11BattleClass10PlayStanEfc',
    '_ZN11BattleClass16PlaySystemEffect', '_ZN11BattleClass19PlayWeaponHitEffect',
    '_ZN11BattleClass22PlayWeaponAttackEffect', '_ZN11BattleClass20PlayMagicStartEffect',
    '_ZN11BattleClass15SetChrWaitMotion',
)
#: stays stubbed even when a pattern above matches: textures / images, palettes, sound, the
#: number and status displays (UI layers, not actor poses)
PRES_STUB = ('GetTexture', 'TextureManager', 'LoadCharaImage', 'ReadWeaponImage', 'IsWeaponAnimeSetOK',
             'ReadPackBufferImage', 'MtxAnmCtrl4Draw', 'MtxGraphics3D',
             'SetChrStatusDisp', 'SetChrStatusNoDisp', 'SetStatusPal', 'StartFlushPalette', 'SoundCtrl',
             'PaletteCtrl')


class PresOracle(BO.BattleOracle):
    """BattleOracle with the presentation layer native."""

    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path)
        self.uc.mem_map(EXTRA, EXTRA_SZ)
        self._xbrk = EXTRA
        self.present = False

    def is_native(self, name):
        if self.present:
            if any(s in name for s in PRES_STUB):
                return False
            if any(s in name for s in PRES_NATIVE):
                return True
        return super().is_native(name)

    def xalloc(self, n, align=16):
        a = (self._xbrk + align - 1) & ~(align - 1)
        if a + n > EXTRA + EXTRA_SZ:
            raise MemoryError('presentation region exhausted')
        self._xbrk = a + n
        return a

    def xreset(self):
        self.uc.mem_write(EXTRA, b'\0' * EXTRA_SZ)
        self._xbrk = EXTRA


class Stage:
    """The presentation side of one battle: archives, pools, real actor objects."""

    def __init__(self, o: PresOracle, efc: bytes, anm: bytes, pools=(32, 64, 1024)):
        self.o = o
        o.xreset()
        gc = o.GC
        o.retval['_Z7_MALLOCi'] = lambda a: o.xalloc(max(16, a[0] & 0xffffffff))
        o.retval['_Znam'] = o.retval['_Znwm'] = o.retval['_Z7_MALLOCi']
        self.efc = o.xalloc(len(efc) + 16)
        o.write(self.efc, efc)
        o.w64(gc + 0x4dea8, self.efc)
        self.anm = o.xalloc(len(anm) + 16)
        o.write(self.anm, anm)
        o.w64(gc + 0x4dea0, self.anm)
        o.present = True
        try:
            o.call('_ZN18MtxObjectAllocaterI10MtxAnmCtrlE6CreateEi', gc + 0x17410, pools[2])
            o.call('_ZN18MtxObjectAllocaterI10MtxObjCtrlE6CreateEi', gc + 0x17460, pools[0])
            o.call('_ZN18MtxObjectAllocaterI10MtxEfcCtrlE6CreateEi', gc + 0x17438, pools[1])
        finally:
            o.present = False
        self.pool = {k: o.r64(gc + off + 0x20) for k, off in (('obj', 0x17460), ('efc', 0x17438), ('anm', 0x17410))}
        self.tex = o.xalloc(0x4000)
        o.retval['_Z10GetTexturei'] = lambda a: self.tex + (a[0] & 0xff) * 0x40
        o.retval['_ZN11BattleClass15ReadWeaponImageEii'] = 0xFFFFFFFF
        self.evctrl = o.xalloc(0x100)
        # archive offsets → (bank, entry)
        self.efc_index = {}
        nb = struct.unpack_from('<i', efc, 0)[0]
        for b in range(nb):
            bo = struct.unpack_from('<i', efc, 4 + 4 * b)[0]
            ne = struct.unpack_from('<i', efc, bo)[0]
            for e in range(ne):
                eo = struct.unpack_from('<i', efc, bo + 4 + 4 * e)[0]
                self.efc_index[self.efc + bo + eo] = (b, e)

    def take_obj(self):
        """A pool object linked like SetBtlPlayerParam does (free list → active list)."""
        o, mgr = self.o, self.o.GC + 0x17460
        ob = o.r64(mgr + 0x10)
        if not ob:
            raise MemoryError('object pool empty')
        o.w64(mgr + 0x10, o.r64(ob + 8))
        o.w64(ob + 8, 0)
        head, tail = o.r64(mgr), o.r64(mgr + 8)
        if head == 0:
            o.w64(mgr, ob)
            prev = 0
        else:
            o.w64(tail + 8, ob)
            prev = tail
        o.w64(mgr + 8, ob)
        o.w64(ob + 0x10, prev)
        o.w8(ob, 1)
        o.w8(ob + 0x18, 0)
        o.w8(ob + 0x19, 1)
        return ob

    def attach(self, actors, slot_obj_fields):
        """Give every present actor a real pool object carrying the scenario's object fields."""
        o = self.o
        self.objs = {}
        for s, x in actors.items():
            old = o.r64(o.actor(s) + 0x648)
            if not old:
                continue
            ob = self.take_obj()
            o.present = True
            try:
                o.call('_ZN10MtxObjCtrl10InitializeEv', ob)
            finally:
                o.present = False
            for off, n in slot_obj_fields:
                o.write(ob + off, o.read(old + off, n))
            o.w64(o.actor(s) + 0x648, ob)
            self.objs[s] = ob

    def effects(self):
        """(bank, entry, elapsed) of every active effect controller."""
        o, out = self.o, []
        c = o.r64(o.GC + 0x17438)
        n = 0
        while c and n < 256:
            rec = o.r64(c + 0x48)                      # MtxEfcData at +0x40: +8 = the record
            out.append((self.efc_index.get(rec, ('?', hex(rec))), round(struct.unpack('<f', o.read(c + 0x34, 4))[0], 2)))
            c = o.r64(c + 8)
            n += 1
        return out

    def snapshot(self):
        o, out = self.o, {}
        for s, ob in self.objs.items():
            pos = struct.unpack('<ff', o.read(ob + 0x28, 8))
            out[s] = dict(anim=o.r32(ob + 0x70 + 0x84, signed=True), ovr=o.r32(ob + 0x70 + 0x8c, signed=True),
                          t=round(struct.unpack('<f', o.read(ob + 0x70 + 0x88, 4))[0], 3),
                          vis=o.r8(ob + 0x8e), on=o.r8(ob + 0x19), x=round(pos[0], 2), y=round(pos[1], 2),
                          flip=o.r32(ob + 0x40, signed=True), moving=o.r8(ob + 0x178),
                          hp=o.r32(o.actor(s) + 0x30, signed=True), st=hex(o.r32(o.actor(s) + 0xb4)))
        return out


def frame(o: PresOracle, stage: Stage):
    """One BattleMain frame (gameplay gate + presentation execs)."""
    bc, gc = o.BC, o.GC
    o.present = True
    try:
        wait = o.call(o.syms['_ZN11BattleClass9IsBtlWaitEv'], bc, max_ins=20_000_000) & 1
        if not wait:
            o.call(o.syms['_ZN11BattleClass13BattleScaduleEv'], bc, max_ins=20_000_000)
        calls = list(o.calls)
        if o.r8(bc + 0x7db6):
            if not (o.call(o.syms['_ZN13MtxEfcManager17IsNotCheckPlayingEv'], gc + 0x17438) & 1):
                for s in range(13):
                    a = o.actor(s)
                    if o.r8(a) and not o.r8(a + 0x504):
                        o.call(o.syms['_ZN11BattleClass14SetChrWaitAnimER6BTLACT'], bc, a)
                        calls += o.calls
                o.w8(bc + 0x7db6, 0)
        o.call(o.syms['_ZN13MtxAnmManager4ExecEv'], gc + 0x17410)
        o.call(o.syms['_ZN13MtxObjManager4ExecEv'], gc + 0x17460)
        o.call(o.syms['_ZN15MtxEfcEventCtrl10InitializeEv'], stage.evctrl)
        o.call(o.syms['_ZN13MtxEfcManager4ExecEP15MtxEfcEventCtrl'], gc + 0x17438, stage.evctrl)
        calls += o.calls
    finally:
        o.present = False
    return wait, calls


OBJ_FIELDS = ((0x1c, 8), (0x28, 8), (0x64, 8), (0xb0, 8), (0x8e, 1))

# ----------------------------------------------------------------- curated scenes ----
CURATED = ('attack', 'attack_unarmed', 'attack_dual', 'enemy_attack', 'magic', 'cure', 'item', 'ko', 'defend',
           'victory', 'escape', 'entry')


def _calm(x):
    """A healthy idle actor: no status, no special state, no reaction pending."""
    x.status = 0
    x.state = 0
    x.result = 0
    x.act = 0
    x.b[0x628] = 0
    x.b[0x629] = 0
    x.b[0x62f] = 0
    x.set32(0x638, 0)
    x.set32(0x28, 10)                                    # level
    x.set32(0x2c, 500); x.set32(0x30, 500)               # max HP / HP
    x.set32(0x34, 60); x.set32(0x38, 60)                 # max MP / MP
    for off, v in ((0x3c, 20), (0x40, 15), (0x44, 15), (0x48, 15), (0x68, 15), (0x4c, 20), (0x50, 0),
                   (0x54, 100), (0x58, 0), (0x5c, 0), (0x60, 0), (0x64, 0), (0x6c, 0), (0x70, 0), (0x74, 0),
                   (0x78, 0), (0x7c, 0), (0x80, 0), (0x84, 0), (0x88, 0), (0x8c, 0), (0x90, 0), (0x94, 0),
                   (0x98, 0), (0x9c, 0), (0xa0, 0), (0xa4, 0), (0xa8, 100), (0xac, 0), (0xb0, 0),
                   (0x138, 16), (0x13c, 100), (0x140, 32), (0x144, 32), (0x148, 100), (0x14c, 32), (0x150, 100),
                   (0x154, 0), (0x158, 0), (0x200, 0), (0x21c, 0), (0x220, 0), (0x258, 0), (0x25c, 0),
                   (0xc4, 0), (0xc8, 0), (0xcc, 0), (0xd0, 0), (0xd4, 0), (0xd8, 0), (0xdc, 0), (0xe0, 0), (0xe4, 0)):
        x.set32(off, v)


def curated(kind, seed=0, party=4, weapon=1, weapon2=0):
    """A readable battle: ``party`` members at their layout-0 base positions (SetPlayerBasePos /
    SetBtlPlayerParam), two monsters at formation positions, the user's retail item / magic /
    command tables, one action pending from its first step."""
    R = AO.retail_data()
    r = random.Random(seed)
    bt, actors = AO.base_battle(r)
    from ffd.battle import actor as A
    from ffd.battle.commands import Command
    bt.items = {i: A.Item(bytearray(b)) for i, b in R['items'].items()}
    bt.magic = {i: A.Magic(bytearray(b)) for i, b in R['magic'].items()}
    bt.commands = {i: Command(bytearray(b)) for i, b in R['commands'].items()}
    bt.party_count = party
    bt.phase = 2
    bt.control_flags = 0
    bt.move_results = []
    for s, x in actors.items():
        x.present = int(s < party or s in (5, 6))
        _calm(x)
        if s < 5:
            bx, by = 400 + 12 * s, 80 + (210 // party) * s
            box = (32.0, 48.0)
        else:
            bx, by = (140, 116) if s == 5 else (60, 180)
            box = (64.0, 64.0)
        x.set32(0x63c, bx)
        x.set32(0x640, by)
        object.__setattr__(x, 'obj_visible', 1)
        object.__setattr__(x, 'obj_size', (32.0, 48.0))
        object.__setattr__(x, 'obj_box', box)
        object.__setattr__(x, 'obj_pos', [float(bx), float(by), float(bx), float(by)])
        if s < 5:
            x.b[0x628] = 1                               # animated model (SetBtlPlayerModel)
            x.set32(0x160, 1)                            # first pass uses hand 0 (SetUseWeaponParam)
            x.set32(0x164, weapon)
            x.set32(0x168, weapon2)
            x.set32(0x16c, int(weapon != 0))
            x.set32(0x170, int(weapon2 != 0))
        if x.member is not None:
            x.member.put(0x4e, weapon, 'i16')
            x.member.put(0x50, weapon2, 'i16')
    bt.enemy_count = 2
    allp = [x for x in actors.values() if x.present]
    a = actors[0]
    tgt = actors[5]
    ally = actors[1]

    def command(x, cid, typ, ident, mode, target, passes=1):
        x.set32(0x418, cid)
        x.set32(0x41c, 0)
        x.set32(0x420, passes)
        for p in range(passes):
            x.set32(0x424 + 4 * p, ident)
            x.set32(0x434 + 4 * p, mode)
            x.set_ptr(0x448 + 8 * p, target)
        x.set32(0x468, typ)
        x.set32(0x46c, ident)
        x.set32(0x474, cid)
        x.set32(0x4d0, typ)
        AO.start_record(bt, x, 10)

    if kind.startswith('attack'):
        command(a, 1, 0, 0, 4, tgt, 2 if kind == 'attack_dual' else 1)
    elif kind == 'magic':
        command(a, 7, 1, 25, 4, tgt)                     # Black Magic: Fire on the first monster
    elif kind == 'cure':
        ally.set32(0x30, 200)
        command(a, 6, 1, 1, 0, ally)                     # White Magic: Cure on member 1
    elif kind == 'item':
        ally.set32(0x30, 200)
        a.set32(0x470, 420)                              # Potion (item 420 -> magic 298)
        bt.bag = {420: 5}
        command(a, 2, 2, 420, 0, ally)                   # the item id; ChrActionMagic swaps in its spell
    elif kind == 'defend':
        command(a, 3, 0, 0, 0, a)
    elif kind == 'victory':                              # BattleScaduleWin from its first step
        for s in (5, 6):
            actors[s].present = 0
        bt.phase, bt.phase_step, bt.bsc_x6e7b = 3, 0, 1
        object.__setattr__(a, 'obj_pos', [400.0, 80.0, 377.0, 80.0])   # still forward after its action
        actors[2].status |= 0x400                        # confused: steps to 376 + 12·slot instead of home
        actors[3].status |= 0x80                         # KO: stays down
    elif kind == 'escape':                               # BattleScaduleEscape from its first step
        bt.phase, bt.phase_step = 5, 0
        actors[3].status |= 0x80
    elif kind == 'entry':                                # AppearBtlCharacter, then phase 1 (wait poses)
        bt.phase, bt.phase_step = 1, 0
        actors[2].status |= 0x400
        actors[3].status |= 0x80
        actors[6].b[0x628] = 1
    elif kind in ('enemy_attack', 'ko'):
        m = actors[5]
        if kind == 'ko':
            ally.set32(0x30, 1)
        bt.play_action = 1
        m.set32(0x50, 20)                                # enemy power (physical = v << 6)
        m.set32(0x468, 1)
        m.set32(0x434, 0)
        m.set_ptr(0x448, ally)
        m.set32(0x41c, 0)
        AO.start_record(bt, m, 0x12)
    return bt, actors, kind


def run(o, kind, seed, efc, anm, frames=200, verbose=True):
    r = random.Random(seed)
    if kind in CURATED:
        w = {'attack_unarmed': (0, 0), 'attack_dual': (1, 1)}.get(kind, (1, 0))
        bt, actors, kind = curated(kind, seed, weapon=w[0], weapon2=w[1])
    else:
        bt, actors, kind = AO.scenario(r, kind)
    addr, used, mpos = AO.install_action(o, bt, actors)
    o.w8(o.BC + 0x6e7b, bt.bsc_x6e7b)                   # the victory-pose flag (not part of the action install)
    stage = Stage(o, efc, anm)
    stage.attach(actors, OBJ_FIELDS)
    saved = o.native
    o.native = saved + AO.action_natives(o)
    o.retval.pop(AO.MOVEPOS, None)
    timeline = []
    try:
        if kind == 'entry':
            o.present = True
            try:
                o.call(o.syms['_ZN11BattleClass18AppearBtlCharacterEv'], o.BC, max_ins=20_000_000)
            finally:
                o.present = False
        prev = stage.snapshot()
        prev_fx = []
        for f in range(frames):
            wait, calls = frame(o, stage)
            snap = stage.snapshot()
            fx = stage.effects()
            names = [BO.demangle(n) for n, _a in calls if n != BO.A_GETRAND]
            timeline.append((f, wait, snap, fx, names))
            if verbose:
                strip = lambda d: {k: v for k, v in d.items() if k != 't'}
                ch = {s: v for s, v in snap.items() if strip(prev.get(s, {})) != strip(v)}
                fxs = ' '.join(f'{b}/{e}@{t:g}' for (b, e), t in fx) if all(isinstance(k, tuple) for k, _ in fx) else str(fx)
                parts = []
                for s, v in ch.items():
                    parts.append(f"A{s}:a{v['anim']}t{v['t']:g}{'' if v['vis'] else ' hid'} ({v['x']:g},{v['y']:g})"
                                 f"{' mv' if v['moving'] else ''}{' f' + str(v['flip']) if v['flip'] else ''}"
                                 f"{' hp' + str(v['hp']) if prev and prev[s]['hp'] != v['hp'] else ''}")
                if parts or (fx and (prev_fx != [k for k, _ in fx])):
                    print(f'f{f:3d} {"W" if wait else " "} [{fxs}] ' + '  '.join(parts))
                prev_fx = [k for k, _ in fx]
            prev = snap
            if kind not in ('victory', 'escape', 'entry') and f > 5 and AO.quiet_now(o) and not fx \
                    and not any(v['moving'] for v in snap.values()):
                break
    finally:
        o.native = saved
    return bt, actors, kind, timeline


# ====================================================================== unit families ====
#: one original routine at a time — everything they call that is not listed is a logged stub
WAIT_NATIVE = ('_ZN11BattleClass14SetChrWaitAnimER6BTLACT', '_ZN11BattleClass16SetChrStatusDispER6BTLACT',
               '_ZN11BattleClass18SetChrStatusNoDispER6BTLACT',
               '_ZN10MtxAnmCtrl10SetAnimeIDEi')
MOVE_NATIVE = ('_ZN11BattleClass7MovePosER6BTLACTiiii', '_ZN10MtxObjCtrl7SetMoveEfffii',
               '_ZN10MtxAnmCtrl10SetAnimeIDEi', '_ZN10MtxObjCtrl4ExecEv', '_ZN10MtxAnmCtrl4ExecEv',
               '_ZN10MtxObjCtrl11UpdateParamEv', 'vector3', 'color4f', '_Z8MATH_ABSi')
WAIT_HOOKS = {'_ZN11BattleClass12SetStatusPalER6BTLACT': 'SetStatusPal',
              '_ZN11BattleClass10EffectPlayEiiP10MtxObjCtrlS1_iii': 'EffectPlay',
              '_ZN10MtxEfcCtrl8FinalizeEv': 'Finalize', '_ZN10MtxEfcCtrl10InitializeEv': 'Initialize'}


class UnitOracle(BO.BattleOracle):
    """The original presentation routines one at a time on synthetic memory."""

    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=())

    def run(self, native, sym, *args):
        self.native = native
        try:
            return self.call(sym, *args)
        finally:
            self.native = ()


_patch = P.patch
SCHEMA, WAIT_ACTOR = P.SCHEMA, P.WAIT_ACTOR


def _f(v):
    return struct.pack('<f', v).hex()


def _i(v, n=4):
    return (v & ((1 << (8 * n)) - 1)).to_bytes(n, 'little').hex()


def _rand_obj(r, moving_ok=True):
    """Object fields a scene starts from (raw bytes, floats included, so vectors are exact)."""
    fl = lambda: r.choice([0.0, 400.0, 376.0, 140.0, r.uniform(-50, 700), round(r.uniform(0, 640), 1), -0.0, 1e-3])
    f = [(0x19, _i(1, 1)), (0x1a, _i(r.choice([1, 1, 1, 0]), 1)), (0x1c, _f(fl()) + _f(fl())),
         (0x28, _f(fl()) + _f(fl()) + _f(r.choice([0.0, 0.0, 3.5]))),
         (0x34, _f(r.choice([0.0, 0.0, -2.0, 1.5])) + _f(r.choice([0.0, 0.0, 4.0])) + _f(0.0)),
         (0x40, _i(r.choice([0, 1, 2, 3, 8, 9, 0x80000001]))),
         (0x44, _f(1.0) + _f(r.choice([1.0, 0.5])) + _f(r.choice([1.0, 0.25])) + _f(r.choice([1.0, 0.0, 0.75]))),
         (0x54, _f(r.choice([0.0, 0.0, 90.0]))), (0x58, _f(1.0) + _f(r.choice([1.0, 2.0])) + _f(1.0)),
         (0x64, _f(32.0) + _f(48.0)), (0x70 + 0x1a, _i(r.choice([1, 1, 0]), 1)),
         (0x70 + 0x1e, _i(r.choice([1, 0]), 1)), (0x70 + 0x1f, _i(r.choice([0, 1]), 1)),
         (0x70 + 0x84, _i(r.choice([0, 1, 4, 7, 13, -1]))), (0x70 + 0x88, _f(r.choice([0.0, 3.0, 17.5]))),
         (0x70 + 0x8c, _i(-1)), (0x70 + 0x94, _f(r.choice([1.0, 1.0, 0.5, 2.0]))),
         (0x170, _i(r.choice([0, 0, 1]), 1)), (0x19c, _i(-1)), (0x1b0, _i(r.randint(0, 50)))]
    if moving_ok and r.random() < 0.25:
        f += [(0x178, _i(1, 1)), (0x17c, _i(r.randint(0, 3))), (0x180, _i(r.randint(1, 4))),
              (0x184, _f(fl()) + _f(fl()) + _f(0.0)), (0x190, _f(fl()) + _f(fl()) + _f(0.0)),
              (0x19c, _i(r.choice([-1, 0, 13])))]
    return f


# ----------------------------------------------------------------------- wait ----
def wait_state(r):
    """A random actor / object / effect-list state for SetChrWaitAnim."""
    bits_st = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 0, 1, 2, 3)
    bits_sw = (0, 1, 17, 20, 23, 24, 25, 28, 29)
    st = sum(1 << b for b in r.sample(bits_st, r.choice([0, 0, 1, 1, 2, 3, 4])))
    sw = sum(1 << b for b in r.sample(bits_sw, r.choice([0, 0, 0, 1, 1, 2])))
    n_active = r.choice([0, 1, 2, 3])
    n = n_active + 2
    active = r.sample(range(1, n + 1), n_active)
    holds = r.random() < 0.4 and n_active > 0
    actor = [(0x00, _i(r.choice([1, 1, 1, 1, 0]), 1)), (0x14, _i(r.choice([0, 0, 1]))), (0xb4, _i(st)),
             (0xb8, _i(sw)), (0xbd, _i(r.choice([0, 0, 0, 0x80, 0x7f]), 1)), (0xc1, _i(r.choice([0, 0, 0, 1, 2]), 1)),
             (0xc3, _i(r.choice([0, 0, 0, 0, 1]), 1)), (0x17c, _i(r.choice([0, 3, -1]))),
             (0x188, _i(r.choice(active) if holds else 0, 8)),
             (0x190, _i(r.choice([0, 0, 1, 5, -1]))), (0x194, _i(r.randint(0, 9))), (0x198, _i(r.choice([0, 1, -1]))),
             (0x504, _i(r.choice([0, 0, 0, 0, 1]), 1)), (0x505, _i(r.choice([0, 1]), 1)),
             (0x628, _i(r.choice([1, 1, 0]), 1)), (0x629, _i(r.choice([0, 0, 0, 0, 0, 0, 1]), 1)),
             (0x62a, _i(r.choice([0, 1]), 1)), (0x62b, _i(r.choice([0, 1]), 1)),
             (0x638, _i(r.choice([0, 0, 2, 5, 12]))), (0x834, _i(r.choice([0, 1]), 1)),
             (0x838, _i(r.randint(0, 11))), (0x83c, _i(r.choice([0, 1]), 1))]
    return {'actor': actor, 'obj': _rand_obj(r, moving_ok=False), 'control_flags': r.choice([0, 1, 1, 3, 2]),
            'efc': {'n': n, 'active': active,
                    'flags': {str(k): [r.choice([0, 1]), r.choice([0, 1]), r.choice([0, 0, 1])] for k in range(1, n + 1)},
                    'play': r.choice([0, n - 1, n])}}


def wait_arm(o: UnitOracle, st):
    """Run SetChrWaitAnim on the state; returns the observable result."""
    o.reset()
    bc = o.BC
    a = o.actor(0)
    ob = o.alloc(OBJ_STRIDE)
    buf = bytearray(BO.BTLACT_SIZE if hasattr(BO, 'BTLACT_SIZE') else 0x840)
    _patch(buf, st['actor'])
    e = st['efc']
    n = e['n']
    ctrls = {k: o.alloc(EFC_STRIDE) for k in range(1, n + 1)}
    addr2k = {v: k for k, v in ctrls.items()}
    tok = int.from_bytes(buf[0x188:0x190], 'little')
    buf[0x188:0x190] = (ctrls[tok] if tok else 0).to_bytes(8, 'little')
    o.write(a, buf)
    obuf = bytearray(OBJ_STRIDE)
    _patch(obuf, st['obj'])
    o.write(ob, obuf)
    o.w64(a + 0x648, ob)
    o.w8(bc + 0x7dec, st['control_flags'])
    mgr = o.GC + 0x17438
    act = e['active']
    free = [k for k in range(1, n + 1) if k not in act]
    for i, k in enumerate(act):
        c = ctrls[k]
        o.w64(c + 8, ctrls[act[i + 1]] if i + 1 < len(act) else 0)
        o.w64(c + 0x10, ctrls[act[i - 1]] if i else 0)
    for i, k in enumerate(free):
        o.w64(ctrls[k] + 8, ctrls[free[i + 1]] if i + 1 < len(free) else 0)
    o.w64(mgr, ctrls[act[0]] if act else 0)
    o.w64(mgr + 8, ctrls[act[-1]] if act else 0)
    o.w64(mgr + 0x10, ctrls[free[0]] if free else 0)
    for k, (f18, f1c, f2c) in e['flags'].items():
        c = ctrls[int(k)]
        o.w8(c + 0x18, f18); o.w8(c + 0x1c, f1c); o.w32(c + 0x2c, f2c)
    log = []

    def effect_play(args):
        from unicorn.arm64_const import UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X7
        x5, x6, x7 = (BO.s32(o.uc.reg_read(rg)) for rg in (UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X7))
        log.append(('EffectPlay', BO.s32(args[1]), BO.s32(args[2]), x5, x6, x7))
        assert args[3] == ob and args[4] == 0
        return ctrls[e['play']] if e['play'] else 0

    o.retval['_ZN11BattleClass10EffectPlayEiiP10MtxObjCtrlS1_iii'] = effect_play
    o.retval['_Z13GetEfcManagerv'] = mgr
    try:
        o.run(WAIT_NATIVE, '_ZN11BattleClass14SetChrWaitAnimER6BTLACT', bc, a)
    finally:
        o.retval.pop('_ZN11BattleClass10EffectPlayEiiP10MtxObjCtrlS1_iii', None)
        o.retval.pop('_Z13GetEfcManagerv', None)
    hooks = []
    for name, args in o.calls:
        h = WAIT_HOOKS.get(name)
        if h == 'EffectPlay':
            hooks.append(list(log.pop(0)))
        elif h == 'SetStatusPal':
            assert args[1] == a
            hooks.append([h])
        elif h:
            hooks.append([h, addr2k[args[0]]])

    def walk(p, link):
        out = []
        while p and len(out) <= n:
            out.append(addr2k[p])
            p = o.r64(p + link)
        return out

    after = bytearray(o.read(a, 0x840))
    p = int.from_bytes(after[0x188:0x190], 'little')
    after[0x188:0x190] = (addr2k[p] if p else 0).to_bytes(8, 'little')
    return {'actor': [after[off:off + k].hex() for off, k in WAIT_ACTOR],
            'obj': o.read(ob, OBJ_STRIDE).hex(), 'hooks': hooks,
            'active': walk(o.r64(mgr), 8), 'tail': addr2k.get(o.r64(mgr + 8), 0), 'free': walk(o.r64(mgr + 0x10), 8),
            'flags': {str(k): [o.r8(c + 0x18), o.r8(c + 0x1c), o.r32(c + 0x2c)] for k, c in ctrls.items()}}


# ----------------------------------------------------------------------- move ----
def move_state(r):
    obj = _rand_obj(r)
    cur = r.choice([400, 376, 388, 140, 680, 0, r.randint(-40, 700)])
    x = r.choice([cur, cur - 24, cur + 24, cur + 26, 680, 400, r.randint(-40, 700), cur - 11, cur + 11])
    y = r.choice([80, 132, 184, r.randint(-10, 380)])
    pos = [float(cur) + r.choice([0.0, 0.0, 0.5, -0.25, 0.75, 0.3, -0.7]), float(r.choice([y, y, y, y + 1, y - 0.5]))]
    obj.append((0x28, _f(pos[0]) + _f(pos[1]) + _f(r.choice([0.0, 2.0]))))
    return {'actor': [(0x14, _i(r.choice([0, 0, 1]))), (0xb9, _i(r.choice([0, 0, 0, 4, 3]), 1)),
                      (0x628, _i(r.choice([0, 1]), 1))],
            'obj': obj, 'call': [x, y, r.choice([-1, -1, -1, 0, 1, 2, 3, 7, -5]), r.choice([-1, 0, 0, 14, 9, 1])],
            'frames': r.choice([0, 1, 2, 3, 5, 9])}


def move_arm(o: UnitOracle, st):
    o.reset()
    a = o.actor(0)
    ob = o.alloc(OBJ_STRIDE)
    buf = bytearray(0x840)
    _patch(buf, st['actor'])
    o.write(a, buf)
    obuf = bytearray(OBJ_STRIDE)
    _patch(obuf, st['obj'])
    o.write(ob, obuf)
    o.w64(a + 0x648, ob)
    x, y, fr, end = st['call']
    ret = o.run(MOVE_NATIVE, '_ZN11BattleClass7MovePosER6BTLACTiiii', o.BC, a, x, y, fr, end) & 0xffffffff
    out = [o.read(ob, OBJ_STRIDE).hex()]
    for _ in range(st['frames']):
        o.run(MOVE_NATIVE, '_ZN10MtxObjCtrl4ExecEv', ob)
        out.append(o.read(ob, OBJ_STRIDE).hex())
    return {'ret': ret & 1, 'obj': out}


# ------------------------------------------------------------------- objlayer ----
def objlayer_state(r):
    """An effect record (kind-3 layers likely), objects bound to some layers, frames to evaluate."""
    import effect_oracle as EO
    st = EO.kf_state(r)
    from ffd.effects import keyframe as K
    rec = bytearray.fromhex(st['record'])
    s8 = struct.unpack_from('<i', rec, 4 * 8)[0]
    for i in range(6):                                  # animation speeds that need the fused multiply-add
        if r.random() < 0.6:
            struct.pack_into('<f', rec, s8 + 16 * i + 12, r.choice([0.1, 1 / 3, 0.85, 1.7, -0.3, 0.55]))
    st['record'] = rec.hex()
    d = K.EffectData(bytes(rec))
    st['draw'] = {'bound': [], 'flip': 0, 'color': 0xffffffff, 'matrix': False}
    binds = {}
    for li in range(d.nlayers):
        if r.random() < 0.75:
            binds[str(li)] = r.choice(['base', 'target', 'fresh', 'fresh', 'shared'])
    st['binds'] = binds
    st['objs'] = {'base': _rand_obj(r, False), 'target': _rand_obj(r, False), 'shared': _rand_obj(r, False)}
    st['fresh'] = {li: _rand_obj(r, False) for li, how in binds.items() if how == 'fresh'}
    if st['base'] is None:
        binds = {k: v for k, v in binds.items() if v != 'base'}
    if st['target'] is None:
        binds = {k: v for k, v in binds.items() if v != 'target'}
    st['binds'] = binds
    return st


def objlayer_arm(eo, st):
    import effect_oracle as EO
    sc = EO.KeyframeScene(eo, st)
    c = sc.ctrl
    ref = eo.r64(c + 0x100)
    base, target = eo.r64(c + 0x130), eo.r64(c + 0x138)
    objs = {}
    for name, fields in st['objs'].items():
        if name == 'base' and base:
            p = base
        elif name == 'target' and target:
            p = target
        elif name == 'shared':
            p = eo.alloc(OBJ_STRIDE)
        else:
            continue
        buf = bytearray(eo.read(p, OBJ_STRIDE))
        keep = buf[0x1c:0x24], buf[0x64:0x6c]
        _patch(buf, fields)
        if name != 'shared':
            buf[0x1c:0x24], buf[0x64:0x6c] = keep             # anchors keep the scene's geometry
        eo.write(p, buf)
        objs[name] = p
    for li, fields in st['fresh'].items():
        p = eo.alloc(OBJ_STRIDE)
        buf = bytearray(OBJ_STRIDE)
        _patch(buf, fields)
        eo.write(p, buf)
        objs['fresh' + li] = p
    names = {}
    for li, how in st['binds'].items():
        key = 'fresh' + li if how == 'fresh' else how
        eo.w64(ref + 0x20 * int(li) + 0x18, objs[key])
        names[key] = objs[key]
    out = []
    for fr in st['frames']:
        sc.tick(fr)
        out.append({k: eo.read(p, OBJ_STRIDE).hex() for k, p in sorted(names.items())})
    return out


# ------------------------------------------------------------------- driver ----
FAMILIES = ('wait', 'move', 'objlayer')


def run_unit(family, o, eo, r, sine):
    if family == 'wait':
        st = wait_state(r)
        arm, model = wait_arm(o, st), P.model_wait(st)
    elif family == 'move':
        st = move_state(r)
        arm, model = move_arm(o, st), P.model_move(st)
    else:
        st = objlayer_state(r)
        arm, model = objlayer_arm(eo, st), P.model_objlayer(st, sine)
    return arm == model, {'case': f'presentation_{family}', 'state': st, 'expect': arm}, model


def _diff(a, m, path=''):
    if isinstance(a, dict) and isinstance(m, dict):
        for k in sorted(set(a) | set(m), key=str):
            r = _diff(a.get(k), m.get(k), f'{path}.{k}')
            if r:
                return r
        return None
    if isinstance(a, list) and isinstance(m, list) and len(a) == len(m):
        for i, (x, y) in enumerate(zip(a, m)):
            r = _diff(x, y, f'{path}[{i}]')
            if r:
                return r
        return None
    if a != m:
        if isinstance(a, str) and isinstance(m, str) and len(a) == len(m):
            d = [i // 2 for i in range(0, len(a), 2) if a[i:i + 2] != m[i:i + 2]]
            return f'{path}: bytes differ at {[hex(x) for x in d[:12]]}'
        return f'{path}: arm={str(a)[:200]} model={str(m)[:200]}'
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=('trace', 'diff', 'export-vectors'))
    ap.add_argument('--kind', default='cmd')
    ap.add_argument('--family', choices=FAMILIES + ('all',), default='all')
    ap.add_argument('--n', type=int, default=200)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--frames', type=int, default=200)
    ap.add_argument('--show', type=int, default=3)
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    ap.add_argument('--efc')
    ap.add_argument('--anm')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                  'battle_presentation_vectors.json'))
    a = ap.parse_args(argv)
    if a.cmd == 'trace':
        if not (a.efc and a.anm):
            ap.error('trace needs --efc and --anm (your own btlefc_sp.dat / btlanm_sp.dat)')
        o = PresOracle(a.so)
        efc, anm = open(a.efc, 'rb').read(), open(a.anm, 'rb').read()
        run(o, a.kind, a.seed, efc, anm, a.frames)
        return 0
    import effect_oracle as EO
    from ffd.effects import keyframe as K
    o, eo = UnitOracle(a.so), EO.EffectOracle(a.so)
    with open(a.so, 'rb') as fh:
        sine = K.SineTable.from_so(fh.read())
    fams = FAMILIES if a.family == 'all' else (a.family,)
    r = random.Random(a.seed or 20261007)
    if a.cmd == 'diff':
        bad = 0
        for fam in fams:
            nb = shown = 0
            for i in range(a.n):
                ok, vec, model = run_unit(fam, o, eo, r, sine)
                if not ok:
                    nb += 1
                    if shown < a.show:
                        shown += 1
                        print(f'{fam} case {i}:', _diff(vec['expect'], model))
            print(f'{fam}: {a.n - nb}/{a.n} match')
            bad += nb
        return 1 if bad else 0
    vecs = []
    for fam in fams:
        for _ in range(a.n):
            ok, vec, model = run_unit(fam, o, eo, r, sine)
            if not ok:
                raise SystemExit(f'{fam}: model mismatch: {_diff(vec["expect"], model)}')
            vec['expect'] = P.pack_expect(vec['case'], vec['expect'])
            ok2, why = P.replay(vec, sine)
            if not ok2:
                raise SystemExit(f'{fam}: packed vector does not replay: {why}')
            vecs.append(vec)
    with open(a.out, 'w') as fh:
        json.dump({'schema': SCHEMA,
                   'about': 'Synthetic actor / object / effect states run through the ORIGINAL '
                            'BattleClass::SetChrWaitAnim (+ SetChrStatusDisp), BattleClass::MovePos + '
                            'MtxObjCtrl::Exec and MtxEfcData::SetViewParam with objects bound to layers '
                            '(libjniproxy.so arm64 under Unicorn); no game data.  objlayer vectors with '
                            'needs_sine_table use polar offsets and need the SinToDeg table of your own '
                            'libjniproxy.so.',
                   'so_sha256': EO._sha256(a.so), 'seed': a.seed or 20261007, 'vectors': vecs},
                  fh, separators=(',', ':'))
    print(f'wrote {len(vecs)} vectors to {a.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
