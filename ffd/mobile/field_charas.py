"""FFL Mobile's field charas on the 2D field: where they land on the screen, their order,
alpha, shadow, priority and the wading cut (``i.method_369``..``method_374``).

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the
jar under the JVM oracle, ``tools/mobile_screen_oracle.py`` part ``charas``).  A chara is an
``int[]`` of ``i.field_327`` (32 of them): [1] picture (−1: none), [2] layer, [3] / [4] cell,
[5] height, [10] kind, [13] / [14] offsets, [18] flags (2048 active, 3072 shown, 8 shadow),
[20] picture / shadow index, [21] / [22] pixel position, [27] alpha level.

* **Screen position**: x = layer scroll-relative (``method_201``: (px + span − scroll) mod span
  on a wrapping layer, else px − scroll) of [21] + [13] + the shake x (every chara with shake
  target bit 1, else charas listed in the shake bits); y likewise of [22] + 8 + the shake y; the
  lift h = [14] − [5].
* **Order** (``method_369``): shown charas (flags 3072 both; the 3D world map has its own test)
  keyed by the map y ([22] + 8 + shake, not the screen y) + const[81 + kind] (signed), sorted by ``j.method_1021``: a selection sort that swaps
  on ≥, so equal keys trade places.
* **Draw** (``method_373``): culled outside x −32..272, y + h −48..368; alpha = 255·[27] /
  const[87]; nothing on a cell attribute 64; priority 4 on attribute 128 else 1.  With a
  picture: the shadow (flag 8; ``field_333[[20]]``) at (x, y) with half the alpha, then the
  chara's picture (``field_328[[20]]``) at (x, y + h), both queued as sprites at the priority.
  On attribute 256 with h > −8 the chara wades: the lowest ≤ 8 px of its 16 × 8 cell under
  it are re-blitted from the layer's ring buffer (layer 1 at priority > 1 or map flag 4, else
  layer 0) in up to four wrap-around pieces at alpha const[150] (``method_374``).
"""

from __future__ import annotations

from typing import Callable, List, Sequence

from ffd.mobile import draw_queue as DQ
from ffd.mobile.effects import Picture
from ffd.mobile.field_layers import LayerWorld, chip_at, in_map, record
from ffd.mobile.field_screen import jdiv, jmod, s32

ATTR_TABLE = (0, 1, 2, 4, 8, 64, 128, 16, 32, 1280, 256, 512, 0, 0, 1024, 0)   # field_342
NONE_KEY = 268435455


from ffd.mobile.field_screen import JavaNull  # noqa: E402  (re-exported)


def sb(v):
    v &= 0xFF
    return v - 256 if v > 127 else v


def attribute(wd: LayerWorld, planes, L, x, y) -> int:
    """``method_270``: the attribute plane's nibble (map flag 0x10000 << L) or the chip's
    record word 2."""
    if not in_map(wd, L, x, y):
        a = 1
    elif not wd.flag(0x10000 << L):
        a = 0
    else:
        k = y * (jdiv(wd.w, 2) + 1) + jdiv(x, 2)
        if planes[L] is None:
            raise JavaNull(f"attribute plane {L}")
        a = ATTR_TABLE[(planes[L][k] & 0xFF) >> ((x & 1) << 2) & 15]
    r2 = record(wd, chip_at(wd, L, x, y))[2]
    return a if a != 0 else r2


def wrap_pos(v, scroll, span, wraps) -> int:          # method_203
    return jmod(s32(s32(v + span) - scroll), span) if wraps else s32(v - scroll)


def shaken(shake, c) -> bool:                          # method_315
    return bool(shake[jdiv(c[20], 32) + 13] & (1 << jmod(c[20], 32)))


def chara_x(shake, c) -> int:                          # method_231
    dx = shake[6] if shake[2] & 2 or shaken(shake, c) else 0
    return s32(s32(c[21] + dx) + c[13])


def chara_y(shake, c) -> int:                          # method_232
    dy = shake[7] if shake[2] & 2 or shaken(shake, c) else 0
    return s32(s32(c[22] + 8) + dy)


def screen_x(wd, sc, shake, c) -> int:                 # method_201(method_231)
    L = c[2]
    return wrap_pos(chara_x(shake, c), sc[L], s32(wd.w << 4), wd.flag(0x1000000 << L))


