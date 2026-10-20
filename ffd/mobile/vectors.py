"""Replay of the jar-recorded Mobile vectors (``tests/fixtures/mobile_*_vectors.json``).

Every vector holds **synthetic** inputs (random actors / VM state made up by the harness,
no retail table rows) and the outputs the original jar produced for them under the JVM
oracle (``tools/mobile_oracle.py battle --export`` / ``fieldvm --export``).  The replay
runs the Python models on the same inputs; the tests require identical outputs.

Battle vectors are restricted to routines and sides that read no item / magic table:
``spell`` (any side), ``phys`` / ``normal`` with an enemy attacker.  Party actors carry only
their member's modifier block (``member_209``) — the one member field these routines read.

Field-chara vectors (``fieldchr --export``) are ``case`` ``ids`` (animation id → direction /
pose, the direction offset of a chara's action, or ``"AIOOBE"``), ``draw`` (a synthetic
``class_18`` record over a synthetic paletted sheet — bound directly as image slot
``FIELD_CHARA_SLOT``, or, with ``chara`` / ``const``, loaded by ``method_262`` from a synthetic
several-record §19 into sheet slot 27 + word 1: the MD5 of the white 240×320 frame after each
draw, one per tick) and ``action`` (the chara
words the jar left after ``method_244`` started a movement command on a chara with synthetic
motion words: the animation must be the model's base + direction offset — or unchanged when the
action is 0 or flag 512 is set).
"""

from __future__ import annotations

import base64
import copy
import hashlib
import zlib
from typing import Dict, Tuple

from . import battle as B
from . import field_chara as FC
from . import field_vm as FV

BATTLE_NAMES = ("A", "T0", "T1", "T2", "C0", "C1", "C2")
VECTOR_KINDS = ("phys", "normal", "spell")


def _ref(x, actors: Dict[str, dict]):
    for h, a in actors.items():
        if a is x:
            return h
    return None if x is None else "?"


def replay_battle(vec: dict) -> dict:
    """Run one battle vector on :mod:`ffd.mobile.battle`; returns the ``out`` part."""
    acts = copy.deepcopy(vec["actors"])
    members = {}
    for h, a in acts.items():
        m209 = a.pop("member_209", None)
        if m209 is not None:
            members[h] = {"field_209": m209}
        a["field_685"] = members.get(h)
    bt = B.MBattle([], B.JavaRandom(vec["seed"]), [], [])
    bt.side, bt.side2, bt.flags = list(vec["side"]), list(vec["side2"]), vec["flags"]
    n = vec["selected"]
    bt.selected = [acts[f"T{i}"] for i in range(n)]
    bt.cover = [acts.get(f"C{i}") for i in range(n)] + [None] * (13 - n)
    a, args = vec["kind"], vec["args"]
    ret = err = None
    try:
        if a == "phys":
            ret = B.phys_damage(bt, acts["A"], acts["T0"], args["pct"])
        elif a == "normal":
            B.normal_attack(bt, acts["A"], args["heal"])
        elif a == "spell":
            B.spell_attack(bt, acts["A"], args["use_int"], args["heal"], args["power"])
        else:
            raise ValueError(a)
    except Exception as e:                       # noqa: BLE001
        err = type(e).__name__
    out_actors = {}
    for h, x in acts.items():
        d = {}
        for k, v in x.items():
            if k == "field_685":
                continue
            d[k] = _ref(v, acts) if k == "field_789" else v
        out_actors[h] = d
    return {"ret": ret, "error": err, "draws": bt.rng.draws,
            "n_targets": len(bt.targets) if a in ("normal", "spell") else None, "actors": out_actors}


def check_battle(vec: dict, out: dict = None) -> bool:
    """Replay ``vec`` and compare with ``out`` (default ``vec["out"]``): return value, exception
    presence, RNG draws, target count and every actor field (``changed`` lists the fields the
    jar changed; all others must keep their input value)."""
    out = out if out is not None else vec["out"]
    rep = replay_battle(vec)
    if (rep["ret"] != out["ret"] or bool(rep["error"]) != bool(out["error"])
            or rep["draws"] != out["draws"] or rep["n_targets"] != out["n_targets"]):
        return False
    if out["error"]:
        return True
    for h, a in vec["actors"].items():
        ch = out["changed"].get(h, {})
        for k, v in a.items():
            if k == "member_209":
                continue
            if rep["actors"][h].get(k) != ch.get(k, v):
                return False
    return True


def _sparse(lst):
    return {str(i): v for i, v in enumerate(lst) if v}


def _dense(d, n):
    out = [0] * n
    for i, v in d.items():
        out[int(i)] = v
    return out


def fieldvm_state(f: FV.MField) -> dict:
    """The sparse vector form of a field-VM state (non-zero entries only)."""
    return {"vars": {str(b): _sparse(v) for b, v in f.vars.items()},
            "flags": {str(b): _sparse(v) for b, v in f.flags.items()},
            "g5_vars": list(f.g5_vars), "g5_flags": f.g5_flags, "areas": list(f.areas),
            "side": f.side, "gil": list(f.gil), "gil_max": f.gil_max}


