#!/usr/bin/env python3
"""mobile_menu_oracle.py — FFL Mobile's menu screens against the jar, as display lists.

The user's own *Final Fantasy Legends* i-appli runs under the JVM oracle (``tools/jvm_oracle``,
client :mod:`ffd.mobile.jvm`).  Each round writes a synthetic *world* into the jar — system
strings, the layout table ``j.field_1041``, jobs, items, magic, abilities, commands, members,
the experience table, shop names (:func:`ffd.mobile.menu_text.synth_world`, from a seed) — then
draws synthetic menu *cases* (``class_5``'s statics, the user registers, the lists, synthetic
``class_18`` sprites) with ``o.a(Graphics)`` (``class_5.method_135``) and compares every DoJa
call (the stand-in's ``GLog``) with :class:`ffd.mobile.menu_text.MenuModel`.  Nothing from the
jar is stored: exported vectors hold the world seed, the jar's array sizes, the case and the
calls observed (all synthetic).

    python tools/mobile_menu_oracle.py --n 200
    python tools/mobile_menu_oracle.py --export tests/fixtures/mobile_menu_vectors.json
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

from ffd.mobile import field_chara as FCH            # noqa: E402
from ffd.mobile import jvm as J                      # noqa: E402
from ffd.mobile import menu_text as MM               # noqa: E402
import mobile_screen_oracle as MSO                   # noqa: E402

S = "Ljava/lang/String;"
#: decompile field number -> jar "name:desc" (class_5 = o, class_20 = j, records)
O5 = {93: "d:I", 95: "f:I", 96: "a:I", 97: "f:[I", 98: "g:I", 100: "i:I", 102: "k:I", 103: "l:I",
      104: "g:[I", 105: "m:I", 106: "n:I", 107: "o:I", 108: "c:Z", 109: "p:I", 110: "q:I", 111: "b:I",
      112: "c:I", 113: "r:I", 114: "h:[I", 115: "s:I", 116: "d:Z", 117: "e:Z", 118: "f:Z", 119: "t:I",
      120: "a:[I", 121: "b:[I", 122: "i:[I", 123: "u:I", 125: "w:I", 128: "y:I", 129: "a:[" + S,
      130: "a:[[I", 131: "z:I", 135: "c:" + S, 136: "g:Z", 137: "B:I", 141: "C:I", 142: "n:[I",
      145: "p:[I", 146: "q:[I", 147: "r:[I"}
PICS = ["o", "a:[La;"]                                    # class_5.field_143
J20 = {883: "D:I", 896: "N:I", 897: "O:I", 903: "b:I", 914: "c:I", 915: "d:I", 916: "e:I", 917: "f:I",
       918: "g:I", 919: "d:[I", 920: "e:[I", 921: "f:[I", 925: "h:I", 926: "i:I", 927: "j:I", 928: "g:[I",
       973: "a:J", 974: "l:I", 975: "m:I", 976: "n:I", 977: "o:I", 978: "p:I", 984: "q:I", 985: "r:I",
       997: "aA:I", 998: "c:[[I", 999: "E:[I", 1000: "c:[[B", 1002: "j:[B", 1004: "h:[I", 1006: "aB:I",
       1009: "i:[I", 1010: "j:[I", 1019: "aF:I", 1021: "y:I", 1022: "a:[Z", 1023: "l:[I", 1036: "z:I",
       1038: "A:I", 1048: "B:I", 1049: "F:[I", 1131: "by:I", 1132: "J:[I", 1133: "b:[[" + S,
       1143: "O:[I", 1144: "j:[" + S}
J_SYS = ["j", "a:[" + S]                                  # field_1040
J_LAYOUT = ["j", "l:[B"]                                  # field_1041
J_EXP = ["j", "i:[B"]                                     # field_994
J_MEMBERS = ["j", "a:[Lm;"]                               # field_993
J_JOBS = ["j", "a:[Ll;"]                                  # field_1037
J_ITEMS = ["j", "a:[Lk;"]                                 # field_1012
J_MAGIC = ["j", "a:[Ln;"]                                 # field_1015
J_ABIL = ["j", "a:[Lq;"]                                  # field_1020
J_CMDS = ["j", "a:[Le;"]                                  # field_1018
J_SP16 = ["j", "a:[Lh;"]                                  # field_1039
J_UINT, J_USTR, J_UMEM, J_UPIC = ["j", "G:[I"], ["j", "h:[" + S], ["j", "a:Lm;"], ["j", "a:[La;"]
J_G = ["j", "c:Lcom/nttdocomo/ui/Graphics;"]             # field_1032
J_IMGS = ["j", "a:[Lcom/nttdocomo/ui/PalettedImage;"]    # field_1033
I_F286, I_F292, I_F356 = ["i", "b:[" + S], ["i", "a:" + S], ["i", "C:I"]
MENU_DRAW = ("o", "a", "(Lcom/nttdocomo/ui/Graphics;)V")   # class_5.method_135
I_415, I_416 = ("i", "b", "()Z"), ("i", "c", "()Z")       # class_10.method_415 / 416
REC = {
    "member": {171: "a:" + S, 172: "a:I", 174: "c:I", 176: "e:I", 177: "f:I", 181: "b:[I", 182: "i:I",
               185: "j:I", 191: "p:I", 196: "t:I", 197: "c:[B", 198: "d:[B", 199: "a:[S", 200: "u:I",
               201: "v:I", 202: "w:I", 203: "x:I", 206: "A:I", 208: "C:I", 211: "e:[I", 212: "f:[I",
               229: "G:I", 230: "s:[I", 231: "H:I", 232: "t:[I", 235: "J:I", 236: "v:[I"},
    "job": {241: "a:" + S, 242: "b:" + S, 243: "a:I", 246: "b:I", 251: "e:[I", 252: "f:[I", 253: "g:[I",
            255: "f:I"},
    "item": {256: "a:" + S, 257: "b:" + S, 258: "a:I", 259: "b:I", 260: "c:I", 266: "i:I", 269: "l:I",
             275: "b:[I", 276: "q:I"},
    "magic": {148: "a:" + S, 149: "b:" + S, 150: "a:I", 151: "b:I", 152: "c:I", 153: "d:I", 154: "e:I"},
    "abil": {34: "a:" + S, 35: "b:" + S, 36: "a:I", 47: "l:I", 51: "n:I"},
    "cmd": {500: "a:" + S, 501: "b:" + S},
    "sp16": {439: "a:I", 441: "a:[I"},
}
BYTE_FIELDS = {197, 198}                                  # signed byte arrays of the member
WORLD_N = 6                                               # cases per world
EXPORT = {"vectors": None, "cap": 0}


def _sb(v):
    return v - 256 if v > 127 else v


def _obj(kind, rec):
    return {REC[kind][n]: v for n, v in rec.items() if n in REC[kind]}


# ------------------------------------------------------------------ the jar's sizes ---
def jar_dims(jvm, slots):
    """The array sizes the synthetic world must match (no values kept)."""
    def n(path):
        v = jvm.get(path, depth=1)
        return len(v) if isinstance(v, list) else 0
    m0 = J_MEMBERS + [0]
    dims = {"n_sys": n(J_SYS), "n_jobs": n(J_JOBS), "job_arr": n(J_JOBS + [0, "e:[I"]),
            "item275": n(J_ITEMS + [0, "b:[I"]), "n_magic": n(J_MAGIC), "n_abil": n(J_ABIL),
            "n_cmds": n(J_CMDS), "n_sp16": n(J_SP16), "n_exp": n(J_EXP), "n_286": n(I_F286),
            "mem_arr": {k: n(m0 + [REC["member"][k]]) for k in (181, 197, 198, 199, 211, 212, 230, 232, 236)},
            "n_1010": n(["j", "j:[I"]), "n_1009": n(["j", "i:[I"]), "n_1022": n(["j", "a:[Z"]),
            "n_1023": n(["j", "l:[I"]), "n_img": n(J_IMGS), "slots": sorted(slots), "n_layout": 530}
    return dims


def _int_slots(present):
    return sorted(int(t[4:]) for t in present if t.startswith("slot"))


# ------------------------------------------------------------------ writing ---
def write_world(jvm, world):
    ops = [{"op": "set", "path": J_SYS, "value": world["sys"]},
           {"op": "set", "path": J_LAYOUT, "value": [_sb(b) for b in world["layout"]]},
           {"op": "set", "path": J_EXP, "value": [_sb(b) for b in world["exp"]]},
           {"op": "set", "path": I_F286, "value": world["f286"]}]
    for path, kind, recs in ((J_JOBS, "job", world["jobs"]), (J_ITEMS, "item", world["items"]),
                             (J_MAGIC, "magic", world["magic"]), (J_ABIL, "abil", world["abil"]),
                             (J_CMDS, "cmd", world["cmds"]), (J_SP16, "sp16", world["sp16"]),
                             (J_MEMBERS, "member", world["members"])):
        for k, r in enumerate(recs):
            ops.append({"op": "fill", "path": path + [k], "value": _obj(kind, r)})
    for i in range(0, len(ops), 200):
        jvm.batch(ops[i:i + 200])


def read_world(jvm, dims):
    """The jar's own tables as a model world (``--retail``: compared, never stored)."""
    def recs(path, kind, n):
        out = []
        for k in range(n):
            v = jvm.get(path + [k], depth=2)
            r = {}
            for num, key in REC[kind].items():
                x = v.get(key) if isinstance(v, dict) else None
                if isinstance(x, list) and num in BYTE_FIELDS:
                    x = [_sb(b & 0xFF) for b in x]
                r[num] = x
            out.append(r)
        return out
    w = {"sys": jvm.get(J_SYS, depth=2), "layout": bytes(b & 0xFF for b in jvm.get(J_LAYOUT, depth=1)),
         "exp": bytes(b & 0xFF for b in jvm.get(J_EXP, depth=1)), "f286": jvm.get(I_F286, depth=2),
         "jobs": recs(J_JOBS, "job", dims["n_jobs"]), "items": recs(J_ITEMS, "item", 640),
         "magic": recs(J_MAGIC, "magic", dims["n_magic"]), "abil": recs(J_ABIL, "abil", dims["n_abil"]),
         "cmds": recs(J_CMDS, "cmd", dims["n_cmds"]), "sp16": recs(J_SP16, "sp16", dims["n_sp16"]),
         "members": recs(J_MEMBERS, "member", 20)}
    return w