def screen_y(wd, sc, shake, c) -> int:                 # method_202(method_232)
    L = c[2]
    return wrap_pos(chara_y(shake, c), sc[L + 2], s32(wd.h << 4), wd.flag(0x4000000 << L))


def lift(c) -> int:                                    # method_233
    return s32(c[14] - c[5])


def shown(c) -> bool:                                  # method_370 (2D)
    return c[18] & 3072 == 3072


def selection_sort(keys: List[int], idx: List[int]) -> None:   # j.method_1021
    n = len(keys)
    for i in range(n):
        for j in range(i + 1, n):
            if not keys[i] < keys[j]:
                keys[i], keys[j] = keys[j], keys[i]
                idx[i], idx[j] = idx[j], idx[i]


def order(charas: Sequence[Sequence[int]], wd, sc, shake, const) -> List[int]:
    """``method_369``: the drawing order (−1 padded to 32)."""
    idx, keys = [-1] * 32, [NONE_KEY] * 32
    n = 0
    for k in range(32):
        if shown(charas[k]):
            idx[n] = k
            n += 1
    for i in range(n):
        c = charas[idx[i]]
        keys[i] = s32(chara_y(shake, c) + sb(const[81 + c[10]]))
    selection_sort(keys, idx)
    return idx


def _wade(q: DQ.DrawQueue, buf, x, y, rw, rh, cw, ch, ox, oy, d, prio, k, alpha):   # method_374
    r = ((x, y + d, max(ox + x, 0), max(oy + y, 0) + d, cw, ch - d),
         (x + cw, y + d, max(x - rw, 0), max(oy + y, 0) + d, 16 - cw, ch - d),
         (x, y + ch + d, max(ox + x, 0), max(y - rh, 0) + d, cw, 8 - ch - d),
         (x + cw, y + ch + d, max(x - rw, 0), max(y - rh, 0) + d, 16 - cw, 8 - ch - d))[k]
    if r[4] > 0 and r[5] > 0:
        q.buffer_region(buf, *[s32(v) for v in r], prio, alpha)


def draw_chara(c, wd: LayerWorld, planes, sc, shake, const, q: DQ.DrawQueue,
               picture: Callable[[int], Picture], shadow: Callable[[int], Picture]) -> None:
    """``method_373(chara)``."""
    x = screen_x(wd, sc, shake, c)
    y = screen_y(wd, sc, shake, c)
    h = lift(c)
    if not (-32 <= x <= 272 and -48 <= s32(y + h) <= 368):
        return
    alpha = jdiv(s32(255 * c[27]), const[87])
    attr = attribute(wd, planes, c[2], c[3], c[4])
    if attr & 64:
        return
    wading = bool(attr & 256) and -h < 8
    prio = 4 if attr & 128 else 1
    if c[1] == -1:
        return
    if c[18] & 8 == 8:
        p = shadow(c[20])
        p.x, p.y, p.alpha, p.prio = x, y, jdiv(alpha, 2), prio
        q.sprite(p, prio)
    y = s32(y + h)
    p = picture(c[20])
    p.x, p.y, p.alpha, p.prio = x, y, alpha, prio
    q.sprite(p, prio)
    if wading:
        buf = 1 if prio > 1 or wd.flag(4) else 0
        d = min(-h, 8)
        x8, y8 = s32(x - 8), s32(y - 8)
        ox, oy = jmod(s32(sc[buf + 20] + 256), 256), jmod(s32(sc[buf + 22] + 336), 336)
        rw, rh = 256 - ox, 336 - oy
        cw, ch = min(max(rw - x8, 0), 16), min(max(rh - y8, 0), 8)
        args = (q, buf, x8, y8, rw, rh, cw, ch, ox, oy, d, prio)
        if x8 < rw and y8 < rh:
            _wade(*args, 0, const[150])
        if cw < 16:
            _wade(*args, 1, const[150])
        if ch < 8:
            _wade(*args, 2, const[150])
        if ch < 8 and cw < 16:
            _wade(*args, 3, const[150])


def draw_charas(charas, wd, planes, sc, shake, const, q, picture, shadow) -> None:
    """``method_371``."""
    for k in order(charas, wd, sc, shake, const):
        if k == -1:
            break
        draw_chara(charas[k], wd, planes, sc, shake, const, q, picture, shadow)


__all__ = ["order", "draw_chara", "draw_charas", "attribute", "screen_x", "screen_y", "lift",
           "selection_sort"]
