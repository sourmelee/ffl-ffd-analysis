"""The DoJa calls FFL Mobile's pictures make (``a.method_841`` = decompile
``class_18.method_841``) and the field's far background (``i.method_378`` and the far part of
``i.method_180``).

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the
jar under the JVM oracle, ``tools/mobile_screen_oracle.py`` part ``far``).

**A picture** (``class_18``, :class:`ffd.mobile.effects.Picture`) draws at (x + ox, y + oy)
(mirrored to 240 − x with flag 1) unless flag 32 hides it or its alpha is ≤ 0: kind 0 one
region of its first image (aligned by ``align_x`` / ``align_y``: 2 centred, 4 right / bottom),
kind 1 the parts of the current frame (images through ``j.method_985``: ``setFlipMode``,
``setAlpha`` when < 255, ``drawImage(img, x, y, sx, sy, w, h)``, alpha back to 255, flip 0;
rectangles through ``setColor`` + ``fillRect``; part alpha = alpha · part alpha / 255), kind 2
a rectangle in its colour — whose ``setColor`` goes to the game's current Graphics
(``j.field_1032``), not the one drawn on.  Parts wholly off the 240 × 320 screen are skipped; a part
attribute above 7 indexes past the flip table (``ArrayIndexOutOfBoundsException``).

**The far background** (map flag 0x100000; ``i.field_340``: up to three pictures, one per
animation of the far template; ``i.field_341``: [0] / [1] accumulated camera x / y, [2..5] the
rect of animation 0 (x, y, w, h), [7..8] / [10..11] layer 1..2 offsets): each frame, with more
than one layer, the accumulator adds the camera step since the last frame (``method_346``: the
step through the map seam when it is longer than the map less one cell) and layer *i* ≥ 1 keeps
acc mod (k · w) / acc mod (2k · h), k = const[151] · layers halved per layer; then every layer
picture ticks.  The draw: without the flag a ``fillRect`` of the whole screen in the map's
background colour (``field_355``) **directly** on the target (under everything the queue holds);
with it layer 0 at (0, 0) and each further layer tiled over a 3 × 3 grid at
x = (c + 1)·w − (off_x / k + w) mod w, y = r·h + (off_y / 2k + h) mod h, c, r ∈ {−1, 0, 1},
kept while x + w ≥ 0, x < 2w, y + h ≥ 0, y < 2h — all drawn directly.
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from ffd.mobile import draw_queue as DQ
from ffd.mobile.anim import DOJA_FLIP
from ffd.mobile.effects import Picture, _s16, _s8
from ffd.mobile.field_screen import jdiv, jmod, s32

W, H = 240, 320


def _image(rec: DQ.Recorder, target: str, slot_name: str, x, y, sx, sy, w, h, flip, alpha):
    """``j.method_985``."""
    rec.add(target, "setFlipMode", flip)
    if alpha < 255:
        rec.set_alpha(slot_name, alpha)
    rec.draw_image(target, slot_name, x, y, sx, sy, w, h)
    if alpha < 255:
        rec.set_alpha(slot_name, 255)
    rec.add(target, "setFlipMode", 0)


def picture_calls(p: Picture, rec: DQ.Recorder, target: str,
                  exists: Callable[[int], bool] = lambda slot: True) -> None:
    """``class_18.method_841(g)`` as DoJa calls (images by palette slot, ``slot<n>``; *exists*
    says which slots hold an image).  Effects (``field_844`` ≠ 0) are battle-only."""
    if not (p.slots is not None or p.kind in (2, 3)):
        return
    if p.flags & 32:
        return
    mirror = bool(p.flags & 1)
    fx, fy, ft = mirror, False, False
    if p.flags & 2:
        fx = not fx
    if p.flags & 4:
        fy = True
    if p.flags & 8:
        ft = True
        if mirror:
            fx, fy = not fx, not fy
    alpha = p.alpha
    if alpha <= 0:
        return
    if p.special:
        raise NotImplementedError("picture effects (field_844) are battle-only")
    x0, y0 = s32(p.x + p.ox), s32(p.y + p.oy)
    if mirror:
        x0 = s32(240 - x0)
    if p.kind == 0:
        if p.slots is None or p.slots[0] < 0 or not exists(p.slots[0]):
            return
        x, y, w, h = x0, y0, p.rw, p.rh
        if p.align_x & 2:
            x -= w >> 1
        elif p.align_x & 4:
            x -= w
        if p.align_y & 2:
            y -= h >> 1
        elif p.align_y & 4:
            y -= h
        if w > 0 and h > 0:
            a = (1 if fx else 0) ^ (2 if fy else 0) ^ (4 if ft else 0)
            if x + w >= 0 and x <= W and y + h >= 0 and y <= H:
                _image(rec, target, f"slot{p.slots[0]}", x, y, p.rx, p.ry, w, h, DOJA_FLIP[a], alpha)
        return
    if p.kind == 1:
        d = p.data
        pa = p.o_anm + _s16(d, p.o_anm + 1 + (p.anim << 1))
        pf = pa + _s16(d, pa + 3 + (p.current_frame() << 1))
        q = pf + 2
        for _ in range(d[pf + 1]):
            fl = d[q]
            q += 1
            kind = fl & 3
            attr, pa_ = 0, 255
            if kind == 0:
                spr = d[q]
                q += 1
                if fl & 8:
                    x = _s8(d[q]) << 3; q += 1
                elif fl & 128:
                    x = _s8(d[q]); q += 1
                else:
                    x = _s16(d, q); q += 2
                if fl & 4:
                    y = _s8(d[q]) << 3; q += 1
                elif fl & 64:
                    y = _s8(d[q]); q += 1
                else:
                    y = _s16(d, q); q += 2
                if fl & 32:
                    attr = d[q]; q += 1
                if fl & 16:
                    pa_ = d[q]; q += 1
                if p.n_images > 1:
                    r = p.o_spr + 1 + spr * 5
                    slot_i = d[r + 4]
                else:
                    r = p.o_spr + 1 + (spr << 2)
                    slot_i = 0
                sx, sy, w, h = d[r], d[r + 1], d[r + 2], d[r + 3]
                if p.slots is None or p.slots[slot_i] < 0 or not exists(p.slots[slot_i]):
                    continue
            elif kind == 1:
                x, y = _s16(d, q), _s16(d, q + 2)
                w, h = d[q + 4], d[q + 5]
                rgb = (d[q + 6], d[q + 7], d[q + 8])
                q += 9
            else:
                continue
            if fx:
                x = -x
                if attr & 4:
                    x -= h
                    attr ^= 2
                else:
                    x -= w
                    attr ^= 1
            if fy:
                y = -y
                if attr & 4:
                    y -= w
                    attr ^= 1
                else:
                    y -= h
                    attr ^= 2
            if ft:
                t = x
                x = y
                y = -t - h if attr & 4 else -t - w
                attr ^= 4
            x, y = s32(x + x0), s32(y + y0)
            a2 = jdiv(s32(alpha * pa_), 255)
            vis = (x + h >= 0 and y + w >= 0) if attr & 4 else (x + w >= 0 and y + h >= 0)
            if not (vis and x <= W and y <= H):
                continue
            if kind == 0:
                if attr > 7:
                    raise IndexError(f"flip table index {attr}")
                _image(rec, target, f"slot{p.slots[slot_i]}", x, y, sx, sy, w, h, DOJA_FLIP[attr], a2)
            else:
                if attr & 4:
                    w, h = h, w
                rec.add(target, "setColor", DQ.set_color_of(DQ.argb(rgb[0], rgb[1], rgb[2], a2)))
                rec.add(target, "fillRect", x, y, w, h)
        return
    if p.kind == 2:
        x, y, w, h = x0, y0, p.rw, p.rh
        if p.align_x & 2:
            x -= w >> 1
        elif p.align_x & 4:
            x -= w
        if p.align_y & 2:
            y -= h >> 1
        elif p.align_y & 4:
            y -= h
        c = p.color & 0xFFFFFFFF
        rec.add(DQ.SCREEN, "setColor", DQ.set_color_of(DQ.argb(c >> 24, c >> 16 & 0xFF, c >> 8 & 0xFF,
                                                                alpha)))
        rec.add(target, "fillRect", x, y, w, h)


# ------------------------------------------------------------------- the far ---
def seam_step(cells: int, now: int, last: int) -> int:
    """``method_346``: now − last, through the map seam when longer than the map less one
    cell (16 px cells)."""
    d = s32(now - last)
    if abs(d) > s32((cells << 4) - 16):
        d = s32(now - s32(last + (cells << 4))) if last < 0 else s32(s32(now + (cells << 4)) - last)
    return d


def update_far(far: List[int], pics: Sequence[Picture], const: bytes, size, scroll: Sequence[int]
               ) -> None:
    """The far part of ``method_180`` (after ``method_348`` moved *scroll* = ``field_345``);
    *size* = the map's cells (w, h)."""
    n = pics[0].n_anims
    if n > 1:
        ax = s32(far[0] + seam_step(size[0], scroll[0], scroll[4]))
        ay = s32(far[1] + seam_step(size[1], scroll[2], scroll[6]))
        k = s32(const[151] * n)
        for i in range(n):
            if i > 0:
                far[i + 6] = jmod(ax, s32(k * far[4]))
                far[i + 9] = jmod(ay, s32(s32(k << 1) * far[5]))
            k = jdiv(k, 2)
        far[0], far[1] = ax, ay
    for i in range(n):
        pics[i].tick()


