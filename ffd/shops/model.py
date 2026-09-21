"""Money, bag and shop-menu rules — reference models of the original Android
routines, checked byte-for-byte by ``tools/shop_oracle.py``.

State lives in :class:`Economy` (the GameClass fields) and :class:`ShopMenu`
(the MenuClass fields the shop screens use).  Keys are modelled as two bit
masks: ``repeat`` (held direction keys, ``GameClass::KeyRepeat(mask)`` is true
when ``mask & repeat``) and ``trigger`` (``KeyTrigger``); touch input is the
MenuClass button ids ``tap`` (+0xba8) and ``hold`` (+0xbb0).

Spec: ``docs/formats/shops.md``.
"""

from __future__ import annotations

from ..battle.actor import ByteStruct, Item, Magic
from ..battle.cint import cdiv, s32

MONEY_MAX = 99_999_999
STACK_MAX = 99
BAG_SLOTS = 0x280
KEY_ITEM_TYPE = 0x19          # AddItem ignores items of this type

# key masks (GameClass::KeyRepeat / KeyTrigger)
K_UP, K_DOWN, K_LEFT, K_RIGHT = 0x20004, 0x80100, 0x10010, 0x40040
K_DIRS = 0xf0154
K_OK, K_CANCEL = 0x100020, 0x400000

# touch button ids (MenuClass +0xba8 tap / +0xbb0 hold)
B_PLUS, B_MINUS, B_OK, B_BACK = 0x193, 0x194, 0x195, 0x186
B_SELL, B_TAB = 0x2711, 0x18c
B_LIST = 20000                # list row k = 20000 + k
B_BUY = 10000                 # sell screen: back to the buy list

# dialog messages (offsets into the system-message pointer table at *(GC+0x4de00))
MSG_NO_MONEY, MSG_FULL, MSG_KNOWN = 0x610, 0x618, 0x630

# sound effects
SE_CURSOR, SE_BUZZER, SE_BUY = 1, 3, 4


class Economy:
    """The GameClass fields shops and the bag use."""

    def __init__(self):
        self.side = 0                    # GC+0x21730 (Light 0 / Dark 1)
        self.money = [0, 0]              # GC+0x21488 + side*4
        self.items = {}                  # id -> Item (GC+0x25380)
        self.magic = {}                  # id -> Magic (*(GC+0x343c0))
        self.counts = {}                 # *(GC+0x25338): id -> quantity
        self.bag = [0] * BAG_SLOTS       # *(GC+0x25340): item id per slot (0 = empty)
        self.bag_magic = {}              # side -> 32 B shared learned-magic bits (GC+0x21494)
        # shop definition (FieldClass::ScriptShop, GC+0x19ec4..)
        self.shop_type = 0               # 0 item shop, 1 magic shop
        self.shop_count = 0
        self.shop_title = 0              # message id of the title (DrawShopBg)
        self.shop_w6 = 0                 # stored, never read
        self.shop_b8 = 0                 # stored, never read
        self.shop_ids = [0] * 64
        # sell list (MakeList type 4, GC+0x17650..)
        self.list = []                   # GC+0x1766c ids, count +0x17654
        self.list_cursor = 0             # GC+0x17658
        self.list_top = 0                # GC+0x17660
        self.list_enabled = 0            # GC+0x1856c.. bit k: row k sellable
        self.hooks = []

    def hook(self, name, *args):
        self.hooks.append((name,) + args)

    def item(self, iid) -> Item:
        return self.items.get(iid) or Item()

    def mgc(self, mid) -> Magic:
        return self.magic.get(mid) or Magic()


class ShopMenu(ByteStruct):
    """MenuClass fields used by the shop (offsets from MenuClass)."""
    SIZE = 0xc10
    FIELDS = {
        'unk14': (0x14, 'i32'), 'cursor': (0x24, 'i32'), 'qty': (0x28, 'i32'),
        'item': (0x2c, 'i32'), 'total': (0x30, 'i32'), 'state': (0x40, 'i32'),
        'bag_not_empty': (0x300, 'u8'), 'has_equipment': (0x301, 'u8'),
        'detail_open': (0x303, 'u8'), 'timer': (0x3c8, 'i32'),
        'tap': (0xba8, 'i32'), 'hold': (0xbb0, 'i32'),
        'scroll': (0xbe4, 'i32'), 'row_h': (0xbf4, 'i32'), 'view_h': (0xbf8, 'i32'),
        'cols': (0xbfc, 'i32'),
    }


# ---------------------------------------------------------------- money ---

def get_money(e: Economy) -> int:
    return e.money[e.side]


