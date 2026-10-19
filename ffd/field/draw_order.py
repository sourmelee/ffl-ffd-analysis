"""The field's draw order: ``FieldClass::SortIndexOfChara``, ``GameClass::IndexSort`` and the
dispatch loop of ``FieldClass::DrawMapAll``.

Reference model of the original Android routines (spec ``docs/formats/maps.md`` "Draw order";
HIGH: ARM, ``tools/draworder_oracle.py``):

* **Entries.** One sort slot per drawable, at most 0x144 (324): first every field effect
  (``FieldClass+0xe460`` of them; controller *i* at ``+0xdc60 + 8·i``), then every map layer
  whose tile byte (layer byte 0) is set, then the 64 charas (``+0xc68 + 200·c``) that are shown
  (flags ``+0x48`` hold both 0x400 and 0x800) and not hidden by their cell.  The index word is
  ``0x4000000 | i`` (effect), ``0x2000000 | l`` (layer) or ``0x1000000 | c`` (chara); unused
  slots hold index −1 and key 0x0fffffff.
* **Keys** (signed 32-bit, ascending = drawn first):

  - effect: ``draw_order (+0x11c) << 16``, ``| 0xffff`` unless the field is in 3D view mode
    (``+0xaf0`` = 1);
  - layer *l* of *n*: ``l − n`` for a layer at or below the overhead threshold (``+0xdc2c``),
    ``l − n + l·0x30000`` above it;
  - chara: a depth plus ``weight << 16``.  The cell flags of its layer / x / y (as
    ``GetFloorAttributeOfChara``; 1 outside the map) with 0x40 skip it.  **2D**: depth = pixel y
    (``+0x58``) + 16 (+ the shake's y offset ``+0xda8c`` when shaking, below) +
    ``field_constant[0x52 + prio]`` (signed; prio = ``+0x28``).  **3D**: the screen position
    is unprojected — x = ``+0x34 + +0x54`` (+ shake x ``+0xda88``) minus the layer's scroll x
    (``*(+0xdba8) + 0x30·layer``) and the camera ``(int)+0xfc14``, wrapped by the map width ·
    32 (C remainder) when the layer wraps in x (layer byte 3); y likewise from ``+0x58 + 16``
    (byte 4, height · 32, ``+0xfc18``) and then ``+ +0x38``; the pair is multiplied by the zoom
    ``+0xdbb8`` and ``MtxGraphics3D::UnProjectRatio(x, y, −height (+0x14))`` gives a vector4
    whose z / w is the depth ratio *r*: a chara with *r* < 0 or *r* > 1 is not drawn (NaN is),
    else depth = ``field_constant[0x52 + prio] + (int)((1 − r) · 4096) + layer``.  Weight:
    7 for cell flag 0x1000, else 4 for 0x80, else 1 for 0x2000, else ``3·layer + 1`` when
    ``GameClass+8`` is 1, else 1.
  - shaking: ``+0xda78`` bit 1, or the chara's bit in the shake mask (``+0xdaa4``; word
    ``index / 32`` (C division), bit ``index & 31``, index = ``+0x50``).
* **Sort** ``GameClass::IndexSort(keys, 0x144, indices, ascending)``: an exchange sort over all
  324 slots (``i < j``: swap when ``keys[i] >= keys[j]`` ascending — equal keys swap too, so it
  is not stable; descending swaps when ``keys[i] < keys[j]``).
* **Dispatch** (``DrawMapAll``): walk the sorted indices until the first −1: effect →
  ``MtxEfcCtrl::Draw(ctrl, g3d, FieldClass+0xdbd0)``; layer → ``DrawMapChips(l, scroll +0x28,
  scroll +0x2c)`` if *l* < the layer count and it has tiles; chara → ``DrawChara``.
  ``SetDepthTest(false)`` before each entry and once at the end.  An entry whose key is above
  0x0fffffff sorts behind the empty slots and is never drawn; one equal to it may be.

``vector4::Mul`` is ``out[k] = fma(M[12+k], w, fma(M[8+k], z, fma(M[k], x, M[4+k]·y)))`` with
fused multiply-adds (binary32); ``UnProjectRatio`` multiplies (x, y, z, 1) by the matrices at
``MtxGraphics3D+0x1c`` and ``+0x5c`` in turn.
"""

from __future__ import annotations

import math
import struct
from typing import Dict, List, Optional, Sequence, Tuple

