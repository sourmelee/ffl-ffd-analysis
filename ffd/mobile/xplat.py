"""Mobile <-> Android cross-platform differential for the battle models.

The Mobile models (:mod:`ffd.mobile.battle`, jar-verified under the JVM oracle)
and the Android models (:mod:`ffd.battle`, ARM-verified) are run on the *same*
input and their outputs compared field by field. Both models being verified
against their own originals, a disagreement here is a platform delta (or a
defect in one of the two verifications) — never a modelling guess.

Mapping
-------
* Actors: Mobile ``b`` (decompile ``class_17``) fields map onto the Android
  BTLACT byte image by :data:`ACTOR_LAYOUT` (the C++ struct keeps the Java
  field order up to +0x150, then inserts the fixed-damage pair).
* Members: Mobile ``m`` (``class_7``) onto MEMBER_STATUS by :data:`MEMBER_LAYOUT`
  (Android inserts one extra word at +0x258 between the on-hit status and the
  status immunity; it is never written by the Android derivation, i.e. 0).
* Items and magic: the Mobile v8 record bodies have the Android layout, so the
  Android loaders (``Item.from_body`` / ``Magic.from_body``) take them as-is.
* RNG: Mobile ``Rand(n)`` = ``((nextInt & 0x7fffffff) >> 1) % n``; Android
  ``Rand(n)`` = ``(rand() & 0x7fffffff) % n``.  Feeding the Android model the
  raw values ``(nextInt & 0x7fffffff) >> 1`` makes every draw identical.
* Battle statics: Mobile ``c.m:[I`` [side*6+k] / [12] [13] / [14] [15] [16] =
  BattleClass +0x11c side_mod / +0x14c +0x150 regen timers / +0x154 +0x158
  +0x15c field element; ``c.n:[I`` = +0x160 side_mod2; ``c.S:I`` = +0x7df0;
  ``c.d`` / ``c.ap`` (selected targets) = +0x7f10 / +0x7f08; ``c.Q:I`` (battle
  speed constant) = +0x7de0 time_unit.

Used by ``tools/mobile_oracle.py xplat`` and by the Workbench Battle Sandbox's
platform switch.
"""

from __future__ import annotations

import copy
from typing import Optional

from ..battle.actor import Battle, Btlact, Item, Magic, Member, Rng
from . import field_vm as FV
from . import fuzz
from .rng import JavaRandom

#: Mobile actor field -> (Android BTLACT offset, kind, count)
ACTOR_LAYOUT = {
    "field_683": (0x000, "u8", 1), "field_684": (0x004, "i32", 1), "field_686": (0x010, "i32", 1),
    "field_687": (0x014, "i32", 1), "field_688": (0x018, "i32", 1),
    **{f"field_{692 + k}": (0x028 + 4 * k, "i32", 1) for k in range(17)},           # level .. SPD
    "field_709": (0x06c, "i32", 5), "field_710": (0x080, "i32", 3),
    **{f"field_{711 + k}": (0x08c + 4 * k, "i32", 1) for k in range(24)},           # on-hit .. timed mask
    "field_735": (0x0ec, "i32", 18),
    **{f"field_{736 + k}": (0x134 + 4 * k, "i32", 1) for k in range(8)},            # barrier .. magic taken %
    "field_744": (0x15c, "u8", 1), "field_745": (0x160, "i32", 1),
    "field_746": (0x164, "i32", 2), "field_747": (0x16c, "i32", 2),
    "field_748": (0x174, "i32", 1), "field_749": (0x178, "i32", 1), "field_750": (0x17c, "i32", 1),
    "field_758": (0x1a4, "i32", 1), "field_759": (0x1a8, "i32", 1),
    "field_761": (0x1b0, "i32", 44),
    "field_778": (0x468, "i32", 1), "field_779": (0x46c, "i32", 1), "field_780": (0x470, "i32", 1),
    "field_792": (0x500, "i32", 1),
    "field_808": (0x630, "u8", 1), "field_809": (0x631, "u8", 1), "field_810": (0x632, "u8", 1),
    "field_811": (0x634, "i32", 1),
}

