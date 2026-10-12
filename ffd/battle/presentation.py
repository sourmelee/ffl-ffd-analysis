"""Battle presentation — what the original shows for each actor, frame by frame.

Executable models of the routines that move and pose the battle actors' objects, verified
against the original ARM code by ``tools/presentation_oracle.py`` (families ``wait``,
``move``, ``objlayer``; spec: ``docs/formats/battle_presentation.md``):

* :func:`chr_wait_anim` — ``BattleClass::SetChrWaitAnim`` (c:66786): the resting pose
  (0 / 1 / 3 / 9 / 10 / 13, the ``+0x638`` override), the facing bit, the run-away pose, the
  status effect and the status overlay (:func:`chr_status_disp`, ``SetChrStatusDisp``);
* :func:`move_pos` + :func:`set_move` + :func:`obj_exec` — ``BattleClass::MovePos`` (c:72751),
  ``MtxObjCtrl::SetMove`` and ``MtxObjCtrl::Exec`` (c:49230): linear moves of ``|dx| / 12``
  frames by default, the walk cycle 13 while moving, the end pose on arrival, the drawn
  position lagging one frame behind the logical one;
* :func:`bound_layer_writes` — the part of ``MtxEfcData::SetViewParam`` (c:39148) that writes
  an effect layer's state into the actor object it is bound to: position, colour, rotation,
  scale and — for animation layers — visibility, animation id, animation time and facing.
  This is how attacks, spells and damage reactions pose the actors: the pose is a key of the
  effect, not a separate animation call.

The object is ``MtxObjCtrl`` (0x1b8 bytes) with its ``MtxAnmCtrl`` at +0x70.  Arithmetic is
IEEE single precision like the original (``ffd.effects.keyframe.f32`` / ``fma32``).
"""
from __future__ import annotations

import struct

from .actor import ByteStruct
from ..effects.keyframe import f32, fma32, to_rgba

OBJ_SIZE = 0x1b8
ANM = 0x70                       # MtxAnmCtrl inside MtxObjCtrl

# MtxAnmCtrl fields (relative to the controller)
A_EXEC = 0x1a                    # u8: Exec advances the time
A_DRAW = 0x1e                    # u8: Draw draws (MtxObjCtrl +0x8e)
A_HOLD = 0x1f                    # u8: SetChrWaitAnim's status-effect flag (MtxObjCtrl +0x8f)
A_ANIM = 0x84                    # i32: animation id (MtxObjCtrl +0xf4)
A_TIME = 0x88                    # f32: time in frames (MtxObjCtrl +0xf8)
A_OVR = 0x8c                     # i32: animation override (−1 = none)
A_SPEED = 0x94                   # f32: time step per Exec

#: walk / run cycle every MovePos plays while the object moves
WALK = 13


def _u32(v):
    return v & 0xFFFFFFFF


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def f2i(x: float) -> int:
    """AArch64 ``fcvtzs`` (float → int32): truncation toward zero, saturating, NaN → 0."""
    if x != x:
        return 0
    if x >= 2147483647.0:
        return 2147483647
    if x <= -2147483648.0:
        return -2147483648
    return int(x)


class ObjCtrl(ByteStruct):
    """``MtxObjCtrl`` (0x1b8 bytes): +0x19 listed / +0x1a exec, +0x1c target (home) x / y,
    +0x28 position x / y / z, +0x34 offset, +0x40 facing (Flip value), +0x44 colour (4 f32),
    +0x54 rotation, +0x58 scale, +0x64 size, +0x70 MtxAnmCtrl, +0xb8.. the drawn copy
    (UpdateParam), +0x170 mirrored side, +0x174 afterimages, +0x178 moving, +0x17c / +0x180
    move step / steps, +0x184 move start, +0x190 move target, +0x19c end animation,
    +0x1b0 exec counter."""
    SIZE = OBJ_SIZE

    def f(self, off):
        return struct.unpack_from('<f', self.b, off)[0]

    def sf(self, off, v):
        struct.pack_into('<f', self.b, off, f32(v))

    @property
    def anim(self):
        return self.i32(ANM + A_ANIM)

    @property
    def time(self):
        return self.f(ANM + A_TIME)


