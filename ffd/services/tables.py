"""Game-data tables as uniform records for the Data Browser: every Android boot_data table the
toolkit decodes (items, magic, passive abilities, commands, jobs, monsters) plus the op-0x4f
shops, with English names from ``system_message``, cross-references between tables, and a
**byte map** per table — which body bytes each decoded field reads, found by probing the
decoder itself (so it can never drift from the parser), and which bytes no field reads.

Everything is read from the user's files through ``AssetSource``; nothing is stored."""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .assets import AssetSource, FileMap


@dataclass
class Row:
    id: int
    name: str                      # English (system_message) when available, else the boot name
    jp: str = ''
    desc: str = ''
    body: bytes = b''
    fields: dict = field(default_factory=dict)
    links: list = field(default_factory=list)     # (label, table key, id)

    def get(self, k, default=None):
        if k in ('id', 'name', 'jp', 'desc'):
            return getattr(self, k)
        return self.fields.get(k, default)


@dataclass
class TableSpec:
    key: str
    label: str
    columns: List[str]                             # default visible columns after id / name
    sysmsg: Optional[str] = None                   # system_message asset for English names
    decode: Optional[Callable[[bytes], dict]] = None
    note: str = ''


def _asdict(obj, drop=('id', 'name')) -> dict:
    d = dataclasses.asdict(obj)
    for k in drop:
        d.pop(k, None)
    return d


def _dec_fusion(b):
    from ..battle.fusion import decode_fusion_body
    return decode_fusion_body(b)


def _dec_item(b):
    from ..items.parser import decode_item_body
    return decode_item_body(b)


def _dec_magic(b):
    from ..abilities.parser import decode_magic_body
    d = decode_magic_body(b)
    # shop price (FieldClass::ScriptShop / MenuClass shop code read body[2..5] BE — formats/shops.md)
    d['price'] = int.from_bytes(b[2:6], 'big') if len(b) >= 6 else 0
    return d


def _dec_ability(b):
    from ..jobs.progression import decode_ability_record
    return _asdict(decode_ability_record(b))


def _dec_command(b):
    from ..jobs.progression import decode_command_record
    return _asdict(decode_command_record(b))


def _dec_job(b):
    from ..jobs.parser import decode_job_body
    d = decode_job_body(b)
    d.pop('tail', None)
    return d


def _dec_monster(b):
    from ..monsters.parser import decode_monster_body
    return decode_monster_body(b)


SPECS: Dict[str, TableSpec] = {s.key: s for s in [
    TableSpec('items', 'Items (boot §5)', ['item_type', 'price', 'primary_stat', 'use_magic', 'element', 'item_flags'],
              'Item', _dec_item),
    TableSpec('magic', 'Magic (boot §2)', ['school', 'mp_cost', 'price', 'formula', 'power', 'element', 'hit', 'effect_kind'],
              'Magic', _dec_magic),
    TableSpec('abilities', 'Passive abilities (boot §3)', ['cost', 'category', 'command', 'rank', 'priority'],
              'PassiveAbility', _dec_ability),
    TableSpec('commands', 'Commands (boot §4)', ['default_action', 'action_script', 'target_class', 'category_mask'],
              'CommandAbility', _dec_command),
    TableSpec('jobs', 'Jobs (boot §6)', ['hp_pct', 'mp_pct', 'str_pct', 'base_slots', 'ap_to_master', 'side_mask'],
              'Job', _dec_job),
    TableSpec('monsters', 'Monsters (boot §9)', ['level', 'max_hp', 'exp', 'gil', 'ap', 'drop_common_item', 'steal_item'],
              'Monster', _dec_monster),
    TableSpec('fusions', 'Fusions (boot §7, LoadFusionData)', ['magic', 'chance', 'chance_pct', 'a_type', 'a_id',
                                                             'b_type', 'b_id'], None, _dec_fusion,
              'result spell + two components (command / spell); Rand(256) < chance per use while unlearned'),
    TableSpec('shops', 'Shops (event op 0x4f)', ['kind', 'title', 'count', 'sites'], None, None,
              'walks every map event pack — the first load takes a few seconds'),
]}


