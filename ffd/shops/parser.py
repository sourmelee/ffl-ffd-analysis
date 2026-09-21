"""Shop definitions in the Android event scripts (op ``0x4f``, ``FieldClass::ScriptShop``).

Every ``0x4f`` block in retail is 138 bytes: a 10-byte header and 64 BE 16-bit id
slots, of which the first ``count`` are used::

    [0] 0x4f   [1] type (0 item shop, 1 magic shop)   [2..3] title message id
    [4..5] ignored   [6..7], [8] stored at GameClass+0x19ed0/+0x19ed4, never read
    [9] count   [10 + 2k] id k (item id, or magic id for type 1)

A shop is opened from an NPC's script; there is no separate shop table.  Prices
are not in the block: items use item body[1..4] (``price``), spells magic
body[2..5].  Selling pays ``price / 2`` (1 gil for items with flags bit4) and is
refused for items with flags bit3 — :mod:`ffd.shops.model`.

``iter_shops`` walks the user's own event packs; nothing is stored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Tuple

SHOP_OPCODE = 0x4f
SHOP_BLOCK_LEN = 10 + 2 * 64


@dataclass
class Shop:
    type: int                        # 0 items, 1 magic
    title: int                       # message id drawn as the shop title
    ids: List[int]                   # item or magic ids, in menu order
    unused: Tuple[int, int, int] = (0, 0, 0)      # [4..5], [6..7], [8]
    sites: List[Tuple[int, int, int]] = field(default_factory=list)   # (group, map, event)

    @property
    def is_magic(self) -> bool:
        return self.type != 0


def parse_shop_block(block: bytes) -> Shop:
    """Decode one ``0x4f`` script block (ids are read as the engine does:
    sign-extended 16-bit, see ``GetBuffToWord``)."""
    if not block or block[0] != SHOP_OPCODE:
        raise ValueError('not a shop block')

    def w(o):
        v = (block[o] << 8) | block[o + 1] if o + 1 < len(block) else 0
        return v - 0x10000 if v & 0x8000 else v
    n = block[9]
    return Shop(type=block[1], title=w(2), ids=[w(10 + 2 * k) for k in range(min(n, 64))],
                unused=(w(4), w(6), block[8]))


def iter_shops(files) -> Iterable[Shop]:
    """Every distinct shop in the Android map packs (``files`` = a name -> bytes
    mapping over the OBB directory, as used by ``ffd.android_export``)."""
    from ..android_export.ffsmith_bake import iter_android_maps
    from ..events.android import parse_android_event_pack
    seen = {}
    for group, _pack, map_id, raw in iter_android_maps(files):
        res = parse_android_event_pack(raw)
        if res.get('parse_error') or not res.get('events'):
            continue
        for ei, ev in enumerate(res['events']):
            for s in ev['scripts']:
                if s and s[0] == SHOP_OPCODE:
                    sh = parse_shop_block(bytes(s))
                    key = (sh.type, sh.title, tuple(sh.ids), sh.unused)
                    if key not in seen:
                        seen[key] = sh
                    seen[key].sites.append((group, map_id, ei))
    return list(seen.values())


def main(argv=None):
    import argparse
    import os
    from pathlib import Path
    ap = argparse.ArgumentParser(description='List the shops defined in the event scripts.')
    ap.add_argument('--obb', required=True, help='extracted OBB directory (mpkh*/mpk*.dat)')
    ap.add_argument('--boot', help='boot_data.dat (adds names and prices)')
    args = ap.parse_args(argv)

    class _Files:
        def __init__(self, root):
            self.root = Path(root)
            self.names = [p.name for p in self.root.iterdir() if p.is_file()]

        def __iter__(self):
            return iter(self.names)

        def __contains__(self, k):
            return (self.root / Path(k).name).exists()

        def __getitem__(self, k):
            return (self.root / Path(k).name).read_bytes()

    items = magic = {}
    if args.boot:
        from ..items.parser import parse_items_android
        from ..abilities.parser import parse_magic_android
        boot = open(args.boot, 'rb').read()
        items = {r['id']: (r['name'], int.from_bytes(r['body'][1:5], 'big')) for r in parse_items_android(boot)}
        magic = {r['id']: (r['name'], int.from_bytes(r['body'][2:6], 'big')) for r in parse_magic_android(boot)}
    shops = iter_shops(_Files(args.obb))
    for sh in sorted(shops, key=lambda s: (s.sites[0][0], s.sites[0][1])):
        tab = magic if sh.is_magic else items
        body = ', '.join(f'{i} {tab.get(i, ("?", 0))[0]} {tab.get(i, ("?", 0))[1]}G' if tab else str(i)
                         for i in sh.ids)
        where = ' '.join(f'g{g}/m{m}' for g, m, _e in sh.sites[:6])
        print(f"{'magic' if sh.is_magic else 'items'} title {sh.title:3d} [{where}]: {body}")
    print(f'{len(shops)} distinct shops', file=os.sys.stderr)


if __name__ == '__main__':
    main()
