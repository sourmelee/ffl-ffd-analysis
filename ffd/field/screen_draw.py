"""What the field draws over the whole screen: fades and wipes, the flash, the screen filter,
the encounter transition's timing — and the two unreferenced fills.

Reference model of ``FieldClass::DrawFade`` with ``GameClass::DrawWipe`` / ``SetColor`` /
``FillRect``, ``FieldClass::DrawScreenFilter``, ``DrawFlash``, ``DrawMapChipBgColor`` and the
encounter effect's state (``SetEncountEffect``, ``MoveEncountEffect``, ``IsEncountEffectActive``,
``InitEncountEffectInfo`` / ``InitEncountEffectStart``, ``GetEncountEffectName``) (spec
``docs/formats/maps.md`` "Over the screen"; HIGH: ARM, ``tools/fieldview_oracle.py`` families
``fade``, ``wipe``, ``filter``, ``fills``, ``encstate``).  Offsets are FieldClass (FC) bytes;
the GameClass colour word (GC+0x10) is ``ScreenState.gc_colour``.  Every fill covers the
640 × 384 design screen.

* **Fade record** (9 words; the live one at FC+0x1c, the copy ``DrawMainProcess`` keeps at
  FC+0x40 for the next scene): [0] active, [2] direction (0 out), [3] mode, [4] colour RGBA,
  [5] counter, [6] frames, [7] flash colour, [8] flash counter.  ``DrawFade``: when active,
  mode 0 fills with the colour at alpha (A · counter) / frames (``sdiv``) if that is ≥ 1; any
  other mode is ``DrawWipe(mode − 1, counter, frames, direction == 0)``.  Then, while the
  flash counter is ≥ 1 **and has a bit in common with** ``const[0x69]`` (a blink mask), a fill
  in the flash colour.  Both fills go through the GameClass colour (``SetColor`` → GC+0x10 and
  the graphics' colour register) and ``GameClass::FillRect``.
* ``DrawWipe(kind, count, frames, forward)`` (t = count, or frames − count when not forward):
  kind 2 black at alpha t·255 / frames; kind 1 white at that alpha; kind 0 a **band wipe**: f
  = t · 268.8 / frames, i = (int)(f − 76.79999), j = (int)(460.8 − f); opaque black above
  (y −1, height i + 2, when i ≥ 1) and below (y j − 1 to the bottom, when j < 384), with
  78-pixel black gradients (opaque → transparent) inside each edge (``FillRect`` with four
  corner colours); other kinds draw nothing.
* ``DrawScreenFilter`` (FC+0xdb88 kind, +0xdb8c colour RGBA, +0xdb90 strength s — set by event
  op 0x96): a = min(s, 1), b = min(1, max(0, s − 1)); kind 2 a radial vignette —
  ``FillCircle(320, 192, 381.1809, rgb, rgb | (int)(a · A), 16)`` (transparent centre) and,
  when (int)(b · A) ≥ 1, a second one at that alpha; kind 1 side curtains — two
  ``(int)(a · 320) + 2``-wide gradients from the left and right edges (x −1 and 639 −
  (int)(a · 320), y −1, height 386), doubled the same way.
* ``DrawFlash(alpha)`` (no caller): white at *alpha*.  ``DrawMapChipBgColor(x, y, colour)``
  (no caller): a 32 × 32 fill.
* **Encounter state**: ``SetEncountEffect(k)``: FC+0xfb8c = k, counter +0xfb90 = 0, duration
  +0xfb94 = times[k] · 3 / 2, +0xfb98 = fade_starts[k], flags +0xfb9c = flags[k], +0xfba0 = 0
  — tables at ELF 0x318b2c / 0x318b0c / 0x318b1c (retail times 15, 15, 30, 15; fade starts 0;
  flags 8, 15, 15, 15; names "White", "Rotate", "Thunder", "Blur", else "empty");
  ``MoveEncountEffect`` counts +0xfb90 up, ``IsEncountEffectActive`` = counter < duration;
  ``InitEncountEffectInfo``: +0xfb8c..0xfba3 = 0, duration 15, flags 8.
"""

from __future__ import annotations

from typing import Sequence

from ffd.effects.keyframe import f32, trunc_i32
from ffd.field.field_view import FieldWords
from ffd.field.screen import sdiv
from ffd.images import graphics3d as G

