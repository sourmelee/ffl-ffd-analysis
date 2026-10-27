"""FFL Mobile's palette effects: the palette fades of script ops 0x27..0x29, their per-frame
stepping, and the palette blends / rotations of ``class_2.field_30`` (the map's colour cycling).

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the
jar under the JVM oracle, ``tools/mobile_screen_oracle.py`` part ``palette``).  ``r`` =
decompile ``class_2``, ``i`` = ``class_10``.  Every picture slot k (0..127; ``j.field_1033``)
loaded from a GIF or a paletted BMP keeps three palettes of n = ``field_26[640 + k]`` RGB
triples: the **base** (``field_27``), the **current** (``field_28``) and the **target**
(``field_29``); its DoJa ``Palette`` (``j.field_1034``) gets entries 1..n − 1 (entry 0 is the
transparent index and is never rewritten).  Java ``int`` arithmetic throughout (``/``
truncates toward zero); stores to a palette byte keep the low 8 bits.

**Fade** (``field_26``, per slot: [k] flags (1 running, 4 paused), [128 + k] count, [256 + k]
frames, [384 + k] legs, [512 + k] direction).  ``method_55(k, colours, frames, legs)``: a
running fade first freezes where it is into the current palette (every byte, entry 0 too), the
colours become the target (as many bytes as both have); frames > 0 starts a fade (count 0,
direction 0), else the target is shown at once and becomes the current palette (a fade already
running keeps running toward the new target).  Each frame (``method_53``, from the main loop
``j.method_848``, every mode) a running, unpaused fade counts up and shows current + (target −
current)·t / frames with t = count (direction 0) or frames − count (direction 1); at count ≥
frames: legs 1 ends it (direction 0: the target becomes the current palette), otherwise count 0,
the direction flips and legs > 1 counts down — legs 0 ping-pongs forever.  (The decompile
declares these loop counters ``byte``; the bytecode counts in an ``int``.)

**Colours** (``method_56(palette, mode, colour, n)``): 0 grey (y = (30r + 59g + 11b)/100,
capped 255), 1 tint (min((c + y)·k/255, 255) per channel, k the colour's channel, y uncapped),
2 grey tinted (y·k/255), 3 sepia (min(3y/2, 255), y, y/2), 4 negative (255 − c), 5 black, 6
white, 7 the colour; anything else (−1) a copy.  ``method_54`` fades the current palette by a
mode (−1: back to the base); op 0x27 without its flag 10 fades from the **base** palette.

**Ops** (``i.method_482``): 0x27 [mode (``field_428`` = −1, 0, 1, 2, 3, 4, 7), r, g, b,
frames, legs, kind, mask, wait, from-current] → ``method_383``: the slots
``method_385(kind, mask)`` selects (``field_427``, 101 bits = slots 27..127; kind 0: mask 2 the
active charas' pictures (slot 27 + word 1), mask 1 the two tile sheets 59 / 60 that are loaded,
mask 4 slots 62..77 and the effect slots 78..127 in use (``class_16.method_617``: reference
count > 0); kind 1: the chara with id *mask*, a missing one a ``NullPointerException``) fade
from the current palette (flag set) or from the base.  With a tile sheet selected the tile
layers are redrawn in full for (frames + 1)·legs frames (``method_200``: ``field_348`` =
max(it, that)).  The wait flag (ignored for legs 0) waits (kind 13) until the first selected
slot's fade has stopped.  0x28 [kind, mask] pauses running fades and resumes paused ones
(``method_384(0)``; resuming with kind 0 and mask bit 1 refreshes for the fade's remaining
frames, ``method_59``); 0x29 [kind, mask] makes the shown colours the new base palette
(``method_60``; a selected slot without a palette throws).  ``method_384(2)`` (finish) has no
caller.

**Blends** (``field_30``, eight words per slot: [0] kind | 256 reversed, [1] colour, [2]
strength, [3] first entry, [4] entries (≤ 0: to the end), [5] delay, [6] clock, [7] frames;
``method_73`` / ``method_74``, the latter keeps the delay).  Each field frame (``method_75``,
from ``i.method_180``) a slot with a kind waits out its delay, then with s = strength ·
clock / frames (reversed: strength − that; frames 0: the strength) does kind 1 / 5 a blend of the
base toward the colour (``method_70``), 2 / 6 a monochrome tint (``method_71``; its first entry
is read **three times** too far: entry·3·3), 3 rotates the current entries up by one (no clock),
4 / 7 a mix of base and target (same ×9 start, byte by byte); then the current palette is shown
(``method_67``) and the clock counts; past frames kinds ≥ 5 restart reversed, the others end.
The map loader gives each tile sheet with colour-cycling chips a kind 3 rotation (slot 59 +
sheet).
"""

