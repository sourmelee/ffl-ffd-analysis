"""FFL Mobile's full-screen field effects: fades, the flash, the screen shake, the damage tint
and the battle-encounter transition — the script ops that start them, their per-frame update
(``i.method_180``) and what they draw (``i.method_197`` / ``i.method_181``).

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the
jar under the JVM oracle, ``tools/mobile_screen_oracle.py`` parts ``ops``, ``update``,
``draw``, ``encount``).  ``i`` = decompile ``class_10``; draws go to the draw queue
(:mod:`ffd.mobile.draw_queue`) unless noted.  Java ``int`` semantics throughout: products wrap,
``/`` truncates, a zero divisor raises (``ArithmeticException``, :class:`JavaArithmetic`).

**Fade** (``field_280[0..6]``; op 0x2a [dir, type, r, g, b, a, frames, wait] → ``method_318``):
[0] / [1] state now / next (1 start, 2 running, 3 held), [2] direction (0 out, 1 in), [3] type
(0 colour, 1 shutter, 2 white, 3 black), [4] the ARGB colour (type 0 only), [5] the count (0 out,
*frames* in), [6] frames; the wait flag asks wait kind 3.  Update: [0] ← [1]; state 1 → 2;
state 2 counts [5] up (out) to [6] — then state 3 and triggers (5, 0), (4, 0) — or down (in) to
0 — then the record is cleared (``method_317``) and triggers (6, 0), (4, 0).  Draw (while [0] ≠
0): type 0 fills the screen at priority 7 in (r, g, b, A·[5]/[6]) when that alpha is > 0;
types 1..3 go to ``j.method_851(type − 1, [5], [6], dir == 0)``: with p = [5] (out) or [6] − [5]
(in), the shutter closes bars of height h = p·320/N − 10·N from the top (priority 11) and the
bottom (**priority 1**, under the field charas) with 5·N two-pixel gradient rows each side, alpha
(5N − i)·255/(5N); white / black fill the screen at priority 11 with alpha p·255/N.

**Flash** (op 0x2b [r, g, b, count s8]): [7] = 0xff·rgb, [8] = count·2 (wait kind 12, always).
Update: [8] > 0 counts down; at 0 trigger (13, 0).  Draw: when [8] > 0 and [8] & const[104],
an opaque fill at priority 7 — *count* lit frames.

**Shake** (``field_335[0..14]``; op 0x2c [env, wave, frames, ax, px, ay, py, wait, targets, n,
ids…] → ``method_316``): [0] envelope (0 ramp in then hold, 1 constant, 2 ramp out; −1 = off),
[1] wave (0 triangle, 1 the sine table, 2 parabolic arches, 3 random), [2] targets (bit 1 the
tile scroll, bit 2 every chara, else the listed charas' bits in [13]), [3] clock, [4] count, [5]
frames, [6] / [7] the offsets (halved), [8] / [9] amplitudes, [10] / [11] periods, [12] wait.
Update: clock + 1; amplitude by envelope (A·n/N, A, A·(N − n)/N; N = 0 ends the shake at once
for envelopes 0 and 2); phase = clock % period (period 0: ``ArithmeticException``); the
offset by wave; halved; after N frames envelope 0 turns into 1 (N = 0) and the others end, with
trigger (15, 0); otherwise the count goes up.

**Damage tint**: a green fill (0x40008000) at priority 5 on a frame the player finished a
step (trigger 19) while poisoned on the step interval or on a damage floor.

**Encounter transition** (``field_432``: type, frame, frames, fade start, flags; op 0x74 [type,
frames] → ``method_425``; the defaults type 0, 15 frames, flags 8; per type the flags are 8,
15, 15, 15 and the fade start 0 — the same tables as Android).  Mode 0x40000 renders the field
into off-screen buffer 2 (flag 1; the player hidden unless flag 2) and copies it to buffer 1
(flag 4); mode 0x40001 then counts frames while frame < frames and draws each one
(``method_181``): flag 4 a zoom blur (buffer 1 at alpha 128 into 0, 0 scaled back into 1 by
1 + (s0 + f·(s1 − s0)/N)/4096, const s16 at 120 / 122); type 1 turns and shrinks buffer 2 into
buffer 1 (affine, angle f·const[124]/N in 1/4096 turns, scale 4096 − f·const[126]/N); type 2
draws two jittered rotating ellipses of const[128] points into buffer 1 (``drawLine`` /
``setPixel``, colour from f / N, ``Rand``); flag 1 shows buffer 1 on the screen; flag 2 redraws
the player; flag 8 a white fill at alpha (f − fs)·255/(N − fs) (priority 7).
"""