from ffd.effects.keyframe import f32, fma32, trunc_i32
from ffd.field import chips as C

N_SLOTS = 0x144
EMPTY_KEY = 0x0FFFFFFF
T_EFFECT, T_LAYER, T_CHARA = 0x4000000, 0x2000000, 0x1000000
N_CHARAS = 64
SHOWN = 0xc00
F_HIDE, F_W7, F_W4, F_W1 = 0x40, 0x1000, 0x80, 0x2000
PRIO_TABLE = 0x52                 # field_constant.dat: signed priority offsets
MASK_BASE = 3                     # Scene.mask[3] is FieldClass+0xdaa4 (index 0..31)


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _s8(v: int) -> int:
    v &= 0xFF
    return v - 0x100 if v & 0x80 else v


def _sdiv(a: int, b: int) -> int:
    """``sdiv`` (32-bit): toward zero, x / 0 = 0, INT_MIN / −1 = INT_MIN."""
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b > 0) else -q)


# ------------------------------------------------------------- float helpers ---
def mul4(v: Sequence[float], m: Sequence[float]) -> List[float]:
    """``vector4::Mul(matrix44)`` — row vector × 4×4 matrix, fused multiply-adds."""
    x, y, z, w = v
    return [fma32(m[12 + k], w, fma32(m[8 + k], z, fma32(m[k], x, f32(m[4 + k] * y))))
            for k in range(4)]


def unproject_ratio(m1: Sequence[float], m2: Sequence[float], v3: Sequence[float]):
    """``MtxGraphics3D::UnProjectRatio(vector3)`` → the vector4 (s0..s3)."""
    return mul4(mul4((v3[0], v3[1], v3[2], 1.0), m1), m2)


def fdiv32(a: float, b: float) -> float:
    """``fdiv`` in binary32 (IEEE specials; the double quotient rounds correctly)."""
    if math.isnan(a) or math.isnan(b) or (a == 0 and b == 0) or \
            (math.isinf(a) and math.isinf(b)):
        return math.nan
    if b == 0:
        return math.copysign(math.inf, a) * math.copysign(1.0, b)
    return f32(a / b)


def _floats(hexstr: str) -> List[float]:
    return list(struct.unpack('<16f', bytes.fromhex(hexstr)))


# ------------------------------------------------------------------- scene ---
class Chara:
    """The fields of a 200-byte field chara the sort reads."""

    __slots__ = ('flags', 'layer', 'cx', 'cy', 'height', 'prio', 'ox', 'oy', 'px', 'py',
                 'index')
    FIELDS = __slots__
    OFFSETS = (0x48, 8, 0xc, 0x10, 0x14, 0x28, 0x34, 0x38, 0x54, 0x58, 0x50)

    def __init__(self, *vals):
        for k, v in zip(self.FIELDS, vals or (0,) * len(self.FIELDS)):
            setattr(self, k, v)

    def as_list(self):
        return [getattr(self, k) for k in self.FIELDS]


class Scene:
    """What ``SortIndexOfChara`` reads: the chip world (layers, records, the flag table,
    ``field_constant.dat``), the view mode, effects' draw orders, the overhead threshold,
    per-layer scroll records (``scroll[l + 1]`` for layer *l* = −1 … n: sx, sy, +0x28, +0x2c),
    shake byte / offsets / the six words FieldClass+0xda98..+0xdaac (``mask``), camera
    (``+0xfc14`` / ``+0xfc18``), zoom, ``GameClass+8``, the two unprojection matrices and the 64
    charas."""

    def __init__(self, world: C.ChipWorld, view=0, effects=(), threshold=0, scroll=None,
                 shake=0, shake_xy=(0, 0), mask=None, cam=(0.0, 0.0), zoom=(1.0, 1.0), app=0,
                 m1=None, m2=None, charas=None):
        self.world, self.view, self.effects = world, view, list(effects)
        self.threshold = threshold
        self.scroll = scroll or [[0, 0, 0, 0] for _ in range(len(world.layers) + 2)]
        self.shake, self.shake_xy = shake, tuple(shake_xy)
        self.mask = list(mask or [0] * 6)
        self.cam, self.zoom, self.app = tuple(cam), tuple(zoom), app
        ident = [1.0 if i % 5 == 0 else 0.0 for i in range(16)]
        self.m1, self.m2 = list(m1 or ident), list(m2 or ident)
        self.charas: Dict[int, Chara] = dict(charas or {})

    def chara(self, c: int) -> Chara:
        return self.charas.get(c) or Chara()

    def scroll_of(self, layer: int):
        return self.scroll[layer + 1]


