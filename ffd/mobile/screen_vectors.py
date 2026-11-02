"""Replay of the jar-recorded Mobile field-screen vectors
(``tests/fixtures/mobile_screen_vectors.json``, schema ``fforacle.mobile.screen/1``).

Every vector holds **synthetic** inputs — random draw-queue programs, effect words, palette
banks, transition states, and the few ``field_constant`` bytes a routine reads, made up by the
harness and written into the jar before the run — and what the original jar did with them
under the JVM oracle (``tools/mobile_screen_oracle.py --export``).  Nothing is read from a
map or a scratchpad: the routines that draw map data (far, layers, charas, the 3D view, the
frame, the capture, the view switch) are checked against the jar only (the oracle tier).

Families (``vec["family"]``):

* ``queue`` — ``class_0`` entry points (``ops``), the queue view and the replay into an
  off-screen target (``present``: the image names that exist; ``origin``); ``view_only``
  vectors add the text, window and icon entry points and compare the queue alone (those kinds
  draw through helpers outside the model);
* ``ops`` — screen ops 0x2a / 0x2b / 0x2c / 0x2e / 0x74 / 0x43 / 0x72 / 0x6e through the
  event dispatcher on a synthetic state (``const``: the bytes the clamps read);
* ``update`` — the fade, flash and shake of ``method_180`` (``seed``: the game's Random);
* ``fills`` — the tint, fade and flash fills of ``method_197`` (``hurt``, const[104]);
* ``encount`` — ``method_181`` in mode 0x40001 (flag 2 off; const 120..128), then the mode's
  update (``tick``: the frame and the next mode);
* ``palette`` — a program of ``class_2`` palette calls on a synthetic bank;
* ``palette_op`` — ops 0x27..0x29 on a bank with synthetic charas, sheets and references;
* ``transition`` — one main-loop frame of a mode transition (the state, whether the mode's
  update ran, the overlay's DoJa calls).

Banks are stored sparsely: ``st`` / ``fx`` as ``{index: value}`` of the nonzero words,
``slots`` as ``{slot: [base, cur, target, palette]}``.
"""

from __future__ import annotations

from typing import Dict, Optional

from ffd.mobile import draw_queue as DQ
from ffd.mobile import field_frame as FF
from ffd.mobile import field_screen as FS
from ffd.mobile import palette_fx as PF
from ffd.mobile import world_map as WM

SCHEMA = "fforacle.mobile.screen/1"
FAMILIES = ("queue", "ops", "update", "fills", "encount", "palette", "palette_op", "transition", "text",
            "fieldtext")
JAVA_ERRORS = ('JavaArithmetic', 'JavaNull')


def _java_error(e: BaseException) -> bool:
    """A Java exception of the models (``ArrayIndexOutOfBounds`` = ``IndexError``,
    ``ArithmeticException``, ``NullPointerException``) — matched by name, so a re-executed
    module's classes count too."""
    return isinstance(e, (IndexError, KeyError)) or type(e).__name__ in JAVA_ERRORS


def const_of(sparse: Dict[str, int], n: int = 256) -> bytes:
    """The ``field_constant`` bytes a vector names (the rest 0)."""
    b = bytearray(n)
    for k, v in sparse.items():
        b[int(k)] = v & 0xFF
    return bytes(b)


# --------------------------------------------------------------------- banks ---
def bank_enc(b: PF.Bank) -> dict:
    slots = {}
    for k in range(PF.SLOTS):
        row = [b.base[k], b.cur[k], b.target[k], b.pal[k]]
        if any(v is not None for v in row):
            slots[str(k)] = [None if v is None else list(v) for v in row]
    return {"st": {str(i): v for i, v in enumerate(b.st) if v},
            "fx": {str(i): v for i, v in enumerate(b.fx) if v}, "slots": slots}


def bank_dec(d: dict) -> PF.Bank:
    b = PF.Bank()
    for i, v in d["st"].items():
        b.st[int(i)] = v
    for i, v in d["fx"].items():
        b.fx[int(i)] = v
    for k, (base, cur, target, pal) in d["slots"].items():
        k = int(k)
        b.base[k], b.cur[k], b.target[k], b.pal[k] = (None if v is None else list(v)
                                                      for v in (base, cur, target, pal))
    return b