from __future__ import annotations

import math
import struct
from typing import Callable, List, Optional

from ffd.mobile import draw_queue as DQ
from ffd.mobile.rng import JavaRandom, rand as jrand

W, H = 240, 320
INT_MAX = 0x7FFFFFFF
TINT = 0x40008000
#: field_429 / 430 / 431: per transition type the fade start, flags and frames
ENC_FADE_START, ENC_FLAGS, ENC_FRAMES = (0, 0, 0, 0), (8, 15, 15, 15), (15, 15, 30, 15)
#: j.field_871, the quarter sine in 1/256 turns: floor(256 · sin(k · 180° / 128)), k = 0..64 —
#: except k = 36, one below (196 for 197.89); read from the jar by the oracle
SINE = tuple(int(256 * math.sin(k * math.pi / 128)) - (k == 36) for k in range(65))


class JavaArithmetic(ArithmeticError):
    """Java's ``ArithmeticException`` (integer division by zero)."""


class JavaNull(Exception):
    """Java's ``NullPointerException`` (e.g. a layer plane the map does not have)."""


def s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def jdiv(a: int, b: int) -> int:
    if b == 0:
        raise JavaArithmetic("/ by zero")
    q = abs(a) // abs(b)
    return s32(q if (a >= 0) == (b >= 0) else -q)


def jmod(a: int, b: int) -> int:
    if b == 0:
        raise JavaArithmetic("/ by zero")
    return s32(a - jdiv(a, b) * b)


def sb(v: int) -> int:
    v &= 0xFF
    return v - 256 if v > 127 else v


def s16(b: bytes, i: int) -> int:
    """``j.method_1036``: (signed byte) << 8 | byte."""
    return s32(sb(b[i]) << 8 | b[i + 1] & 0xFF)


def sine(k: int) -> int:
    """``j.method_1012``: the 256-step sine table, k in 1/256 turns."""
    k = jmod(k + 256, 256)
    neg = k > 128
    if neg:
        k -= 128
    if k > 64:
        k = 128 - k
    return -SINE[k] if neg else SINE[k]


def arch(a: int, t: int, n: int) -> int:
    """``j.method_1011``: the parabolic arch 4·a·t·(n − t)/n² (−1 for n = 0)."""
    if n == 0:
        return -1
    return jdiv(s32(jdiv(s32(s32(s32(a * -4) * t) * t), n) + s32(s32(a << 2) * t)), n)


class FieldFx:
    """The state these effects keep: ``i.field_280`` (fade 0..6, flash 7..8), ``field_335``
    (shake), ``field_432`` (encounter), the trigger queue (``field_373`` / ``field_372``, 32
    entries) and the game's ``Random`` (``j.field_1035``)."""

    def __init__(self, fade=None, shake=None, enc=None, triggers=None, rng=None):
        self.fade: List[int] = list(fade or [0] * 9)
        self.shake: List[int] = list(shake or [-1] + [0] * 14)
        self.enc: List[int] = list(enc or [0] * 6)
        self.triggers: List[List[int]] = [list(t) for t in (triggers or [])]
        self.rng: JavaRandom = rng or JavaRandom(0)

    def trigger(self, kind: int, arg: int = 0) -> None:
        """``method_439``: queued while there are fewer than 32."""
        if len(self.triggers) < 32:
            self.triggers.append([kind, arg])

    def has_trigger(self, kind: int, arg: int = 0) -> bool:
        """``method_440``."""
        return [kind, arg] in self.triggers


# ----------------------------------------------------------------------- ops ---
def fade_clear(fx: FieldFx) -> None:
    """``method_317``."""
    for k in range(9):
        fx.fade[k] = 0