# ------------------------------------------------------------------ links
def _links(key: str, f: dict, n: Dict[str, int]) -> list:
    out = []

    def add(label, table, i):
        if isinstance(i, int) and 0 < i < n.get(table, 1 << 30):
            out.append((label, table, i))

    if key == 'items':
        add('use magic', 'magic', f.get('use_magic'))
    elif key == 'monsters':
        add('drop (common)', 'items', f.get('drop_common_item'))
        add('drop (rare)', 'items', f.get('drop_rare_item'))
        add('steal', 'items', f.get('steal_item'))
        for k, i in enumerate(f.get('hand_items') or ()):
            add(f'hand item {k}', 'items', i)
    elif key == 'jobs':
        for i in f.get('innate_abilities') or ():
            add('innate', 'abilities', i)
        for lv, (thr, kind, ident) in enumerate(f.get('learn_table') or (), 1):
            if kind == 1:
                add(f'Lv {lv} ({thr} AP)', 'abilities', ident)
            elif kind == 2:
                add(f'Lv {lv} ({thr} AP)', 'magic', ident)
    elif key == 'abilities':
        add('battle command', 'commands', f.get('command'))
    elif key == 'fusions':
        add('result', 'magic', f.get('magic'))
        for s in ('a', 'b'):
            t = f.get(f'{s}_type')
            add(f'component {s.upper()}', 'commands' if t == 'command' else 'magic', f.get(f'{s}_id'))
    elif key == 'shops':
        tab = 'magic' if f.get('kind') == 'magic' else 'items'
        for i in f.get('ids') or ():
            add('sells', tab, i)
    return out


# ------------------------------------------------------------ byte maps
def probe_byte_map(decode: Callable[[bytes], dict], bodies: List[bytes]) -> Dict[str, List[int]]:
    """{field: sorted body offsets it reads}: flip each byte of a few sample bodies and record
    which decoded fields change.  A field that never changes for any sample byte is omitted
    (constant / derived)."""
    out: Dict[str, set] = {}
    for body in bodies:
        try:
            base = decode(body)
        except Exception:
            continue
        for off in range(len(body)):
            for delta in (0xff, 0x01):
                b = bytearray(body)
                b[off] ^= delta
                try:
                    d = decode(bytes(b))
                except Exception:
                    continue
                for k, v in d.items():
                    if base.get(k) != v:
                        out.setdefault(k, set()).add(off)
    return {k: sorted(v) for k, v in out.items()}