from __future__ import annotations

from typing import List, Optional, Sequence

from ffd.mobile.field_screen import JavaNull, jdiv, s32

SLOTS = 128
#: i.field_428: op 0x27's mode byte → method_56 mode
OP_MODES = (-1, 0, 1, 2, 3, 4, 7)
#: the slots method_385's bits stand for (bit b → slot 27 + b)
BIT_BASE, BITS = 27, 101
SHEETS, EFFECTS = 59, 78


def rgb(r: int, g: int, b: int) -> int:
    """``Graphics.getColorOfRGB(r, g, b)`` (the stand-in's ARGB, each channel masked)."""
    return s32(0xFF000000 | (r & 255) << 16 | (g & 255) << 8 | (b & 255))


def _jcopy(src, sp, dst, dp, n):
    """``System.arraycopy`` on palette byte lists."""
    if src is None or dst is None:
        raise JavaNull("arraycopy")
    if n < 0 or sp < 0 or dp < 0 or sp + n > len(src) or dp + n > len(dst):
        raise IndexError("arraycopy")
    dst[dp:dp + n] = src[sp:sp + n]


def _at(a, i):
    if a is None:
        raise JavaNull("palette")
    if not 0 <= i < len(a):
        raise IndexError(i)
    return a[i]


def _put(a, i, v):
    if a is None:
        raise JavaNull("palette")
    if not 0 <= i < len(a):
        raise IndexError(i)
    a[i] = v & 0xFF


def _lerp(a, b, t, n):
    return s32(a + jdiv(s32((b - a) * t), n))


class Bank:
    """``class_2``'s palette state and the slots' DoJa palettes (entries as ARGB ints; None:
    no palette)."""

    def __init__(self, st=None, base=None, cur=None, target=None, fx=None, pal=None):
        self.st: List[int] = list(st or [0] * 768)
        self.base: List[Optional[List[int]]] = [None if p is None else list(p) for p in (base or [None] * SLOTS)]
        self.cur: List[Optional[List[int]]] = [None if p is None else list(p) for p in (cur or [None] * SLOTS)]
        self.target: List[Optional[List[int]]] = [None if p is None else list(p) for p in (target or [None] * SLOTS)]
        self.fx: List[int] = list(fx or [0] * 1024)
        self.pal: List[Optional[List[int]]] = [None if p is None else list(p) for p in (pal or [None] * SLOTS)]

    def n3(self, k: int) -> int:
        return s32(self.st[640 + k] * 3)

    def set_entry(self, k: int, i: int, colour: int) -> None:
        """``Palette.setEntry`` (the stand-in ignores indices outside the palette)."""
        p = self.pal[k]
        if p is None:
            raise JavaNull(f"palette {k}")
        if 0 <= i < len(p):
            p[i] = colour

    def _t(self, k: int) -> int:
        st = self.st
        return st[128 + k] if st[512 + k] == 0 else s32(st[256 + k] - st[128 + k])

    def _ready(self, k: int) -> bool:
        return not (self.pal[k] is None or self.base[k] is None or self.cur[k] is None
                    or self.target[k] is None)


