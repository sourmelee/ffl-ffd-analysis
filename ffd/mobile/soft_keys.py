"""FFL Mobile's soft keys (0.38.0): the two labels of the handset's soft keys, which the game asks
for each frame (``class_20``'s ``p(left, right)``) and the main loop sets
(``Frame.setSoftLabel``) only when they change; on the field the left key shows the sound
volume and cycles it.

Reference model, verified on the jar under the JVM oracle (``tools/mobile_screen_oracle.py``
part ``softkeys``; ``docs/formats/mobile_graphics.md`` §9 "Soft keys").  Android has none of
this: its field HUD is the touch pad and buttons (``ffd.field.hud``).

* **Requests** (``j.p(l, r)``): a label id other than −1 replaces the pending one (``j.L`` /
  ``j.M``, −1 = none).  The ids index the system string table ``j.b``.
* **The latch** (the main loop, after the frame's update and draw): a pending label that differs
  from the one shown (``j.p[key]``) is set — key 0 (left) first, then key 1 — and becomes the
  shown one; then both pending labels are cleared.
* **The field** (``class_10.method_180``, while ``j.O`` = 3): left 0 and right 0, except in the
  field family (mode & 0xffff0000 = 0x20000) once ``field_u`` (``i.u``) > 0 — on the map
  (0x20000) right 4 when the menu can open (``i.n()``, not ``i.g(player)``, not ``i.q()``) and
  left 17 when ``i.m()`` and ``i.d(player)``; in the yes / no choice (0x20101) right 1 when
  ``i.g()``; in 0x20102 right 1; and with left 0 the sound label is wanted (``j.b()``: ``j.d``).
  Mode family 3 asks for nothing; family 6 wants the sound label and asks for (0, 0); any other
  asks for (0, 0).  (A mode change pending skips none of this: the request follows the mode
  switch at the top of ``method_180``.)
* **The sound label** (the main loop, after the draw, when ``j.d``): a press of the left soft key
  (mask 0x200000) steps the volume ``j.b`` (0..3, wrapping) — applied at once
  (``s.a(c[b])``) and saved 15 frames later (``j.Q``, then ``g(7, b)``) —; the left label asks
  for id 5 + volume; ``j.d`` is cleared every frame.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

KEY_LEFT = 0x200000                     # class_20.method_1058's mask of the left soft key
SOUND_LABEL = 5                         # + the volume (0..3): the left label on the field
SAVE_DELAY = 15


def request(pending: Sequence[int], left: int, right: int) -> List[int]:
    """``j.p(left, right)``."""
    out = list(pending)
    if left != -1:
        out[0] = left
    if right != -1:
        out[1] = right
    return out


def latch(pending: Sequence[int], shown: Sequence[int]) -> Tuple[list, list]:
    """The main loop's latch: (the ``setSoftLabel`` calls [key, id], the labels shown after)."""
    calls, shown = [], list(shown)
    for key in (0, 1):
        v = pending[key]
        if v != -1 and v != shown[key]:
            calls.append([key, v])
            shown[key] = v
    return calls, shown


def field_request(o: int, mode: int, u: int, menu_ok: bool, examine: bool, choice: bool) -> Optional[tuple]:
    """``method_180``'s soft-key part: (left, right, wants the sound label) or None (no request).
    *menu_ok* = ``i.n()`` and not ``i.g(player)`` and not ``i.q()``; *examine* = ``i.m()`` and
    ``i.d(player)``; *choice* = ``i.g()``."""
    if o != 3:
        return None
    fam = mode & 0xffff0000
    if fam == 0x20000:
        left = right = 0
        if u <= 0:
            return 0, 0, False
        if mode == 0x20000:
            if menu_ok:
                right = 4
            if examine:
                left = 17
        elif mode == 0x20101:
            if choice:
                right = 1
        elif mode == 0x20102:
            right = 1
        return left, right, left == 0
    if fam == 0x30000:
        return None
    return 0, 0, fam == 0x60000


def sound_label(want: bool, volume: int, delay: int, pressed: bool) -> tuple:
    """The main loop's sound-label part: (the request (left, right) or None, the volume, the save
    delay after the countdown, whether the setting was saved this frame)."""
    req = None
    if want:
        if pressed:
            volume = (volume + 1 + 4) % 4
            delay = SAVE_DELAY
        req = (SOUND_LABEL + volume, -1)
    saved = False
    if delay > 0:
        delay -= 1
        saved = delay == 0
    return req, volume, delay, saved


def frame(state: dict) -> dict:
    """One main-loop frame's soft keys: *state* = {o, mode, u, menu_ok, examine, choice, pending
    [L, M], shown [p0, p1], volume, delay, pressed} → {calls, shown, volume, delay, saved}."""
    pending = list(state['pending'])
    want = False
    r = field_request(state['o'], state['mode'], state['u'], state['menu_ok'], state['examine'], state['choice'])
    if r is not None:
        pending = request(pending, r[0], r[1])
        want = r[2]
    req, volume, delay, saved = sound_label(want, state['volume'], state['delay'], state['pressed'])
    if req is not None:
        pending = request(pending, *req)
    calls, shown = latch(pending, state['shown'])
    return {'calls': calls, 'shown': shown, 'volume': volume, 'delay': delay, 'saved': saved}


# ------------------------------------------------------------------ vectors ---
SCHEMA = 'fforacle.mobile.softkeys/1'


def model_vector(vec: dict) -> dict:
    c = vec['case']
    if vec['family'] == 'request':
        r = field_request(c['o'], c['mode'], c['u'], c['menu_ok'], c['examine'], c['choice'])
        pend = list(c['pending'])
        want = False
        if r is not None:
            pend = request(pend, r[0], r[1])
            want = r[2]
        return {'pending': pend, 'want': want}
    return frame(c)


def replay(vec: dict):
    import json
    got = json.loads(json.dumps(model_vector(vec)))
    return got == vec['expect'], got


__all__ = ['request', 'latch', 'field_request', 'sound_label', 'frame', 'SCHEMA', 'model_vector', 'replay',
           'KEY_LEFT', 'SOUND_LABEL', 'SAVE_DELAY']
