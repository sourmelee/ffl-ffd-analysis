"""Fade, flash, shake, the oblique / map-zoom tweens and the message choice: the per-frame
producers of ``fade_end`` / ``flash_end`` /
``shake_end`` and how long each lasts.

Reference model of ``FieldClass::SetFade`` fx:114774, ``FieldClass::MoveFade`` fx:114797 and
``FieldClass::MoveShake`` fx:114680 (``docs/formats/events.md`` "Fade, flash and shake").
All words are FieldClass offsets.

**Fade** (FC+0x1c state, +0x20 next state, +0x24 direction 0 out / 1 in, +0x28 mode,
+0x2c colour, +0x30 counter, +0x34 frames): ``SetFade(dir, mode, colour, frames)`` sets
state = next = 1, the colour only when mode = 0, the counter = frames for a fade in, else 0.
Each ``MoveFade``: the state follows the next state; state 1 → next 2 (one frame's delay);
state 2: a fade **in** counts the counter down and, on reaching 0, clears the whole fade (and
the flash counter) and queues ``fade_in_end`` (6) + ``fade_end`` (4); a fade **out** counts up
and, on reaching *frames*, sets next state 3 (held) and queues ``fade_out_end`` (5) + 4. A fade
of 0 frames (or another direction) never ends. **Flash** (op 0x2b): FC+0x3c counts down
each frame; reaching 0 queues ``flash_end`` (0xd).

**Shake** (base FC+0xda70: +0 state −1 off / 0 rising / 1 steady / 2 decaying, +4 wave,
+0xc phase counter, +0x10 elapsed, +0x14 duration, +0x18 / +0x1c offset x / y, +0x20 / +0x24
amplitude, +0x28 / +0x2c period): each frame the phase counter steps (mod 0x7fffffff); the
amplitude ramps up (state 0), holds (1) or decays (2) over the duration; the wave (0 triangle,
1 sine ``GameClass::GetSin``, 2 parabola ``GameClass::GetParabolaY``, 3 **random:
``GameClass::Rand`` twice per frame — the global random stream**, other: none) gives the
offsets, which are stored halved. When elapsed reaches a non-zero duration: a rising shake
becomes steady with no duration, any other stops (all cleared, state −1); both queue
``shake_end`` (0xf). A duration of 0 never ends a steady shake and stops a rising or
decaying one at once (no trigger).

The tweens and the choice: see ``move_tween`` / ``move_message_select`` below.

HIGH (ARM, ``tools/event_oracle.py`` families ``screen`` and ``producers``).
"""

from __future__ import annotations

FADE_STATE, FADE_NEXT, FADE_DIR, FADE_MODE, FADE_COLOR, FADE_COUNT, FADE_FRAMES = \
    0x1c, 0x20, 0x24, 0x28, 0x2c, 0x30, 0x34
FLASH = 0x3c
SHAKE = 0xda70
FADE_END, FADE_OUT_END, FADE_IN_END, FLASH_END, SHAKE_END = 4, 5, 6, 0xd, 0xf


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def sdiv(a, b):
    """AArch64 SDIV on 32-bit values: truncating, x/0 = 0, INT_MIN/-1 = INT_MIN."""
    a, b = _s32(a), _s32(b)
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return _s32(q if (a < 0) == (b < 0) else -q)


def _half(v):
    v = _s32(v)
    return _s32((v + (1 if v < 0 else 0)) >> 1)


def set_fade(m, direction, mode, color, frames):
    m.w32(FADE_DIR, direction); m.w32(FADE_MODE, mode); m.w32(FADE_COLOR, 0)
    m.w32(FADE_FRAMES, frames)
    m.w32(FADE_STATE, 1); m.w32(FADE_NEXT, 1)
    if mode == 0:
        m.w32(FADE_COLOR, color)
    m.w32(FADE_COUNT, frames if direction == 1 else 0)


def move_fade(m, add_trigger):
    st = _s32(m.r32(FADE_STATE))
    nxt = _s32(m.r32(FADE_NEXT))
    if st != nxt:
        m.w32(FADE_STATE, nxt)
        st = nxt
    if st == 2:
        done = None
        if _s32(m.r32(FADE_DIR)) == 1:
            c = _s32(m.r32(FADE_COUNT)) - 1
            m.w32(FADE_COUNT, c)
            if c == 0:
                for off in range(FADE_STATE, FLASH + 4, 4):
                    m.w32(off, 0)
                done = FADE_IN_END
        elif _s32(m.r32(FADE_DIR)) == 0:
            c = _s32(m.r32(FADE_COUNT)) + 1
            m.w32(FADE_COUNT, c)
            if c == _s32(m.r32(FADE_FRAMES)):
                m.w32(FADE_NEXT, 3)
                done = FADE_OUT_END
        if done is not None:
            add_trigger(done, 0)
            add_trigger(FADE_END, 0)
    elif st == 1:
        m.w32(FADE_NEXT, 2)
    f = _s32(m.r32(FLASH))
    if f > 0:
        m.w32(FLASH, f - 1)
        if f - 1 == 0:
            add_trigger(FLASH_END, 0)


def _w(m, k):
    return _s32(m.r32(SHAKE + k))


def _clear_shake(m):
    for k in range(0, 0x40, 4):
        m.w32(SHAKE + k, 0)
    m.w32(SHAKE, -1)


def _tri(t, amp, period, math_max):
    q = math_max(1, sdiv(period, 4))
    if t <= q:
        return sdiv(_s32(t * amp), q)
    if _s32(2 * q) >= t:
        return _s32(amp - sdiv(_s32(_s32(t - q) * amp), q))
    if t > _s32(3 * q):
        return _s32(sdiv(_s32(_s32(t - 3 * q) * amp), q) - amp)
    return sdiv(_s32(_s32(2 * q - t) * amp), q)