# --------------------------------------------------------------------- models ---
def _queue(vec):
    q = DQ.DrawQueue(tuple(vec["origin"]))
    for op in vec["ops"]:
        getattr(q, op[0])(*op[1:])
    view = q.view()
    if vec.get("view_only"):                         # text / window / icon entries: the queue only
        return {"queue": view}
    rec = DQ.Recorder()
    present = set(vec["present"])
    q.flush(rec, "target", screen=False, exists=lambda name: name in present)
    return {"queue": view, "list": rec.calls}


def _ops(vec):
    st = vec["state"]
    fx = FS.FieldFx(st["fade"], st["shake"], st["enc"])
    w = WM.World3D(st["tilt"], st["zoom"], 0, st["fog"], const_of(vec["const"]))
    scroll = list(st["scroll"])
    frame = list(vec["frame"])
    ids = {c[0]: c[1] for c in reversed(st["charas"])}
    try:
        FS.run_op(fx, bytes(vec["op"]), frame, scroll, ids.get, w)
    except Exception as e:                           # noqa: BLE001
        if not _java_error(e):
            raise
        return {"err": True}
    return {"err": False, "fade": fx.fade, "shake": fx.shake, "enc": fx.enc, "scroll": scroll[8:12],
            "frame": frame, "tilt": w.tilt, "zoom": w.zoom, "fog": w.fog_colour}


def _update(vec):
    st = vec["state"]
    fx = FS.FieldFx(st["fade"], st["shake"], triggers=st["trig"], rng=FS.JavaRandom(st["seed"]))
    try:
        FS.update_shake(fx)
        FS.update_fade(fx)
        FS.update_flash(fx)
    except Exception as e:                           # noqa: BLE001
        if not _java_error(e):
            raise
        return {"err": True}
    return {"err": False, "fade": fx.fade, "shake": fx.shake, "trig": fx.triggers, "draws": fx.rng.draws}


def _fills(vec):
    fx = FS.FieldFx(vec["fade"])
    q = DQ.DrawQueue()
    try:
        FS.draw_tint(q, vec["hurt"])
        FS.draw_fade_flash(fx, q, const_of(vec["const"]))
    except Exception as e:                           # noqa: BLE001
        if not _java_error(e):
            raise
        return {"err": True}
    return {"err": False, "fills": [e for e in q.view() if e[0] == 5]}


def _encount(vec):
    fx = FS.FieldFx(enc=vec["enc"], rng=FS.JavaRandom(vec["seed"]))
    rec, q = DQ.Recorder(), DQ.DrawQueue()
    tick = FS.FieldFx(enc=vec["enc"])
    more = FS.encount_tick(tick)
    tick = [tick.enc[1], 0x40001 if more else 0x40002]
    try:
        FS.draw_encount(fx, rec, q, const_of(vec["const"]), screen="target")
    except Exception as e:                           # noqa: BLE001
        if not _java_error(e):
            raise
        return {"err": True, "tick": tick}
    return {"err": False, "list": rec.calls, "queue": q.view(), "draws": fx.rng.draws, "tick": tick}


def _palette(vec):
    b = bank_dec(vec["bank"])
    ret = []
    for step in vec["program"]:
        c, a = step[0], step[1:]
        try:
            r = PF.colours(*a) if c == "colours" else getattr(PF, c)(b, *a)
        except Exception as e:                       # noqa: BLE001
            if not _java_error(e):
                raise
            ret.append("err")
            break
        ret.append(r if c in ("colours", "remaining", "running") else None)
    out = {"ret": ret}
    if "err" not in ret:
        out["bank"] = bank_enc(b)
    return out


def _palette_op(vec):
    b = bank_dec(vec["bank"])
    s = vec["select"]
    sel = PF.Selection([[c[0], c[1]] + [0] * 16 + [c[2]] for c in s["charas"]], s["sheets"], s["refs"],
                       s["ref_base"], s["refresh"])
    frame = list(vec["frame"])
    try:
        PF.run_op(b, sel, bytes(vec["op"]), frame)
    except Exception as e:                           # noqa: BLE001
        if not _java_error(e):
            raise
        return {"err": True}
    return {"err": False, "bits": sel.bits, "refresh": sel.refresh, "frame": frame, "bank": bank_enc(b)}