def set_money(e: Economy, v: int) -> None:
    """GameClass::SetMoney: clamp 0..99,999,999 (per side)."""
    e.money[e.side] = min(max(s32(v), 0), MONEY_MAX)


def add_money(e: Economy, d: int) -> None:
    """GameClass::AddMoney."""
    e.money[e.side] = min(max(s32(e.money[e.side] + d), 0), MONEY_MAX)


# ------------------------------------------------------------------ bag ---

def add_item(e: Economy, iid: int, n: int) -> int:
    """GameClass::AddItem: items of type 0x19 are never stored; otherwise the
    quantity is clamped to 0..99, an item reaching 0 leaves its bag slot, an item
    arriving from 0 takes the first empty slot.  Returns what did not fit
    (``old + n - new``; ``n`` itself for type 0x19)."""
    if e.item(iid).type == KEY_ITEM_TYPE:
        return n
    old = e.counts.get(iid, 0)
    new = max(min(s32(old + n), STACK_MAX), 0)
    e.counts[iid] = new
    if new == 0:
        for k in range(BAG_SLOTS):
            if e.bag[k] == iid:
                e.bag[k] = 0
                break
    elif old == 0:
        for k in range(BAG_SLOTS):
            if e.bag[k] == 0:
                e.bag[k] = iid
                break
    return s32(old + n) - new


def sell_price(it: Item) -> int:
    """MenuClass::GetItemSealPrice: item flags bit4 -> 1 gil, else price / 2."""
    if (it.flags >> 4) & 1:
        return 1
    return cdiv(s32(it.price), 2)


def sellable(it: Item) -> bool:
    """Item flags bit3 = cannot be sold (MakeList greys it, the sell screen refuses)."""
    return not (it.flags >> 3) & 1


def learn_magic_global(e: Economy, sid: int) -> None:
    if sid < 0x100:
        buf = bytearray(e.bag_magic.get(e.side, bytes(32)))
        buf[sid >> 3] |= 1 << (sid & 7)
        e.bag_magic[e.side] = bytes(buf)


def is_learn_magic_global(e: Economy, sid: int) -> bool:
    if sid > 0xff:
        return False
    return bool((e.bag_magic.get(e.side, bytes(32))[sid >> 3] >> (sid & 7)) & 1)


def make_sell_list(e: Economy, compact: bool = True) -> int:
    """GameClass::MakeList(4, 0, compact): the bag in slot order (empty slots
    skipped when ``compact``); row k is enabled when the item is sellable.
    (Also stores an icon index per row from a UI table — not modelled.)"""
    e.list = [iid for iid in e.bag if not compact or iid != 0]
    e.list_cursor = e.list_top = 0
    e.list_enabled = sum(1 << k for k, iid in enumerate(e.list) if sellable(e.item(iid)))
    return len(e.list)


# ------------------------------------------------------ shop definition ---

def script_shop(e: Economy, block: bytes) -> None:
    """FieldClass::ScriptShop (event op 0x4f): ``[1]`` type, ``[2..3]`` title
    message id, ``[4..5]`` ignored, ``[6..7]`` and ``[8]`` stored but unused,
    ``[9]`` count, ``[10..]`` BE 16-bit ids (64 slots; unused slots cleared).
    ``GetBuffToWord`` sign-extends: words >= 0x8000 read as negative."""
    def w(o):
        v = (block[o] << 8) | block[o + 1]
        return v - 0x10000 if v & 0x8000 else v
    e.shop_type = block[1]
    e.shop_title = w(2)
    e.shop_w6 = w(6)
    e.shop_b8 = block[8]
    e.shop_count = block[9]
    e.shop_ids = [w(10 + 2 * k) if k < e.shop_count else 0 for k in range(64)]


# ------------------------------------------------------------ quantity ---

def shop_item_num(m: ShopMenu, n: int, limit: int, repeat: int) -> int:
    """MenuClass::ShopItemNum: left/−  −1, right/+  +1, up +10, down −10;
    clamped to 1..limit (limit applied first)."""
    if repeat & K_LEFT or m.hold == B_MINUS:
        v = n - 1
    elif repeat & K_RIGHT or m.hold == B_PLUS:
        v = n + 1
    elif repeat & K_UP:
        v = n + 10
    elif repeat & K_DOWN:
        v = n - 10
    else:
        v = n
    if limit <= v:
        v = limit
    if v < 2:
        v = 1
    return v


def _qty_keys(m: ShopMenu, repeat: int) -> bool:
    return bool(repeat & K_DIRS) or (m.hold - B_PLUS) & 0xFFFFFFFF <= 1


# ------------------------------------------------------------------ buy ---