def _para(t, amp, period, math_max, parabola):
    h = math_max(1, sdiv(period, 2))
    if t <= h:
        return _s32(parabola(amp, t, h))
    return _s32(-parabola(amp, _s32(t - h), h))


def move_shake(m, add_trigger, *, rand, sin, parabola, math_max=max):
    """``rand(n)`` = GameClass::Rand, ``sin(v)`` = GameClass::GetSin, ``parabola(a, x, h)`` =
    GameClass::GetParabolaY (the caller's — presentation tables)."""
    s = _w(m, 0)
    if s == -1:
        return
    c = _s32(_w(m, 0xc) + 1)
    c = _s32(c - sdiv(c, 0x7fffffff) * 0x7fffffff)
    m.w32(SHAKE + 0xc, c)
    d, e = _w(m, 0x14), _w(m, 0x10)
    if s in (0, 2):
        if d == 0:
            _clear_shake(m)
            return
        k = e if s == 0 else _s32(d - e)
        ax, ay = sdiv(_s32(k * _w(m, 0x20)), d), sdiv(_s32(_w(m, 0x24) * k), d)
    elif s == 1:
        ax, ay = _w(m, 0x20), _w(m, 0x24)
    else:
        ax = ay = 0
    wave = m.r32(SHAKE + 4)
    if wave > 3:
        x, y = _w(m, 0x18), _w(m, 0x1c)
    else:
        px, py = _w(m, 0x28), _w(m, 0x2c)
        tx, ty = _s32(c - sdiv(c, px) * px), _s32(c - sdiv(c, py) * py)
        if wave == 0:
            x = _tri(tx, ax, px, math_max)
            m.w32(SHAKE + 0x18, x)
            y = _tri(ty, ay, py, math_max)
        elif wave == 1:
            x = _s32(sin(sdiv(_s32(tx << 8), px)) * ax) >> 8
            m.w32(SHAKE + 0x18, x)
            y = _s32(sin(sdiv(_s32(ty << 8), py)) * ay) >> 8
        elif wave == 2:
            x = _para(tx, ax, px, math_max, parabola)
            m.w32(SHAKE + 0x18, x)
            y = _para(ty, ay, py, math_max, parabola)
        else:
            x = _s32(rand(_s32((ax << 1) | 1)) - ax)
            m.w32(SHAKE + 0x18, x)
            y = _s32(rand(_s32((ay << 1) | 1)) - ay)
    m.w32(SHAKE + 0x18, _half(x)); m.w32(SHAKE + 0x1c, _half(y))
    if d == 0 or e < d:
        m.w32(SHAKE + 0x10, e + 1)
        return
    if _w(m, 0) == 0:
        m.w32(SHAKE + 0x14, 0)
        m.w32(SHAKE, 1)
    else:
        _clear_shake(m)
    add_trigger(SHAKE_END, 0)


# ---------------------------------------------------------------- oblique / map zoom ----
#: (value, from, to, count, frames) of the two tweens (op 0x43 oblique, op 0x72 map zoom)
OBLIQUE = (0xfa00, 0xfa04, 0xfa08, 0xfa0c, 0xfa10)
MAP_ZOOM = (0xfa14, 0xfa18, 0xfa1c, 0xfa20, 0xfa24)
OBLIQUE_END, MAP_ZOOM_END, SELECT_END = 0x18, 0x21, 7


def move_tween(m, words, trigger, add_trigger):
    """MoveOblique / MoveMapZoom (fx:112898 / fx:112940; called only in 3D mode): while
    count < frames, count += 1 and value += the step from (to − from)·k / frames to
    (to − from)·(k + 1) / frames (k = old count clamped to 0..frames − 1; 0 when frames = 0);
    the step that makes count reach frames queues the end trigger (0x18 / 0x21)."""
    v_off, f_off, t_off, c_off, n_off = words
    c, n = _s32(m.r32(c_off)), _s32(m.r32(n_off))
    if not c < n:
        return
    m.w32(c_off, c + 1)
    k = min(max(c, 0), _s32(n - 1))
    span = _s32(_s32(m.r32(t_off)) - _s32(m.r32(f_off)))
    prev = sdiv(_s32(span * k), n) if n else 0
    cur = sdiv(_s32(span * _s32(c + 1)), n) if n else 0
    m.w32(v_off, _s32(cur - prev) + _s32(m.r32(v_off)))
    if _s32(m.r32(c_off)) == n:
        add_trigger(trigger, 0)


# ---------------------------------------------------------------- message choice ----
CHOICE, CHOICE_COUNT = 0x398, 0x39c


def move_message_select(m, widget, add_trigger, hooks):
    """MoveMessageSelect (fx:114537), the main_select mode: ``widget`` = the choice
    MenuWidget's words (+0x40 state, +0x44 confirmed, +0x48 index).  Once it reports state 1
    and confirmed with more than one choice (FC+0x39c > 1): FC+0x398 = the index,
    ``select_end`` (7, index), ``SetMessageNextMode(0)``, ``ResetSystemMenuState``; returns
    False (done).  Otherwise True (still selecting)."""
    hooks.append(('MenuWidget::Update',))
    if widget[0x40] == 1 and widget[0x44] == 1 and _s32(m.r32(CHOICE_COUNT)) > 1:
        m.w32(CHOICE, widget[0x48])
        add_trigger(SELECT_END, _s32(widget[0x48]))
        hooks.append(('FieldClass::SetMessageNextMode', 0))
        hooks.append(('FieldClass::ResetSystemMenuState',))
        return False
    return True
