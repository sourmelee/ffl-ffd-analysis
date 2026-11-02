"""FFL Mobile's draw queue (``t`` = decompile ``class_0``) and the display list it becomes.

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the jar
under the JVM oracle, ``tools/mobile_screen_oracle.py --part queue``).

Most of the field's drawing is not immediate: the game queues entries (at most 512 a frame)
with a **priority 0..11**, and ``method_3(g, slots)`` replays them priority by priority, in
the order they were queued within a priority, then empties the queue.  The queue is a set of
parallel ``int`` columns (``field_1``: kind @0, x @512, y @1024, a @1536, b @2048, priority
@2560, c @3072, d @3584, image @4096, flip @4608, alpha @5120; the links @5632 and the 12 list
heads @6144 are built by the replay) plus a string and an object column:

======  ===========  =====================================================================
kind    queued by    replayed as
======  ===========  =====================================================================
0       ``method_15`` ``drawImage(buffer[2], x, y)`` (priority 1)
1       ``method_17`` region of off-screen buffer *image* (0..2): flip, ``setAlpha`` when ≠
                     255, ``drawImage(img, x, y, a, b, c, d)``, alpha back to 255, flip 0
2       ``method_18`` whole palette slot *image* (priority 0), flip / alpha as kind 1
3       ``method_20`` region of palette slot *image*, flip / alpha as kind 1
5       ``method_21`` ``setColor(c)`` (``getColorOfRGB`` of its bytes), ``fillRect(x, y, a, b)``
7       ``method_13``  ``setColor``, a string (``class_20.method_987``, :mod:`ffd.mobile.text_layout`)
12      ``method_12``  ``setColor``, a multi-line string (``class_20.method_988``)
8       ``method_22`` ``setClip(x, y, c, d)``
9       ``method_23``  a window frame (``class_20.method_989``)
10      ``method_24`` a ``class_18`` sprite (``method_841``) at its own priority
11      ``method_25`` an icon (``class_20.method_957``)
======  ===========  =====================================================================

Kinds 4 (``drawRect``) and 6 (``drawLine``) are replayed but nothing queues them.  The guards:
a full queue drops the entry; kind 1 also needs an image index 0..2 and a positive size,
kinds 3 and 5 a positive size.  Before replaying, the target's origin is set to the screen
offset (``field_4``, ``field_5``) when it is the screen's Graphics, else (0, 0).

The **display list** is what a draw routine hands DoJa: ``[target, call, args...]`` per call,
images by name (off-screen buffers ``buf0..2``, palette slots ``slot<n>``), as the oracle's
``GLog`` records it; :class:`Recorder` builds the same list in the model.
"""

from __future__ import annotations

from typing import Dict, List, Optional

N_ENTRIES, N_PRIORITIES = 512, 12
SCREEN = "screen"


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def color_of_rgb(r: int, g: int, b: int, a: int) -> int:
    """``Graphics.getColorOfRGB(r, g, b, a)`` as a signed int (each byte masked)."""
    return _s32((a & 255) << 24 | (r & 255) << 16 | (g & 255) << 8 | (b & 255))


def argb(r: int, g: int, b: int, a: int) -> int:
    """``class_20.method_973(r, g, b, a)`` = a << 24 | r << 16 | g << 8 | b (no masking)."""
    return _s32(a << 24 | r << 16 | g << 8 | b)


def set_color_of(colour: int) -> int:
    """``class_20.method_986``: the colour ``setColor`` receives for an ARGB int."""
    c = colour & 0xFFFFFFFF
    return color_of_rgb(c >> 16 & 0xFF, c >> 8 & 0xFF, c & 0xFF, c >> 24)


class Recorder:
    """A model of the DoJa calls a routine makes (the oracle's display list).  ``alpha`` keeps
    each image's last ``setAlpha`` (255 until set), as the list shows it at each draw."""

    def __init__(self):
        self.calls: List[list] = []
        self.alpha: Dict[str, int] = {}

    def add(self, target: str, name: str, *args) -> None:
        self.calls.append([target, name] + list(args))

    def set_alpha(self, image: str, a: int) -> None:
        self.alpha[image] = a

    def draw_image(self, target: str, image: str, *xy) -> None:
        self.add(target, "drawImage", image, self.alpha.get(image, 255), *xy)