# --------------------------------------------------------------------- fades ---
def running(b: Bank, k: int) -> bool:                         # method_64
    return bool(b.st[k] & 1) and not b.st[k] & 4


def step_fades(b: Bank) -> None:
    """``method_53``: one frame of every running fade."""
    st = b.st
    for k in range(SLOTS):
        if not running(b, k):
            continue
        st[128 + k] = s32(st[128 + k] + 1)
        t = b._t(k)
        frames = st[256 + k]
        for i in range(3, b.n3(k), 3):
            c = [_lerp(_at(b.cur[k], i + j) & 255, _at(b.target[k], i + j) & 255, t, frames) for j in range(3)]
            b.set_entry(k, jdiv(i, 3), rgb(*c))
        if st[128 + k] >= st[256 + k]:
            if st[384 + k] != 1:
                st[128 + k] = 0
                st[512 + k] ^= 1
                if st[384 + k] != 0:
                    st[384 + k] = s32(st[384 + k] - 1)
            else:
                st[k] &= -2
                if st[512 + k] == 0:
                    _jcopy(b.target[k], 0, b.cur[k], 0, b.n3(k))


def colours(src: Sequence[int], mode: int, colour: int, n: int) -> List[int]:
    """``method_56``: a palette of *n* entries made from *src* by *mode*."""
    n3 = s32(n * 3)
    if n3 < 0:
        raise IndexError("NegativeArraySize")
    out = [0] * n3
    if mode == 5:
        colour, mode = 0, 7
    if mode == 6:
        colour, mode = 0xFFFFFF, 7
    cr, cg, cb = colour >> 16 & 255, colour >> 8 & 255, colour & 255

    def y_of(i, cap=True):
        r, g, bb = (_at(src, i + j) & 255 for j in range(3))
        y = jdiv(r * 30 + g * 59 + bb * 11, 100)
        return (r, g, bb, min(y, 255) if cap else y)
    if mode == 7:
        for i in range(0, n3, 3):
            out[i:i + 3] = [colour >> 16 & 255, colour >> 8 & 255, colour & 255]
    elif mode in (0, 1, 2, 3, 4):
        for i in range(0, n3, 3):
            if mode == 4:
                out[i:i + 3] = [255 - (_at(src, i + j) & 255) for j in range(3)]
                continue
            r, g, bb, y = y_of(i, cap=mode != 1)
            if mode == 0:
                out[i:i + 3] = [y, y, y]
            elif mode == 1:
                out[i:i + 3] = [min(jdiv((r + y) * cr, 255), 255), min(jdiv((g + y) * cg, 255), 255),
                                min(jdiv((bb + y) * cb, 255), 255)]
            elif mode == 2:
                out[i:i + 3] = [jdiv(y * cr, 255) & 255, jdiv(y * cg, 255) & 255, jdiv(y * cb, 255) & 255]
            else:
                out[i:i + 3] = [min(jdiv(y * 3, 2), 255), y, jdiv(y, 2)]
    else:
        _jcopy(src, 0, out, 0, n3)
    return out


def fade_to(b: Bank, k: int, data: Sequence[int], frames: int, legs: int) -> None:
    """``method_55``."""
    st = b.st
    n3 = b.n3(k)
    if not b._ready(k):
        return
    if st[k] & 1:
        t = b._t(k)
        for i in range(b.n3(k)):
            _put(b.cur[k], i, _lerp(_at(b.cur[k], i) & 255, _at(b.target[k], i) & 255, t, st[256 + k]))
    if len(data) < n3:
        n3 = len(data)
    _jcopy(list(data), 0, b.target[k], 0, n3)
    if frames > 0:
        st[k] |= 1
        st[128 + k], st[256 + k], st[384 + k], st[512 + k] = 0, frames, legs, 0
    else:
        for i in range(3, b.n3(k), 3):
            b.set_entry(k, jdiv(i, 3), rgb(*(_at(b.target[k], i + j) for j in range(3))))
        _jcopy(b.target[k], 0, b.cur[k], 0, b.n3(k))


