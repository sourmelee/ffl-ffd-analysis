"""Field image-effect lifecycle — event opcode 0x25 / 0x26, ``FieldClass::MoveEffect`` and wait 15.

Executable model of the original Android code (``libjniproxy.so``), ARM-verified frame by frame
by ``tools/effect_oracle.py`` (spec: ``docs/formats/effects.md`` §2).  It covers *ownership and
timing*: the 13 effect records at FieldClass+0x64 (0x30 bytes each), the 13 borrowed battle actors
(BTLACT, GameClass+0x44f28 + 0x840·i), the MtxObjCtrl / MtxEfcCtrl / MtxAnmCtrl pools, each effect
controller's clock, the effect-end trigger (0x10) and the event wait it releases.  What an effect
*draws* (layer key frames, transforms, colours) is ``docs/formats/effects.md`` §3, not this module.

Frame order (``FieldClass::MoveMainProcess``): ``MoveEvent`` (scripts; wait 15 consumes triggers)
→ the trigger queue is emptied → … → ``MoveEffect`` (``MoveEffects`` positions, ``MtxEfcManager::Exec``
advances every controller, ``MtxObjManager::Exec``, then the record scan that emits 0x10 and removes
finished effects).  Use :meth:`FieldEffects.frame` for exactly that order.

Quirks kept (ARM-verified unless marked otherwise):

* **wait 15 is released one frame after the effect starts, not when it ends.**  A record is
  created in state 1; the first scan after the controller has ticked once sees state 2
  (elapsed 1 < duration) and, because the record was still 1, emits the trigger and stores 2.
  The script resumes on the next frame's ``MoveEvent``.  The effect itself keeps running.
* A record only leaves state 1 through that first scan, so an effect whose **duration is ≤ 1**
  (and that is not auto-released) is state 1 immediately and **never** emits the trigger — a
  script waiting on it hangs.
* After the first scan the record keeps its state (2) for ever — later clock values are never
  looked at again; only state 3 (no controller left for either actor) removes it.
* Controllers never stop: elapsed keeps growing past the duration (layers loop).  Only an
  auto-release controller (flags bit1, or any controller after ``RemoveEffect``) is freed, by the
  manager, on the tick where ``duration ≤ elapsed`` after the increment.
* ``RemoveEffect`` reads the controller before checking it: an effect whose ``EffectPlay`` failed
  (unknown bank / entry, empty controller pool) or whose objects could not be allocated crashes the
  original (``OriginalNullDeref``).
* ``RemoveEffect`` does not free an actor's MtxObjCtrl when a layer of the effect is bound to it
  (layer kind 2/3 with source 0 = base / 1 = target, first occurrence). The object remains in its
  pool slot after this per-effect cleanup; ``BattleClass::ReleaseEffectWork`` later finalizes and
  resets the whole object pool (native decompile, MEDIUM; not modelled by this module).
* Texture references taken by ``ReadPackBufferImage`` are **not** released by effect teardown
  (``MtxAnmCtrl`` +0x1b is 0 for effect animations).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..battle.actor import OriginalNullDeref
from . import keyframe as K

N_RECORDS = 13
N_ACTORS = 13
TRIGGER_EFFECT_END = 0x10        # FieldClass::s_WaitTypeToTriggerTypes[15]
TRIGGER_WAIT_END = 0x01          # [1]
WAIT_TO_TRIGGER = (36, 1, 2, 4, 7, 7, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 20, 21, 24, 32, 33, 35, 34)
MAX_TRIGGERS = 32


def f32(x: float) -> float:
    return struct.unpack('<f', struct.pack('<f', x))[0]


# ----------------------------------------------------------------- data ----
@dataclass
class Layer:
    """One 16-byte layer record of an effect (section 1): type (0 drawable, 1 event), kind
    (1 image, 2/3 animation / object binding, 4 nested effect), a, b."""
    type: int
    kind: int
    a: int
    b: int


@dataclass
class EffectDef:
    duration: int                  # section 0 word 0 -> MtxEfcCtrl +0x50
    layers: list = field(default_factory=list)
    variants: int = 0              # section 23 count -> +0xc0
    data: object = None            # optional keyframe.EffectData (per-tick layer evaluation)


class AnimeArchive:
    """``GameClass+0x4dea0`` (btlanm_sp.dat) reduced to the image bindings an effect layer's
    MtxAnmCtrl takes texture references for: ``defs[bank][entry] -> [(group, entry), ...]``.
    The original does **no** bounds check here."""

    def __init__(self, defs: dict = None):
        self.defs = defs or {}

    def bindings(self, bank: int, entry: int) -> list:
        try:
            return self.defs[bank][entry]
        except KeyError:
            raise ValueError(f'animation {bank}/{entry} is not in the archive (the original reads '
                             'whatever the offset table points at)')


def anime_bindings(raw: bytes, bank: int, entry: int) -> list:
    """Image bindings of one btlanm_sp.dat record (``MtxAnmCtrl::SetAnimeData``: section 0 =
    u32, s16, s16 count, then count × (s16 group, s16 entry))."""
    b = struct.unpack_from('<i', raw, 4 + 4 * bank)[0]
    e = b + struct.unpack_from('<i', raw, b + 4 + 4 * entry)[0]
    s0 = e + struct.unpack_from('<i', raw, e)[0]
    n = struct.unpack_from('<h', raw, s0 + 6)[0]
    return [struct.unpack_from('<hh', raw, s0 + 8 + 4 * i) for i in range(n)]


class RawEffectArchive:
    """The real ``btlefc_sp.dat`` (read locally, never stored): bank count, per-bank entry count,
    section 0 (duration, layer count), section 1 (layers), section 23 (variant count)."""

    def __init__(self, raw: bytes):
        self.raw = raw

    def get(self, bank: int, entry: int) -> Optional[EffectDef]:
        raw = self.raw
        if bank < 0 or entry < 0 or bank >= struct.unpack_from('<i', raw, 0)[0]:
            return None
        b = struct.unpack_from('<i', raw, 4 + 4 * bank)[0]
        if entry >= struct.unpack_from('<i', raw, b)[0]:
            return None
        e = b + struct.unpack_from('<i', raw, b + 4 + 4 * entry)[0]
        h = struct.unpack_from('<24i', raw, e)
        dur, n = struct.unpack_from('<2i', raw, e + h[0])
        layers = [Layer(*struct.unpack_from('<4h', raw, e + h[1] + 16 * i)) for i in range(n)]
        d = EffectDef(dur, layers, struct.unpack_from('<i', raw, e + h[23])[0])
        d.data = K.EffectData(raw, e)
        return d


class RawAnimeArchive(AnimeArchive):
    """The real ``btlanm_sp.dat`` (read locally): image bindings per animation."""

    def __init__(self, raw: bytes):
        super().__init__()
        self.raw = raw

    def bindings(self, bank: int, entry: int) -> list:
        return anime_bindings(self.raw, bank, entry)


class EffectArchive:
    """``GameClass+0x4dea8`` (btlefc_sp.dat) reduced to what the lifecycle reads:
    ``defs[bank][entry] -> EffectDef`` with the original bank/entry bounds."""

    def __init__(self, defs: dict):
        self.defs = defs

    def get(self, bank: int, entry: int) -> Optional[EffectDef]:
        """The original only bounds-checks: bank < bank count, entry < entry count of the bank
        (``defs`` must therefore be contiguous per bank)."""
        if bank < 0 or entry < 0:
            return None
        nb = (max(self.defs) + 1) if self.defs else 0
        b = self.defs.get(bank) or {}
        ne = (max(b) + 1) if b else 0
        if bank >= nb or entry >= ne:
            return None
        if entry not in b:
            raise ValueError(f'effect archive hole at {bank}/{entry}')
        return b[entry]


@dataclass
class ObjCtrl:
    idx: int                        # index in the MtxObjCtrl pool (stride 0x1b8)
    pos: tuple = (0.0, 0.0)         # +0x1c / +0x20 (== +0x28 / +0x2c after MoveEffects)
    size: tuple = (32.0, 48.0)      # +0x64 / +0x68, set by SetEffect


@dataclass
class EfcCtrl:
    idx: int                        # index in the MtxEfcCtrl pool (stride 0x168)
    auto: int = 1                   # +0x18
    active: int = 1                 # +0x19
    playing: int = 1                # +0x1a
    elapsed: float = 0.0            # +0x34
    speed: float = 1.0              # +0x38
    duration: int = 0               # +0x50
    layers: int = 0                 # +0x54
    base: Optional[ObjCtrl] = None  # +0x130
    target: Optional[ObjCtrl] = None  # +0x138
    layer_obj: list = field(default_factory=list)   # +0x100[i].+0x18
    anm: list = field(default_factory=list)         # +0x100[i].+0x08 (pool indices)
    nested: list = field(default_factory=list)      # +0x100[i].+0x10 (MtxEfcCtrl, kind-4 layers)
    base_cap: tuple = (0.0, 0.0)    # +0x140: base position when SetBaseObj ran (before MoveEffects)
    target_cap: tuple = (0.0, 0.0)  # +0x14c
    data: object = None             # keyframe.EffectData, when the archive provides the record
    kps: list = field(default_factory=list)          # +0x108: one KeyFrameParam per layer
    variant: int = -1               # +0x118
    draw_order: int = 0             # +0x11c


@dataclass
class Record:
    """FieldClass+0x64 + 0x30·k."""
    state: int = 0
    index: int = 0
    flags: int = 0
    chara_src: int = -1
    chara_dst: int = -1
    act_src: int = -1
    act_dst: int = -1
    observe: int = 0
    pos: tuple = (0, 0, 0, 0)


class Pool:
    """``MtxObjectAllocater<T>``: ``Create(n)`` pushes elements 0..n-1 on the free list, so the
    first allocation takes element n-1; ``Free`` pushes back on the head (LIFO)."""

    def __init__(self, n: int):
        self.free = list(range(n - 1, -1, -1))     # head first
        self.used = []                             # active list order

    def alloc(self) -> Optional[int]:
        if not self.free:
            return None
        i = self.free.pop(0)
        self.used.append(i)
        return i

    def release(self, i: int) -> None:
        self.used.remove(i)
        self.free.insert(0, i)


# ---------------------------------------------------------------- model ----
class FieldEffects:
    """The effect side of one FieldClass + the GameClass pools it borrows."""

    def __init__(self, archive: EffectArchive, obj_pool=32, efc_pool=32, anm_pool=64,
                 lang_table=None, lang=0, screen=(640.0, 384.0), anime: AnimeArchive = None,
                 view: dict = None, sine: 'K.SineTable' = None):
        self.archive = archive
        # FieldClass view state read by ToScreenX/Y: layer-0 origin (+0xdba8), layer count
        # (+0xdc38), layer-0 wrap bytes (+0xdc40 +3/+4), map size in tiles (+0xdc18/+0xdc1c),
        # camera (+0xfc14/+0xfc18, floats)
        self.view = dict(origin=(0, 0), layers=0, wrap=(0, 0), map=(0, 0), cam=(0.0, 0.0), zoom=(1.0, 1.0))
        self.view.update(view or {})
        self.sine = sine or K.SineTable.approximate()
        self.anime = anime or AnimeArchive()
        self.records = [Record(index=k) for k in range(N_RECORDS)]
        self.ctrl_of = [None] * N_RECORDS            # FieldClass+0x2d8 + 8k
        self.present = [0] * N_ACTORS                # BTLACT +0
        self.actor_obj = [None] * N_ACTORS           # BTLACT +0x648
        self.objs = Pool(obj_pool)
        self.obj_by_idx = {}
        self.efcs = Pool(efc_pool)
        self.efc_list = []                           # MtxEfcManager active list, in order
        self.anms = Pool(anm_pool)
        self.triggers = []
        self.lang_table = lang_table or []
        self.lang = lang
        self.screen = screen
        self.texture_refs = []                       # ReadPackBufferImage (group, entry, variant)
        self.log = []                                # ordered, gameplay-relevant events

    # ------------------------------------------------------------ helpers
    def trigger(self, typ: int, val: int) -> None:
        if len(self.triggers) >= MAX_TRIGGERS:       # "AddTrigger() overflow" — dropped
            self.log.append(('trigger_overflow', typ, val))
            return
        self.triggers.append((typ, val))

    def _alloc_obj(self, x: float, y: float) -> Optional[ObjCtrl]:
        i = self.objs.alloc()
        if i is None:
            return None
        o = ObjCtrl(i, (f32(x), f32(y)))
        self.obj_by_idx[i] = o
        return o

    # ------------------------------------------------------------ ToScreen
    @staticmethod
    def _cdiv(a: int, b: int) -> int:
        q = abs(a) // abs(b)
        return q if (a >= 0) == (b >= 0) else -q

    def _to_screen_1(self, v: int, axis: int) -> int:
        """``FieldClass::ToScreenX`` / ``ToScreenY`` for layer 0 (ELF 0x3b5f80 / 0x3b6050)."""
        vw = self.view
        o = vw['origin'][axis]
        cam = int(f32(vw['cam'][axis]))                  # (int) truncates toward zero
        if vw['layers'] > 0 and vw['wrap'][axis]:
            w = vw['map'][axis] * 0x20
            x = (v - o + w) & 0xffffffff
            x = x - 0x100000000 if x & 0x80000000 else x
            q = self._cdiv(x, w) if w else 0
            return ((x - q * w) - cam + 2 ** 31) % 2 ** 32 - 2 ** 31
        return (v - (o + cam) + 2 ** 31) % 2 ** 32 - 2 ** 31

    def to_screen(self, x: int, y: int):
        return self._to_screen_1(x, 0), self._to_screen_1(y, 1)

    # ------------------------------------------------------- AddEffect(12)
    def add_effect(self, bank, entry, flags, variant, draw, chara_src, chara_dst,
                   x1, y1, x2, y2, observe, to_screen: Callable = None) -> Optional[int]:
        """``FieldClass::AddEffect`` (12 parameters, ELF 0x3c7fe4).  Returns the record index
        (the pointer MoveScript tests) or None."""
        k = next((i for i, r in enumerate(self.records) if r.state == 0), None)
        if k is None:
            return None
        s = next((i for i in range(N_ACTORS - 1) if not self.present[i]), None)
        if s is None:
            return None
        t = next((i for i in range(s + 1, N_ACTORS) if not self.present[i]), None)
        if t is None:
            return None
        if flags & 0xc == 0:
            flags = 1
        if flags & 2:
            observe = 0
        r = self.records[k]
        r.state = 1
        if flags & 0x100:
            y1 = (y1 << 5) | 0x10
            x1 = (x1 << 5) | 0x10
        if flags & 0x200:
            y2 = (y2 << 5) | 0x10
            x2 = (x2 << 5) | 0x10
        r.flags, r.index, r.chara_src, r.chara_dst = flags, k, chara_src, chara_dst
        r.act_src, r.act_dst, r.observe = s, t, observe
        to_screen = to_screen or self.to_screen
        if not (flags >> 12) & 1:
            x1, y1 = to_screen(x1, y1)
        if not (flags >> 13) & 1:
            x2, y2 = to_screen(x2, y2)
        self.log.append(('add', k, s, t))
        self.set_effect(k, bank, entry, variant, draw, x1, y1, x2, y2)
        return k

    def set_effect(self, k, bank, entry, variant, draw, x1, y1, x2, y2) -> None:
        """``FieldClass::SetEffect`` (ELF 0x3c867c)."""
        r = self.records[k]
        s, t = r.act_src, r.act_dst
        a = self._alloc_obj(x1, y1)
        self.actor_obj[s] = a
        if a is not None:
            self.present[s] = 1
        b = self._alloc_obj(x2, y2)
        self.actor_obj[t] = b
        if b is not None:
            self.present[t] = 1
        r.pos = (x1, y1, x2, y2)
        if not self.present[s] or not self.present[t]:
            self.remove_effect(k)
            return
        if bank == 7 and self.lang_table:
            for row in self.lang_table:
                if entry in row:
                    entry = row[self.lang]
                    break
        c = self.effect_play(bank, entry, a, b, variant, draw)
        if c is not None:
            c.auto = (r.flags >> 1) & 1
            self.ctrl_of[k] = c

    def effect_play(self, bank, entry, base, target, variant, draw, nested=False) -> Optional[EfcCtrl]:
        """``BattleClass::EffectPlay`` (object overload, ELF 0x39808c), lifecycle part: a controller
        from the pool appended to the manager list (clock 0, speed 1, auto-release 1 — SetEffect
        overrides it), base / target objects, variant, draw order, then per layer (type 0 with
        a ≥ 0 and b ≥ 0): kind 2/3 → a = 0 / 1: the first such layer binds the base / target
        object, later ones get a child MtxAnmCtrl; a = 2: weapon animation (MtxAnmCtrl, no
        texture in the field); a = 5: monster / character images (not modelled); any other a:
        MtxAnmCtrl on animation a/b plus one texture reference per image binding (except
        animation 6/0); kind 4: a nested effect a/b (own controller, unlinked from the list);
        kind 1: a texture reference (a, b, 0).  An exhausted MtxAnmCtrl pool skips the layer."""
        d = self.archive.get(bank, entry)
        if d is None:
            return None
        i = self.efcs.alloc()
        if i is None:
            return None
        n = len(d.layers)
        c = EfcCtrl(i, duration=d.duration, layers=n, base=base, target=target,
                    layer_obj=[None] * n, anm=[None] * n, nested=[None] * n, draw_order=draw,
                    base_cap=base.pos if base else (0.0, 0.0), target_cap=target.pos if target else (0.0, 0.0),
                    data=d.data, kps=[K.KeyFrameParam() for _ in range(n)] if d.data is not None else [])
        self.efc_list.append(c)
        if 0 < variant <= d.variants:
            c.variant = variant - 1
        seen_base = seen_target = False
        for li, L in enumerate(d.layers):
            if L.a < 0 or L.b < 0 or L.type != 0:
                continue
            if L.kind in (2, 3):
                if L.a in (0, 1):
                    seen = seen_base if L.a == 0 else seen_target
                    obj = base if L.a == 0 else target
                    if not seen:
                        c.layer_obj[li] = obj
                    elif obj is not None:
                        c.anm[li] = self.anms.alloc()          # child of the object's animation
                    if L.a == 0:
                        seen_base = True
                    else:
                        seen_target = True
                elif L.a == 2:
                    c.anm[li] = self.anms.alloc()
                elif L.a == 5:
                    raise NotImplementedError('layer source 5 (monster / character images)')
                else:
                    a = self.anms.alloc()
                    c.anm[li] = a
                    if a is not None and (L.a != 6 or L.b != 0):
                        for g, e in self.anime.bindings(L.a, L.b):
                            self.texture_refs.append((g, e, 0))
            elif L.kind == 4:
                sub = self.effect_play(L.a, L.b, base, target, 0, draw, nested=True)
                if sub is not None:
                    self.efc_list.remove(sub)
                    sub.auto, sub.active = 1, 0
                    c.nested[li] = sub
            elif L.kind == 1:
                self.texture_refs.append((L.a, L.b, 0))
        return c

    def _finalize(self, c: EfcCtrl) -> None:
        """``MtxEfcCtrl::Finalize``: the layers' MtxAnmCtrls and nested controllers go back to
        their pools in layer order (textures are not released)."""
        for li in range(c.layers):
            if c.anm and c.anm[li] is not None:
                self.anms.release(c.anm[li])
            elif c.nested and c.nested[li] is not None:
                sub = c.nested[li]
                self._finalize(sub)
                self.efcs.release(sub.idx)
        c.base = c.target = None
        c.duration = c.layers = 0
        c.layer_obj, c.anm, c.nested = [], [], []
        c.elapsed, c.speed, c.playing = 0.0, 1.0, 1

    # ---------------------------------------------------------- RemoveEffect
    def remove_effect(self, k: int) -> None:
        """``FieldClass::RemoveEffect`` (ELF 0x3c7d74)."""
        r = self.records[k]
        r.state = 0
        c = self.ctrl_of[k]
        for act in (r.act_src, r.act_dst):
            if not 0 <= act < N_ACTORS:
                continue
            if c is None:
                raise OriginalNullDeref('RemoveEffect: no MtxEfcCtrl for the record (+0x54 of NULL)')
            obj = self.actor_obj[act]
            if obj is None:
                raise OriginalNullDeref('RemoveEffect: actor without MtxObjCtrl (+0x18 of NULL)')
            bound = c.layers >= 1 and obj in c.layer_obj[:c.layers]
            if not bound:
                self.objs.release(obj.idx)
            self.present[act] = 0                 # BTLACT::Init (also clears +0x648)
            self.actor_obj[act] = None
        if c is not None:
            c.auto = 1
            c.elapsed = f32(c.duration + 1)
        self.ctrl_of[k] = None
        self.log.append(('remove', k))

    # ------------------------------------------------------- GetEffectState
    def _actor_state(self, act: int) -> int:
        if not 0 <= act < N_ACTORS:
            return 3
        obj = self.actor_obj[act]
        for c in self.efc_list:
            if c.base is obj or c.target is obj:
                return 1 if f32(c.duration) <= c.elapsed else 2
        return 3

    def get_effect_state(self, k: int) -> int:
        r = self.records[k]
        a, b = self._actor_state(r.act_src), self._actor_state(r.act_dst)
        v = 2 if (a == 2 or b == 2) else 3
        if a == 1 or b == 1:
            v = 1
        return v

    # ------------------------------------------------------------ per frame
    def manager_exec(self) -> None:
        """``MtxEfcManager::Exec(NULL)`` — every active controller: view parameters for frame
        (int)elapsed (presentation), elapsed += speed while playing, then an auto-release
        controller whose duration ≤ elapsed is unlinked, finalized and pushed on the free list."""
        for c in list(self.efc_list):
            if not c.active:
                continue
            if c.data is not None:                   # SetViewParam(frame = (int)elapsed)
                ov = lambda o: K.ObjView(o.pos[0], o.pos[1], o.size[0], o.size[1]) if o is not None else None
                K.set_view_param(c.data, c.kps, K.trunc_i32(c.elapsed),
                                 K.View(640, 384, ov(c.base), ov(c.target), c.base_cap, c.target_cap,
                                        False, self.sine))
            if c.playing:
                c.elapsed = f32(c.elapsed + c.speed)
            if f32(c.duration) <= c.elapsed and c.auto:
                self.efc_list.remove(c)
                # Finalize + the manager's reset; a record may still point at this controller
                # (FieldClass+0x2d8) and RemoveEffect then reads layer count 0 / duration 0
                self._finalize(c)
                self.efcs.release(c.idx)
                self.log.append(('free_ctrl', c.idx))

    def move_effects(self) -> None:
        """``FieldClass::MoveEffects`` → ``MoveEffect(int*)`` for every live record: each side's
        MtxObjCtrl is placed at ``(float)(int)(((float)coord − camera) · zoom)`` (+0x1c and +0x28,
        z 0), camera = FieldClass+0xfc14 (in 2D field mode the view centre, 320 / 192), zoom =
        +0xdbb8.  Sides attached to a field character (flags bits 2+4 / 3+5) follow that character
        (not modelled)."""
        cam, zoom = self.view['cam'], self.view.get('zoom', (1.0, 1.0))
        for r in self.records:
            if r.state == 0:
                continue
            for side in (0, 1):
                if (r.flags >> side >> 2) & 1 and (r.flags >> side >> 4) & 1:
                    raise NotImplementedError('effect side attached to a field character')
                act = r.act_src if side == 0 else r.act_dst
                obj = self.actor_obj[act]
                if obj is None:
                    raise OriginalNullDeref('MoveEffect: actor without MtxObjCtrl')
                x, y = r.pos[2 * side], r.pos[2 * side + 1]
                obj.pos = (f32(float(K.trunc_i32(f32(f32(f32(float(x)) - f32(cam[0])) * f32(zoom[0]))))),
                           f32(float(K.trunc_i32(f32(f32(f32(float(y)) - f32(cam[1])) * f32(zoom[1]))))))

    def move_effect(self) -> None:
        """``FieldClass::MoveEffect()`` (ELF 0x3c7740)."""
        self.move_effects()
        self.manager_exec()
        for k in range(N_RECORDS):
            r = self.records[k]
            if r.state == 0:
                continue
            s = self.get_effect_state(k)
            if r.state == 1:
                if s != 1:
                    self.trigger(TRIGGER_EFFECT_END, k)
                    self.log.append(('effect_end', k))
                r.state = s
            if s == 3:
                self.remove_effect(k)

    def observe(self, obs: int) -> Optional[int]:
        """``GetEffectInfoOfObserveID`` — first live record without auto-release whose observe
        id matches."""
        for k, r in enumerate(self.records):
            if r.state != 0 and not (r.flags >> 1) & 1 and r.observe == obs:
                return k
        return None


# ------------------------------------------------------------ script side ----
def decode_0x25(p: bytes, screen=(640.0, 384.0)):
    """``FieldClass::MoveScript`` case 0x25 packet → AddEffect arguments (screen-mode only)."""
    bank, entry, observe, draw, variant = p[1], p[2], p[3], p[4], p[5]
    m1, m2 = p[6], p[0xb]
    w = lambda o: struct.unpack_from('>h', p, o)[0]
    x1, y1, x2, y2 = w(7), w(9), w(0xc), w(0xe)
    flags = (0x20 << ((m2 & 7) << 2) | 0x10 << ((m1 & 7) << 2) | p[0x10]) & 0xffffffff
    if m1 == 0 or m2 == 0:
        raise NotImplementedError('0x25 attached to a character (mode 0) needs field actors')
    fx = f32(f32(f32(screen[0]) - 640.0) * 0.5)
    fy = f32(f32(f32(screen[1]) - 384.0) * 0.5)
    conv = lambda a, f0: int(f32(f0 + float(a)))           # fcvtzs: truncation toward zero
    return dict(bank=bank, entry=entry, flags=flags, variant=variant, draw=draw, observe=observe,
                x1=conv(x1, fx), y1=conv(y1, fy), x2=conv(x2, fx), y2=conv(y2, fy))


class Script:
    """One field event running a command list, with just the commands this contract needs:
    0x25 AddEffect, 0x26 RemoveEffect(observe), 0x32 frame wait, 0x57 end.  Mirrors
    ``MoveEvent(int,bool)`` → ``MoveEventScript`` → ``MoveScript`` and ``MoveWait`` /
    ``UpdateWait`` for wait types 1 and 15."""

    def __init__(self, fx: FieldEffects, cmds: list, event_index: int = 0):
        self.fx, self.cmds, self.ev = fx, [bytes(c) for c in cmds], event_index
        self.pc = 0
        self.done = False
        self.wait = (0, 0)
        self.resumed = []                    # frames at which a wait was released

    def _update_wait(self):
        typ, par = self.wait
        if typ == 1:
            old = par
            par -= 1
            self.wait = (typ, par)
            if not (par != 0 and old > 0):
                self.fx.trigger(TRIGGER_WAIT_END, self.ev)

    def _check_wait(self) -> bool:
        """``MoveWait``: True while still waiting."""
        typ, par = self.wait
        if typ == 0:
            return False
        self._update_wait()
        typ, par = self.wait
        want = WAIT_TO_TRIGGER[typ]
        for t, v in self.fx.triggers:
            if t != want:
                continue
            if typ == 1 and v == self.ev:
                self.wait = (0, 0)
                return False
            if typ == 15 and v == par:
                self.wait = (0, 0)
                return False
        return True

    def move_event(self, frame: int) -> None:
        if self.done:
            return
        if self.wait[0]:
            if self._check_wait():
                return
            self.resumed.append(frame)
        while not self.done:
            if self.pc >= len(self.cmds):
                self.done = True
                return
            c = self.cmds[self.pc]
            self.pc += 1
            op = c[0]
            if op == 0x25:
                a = decode_0x25(c, self.fx.screen)
                k = self.fx.add_effect(a['bank'], a['entry'], a['flags'], a['variant'], a['draw'],
                                       -1, -1, a['x1'], a['y1'], a['x2'], a['y2'], a['observe'])
                if k is not None and self.fx.records[k].flags & 1:
                    self.wait = (15, k)
                    return
            elif op == 0x26:
                k = self.fx.observe(c[1])
                if k is not None:
                    self.fx.remove_effect(k)
            elif op == 0x32:
                self.wait = (1, struct.unpack_from('>h', c, 1)[0])
                return
            elif op == 0x57:
                self.done = True
                return
            else:
                raise NotImplementedError(f'opcode {op:#x} is outside the effect contract')


def frame(fx: FieldEffects, scripts: list, n: int) -> None:
    """One ``MoveMainProcess`` frame restricted to this contract: MoveEvent for every script,
    the trigger queue emptied, MoveEffect."""
    for s in scripts:
        s.move_event(n)
    fx.triggers.clear()
    fx.move_effect()