def fade_start(fx: FieldFx, direction: int, kind: int, colour: int, frames: int) -> None:
    """``method_318``."""
    f = fx.fade
    f[0] = 1
    f[1] = f[0]
    f[2], f[3], f[4], f[6] = direction, kind, 0, frames
    if f[3] == 0:
        f[4] = s32(colour)
    f[5] = f[6] if f[2] == 1 else 0


def shake_clear(fx: FieldFx) -> None:
    """``method_314``."""
    for k in range(15):
        fx.shake[k] = 0
    fx.shake[0] = -1


def shake_start(fx: FieldFx, op: bytes, chara_bit: Callable[[int], Optional[int]]) -> None:
    """``method_316`` (op 0x2c); *chara_bit(id)* = the chara's word 20 or None (no such
    chara)."""
    s = fx.shake
    s[0], s[1], s[5], s[8], s[10], s[9], s[11] = op[1], op[2], op[3], op[4], op[5], op[6], op[7]
    s[12] = 1 if op[8] else 0
    s[2] = op[9]
    s[4] = s[6] = s[7] = 0
    s[13] = 0
    p = 11
    for _ in range(op[10]):
        w20 = chara_bit(op[p])
        p += 1
        if w20 is not None:
            k = jdiv(w20, 32) + 13
            s[k] = s32(s[k] | 1 << jmod(w20, 32))
    if s[0] == -1:                       # never: [0] is a byte
        s[3] = 0
    if s[12] == 1 and s[5] == 0:
        s[12] = 0


def encount_defaults(fx: FieldFx) -> None:
    """``method_424``."""
    e = fx.enc
    for k in range(6):
        e[k] = 0
    e[4] = ENC_FLAGS[e[0]]
    e[2] = ENC_FRAMES[e[0]]


def encount_set(fx: FieldFx, kind: int, frames: int) -> None:
    """``method_425`` (op 0x74)."""
    encount_defaults(fx)
    fx.enc[0], fx.enc[2] = kind, frames
    fx.enc[3] = ENC_FADE_START[kind]
    fx.enc[4] = ENC_FLAGS[kind]


def _wait(frame: List[int], kind: int, value: int = 0) -> None:
    frame[11], frame[12], frame[13] = 1, kind, value
    frame[14], frame[15], frame[16] = 1, 0x20100, 0          # method_476: back to the field


def run_op(fx: FieldFx, op: bytes, frame: List[int], scroll: Optional[List[int]] = None,
           chara_bit: Callable[[int], Optional[int]] = lambda c: None, world=None) -> None:
    """The screen ops of ``i.method_482``: 0x2a fade, 0x2b flash, 0x2c shake, 0x2e auto-scroll
    (*scroll* = ``i.field_345``), 0x74 transition; with *world* (``world_map.World3D``) the 3D
    camera ops 0x43 tilt, 0x72 zoom, 0x6e fog colour."""
    code = op[0]
    if code == 0x2a:
        colour = op[3] << 16 | op[4] << 8 | op[5] | op[6] << 24
        fade_start(fx, op[1], op[2], colour, op[7])
        if op[8]:
            _wait(frame, 3)
    elif code == 0x2b:
        fx.fade[7] = s32(op[1] << 16 | op[2] << 8 | op[3] | 0xFF000000)
        fx.fade[8] = s32(sb(op[4]) << 1)
        _wait(frame, 12)
    elif code == 0x2c:
        shake_start(fx, op, chara_bit)
        if fx.shake[12] == 1:
            _wait(frame, 14)
    elif code == 0x2e:
        L = op[1]
        scroll[L + 8] = s32(sb(op[2]) << 12 | op[3] << 4)
        scroll[L + 10] = s32(sb(op[4]) << 12 | op[5] << 4)
    elif code == 0x74:
        encount_set(fx, op[1], op[2])
    elif code in (0x43, 0x72, 0x6e) and world is not None:
        from ffd.mobile import world_map as WM
        if code == 0x43:                             # tilt [angle, frames, wait]
            WM.tilt_to(world, op[1], op[2])
            if op[3] and world.tilt[3] < world.tilt[4]:
                _wait(frame, 19)
        elif code == 0x72:                           # zoom [z, frames, wait]
            WM.zoom_to(world, s32(2048 + jdiv(op[1] << 11, 128)), op[2])
            if op[3] and world.zoom[3] < world.zoom[4]:
                _wait(frame, 21)
        else:                                        # fog colour [u32]
            world.fog_colour = s32(op[1] << 24 | op[2] << 16 | op[3] << 8 | op[4])
    else:
        raise NotImplementedError(f"screen op 0x{code:02x}")


