"""FFL Mobile's field frame: what ``i.method_197`` draws in order, the encounter's capture of
the field (mode 0x40000 of ``i.method_180``) and its player redraw, the 2D / 3D view switch
(op 0x42) and the main loop's mode transitions (``j.method_1013`` and the overlay of
``j.method_850``).

Reference model (spec ``docs/formats/mobile_graphics.md`` §9 "The field screen"; HIGH: the
jar under the JVM oracle, ``tools/mobile_screen_oracle.py`` parts ``frame``, ``capture``,
``view`` and ``transition``).  The pieces are the models of :mod:`ffd.mobile.display` (the far backdrop),
:mod:`ffd.mobile.field_layers`, :mod:`ffd.mobile.field_charas`, :mod:`ffd.mobile.world_map` and
:mod:`ffd.mobile.field_screen`; this module only puts them in order.

**The frame** (``method_197(g)``, nothing without a map: ``field_346`` null): the far backdrop
(``method_378``, directly on *g*); 2D: the tile layers (``method_364``) and the charas
(``method_371``) into the draw queue; 3D: the camera, the ground and the billboards on *g*
(``method_509`` / ``365`` / ``372``); the play-time box (``field_277`` bit 2); the effect
pictures (``class_16.method_627``: active, not flag 128, in list order); the damage tint; the
mini-map (map flag 512 with ``j.field_978``: :mod:`ffd.mobile.minimap`); the map name
(``field_291``); the message window (``field_283``), its choice box (``field_283[3]`` bit 8),
the five scrolling text boxes (``field_294``) and the money box (``field_290``) — the text pieces
are :class:`ffd.mobile.field_text.MobileFieldText` (``text``); the fade and the flash.  The main
loop flushes the queue after ``method_850`` (``j.method_1064``).

**The capture** (mode 0x40000, one update): frame ← 0; with flag 1 the field is drawn into
buffer 2 — the player's shown bits (3072) cleared first when flag 2 will redraw it — as far +
layers + charas flushed into buffer 2 (``j.method_970`` points the flush at it, then back at
the front buffer ``j.field_1028``), or on the world map camera + ground + billboards on buffer
2; flag 4 copies buffer 2 into buffer 1.  Then mode 0x40001 while frame < frames (the
encounter sound, ``class_1.method_37(8)``, unless option 5 says off), else 0x40002 —
``j.method_1013(4, 3, 3)``: the battle mode with no transition (0x40100 waits for it, 0x41000
reloads the map).  **The redraw** (flag 2, each 0x40001 frame, when the player is shown): 2D
``method_373(player)`` with the ring-buffer offsets of its layer buffer (``field_345[20 + b]``,
``[22 + b]``, b = 1 at priority 4 or map flag 4) zeroed — the wading copy then reads the
captured screen; 3D camera + ``method_510(player)`` + ``flushBuffer``.

**Mode transitions** (``j.field_905``..``field_910``, frames per kind ``field_878`` = 8, 6, 6, 1:
0 shutter, 1 white, 2 black, 3 none): ``method_1013(mode, close, open)`` with both kinds 3
switches at once (``method_856(mode, true)``), else it starts: leg 0, phase 0, count 0, the
kinds, the next mode, ``field_1027`` = 1 (the frame renders into the back buffer).  Each main
loop frame, before the mode's update: ``field_1027`` ← 0; phase 0 counts and at the kind's
frames asks for the mode (``field_898``) and goes to phase 1; phase 1 starts leg 1 (count 0,
``field_1027`` = 1) when leg 0 ends and the opening kind is not 3, else the transition ends;
**while it runs the mode's update is skipped** (the field stands still).  ``method_850`` then
resets the queue, queues buffer 2 — the back buffer — at the screen origin and
``method_851(kind of the leg, count, frames, leg == 0)`` — the same shutter / white / black as
the field fades (:func:`ffd.mobile.field_screen.draw_transition`) — and flushes that over the
frame: on the frames the mode draws to the front buffer the screen shows buffer 2 as it was
last rendered (a still) under the overlay.  (Phase 1's "leg == 0 after the increment" branch is dead.)
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from ffd.mobile import display as DP
from ffd.mobile import draw_queue as DQ
from ffd.mobile import field_charas as FC
from ffd.mobile import field_layers as FL
from ffd.mobile import field_screen as FS
from ffd.mobile import world_map as WM

W, H = 240, 320
#: j.field_878: frames per transition kind (0 shutter, 1 white, 2 black, 3 none)
TRANSITION_FRAMES = (8, 6, 6, 1)
OVERLAYS = ("timer", "minimap", "name", "message", "choice", "scroll_text", "money")


class Scene:
    """What the field's picture is made of (the jar's state, gathered by the caller):
    the far backdrop (``far`` words, ``far_pics``, ``far_on`` = map flag 0x100000, ``clear``
    colour), ``const`` (field_constant), ``exists(image_name)``; the 2D world (``wd``:
    :class:`ffd.mobile.field_layers.LayerWorld`, ``sc`` = ``field_345``, ``dirty``,
    ``refresh``, ``planes``), the charas (``field_327``) with ``pictures`` / ``shadows``
    (index → picture), ``shake``; on the world map ``world``
    (:class:`ffd.mobile.world_map.World3D`), the camera chara ``cam``, ``ground_tex`` and the
    billboard keywords ``boards`` of :func:`ffd.mobile.world_map.draw_charas_3d`."""

    def __init__(self, *, far, far_pics, far_on, clear, const, exists, wd, sc, dirty=None,
                 refresh=0, planes=None, charas=(), pictures=None, shadows=None, shake=None,
                 world=None, cam=None, ground_tex=None, boards=None, has_map=True):
        self.far, self.far_pics, self.far_on, self.clear = far, far_pics, far_on, clear
        self.const, self.exists = const, exists
        self.wd, self.sc, self.dirty, self.refresh, self.planes = wd, sc, dirty, refresh, planes
        self.charas, self.pictures, self.shadows = charas, pictures, shadows
        self.shake = shake if shake is not None else [-1] + [0] * 14
        self.world, self.cam, self.ground_tex, self.boards = world, cam, ground_tex, boards or {}
        self.has_map = has_map


def draw_scene(s: Scene, rec: DQ.Recorder, q: DQ.DrawQueue, target: str) -> None:
    """Far + (layers + charas | camera + ground + billboards): the part of ``method_197``
    the capture repeats."""
    DP.draw_far(s.far, s.far_pics, s.const, s.far_on, s.clear, rec, target,
                lambda slot: s.exists(f"slot{slot}"))
    if s.world is None:
        s.refresh = FL.draw_layers(s.wd, s.sc, s.dirty, s.refresh, rec, q)
        FC.draw_charas(s.charas, s.wd, s.planes, s.sc, s.shake, s.const, q, s.pictures, s.shadows)
    else:
        WM.camera(s.world, rec.calls, target)
        WM.ground(s.world, s.wd, s.sc, rec.calls, target, s.ground_tex)
        WM.draw_charas_3d(s.world, s.wd, s.sc, s.shake, s.charas, s.cam, rec.calls, target, **s.boards)


def draw_frame(s: Scene, fx: FS.FieldFx, rec: DQ.Recorder, q: DQ.DrawQueue, target: str, *,
               hurt: bool = False, effects: Sequence = (), overlays: Sequence[str] = (),
               text=None, minimap=None) -> None:
    """``method_197(g)`` (*effects*: the effect pictures ``method_627`` queues, in list order;
    *text*: the :class:`~ffd.mobile.field_text.MobileFieldText` state, None for all text off;
    *overlays*: ``"minimap"`` when the mini-map is on — map flag 512 and ``j.field_978`` —, drawn
    from *minimap*, a :class:`ffd.mobile.minimap.MiniMapState`)."""
    if not s.has_map:
        return
    draw_scene(s, rec, q, target)
    if text is not None:
        text.draw_timer(q)
    for p in effects:
        q.sprite(p, p.prio)
    FS.draw_tint(q, hurt)
    if "minimap" in overlays:
        from ffd.mobile import minimap as MMP
        MMP.draw(minimap, q)
    if text is not None:
        text.draw_map_name(q)
        text.draw_message(q)
        text.draw_choice(q)
        text.draw_boxes(q)
        text.draw_money(q)
    FS.draw_fade_flash(fx, q, s.const)


def capture(s: Scene, fx: FS.FieldFx, player: List[int], rec: DQ.Recorder, origin=(0, 0)) -> int:
    """Mode 0x40000 of ``method_180``: the field into buffer 2 (and 1); returns the next
    mode (*origin*: the queue's screen origin, which a flush into a buffer ignores)."""
    e = fx.enc
    e[1] = 0
    if e[4] & 1:
        hide = player[18] & 3072 if e[4] & 2 else 0
        player[18] &= ~hide
        q = DQ.DrawQueue(origin)
        draw_scene(s, rec, q, "buf2")
        if s.world is None:
            q.flush(rec, "buf2", screen=False, exists=s.exists)
        player[18] |= hide
        if e[4] & 4:
            rec.draw_image("buf1", "buf2", 0, 0, 0, 0, W, H)
    return 0x40001 if e[1] < e[2] else 0x40002


def redraw_player(s: Scene, player: List[int], rec: DQ.Recorder, q: DQ.DrawQueue,
                  target: str) -> None:
    """Flag 2 of ``method_181`` in mode 0x40001 (the caller checks the player is shown)."""
    if s.world is None:
        a = FC.attribute(s.wd, s.planes, player[2], player[3], player[4])
        prio = 4 if a & 128 else 1
        b = 0 if prio <= 1 and not s.wd.flag(4) else 1
        sc = list(s.sc)
        sc[b + 20] = sc[b + 22] = 0
        FC.draw_chara(player, s.wd, s.planes, sc, s.shake, s.const, q, s.pictures, s.shadows)
    else:
        WM.camera(s.world, rec.calls, target)
        WM.draw_chara_3d(s.world, s.wd, s.sc, s.shake, player, s.cam, rec.calls, target, **s.boards)
        rec.add(target, "flushBuffer")


def player_shown(s: Scene, player: Sequence[int]) -> bool:
    """``method_370(player)`` (3D: with the camera ``s.world`` was last set up for — the jar's
    is the previous frame's)."""
    if s.world is None:
        return FC.shown(player)
    return WM.in_view(s.world, s.wd, s.sc, player)


# ---------------------------------------------------------------------- view ---
def request_view(view: int) -> int:
    """``method_503`` (op 0x42): ask for the other view (``field_304``; 1 = 3D)."""
    return 0 if view == 1 else 1


def view_resources(view: int, sheets: Sequence[int], chara_sheets: Sequence[int],
                   charas_ok: bool = True) -> dict:
    """What ``method_504`` — at the end of ``method_180`` when the view asked for is not the
    current one — leaves for *view* (*sheets*: ``field_336[k][0]``, *chara_sheets*:
    ``field_331[k][0]``, −1 none; *charas_ok*: the chara pack opened): to 3D the paletted
    tile sheets (slots 59, 60) and chara sheets (27..58) are freed (``class_2.method_65``),
    each tile sheet becomes a ground texture (``field_392``, sheet word 3 = 1), each chara
    sheet a texture (``field_393``), the shadow a texture (``feimg.dat`` entry const[8]), and
    6 ground primitives of 128 quads, 32 billboard and 32 shadow primitives of one are made;
    to 2D all of that is dropped and the sheets reload paletted (word 3 = 0).  Either way the
    tile layers redraw in full once (``method_200(1)``)."""
    if view == 1:
        return {"ground_tex": [k != -1 for k in sheets], "chara_tex": [charas_ok and k != -1 for k in chara_sheets],
                "shadow_tex": True, "ground_prims": [True] * 6, "board_prims": [True] * 32,
                "shadow_prims": [True] * 32, "sheet_slots": [False, False], "chara_slots": [False] * 32,
                "sheet_view": [1 if k != -1 else None for k in sheets]}
    return {"ground_tex": [False, False], "chara_tex": [False] * 32, "shadow_tex": False,
            "ground_prims": [False] * 6, "board_prims": [False] * 32, "shadow_prims": [False] * 32,
            "sheet_slots": [k != -1 for k in sheets], "chara_slots": [charas_ok and k != -1 for k in chara_sheets],
            "sheet_view": [0 if k != -1 else None for k in sheets]}


# --------------------------------------------------------------- transitions ---
class Transition:
    """``j.field_905`` (on), ``field_906`` (leg), ``field_907`` (phase), ``field_908`` (the
    close / open kinds), ``field_909`` (count), ``field_910`` (next mode), ``field_1027``
    (render into the back buffer) and ``field_898`` / ``field_899`` (the mode asked for)."""

    def __init__(self, on=False, leg=0, phase=0, kinds=(0, 0), count=0, mode=0, back=0,
                 asked=0, force=False):
        self.on, self.leg, self.phase, self.kinds = on, leg, phase, list(kinds)
        self.count, self.mode, self.back, self.asked, self.force = count, mode, back, asked, force


def start_transition(t: Transition, mode: int, close: int, open_: int) -> None:   # method_1013
    if close == 3 and open_ == 3:
        t.asked, t.force = mode, True
    else:
        t.on, t.leg, t.phase = True, 0, 0
        t.kinds[0], t.kinds[1] = close, open_
        t.count, t.mode, t.back = 0, mode, 1


def step_transition(t: Transition) -> bool:
    """The top of the main loop; True when the mode's update runs this frame."""
    if not t.on:
        return True
    t.back = 0
    if t.phase == 0:
        t.count += 1
        if t.count >= TRANSITION_FRAMES[t.kinds[t.leg]]:
            t.phase += 1
            t.asked = t.mode
    elif t.phase == 1:
        if t.leg <= 0 and t.kinds[t.leg + 1] != 3:
            t.count, t.phase, t.back = 0, 0, 1
            t.leg += 1
        else:
            t.on = False
    return not t.on


def draw_transition_overlay(t: Transition, q: DQ.DrawQueue, origin=(0, 0)) -> None:
    """The end of ``method_850``: the queue is reset, buffer 2 queued at the screen origin
    (``field_1030`` / ``field_1031``), then the overlay (the caller flushes)."""
    if t.on:
        q.entries = []
        q.frame_buffer(*origin)
        k = t.kinds[t.leg]
        FS.draw_transition(q, k, t.count, TRANSITION_FRAMES[k], t.leg == 0)


__all__ = ["Scene", "draw_scene", "draw_frame", "capture", "redraw_player", "player_shown",
           "request_view", "view_resources",
           "Transition", "start_transition", "step_transition", "draw_transition_overlay",
           "TRANSITION_FRAMES", "OVERLAYS"]
