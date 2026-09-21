"""Tests for ffd.shops: money, the bag, the shop screens and op 0x4f shop blocks.

Tiers (``python -m unittest discover -s tests`` from Python/):

* synthetic — hand-built states; expected values worked out by hand from
              docs/formats/shops.md (not by running the model);
* vectors   — tests/fixtures/shop_oracle_vectors.json: synthetic inputs and the
              outputs of the ORIGINAL ARM64 routines (tools/shop_oracle.py);
* retail    — skip unless the user's boot_data.dat exists (FFD_BOOT=...) — and,
              for the shop census, the extracted OBB directory (FFD_OBB=...);
* oracle    — skip unless unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY=...).
"""

import json
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY_ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(PY_ROOT)
sys.path.insert(0, PY_ROOT)
sys.path.insert(0, os.path.join(PY_ROOT, 'tools'))

from ffd.battle import actor as A  # noqa: E402
from ffd.shops import model as M  # noqa: E402
from ffd.shops import parser as SP  # noqa: E402
from ffd.shops import vectors as SV  # noqa: E402


def _find(env, *rel):
    p = os.environ.get(env)
    if p and os.path.exists(p):
        return p
    for r in rel:
        q = os.path.join(PROJECT, *r)
        if os.path.exists(q):
            return q
    return None


BOOT = _find('FFD_BOOT', ('Android', 'raw_obb', 'boot_data.dat'), ('Android', 'proper_obb', 'boot_data.dat'))
OBB = _find('FFD_OBB', ('Android', 'proper_obb'))
SO = _find('FFD_LIBJNIPROXY', ('Android', 'FF DIMENSIONS', 'lib', 'arm64-v8a', 'libjniproxy.so'))
VECTORS = os.path.join(HERE, 'fixtures', 'shop_oracle_vectors.json')


def item(price, flags=0, typ=0):
    it = A.Item()
    it.price, it.flags, it.type = price, flags, typ
    return it


def economy():
    e = M.Economy()
    e.items = {420: item(30), 421: item(150), 425: item(50000, 0x10), 19: item(0, 0x8, 1),
               500: item(0, 0, 0x19)}
    return e


# =============================================================== synthetic ===

class TestMoneyAndBag(unittest.TestCase):
    def test_money_clamps_per_side(self):
        e = economy()
        e.money = [99_999_990, 5]
        M.add_money(e, 20)
        self.assertEqual(e.money, [99_999_999, 5])
        e.side = 1
        M.add_money(e, -10)
        self.assertEqual(e.money, [99_999_999, 0])
        M.set_money(e, -3)
        self.assertEqual(M.get_money(e), 0)

    def test_add_item(self):
        e = economy()
        e.bag[0] = 421
        e.counts = {421: 98}
        self.assertEqual(M.add_item(e, 421, 5), 4)            # only one more fits
        self.assertEqual(e.counts[421], 99)
        self.assertEqual(M.add_item(e, 420, 3), 0)            # first empty slot
        self.assertEqual(e.bag[:3], [421, 420, 0])
        self.assertEqual(M.add_item(e, 421, -99), 0)          # stack gone: slot freed
        self.assertEqual(e.bag[:3], [0, 420, 0])
        self.assertEqual(M.add_item(e, 500, 2), 2)            # type 0x19 is never stored
        self.assertNotIn(500, e.counts)

    def test_sell_price(self):
        self.assertEqual(M.sell_price(item(30)), 15)
        self.assertEqual(M.sell_price(item(31)), 15)
        self.assertEqual(M.sell_price(item(50000, 0x10)), 1)  # Elixir-style: 1 gil
        self.assertEqual(M.sell_price(item(-3)), -1)          # C division truncates
        self.assertFalse(M.sellable(item(0, 0x8)))

    def test_sell_list(self):
        e = economy()
        e.bag[3], e.bag[7] = 420, 19
        self.assertEqual(M.make_sell_list(e), 2)
        self.assertEqual(e.list, [420, 19])
        self.assertEqual(e.list_enabled, 0b01)                # 19 cannot be sold