# ------------------------------------------------------------ context
class DataContext:
    def __init__(self, assets: AssetSource):
        self.assets = assets
        self._rows: Dict[str, List[Row]] = {}
        self._maps: Dict[str, Dict[str, List[int]]] = {}
        self._emaps: Dict[str, Dict[int, List[int]]] = {}
        self._sysmsg = None
        self.boot = assets.get('boot_data.dat')
        if self.boot is None and assets.data is not None and hasattr(assets.data, 'boot_data_android'):
            self.boot = assets.data.boot_data_android()

    def available(self) -> bool:
        return self.boot is not None

    def sysmsg(self) -> dict:
        if self._sysmsg is None:
            raw = self.assets.get('system_message.msd') or self.assets.get('system_message.dat')
            self._sysmsg = {}
            if raw:
                try:
                    from ..text.system_message import parse_system_message_msd
                    self._sysmsg = parse_system_message_msd(raw)
                except Exception:
                    self._sysmsg = {}
        return self._sysmsg

    def _raw_records(self, key):
        b = self.boot
        if key == 'items':
            from ..items.parser import parse_items_android
            return parse_items_android(b)
        if key == 'magic':
            from ..abilities.parser import parse_magic_android
            return parse_magic_android(b)
        if key == 'abilities':
            from ..abilities.parser import parse_passive_abilities_android
            return parse_passive_abilities_android(b)
        if key == 'commands':
            from ..abilities.parser import parse_command_abilities_android
            return parse_command_abilities_android(b)
        if key == 'jobs':
            from ..jobs.parser import parse_jobs_android
            return parse_jobs_android(b)
        if key == 'monsters':
            from ..monsters.parser import parse_monsters_android
            return parse_monsters_android(b)
        raise KeyError(key)

    def rows(self, key: str) -> List[Row]:
        if key in self._rows:
            return self._rows[key]
        spec = SPECS[key]
        if key == 'shops':
            rows = self._shops()
        elif key == 'fusions':
            rows = self._fusions()
        else:
            if self.boot is None:
                raise FileNotFoundError('boot_data.dat not found (load an .obb or choose the raw folder)')
            names = self.sysmsg().get(spec.sysmsg) or []
            rows = []
            for i, r in enumerate(self._raw_records(key)):
                body = bytes(r.get('body') or b'')
                try:
                    f = spec.decode(body) if body else {}
                except Exception as e:
                    f = {'decode_error': repr(e)}
                en = names[i] if i < len(names) else {}
                rows.append(Row(r.get('id', i), en.get('en') or r.get('name', ''), r.get('name', ''),
                                en.get('en_desc') or r.get('desc', ''), body, f))
        self._rows[key] = rows
        counts = {k: len(v) for k, v in self._rows.items()}
        for k, rs in list(self._rows.items()):
            for row in rs:
                row.links = _links(k, row.fields, counts)
        return rows

    def _fusions(self) -> List[Row]:
        from ..battle.fusion import decode_fusion_body, fusion_bodies
        if self.boot is None:
            raise FileNotFoundError('boot_data.dat not found (load an .obb or choose the raw folder)')
        mag = self.rows('magic')
        rows = []
        for i, b in enumerate(fusion_bodies(self.boot)):
            f = decode_fusion_body(b)
            m = mag[f['magic']] if 0 <= f['magic'] < len(mag) else None
            rows.append(Row(i, m.name if m else f"spell {f['magic']}", m.jp if m else '', '', b, f))
        return rows

    def _shops(self) -> List[Row]:
        from ..shops.parser import iter_shops
        shops = iter_shops(FileMap(self.assets))
        shops.sort(key=lambda s: (s.sites[0] if s.sites else (0, 0, 0)))
        rows = []
        for i, sh in enumerate(shops):
            f = {'kind': 'magic' if sh.is_magic else 'items', 'title': sh.title, 'count': len(sh.ids),
                 'ids': list(sh.ids), 'sites': ' '.join(f'g{g}/m{m}/e{e}' for g, m, e in sh.sites),
                 'unused': sh.unused}
            rows.append(Row(i, f"{f['kind']} shop @ {sh.sites[0][0]}/{sh.sites[0][1]}" if sh.sites else 'shop',
                            fields=f))
        return rows

    def row(self, key: str, rid: int) -> Optional[Row]:
        for r in self.rows(key):
            if r.id == rid:
                return r
        return None

    def byte_map(self, key: str) -> Dict[str, List[int]]:
        if key not in self._maps:
            spec = SPECS[key]
            if spec.decode is None:
                self._maps[key] = {}
            else:
                rows = [r for r in self.rows(key) if r.body]
                # a few varied samples: first real rows + some spread across the table
                picks = rows[1:4] + rows[len(rows) // 3::max(1, len(rows) // 5)][:4]
                self._maps[key] = probe_byte_map(spec.decode, [r.body for r in picks])
        return self._maps[key]

    def unread_bytes(self, key: str) -> List[int]:
        rows = [r for r in self.rows(key) if r.body]
        if not rows:
            return []
        n = len(rows[0].body)
        read = set(o for offs in self.byte_map(key).values() for o in offs)
        return [o for o in range(n) if o not in read]

    def export(self, key: str, fmt: str = 'json') -> str:
        rows = self.rows(key)
        if fmt == 'json':
            return json.dumps({'table': key, 'byte_map': self.byte_map(key),
                               'rows': [{'id': r.id, 'name': r.name, 'jp': r.jp, 'desc': r.desc,
                                         'body': r.body.hex(), **{k: _jsonable(v) for k, v in r.fields.items()}}
                                        for r in rows]}, ensure_ascii=False, indent=1)
        import csv
        import io
        keys = []
        for r in rows:
            for k in r.fields:
                if k not in keys:
                    keys.append(k)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(['id', 'name', 'jp'] + keys + ['body'])
        for r in rows:
            w.writerow([r.id, r.name, r.jp] + [_jsonable(r.fields.get(k, '')) for k in keys] + [r.body.hex()])
        return buf.getvalue()


def _jsonable(v):
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if dataclasses.is_dataclass(v):
        return _jsonable(dataclasses.asdict(v))
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    return v


# ------------------------------------------------------------ filters
def match(row: Row, query: str) -> bool:
    """Filter language: space-separated terms, all must hold.  ``field=v`` / ``field!=v`` /
    ``field>n`` / ``field<n`` / ``field~text``; a bare term matches id, names or description."""
    for term in query.split():
        for op in ('!=', '>=', '<=', '=', '>', '<', '~'):
            if op in term:
                k, v = term.split(op, 1)
                x = row.get(k)
                if x is None:
                    return False
                if op == '~':
                    if v.lower() not in str(x).lower():
                        return False
                    break
                try:
                    xv, vv = (float(x), float(int(v, 0)))
                except (TypeError, ValueError):
                    xv, vv = str(x), v
                ok = {'=': xv == vv, '!=': xv != vv, '>': xv > vv, '<': xv < vv,
                      '>=': xv >= vv, '<=': xv <= vv}[op] if not (isinstance(xv, str) and op in '<>') else False
                if not ok:
                    return False
                break
        else:
            t = term.lower()
            if t not in str(row.id) and t not in row.name.lower() and t not in row.jp.lower() \
                    and t not in row.desc.lower():
                return False
    return True


# ------------------------------------------------------------ calculators
def ap_calculator(ctx: DataContext, job_id: int, ap: int, cap: int = 20) -> dict:
    """Job level reached from level 0 with ``ap`` AP (``progression.add_ap``, ARM-verified),
    what is learned on the way, and the AP still needed for the next level.  A Mobile context
    (``ffd.services.mobile.MobileDataContext``) answers from its own job table."""
    if hasattr(ctx, 'mobile_ap'):
        return ctx.mobile_ap(job_id, ap, cap)
    from ..jobs.progression import MemberProgress, add_ap, parse_job_records
    jobs = parse_job_records(ctx.boot)
    m = MemberProgress(job=job_id)
    m.job_caps[job_id] = cap
    res = add_ap(jobs, m, ap)
    J = jobs[job_id]
    lv = m.job_levels[job_id]
    nxt = J.learn[lv].threshold if lv < 20 else None
    return {'job': job_id, 'level': lv, 'ap_carried': m.job_ap[job_id], 'next_threshold': nxt,
            'to_next': (nxt - m.job_ap[job_id]) if nxt else None, 'learned': res.learned,
            'cumulative': J.cumulative_ap(), 'ap_enabled': J.ap_enabled}


# ------------------------------------------------------------ engine structs
ENGINE_LOADERS = {'items': 'Item', 'magic': 'Magic', 'monsters': 'Monster'}


def engine_struct_map(key: str, bodies: List[bytes]) -> Dict[int, List[int]]:
    """{struct byte offset: [body offsets feeding it]} for the ARM-probed engine loader
    (``ffd.battle.actor.Item/Magic/Monster.from_body`` = LoadItemData / LoadMagicData /
    LoadMonsterData), found by flipping body bytes and diffing the in-memory struct."""
    from ..battle import actor
    cls = getattr(actor, ENGINE_LOADERS[key])
    out: Dict[int, set] = {}
    for body in bodies:
        base = cls.from_body(body).bytes()
        for off in range(len(body)):
            for delta in (0xff, 0x01):
                b = bytearray(body)
                b[off] ^= delta
                s = cls.from_body(bytes(b)).bytes()
                for i, (x, y) in enumerate(zip(base, s)):
                    if x != y:
                        out.setdefault(i, set()).add(off)
    return {k: sorted(v) for k, v in out.items()}


def engine_view(ctx: 'DataContext', key: str, row: Row) -> List[tuple]:
    """[(struct offset, name, value, body offsets)] of the engine struct for one row: every named
    field of the loader's struct plus any struct byte the loader writes that has no name yet."""
    if key not in ENGINE_LOADERS or not row.body:
        return []
    from ..battle import actor
    cls = getattr(actor, ENGINE_LOADERS[key])
    if key not in ctx._emaps:
        rows = [r for r in ctx.rows(key) if r.body]
        picks = rows[1:4] + rows[len(rows) // 3::max(1, len(rows) // 5)][:4]
        ctx._emaps[key] = engine_struct_map(key, [r.body for r in picks])
    smap = ctx._emaps[key]
    st = cls.from_body(row.body)
    named, out = set(), []
    for name, (off, kind) in sorted(cls.FIELDS.items(), key=lambda kv: kv[1][0]):
        size = {'u8': 1, 'i8': 1, 'u16': 2, 'i16': 2}.get(kind, 4)
        feeds = sorted({o for i in range(off, off + size) for o in smap.get(i, [])})
        named.update(range(off, off + size))
        out.append((off, name, st.get(off, kind), feeds))
    for i in sorted(smap):
        if i not in named:
            out.append((i, f'(unnamed +0x{i:02x})', st.b[i], smap[i]))
    out.sort(key=lambda t: t[0])
    return out