def buy_select(e: Economy, m: ShopMenu, repeat: int, trigger: int) -> int:
    """MenuClass::ShopFuncItemBuySelect (item shops; magic shops without cursor
    movement): move the cursor, switch to selling, or pick the highlighted entry —
    refused when 99 are owned, the spell is already known, or money is short."""
    cur = m.cursor
    n = e.shop_count
    step = -1 if repeat & K_UP else (1 if repeat & K_DOWN else 0)
    v = cur + step
    sel = 0 if v < 0 else (n - 1 if n <= v else v)
    if B_LIST - 1 < m.tap < n + B_LIST and m.tap != cur + B_LIST:
        sel = m.tap - B_LIST
    if cur != sel:
        e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
        m.cursor = sel
        iid = e.shop_ids[sel]
        m.item = iid
        if e.shop_type != 0:
            raise NotImplementedError('magic-shop cursor animation is not modelled')
        e.hook('MenuClass::UpdateShopMemberAnimeOfItem', iid, 0)
        top = m.row_h * sel
        if m.scroll <= top:
            top = m.row_h + m.row_h * sel - m.view_h
            if top <= m.scroll:
                return 0
        m.scroll = top
        return 0
    if not trigger & K_OK and m.tap != cur + B_LIST:
        if trigger & K_CANCEL:
            e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
            return 1
        if m.tap == B_SELL:
            if m.bag_not_empty:
                e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
                e.hook('MenuClass::ShopInitInternal', 1)
                return 0
            e.hook('SoundCtrlClass::ReserveSE', SE_BUZZER)
        elif m.tap == B_TAB:
            m.unk14 = 0
            e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
        elif m.tap == B_BACK:
            e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
            return 1
        return 0
    iid = e.shop_ids[cur]
    if e.shop_type == 0:
        owned = e.counts.get(iid, 0)
        price = s32(e.item(iid).price)
        money = get_money(e)
        if owned > STACK_MAX - 1:
            e.hook('SoundCtrlClass::ReserveSE', SE_BUZZER)
            e.hook('GameClass::StartDialog', MSG_FULL)
            return 0
    else:
        price = s32(e.mgc(iid).price)
        known = is_learn_magic_global(e, iid)
        money = get_money(e)
        if known:
            e.hook('SoundCtrlClass::ReserveSE', SE_BUZZER)
            e.hook('GameClass::StartDialog', MSG_KNOWN)
            return 0
    if price <= money:
        e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
        m.qty, m.item, m.total = 1, iid, price
        m.state = 3 if e.shop_type != 0 else 2
        e.hook('MenuClass::ResetWidget')
        return 0
    e.hook('SoundCtrlClass::ReserveSE', SE_BUZZER)
    e.hook('GameClass::StartDialog', MSG_NO_MONEY)
    return 0


def buy_item(e: Economy, m: ShopMenu, repeat: int, trigger: int) -> None:
    """MenuClass::ShopFuncItemBuyItem: choose the quantity (1..99 − owned; if the
    total is more than the money, the most affordable quantity, at least 1),
    confirm (pay, add to the bag) or cancel."""
    n, iid, total = m.qty, m.item, m.total
    if not _qty_keys(m, repeat):
        if not trigger & K_OK and m.tap != B_OK:
            if trigger & K_CANCEL or m.tap == B_BACK:
                e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
                m.state = 0
                e.hook('MenuClass::ResetWidget')
            return
        e.hook('SoundCtrlClass::ReserveSE', SE_BUY)
        add_money(e, -total)
        add_item(e, iid, n)
        m.state = 4
        e.hook('MenuClass::ResetWidget')
        m.bag_not_empty = 1
        m.timer = 0
        return
    k = shop_item_num(m, n, STACK_MAX - e.counts.get(iid, 0), repeat)
    price = s32(e.item(iid).price)
    tot = s32(price * k)
    if k > 1 and get_money(e) < tot:
        k = cdiv(get_money(e), price) if price else 0
        if k < 2:
            k = 1
        tot = s32(k * price)
    if n != k:
        e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
        m.qty, m.total = k, tot


def buy_magic(e: Economy, m: ShopMenu, trigger: int) -> None:
    """MenuClass::ShopFuncItemBuyMagic: confirm = pay and learn the spell for the
    whole side (shared bag bits, LearnMagicGlobal); cancel = back."""
    if not trigger & K_OK and m.tap != B_OK:
        if trigger & K_CANCEL or m.tap == B_BACK:
            e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
            m.state = 0
            e.hook('MenuClass::ResetWidget')
        return
    e.hook('SoundCtrlClass::ReserveSE', SE_BUY)
    add_money(e, -m.total)
    learn_magic_global(e, m.item)
    m.state = 5
    e.hook('MenuClass::ResetWidget')
    m.timer = 0


# ----------------------------------------------------------------- sell ---

