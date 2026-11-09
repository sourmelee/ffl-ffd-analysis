#!/usr/bin/env python3
"""mobile_screen_oracle.py — FFL Mobile's field screen against the jar, as display lists.

The Mobile twin of ``tools/fieldview_oracle.py``: the user's own *Final Fantasy Legends*
i-appli runs under the JVM oracle (``tools/jvm_oracle``, client :mod:`ffd.mobile.jvm`) and every
check compares what the original code hands DoJa — its draw-queue entries (``class_0``) and
the DoJa calls it makes (the stand-in's ``GLog``: ``[target, call, args...]``) — or the state
it leaves, with the FFOracle models.  Nothing from the jar or the scratchpads is stored;
exported vectors hold synthetic inputs and observed outputs only.

Parts (``--part``, comma-separated):

* ``queue`` — ``class_0``: random programs of the queueing entry points, the queue contents,
  then the replay ``method_3`` into an off-screen target (:mod:`ffd.mobile.draw_queue`);
* ``ops`` — the screen ops 0x2a fade, 0x2b flash, 0x2c shake, 0x2e auto-scroll, 0x74
  transition through the event dispatcher on random state (:mod:`ffd.mobile.field_screen`).

    python tools/mobile_screen_oracle.py --part queue --n 200
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from ffd.mobile import display as DP                # noqa: E402
from ffd.mobile import draw_queue as DQ             # noqa: E402
from ffd.mobile import field_charas as FC           # noqa: E402
from ffd.mobile import field_frame as FF            # noqa: E402
from ffd.mobile import field_layers as FL           # noqa: E402
from ffd.mobile import field_screen as FS           # noqa: E402
from ffd.mobile import text_layout as TL            # noqa: E402
from ffd.mobile import jvm as J                     # noqa: E402
from ffd.mobile import palette_fx as FS_PAL          # noqa: E402
from ffd.mobile import screen_vectors as SV         # noqa: E402
from ffd.mobile import world_map as WM              # noqa: E402

FIXTURES = HERE.parent / "tests" / "fixtures"
TABLES_READY = 40

# jar identities (decompile names in comments)
Q = "t"                                              # class_0
Q_N = ["t", "a:I"]                                   # field_0 (last index)
Q_COLS = ["t", "a:[I"]                               # field_1
Q_TEXT = ["t", "a:[Ljava/lang/String;"]              # field_2
Q_OBJ = ["t", "a:[Ljava/lang/Object;"]               # field_3
Q_BUFS = ["t", "a:[Lcom/nttdocomo/ui/Image;"]        # field_7
Q_ORIGIN = (["t", "b:I"], ["t", "c:I"])               # field_4 / field_5
Q_RESET = ("t", "a", "()V")                          # method_4
Q_FLUSH = ("t", "a", "(Lcom/nttdocomo/ui/Graphics;[Lcom/nttdocomo/ui/PalettedImage;)V")  # method_3
Q_BUFFER = ("t", "a", "(III)V")                      # method_6
Q_CALLS = {                                          # model method -> jar identity
    "frame_buffer": ("t", "c", "(II)V"),             # method_15
    "buffer_region": ("t", "a", "(IIIIIIIII)V"),     # method_17
    "slot_image": ("t", "a", "(IIII)V"),             # method_18
    "slot_region": ("t", "a", "(IIIIIIIIII)V"),      # method_20
    "fill": ("t", "a", "(IIIIII)V"),                 # method_21
    "clip": ("t", "a", "(IIIII)V"),                  # method_22
    "window": ("t", "b", "(IIIII)V"),                # method_23
    "icon": ("t", "d", "(II)V"),                     # method_25
    "text": ("t", "a", "(Ljava/lang/String;IIIII)V"),  # method_13
    "text_lines": ("t", "a", "(Ljava/lang/String;III)V"),     # method_12
}
IMG_SLOTS = ["j", "a:[Lcom/nttdocomo/ui/PalettedImage;"]   # class_20.field_1033
COL = {"kind": 0, "x": 512, "y": 1024, "a": 1536, "b": 2048, "prio": 2560, "c": 3072, "d": 3584,
       "image": 4096, "flip": 4608, "alpha": 5120}


EXPORT = {"vectors": None, "caps": {"queue": 150, "ops": 400, "update": 400, "fills": 150, "encount": 120,
                                    "palette": 200, "palette_op": 200, "transition": 150, "text": 200,
                                    "fieldtext": 200}}


def _exporting(fam):
    v = EXPORT["vectors"]
    return v is not None and sum(1 for x in v if x["family"] == fam) < EXPORT["caps"][fam]


def _keep(fam, vec, got, exp):
    """Keep a matched case as a vector (``--export``): synthetic inputs + the jar's output; the
    replay module must agree."""
    if not _exporting(fam) or got != exp:
        return
    vec = dict(vec, family=fam, expect=got)
    mine = SV.model_vector(json.loads(json.dumps(vec)))
    if json.loads(json.dumps(mine)) != json.loads(json.dumps(got)):
        raise SystemExit(f"screen_vectors disagrees with the jar on a {fam} case: {vec}")
    EXPORT["vectors"].append(json.loads(json.dumps(vec)))


def _synthetic_const(jvm, g, idx, pick):
    """Write synthetic bytes at *idx* into the jar's field_constant (``--export``); returns
    (the model's const bytes, the sparse dict, the jar bytes to put back)."""
    jar = field_const(jvm)
    sparse = {str(i): pick(g, i) & 0xFF for i in idx}
    b = bytearray(jar)
    for i, v in sparse.items():
        b[int(i)] = v
        jvm.set(CONST + [int(i)], v - 256 if v > 127 else v)
    return bytes(b), sparse, jar


def _resynth(jvm, g, jar, idx, pick):
    """New synthetic bytes at *idx* for one vector (``--export``; one batch): (the model's
    const bytes, the sparse dict)."""
    sparse = {str(i): pick(g, i) & 0xFF for i in idx}
    b = bytearray(jar)
    for i, v in sparse.items():
        b[int(i)] = v
    jvm.batch([{"op": "set", "path": CONST + [int(i)], "value": v - 256 if v > 127 else v}
               for i, v in sparse.items()])
    return bytes(b), sparse


def _restore_const(jvm, jar):
    jvm.set(CONST, [v - 256 if v > 127 else v for v in jar])


def _jvm(args):
    return J.MobileJVM(jar=args.jar) if args.jar else J.MobileJVM()


def _sp(name):
    return J.default_sp(name)


# ------------------------------------------------------------------ helpers ---
def tag_images(jvm, n_slots=None):
    """Name the off-screen buffers ``buf0..2`` and the palette slots ``slot<n>`` for the
    display list; returns the names that exist."""
    present = set()
    bufs = jvm.get(Q_BUFS, depth=1)
    for k in range(3):
        if bufs[k] is not None:
            jvm.set(Q_BUFS + [k, "tag"], f"buf{k}")
            present.add(f"buf{k}")
    slots = jvm.get(IMG_SLOTS, depth=1)
    for k, v in enumerate(slots[:n_slots] if n_slots else slots):
        if v is not None:
            jvm.set(IMG_SLOTS + [k, "tag"], f"slot{k}")
            present.add(f"slot{k}")
    return present


def target_canvas(jvm, store="tg", tag="target"):
    jvm.call("com.nttdocomo.ui.Image", "createImage", "(II)Lcom/nttdocomo/ui/Image;", 240, 320,
             store=store + "img", depth=0)
    jvm.set([f"@{store}img", "tag"], tag)
    jvm.call("com.nttdocomo.ui.Image", "getGraphics", "()Lcom/nttdocomo/ui/Graphics;",
             self_obj={"h": store + "img"}, store=store, depth=0)


class _Obj:
    def __init__(self, name, f):
        self.name, self.x, self.y, self.alpha, self.prio = name, f["i:I"], f["j:I"], f["t:I"], f["v:I"]


def queue_view(jvm, names=None):
    """The jar's queue as the model's ``Entry.view`` rows (sprites named through *names*:
    identity hash → name)."""
    n = jvm.get(Q_N) + 1
    cols = jvm.get(Q_COLS, depth=1)
    texts = jvm.get(Q_TEXT, depth=1)
    out = []
    for i in range(n):
        obj = None
        if cols[i] == 10 and names is not None:
            h = jvm.ihash([Q_OBJ + [i]])[0]
            obj = _Obj(names.get(h), jvm.get(Q_OBJ + [i], depth=1))
        e = DQ.Entry(**{k: cols[off + i] for k, off in COL.items()}, text=texts[i], obj=obj)
        out.append(e.view())
    return out


# ------------------------------------------------------------------ queue ---
QUEUE_TEXTS = ("", "A", "HP 999/999", "Gil", "ﾌｧｲｱ", "テスト", "Line 1\nLine 2", "テスト\n\nA",
               "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホ")


def queue_program(g: random.Random, n=None, view_only=False):
    """A random program of ``class_0`` entry points, texts and windows included.  *view_only*:
    the icon entries too (kind 11 draws through the layout table, outside the model: only the
    queue is compared).  Now and then the program overfills the 512-entry queue."""
    prio = lambda: g.choice((0, 1, 3, 5, 6, 7, 11, g.randrange(12)))      # noqa: E731
    i = lambda: g.choice((0, 0, 8, -16, 120, 239, 320, g.randint(-300, 600)))  # noqa: E731
    sz = lambda: g.choice((0, 1, 16, 16, 240, 320, -1, g.randint(-5, 400)))  # noqa: E731
    col = lambda: g.choice((-16777216, -1, 0x40008000, -0x80000000, g.getrandbits(32) - (1 << 31)))  # noqa: E731
    kinds = ("frame_buffer", "buffer_region", "buffer_region", "slot_image", "slot_region",
             "slot_region", "fill", "fill", "fill", "clip", "text", "text", "text_lines", "window")
    if view_only:
        kinds += ("icon", "icon")
    if n is None:
        n = g.choice((1, 3, 8, 20, 60)) if g.random() > 0.025 else g.randint(510, 520)
    ops = []
    for _ in range(n):                               # (clips, buffers, texts always queue)
        k = g.choice(kinds) if n < 500 else g.choice(("clip", "text", "icon") if view_only else
                                                     ("clip", "clip", "frame_buffer"))
        if k in ("text", "text_lines"):
            s_ = g.choice(QUEUE_TEXTS)
            if k == "text":
                ops.append([k, s_, i(), i(), prio(), col(), g.choice((9, 9, 0, 1, 8, g.randrange(16)))])
            else:
                ops.append([k, s_, i(), i(), prio()])
        elif k == "window":
            ops.append([k, i(), i(), sz(), sz(), prio()])
        elif k == "icon":
            ops.append([k, g.choice((0, 1, 2, 5, g.randrange(64))), i()])
        elif k == "frame_buffer":
            ops.append([k, i(), i()])
        elif k == "buffer_region":
            ops.append([k, g.choice((0, 1, 2, 2, -1, 3)), i(), i(), i(), i(), sz(), sz(), prio(),
                        g.choice((255, 255, 128, 0, 300, -5, g.randrange(256)))])
        elif k == "slot_image":
            ops.append([k, g.randrange(64), i(), i(), g.choice((255, 255, 64, g.randrange(256)))])
        elif k == "slot_region":
            ops.append([k, g.randrange(64), i(), i(), i(), i(), sz(), sz(), prio(),
                        g.choice((0, 0, 1, 2, 3)), g.choice((255, 255, 100, g.randrange(256)))])
        elif k == "fill":
            ops.append([k, i(), i(), sz(), sz(), prio(), col()])
        else:
            ops.append([k, i(), i(), sz(), sz(), prio()])
    return ops


def queue_model(ops, present, origin=(0, 0)):
    q = DQ.DrawQueue(origin)
    for op in ops:
        getattr(q, op[0])(*op[1:])
    view = q.view()
    rec = DQ.Recorder()
    q.flush(rec, "target", screen=False, exists=lambda name: name in present)
    return {"queue": view, "list": rec.calls}


def queue_jar(jvm, ops):
    jvm.call(*Q_RESET)
    jvm.batch([J.MobileJVM.op_call(*Q_CALLS[op[0]], *op[1:]) for op in ops])
    view = queue_view(jvm)
    jvm.glog(on=True)
    jvm.call(*Q_FLUSH, {"h": "tg"}, {"path": IMG_SLOTS}, depth=0)
    lst = jvm.glog(on=False)
    return {"queue": view, "list": lst}


def part_queue(jvm, g, args):
    """``class_0``'s entry points as random programs and ``method_3``'s replay into an
    off-screen target (texts, multi-line texts and windows drawn through
    :mod:`ffd.mobile.text_layout`); a third of the programs add the icon entries and compare the
    queue alone; now and then a full queue."""
    for k in (0, 1):                                 # the tile ring buffers (made by a map load)
        jvm.call(*Q_BUFFER, k, 256, 336)
    present = tag_images(jvm)
    target_canvas(jvm)
    n = bad = 0
    for _ in range(args.n):
        view_only = g.random() < 0.3
        ops = queue_program(g, view_only=view_only)
        if view_only:                                # the queue only (no replay)
            jvm.call(*Q_RESET)
            jvm.batch([J.MobileJVM.op_call(*Q_CALLS[op[0]], *op[1:]) for op in ops])
            got = {"queue": queue_view(jvm)}
            q = DQ.DrawQueue()
            for op in ops:
                getattr(q, op[0])(*op[1:])
            exp = {"queue": q.view()}
            jvm.call(*Q_RESET)
            _keep("queue", {"ops": ops, "present": sorted(present), "origin": [0, 0], "view_only": True}, got, exp)
        else:
            got, exp = queue_jar(jvm, ops), queue_model(ops, present)
            _keep("queue", {"ops": ops, "present": sorted(present), "origin": [0, 0]}, got, exp)
        n += 1
        if got != exp:
            bad += 1
            if bad <= args.show:
                k = "queue" if got["queue"] != exp["queue"] else "list"
                a, b = got[k], exp[k]
                i = next((j for j in range(min(len(a), len(b))) if a[j] != b[j]), min(len(a), len(b)))
                print(f"queue: {k} differs at {i}: jar {a[i:i + 2]} model {b[i:i + 2]} (len {len(a)}/{len(b)})")
    return n, bad


# ------------------------------------------------------------------ ops ---
EVENT_OP = ("i", "b", "([B[I)V")                     # class_10.method_482
FX_FADE = ["i", "a:[I"]                              # class_10.field_280
FX_SHAKE = ["i", "l:[I"]                             # class_10.field_335
FX_ENC = ["i", "aa:[I"]                              # class_10.field_432
FX_SCROLL = ["i", "r:[I"]                            # class_10.field_345
FX_CHARAS = ["i", "a:[[I"]                           # class_10.field_327
FX_TRIG = (["i", "n:[[I"], ["i", "E:I"])             # class_10.field_373 / field_372


def _r32(g):
    return g.choice((0, 0, 1, 2, 15, 30, -1, 255, g.randint(-50, 300), g.getrandbits(32) - (1 << 31)))


def screen_op(g: random.Random):
    k = g.choice((0x2a, 0x2a, 0x2a, 0x2b, 0x2b, 0x2c, 0x2c, 0x2c, 0x2e, 0x74, 0x74, 0x43, 0x43, 0x72, 0x72, 0x6e))
    b = lambda: g.getrandbits(8)                                          # noqa: E731
    if k in (0x43, 0x72):
        return bytes([k, g.choice((0, 40, 90, 128, 255, b())), g.choice((0, 0, 1, 15, 30, b())), g.choice((0, 1))])
    if k == 0x6e:
        return bytes([k, b(), b(), b(), b()])
    if k == 0x2a:
        return bytes([k, g.choice((0, 1, 1, 0, 2, 255)), g.choice((0, 0, 1, 2, 3, 4)), b(), b(), b(),
                      g.choice((255, 128, 0, b())), g.choice((0, 1, 15, 30, 8, b())), g.choice((0, 1, 2))])
    if k == 0x2b:
        return bytes([k, b(), b(), b(), g.choice((0, 1, 2, 3, 0x7f, 0x80, 0x80, 0xff, 0xff, b()))])
    if k == 0x2c:
        n = g.choice((0, 0, 1, 2, 3))
        return bytes([k, g.choice((0, 1, 2, 3, 255)), g.choice((0, 1, 2, 3, 4)), g.choice((0, 10, 30, 255, b())),
                      g.choice((0, 4, 8, 16, b())), g.choice((0, 1, 4, 8, 16, b())), g.choice((0, 4, 8, b())),
                      g.choice((0, 1, 4, 12, b())), g.choice((0, 1)), g.choice((0, 1, 2, 4, 6, b())), n] +
                     [g.choice((0, 1, 2, 3, 5, 7, 30, b())) for _ in range(n)])
    if k == 0x2e:
        return bytes([k, g.choice((0, 1)), b(), b(), b(), b()])
    return bytes([k, g.choice((0, 0, 1, 2, 3, 4)), g.choice((0, 15, 30, b()))])


def _model_op(state, op, frame):
    fx = FS.FieldFx(state["fade"], state["shake"], state["enc"])
    w = WM.World3D(state["tilt"], state["zoom"], 0, state["fog"], state["const"])
    scroll = list(state["scroll"])
    charas = state["charas"]

    def chara_bit(cid):
        for c in charas:
            if c[0] == cid:
                return c[1]
        return None
    err = None
    try:
        FS.run_op(fx, op, frame, scroll, chara_bit, w)
    except (IndexError, FS.JavaArithmetic, FS.JavaNull) as e:
        err = type(e).__name__
    return {"err": err is not None, "fade": fx.fade, "shake": fx.shake, "enc": fx.enc,
            "scroll": scroll[8:12], "frame": frame, "tilt": w.tilt, "zoom": w.zoom, "fog": w.fog_colour}


OPS_CONST = (153, 154, 158, 159, 160, 161)           # the tilt / zoom clamps


def part_ops(jvm, g, args):
    """Screen ops 0x2a / 0x2b / 0x2c / 0x2e / 0x74 / 0x43 / 0x72 / 0x6e through the event
    dispatcher (``method_482``) on random fade, shake, encounter, scroll, chara and 3D words."""
    const = field_const(jvm)
    jar_const, sparse = None, {}
    pick = lambda g, i: g.choice((0, 30, 60, 90, g.getrandbits(8))) if i in (153, 154) else g.getrandbits(8)  # noqa: E731
    if _exporting("ops"):
        const, sparse, jar_const = _synthetic_const(jvm, g, OPS_CONST, pick)
    n_scroll = len(jvm.get(FX_SCROLL, depth=1))
    charas0 = jvm.get(FX_CHARAS, depth=2)
    n = bad = 0
    for _ in range(args.n):
        if jar_const is not None and _exporting("ops"):             # fresh clamps for every vector
            const, sparse = _resynth(jvm, g, jar_const, OPS_CONST, pick)
        state = {"tilt": [_r32(g) for _ in range(5)], "zoom": [_r32(g) for _ in range(5)], "fog": _r32(g),
                 "const": const,
                 "fade": [_r32(g) for _ in range(9)], "shake": [_r32(g) for _ in range(15)],
                 "enc": [_r32(g) for _ in range(6)],
                 "scroll": [_r32(g) for _ in range(n_scroll)],
                 "charas": [[g.choice((0, 1, 2, 3, 5, 7, 30, 99)), g.choice((0, 1, 5, 31, 32, 40, 63, 64))]
                            for _ in range(32)]}
        op = screen_op(g)
        frame = [g.randrange(5) for _ in range(17)]
        jvm.set(FX_FADE, state["fade"])
        jvm.set(FX_SHAKE, state["shake"])
        jvm.set(FX_ENC, state["enc"])
        jvm.set(TILT, state["tilt"])
        jvm.set(ZOOM, state["zoom"])
        jvm.set(FOG_COLOUR, state["fog"])
        jvm.set(FX_SCROLL, state["scroll"])
        for k, (cid, w20) in enumerate(state["charas"]):
            jvm.set(FX_CHARAS + [k, 0], cid)
            jvm.set(FX_CHARAS + [k, 20], w20)
        exp = _model_op(state, op, list(frame))
        err = False
        try:
            r = jvm.call(*EVENT_OP, [v - 256 if v > 127 else v for v in op], frame, args_out=True)
            jframe = r["args"][1]
        except J.OracleError:
            err, jframe = True, frame
        got = {"err": err, "fade": jvm.get(FX_FADE), "shake": jvm.get(FX_SHAKE), "enc": jvm.get(FX_ENC),
               "scroll": jvm.get(FX_SCROLL)[8:12], "frame": jframe, "tilt": jvm.get(TILT), "zoom": jvm.get(ZOOM),
               "fog": jvm.get(FOG_COLOUR)}
        if got["err"] or exp["err"]:                 # an exception: only that it happened
            got = {"err": got["err"]}
            exp = {"err": exp["err"]}
        st = {k: state[k] for k in ("tilt", "zoom", "fog", "fade", "shake", "enc", "scroll", "charas")}
        _keep("ops", {"state": st, "op": list(op), "frame": frame, "const": sparse}, got, exp)
        n += 1
        if got != exp:
            bad += 1
            if bad <= args.show:
                print(f"ops {op.hex(' ')}: " + ", ".join(f"{k} jar {got.get(k)} model {exp.get(k)}"
                                                         for k in got if got.get(k) != exp.get(k)))
    for k, c in enumerate(charas0):                  # put the charas back
        jvm.set(FX_CHARAS + [k], c)
    if jar_const is not None:
        _restore_const(jvm, jar_const)
    return n, bad


# ------------------------------------------------------------------ the field ---
MODE, MODE_NEXT = ["i", "n:I"], ["i", "p:I"]          # class_10.field_312 / field_314
MAP_CHANGE = ("i", "a", "(IIIIIIZZ)V")               # class_10.method_189
FIELD_UPDATE = ("i", "e", "()V")                     # class_10.method_180
FIELD_DRAW = ("i", "b", "(Lcom/nttdocomo/ui/Graphics;)V")   # class_10.method_197
EVENTS_N = (["i", "F:I"], ["i", "G:I"])              # class_10.field_378 / field_382
TIMER = ["i", "a:B"]                                 # class_10.field_277
CHARA_ACTIVE = 2048
PLAYER = ["i", "k:[I"]                               # class_10.field_330


def reach_field(jvm, ch):
    """Boot *ch* and let the title flow run into the field (mode 0x20000; the offline
    harness leaves an error box on screen, which the field code never reads)."""
    jvm.boot(_sp(ch), seed=1)
    for t, k in ((160, "select"), (40, "select"), (40, "select"), (60, "select"), (60, "select"),
                 (60, "select"), (40, None)):
        jvm.step(t)
        if k:
            jvm.press(k, 2)
    if jvm.get(MODE) != 0x20000:
        raise RuntimeError(f"{ch}: not in the field (mode {jvm.get(MODE):#x})")


def goto_map(jvm, mid, x=2, y=2, facing=0):
    """``method_189(1, map, -1, x, y, facing)`` and the frames of ``method_180`` it takes."""
    jvm.call(*MAP_CHANGE, 1, mid, -1, x, y, facing, False, False)
    for _ in range(3):
        jvm.call(*FIELD_UPDATE)


def quiet_field(jvm):
    """No active charas but the player, no timer: ``method_180`` then only runs the screen
    parts under test (the map's events and the layers / camera bookkeeping run, and draw no
    random numbers on a quiet map; the event counts cannot be cleared — the player's event
    lookups need them)."""
    jvm.set(TIMER, 0)
    charas = jvm.get(FX_CHARAS, depth=2)
    player = jvm.get(PLAYER, depth=1)
    for k, c in enumerate(charas):
        if c[18] & CHARA_ACTIVE and c != player:            # the player stays (the camera follows it)
            jvm.set(FX_CHARAS + [k, 18], c[18] & ~CHARA_ACTIVE)


def _triggers(jvm):
    n = jvm.get(FX_TRIG[1])
    return [list(t[:2]) for t in jvm.get(FX_TRIG[0], depth=2)[:n]]


def _set_triggers(jvm, trig):
    for k, t in enumerate(trig):
        jvm.set(FX_TRIG[0] + [k, 0], t[0])
        jvm.set(FX_TRIG[0] + [k, 1], t[1])
    jvm.set(FX_TRIG[1], len(trig))


def fx_state(g: random.Random):
    """Random fade / flash / shake state in the ranges the ops produce (plus edges)."""
    frames = g.choice((0, 1, 2, 8, 15, 30, g.randint(1, 60)))
    fade = [g.choice((0, 1, 2, 2, 2, 3)), 0, g.choice((0, 1, 0, 1, 2)), g.choice((0, 0, 1, 2, 3)),
            FS.s32(g.choice((0, 1, 2, 255, g.getrandbits(8))) << 24 | g.getrandbits(24)), 0, frames,
            g.getrandbits(32) - (1 << 31) | -16777216,
            g.choice((0, 0, 1, 2, 5, 9, -2, g.randint(0, 60)))]
    fade[1] = g.choice((fade[0], fade[0], 1, 2, 3))
    fade[5] = g.choice((0, 1, frames, frames - 1, frames // 2, g.randint(0, max(1, frames))))
    if g.random() < 0.2:
        fade = [0] * 9
    n = g.choice((0, 1, 4, 10, 30, g.randint(0, 255)))
    shake = [g.choice((0, 1, 2, -1, 1, 3, 255)), g.choice((0, 1, 2, 3)), g.choice((0, 2, 4, 6)),
             g.choice((0, 1, 7, g.randint(0, 1000))), g.choice((0, 1, n // 2, n, n + 1, g.randint(0, n + 2))),
             n, 0, 0, g.choice((0, 4, 8, 16, g.randint(0, 255))), g.choice((0, 4, 8, g.randint(0, 255))),
             g.choice((1, 4, 8, 16, 3, g.randint(1, 255))), g.choice((1, 4, 12, 3, g.randint(1, 255))), 0, 0, 0]
    if g.random() < 0.4:                             # a phase in any quarter of the period
        shake[3] = g.randint(0, 2 * max(shake[10], shake[11]))
    if g.random() < 0.1:                             # the sine wave at the table's fold points
        period, px = g.choice(((129, 33), (255, 129), (128, 32), (256, 64), (200, g.randrange(200))))
        shake[:2], shake[4], shake[5] = [1, 1], 0, n
        shake[8], shake[9] = g.randint(2, 255), g.randint(2, 255)
        shake[10] = shake[11] = period
        shake[3] = px - 1                            # the update steps the phase first
    elif g.random() < 0.15:                          # the triangle with odd amplitudes and periods
        shake[:2], shake[4], shake[5] = [1, 0], 0, n
        shake[8], shake[9] = g.randint(1, 255), g.randint(1, 255)
        shake[10], shake[11] = g.randint(5, 64), g.randint(5, 64)
        shake[3] = g.randint(0, 64)
    if g.random() < 0.03:
        shake[10] = 0                                    # period 0: / by zero
    trig = []                                # the frame's event pass consumes earlier ones
    return {"fade": fade, "shake": shake, "trig": trig, "seed": g.getrandbits(40)}


def _model_update(st):
    fx = FS.FieldFx(st["fade"], st["shake"], triggers=st["trig"], rng=FS.JavaRandom(st["seed"]))
    err = False
    try:
        FS.update_shake(fx)
        FS.update_fade(fx)
        FS.update_flash(fx)
    except FS.JavaArithmetic:
        err = True
    return {"err": err, "fade": fx.fade, "shake": fx.shake, "trig": fx.triggers, "draws": fx.rng.draws}


SINE_TABLE = ["j", "m:[I"]                           # class_20.field_871


def part_update(jvm, g, args):
    """The fade, flash and shake of ``method_180`` on random states (the game's Random seeded,
    its draws counted)."""
    if jvm.get(SINE_TABLE) != list(FS.SINE):
        print("update: the jar's sine table differs from field_screen.SINE")
        return 1, 1
    goto_map(jvm, args.map2d)
    quiet_field(jvm)
    n = bad = 0
    for _ in range(args.n):
        st = fx_state(g)
        jvm.set(FX_FADE, st["fade"])
        jvm.set(FX_SHAKE, st["shake"])
        _set_triggers(jvm, st["trig"])
        jvm.rng(seed=st["seed"], reset_count=True)
        exp = _model_update(st)
        err = False
        try:
            jvm.call(*FIELD_UPDATE)
        except J.OracleError as e:
            if "ArithmeticException" not in str(e):
                raise
            err = True
        got = {"err": err, "fade": jvm.get(FX_FADE), "shake": jvm.get(FX_SHAKE), "trig": _triggers(jvm),
               "draws": jvm.rng()["draws"]}
        if got["err"] or exp["err"]:
            got, exp = {"err": got["err"]}, {"err": exp["err"]}
        _keep("update", {"state": st}, got, exp)
        n += 1
        if got != exp:
            bad += 1
            if bad <= args.show:
                print("update: " + ", ".join(f"{k} jar {got.get(k)} model {exp.get(k)}"
                                             for k in got if got.get(k) != exp.get(k)) + f" (state {st})")
    return n, bad


# ------------------------------------------------------------------ draw ---
CONST = ["i", "a:[B"]                                # class_10.field_437 (field_constant)
CHIP_AT = ("i", "k", "(III)I")                       # class_10.method_354 (layer, x, y) -> chip
CHIP_RECORDS = ["i", "a:[[[I"]                       # class_10.field_339
HURT = (("i", "l", "()Z"), ("i", "e", "(II)Z"), ("i", "h", "()Z"), ("i", "i", "()Z"), ("i", "j", "()Z"))


def field_const(jvm) -> bytes:
    return bytes(v & 0xFF for v in jvm.get(CONST))


def jar_hurt(jvm) -> bool:
    """``method_421() && method_440(19, 0) && (method_417() && method_418() || method_419())``."""
    c = lambda m, *a: jvm.call(*m, *a)["ret"]                       # noqa: E731
    return bool(c(HURT[0]) and c(HURT[1], 19, 0) and (c(HURT[2]) and c(HURT[3]) or c(HURT[4])))


def draw_field(jvm):
    """``method_197`` into the target canvas: (queue, the direct calls)."""
    jvm.call(*Q_RESET)
    jvm.glog(on=True)
    try:
        jvm.call(*FIELD_DRAW, {"h": "tg"})
    finally:
        lst = jvm.glog(on=False)
    return queue_view(jvm), lst


def part_draw(jvm, g, args):
    """The fade / flash / tint fills ``method_197`` queues (kind 5; the timer and mini-map are
    off on the quiet map, the tile cells fill their buffers directly)."""
    goto_map(jvm, args.map2d)
    quiet_field(jvm)
    target_canvas(jvm)
    tag_images(jvm)
    const = field_const(jvm)
    jar_const, sparse = None, {}
    pick = lambda g, i: g.choice((1, 2, 4, 3, 0, g.getrandbits(8)))  # noqa: E731
    if _exporting("fills"):
        const, sparse, jar_const = _synthetic_const(jvm, g, (104,), pick)
    player = jvm.get(PLAYER, depth=1)
    cell = jvm.call(*CHIP_AT, player[2], player[3], player[4])["ret"]
    rec2 = CHIP_RECORDS + [cell >> 8, cell & 0xFF, 2]
    attr0, flags0 = jvm.get(rec2), player[18]
    n = bad = hurts = 0
    for _ in range(args.n):
        if jar_const is not None and _exporting("fills"):
            const, sparse = _resynth(jvm, g, jar_const, (104,), pick)
        st = fx_state(g)
        if g.random() < 0.3:
            st["trig"] = [[19, 0]]                   # a finished step: the tint's frame
        floor = g.random() < 0.5                     # the player on a damage floor
        jvm.set(rec2, attr0 | 16 if floor else attr0 & ~16)
        jvm.set(PLAYER + [18], flags0 | 64 if floor else flags0)
        jvm.set(FX_FADE, st["fade"])
        _set_triggers(jvm, st["trig"])
        hurt = jar_hurt(jvm)
        hurts += hurt
        fx = FS.FieldFx(st["fade"])
        q = DQ.DrawQueue()
        err = False
        try:
            FS.draw_tint(q, hurt)
            FS.draw_fade_flash(fx, q, const)
        except FS.JavaArithmetic:
            err = True
        exp = {"err": err, "fills": [e for e in q.view() if e[0] == 5]}
        jerr = False
        try:
            view, _lst = draw_field(jvm)
        except J.OracleError as e:
            if "ArithmeticException" not in str(e):
                raise
            jerr, view = True, []
        got = {"err": jerr, "fills": [e for e in view if e[0] == 5]}
        if got["err"] or exp["err"]:
            got, exp = {"err": got["err"]}, {"err": exp["err"]}
        _keep("fills", {"fade": st["fade"], "hurt": hurt, "const": sparse}, got, exp)
        n += 1
        if got != exp:
            bad += 1
            if bad <= args.show:
                print(f"draw: jar {got} model {exp} (fade {st['fade']}, hurt {hurt})")
    jvm.set(rec2, attr0)
    jvm.set(PLAYER + [18], flags0)
    if jar_const is not None:
        _restore_const(jvm, jar_const)
    print(f"draw: {hurts} cases with the damage tint")
    return n, bad


# ------------------------------------------------------------------ encounter ---
FIELD_SCENE = ("i", "a", "(Lcom/nttdocomo/ui/Graphics;)V")   # class_10.method_181


def enc_state(g: random.Random):
    kind = g.choice((0, 1, 1, 2, 2, 3))
    frames = g.choice((15, 15, 30, 1, 7, g.randint(1, 60)))
    return [kind, g.choice((0, 1, frames // 2, frames - 1, frames, g.randint(0, frames + 3))), frames,
            g.choice((0, 0, 0, 1, frames // 2, frames, g.randint(-3, frames))),
            g.choice((8, 15, 15, 1, 4, 5, 9, 12, 13, g.randrange(16))) & ~2, 0]


def part_encount(jvm, g, args):
    """``method_181`` in mode 0x40001 (the transition's frames; flag 2, the player's redraw,
    is checked with the charas)."""
    goto_map(jvm, args.map2d)
    quiet_field(jvm)
    target_canvas(jvm)
    present = tag_images(jvm)
    const = field_const(jvm)
    jar_const, sparse = None, {}
    pick = (lambda g, i: g.choice((8, 16, 32, 0, 1, 19, 36, g.randint(1, 64))) if i == 128      # noqa: E731
            else g.getrandbits(8) if i & 1 else g.choice((0, 0, 1, 255, 0xf0, g.getrandbits(8))))
    if _exporting("encount"):
        const, sparse, jar_const = _synthetic_const(jvm, g, range(120, 129), pick)
    mode0 = jvm.get(MODE)
    n = bad = 0
    for _ in range(args.n):
        if jar_const is not None and _exporting("encount"):
            const, sparse = _resynth(jvm, g, jar_const, range(120, 129), pick)
        enc = enc_state(g)
        seed = g.getrandbits(40)
        fx = FS.FieldFx(enc=enc, rng=FS.JavaRandom(seed))
        rec, q = DQ.Recorder(), DQ.DrawQueue()
        err = False
        try:
            FS.draw_encount(fx, rec, q, const, screen="target")
        except FS.JavaArithmetic:
            err = True
        exp = {"err": err, "list": rec.calls, "queue": q.view(), "draws": fx.rng.draws}
        jvm.set(FX_ENC, enc)
        jvm.set(MODE, 0x40001)
        jvm.set(MODE_NEXT, 0x40001)
        jvm.rng(seed=seed, reset_count=True)
        jvm.call(*Q_RESET)
        jvm.glog(on=True)
        jerr = False
        try:
            jvm.call(*FIELD_SCENE, {"h": "tg"})
        except J.OracleError as e:
            if "ArithmeticException" not in str(e):
                raise
            jerr = True
        finally:
            lst = jvm.glog(on=False)
            jvm.set(MODE, mode0)
            jvm.set(MODE_NEXT, mode0)
        got = {"err": jerr, "list": lst, "queue": queue_view(jvm), "draws": jvm.rng()["draws"]}
        if got["err"] or exp["err"]:
            got, exp = {"err": got["err"]}, {"err": exp["err"]}
        jvm.set(FX_ENC, enc)                         # then the update of mode 0x40001
        jvm.set(MODE, 0x40001)
        jvm.set(MODE_NEXT, 0x40001)
        try:
            jvm.call(*FIELD_UPDATE)
            got["tick"] = [jvm.get(FX_ENC + [1]), jvm.get(MODE_NEXT)]
        finally:
            jvm.set(MODE, mode0)
            jvm.set(MODE_NEXT, mode0)
        fx = FS.FieldFx(enc=enc)
        more = FS.encount_tick(fx)
        exp["tick"] = [fx.enc[1], 0x40001 if more else 0x40002]
        _keep("encount", {"enc": enc, "seed": seed, "const": sparse}, got, exp)
        n += 1
        if got != exp:
            bad += 1
            if bad <= args.show:
                for k in got:
                    if got[k] != exp.get(k):
                        a, b = got[k], exp.get(k)
                        if isinstance(a, list) and isinstance(b, list):
                            i = next((j for j in range(min(len(a), len(b))) if a[j] != b[j]), min(len(a), len(b)))
                            print(f"encount {enc} {k} at {i}: jar {a[i:i + 2]} model {b[i:i + 2]} (len {len(a)}/{len(b)})")
                        else:
                            print(f"encount {enc} {k}: jar {a} model {b}")
    if jar_const is not None:
        _restore_const(jvm, jar_const)
    return n, bad


# ------------------------------------------------------------------ far ---
#: class_18 fields: decompile number -> jar "name:desc"
PIC_OBF = {821: "a:I", 822: "a:[Lcom/nttdocomo/ui/PalettedImage;", 823: "a:[I", 824: "b:[I", 825: "b:I",
           826: "x:I", 827: "c:I", 828: "b:Z", 829: "a:Z", 830: "d:I", 831: "e:I", 832: "f:I", 833: "g:I",
           834: "y:I", 835: "z:I", 836: "A:I", 837: "B:I", 838: "C:I", 839: "D:I", 840: "E:I", 841: "F:I",
           842: "G:I", 843: "H:I", 844: "I:I", 845: "h:I", 846: "J:I", 847: "K:I", 848: "L:I", 849: "M:I",
           850: "i:I", 851: "j:I", 852: "k:I", 853: "l:I", 854: "m:I", 855: "n:I", 856: "o:I", 857: "p:I",
           858: "N:I", 859: "q:I", 860: "r:I", 861: "s:I", 862: "t:I", 863: "u:I", 864: "v:I", 865: "w:I",
           866: "a:[B", 867: "O:I", 868: "P:I", 869: "Q:I"}
FAR_PICS = ["i", "d:[La;"]                           # class_10.field_340
FAR_WORDS = ["i", "n:[I"]                            # class_10.field_341
MAP_FLAGS = ["i", "C:I"]                             # class_10.field_356 (map header flags)
MAP_CLEAR = ["i", "B:I"]                             # class_10.field_355 (background colour)
MAP_SIZE = (["i", "y:I"], ["i", "z:I"])               # class_10.field_352 / field_353
FAR_DRAW = ("i", "c", "(Lcom/nttdocomo/ui/Graphics;)V")    # class_10.method_378
PIC_STATE = (850, 851, 856, 857, 858, 859, 860, 861, 862, 865)


def jar_picture(jvm, path, data=None):
    v = jvm.get(path, depth=1 if data is not None else 2)
    f = {num: v.get(k) for num, k in PIC_OBF.items() if num not in (822, 866)}
    f[866] = data if data is not None else v.get(PIC_OBF[866])
    for num in (823, 824):
        if isinstance(f[num], str):                  # depth-limited summary
            f[num] = jvm.get(path + [PIC_OBF[num]], depth=1)
    for num in (828, 829):
        f[num] = bool(f[num]) if not isinstance(f[num], str) else f[num] == "True"
    return DP.picture_of(f)


def set_picture(jvm, path, p, nums=PIC_STATE):
    fields = DP.picture_fields(p)
    jvm.fill(path, {PIC_OBF[n]: fields[n] for n in nums})


def picture_state(p):
    f = DP.picture_fields(p)
    return [f[n] for n in PIC_STATE]


def _far_case(g, far0, pics):
    far = list(far0)
    for k in (0, 1):
        far[k] = g.choice((0, far0[k], g.randint(-5000, 5000), g.getrandbits(32) - (1 << 31)))
    for k in (7, 8, 10, 11):
        far[k] = g.choice((0, far0[k], g.randint(-3000, 3000), g.randint(-10 ** 6, 10 ** 6)))
    states = []
    for p in pics:
        if p is None:
            states.append(None)
            continue
        st = picture_state(p)
        st[3] = g.choice((0, p.frame, 1, 2))                       # frame
        st[4] = g.choice((-1, -1, 0, 1))                           # forced
        st[5] = g.choice((0, 0, 7, 16, 33, g.randrange(64)))       # counter
        st[7] = g.choice((16, 16, 8, 32))                          # speed
        st[8] = g.choice((255, 255, 128, 0, 1))                    # alpha
        st[9] = g.choice((0, 0, 0, 1, 2, 4, 8, 6, 32))             # flags
        states.append(st)
    return far, states


def part_far(jvm, g, args):
    """``method_378`` on the chapter's maps with a far background (2D and world map) and
    without one (the clear-colour fill), then the far part of ``method_180`` (accumulator,
    layer offsets, the pictures' ticks)."""
    target_canvas(jvm)
    n = bad = skipped = 0
    for mid in (args.map_far, args.map3d, args.map2d):
        goto_map(jvm, mid)
        quiet_field(jvm)
        present = tag_images(jvm)
        exists = lambda slot: f"slot{slot}" in present                      # noqa: E731
        const = field_const(jvm)
        data = jvm.get(FAR_PICS + [0, PIC_OBF[866]], depth=1)
        flags = jvm.get(MAP_FLAGS)
        cells = (jvm.get(MAP_SIZE[0]), jvm.get(MAP_SIZE[1]))
        far0 = jvm.get(FAR_WORDS)
        pics0 = [jar_picture(jvm, FAR_PICS + [k], data) for k in range(3)]
        nl = pics0[0].n_anims
        for _ in range(args.n // 3):
            far, states = _far_case(g, far0, pics0)
            on = bool(flags & 0x100000) if g.random() < 0.85 else not flags & 0x100000
            jvm.set(MAP_FLAGS, flags | 0x100000 if on else flags & ~0x100000)
            jvm.set(FAR_WORDS, far)
            pics = []
            for k, st in enumerate(states):
                p = jar_picture(jvm, FAR_PICS + [k], data)
                for num, v in zip(PIC_STATE, st):
                    DP.picture_fields(p)
                    setattr(p, DP.PICTURE_FIELDS[num], v)
                set_picture(jvm, FAR_PICS + [k], p)
                pics.append(p)
            # the draw
            rec = DQ.Recorder()
            err = None
            try:
                DP.draw_far(far, pics, const, on, jvm.get(MAP_CLEAR), rec, "target", exists)
            except (IndexError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            exp = {"err": err is not None, "list": rec.calls, "pics": [picture_state(p) for p in pics[:nl]]}
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*FAR_DRAW, {"h": "tg"})
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            got = {"err": jerr, "list": lst,
                   "pics": [picture_state(jar_picture(jvm, FAR_PICS + [k], data)) for k in range(nl)]}
            n += 1
            bad += _report("far draw", got, exp, args, f"map {mid} far {far} on {on}")
            # the update (camera step: field_345[4] / [6] become the old [0] / [2])
            scroll = jvm.get(FX_SCROLL)
            old = [g.choice((scroll[0], scroll[0] - 1, scroll[0] + 3, g.randint(-200, 2000), -5)),
                   g.choice((scroll[2], scroll[2] + 2, g.randint(-200, 2000), -7))]
            jvm.set(FX_SCROLL + [0], old[0])
            jvm.set(FX_SCROLL + [2], old[1])
            jvm.set(FAR_WORDS, far)
            jerr = False
            try:
                jvm.call(*FIELD_UPDATE)
            except J.OracleError:
                jerr = True
            if (jvm.get(MODE), jvm.get(MODE_NEXT)) != (0x20000, 0x20000):   # an event moved the field on
                skipped += 1
                goto_map(jvm, mid)
                quiet_field(jvm)
                present.clear()
                present.update(tag_images(jvm))
                data = jvm.get(FAR_PICS + [0, PIC_OBF[866]], depth=1)
                continue
            sc = jvm.get(FX_SCROLL)
            pics = [jar_picture(jvm, FAR_PICS + [k], data) for k in range(3)]
            for p, st in zip(pics, states):
                if st is not None:
                    for num, v in zip(PIC_STATE, st):
                        setattr(p, DP.PICTURE_FIELDS[num], v)
            mfar = list(far)
            err = None
            try:
                DP.update_far(mfar, pics, const, cells, sc[:4] + old + sc[6:])
            except (IndexError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            exp = {"err": err is not None, "far": mfar, "pics": [picture_state(p)[2:] for p in pics[:nl]]}
            got = {"err": jerr, "far": jvm.get(FAR_WORDS),        # (x / y: wherever the draw left them)
                   "pics": [picture_state(jar_picture(jvm, FAR_PICS + [k], data))[2:] for k in range(nl)]}
            n += 1
            bad += _report("far update", got, exp, args, f"map {mid} far {far} old {old}")
        jvm.set(MAP_FLAGS, flags)
    if skipped:
        print(f"far: {skipped} updates skipped (the frame changed the field mode)")
    return n, bad


def _report(label, got, exp, args, ctx):
    if got.get("err") or exp.get("err"):
        got, exp = {"err": got.get("err")}, {"err": exp.get("err")}
    if got == exp:
        return 0
    _report.count = getattr(_report, "count", 0) + 1
    if _report.count <= args.show:
        for k in got:
            if got[k] != exp.get(k):
                a, b = got[k], exp.get(k)
                if isinstance(a, list) and isinstance(b, list):
                    i = next((j for j in range(min(len(a), len(b))) if a[j] != b[j]), min(len(a), len(b)))
                    print(f"{label}: {k} at {i}: jar {a[i:i + 2]} model {b[i:i + 2]} (len {len(a)}/{len(b)}) [{ctx}]")
                else:
                    print(f"{label}: {k}: jar {a} model {b} [{ctx}]")
    return 1


# ------------------------------------------------------------------ layers ---
CELLS = ["i", "a:[[S"]                               # class_10.field_346
DIRTY = ["i", "s:[I"]                                # class_10.field_349
REFRESH = ["i", "w:I"]                               # class_10.field_348
FRAME_N = ["i", "u:I"]                               # class_10.field_319
OUTSIDE = ["i", "A:I"]                               # class_10.field_354
SHEETS = ["i", "l:[[I"]                              # class_10.field_336
CAMERA = ["i", "v:I"]                                # class_10.field_332
LAYERS_DRAW = ("i", "D", "()V")                      # class_10.method_364


def layer_world(jvm, present):
    cells = jvm.get(CELLS, depth=2)
    return FL.LayerWorld(jvm.get(MAP_SIZE[0]), jvm.get(MAP_SIZE[1]), jvm.get(MAP_FLAGS), cells,
                         jvm.get(CHIP_RECORDS, depth=4), jvm.get(OUTSIDE), jvm.get(MAP_CLEAR),
                         field_const(jvm), jvm.get(FRAME_N),
                         [k for k, sh in enumerate(jvm.get(SHEETS, depth=2)) if sh[0] != -1],
                         lambda slot: f"slot{slot}" in present)


def _scroll_case(g, sc0, wd):
    sc = list(sc0)
    pw, ph = wd.w << 4, wd.h << 4
    for L in (0, 1):
        if g.random() < 0.3:
            sc[L + 8] = g.choice((0, 1 << 12, -(1 << 12), 0x1800, g.randint(-40000, 40000)))
            sc[L + 10] = g.choice((0, 1 << 12, -(2 << 12), g.randint(-40000, 40000)))
        sc[L + 12] = g.choice((sc[L + 12], 0, g.randint(0, max(1, pw << 12) - 1)))
        sc[L + 14] = g.choice((sc[L + 14], 0, g.randint(0, max(1, ph << 12) - 1)))
        sc[L + 20] = g.choice((sc[L + 20], sc[L + 20] + g.choice((1, -1, 16, -16, 17, -33, 300, -260)),
                               g.randint(-300, pw + 300)))
        sc[L + 22] = g.choice((sc[L + 22], sc[L + 22] + g.choice((1, -2, 16, -16, 31, -48, 400)),
                               g.randint(-300, ph + 300)))
    return sc


def part_layers(jvm, g, args):
    """The scroll (``method_348``) and dirty cells of ``method_180`` on the chapter's 2D maps,
    then ``method_364`` on random dirty cells, scrolls and flags."""
    n = bad = skipped = 0
    for mid in [args.map2d] + [m for m in (101, 102, 103, 104, 105, 106) if m != args.map2d]:
        goto_map(jvm, mid)
        quiet_field(jvm)
        present = tag_images(jvm)
        flags0 = jvm.get(MAP_FLAGS)
        per = max(1, args.n // 16)
        for _ in range(per):
            # -- the update --
            sc0 = jvm.get(FX_SCROLL)
            wd = layer_world(jvm, present)
            sc = _scroll_case(g, sc0, wd)
            refresh = g.choice((0, 0, 0, 1, 2))
            frame = g.choice((wd.frame, 0, 1, 7, 12, g.randint(0, 5000)))
            shake = [-1, 0, g.choice((0, 1, 1, 2, 3)), 0, 0, 0, g.randint(-8, 8), g.randint(-8, 8)] + [0] * 7
            jvm.set(FX_SCROLL, sc)
            jvm.set(REFRESH, refresh)
            jvm.set(FRAME_N, frame)
            jvm.set(FX_SHAKE, shake)
            cam = jvm.get(FX_CHARAS + [jvm.get(CAMERA)], depth=1)
            wd.frame = frame
            msc = list(sc)
            dirty = [-1] * 672
            err = None
            try:
                FL.update_scroll(wd, msc, cam, shake)
                if not jvm.get(["i", "j:I"]) == 1:                  # 2D (field_303)
                    FL.update_dirty(wd, msc, dirty, refresh)
            except (IndexError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            jerr = False
            try:
                jvm.call(*FIELD_UPDATE)
            except J.OracleError:
                jerr = True
            if (jvm.get(MODE), jvm.get(MODE_NEXT)) != (0x20000, 0x20000):
                skipped += 1
                goto_map(jvm, mid)
                quiet_field(jvm)
                present = tag_images(jvm)
                continue
            got = {"err": jerr, "scroll": jvm.get(FX_SCROLL), "dirty": jvm.get(DIRTY)}
            exp = {"err": err is not None, "scroll": msc, "dirty": dirty}
            n += 1
            bad += _report("layers update", got, exp, args, f"map {mid} refresh {refresh} frame {frame}")
            # -- the draw --
            wd = layer_world(jvm, present)
            flags = flags0 ^ g.choice((0, 0, 0, 4, 1, 2, 3))
            jvm.set(MAP_FLAGS, flags)
            wd.flags = flags
            sc = jvm.get(FX_SCROLL)
            for L in (0, 1):
                sc[L + 20] = g.choice((sc[L + 20], g.randint(-500, 2000)))
                sc[L + 22] = g.choice((sc[L + 22], g.randint(-500, 2000)))
            jvm.set(FX_SCROLL, sc)
            chips = [c for c in (wd.cells[0] or []) + (wd.cells[1] or [])][:400] or [0]
            dirty = [g.choice((-1, -1, -1, -2, g.choice(chips) & 0xFFFF, g.randrange(512),
                               g.choice((-1, 0x100 + g.randrange(256), g.randrange(256))))) for _ in range(672)]
            if g.random() < 0.05:
                dirty[g.randrange(672)] = g.choice((512 + g.randrange(256), -3))
            jvm.set(DIRTY, dirty)
            refresh = g.choice((0, 1, 3))
            jvm.set(REFRESH, refresh)
            rec, q = DQ.Recorder(), DQ.DrawQueue()
            err = None
            r2 = refresh
            try:
                r2 = FL.draw_layers(wd, sc, dirty, refresh, rec, q)
            except (IndexError, FS.JavaNull) as e:
                err = type(e).__name__
            jvm.call(*Q_RESET)
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*LAYERS_DRAW)
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            got = {"err": jerr, "list": lst, "queue": queue_view(jvm), "refresh": jvm.get(REFRESH)}
            exp = {"err": err is not None, "list": rec.calls, "queue": q.view(), "refresh": r2}
            n += 1
            bad += _report("layers draw", got, exp, args, f"map {mid} flags {flags:#x}")
            jvm.set(MAP_FLAGS, flags0)
            jvm.set(DIRTY, [-1] * 672)
    if skipped:
        print(f"layers: {skipped} updates skipped (the frame changed the field mode)")
    return n, bad


# ------------------------------------------------------------------ charas ---
ATTR_PLANES = ["i", "a:[[B"]                         # class_10.field_347
PICS = ["i", "b:[La;"]                               # class_10.field_328
SHADOWS = ["i", "c:[La;"]                            # class_10.field_333
CHARAS_DRAW = ("i", "E", "()V")                      # class_10.method_371


class _Pic:
    def __init__(self, name):
        self.name, self.x, self.y, self.alpha, self.prio = name, 0, 0, 255, 0


def sprite_names(jvm):
    hs = jvm.ihash([PICS + [k] for k in range(32)] + [SHADOWS + [k] for k in range(32)])
    out = {}
    for k in range(32):
        if hs[32 + k] is not None:
            out[hs[32 + k]] = f"shadow{k}"
        if hs[k] is not None:
            out[hs[k]] = f"chara{k}"
    return out


def _special_cells(wd, planes):
    """Cells whose attribute wades (256), lifts the priority (128) or hides (64)."""
    out = []
    for L in (0, 1):
        for y in range(wd.h):
            for x in range(wd.w):
                try:
                    a = FC.attribute(wd, planes, L, x, y)
                except Exception:                        # noqa: BLE001
                    continue
                if a & (256 | 128 | 64):
                    out.append((L, x, y))
    return out


def _chara_case(g, c0, wd, sc, special=()):
    c = list(c0)
    pw, ph = wd.w << 4, wd.h << 4
    c[2] = g.choice((c[2], c[2], 0, 1))
    c[3] = g.choice((c[3], g.randrange(max(1, wd.w)), -1, wd.w))
    c[4] = g.choice((c[4], g.randrange(max(1, wd.h)), -1, wd.h))
    if special and g.random() < 0.4:
        c[2], c[3], c[4] = g.choice(special)
    c[21] = g.choice((c[21], sc[0] + g.randint(-40, 280), g.randint(-100, pw + 100)))
    c[22] = g.choice((c[22], sc[2] + g.randint(-60, 380), g.randint(-100, ph + 100)))
    c[13] = g.choice((0, 0, g.randint(-8, 8)))
    c[14] = g.choice((0, 0, -4, -12, g.randint(-20, 4)))
    c[5] = g.choice((0, 0, 3, 8, g.randint(0, 20)))
    c[27] = g.choice((c[27], 10, 5, 0, g.randint(0, 12)))
    c[10] = g.choice((c[10], 0, 1, 2))
    c[18] = g.choice((c[18], c[18] | 3072, c[18] & ~1024, c[18] ^ 8, c[18] | 3072 | 8))
    return c


def part_charas(jvm, g, args):
    """``method_371`` (order, cull, alpha, shadow, priority, wading) on the chapter's 2D maps
    with their charas moved, lifted, faded and shaken at random."""
    import collections
    stats = collections.Counter()
    n = bad = 0
    for mid in [args.map2d] + [m for m in (101, 102, 103, 105, 106) if m != args.map2d]:
        goto_map(jvm, mid)
        quiet_field(jvm)
        present = tag_images(jvm)
        names = sprite_names(jvm)
        flags0 = jvm.get(MAP_FLAGS)
        charas0 = jvm.get(FX_CHARAS, depth=2)
        sc0 = jvm.get(FX_SCROLL)
        special = None
        for _ in range(max(1, args.n // 7)):
            wd = layer_world(jvm, present)
            flags = flags0 ^ g.choice((0, 0, 4, 0x10000, 0x20000, 0x1000000, 0x4000000))
            wd.flags = flags
            jvm.set(MAP_FLAGS, flags)
            sc = list(sc0)
            for L in (0, 1):
                sc[L] = g.choice((sc0[L], g.randint(-50, (wd.w << 4) + 50)))
                sc[L + 2] = g.choice((sc0[L + 2], g.randint(-50, (wd.h << 4) + 50)))
                sc[L + 20] = g.choice((sc0[L + 20], g.randint(-300, 2000)))
                sc[L + 22] = g.choice((sc0[L + 22], g.randint(-300, 2000)))
            jvm.set(FX_SCROLL, sc)
            shake = [-1, 0, g.choice((0, 0, 2, 4, 6)), 0, 0, 0, g.randint(-6, 6), g.randint(-6, 6), 0, 0, 0, 0, 0,
                     g.getrandbits(32) - (1 << 31), 0]
            jvm.set(FX_SHAKE, shake)
            planes = jvm.get(ATTR_PLANES, depth=2)
            if special is None:
                special = _special_cells(wd, planes)
            charas = [_chara_case(g, c, wd, sc, special) if g.random() < 0.7 else list(c) for c in charas0]
            for k, c in enumerate(charas):
                if c != charas0[k]:
                    jvm.set(FX_CHARAS + [k], c)
            const = wd.const
            pics = {k: _Pic(f"chara{k}") for k in range(32)}
            shadows = {k: _Pic(f"shadow{k}") for k in range(32)}
            q = DQ.DrawQueue()
            err = None
            try:
                FC.draw_charas(charas, wd, planes, sc, shake, const, q, pics.__getitem__, shadows.__getitem__)
            except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            jvm.call(*Q_RESET)
            jerr = False
            try:
                jvm.call(*CHARAS_DRAW)
            except J.OracleError:
                jerr = True
            got = {"err": jerr, "queue": queue_view(jvm, names)}
            exp = {"err": err is not None, "queue": q.view()}
            for e in exp["queue"]:
                stats["wading"] += e[0] == 1
                stats["prio4"] += e[0] == 10 and e[1] == 4
                stats["shadows"] += e[0] == 10 and str(e[2]).startswith("shadow")
                stats["sprites"] += e[0] == 10
            stats["errors"] += exp["err"]
            n += 1
            bad += _report("charas", got, exp, args, f"map {mid} flags {flags:#x}")
            for k, c in enumerate(charas0):
                jvm.set(FX_CHARAS + [k], c)
        jvm.set(MAP_FLAGS, flags0)
        jvm.set(FX_SCROLL, sc0)
    print("charas:", dict(stats))
    return n, bad


# ------------------------------------------------------------------ world ---
TILT, ZOOM = ["i", "S:[I"], ["i", "T:[I"]            # class_10.field_421 / field_422
CAM_HEIGHT = ["i", "H:I"]                            # class_10.field_411
FOG_COLOUR = ["i", "J:I"]                            # class_10.field_419
GROUND_TEX = ["i", "a:[Lcom/nttdocomo/ui/graphics3d/Texture;"]   # class_10.field_392
CAMERA_3D = ("i", "c", "(Lcom/nttdocomo/ui/graphics3d/Graphics3D;)V")   # class_10.method_509
CHARAS_3D = ("i", "b", "(Lcom/nttdocomo/ui/graphics3d/Graphics3D;)V")   # class_10.method_372
CHARA_TEX = ["i", "b:[Lcom/nttdocomo/ui/graphics3d/Texture;"]   # class_10.field_393
SHADOW_TEX = ["i", "a:Lcom/nttdocomo/ui/graphics3d/Texture;"]   # class_10.field_394
BOARD_PRIMS = ["i", "b:[Lcom/nttdocomo/ui/graphics3d/Primitive;"]   # class_10.field_399
SHADOW_PRIMS = ["i", "c:[Lcom/nttdocomo/ui/graphics3d/Primitive;"]  # class_10.field_400
SHADOW_PIC = ["i", "a:La;"]                                         # class_10.field_334
GROUND = ("i", "a", "(Lcom/nttdocomo/ui/graphics3d/Graphics3D;)V")      # class_10.method_365


def tag_textures(jvm):
    names = {}
    for k, t in enumerate(jvm.get(GROUND_TEX, depth=1)):
        if t is not None:
            jvm.set(GROUND_TEX + [k, "tag"], f"tex{k}")
            names[k] = f"tex{k}"
    return names


def tag_chara_textures(jvm):
    names = {}
    for k, t in enumerate(jvm.get(CHARA_TEX, depth=1)):
        if t is not None:
            jvm.set(CHARA_TEX + [k, "tag"], f"chtex{k}")
            names[k] = f"chtex{k}"
    shadow = None
    if jvm.get(SHADOW_TEX, depth=0) is not None:
        jvm.set(SHADOW_TEX + ["tag"], "shadowtex")
        shadow = "shadowtex"
    return names, shadow


def _prim_arrays(jvm, path):
    return {"blend": 0, "transparency": WM.fbits(1.0), "perspective": False, "type": 4, "param": 12304,
            "count": 1, "texture": None, "v": jvm.get(path + ["vertices"], depth=1),
            "t": jvm.get(path + ["texcoords"], depth=1)}


def part_world(jvm, g, args):
    """``method_509`` (camera, fog) and ``method_365`` (the ground) on the chapter's 3D maps
    with random tilt, zoom, camera height, fog colour and scroll."""
    import collections
    stats = collections.Counter()
    target_canvas(jvm)
    n = bad = 0
    for mid in (args.map3d, args.map_far, 3, 10, 301):
        goto_map(jvm, mid)
        quiet_field(jvm)
        present = tag_images(jvm)
        tex = tag_textures(jvm)
        sc0 = jvm.get(FX_SCROLL)
        flags0 = jvm.get(MAP_FLAGS)
        for _ in range(max(1, args.n // 5)):
            wd = layer_world(jvm, present)
            const = wd.const
            tilt = [g.choice((40, 40, 0, 90, 45, 30, g.randint(0, 90), g.randint(-30, 120))), 0, 0, 0, 0]
            zoom = [g.choice((3072, 3072, 2048, 4096, 6144, g.randint(1024, 8192))), 0, 0, 0, 0]
            height = g.choice((0, 0, 8, 16, -8, g.randint(-40, 60)))
            fog = g.getrandbits(32) - (1 << 31)
            sc = list(sc0)
            for L in (0, 1):
                sc[L + 20] = g.choice((sc0[L + 20], sc0[L + 20] + g.randint(-40, 40), g.randint(-200, (wd.w << 4) + 200)))
                sc[L + 22] = g.choice((sc0[L + 22], sc0[L + 22] + g.randint(-40, 40), g.randint(-200, (wd.h << 4) + 200)))
            flags = flags0 ^ g.choice((0, 0, 0, 0, 0, 0, 2, 0x1000000, 0x4000000))
            wd.flags = flags
            jvm.set(MAP_FLAGS, flags)
            jvm.set(TILT, tilt)
            jvm.set(ZOOM, zoom)
            jvm.set(CAM_HEIGHT, height)
            jvm.set(FOG_COLOUR, fog)
            jvm.set(FX_SCROLL, sc)
            w = WM.World3D(tilt, zoom, height, fog, const)
            log = []
            err = None
            try:
                WM.camera(w, log, "target")
                WM.ground(w, wd, sc, log, "target", tex.get)
            except (IndexError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*CAMERA_3D, {"h": "tg"})
                jvm.call(*GROUND, {"h": "tg"})
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            got = {"err": jerr, "list": lst}
            exp = {"err": err is not None, "list": log}
            stats["errors"] += exp["err"]
            stats[f"err:{err}"] += err is not None
            stats["quads"] += sum(sum(1 for k in range(0, 1536, 12) if any(e[2]["v"][k:k + 12]))
                                  for e in log if e[1] == "renderObject3D")
            n += 1
            bad += _report("world", got, exp, args, f"map {mid} tilt {tilt[0]} zoom {zoom[0]} h {height}")
        jvm.set(MAP_FLAGS, flags0)
        jvm.set(FX_SCROLL, sc0)
    print("world:", dict(stats))
    return n, bad


def _pictures(jvm, path, n):
    """Model pictures of the class_18 array at *path* (their animation data fetched once per
    distinct array)."""
    datas, out = {}, {}
    hs = jvm.ihash([path + [k, PIC_OBF[866]] for k in range(n)])
    for k in range(n):
        if hs[k] is None:
            out[k] = None if jvm.get(path + [k], depth=0) is None else jar_picture(jvm, path + [k], None)
            continue
        if hs[k] not in datas:
            datas[hs[k]] = jvm.get(path + [k, PIC_OBF[866]], depth=1)
        out[k] = jar_picture(jvm, path + [k], datas[hs[k]])
    return out


def part_boards(jvm, g, args):
    """``method_372`` (the billboard charas: view cone, order, shadow, wading copy, distance
    fade) on the chapter's 3D maps, after ``method_509`` set the camera."""
    import collections
    stats = collections.Counter()
    target_canvas(jvm)
    n = bad = 0
    for mid in (args.map3d, args.map_far, 3, 10, 301):
        goto_map(jvm, mid)
        quiet_field(jvm)
        present = tag_images(jvm)
        tex, shadow_tex = tag_chara_textures(jvm)
        charas0 = jvm.get(FX_CHARAS, depth=2)
        sc0 = jvm.get(FX_SCROLL)
        planes = jvm.get(ATTR_PLANES, depth=2)
        special = None
        for _ in range(max(1, args.n // 5)):
            wd = layer_world(jvm, present)
            wd.planes = planes
            if special is None:
                special = _special_cells(wd, planes)
            const = wd.const
            tilt = [g.choice((40, 40, 0, 90, 45, g.randint(0, 90))), 0, 0, 0, 0]
            zoom = [g.choice((3072, 3072, 2048, 4096, g.randint(1500, 8192))), 0, 0, 0, 0]
            height = g.choice((0, 0, 8, -8, g.randint(-30, 40)))
            jvm.set(TILT, tilt)
            jvm.set(ZOOM, zoom)
            jvm.set(CAM_HEIGHT, height)
            shake = [-1, 0, g.choice((0, 0, 2)), 0, 0, 0, g.randint(-4, 4), g.randint(-4, 4)] + [0] * 7
            jvm.set(FX_SHAKE, shake)
            camk = jvm.get(CAMERA)
            charas = []
            for k, c0 in enumerate(charas0):
                c = list(c0)
                if g.random() < 0.7 and k != camk:
                    c = _chara_case(g, c0, wd, sc0, special)
                    c[18] = g.choice((c[18], c[18] | 32, c[18] & ~32)) 
                charas.append(c)
                if c != c0:
                    jvm.set(FX_CHARAS + [k], c)
            pics = _pictures(jvm, PICS, 32)
            shadow_pic = jar_picture(jvm, SHADOW_PIC, jvm.get(SHADOW_PIC + [PIC_OBF[866]], depth=1)) \
                if jvm.get(SHADOW_PIC, depth=0) is not None else None
            prims = {k: _prim_arrays(jvm, BOARD_PRIMS + [k]) for k in range(32)}
            sprims = {k: _prim_arrays(jvm, SHADOW_PRIMS + [k]) for k in range(32)}
            w = WM.World3D(tilt, zoom, height, jvm.get(FOG_COLOUR), const)
            log = []
            err = None
            try:
                WM.camera(w, [], "target")
                WM.draw_charas_3d(w, wd, sc0, shake, charas, charas[camk], log, "target",
                                  pictures=pics.__getitem__, prims=prims.__getitem__,
                                  shadow_prims=sprims.__getitem__, textures=tex.get, shadow_pic=shadow_pic,
                                  shadow_tex=shadow_tex)
            except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            jvm.call(*CAMERA_3D, {"h": "tg"})
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*CHARAS_3D, {"h": "tg"})
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            got = {"err": jerr, "list": lst}
            exp = {"err": err is not None, "list": log}
            stats["boards"] += sum(1 for e in log if e[1] == "renderObject3D")
            stats["shadows"] += sum(1 for e in log if e[1] == "renderObject3D" and e[2]["texture"] == "shadowtex")
            stats["faded"] += sum(1 for e in log if e[1] == "renderObject3D" and e[2]["blend"] == 32)
            stats["errors"] += err is not None
            n += 1
            bad += _report("boards", got, exp, args, f"map {mid} tilt {tilt[0]} zoom {zoom[0]}")
            for k, c in enumerate(charas0):
                if charas[k] != c:
                    jvm.set(FX_CHARAS + [k], c)
    print("boards:", dict(stats))
    return n, bad


MINI_VIEW = ["i", "U:[I"]                            # class_10.field_424


def _anim_state(g, base):
    n = g.choice((0, 1, 2, 15, 30, g.randint(1, 60)))
    t = g.choice((0, 0, 1, n - 1, n, n + 1, g.randint(0, n + 2)))
    a, b = g.choice((base, g.randint(-200, 9000))), g.choice((base, g.randint(-200, 9000)))
    return [g.choice((a, g.randint(-200, 9000))), a, b, t, n]


def part_update3d(jvm, g, args):
    """The 3D part of ``method_180``: the tilt / zoom animations, the camera height, the
    mini-map window."""
    n = bad = skipped = 0
    for mid in (args.map3d, args.map_far):           # (maps 3, 10 and 301 start an event on the first update)
        goto_map(jvm, mid)
        quiet_field(jvm)
        flags0 = jvm.get(MAP_FLAGS)
        for _ in range(max(1, args.n // 2)):
            tilt, zoom = _anim_state(g, 40), _anim_state(g, 3072)
            flags = flags0 ^ g.choice((0, 0, 0x1000000, 0x4000000))
            jvm.set(MAP_FLAGS, flags)
            jvm.set(TILT, tilt)
            jvm.set(ZOOM, zoom)
            _set_triggers(jvm, [])
            wd = layer_world(jvm, set())
            cam = jvm.get(FX_CHARAS + [jvm.get(CAMERA)], depth=1)
            w = WM.World3D(tilt, zoom, 0, 0, wd.const)
            view = list(jvm.get(MINI_VIEW))
            trig = []
            err = None
            try:
                WM.update_3d(w, wd, cam, view, lambda k, a: trig.append([k, a]))
            except FS.JavaArithmetic as e:
                err = type(e).__name__
            jerr = False
            try:
                jvm.call(*FIELD_UPDATE)
            except J.OracleError:
                jerr = True
            if (jvm.get(MODE), jvm.get(MODE_NEXT)) != (0x20000, 0x20000):
                skipped += 1
                goto_map(jvm, mid)
                quiet_field(jvm)
                continue
            got = {"err": jerr, "tilt": jvm.get(TILT), "zoom": jvm.get(ZOOM), "height": jvm.get(CAM_HEIGHT),
                   "view": jvm.get(MINI_VIEW), "trig": [t for t in _triggers(jvm) if t[0] in (24, 33)]}
            exp = {"err": err is not None, "tilt": w.tilt, "zoom": w.zoom, "height": w.height, "view": view,
                   "trig": trig}
            n += 1
            bad += _report("update3d", got, exp, args, f"map {mid} tilt {tilt} zoom {zoom}")
        jvm.set(MAP_FLAGS, flags0)
    if skipped:
        print(f"update3d: {skipped} skipped (the frame changed the field mode)")
    return n, bad


# ------------------------------------------------------------------ palette ---
PAL_ST = ["r", "a:[I"]                               # class_2.field_26
PAL_ARR = {"base": ["r", "a:[[B"], "cur": ["r", "b:[[B"], "target": ["r", "c:[[B"]}   # field_27 / 28 / 29
PAL_FX = ["r", "b:[I"]                               # class_2.field_30
PALETTES = ["j", "a:[Lcom/nttdocomo/ui/Palette;"]    # class_20.field_1034
PAL_BITS = ["i", "V:[I"]                            # class_10.field_427
FX_REFS, FX_REF_BASE = ["c", "v:[I"], ["c", "ay:I"]  # class_16.field_662 / field_661
PAL_CALLS = {                                        # model function -> class_2 method
    "fade_from_current": ("r", "a", "(IIIII)V"),     # method_54
    "fade_to": ("r", "a", "(I[BII)V"),               # method_55
    "colours": ("r", "a", "([BIII)[B"),              # method_56
    "step_fades": ("r", "a", "()V"),                 # method_53
    "remaining": ("r", "b", "(I)I"),                 # method_59
    "keep_shown": ("r", "a", "(I)V"),                # method_60
    "pause": ("r", "b", "(I)V"),                     # method_61
    "resume": ("r", "c", "(I)V"),                    # method_62
    "finish": ("r", "d", "(I)V"),                    # method_63
    "running": ("r", "a", "(I)Z"),                   # method_64
    "show": ("r", "f", "(I)V"),                      # method_67
    "base_to_current": ("r", "g", "(I)V"),           # method_69
    "blend": ("r", "b", "(IIIII)V"),                 # method_70
    "tint": ("r", "c", "(IIIII)V"),                  # method_71
    "fx_set": ("r", "a", "(IIIIIIIZI)V"),            # method_73
    "fx_clear": ("r", "h", "(I)V"),                  # method_74
    "step_fx": ("r", "b", "()V"),                    # method_75
}


def _sbytes(a):
    return None if a is None else [v - 256 if v > 127 else v for v in a]


def _ubytes(a):
    return None if a is None else [v & 0xFF for v in a]


def _pal_slot(g: random.Random, small=False):
    """One slot's synthetic palettes and fade / blend words (*small*: at most 4 entries)."""
    n = g.choice((1, 2, 4, 8, 16, 16, 16, 32, 64, g.randint(0, 40)) if not small else (1, 2, 3, 4))
    if g.random() < 0.03:
        n = 0

    def arr():
        if g.random() < 0.015:
            return None
        m = n * 3 + (g.choice((-3, 3, -1)) if g.random() < 0.08 else 0)
        return [g.getrandbits(8) for _ in range(max(0, m))]
    pal = None if g.random() < 0.02 else [g.getrandbits(32) - (1 << 31) | -16777216
                                           for _ in range(n + (g.choice((-1, 1)) if g.random() < 0.12 else 0))]
    frames = g.choice((1, 2, 3, 8, 15, 30, g.randint(1, 60)))
    flags = g.choice((0, 0, 1, 1, 1, 5, 4, 3, 0x40))
    if flags & 1 and g.random() < 0.02:
        frames = 0                                   # / by zero
    st = {"flags": flags, "count": g.randint(0, max(0, frames - 1)), "frames": frames,
          "legs": g.choice((0, 1, 1, 2, 3, g.randint(0, 9))), "dir": g.choice((0, 0, 1)), "n": n}
    fr = g.choice((0, 0, 1, 4, 8, 30, g.randint(0, 60)))
    kind = g.choice((0, 0, 0, 1, 2, 3, 3, 4, 5, 6, 7, g.randint(8, 255)))
    fx = [kind | (256 if g.random() < (0.5 if 5 <= kind <= 7 else 0.2) else 0),
          g.getrandbits(32) - (1 << 31), g.choice((0, 64, 128, 192, 255, g.randint(0, 300))),
          g.choice((0, 0, 1, 2, g.randint(0, max(1, n)))), g.choice((0, 0, -1, 1, 3, n, g.randint(0, n + 2))),
          g.choice((0, 0, 0, 1, 2, 5)), g.randint(0, fr + 1), fr]
    return {"base": arr(), "cur": arr(), "target": arr(), "pal": pal, "st": st, "fx": fx}


def pal_bank(g: random.Random, slots, small=False):
    """A synthetic ``class_2`` bank with the given slots populated (the rest empty)."""
    b = FS_PAL.Bank()
    for k in slots:
        d = _pal_slot(g, small)
        b.base[k], b.cur[k], b.target[k], b.pal[k] = d["base"], d["cur"], d["target"], d["pal"]
        st = d["st"]
        b.st[k], b.st[128 + k], b.st[256 + k], b.st[384 + k], b.st[512 + k], b.st[640 + k] = (
            st["flags"], st["count"], st["frames"], st["legs"], st["dir"], st["n"])
        b.fx[k * 8:k * 8 + 8] = d["fx"]
    return b


def set_bank(jvm, b):
    jvm.set(PAL_ST, b.st)
    for name, path in PAL_ARR.items():
        jvm.set(path, [_sbytes(a) for a in getattr(b, name)])
    jvm.set(PAL_FX, b.fx)
    jvm.set(PALETTES, [None if p is None else {"entries:[I": p} for p in b.pal])


def bank_state(jvm):
    pals = jvm.get(PALETTES, depth=1)                # DoJa objects come back as "<Palette>"
    live = [k for k, p in enumerate(pals) if p is not None]
    ents = jvm.batch([{"op": "get", "path": PALETTES + [k, "entries:[I"], "depth": 1} for k in live])
    pal = [None] * len(pals)
    for k, e in zip(live, ents):
        pal[k] = e
    return {"st": jvm.get(PAL_ST), "fx": jvm.get(PAL_FX),
            **{name: [_ubytes(a) for a in jvm.get(path, depth=2)] for name, path in PAL_ARR.items()},
            "pal": pal}


def model_bank_state(b):
    return {"st": b.st, "fx": b.fx, "base": b.base, "cur": b.cur, "target": b.target, "pal": b.pal}


def pal_program(g: random.Random, slots, n_steps):
    k = lambda: g.choice(slots) if g.random() < 0.98 else g.randrange(128)      # noqa: E731
    col = lambda: g.choice((0, 0xFFFFFF, 0xFF0000, g.getrandbits(24), g.getrandbits(32) - (1 << 31)))  # noqa: E731
    fr = lambda: g.choice((0, 0, 1, 2, 5, 15, 30, -1))                           # noqa: E731
    prog = []
    for _ in range(n_steps):
        c = g.choice(("step_fades", "step_fades", "step_fades", "step_fx", "step_fx", "fade_from_current",
                      "fade_from_current", "fade_to", "colours", "remaining", "keep_shown", "pause", "resume",
                      "finish", "running", "show", "base_to_current", "blend", "tint", "fx_set", "fx_clear"))
        if c == "fade_from_current":
            prog.append([c, k(), g.choice((-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, -2)), col(), fr(), g.choice((0, 1, 2, 3))])
        elif c == "fade_to":
            n = g.choice((0, 3, 12, 48, 96, 192, g.randint(0, 200)))
            prog.append([c, k(), [g.getrandbits(8) for _ in range(n)], fr(), g.choice((0, 1, 2, 3))])
        elif c == "colours":
            n = g.choice((0, 1, 4, 16, g.randint(0, 40)))
            src = [g.getrandbits(8) for _ in range(n * 3 + (g.choice((-3, 3)) if g.random() < 0.06 else 0))]
            prog.append([c, src, g.choice((-1, 0, 1, 2, 3, 4, 5, 6, 7, 9)), col(), n])
        elif c in ("blend", "tint"):
            prog.append([c, k(), col(), g.choice((0, 64, 128, 255, 300, -20)), g.choice((0, 0, 1, 2, 5)),
                         g.choice((0, -1, 1, 4, 16, 100))])
        elif c == "fx_set":
            prog.append([c, k(), g.choice((0, 1, 2, 3, 4, 5, 6, 7, 3, 9)), col(), g.choice((0, 64, 128, 255)),
                         g.choice((0, 0, 1, 2)), g.choice((0, -1, 1, 4, 16)), g.choice((0, 1, 4, 10)),
                         g.random() < 0.3, g.choice((0, 0, 1, 3))])
        elif c in ("step_fades", "step_fx"):
            prog.append([c])
        else:
            prog.append([c, k()])
    return prog


def model_pal_program(b, prog):
    out = []
    for step in prog:
        c, a = step[0], step[1:]
        try:
            r = getattr(FS_PAL, c)(b, *a) if c != "colours" else FS_PAL.colours(*a)
        except (IndexError, FS.JavaArithmetic, FS.JavaNull):
            out.append("err")
            break
        out.append(r if c in ("colours", "remaining", "running") else None)
    return out


def jar_pal_program(jvm, prog):
    out = []
    for step in prog:
        c, a = step[0], list(step[1:])
        if c == "fade_to":
            a[1] = _sbytes(a[1])
        elif c == "colours":
            a[0] = _sbytes(a[0])
        try:
            r = jvm.call(*PAL_CALLS[c], *a, depth=1)["ret"]
        except J.OracleError:
            out.append("err")
            break
        out.append(_ubytes(r) if c == "colours" else r if c in ("remaining", "running") else None)
    return out


def palette_op(g: random.Random):
    k = g.choice((0x27, 0x27, 0x27, 0x28, 0x29))
    kind = g.choice((0, 0, 0, 0, 1, 1, 2))
    mask = g.choice((1, 2, 3, 4, 7, 0, 5, 6)) if kind == 0 else g.choice((0, 1, 2, 3, 5, 7, 30, 99))
    if k != 0x27:
        return bytes([k, kind, mask])
    return bytes([k, g.choice((0, 1, 2, 3, 4, 5, 6, 0, 6, 7)), g.getrandbits(8), g.getrandbits(8), g.getrandbits(8),
                  g.choice((0, 1, 2, 8, 15, 30)), g.choice((0, 1, 1, 2, 3)), kind, mask, g.choice((0, 1)),
                  g.choice((0, 1))])


def _restore_bank(jvm, b0):
    jvm.set(PAL_ST, b0["st"])
    jvm.set(PAL_FX, b0["fx"])
    for name, path in PAL_ARR.items():
        jvm.set(path, [_sbytes(a) for a in b0[name]])
    imgs = jvm.get(IMG_SLOTS, depth=1)
    for k, p in enumerate(b0["pal"]):               # back to the pictures' own Palette objects
        if p is not None and imgs[k] is not None:
            jvm.set(PALETTES + [k], {"path": IMG_SLOTS + [k, "palette:Lcom/nttdocomo/ui/Palette;"]})
    jvm.set(PALETTES, [None if p is None else {"entries:[I": p} for p in b0["pal"]])


def part_palette(jvm, g, args):
    """``class_2``'s palette fades and blends as random call programs on synthetic banks, then
    ops 0x27 / 0x28 / 0x29 through the event dispatcher with synthetic charas, sheets and effect
    references (:mod:`ffd.mobile.palette_fx`)."""
    saved = {"bank": bank_state(jvm), "charas": jvm.get(FX_CHARAS, depth=2), "sheets": jvm.get(SHEETS, depth=2),
             "refs": jvm.get(FX_REFS), "base": jvm.get(FX_REF_BASE), "refresh": jvm.get(REFRESH)}
    n = bad = 0
    try:
        for i in range(args.n):
            slots = g.sample(range(128), g.choice((1, 2, 4, 8)))
            b = pal_bank(g, slots)
            set_bank(jvm, b)
            bank_in = SV.bank_enc(b)
            prog = pal_program(g, slots, g.choice((1, 3, 8, 20, 40)))
            exp_r = model_pal_program(b, prog)
            got_r = jar_pal_program(jvm, prog)
            got, exp = {"ret": got_r}, {"ret": exp_r}
            if "err" not in exp_r and "err" not in got_r:
                got.update(bank_state(jvm))
                exp.update(model_bank_state(b))
            if got == exp and _exporting("palette"):
                _keep("palette", {"bank": bank_in, "program": prog},
                      {"ret": got_r, **({"bank": SV.bank_enc(b)} if "err" not in got_r else {})},
                      {"ret": got_r, **({"bank": SV.bank_enc(b)} if "err" not in got_r else {})})
            n += 1
            bad += _report("palette", got, exp, args, f"program {prog[:6]}")
        ref_base = saved["base"]
        for i in range(args.n):
            slots = g.sample(range(27, 128), g.choice((4, 10, 20, 40))) + g.sample((59, 60, 62, 27, 28, 78), 3)
            b = pal_bank(g, sorted(set(slots)), small=True)
            op = palette_op(g)
            if op[0] == 0x28:                        # paused fades with legs left to resume
                for k in slots:
                    if g.random() < 0.5:
                        b.st[k], b.st[384 + k] = 5, g.choice((1, 2, 3))
            set_bank(jvm, b)
            shown = g.choice((0.1, 0.5, 0.9))        # how many charas have flag 2048
            charas = [[g.choice((0, 1, 2, 3, 5, 7, 30, 99)), g.choice((-1, -1, 0, 1, 2, 5, 31, g.randint(0, 31))),
                       g.choice((2048, 3072, 2048 | 8, 2049) if g.random() < shown else (0, 1024, 1))]
                      for _ in range(32)]
            sheets = [g.choice((-1, 0, 3)) for _ in range(2)]
            refs = [g.choice((0, 0, 1, 2, -1)) for _ in range(len(saved["refs"]))]
            refresh = g.choice((0, 0, 5, 100, -3))
            for k, c in enumerate(charas):
                jvm.set(FX_CHARAS + [k, 0], c[0])
                jvm.set(FX_CHARAS + [k, 1], c[1])
                jvm.set(FX_CHARAS + [k, 18], c[2])
            for k, v in enumerate(sheets):
                jvm.set(SHEETS + [k, 0], v)
            jvm.set(FX_REFS, refs)
            jvm.set(REFRESH, refresh)
            sel = FS_PAL.Selection([[c[0], c[1]] + [0] * 16 + [c[2]] for c in charas], sheets, refs, ref_base, refresh)
            bank_in = SV.bank_enc(b)
            frame = [g.randrange(5) for _ in range(17)]
            frame0, jframe = list(frame), list(frame)
            err = False
            try:
                FS_PAL.run_op(b, sel, op, frame)
            except (IndexError, FS.JavaArithmetic, FS.JavaNull):
                err = True
            exp = {"err": err, "bits": sel.bits, "refresh": sel.refresh, "frame": frame, **model_bank_state(b)}
            jerr = False
            try:
                r = jvm.call(*EVENT_OP, [v - 256 if v > 127 else v for v in op], jframe, args_out=True)
                jframe = r["args"][1]
            except J.OracleError:
                jerr = True
            got = {"err": jerr, "bits": jvm.get(PAL_BITS), "refresh": jvm.get(REFRESH), "frame": jframe,
                   **bank_state(jvm)}
            if got["err"] or exp["err"]:
                got, exp = {"err": got["err"]}, {"err": exp["err"]}
            if got == exp and _exporting("palette_op"):
                out = {"err": True} if got["err"] else {"err": False, "bits": got["bits"], "refresh": got["refresh"],
                                                       "frame": got["frame"], "bank": SV.bank_enc(b)}
                _keep("palette_op", {"bank": bank_in, "op": list(op), "frame": list(frame0),
                                     "select": {"charas": charas, "sheets": sheets, "refs": refs,
                                                "ref_base": ref_base, "refresh": refresh}}, out, out)
            n += 1
            bad += _report("palette op", got, exp, args, f"op {op.hex(' ')}")
        for k, c in enumerate(saved["charas"]):
            jvm.set(FX_CHARAS + [k], c)
        for k, c in enumerate(saved["sheets"]):
            jvm.set(SHEETS + [k], c)
        _restore_bank(jvm, saved["bank"])
        goto_map(jvm, args.map2d)
        quiet_field(jvm)
        skipped = 0
        for i in range(max(1, args.n // 4)):            # the per-frame calls: a field update, a game frame
            slots = g.sample(range(128), g.choice((1, 2, 4, 8)))
            b = pal_bank(g, slots)
            set_bank(jvm, b)
            whole = g.random() < 0.5
            err = False
            try:
                FS_PAL.step_fx(b)                       # i.method_180, then the main loop's method_53
                if whole:
                    FS_PAL.step_fades(b)
            except (IndexError, FS.JavaArithmetic, FS.JavaNull):
                err = True
            if err and whole:                           # the game loop swallows it mid-frame
                skipped += 1
                continue
            jerr = False
            try:
                if whole:
                    jvm.step(1)
                else:
                    jvm.call(*FIELD_UPDATE)
            except J.OracleError:
                jerr = True
            if jvm.get(MODE) != 0x20000:
                raise RuntimeError(f"palette: the frame left the field (mode {jvm.get(MODE):#x})")
            got = {"err": jerr, **bank_state(jvm)}
            exp = {"err": err, **model_bank_state(b)}
            n += 1
            bad += _report("palette frame" if whole else "palette update", got, exp, args, f"slots {slots}")
        if skipped:
            print(f"palette: {skipped} game frames skipped (the model throws; the game loop swallows it)")
    finally:
        _restore_bank(jvm, saved["bank"])
        for k, c in enumerate(saved["charas"]):
            jvm.set(FX_CHARAS + [k], c)
        for k, c in enumerate(saved["sheets"]):
            jvm.set(SHEETS + [k], c)
        jvm.set(FX_REFS, saved["refs"])
        jvm.set(REFRESH, saved["refresh"])
    return n, bad


# ------------------------------------------------------------------ the frame ---
EFFECTS_HEAD = ["c", "b:Lp;"]                        # class_16.field_654 (the effect objects)
OVERLAY_WORDS = {"name": ["i", "b:Z"], "money": ["i", "a:Z"]}   # class_10.field_291 / field_290
MESSAGE = ["i", "b:[I"]                              # class_10.field_283
SCROLL_TEXT = ["i", "d:[[I"]                         # class_10.field_294
MINIMAP_ON = ["j", "p:I"]                            # class_20.field_978
SCREEN_ORIGIN = (["j", "aI:I"], ["j", "aJ:I"])       # class_20.field_1030 / field_1031
TRANS = {"on": ["j", "e:Z"], "leg": ["j", "R:I"], "phase": ["j", "S:I"], "kinds": ["j", "q:[I"],
         "count": ["j", "T:I"], "mode": ["j", "U:I"], "back": ["j", "aH:I"], "asked": ["j", "P:I"],
         "force": ["j", "c:Z"]}                      # class_20.field_905..910, 1027, 898, 899
GAME_MODE = ["j", "O:I"]                             # class_20.field_897
UPDATES = ["i", "q:I"]                               # class_10.field_315 (method_180's count)


def overlays_off(jvm):
    """No play-time box, mini-map, map name, message, choice, scrolling text or money box (the
    0.32 / 0.33 pieces of ``method_197``)."""
    jvm.set(TIMER, 0)
    jvm.set(MAP_FLAGS, jvm.get(MAP_FLAGS) & ~512)
    for path in OVERLAY_WORDS.values():
        jvm.set(path, False)
    msg = jvm.get(MESSAGE)
    msg[0], msg[3] = 0, msg[3] & ~8
    jvm.set(MESSAGE, msg)
    for k in range(len(jvm.get(SCROLL_TEXT, depth=1))):
        jvm.set(SCROLL_TEXT + [k, 0], 0)


def _named(pics, prefix):
    for k, p in pics.items():
        if p is not None:
            p.name = f"{prefix}{k}"
    return pics


def jar_scene(jvm, present, names_3d=None):
    """The jar's field state as a :class:`ffd.mobile.field_frame.Scene`."""
    const = field_const(jvm)
    flags = jvm.get(MAP_FLAGS)
    far_on = bool(flags & 0x100000)
    far_pics = [None] * 3
    if jvm.get(FAR_PICS + [0], depth=0) is not None:
        data = jvm.get(FAR_PICS + [0, PIC_OBF[866]], depth=1)
        far_pics = [jar_picture(jvm, FAR_PICS + [k], data) for k in range(3)]
    wd = layer_world(jvm, present)
    planes = jvm.get(ATTR_PLANES, depth=2)
    wd.planes = planes
    pics = _named(_pictures(jvm, PICS, 32), "chara")
    shadows = _named(_pictures(jvm, SHADOWS, 32), "shadow")
    charas = jvm.get(FX_CHARAS, depth=2)
    kw = dict(far=jvm.get(FAR_WORDS), far_pics=far_pics, far_on=far_on, clear=jvm.get(MAP_CLEAR), const=const,
              exists=lambda name: name in present, wd=wd, sc=jvm.get(FX_SCROLL), dirty=jvm.get(DIRTY),
              refresh=jvm.get(REFRESH), planes=planes, charas=charas, pictures=pics.__getitem__,
              shadows=shadows.__getitem__, shake=jvm.get(FX_SHAKE), has_map=jvm.get(CELLS, depth=0) is not None)
    if jvm.get(VIEW_3D) == 1:
        tex, chtex, shadow_tex = names_3d
        shadow_pic = jar_picture(jvm, SHADOW_PIC, jvm.get(SHADOW_PIC + [PIC_OBF[866]], depth=1)) \
            if jvm.get(SHADOW_PIC, depth=0) is not None else None
        prims = {k: _prim_arrays(jvm, BOARD_PRIMS + [k]) for k in range(32)}
        sprims = {k: _prim_arrays(jvm, SHADOW_PRIMS + [k]) for k in range(32)}
        kw.update(world=WM.World3D(jvm.get(TILT), jvm.get(ZOOM), jvm.get(CAM_HEIGHT), jvm.get(FOG_COLOUR), const),
                  cam=charas[jvm.get(CAMERA)], ground_tex=tex.get,
                  boards=dict(pictures=pics.__getitem__, prims=prims.__getitem__, shadow_prims=sprims.__getitem__,
                              textures=chtex.get, shadow_pic=shadow_pic, shadow_tex=shadow_tex))
    return FF.Scene(**kw)


VIEW_3D = ["i", "j:I"]                               # class_10.field_303 (1: the 3D view)


def _frame_maps(args):
    return [args.map2d, args.map3d, args.map_far, 102, 301]


def _setup_map(jvm, mid):
    goto_map(jvm, mid)
    quiet_field(jvm)
    overlays_off(jvm)
    present = tag_images(jvm)
    is3d = jvm.get(VIEW_3D) == 1
    names_3d = (tag_textures(jvm),) + tag_chara_textures(jvm) if is3d else None
    return present, names_3d, is3d


def part_frame(jvm, g, args):
    """``method_197`` whole — far, layers + charas or the 3D view, the effect pictures, tint,
    fade and flash in order (text and mini-map off) — on 2D, far-backdrop and world maps with
    random fades, flashes, shakes, scrolls and dirty cells."""
    target_canvas(jvm)
    n = bad = 0
    for mid in _frame_maps(args):
        present, names_3d, is3d = _setup_map(jvm, mid)
        sc0, dirty0 = jvm.get(FX_SCROLL), jvm.get(DIRTY)
        chips = [c for c in (jvm.get(CELLS, depth=2)[0] or [])][:400] or [0]
        for _ in range(max(1, args.n // 5)):
            if jvm.get(EFFECTS_HEAD, depth=0) is not None:
                print("frame: effect objects on the quiet field; skipped")
                break
            st = fx_state(g)
            jvm.set(FX_FADE, st["fade"])
            shake = [-1, 0, g.choice((0, 0, 2, 4)), 0, 0, 0, g.randint(-6, 6), g.randint(-6, 6)] + [0] * 7
            jvm.set(FX_SHAKE, shake)
            sc = list(sc0)
            for L in (0, 1):
                sc[L] = g.choice((sc0[L], sc0[L] + g.randint(-20, 20)))
                sc[L + 2] = g.choice((sc0[L + 2], sc0[L + 2] + g.randint(-20, 20)))
            jvm.set(FX_SCROLL, sc)
            if not is3d:
                dirty = [g.choice((-1, -1, -1, -1, g.choice(chips) & 0xFFFF, g.randrange(512))) for _ in range(672)]
                jvm.set(DIRTY, dirty)
                jvm.set(REFRESH, g.choice((0, 0, 1)))
            if is3d:
                jvm.set(TILT, [g.choice((40, 40, 0, 90, g.randint(0, 90))), 0, 0, 0, 0])
                jvm.set(ZOOM, [g.choice((3072, 3072, 2048, g.randint(1500, 8192))), 0, 0, 0, 0])
            hurt = jar_hurt(jvm)
            s = jar_scene(jvm, present, names_3d)
            fx = FS.FieldFx(st["fade"], shake)
            rec, q = DQ.Recorder(), DQ.DrawQueue()
            err = None
            try:
                FF.draw_frame(s, fx, rec, q, "target", hurt=hurt)
            except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            names = sprite_names(jvm)
            jvm.call(*Q_RESET)
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*FIELD_DRAW, {"h": "tg"})
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            got = {"err": jerr, "list": lst, "queue": queue_view(jvm, names), "refresh": jvm.get(REFRESH)}
            exp = {"err": err is not None, "list": rec.calls, "queue": q.view(), "refresh": s.refresh}
            n += 1
            bad += _report("frame", got, exp, args, f"map {mid} fade {st['fade'][:4]} hurt {hurt}")
        jvm.set(FX_SCROLL, sc0)
        jvm.set(DIRTY, dirty0)
    return n, bad


def part_capture(jvm, g, args):
    """Mode 0x40000 of ``method_180`` (the field captured into buffers 2 / 1, the next mode)
    and the player's redraw (flag 2) of ``method_181`` in mode 0x40001, on 2D and world maps."""
    import collections
    stats = collections.Counter()
    target_canvas(jvm)
    n = bad = 0
    for mid in _frame_maps(args):
        present, names_3d, is3d = _setup_map(jvm, mid)
        mode0 = jvm.get(MODE)
        special = None
        for _ in range(max(1, args.n // 5)):
            frames = g.choice((15, 30, 1, 0, 7))
            enc = [g.choice((0, 1, 2, 3)), g.randint(0, 5), frames, 0,
                   g.choice((1, 3, 5, 7, 15, 0, 2, 4, 8, 9, 11, 13)), 0]
            jvm.set(FX_ENC, enc)
            s = jar_scene(jvm, present, names_3d)
            player = jvm.get(PLAYER, depth=1)
            pk = next(k for k, c in enumerate(s.charas) if c == player)
            fx = FS.FieldFx(enc=enc)
            rec = DQ.Recorder()
            origin = (g.choice((0, 8, -4)), g.choice((0, 12)))
            jvm.set(Q_ORIGIN[0], origin[0])
            jvm.set(Q_ORIGIN[1], origin[1])
            err = None
            try:
                nxt = FF.capture(s, fx, s.charas[pk], rec, origin)
            except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull, NotImplementedError) as e:
                err, nxt = type(e).__name__, None
            jvm.set(MODE, 0x40000)
            jvm.set(MODE_NEXT, 0x40000)
            jvm.call(*Q_RESET)
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*FIELD_UPDATE)
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            jvm.set(Q_ORIGIN[0], 0)
            jvm.set(Q_ORIGIN[1], 0)
            got = {"err": jerr, "list": lst, "enc": jvm.get(FX_ENC), "next": jvm.get(MODE_NEXT),
                   "player": jvm.get(PLAYER + [18])}
            exp = {"err": err is not None, "list": rec.calls, "enc": fx.enc, "next": nxt, "player": s.charas[pk][18]}
            stats["captured 3D" if is3d else "captured 2D"] += bool(enc[4] & 1)
            stats["picture calls"] += sum(1 for c in rec.calls if c[0] == "buf2" and c[1] == "drawImage"
                                          and str(c[2]).startswith("slot"))
            stats["copies"] += sum(1 for c in rec.calls if c[0] == "buf1")
            n += 1
            bad += _report("capture", got, exp, args, f"map {mid} enc {enc}")
            # the redraw: method_181 in mode 0x40001
            jvm.set(MODE, 0x40001)
            jvm.set(MODE_NEXT, 0x40001)
            enc2 = [3, g.randint(0, 4), 5, 0, 2, 0]           # kind 3 draws nothing but the flags
            jvm.set(FX_ENC, enc2)
            p0 = jvm.get(PLAYER, depth=1)
            if not is3d and g.random() < 0.6:                 # move the player (onto wading cells too)
                if special is None:
                    special = _special_cells(layer_world(jvm, present), jvm.get(ATTR_PLANES, depth=2))
                pc = _chara_case(g, p0, layer_world(jvm, present), jvm.get(FX_SCROLL), special)
                pc[18] = p0[18] | 3072 if g.random() < 0.8 else pc[18]
                jvm.set(PLAYER, pc)
            s = jar_scene(jvm, present, names_3d)
            if is3d:                                 # method_370 reads the last frame's camera
                jvm.call(*CAMERA_3D, {"h": "tg"})
                WM.camera(s.world, [], "target")
            rec, q = DQ.Recorder(), DQ.DrawQueue()
            err = None
            try:
                fx = FS.FieldFx(enc=enc2)
                pl = s.charas[pk]
                FS.draw_encount(fx, rec, q, s.const, screen="target",
                                draw_player=(lambda: FF.redraw_player(s, pl, rec, q, "target"))
                                if FF.player_shown(s, pl) else None)
            except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            names = sprite_names(jvm)
            jvm.call(*Q_RESET)
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*FIELD_SCENE, {"h": "tg"})
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            got = {"err": jerr, "list": lst, "queue": queue_view(jvm, names), "scroll": jvm.get(FX_SCROLL)}
            exp = {"err": err is not None, "list": rec.calls, "queue": q.view(), "scroll": s.sc}
            stats["redraws"] += bool(rec.calls or q.entries)
            stats["redraw wading"] += sum(1 for e in q.view() if e[0] == 1)
            n += 1
            bad += _report("capture redraw", got, exp, args, f"map {mid}")
            jvm.set(PLAYER, p0)
            jvm.set(MODE, mode0)
            jvm.set(MODE_NEXT, mode0)
            jvm.set(FX_ENC, [0, 0, 15, 0, 8, 0])
    print("capture:", dict(stats))
    return n, bad


def _transition_state(jvm):
    return {k: jvm.get(v) for k, v in TRANS.items()}


def part_transition(jvm, g, args):
    """The main loop's mode transitions: one game frame (``jvm.step``) from random states —
    the state machine, whether the field's update ran, and the overlay ``method_850`` flushes
    (the mode asked for is the current one, so the game stays in the field)."""
    goto_map(jvm, args.map2d)
    quiet_field(jvm)
    overlays_off(jvm)
    tag_images(jvm)
    cur = jvm.get(GAME_MODE)
    origin = [jvm.get(p) for p in SCREEN_ORIGIN]
    n = bad = 0
    for _ in range(args.n):
        kinds = [g.choice((0, 1, 2, 3)), g.choice((0, 1, 2, 3, 3))]
        leg = g.choice((0, 0, 1))
        frames = FF.TRANSITION_FRAMES[kinds[leg]]
        t = FF.Transition(on=g.random() < 0.85, leg=leg, phase=g.choice((0, 0, 0, 1, 2)), kinds=kinds,
                          count=g.choice((0, 1, frames - 1, frames, g.randint(0, frames + 2))), mode=cur,
                          back=g.choice((0, 0, 1)), asked=cur, force=False)
        for k, path in TRANS.items():
            jvm.set(path, getattr(t, k))
        st0 = {k: (list(v) if isinstance(v, list) else v) for k, v in vars(t).items()}
        jvm.set(FX_FADE, [0] * 9)
        u0 = jvm.get(UPDATES)
        ran = FF.step_transition(t)
        q = DQ.DrawQueue()
        q.origin = (jvm.get(Q_ORIGIN[0]), jvm.get(Q_ORIGIN[1]))
        FF.draw_transition_overlay(t, q, origin)
        rec = DQ.Recorder()
        if t.on:
            q.flush(rec, "screen", screen=True)
        jvm.glog(on=True)
        jvm.step(1)
        lst = jvm.glog(on=False)
        got = {"state": _transition_state(jvm), "ran": jvm.get(UPDATES) != u0, "mode": jvm.get(GAME_MODE)}
        exp = {"state": {k: getattr(t, k) for k in TRANS}, "ran": ran, "mode": cur}
        if t.on and not t.back:                      # the whole frame: clearClip, then the overlay
            got["list"], exp["list"] = lst, [["screen", "clearClip"]] + rec.calls
        elif t.on:                                   # the mode drew into the back buffer first
            got["list"], exp["list"] = lst[len(lst) - len(rec.calls):], rec.calls
        if got == exp and _exporting("transition"):
            out = {"state": got["state"], "ran": got["ran"]}
            if t.on:
                out["overlay"] = rec.calls
            _keep("transition", {"state": st0, "origin": origin, "queue_origin": list(q.origin)}, out, out)
        n += 1
        bad += _report("transition", got, exp, args, f"from {kinds} leg {leg}")
    for k, path in TRANS.items():
        jvm.set(path, getattr(FF.Transition(kinds=(0, 3), asked=cur, mode=cur), k))
    return n, bad


# ------------------------------------------------------------------ the view switch ---
VIEW_ASKED = ["i", "k:I"]                            # class_10.field_304
CHARA_SHEETS = ["i", "k:[[I"]                        # class_10.field_331
GROUND_PRIMS = ["i", "a:[Lcom/nttdocomo/ui/graphics3d/Primitive;"]   # class_10.field_395
VIEW_OP = bytes([0x42])


def view_presence(jvm):
    """Which of ``method_504``'s resources exist (the jar)."""
    nn = lambda path: [v is not None for v in jvm.get(path, depth=1)]      # noqa: E731
    slots = nn(IMG_SLOTS)
    return {"ground_tex": nn(GROUND_TEX)[:2], "chara_tex": nn(CHARA_TEX)[:32],
            "shadow_tex": jvm.get(SHADOW_TEX, depth=0) is not None, "ground_prims": nn(GROUND_PRIMS)[:6],
            "board_prims": nn(BOARD_PRIMS)[:32], "shadow_prims": nn(SHADOW_PRIMS)[:32],
            "sheet_slots": slots[59:61], "chara_slots": slots[27:59],
            "sheet_view": [sh[3] if sh[0] != -1 else None for sh in jvm.get(SHEETS, depth=2)[:2]]}


def part_view(jvm, g, args):
    """Op 0x42 (``method_503``) and the view switch at the end of ``method_180``
    (``method_504``) on the world maps: there and back, the resources each view keeps, then a
    whole ``method_197`` frame in the new view against the model."""
    target_canvas(jvm)
    n = bad = skipped = 0
    for mid in (args.map3d, args.map_far):
        for rnd in range(max(1, args.n // 4)):
            present, names_3d, is3d = _setup_map(jvm, mid)
            if not is3d:
                print(f"view: map {mid} is not a world map")
                break
            for want in (0, 1):                       # to 2D, then back to 3D
                frame = [0] * 17
                jvm.call(*EVENT_OP, [0x42], frame)
                asked = jvm.get(VIEW_ASKED)
                refresh0 = g.choice((0, 0, 3))
                jvm.set(REFRESH, refresh0)
                jvm.call(*FIELD_UPDATE)
                if (jvm.get(MODE), jvm.get(MODE_NEXT)) != (0x20000, 0x20000):
                    skipped += 1
                    break
                sheets = [sh[0] for sh in jvm.get(SHEETS, depth=2)[:2]]
                csheets = [c[0] for c in jvm.get(CHARA_SHEETS, depth=2)[:32]]
                got = {"asked": asked, "view": jvm.get(VIEW_3D), "refresh": jvm.get(REFRESH), **view_presence(jvm)}
                exp = {"asked": FF.request_view(1 - want), "view": want, "refresh": max(refresh0, 1),
                       **FF.view_resources(want, sheets, csheets)}
                n += 1
                bad += _report("view switch", got, exp, args, f"map {mid} to {want}")
                # a whole frame in the new view
                overlays_off(jvm)
                present = tag_images(jvm)
                names_3d = (tag_textures(jvm),) + tag_chara_textures(jvm) if want == 1 else None
                st = fx_state(g)
                jvm.set(FX_FADE, st["fade"])
                hurt = jar_hurt(jvm)
                s = jar_scene(jvm, present, names_3d)
                rec, q = DQ.Recorder(), DQ.DrawQueue()
                err = None
                try:
                    FF.draw_frame(s, FS.FieldFx(st["fade"], s.shake), rec, q, "target", hurt=hurt)
                except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull) as e:
                    err = type(e).__name__
                names = sprite_names(jvm)
                jvm.call(*Q_RESET)
                jvm.glog(on=True)
                jerr = False
                try:
                    jvm.call(*FIELD_DRAW, {"h": "tg"})
                except J.OracleError:
                    jerr = True
                lst = jvm.glog(on=False)
                got = {"err": jerr, "list": lst, "queue": queue_view(jvm, names), "refresh": jvm.get(REFRESH)}
                exp = {"err": err is not None, "list": rec.calls, "queue": q.view(), "refresh": s.refresh}
                n += 1
                bad += _report("view frame", got, exp, args, f"map {mid} view {want}")
    if skipped:
        print(f"view: {skipped} rounds cut short (the frame changed the field mode)")
    return n, bad


# ------------------------------------------------------------------ text ---
J_DRAW = ("j", "a", "(Lcom/nttdocomo/ui/Graphics;Ljava/lang/String;III)V")   # class_20.method_987
J_LINES = ("j", "b", "(Lcom/nttdocomo/ui/Graphics;Ljava/lang/String;III)V")  # method_988
J_WINDOW = ("j", "a", "(Lcom/nttdocomo/ui/Graphics;IIII)V")                   # method_989
J_WIDTH = ("j", "a", "(Ljava/lang/String;)I")                                # method_1043
J_COUNT = ("j", "a", "(Ljava/lang/String;Ljava/lang/String;)I")              # method_1044
J_SPLIT = ("j", "a", "(Ljava/lang/String;Ljava/lang/String;)[Ljava/lang/String;")   # method_1045
J_CUT = ("j", "a", "(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;")      # method_1046
J_FMT1 = ("j", "a", "(Ljava/lang/String;I)Ljava/lang/String;")                # method_1146
J_FMT2 = ("j", "a", "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;")  # 1147
J_NUM = ("o", "a", "(IIZ)Ljava/lang/String;")                                 # class_5.method_150
J_FMT = ("j", "c", "(Ljava/lang/String;)Ljava/lang/String;")                  # method_1145
FMT_INTS, FMT_STRS = ["j", "O:[I"], ["j", "j:[Ljava/lang/String;"]           # field_1143 / field_1144
J_WRAP = ["j", "N:I"]                                                        # class_20.field_896
SYSMES = ["j", "a:[Ljava/lang/String;"]                                      # class_20.field_1040
SYS_IDS = (1, 2, 5, 116) + tuple(range(220, 240))                            # the entries text reads
TEXT_PIECES = ("A", "Hello", "HP 999/999", "Gil", "ﾌｧｲｱ", "テスト", "ポーション", " ", "  ", "\n",
               "-", "ab cd ef", "Ｆ", "１２", "ｱｲｳｴｵ", "!?", "\n\n", "Bartz",
               "\x7f", "\x80", "\uff60", "\uff61", "\uff9f", "\uffa0")     # the stand-in's width edges


def rand_jtext(g, n=None, long=False):
    out = []
    for _ in range(n if n is not None else g.choice((0, 1, 1, 2, 3, 5))):
        k = g.random()
        if k < 0.6:
            out.append(g.choice(TEXT_PIECES))
        elif k < 0.75:
            out.append("".join(chr(g.randint(0x3041, 0x3093)) for _ in range(g.randint(1, 8))))
        elif k < 0.85:                               # no "<": tags (j.method_1052) are not modelled here
            out.append("".join(g.choice("!\"#$%&'()*+,-./0123456789:;=?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~")
                               for _ in range(g.randint(1, 10))))
        elif long:
            out.append("".join(chr(g.randint(0x30a1, 0x30f6)) for _ in range(g.randint(15, 45))))
        else:
            out.append("".join(chr(g.randint(0xff66, 0xff9d)) for _ in range(g.randint(1, 6))))
    return "".join(out)


def synthetic_sysmes(g):
    d = g.choice(([str(k) for k in range(10)], [chr(0xff10 + k) for k in range(10)]))
    out = {str(230 + k): d[k] for k in range(10)}
    for i in SYS_IDS:
        out.setdefault(str(i), g.choice(("Yes", "No", "はい", "いいえ", ":", "：", "Gil", "ギル", "x")) + str(i % 7))
    return out


def text_program(g):
    i = lambda: g.choice((0, 8, 120, 239, -20, g.randint(-100, 400)))                 # noqa: E731
    fl = lambda: g.choice((0, 9, 2, 4, 6, 16, 32, 48, 18, 34, 10, 12, 1, 8, 33, 49, 17, g.randrange(64)))  # noqa: E731
    ops = []
    for _ in range(g.choice((1, 2, 4, 6))):
        k = g.choice(("draw", "draw", "lines", "lines", "window", "width", "count", "split", "split",
                      "cut", "fmt1", "fmt1", "fmt2", "fmtn", "fmtn", "num", "num"))
        t = rand_jtext(g, long=k in ("lines", "count", "split"))
        if k == "draw":
            ops.append([k, t, i(), i(), fl()])
        elif k == "lines":
            ops.append([k, t, i(), i(), fl(), g.choice((240, 240, 217, 100, 12, 5))])
        elif k == "window":
            ops.append([k, i(), i(), g.choice((0, 1, 6, 7, 8, 16, 120, 240, -5, g.randint(1, 300))),
                        g.choice((0, 1, 6, 7, 8, 14, 28, 56, -5, g.randint(1, 200)))])
        elif k == "width":
            ops.append([k, t])
        elif k in ("count", "split"):
            ops.append([k, t, g.choice(("\n", "\n", " ", "ア", "\n\n", "ab")), g.choice((240, 240, 217, 60, 12, 5))])
        elif k == "cut":
            ops.append([k, t, g.choice(("\n", " ", "a", "テ", "\n\n"))])
        elif k == "fmt1":
            f = g.choice(("%d", "%d", "%5d", "%05d", "%-4d|", "%u", "%3u", "x%dy", "%x%d", "%D", "%w", "%02d",
                          "%-05d", "%12d", "%d%%", "no args", "%0d", "%10d", "%00d", "%-2d|", "%-10d|"))
            ops.append([k, f, g.choice((0, 7, -7, 42, 99999, -2 ** 31, 2 ** 31 - 1, g.randint(-10 ** 6, 10 ** 6)))])
        elif k == "fmt2":
            f = g.choice(("%s", "%s%s", "%s %s", "%5s|", "%-6s|%s", "%S", "[%03s]", "%s-%s"))
            ops.append([k, f, rand_jtext(g, 1), rand_jtext(g, 1)])
        elif k == "fmtn":                            # method_1145 with all four ints / strings set
            f = "".join(g.choice(("%d", "%u", "%s", "%3d", "%-3u|", "%04d", "%2s", "%W", "%U", "%S", "%10s",
                                  "%x", "ab", " ", "%%")) for _ in range(g.randint(1, 4)))
            ops.append([k, f, [g.choice((0, 5, -5, 123, -2 ** 31, g.randint(-999, 999))) for _ in range(4)],
                        [rand_jtext(g, 1) for _ in range(4)]])
        else:
            ops.append([k, g.choice((0, 5, 42, 100, 999, 1234, 99999, -7, -305, g.randint(0, 10 ** 6))),
                        g.choice((0, 1, 2, 2, 3, 4, 5, 9, 10, -1)), g.choice((True, False))])
    return ops


def text_jar(jvm, ops):
    out = []
    for op in ops:
        k, a = op[0], list(op[1:])
        try:
            if k in ("draw", "lines", "window"):
                if k == "lines":
                    jvm.set(J_WRAP, a.pop())
                jvm.glog(on=True)
                try:
                    jvm.call(*{"draw": J_DRAW, "lines": J_LINES, "window": J_WINDOW}[k], {"h": "tg"}, *a, depth=0)
                finally:
                    lst = jvm.glog(on=False)
                out.append(lst)
            elif k in ("count", "split"):
                jvm.set(J_WRAP, a.pop())
                out.append(jvm.call(*(J_COUNT if k == "count" else J_SPLIT), *a)["ret"])
            elif k == "fmtn":
                jvm.set(FMT_INTS, a[1])
                jvm.set(FMT_STRS, a[2])
                out.append(jvm.call(*J_FMT, a[0])["ret"])
            else:
                m = {"width": J_WIDTH, "cut": J_CUT, "fmt1": J_FMT1, "fmt2": J_FMT2, "num": J_NUM}[k]
                out.append(jvm.call(*m, *a)["ret"])
        except J.OracleError:
            out.append("err")
    jvm.set(J_WRAP, TL.WRAP_W)
    return out


def _put_sysmes(jvm, sysmes):
    """Synthetic system strings in; returns the originals to put back."""
    old = {}
    for k, v in sysmes.items():
        old[k] = jvm.get(SYSMES + [int(k)])
        jvm.set(SYSMES + [int(k)], v)
    return old


def _restore_sysmes(jvm, old):
    for k, v in old.items():
        jvm.set(SYSMES + [int(k)], v)


def part_text(jvm, g, args):
    """``class_20``'s string routines on random strings: ``method_987`` / ``988`` (drawString
    calls), the window ``method_989``, width, line count / split (newlines, wrap widths), the
    newline cut, the game's printf (``method_1146`` / ``1147``) and ``class_5.method_150`` (on
    synthetic digit strings)."""
    target_canvas(jvm)
    tag_images(jvm)
    n = bad = 0
    for _ in range(args.n):
        sysmes = synthetic_sysmes(g)
        old = _put_sysmes(jvm, sysmes)
        ops = text_program(g)
        got, exp = text_jar(jvm, ops), SV.text_model(ops, sysmes)
        _restore_sysmes(jvm, old)
        if _exporting("text"):
            _keep("text", {"ops": ops, "sysmes": sysmes}, {"out": got}, {"out": exp})
        n += 1
        bad += _report("text", {"out": got}, {"out": exp}, args, f"ops {ops}"[:300])
    return n, bad


# ------------------------------------------------------------------ field text ---
FT_PATHS = {"f277": ["i", "a:B"], "f278": ["i", "e:I"], "f279": ["i", "f:I"], "f319": ["i", "u:I"],
            "f291": ["i", "b:Z"], "f292": ["i", "a:Ljava/lang/String;"], "f283": ["i", "b:[I"],
            "f284": ["i", "a:[Ljava/lang/String;"], "f285": ["i", "b:Ljava/lang/String;"],
            "f288": ["i", "c:[I"], "f289": ["i", "c:[[I"], "f286": ["i", "b:[Ljava/lang/String;"],
            "f294": ["i", "d:[[I"], "f295": ["i", "a:[[Ljava/lang/String;"], "f290": ["i", "a:Z"]}
MONEY = (["j", "E:[I"], ["j", "aB:I"])                 # class_20.field_999[field_1006]
FT_CONST = (99, 100, 101, 102, 106, 108, 109, 111)
SET_MESSAGE = ("i", "a", "(IIIIIIIZZ)V")              # class_10.method_310 (Android SetMessage)
FT_NAMES = ["i", "c:[Ljava/lang/String;"]            # class_10.field_287


def _short(g):
    if g.random() < 0.05:                            # wider than the 224 px a line aligns in
        return "".join(chr(g.randint(0x30a1, 0x30f6)) for _ in range(g.randint(19, 24)))
    return rand_jtext(g, g.choice((1, 1, 2))).replace("\n", " ")[:24]


def fieldtext_state(g):
    """Random text state: which pieces are on, the message's page / typing / alignment, the
    choice box, the five boxes in every state and mode, the timer's animation."""
    nl = g.choice((0, 1, 2, 3, 4, 6))
    lines = [_short(g) for _ in range(nl)]
    wide = nl and g.random() < 0.1                   # a line wider than the 224 px it is centred in
    if wide:
        lines[g.randrange(nl)] = "".join(chr(g.randint(0x30a1, 0x30f6)) for _ in range(g.randint(19, 24)))
    per = 3
    state = g.choice((0, 1, 1, 2, 3, 3))
    page, shown = g.choice((0, 0, 1)), g.randint(0, per)
    if state == 1:
        cands = [(p, s_) for p in range(3) for s_ in range(per + 1) if min(p * per + s_, nl) < nl]
        if cands:
            page, shown = g.choice(cands)
        else:
            state = 3
    msg = [state, 0, 0, g.choice((0, 0, 8, 8, 1)),
           2 if wide else g.choice((0, 0, 2, 4, 6, 32, 64, 96, 34, 68, 1, 5, 33, 65, 97, 3, g.randrange(128))),
           page, shown, g.choice((0, 1, 2, 5, 30)) if g.random() > 0.02 else -1, g.randint(0, 40), 0,
           g.choice((0, 1, 1, 2)), nl, 0][:12]
    nch = g.choice((2, 2, 3, 4))
    choice = [g.choice((0, 0, 1)), 0, g.randrange(nch), nch, 0, 0]
    texts = [g.choice(("", "", "", "\n")) +
             (_short(g) if g.random() < 0.6 else "\n".join(_short(g) for _ in range(g.randint(1, 7)))) +
             g.choice(("", "", "\n")) for _ in range(8)]
    setmsg = None
    if g.random() < 0.35:                            # method_310 first: a new message, then the frame
        a0 = g.choice((0, 0, 0, 1))
        a1 = g.randrange(8) if a0 == 0 else g.choice((1, 2, 5, 116, 230))
        setmsg = [a0, a1, g.choice((0, 1, 1, 2)), g.choice((0, 30)), g.choice((0, 1, 2)),
                  g.choice((0, 2, 4, 32, 96, 6)), g.choice((0, 8, 6)), g.choice((False, True)),
                  g.choice((False, False, True))]
    ids = [g.randrange(8) for _ in range(9)]
    boxes, box_lines = [], []
    for _ in range(5):
        if g.random() < 0.6:
            boxes.append([0] * 17)
            box_lines.append([])
            continue
        n = g.choice((0, 1, 2, 3, 5, 8))
        b = [g.choice((1, 1, 2, 2, 3, 3, 4)), 0, g.randint(0, 40), n, g.choice((1, 10, 30, 60)), 0,
             g.choice((1, 10, 30, 60)), g.choice((0, 1, 1, 2, 3)), g.choice((0, 1, 2, 3)), g.choice((0, 0, 2, 4)),
             g.choice((0, 20, 60)), g.choice((0, 40, 100, 200)), g.choice((120, 200, 240)),
             g.choice((14, 24, 28, 56, 100, 200)), g.getrandbits(24), g.getrandbits(24), 0]
        if g.random() < 0.15:                        # a scrolled box whose first line sits just above it
            b[0], b[3], b[7], b[9], b[13] = 2, 3, 1, 0, 24
            n = 3
        boxes.append(b)
        box_lines.append([_short(g) for _ in range(n)])
    return {"timer": [g.choice((0, 2, 3, 0xa, 0xb, 0xa, 0xb, g.randrange(16))),
                      g.choice((0, 14, 899, 900, 54000, g.randint(0, 100000))),
                      g.choice(tuple(range(16)) + (30, -1)), g.randint(0, 64)],
            "map_name": g.choice((None, _short(g), _short(g) + "\n" + _short(g), "")),
            "msg": msg, "lines": lines, "name": g.choice(("", _short(g), "Bartz")),
            "choice": choice, "choice_ids": ids, "choice_texts": texts,
            "boxes": boxes, "box_lines": box_lines, "money_on": g.random() < 0.4,
            "names": [g.choice(("", _short(g), "Bartz")) for _ in range(8)], "setmsg": setmsg,
            "money": g.choice((0, 50, 999999, 9999999, g.randint(0, 10 ** 6)))}


def _set_fieldtext(jvm, st):
    t = st["timer"]
    ops = [("f277", t[0]), ("f278", t[1]), ("f279", t[2]), ("f319", t[3]),
           ("f291", st["map_name"] is not None), ("f292", st["map_name"] or ""),
           ("f283", st["msg"]), ("f284", st["lines"] or None), ("f285", st["name"]),
           ("f288", st["choice"]), ("f289", [[i, 0] for i in st["choice_ids"]]), ("f286", st["choice_texts"]),
           ("f294", st["boxes"]), ("f295", st["box_lines"]), ("f290", st["money_on"])]
    if "names" in st:
        jvm.set(FT_NAMES, st["names"])
    jvm.batch([{"op": "set", "path": FT_PATHS[k], "value": v} for k, v in ops])
    idx = jvm.get(MONEY[1])
    jvm.set(MONEY[0] + [idx], st["money"])


def _text_off(jvm):
    jvm.batch([{"op": "set", "path": FT_PATHS[k], "value": v} for k, v in
               (("f277", 0), ("f291", False), ("f283", [0] * 12), ("f294", [[0] * 17 for _ in range(5)]),
                ("f290", False))])


def part_fieldtext(jvm, g, args):
    """The text pieces of ``method_197`` on the quiet map: the jar's queue after the scene's
    entries (no effects, tint, mini-map, fade or flash) against the model's text entries."""
    goto_map(jvm, args.map2d)
    quiet_field(jvm)
    target_canvas(jvm)
    tag_images(jvm)
    jvm.set(FX_FADE, [0] * len(jvm.get(FX_FADE)))
    jar_const = field_const(jvm)
    n = bad = 0
    try:
        for _ in range(args.n):
            sysmes = synthetic_sysmes(g)
            old = _put_sysmes(jvm, sysmes)
            const, sparse = _resynth(jvm, g, jar_const, FT_CONST,
                                     lambda g, i: g.choice((3, 3, 2, 4, 0)) if i == 111 else
                                     g.choice((0, 0, 1, 2)) if i == 109 else
                                     g.choice((8, 16, 0, 5)) if i in (102, 106, 108) else g.getrandbits(8))
            st = fieldtext_state(g)
            _text_off(jvm)
            jvm.set(FT_PATHS["f319"], st["timer"][3])
            base, _ = draw_field(jvm)
            _set_fieldtext(jvm, st)
            got, err = {}, False
            if st.get("setmsg"):
                try:
                    jvm.call(*SET_MESSAGE, *st["setmsg"])
                    got["msg"] = [jvm.get(FT_PATHS["f283"]), jvm.get(FT_PATHS["f284"]), jvm.get(FT_PATHS["f285"])]
                except J.OracleError:
                    err = True
            if not err:
                try:
                    view, _lst = draw_field(jvm)
                except J.OracleError:
                    err = True
            _restore_sysmes(jvm, old)
            if err:
                got["err"] = True
            else:
                if view[:len(base)] != base:
                    print("fieldtext: the scene's entries changed between the two draws")
                got["queue"] = view[len(base):]
            exp = SV.fieldtext_model(st, const, sysmes)
            _keep("fieldtext", {"state": st, "const": sparse, "sysmes": sysmes}, got, exp)
            n += 1
            bad += _report("fieldtext", got, exp, args, f"msg {st['msg']} timer {st['timer']}")
    finally:
        _restore_const(jvm, jar_const)
        _text_off(jvm)
    return n, bad


MINI_ALPHA, MINI_RECTS, MINI_IMAGE = ["i", "K:I"], ["i", "r:[[I"], ["i", "L:I"]   # class_10.field_423 / 425 / 426
EVENT_RECS = ["i", "b:[[B"]                          # class_10.field_379
COND_SIZES = ["i", "P:[I"]                           # class_10.field_391 (method_446's condition sizes)
MINI_EXPORT = {"vectors": None, "caps": {"image": 120, "draw": 240, "view": 120}}
EV_APPEARS = ("i", "a", "([B)Z")                      # class_10.method_446
EV_POSITION = ("i", "b", "([B)I")                     # class_10.method_452


def _mini_classes(jvm):
    """Layer 0's mini-map class per cell (``method_268(0, x, y)[9]``), as the jar reads it."""
    W, H = jvm.get(MAP_SIZE[0]), jvm.get(MAP_SIZE[1])
    cells = jvm.get(CELLS, depth=2)
    recs = jvm.get(CHIP_RECORDS, depth=3)
    flags = jvm.get(MAP_FLAGS)

    def cls(x, y):
        chip = (cells[0][y * W + x] & 0xFFFF) if flags & 1 and cells and cells[0] is not None else 0
        return recs[chip >> 8][chip & 0xFF][9]
    return W, H, cls


def _no_conditions(jvm):
    """Every event without appearance conditions (``method_446``'s six present bytes 0), so
    that its appearance is synthetic too (``--minimap-export``)."""
    sizes = jvm.get(COND_SIZES)
    for k in range(jvm.get(EVENTS_N[0])):
        path = EVENT_RECS + [k]
        if jvm.get(path, depth=0) is None:
            continue
        p = 9
        for j in range(6):
            jvm.set(path + [p], 0)
            p += 1 + sizes[j]


def _mini_keep(vec, expect):
    v = MINI_EXPORT["vectors"]
    if sum(1 for x in v if x["family"] == vec["family"]) >= MINI_EXPORT["caps"][vec["family"]]:
        return
    from ffd.mobile import minimap as MMP
    vec = dict(vec, expect=expect)
    ok, mine = MMP.replay(json.loads(json.dumps(vec)))
    if not ok:
        raise SystemExit(f"minimap.replay disagrees with the jar: {vec} {mine}")
    v.append(json.loads(json.dumps(vec)))


def _mini_events(jvm, g, W, H, synth=False):
    """The map's events with random colours, sizes and places, and each one's appearance and
    position from the jar (``method_446`` / ``method_452``; a throw kept as None).  Most get
    +7 set — the place from the record: on the quiet field an event chara's lookup finds no
    chara (the charas are switched off) and ``method_452`` throws."""
    n = jvm.get(EVENTS_N[0])
    out = []
    for k in range(n):
        path = EVENT_RECS + [k]
        rec = jvm.get(path, depth=1)
        if rec is None:
            continue
        for b, vals in ((47, (0, 2, 3, 5, 7, 1, 4, 6) * 4 + (-1,)), (4, (1, 2, 3, 0)), (5, (1, 2, 3, 0)),
                        (7, (1, 1, 1, 1, 1, 1, 1, 1, 1, 0)), (2, (g.randrange(max(W, 1)), 0, W - 1)),
                        (3, (g.randrange(max(H, 1)), 0, H - 1)), (46, (0, 1, 2))):
            if synth:                                       # every byte the draw reads synthetic
                v = g.choice(tuple(x for x in vals if x != -1) if b == 47 else vals)
                if b == 7:
                    v = 1
            else:
                v = g.choice(vals + (rec[b],))
            jvm.set(path + [b], v)
            rec[b] = v
        try:
            appears = bool(jvm.call(*EV_APPEARS, {"path": path}, depth=0)["ret"])
        except J.OracleError:
            appears = False
        try:
            pos = jvm.call(*EV_POSITION, {"path": path}, depth=0)["ret"]
        except J.OracleError:
            pos = None
        out.append((rec, appears, pos))
    return out


def _mini_image_vectors(jvm, g, W, H, args):
    """Synthetic pictures (``--minimap-export``): a size within the map's, every cell a chip of
    sheet 0 in 0..15, those chips' classes, the palette and the class → index bytes random;
    ``method_498``, the picture drawn over :data:`ffd.mobile.minimap.MARK` (MD5 of the target).
    Changes the map's cells: last thing on a map."""
    from ffd.mobile import minimap as MMP
    G = "com.nttdocomo.ui.Graphics"
    k = 0
    for _ in range(max(1, args.n // 20)):
        w, h = g.randint(1, max(W, 1)), g.randint(1, max(H, 1))
        jvm.set(MAP_SIZE[0], w)
        jvm.set(MAP_SIZE[1], h)
        chips = [g.randrange(16) for _ in range(w * h)]
        cells = jvm.get(CELLS + [0], depth=1)
        for i, c in enumerate(chips):
            cells[i] = c
        jvm.set(CELLS + [0], cells)
        classes = [g.randrange(16) for _ in range(16)]
        for c in range(16):
            jvm.set(CHIP_RECORDS + [0, c, 9], classes[c])
        npal = g.choice((1, 2, 4, 9, 16))
        const = {"170": npal}
        for i in range(171, 171 + 3 * npal):
            const[str(i)] = g.randint(0, 255)
        for i in range(177, 177 + 16):
            const[str(i)] = g.randrange(npal + 1) if g.random() < 0.9 else g.randrange(256)
        for i, v in const.items():
            jvm.set(CONST + [int(i)], v - 256 if v > 127 else v)
        jerr = False
        try:
            jvm.call("i", "h", "()I", depth=0)            # method_498
            mark = DQ.color_of_rgb(*MMP.MARK, 255)
            jvm.call(G, "setColor", "(I)V", mark, self_obj={"h": "tg"}, depth=0)
            jvm.call(G, "fillRect", "(IIII)V", 0, 0, 240, 320, self_obj={"h": "tg"}, depth=0)
            jvm.call(G, "drawImage", "(Lcom/nttdocomo/ui/Image;II)V", {"path": IMG_SLOTS + [MMP.SLOT]}, 0, 0,
                     self_obj={"h": "tg"}, depth=0)
            got = {"md5": jvm.request("pixels", store="tgimg", digest=True)["md5"], "err": False}
        except J.OracleError:
            jerr = True
            got = {"err": True}
        vec = {"family": "image", "case": {"W": w, "H": h, "flags": jvm.get(MAP_FLAGS) & 1, "chips": chips,
                                           "classes": classes, "const": const}}
        ok, mine = MMP.replay(dict(vec, expect=got))
        k += 1
        if not ok:
            _report("minimap image (synthetic)", got, mine, args, f"{w}x{h}")
            continue
        _mini_keep(vec, got)
    jvm.set(MAP_SIZE[0], W)
    jvm.set(MAP_SIZE[1], H)
    return k


def part_minimap(jvm, g, args):
    """The mini-map: the image ``method_498`` builds at map load (palette slot 61, its pixels),
    the view ``method_180`` keeps around the camera chara (``field_424``) and ``method_197`` with
    the mini-map on (map flag 512, ``j.field_978``) — random views, opacities, wrap flags, event
    colours and sizes — on 2D, far-backdrop and world maps."""
    from ffd.mobile import minimap as MMP
    target_canvas(jvm)
    n = bad = 0
    stats = collections.Counter()
    for mid in _frame_maps(args) + [101, 103, 104, 105, 106]:
        try:
            present, names_3d, is3d = _setup_map(jvm, mid)
        except (RuntimeError, J.OracleError):
            continue
        # -- the image: method_498 again on random palettes and classes (the picture of the map
        # load is not rebuilt when scripts change cells afterwards) --
        const0 = list(jvm.get(CONST))
        recs = jvm.get(CHIP_RECORDS, depth=3)
        if g.random() < 0.8:
            npal = g.choice((1, 2, 4, 9, 16))
            jvm.set(CONST + [170], npal)
            for k in range(171, 171 + 3 * npal):
                jvm.set(CONST + [k], g.randint(-128, 127))
            for k in range(177, 177 + 16):
                jvm.set(CONST + [k], g.randrange(npal + 1))
            for sh, sheet in enumerate(recs or []):
                for c, rec in enumerate(sheet or []):
                    if rec is not None and g.random() < 0.5:
                        jvm.set(CHIP_RECORDS + [sh, c, 9], g.randrange(16))
        jvm.call("i", "h", "()I", depth=0)                  # method_498
        W, H, cls = _mini_classes(jvm)
        if jvm.get(IMG_SLOTS + [MMP.SLOT], depth=0) is not None:
            # drawn on the target over a marker colour (index 0 is transparent): the top left
            # 240 x 320 of the picture
            G = "com.nttdocomo.ui.Graphics"
            mark = DQ.color_of_rgb(255, 0, 255, 255)
            jvm.call(G, "setColor", "(I)V", mark, self_obj={"h": "tg"}, depth=0)
            jvm.call(G, "fillRect", "(IIII)V", 0, 0, 240, 320, self_obj={"h": "tg"}, depth=0)
            jvm.call(G, "drawImage", "(Lcom/nttdocomo/ui/Image;II)V", {"path": IMG_SLOTS + [MMP.SLOT]}, 0, 0,
                     self_obj={"h": "tg"}, depth=0)
            tw, th, rgb = jvm.pixels("tgimg")
            vw, vh = min(W, tw), min(H, th)
            got_px = b"".join(rgb[3 * tw * y:3 * (tw * y + vw)] for y in range(vh))
            err = None
            try:
                exp_px = MMP.image_rgb(vw, vh, cls, field_const(jvm), transparent=(255, 0, 255))
            except IndexError as e:
                err, exp_px = type(e).__name__, b""
            n += 1
            bad += _report("minimap image", {"rgb": got_px.hex()}, {"rgb": None if err else exp_px.hex()}, args,
                           f"map {mid} {W}x{H}")
        flags0 = jvm.get(MAP_FLAGS)
        for _ in range(max(1, args.n // 10)):
            # -- the view (method_180) --
            flags = flags0
            if is3d:                                        # the view moves on the 3D field only
                cam_i = jvm.get(CAMERA)
                vW, vH = W, H
                if MINI_EXPORT["vectors"] is not None:      # a synthetic size for the vector
                    vW, vH = g.randint(1, max(W, 1)), g.randint(1, max(H, 1))
                    jvm.set(MAP_SIZE[0], vW)
                    jvm.set(MAP_SIZE[1], vH)
                for k, v in ((3, g.randint(-2, vW + 2)), (4, g.randint(-2, vH + 2))):
                    if g.random() < 0.5 or vW != W:
                        jvm.set(FX_CHARAS + [cam_i, k], v)
                try:
                    jvm.call(*FIELD_UPDATE)
                except J.OracleError:
                    jvm.set(MAP_SIZE[0], W)
                    jvm.set(MAP_SIZE[1], H)
                    _setup_map(jvm, mid)
                    continue
                jvm.set(MAP_SIZE[0], W)
                jvm.set(MAP_SIZE[1], H)
                if jvm.get(MODE) != 0x20000:
                    _setup_map(jvm, mid)
                    continue
                cam = jvm.get(FX_CHARAS + [jvm.get(CAMERA)], depth=1)
                got_v = {"view": jvm.get(MINI_VIEW)}
                exp_v = {"view": MMP.move(vW, vH, jvm.get(MAP_FLAGS), cam[3], cam[4])}
                n += 1
                bad += _report("minimap view", got_v, exp_v, args, f"map {mid} flags {flags:#x} cam {cam_i}")
                if MINI_EXPORT["vectors"] is not None and got_v == exp_v:
                    _mini_keep({"family": "view", "case": {"W": vW, "H": vH, "flags": jvm.get(MAP_FLAGS) & (
                        MMP.LOOP_X | MMP.LOOP_Y), "cx": cam[3], "cy": cam[4]}}, got_v)
            # -- the draw (method_197); the wrap flags at random (only the draw reads them here) --
            loops = g.choice((0, 0, MMP.LOOP_X, MMP.LOOP_Y, MMP.LOOP_X | MMP.LOOP_Y))
            jvm.set(MAP_FLAGS, (jvm.get(MAP_FLAGS) | MMP.FLAG_MINIMAP) ^ loops)
            jvm.set(MINIMAP_ON, 1)
            view = jvm.get(MINI_VIEW)
            k = g.random()
            if k < 0.5:                                      # where the field update would put it
                view = MMP.move(W, H, jvm.get(MAP_FLAGS), g.randint(-3, W + 3), g.randint(-3, H + 3))
            elif k < 0.8:
                view = [g.choice((v, v + g.randint(-90, 90), -1, 0, W, H, W + 3)) for v in view]
            jvm.set(MINI_VIEW, view)
            alpha = g.choice((100, 100, 62, 0, 50, 1, g.randint(0, 100)))
            jvm.set(MINI_ALPHA, alpha)
            rects = [[g.randint(-5, 5) for _ in range(6)] for _ in range(4)]
            jvm.set(MINI_RECTS, rects)
            image = jvm.get(MINI_IMAGE)
            synth = MINI_EXPORT["vectors"] is not None
            dW, dH = W, H
            if synth:                                       # a smaller synthetic size, colours, conditions
                dW, dH = g.randint(1, max(W, 1)), g.randint(1, max(H, 1))
                jvm.set(MAP_SIZE[0], dW)
                jvm.set(MAP_SIZE[1], dH)
                for k in range(182, 182 + 3 * 8 + 4):
                    jvm.set(CONST + [k], g.randint(-128, 127))
                _no_conditions(jvm)
            evs = _mini_events(jvm, g, dW, dH, synth)
            player = jvm.get(PLAYER, depth=1)
            if synth:
                for k, v in ((3, g.randint(-2, dW + 2)), (4, g.randint(-2, dH + 2))):
                    jvm.set(PLAYER + [k], v)
                    player[k] = v
            if g.random() < 0.3:
                player[18] ^= 2048
                jvm.set(PLAYER + [18], player[18])
            mstate = MMP.MiniMapState(dW, dH, jvm.get(MAP_FLAGS), view, rects, alpha, image, field_const(jvm),
                                      evs, player)
            hurt = jar_hurt(jvm)
            s = jar_scene(jvm, present, names_3d)
            fx = FS.FieldFx(jvm.get(FX_FADE), jvm.get(FX_SHAKE))
            rec, q = DQ.Recorder(), DQ.DrawQueue()
            err = None
            try:
                FF.draw_frame(s, fx, rec, q, "target", hurt=hurt, overlays=("minimap",), minimap=mstate)
            except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull) as e:
                err = type(e).__name__
            names = sprite_names(jvm)
            jvm.call(*Q_RESET)
            jvm.glog(on=True)
            jerr = False
            try:
                jvm.call(*FIELD_DRAW, {"h": "tg"})
            except J.OracleError:
                jerr = True
            lst = jvm.glog(on=False)
            got = {"err": jerr, "list": lst, "queue": queue_view(jvm, names), "rects": jvm.get(MINI_RECTS)}
            exp = {"err": err is not None, "list": rec.calls, "queue": q.view(), "rects": mstate.rects}
            n += 1
            bad += _report("minimap draw", got, exp, args, f"map {mid} view {view} alpha {alpha}")
            if synth:
                const = field_const(jvm)
                vec = {"family": "draw", "case": {
                    "W": dW, "H": dH, "flags": jvm.get(MAP_FLAGS) & (MMP.LOOP_X | MMP.LOOP_Y), "view": view,
                    "rects": rects, "alpha": alpha, "image": image,
                    "const": {str(k): const[k] for k in range(182, 182 + 3 * 8 + 4)},
                    "events": [[r[4] & 255, r[5] & 255, r[7] & 255, r[47] & 255, bool(a), p] for r, a, p in evs],
                    "player": [player[3], player[4], player[18] & 2048]}}
                if got == exp and not jerr:                 # (a throw may come from another part of the frame)
                    _mini_keep(vec, {"err": False, "entries": [e for e in got["queue"] if e[1] == MMP.PRIO],
                                     "rects": got["rects"]})
                jvm.set(MAP_SIZE[0], W)
                jvm.set(MAP_SIZE[1], H)
            for e in q.view():
                if e[1] == MMP.PRIO:
                    stats[("fill", "image", "other")[0 if e[0] == 5 else 1 if e[0] == 3 else 2]] += 1
            stats["err:" + str(err)] += err is not None
            stats["3d"] += is3d
            jvm.set(MINIMAP_ON, 0)
            jvm.set(MAP_FLAGS, flags0)
        if MINI_EXPORT["vectors"] is not None and not is3d:
            n += _mini_image_vectors(jvm, g, W, H, args)
        jvm.set(CONST, const0)
    print("minimap:", dict(stats))
    return n, bad


SENT_BOXES, SENT_ON, SENT_LINES = ["i", "d:[[I"], ["i", "c:Z"], ["i", "a:[[Ljava/lang/String;"]   # field_294 / 293 / 295
FIELD_MSGS = ["i", "b:[Ljava/lang/String;"]           # class_10.field_286 (the map's messages)
SENT_SETUP = ("i", "a", "([B)[I")                     # class_10.method_322
KEYS = ["j", "G:I"]                                   # class_20.field_886
SENT_EXPORT = {"vectors": None, "caps": {"setup": 200, "move": 200}}


def _syn_text(g):
    words = ["Hi", "Bartz", "the", "crystal", "3", "?", "!!", "Lenna", "あい", "...", "x"]
    out = []
    for _ in range(g.choice((1, 1, 2, 3, 5))):
        out.append(" ".join(g.choice(words) for _ in range(g.randint(1, 4))))
    s = "\n".join(out)
    return s + "\n" if g.random() < 0.1 else s


def _syn_boxes(g):
    boxes = []
    idle = g.random() < 0.12                          # every box off: the all-clear and its trigger
    for _ in range(5):
        if idle or g.random() < 0.5:
            boxes.append([0] * 17)
            continue
        st = g.choice((1, 2, 3))
        v = [st, g.choice((st, st, 0, 1, 2, 3)), g.randint(0, 8), g.randint(1, 4), g.choice((0, 1, 3, 6)),
             g.choice((0, 1, 4, 9)), g.choice((0, 1, 3, 5)), g.choice((0, 1, 2)), g.choice((0, 1, 2)), g.choice((0, 2)),
             g.randint(0, 200), g.randint(0, 300), g.randint(0, 200), g.randint(0, 100), g.getrandbits(24),
             g.getrandbits(24), g.getrandbits(3)]
        boxes.append(v)
    return boxes


def part_sentence(jvm, g, args):
    """The text boxes: ``method_322`` (op 0x01's setup) on synthetic records and messages, and
    the boxes' state machine in ``method_180`` (with and without the keys) on synthetic boxes."""
    from ffd.mobile import sentence as SN
    goto_map(jvm, args.map2d)
    quiet_field(jvm)
    overlays_off(jvm)
    n = bad = 0
    msgs0 = jvm.get(FIELD_MSGS, depth=1)
    n_syn = min(len(msgs0), 8) if msgs0 else 0
    if n_syn == 0:
        print("sentence: the map has no messages; skipped")
        return 0, 0
    for _ in range(args.n):
        syn = [_syn_text(g) for _ in range(n_syn)]
        for k, t in enumerate(syn):
            jvm.set(FIELD_MSGS + [k], t)
        boxes = _syn_boxes(g)
        on = g.random() < 0.8
        jvm.set(SENT_BOXES, boxes)
        jvm.set(SENT_ON, on)
        if g.random() < 0.5:                          # -- the setup --
            rec = [g.randint(-128, 127) for _ in range(21)]
            ident = g.randrange(n_syn)
            rec[1], rec[2] = ident >> 8, ident & 255
            rec[3] = g.choice((0, 1, 5, 30, -1))
            rec[4] = g.choice((0, 0, 1, 10, 60))
            rec[5] = g.choice((0, 1, 2, 2))
            rec[14] = g.choice((0, 0, 1, rec[14]))    # the flag byte (bit 0 of [16])
            jerr = False
            try:
                r = jvm.call(*SENT_SETUP, rec, depth=1)["ret"]
            except J.OracleError:
                jerr, r = True, None
            mb = [list(v) for v in boxes]
            ml = [None] * 5
            err = None
            try:
                k = SN.setup(mb, ml, rec, lambda i: syn[i])
            except (ZeroDivisionError, IndexError) as e:
                err, k = type(e).__name__, None
            got = {"err": jerr, "ret": r, "boxes": jvm.get(SENT_BOXES), "on": jvm.get(SENT_ON),
                   "lines": None if r is None else jvm.get(SENT_LINES + [mb and (k if k is not None else 0)], depth=1)}
            exp = {"err": err is not None, "ret": None if k is None else mb[k], "boxes": mb, "on": True,
                   "lines": None if k is None else ml[k]}
            n += 1
            bad += _report("sentence setup", got, exp, args, f"rec {rec}")
            if SENT_EXPORT["vectors"] is not None and got == exp and not jerr:
                _sent_keep({"family": "setup", "case": {"boxes": boxes, "rec": rec, "messages": syn}, "expect": exp})
        else:                                         # -- the state machine --
            key = g.random() < 0.3
            jvm.set(KEYS, SN.KEY_MASK if key else 0)
            _set_triggers(jvm, [])                    # (method_439 drops a trigger when 32 are queued)
            jerr = False
            try:
                jvm.call(*FIELD_UPDATE)
            except J.OracleError:
                jerr = True
            if jvm.get(MODE) != 0x20000:
                goto_map(jvm, args.map2d)
                quiet_field(jvm)
                overlays_off(jvm)
                continue
            mb = [list(v) for v in boxes]
            on2, trig = SN.move(mb, on, key)
            got = {"err": jerr, "boxes": jvm.get(SENT_BOXES), "on": jvm.get(SENT_ON),
                   "trigger": [SN.TRIGGER_DONE, 0] in _triggers(jvm)}
            exp = {"err": False, "boxes": mb, "on": on2, "trigger": trig}
            n += 1
            bad += _report("sentence move", got, exp, args, f"on {on} key {key} boxes {boxes}")
            if SENT_EXPORT["vectors"] is not None and got == exp and not jerr:
                _sent_keep({"family": "move", "case": {"boxes": boxes, "on": on, "key": key}, "expect": exp})
            jvm.set(KEYS, 0)
    for k in range(n_syn):
        jvm.set(FIELD_MSGS + [k], msgs0[k])
    return n, bad


def _sent_keep(vec):
    from ffd.mobile import sentence as SN
    v = SENT_EXPORT["vectors"]
    if sum(1 for x in v if x["family"] == vec["family"]) >= SENT_EXPORT["caps"][vec["family"]]:
        return
    ok, mine = SN.replay(json.loads(json.dumps(vec)))
    if not ok:
        raise SystemExit(f"sentence.replay disagrees with the jar: {vec} {mine}")
    v.append(json.loads(json.dumps(vec)))


SK_PENDING, SK_SHOWN, SK_O, SK_WANT = (["j", "L:I"], ["j", "M:I"]), ["j", "p:[I"], ["j", "O:I"], ["j", "d:Z"]
SK_VOLUME, SK_DELAY, SK_TABLE = ["j", "b:I"], ["j", "Q:I"], ["j", "b:[Ljava/lang/String;"]
FIELD_U = ["i", "u:I"]
SK_EXPORT = {"vectors": None, "caps": {"request": 200, "frame": 200, "other": 60}}


def _sk_preds(jvm):
    """The field predicates the soft-key request reads (``i.n``, ``i.g(player)``, ``i.q``,
    ``i.m``, ``i.d(player)``, ``i.g()``), asked of the jar before the frame."""
    c = lambda name, desc, *a: bool(jvm.call("i", name, desc, *a)["ret"])
    pl = {"path": ["i", "k:[I"]}
    menu_ok = c("n", "()Z") and not c("g", "([I)Z", pl) and not c("q", "()Z")
    examine = c("m", "()Z") and c("d", "([I)Z", pl)
    return menu_ok, examine, c("g", "()Z")


def _sk_keep(vec):
    from ffd.mobile import soft_keys as SK
    v = SK_EXPORT["vectors"]

    def kind(x):                                      # (the other mode families have a quota of their own)
        return "other" if x["family"] == "request" and x["case"]["mode"] >> 16 != 2 else x["family"]
    if v is None or sum(1 for x in v if kind(x) == kind(vec)) >= SK_EXPORT["caps"][kind(vec)]:
        return
    ok, mine = SK.replay(json.loads(json.dumps(vec)))
    if not ok:
        raise SystemExit(f"soft_keys.replay disagrees with the jar: {vec} {mine}")
    v.append(json.loads(json.dumps(vec)))


def part_softkeys(jvm, g, args):
    """The soft keys: ``method_180``'s request (called directly, every mode family, ``field_u``
    and ``j.O``), and whole frames on the quiet field (the request, the sound label with and
    without the left soft key, the latch against random shown labels, the save countdown)."""
    from ffd.mobile import soft_keys as SK
    goto_map(jvm, args.map2d)
    quiet_field(jvm)
    overlays_off(jvm)
    table = jvm.get(SK_TABLE, depth=1)
    n = bad = 0
    jvm.request("softlabels")
    tail = int(args.n * 0.85)
    for i in range(args.n):
        if i % 2 == 0 or i >= tail:                        # -- the request alone --
            mode = g.choice((0x20000, 0x20000, 0x20000, 0x20101, 0x20102, 0x20100, 0x20000))
            if i >= tail:                                  # (other mode families leave other screens' labels
                mode = g.choice((0x30000, 0x60000, 0x10000, 0x40000, mode))   # asked for: the run's end only)
            o = g.choice((3, 3, 3, 2))
            u = g.choice((0, 1, 1, 3))
            pend = [g.choice((-1, 0, 4, 9)), g.choice((-1, 0, 1, 4))]
            jvm.set(MODE, mode); jvm.set(MODE_NEXT, mode)
            jvm.set(FIELD_U, u); jvm.set(SK_O, o)
            jvm.set(SK_PENDING[0], pend[0]); jvm.set(SK_PENDING[1], pend[1]); jvm.set(SK_WANT, False)
            try:
                menu_ok, examine, choice = _sk_preds(jvm)
                jvm.call(*FIELD_UPDATE)
            except J.OracleError:
                goto_map(jvm, args.map2d); quiet_field(jvm); overlays_off(jvm)
                continue
            case = {"o": o, "mode": mode, "u": u, "menu_ok": menu_ok, "examine": examine, "choice": choice,
                    "pending": pend}
            got = {"pending": [jvm.get(SK_PENDING[0]), jvm.get(SK_PENDING[1])], "want": bool(jvm.get(SK_WANT))}
            exp = SK.model_vector({"family": "request", "case": case})
            n += 1
            bad += _report("softkeys request", got, exp, args, f"case {case}")
            if got == exp:
                _sk_keep({"family": "request", "case": case, "expect": exp})
            jvm.set(SK_O, 3)
            if jvm.get(MODE) != 0x20000 or mode != 0x20000:
                goto_map(jvm, args.map2d); quiet_field(jvm); overlays_off(jvm)
        else:                                              # -- a whole frame --
            u = g.choice((0, 1, 1, 3))
            shown = [g.choice((0, 4, 5, 6, 7, 8, 17, 99)), g.choice((0, 1, 4, 99))]
            pend = [g.choice((-1, 0, 6)), g.choice((-1, 4))]
            vol, delay = g.randrange(4), g.choice((0, 0, 1, 2, 15))
            pressed = g.random() < 0.35
            jvm.set(FIELD_U, u)
            jvm.set(SK_SHOWN + [0], shown[0]); jvm.set(SK_SHOWN + [1], shown[1])
            jvm.set(SK_PENDING[0], pend[0]); jvm.set(SK_PENDING[1], pend[1])
            jvm.set(SK_VOLUME, vol); jvm.set(SK_DELAY, delay); jvm.set(SK_WANT, False)
            try:
                menu_ok, examine, choice = _sk_preds(jvm)
            except J.OracleError:
                continue
            jvm.request("softlabels")
            jvm.step(1, input=[[0, None, [J.KEY_SOFT1]]] if pressed else None)
            calls = jvm.request("softlabels")
            if jvm.get(MODE) != 0x20000:
                goto_map(jvm, args.map2d); quiet_field(jvm); overlays_off(jvm)
                continue
            case = {"o": 3, "mode": 0x20000, "u": u, "menu_ok": menu_ok, "examine": examine, "choice": choice,
                    "pending": pend, "shown": shown, "volume": vol, "delay": delay, "pressed": pressed}
            exp = SK.frame(case)
            got = {"calls": [[c["key"], c["label"]] for c in calls], "shown": jvm.get(SK_SHOWN, depth=1),
                   "volume": jvm.get(SK_VOLUME), "delay": jvm.get(SK_DELAY)}
            want = {"calls": [[k, table[v] if 0 <= v < len(table) else None] for k, v in exp["calls"]],
                    "shown": exp["shown"], "volume": exp["volume"], "delay": exp["delay"]}
            n += 1
            bad += _report("softkeys frame", got, want, args, f"case {case}")
            if got == want:
                _sk_keep({"family": "frame", "case": case, "expect": exp})
    return n, bad


PARTS = {"queue": part_queue, "ops": part_ops, "update": part_update, "draw": part_draw,
         "encount": part_encount, "far": part_far, "layers": part_layers, "charas": part_charas,
         "world": part_world, "boards": part_boards, "update3d": part_update3d, "palette": part_palette,
         "frame": part_frame, "capture": part_capture, "transition": part_transition, "view": part_view,
         "text": part_text, "fieldtext": part_fieldtext, "minimap": part_minimap,
         "sentence": part_sentence, "softkeys": part_softkeys}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jar", default=None)
    ap.add_argument("--sp", default="Chapter3")
    ap.add_argument("--part", default="queue")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=20261020)
    ap.add_argument("--show", type=int, default=5)
    ap.add_argument("--export", default=None, metavar="FILE",
                    help="also write the synthetic cases that matched as conformance vectors "
                         "(parts queue, ops, update, draw, encount, palette, transition)")
    ap.add_argument("--softkeys-export", default=None, metavar="FILE",
                    help="part softkeys: write synthetic soft-key vectors (requests and frames; label ids only)")
    ap.add_argument("--sentence-export", default=None, metavar="FILE",
                    help="part sentence: write synthetic text-box vectors (setups and state machine frames)")
    ap.add_argument("--minimap-export", default=None, metavar="FILE",
                    help="part minimap: write synthetic mini-map vectors (pictures and draws)")
    ap.add_argument("--map2d", type=int, default=100, help="a 2D map of the chapter")
    ap.add_argument("--map3d", type=int, default=1, help="a world map of the chapter")
    ap.add_argument("--map-far", type=int, default=2,
                    help="a map with a far background (Chapter3: the world maps 1 and 2; 3, 10 and 301 start an "
                         "event on their first update)")
    args = ap.parse_args(argv)
    g = random.Random(args.seed)
    total = bad = 0
    if args.export:
        EXPORT["vectors"] = []
    if args.minimap_export:
        MINI_EXPORT["vectors"] = []
    if args.sentence_export:
        SENT_EXPORT["vectors"] = []
    if args.softkeys_export:
        SK_EXPORT["vectors"] = []
    with _jvm(args) as jvm:
        reach_field(jvm, args.sp)
        for part in args.part.split(","):
            n, b = PARTS[part](jvm, g, args)
            print(f"{part}: {n} cases, {b} mismatches")
            total += n
            bad += b
    if args.softkeys_export:
        if bad:
            raise SystemExit("mismatches: no soft-key vectors written")
        from ffd.mobile import soft_keys as SK
        out = {"schema": SK.SCHEMA,
               "about": "Synthetic field states (mode, field_u, the field predicates' answers, pending and shown "
                        "label ids, volume, save delay, the left soft key) and the soft-key requests / setSoftLabel "
                        "calls the user's FFL Mobile jar made (tools/mobile_screen_oracle.py --part softkeys "
                        "--softkeys-export); label ids only, no text. Replay: ffd.mobile.soft_keys.replay.",
               "seed": args.seed, "chapter": args.sp, "vectors": SK_EXPORT["vectors"]}
        with open(args.softkeys_export, "w") as fh:
            json.dump(out, fh, separators=(",", ":"))
        fams = collections.Counter(v["family"] for v in SK_EXPORT["vectors"])
        print(f"wrote {args.softkeys_export}: {len(SK_EXPORT['vectors'])} vectors {dict(fams)}")
    if args.sentence_export:
        if bad:
            raise SystemExit("mismatches: no text-box vectors written")
        from ffd.mobile import sentence as SN
        out = {"schema": SN.SCHEMA,
               "about": "Synthetic text-box states, op 0x01 records and messages written into the user's FFL Mobile "
                        "jar, and the boxes / lines its code produced (tools/mobile_screen_oracle.py --part sentence "
                        "--sentence-export). No game data. Replay: ffd.mobile.sentence.replay.",
               "seed": args.seed, "chapter": args.sp, "vectors": SENT_EXPORT["vectors"]}
        with open(args.sentence_export, "w") as fh:
            json.dump(out, fh, separators=(",", ":"))
        fams = collections.Counter(v["family"] for v in SENT_EXPORT["vectors"])
        print(f"wrote {args.sentence_export}: {len(SENT_EXPORT['vectors'])} vectors {dict(fams)}")
    if args.minimap_export:
        if bad:
            raise SystemExit("mismatches: no mini-map vectors written")
        from ffd.mobile import minimap as MMP
        out = {"schema": MMP.SCHEMA,
               "about": "Synthetic mini-map states (sizes, views, rectangles, opacities, colours, event bytes, the "
                        "player, chips / classes / palettes of the picture) written into the user's FFL Mobile jar, "
                        "and the queue entries / picture its code produced (tools/mobile_screen_oracle.py --part "
                        "minimap --minimap-export). No game data. Replay: ffd.mobile.minimap.replay.",
               "seed": args.seed, "chapter": args.sp, "vectors": MINI_EXPORT["vectors"]}
        with open(args.minimap_export, "w") as fh:
            json.dump(out, fh, separators=(",", ":"))
        fams = collections.Counter(v["family"] for v in MINI_EXPORT["vectors"])
        print(f"wrote {args.minimap_export}: {len(MINI_EXPORT['vectors'])} vectors {dict(fams)}")
    if args.export:
        if bad:
            raise SystemExit("mismatches: no vectors written")
        out = {"schema": SV.SCHEMA,
               "about": "Synthetic draw-queue programs, effect words, palette banks, transition states and "
                        "field_constant bytes, written into the user's FFL Mobile jar, and what its code did "
                        "with them under the JVM oracle (tools/mobile_screen_oracle.py --export). No game "
                        "data. Replay: ffd.mobile.screen_vectors, tests/test_mobile_screen.py.",
               "seed": args.seed, "chapter": args.sp, "vectors": EXPORT["vectors"]}
        with open(args.export, "w") as fh:
            json.dump(out, fh, separators=(",", ":"))
        fams = collections.Counter(v["family"] for v in EXPORT["vectors"])
        print(f"wrote {args.export}: {len(EXPORT['vectors'])} vectors {dict(fams)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
