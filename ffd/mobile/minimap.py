"""FFL Mobile's field mini-map — ``class_10``'s mini-map: the image (``method_498``: an 8-bit BMP
of layer 0's mini-map classes, palette slot 61), the view the field update keeps around the
camera chara (``method_180``, ``field_424``), and what ``method_197`` queues when the map has
flag 512 and the config ``class_20.field_978`` is on (the backing, the image's four
rectangles across the wrap, the events' and the player's marks).

Reference model, verified on the jar under the JVM oracle (``tools/mobile_screen_oracle.py``
part ``minimap``; ``docs/formats/mobile_graphics.md`` §9 / ``maps.md`` "Minimap").  The
Android ancestor is :mod:`ffd.field.minimap` (2 px a cell in a 60-cell view; Mobile 1 px in 80).

The events' appearance (``method_446``) and positions (``method_452``) are inputs (the field
VM's business).
"""

from __future__ import annotations

from typing import List, Optional, Sequence

from ffd.mobile import draw_queue as DQ
from ffd.mobile import field_screen as FS

X0, Y0, SIZE = 152, 232, 80
LOOP_X, LOOP_Y = 16777216, 67108864              # map flags (class_10.field_356)
FLAG_MINIMAP = 512
PRIO = 6
SLOT = 61                                        # class_20.field_1033[61]
_s32 = DQ._s32 if hasattr(DQ, "_s32") else (lambda v: ((v + 2 ** 31) % 2 ** 32) - 2 ** 31)


def _jdiv(a: int, b: int) -> int:
    if b == 0:
        raise FS.JavaArithmetic()
    q = abs(a) // abs(b)
    return _s32(q if (a >= 0) == (b >= 0) else -q)


def _jrem(a: int, b: int) -> int:
    return _s32(a - _jdiv(a, b) * b)


def origin(W: int, H: int):
    """``method_520`` / ``521``: the image's top left, centred when the map is smaller than 80."""
    return X0 + (max(SIZE - W, 0) >> 1), Y0 + (max(SIZE - H, 0) >> 1)


def ranges(W: int, H: int):
    """``method_522`` / ``523``."""
    return (SIZE if SIZE < W else W), (SIZE if SIZE < H else H)


def move(W: int, H: int, flags: int, cx: int, cy: int) -> List[int]:
    """The view of ``method_180`` (``field_424`` = x0, y0, x1, y1) around the camera chara's cell:
    from 0 on a non-looping axis narrower than 80."""
    rx, ry = ranges(W, H)
    v = [0, 0, 0, 0]
    if not flags & LOOP_X and rx < SIZE:
        v[0], v[2] = 0, rx
    else:
        v[0], v[2] = _s32(cx - (rx >> 1)), _s32(cx + (rx >> 1))
    if not flags & LOOP_Y and ry < SIZE:
        v[1], v[3] = 0, ry
    else:
        v[1], v[3] = _s32(cy - (ry >> 1)), _s32(cy + (ry >> 1))
    return v


def distance(view: Sequence[int], W: int, H: int, flags: int, axis: int, c: int) -> int:
    """``method_525`` / ``526``: cell *c* from the view's start (across the wrap when looping)."""
    a0, a1 = view[axis], view[axis + 2]
    n = W if axis == 0 else H
    if not flags & (LOOP_X if axis == 0 else LOOP_Y):
        return _s32(c - (a0 if a0 > -(a1 - a0) else -(a1 - a0)))
    s = _jrem(_s32(a0 + n), n)
    t = _jrem(_s32(_s32(c - s) + n), n)
    if t > _s32(a1 - a0):
        t = _s32(-(n - t))
    return t


def valid(view, W, H, flags, x, y, w, h) -> bool:
    """``method_524``."""
    dx, dy = distance(view, W, H, flags, 0, x), distance(view, W, H, flags, 1, y)
    return (dx + w - 1 >= 0 and dx < view[2] - view[0] and dy + h - 1 >= 0 and dy < view[3] - view[1])


def _first(c0: int, c1: int, n: int) -> int:
    """``method_528`` / ``529``: the part of the view before the wrap."""
    if c0 < 0:
        return _s32(-c0)
    return _s32(c1 - c0 - _jrem(c1, n)) if c1 >= n else _s32(c1 - c0)


