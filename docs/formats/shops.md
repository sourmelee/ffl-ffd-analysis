# Behaviour: shops, money and the bag

[Documentation home](../README.md) · [Section index](README.md)

*Decoded 2026-09-22 (toolkit 0.9.6). Models: `ffd/shops/model.py` (money, bag, buy and sell screens), `ffd/shops/parser.py` (op 0x4f blocks + census). ARM oracle: `tools/shop_oracle.py` — 12 routine families byte-exact at 1 500 random states each (money, bag counts and slots, shared magic bits, shop definition, sell list, every MenuClass byte, return value, and the UI trace: sound effects, dialogs, widget resets), mutation-tested, model coverage 99 %. Vectors: `tests/fixtures/shop_oracle_vectors.json` (120, synthetic). Tests: `tests/test_shops.py`.*

**Not to be confused with `PurchaseScene` / `MtxPurchaseManager`** — those are the real-money in-app store (bundle ids, mascot), not the in-game shops (negative result, 2026-09-22).

---

## 1. Where shops come from (HIGH — ARM + DATA)

There is **no shop table**: an NPC's event script runs op **`0x4f`** (`FieldClass::ScriptShop`, dispatched from `MoveScript` fx:126578, after which the shop menu opens). The block is always 138 bytes in retail:

| bytes | stored at | meaning |
|---|---|---|
| `[1]` | GameClass+0x19ec4 | type: **0 item shop, 1 magic shop** |
| `[2..3]` | +0x19ecc | title: message id drawn by `DrawShopBg` (`FieldClass::GetMessageData`) |
| `[4..5]` | — | read and discarded |
| `[6..7]` / `[8]` | +0x19ed0 / +0x19ed4 | stored, never read (retail: 0/47/31/29/21 and always 1) |
| `[9]` | +0x19ec8 | count |
| `[10 + 2k]` | +0x19ed8 int[64] | id *k* (item id, or magic id for type 1); slots ≥ count cleared |

Words are read with `GetBuffToWord`, which **sign-extends** (≥ 0x8000 → negative; irrelevant for retail ids). Prices are not in the block: items use item body[1..4] (`price`, struct +0x14), spells magic body[2..5] (struct +0x14).

**Retail census** (static, all map packs; `python -m ffd.shops.parser --obb … --boot …`): 190 `0x4f` blocks, **104 distinct shops — 73 item shops, 31 magic shops**. They sell 242 different items, all with a non-zero price and all sellable, and 36 spells: White Magic 4–21 and Black Magic 28–45 (categories 1/2 only). Titles 11–15 and 28/29/38/39 are per-chapter message ids.

## 2. Money and the bag (**ARM**)

* **Money** is per side: `GameClass+0x21488 + side·4` (side = +0x21730, Light 0 / Dark 1). `SetMoney(v)` and `AddMoney(d)` clamp to **0..99,999,999**.
* **Bag**: quantity per item id `*(GC+0x25338)[id]`, slot order `*(GC+0x25340)` (640 slots, 0 = empty). **`AddItem(id, n)`**: items of type **0x19** are never stored (returns `n`); otherwise quantity = `clamp(old + n, 0, 99)`; an item reaching 0 leaves its slot (first slot holding it → 0), an item arriving from 0 takes the first empty slot; returns what did not fit (`old + n − new`).
* **Shared magic**: `LearnMagicGlobal(id)` sets bit `id` of `GC+0x21494 + side·0x20` (ids < 256) — the side's shared learned-spell bits read by `IsMagicLearn` (`battle_resolution.md` §10.2).

## 3. Buying (**ARM**, `MenuClass::ShopFuncItemBuySelect / BuyItem / BuyMagic`)

