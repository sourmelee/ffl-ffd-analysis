#!/usr/bin/env python3
"""Differential oracle for money, the bag and the shop screens (``ffd.shops.model``).

Runs the ORIGINAL routines of the user's own ``libjniproxy.so`` (arm64) under
Unicorn on random synthetic GameClass / MenuClass images and compares money,
bag counts and slots, shared magic bits, the shop definition, the sell list,
every MenuClass byte, the return value and the UI call trace (sound effects,
dialogs, widget resets) with the Python models.  Keys are stubbed
(``KeyRepeat(mask) = mask & R``, ``KeyTrigger(mask) = mask & T``).

    python tools/shop_oracle.py diff --n 2000
    python tools/shop_oracle.py export-vectors      # tests/fixtures/shop_oracle_vectors.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from battle_oracle import BattleOracle, demangle  # noqa: E402
from arm_harness import HAVE_DEPS, DEFAULT_SO, HEAP  # noqa: E402
from ffd.battle import actor as A  # noqa: E402
from ffd.battle.cint import s32  # noqa: E402
from ffd.shops import model as M  # noqa: E402
from ffd.shops import vectors as SV  # noqa: E402

NATIVE = ('MATH_', '_ZN9GameClass11GetItemDataEi', '_ZN9GameClass10GetMgcDataEi',
          '_ZN9GameClass8GetMoneyEv', '_ZN9GameClass8SetMoneyEi', '_ZN9GameClass8AddMoneyEi',
          '_ZN9GameClass7AddItemEii', '_ZN9GameClass8MakeListEiib',
          '_ZN9GameClass16LearnMagicGlobalEi', '_ZN9GameClass18IsLearnMagicGlobalEi',
          '_ZN9MenuClass16GetItemSealPriceEP9ITEM_DATA', '_ZN9MenuClass11ShopItemNumEii',
          '_Z13GetBuffToWordPci', '_ZN9GameClass13GetBuffToWordEPci')

SYM = {
    'get': '_ZN9GameClass8GetMoneyEv', 'set': '_ZN9GameClass8SetMoneyEi',
    'add': '_ZN9GameClass8AddMoneyEi', 'additem': '_ZN9GameClass7AddItemEii',
    'sellprice': '_ZN9MenuClass16GetItemSealPriceEP9ITEM_DATA',
    'makelist': '_ZN9GameClass8MakeListEiib', 'scriptshop': '_ZN10FieldClass10ScriptShopEPc',
    'itemnum': '_ZN9MenuClass11ShopItemNumEii',
    'buyselect': '_ZN9MenuClass21ShopFuncItemBuySelectEv',
    'buyitem': '_ZN9MenuClass19ShopFuncItemBuyItemEv',
    'buymagic': '_ZN9MenuClass20ShopFuncItemBuyMagicEv',
    'sellselect': '_ZN9MenuClass22ShopFuncItemSealSelectEv',
    'sellitem': '_ZN9MenuClass20ShopFuncItemSealItemEv',
    'sellcomplete': '_ZN9MenuClass24ShopFuncItemSealCompleteEv',
}

#: traced stubs -> argument registers recorded
TRACE = {'SoundCtrlClass::ReserveSE': (1,), 'GameClass::StartDialog': (3,),
         'MenuClass::ResetWidget': (), 'MenuClass::UpdateShopMemberAnimeOfItem': (1, 2),
         'MenuClass::ShopInitInternal': (1,), 'GameClass::GetListPageItemNum_01': ()}
BOOL_ARGS = {'MenuClass::ShopInitInternal'}

MENU = 0x34460
FIELD = 0x350d0
COUNTS = HEAP + 0x1E0000
BAG = HEAP + 0x1E1000
MSGTAB = HEAP + 0x1E2000
BLOCK = HEAP + 0x1E3000
RET = {'get': 'int', 'set': 'void', 'add': 'void', 'additem': 'int', 'sellprice': 'int',
       'makelist': 'int', 'scriptshop': 'void', 'itemnum': 'int', 'buyselect': 'int',
       'buyitem': 'void', 'buymagic': 'void', 'sellselect': 'int', 'sellitem': 'void',
       'sellcomplete': 'void'}


class ShopOracle(BattleOracle):
    def __init__(self, so_path=DEFAULT_SO):
        super().__init__(so_path, native=NATIVE)
        self.R = self.T = 0
        self.rows = 0
        self.retval['_ZN9GameClass9KeyRepeatEi'] = lambda a: int(bool(a[1] & self.R))
        self.retval['_ZN9GameClass10KeyTriggerEi'] = lambda a: int(bool(a[1] & self.T))
        self.retval['_ZN9GameClass21GetListPageItemNum_01Eii'] = lambda a: self.rows

        def memset(args):
            self.write(args[0], bytes([args[1] & 0xFF]) * (args[2] & 0xFFFFFFFF))
            return args[0]
        self.retval['memset'] = memset

    def install(self, e: M.Economy, m: M.ShopMenu):
        self.reset()
        gc = self.GC
        self.w32(gc + 0x21730, e.side)
        for s in (0, 1):
            self.w32(gc + 0x21488 + 4 * s, e.money[s])
        for i, it in e.items.items():
            self.write(self.item(i), it.b)
        for i, mg in e.magic.items():
            self.write(self.magic(i), mg.b)
        self.w64(gc + 0x25338, COUNTS)
        for i, n in e.counts.items():
            self.w32(COUNTS + 4 * i, n)
        self.w64(gc + 0x25340, BAG)
        self.write(BAG, struct.pack('<640i', *e.bag))
        for s, v in e.bag_magic.items():
            self.write(gc + 0x21494 + 0x20 * s, v)
        self.w32(gc + 0x19ec4, e.shop_type)
        self.w32(gc + 0x19ec8, e.shop_count)
        self.w32(gc + 0x19ecc, e.shop_title)
        self.w32(gc + 0x19ed0, e.shop_w6)
        self.w32(gc + 0x19ed4, e.shop_b8)
        self.write(gc + 0x19ed8, struct.pack('<64i', *e.shop_ids))
        self.w32(gc + 0x17654, len(e.list))
        self.w32(gc + 0x17658, e.list_cursor)
        self.w32(gc + 0x17660, e.list_top)
        self.write(gc + 0x1766c, struct.pack(f'<{len(e.list)}i', *e.list))
        self.write(gc + 0x1856c, e.list_enabled.to_bytes(80, 'little'))
        self.w64(gc + 0x4de00, MSGTAB)
        for off in (M.MSG_NO_MONEY, M.MSG_FULL, M.MSG_KNOWN):
            self.w64(MSGTAB + off, off)
        self.write(gc + MENU, m.b)
        self._used = self.rand_sequence([])

    def readback(self, e: M.Economy):
        gc = self.GC
        out = M.Economy()
        out.side = self.r32(gc + 0x21730)
        out.money = [s32(self.r32(gc + 0x21488 + 4 * s)) for s in (0, 1)]
        out.counts = {i: s32(self.r32(COUNTS + 4 * i)) for i in e.counts}
        out.bag = list(struct.unpack('<640i', self.read(BAG, 0xa00)))
        out.bag_magic = {s: self.read(gc + 0x21494 + 0x20 * s, 32) for s in e.bag_magic}
        out.shop_type = s32(self.r32(gc + 0x19ec4))
        out.shop_count = s32(self.r32(gc + 0x19ec8))
        out.shop_title = s32(self.r32(gc + 0x19ecc))
        out.shop_w6 = s32(self.r32(gc + 0x19ed0))
        out.shop_b8 = s32(self.r32(gc + 0x19ed4))
        out.shop_ids = list(struct.unpack('<64i', self.read(gc + 0x19ed8, 256)))
        n = s32(self.r32(gc + 0x17654))
        out.list = list(struct.unpack(f'<{max(n, 0)}i', self.read(gc + 0x1766c, 4 * max(n, 0))))
        out.list_cursor = s32(self.r32(gc + 0x17658))
        out.list_top = s32(self.r32(gc + 0x17660))
        out.list_enabled = int.from_bytes(self.read(gc + 0x1856c, 80), 'little')
        return out, self.read(gc + MENU, M.ShopMenu.SIZE)

    def trace(self):
        out = []
        for n, args in self.calls:
            name = demangle(n)
            if name not in TRACE:
                continue
            vals = [args[i] & (0xFF if name in BOOL_ARGS else 0xFFFFFFFF) for i in TRACE[name]]
            out.append([name] + [s32(v) for v in vals])
        return out


# ------------------------------------------------------------ generators ---

def rand_item(r):
    it = A.Item()
    it.type = r.choice([0, 0, r.randint(1, 23), 0x19, r.randint(24, 30)])
    it.price = r.choice([0, 30, r.randint(1, 60000), r.randint(0, 99_999_999), -r.randint(1, 50)])
    it.flags = r.choice([0, 0, 0x8, 0x10, 0x18, r.getrandbits(16)])
    return it


def rand_economy(r):
    e = M.Economy()
    e.side = r.randint(0, 1)
    e.money = [r.choice([0, r.randint(0, 5000), r.randint(0, 99_999_999), 99_999_999]) for _ in range(2)]
    ids = sorted({r.randint(1, 639) for _ in range(r.randint(1, 30))})
    for i in ids:
        e.items[i] = rand_item(r)
        e.counts[i] = r.choice([0, 0, 1, r.randint(1, 99), 98, 99])
    for i in ids:
        if e.counts[i]:
            e.bag[r.choice([k for k in range(640) if e.bag[k] == 0][:60])] = i
    for sid in range(r.randint(0, 40)):
        mg = A.Magic()
        mg.price = r.choice([0, 300, r.randint(1, 20000)])
        e.magic[sid] = mg
    for s in (0, 1):
        e.bag_magic[s] = bytes(r.getrandbits(8) & r.choice([0, 0xff, 0x11]) for _ in range(32))
    e.shop_type = r.choice([0, 0, 0, 1])
    e.shop_count = r.randint(1, 12)
    pool = ids if e.shop_type == 0 else (list(e.magic) or [1])
    e.shop_ids = [r.choice(pool) for _ in range(e.shop_count)] + [0] * (64 - e.shop_count)
    e.shop_title = r.randint(0, 50)
    return e


def rand_menu(r, e):
    m = M.ShopMenu()
    m.cursor = r.randint(0, max(0, e.shop_count - 1))
    m.qty = r.randint(1, 20)
    m.item = r.choice(list(e.items) or [1])
    m.total = r.randint(0, 100000)
    m.state = r.randint(0, 8)
    m.bag_not_empty = r.randint(0, 1)
    m.timer = r.choice([0, 0, 1, -1])
    m.row_h, m.view_h, m.cols = r.choice([0, 30, 44]), r.randint(0, 300), r.choice([1, 2, 3])
    m.scroll = r.randint(0, 500)
    return m


def rand_keys(r, dirs=True):
    R = 0
    if dirs and r.random() < 0.5:
        R = r.choice([M.K_UP, M.K_DOWN, M.K_LEFT, M.K_RIGHT, M.K_UP | M.K_RIGHT])
    T = r.choice([0, 0, M.K_OK, M.K_CANCEL, M.K_OK | M.K_CANCEL])
    return R, T


# -------------------------------------------------------------- cases ---

def _run(o, name, e, m, args, call):
    state = SV.encode(e, m)
    o.install(e, m)
    o.R, o.T, o.rows = args.get('R', 0), args.get('T', 0), args.get('rows', 0)
    ret = call()
    rt = RET[name if name != 'money' else args['op']]
    ret = 0 if rt == 'void' else s32(ret & 0xFFFFFFFF)
    got, menu = o.readback(e)
    expect = SV.result(got, M.ShopMenu(menu), ret, state)
    expect['hooks'] = o.trace()
    vec = {'case': name, 'routine': SV.CALLS[name][0], 'args': args, 'state': state, 'expect': expect}
    ok, probs = SV.replay(vec)
    return ok, probs, vec


def case_money(o, r):
    e, op = rand_economy(r), r.choice(['get', 'set', 'add'])
    v = r.choice([r.randint(-200000, 200000), r.randint(-2**31, 2**31 - 1), 99_999_999, -1])
    return _run(o, 'money', e, M.ShopMenu(), {'op': op, 'v': v}, lambda: o.call(SYM[op], o.GC, v))


def case_additem(o, r):
    e = rand_economy(r)
    iid = r.choice(list(e.items))
    n = r.choice([1, -1, r.randint(-120, 120), 99, -99, 2**31 - 1])
    return _run(o, 'additem', e, M.ShopMenu(), {'id': iid, 'n': n},
                lambda: o.call(SYM['additem'], o.GC, iid, n))


def case_sellprice(o, r):
    e = rand_economy(r)
    iid = r.choice(list(e.items))
    return _run(o, 'sellprice', e, M.ShopMenu(), {'id': iid},
                lambda: o.call(SYM['sellprice'], o.GC + MENU, o.item(iid)))


def case_makelist(o, r):
    e = rand_economy(r)
    compact = r.random() < 0.8
    e.list = [r.randint(0, 5)] * r.randint(0, 3)          # stale content
    e.list_cursor, e.list_top = r.randint(0, 5), r.randint(0, 5)
    return _run(o, 'makelist', e, M.ShopMenu(), {'compact': int(compact)},
                lambda: o.call(SYM['makelist'], o.GC, 4, 0, int(compact)))


def case_scriptshop(o, r):
    e = rand_economy(r)
    n = r.choice([0, r.randint(1, 20), 64, 70])
    blk = bytes([0x4f]) + bytes(r.getrandbits(8) for _ in range(8)) + bytes([n]) + \
        b''.join(struct.pack('>H', r.choice([r.randint(0, 640), r.getrandbits(16)])) for _ in range(64))

    def call():
        o.write(BLOCK, blk)
        return o.call(SYM['scriptshop'], o.GC + FIELD, BLOCK)
    return _run(o, 'scriptshop', e, M.ShopMenu(), {'block': blk.hex()}, call)


def case_itemnum(o, r):
    e, m = rand_economy(r), M.ShopMenu()
    m.hold = r.choice([0, 0, M.B_PLUS, M.B_MINUS])
    R, _T = rand_keys(r)
    n, lim = r.randint(-5, 120), r.choice([0, 1, r.randint(1, 99), 99])
    return _run(o, 'itemnum', e, m, {'n': n, 'limit': lim, 'R': R, 'hold': m.hold},
                lambda: o.call(SYM['itemnum'], o.GC + MENU, n, lim))


def _ui(o, r, name, dirs=True, prep=None):
    e = rand_economy(r)
    m = rand_menu(r, e)
    if prep:
        prep(e, m)
    R, T = rand_keys(r, dirs)
    m.tap = r.choice([0, 0, M.B_OK, M.B_BACK, M.B_SELL, M.B_TAB, M.B_BUY,
                      M.B_LIST + r.randint(0, 12)])
    m.hold = r.choice([0, 0, 0, M.B_PLUS, M.B_MINUS])
    args = {'R': R, 'T': T, 'tap': m.tap, 'hold': m.hold}
    if name == 'sellcomplete':
        args['rows'] = r.randint(1, 12)
    return _run(o, name, e, m, args, lambda: o.call(SYM[name], o.GC + MENU))


def _sell_prep(e, m):
    M.make_sell_list(e, True)
    if e.list:
        e.list_cursor = min(len(e.list) - 1, e.list_cursor)
        m.cursor = e.list_cursor if len(e.list) and m.cursor % 3 else m.cursor
        m.item = e.list[e.list_cursor]


def case_buyselect(o, r):
    def prep(e, m):
        m.item = e.shop_ids[m.cursor]
    e_type = r.random()
    return _ui(o, r, 'buyselect', dirs=True, prep=prep) if e_type < 0.5 else \
        _ui(o, r, 'buyselect', dirs=False, prep=prep)


def case_buyitem(o, r):
    return _ui(o, r, 'buyitem')


def case_buymagic(o, r):
    return _ui(o, r, 'buymagic', dirs=False)


def case_sellselect(o, r):
    return _ui(o, r, 'sellselect', prep=_sell_prep)


def case_sellitem(o, r):
    return _ui(o, r, 'sellitem', prep=_sell_prep)


def case_sellcomplete(o, r):
    def prep(e, m):
        _sell_prep(e, m)
        if e.list and r.random() < 0.6:
            m.qty = e.counts.get(m.item, 0)
        e.list_top = r.randint(0, len(e.list) + 2)
        m.cursor = r.choice([m.cursor, len(e.list) - 1, r.randint(0, len(e.list) + 2)])
    return _ui(o, r, 'sellcomplete', prep=prep)


CASES = {'money': case_money, 'additem': case_additem, 'sellprice': case_sellprice,
         'makelist': case_makelist, 'scriptshop': case_scriptshop, 'itemnum': case_itemnum,
         'buyselect': case_buyselect, 'buyitem': case_buyitem, 'buymagic': case_buymagic,
         'sellselect': case_sellselect, 'sellitem': case_sellitem, 'sellcomplete': case_sellcomplete}
EXPORT_N = {'buyselect': 16, 'buyitem': 14, 'sellselect': 14, 'sellcomplete': 12}


def cmd_diff(o, args):
    names = args.cases.split(',') if args.cases else list(CASES)
    r = random.Random(args.seed)
    bad_total = 0
    for name in names:
        bad, first = 0, None
        for i in range(args.n):
            try:
                ok, probs, _v = CASES[name](o, r)
            except NotImplementedError:
                continue
            if not ok:
                bad += 1
                first = first or (i, probs)
        bad_total += bad
        print(f'{name:12s} {args.n - bad:6d}/{args.n} match'
              + (f'   first mismatch #{first[0]}: {first[1][:3]}' if first else ''))
    return bad_total


def cmd_export(o, args):
    import hashlib
    r = random.Random(args.seed)
    with open(args.so, 'rb') as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    out = {'schema': 'fforacle.shops/1', 'about': 'Synthetic inputs + outputs of the ORIGINAL FFD Android money / bag / shop '
                    'routines (libjniproxy.so arm64 under Unicorn, tools/shop_oracle.py). '
                    'No game data. Replay: ffd.shops.vectors.replay.',
           'so_sha256': sha, 'seed': args.seed, 'cases': []}
    for name, fn in CASES.items():
        k = 0
        while k < EXPORT_N.get(name, 8):
            try:
                ok, probs, vec = fn(o, r)
            except NotImplementedError:
                continue
            if not ok:
                raise SystemExit(f'model disagrees with ARM on {name}: {probs}')
            out['cases'].append(vec)
            k += 1
    with open(args.out, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {args.out}: {len(out['cases'])} vectors")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--so', default=os.environ.get('FFD_LIBJNIPROXY', DEFAULT_SO))
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('diff')
    p.add_argument('--n', type=int, default=1000)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--cases', default='')
    p = sub.add_parser('export-vectors')
    p.add_argument('--seed', type=int, default=20260922)
    p.add_argument('--out', default=os.path.join(os.path.dirname(HERE), 'tests', 'fixtures',
                                                 'shop_oracle_vectors.json'))
    args = ap.parse_args(argv)
    if not HAVE_DEPS:
        sys.exit('needs `pip install unicorn pyelftools`')
    o = ShopOracle(args.so)
    if args.cmd == 'diff':
        sys.exit(1 if cmd_diff(o, args) else 0)
    cmd_export(o, args)


if __name__ == '__main__':
    main()
