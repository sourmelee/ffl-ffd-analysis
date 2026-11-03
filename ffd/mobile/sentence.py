"""FFL Mobile's text boxes (Android's "sentences") — ``class_10``'s op 0x01 setup
(``method_322``), the boxes' state machine inside the field update (``method_180``) and its
all-clear (``method_320``).  Their drawing is :meth:`ffd.mobile.field_text.MobileFieldText.draw_boxes`
(0.33).

Reference model, verified on the jar under the JVM oracle (``tools/mobile_screen_oracle.py``
part ``sentence``; ``docs/formats/text_layout.md`` §7).  Five boxes (``field_294``, 17 ints):
[0] the state (0 off, 1 in, 2 shown, 3 out), [1] the next state, [2] the frame counter, [3] the
lines, [4] / [5] / [6] the frames in / shown / out, [7] the mode (0 fade, 1 scroll, 2 line by
line), [8] the alignment, [9] the spacing, [10] x, [11] y, [12] w, [13] h, [14] / [15]
colours A / B (RGB), [16] flags (bit 0 the record's byte 14, bit 1 no frames shown — a key
ends it, bit 2 a way out); their lines ``field_295``; ``field_293`` a box started since the
last all-clear.
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from ffd.mobile.text_layout import message_line_count, message_lines

N, WORDS = 5, 17
KEY_MASK = 2032638                       # class_20.method_1058: the keys that end a box
TRIGGER_DONE = 10                        # method_439(10, 0) when the last box ends


def _s16(b: Sequence[int], off: int) -> int:
    """``class_20.method_1036``: a big-endian signed short."""
    v = (b[off] & 255) << 8 | (b[off + 1] & 255)
    return v - 0x10000 if v & 0x8000 else v


def _jdiv(a: int, b: int) -> int:
    if b == 0:
        raise ZeroDivisionError("/ by zero")
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def setup(boxes: List[List[int]], lines: List[Optional[List[str]]], rec: Sequence[int],
          message: Callable[[int], str]) -> Optional[int]:
    """``method_322(rec)``: the first box whose state is 0 takes the record — frames in /
    shown ``rec[3]`` / ``[4]``, mode, alignment, spacing ``[5..7]``, x ``[8]``, y ``[9..10]``,
    w ``[11]``, h ``[12..13]``, the flag byte ``[14]``, colours ``[15..20]`` — and the message
    ``method_303(0, rec[1..2])`` split at its newlines (``method_1048`` / ``1051``); the frames
    out are the frames in (divided by the lines in mode 2); state 1, or 2 without frames in.
    Returns the box's number, None when all five are busy (``method_322`` sets ``field_293``
    either way, as Android's byte FC+0x5b8)."""
    ident = _s16(rec, 1)
    for k in range(N):
        v = boxes[k]
        if v[0] != 0:
            continue
        v[4], v[5], v[7], v[8], v[9], v[10] = (rec[3] & 255, rec[4] & 255, rec[5] & 255, rec[6] & 255,
                                              rec[7] & 255, rec[8] & 255)
        v[11] = _s16(rec, 9)
        v[12] = rec[11] & 255
        v[13] = _s16(rec, 12)
        flag = (rec[14] & 255) != 0
        v[14] = (rec[15] & 255) << 16 | (rec[16] & 255) << 8 | rec[17] & 255
        v[15] = (rec[18] & 255) << 16 | (rec[19] & 255) << 8 | rec[20] & 255
        s = message(ident)
        v[3] = message_line_count(s)
        v[6] = v[4] if v[7] != 2 else _jdiv(v[4], v[3])
        v[16] = int(flag) | (2 if v[5] == 0 else 0) | (4 if v[6] > 0 else 0)
        v[0] = 1 if v[4] > 0 else 2
        v[2] = 0
        v[1] = v[0]
        lines[k] = message_lines(s)
        return k
    return None


def move(boxes: List[List[int]], on: bool, key: bool) -> tuple:
    """The boxes' part of ``method_180`` (while ``field_293``): each box on takes its next
    state (the counter reset), counts a frame; 1 → 2 after the frames in; 2 → 3 (or off)
    after the frames shown, or on a key (mask 2032638 in ``class_20.field_886``) when there are none; 3 → off after the
    frames out.  With none on: ``method_320`` (``field_293`` off, every box cleared) and the
    trigger (10, 0) (dropped when 32 are queued).  Returns (``field_293``, whether the trigger was queued).  Unlike
    Android's, the lines stay (``field_295`` is only cleared by ``method_319``)."""
    if not on:
        return on, False
    idle = True
    for v in boxes:
        if v[0] == 0:
            continue
        if v[0] != v[1]:
            v[2] = 0
            v[0] = v[1]
        idle = False
        v[2] += 1
        if v[0] == 1:
            if v[2] == v[4]:
                v[1] = 2
        elif v[0] == 2:
            if v[16] & 2:
                if key:
                    v[1] = 3 if v[16] & 4 else 0
            elif v[2] == v[5]:
                v[1] = 3 if v[16] & 4 else 0
        elif v[0] == 3:
            if v[2] == v[6]:
                v[1] = 0
    if idle:
        for v in boxes:
            for j in range(WORDS):
                v[j] = 0
        return False, True
    return on, False


# ------------------------------------------------------------------ vectors ---
SCHEMA = "fforacle.mobile.sentence/1"


def model_vector(vec: dict) -> dict:
    """``setup``: the box ``method_322`` fills (or None), every box after, ``field_293`` and the
    box's lines; ``move``: the boxes, ``field_293`` and the trigger after one field update."""
    c = vec["case"]
    boxes = [list(v) for v in c["boxes"]]
    if vec["family"] == "setup":
        lines = [None] * N
        try:
            k = setup(boxes, lines, c["rec"], lambda i: c["messages"][i])
        except (ZeroDivisionError, IndexError):
            return {"err": True}
        return {"err": False, "ret": None if k is None else boxes[k], "boxes": boxes, "on": True,
                "lines": None if k is None else lines[k]}
    on, trig = move(boxes, c["on"], c["key"])
    return {"err": False, "boxes": boxes, "on": on, "trigger": trig}


def replay(vec: dict):
    import json
    got = json.loads(json.dumps(model_vector(vec)))
    return got == vec["expect"], got


__all__ = ["setup", "move", "N", "WORDS", "KEY_MASK", "TRIGGER_DONE", "SCHEMA", "model_vector", "replay"]