def draw_far(far: Sequence[int], pics: Sequence[Picture], const: bytes, on: bool, clear: int,
             rec: DQ.Recorder, target: str, exists=lambda slot: True) -> None:
    """``method_378(g)``: the backdrop, drawn directly on *target*."""
    if not on:
        rec.add(target, "setColor", DQ.set_color_of(clear))
        rec.add(target, "fillRect", 0, 0, W, H)
        return
    n = pics[0].n_anims
    k = s32(const[151] * n)
    for i in range(n):
        p = pics[i]
        if i == 0:
            p.x = p.y = 0
            picture_calls(p, rec, target, exists)
        else:
            w, h = far[4], far[5]
            if w != 0 and h != 0:
                ox = jmod(s32(jdiv(far[i + 6], k) + w), w)
                oy = jmod(s32(jdiv(far[i + 9], s32(k << 1)) + h), h)
                for r in (-1, 0, 1):
                    for c in (-1, 0, 1):
                        x = s32(s32((c + 1) * w) - ox)
                        y = s32(s32(r * h) + oy)
                        if s32(x + w) >= 0 and x < s32(w + w) and s32(y + h) >= 0 and y < s32(h + h):
                            p.x, p.y = x, y
                            picture_calls(p, rec, target, exists)
        k = jdiv(k, 2)


