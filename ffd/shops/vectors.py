"""Redistribution-safe vectors for :mod:`ffd.shops.model` (synthetic states and the
outputs of the ORIGINAL routines, produced by ``tools/shop_oracle.py``)."""

from __future__ import annotations

from ..battle.actor import Item, Magic, ITEM_SIZE, MAGIC_SIZE
from ..battle.cint import s32
from ..battle.vectors import runs, unruns, changed
from . import model as M


def encode(e: M.Economy, m: M.ShopMenu) -> dict:
    return {
        'side': e.side, 'money': list(e.money),
        'items': {str(k): runs(v.b) for k, v in e.items.items() if any(v.b)},
        'magic': {str(k): runs(v.b) for k, v in e.magic.items() if any(v.b)},
        'counts': {str(k): v for k, v in e.counts.items()},
        'bag': [[k, v] for k, v in enumerate(e.bag) if v],
        'bag_magic': {str(k): bytes(v).hex() for k, v in e.bag_magic.items()},
        'shop': [e.shop_type, e.shop_count, e.shop_title, e.shop_w6, e.shop_b8,
                 [x for x in e.shop_ids]],
        'list': list(e.list), 'list_pos': [e.list_cursor, e.list_top], 'list_enabled': e.list_enabled,
        'menu': runs(m.b),
    }


def decode(d):
    e = M.Economy()
    e.side, e.money = d['side'], list(d['money'])
    e.items = {int(k): Item(unruns(v, ITEM_SIZE)) for k, v in d['items'].items()}
    e.magic = {int(k): Magic(unruns(v, MAGIC_SIZE)) for k, v in d['magic'].items()}
    e.counts = {int(k): v for k, v in d['counts'].items()}
    for k, v in d['bag']:
        e.bag[k] = v
    e.bag_magic = {int(k): bytes.fromhex(v) for k, v in d['bag_magic'].items()}
    (e.shop_type, e.shop_count, e.shop_title, e.shop_w6, e.shop_b8, ids) = d['shop']
    e.shop_ids = list(ids)
    e.list = list(d['list'])
    e.list_cursor, e.list_top = d['list_pos']
    e.list_enabled = d['list_enabled']
    m = M.ShopMenu(unruns(d['menu'], M.ShopMenu.SIZE))
    return e, m


def result(e, m, ret, before) -> dict:
    return {'ret': s32(ret), 'money': list(e.money),
            'counts': {str(k): v for k, v in sorted(e.counts.items())},
            'bag': [[k, v] for k, v in enumerate(e.bag) if v],
            'bag_magic': {str(k): bytes(v).hex() for k, v in sorted(e.bag_magic.items())},
            'shop': [e.shop_type, e.shop_count, e.shop_title, e.shop_w6, e.shop_b8, list(e.shop_ids)],
            'list': list(e.list), 'list_pos': [e.list_cursor, e.list_top],
            'list_enabled': e.list_enabled,
            'hooks': [list(h) for h in e.hooks],
            'menu': changed(unruns(before['menu'], M.ShopMenu.SIZE), m.b)}


def _menu(m, a):
    m.tap, m.hold = a.get('tap', 0), a.get('hold', 0)


CALLS = {
    'money': ('GameClass::GetMoney/SetMoney/AddMoney',
              lambda e, m, a: {'get': lambda: M.get_money(e),
                               'set': lambda: M.set_money(e, a['v']) or 0,
                               'add': lambda: M.add_money(e, a['v']) or 0}[a['op']]()),
    'additem': ('GameClass::AddItem', lambda e, m, a: M.add_item(e, a['id'], a['n'])),
    'sellprice': ('MenuClass::GetItemSealPrice', lambda e, m, a: M.sell_price(e.item(a['id']))),
    'makelist': ('GameClass::MakeList', lambda e, m, a: M.make_sell_list(e, bool(a['compact']))),
    'scriptshop': ('FieldClass::ScriptShop',
                   lambda e, m, a: M.script_shop(e, bytes.fromhex(a['block'])) or 0),
    'itemnum': ('MenuClass::ShopItemNum', lambda e, m, a: M.shop_item_num(m, a['n'], a['limit'], a['R'])),
    'buyselect': ('MenuClass::ShopFuncItemBuySelect',
                  lambda e, m, a: M.buy_select(e, m, a['R'], a['T'])),
    'buyitem': ('MenuClass::ShopFuncItemBuyItem', lambda e, m, a: M.buy_item(e, m, a['R'], a['T']) or 0),
    'buymagic': ('MenuClass::ShopFuncItemBuyMagic', lambda e, m, a: M.buy_magic(e, m, a['T']) or 0),
    'sellselect': ('MenuClass::ShopFuncItemSealSelect',
                   lambda e, m, a: M.sell_select(e, m, a['R'], a['T'])),
    'sellitem': ('MenuClass::ShopFuncItemSealItem', lambda e, m, a: M.sell_item(e, m, a['R'], a['T']) or 0),
    'sellcomplete': ('MenuClass::ShopFuncItemSealComplete',
                     lambda e, m, a: M.sell_complete(e, m, a['rows']) or 0),
}


def replay(vec):
    e, m = decode(vec['state'])
    ret = CALLS[vec['case']][1](e, m, vec['args'])
    got = result(e, m, ret, vec['state'])
    exp = vec['expect']
    probs = [f'{k}: {got[k]!r:.100} != {exp[k]!r:.100}' for k in exp if got.get(k) != exp[k]]
    return (not probs), probs