# -------------------------------------------------------------------- update ---
def _triangle(a: int, ph: int, period: int) -> int:
    q = max(1, jdiv(period, 4))
    if ph <= q:
        return jdiv(s32(a * ph), q)
    if ph <= q << 1:
        return s32(a - jdiv(s32(a * (ph - q)), q))
    if ph <= q * 3:
        return jdiv(s32(-a * (ph - (q << 1))), q)
    return s32(-a + jdiv(s32(a * (ph - q * 3)), q))


def _arches(a: int, ph: int, period: int) -> int:
    half = max(1, jdiv(period, 2))
    return arch(a, ph, half) if ph <= half else -arch(a, ph - half, half)


def update_shake(fx: FieldFx) -> None:
    """The shake part of ``method_180``."""
    s = fx.shake
    if s[0] == -1:
        return
    s[3] = jmod(s32(s[3] + 1), INT_MAX)
    ax = ay = 0
    if s[0] == 0:
        if s[5] == 0:
            shake_clear(fx)
            return
        ax, ay = jdiv(s32(s[8] * s[4]), s[5]), jdiv(s32(s[9] * s[4]), s[5])
    elif s[0] == 1:
        ax, ay = s[8], s[9]
    elif s[0] == 2:
        if s[5] == 0:
            shake_clear(fx)
            return
        ax = jdiv(s32(s[8] * (s[5] - s[4])), s[5])
        ay = jdiv(s32(s[9] * (s[5] - s[4])), s[5])
    px, py = jmod(s[3], s[10]), jmod(s[3], s[11])
    w = s[1]
    if w == 0:
        s[6], s[7] = _triangle(ax, px, s[10]), _triangle(ay, py, s[11])
    elif w == 1:
        s[6] = s32(sine(jdiv(px << 8, s[10])) * ax) >> 8
        s[7] = s32(sine(jdiv(py << 8, s[11])) * ay) >> 8
    elif w == 2:
        s[6], s[7] = _arches(ax, px, s[10]), _arches(ay, py, s[11])
    elif w == 3:
        s[6] = s32(jrand(fx.rng, s32((ax << 1) + 1)) - ax)
        s[7] = s32(jrand(fx.rng, s32((ay << 1) + 1)) - ay)
    s[6], s[7] = jdiv(s[6], 2), jdiv(s[7], 2)
    if s[5] != 0 and s[4] >= s[5]:
        if s[0] == 0:
            s[0], s[5] = 1, 0
        else:
            shake_clear(fx)
        fx.trigger(15, 0)
    else:
        s[4] = s32(s[4] + 1)


def update_fade(fx: FieldFx) -> None:
    """The fade part of ``method_180``."""
    f = fx.fade
    if f[0] != f[1]:
        f[0] = f[1]
    if f[0] == 1:
        f[1] = 2
    elif f[0] == 2:
        if f[2] == 0:
            f[5] = s32(f[5] + 1)
            if f[5] == f[6]:
                f[1] = 3
                fx.trigger(5, 0)
                fx.trigger(4, 0)
        elif f[2] == 1:
            f[5] = s32(f[5] - 1)
            if f[5] == 0:
                fade_clear(fx)
                fx.trigger(6, 0)
                fx.trigger(4, 0)


def update_flash(fx: FieldFx) -> None:
    f = fx.fade
    if f[8] > 0:
        f[8] -= 1
        if f[8] == 0:
            fx.trigger(13, 0)