# ------------------------------------------------------------------ MtxAnmCtrl ----
def set_anime_id(obj: ObjCtrl, anim: int) -> None:
    """``MtxAnmCtrl::SetAnimeID`` on the object's controller: id, time 0."""
    obj.set32(ANM + A_ANIM, anim)
    obj.sf(ANM + A_TIME, 0.0)


def anm_exec(obj: ObjCtrl) -> None:
    """``MtxAnmCtrl::Exec``: time += step when the controller runs."""
    if obj.b[ANM + A_EXEC]:
        obj.sf(ANM + A_TIME, f32(obj.f(ANM + A_SPEED) + obj.f(ANM + A_TIME)))


# ------------------------------------------------------------------ MtxObjCtrl ----
def update_param(obj: ObjCtrl) -> None:
    """``MtxObjCtrl::UpdateParam``: the drawn copy (+0xb8..) = position + offset, facing,
    colour as RGBA, rotation, scale."""
    for i in range(3):
        obj.sf(0xb8 + 4 * i, f32(obj.f(0x28 + 4 * i) + obj.f(0x34 + 4 * i)))
    obj.set32(0xd0, obj.u32(0x40))
    obj.set32(0xd4, to_rgba([obj.f(0x44 + 4 * i) for i in range(4)]))
    obj.b[0xe4:0xe8] = obj.b[0x54:0x58]
    obj.b[0xd8:0xe4] = obj.b[0x58:0x64]


def set_move(obj: ObjCtrl, x: float, y: float, z: float, frames: int, end_anim: int) -> None:
    """``MtxObjCtrl::SetMove(float, float, float, int, int)``."""
    if frames > 0:
        obj.sf(0x190, x)
        obj.sf(0x194, y)
        obj.b[0x178] = 1
        obj.b[0x184:0x18c] = obj.b[0x28:0x30]
        obj.b[0x18c:0x190] = obj.b[0x30:0x34]
        obj.sf(0x198, z)
        obj.set32(0x17c, 0)
        obj.set32(0x180, frames)
        obj.set32(0x19c, end_anim)


def obj_exec(obj: ObjCtrl) -> None:
    """``MtxObjCtrl::Exec`` (one frame): the drawn copy from the *current* position, then the
    move step, the end animation on arrival, the controller's time; the counter +0x1b0 always."""
    if obj.b[0x1a]:
        update_param(obj)
        if obj.b[0x178]:
            n, total = obj.i32(0x17c), obj.i32(0x180)
            if n < total:
                n += 1
                obj.set32(0x17c, n)
                t = f32(f32(float(n)) / f32(float(total)))
                for i, (s, d) in enumerate(((0x184, 0x190), (0x188, 0x194))):
                    a = obj.f(s)
                    obj.sf(0x28 + 4 * i, fma32(f32(obj.f(d) - a), t, a))
                z0 = obj.f(0x18c)
                obj.sf(0x30, fma32(t, f32(obj.f(0x198) - z0), z0))
            else:
                obj.b[0x178] = 0
                end = obj.i32(0x19c)
                if end >= 0:
                    set_anime_id(obj, end)
                    obj.set32(0x19c, -1)
        anm_exec(obj)
    obj.set32(0x1b0, obj.i32(0x1b0) + 1)


def move_pos(a, obj: ObjCtrl, x: int, y: int, frames: int, end_anim: int) -> int:
    """``BattleClass::MovePos(actor, x, y, frames, end_anim)``: 1 when a move (or a jump to the
    spot) started.  ``frames`` −1 = ``|dx| / 12``; ``end_anim`` −1 = keep the walk cycle."""
    fx = f32(float(x))
    dx = f2i(f32(obj.f(0x28) - fx))
    if (dx != 0 or f2i(obj.f(0x2c)) != y) and not (a.b[0xb9] >> 2) & 1:
        if frames == -1:
            frames = int(abs(dx) / 12) if abs(dx) < 0x80000000 else -178956970
        if frames < 1:
            obj.sf(0x28, fx)
            obj.sf(0x2c, f32(float(y)))
            obj.set32(0x30, 0)
            if end_anim < 0:
                return 1
        else:
            set_move(obj, fx, f32(float(y)), 0.0, frames, end_anim)
            if a.side == 0 or a.b[0x628]:
                obj.set32(0x40, _u32(dx) >> 31)
            end_anim = WALK
        set_anime_id(obj, end_anim)
        return 1
    return 0


