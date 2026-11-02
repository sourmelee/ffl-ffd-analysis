#!/usr/bin/env python3
"""mobile_btltext_oracle.py — FFL Mobile's battle text against the jar, as display lists.

Built on ``tools/mobile_menu_oracle.py`` (seeded synthetic worlds written into the jar): each case
adds ``class_16``'s message and window statics, 13 synthetic ``class_17`` actors (with a
``class_4`` / ``class_18`` for their size) and monster names, runs a program of the battle text
routines (``method_592`` / ``593`` / ``595`` / ``596`` / ``597`` / ``578`` / ``579`` / ``580`` /
``699`` / ``701`` / ``556``) and compares every DoJa call, a Java exception and the final message
state with :mod:`ffd.mobile.battle_text`.  Nothing from the jar is stored; ``--retail`` keeps the
jar's own tables (diff-only).

    python tools/mobile_btltext_oracle.py --n 300
    python tools/mobile_btltext_oracle.py --export tests/fixtures/mobile_btltext_vectors.json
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

from ffd.mobile import battle_text as MB              # noqa: E402
from ffd.mobile import jvm as J                       # noqa: E402
from ffd.mobile import menu_text as MM                # noqa: E402
import mobile_menu_oracle as MMO                      # noqa: E402
import mobile_screen_oracle as MSO                    # noqa: E402

MMO.J20[886] = "G:I"                                  # class_20.field_886 (the keys method_597 reads)

S = "Ljava/lang/String;"
C16 = {547: "n:I", 548: "o:I", 578: "j:Z", 579: "E:I", 580: "k:Z", 581: "l:Z", 582: "a:" + S, 583: "F:I",
       584: "G:I", 585: "H:I", 586: "I:I", 587: "J:I", 588: "K:I", 589: "L:I", 590: "m:Z", 591: "M:I",
       606: "R:I", 608: "g:I", 625: "s:[I", 626: "t:[I", 660: "a:[[I"}   # (the bytecode: s, t)
ACTS = ["c", "a:[Lb;"]                                # class_16.field_540
CUR = ["c", "a:Lb;"]                                  # field_558
MONSTERS = ["j", "a:[Lf;"]                            # class_20.field_1013 (+ field_479 "a:String")
KEYS = ["j", "G:I"]                                   # class_20.field_886
GDESC = "Lcom/nttdocomo/ui/Graphics;"
METHODS = {"top": ("a", "(" + S + "I)V"), "topicon": ("b", "(" + S + "I)V"), "bottom": ("a", "(" + S + ")V"),
           "bottomend": ("C", "()V"), "step": ("D", "()V"), "plain": ("u", "()V"), "actor": ("v", "()V"),
           "partywin": ("w", "()V"), "party": ("d", "(" + GDESC + ")V"), "enemies": ("e", "(" + GDESC + ")V"),
           "result": ("l", "()V")}


def _act_obj(a):
    return {"a:Z": a["683"], "a:Lm;": None if a["685"] is None else {"path": MMO.J_MEMBERS + [a["685"]]},
            "b:I": a["686"], "D:I": a["716"], "I:I": a["721"], "J:I": a["722"], "aK:I": a["813"], "aL:I": a["814"],
            "a:Lp;": {"a:La;": {"f:I": a["832"], "g:I": a["833"]}}}


def write_battle(jvm, case):
    ops = [{"op": "set", "path": ["c", C16[int(k)]], "value": v} for k, v in case["c"].items() if int(k) in C16]
    ops.append({"op": "set", "path": ACTS, "value": [_act_obj(a) for a in case["acts"]]})
    cur = case["c"].get("558")
    ops.append({"op": "set", "path": CUR, "value": None if cur is None else {"path": ACTS + [cur]}})
    ops.append({"op": "set", "path": KEYS, "value": case["j"]["886"]})
    jvm.batch(ops)


def jar_state(jvm):
    vals = jvm.batch([{"op": "get", "path": ["c", C16[k]], "depth": 2} for k in
                      (578, 579, 580, 581, 583, 584, 585, 586, 587, 588, 589, 590, 591, 608, 547, 548)] +
                     [{"op": "get", "path": ["c", C16[660]], "depth": 2}] +
                     [{"op": "get", "path": ACTS + [k, "D:I"]} for k in range(13)])
    return {"c": vals[:16], "groups": vals[16], "overlap": vals[17:]}


def jar_run(jvm, case):
    MMO.write_case(jvm, case)
    write_battle(jvm, case)
    jvm.glog(on=True)
    err = False
    try:
        for op in case["ops"]:
            name, desc = METHODS[op[0]]
            args = list(op[1:])
            if op[0] in ("party", "enemies"):
                args = [{"h": "tg"}]
            jvm.call("c", name, desc, *args, depth=0)
    except J.OracleError:
        err = True
    finally:
        lst = jvm.glog(on=False)
    st = jar_state(jvm)
    if any(op[0] == "result" for op in case["ops"]):      # method_556 adds the items to the bag
        st["bag"] = [MM.sparse(jvm.get(["j", MMO.J20[k]], depth=1)) for k in (1009, 1010)]
    return {"list": lst, "err": err, "state": st}


# ------------------------------------------------------------------ synthetic cases ---
TAGS = ("<C3>", "<C0>", "<C26>", "<C27>", "<E>", "<K>", "<S0>", "<S1>", "<S3>", "<W2>", "<W0>", "<Cx>", "<Q>", "<>",
        "<", "<C1<", "<S-1>", ";", "\n", "<W>")


def syn_message(g):
    out = []
    for _ in range(g.randint(1, 6)):
        out.append(MM.rand_text(g, 1, 2) if g.random() < 0.6 else g.choice(TAGS if g.random() < 0.3 else TAGS[:11] + TAGS[16:18]))
    return "".join(out)


def syn_battle(g, dims, base):
    case = dict(base)
    n_mon = dims["n_mon"]
    acts = []
    for k in range(13):
        acts.append({"683": g.random() < 0.85, "685": g.randrange(20) if g.random() < 0.95 else None,
                     "686": g.randrange(20) if k < 5 else g.choice((0, 1, 2, 3, g.randrange(n_mon))),
                     "716": g.randrange(2), "721": g.choice((0, 0, 0, 64, 128, 192, g.getrandbits(8))),
                     "722": g.choice((0, 0, 65536, g.getrandbits(17))), "813": g.randrange(-20, 240),
                     "814": g.randrange(-20, 200), "832": g.choice((0, 16, 32, 48, g.randrange(80))),
                     "833": g.choice((0, 16, 32, 48, g.randrange(80)))})
    c = {"547": g.choice((0, 0, 2, 2)), "548": g.choice((0, 200, 240, 255)), "578": g.random() < 0.5,
         "579": g.randint(-3, 5), "580": g.random() < 0.5, "581": g.random() < 0.5,
         "582": g.choice((None, syn_message(g))), "583": g.randint(0, 4), "584": g.randint(0, 200),
         "585": g.randint(0, 100), "586": g.randint(0, 3), "587": g.randint(0, 100), "588": g.choice((0, 0, 1, 2)),
         "589": g.choice((0, 0, 1, 3)), "590": g.random() < 0.2, "591": g.choice((-1, -65536, -16711936)),
         "606": g.choice((16, 8, 24, 0)), "608": g.choice((0, 65536, 65536 | 131072, 65536 | 262144,
                                                           65536 | 524288, g.getrandbits(20))),
         "625": [g.choice((0, 0, 1, 5, 639, -1, g.randrange(640))) if g.random() < 0.98 else 640 for _ in range(10)],
         "626": [g.choice((0, 1, 2, 99)) for _ in range(10)],
         "660": [[g.randrange(-1, 5), g.randrange(4)] for _ in range(5)],
         "558": g.choice((None, 0, 1, 2, 3, 4))}
    case["c"] = c
    case["acts"] = acts
    case["j"] = dict(case["j"], **{"886": g.choice((0, MB.KEY_OK, 32, g.getrandbits(21)))})
    ops = []
    for _ in range(g.choice((1, 2, 3, 5, 8))):
        k = g.choice(("top", "topicon", "bottom", "bottomend", "step", "step", "step", "step", "plain", "actor",
                      "partywin", "party", "enemies", "result"))
        if k == "top":
            ops.append([k, MM.rand_text(g, 1, 3), g.choice((-2, -1, 0, 1, 24, 100))])
        elif k == "topicon":
            ops.append([k, MM.rand_text(g, 1, 3), g.choice((-1, 0, 1, 5, 26, 27))])
        elif k == "bottom":
            ops.append([k, syn_message(g)])
        else:
            ops.append([k])
    case["ops"] = ops
    return case


def write_monsters(jvm, names):
    ops = [{"op": "set", "path": MONSTERS + [k, "a:" + S], "value": v} for k, v in enumerate(names) if v is not None]
    for i in range(0, len(ops), 200):
        jvm.batch(ops[i:i + 200])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jar", default=None)
    ap.add_argument("--sp", default="Chapter3")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=20261103)
    ap.add_argument("--show", type=int, default=5)
    ap.add_argument("--export", default=None, metavar="FILE")
    ap.add_argument("--retail", action="store_true")
    args = ap.parse_args(argv)
    g = random.Random(args.seed)
    n = bad = unsynth = 0
    vectors, hashes = [], {}
    stats = collections.Counter()
    with MSO._jvm(args) as jvm:
        MSO.reach_field(jvm, args.sp)
        MSO.target_canvas(jvm)
        present = MSO.tag_images(jvm)
        dims = MMO.jar_dims(jvm, MMO._int_slots(present))
        mons = jvm.get(MONSTERS, depth=1)
        dims["n_mon"] = len(mons)
        dims["null_mon"] = [k for k, v in enumerate(mons) if v is None]
        world = wseed = None
        for i in range(args.n):
            if args.retail:
                if world is None:
                    world = MMO.read_world(jvm, dims)
                    world["monsters"] = [None if k in dims["null_mon"] else jvm.get(MONSTERS + [k, "a:" + S])
                                         for k in range(dims["n_mon"])]
            elif i % MMO.WORLD_N == 0:
                wseed = g.getrandbits(31)
                world = MM.synth_world(wseed, dims)
                world["monsters"] = MB.synth_monsters(wseed, dims["n_mon"], dims["null_mon"])
                MMO.write_world(jvm, world)
                write_monsters(jvm, world["monsters"])
            case = syn_battle(g, dims, MMO.syn_case(g, dims, 10))
            got = MMO._norm(jar_run(jvm, case))
            case = MMO._norm(case)
            try:
                exp = MMO._norm(MB.run(world, case))
            except MM.Unsynth as e:
                unsynth += 1
                if unsynth <= args.show:
                    print("UNSYNTH", e, case["ops"])
                continue
            n += 1
            stats[got["err"]] += 1
            if got != exp:
                bad += 1
                if bad <= args.show:
                    a, b = got["list"], exp["list"]
                    k = next((j for j in range(min(len(a), len(b))) if a[j] != b[j]), min(len(a), len(b)))
                    print(f"MISMATCH #{i} ops {[o[0] for o in case['ops']]} err {got['err']}/{exp['err']} "
                          f"at {k}/{len(a)}/{len(b)}: jar {a[max(0, k - 2):k + 2]} model {b[max(0, k - 2):k + 2]}"
                          + ("" if got["state"] == exp["state"] else f"\n   state jar {got['state']}\n   model {exp['state']}"))
            elif args.export and not args.retail:
                vec = {"world": wseed, "case": case, "expect": got}
                ok, _ = MB.replay(MMO._norm(vec), MMO._norm(dims))
                if not ok:
                    raise SystemExit(f"battle_text.replay disagrees with the jar on case #{i}")
                vectors.append(vec)
                hashes[str(wseed)] = MM.world_hash(world)
    print(f"btltext: {n} cases, {bad} mismatches, {unsynth} unsynthesised; errors {dict(stats)}")
    if args.export and not args.retail:
        if bad:
            raise SystemExit("mismatches: no vectors written")
        out = {"schema": MB.SCHEMA,
               "about": "Synthetic battle text cases (menu worlds from ffd.mobile.menu_text.synth_world + "
                        "ffd.mobile.battle_text.synth_monsters, class_16 statics, 13 class_17 actors) written into "
                        "the user's FFL Mobile jar, and the DoJa calls and final state its code produced "
                        "(tools/mobile_btltext_oracle.py --export). No game data. Replay: ffd.mobile.battle_text.",
               "seed": args.seed, "chapter": args.sp, "dims": dims, "world_sha256": hashes, "vectors": vectors}
        with open(args.export, "w") as fh:
            json.dump(out, fh, separators=(",", ":"))
        print(f"wrote {args.export}: {len(vectors)} vectors")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