FADE_LIVE, FADE_KEPT = 0x1c, 0x40
FILTER_KIND, FILTER_COLOUR, FILTER_STRENGTH = 0xdb88, 0xdb8c, 0xdb90
ENC_KIND, ENC_COUNT, ENC_TIME, ENC_FADE, ENC_FLAGS, ENC_EXTRA = 0xfb8c, 0xfb90, 0xfb94, 0xfb98, 0xfb9c, 0xfba0
C_FLASH_MASK = 0x69
SCREEN_W, SCREEN_H = 0x280, 0x180
WIPE_SPAN, WIPE_EDGE, WIPE_FAR = f32(268.8), f32(-76.79999), f32(460.8)
FILTER_R = f32(381.1809)
#: the tables at ELF 0x318b2c (times), 0x318b0c (fade starts), 0x318b1c (flags) — retail
ENC_TIMES, ENC_FADE_STARTS, ENC_FLAG_TABLE = (15, 15, 30, 15), (0, 0, 0, 0), (8, 15, 15, 15)
ENC_NAMES = ('White', 'Rotate', 'Thunder', 'Blur')


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class ScreenState:
    """The graphics object the GameClass draws with (GC+0x172f8, here the field's own) and the
    GameClass colour word GC+0x10."""

    def __init__(self, g: G.Graphics3D, gc_colour: int = 0):
        self.g, self.gc_colour = g, gc_colour & 0xFFFFFFFF

    def set_color(self, c: int):
        """``GameClass::setColor`` / ``SetColor(gfx, c)`` (the graphics argument is ignored)."""
        self.gc_colour = c & 0xFFFFFFFF
        self.g.colour = self.gc_colour

    def fill_rect(self, x: int, y: int, w: int, h: int):
        """``GameClass::FillRect`` / ``fillRect``: the colour register ← GC+0x10, then the fill."""
        self.g.colour = self.gc_colour
        self.g.fill_rect(x, y, w, h)


def get_color(r: int, g: int, b: int, a: int) -> int:
    """``GameClass::GetColor``: r << 24 | g << 16 | b << 8 | a (no masking)."""
    return (_s32(g << 16) | _s32(r << 24) | _s32(b << 8) | _s32(a)) & 0xFFFFFFFF


# ------------------------------------------------------------------ fades ---
def draw_wipe(ss: ScreenState, g: G.Graphics3D, kind: int, count: int, frames: int,
              forward: bool) -> None:
    """``GameClass::DrawWipe(gfx, kind, count, frames, forward)``."""
    t = count if forward else _s32(frames - count)
    if kind == 2:
        ss.set_color(sdiv(_s32(t * 255), frames))
        ss.fill_rect(0, 0, SCREEN_W, SCREEN_H)
    elif kind == 1:
        ss.set_color(sdiv(_s32(t * 255), frames) | 0xFFFFFF00)
        ss.fill_rect(0, 0, SCREEN_W, SCREEN_H)
    elif kind == 0:
        f = G._div(f32(f32(float(t)) * WIPE_SPAN), f32(float(frames)))
        ss.set_color(0xff)
        i = trunc_i32(f32(f + WIPE_EDGE))
        if i >= 1:                       # subs / b.lt: a signed compare of i with 1, no wrap
            g.fill_rect_c(0, -1, SCREEN_W, _s32(i + 2), 0xff, 0xff, 0xff, 0xff)
        g.fill_rect_c(0, _s32(i - 1), SCREEN_W, 0x4e, 0xff, 0xff, 0, 0)
        j = trunc_i32(f32(WIPE_FAR - f))
        if j <= 0x17f:
            g.fill_rect_c(0, _s32(j - 1), SCREEN_W, _s32(0x182 - j), 0xff, 0xff, 0xff, 0xff)
        g.fill_rect_c(0, trunc_i32(f32(f32(f32(float(j)) + WIPE_EDGE) + -1.0)), SCREEN_W, 0x4e,
                      0, 0, 0xff, 0xff)


def draw_fade(ss: ScreenState, g: G.Graphics3D, rec: Sequence[int], const: bytes) -> None:
    """``FieldClass::DrawFade(gfx, record)`` (*rec* = the 9 words)."""
    rec = [_s32(v) for v in rec]
    if rec[0] != 0:
        if rec[3] != 0:
            draw_wipe(ss, g, _s32(rec[3] - 1), rec[5], rec[6], rec[2] == 0)
        else:
            c = rec[4] & 0xFFFFFFFF
            a = sdiv(_s32((c & 0xff) * rec[5]), rec[6])
            if a >= 1:
                ss.set_color(get_color(c >> 24, c >> 16 & 0xff, c >> 8 & 0xff, a))
                ss.fill_rect(0, 0, SCREEN_W, SCREEN_H)
    if rec[8] >= 1 and rec[8] & const[C_FLASH_MASK]:
        ss.set_color(rec[7])
        ss.fill_rect(0, 0, SCREEN_W, SCREEN_H)