# ------------------------------------------------------------------ resting pose ----
#: SetChrStatusDisp: (status bit, overlay index) in priority order (sysanm record 3)
OVERLAY_ORDER = ((12, 4), (11, 2), (9, 10), (3, 1), (14, 6), (2, 0), (1, 9), (0, 8))


def chr_status_disp(a, hooks: list) -> None:
    """``BattleClass::SetChrStatusDisp``: which status overlay the actor shows (+0x838,
    +0x834 = shown) and the 'displayed' byte +0x505.  The palette tint is a hook."""
    if not a.b[0]:
        return
    if a.b[0x62a] == 0:
        hooks.append(('SetStatusPal',))
    if a.side != 0 and a.b[0x628] == 0:
        return
    st, sw = a.u32(0xb4), a.u32(0xb8)
    idx = None
    if not (st >> 7) & 1 and not sw & 1:
        for bit, v in OVERLAY_ORDER:
            if (st >> bit) & 1:
                idx = v
                break
        else:
            if (sw >> 29) & 1:
                idx = 7
            elif (st >> 8) & 1:
                idx = 5
            elif st & 0x400:
                idx = 3
    if idx is not None and a.b[0x62b] == 0:
        a.set32(0x838, idx)
        a.b[0x834] = 1
    else:
        a.b[0x834] = 0
    a.b[0x505] = 1


class EfcList:
    """The effect manager as the resting-pose code touches it: the active list (head → tail),
    the free list (head first) and, per controller, its flags +0x18 (release when finished),
    +0x1c and +0x2c (mirrored).  ``play_result`` is what the (hooked) ``EffectPlay`` returns."""

    def __init__(self, active=(), free=(), flags=None, play_result=0):
        self.active, self.free = list(active), list(free)
        self.flags = {k: list(v) for k, v in (flags or {}).items()}
        self.play_result = play_result

    def release(self, p, hooks: list) -> None:
        """Unlink from the active list, ``Finalize`` + ``Initialize`` (hooks), push on the free list."""
        f = self.flags.setdefault(p, [0, 0, 0])
        f[1] = 0
        f[0] = 1
        if p in self.active:
            self.active.remove(p)
        hooks.append(('Finalize', p))
        hooks.append(('Initialize', p))
        self.free.insert(0, p)

    def play(self, hooks: list):
        return self.play_result

    def started(self, p, mirrored: int) -> None:
        f = self.flags.setdefault(p, [0, 0, 0])
        if mirrored:
            f[2] = 1
        f[0] = 0
        f[1] = 1


def chr_status_nodisp(a, hooks: list, efc) -> None:
    """``BattleClass::SetChrStatusNoDisp``: overlay off, the status effect released."""
    a.b[0x834] = 0
    p = int.from_bytes(a.b[0x188:0x190], 'little')
    if p:
        efc.release(p, hooks)
        a.b[0x188:0x190] = bytes(8)
    a.b[0x505] = 0