def _pic_obj(p):
    if p is None:
        return None
    out = {}
    for num, v in MM.pic_fields(p).items():
        if num == 822:
            continue
        if num == 866:
            v = None if v is None else [_sb(b) for b in v]
        out[MSO.PIC_OBF[num]] = v
    return out


def write_case(jvm, case):
    ops = []
    for n, v in case["o"].items():
        ops.append({"op": "set", "path": ["o", O5[int(n)]], "value": MM.dense(v)})
    for n, v in case["j"].items():
        ops.append({"op": "set", "path": ["j", J20[int(n)]], "value": MM.dense(v)})
    for k, v in case.get("sys", {}).items():
        ops.append({"op": "set", "path": J_SYS + [int(k)], "value": v})
    ops += [{"op": "set", "path": J_UINT, "value": case["u_int"]},
            {"op": "set", "path": J_USTR, "value": case["u_str"]},
            {"op": "set", "path": J_UMEM, "value": None if case.get("u_mem") is None
             else {"path": J_MEMBERS + [case["u_mem"]]}},
            {"op": "set", "path": J_UPIC, "value": [None] * 16},
            {"op": "set", "path": ["j", J20[1143]], "value": case["fmt_i"]},
            {"op": "set", "path": ["j", J20[1144]], "value": case["fmt_s"]},
            {"op": "set", "path": I_F292, "value": case["x"]["f292"]},
            {"op": "set", "path": I_F356, "value": case["x"]["f356"]},
            {"op": "set", "path": J_G, "value": {"h": "tg"}},
            {"op": "set", "path": ["j", "a:Z"], "value": False}]
    ops.append({"op": "set", "path": PICS, "value": [None] * 20})
    for k, p in enumerate(case["pics"]):
        if p is not None:
            ops.append({"op": "set", "path": PICS + [k], "value": _pic_obj(p)})
    jvm.batch(ops)