def replay_fieldvm(vec: dict) -> dict:
    """Run one field-VM vector on :mod:`ffd.mobile.field_vm`; returns the outputs in vector form."""
    s = vec["state"]
    f = FV.MField(FV.JavaRandom(vec["seed"]))
    f.vars = {b: _dense(s["vars"].get(str(b), {}), n) for b, n in FV.VAR_SIZES.items()}
    f.flags = {b: _dense(s["flags"].get(str(b), {}), n) for b, n in FV.FLAG_WORDS.items()}
    f.g5_vars, f.g5_flags = list(s["g5_vars"]), s["g5_flags"]
    f.areas, f.side, f.gil, f.gil_max = list(s["areas"]), s["side"], list(s["gil"]), s["gil_max"]
    frame = list(vec["frame"])
    err = None
    try:
        FV.run_op(f, bytes(vec["op"]), frame)
    except Exception as e:                       # noqa: BLE001
        err = type(e).__name__
    return {"error": True if err else None, "frame": frame, "draws": f.rng.draws,
            "state": fieldvm_state(f), "shop": f.shop if vec["op"][0] == 0x4f else None}


def state_changes(before: dict, after: dict) -> dict:
    """What changed between two sparse states (zeroed entries appear with value 0)."""
    out = {}
    for part in ("vars", "flags"):
        d = {}
        for b in after[part]:
            a0, a1 = before[part].get(b, {}), after[part][b]
            ch = {i: a1.get(i, 0) for i in set(a0) | set(a1) if a0.get(i, 0) != a1.get(i, 0)}
            if ch:
                d[b] = dict(sorted(ch.items(), key=lambda kv: int(kv[0])))
        if d:
            out[part] = d
    for k in ("g5_vars", "g5_flags", "gil"):
        if before[k] != after[k]:
            out[k] = after[k]
    return out


def check_fieldvm(vec: dict, out: dict = None) -> bool:
    """Replay and compare: exception presence, frame, RNG draws, state changes, shop state."""
    out = out if out is not None else vec["out"]
    rep = replay_fieldvm(vec)
    if bool(rep["error"]) != bool(out["error"]):
        return False
    if out["error"]:
        return True
    return (rep["frame"] == out["frame"] and rep["draws"] == out["draws"] and rep["shop"] == out["shop"]
            and state_changes(vec["state"], rep["state"]) == out["changes"])


# ------------------------------------------------------------------ field charas
FIELD_CHARA_SLOT = 100


def sheet_image(sheet: dict):
    """The RGBA image of a vector's paletted sheet (index 0 transparent)."""
    from PIL import Image
    idx = zlib.decompress(base64.b64decode(sheet["z"]))
    pal = sheet["palette"]
    rgba = bytearray()
    for i in idx:
        r, g, b = pal[i]
        rgba += bytes((r, g, b, 0 if i == 0 else 255))
    return Image.frombytes("RGBA", (sheet["w"], sheet["h"]), bytes(rgba))


def replay_field_chara(vec: dict):
    """Run one field-chara vector on :mod:`ffd.mobile.field_chara`; returns what the jar's
    ``expect`` holds."""
    if vec["case"] == "ids":
        out = {"direction": FC.direction(vec["anim"]), "pose": FC.pose(vec["anim"])}
        try:
            out["offset"] = FC.direction_offset(vec["chara"], bytes(vec["table"]))
        except IndexError:
            out["offset"] = "AIOOBE"
        return out
    if vec["case"] == "action":
        ch = [0] * 50
        for w, v in vec["after"].items():
            ch[int(w)] = v
        if ch[FC.W_ACTION] != 0 and not ch[18] & 512:
            table = bytes(vec["table"])
            return {"anim": FC.action_anim(ch, table), "base": FC.action_base(ch, table)}
        return {"anim": vec["before"]["7"], "base": vec["before"]["40"]}
    if vec["case"] != "draw":
        raise ValueError(vec["case"])
    img = sheet_image(vec["sheet"])
    sec = bytes.fromhex(vec["section"])
    if "chara" in vec:                           # through method_262
        ch = [0] * 50
        for w, v in vec["chara"].items():
            ch[int(w)] = v
        const = {int(k): v for k, v in vec["const"].items()}
        cb = bytearray(max(const) + 1)
        for k, v in const.items():
            cb[k] = v
        slot = FC.SHEET_SLOT_BASE + ch[FC.W_SHEET]
        p = FC.chara_picture(sec, ch, bytes(cb))
    else:
        slot = FIELD_CHARA_SLOT
        p = FC.picture(sec, vec.get("record", 0), slot, vec["anim"], vec["speed"])
    alpha = {} if vec["alpha"] == 255 else {"alpha": vec["alpha"]}      # 255 = draw()'s default
    out = []
    for _t in range(vec["ticks"]):
        cv = FC.draw(p, lambda s: img if s == slot else None, vec["x"], vec["y"], **alpha)
        out.append(hashlib.md5(cv.rgb_bytes()).hexdigest())
        p.tick()
    return out


def replay(vec: dict) -> Tuple[bool, object]:
    """``(ok, got)`` for one field-chara vector (the ``tools/mutation_check.py --replay`` hook)."""
    got = replay_field_chara(vec)
    if vec["case"] == "action":                  # a relation: the jar's own words after method_244
        return got == {"anim": vec["after"]["7"], "base": vec["after"]["40"]}, got
    return got == vec["expect"], got
