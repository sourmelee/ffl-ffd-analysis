"""Effect player service: ``btlefc_sp.dat`` record → per-frame KeyFrameParams, draw stream and a
rendered preview.  Headless (used by the Effect Player tab and ``tools/effect_render.py``)."""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from ffd.effects import keyframe as K
from ffd.effects.anime import AnimeData
from ffd.effects.render import Canvas, render_ops
from ffd.services.assets import AssetSource
from ffd.services.cache import ByteLRU

KIND_NAMES = {0: 'none', 1: 'image', 2: 'weapon/obj', 3: 'animation', 4: 'nested', 5: 'rect', 7: 'circle'}
SOURCE_NAMES = {0: 'base obj', 1: 'target obj', 2: 'weapon', 5: 'monster/char'}
BLEND_NAMES = {0: 'off', 1: 'alpha', 2: 'add', 3: 'alpha', 4: 'mul(0,src)', 5: 'mul(dst,0)',
               6: 'dst·src+dst', 7: 'screen-ish'}

# KeyFrameParam fields worth showing (offset, name, fmt)
KFP_FIELDS = [
    (0x00, 'visible', 'i'), (0x40, 'anchor bytes', '4B'), (0x44, 'pos', '3f'), (0x50, 'polar angle', 'f'),
    (0x54, 'radii', '2f'), (0x5c, 'rotation°', 'f'), (0x60, 'scale', '3f'), (0x6c, 'colour', '4f'),
    (0x7c, 'blend', 'i'), (0x90, 'ch0 f', 'f'), (0x94, 'ch0 key f', 'f'), (0x98, 'anchor xyz', '3f'),
    (0xa4, 'final pos', '3f'), (0xb0, 'anchored', 'B'),
]


def archive_index(raw: bytes):
    """[(bank, [entry count])] of a bank/entry archive (btlefc / btlanm)."""
    nb = struct.unpack_from('<i', raw, 0)[0]
    out = []
    for b in range(nb):
        bo = struct.unpack_from('<i', raw, 4 + 4 * b)[0]
        out.append((b, struct.unpack_from('<i', raw, bo)[0]))
    return out


def record_offset(raw: bytes, bank: int, entry: int) -> int:
    b = struct.unpack_from('<i', raw, 4 + 4 * bank)[0]
    return b + struct.unpack_from('<i', raw, b + 4 + 4 * entry)[0]


@dataclass
class LayerInfo:
    index: int
    type: int
    kind: int
    a: int
    b: int
    raw: tuple
    anime: Optional[AnimeData] = None

    @property
    def label(self) -> str:
        if self.type != 0:
            return f'{self.index}: event layer {self.raw[1:4]}'
        k = KIND_NAMES.get(self.kind, str(self.kind))
        src = ''
        if self.kind in (2, 3):
            src = SOURCE_NAMES.get(self.a, f'btlanm {self.a}/{self.b}')
        elif self.kind == 1:
            src = f'efcimg{self.a}_{self.b}_0'
        elif self.kind == 4:
            src = f'effect {self.a}/{self.b}'
        return f'{self.index}: {k} {src}'.rstrip()


@dataclass
class FrameResult:
    frame: int
    kps: list
    ops: list
    image: object = None
    stats: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)


def find_libjniproxy() -> Optional[str]:
    """``$FFD_LIBJNIPROXY`` or the project's extracted APK (same default as the test suites)."""
    env = os.environ.get('FFD_LIBJNIPROXY')
    if env and os.path.isfile(env):
        return env
    py = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cand = os.path.join(os.path.dirname(py), 'Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so')
    return cand if os.path.isfile(cand) else None


