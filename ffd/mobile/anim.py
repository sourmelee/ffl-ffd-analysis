"""FFL Mobile animation format (jar ``class_18``, type 1) — parser and renderer.

One format drives the Mobile battle backgrounds (``bganm.dat`` over ``bg.dat``), the
battle character animations (``btlanm.dat``) and the battle effects (``btlefc.dat``).
Read from the jar: ``class_18.method_832`` (parse), ``method_840`` (frame clock),
``method_841`` (2-D draw) and ``method_842`` (the quad corners of each transform).

Layout of one animation blob (all offsets BE s16, relative to the blob start)::

    +0  images  -> [u8 n_images, u8 has_ids, has_ids ? n_images x s16 image id : -]
    +2  sprites -> [u8 n_sprites, n_sprites x (x, y, w, h[, slot]) u8]   (slot only if n_images > 1)
    +4  anims   -> [u8 n_anims, n_anims x s16 anim offset (relative to +4's target)]

    anim   = [u8 n_frames, u8 loop_from, u8 loop_to, n_frames x s16 frame offset (relative to the anim)]
    frame  = [u8 duration, u8 n_parts, parts...]
    part   = u8 flags; flags & 3 selects the kind
      kind 0 (sprite): u8 sprite, x, y, [u8 attr if flags & 0x20], [u8 alpha if flags & 0x10]
              x: flags & 0x08 -> s8 << 3, flags & 0x80 -> s8, else s16
              y: flags & 0x04 -> s8 << 3, flags & 0x40 -> s8, else s16
      kind 1 (fill):   s16 x, s16 y, u8 w, u8 h, u8 r, u8 g, u8 b

``attr`` bits: 1 = mirror horizontally, 2 = mirror vertically, 4 = transpose.  The eight
transforms are the quad mappings of ``method_842`` (see :func:`transform`); the 2-D path
hands ``field_820[attr]`` = {0,1,2,3,4,6,7,5}[attr] to DoJa ``Graphics.setFlipMode``.

Clock (``method_840``): each tick consumes elapsed durations (``duration << 4``) before adding
the speed (16 by default). At speed 16, a fresh frame of duration 1 advances on the second
tick. A loop ``loop_from < loop_to`` jumps back after consuming frame ``loop_to``. A sequence
without a loop holds its final frame.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PIL import Image

#: attr -> DoJa flip mode (``class_18.field_820``)
DOJA_FLIP = (0, 1, 2, 3, 4, 6, 7, 5)


def _s16(b: bytes, o: int) -> int:
    v = (b[o] << 8) | b[o + 1]
    return v - 0x10000 if v & 0x8000 else v


def _s8(v: int) -> int:
    return v - 256 if v & 0x80 else v


@dataclass
class Part:
    kind: int                      # 0 sprite, 1 filled rectangle
    x: int
    y: int
    sprite: int = 0
    attr: int = 0
    alpha: int = 255
    w: int = 0                     # kind 1
    h: int = 0
    rgb: Tuple[int, int, int] = (0, 0, 0)


@dataclass
class Frame:
    duration: int
    parts: List[Part] = field(default_factory=list)


@dataclass
class Sequence_:
    loop_from: int
    loop_to: int
    frames: List[Frame] = field(default_factory=list)


@dataclass
class Anim:
    images: List[int]                          # image ids (bg.dat / bip.dat entries...) or -1
    sprites: List[Tuple[int, int, int, int, int]]   # (sx, sy, w, h, slot)
    anims: List[Sequence_]
    has_ids: bool = True


def parse_anim(data: bytes, off: int = 0) -> Anim:
    """Parse one class_18 blob starting at ``off`` (``method_832``)."""
    o_img = off + _s16(data, off)
    o_spr = off + _s16(data, off + 2)
    o_anm = off + _s16(data, off + 4)
    n_img = data[o_img]
    has_ids = data[o_img + 1] != 0
    images = [(_s16(data, o_img + 2 + 2 * k) if has_ids else -1) for k in range(n_img)]
    n_spr = data[o_spr]
    stride = 5 if n_img > 1 else 4
    sprites = []
    for k in range(n_spr):
        p = o_spr + 1 + k * stride
        slot = data[p + 4] if n_img > 1 else 0
        sprites.append((data[p], data[p + 1], data[p + 2], data[p + 3], slot))
    anims = []
    for a in range(data[o_anm]):
        pa = o_anm + _s16(data, o_anm + 1 + 2 * a)
        seq = Sequence_(loop_from=data[pa + 1], loop_to=data[pa + 2])
        for f in range(data[pa]):
            pf = pa + _s16(data, pa + 3 + 2 * f)
            seq.frames.append(_parse_frame(data, pf))
        anims.append(seq)
    return Anim(images, sprites, anims, has_ids)


def _parse_frame(b: bytes, p: int) -> Frame:
    fr = Frame(duration=b[p])
    n = b[p + 1]
    p += 2
    for _ in range(n):
        fl = b[p]
        p += 1
        kind = fl & 3
        if kind == 0:
            spr = b[p]
            p += 1
            if fl & 0x08:
                x = _s8(b[p]) << 3; p += 1
            elif fl & 0x80:
                x = _s8(b[p]); p += 1
            else:
                x = _s16(b, p); p += 2
            if fl & 0x04:
                y = _s8(b[p]) << 3; p += 1
            elif fl & 0x40:
                y = _s8(b[p]); p += 1
            else:
                y = _s16(b, p); p += 2
            attr = alpha = 0
            if fl & 0x20:
                attr = b[p]; p += 1
            alpha = 255
            if fl & 0x10:
                alpha = b[p]; p += 1
            fr.parts.append(Part(0, x, y, sprite=spr, attr=attr, alpha=alpha))
        elif kind == 1:
            fr.parts.append(Part(1, _s16(b, p), _s16(b, p + 2), w=b[p + 4], h=b[p + 5],
                                 rgb=(b[p + 6], b[p + 7], b[p + 8])))
            p += 9
        else:
            # method_841 skips such a part without advancing; no shipped data has one
            raise ValueError(f"part kind {kind} at {p - 1:#x}")
    return fr


def frame_at(seq: Sequence_, ticks: int, speed: int = 16) -> int:
    """Frame index after ``ticks`` calls of ``method_840`` (fresh start, frame 0)."""
    cur, acc = 0, 0
    if not seq.frames:
        return 0
    for _ in range(ticks):
        while True:
            need = seq.frames[cur].duration << 4
            if acc < need:
                acc += speed
                break
            acc -= need
            if seq.loop_to - seq.loop_from > 0 and cur == seq.loop_to:
                cur = seq.loop_from
            else:
                cur += 1
            if cur >= len(seq.frames):
                cur -= 1
    return cur


def transform(img: Image.Image, attr: int) -> Image.Image:
    """Apply a part's transform to the source region (``method_842`` corner mapping).

    0 identity, 1 mirror x, 2 mirror y, 3 rotate 180, 4 rotate 90 counter-clockwise,
    5 rotate 90 clockwise, 6 transpose, 7 anti-transpose."""
    T = Image.Transpose
    ops = {0: None, 1: T.FLIP_LEFT_RIGHT, 2: T.FLIP_TOP_BOTTOM, 3: T.ROTATE_180,
           4: T.ROTATE_90, 5: T.ROTATE_270, 6: T.TRANSPOSE, 7: T.TRANSVERSE}
    op = ops[attr & 7]
    return img if op is None else img.transpose(op)


def render_frame(an: Anim, images: Dict[int, Image.Image], anim: int = 0, frame: int = 0,
                 canvas: Optional[Image.Image] = None, origin: Tuple[int, int] = (0, 0),
                 size: Tuple[int, int] = (240, 320), background=(0, 0, 0, 0),
                 alpha: int = 255) -> Image.Image:
    """Draw one frame like ``method_841`` with no global flags (images by slot)."""
    if canvas is None:
        canvas = Image.new("RGBA", size, background)
    if anim >= len(an.anims) or not an.anims[anim].frames:
        return canvas
    fr = an.anims[anim].frames[min(frame, len(an.anims[anim].frames) - 1)]
    ox, oy = origin
    for pt in fr.parts:
        a = alpha * pt.alpha // 255
        if pt.kind == 1:
            w, h = pt.w, pt.h
            if pt.attr & 4:
                w, h = h, w
            box = Image.new("RGBA", (w, h), pt.rgb + (a,))
            canvas.alpha_composite(box, (max(0, pt.x + ox), max(0, pt.y + oy))) if w and h else None
            continue
        sx, sy, w, h, slot = an.sprites[pt.sprite]
        src = images.get(slot)
        if src is None or w <= 0 or h <= 0:
            continue
        reg = transform(src.crop((sx, sy, sx + w, sy + h)).convert("RGBA"), pt.attr)
        if a < 255:
            r, g, b, al = reg.split()
            reg = Image.merge("RGBA", (r, g, b, al.point(lambda v: v * a // 255)))
        _paste(canvas, reg, pt.x + ox, pt.y + oy)
    return canvas


def _paste(canvas: Image.Image, img: Image.Image, x: int, y: int) -> None:
    """alpha_composite that tolerates negative / overflowing positions (clips)."""
    cx0, cy0 = max(0, x), max(0, y)
    cx1, cy1 = min(canvas.width, x + img.width), min(canvas.height, y + img.height)
    if cx0 >= cx1 or cy0 >= cy1:
        return
    canvas.alpha_composite(img.crop((cx0 - x, cy0 - y, cx1 - x, cy1 - y)), (cx0, cy0))


def bounds(an: Anim, anim: int = 0, frame: int = 0) -> Optional[Tuple[int, int, int, int]]:
    """(x0, y0, x1, y1) of the parts of one frame, origin-relative."""
    if anim >= len(an.anims) or not an.anims[anim].frames:
        return None
    fr = an.anims[anim].frames[min(frame, len(an.anims[anim].frames) - 1)]
    box = None
    for pt in fr.parts:
        if pt.kind == 1:
            w, h = pt.w, pt.h
        else:
            _sx, _sy, w, h, _slot = an.sprites[pt.sprite]
        if pt.attr & 4:
            w, h = h, w
        b = (pt.x, pt.y, pt.x + w, pt.y + h)
        box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
    return box


def iter_pack(data: bytes):
    """(index, offset) of each non-empty blob in a TOC pack (bganm / btlanm / btlefc)."""
    n = int.from_bytes(data[0:4], "big") // 4
    offs = [int.from_bytes(data[4 * i:4 * i + 4], "big") for i in range(n)]
    for i in range(n - 1):
        if offs[i + 1] - offs[i] > 0:
            yield i, offs[i]