#: decompile field (``class_18.field_N``) → :class:`Picture` attribute, for state read back
#: from the jar (the oracle maps the jar's obfuscated names)
PICTURE_FIELDS = {
    821: "kind", 823: "ids", 824: "slots", 825: "n_images", 826: "n_sprites", 827: "n_anims",
    828: "loaded", 829: "rect_locked", 830: "rx", 831: "ry", 832: "rw", 833: "rh", 844: "special",
    845: "special_t", 850: "x", 851: "y", 852: "ox", 853: "oy", 854: "align_x", 855: "align_y",
    856: "anim", 857: "frame", 858: "forced", 859: "counter", 860: "ticks", 861: "speed",
    862: "alpha", 863: "color", 864: "prio", 865: "flags", 866: "data", 867: "o_img", 868: "o_spr",
    869: "o_anm"}
#: the tweens: field_834..843 → tw[0..9], field_846..849 → atw[0..3]
PICTURE_TWEENS = {834 + k: ("tw", k) for k in range(10)}
PICTURE_TWEENS.update({846 + k: ("atw", k) for k in range(4)})


def picture_of(fields: dict) -> Picture:
    """A :class:`Picture` from ``{decompile field number: value}`` (bytes for 866)."""
    p = Picture()
    for num, v in fields.items():
        if num in PICTURE_FIELDS:
            a = PICTURE_FIELDS[num]
            if a == "data":
                v = None if v is None else bytes(b & 0xFF for b in v)
            elif a in ("ids", "slots"):
                v = None if v is None else list(v)
            setattr(p, a, v)
        elif num in PICTURE_TWEENS:
            a, k = PICTURE_TWEENS[num]
            getattr(p, a)[k] = v
    return p


def picture_fields(p: Picture) -> dict:
    out = {num: getattr(p, a) for num, a in PICTURE_FIELDS.items() if a != "data"}
    for num, (a, k) in PICTURE_TWEENS.items():
        out[num] = getattr(p, a)[k]
    return out


__all__ = ["picture_calls", "update_far", "draw_far", "seam_step", "picture_of", "picture_fields"]