class Entry:
    __slots__ = ("kind", "x", "y", "a", "b", "prio", "c", "d", "image", "flip", "alpha", "text",
                 "obj")

    def __init__(self, kind, prio, x=0, y=0, a=0, b=0, c=0, d=0, image=0, flip=0, alpha=255,
                 text=None, obj=None):
        self.kind, self.prio, self.x, self.y, self.a, self.b = kind, prio, x, y, a, b
        self.c, self.d, self.image, self.flip, self.alpha = c, d, image, flip, alpha
        self.text, self.obj = text, obj

    def view(self) -> list:
        """The columns this kind uses (what the queue comparison reads)."""
        k = self.kind
        if k == 0:
            return [0, self.prio, self.image, self.x, self.y]
        if k in (1, 3):
            return [k, self.prio, self.image, self.x, self.y, self.a, self.b, self.c, self.d,
                    self.flip, self.alpha]
        if k == 2:
            return [2, self.prio, self.image, self.x, self.y, self.flip, self.alpha]
        if k == 5:
            return [5, self.prio, self.x, self.y, self.a, self.b, self.c]
        if k in (8, 9):
            return [k, self.prio, self.x, self.y, self.c, self.d]
        if k in (7, 12):
            return [k, self.prio, self.text, self.x, self.y, self.c, self.flip]
        if k == 10:
            o = self.obj
            if o is None:
                return [10, self.prio]
            return [10, self.prio, getattr(o, "name", None), o.x, o.y, o.alpha, o.prio]
        if k == 11:
            return [11, self.prio, self.x, self.y, self.d]
        return [k, self.prio]