def fade_from_current(b: Bank, k: int, mode: int, colour: int, frames: int, legs: int) -> None:
    """``method_54``: fade the current palette by *mode* (−1: back to the base)."""
    if not b._ready(k):
        return
    if mode == -1:
        n3 = b.n3(k)
        if n3 < 0:
            raise IndexError("NegativeArraySize")
        data = [0] * n3
        _jcopy(b.base[k], 0, data, 0, n3)
    else:
        data = colours(b.cur[k], mode, colour, b.st[640 + k])
    fade_to(b, k, data, frames, legs)


def remaining(b: Bank, k: int) -> int:                        # method_59
    st = b.st
    if st[k] & 1 and st[384 + k] != 0:
        return s32(s32(st[256 + k] * st[384 + k]) + s32(st[256 + k] - st[128 + k]))
    return 0


def keep_shown(b: Bank, k: int) -> None:
    """``method_60``: the colours shown become the base (no null check)."""
    st = b.st
    if st[k] & 1:
        t = b._t(k)
        for i in range(b.n3(k)):
            if b.base[k] is None:
                raise JavaNull("base")
            _put(b.base[k], i, _lerp(_at(b.cur[k], i) & 255, _at(b.target[k], i) & 255, t, st[256 + k]))
    else:
        _jcopy(b.target[k], 0, b.base[k], 0, b.n3(k))


def pause(b: Bank, k: int) -> None:                           # method_61
    b.st[k] |= 4


def resume(b: Bank, k: int) -> None:                          # method_62
    b.st[k] &= -5


def finish(b: Bank, k: int) -> None:
    """``method_63``: the next frame ends the fade (no caller in the field)."""
    st = b.st
    if st[k] & 1:
        st[k] &= -5
        st[128 + k] = s32(st[256 + k] - 1)
        st[384 + k] = 1


def show(b: Bank, k: int) -> None:
    """``method_67``: the current palette onto the DoJa palette."""
    c = b.cur[k]
    if c is not None:
        for i in range(3, b.n3(k), 3):
            b.set_entry(k, jdiv(i, 3), rgb(*(_at(c, i + j) for j in range(3))))


def base_to_current(b: Bank, k: int) -> None:                 # method_69
    _jcopy(b.base[k], 0, b.cur[k], 0, b.n3(k))


# -------------------------------------------------------------------- blends ---
def _span(b: Bank, k: int, first: int, count: int):
    end = s32((first + count) * 3) if count > 0 else b.n3(k)
    return min(end, b.n3(k))


def blend(b: Bank, k: int, colour: int, s: int, first: int, count: int) -> None:
    """``method_70``: base entries toward *colour* by s/255 into the current palette."""
    src = b.base[k]
    if src is None:
        return
    dst = b.cur[k]
    end = _span(b, k, first, count)
    ch = (colour >> 16 & 255, colour >> 8 & 255, colour & 255)
    for i in range(s32(first * 3), end, 3):
        for j in range(3):
            v = _at(src, i + j) & 255
            _put(dst, i + j, s32(v + jdiv(s32((ch[j] - v) * s), 255)))


def tint(b: Bank, k: int, colour: int, s: int, first: int, count: int) -> None:
    """``method_71``: a monochrome tint (start index first·9)."""
    src = b.base[k]
    if src is None:
        return
    dst = b.cur[k]
    end = _span(b, k, first, count)
    ch = (colour >> 16 & 255, colour >> 8 & 255, colour & 255)
    for i in range(s32(first * 9), end, 3):
        v = [s32((_at(src, i + j) & 255) + jdiv(s32((ch[j] - (_at(src, i + j) & 255)) * s), 255)) for j in range(3)]
        y = min(255, jdiv(s32(v[0] + v[1] + v[2]), 3))
        for j in range(3):
            _put(dst, i + j, jdiv(s32(ch[j] * y), 255))