1. **Pick** (state 0): up/down or a tap on row *k* (button 20000 + k) moves the cursor (item shops also scroll and update the party's reaction animation); confirm on the highlighted entry:
   * item shop: refused (buzzer + dialog "can't carry more", message table +0x618) if **99 are owned**;
   * magic shop: refused (+0x630) if the spell is **already known by the side**;
   * then, if `price ≤ money`: quantity 1, total = price, state 2 (items) / 3 (magic); else refused (+0x610 "not enough gil").
   Tap 0x2711 switches to selling if the bag is not empty (else buzzer).
2. **Quantity** (state 2, `ShopItemNum`): left / − button −1, right / + button +1, up +10, down −10, clamped to **1..(99 − owned)** (upper bound first, then at least 1). If the total would exceed the money and the quantity is > 1, it drops to the most affordable quantity `money / price` (at least 1). Confirm: `AddMoney(−total)`, `AddItem(id, n)`, state 4. Cancel: state 0.
3. **Magic** (state 3): confirm = `AddMoney(−price)` and **`LearnMagicGlobal(id)` — the spell is learned by the whole side**, not by one member (IsMagicLearn is true for everyone on that side; casting still needs the matching White/Black Magic level, `job_progression.md`); state 5. No quantity.

## 4. Selling (**ARM**, `MakeList(4)`, `ShopFuncItemSealSelect / SealItem / SealComplete`; "Seal" = sell)

* **List**: `MakeList(4, 0, compact)` — the bag in slot order (empty slots skipped), with an "enabled" bit per row (GameClass+0x1856c) set when the item is sellable (and an icon per row from a UI table, not modelled).
* **Rules** (item flags = body[19..20], struct +0x26): **bit3 = cannot be sold** (the pick is refused with the buzzer), **bit4 = sells for 1 gil**; otherwise **unit price = price / 2** (C division, `MenuClass::GetItemSealPrice`). Retail: 44 items have bit3 (price-0 legendary weapons, key items…), 44 have bit4 — including the **Elixir (bought for 50 000, sold for 1)** and the three shuriken (2 000 / 20 000 / 50 000).
* **Quantity** (state 7): as for buying, clamped to 1..owned; total = unit × n. Confirm → state 8.
* **Complete** (state 8, after a one-frame delay): `AddMoney(+total)`, `AddItem(id, −n)`; if the stack is gone, the list is rebuilt and the cursor / page top clamped (`GetListPageItemNum_01` rows per page); an empty list returns to the buy screen, otherwise state 6.

## 5. Implementation checklist (FFSmith / FFSeraph)

1. Extract shops from the event scripts (`ffd.shops.parser.iter_shops`) — or execute op 0x4f when the script runs, as the game does.
2. Money per side with the 99,999,999 cap; bag stacks of 99; type-0x19 items never enter the bag.
3. Buy: 99-owned refusal, known-spell refusal, affordable-quantity rule; magic purchases teach the side.
4. Sell: bit3 unsellable, bit4 one gil, else price / 2.
5. Acceptance: replay `tests/fixtures/shop_oracle_vectors.json` with `ffd.shops.vectors.replay`.

## 6. Open

* The item flags bit3/bit4 names come from this code and the retail distribution (MEDIUM-HIGH); the other menu-mode 0x14 plumbing (`ShopInitInternal`, the equipment comparison panel, the party reaction animations) is UI and was only read.
* Title message ids resolve through the field message tables (per chapter) — not traced to strings.
* Magic shops: moving the cursor also re-plays each party member's reaction animation (whether that member's command level word allows the spell); that loop is UI and is not modelled (`buy_select` raises `NotImplementedError` for it).
* Type-0x19 items (retail: the World Map and the formation book) never enter the bag through `AddItem`; how the game tracks them was not traced.

## Mobile (preservation, 2026-10-05)

Mobile op 0x4f carries **16** id slots (41 operand bytes); the s16 after the type is the shop's title string. The buy and sell rules equal the ones above. Models: `ffd/mobile/shops.py`; the op is oracle-verified (`mobile_oracle.py fieldvm`). Retail has 31 distinct shops in the five bootable chapters.