def draw_flash(ss: ScreenState, g: G.Graphics3D, alpha: int) -> None:
    """``FieldClass::DrawFlash(gfx, alpha)`` (unreferenced in retail)."""
    g.colour = get_color(0xff, 0xff, 0xff, alpha)
    g.fill_rect(0, 0, SCREEN_W, SCREEN_H)


def draw_map_chip_bg_color(g: G.Graphics3D, x: int, y: int, colour: int) -> None:
    """``FieldClass::DrawMapChipBgColor(gfx, x, y, colour)`` (unreferenced in retail)."""
    g.colour = colour & 0xFFFFFFFF
    g.fill_rect(x, y, 0x20, 0x20)


# ------------------------------------------------------------------ filter ---
def draw_screen_filter(fw: FieldWords, g: G.Graphics3D) -> None:
    """``FieldClass::DrawScreenFilter(gfx)``."""
    kind = fw.i32(FILTER_KIND)
    if kind == 0:
        return
    s = fw.f(FILTER_STRENGTH)
    a = G.min_f(s, 1.0)
    b = G.min_f(1.0, G.max_f(0.0, f32(s + -1.0)))
    c = fw.u32(FILTER_COLOUR)
    rgb = c & 0xFFFFFF00
    alpha = f32(float(c & 0xff))
    if kind == 2:
        g.fill_circle_c(0x140, 0xc0, FILTER_R, rgb, rgb | trunc_i32(f32(a * alpha)) & 0xFFFFFFFF, 0x10)
        if b > 0.0:
            k = trunc_i32(f32(b * alpha))
            if k >= 1:
                g.fill_circle_c(0x140, 0xc0, FILTER_R, rgb, rgb | k, 0x10)
    elif kind == 1:
        a320 = trunc_i32(f32(a * 320.0))
        w = _s32(a320 + 2)
        x2 = _s32(0x27f - a320)
        g.fill_rect_c(-1, -1, w, 0x182, c, rgb, c, rgb)
        g.fill_rect_c(x2, -1, w, 0x182, rgb, c, rgb, c)
        if b > 0.0:
            k = trunc_i32(f32(b * alpha))
            if k >= 1:
                c2 = rgb | k
                g.fill_rect_c(-1, -1, w, 0x182, c2, rgb, c2, rgb)
                g.fill_rect_c(x2, -1, w, 0x182, rgb, c2, rgb, c2)


# ------------------------------------------------------------------ encounter state ---
def set_encount_effect(fw: FieldWords, k: int, times=ENC_TIMES, fades=ENC_FADE_STARTS,
                       flags=ENC_FLAG_TABLE) -> None:
    """``FieldClass::SetEncountEffect(k)`` (the tables indexed unchecked)."""
    t = _s32(times[k] * 3)
    fw.set_i(ENC_KIND, k)
    fw.set_i(ENC_COUNT, 0)
    fw.set_i(ENC_TIME, 0)
    fw.set_i(ENC_FADE, 0)
    fw.set_i(ENC_FLAGS, flags[k])
    fw.set_i(ENC_EXTRA, 0)
    fw.set_i(ENC_TIME, _s32((t + (1 if t < 0 else 0)) >> 1))
    fw.set_i(ENC_FADE, fades[k])


def move_encount_effect(fw: FieldWords) -> None:
    fw.set_i(ENC_COUNT, _s32(fw.i32(ENC_COUNT) + 1))


def is_encount_effect_active(fw: FieldWords) -> bool:
    return fw.i32(ENC_COUNT) < fw.i32(ENC_TIME)


def init_encount_effect_info(fw: FieldWords) -> None:
    for off in range(ENC_KIND, ENC_EXTRA + 4, 4):
        fw.set_i(off, 0)
    fw.set_i(ENC_FLAGS, 8)
    fw.set_i(ENC_TIME, 0xf)


def init_encount_effect_start(fw: FieldWords) -> None:
    fw.set_i(ENC_COUNT, 0)


def encount_effect_name(k: int) -> str:
    """``GetEncountEffectName(k)``: k < 4 (unsigned) names the effect, else "empty"."""
    return ENC_NAMES[k] if 0 <= k < 4 else 'empty'
