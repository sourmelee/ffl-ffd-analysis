"""Random input generators shared by the jar oracle (``tools/mobile_oracle.py``), the
Mobile <-> Android differential (:mod:`ffd.mobile.xplat`) and the Workbench.  Inputs are
synthetic (no retail data is copied); ``items`` / ``tables`` are the user's own parsed
tables, used only to pick valid ids."""

from __future__ import annotations

from . import field_vm as FV

#: field-VM ops the data-layer model covers (``field_vm.run_op``)
FIELDVM_OPS = (0x03, 0x04, 0x07, 0x3d, 0x3f, 0x40, 0x6b, 0x4f)


def bits(g, n=32, p=0.15):
    v = 0
    for b in range(n):
        if g.random() < p:
            v |= 1 << b
    return v - (1 << 32) if v & 0x80000000 else v


def random_actor(g, items, party: bool, member_idx: int, n_magic: int = 1):
    edge = lambda *xs: g.choice(xs)
    a = {
        "field_683": True, "field_684": g.randrange(13), "field_687": 0 if party else 1,
        "field_686": member_idx if party else g.randrange(200),
        "field_692": g.choice([1, 5, 30, 60, 99, g.randrange(1, 100)]),
        "field_693": g.choice([1, 50, 999, 9999, g.randrange(1, 10000)]),
        "field_695": g.randrange(0, 1000), "field_696": g.randrange(0, 1000),
        "field_697": g.randrange(0, 256), "field_698": g.randrange(0, 256), "field_699": g.randrange(0, 256),
        "field_700": g.randrange(0, 256), "field_701": g.choice([0, 1, 50, 120, 255, g.randrange(0, 400)]),
        "field_702": g.randrange(0, 256), "field_703": g.randrange(0, 256), "field_704": g.choice([0, 10, 100, 255, g.randrange(0, 300)]),
        "field_705": g.randrange(0, 256), "field_706": g.randrange(0, 256), "field_707": g.randrange(0, 256),
        "field_708": g.randrange(0, 256), "field_737": g.choice([8, 16, 24]),
        "field_709": [bits(g, 9, 0.2) for _ in range(5)], "field_710": [bits(g, 8, 0.2) for _ in range(3)],
        "field_711": bits(g, 16, 0.1), "field_712": edge(0, 0, 10, 50, 99, 100), "field_713": bits(g, 16, 0.1),
        "field_716": g.randrange(2), "field_717": g.choice([0, 0, 2, 4]), "field_718": g.choice([100, 100, 50, 200, g.randrange(0, 300)]),
        "field_719": g.choice([0, 0, bits(g, 9, 0.2)]), "field_720": g.choice([0, 0, bits(g, 8, 0.2)]),
        "field_721": bits(g, 16, 0.08), "field_722": bits(g, 32, 0.08), "field_723": bits(g, 32, 0.05),
        "field_724": bits(g, 32, 0.08), "field_725": bits(g, 16, 0.05),
        "field_726": g.choice([0, 0, g.randrange(-20000, 20000)]), "field_727": g.choice([0, 0, g.randrange(-500, 500)]),
        "field_728": g.choice([0, g.randrange(-2000, 2000)]), "field_729": g.choice([0, 0, g.randrange(-200, 200)]),
        "field_730": bits(g, 16, 0.05), "field_732": bits(g, 16, 0.05),
        "field_739": edge(24, 32, 40), "field_740": edge(24, 32, 40), "field_741": edge(0, 50, 100, 100, 150, 200),
        "field_742": edge(24, 32, 40, 120), "field_743": edge(0, 100, 100, 150),
        "field_744": g.random() < 0.3, "field_745": g.randrange(2), "field_746": [0, 0], "field_747": [0, 0],
        "field_748": g.choice([-1, -1, 0, 1]), "field_750": 0, "field_758": bits(g, 10, 0.1),
        "field_761": [g.choice([0, 0, 50, 100, 150, g.randrange(0, 300)]) for _ in range(44)],
        "field_772": g.randrange(0, 20), "field_778": edge(0, 0, 1, 2), "field_779": g.randrange(n_magic),
        "field_780": 0, "field_789": None, "field_790": 0, "field_791": 0,
        "field_808": g.random() < 0.2, "field_809": g.random() < 0.05,
        "field_714": bits(g, 18, 0.1), "field_734": bits(g, 18, 0.05), "field_735": [g.randrange(0, 50) for _ in range(18)],
        "field_736": 0, "field_759": 0, "field_792": g.randrange(n_magic), "field_810": False, "field_811": 0,
    }
    a["field_694"] = g.randrange(0, a["field_693"] + 1)
    a["field_761"][11] = g.choice([0, 1, 2, 5])
    a["field_761"][28] = g.randrange(0, 6)
    a["field_761"][29] = bits(g, 9, 0.3)
    named = [i for i, it in enumerate(items) if it and it["field_256"]]
    for h in range(2):
        if g.random() < 0.7:
            iid = g.choice(named)
            a["field_746"][h] = iid
            a["field_747"][h] = items[iid]["field_258"]
    if g.random() < 0.5:
        a["field_750"] = g.choice(named)
    a["field_780"] = g.choice(named)
    return a