# ---------------------------------------------------------------------- draw ---
def draw_transition(q: DQ.DrawQueue, kind: int, count: int, frames: int, closing: bool) -> None:
    """``j.method_851(kind, count, frames, closing)``: 0 the shutter, 1 white, 2 black."""
    p = count if closing else s32(frames - count)
    if kind == 0:
        h = s32(jdiv(s32(p * 320), frames) - s32(frames * 10))
        if h > 0:
            q.fill(0, 0, W, h, 11, -16777216)
            q.fill(0, s32(320 - h), W, h, 1, -16777216)
        rows = s32(frames * 5)
        for i in range(max(0, rows)):
            c = DQ.argb(0, 0, 0, jdiv(s32((rows - i) * 255), rows))
            y = s32(h + (i << 1))
            hh = min(s32(y + 2), 2)
            if hh > 0:
                q.fill(0, max(y, 0), W, hh, 11, c)
            y2 = s32(s32(320 - h) - (i << 1))
            hh2 = min(s32(320 - y2), 2)
            if hh2 > 0:
                q.fill(0, y2, W, hh2, 11, c)
    elif kind == 1:
        q.fill(0, 0, W, H, 11, DQ.argb(255, 255, 255, jdiv(s32(p * 255), frames)))
    elif kind == 2:
        q.fill(0, 0, W, H, 11, DQ.argb(0, 0, 0, jdiv(s32(p * 255), frames)))


def draw_fade_flash(fx: FieldFx, q: DQ.DrawQueue, const: bytes) -> None:
    """The end of ``method_197``: the fade, then the flash."""
    f = fx.fade
    if f[0] != 0:
        if f[3] == 0:
            c = f[4] & 0xFFFFFFFF
            a = jdiv(s32((c >> 24) * f[5]), f[6])
            if a > 0:
                q.fill(0, 0, W, H, 7, DQ.argb(c >> 16 & 0xFF, c >> 8 & 0xFF, c & 0xFF, a))
        else:
            draw_transition(q, f[3] - 1, f[5], f[6], f[2] == 0)
    if f[8] > 0 and f[8] & const[104]:
        q.fill(0, 0, W, H, 7, f[7])


def draw_tint(q: DQ.DrawQueue, hurt: bool) -> None:
    """``method_197``: the damage tint (*hurt* = ``method_421`` and trigger (19, 0) and
    (poisoned on the interval or a damage floor))."""
    if hurt:
        q.fill(0, 0, W, H, 5, TINT)


# ----------------------------------------------------------------- encounter ---
def f32(v: float) -> float:
    return struct.unpack("<f", struct.pack("<f", v))[0]


def fm_sin(deg: float) -> float:
    """The DoJa ``FastMath.sin`` of the oracle's stand-in: degrees, ``StrictMath`` in double,
    rounded to float."""
    return f32(math.sin(math.radians(f32(deg))))


def fm_cos(deg: float) -> float:
    return f32(math.cos(math.radians(f32(deg))))


def fm_sqrt(v: float) -> float:
    return f32(math.sqrt(f32(v)))


def f2i(v: float) -> int:
    """Java's ``(int)`` of a float: toward zero, saturating, NaN → 0."""
    if v != v:
        return 0
    if v >= 2 ** 31:
        return INT_MAX
    if v <= -2 ** 31:
        return -2 ** 31
    return int(v)


def encount_tick(fx: FieldFx) -> bool:
    """Mode 0x40001 of ``method_180``: frame + 1; False when the transition is over (mode
    0x40002 next)."""
    fx.enc[1] = s32(fx.enc[1] + 1)
    return fx.enc[1] < fx.enc[2]


