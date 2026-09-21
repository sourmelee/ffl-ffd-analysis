"""FFD shops: the event-script shop definition (op 0x4f) and the buy / sell rules.

Modules:
    model   money, bag and shop-menu rules (GameClass::AddMoney/AddItem,
            MenuClass::Shop*), byte-exact models checked by tools/shop_oracle.py.
    parser  op 0x4f shop blocks and a census over the Android event packs.

Spec: docs/formats/shops.md.
"""