class EffectSession:
    """One effect record being played.  Frames are evaluated in order from 0 (SetViewParam keeps
    a few fields between ticks), with a snapshot cache so scrubbing backwards is cheap."""

    def __init__(self, assets: AssetSource, so_path: Optional[str] = None):
        self.assets = assets
        self.efc = assets.get('btlefc_sp.dat')
        self.anm = assets.get('btlanm_sp.dat')
        if self.efc is None:
            raise FileNotFoundError('btlefc_sp.dat not found in the loaded sources')
        self.sine_exact = False
        self.sine = K.SineTable.approximate()
        so_path = so_path or find_libjniproxy()
        if so_path:
            try:
                with open(so_path, 'rb') as fh:
                    self.sine = K.SineTable.from_so(fh.read())
                self.sine_exact = True
            except Exception:
                pass
        self.w, self.h = 640, 384
        # object positions are *screen* pixels (top-left origin, y down): the draw stream's
        # translate(W/2, H/2) is cancelled by CalcAnchorPosition's −W/2 (the field's camera-relative
        # "centred" description is the same mapping) — verified on the title logo 7/72 and on
        # full-screen screen-anchored rectangles of the battle effects.
        self.base_pos, self.target_pos = [480.0, 200.0], [176.0, 200.0]
        self.obj_size = (32.0, 48.0)
        self.flip, self.color = 0, 0xffffffff
        self.bg = (0.10, 0.10, 0.12)
        # the acting character's weapon picture (image, palette): weapon layers (kind 3, a = 2)
        # draw btlanm_sp bank 2 over efcimg0_{image}_{palette} (BattleClass::ReadWeaponImage);
        # None leaves them out, as the battle does without a weapon
        self.weapon = None
        self._tex = ByteLRU(64*1024*1024, 128)
        self._cache = ByteLRU(64*1024*1024, 160)
        self.cache_limit = 160
        self.bank = self.entry = None

    # ---- catalogue
    def index(self):
        return archive_index(self.efc)

    def summary(self, bank: int, entry: int) -> str:
        d = K.EffectData(self.efc, record_offset(self.efc, bank, entry))
        kinds = {}
        for i in range(d.nlayers):
            L = d.layer(i)
            key = 'event' if L[0] else KIND_NAMES.get(L[1], str(L[1]))
            kinds[key] = kinds.get(key, 0) + 1
        ev = kinds.pop('event', 0)
        parts = [f'{v}×{k}' for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])]
        if ev:
            parts.append(f'{ev}×event')
        return f'{d.duration}f, ' + ', '.join(parts)

    # ---- selection
    def load(self, bank: int, entry: int):
        self.bank, self.entry = bank, entry
        self.data = K.EffectData(self.efc, record_offset(self.efc, bank, entry))
        self.layers = []
        for i in range(self.data.nlayers):
            L = self.data.layer(i)
            li = LayerInfo(i, L[0], L[1], L[2], L[3], L)
            if L[0] == 0 and L[1] in (2, 3) and L[2] not in (0, 1, 2, 5) and L[2] >= 0 and self.anm:
                try:
                    li.anime = AnimeData.from_archive(self.anm, L[2], L[3])
                except (struct.error, IndexError):
                    li.anime = None
            elif L[0] == 0 and L[1] in (2, 3) and L[2] == 2 and self.weapon is not None and self.anm:
                try:
                    li.anime = AnimeData.from_archive(self.anm, 2, L[3])
                    img, pal = self.weapon
                    li.anime.bindings = [(0, int(img), int(pal))] * max(1, li.anime.n_images)
                except (struct.error, IndexError):
                    li.anime = None
            self.layers.append(li)
        self._cache.clear()
        self.reset()

    @property
    def duration(self) -> int:
        return self.data.duration

    def reset(self):
        self._kps = [K.KeyFrameParam() for _ in range(self.data.nlayers)]
        self._frame = -1
        self._snap = {}

    def _view(self):
        ov = lambda p: K.ObjView(p[0], p[1], *self.obj_size)
        return K.View(self.w, self.h, ov(self.base_pos), ov(self.target_pos), tuple(self.base_pos),
                      tuple(self.target_pos), False, self.sine)

    def _advance_to(self, n: int):
        if n < self._frame:
            best = max((f for f in self._snap if f <= n), default=None)
            if best is None:
                self.reset()
            else:
                self._frame = best
                for kp, b in zip(self._kps, self._snap[best]):
                    kp.b[:] = b
        v = self._view()
        while self._frame < n:
            self._frame += 1
            K.set_view_param(self.data, self._kps, self._frame, v)
            if self._frame % 16 == 0:
                self._snap[self._frame] = [bytes(k.b) for k in self._kps]
                if len(self._snap) > 256:
                    del self._snap[min(self._snap)]

    def texture(self, group: int, entry: int, variant: int = 0):
        key = (group, entry, variant)
        if key not in self._tex:
            im = self.assets.image(f'efcimg{group}_{entry}_{variant}')
            self._tex[key] = None if im is None else np.asarray(im, np.float32) / 255.0
        return self._tex[key]

    def evaluate(self, n: int) -> FrameResult:
        self._advance_to(n)
        notes = []
        # nested (kind 4) layers are not modelled yet: leave them unbound so the stream skips them
        nested = [L.index for L in self.layers if L.type == 0 and L.kind == 4]
        if nested:
            notes.append(f'nested effect layers {nested} skipped (not modelled)')
        dc = K.DrawCtrl(self.w, self.h, flip=self.flip, color=self.color, matrix=True,
                        bound={L.index: True for L in self.layers if L.type == 0 and L.kind != 4})
        try:
            ops = K.draw_ops(self.data, self._kps, dc)
        except NotImplementedError as e:
            notes.append(f'draw stream incomplete: {e}')
            ops = []
        return FrameResult(n, [bytes(k.b) for k in self._kps], ops, notes=notes)

    def annotate(self, ops: list) -> list:
        """Insert ``('layer', li)`` markers: every depth-1 ``push`` opens the next drawable layer."""
        drawable = [L.index for L in self.layers if L.type == 0]
        out, depth, it = [], 0, iter(drawable)
        for op in ops:
            if op[0] == 'push':
                depth += 1
                if depth == 2:
                    out.append(('layer', next(it, -1)))
            elif op[0] == 'pop':
                depth -= 1
            out.append(op)
        return out

    def render(self, n: int, zoom: int = 1, hide: set = frozenset(), solo: Optional[int] = None) -> FrameResult:
        key = (n, zoom, frozenset(hide), solo, self.bg, self.flip, self.color, tuple(self.base_pos),
               tuple(self.target_pos), self.obj_size)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        r = self._render(n, zoom, hide, solo)
        self._cache[key] = r
        while len(self._cache) > self.cache_limit:
            self._cache.popitem(last=False)
        return r

    def cached(self, n: int, zoom: int = 1, hide: set = frozenset(), solo: Optional[int] = None) -> bool:
        return (n, zoom, frozenset(hide), solo, self.bg, self.flip, self.color, tuple(self.base_pos),
                tuple(self.target_pos), self.obj_size) in self._cache

    def _render(self, n: int, zoom: int, hide, solo) -> FrameResult:
        r = self.evaluate(n)
        cv = Canvas(self.w, self.h, self.bg)
        ops = self.annotate(r.ops)
        if hide or solo is not None:
            ops = _filter_layers(ops, hide, solo)
        anime = {L.index: L.anime for L in self.layers if L.anime is not None}
        image = {L.index: (L.a, L.b) for L in self.layers if L.kind == 1 and L.type == 0}
        log = []
        render_ops(cv, ops, anime, self.texture, image, log)
        r.image = cv.to_image(zoom)
        r.stats = {'quads': cv.stats['quads'], 'pixels': cv.stats['pixels'],
                   'missing': sorted(x for x in cv.stats['missing_textures'] if x)}
        r.notes += sorted(set(log))
        return r

    def objects_screen(self):
        """Screen rectangles (x0, y0, x1, y1) of the base / target objects, for overlays."""
        w, h = self.obj_size
        return [(p[0] - w / 2, p[1] - h / 2, p[0] + w / 2, p[1] + h / 2) for p in (self.base_pos, self.target_pos)]


def _filter_layers(ops, hide, solo):
    out, skip, depth = [], False, 0
    for op in ops:
        if op[0] == 'layer':
            li = op[1]
            skip = (li in hide) or (solo is not None and li != solo)
            out.append(op)
            continue
        if op[0] == 'push':
            depth += 1
        if skip and depth >= 2 and op[0] not in ('push', 'pop'):
            if op[0] in ('anm', 'image', 'rect', 'rect_fill', 'circle', 'circle_fill'):
                continue
        if op[0] == 'pop':
            depth -= 1
            if depth < 2:
                skip = False
        out.append(op)
    return out


def decode_kfp(b: bytes) -> list:
    """[(offset, name, value)] for the inspector."""
    out = []
    for off, name, fmt in KFP_FIELDS:
        v = struct.unpack_from('<' + fmt, b, off)
        if fmt.endswith('f'):
            v = tuple(round(x, 3) for x in v)
        out.append((off, name, v[0] if len(v) == 1 else v))
    return out