class MiniMapState:
    """The jar's state the mini-map reads: the map's size and flags, the view (``field_424``),
    the rectangles (``field_425``, rewritten by the draw), the opacity (``field_423``, percent),
    the image slot (``field_426``), ``field_constant`` (``field_437``), the events
    (``field_379`` with each one's appearance and position from the jar) and the player
    (``field_330``)."""

    def __init__(self, W, H, flags, view, rects, alpha, image, const, events=(), player=None):
        self.W, self.H, self.flags = W, H, flags
        self.view, self.rects = list(view), [list(r) for r in rects]
        self.alpha, self.image, self.const = alpha, image, const
        self.events = list(events)              # (record bytes, appears, position)
        self.player = player


def point(s: MiniMapState, q: DQ.DrawQueue, colour: int, x: int, y: int, w: int, h: int) -> None:
    """``method_527``: a block from one cell before (x, y) to (x + w, y + h), clamped to the
    view, in ``field_constant`` colour *colour* (bytes 184 + 3·colour..)."""
    ox, oy = origin(s.W, s.H)
    rx, ry = ranges(s.W, s.H)
    dx = distance(s.view, s.W, s.H, s.flags, 0, x)
    dy = distance(s.view, s.W, s.H, s.flags, 1, y)
    w, h = _s32(w - 1), _s32(h - 1)
    a0 = min(max(_s32(dx - 1), 0), rx)
    b0 = min(max(_s32(dy - 1), 0), ry)
    a1 = min(max(_s32(dx + 1 + w), 0), rx)
    b1 = min(max(_s32(dy + 1 + h), 0), ry)
    c = s.const
    k = 182 + colour * 3 + 2
    rgb = DQ.argb(c[k] & 255, c[k + 1] & 255, c[k + 2] & 255, 255)
    q.fill(ox + a0, oy + b0, _s32(a1 - a0), _s32(b1 - b0), PRIO,
           DQ.argb(rgb >> 16 & 0xFF, rgb >> 8 & 0xFF, rgb & 0xFF, _jdiv(s.alpha * 255, 100)))


def draw(s: MiniMapState, q: DQ.DrawQueue) -> None:
    """The mini-map of ``method_197``."""
    W, H, fl = s.W, s.H, s.flags
    q.fill(X0, Y0, SIZE, SIZE, PRIO, DQ.argb(0, 0, 0, _jdiv(s.alpha * 255, 100)))
    ox, oy = origin(W, H)
    v = s.view
    w1, h1 = _first(v[0], v[2], W), _first(v[1], v[3], H)
    u1 = _s32(W + v[0]) if v[0] < 0 else v[0]
    v1 = _s32(H + v[1]) if v[1] < 0 else v[1]
    x2, y2 = _first(v[0], v[2], W), _first(v[1], v[3], H)
    w2 = _s32(v[2] - v[0] - _first(v[0], v[2], W))
    h2 = _s32(v[3] - v[1] - _first(v[1], v[3], H))
    for k in range(4):
        r = s.rects[k]
        r[0] = 0 if k & 1 == 0 else x2
        r[1] = 0 if k // 2 == 0 else y2
        r[2] = w1 if k & 1 == 0 else w2
        r[3] = h1 if k // 2 == 0 else h2
        r[4] = u1 if k & 1 == 0 else 0
        r[5] = v1 if k // 2 == 0 else 0
    lx, ly = bool(fl & LOOP_X), bool(fl & LOOP_Y)
    x0n, y0n, x1o, y1o = v[0] < 0, v[1] < 0, v[2] >= W, v[3] >= H
    hide = [False] * 4
    if x0n and y0n:
        hide[0] = not lx or not ly
    elif x0n:
        hide[0] = not lx
    elif y0n:
        hide[0] = not ly
    if x0n and y0n:
        hide[1] = not ly
    elif x1o and y0n:
        hide[1] = not lx or not ly
    elif x1o:
        hide[1] = not lx
    if x0n and y0n:
        hide[2] = not lx
    elif x0n and y1o:
        hide[2] = not lx or not ly
    elif y1o:
        hide[2] = not ly
    if x1o and y1o:
        hide[3] = not lx or not ly
    elif x1o and y0n:
        hide[3] = not lx
    elif x0n and y1o:
        hide[3] = not ly
    for k in range(4):
        if hide[k]:
            s.rects[k][2] = s.rects[k][3] = 0
    for r in s.rects:
        if r[2] != 0 and r[3] != 0:
            q.slot_region(s.image, _s32(r[0] + ox), _s32(r[1] + oy), r[4], r[5], r[2], r[3], PRIO, 0,
                          _jdiv(s.alpha * 255, 100))
    for rec, appears, pos in s.events:
        colour = rec[47] & 255
        if appears and colour != 0:
            if pos is None:                     # method_452 threw (an event chara missing)
                raise FS.JavaNull()
            x, y = pos & 0xFF, pos >> 8 & 0xFF
            w, h = rec[4] & 255, rec[5] & 255
            if rec[7] & 255 == 0:
                w = h = 1
            if valid(s.view, W, H, fl, x, y, w, h):
                point(s, q, colour, x, y, w, h)
    p = s.player
    if p is not None and (p[18] & 2048) == 2048 and valid(s.view, W, H, fl, p[3], p[4], 1, 1):
        point(s, q, 1, p[3], p[4], 1, 1)