def rotate(b: Bank, k: int, first: int, count: int) -> None:
    """``method_75`` kind 3: entries first..end − 1 move up one, the last wraps to first."""
    a = b.cur[k]
    if a is None:
        return
    i0 = s32(first * 3)
    end = _span(b, k, first, count)
    last = [_at(a, end - 3 + j) for j in range(3)]
    i = end - 3
    while i > i0:
        for j in range(3):
            _put(a, i + j, _at(a, i - 3 + j))
        i -= 3
    for j in range(3):
        _put(a, i0 + j, last[j])


def mix(b: Bank, k: int, s: int, first: int, count: int) -> None:
    """``method_75`` kinds 4 / 7: base toward target by s/255, byte by byte from first·9."""
    src = b.base[k]
    if src is None:
        return
    end = _span(b, k, first, count)
    for i in range(s32(first * 9), end):
        v = _at(src, i) & 255
        _put(b.cur[k], i, s32(v + jdiv(s32(((_at(b.target[k], i) & 255) - v) * s), 255)))


def fx_set(b: Bank, k, kind, colour, s, first, count, frames, reverse, delay) -> None:   # method_73
    o = k << 3
    f = b.fx
    f[o:o + 5] = [kind, colour, s, first, count]
    f[o + 6], f[o + 7] = 0, frames
    if reverse:
        f[o] |= 256
    f[o + 5] = delay


def fx_clear(b: Bank, k: int) -> None:                        # method_74 (the delay stays)
    o = k << 3
    for j in (0, 1, 2, 3, 4, 6, 7):
        b.fx[o + j] = 0


def step_fx(b: Bank) -> None:
    """``method_75``: one field frame of every slot's blend."""
    f = b.fx
    for k in range(SLOTS):
        o = k << 3
        kind = f[o] & 0xFF
        if kind == 0:
            continue
        if f[o + 5] > 0:
            f[o + 5] -= 1
            continue
        advance = True
        s = f[o + 2]
        if f[o + 7] > 0:
            s = jdiv(s32(f[o + 6] * f[o + 2]), f[o + 7])
            if f[o] & 256:
                s = s32(f[o + 2] - s)
        if kind in (1, 5):
            blend(b, k, f[o + 1], s, f[o + 3], f[o + 4])
        elif kind in (2, 6):
            tint(b, k, f[o + 1], s, f[o + 3], f[o + 4])
        elif kind == 3:
            rotate(b, k, f[o + 3], f[o + 4])
            advance = False
        elif kind in (4, 7):
            mix(b, k, s, f[o + 3], f[o + 4])
        show(b, k)
        if advance:
            f[o + 6] = s32(f[o + 6] + 1)
            if f[o + 6] > f[o + 7]:
                if kind >= 5:
                    f[o + 6] = 0
                    f[o] ^= 256
                else:
                    fx_clear(b, k)