#: Mobile member field -> (Android MEMBER_STATUS offset, kind, count)
MEMBER_LAYOUT = {
    "field_181": (0x04e, "i16", 5), "field_200": (0x114, "i8", 1),
    "field_201": (0x118, "i32", 1), "field_202": (0x11c, "i32", 1), "field_203": (0x120, "i32", 1),
    "field_204": (0x124, "i32", 1), "field_205": (0x128, "i32", 1), "field_206": (0x12c, "i32", 1),
    "field_207": (0x130, "i32", 1), "field_208": (0x134, "i32", 1), "field_209": (0x138, "i32", 32),
    "field_212": (0x1f0, "i32", 13),
    "field_213": (0x224, "i16", 2), "field_214": (0x228, "i16", 2), "field_215": (0x22c, "i16", 2),
    "field_216": (0x230, "i16", 2), "field_217": (0x234, "i16", 2), "field_218": (0x238, "i16", 2),
    "field_219": (0x23c, "i16", 2), "field_220": (0x240, "i16", 2),
    "field_221": (0x244, "i16", 5), "field_222": (0x24e, "i16", 3),
    "field_223": (0x254, "i32", 1), "field_224": (0x25c, "i32", 1), "field_225": (0x260, "i32", 1),
}

_SIZE = {"u8": 1, "i8": 1, "i16": 2, "i32": 4}


def _put(st, layout, rec):
    for name, (off, kind, n) in layout.items():
        if name not in rec:
            continue
        v = rec[name]
        vals = v if n > 1 else [v]
        for i, x in enumerate(vals[:n]):
            st.put(off + i * _SIZE[kind], int(x), kind)


def _get(st, layout, names):
    out = {}
    for name in names:
        if name not in layout:
            continue
        off, kind, n = layout[name]
        vals = [st.get(off + i * _SIZE[kind], kind) for i in range(n)]
        out[name] = vals if n > 1 else vals[0]
    return out


def to_member(m: Optional[dict]) -> Optional[Member]:
    if m is None:
        return None
    mm = Member()
    _put(mm, MEMBER_LAYOUT, m)
    return mm


def to_btlact(a: dict, members: dict) -> Btlact:
    """``members``: id(Mobile member dict) -> Android Member (shared, like the Java references)."""
    m = a.get("field_685")
    b = Btlact(member=members.get(id(m)) if m is not None else None)
    _put(b, ACTOR_LAYOUT, a)
    return b


def from_btlact(b: Btlact, like: dict) -> dict:
    """The Android actor in Mobile field names (only the fields of ``like``); booleans as bool."""
    out = _get(b, ACTOR_LAYOUT, like)
    for k, v in like.items():
        if isinstance(v, bool) and k in out:
            out[k] = bool(out[k])
    return out


def android_rng(seed: int, n: int = 256) -> Rng:
    """Android Rng whose draws equal the Mobile ``Rand`` draws of ``JavaRandom(seed)``."""
    j = JavaRandom(seed)
    return Rng([(j.next_int() & 0x7FFFFFFF) >> 1 for _ in range(n)])


class Pair:
    """One input, held twice: the Mobile model state and its Android translation."""

    def __init__(self, tables: dict, seed: int, actors: dict, members: list, side, side2, flags,
                 speed: int = 45, selected=(), slots=()):
        self.tables = tables
        self.actors = actors                      # name -> Mobile actor dict
        self.members = members
        mem_map = {id(m): to_member(m) for m in members}
        self.and_actors = {h: to_btlact(a, mem_map) for h, a in actors.items()}
        bt = Battle(rng=android_rng(seed))
        items = tables["items"]
        bt.items = {i: Item.from_body(it["_body"]) for i, it in enumerate(items) if it and "_body" in it}
        bt.magic = {i: Magic.from_body(m["_body"]) for i, m in enumerate(tables["magic"]) if m and "_body" in m}
        bt.side_mod = [list(side[0:6]), list(side[6:12])]
        bt.side_mod2 = [list(side2[0:6]), list(side2[6:12])]
        bt.hp_regen_timer, bt.mp_regen_timer = side[12], side[13]
        bt.field_element, bt.field_element_pct, bt.field_element_turns = side[14], side[15], side[16]
        bt.flags_7df0 = flags & 0xFFFFFFFF
        bt.time_unit = speed
        bt.targets = [self.and_actors[h] for h in selected]
        bt.actors = {i: self.and_actors[h] for i, h in enumerate(slots)}
        bt.native = frozenset({"CalcBattleFieldParam"})     # Mobile runs it inline (c.N()V)
        self.bt = bt

    def android_state(self) -> dict:
        """Android results in Mobile terms: actors (shared fields) and the side tables."""
        bt = self.bt
        out = {h: from_btlact(b, self.actors[h]) for h, b in self.and_actors.items()}
        side = bt.side_mod[0] + bt.side_mod[1] + [bt.hp_regen_timer, bt.mp_regen_timer, bt.field_element,
                                                    bt.field_element_pct, bt.field_element_turns]
        side2 = bt.side_mod2[0] + bt.side_mod2[1]
        return {"actors": out, "side": side, "side2": side2, "flags": bt.flags_7df0, "draws": len(bt.rng.used)}