def random_member(g, items):
    named = [i for i, it in enumerate(items) if it and it["field_256"]]
    m = {"field_181": [0 if g.random() < 0.3 else g.choice(named) for _ in range(5)],
         "field_200": g.randrange(99), "field_201": g.randrange(10000), "field_202": g.randrange(1000),
         "field_203": 0, "field_204": bits(g, 16, 0.1), "field_205": bits(g, 16, 0.2),
         "field_206": bits(g, 8, 0.2), "field_207": bits(g, 16, 0.1), "field_208": g.randrange(2),
         "field_209": [0] * 32,
         "field_212": [g.randrange(1, 10000), g.randrange(1000)] + [g.randrange(1, 256) for _ in range(5)]
         + [g.randrange(0, 300), g.randrange(0, 200)] + [g.randrange(0, 200) for _ in range(4)],
         "field_213": [g.randrange(0, 300) for _ in range(2)], "field_214": [g.randrange(0, 200) for _ in range(2)],
         "field_215": [bits(g, 8, 0.2) for _ in range(2)], "field_216": [bits(g, 8, 0.2) for _ in range(2)],
         "field_217": [bits(g, 15, 0.1) for _ in range(2)], "field_218": [g.choice([0, 10, 50]) for _ in range(2)],
         "field_219": [g.choice([-1, 0] + named) for _ in range(2)], "field_220": [g.randrange(0, 17) for _ in range(2)],
         "field_221": [bits(g, 8, 0.2) for _ in range(5)], "field_222": [bits(g, 8, 0.2) for _ in range(3)],
         "field_223": bits(g, 15, 0.1), "field_224": bits(g, 15, 0.1), "field_225": bits(g, 18, 0.05)}
    for k in (3, 4, 19, 20, 22, 23, 24, 26, 27):
        if g.random() < 0.3:
            m["field_209"][k] = g.choice([-50, 10, 25, 50, 150])
    return m


def s16b(v):
    return list((v & 0xFFFF).to_bytes(2, "big"))


def s32b(v):
    return list((v & 0xFFFFFFFF).to_bytes(4, "big"))