# ----------------------------------------------------------------------- ops ---
class Selection:
    """What ``i.method_385`` looks at: the charas (``field_327``: word 0 id, 1 picture, 18
    flags), the tile sheets' first words (``field_336[k][0]``), the effect slots' reference
    counts (``c.field_662``, from slot ``c.field_661``) and ``field_348`` (the tile layers'
refresh counter, :mod:`ffd.mobile.field_layers`)."""

    def __init__(self, charas, sheets, refs, ref_base=EFFECTS, refresh=0):
        self.charas = [list(c) for c in charas]
        self.sheets = list(sheets)
        self.refs = list(refs)
        self.ref_base = ref_base
        self.refresh = refresh
        self.bits = [0] * 13

    def mark(self, i: int, on: bool) -> None:                 # method_381
        w, m = jdiv(i, 32), 1 << (s32(i - jdiv(i, 32) * 32) & 31)
        if not 0 <= w < 13:
            raise IndexError(w)
        self.bits[w] = s32(self.bits[w] | m) if on else s32(self.bits[w] & ~m)

    def marked(self, i: int) -> bool:                         # method_382
        return bool(self.bits[i // 32] & 1 << i % 32)

    def refresh_for(self, frames: int) -> None:                  # method_200
        self.refresh = max(self.refresh, frames)

    def select(self, kind: int, mask: int) -> None:          # method_385
        self.bits = [0] * 13
        if kind == 0:
            if mask & 2:
                for c in self.charas:
                    if c[18] & 2048 == 2048 and c[1] != -1:
                        self.mark(c[1], True)
            if mask & 1:
                for j in range(2):
                    self.mark(32 + j, self.sheets[j] != -1)
            if mask & 4:
                for j in range(16):
                    self.mark(35 + j, True)
                for j in range(50):
                    r = 78 + j - self.ref_base
                    if not 0 <= r < len(self.refs):
                        raise IndexError(r)
                    self.mark(51 + j, self.refs[r] + 1 > 1)
        elif kind == 1:
            for c in self.charas:
                if c[0] == mask:
                    if c[18] & 2048 == 2048 and c[1] != -1:
                        self.mark(c[1], True)
                    break
            else:
                raise JavaNull(f"no chara {mask}")

    def slots(self):
        return [BIT_BASE + i for i in range(BITS) if self.marked(i)]


def recolour(b: Bank, sel: Selection, mode, colour, frames, legs, kind, mask, from_current) -> int:
    """``method_383``: returns the first selected slot (−1: none)."""
    sel.select(kind, mask)
    for k in sel.slots():
        if from_current:
            fade_from_current(b, k, mode, colour, frames, legs)
        elif b.base[k] is not None:
            fade_to(b, k, colours(b.base[k], mode, colour, b.st[640 + k]), frames, legs)
    if sel.marked(32) or sel.marked(33):
        sel.refresh_for(s32((frames + 1) * legs))
    s = sel.slots()
    return s[0] if s else -1


def control(b: Bank, sel: Selection, ctl: int, kind: int, mask: int) -> None:
    """``method_384``: 0 pause / resume, 1 keep the shown colours, 2 finish."""
    sel.select(kind, mask)
    for k in sel.slots():
        if ctl == 0:
            if running(b, k):
                pause(b, k)
            else:
                resume(b, k)
                if kind == 0 and mask & 1:
                    sel.refresh_for(remaining(b, k))
        elif ctl == 1:
            keep_shown(b, k)
        elif ctl == 2:
            finish(b, k)
            if kind == 0 and mask & 1:
                sel.refresh_for(2)


def run_op(b: Bank, sel: Selection, op: bytes, frame: List[int]) -> None:
    """Ops 0x27 / 0x28 / 0x29 of ``i.method_482`` (*frame*: the event frame, ``int[17]``)."""
    from ffd.mobile.field_screen import _wait
    code = op[0]
    if code == 0x27:
        if op[1] >= len(OP_MODES):
            raise IndexError(op[1])
        colour = op[2] << 16 | op[3] << 8 | op[4]
        first = recolour(b, sel, OP_MODES[op[1]], colour, op[5], op[6], op[7], op[8], op[10] != 0)
        if op[9] and op[6] != 0 and first != -1:
            _wait(frame, 13, first)
    elif code in (0x28, 0x29):
        control(b, sel, 0 if code == 0x28 else 1, op[1], op[2])
    else:
        raise NotImplementedError(f"palette op 0x{code:02x}")


__all__ = ["Bank", "Selection", "running", "step_fades", "colours", "fade_to", "fade_from_current",
           "remaining", "keep_shown", "pause", "resume", "finish", "show", "base_to_current", "blend",
           "tint", "rotate", "mix", "fx_set", "fx_clear", "step_fx", "recolour", "control", "run_op",
           "OP_MODES"]