def clone(x):
    return copy.deepcopy(x)


# ---------------------------------------------------------------- differential
#: routines compared (battle: ``ffd.mobile.battle`` vs ``ffd.battle``; fieldvm:
#: ``ffd.mobile.field_vm`` vs ``ffd.field.vm_vars`` / ``vm_ops``)
KINDS = ("phys", "normal", "spell", "mhit", "ability", "mdamage", "sidemods", "fieldvm")


def fieldvm_case(g):
    """One field-VM data op on both models (banks 0..4, Android page 0, shared reference targets)."""
    from ..field import vm_ops as AO, vm_vars as AV
    f = FV.MField()
    am = AV.FieldMem()
    am.w32(AV.PAGE_REG, 0)
    for bnk, n in FV.VAR_SIZES.items():
        f.vars[bnk] = [g.choice([0, 0, 1, 5, -3, g.randrange(-1000, 1000), g.randrange(32)]) for _ in range(n)]
        base, _ = AV.VAR_BASE[bnk]
        for i, v in enumerate(f.vars[bnk]):
            am.w32(base + 4 * i, v)
    for bnk, n in FV.FLAG_WORDS.items():
        f.flags[bnk] = [FV.s32(g.getrandbits(32)) for _ in range(n)]
        base, _ = AV.FLAG_BASE[bnk]
        for i, v in enumerate(f.flags[bnk]):
            am.w32(base + 4 * i, v)
    na = g.randrange(1, 5)
    f.areas = [g.randrange(0, 64) for _ in range(6 * na)]
    while True:
        op = fuzz.random_vm_op(g)
        if op[0] in (0x07, 0x4f):
            continue
        refs = []
        if op[0] == 0x03:
            refs = [op[1]]
        elif op[0] == 0x3d:
            refs = [op[3], op[13]]
        if all(t in (1, 2, 3, 9, 10, 15, 16, 18) for t in refs):
            break
    seed = g.randrange(1 << 40)
    f.rng = FV.JavaRandom(seed)
    arng = android_rng(seed)
    mframe, aframe = [0] * 17, [0] * 17
    res = {}
    try:
        FV.run_op(f, op, mframe)
        res["mobile"] = None
    except Exception as e:                       # noqa: BLE001
        res["mobile"] = type(e).__name__
    try:
        kw = dict(rand=arng.rand, areas=[x & 0xFFFFFFFF for x in f.areas])
        if op[0] == 0x3d:
            t = AV.script_if(am, op, **kw)
            if t is not None:
                aframe[4:7] = [0, 0, t]
        else:
            AO.run_vm_op(am, op, aframe, {}, **kw)
        res["android"] = None
    except Exception as e:                       # noqa: BLE001
        res["android"] = type(e).__name__
    diffs = []
    if res["mobile"] or res["android"]:
        if bool(res["mobile"]) != bool(res["android"]):
            diffs.append(("exception", res["mobile"], res["android"]))
        return op, diffs
    if mframe != aframe:
        diffs.append(("frame", mframe[4:7], aframe[4:7]))
    for bnk in FV.VAR_SIZES:
        base, _ = AV.VAR_BASE[bnk]
        av = [FV.s32(am.r32(base + 4 * i)) for i in range(FV.VAR_SIZES[bnk])]
        if av != f.vars[bnk]:
            diffs.append((f"vars{bnk}", None, None))
        base, _ = AV.FLAG_BASE[bnk]
        af = [FV.s32(am.r32(base + 4 * i)) for i in range(FV.FLAG_WORDS[bnk])]
        if af != f.flags[bnk]:
            diffs.append((f"flags{bnk}", None, None))
    if f.rng.draws != len(arng.used):
        diffs.append(("draws", f.rng.draws, len(arng.used)))
    return op, diffs


