"""``MtxAnmData`` — one animation record of ``btlanm_sp.dat`` / ``field_anm.dat`` and what its
``Draw`` emits for (animation id, time).

Transcribed from ``MtxAnmData::SetData`` (c:36066), ``CalcLoopFrame`` (c:36290),
``CalcFrameIndex`` (c:36329) and ``Draw`` (c:36132) — MEDIUM (decompile, not yet run under the
ARM oracle; the effect player uses it for previews only).

Record layout (six section offsets from the record start):

====  =========================================================================
 0    header: u32 animation count, i16 sprite count, i16 image count, then
      image count × (i16 group, i16 entry) texture bindings
 1    sprites, 10 B: image index, u, v, w, h (i16)
 2    animations, 16 B: key count, first key, loop count, first loop (i32)
 3    loops, 6 B: start, end, limit (i16)
 4    keys, 8 B: duration (i16), part count (i16), first part (i32)
 5    parts, 20 B: sprite (i16), x, y (i16), two unread i16 (retail 1, 1), orientation (i16
      @+0xa, DrawImageEx flags), colour (4 B @+0xc stored A, B, G, R), rotation (f32 @+0x10,
      degrees, about +z)
====  =========================================================================
"""
from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass
class SpriteDraw:
    """One part: translate(x, y) · rotate(rot°) · DrawImageEx(image, 0, 0, w, h, u, v, w, h,
    orientation, rgba, anchor 9)."""
    image: int
    u: int
    v: int
    w: int
    h: int
    x: int
    y: int
    rot: float
    orient: int
    rgba: tuple      # (r, g, b, a) 0..255


class AnimeData:
    def __init__(self, raw: bytes, base: int = 0):
        self.raw, self.base = raw, base
        sec = struct.unpack_from('<6i', raw, base)
        self.sec = sec
        s0 = base + sec[0]
        self.n_anims, self.n_sprites, self.n_images = struct.unpack_from('<Ihh', raw, s0)
        self.bindings = [struct.unpack_from('<hh', raw, s0 + 8 + 4 * i) for i in range(self.n_images)]

    @classmethod
    def from_archive(cls, raw: bytes, bank: int, entry: int):
        b = struct.unpack_from('<i', raw, 4 + 4 * bank)[0]
        e = b + struct.unpack_from('<i', raw, b + 4 + 4 * entry)[0]
        return cls(raw, e)

    def _u(self, sec, stride, i, fmt):
        return struct.unpack_from(fmt, self.raw, self.base + self.sec[sec] + stride * i)

    def anim(self, a):
        return self._u(2, 16, a, '<4i')

    def loop_frame(self, a: int, f: int) -> int:
        _nk, _fk, nl, fl = self.anim(a)
        for i in range(nl):
            start, end, limit = self._u(3, 6, fl + i, '<3h')
            if f < start:
                break
            ln = end - start
            if ln != 0 and start <= end and (limit < 1 or f <= limit):
                f = (f - start) - int((f - start) / ln) * ln + start
        return f

    def key_index(self, a: int, f: int) -> int:
        nk, fk, _nl, _fl = self.anim(a)
        if nk < 2:
            return 0
        for i in range(nk - 1):
            f -= self._u(4, 8, fk + i, '<hhi')[0]
            if f < 0:
                return i
        return nk - 1

    def total_duration(self, a: int) -> int:
        nk, fk, _nl, _fl = self.anim(a)
        return sum(self._u(4, 8, fk + i, '<hhi')[0] for i in range(nk))

    def draw(self, a: int, frame: int, color: tuple = None) -> list:
        """``MtxAnmData::Draw(anime a, time frame)`` → the parts it draws, in order. The caller
        applies the record-level translate + ``Flip``; ``color`` (r, g, b, a) multiplies each part
        (retail skips the multiply for colour −1 = opaque white). The half-texel variant
        (``this[0x14]``: u, v + 0.5, w, h − 1) is not modelled."""
        if not 0 <= a < self.n_anims:
            return []
        f = self.loop_frame(a, frame)
        _nk, fk, _nl, _fl = self.anim(a)
        k = self.key_index(a, f)
        _dur, nparts, first = self._u(4, 8, fk + k, '<hhi')
        out = []
        for p in range(max(0, nparts)):
            spr, x, y, _u6, _u8, orient, col, rot = self._u(5, 20, first + p, '<hhhhhh4sf')
            if spr < 0 or spr >= self.n_sprites:
                continue
            img, u, v, w, h = self._u(1, 10, spr, '<5h')
            if img < 0 or img > self.n_images:        # retail tests <=, not <
                continue
            rgba = (col[3], col[2], col[1], col[0])
            if color is not None:
                rgba = mul_rgba(rgba, color)
            out.append(SpriteDraw(img, u, v, w, h, x, y, rot, orient, rgba))
        return out


def mul_rgba(a: tuple, b: tuple) -> tuple:
    """``color4b::Mul`` — per channel a·b/255 (MEDIUM: rounding not yet confirmed)."""
    return tuple(x * y // 255 for x, y in zip(a, b))