def chr_wait_anim(control_flags: int, a, obj: ObjCtrl, hooks: list, efc) -> None:
    """``BattleClass::SetChrWaitAnim``: the resting pose of an actor.  ``control_flags`` =
    BattleClass+0x7dec; ``efc`` handles the status-effect controller (EffectPlay is a hook
    whose result ``efc.play`` supplies)."""
    st, sw = a.u32(0xb4), a.u32(0xb8)
    anim = a.i32(0x638)
    if sw & 0x20000:
        anim = 0 if st & 0x30 else 10
    if a.b[0x629]:
        return
    if a.b[0xbd] & 0x80 or (a.side == 1 and (st >> 10) & 1):
        mirrored = 1
        face = obj.u32(0x40) | 1
        a.b[0x83c] = 1
    else:
        mirrored = 0
        face = obj.u32(0x40) & 0xFFFFFFFE
        a.b[0x83c] = 0
    obj.set32(0x40, face)
    obj.b[0x170] = mirrored
    hold = 0
    run = False
    if a.b[0x504] == 0:
        a.b[0x62b] = 0
        if not (st >> 7) & 1:
            if (st & 0x594f) == 0 and (sw & 0x20000001) == 0:
                if (sw & 0x13900000) == 0 and (a.b[0xc1] & 1) == 0:
                    show = True
                else:
                    show = False
                    anim = 1
            else:
                show = True
                anim = 3
        else:
            show = False
            anim = 9
        blocked = (st & 0x1ec0) != 0 or (sw & 2) != 0
        if a.side == 0 and (sw & 0x20002) == 0 and not (blocked or mirrored or (control_flags & 1) == 0):
            show = False
            anim = WALK
            a.b[0x62b] = 1
            obj.set32(0x40, face | 1)
            run = True
    else:
        show = True
    if not run:
        if (sw >> 1) & 1:
            hold = 1
            show = False
            p = int.from_bytes(a.b[0x188:0x190], 'little')
            if p:
                efc.release(p, hooks)
                a.b[0x188:0x190] = bytes(8)
    set_anime_id(obj, anim)
    obj.b[ANM + A_HOLD] = hold
    if (a.b[0xc3] & 1) == 0:
        if a.b[0x504]:
            return
        chr_status_disp(a, hooks)
        if not show or int.from_bytes(a.b[0x188:0x190], 'little') or a.i32(0x190) < 1:
            return
        hooks.append(('EffectPlay', a.i32(0x190), a.i32(0x194), a.i32(0x198), 7, a.i32(0x17c)))
        p = efc.play(hooks)
        if p:
            efc.started(p, a.b[0x83c])
            a.b[0x188:0x190] = p.to_bytes(8, 'little')
    else:
        chr_status_nodisp(a, hooks, efc)