# ------------------------------------------------------------------ synthetic cases ---
def syn_pic(g, slots):
    """A ``class_18`` (decompile fields): a still sprite (kind 0) or a small animation."""
    s = g.choice(slots)
    base = {850: 0, 851: 0, 852: g.choice((0, 0, -4, 8)), 853: g.choice((0, 0, 3, -6)),
            854: g.choice((2, 2, 0, 4)), 855: g.choice((2, 2, 0, 4)), 856: 0, 857: 0, 858: -1, 859: 0,
            860: 0, 861: 16, 862: g.choice((255, 255, 255, 128, 0)), 863: 0, 864: 0,
            865: g.choice((0, 0, 0, 1, 2, 4, 8, 32, g.randrange(16))), 844: 0, 845: 0, 828: True, 829: False}
    if g.random() < 0.5:
        base.update({821: 0, 823: None, 824: [s], 825: 0, 826: 0, 827: 0, 830: g.randrange(64),
                     831: g.randrange(64), 832: g.choice((16, 24, 8, 0)), 833: g.choice((16, 24, 8)),
                     866: None, 867: 0, 868: 0, 869: 0})
        return MM.pic_compact(base)
    sprites = [(g.randrange(64), g.randrange(64), g.choice((8, 16, 24)), g.choice((8, 16, 24)))
               for _ in range(g.randint(1, 3))]
    anims = []
    for _ in range(g.choice((1, 4, 10))):
        frames = []
        for _ in range(g.randint(1, 2)):
            parts = [("s", g.randrange(len(sprites)), g.randint(-16, 16), g.randint(-24, 8),
                      g.choice((0, 0, 1, 2, 4)), g.choice((255, 255, 128)))
                     for _ in range(g.randint(1, 2))]
            frames.append((g.randint(1, 4), parts))
        anims.append({"loop": (0, 0), "frames": frames})
    data = FCH.build_record(sprites, anims, (s,))
    o_img, o_spr, o_anm = (int.from_bytes(data[i:i + 2], "big") for i in (0, 2, 4))
    base.update({821: 1, 823: [s], 824: [s], 825: 1, 826: len(sprites), 827: len(anims),
                 830: 0, 831: 0, 832: 0, 833: 0, 866: data, 867: o_img, 868: o_spr, 869: o_anm})
    return MM.pic_compact(base)