def draw_encount(fx: FieldFx, rec: DQ.Recorder, q: DQ.DrawQueue, const: bytes,
                 draw_player: Optional[Callable[[], None]] = None, screen: str = DQ.SCREEN) -> None:
    """``method_181`` in mode 0x40001 (*draw_player*: the player's redraw, flag 2, when the
    player is shown)."""
    kind, f, n, flags, fs = fx.enc[0], fx.enc[1], fx.enc[2], fx.enc[4], fx.enc[3]
    if flags & 4:
        rec.set_alpha("buf0", 128)
        rec.draw_image("buf0", "buf1", 0, 0, 0, 0, W, H)
        s0, s1 = s16(const, 120), s16(const, 122)
        z = s32(s32(s0 + jdiv(s32(f * s32(s1 - s0)), n)) + 4096)
        zw, zh = s32(z * 240) >> 12, s32(z * 320) >> 12
        rec.add("buf1", "drawScaledImage", "buf0", 128, jdiv(240 - zw, 2), jdiv(320 - zh, 2),
                zw, zh, 0, 0, W, H)
        rec.set_alpha("buf0", 255)
    if kind == 1:
        a = jdiv(s32(f * s16(const, 124)), n)
        sc = s32(4096 + jdiv(s32(f * -s16(const, 126)), n))
        deg = float(jdiv(s32(a * 360), 4096))
        c, s = fm_cos(deg), fm_sin(deg)
        hw, hh = jdiv(s32(sc * 240) >> 12, 2), jdiv(s32(sc * 320) >> 12, 2)
        rx = f2i(f32(f32(c * hw) - f32(s * hh)))
        ry = f2i(f32(f32(s * hw) + f32(c * hh)))
        m = [f2i(f32(c * sc)), f2i(f32(-s * sc)), s32(120 - rx << 12),
             f2i(f32(s * sc)), f2i(f32(c * sc)), s32(160 - ry << 12)]
        rec.add("buf1", "drawImageAffine", "buf2", rec.alpha.get("buf2", 255), m, 0, 0, W, H)
    elif kind == 2:
        _ellipses(fx, rec, f, n, const)
    if flags & 1:
        rec.draw_image(screen, "buf1", 0, 0, 0, 0, W, H)
    if flags & 2 and draw_player is not None:
        draw_player()
    if flags & 8:
        d = s32(f - fs)
        if d > 0:
            q.fill(0, 0, W, H, 7, DQ.argb(255, 255, 255, jdiv(s32(d * 255), s32(n - fs))))


def _ellipses(fx: FieldFx, rec: DQ.Recorder, f: int, n: int, const: bytes) -> None:
    ang = jdiv(s32(f * 180), n)
    c, s = fm_cos(float(ang)), fm_sin(float(ang))
    r = f2i(f32(fm_sqrt(128.0) * 10.0))
    red = jdiv(s32(f * 255), n)
    g = s32(255 - jdiv(s32(f * 510), n))
    g = -g if g < 0 else g
    blue = jmod(jdiv(s32(f * 510), n), 256)
    colour = DQ.argb(red, g, blue, 255)
    pts = const[128]
    for e in range(2):
        px = py = 0
        for i in range(pts):
            rx = r if e == 0 else jdiv(r, 2)
            ry = r if e == 1 else jdiv(r, 2)
            if e == 1:
                rx = s32(rx + jdiv(r, 4) - jrand(fx.rng, jdiv(r, 2)))
            if e == 0:
                ry = s32(ry + jdiv(r, 4) - jrand(fx.rng, jdiv(r, 2)))
            a = s32(i * jdiv(360, pts) + e * 90)
            cx = (120 - r if i < jdiv(pts, 2) else r + 120) if e == 0 else 120
            cy = (160 - r if i < jdiv(pts, 2) else r + 160) if e == 1 else 160
            cx = s32(cx + f2i(f32(fm_cos(float(a)) * rx)))
            cy = s32(cy + f2i(f32(fm_sin(float(a)) * ry)))
            x = s32(120 + f2i(f32(f32(c * (cx - 120)) - f32(s * (cy - 160)))))
            y = s32(160 + f2i(f32(f32(s * (cx - 120)) + f32(c * (cy - 160)))))
            if i != 0 and i != jdiv(pts, 2):
                rec.add("buf1", "setColor", DQ.set_color_of(colour))
                rec.add("buf1", "drawLine", x, y, px, py)
            else:
                rec.add("buf1", "setPixel", x, y, colour)
            px, py = x, y


__all__ = ["FieldFx", "JavaArithmetic", "run_op", "update_fade", "update_flash", "update_shake",
           "draw_fade_flash", "draw_transition", "draw_tint", "draw_encount", "encount_tick",
           "encount_set", "encount_defaults", "fade_start", "fade_clear", "shake_clear",
           "sine", "arch", "SINE"]