def make_case(g, tables, kind):
    """One random input for the cross-platform differential (no JVM needed)."""
    items, n_magic = tables["items"], len(tables["magic"])
    mg = tables["magic"]
    special = [i for i, m in enumerate(mg) if m["field_159"][0] in (3, 4, 5) or m["field_162"] in (2, 3)
               or m["field_159"][9] or m["field_159"][7] or m["field_159"][1] in (2, 3, 4) or m["field_164"] & 0x2c2]
    members = [fuzz.random_member(g, items) for _ in range(8)]
    names = ["A", "T0", "T1", "T2"]
    slots = [f"S{i}" for i in range(13)] if kind in ("mdamage", "sidemods") else []
    actors = {}
    for h in names + slots:
        party = (int(h[1:]) < 5) if h[0] == "S" else g.random() < 0.5
        idx = g.randrange(8)
        r = fuzz.random_actor(g, items, party, idx, n_magic)
        r["field_685"] = members[idx] if party else None
        r["field_816"] = "anim"                 # non-null animation object (Android: hook)
        if h[0] == "S":
            r["field_683"] = g.random() < 0.7
            r["field_687"] = 0 if int(h[1:]) < 5 else 1
            if g.random() < 0.4:
                r["field_722"] |= 0x200000
                r["field_792"] = g.choice(special)
        r["field_723"] &= ~4
        actors[h] = r
    if g.random() < 0.5:
        actors["A"]["field_779"] = g.choice(special)
    n_sel = 1 if kind in ("phys", "mhit", "normal", "spell") else g.choice([1, 1, 2, 3])
    side = [g.choice([0, 0, 0, 10, -20, 50]) for _ in range(12)] + [
        g.randrange(0, 200), g.randrange(0, 200), fuzz.bits(g, 9, 0.3), g.choice([50, 100, 150]), g.choice([0, 0, 3])]
    side2 = [g.choice([0, 0, 0, 5, -10]) for _ in range(12)] + [0] * 5
    case = {"seed": g.randrange(1 << 40), "actors": actors, "members": members, "slots": slots,
            "selected": [f"T{i}" for i in range(n_sel)], "side": side, "side2": side2,
            "flags": g.choice([0, 0x10000, fuzz.bits(g, 20, 0.1)]) & ~512, "speed": g.choice([30, 38, 45, 50, 56, 62]),
            "pct": g.choice([0, 100, 100, 50, 150]), "heal": g.random() < 0.2, "use_int": g.random() < 0.5,
            "power": g.choice([0, 5, 20, 60, 120, 400]), "retry": g.random() < 0.3}
    return case