def random_reference(g):
    """(target, p2, k, i) for GetReference, mostly in range."""
    t = g.choice([0, 1, 2, 3, 3, 4, 9, 10, 12, 15, 16, 18, 1, 3])
    if t == 0:
        return t, g.randrange(3), g.randrange(3), g.choice([0, 3, 9, g.randrange(10), 10])
    if t in (1, 3):
        bank = g.choice([0, 1, 2, 3, 4, 5, 5, 6])
        lim = (FV.FLAG_WORDS.get(bank, 1) * 32) if t == 1 else FV.VAR_SIZES.get(bank, 2)
        return t, g.randrange(5), bank, g.choice([g.randrange(lim), 0, lim - 1, g.randrange(lim)])
    if t == 4:
        k = g.choice([0, 1, 2, 3, 4, 6])
        i = g.randrange(1 if k == 6 else 17)
        if k == 6:
            i = 1
        return t, g.choice([0, 1, 4, 7, g.randrange(22)]), k, i
    if t == 15:
        k = g.randrange(-5, 50)
        return t, 0, k, k + g.randrange(0, 40)
    if t == 18:
        return t, g.randrange(4), g.randrange(6), 0
    return t, g.randrange(-3, 16), g.randrange(-100, 300), g.randrange(-1000, 100000)


def random_vm_op(g):
    op = g.choice(FIELDVM_OPS)
    if op == 0x03:
        t, p2, k, i = random_reference(g)
        bank = g.choice([0, 1, 2, 3, 4, 5])
        idx = g.randrange(FV.VAR_SIZES.get(bank, 2))
        mask = g.choice([0, 0, 0, 1 << g.randrange(6), g.randrange(64)])
        vals = [bank, idx, g.choice([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]), p2, k]
        if mask:                                 # indirect operands name small bank-2 vars
            vals = [g.randrange(32) if mask >> j & 1 else v for j, v in enumerate(vals)]
            i = g.randrange(32) if mask >> 5 & 1 else i
        b = [0x03, t, mask]
        for v in vals:
            b += s16b(v)
        return bytes(b + s32b(i))
    if op == 0x04:
        bank = g.choice([0, 1, 2, 3, 4, 5])
        n = g.randrange(FV.FLAG_WORDS.get(bank, 1) * 32)
        mask = g.choice([0, 0, g.randrange(8)])
        vals = [bank, n, g.choice([0, 1, 2, 2, 3])]
        vals = [g.randrange(32) if mask >> j & 1 else v for j, v in enumerate(vals)]
        return bytes([0x04, mask] + [x for v in vals for x in s16b(v)])
    if op == 0x07:
        ind = g.random() < 0.2
        return bytes([0x07, int(ind)] + s32b(g.randrange(32) if ind else g.choice([100, -500, 10 ** 9, -10 ** 9])))
    if op == 0x3d:
        mask = g.choice([0, 0, g.randrange(128)])
        b = [0x3d, mask]
        for side in range(2):
            t, p2, k, i = random_reference(g)
            vals = [p2, k, i]
            vals = [g.randrange(32) if mask >> (side * 3 + j) & 1 else v for j, v in enumerate(vals)]
            b += [g.randrange(4), t] + s16b(vals[0]) + s16b(vals[1]) + s32b(vals[2])
        cmp = g.randrange(32) if mask >> 6 & 1 else g.choice(list(range(10)))
        return bytes(b + s16b(cmp) + s16b(g.randrange(200)))
    if op == 0x3f:
        return bytes([0x3f] + s16b(g.randrange(-5, 300)))
    if op == 0x4f:
        n = g.randrange(0, 17)
        return bytes([0x4f, g.randrange(2)] + s16b(g.randrange(-5, 600)) + [g.randrange(256) for _ in range(6)]
                     + [n] + [x for _ in range(16) for x in s16b(g.randrange(-3, 640))])
    if op == 0x40:
        n = g.choice([0, 1, 2, 3, 4])
        return bytes([0x40, n] + [x for _ in range(max(n, 1)) for x in s16b(g.randrange(300))])
    bank = g.choice([0, 1, 2, 3, 4, 5, 7])
    n = g.randrange(0, 6)
    b = [0x6b, bank, n]
    for _ in range(n):
        b += s16b(g.randrange(FV.VAR_SIZES.get(bank, 2))) + s32b(g.randrange(-(1 << 31), 1 << 31))
    return bytes(b)
