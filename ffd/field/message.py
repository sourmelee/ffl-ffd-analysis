"""The message box: how a message pages, types out, waits for the player and ends.

Reference model of ``FieldClass::MoveMessage`` fx:114003 (``docs/formats/events.md`` "The
message box").  FieldClass words: +0x340 mode, +0x344 next mode, +0x348 typing style,
+0x34c flags, +0x354 page, +0x358 lines, +0x35c characters, +0x360 frames in the mode,
+0x364 auto-close countdown, +0x36c line count, +0x370 the line strings.  field_constant.dat
bytes: 0x6c frames before a key is accepted, 0x6d page-turn frames, 0x6e the paged-scroll
typing style, 0x70 lines per page.

Modes: 0 closed, 1 typing, 2 turning the page, 3 waiting, 4 finished but kept on screen,
5 counting down to close.  ``message_end`` (9) is queued whenever the box enters mode 4 or
mode 0 (entering 0 also clears flag 8).  HIGH (ARM, ``tools/event_oracle.py`` family
``message``).
"""

from __future__ import annotations

MODE, NEXT, STYLE, FLAGS, PAGE, LINES, CHARS, TIMER, AUTO, COUNT = \
    0x340, 0x344, 0x348, 0x34c, 0x354, 0x358, 0x35c, 0x360, 0x364, 0x36c
MESSAGE_END = 9
CONFIRM_KEYS = 0x1f03fe
APPLET_KEY_BIT = 0x800000


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class Input:
    """One frame's answers: ``key`` = KeyTrigger(confirm keys); the touch-info bytes
    +4 (released), +0x10 (pressed), +0x14 (tapped)."""

    def __init__(self, key=False, touch4=0, touch10=0, touch14=0):
        self.key, self.touch4, self.touch10, self.touch14 = key, touch4, touch10, touch14


def move_message(m, const, lines, inp, add_trigger, applet):
    """One MoveMessage call.  ``lines`` = the byte strings (+0x370); ``applet`` = a dict
    holding the applet key word ('keys') and the touch byte +0x14 ('touch14') it writes."""
    r = lambda off: _s32(m.r32(off))  # noqa: E731
    c6c, c6d, c6e, c70 = const[0x6c], const[0x6d], const[0x6e], const[0x70]
    flag = lambda b: bool(m.r32(FLAGS) & b)  # noqa: E731
    strlen = lambda i: len(lines[i].split(b'\0')[0])  # noqa: E731
    nxt = r(NEXT)
    if nxt != r(MODE):
        if r(MODE) == 2:
            m.w32(LINES, 0)
            page = r(PAGE) + 1
            m.w32(PAGE, page)
            if m.r32(STYLE) == c6e:
                m.w32(LINES, min(c70, _s32(r(COUNT) - page * c70)))
                nxt = r(NEXT)
                m.w32(CHARS, 0)
        m.w32(MODE, nxt)
        m.w32(TIMER, 0)
        if nxt == 4:
            add_trigger(MESSAGE_END, 0)
        elif nxt == 0:
            add_trigger(MESSAGE_END, 0)
            m.w32(FLAGS, m.r32(FLAGS) & ~8)
    mode = r(MODE)
    if mode == 0:
        return
    t = _s32(r(TIMER) + 1)
    m.w32(TIMER, t)
    set_next = lambda v: m.w32(NEXT, v)  # noqa: E731
    page_end = lambda: _s32(c70 + c70 * r(PAGE))  # noqa: E731
    if mode == 2:
        if t & 0xFFFFFFFF != c6d:
            return
        set_next(3 if m.r32(STYLE) == c6e else 1)
        return
    if mode == 5:
        a = _s32(r(AUTO) - 1)
        m.w32(AUTO, a)
        if a != 0:
            return
        set_next(0 if flag(2) else 4)
        return
    if mode == 3:
        if flag(8) and not page_end() < r(COUNT):
            set_next(4)
            return
        if r(TIMER) < c6c:
            if not flag(1):
                return
            go = False
        else:
            if inp.key or (inp.touch4 and inp.touch14):
                go = True
            else:
                go = not flag(4)
            if not flag(1):
                if not go:
                    return
        if not go and page_end() >= r(COUNT):
            return
        if page_end() < r(COUNT):
            v = 2
        elif r(AUTO) != 0:
            v = 5
        else:
            v = 0 if flag(2) else 4
        set_next(v)
        applet['touch14'] = 0
        applet['keys'] = (applet['keys'] | APPLET_KEY_BIT) & 0xFFFFFFFF
        return
    if mode != 1:
        return
    shown = min(c70, _s32(r(COUNT) - r(PAGE) * c70))
    m.w32(LINES, shown)
    idx = max(_s32(min(_s32(shown + r(PAGE) * c70), r(COUNT)) - 1), 0)
    style = m.r32(STYLE)
    if style == 0:
        m.w32(LINES, min(c70, _s32(r(COUNT) - r(PAGE) * c70)))
    elif style == 1:
        m.w32(CHARS, strlen(idx))
    elif style == 2:
        m.w32(CHARS, min(_s32(r(CHARS) + 2), strlen(idx)))
    elif style == 3:
        m.w32(CHARS, r(CHARS) + 1)
    elif style == 4:
        if t >= 1 and not t & 1:
            m.w32(CHARS, r(CHARS) + 1)
    if inp.key or inp.touch10 or style == c6e:
        ch = strlen(idx)
        m.w32(CHARS, ch)
    else:
        ch = r(CHARS)
    if ch != strlen(idx):
        return
    n = _s32(r(LINES) + 1)
    m.w32(LINES, n)
    if n == c70 or _s32(n + r(PAGE) * c70) >= r(COUNT):
        set_next(3)
    m.w32(CHARS, 0)