def _ri(g, lo, hi, edge=()):
    return g.choice(edge) if edge and g.random() < 0.08 else g.randint(lo, hi)


def syn_case(g, dims, screen=None):
    """Random menu state for one screen (``class_5.field_93``)."""
    ma = {int(k): v for k, v in dims["mem_arr"].items()}
    scr = screen if screen is not None else g.choice((0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 13, 14, 15, 10))
    party = [g.randrange(20) if g.random() < 0.85 else -1 for _ in range(5)]
    if all(p == -1 for p in party):
        party[0] = g.randrange(20)
    side = g.randrange(2)
    p998 = [[g.randrange(20) for _ in range(5)] for _ in range(2)]
    p998[side] = party
    slot = g.choice([k for k in range(5) if party[k] != -1]) if g.random() < 0.95 else g.randrange(5)
    n_ab = dims["n_abil"]
    o = {93: scr, 95: _ri(g, 0, 400), 96: g.getrandbits(12), 98: slot,
         97: [g.randint(0, 4), g.randint(0, 4), g.randint(0, 4), g.randint(0, 3), g.randint(0, 4), 0],
         100: 0, 102: g.randint(0, 4), 103: g.choice((1, 2, 4, 8)), 104: [g.randrange(20) for _ in range(20)],
         105: g.randrange(3), 106: g.randrange(4), 107: g.randint(0, 3), 108: g.random() < 0.5,
         109: g.choice((10, 30, 31, 60, 90)), 110: g.randrange(4), 111: g.randrange(4), 112: g.randrange(3),
         113: g.randint(0, 3), 114: [g.randrange(5) for _ in range(5)], 115: g.randint(0, 99999),
         116: g.random() < 0.5, 117: g.random() < 0.5, 118: g.random() < 0.15, 119: g.randrange(1, 640),
         120: [g.randint(0, 999) for _ in range(13)], 121: [g.randint(0, 999) for _ in range(13)],
         122: [g.randrange(min(dims["n_jobs"], ma[197])) for _ in range(20)], 123: g.randint(0, 12),
         125: g.randint(1, 30), 128: g.randrange(2), 129: [MM.rand_text(g, 0, 1)[:1] for _ in range(5)],
         130: [[g.choice((0, 0, -1, -3, g.randint(0x3041, 0x3093), g.randint(0x41, 0x5a)))
                for _ in range(10)] for _ in range(10)],
         131: g.randint(0, 6), 135: MM.rand_text(g), 136: g.random() < 0.6, 137: g.randrange(2),
         141: g.randint(0, 20), 142: [0] * 10, 145: [g.randint(0, 99) for _ in range(8)],
         146: [g.randrange(3), 0, g.randint(0, 3), g.randint(0, 2), 0, 0],
         147: [g.randrange(2), g.randrange(2), g.randint(0, 3), g.randint(0, 4), g.randint(0, 5), 0]}
    for k in (120, 121):                         # equal stats now and then
        for i in range(13):
            if g.random() < 0.3:
                o[121][i] = o[120][i]
    sub = {1: (0, 0, 1, 1, 2, 2, 3, 10), 2: (0, 0, 1, 2, 20, 21, 22), 3: (0, 1, 2, 3, 4, 5, 6, 10, 12, 13),
           4: (0, 0, 1, 2, 3), 5: (0, 1, 2, 10, 11, 3), 7: (0, 1, 2, 3, 4), 13: (0, 1, 2, 3, 4, 5, 6, 7, 8),
           0: (0, 1, 2), 9: (0, 1), 6: (0,), 8: (0,), 14: (0,), 15: (0,), 11: (0,), 10: (0,)}[scr]
    o[100] = g.choice(sub)
    if scr == 7:
        o[97][2] = g.choice((-1, g.randint(0, 4))) if o[100] < 2 or g.random() < 0.03 else g.randint(0, 4)
    if scr == 1:
        o[97][4] = g.randint(0, 12)
    if scr == 2:
        o[97][3] = g.randint(0, 8)
    if scr == 3:
        o[97][2] = g.randint(0, 59)
        o[97][3] = g.randint(0, 59)
        o[97][4] = g.randint(0, 5)
    if scr == 15:
        o[97][3], o[97][4] = g.randint(0, 9), g.randint(0, 9)
    if scr == 13:
        o[97][3] = g.randrange(1, 640) if g.random() < 0.6 else g.randrange(dims["n_magic"])
        o[97][2] = g.randint(0, 99)
    n_list = g.randint(0, 40)
    l919 = [0] * 640
    l920 = [0] * 640
    for k in range(n_list):
        l919[k] = g.choice((0, g.randrange(1, 640)))
        l920[k] = g.choice((0, 0, g.randint(1, 26)))
    if scr == 14 or (scr == 4 and g.random() < 0.5):
        for k in range(n_list):
            l919[k] = g.randrange(20) if g.random() < 0.95 else -1
    if scr == 4:
        for k in range(n_list):
            l919[k] = g.choice((0, g.randrange(1, dims["n_magic"])))
    l1009 = [0] * dims["n_1009"]
    for k in range(dims["n_1009"]):
        if g.random() < 0.2:
            l1009[k] = g.choice((1, 2, 99, g.randint(0, 99)))
    l1010 = [0] * dims["n_1010"]
    for k in range(min(dims["n_1010"], 80)):
        l1010[k] = g.choice((0, g.randrange(1, 640), g.randrange(1, 640)))
    n_cmd = g.randint(0, min(20, dims["n_1023"]))
    j = {883: g.randint(0, 64), 896: 240, 897: g.choice((0, 1, 2, 3, 3)), 903: g.randrange(4),
         974: g.randrange(2), 975: g.randrange(6), 976: g.randrange(6), 977: g.randrange(2), 978: g.randrange(2),
         914: g.choice((2, 3, 4, 5)), 915: n_list, 916: g.randint(0, max(0, n_list - 1)), 917: g.randint(0, 5),
         918: g.randint(0, 3), 919: MM.sparse(l919), 920: MM.sparse(l920),
         921: [g.getrandbits(31) for _ in range(20)], 925: g.randrange(2), 926: g.randint(0, 16),
         927: g.randrange(dims["n_286"]),
         928: [g.randrange(1, 640) for _ in range(16)], 973: g.choice((0, 999, 3600000, g.randint(0, 360000000))),
         984: g.choice((99, 50, 2)), 985: g.choice((20, 10, 5)), 997: side, 998: p998,
         999: [g.randint(0, 9999999) for _ in range(2)], 1000: [[_sb(g.getrandbits(8)) for _ in range(32)] for _ in range(2)],
         1002: [_sb(g.getrandbits(8)) for _ in range(3)], 1004: [g.randrange(1, n_ab) for _ in range(128)],
         1006: side, 1009: MM.sparse(l1009), 1010: MM.sparse(l1010), 1019: g.choice((n_ab,) * 9 + (n_ab // 2,)),
         1021: n_cmd, 1022: [g.random() < 0.3 for _ in range(dims["n_1022"])],
         1023: [g.randrange(dims["n_cmds"]) for _ in range(dims["n_1023"])],
         1036: g.choice((dims["n_jobs"], 2, dims["n_jobs"] - 1)), 1038: g.randint(0, dims["n_sp16"]),
         1048: g.randrange(4), 1049: [g.randint(0, 99) for _ in range(5)]}
    if scr == 13 and j[925]:
        j[928] = [g.randrange(dims["n_magic"]) for _ in range(16)]
    if scr == 13 and o[100] in (6, 7, 8):
        j[915] = min(j[915], 640)
    if scr == 11:
        n = g.randint(1, 6)
        counts = [g.randint(1, 40) for _ in range(n)]
        j[1131] = n
        j[1132] = counts
        j[1133] = [[MM.rand_text(g) for _ in range(c)] for c in counts]
        o[146][2] = g.randint(0, n - 1)
        o[146][3] = g.randint(0, max(0, (counts[o[146][2]] - 2) // 17))
    else:
        j[1131], j[1132], j[1133] = 0, None, None
    slots = dims["slots"]
    pics = [syn_pic(g, slots) if g.random() < 0.97 else None for _ in range(20)]
    case = {"o": {str(k): v for k, v in o.items()}, "j": {str(k): v for k, v in j.items()},
            "pics": pics, "slots": slots, "n_img": dims["n_img"],
            "u_int": [g.choice((0, 1, 5, 2, 3, g.randrange(20), g.randint(0, 3600000))) for _ in range(4)]
                     + [g.choice((0, 1, 7, g.randrange(640), g.randrange(640))) for _ in range(6)]
                     + [g.choice((0, 59, 3600, g.randint(0, 3600000), g.randint(0, 10 ** 6))) for _ in range(6)],
            "u_str": [g.choice((None, MM.rand_text(g))) for _ in range(16)],
            "u_mem": g.choice((None, g.randrange(20))),
            "fmt_i": [g.randint(-99, 999) for _ in range(4)], "fmt_s": [MM.rand_text(g) for _ in range(4)],
            "x": {"f292": MM.rand_text(g), "f356": g.getrandbits(16), "m415": False, "m416": False}}
    return case


# ------------------------------------------------------------------ one round ---
def jar_run(jvm, case):
    write_case(jvm, case)
    case["x"]["m415"] = bool(jvm.call(*I_415)["ret"])
    case["x"]["m416"] = bool(jvm.call(*I_416)["ret"])
    jvm.glog(on=True)
    err = False
    try:
        jvm.call(*MENU_DRAW, {"h": "tg"}, depth=0)
    except J.OracleError:
        err = True
    finally:
        lst = jvm.glog(on=False)
    return {"list": lst, "err": err, "f136": bool(jvm.get(["o", O5[136]]))}


def _norm(v):
    return json.loads(json.dumps(v))


def _report(got, exp, ctx, show):
    if got == exp:
        return 0
    if show > 0:
        a, b = got["list"], exp["list"]
        i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
        print(f"MISMATCH {ctx}: err jar {got['err']} model {exp['err']} f136 {got['f136']}/{exp['f136']}; "
              f"at {i}/{len(a)}/{len(b)}: jar {a[max(0, i - 2):i + 2]} model {b[max(0, i - 2):i + 2]}")
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jar", default=None)
    ap.add_argument("--sp", default="Chapter3")
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=20261102)
    ap.add_argument("--screen", type=int, default=None)
    ap.add_argument("--show", type=int, default=5)
    ap.add_argument("--export", default=None, metavar="FILE")
    ap.add_argument("--retail", action="store_true",
                    help="keep the jar's own tables (strings, layout, records): a diff-only check, never exported")
    args = ap.parse_args(argv)
    g = random.Random(args.seed)
    n = bad = unsynth = 0
    vectors, hashes = [], {}
    stats = collections.Counter()
    with MSO._jvm(args) as jvm:
        MSO.reach_field(jvm, args.sp)
        MSO.target_canvas(jvm)
        present = MSO.tag_images(jvm)
        dims = jar_dims(jvm, _int_slots(present))
        world = wseed = None
        for i in range(args.n):
            if args.retail:
                if world is None:
                    world = read_world(jvm, dims)
                    dims["n_layout"] = int.from_bytes(world["layout"][:2], "big", signed=True)
            elif i % WORLD_N == 0:
                wseed = g.getrandbits(31)
                world = MM.synth_world(wseed, dims)
                write_world(jvm, world)
            case = syn_case(g, dims, args.screen)
            got = _norm(jar_run(jvm, case))
            case = _norm(case)
            try:
                exp = _norm(MM.run(world, case))
            except MM.Unsynth as e:
                unsynth += 1
                if unsynth <= args.show:
                    print(f"UNSYNTH screen {case['o']['93']} sub {case['o']['100']}: {e}")
                continue
            n += 1
            scr = case["o"]["93"]
            stats[(scr, got["err"])] += 1
            b = _report(got, exp, f"#{i} screen {scr} sub {case['o']['100']} f136 {case['o']['136']}",
                        args.show - bad)
            bad += b
            if not b and args.export and not args.retail:
                vec = {"world": wseed, "case": case, "expect": got}
                ok, _ = MM.replay(_norm(vec), _norm(dims))
                if not ok:
                    raise SystemExit(f"menu_text.replay disagrees with the jar on case #{i}")
                vectors.append(vec)
                hashes[str(wseed)] = MM.world_hash(world)
    print(f"menu: {n} cases, {bad} mismatches, {unsynth} unsynthesised; by screen/err {sorted(stats.items())}")
    if args.export and not args.retail:
        if bad:
            raise SystemExit("mismatches: no vectors written")
        out = {"schema": MM.SCHEMA,
               "about": "Synthetic menu worlds (ffd.mobile.menu_text.synth_world from each vector's seed, at "
                        "the jar's array sizes 'dims') and cases, written into the user's FFL Mobile jar, and "
                        "the DoJa calls its class_5.method_135 made (tools/mobile_menu_oracle.py --export). "
                        "No game data. Replay: ffd.mobile.menu_text, tests/test_menu_text.py.",
               "seed": args.seed, "chapter": args.sp, "dims": dims, "world_sha256": hashes, "vectors": vectors}
        with open(args.export, "w") as fh:
            json.dump(out, fh, separators=(",", ":"))
        print(f"wrote {args.export}: {len(vectors)} vectors")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