def _transition(vec):
    t = FF.Transition(**vec["state"])
    ran = FF.step_transition(t)
    q = DQ.DrawQueue(tuple(vec["queue_origin"]))
    FF.draw_transition_overlay(t, q, tuple(vec["origin"]))
    rec = DQ.Recorder()
    if t.on:
        q.flush(rec, "screen", screen=True)
    out = {"state": {k: getattr(t, k) for k in vec["state"]}, "ran": ran}
    if t.on:
        out["overlay"] = rec.calls
    return out




# ------------------------------------------------------------------- text ---
def text_model(ops, sysmes):
    """A ``text`` program: each op's result (a display list for the drawing ops)."""
    from ffd.mobile import text_layout as TL
    sm = {int(k): v for k, v in sysmes.items()}
    out = []
    for op in ops:
        k, a = op[0], list(op[1:])
        try:
            if k in ("draw", "lines", "window"):
                rec = DQ.Recorder()
                if k == "draw":
                    TL.draw_string(rec, "target", *a)
                elif k == "lines":
                    w = a.pop()
                    TL.draw_string_lines(rec, "target", *a, width=w)
                else:
                    TL.draw_window(rec, "target", *a)
                out.append(rec.calls)
            elif k == "width":
                out.append(TL.string_width(*a))
            elif k == "count":
                out.append(TL.count_lines(a[0], a[1], a[2]))
            elif k == "split":
                out.append(TL.split_lines(a[0], a[1], a[2]))
            elif k == "cut":
                out.append(TL.mes_cut(*a))
            elif k == "fmt1":
                out.append(TL.jformat(a[0], [a[1]]))
            elif k == "fmt2":
                out.append(TL.jformat(a[0], [], [a[1], a[2]]))
            elif k == "fmtn":
                out.append(TL.jformat(a[0], a[1], a[2]))
            else:
                out.append(TL.number_string(a[0], a[1], a[2], sm))
        except (IndexError, KeyError, FS.JavaArithmetic):
            out.append("err")
    return out


def fieldtext_model(st, const, sysmes):
    """The text entries ``method_197`` queues for a ``fieldtext`` state."""
    from ffd.mobile import field_text as MFT
    q = DQ.DrawQueue()
    ft = MFT.MobileFieldText(const=const, sysmes={int(k): v for k, v in sysmes.items()}, money=st["money"],
                             timer=st["timer"], map_name=st["map_name"], msg=st["msg"], lines=st["lines"],
                             name=st["name"], choice=st["choice"], choice_ids=st["choice_ids"],
                             choice_texts=st["choice_texts"], boxes=st["boxes"], box_lines=st["box_lines"],
                             money_on=st["money_on"])
    out = {}
    try:
        if st.get("setmsg"):
            a0, a1, *rest = st["setmsg"]
            text = st["choice_texts"][a1] if a0 == 0 else sysmes[str(a1)]
            ft.set_message(text, st["names"][a1] if a0 == 0 else "", *rest)
            out["msg"] = [list(ft.msg), list(ft.lines), ft.name]
    except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull):
        return {"err": True}
    try:
        ft.draw_timer(q)
        ft.draw_map_name(q)
        ft.draw_message(q)
        ft.draw_choice(q)
        ft.draw_boxes(q)
        ft.draw_money(q)
    except (IndexError, KeyError, FS.JavaArithmetic, FS.JavaNull):
        return dict(out, err=True)
    return dict(out, queue=q.view())


def _text(vec):
    return {"out": text_model(vec["ops"], vec["sysmes"])}


def _fieldtext(vec):
    return fieldtext_model(vec["state"], const_of(vec["const"]), vec["sysmes"])


MODELS = {"queue": _queue, "ops": _ops, "update": _update, "fills": _fills, "encount": _encount,
          "palette": _palette, "palette_op": _palette_op, "transition": _transition, "text": _text,
          "fieldtext": _fieldtext}


def model_vector(vec: dict) -> dict:
    """The model's output for one vector (the shape of ``vec["expect"]``)."""
    return MODELS[vec["family"]](vec)


def replay(vec: dict):
    """(model output == ``vec["expect"]``, the model output)."""
    got = model_vector(vec)
    return got == vec["expect"], got


__all__ = ["SCHEMA", "FAMILIES", "model_vector", "replay", "bank_enc", "bank_dec", "const_of"]