def sell_select(e: Economy, m: ShopMenu, repeat: int, trigger: int) -> int:
    """MenuClass::ShopFuncItemSealSelect: move in the sell list or pick the item —
    refused (buzzer) when it cannot be sold; the unit price is ``sell_price``."""
    iid = m.item
    cur_menu = m.cursor
    pos = e.list_cursor
    if not trigger & K_OK and m.tap != pos + B_LIST:
        if repeat & K_LEFT:
            nxt = pos - 1
        elif repeat & K_RIGHT:
            nxt = pos + 1
        elif repeat & K_UP:
            nxt = pos - m.cols
        elif repeat & K_DOWN:
            nxt = m.cols + pos
        else:
            nxt = m.tap - B_LIST if m.tap >= B_LIST else pos
        pos, picked = nxt, -1
    else:
        e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
        picked = e.list[pos] if 0 <= pos < len(e.list) else 0
    cur = e.list_cursor
    if pos >= 0 and pos != cur and pos < len(e.list):
        e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
        page = cdiv(pos, m.cols) if m.cols else 0
        e.list_cursor = pos
        top = s32(m.row_h * page)
        cur = pos
        if not top < m.scroll:
            top = s32(m.row_h + m.row_h * page - m.view_h)
            if m.scroll < top:
                m.scroll = top
        else:
            m.scroll = top
    if cur_menu == cur:
        if picked == -1:
            if trigger & K_CANCEL:
                e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
                return 1
            if m.tap == B_BUY:
                e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
                e.hook('MenuClass::ShopInitInternal', 0)
            elif m.tap == B_BACK:
                e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
                return 1
        elif sellable(e.item(iid)):
            if iid > 0:
                e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
                m.state = 7
                e.hook('MenuClass::ResetWidget')
                e.hook('MenuClass::UpdateShopMemberAnimeOfItem', iid, 1)
                m.qty, m.item, m.total = 1, iid, sell_price(e.item(iid))
                return 0
        else:
            e.hook('SoundCtrlClass::ReserveSE', SE_BUZZER)
    else:
        m.cursor = cur
        iid = e.list[cur] if 0 <= cur < len(e.list) else 0
        m.item = iid
        e.hook('MenuClass::UpdateShopMemberAnimeOfItem', iid, 1)
    return 0


def sell_item(e: Economy, m: ShopMenu, repeat: int, trigger: int) -> None:
    """MenuClass::ShopFuncItemSealItem: quantity 1..owned, total = unit × n;
    confirm -> the completion step, cancel -> back to the list."""
    iid = m.item
    if not _qty_keys(m, repeat):
        if not trigger & K_OK and m.tap != B_OK:
            if trigger & K_CANCEL or m.tap == B_BACK:
                e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
                m.state = 6
                e.hook('MenuClass::ResetWidget')
            return
        e.hook('SoundCtrlClass::ReserveSE', SE_BUY)
        m.state = 8
        e.hook('MenuClass::ResetWidget')
        m.timer = 0
        return
    n = m.qty
    k = shop_item_num(m, n, e.counts.get(iid, 0), repeat)
    if n != k:
        e.hook('SoundCtrlClass::ReserveSE', SE_CURSOR)
        m.qty, m.total = k, s32(sell_price(e.item(iid)) * k)


def sell_complete(e: Economy, m: ShopMenu, page_rows: int) -> None:
    """MenuClass::ShopFuncItemSealComplete (after the one-frame delay): receive
    the money, remove the items; when the stack is gone rebuild the sell list and
    keep the cursor on screen (``page_rows`` = GetListPageItemNum_01)."""
    t = m.timer
    m.timer = t + 1
    if t < 0:
        return
    add_money(e, m.total)
    add_item(e, m.item, -m.qty)
    if e.counts.get(m.item, 0) == 0:
        pos, top = m.cursor, e.list_top
        cnt = make_sell_list(e, True)
        m.bag_not_empty = int(cnt > 0)
        e.hook('GameClass::GetListPageItemNum_01')
        last = max(len(e.list) - 1, 0)
        pos = min(last, pos)
        top = max(top, pos - page_rows + 1)
        top = min(top, pos)
        over = max(top + page_rows - len(e.list), 0)
        top = max(top - (over & ~1), 0)
        e.list_cursor, e.list_top = pos, top
        if m.bag_not_empty:
            m.cursor = pos
            m.item = e.list[pos]
            e.hook('MenuClass::UpdateShopMemberAnimeOfItem', m.item, 1)
    if len(e.list) == 0:
        e.hook('MenuClass::ShopInitInternal', 0)
    else:
        m.state = 6
        e.hook('MenuClass::ResetWidget')