def image_rgb(W: int, H: int, classes, const, transparent=None) -> bytes:
    """The picture ``method_498`` builds (palette slot 61) as RGB rows from the top: cell
    (x, y) of layer 0 → its mini-map class *c* (chip attribute word 9) → palette index
    ``field_437[177 + c]`` → colour (``field_437[170]`` entries of three bytes from 171, written
    as the BMP's blue, green, red; the rest black)."""
    n = const[170] & 255
    pal = [(0, 0, 0)] * 256
    for k in range(n):
        b, g, r = const[171 + 3 * k] & 255, const[172 + 3 * k] & 255, const[173 + 3 * k] & 255
        pal[k] = (r, g, b)
    if transparent is not None:                  # index 0 is transparent (drawn over *transparent*)
        pal[0] = tuple(transparent)
    out = bytearray()
    for y in range(H):
        for x in range(W):
            out += bytes(pal[const[classes(x, y) + 177] & 255])
    return bytes(out)


# ------------------------------------------------------------------ vectors ---
SCHEMA = "fforacle.mobile.minimap/1"
MARK = (255, 0, 255)                             # the colour the oracle fills the target with


def target_md5(W: int, H: int, classes, const, tw: int = 240, th: int = 320) -> str:
    """The oracle's check of the picture: a *tw* × *th* target filled with :data:`MARK` and
    the picture drawn at (0, 0) (index 0 transparent), as the MD5 of its RGB bytes."""
    import hashlib
    vw, vh = min(W, tw), min(H, th)
    img = image_rgb(vw, vh, classes, const, transparent=MARK)
    row_tail = bytes(MARK) * (tw - vw)
    out = bytearray()
    for y in range(th):
        out += (img[3 * vw * y:3 * vw * (y + 1)] + row_tail) if y < vh else bytes(MARK) * tw
    return hashlib.md5(bytes(out)).hexdigest()


def _const(sparse) -> bytes:
    b = bytearray(1024)
    for k, v in sparse.items():
        b[int(k)] = v & 0xFF
    return bytes(b)


def model_vector(vec: dict) -> dict:
    """The model's output for one vector of ``tests/fixtures/mobile_minimap_vectors.json``:
    ``image`` — the picture's check (:func:`target_md5`) from the cells' chips, the chips'
    classes, the palette and the class → index bytes; ``draw`` — the queue entries of the
    mini-map (priority 6) and the rectangles after; ``view`` — ``field_424`` after a field update
    on the world map (a synthetic size, the camera chara's cell)."""
    c = vec["case"]
    if vec["family"] == "view":
        return {"view": move(c["W"], c["H"], c["flags"], c["cx"], c["cy"])}
    const = _const(c["const"])
    if vec["family"] == "image":
        W, H, chips, cls_of = c["W"], c["H"], c["chips"], c["classes"]
        on = c["flags"] & 1

        def classes(x, y):
            return cls_of[chips[y * W + x]] if on else cls_of[0]
        try:
            return {"md5": target_md5(W, H, classes, const), "err": False}
        except IndexError:
            return {"err": True}
    events = []
    for b4, b5, b7, b47, appears, pos in c["events"]:
        rec = [0] * 48
        rec[4], rec[5], rec[7], rec[47] = b4, b5, b7, b47
        events.append((rec, appears, pos))
    player = [0] * 19
    player[3], player[4], player[18] = c["player"]
    s = MiniMapState(c["W"], c["H"], c["flags"], c["view"], c["rects"], c["alpha"], c["image"], const, events, player)
    q = DQ.DrawQueue()
    try:
        draw(s, q)
    except (IndexError, FS.JavaArithmetic, FS.JavaNull):
        return {"err": True}
    return {"err": False, "entries": [e for e in q.view() if e[1] == PRIO], "rects": s.rects}


def replay(vec: dict):
    import json
    got = json.loads(json.dumps(model_vector(vec)))
    return got == vec["expect"], got


__all__ = ["MiniMapState", "move", "distance", "valid", "draw", "point", "image_rgb", "origin", "ranges",
           "target_md5", "model_vector", "replay", "SCHEMA"]