class DrawQueue:
    """``class_0``'s queue: the ``method_12``..``method_25`` entry points and the replay."""

    def __init__(self, origin=(0, 0)):
        self.entries: List[Entry] = []
        self.origin = tuple(origin)                  # field_4 / field_5

    def _room(self) -> bool:
        """``field_0 + 1 < 512`` (``field_0``: the last index, −1 when empty): all 512 fit."""
        return len(self.entries) < N_ENTRIES

    # ---------------------------------------------------------------- queueing ---
    def text(self, s: str, x: int, y: int, prio: int, colour: int, flags: int = 9) -> None:
        """``method_13`` (``method_14``: flags 9)."""
        if self._room():
            self.entries.append(Entry(7, prio, x, y, c=colour, flip=flags, text=s))

    def text_lines(self, s: str, x: int, y: int, prio: int) -> None:
        """``method_12``: kind 12 (multi-line, ``method_988``), colour −1, flags 9."""
        if self._room():
            self.entries.append(Entry(12, prio, x, y, c=-1, flip=9, text=s))

    def frame_buffer(self, x: int, y: int) -> None:
        """``method_15``: off-screen buffer 2 at (x, y), priority 1."""
        if self._room():
            self.entries.append(Entry(0, 1, x, y, image=2))

    def buffer_region(self, image: int, x: int, y: int, sx: int, sy: int, w: int, h: int,
                      prio: int, alpha: int = 255) -> None:
        """``method_17`` (``method_16``: alpha 255)."""
        if self._room() and 0 <= image < 3 and w > 0 and h > 0:
            self.entries.append(Entry(1, prio, x, y, sx, sy, w, h, image, 0, alpha))

    def slot_image(self, image: int, x: int, y: int, alpha: int) -> None:
        """``method_18``: a whole palette slot, priority 0."""
        if self._room():
            self.entries.append(Entry(2, 0, x, y, image=image, flip=0, alpha=alpha))

    def slot_region(self, image: int, x: int, y: int, sx: int, sy: int, w: int, h: int,
                    prio: int, flip: int = 0, alpha: int = 255) -> None:
        """``method_20`` (``method_19``: flip 0, alpha 255)."""
        if self._room() and w > 0 and h > 0:
            self.entries.append(Entry(3, prio, x, y, sx, sy, w, h, image, flip, alpha))

    def fill(self, x: int, y: int, w: int, h: int, prio: int, colour: int) -> None:
        """``method_21``: ``fillRect`` in an ARGB colour."""
        if self._room() and w > 0 and h > 0:
            self.entries.append(Entry(5, prio, x, y, w, h, colour))

    def clip(self, x: int, y: int, w: int, h: int, prio: int) -> None:
        """``method_22``."""
        if self._room():
            self.entries.append(Entry(8, prio, x, y, c=w, d=h))

    def window(self, x: int, y: int, w: int, h: int, prio: int) -> None:
        """``method_23``: a window frame."""
        if self._room():
            self.entries.append(Entry(9, prio, x, y, c=w, d=h))

    def sprite(self, obj, prio: int) -> None:
        """``method_24``: a ``class_18`` at its priority (``field_864``)."""
        if self._room():
            self.entries.append(Entry(10, prio, obj=obj))

    def icon(self, icon: int, y: int) -> None:
        """``method_25``: kind 11 at (0, y), priority 9."""
        if self._room():
            self.entries.append(Entry(11, 9, 0, y, d=icon))

    def view(self) -> List[list]:
        return [e.view() for e in self.entries]

    # ---------------------------------------------------------------- replay ---
    def flush(self, rec: Recorder, target: str = SCREEN, screen: bool = True,
              exists=lambda image: True, font=None) -> None:
        """``method_3(g, slots)``: the entries priority by priority (queue order within one),
        then the queue is empty; image entries whose buffer / slot is null (``exists``) draw
        nothing.  A full queue (512) draws its first entry at x = −1: the replay's end marker
        is written one past the last kind, into the x column.  Kind 10 draws its picture (``class_18.method_841``,
        :func:`ffd.mobile.display.picture_calls`) when it is a model
        :class:`~ffd.mobile.effects.Picture`; kinds 7, 9 and 12 through
        :mod:`ffd.mobile.text_layout` (*font*: the DoJa metrics, the oracle's stand-in by
        default); kind 11 (an icon of the layout table) draws through a helper outside this
        model (``NotImplementedError``)."""
        if len(self.entries) == N_ENTRIES:            # the end marker field_1[field_0 + 1] = -1
            self.entries[0].x = -1                   # lands on entry 0's x column (@512)
        order: List[Entry] = []
        for p in range(N_PRIORITIES):
            order += [e for e in self.entries if e.prio == p]
        if any(not 0 <= e.prio < N_PRIORITIES for e in self.entries):
            raise ValueError("a priority outside 0..11 indexes past the list heads")
        rec.add(target, "setOrigin", *(self.origin if screen else (0, 0)))
        for e in order:
            k = e.kind
            if k == 0:
                if exists(f"buf{e.image}"):
                    rec.draw_image(target, f"buf{e.image}", e.x, e.y)
            elif k in (1, 2, 3):
                img = f"buf{e.image}" if k == 1 else f"slot{e.image}"
                if not exists(img):
                    continue
                rec.add(target, "setFlipMode", e.flip)
                if e.alpha != 255:
                    rec.set_alpha(img, e.alpha)
                if k == 2:
                    rec.draw_image(target, img, e.x, e.y)
                else:
                    rec.draw_image(target, img, e.x, e.y, e.a, e.b, e.c, e.d)
                if e.alpha != 255:
                    rec.set_alpha(img, 255)
                rec.add(target, "setFlipMode", 0)
            elif k == 5:
                rec.add(target, "setColor", set_color_of(e.c))
                rec.add(target, "fillRect", e.x, e.y, e.a, e.b)
            elif k == 8:
                rec.add(target, "setClip", e.x, e.y, e.c, e.d)
            elif k in (7, 12):
                from ffd.mobile import text_layout as T
                T.set_colour(rec, target, e.c)
                if k == 7:
                    T.draw_string(rec, target, e.text, e.x, e.y, e.flip, font or T.FONT)
                else:
                    T.draw_string_lines(rec, target, e.text, e.x, e.y, e.flip, font=font or T.FONT)
            elif k == 9:
                from ffd.mobile import text_layout as T
                T.draw_window(rec, target, e.x, e.y, e.c, e.d)
            elif k == 10 and hasattr(e.obj, "slots"):     # a model picture: method_841
                from ffd.mobile.display import picture_calls
                picture_calls(e.obj, rec, target, lambda slot: exists(f"slot{slot}"))
            else:
                raise NotImplementedError(f"queue kind {k} draws through a helper")
        self.entries = []


__all__ = ["DrawQueue", "Entry", "Recorder", "argb", "color_of_rgb", "set_color_of"]