# ------------------------------------------------------------- effect → object ----
def bound_layer_writes(d, kps: list, found: list, view_wh: tuple, objs: dict, nested: bool) -> None:
    """``MtxEfcData::SetViewParam``'s write into bound objects, after the layers of one tick
    were evaluated (``kps`` / ``found`` from :func:`ffd.effects.keyframe.set_view_param`).
    ``objs``: layer index → :class:`ObjCtrl` (the layer bound to the base / target object);
    ``view_wh``: the controller's view size (+0x110), half of it is added to the position.
    A layer writes only on ticks where its channel 0 found a key."""
    half = lambda v: -((-v) // 2) if v < 0 else v // 2          # C division
    hx = f32(float(half(_s32(view_wh[0]))))
    hy = f32(float(half(_s32(view_wh[1]))))
    parent_anchor = (0.0, 0.0, 0.0)
    parent_pos = (0.0, 0.0, 0.0)
    for li in range(d.nlayers):
        L = d.layer(li)
        if L[0] != 0:
            continue
        kp = kps[li]
        obj = objs.get(li)
        if found[li] and obj is not None:
            x, y = kp.gf(0xa4), kp.gf(0xa8)
            obj.sf(0x30, kp.gf(0xac))
            if not nested:
                x, y = f32(x + kp.gf(0x98)), f32(y + kp.gf(0x9c))
                obj.sf(0x30, f32(obj.f(0x30) + kp.gf(0xa0)))
            if L[6] != 0:
                x, y = f32(x + parent_anchor[0]), f32(y + parent_anchor[1])
                x, y = f32(x + parent_pos[0]), f32(y + parent_pos[1])
            obj.set32(0x30, 0)
            obj.sf(0x28, f32(x + hx))
            obj.sf(0x2c, f32(y + hy))
            obj.b[0x44:0x54] = kp.b[0x6c:0x7c]
            obj.b[0x54:0x58] = kp.b[0x5c:0x60]
            obj.b[0x58:0x64] = kp.b[0x60:0x6c]
            if L[1] == 3:
                vis = kp.gi(0)
                obj.b[ANM + A_DRAW] = int(vis == 1)
                obj.set32(ANM + A_ANIM, kp.gh(6))
                fr = f32(float(kp.gh(8)))
                if kp.gh(4) == 0:
                    fr = fma32(kp.gf(0xc), f32(kp.gf(0x90) - kp.gf(0x94)), fr)
                obj.sf(ANM + A_TIME, fr)
                face = kp.gh(0xa)
                if obj.b[0x170]:
                    face ^= 1
                obj.set32(0x40, face)
                obj.set32(0xd0, face)
                if vis == 1:
                    update_param(obj)
        if L[6] == 0:
            parent_anchor = (kp.gf(0x98), kp.gf(0x9c), kp.gf(0xa0))
            parent_pos = (kp.gf(0xa4), kp.gf(0xa8), kp.gf(0xac))


# ------------------------------------------------------------- vector replay ----
#: ``tests/fixtures/battle_presentation_vectors.json`` (``tools/presentation_oracle.py``)
SCHEMA = 'fforacle.battle.presentation/1'
#: the actor bytes SetChrWaitAnim / SetChrStatusDisp read or write, as the vectors list them
WAIT_ACTOR = ((0x00, 1), (0x14, 4), (0xb4, 4), (0xb8, 4), (0xbd, 1), (0xc1, 1), (0xc3, 1), (0x17c, 4),
              (0x188, 8), (0x190, 4), (0x194, 4), (0x198, 4), (0x504, 1), (0x505, 1), (0x628, 1), (0x629, 1),
              (0x62a, 1), (0x62b, 1), (0x638, 4), (0x834, 1), (0x838, 4), (0x83c, 1))


def patch(buf, fields) -> None:
    """Apply ``[[offset, hex], ...]`` to a bytearray."""
    for off, hx in fields:
        b = bytes.fromhex(hx)
        buf[off:off + len(b)] = b


def pack_frames(frames: list) -> list:
    """Per-frame byte images (hex) → the first image, then per frame the changed runs
    ``[[offset, hex], ...]`` against the previous one (keeps the fixture small)."""
    if not frames:
        return []
    out, prev = [frames[0]], bytes.fromhex(frames[0])
    for hx in frames[1:]:
        cur = bytes.fromhex(hx)
        runs, i = [], 0
        while i < len(cur):
            if cur[i] != prev[i]:
                j = i
                while j < len(cur) and cur[j] != prev[j]:
                    j += 1
                runs.append([i, cur[i:j].hex()])
                i = j
            else:
                i += 1
        out.append(runs)
        prev = cur
    return out


def unpack_frames(packed: list) -> list:
    if not packed:
        return []
    cur = bytearray.fromhex(packed[0])
    out = [packed[0]]
    for runs in packed[1:]:
        patch(cur, runs)
        out.append(cur.hex())
    return out


def model_wait(st: dict) -> dict:
    """A ``presentation_wait`` vector's state through :func:`chr_wait_anim`."""
    from .actor import Btlact
    a = Btlact()
    patch(a.b, st['actor'])
    obj = ObjCtrl()
    patch(obj.b, st['obj'])
    e = st['efc']
    act = list(e['active'])
    efc = EfcList(act, [k for k in range(1, e['n'] + 1) if k not in act],
                  {int(k): v for k, v in e['flags'].items()}, e['play'])
    hooks = []
    chr_wait_anim(st['control_flags'], a, obj, hooks, efc)
    return {'actor': [a.b[off:off + k].hex() for off, k in WAIT_ACTOR], 'obj': obj.b.hex(),
            'hooks': [list(h) for h in hooks], 'active': efc.active, 'tail': efc.active[-1] if efc.active else 0,
            'free': efc.free, 'flags': {str(k): list(v) for k, v in sorted(efc.flags.items())}}


def model_move(st: dict) -> dict:
    """A ``presentation_move`` vector: :func:`move_pos`, then ``frames`` × :func:`obj_exec`."""
    from .actor import Btlact
    a = Btlact()
    patch(a.b, st['actor'])
    obj = ObjCtrl()
    patch(obj.b, st['obj'])
    ret = move_pos(a, obj, *st['call'])
    out = [obj.b.hex()]
    for _ in range(st['frames']):
        obj_exec(obj)
        out.append(obj.b.hex())
    return {'ret': ret, 'obj': out}


def model_objlayer(st: dict, sine) -> list:
    """A ``presentation_objlayer`` vector: per listed frame, ``set_view_param`` then
    :func:`bound_layer_writes`; the bound objects' bytes after each frame."""
    from ..effects import keyframe as K
    d = K.EffectData(bytes.fromhex(st['record']))
    ov = lambda x: K.ObjView(*x) if x is not None else None
    v = K.View(st['view'][0], st['view'][1], ov(st['base']), ov(st['target']), tuple(st['caps'][0]),
               tuple(st['caps'][1]), bool(st['nested']), sine)
    kps = [K.KeyFrameParam() for _ in range(d.nlayers)]
    pool = {}

    def obj_for(key, fields, geom=None):
        if key not in pool:
            ob = ObjCtrl()
            if geom is not None:                       # base / target keep the scene's anchor geometry
                ob.b[0x1c:0x24] = struct.pack('<ff', geom[0], geom[1])
                ob.b[0x64:0x6c] = struct.pack('<ff', geom[2], geom[3])
                keep = bytes(ob.b[0x1c:0x24]), bytes(ob.b[0x64:0x6c])
                patch(ob.b, fields)
                ob.b[0x1c:0x24], ob.b[0x64:0x6c] = keep
            else:
                patch(ob.b, fields)
            pool[key] = ob
        return pool[key]

    bound = {}
    for li, how in st['binds'].items():
        if how == 'fresh':
            bound[int(li)] = obj_for('fresh' + li, st['fresh'][li])
        else:
            bound[int(li)] = obj_for(how, st['objs'][how], st.get(how) if how in ('base', 'target') else None)
    out = []
    for fr in st['frames']:
        found = K.set_view_param(d, kps, fr, v)
        bound_layer_writes(d, kps, found, tuple(st['view']), bound, bool(st['nested']))
        out.append({k: ob.b.hex() for k, ob in sorted(pool.items())})
    return out


def pack_expect(case: str, expect):
    """The oracle's full-image result → the fixture form (frames as deltas)."""
    if case == 'presentation_move':
        return dict(expect, obj=pack_frames(expect['obj']))
    if case == 'presentation_objlayer':
        keys = sorted(expect[0]) if expect else []
        return {'frames': len(expect), 'objs': {k: pack_frames([fr[k] for fr in expect]) for k in keys}}
    return expect


def unpack_expect(case: str, expect):
    if case == 'presentation_move':
        return dict(expect, obj=unpack_frames(expect['obj']))
    if case == 'presentation_objlayer':
        cols = {k: unpack_frames(v) for k, v in expect['objs'].items()}
        return [{k: cols[k][i] for k in sorted(cols)} for i in range(expect['frames'])]
    return expect


def replay(vec: dict, sine=None):
    """(ok, reasons) for one fixture vector; objlayer vectors with ``needs_sine_table`` need the
    SinToDeg table of your own libjniproxy.so (``ffd.effects.keyframe.SineTable.from_so``)."""
    case, st = vec['case'], vec['state']
    want = unpack_expect(case, vec['expect'])
    if case == 'presentation_wait':
        got = model_wait(st)
    elif case == 'presentation_move':
        got = model_move(st)
    elif case == 'presentation_objlayer':
        if st.get('needs_sine_table') and sine is None:
            return None, ['needs the SinToDeg table (SineTable.from_so)']
        from ..effects import keyframe as K
        got = model_objlayer(st, sine or K.SineTable.approximate())
    else:
        return None, [f'unknown case {case}']
    return got == want, [] if got == want else ['mismatch']