def is_shake_target(sc: Scene, ch: Chara) -> bool:
    """``FieldClass::IsShakeTargetOfChara``."""
    i = _s32(ch.index)
    word = sc.mask[MASK_BASE + _sdiv(i, 32)]
    return bool(word & (1 << (i & 31)) & 0xFFFFFFFF)


def _shaking(sc: Scene, ch: Chara) -> bool:
    return bool(sc.shake >> 1 & 1) or is_shake_target(sc, ch)


def cell_flags(sc: Scene, ch: Chara) -> int:
    """The chara's cell flags as the sort reads them (``GetFloorAttributeOfChara``)."""
    return C.floor_attribute_of_position(sc.world, _s32(ch.layer), _s32(ch.cx), _s32(ch.cy))


def _axis(sc: Scene, ch: Chara, v: int, k: int, wraps: bool, size: int, cam: float) -> int:
    v = _s32(v + sc.shake_xy[k]) if _shaking(sc, ch) else v
    s = _s32(sc.scroll_of(_s32(ch.layer))[k])
    c = trunc_i32(f32(cam))
    if not wraps:
        return _s32(v - _s32(s + c))
    m = _s32(size << 5)
    t = _s32(_s32(v - s) + m)
    return _s32(_s32(t - _s32(_sdiv(t, m) * m)) - c)


def depth_ratio(sc: Scene, ch: Chara) -> float:
    """The 3D-mode ratio z / w of the chara's unprojected screen position."""
    w = sc.world
    layer = _s32(ch.layer)
    lay = w.layers[layer] if 0 <= layer < len(w.layers) else None
    x = _axis(sc, ch, _s32(ch.ox + ch.px), 0, bool(lay and lay.wrap_x), w.w, sc.cam[0])
    y = _axis(sc, ch, _s32(ch.py + 0x10), 1, bool(lay and lay.wrap_y), w.h, sc.cam[1])
    y = _s32(ch.oy + y)
    v = (f32(sc.zoom[0] * f32(float(x))), f32(sc.zoom[1] * f32(float(y))),
         f32(float(_s32(-ch.height))))
    out = unproject_ratio(sc.m1, sc.m2, v)
    return fdiv32(out[2], out[3])


def chara_key(sc: Scene, ch: Chara) -> Optional[int]:
    """A shown chara's sort key, or None when the sort leaves it out."""
    flags = cell_flags(sc, ch) & 0xFFFFFFFF
    if flags & F_HIDE:
        return None
    prio = _s8(sc.world.const_byte(PRIO_TABLE + _s32(ch.prio)))
    if sc.view == 1:
        r = depth_ratio(sc, ch)
        if r < 0.0 or r > 1.0:
            return None
        depth = _s32(_s32(prio + trunc_i32(f32(1.0 - r) * 4096.0)) + ch.layer)
    else:
        y = _s32(ch.py + 0x10)
        if _shaking(sc, ch):
            y = _s32(y + sc.shake_xy[1])
        depth = _s32(y + prio)
    if flags & F_W7:
        weight = 7
    elif flags & F_W4:
        weight = 4
    elif flags & F_W1:
        weight = 1
    else:
        weight = _s32(ch.layer * 3 + 1) if sc.app == 1 else 1
    return _s32(depth + (weight << 16))


def entries(sc: Scene) -> List[Tuple[int, int]]:
    """(index word, key) for every slot the sort fills, in fill order."""
    out = []
    for i, order in enumerate(sc.effects):
        key = order << 16 if sc.view == 1 else order << 16 | 0xffff
        out.append((T_EFFECT | i, _s32(key)))
    n = len(sc.world.layers)
    for l, L in enumerate(sc.world.layers):
        if L.tiles:
            out.append((T_LAYER | l, _s32(l + ((l * 0x30000) if l > sc.threshold else 0) - n)))
    for c in range(N_CHARAS):
        ch = sc.charas.get(c)
        if ch is None or ~ch.flags & SHOWN:
            continue
        k = chara_key(sc, ch)
        if k is not None:
            out.append((T_CHARA | c, k))
    return out