class TestShopBlock(unittest.TestCase):
    BLOCK = bytes([0x4f, 0, 0, 38, 0, 0, 0, 47, 1, 3, 1, 0xa4, 1, 0xac, 1, 0xb0]) + bytes(122)

    def test_parse(self):
        sh = SP.parse_shop_block(self.BLOCK)
        self.assertEqual((sh.type, sh.title, sh.ids, sh.unused), (0, 38, [420, 428, 432], (0, 47, 1)))
        self.assertEqual(len(self.BLOCK), SP.SHOP_BLOCK_LEN)

    def test_script_shop_state(self):
        e = M.Economy()
        e.shop_ids = [9] * 64
        M.script_shop(e, self.BLOCK)
        self.assertEqual((e.shop_type, e.shop_count, e.shop_title), (0, 3, 38))
        self.assertEqual(e.shop_ids[:4], [420, 428, 432, 0])

    def test_words_are_sign_extended(self):
        blk = bytearray(self.BLOCK)
        blk[10:12] = b'\x80\x01'
        self.assertEqual(SP.parse_shop_block(bytes(blk)).ids[0], -32767)


class TestBuying(unittest.TestCase):
    def setUp(self):
        e = economy()
        e.money = [400, 0]
        e.shop_count, e.shop_ids = 2, [420, 421] + [0] * 62
        e.counts = {420: 0, 421: 90}
        m = M.ShopMenu()
        self.e, self.m = e, m

    def test_quantity(self):
        m = M.ShopMenu()
        self.assertEqual(M.shop_item_num(m, 5, 20, M.K_UP), 15)
        self.assertEqual(M.shop_item_num(m, 15, 20, M.K_UP), 20)
        self.assertEqual(M.shop_item_num(m, 5, 20, M.K_DOWN), 1)
        m.hold = M.B_PLUS
        self.assertEqual(M.shop_item_num(m, 5, 20, 0), 6)

    def test_pick_then_quantity_then_pay(self):
        e, m = self.e, self.m
        m.cursor = 1
        M.buy_select(e, m, 0, M.K_OK)
        self.assertEqual((m.state, m.qty, m.item, m.total), (2, 1, 421, 150))
        # +10 wanted, but only 9 fit (90 owned) and 400 gil buys 2 at 150
        M.buy_item(e, m, M.K_UP, 0)
        self.assertEqual((m.qty, m.total), (2, 300))
        M.buy_item(e, m, 0, M.K_OK)
        self.assertEqual((e.money[0], e.counts[421], m.state), (100, 92, 4))

    def test_refusals(self):
        e, m = self.e, self.m
        e.counts[420] = 99
        M.buy_select(e, m, 0, M.K_OK)
        self.assertIn(('GameClass::StartDialog', M.MSG_FULL), e.hooks)
        e.hooks, e.counts[420], e.money = [], 0, [10, 0]
        M.buy_select(e, m, 0, M.K_OK)
        self.assertIn(('GameClass::StartDialog', M.MSG_NO_MONEY), e.hooks)
        self.assertEqual(m.state, 0)

    def test_magic_shop_teaches_the_side(self):
        e, m = self.e, self.m
        e.shop_type, e.shop_ids = 1, [28] + [0] * 63
        e.magic = {28: A.Magic()}
        e.magic[28].price = 300
        M.buy_select(e, m, 0, M.K_OK)
        self.assertEqual((m.state, m.total), (3, 300))
        M.buy_magic(e, m, M.K_OK)
        self.assertTrue(M.is_learn_magic_global(e, 28))
        self.assertEqual(e.money[0], 100)
        e.hooks = []
        m.state = 0
        e.money[0] = 1000
        M.buy_select(e, m, 0, M.K_OK)                         # already known
        self.assertIn(('GameClass::StartDialog', M.MSG_KNOWN), e.hooks)


