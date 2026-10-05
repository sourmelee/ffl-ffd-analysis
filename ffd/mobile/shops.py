"""FFL Mobile shops — event op 0x4f and the shop menu rules (``class_5`` / ``g``).

Op 0x4f (``i.method_280``): ``[0x4f, type, title s16, 5 unused bytes, n, 16 x id s16]`` (41 operand bytes)
-> ``j.field_925`` type (0 items, else magic), ``field_927`` title string id
(``i.method_302``), ``field_926`` count, ``field_928[16]`` ids (slots past ``n`` = 0).

Menu rules (decompile-read from the jar's ``class_5``; the op itself is oracle-checked
by ``tools/mobile_oracle.py fieldvm``):

* buy price = item ``field_259`` / magic ``field_152`` — no rate operand (the s16 after
  the type is the shop's *title*);
* refused when 99 are owned (message 195), when a spell is already known by the side
  (``j.method_996``, message 198), when the price exceeds the gil (message 194);
* quantity: left/right +-1, up/down +-10 (``method_168``), clamped to 1 .. 99 - owned;
  if the total exceeds the gil, the quantity falls back to gil // price (at least 1);
* buying a spell calls ``j.method_997`` (the side learns it);
* sell price = 1 when item flags (``field_269``) bit4, else price / 2; flags bit3 cannot
  be sold; quantity 1 .. owned.

Mobile vs Android (``ffd.shops``): the same rules; the Android block has 64 id slots
(138 bytes), Mobile 16 (op length 41).
"""

from __future__ import annotations

from typing import List, Optional

SLOTS = 16


def parse_shop(op: bytes) -> dict:
    """The state op 0x4f leaves (``j.field_925`` .. ``field_928``)."""
    n = op[9]
    ids = []
    for k in range(SLOTS):
        ids.append(int.from_bytes(op[10 + 2 * k:12 + 2 * k], "big", signed=True) if k < n else 0)
    return {"type": op[1], "title": int.from_bytes(op[2:4], "big", signed=True), "count": n, "ids": ids}


def buy_price(shop_type: int, ident: int, items: List[dict], magic: List[dict]) -> int:
    return items[ident]["field_259"] if shop_type == 0 else magic[ident]["field_152"]


def sell_price(item: dict) -> Optional[int]:
    """Gil for one item, or None when it cannot be sold (flags bit3)."""
    if item["field_269"] & 8:
        return None
    return 1 if item["field_269"] & 16 else int(item["field_259"] / 2)


def buy_refusal(shop_type: int, owned: int, side_knows: bool, price: int, gil: int) -> Optional[int]:
    """The refusal message id (``sysmes``) or None when the purchase may start."""
    if shop_type == 0 and owned >= 99:
        return 195
    if shop_type != 0 and side_knows:
        return 198
    if gil < price:
        return 194
    return None


def step_quantity(q: int, delta: int, limit: int) -> int:
    """``method_168``: q + delta clamped to 1 .. limit."""
    q += delta
    if limit <= q:
        q = limit
    return max(q, 1)


def buy_quantity(q: int, delta: int, owned: int, price: int, gil: int) -> tuple:
    """(quantity, total) after one cursor step in the item-buy dialog."""
    q = step_quantity(q, delta, 99 - owned)
    total = price * q
    if q > 1 and gil < total:
        q = max(gil // price, 1) if price else q
        total = price * q
    return q, total