def index_sort(keys: List[int], idx: List[int], ascending: bool = True) -> None:
    """``GameClass::IndexSort(keys, n, indices, flag)`` in place (exchange sort)."""
    n = len(keys)
    for i in range(n):
        for j in range(i + 1, n):
            if (keys[i] < keys[j]) != ascending:
                keys[i], keys[j] = keys[j], keys[i]
                idx[i], idx[j] = idx[j], idx[i]


def sort_index(sc: Scene) -> Tuple[List[int], List[int]]:
    """``SortIndexOfChara`` → (indices, keys) after the sort, 324 each."""
    ent = entries(sc)
    if len(ent) > N_SLOTS:
        raise ValueError('more drawables than sort slots')
    idx = [e[0] for e in ent] + [-1] * (N_SLOTS - len(ent))
    keys = [e[1] for e in ent] + [EMPTY_KEY] * (N_SLOTS - len(ent))
    index_sort(keys, idx, True)
    return idx, keys


def draw_list(sc: Scene, idx: Sequence[int]) -> List[list]:
    """``DrawMapAll``'s calls for sorted *idx*: ``['efc', i]``, ``['chips', l, a, b]``,
    ``['chara', c]``, each after one ``SetDepthTest(false)`` (``['depth']``), one more at the
    end."""
    ops: List[list] = []
    n = len(sc.world.layers)
    for v in idx:
        if v == -1:
            break
        ops.append(['depth'])
        kind, k = v & 0xFF000000, v & 0xFFFFFF
        if kind == T_EFFECT:
            ops.append(['efc', k])
        elif kind == T_LAYER:
            if k < n and sc.world.layers[k].tiles:
                s = sc.scroll_of(k)
                ops.append(['chips', k, _s32(s[2]), _s32(s[3])])
        elif kind == T_CHARA:
            ops.append(['chara', k])
    ops.append(['depth'])
    return ops


# ----------------------------------------------------------------- vectors ---
SCHEMA = 'fforacle.field.draw_order/1'
FAMILIES = ('indexsort', 'unproject', 'sort2d', 'sort3d', 'drawall')


def scene_json(sc: Scene) -> dict:
    from ffd.field.chip_vectors import world_json
    wj = world_json(sc.world)
    for k in ('clear', 'frame', 'slots', 'tinfo'):
        wj.pop(k)
    return {'world': wj, 'view': sc.view, 'effects': sc.effects, 'threshold': sc.threshold,
            'scroll': sc.scroll, 'shake': sc.shake, 'shake_xy': list(sc.shake_xy),
            'mask': sc.mask, 'cam': list(sc.cam), 'zoom': list(sc.zoom), 'app': sc.app,
            'm1': struct.pack('<16f', *sc.m1).hex(), 'm2': struct.pack('<16f', *sc.m2).hex(),
            'charas': {str(c): ch.as_list() for c, ch in sorted(sc.charas.items())}}


def scene_of(d: dict) -> Scene:
    from ffd.field.chip_vectors import world_of
    wj = dict(d['world'], clear=0, frame=0, slots=[[-1, 0, 0, 0], [-1, 0, 0, 0]],
              tinfo=[[0] * 4, [0] * 4])
    return Scene(world_of(wj), d['view'], d['effects'], d['threshold'],
                 [list(s) for s in d['scroll']], d['shake'], d['shake_xy'], d['mask'],
                 d['cam'], d['zoom'], d['app'], _floats(d['m1']), _floats(d['m2']),
                 {int(c): Chara(*v) for c, v in d['charas'].items()})


def _bits(v: float) -> str:
    return struct.pack('<f', v).hex()


def model_vector(case) -> dict:
    """One vector's expected outputs (schema ``fforacle.field.draw_order/1``)."""
    fam, a = case['case'], case['args']
    if fam == 'indexsort':
        keys, idx = list(a['keys']), list(a['idx'])
        index_sort(keys, idx, bool(a['asc']))
        return {'keys': keys, 'idx': idx}
    if fam == 'unproject':
        out = unproject_ratio(_floats(a['m1']), _floats(a['m2']),
                              struct.unpack('<3f', bytes.fromhex(a['v'])))
        return {'out': ''.join(_bits(x) for x in out)}
    sc = scene_of(case['state'])
    idx, keys = sort_index(sc)
    if fam == 'drawall':
        return {'draw': draw_list(sc, idx)}
    return {'idx': idx, 'keys': keys}


def replay(vec):
    """(model output == ``vec['expect']``, the model output)."""
    got = model_vector(vec)
    return all(got.get(k) == v for k, v in vec['expect'].items()), got