class TestSelling(unittest.TestCase):
    def setUp(self):
        e = economy()
        e.money = [0, 0]
        e.bag[0], e.bag[1], e.bag[2] = 420, 19, 425
        e.counts = {420: 12, 19: 1, 425: 3}
        M.make_sell_list(e)
        m = M.ShopMenu()
        m.cols = 2
        self.e, self.m = e, m

    def test_unsellable_is_refused(self):
        e, m = self.e, self.m
        e.list_cursor = m.cursor = 1
        m.item = 19
        M.sell_select(e, m, 0, M.K_OK)
        self.assertEqual(m.state, 0)
        self.assertIn(('SoundCtrlClass::ReserveSE', M.SE_BUZZER), e.hooks)

    def test_sell_all_of_a_stack(self):
        e, m = self.e, self.m
        m.item = 420
        M.sell_select(e, m, 0, M.K_OK)
        self.assertEqual((m.state, m.qty, m.total), (7, 1, 15))
        M.sell_item(e, m, M.K_UP, 0)                          # +10 -> 11 of 12
        self.assertEqual((m.qty, m.total), (11, 165))
        M.sell_item(e, m, M.K_RIGHT, 0)
        self.assertEqual((m.qty, m.total), (12, 180))
        M.sell_item(e, m, 0, M.K_OK)
        self.assertEqual(m.state, 8)
        M.sell_complete(e, m, 8)
        self.assertEqual((e.money[0], e.counts[420]), (180, 0))
        self.assertEqual(e.list, [19, 425])                   # list rebuilt
        self.assertEqual((m.state, m.item), (6, 19))

    def test_elixir_sells_for_one(self):
        e, m = self.e, self.m
        e.list_cursor = m.cursor = 2
        m.item = 425
        M.sell_select(e, m, 0, M.K_OK)
        self.assertEqual(m.total, 1)


# ================================================================= vectors ===

class TestShopVectors(unittest.TestCase):
    def test_all_vectors_replay(self):
        with open(VECTORS) as fh:
            data = json.load(fh)
        bad = [(v['case'], SV.replay(v)[1][:2]) for v in data['cases'] if not SV.replay(v)[0]]
        self.assertEqual(bad, [])
        self.assertEqual({v['case'] for v in data['cases']}, set(SV.CALLS))


# ================================================================== retail ===

@unittest.skipUnless(BOOT, 'retail boot_data.dat not found (set FFD_BOOT)')
class TestRetailPrices(unittest.TestCase):
    def test_sell_rules_on_retail_items(self):
        from ffd.items.parser import parse_items_android
        with open(BOOT, 'rb') as fh:
            items = {r['id']: A.Item.from_body(r['body']) for r in parse_items_android(fh.read())}
        self.assertEqual(M.sell_price(items[420]), 15)        # Potion 30 G
        self.assertEqual(M.sell_price(items[425]), 1)         # Elixir 50 000 G
        self.assertEqual(M.sell_price(items[212]), 1)         # Shuriken
        self.assertFalse(M.sellable(items[19]))               # a price-0 legendary weapon


@unittest.skipUnless(BOOT and OBB and os.path.isdir(OBB or ''), 'needs FFD_BOOT and the OBB directory (FFD_OBB)')
class TestRetailShops(unittest.TestCase):
    def test_census(self):
        from pathlib import Path
        from ffd.items.parser import parse_items_android
        from ffd.abilities.parser import parse_magic_android

        class Files:
            def __init__(self, root):
                self.root = Path(root)
                self.names = [p.name for p in self.root.iterdir() if p.is_file()]

            def __iter__(self):
                return iter(self.names)

            def __contains__(self, k):
                return (self.root / Path(k).name).exists()

            def __getitem__(self, k):
                return (self.root / Path(k).name).read_bytes()
        shops = SP.iter_shops(Files(OBB))
        with open(BOOT, 'rb') as fh:
            boot = fh.read()
        items = {r['id']: A.Item.from_body(r['body']) for r in parse_items_android(boot)}
        magic = {r['id']: A.Magic.from_body(r['body']) for r in parse_magic_android(boot)}
        self.assertEqual(len(shops), 104)
        self.assertEqual(sorted({s.type for s in shops}), [0, 1])
        for s in shops:
            for i in s.ids:
                if s.is_magic:
                    self.assertIn(magic[i].category, (1, 2))
                    self.assertGreater(magic[i].price, 0)
                else:
                    self.assertGreater(items[i].price, 0)
                    self.assertTrue(M.sellable(items[i]))


# ================================================================== oracle ===

def _oracle():
    try:
        import shop_oracle
    except Exception:
        return None
    if not (SO and shop_oracle.HAVE_DEPS):
        return None
    return shop_oracle


@unittest.skipUnless(_oracle(), 'needs unicorn + pyelftools + libjniproxy.so (FFD_LIBJNIPROXY)')
class TestArmOracle(unittest.TestCase):
    def test_differential(self):
        so = _oracle()
        o = so.ShopOracle(SO)
        r = random.Random(2468)
        bad = []
        for name, fn in so.CASES.items():
            n = 0
            while n < 40:
                try:
                    ok, probs, _v = fn(o, r)
                except NotImplementedError:
                    continue
                n += 1
                if not ok:
                    bad.append((name, probs[:2]))
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