def run_case(tables, kind, case):
    """Run one case on both models; returns (mobile, android) result dicts in Mobile terms."""
    from ..battle import magic as AM, physical as AP, status as AS
    from . import battle as B
    bundle = clone({"actors": case["actors"], "members": case["members"]})
    pair = Pair(tables, case["seed"], bundle["actors"], bundle["members"], case["side"], case["side2"],
                case["flags"], case["speed"], case["selected"], case["slots"])
    mob = clone({"actors": case["actors"], "members": case["members"]})
    ma = mob["actors"]
    bt = B.MBattle(tables["items"], B.JavaRandom(case["seed"]), mob["members"], tables["magic"])
    bt.side, bt.side2, bt.flags, bt.speed = list(case["side"]), list(case["side2"]), case["flags"], case["speed"]
    bt.selected = [ma[h] for h in case["selected"]]
    bt.cover = [None] * 13
    bt.actors = [ma[h] for h in case["slots"]]
    abt, aa = pair.bt, pair.and_actors
    res = {}
    for side_name, fn in (("mobile", None), ("android", None)):
        try:
            if side_name == "mobile":
                r = {"phys": lambda: B.phys_damage(bt, ma["A"], ma["T0"], case["pct"]),
                     "normal": lambda: B.normal_attack(bt, ma["A"], case["heal"]),
                     "spell": lambda: B.spell_attack(bt, ma["A"], case["use_int"], case["heal"], case["power"]),
                     "mhit": lambda: B.magic_hit(bt, ma["A"], ma["T0"], case["retry"]),
                     "ability": lambda: B.ability_damage(bt, ma["A"], ma["T0"]),
                     "mdamage": lambda: B.magic_damage(bt, ma["A"], ma["T0"]),
                     "sidemods": lambda: B.rebuild_side_mods(bt)}[kind]()
            else:
                r = {"phys": lambda: AP.calc_physic_attack_dmg(abt, aa["A"], aa["T0"], case["pct"]),
                     "normal": lambda: AP.set_normal_physic_attack(abt, aa["A"], aa["T0"], case["heal"]),
                     "spell": lambda: AM.set_normal_magic_attack(abt, aa["A"], aa["T0"], case["use_int"],
                                                                 case["heal"], case["power"]),
                     "mhit": lambda: AM.is_magic_hit(abt, aa["A"], aa["T0"], case["retry"]),
                     "ability": lambda: AM.calc_magic_dmg(abt, aa["A"], aa["T0"]),
                     "mdamage": lambda: AM.set_magic_damage(abt, aa["A"], aa["T0"]),
                     "sidemods": lambda: AS.calc_battle_field_param(abt)}[kind]()
            err = None
        except Exception as e:                       # noqa: BLE001
            r, err = None, type(e).__name__
        res[side_name] = {"ret": r, "err": err}
    st = pair.android_state()
    res["android"].update(actors=st["actors"], side=st["side"], side2=st["side2"], flags=st["flags"],
                          draws=st["draws"])
    res["mobile"].update(actors={h: {k: ma[h][k] for k in st["actors"][h]} for h in ma},
                         side=bt.side, side2=bt.side2[:12], flags=bt.flags & 0xFFFFFFFF, draws=bt.rng.draws)
    if isinstance(res["android"]["ret"], bool) or isinstance(res["mobile"]["ret"], bool):
        for k in ("android", "mobile"):
            if res[k]["ret"] is not None:
                res[k]["ret"] = bool(res[k]["ret"])
    return res


def diff(res, kind) -> list:
    m, a = res["mobile"], res["android"]
    out = []
    if m["err"] or a["err"]:
        if m["err"] != a["err"]:
            out.append(("exception", m["err"], a["err"]))
        return out
    if m["ret"] != a["ret"]:
        out.append(("ret", m["ret"], a["ret"]))
    if m["draws"] != a["draws"]:
        out.append(("draws", m["draws"], a["draws"]))
    if kind in ("mdamage", "sidemods"):
        for k in ("side", "side2"):
            if m[k] != a[k]:
                out.append((k, m[k], a[k]))
    if (m["flags"] ^ a["flags"]) & 0x10002:
        out.append(("flags", m["flags"], a["flags"]))
    for h in m["actors"]:
        for f, v in m["actors"][h].items():
            if a["actors"][h].get(f) != v:
                out.append((f"{h}.{f}", v, a["actors"][h].get(f)))
    return out


def differential(tables: dict, kind: str, n: int = 200, seed: int = 20261005, keep: int = 5) -> dict:
    """Run ``n`` random cases of ``kind`` on both models.  Returns
    ``{"kind", "cases", "differ", "fields": {name: count}, "examples": [(case #, diffs)]}``."""
    import random
    from collections import Counter
    g = random.Random(seed + 104729 * KINDS.index(kind))
    where, examples, bad = Counter(), [], 0
    for trial in range(n):
        if kind == "fieldvm":
            op, d = fieldvm_case(g)
            d = [(f"{op[0]:02x}:{x[0]}",) + tuple(x[1:]) for x in d]
        else:
            case = make_case(g, tables, kind)
            d = diff(run_case(tables, kind, case), kind)
        if d:
            bad += 1
            for x in d:
                where[x[0]] += 1
            if len(examples) < keep:
                examples.append((trial, d[:4]))
    return {"kind": kind, "cases": n, "differ": bad, "fields": dict(where.most_common()), "examples": examples}
